#!/usr/bin/env python3
"""Coastal impact at a site: longshore sediment transport, shoreline change hotspots,
beach run-up and structure overtopping.

  1. stations   python scripts/coastal_impact.py stations --template examples/pelabuhanratu_coast.yaml \\
                    --nest pratu_harb --box 106.385 -7.125 106.595 -6.945 --spacing 1000 -o coast/
     Shore stations every --spacing metres along the 0 m contour (or --coast FILE), each
     an output point on the --depth contour (default 10 m) along the seaward normal.
     Writes coast/stations.json, coast/stations.png and coast/template.yaml (the template
     with the stations as output points of --nest, or of the main grid).
  2. sea states python scripts/wave_energy.py offshore REC/ --lon .. --lat .. --template coast/template.yaml -o coast/states
                python -m swanagent batch coast/states/requests.txt -o coast/states/out
     The wave-energy sea states (Hs x Te x direction bins of a long ERA5 record, each with
     the record samples it stands for) run through SWAN with the station points.
  3. longshore  python scripts/coastal_impact.py longshore coast/states --stations coast/stations.json -o coast/longshore
     Every record sample gets the Hs, Tp and direction of its state at each station (Hs
     and period scaled by the sample's offshore values); CERC and Kamphuis transport per
     sample; net and gross annual rates, monthly means, year-to-year spread; closure
     depth; one-line shoreline change rate between stations and the hotspots.
  4. overtopping python scripts/coastal_impact.py overtopping structures.yaml -o coast/overtopping
     EurOtop (2018) run-up and mean overtopping discharge of each structure for a matrix of
     design wave heights and still water levels; Stockdon (2006) run-up on beaches.
     structures.yaml: see examples/pelabuhanratu_structures.yaml.

Every input the user did not give (grain size, beach slope, berm height, structure
geometry, crest level, roughness) is listed under "guessed" in the outputs.
Formulas: swanagent.sediment, swanagent.overtopping; method and limits: docs/kb/coastal-impact.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import energy as EN            # noqa: E402
from swanagent import overtopping as OT       # noqa: E402
from swanagent import sediment as SD          # noqa: E402

MONTHS = EN.MONTHS


# --------------------------------------------------------------------------- helpers

def _absolute_paths(obj, base: Path):
    """Make relative file paths in a request absolute (resolved from the template's folder),
    so the written template works from any folder."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, str) and k in ("path", "file", "esri", "gebco", "land", "era5", "series", "netcdf") \
                    and not Path(v).is_absolute() and (base / v).exists():
                out[k] = (base / v).resolve().as_posix()
            else:
                out[k] = _absolute_paths(v, base)
        return out
    if isinstance(obj, list):
        return [_absolute_paths(v, base) for v in obj]
    return obj


def _find_bathy(req: dict, base: Path, nest: str | None):
    """The elevation grid of the template (the named nest's, else the main grid's)."""
    from swanagent.providers import read_esri_ascii

    def find(node):
        b = node.get("bathymetry") or {}
        e = b.get("esri") if isinstance(b, dict) else None
        if isinstance(e, dict):
            e = e.get("path")
        return e

    path = None
    if nest:
        for n in _walk_nests(req):
            if n.get("name") == nest:
                path = find(n)
    path = path or find(req)
    if not path:
        raise SystemExit("no ESRI ASCII bathymetry in the template: give --bathy FILE")
    p = Path(path) if Path(path).is_absolute() else base / path
    return read_esri_ascii(p), p


def _walk_nests(node):
    for n in node.get("nests") or []:
        yield n
        yield from _walk_nests(n)


def _grid_cell_m(req, nest, spherical):
    """Cell size (m) of the grid that gets the stations, from its domain resolution."""
    node = req
    if nest:
        node = next((n for n in _walk_nests(req) if n.get("name") == nest), req)
    dom = node.get("domain") or {}
    if dom.get("resolution_m"):
        return float(dom["resolution_m"])
    r = dom.get("resolution")
    if r is None:
        return None
    r = float(r[0] if isinstance(r, (list, tuple)) else r)
    return r * 111_320.0 if spherical else r


def _read_coast(path):
    pts = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        a = [v for v in line.replace(";", ",").replace("\t", ",").split(",") if v.strip()] if "," in line or ";" in line or "\t" in line else line.split()
        try:
            pts.append((float(a[0]), float(a[1])))
        except ValueError:
            continue          # header
    return np.array(pts)


# --------------------------------------------------------------------------- stations

def stations(a):
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    req = yaml.safe_load(open(a.template, encoding="utf-8-sig")) if a.template else None
    base = Path(a.template).resolve().parent if a.template else Path.cwd()
    spherical = True
    if a.bathy:
        from swanagent.providers import read_esri_ascii
        (lon, lat, z), bpath = read_esri_ascii(a.bathy), Path(a.bathy)
    else:
        if not req:
            raise SystemExit("give --template or --bathy")
        (lon, lat, z), bpath = _find_bathy(req, base, a.nest)
    if req is not None:
        spherical = str(req.get("coordinates", "cartesian")).lower().startswith("sph")
    if a.cartesian:
        spherical = False
    coast = _read_coast(a.coast) if a.coast else None
    min_dist = a.min_distance
    if min_dist is None:
        cell = _grid_cell_m(req, a.nest, spherical) if req is not None else None
        min_dist = 2.0 * cell if cell else 0.0
    st = SD.shore_stations(lon, lat, z, box=a.box, coast=coast, spacing=a.spacing, ref_depth=a.depth,
                           smooth=a.smooth, max_distance=a.max_distance, spherical=spherical,
                           prefix=a.prefix, reverse=a.reverse, min_distance=min_dist)
    if not st:
        raise SystemExit("no stations: check --box / --coast and --depth")
    sign = SD.station_sign(st, spherical)
    meta = {"bathymetry": bpath.as_posix(), "box": a.box, "spacing_m": a.spacing, "ref_depth_m": a.depth,
            "min_distance_m": min_dist,
            "smooth_m": a.smooth, "spherical": spherical, "nest": a.nest,
            "direction": "station numbers increase along the shoreline; + transport = towards higher numbers",
            "stations": [dict(s.to_dict(), sign=float(sg)) for s, sg in zip(st, sign)]}
    (out / "stations.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    key = ("lon", "lat") if spherical else ("x", "y")
    pts = [{"name": s.name, key[0]: round(s.lon, 6), key[1]: round(s.lat, 6)} for s in st]
    if req is not None:
        r = _absolute_paths(req, base)
        target = r
        if a.nest:
            target = next((n for n in _walk_nests(r) if n.get("name") == a.nest), None)
            if target is None:
                raise SystemExit(f"no nest named {a.nest} in {a.template}")
        names = {p["name"] for p in target.get("points") or []}
        target["points"] = (target.get("points") or []) + [p for p in pts if p["name"] not in names]
        target["energy"] = True
        r["energy"] = True
        hdr = (f"# {a.template} with {len(st)} shore stations ({a.spacing:.0f} m apart, on the {a.depth:.0f} m contour)"
               f" added as output points{' of nest ' + a.nest if a.nest else ''}.\n"
               "# Use as --template of scripts/wave_energy.py offshore.\n")
        (out / "template.yaml").write_text(hdr + yaml.safe_dump(r, sort_keys=False), encoding="utf-8")
    else:
        (out / "points.yaml").write_text(yaml.safe_dump({"points": pts}, sort_keys=False), encoding="utf-8")
    try:
        _plot_stations(lon, lat, z, st, a.box, out / "stations.png", spherical, theme=a.style)
    except Exception as e:  # noqa: BLE001
        print(f"(no figure: {e})")
    print(f"{len(st)} stations, chainage 0-{st[-1].chainage / 1000:.1f} km, depths "
          f"{min(s.depth for s in st):.1f}-{max(s.depth for s in st):.1f} m -> {out}")
    for s in st:
        if s.notes:
            print(f"  {s.name}: {'; '.join(s.notes)}")
    return 0


def _plot_stations(lon, lat, z, st, box, path, spherical, theme=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    if box is None:
        xs = [s.lon for s in st] + [s.shore_lon for s in st]; ys = [s.lat for s in st] + [s.shore_lat for s in st]
        pad = 0.15 * max(np.ptp(xs), np.ptp(ys), 1e-3)
        box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
    m = (lon >= box[0]) & (lon <= box[2]); n = (lat >= box[1]) & (lat <= box[3])
    Z = z[np.ix_(n, m)]
    from swanagent import style
    plt = style.use(theme)
    fig, ax = plt.subplots(figsize=(8, 8), constrained_layout=True)
    ax.contourf(lon[m], lat[n], np.where(Z > 0, 1, np.nan), levels=[0.5, 1.5], colors=[style.color("land")])
    cs = ax.contour(lon[m], lat[n], Z, levels=[-20, -10, -5, 0],
                    colors=[style.series(0), style.series(2), style.series(3), style.color("coast")],
                    linewidths=[0.6, 0.6, 0.6, 0.9])
    ax.clabel(cs, fontsize=6, fmt="%g")
    for s in st:
        ax.plot([s.shore_lon, s.lon], [s.shore_lat, s.lat], "-", color=style.series(1), lw=0.8)
        ax.plot(s.lon, s.lat, "o", color=style.series(1), ms=2.5)
        ax.annotate(s.name, (s.lon, s.lat), fontsize=6, xytext=(2, 2), textcoords="offset points")
    if spherical:
        ax.set_aspect(1 / np.cos(np.radians(np.mean(lat[n]))))
        ax.set_xlabel("longitude"); ax.set_ylabel("latitude")
    else:
        ax.set_aspect("equal")
    ax.set_title("Shore stations (normal to the coast, on the reference depth)", fontsize=9)
    style.save(fig, path, close=True, meta={
        "figure_id": "C1",
        "caption": "Shore stations placed on the reference depth contour with seaward normals.",
        "units": {"depth": "m"},
        "source_footer": "Source: swan-agent coastal impact",
    })


# --------------------------------------------------------------------------- longshore

def _state_points(rd: Path) -> dict:
    """{point name: {hs, tp, te, dir, depth}} from a state run and its nests."""
    from swanagent.plots import load_run
    out = {}
    folders = [rd] + sorted(p.parent for p in rd.glob("**/*.swn") if p.parent != rd)
    for f in folders:
        try:
            run = load_run(f)
        except Exception:  # noqa: BLE001
            continue
        for pdat in run.points:
            v = pdat.var
            for j, nm in enumerate(pdat.names):
                def g(k):
                    return float(v[k][0, j]) if k in v else float("nan")
                out[nm] = {"hs": g("HS"), "tp": g("TPS") if "TPS" in v else g("RTP"), "te": g("TMM10"),
                           "dir": g("DIR"), "depth": g("DEP")}
    return out


def longshore(a):
    runs = Path(a.runs); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((runs / "states.json").read_text(encoding="utf-8"))
    rec = np.load(runs / "states.npz")
    states = meta["states"]
    smeta = json.loads(Path(a.stations).read_text(encoding="utf-8"))
    st = [SD.Station(**{k: v for k, v in s.items() if k != "sign"}) for s in smeta["stations"]]
    sign = np.array([s.get("sign", 1.0) for s in smeta["stations"]])
    if a.only:
        keep = [i for i, s in enumerate(st) if s.name in set(a.only.split(","))]
        st = [st[i] for i in keep]; sign = sign[keep]
    if a.reverse_sign:
        sign = -sign
    rdir = Path(a.out_runs or runs / "out")
    ns, nst = len(states), len(st)
    HS = np.full((ns, nst), np.nan); TP = HS.copy(); TE = HS.copy(); DR = HS.copy(); DEP = HS.copy()
    ok_states = []
    for k, s in enumerate(states):
        rd = rdir / s["name"]
        oc = rd / "outcome.json"
        if not oc.exists():
            print(f"missing run {s['name']}"); continue
        status = json.loads(oc.read_text(encoding="utf-8")).get("status")
        if status not in ("PASS", "WARN"):
            print(f"run {s['name']}: status {status}, skipped"); continue
        if (rdir / "batch.log").exists() and not (rd / "batch_done.json").exists():
            print(f"run {s['name']}: nested runs not finished, skipped"); continue
        pts = _state_points(rd)
        for j, stn in enumerate(st):
            p = pts.get(stn.name)
            if p:
                HS[k, j], TP[k, j], TE[k, j], DR[k, j], DEP[k, j] = p["hs"], p["tp"], p["te"], p["dir"], p["depth"]
        ok_states.append(k)
    if not ok_states:
        raise SystemExit("no finished state runs")
    assign = rec["assign"].copy()
    missing = [k for k in range(ns) if k not in ok_states]
    if missing:                                       # samples of a missing state -> nearest finished one
        sh = np.array([states[k]["hs"] for k in ok_states]); stt = np.array([states[k]["te"] for k in ok_states])
        sd = np.array([states[k]["dir"] for k in ok_states])
        for k in missing:
            dd = np.abs(((states[k]["dir"] - sd) + 180) % 360 - 180)
            j = int(np.argmin(((states[k]["hs"] - sh) / 0.5) ** 2 + ((states[k]["te"] - stt) / 2) ** 2 + (dd / 22.5) ** 2))
            assign[assign == k] = ok_states[j]
    t = rec["time"]; hs_off = rec["hs"]; te_off = rec["te"]
    s_hs = np.array([s["hs"] for s in states]); s_te = np.array([s["te"] for s in states])
    guessed = {"d50_mm": a.d50 is None, "beach_slope": a.slope is None, "berm_height": a.berm is None}
    d50 = SD.GUESS["d50_mm"] if a.d50 is None else a.d50
    slope = SD.GUESS["beach_slope"] if a.slope is None else a.slope
    berm = SD.GUESS["berm_height"] if a.berm is None else a.berm
    res = {"site": meta.get("site"), "record": meta.get("record"), "states_run": len(ok_states), "states": ns,
           "inputs": {"d50_mm": d50, "beach_slope": slope, "berm_height_m": berm, "gamma_b": SD.GAMMA_B,
                      "K_cerc": SD.K_CERC, "K_kamphuis": SD.K_KAMPHUIS, "porosity": SD.POROSITY, "rho_s": SD.RHO_S},
           "guessed": [k for k, v in guessed.items() if v], "stations": []}
    q_c = np.zeros(nst); q_k = np.zeros(nst); dcs = np.zeros(nst)
    monthly = np.zeros((nst, 12))
    for j, stn in enumerate(st):
        if not np.isfinite(HS[ok_states, j]).all():
            print(f"{stn.name}: not in every state run (dry or outside the grid), skipped")
            res["stations"].append({"name": stn.name, "skipped": True}); q_c[j] = q_k[j] = np.nan; continue
        kh = np.where(s_hs > 0, HS[:, j] / s_hs, 0); kt = np.where(s_te > 0, TP[:, j] / s_te, 0)
        ke = np.where(s_te > 0, TE[:, j] / s_te, 0)
        hs = kh[assign] * hs_off; tp = kt[assign] * te_off; te = ke[assign] * te_off
        dr = DR[assign, j]; dep = DEP[assign, j]
        tr = SD.transport(hs, tp, dr, dep, stn.normal, slope=slope, d50_mm=d50, sign=sign[j])
        rc = SD.annual_rates(t, tr["cerc"]); rk = SD.annual_rates(t, tr["kamphuis"])
        cd = SD.closure_depth(hs, te=te, time=t)
        q_c[j], q_k[j], dcs[j] = rc["net"], rk["net"], cd["Dc"]
        monthly[j] = rk["monthly_net"] if a.formula == "kamphuis" else rc["monthly_net"]
        alpha = tr["alpha"]
        reach = np.abs(alpha) < 90
        res["stations"].append({
            "name": stn.name, "lon": stn.lon, "lat": stn.lat, "chainage_m": stn.chainage, "normal": stn.normal,
            "depth_m": float(np.nanmedian(dep)), "sign": float(sign[j]),
            "mean_hs": float(np.mean(hs)), "hs_12h": cd["He"], "closure_depth_m": cd["Dc"],
            "mean_hb": float(np.mean(tr["hb"][reach])) if reach.any() else 0.0,
            "mean_alpha_b": float(np.mean(tr["alpha_b"][reach])) if reach.any() else 0.0,
            "share_reaching": float(reach.mean()),
            "cerc": {k: rc[k] for k in ("net", "gross", "positive", "negative", "std_annual_net")},
            "kamphuis": {k: rk[k] for k in ("net", "gross", "positive", "negative", "std_annual_net")},
            "monthly_net_cerc": rc["monthly_net"], "monthly_net_kamphuis": rk["monthly_net"],
            "per_year_net_kamphuis": rk["per_year"], "per_year_net_cerc": rc["per_year"]})
    good = np.isfinite(q_c)
    names = [s.name for s, g in zip(st, good) if g]
    x = np.array([s.chainage for s, g in zip(st, good) if g])
    qn = (q_k if a.formula == "kamphuis" else q_c)[good]
    normals = np.array([s.normal for s, g in zip(st, good) if g])
    sc = SD.shoreline_change(x, qn, dcs[good], berm=berm, smooth=a.smooth_q, normals=normals, max_turn=a.max_turn)
    hot = SD.hotspots(names, sc["x_mid"], sc["rate"], a.threshold, turn=sc["turn"], top=a.top)
    from swanagent.standards import standards_meta
    res["formula_for_shoreline"] = a.formula
    res["shoreline"] = {"segments": [{"segment": f"{names[i]}-{names[i + 1]}", "x_mid": float(sc["x_mid"][i]),
                                      "dqdx": float(sc["dqdx"][i]), "rate_m_per_yr": float(sc["rate"][i]),
                                      "active_height_m": float(sc["active_height"][i]), "coast_turns": bool(sc["turn"][i])}
                                     for i in range(len(names) - 1)],
                        "smooth_stations": a.smooth_q, "max_turn_deg": a.max_turn,
                        "threshold_m_per_yr": a.threshold, "hotspots": hot}
    res["standards_meta"] = standards_meta(
        workflow="longshore_transport",
        standards=["USACE EM 1110-2-1100 Part III Ch. III-1 to III-3", "SE Dirjen SDA 11/SE/D/2021"],
        datum="bathymetry MSL",
        guessed_inputs=res.get("guessed", []),
        defaulted_inputs=[f"{k} = {SD.GUESS[k]} (code default)" for k in res.get("guessed", [])],
        not_assessed=["cross_shore_storm_erosion", "sediment_budget_calibration", "river_sediment_supply"],
        caveats=["Potential transport assuming unlimited sand; bulk formulas differ by factor 2-5"],
    )
    (out / "longshore.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    md = _longshore_md(res, a)
    (out / "longshore.md").write_text(md, encoding="utf-8")
    print(md)
    if not a.no_plot:
        _plot_longshore(res, st, out, monthly, a.formula, theme=a.style)
    return 0


def _fmt(v):
    return f"{v / 1000:+.0f}" if abs(v) >= 500 else f"{v / 1000:+.1f}"


def _longshore_md(res, a) -> str:
    inp = res["inputs"]; g = set(res["guessed"])
    tag = lambda k: " (GUESSED)" if k in g else ""    # noqa: E731
    L = [f"# Longshore sediment transport, {res.get('site') or ''}", "",
         f"{res['states_run']} of {res['states']} SWAN sea states; record {res['record'][0][:10]} to "
         f"{res['record'][1][:10]}. Potential transport (unlimited sand). + = towards higher station numbers.", "",
         f"Inputs: D50 {inp['d50_mm']} mm{tag('d50_mm')}, beach slope 1:{1 / inp['beach_slope']:.0f}{tag('beach_slope')}, "
         f"berm height {inp['berm_height_m']} m{tag('berm_height')}, breaker index {inp['gamma_b']}, "
         f"CERC K {inp['K_cerc']}, Kamphuis K {inp['K_kamphuis']}, porosity {inp['porosity']}.", "",
         "| station | normal (deg) | depth (m) | mean Hs (m) | Dc (m) | CERC net | CERC gross | Kamphuis net | Kamphuis gross | Kamphuis +/- | year-to-year sd |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in res["stations"]:
        if s.get("skipped"):
            L.append(f"| {s['name']} | | | | | skipped | | | | | |"); continue
        c, k = s["cerc"], s["kamphuis"]
        L.append(f"| {s['name']} | {s['normal']:.0f} | {s['depth_m']:.1f} | {s['mean_hs']:.2f} | {s['closure_depth_m']:.1f} | "
                 f"{_fmt(c['net'])} | {c['gross'] / 1000:.0f} | {_fmt(k['net'])} | {k['gross'] / 1000:.0f} | "
                 f"{k['positive'] / 1000:.0f} / {k['negative'] / 1000:.0f} | {k['std_annual_net'] / 1000:.0f} |")
    L += ["", "Rates in 1000 m3/yr.", "",
          f"## Shoreline change hotspots (one-line, {res['formula_for_shoreline']}, |rate| >= "
          f"{res['shoreline']['threshold_m_per_yr']} m/yr)", "",
          f"Net drift smoothed over {res['shoreline']['smooth_stations']} stations; segments where the coast turns by more "
          f"than {res['shoreline']['max_turn_deg']:.0f} deg between stations are left out ("
          + (", ".join(d["segment"] for d in res["shoreline"]["segments"] if d["coast_turns"]) or "none") + ").", ""]
    hot = res["shoreline"]["hotspots"]
    if hot:
        L += ["| segment | km | rate (m/yr) | |", "|---|---|---|---|"]
        for h in hot:
            L.append(f"| {h['segment']} | {h['x_mid'] / 1000:.1f} | {h['rate_m_per_yr']:+.1f} | {h['kind']} |")
    else:
        L.append("None above the threshold.")
    L += ["", "Rates assume sand everywhere and no structures between stations; rocky or armoured "
          "stretches cannot erode at these rates, and their downdrift neighbours are then starved."]
    return "\n".join(L) + "\n"


def _plot_longshore(res, st, out: Path, monthly, formula, theme=None):
    from swanagent import style
    plt = style.use(theme)
    sm = res.get("standards_meta") or {}
    base_meta = {
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "extrapolated": sm.get("extrapolated", []),
        "source_footer": "Source: swan-agent coastal impact",
    }
    S = [s for s in res["stations"] if not s.get("skipped")]
    x = np.array([s["chainage_m"] for s in S]) / 1000
    fig, axs = plt.subplots(3, 1, figsize=(9, 9), sharex=True, constrained_layout=True)
    for idx, (key, lab) in enumerate((("cerc", "CERC"), ("kamphuis", "Kamphuis"))):
        col = style.series(idx, theme)
        axs[0].plot(x, [s[key]["net"] / 1000 for s in S], "-o", ms=3, color=col,
                    ls=style.line_style(idx, theme), label=f"{lab} net")
        axs[0].fill_between(x, [s[key]["negative"] / 1000 for s in S], [s[key]["positive"] / 1000 for s in S],
                            color=col, alpha=0.12, label=f"{lab} to each side")
    axs[0].axhline(0, color=style.color("coast", theme), lw=0.6)
    axs[0].set_ylabel("1000 m3/yr\n(+ = to higher stations)"); axs[0].legend(fontsize=7, ncol=2)
    axs[0].set_title("Potential longshore sediment transport", fontsize=10)
    seg = res["shoreline"]["segments"]
    xm = np.array([d["x_mid"] for d in seg]) / 1000; r = np.array([d["rate_m_per_yr"] for d in seg])
    turn = np.array([d.get("coast_turns", False) for d in seg], bool)
    axs[1].bar(xm, r, width=np.diff(x).min() * 0.8 if len(x) > 1 else 0.5,
               color=np.where(turn, style.color("border", theme),
                              np.where(r < 0, style.series(1, theme), style.series(0, theme))))
    if turn.any():
        axs[1].bar([], [], color=style.color("border", theme), label="coast turns sharply: one-line not valid")
        axs[1].legend(fontsize=7)
    th = res["shoreline"]["threshold_m_per_yr"]
    axs[1].axhline(th, color=style.color("reference", theme), lw=0.6, ls="--")
    axs[1].axhline(-th, color=style.color("reference", theme), lw=0.6, ls="--")
    axs[1].set_ylabel(f"shoreline change (m/yr)\n{formula}, + = accretion")
    axs[2].plot(x, [s["mean_hs"] for s in S], "-", color=style.color("muted", theme), label="mean Hs (m)")
    ax2 = axs[2].twinx()
    ax2.plot(x, [s["normal"] for s in S], ":", color=style.series(2, theme), label="coast faces (deg)")
    ax2.set_ylabel("coast faces (deg)", color=style.series(2, theme))
    axs[2].set_ylabel("mean Hs at station (m)"); axs[2].set_xlabel("distance along the coast (km)")
    for s, xx in zip(S, x):
        axs[2].annotate(s["name"], (xx, 0), fontsize=5, rotation=90, xytext=(0, 2), textcoords="offset points")
    style.save(fig, out / "longshore_profile.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "C2",
        "caption": f"Potential longshore sediment transport (CERC & Kamphuis) and one-line shoreline change ({formula}).",
        "units": {"Q": "1000 m3/yr", "rate": "m/yr", "Hs": "m"},
    })

    fig, ax = plt.subplots(figsize=(9, 3.8), constrained_layout=True)
    good = [i for i, s in enumerate(res["stations"]) if not s.get("skipped")]
    M = monthly[good] / 1000
    v = np.nanmax(np.abs(M)) or 1
    im = ax.imshow(M.T, aspect="auto", cmap=style.cmap("difference", theme), norm=style.norm("difference", -v, v),
                   origin="lower", extent=[-0.5, len(good) - 0.5, -0.5, 11.5])
    ax.set_yticks(range(12)); ax.set_yticklabels(MONTHS, fontsize=7)
    ax.set_xticks(range(len(good))); ax.set_xticklabels([res["stations"][i]["name"] for i in good], rotation=90, fontsize=6)
    fig.colorbar(im, ax=ax, label=f"net {formula} (1000 m3/month)")
    ax.set_title("Mean monthly net transport (+ = to higher stations)", fontsize=9)
    style.save(fig, out / "longshore_monthly.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "C3",
        "caption": f"Mean monthly net longshore transport ({formula}) by shore station.",
        "units": {"Q": "1000 m3/month"},
    })

    # map: arrows of net transport, coloured shoreline change
    fig, ax = plt.subplots(figsize=(8, 8), constrained_layout=True)
    lon = np.array([s["lon"] for s in S]); lat = np.array([s["lat"] for s in S])
    byname = {s.name: s for s in st}
    slon = np.array([byname[s["name"]].shore_lon for s in S]); slat = np.array([byname[s["name"]].shore_lat for s in S])
    ax.plot(slon, slat, "-", color=style.color("reference", theme), lw=1)
    qn = np.array([s[formula]["net"] for s in S])
    # along-shore unit vector towards higher stations
    dx = np.gradient(slon) * np.cos(np.radians(np.mean(slat))); dy = np.gradient(slat)
    nrm = np.hypot(dx, dy); dx, dy = dx / nrm, dy / nrm
    qmax = np.nanmax(np.abs(qn)) or 1
    scale = 0.10 * max(np.ptp(slon), np.ptp(slat)) / qmax          # degrees per m3/yr
    U = dx * qn * scale / np.cos(np.radians(lat)); V = dy * qn * scale
    ax.quiver(lon, lat, U, V, angles="xy", scale_units="xy", scale=1, width=0.004,
              color=style.series(0 if formula == "kamphuis" else 1, theme), zorder=4)
    for i in range(len(S)):
        ax.annotate(f"{S[i]['name']}\n{qn[i] / 1000:+.0f}", (lon[i], lat[i]), fontsize=5, xytext=(3, -6),
                    textcoords="offset points")
    rate = r
    smid_lon = 0.5 * (slon[1:] + slon[:-1]); smid_lat = 0.5 * (slat[1:] + slat[:-1])
    tn = np.array([d.get("coast_turns", False) for d in seg], bool)
    v = max(np.nanmax(np.abs(rate[~tn])), th) if (~tn).any() else 1
    sc = ax.scatter(smid_lon[~tn], smid_lat[~tn], c=rate[~tn], cmap=style.cmap("difference", theme),
                    norm=style.norm("difference", -v, v), s=28, zorder=3,
                    edgecolor=style.color("coast", theme), lw=0.3)
    ax.scatter(smid_lon[tn], smid_lat[tn], c=style.color("border", theme), s=18, zorder=3,
               edgecolor=style.color("coast", theme), lw=0.3,
               label="coast turns sharply (not used)")
    ax.legend(fontsize=7, loc="lower left")
    fig.colorbar(sc, ax=ax, shrink=0.7, label="shoreline change (m/yr), + = accretion")
    for h in res["shoreline"]["hotspots"]:
        i = next(k for k, d in enumerate(seg) if d["segment"] == h["segment"])
        ax.annotate(h["kind"][:3], (smid_lon[i], smid_lat[i]), fontsize=6, color=style.color("coast", theme),
                    xytext=(-14, 4), textcoords="offset points")
    ax.set_aspect(1 / np.cos(np.radians(np.mean(slat))))
    ax.set_title(f"Net longshore transport ({formula}, 1000 m3/yr) and one-line shoreline change", fontsize=9)
    style.save(fig, out / "longshore_map.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "C1",
        "caption": f"Net longshore drift vectors ({formula}) and potential shoreline change hotspots.",
        "units": {"Q": "1000 m3/yr", "rate": "m/yr"},
    })


# --------------------------------------------------------------------------- overtopping

def overtopping(a):
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8-sig"))
    base = Path(a.config).resolve().parent
    res = OT.assess_config(cfg, base, legacy=a.legacy)
    (out / "overtopping.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    md = OT.to_markdown(res)
    (out / "overtopping.md").write_text(md, encoding="utf-8")
    print(md)
    if not a.no_plot:
        OT.plot_results(res, out, theme=a.style)
    return 0


def toe(a):
    from swanagent import onshore as ON
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    periods = tuple(float(v) for v in a.periods.replace(",", " ").split())
    res = ON.toe_design_table(
        a.design, a.water_levels, point=a.point, periods=periods, method=a.method,
        toe_depth=a.toe_depth, foreshore_slope=a.foreshore_slope,
        tp_by_period=a.tp, dir_deg=a.dir, datum=a.datum, swl_fixed=a.swl,
    )
    (out / "toe_design.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    lines = [
        f"# Structure-Toe Design Conditions: {res['point']} (datum: {res['datum']})",
        "",
        "| T (yr) | Hm0 (m) | Hm0 at toe (m) | Depth-lim. | Tp (s) | Tm-1,0 (s) | Dir (deg) | SWL (m) | Toe depth h (m) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in res["rows"]:
        dr = f"{r['dir_deg']:.0f}" if r["dir_deg"] is not None else "—"
        ht = f"{r['water_depth_toe']:.2f}" if r["water_depth_toe"] is not None else "—"
        lines.append(
            f"| {r['return_period_yr']:g} | {r['hm0']:.2f} | {r['hm0_toe']:.2f} | "
            f"{'yes' if r['depth_limited'] else 'no'} | {r['tp']:.1f} | {r['tm10']:.1f} | "
            f"{dr} | {r['swl']:+.2f} | {ht} |"
        )
    assumed = res["standards_meta"]["defaulted_inputs"]
    if assumed:
        lines += ["", "Assumed, not given: " + "; ".join(assumed) + "."]
    md = "\n".join(lines) + "\n"
    (out / "toe_design.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def twl_cmd(a):
    import csv
    from swanagent import onshore as ON
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    times, swl, hs, tp = [], [], [], []
    with Path(a.series).open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            times.append(np.datetime64(row["time"][:16], "h"))
            swl.append(float(row["swl"]))
            hs.append(float(row["hs"]))
            tp.append(float(row["tp"]))
    t_arr = np.array(times, dtype="datetime64[h]")
    swl_arr = np.array(swl, dtype=float)
    hs_arr = np.array(hs, dtype=float)
    tp_arr = np.array(tp, dtype=float)
    slr_list = [float(v) for v in a.slr.replace(",", " ").split()] if a.slr else None
    periods = tuple(float(v) for v in a.periods.replace(",", " ").split())
    res = ON.twl_flooding_screening(
        t_arr, swl_arr, hs_arr, tp_arr, beach_slope=a.beach_slope,
        dune_toe=a.dune_toe, crest=a.crest, datum=a.datum, periods=periods,
        slr_offsets=slr_list, hs_depth=a.hs_depth,
    )
    if a.joint and len(t_arr) >= 100:
        res["joint_hs_swl"] = ON.joint_hs_swl(t_arr, hs_arr, swl_arr, periods=periods, datum=a.datum)
    (out / "twl_screening.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    if not a.no_plot:
        OT.plot_twl_timeseries(
            t_arr, swl_arr, hs_arr, tp_arr, a.beach_slope, out / "twl_timeseries.png",
            crest=a.crest, dune_toe=a.dune_toe, datum=a.datum, theme=a.style, hs_depth=a.hs_depth,
        )
    print(f"TWL screening: max {res['summary']['max_twl']:.2f} m {a.datum} (P99 {res['summary']['p99_twl']:.2f} m); wrote {out / 'twl_screening.json'}")
    if a.hs_depth is None:
        print(f"Note: {ON.HS_DEEP_DEFAULT}.")
    return 0


def slr_cmd(a):
    from swanagent import onshore as ON
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    offsets = [float(v) for v in a.slr.replace(",", " ").split()]
    struct = None
    if a.crest is not None and a.structure_type:
        struct = {
            "type": a.structure_type, "crest": a.crest, "slope": a.slope,
            "armour": a.armour, "beta": a.beta, "crest_width": a.crest_width,
        }
    res = ON.slr_scenarios(
        offsets, baseline_hs=a.hs, baseline_tp=a.tp, baseline_swl=a.swl,
        structure=struct, beach_slope=a.beach_slope, dune_toe=a.dune_toe,
        crest=a.crest if struct is None else None, toe_depth=a.toe_depth,
        wl_response_k=a.wl_k, q_limit=a.q_limit, datum=a.datum, hs_depth=a.hs_depth,
    )
    (out / "slr_scenarios.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    lines = [
        f"# Sea-Level Rise Scenarios (datum: {a.datum})",
        "",
        "| Scenario | SLR (m) | SWL (m) | Hs toe (m) | dHs (%) | q design (l/s/m) | Crest raise (m) | Beach TWL (m) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in res["scenarios"]:
        ov = s.get("overtopping") or {}
        bc = s.get("beach") or {}
        qd = f"{ov['q_design_l_s_m']:.2f}" if "q_design_l_s_m" in ov else "—"
        cr = f"{ov['crest_raise_needed_m']:+.2f}" if ov.get("crest_raise_needed_m") is not None else "—"
        tw = f"{bc['twl_m']:.2f}" if "twl_m" in bc else "—"
        lines.append(
            f"| {s['label']} | {s['slr_m']:+.2f} | {s['swl']:+.2f} | {s['hs_toe']:.2f} | "
            f"{s['delta_hs_pct']:+.1f}% | {qd} | {cr} | {tw} |"
        )
    if a.beach_slope is not None and a.hs_depth is None:
        lines += ["", f"Note: {ON.HS_DEEP_DEFAULT}."]
    md = "\n".join(lines) + "\n"
    (out / "slr_scenarios.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def morphology_cmd(a):
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    dc_hall = 2.28 * a.he - 68.5 * (a.he ** 2) / (SD.G * (a.te ** 2))
    dc_birk = 1.75 * a.he - 57.9 * (a.he ** 2) / (SD.G * (a.te ** 2))
    prof = SD.dean_profile(a.d50, dc_hall)
    res = {
        "closure": {
            "He_m": a.he, "Te_s": a.te,
            "Dc_hallermeier_m": round(dc_hall, 3),
            "Dc_birkemeier_m": round(dc_birk, 3),
            "Dc_birkemeier_simple_m": round(1.57 * a.he, 3),
        },
        "dean_profile": prof,
    }
    if a.storm_hs is not None and a.surge is not None:
        res["storm_erosion"] = SD.storm_erosion_kriebel_dean(
            a.storm_hs, a.storm_tp or a.te, a.surge, a.duration_h,
            d50_mm=a.d50, berm_height=a.berm, beach_slope=a.slope,
        )
    (out / "morphology.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    lines = [
        "# Active Profile, Closure Depth & Storm Erosion Screening",
        "",
        f"- **Closure depth** (He={a.he:.2f} m, Te={a.te:.1f} s): Hallermeier **{dc_hall:.2f} m**, "
        f"Birkemeier **{dc_birk:.2f} m** (simple: {1.57 * a.he:.2f} m).",
        f"- **Dean equilibrium profile** (D50={a.d50:g} mm): A = {prof['dean_A']:.4f} m^(1/3), "
        f"active width W* = **{prof['active_width_m']:.0f} m**, mean slope {prof['mean_slope']:.4f}.",
    ]
    if "storm_erosion" in res:
        se = res["storm_erosion"]
        lines.append(
            f"- **Kriebel–Dean (1993) storm erosion screening** (Hs={a.storm_hs:.2f} m, surge={a.surge:.2f} m, "
            f"TD={a.duration_h:g} h): R_max = **{se['r_max_m']:.1f} m** (R_inf = {se['r_inf_m']:.1f} m, "
            f"eroded volume {se['eroded_volume_m3_per_m']:.0f} m3/m). *Empirical screening only; use XBeach for process-based dune erosion.*"
        )
    md = "\n".join(lines) + "\n"
    (out / "morphology.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def main(argv=None):
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stations", help="shore stations and the template with their output points")
    s.add_argument("--template", help="site request (grids, bathymetry) to add the stations to")
    s.add_argument("--nest", help="nest (by name) that gets the station points (default: main grid)")
    s.add_argument("--bathy", help="ESRI ASCII elevation grid (default: the template's)")
    s.add_argument("--box", type=float, nargs=4, metavar=("LON0", "LAT0", "LON1", "LAT1"),
                   help="area whose longest 0 m contour is the coast")
    s.add_argument("--coast", help="shoreline polyline file (lon lat per line) instead of the 0 m contour")
    s.add_argument("--spacing", type=float, default=1000.0, help="m between stations")
    s.add_argument("--depth", type=float, default=10.0, help="reference depth of the stations (m)")
    s.add_argument("--smooth", type=float, default=1500.0, help="m of shoreline smoothing for the normals")
    s.add_argument("--max-distance", type=float, default=4000.0)
    s.add_argument("--min-distance", type=float,
                   help="m from the shoreline at least (default: two cells of the station grid)")
    s.add_argument("--prefix", default="S")
    s.add_argument("--reverse", action="store_true", help="number the stations the other way along the coast")
    s.add_argument("--cartesian", action="store_true", help="grid in metres, not lon/lat")
    s.add_argument("--style", default=None, help="figure style theme name or YAML path")
    s.add_argument("-o", "--out", required=True)
    lo = sub.add_parser("longshore", help="annual longshore transport and shoreline change from the state runs")
    lo.add_argument("runs", help="folder that wave_energy.py offshore wrote (states.json, states.npz)")
    lo.add_argument("--stations", required=True, help="stations.json from the stations step")
    lo.add_argument("--out-runs", help="batch output folder (default RUNS/out)")
    lo.add_argument("--d50", type=float, help="median grain size, mm (default 0.3, guessed)")
    lo.add_argument("--slope", type=float, help="beach slope breaker line to shore, tan (default 0.05, guessed)")
    lo.add_argument("--berm", type=float, help="berm height above MSL, m (default 2, guessed)")
    lo.add_argument("--formula", choices=("kamphuis", "cerc"), default="kamphuis",
                    help="formula behind the shoreline change rates")
    lo.add_argument("--threshold", type=float, default=1.0, help="hotspot threshold, m/yr")
    lo.add_argument("--smooth-q", type=int, default=3, help="running mean of the net drift over N stations")
    lo.add_argument("--max-turn", type=float, default=30.0,
                    help="leave out segments where the coast turns more than this (deg)")
    lo.add_argument("--top", type=int, default=10, help="hotspots listed")
    lo.add_argument("--only", help="comma-separated station names (sandy stretches) to keep")
    lo.add_argument("--reverse-sign", action="store_true", help=argparse.SUPPRESS)
    lo.add_argument("--no-plot", action="store_true")
    lo.add_argument("--style", default=None, help="figure style theme name or YAML path")
    lo.add_argument("-o", "--out", required=True)
    ov = sub.add_parser("overtopping", help="EurOtop run-up and overtopping, Stockdon beach run-up")
    ov.add_argument("config", help="structures YAML (see examples/pelabuhanratu_structures.yaml)")
    ov.add_argument("--legacy", action="store_true",
                    help="use legacy 0.55*h toe cap, 1.8*Hm0 vertical run-up, and Eq. 7.1-only vertical overtopping")
    ov.add_argument("--no-plot", action="store_true")
    ov.add_argument("--style", default=None, help="figure style theme name or YAML path")
    ov.add_argument("-o", "--out", required=True)
    t_p = sub.add_parser("toe", help="structure-toe design table combining design.json and water_levels.json")
    t_p.add_argument("design", help="design.json from design_waves.py nearshore")
    t_p.add_argument("--point", required=True, help="output point name in design.json")
    t_p.add_argument("--water-levels", default=None, help="water_levels.json (optional)")
    t_p.add_argument("--periods", default="1,10,50,100")
    t_p.add_argument("--method", choices=("gpd", "gev"), default="gpd")
    t_p.add_argument("--toe-depth", type=float, default=None, help="seabed depth at toe below datum (m, positive down)")
    t_p.add_argument("--foreshore-slope", type=float, default=None)
    t_p.add_argument("--tp", type=float, default=None, help="override peak period Tp (s)")
    t_p.add_argument("--dir", type=float, default=None, help="dominant wave direction (nautical coming-from, deg)")
    t_p.add_argument("--swl", type=float, default=None, help="fixed SWL (m) if --water-levels not given")
    t_p.add_argument("--datum", default=None)
    t_p.add_argument("-o", "--out", required=True)
    tw_p = sub.add_parser("twl", help="total water level flooding screening & optional joint Hs-SWL analysis")
    tw_p.add_argument("series", help="CSV with columns time,swl,hs,tp")
    tw_p.add_argument("--beach-slope", type=float, required=True, help="foreshore slope tan(beta)")
    tw_p.add_argument("--hs-depth", type=float, default=None,
                      help="water depth (m) where hs applies; run-up then uses its deep-water equivalent (default: hs is deep-water)")
    tw_p.add_argument("--dune-toe", type=float, default=None)
    tw_p.add_argument("--crest", type=float, default=None)
    tw_p.add_argument("--slr", default=None, help="comma-separated user-selected SLR offsets in m (e.g. 0,0.3,0.5,1.0)")
    tw_p.add_argument("--periods", default="1,10,50,100")
    tw_p.add_argument("--datum", default="MSL")
    tw_p.add_argument("--joint", action="store_true", help="also run concurrent Hs-SWL Gaussian copula joint probability")
    tw_p.add_argument("--no-plot", action="store_true")
    tw_p.add_argument("--style", default=None)
    tw_p.add_argument("-o", "--out", required=True)
    sl_p = sub.add_parser("slr", help="evaluate user-selected sea-level rise scenarios on toe Hs, overtopping q, and TWL")
    sl_p.add_argument("--slr", required=True, help="comma-separated user-selected SLR offsets in m (e.g. 0,0.3,0.5,1.0)")
    sl_p.add_argument("--hs", type=float, required=True, help="baseline design Hs (m)")
    sl_p.add_argument("--tp", type=float, required=True, help="baseline design Tp (s)")
    sl_p.add_argument("--swl", type=float, required=True, help="baseline SWL (m above datum)")
    sl_p.add_argument("--structure-type", choices=("rubble_mound", "slope", "vertical"), default=None)
    sl_p.add_argument("--crest", type=float, default=None, help="structure or beach crest elevation (m datum)")
    sl_p.add_argument("--slope", type=float, default=0.5, help="structure front slope tan(alpha)")
    sl_p.add_argument("--armour", default="rock_2_layers_permeable")
    sl_p.add_argument("--beta", type=float, default=0.0, help="wave obliquity (deg)")
    sl_p.add_argument("--crest-width", type=float, default=0.0, help="armour crest width Gc (m)")
    sl_p.add_argument("--beach-slope", type=float, default=None, help="foreshore beach slope tan(beta)")
    sl_p.add_argument("--hs-depth", type=float, default=None,
                      help="water depth (m, at --swl) where --hs applies, for the beach run-up (default: --hs is deep-water)")
    sl_p.add_argument("--dune-toe", type=float, default=None)
    sl_p.add_argument("--toe-depth", type=float, default=None, help="seabed depth at toe below datum (m)")
    sl_p.add_argument("--wl-k", type=float, default=0.0, help="water-level response k from paired MSL/WL runs")
    sl_p.add_argument("--q-limit", type=float, default=1.0, help="tolerable design overtopping limit (l/s/m)")
    sl_p.add_argument("--datum", default="MSL")
    sl_p.add_argument("-o", "--out", required=True)
    mo_p = sub.add_parser("morphology", help="closure depth (Hallermeier/Birkemeier), Dean profile & Kriebel-Dean storm erosion")
    mo_p.add_argument("--d50", type=float, default=SD.GUESS["d50_mm"], help="median grain size D50 in mm (default 0.3)")
    mo_p.add_argument("--he", type=float, required=True, help="Hs exceeded 12 h/yr (m)")
    mo_p.add_argument("--te", type=float, required=True, help="associated period Te (s)")
    mo_p.add_argument("--storm-hs", type=float, default=None, help="storm offshore Hs (m) for Kriebel-Dean erosion")
    mo_p.add_argument("--storm-tp", type=float, default=None, help="storm Tp (s)")
    mo_p.add_argument("--surge", type=float, default=None, help="peak storm surge (m)")
    mo_p.add_argument("--duration-h", type=float, default=18.0, help="storm surge duration (h, default 18)")
    mo_p.add_argument("--berm", type=float, default=SD.GUESS["berm_height"])
    mo_p.add_argument("--slope", type=float, default=SD.GUESS["beach_slope"])
    mo_p.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "stations":
        return stations(a)
    if a.cmd == "longshore":
        return longshore(a)
    if a.cmd == "toe":
        return toe(a)
    if a.cmd == "twl":
        return twl_cmd(a)
    if a.cmd == "slr":
        return slr_cmd(a)
    if a.cmd == "morphology":
        return morphology_cmd(a)
    return overtopping(a)


if __name__ == "__main__":
    sys.exit(main())
