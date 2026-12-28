#!/usr/bin/env python3
"""Design wave heights (1-, 10-, 50-, 100-year Hs) at a site, from a long ERA5 record.

  1. offshore   python -m swanagent.fetch era5-record --bbox ... --start 1979 --end 2025 -o rec/
                scripts/design_waves.py offshore rec/ --lon 106.25 --lat -7.5 \\
                    --template examples/pelabuhanratu_design.yaml -o runs/
     Extreme values at the offshore ERA5 cell, the storm catalogue (every independent storm
     above the 90th percentile, with peak period and direction), and one SWAN request per
     selected storm, plus requests.txt / fetch.sh / report.sh (plain command lines).
  2. SWAN       run the lines of runs/fetch.sh, then `swanagent batch runs/requests.txt -o runs/out`
                on this machine (a few minutes per storm; rerun the same command to resume).
                Optional: push runs/ on a run/<name> branch for the GitHub workflow instead.
  3. nearshore  scripts/design_waves.py nearshore runs/ -o runs/results
     (runs/report.sh holds this line) Storm-peak Hs at every output point from the SWAN
     runs, a transfer fit per point (swanagent.transfer), every catalogue storm pushed
     through it, and GEV + GPD design values with intervals that include the fit scatter.

  2b. water    scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --lon .. --lat ..
     (optional, before step 2) Tide + surge + mean sea level for every storm from the GTSM
     reanalysis (swanagent.gtsm, swanagent.waterlevel): an hourly water level series per
     SWAN request (water_level: {series}), the storm-peak level in the catalogue (column wl)
     and tide levels and extreme still water levels in runs/results. The nearshore step then
     adds a water level term to the transfer.

All return periods are mean times between exceedances (see swanagent.extremes).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import extremes as EV          # noqa: E402
from swanagent import transfer as TR          # noqa: E402
from swanagent.names import file_tag          # noqa: E402

PERIODS = (1, 2, 5, 10, 25, 50, 100)
BEFORE_H, AFTER_H = 36, 12


# --------------------------------------------------------------------------- offshore

def load_record(folder, lon, lat, var="hs"):
    files = sorted(Path(folder).glob("era5_*.npz"))
    if not files:
        raise SystemExit(f"no era5_<year>.npz in {folder}")
    t, x = [], []
    for f in files:
        d = np.load(f)
        la, lo = d["lat"], d["lon"]
        if not t:
            # nearest cell that has data
            cand = sorted(((abs(a - lat) + abs(b - lon), i, j) for i, a in enumerate(la) for j, b in enumerate(lo)))
            for _, i, j in cand:
                if np.isfinite(d[var][:, i, j]).mean() > 0.9:
                    cell = (i, j, float(la[i]), float(lo[j]))
                    break
        t.append(d["time"]); x.append(d[var][:, cell[0], cell[1]])
    return np.concatenate(t).astype("datetime64[h]"), np.concatenate(x).astype(float), cell


def template_bbox_gmrt(tmpl: dict, bbox: str | None, gmrt: str | None) -> tuple[str, str]:
    """Fetch box and GMRT file name: given values win, else taken from the template (its
    lon/lat domain and its bathymetry esri file), so a new site never inherits another's box."""
    if not bbox:
        dom = tmpl.get("domain") or {}
        if tmpl.get("coordinates") != "spherical" or "origin" not in dom or "length" not in dom:
            raise SystemExit("--bbox LON0 LAT0 LON1 LAT1 is needed (the template has no lon/lat domain)")
        (x0, y0), (lx, ly) = dom["origin"], dom["length"]
        bbox = f"{x0:g} {y0:g} {x0 + lx:g} {y0 + ly:g}"
    if gmrt is None:
        b = tmpl.get("bathymetry") or {}
        e = b.get("esri") if isinstance(b, dict) else None
        e = e.get("path") if isinstance(e, dict) else e
        gmrt = Path(str(e)).name if e else ""
    return bbox, gmrt


def existing_bathymetry(tmpl: dict, tmpl_dir: Path, out: Path, name: str) -> Path | None:
    """The depth grid the storm requests will read, if it is already on disk: the template's
    bathymetry esri path seen from the template's folder and from the output folder (the
    requests are written there with the same relative path), and data/<name>."""
    b = tmpl.get("bathymetry") or {}
    e = b.get("esri") if isinstance(b, dict) else None
    e = e.get("path") if isinstance(e, dict) else e
    cand = [Path("data") / Path(name).name]
    if e:
        e = Path(str(e))
        cand = ([e] if e.is_absolute() else [tmpl_dir / e, out / e]) + cand
    for c in cand:
        if c.is_file():
            return c
    return None


def offshore(a):
    out = Path(a.out); res_dir = out / "results"; res_dir.mkdir(parents=True, exist_ok=True)
    t, hs, (ci, cj, clat, clon) = load_record(a.record, a.lon, a.lat)
    print(f"ERA5 cell {clat:.2f}N {clon:.2f}E: {len(t)} hours {str(t[0])[:10]} to {str(t[-1])[:10]}")
    res = EV.analyse(t, hs, PERIODS, rate=a.rate, n_boot=a.boot)
    txt = EV.to_text(res)
    print(txt)
    EV.return_level_plot(res, res_dir / "offshore_return_levels.png",
                         title=f"ERA5 Hs at {clat:.2f}, {clon:.2f} ({str(t[0])[:4]}-{str(t[-1])[:4]}): offshore design waves")
    # storm catalogue: every independent storm above the 90th percentile
    base = float(np.nanpercentile(hs, 90))
    pk = EV.storm_peaks(t, hs, base, a.gap)
    from swanagent.fetch import era5_record
    side = Path(a.record) / "peaks_tp_dir.npz"
    if not side.exists() or len(np.load(side)["time"]) != len(pk) or np.any(np.load(side)["time"] != t[pk]):
        era5_record([clon, clat, clon, clat], None, None, side,
                    variables=("tp", "dir", "u10", "v10"), hours=t[pk])
    sd = np.load(side)
    tp, dr = sd["tp"][:, 0, 0].astype(float), sd["dir"][:, 0, 0].astype(float)
    wind = np.hypot(sd["u10"][:, 0, 0], sd["v10"][:, 0, 0]).astype(float)
    if a.dir_bins:
        bins = np.array([float(v) for v in a.dir_bins.replace(",", " ").split()])
        bins_src = "given (--dir-bins)"
    else:
        bins = TR.direction_bins(dr, a.n_bins)
        bins_src = f"{a.n_bins} bins of about equal storm count from this record"
    sel = TR.select_storms(hs[pk], tp, dr, a.n_top, a.n_dir, a.n_mid, dir_bins=bins)
    print(f"direction bins {', '.join(f'{v % 360:g}' for v in bins)} deg ({bins_src})")
    tmpl = yaml.safe_load(open(a.template, encoding="utf-8-sig"))
    tmpl_dir = Path(a.template).resolve().parent
    a.bbox, a.gmrt = template_bbox_gmrt(tmpl, a.bbox, a.gmrt)
    # plain command lines (no shell variables), so they run as they are in PowerShell, cmd or bash
    reqs, fetch = [], ["# ERA5 for every storm window (into data/, which the requests read as ../data)"]
    if a.gmrt:
        have = existing_bathymetry(tmpl, tmpl_dir, out, a.gmrt)
        if have:
            # never replace a depth grid that is already there (it may be BATNAS, a survey or an edit)
            print(f"bathymetry {have} exists: fetch.sh will not download GMRT over it")
            fetch.append(f"# depth grid {have.as_posix()} exists, so GMRT is not fetched over it. To use GMRT instead:")
            fetch.append(f"# python -m swanagent.fetch gmrt --bbox {a.bbox} -o data/gmrt_{Path(a.gmrt).stem}.asc"
                         " (then point the template's bathymetry at that file)")
        else:
            fetch.append(f"python -m swanagent.fetch gmrt --bbox {a.bbox} -o data/{Path(a.gmrt).name}")
    rows = []
    for k, i in enumerate(pk):
        name = f"s{str(t[i])[:13].replace('-', '').replace('T', '')}"       # sYYYYMMDDHH
        chosen = k in set(sel.tolist())
        rows.append({"storm": name, "time": str(t[i]) + ":00", "hs": round(hs[i], 3), "tp": round(tp[k], 2),
                     "dir": round(dr[k], 1), "wind": round(wind[k], 1), "swan": int(chosen)})
        if not chosen:
            continue
        t0, t1 = t[i] - np.timedelta64(BEFORE_H, "h"), t[i] + np.timedelta64(AFTER_H, "h")
        r = json.loads(json.dumps(tmpl, default=str))
        r["name"] = name[:16]
        r["title"] = f"{tmpl.get('title', 'storm')} {str(t[i])[:13]} UTC, ERA5 Hs {hs[i]:.2f} m"
        r["time"]["start"], r["time"]["end"] = str(t0) + ":00", str(t1) + ":00"
        nc = f"../data/era5_{name}.nc"
        r["wind"]["era5"] = nc
        r["waves"]["era5"] = nc
        f = out / f"{name}.yaml"
        f.write_text(f"# storm {k}: ERA5 offshore peak {str(t[i])[:13]} UTC, Hs {hs[i]:.2f} m, "
                     f"Tp {tp[k]:.1f} s, dir {dr[k]:.0f}\n" + yaml.safe_dump(r, sort_keys=False), encoding="utf-8")
        reqs.append(f"{out.as_posix()}/{name}.yaml")
        fetch.append(f"python -m swanagent.fetch era5 --bbox {a.bbox} --start {t0} --end {t1} -o data/era5_{name}.nc")
    with open(out / "storm_catalogue.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    (out / "requests.txt").write_text("# one SWAN job per selected storm\n" + "\n".join(reqs) + "\n", encoding="utf-8")
    (out / "fetch.sh").write_text("\n".join(fetch) + "\n", encoding="utf-8")
    (out / "report.sh").write_text("# design values at the nearshore points from the storm runs\n"
                                   "pip install -q scipy\n"
                                   f"python scripts/design_waves.py nearshore {out.as_posix()} -o {out.as_posix()}/results\n", encoding="utf-8")
    from swanagent.standards import ev_flags, standards_meta
    meta = {"era5_cell": {"lat": clat, "lon": clon}, "record": [str(t[0]), str(t[-1])],
            "years": EV.record_years(t, hs), "base_threshold": base, "min_gap_h": a.gap,
            "storms": len(pk), "selected": len(sel), "dir_bins": [float(v) for v in bins], "dir_bins_source": bins_src, "window_h": [BEFORE_H, AFTER_H],
            "offshore": {k: res[k].to_dict() for k in ("gev", "gpd")}, "stability": res["stability"],
            "standards_meta": standards_meta(
                workflow="offshore_extremes",
                extrapolated=ev_flags({k: res[k] for k in ("gev", "gpd")}, "offshore "),
                standards=["ISO 19901-1:2015 Cl. 5.5-5.7 & 8", "DNVGL-RP-C205 (2017) Sec. 3.6.2 & 3.7",
                           "BS 6349-1-1:2013 Cl. 10", "USACE EM 1110-2-1100 Part II Ch. II-8"],
                not_assessed=["environmental_contours", "directional_sector_extremes", "climate_trend"],
                caveats=["ERA5 assumed unbiased offshore; return periods > 2-3x record length are extrapolation"],
            )}
    (res_dir / "offshore.json").write_text(json.dumps(meta, indent=1, default=float), encoding="utf-8")
    (res_dir / "offshore.txt").write_text(txt + "\n", encoding="utf-8")
    print(f"{len(pk)} storms above {base:.2f} m; {len(sel)} selected for SWAN -> {out}/requests.txt")
    return 0


# --------------------------------------------------------------------------- nearshore

def _peaks_from_outcome(o: dict) -> dict:
    """{point: (peak Hs, period, dir)} over all tables of a run and its nests."""
    got = {}
    for tab in o.get("summary") or []:
        if tab.get("kind") != "points":
            continue
        for row in tab.get("rows", []):
            p = row.get("peak") or {}
            if p.get("hs") is not None and row["name"] not in got:
                got[row["name"]] = (p["hs"], p.get("period"), p.get("direction"))
    for n in o.get("nests") or []:
        for k, v in _peaks_from_outcome(n).items():
            got[k] = v                     # the finer grid wins for points on both
    return got


def _load_sim(runs, cat):
    sim = {}
    for r in cat:
        if r["swan"] != "1":
            continue
        f = runs / "out" / r["storm"] / "outcome.json"
        if not f.exists():
            print(f"missing run {r['storm']} in {runs}"); continue
        o = json.loads(f.read_text(encoding="utf-8"))
        if o.get("status") not in ("PASS", "WARN"):
            print(f"run {r['storm']} in {runs}: status {o.get('status')}, skipped"); continue
        sim[r["storm"]] = _peaks_from_outcome(o)
    return sim


def nearshore(a):
    runs = Path(a.runs); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cat = list(csv.DictReader(open(runs / "storm_catalogue.csv", encoding="utf-8")))
    t = np.array([np.datetime64(r["time"][:13], "h") for r in cat])
    hs, tp, dr = (np.array([float(r[k]) for r in cat]) for k in ("hs", "tp", "dir"))
    meta = json.loads((out / "offshore.json").read_text(encoding="utf-8")) if (out / "offshore.json").exists() else {}
    years = meta.get("years") or (t[-1] - t[0]).astype(float) / 8766.0
    sim = _load_sim(runs, cat)
    sim_msl = _load_sim(Path(a.msl_runs), cat) if a.msl_runs else {}
    if not sim:
        raise SystemExit("no finished storm runs")
    points = sorted({p for v in sim.values() for p in v}, key=lambda p: list(next(iter(sim.values()))).index(p)
                    if p in next(iter(sim.values())) else 99)
    idx = {r["storm"]: i for i, r in enumerate(cat)}
    has_wl = "wl" in cat[0] and all(r.get("wl") not in (None, "") for r in cat)
    wl = np.array([float(r["wl"]) for r in cat]) if has_wl else None
    # the level the SWAN runs saw (column wl_swan, e.g. tide only) if it differs from the
    # storm's full level (wl): the fit learns the response, the record carries the full level
    wl_fit = np.array([float(r.get("wl_swan") or r["wl"]) for r in cat]) if has_wl else None
    wl_meta = json.loads((out / "water_levels.json").read_text(encoding="utf-8")) if (out / "water_levels.json").exists() else {}
    # what-if water levels for every storm (transfer with a wl term only)
    scen = {}
    if has_wl:
        scen["wl0"] = ("all storms at 0 m (mean sea level, as the earlier runs)", 0.0)
        if wl_meta.get("tide_levels"):
            scen["mhws"] = (f"all storms at MHWS {wl_meta['tide_levels']['MHWS']:+.2f} m",
                            float(wl_meta["tide_levels"]["MHWS"]))
    table, fits, design, extra, checks = [], {}, {}, {}, {}
    off100 = None
    if "offshore" in meta:
        lv = [max((r["level"] for r in meta["offshore"][k]["return_levels"] if r["T"] == 100), default=None)
              for k in ("gev", "gpd")]
        off100 = max([v for v in lv if v is not None], default=None)
    for p in points:
        names = [s for s in sim if p in sim[s]]
        ii = np.array([idx[s] for s in names])
        near = np.array([sim[s][p][0] for s in names])
        if sim_msl and has_wl:
            # transfer from the mean-sea-level runs, water level response from the paired runs
            nm = [s for s in sim_msl if p in sim_msl[s]]
            jm = np.array([idx[s] for s in nm])
            base = TR.fit_transfer(p, hs[jm], tp[jm], dr[jm], np.array([sim_msl[s][p][0] for s in nm]))
            pr = [s for s in names if s in sim_msl and p in sim_msl[s]]
            tr = TR.level_response(base, wl_fit[[idx[s] for s in pr]], [sim[s][p][0] for s in pr],
                                   [sim_msl[s][p][0] for s in pr])
        else:
            tr = TR.fit_transfer(p, hs[ii], tp[ii], dr[ii], near, wl=None if wl is None else wl_fit[ii])
        fits[p] = tr
        pred = tr.predict(hs, tp, dr, wl)
        # storm peaks pushed through the transfer, with its scatter (see transfer.nearshore_extremes)
        res = TR.nearshore_extremes(t, pred, tr.sigma, years, PERIODS, rate=a.rate, n_boot=a.boot)
        gev, gpd = res["gev"], res["gpd"]
        design[p] = res
        # does the storm sample cover the storms that set the design values? (transfer.check_transfer)
        chk = TR.check_transfer(p, hs[ii], tp[ii], dr[ii], near, hs, tp, dr, pred,
                                design100=max(gev.level(100), gpd.level(100)), offshore100=off100)
        checks[p] = chk
        for msg in chk["warnings"]:
            print(f"WARNING {p}: {msg}")
        for key, (_, z) in scen.items():
            r2 = TR.nearshore_extremes(t, tr.predict(hs, tp, dr, np.full_like(hs, z)), tr.sigma, years, PERIODS,
                                       rate=a.rate, n_boot=max(100, a.boot // 5))
            extra.setdefault(key, {})[p] = r2
        safe = file_tag(p)
        EV.return_level_plot(res, out / f"return_levels_{safe}.png",
                             title=f"{p}: Hs design values (ERA5 storms {meta.get('record', ['', ''])[0][:4]}-"
                                   f"{meta.get('record', ['', ''])[1][:4]} through SWAN, transfer scatter "
                                   f"{100 * (np.exp(tr.sigma) - 1):.0f}%"
                                   + (", with tide + surge)" if has_wl else ")"),
                             sample_labels=("annual maxima of transfer predictions (no scatter)",
                                            "storm peaks, transfer predictions (no scatter)"),
                             ref_lines=[(float(near.max()), f"largest SWAN storm peak ({names[int(np.argmax(near))][1:9]})")])
        for T in (1, 10, 50, 100):
            row = {"point": p, "T": T,
                   "gev": gev.level(T), "gev_lo": float(np.interp(T, gev.periods, gev.lower)),
                   "gev_hi": float(np.interp(T, gev.periods, gev.upper)),
                   "gpd": gpd.level(T), "gpd_lo": float(np.interp(T, gpd.periods, gpd.lower)),
                   "gpd_hi": float(np.interp(T, gpd.periods, gpd.upper))}
            for key in scen:
                row[f"gev_{key}"] = extra[key][p]["gev"].level(T)
                row[f"gpd_{key}"] = extra[key][p]["gpd"].level(T)
            table.append(row)
    if sim_msl and has_wl:
        _transfer_plot({p: f.base for p, f in fits.items()}, sim_msl, idx, hs, tp, dr, out / "transfer_fit.png")
        _level_plot(fits, sim, sim_msl, idx, wl_fit, out / "water_level_response.png")
    else:
        _transfer_plot(fits, sim, idx, hs, tp, dr, out / "transfer_fit.png", wl_fit)
    with open(out / "design_hs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(table[0])); w.writeheader()
        w.writerows([{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in table])
    lines = [f"Design Hs (m) from {len(sim)} SWAN storm runs and {len(cat)} ERA5 storms over {years:.1f} years"
             + (", each storm with its tide + surge still water level (GTSM)." if has_wl else ", at mean sea level."),
             "Return period = mean time between exceedances. Intervals: 90% bootstrap, incl. transfer scatter.",
             ""]
    warned = {p: c for p, c in checks.items() if c["warnings"]}
    if warned:
        lines += ["## Warnings", "",
                  "The storm sample does not cover the storms that set the design values at "
                  + ", ".join(warned) + ". Points marked IMPLAUSIBLE must not be used.", ""]
        lines += [f"- {p}: {m}" for p, c in warned.items() for m in c["warnings"]]
        lines.append("")
    lines += ["| point | T (yr) | GEV (annual max) | 90% | GPD (peaks) | 90% |", "|---|---|---|---|---|---|"]
    for r in table:
        mark = " (IMPLAUSIBLE)" if checks[r["point"]]["implausible"] else (" (check)" if r["point"] in warned else "")
        lines.append(f"| {r['point']}{mark} | {r['T']} | {r['gev']:.2f} | {r['gev_lo']:.2f}-{r['gev_hi']:.2f} | "
                     f"{r['gpd']:.2f} | {r['gpd_lo']:.2f}-{r['gpd_hi']:.2f} |")
    if scen:
        lines += ["", "Same transfer, every storm at one fixed water level (central values, m):", "",
                  "| point | T (yr) | with tide + surge GEV / GPD | " + " | ".join(f"{d} GEV / GPD" for d, _ in scen.values()) + " |",
                  "|---|---|---|" + "---|" * len(scen)]
        for r in table:
            if r["T"] in (10, 100):
                lines.append(f"| {r['point']} | {r['T']} | {r['gev']:.2f} / {r['gpd']:.2f} | "
                             + " | ".join(f"{r['gev_' + k]:.2f} / {r['gpd_' + k]:.2f}" for k in scen) + " |")
    if a.baseline:
        base = json.loads(Path(a.baseline).read_text(encoding="utf-8"))["points"]
        lines += ["", f"Change against the earlier mean-sea-level runs ({Path(a.baseline).as_posix()}), 100-year Hs:", "",
                  "| point | before GEV / GPD | now GEV / GPD | change |", "|---|---|---|---|"]
        for p in points:
            if p not in base:
                continue
            b = [float(np.interp(100, [x["T"] for x in base[p][k]["return_levels"]],
                                 [x["level"] for x in base[p][k]["return_levels"]])) for k in ("gev", "gpd")]
            n = [design[p][k].level(100) for k in ("gev", "gpd")]
            ch = [100 * (n[i] / b[i] - 1) for i in range(2)]
            lines.append(f"| {p} | {b[0]:.2f} / {b[1]:.2f} | {n[0]:.2f} / {n[1]:.2f} | {ch[0]:+.0f}% / {ch[1]:+.0f}% |")
    lines += ["", "Transfer fits (log Hs_near = a + b log Hs_off + c log Tp + d cos dir + e sin dir"
              + ((" from the mean-sea-level runs, times exp(k wl) from the paired runs" if sim_msl else " + f wl")
                 if has_wl else "") + "):",
              "| point | storms | terms | R2 | leave-one-out scatter | offshore Hs range |"
              + (" Hs change per +0.5 m water level |" if has_wl else ""), "|---|---|---|---|---|---|" + ("---|" if has_wl else "")]
    for p, tr in fits.items():
        lines.append(f"| {p} | {tr.n} | {'+'.join(tr.terms)} | {tr.r2:.2f} | {100 * (np.exp(tr.sigma) - 1):.0f}% | "
                     f"{tr.hs_range[0]:.1f}-{tr.hs_range[1]:.1f} m |" + (f" {tr.wl_effect():+.1f}% (+-{tr.wl_effect_se():.1f}) |" if has_wl else ""))
    if "offshore" in meta:
        lines += ["", "Offshore ERA5 cell (same method, no transfer):"]
        for k in ("gev", "gpd"):
            lv = {r["T"]: r for r in meta["offshore"][k]["return_levels"]}
            lines.append(f"- {meta['offshore'][k]['method']}: " + ", ".join(
                f"{T:g} yr {lv[T]['level']:.2f} m ({lv[T]['lower']:.2f}-{lv[T]['upper']:.2f})" for T in (1, 10, 50, 100)))
    (out / "design_hs.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    from swanagent.standards import ev_flags, standards_meta
    design_not_assessed = ["environmental_contours", "wave_setup", "ambient_currents"]
    if not has_wl:
        design_not_assessed.append("tide_and_surge")
    (out / "design.json").write_text(json.dumps({"points": {p: {k: v.to_dict() for k, v in r.items()} for p, r in design.items()},
                                                 "water_level": "tide + surge (GTSM) per storm" if has_wl else "mean sea level",
                                                 "fixed_level": {k: {"label": scen[k][0], "level": scen[k][1],
                                                                     "points": {p: {m: v.to_dict() for m, v in r.items()}
                                                                                for p, r in extra[k].items()}} for k in scen},
                                                 "transfer": {p: tr.to_dict() for p, tr in fits.items()},
                                                 "storm_peaks_swan": sim,
                                                 "coverage": checks,
                                                 "warnings": {p: c["warnings"] for p, c in warned.items()},
                                                 "standards_meta": standards_meta(
                                                     workflow="nearshore_design_waves",
                                                     extrapolated=[x for p, r in design.items()
                                                                   for x in ev_flags(r, f"{p} ")]
                                                     + [f"{p} transfer: {m}" for p, c in warned.items() for m in c["warnings"]],
                                                     standards=["ISO 19901-1:2015 Cl. 5.7 & 8", "DNVGL-RP-C205 (2017) Sec. 3.4 & 3.7",
                                                                "BS 6349-1-1:2013 Cl. 10", "SE Dirjen SDA 11/SE/D/2021"],
                                                     datum="as water_levels.json (GTSM MSL 1986-2005 when a GTSM station was used)" if has_wl else "bathymetry MSL",
                                                     not_assessed=design_not_assessed,
                                                     caveats=["Regression transfer with noisy-replicate scatter; climate stationarity assumed"],
                                                 )}, indent=1, default=float), encoding="utf-8")
    print("\n".join(lines))
    return 0


# --------------------------------------------------------------------------- water levels

def water_levels(a):
    from swanagent import waterlevel as WL
    runs = Path(a.runs); res_dir = runs / "results"; res_dir.mkdir(parents=True, exist_ok=True)
    cat_f = runs / "storm_catalogue.csv"
    cat = list(csv.DictReader(open(cat_f, encoding="utf-8")))
    ts = WL.tide_from_grid(a.tide_nc, a.lon, a.lat) if a.tide_nc else None
    sl = WL.StormLevels(a.gtsm, a.lon, a.lat, tide_series=ts)
    chk = sl.check()
    # every catalogue storm: the highest still water level near its offshore peak
    for r in cat:
        if a.keep_swan_level and r["swan"] == "1" and r.get("wl") not in (None, "") and not r.get("wl_swan"):
            r["wl_swan"] = r["wl"]                    # the level the SWAN runs already used
        r.update({k: (round(v, 3) if isinstance(v, float) else v)
                  for k, v in sl.at_storm(r["time"][:13], a.half_window).items()})
    if any(r.get("wl_swan") for r in cat):
        for r in cat:
            r.setdefault("wl_swan", "")
    with open(cat_f, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(cat[0])); w.writeheader(); w.writerows(cat)
    # SWAN requests: hourly water level series over the run window
    n_req, srcs = 0, {}
    for r in cat:
        f = runs / f"{r['storm']}.yaml"
        if r["swan"] != "1" or not f.exists() or a.keep_swan_level:
            continue
        text = f.read_text(encoding="utf-8")
        head = "".join(l for l in text.splitlines(True) if l.startswith("#"))
        req = yaml.safe_load(text)
        t0 = np.datetime64(str(req["time"]["start"])[:13], "h") - np.timedelta64(1, "h")
        t1 = np.datetime64(str(req["time"]["end"])[:13], "h") + np.timedelta64(1, "h")
        hrs, lvl, parts = sl.series(t0, t1)
        WL.write_series(runs / "wl" / f"{r['storm']}.csv", hrs, lvl)
        srcs[r["storm"]] = parts["source"]
        req["water_level"] = {"series": f"wl/{r['storm']}.csv"}
        keys = list(req)                                   # keep water_level next to bathymetry
        if "bathymetry" in keys:
            req = {k: req[k] for k in keys[:keys.index("bathymetry") + 1] + ["water_level"] +
                   [k for k in keys[keys.index("bathymetry") + 1:] if k != "water_level"]}
        f.write_text(head + yaml.safe_dump(req, sort_keys=False), encoding="utf-8")
        n_req += 1
    # tide levels, uniformity over the box, extreme still water levels
    lv = WL.tide_levels(sl.model, msl=sl.msl(2024))
    wl_all = np.array([float(r["wl"]) for r in cat])
    sw = np.array([float(r["wl"]) for r in cat if r["swan"] == "1"])
    peak_hours = [np.datetime64(r["wl_time"][:13], "h") for r in cat if r["swan"] == "1"]
    spread = WL.station_spread(a.gtsm, peak_hours, sl.station["station"]) if sl.station else {}
    far = [v for v in spread.values() if np.isfinite(v["max_diff"])]
    swl = None
    if sl.td is not None:
        swl = EV.analyse(sl.td.astype("datetime64[h]"), sl.total_dmax, PERIODS, rate=a.rate, n_boot=a.boot)
        EV.return_level_plot(swl, res_dir / "still_water_level_return_levels.png", label="still water level",
                             title=f"GTSM total water level (tide + surge + MSL) at {sl.station['lon']:.2f}E "
                                   f"{sl.station['lat']:.2f}N, daily maxima {str(sl.td[0])[:4]}-{str(sl.td[-1])[:4]}")
    amp = sl.model.amplitudes()
    top = sorted(amp, key=amp.get, reverse=True)[:6]
    lines = [(f"Still water level for the design storms (GTSM reanalysis v3, station {sl.station['station']} at "
              f"{sl.station['lon']:.3f}E {sl.station['lat']:.3f}N, {sl.station['km']:.1f} km from the port point)."
              if sl.station else "Water level for the design storms: astronomical tide only (no GTSM surge or sea level)."),
             "Levels in m relative to mean sea level 1986-2005 (the GTSM datum; the bathymetry is referred to MSL).", "",
             f"Harmonic fit to {sl.tide_source}: residual {sl.model.rms * 100:.1f} cm "
             f"RMS of a {sl.model.std * 100:.0f} cm (standard deviation) tide. Largest constituents: "
             + ", ".join(f"{k} {amp[k] * 100:.0f} cm" for k in top)
             + f"; form factor {lv['form_factor']:.2f} (0.25-1.5 = mixed, mainly semidiurnal).", "",
             "| level | m |", "|---|---|"] + [f"| {k} | {lv[k]:+.2f} |" for k in ("HAT", "MHWS", "MHWN", "MSL", "MLWN", "MLWS", "LAT")]
    lines += ["", f"(MSL here = the GTSM mean sea level of 2024, {sl.msl(2024):+.2f} m; 1980s about {sl.msl(1985):+.2f} m.)", "",
              f"Storm-peak still water level (highest within +-{a.half_window} h of the offshore peak):",
              f"- all {len(cat)} catalogue storms: median {np.median(wl_all):+.2f} m, 10-90% "
              f"{np.percentile(wl_all, 10):+.2f} to {np.percentile(wl_all, 90):+.2f} m, max {wl_all.max():+.2f} m",
              f"- the {len(sw)} SWAN storms: median {np.median(sw):+.2f} m, range {sw.min():+.2f} to {sw.max():+.2f} m",
              f"- surge part of the catalogue storms: median {np.median([float(r['wl_surge']) for r in cat]) * 100:.0f} cm, "
              f"max {max(float(r['wl_surge']) for r in cat) * 100:.0f} cm",
              f"- sources: " + ", ".join(f"{k} {sum(1 for r in cat if r['wl_src'] == k)}" for k in sorted({r['wl_src'] for r in cat}))]
    if chk:
        lines += ["", f"Check of the reconstruction (harmonic tide + yearly MSL + daily-max surge) against GTSM hourly "
                  f"total water level, {chk['hours']} hours: bias {chk['bias'] * 100:+.0f} cm, RMS {chk['rms'] * 100:.0f} cm; "
                  f"daily highest level bias {chk['daily_max_bias'] * 100:+.0f} cm, RMS {chk['daily_max_rms'] * 100:.0f} cm."]
    if far:
        worst = max(far, key=lambda v: v["max_diff"])
        lines += ["", f"Uniform level over the grids: at the SWAN storm peaks the {len(far)} GTSM stations in the box differ "
                  f"from the port station by at most {worst['max_diff'] * 100:.0f} cm (at {worst['lon']:.2f}E {worst['lat']:.2f}N); "
                  f"median of the station maxima {np.median([v['max_diff'] for v in far]) * 100:.0f} cm."]
    if swl is not None:
        lines += ["", "Extreme still water level (annual maxima of GTSM daily maxima, includes the sea-level trend):", "",
                  "| T (yr) | GEV | 90% | GPD | 90% |", "|---|---|---|---|---|"]
        for T in (1, 10, 50, 100):
            g, p = swl["gev"], swl["gpd"]
            lines.append(f"| {T} | {g.level(T):+.2f} | {np.interp(T, g.periods, g.lower):+.2f} to {np.interp(T, g.periods, g.upper):+.2f} | "
                         f"{p.level(T):+.2f} | {np.interp(T, p.periods, p.lower):+.2f} to {np.interp(T, p.periods, p.upper):+.2f} |")
    lines += ["", f"{n_req} SWAN requests got water_level: {{series: wl/<storm>.csv}} ("
              + ", ".join(f"{k} {list(srcs.values()).count(k)}" for k in sorted(set(srcs.values()))) + ")."]
    (res_dir / "water_levels.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    from swanagent.standards import ev_flags, standards_meta
    (res_dir / "water_levels.json").write_text(json.dumps(
        {"station": sl.station, "tide_source": sl.tide_source, "check": chk, "tide_levels": lv, "constituents": amp, "fit_rms": sl.model.rms,
         "msl_year": sl.msl_year, "half_window_h": a.half_window, "spread": spread,
         "still_water_level": {k: swl[k].to_dict() for k in ("gev", "gpd")} if swl else None,
         "requests": srcs,
         "standards_meta": standards_meta(
             workflow="water_levels",
             extrapolated=ev_flags({k: swl[k] for k in ("gev", "gpd")}, "still water level ") if swl else [],
             standards=["ISO 19901-1:2015 Cl. 6", "DNVGL-RP-C205 (2017) Sec. 4.2", "BS 6349-1-1:2013 Cl. 8",
                        "USACE EM 1110-2-1100 Part II Ch. II-5", "SE Dirjen SDA 11/SE/D/2021"],
             datum="GTSM MSL 1986-2005" if sl.station else "STOFS MSL",
             not_assessed=["in_situ_tide_gauge", "wave_setup", "harbour_seiche", "sea_level_rise"],
             caveats=["Harmonic tide fitted to STOFS htp; GTSM reanalysis used for surge and historical MSL"],
         )}, indent=1, default=float), encoding="utf-8")
    print("\n".join(lines))
    return 0


def _level_plot(fits, sim, sim_msl, idx, wl, path, theme=None):
    """Storm-peak Hs with the water level over Hs at mean sea level, against the level."""
    from swanagent import style
    plt = style.use(theme)
    n = len(fits)
    cols = min(4, n); rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(3.4 * cols, 3.0 * rows), squeeze=False,
                            layout="constrained", sharex=True)
    for ax, (p, tr) in zip(axs.flat, fits.items()):
        pr = [s for s in sim if p in sim[s] and s in sim_msl and p in sim_msl[s]]
        x = np.array([wl[idx[s]] for s in pr])
        y = np.array([100 * (sim[s][p][0] / sim_msl[s][p][0] - 1) for s in pr])
        ax.axhline(0, color=style.color("reference", theme), lw=0.8)
        ax.scatter(x, y, s=12, color=style.series(0, theme))
        xx = np.linspace(min(x.min(), 0), max(x.max(), 0.9), 20)
        ax.plot(xx, 100 * (np.exp(tr.k * xx) - 1), color=style.series(1, theme), lw=1.2,
                label=f"{tr.wl_effect():+.1f}% per +0.5 m")
        ax.set_title(p, fontsize=8); ax.legend(fontsize=7, loc="upper left")
        ax.set_xlabel("storm-peak water level (m)", fontsize=8); ax.set_ylabel("Hs change vs MSL run (%)", fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in list(axs.flat)[n:]:
        ax.axis("off")
    fig.suptitle("Storm-peak Hs: run with the tide against the same storm at mean sea level", fontsize=9)
    style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "B10",
        "caption": "Storm-peak Hs change with water level compared against MSL runs.",
        "units": {"wl": "m", "dHs": "%"},
        "source_footer": "Source: swan-agent design waves",
    })


def _transfer_plot(fits, sim, idx, hs, tp, dr, path, wl=None, theme=None):
    from swanagent import style
    plt = style.use(theme)
    n = len(fits)
    cols = min(4, n); rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(3.4 * cols, 3.3 * rows), squeeze=False,
                            layout="constrained")
    for ax, (p, tr) in zip(axs.flat, fits.items()):
        names = [s for s in sim if p in sim[s]]
        ii = np.array([idx[s] for s in names])
        obs = np.array([sim[s][p][0] for s in names])
        pr = tr.predict(hs[ii], tp[ii], dr[ii], None if wl is None else wl[ii])
        sc = ax.scatter(pr, obs, c=dr[ii], cmap=style.cmap("direction", theme), vmin=0, vmax=360, s=14)
        lim = [0, max(obs.max(), pr.max()) * 1.08]
        ax.plot(lim, lim, color=style.color("reference", theme), lw=0.8)
        ax.set_xlim(lim); ax.set_ylim(lim)
        ax.set_title(f"{p}  R2 {tr.r2:.2f}, LOO {100 * (np.exp(tr.sigma) - 1):.0f}%", fontsize=8)
        ax.set_xlabel("transfer Hs (m)", fontsize=8); ax.set_ylabel("SWAN storm-peak Hs (m)", fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in list(axs.flat)[n:]:
        ax.axis("off")
    fig.colorbar(sc, ax=axs, shrink=0.6, label="offshore mean direction (deg, from)")
    style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "B9",
        "caption": "Offshore-to-nearshore transfer fit coloured by offshore wave direction (coming-from).",
        "units": {"Hs": "m", "dir": "deg"},
        "direction_convention": "nautical coming-from (clockwise from N)",
        "source_footer": "Source: swan-agent design waves",
    })


def _optional_vars(folders, lat, lon, *names):
    """(time, {name: series}) of record variables at the cell of the Hs record, on the hours they
    share; None when no folder has all of them."""
    from swanagent import energy as EN
    try:
        t, x, _ = EN.load_record(folders, lon, lat, names)
    except SystemExit:
        return None
    return t, x


def metocean(a):
    """Run full metocean core suite: contours, wind, directional/seasonal EVA, tables, diagnostics."""
    from swanagent import energy as EN
    from swanagent import metocean as MO
    from swanagent.standards import standards_meta

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    periods = tuple(float(v) for v in a.periods.replace(",", " ").split())
    # Hs on all its hours; every joint statistic on the hours its variables share
    t, x, (clat, clon) = EN.load_record(a.record, a.lon, a.lat, ("hs",))
    hs = x["hs"]
    hs_tp = _optional_vars(a.record, clat, clon, "hs", "tp")
    hs_dir = _optional_vars(a.record, clat, clon, "hs", "dir")
    uv = _optional_vars(a.record, clat, clon, "u10", "v10")

    site = a.site or f"ERA5 ({clat:.2f}N, {clon:.2f}E)"
    results: dict = {
        "site": site,
        "era5_cell": {"lat": clat, "lon": clon},
        "record": [str(t[0]), str(t[-1])],
        "years": round(float(EV.record_years(t, hs)), 3),
    }
    not_assessed: list[str] = []

    results["eva_diagnostics"] = MO.eva_diagnostics(
        t, hs, periods=periods, rate=a.rate, min_gap_h=a.gap,
        n_boot_gof=min(a.boot, 200), n_boot_ev=a.boot,
    )
    results["monthly_hs"] = MO.monthly_statistics(t, hs, name="Hs")
    MO.write_monthly_csv(results["monthly_hs"], out / "monthly_hs.csv")
    results["seasonal"] = MO.seasonal_extremes(
        t, hs, periods=periods, min_gap_h=a.gap, n_boot=min(a.boot, 300),
    )

    if hs_tp is not None:
        hs_j, tp = hs_tp[1]["hs"], hs_tp[1]["tp"]
        results["hs_tp_table"] = MO.hs_tp_table(hs_j, tp)
        MO.write_table_csv(results["hs_tp_table"], out / "hs_tp_table.csv")
        methods = ("iform", "isorm") if a.contour_method == "both" else (a.contour_method,)
        for cm in methods:
            results[f"contours_{cm}"] = MO.environmental_contours(
                hs_j, tp, periods=periods, method=cm, dt_hours=a.dt_hours,
                storms=results["eva_diagnostics"]["gpd"],
            )
        results["contour_check"] = {
            cm: MO.contour_check(results[f"contours_{cm}"], results["eva_diagnostics"]) for cm in methods
        }
    else:
        not_assessed.extend(["hs_tp_table", "environmental_contours"])

    if hs_dir is not None:
        t_d, hs_d, dr = hs_dir[0], hs_dir[1]["hs"], hs_dir[1]["dir"]
        results["hs_dir_table"] = MO.hs_dir_table(hs_d, dr, sectors=16)
        MO.write_table_csv(results["hs_dir_table"], out / "hs_dir_table.csv")
        results["directional"] = MO.directional_extremes(
            t_d, hs_d, dr, sectors=a.sectors, periods=periods,
            min_gap_h=a.gap, n_boot=min(a.boot, 300),
        )
    else:
        not_assessed.extend(["hs_dir_table", "directional_extremes"])

    if uv is not None:
        t_w, u10, v10 = uv[0], uv[1]["u10"], uv[1]["v10"]
        results["wind"] = MO.wind_statistics(
            t_w, u10, v10, periods=periods, rate=a.rate, min_gap_h=a.gap,
            n_boot=min(a.boot, 500),
            gust_factor_10min=a.gust_10min, gust_factor_3s=a.gust_3s,
        )
        MO.write_monthly_csv(results["wind"]["monthly"], out / "monthly_u10.csv")
        MO.write_table_csv(results["wind"]["rose"], out / "u10_dir_table.csv")
    else:
        not_assessed.append("wind_statistics")

    results["standards_meta"] = standards_meta(
        workflow="metocean_core",
        standards=[
            "DNVGL-RP-C205 (2017) Sec. 2, 3.6 & 3.7",
            "ISO 19901-1:2015 Cl. 5.5-5.7 & 8",
            "BS 6349-1-1:2013 Cl. 10",
        ],
        defaulted_inputs=[
            f"pot_rate={a.rate:g}/yr",
            f"min_gap_h={a.gap:g}h",
            f"dt_hours={a.dt_hours:g}",
            f"sectors={a.sectors}",
            f"gust_10min={a.gust_10min:g}",
            f"gust_3s={a.gust_3s:g}",
        ],
        not_assessed=not_assessed,
        caveats=["ERA5 assumed unbiased offshore; return periods > 2-3x record length are extrapolation."]
        + [w for chk in results.get("contour_check", {}).values() for w in chk["warnings"]],
    )

    (out / "metocean.json").write_text(json.dumps(results, indent=1, default=float), encoding="utf-8")
    md = MO.format_metocean_markdown(results, site=site)
    (out / "metocean.md").write_text(md, encoding="utf-8")

    if not a.no_plot:
        EV.plot_monthly_box(t, hs, out / "monthly_hs_box.png", ylabel="Hs (m)", title=f"{site}: Monthly Hs", theme=a.style)
        if hs_dir is not None:
            EV.plot_wave_rose(hs_d, dr, out / "wave_rose.png", title=f"{site}: Wave rose (Hs)", theme=a.style)
        if hs_tp is not None:
            EV.plot_scatter_hs_tp(hs_j, tp, out / "scatter_hs_tp.png", title=f"{site}: Joint Hs-Tp", theme=a.style)
            methods = ("iform", "isorm") if a.contour_method == "both" else (a.contour_method,)
            for cm in methods:
                EV.plot_env_contours(hs_j, tp, out / f"env_contours_{cm}.png", periods=periods,
                                     dt_hours=a.dt_hours, method=cm, theme=a.style,
                                     storms=results["eva_diagnostics"]["gpd"])
        if uv is not None:
            EV.plot_wind_rose(u10, v10, out / "wind_rose.png", title=f"{site}: Wind rose (U10)", theme=a.style)

    print(md)
    return 0


def main(argv=None):
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("offshore")
    p.add_argument("record"); p.add_argument("--lon", type=float, required=True); p.add_argument("--lat", type=float, required=True)
    p.add_argument("--template", required=True); p.add_argument("-o", "--out", required=True)
    p.add_argument("--bbox", default=None, help="ERA5/GMRT box of the SWAN grid, 'LON0 LAT0 LON1 LAT1' "
                   "(default: the template's lon/lat domain)")
    p.add_argument("--gmrt", default=None, help="GMRT file name the template reads ('' = none; default: the "
                   "template's bathymetry esri file)")
    p.add_argument("--rate", type=float, default=3.0, help="storms per year for the GPD threshold")
    p.add_argument("--gap", type=float, default=48.0, help="hours between independent storms")
    p.add_argument("--n-top", type=int, default=30); p.add_argument("--n-dir", type=int, default=8)
    p.add_argument("--n-mid", type=int, default=4); p.add_argument("--boot", type=int, default=1000)
    p.add_argument("--n-bins", type=int, default=5, help="direction bins for the storm selection, taken from "
                   "this record's storm directions (equal storm count per bin)")
    p.add_argument("--dir-bins", default=None, help="explicit direction bin edges in deg, e.g. "
                   "'150,195,215,235,255,300' (the Pelabuhan Ratu bins used before 2026-12-11); edges may pass 360")
    p.add_argument("--style", default=None, help="figure style theme name or YAML path")
    p = sub.add_parser("nearshore")
    p.add_argument("runs"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--rate", type=float, default=3.0); p.add_argument("--boot", type=int, default=1000)
    p.add_argument("--baseline", help="design.json of earlier runs to compare the 100-year values with")
    p.add_argument("--msl-runs", help="the same storms run at mean sea level (folder with out/<storm>/outcome.json): "
                   "transfer from those, water level response from the pairs")
    p.add_argument("--style", default=None, help="figure style theme name or YAML path")
    p = sub.add_parser("water-levels")
    p.add_argument("runs"); p.add_argument("--gtsm", help="folder of GTSM parts (fetch gtsm); without it: tide only")
    p.add_argument("--lon", type=float, required=True); p.add_argument("--lat", type=float, required=True)
    p.add_argument("--tide-nc", nargs="+", help="gridded hourly tide (e.g. STOFS htp from swanagent.tide) for the "
                   "harmonic fit; default: the hourly GTSM tide")
    p.add_argument("--keep-swan-level", action="store_true",
                   help="the SWAN runs are done: keep their level (column wl_swan) and the requests as they are")
    p.add_argument("--half-window", type=int, default=3, help="hours around the offshore peak for the storm level")
    p.add_argument("--rate", type=float, default=3.0); p.add_argument("--boot", type=int, default=1000)
    p.add_argument("--style", default=None, help="figure style theme name or YAML path")
    p = sub.add_parser("metocean", help="environmental contours, wind stats/extremes, directional/seasonal EVA, climate tables, GoF diagnostics")
    p.add_argument("record", nargs="+", help="folder(s) of era5_<year>.npz files; a variable may come from any of them")
    p.add_argument("--lon", type=float, required=True); p.add_argument("--lat", type=float, required=True)
    p.add_argument("-o", "--out", required=True, help="output folder")
    p.add_argument("--site", default=None, help="site label for tables and figure titles")
    p.add_argument("--periods", default="1,10,50,100", help="return periods in years (comma-separated)")
    p.add_argument("--contour-method", choices=("both", "iform", "isorm"), default="both")
    p.add_argument("--dt-hours", type=float, default=3.0, help="sea-state duration for environmental contours (default 3 h)")
    p.add_argument("--sectors", type=int, default=8, help="direction sectors for directional extremes (default 8)")
    p.add_argument("--rate", type=float, default=3.0); p.add_argument("--gap", type=float, default=48.0)
    p.add_argument("--gust-10min", type=float, default=1.06, help="1-h to 10-min wind factor (default 1.06)")
    p.add_argument("--gust-3s", type=float, default=1.35, help="1-h to 3-s gust factor (default 1.35)")
    p.add_argument("--boot", type=int, default=500, help="bootstrap replicates (default 500)")
    p.add_argument("--no-plot", action="store_true", help="skip metocean figures")
    p.add_argument("--style", default=None, help="figure style theme name or YAML path")
    a = ap.parse_args(argv)
    if a.style:
        from swanagent import style
        style.use(a.style)
    return {"offshore": offshore, "nearshore": nearshore, "water-levels": water_levels, "metocean": metocean}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
