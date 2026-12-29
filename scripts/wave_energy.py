#!/usr/bin/env python3
"""Wave energy resource at a site: offshore statistics from ERA5, power maps from SWAN.

  1. offshore  python -m swanagent.fetch era5-record --bbox ... --start 1979 --end 2025 --every 3 --vars hs,te,tp,dir -o rec/
               python scripts/wave_energy.py offshore rec/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" \\
                   --template examples/pelabuhanratu_energy.yaml -o energy/
     Wave power statistics at the ERA5 cell nearest (lon, lat): mean, percentiles,
     annual energy, monthly and seasonal means with their year-to-year range, the Hs-Te
     (and Hs-Tp) occurrence and energy tables, exceedance curves, the directional
     distribution and the trend of the annual means (energy/offshore/). With --template:
     the record is reduced to representative sea states (Hs x Te x direction bins that
     hold 99 % of the energy) and one stationary SWAN request per state is written, plus
     energy/requests.txt and energy/report.sh.
  2. SWAN      python -m swanagent batch energy/requests.txt -o energy/out   (rerun to resume)
  3. maps      python scripts/wave_energy.py maps energy/ -o energy/results
     Mean power maps (year, DJF/MAM/JJA/SON, every month) on every grid, from each state's
     SWAN power field scaled by the offshore power of every record sample assigned to it,
     and at each output point the full statistics (monthly, exceedance, occurrence) of the
     transferred series.

Several record folders can be given (e.g. hourly Hs from the design-wave fetch plus a
3-hourly te,tp,dir fetch): the series are joined on the hours they share. See
swanagent.energy for the formulas and docs/kb/wave-energy.md for the method and its limits.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import energy as EN            # noqa: E402

SPREAD_DEFAULT = 25.0


def _load(folders, lon, lat):
    for vs in (("hs", "te", "tp", "dir"), ("hs", "te", "dir"), ("hs", "tp", "dir"), ("hs", "te"), ("hs", "tp")):
        try:
            t, x, cell = EN.load_record(folders, lon, lat, vs)
            return t, x, cell
        except SystemExit:
            continue
    raise SystemExit(f"no usable record (need hs and te or tp) in {folders}")


def offshore(a):
    out = Path(a.out); res_dir = out / "offshore"
    if a.template:                  # a bad point name must not cost the SWAN runs before maps sees it
        tmpl = yaml.safe_load(open(a.template, encoding="utf-8-sig"))
        check_point_names(_request_point_names(tmpl))
    t, x, (clat, clon) = _load(a.record, a.lon, a.lat)
    print(f"ERA5 cell {clat:.2f}N {clon:.2f}E: {len(t)} samples {str(t[0])[:10]} to {str(t[-1])[:10]}, "
          f"variables {', '.join(x)}")
    site = a.site or f"ERA5 {clat:.2f}, {clon:.2f}"
    res = EN.analyse(t, x["hs"], te=x.get("te"), tp=x.get("tp"), direction=x.get("dir"), site=site)
    res["era5_cell"] = {"lat": clat, "lon": clon}
    EN.write_outputs(res, res_dir)
    print(EN.to_text(res))
    print(f"-> {res_dir}")
    if not a.template:
        return 0
    if "dir" not in x:
        raise SystemExit("SWAN states need the wave direction: fetch it with --vars ...,dir")
    te = x["te"] if "te" in x else EN.te_from_tp(x["tp"])
    ok = np.isfinite(x["hs"]) & np.isfinite(te) & np.isfinite(x["dir"])
    t, hs, te, dr = t[ok], x["hs"][ok], te[ok], x["dir"][ok]
    p = EN.power(hs, te)
    sel = EN.select_states(hs, te, dr, p, coverage=a.coverage, max_states=a.max_states)
    states = sel["states"]
    sides = (tmpl.get("waves") or {}).get("sides", "auto")
    reqs = []
    for k, s in enumerate(states):
        name = f"e{k:03d}"
        r = json.loads(json.dumps(tmpl, default=str))
        r.pop("time", None)
        if not a.wind:
            r.pop("wind", None)
        r["name"] = name
        r["title"] = (f"{tmpl.get('title', 'wave energy state')}: Hs {s['hs']:.2f} m, Te {s['te']:.1f} s, "
                      f"dir {s['dir']:.0f} deg ({100 * s['energy_share']:.1f}% of energy)")
        r["waves"] = {"hs": round(s["hs"], 3), "tp": round(s["te"] / EN.TE_OVER_TP["jonswap"], 2),
                      "dir": round(s["dir"], 1), "spread": a.spread, "gamma": 3.3, "sides": sides}
        r["energy"] = True
        r["map"] = True
        s["name"] = name
        s["tp"] = r["waves"]["tp"]
        s["p_off"] = float(EN.power(s["hs"], s["te"]))
        f = out / f"{name}.yaml"
        f.write_text(f"# wave energy state {k}: Hs {s['hs']:.2f} m, Te {s['te']:.2f} s (Tp {s['tp']:.2f}), "
                     f"dir {s['dir']:.0f}, {s['n']} samples, {100 * s['energy_share']:.2f}% of the energy\n"
                     + yaml.safe_dump(r, sort_keys=False), encoding="utf-8")
        reqs.append(f"{out.as_posix()}/{name}.yaml")
    np.savez_compressed(out / "states.npz", time=t, hs=hs, te=te, dir=dr, p=p, assign=sel["assign"])
    meta = {"site": site, "era5_cell": {"lat": clat, "lon": clon}, "record": [str(t[0]), str(t[-1])],
            "coverage": sel["coverage"], "spread": a.spread, "wind": bool(a.wind),
            "template": Path(a.template).as_posix(), "states": states}
    (out / "states.json").write_text(json.dumps(meta, indent=1, default=float), encoding="utf-8")
    (out / "requests.txt").write_text("# one stationary SWAN run per wave energy state\n" + "\n".join(reqs) + "\n", encoding="utf-8")
    (out / "report.sh").write_text("# power maps and nearshore statistics from the state runs\n"
                                   f"python scripts/wave_energy.py maps {out.as_posix()} -o {out.as_posix()}/results\n", encoding="utf-8")
    print(f"{len(states)} sea states hold {100 * sel['coverage']:.1f}% of the energy -> {out}/requests.txt")
    return 0


# --------------------------------------------------------------------------- maps

def _grids(run_dir: Path):
    """(label, Run) for the run and its nests (nest folders inside the run folder)."""
    from swanagent.plots import load_run
    out = [("main", load_run(run_dir))]
    for sub in sorted(p.parent for p in run_dir.glob("*/*.swn")):
        try:
            out.append((sub.name, load_run(sub)))
        except Exception:  # noqa: BLE001
            pass
    return out


_WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))}


def check_point_names(lists):
    """The results of a point go to points/<name>: stop unless every name is a folder of its own
    there. ``lists``: one list of names per set of output points (grid)."""
    seen = {}
    for names in lists:
        here = set()
        for nm in map(str, names):
            why = None
            if not nm.strip() or nm in (".", ".."):
                why = "is not a folder name"
            elif any(c in '<>:"/\\|?*' or c < " " for c in nm):
                why = 'has a control character or one of < > : " / \\ | ? *'
            elif nm[-1] in ". ":
                why = "ends in a dot or a blank, which Windows drops"
            elif nm.upper() in _WINDOWS_DEVICES:
                why = "is a Windows device name"
            elif nm.lower() in here or seen.setdefault(nm.lower(), nm) != nm:
                why = "gives the same folder as another point (Windows ignores upper and lower case)"
            if why:
                raise SystemExit(f"point name {nm!r} {why}; rename the point in the request")
            here.add(nm.lower())


def _request_point_names(req: dict):
    """The point names of a request and of its nests, as written there."""
    pts = req.get("points") or []
    if pts:
        yield [p.get("name", f"P{i + 1}") for i, p in enumerate(pts)]
    for nest in req.get("nests") or []:
        yield from _request_point_names(nest)


def _remove_point_folder(points: Path, name: str):
    """Delete points/<name> only when it is a real folder directly in ``points``: no link or junction."""
    d = points / name
    if d.is_dir() and not d.is_symlink() and d.resolve() == points.resolve() / d.name:
        shutil.rmtree(d, ignore_errors=True)


def maps(a):
    runs = Path(a.runs); out = Path(a.out)
    meta = json.loads((runs / "states.json").read_text(encoding="utf-8"))
    rec = np.load(runs / "states.npz")
    states = meta["states"]
    from swanagent.standards import request_datum, standards_meta
    # every state request carries the template's datum keys
    request = runs / f"{states[0]['name']}.yaml"
    named = []                      # every list of point names, checked before anything is written
    try:
        req = yaml.safe_load(request.read_text(encoding="utf-8-sig"))
        datum_args = request_datum(req)
        named += _request_point_names(req)
    except FileNotFoundError:
        print(f"{request.name} is missing: vertical datum left unspecified")
        datum_args = {}
        req = {}
    ok_states, fields, pts = [], {}, {}
    for k, s in enumerate(states):
        rd = Path(a.out_runs or runs / "out") / s["name"]
        oc = rd / "outcome.json"
        if not oc.exists():
            print(f"missing run {s['name']}"); continue
        status = json.loads(oc.read_text(encoding="utf-8")).get("status")
        if status not in ("PASS", "WARN"):
            print(f"run {s['name']}: status {status}, skipped"); continue
        for label, run in _grids(rd):
            for m in run.maps:
                key = f"{label}:{m.name}"
                f = fields.setdefault(key, {"map": m, "run": run, "p": {}, "net": {}})
                f["p"][k] = EN.power_from_table(m.var)[0]
                try:
                    f["net"][k] = EN.power_from_table(m.var, "net")[0]
                except KeyError:
                    pass
            for pdat in run.points:
                named.append(pdat.names)
                pw = EN.power_from_table(pdat.var)[0]
                for j, nm in enumerate(pdat.names):
                    d = pts.setdefault(nm, {"spectrum_sources": {}, "depths": {},
                                            "wet": {}, "p": {}, "hs": {}, "te": {}, "dir": {}})
                    # Later grids replace earlier samples. Keep their provenance with the values.
                    d["xy"] = pdat.xy[j].tolist()
                    d["spectrum_sources"][s["name"]] = {
                        "grid": label, "set": pdat.name, "xy": d["xy"], "spherical": run.spherical}
                    dep = float(pdat.var["DEP"][0, j])
                    d["wet"][k] = dep > 0 and bool(np.isfinite(pdat.var["HS"][0, j]))     # NaN: dry
                    d["depths"][k] = dep
                    d["p"][k] = float(pw[j]); d["hs"][k] = float(pdat.var["HS"][0, j])
                    d["te"][k] = float(pdat.var["TMM10"][0, j])
                    if "DIR" in pdat.var:
                        d["dir"][k] = float(pdat.var["DIR"][0, j])
        ok_states.append(k)
    if not ok_states:
        raise SystemExit("no finished state runs")
    check_point_names(named)
    out.mkdir(parents=True, exist_ok=True)
    missing = [s["name"] for k, s in enumerate(states) if k not in ok_states]
    # samples of a missing state go to the nearest finished one
    assign = rec["assign"].copy()
    if missing:
        sh = np.array([states[k]["hs"] for k in ok_states]); st = np.array([states[k]["te"] for k in ok_states])
        sd = np.array([states[k]["dir"] for k in ok_states])
        for k in set(range(len(states))) - set(ok_states):
            dd = np.abs(((states[k]["dir"] - sd) + 180) % 360 - 180)
            j = int(np.argmin(((states[k]["hs"] - sh) / 0.5) ** 2 + ((states[k]["te"] - st) / 2) ** 2 + (dd / 22.5) ** 2))
            assign[assign == k] = ok_states[j]
    p_off_state = np.array([s["p_off"] for s in states])
    t, p_off = rec["time"], rec["p"]
    summary = {"site": meta.get("site"), "states_run": len(ok_states), "states": len(states),
               "missing": missing, "coverage": meta["coverage"], "grids": {}, "points": {}}
    for key, f in fields.items():
        sp = np.full((len(states),) + f["map"]["HS"].shape[1:], np.nan)
        for k, v in f["p"].items():
            sp[k] = v
        wm = EN.weighted_maps(sp, p_off, assign, p_off_state, t)
        tag = key.replace(":", "_").lower()
        np.savez_compressed(out / f"power_maps_{tag}.npz", x=f["map"].x, y=f["map"].y,
                            **{k: v for k, v in wm.items()})
        summary["grids"][key] = {"max_mean_kw": float(np.nanmax(wm["year"])),
                                 "file": f"power_maps_{tag}.npz"}
        if f["net"]:
            sn = np.full_like(sp, np.nan)
            for k, v in f["net"].items():
                sn[k] = v
            wn = EN.weighted_maps(sn, p_off, assign, p_off_state, t, groups=("year",))
            np.savez_compressed(out / f"net_power_map_{tag}.npz", x=f["map"].x, y=f["map"].y, year=wn["year"])
        _plot_maps(f["run"], f["map"], wm, out, tag, meta.get("site") or "")
    # points: transferred series -> full statistics
    lines = ["| Point | depth (m) | mean P (kW/m) | P / offshore | DJF | MAM | JJA | SON | annual energy (MWh/m) |",
             "|---|---|---|---|---|---|---|---|---|"]
    off_mean = float(np.mean(p_off))
    step_h = float(np.median(np.diff(t).astype(float)))
    summary["dry_points"], notes = {}, []
    for nm, d in pts.items():
        ks = np.array(sorted(d["p"]))
        if not set(np.unique(assign)) <= set(ks.tolist()):
            print(f"point {nm}: not in every state run, skipped"); continue
        kp = np.zeros(len(states)); kh = np.zeros(len(states)); kt = np.zeros(len(states))
        for k in ks:
            kp[k] = d["p"][k] / p_off_state[k] if np.isfinite(d["p"][k]) else 0.0
            kh[k] = d["hs"][k] / states[k]["hs"] if d["hs"][k] > 0 else 0.0
            kt[k] = d["te"][k] / states[k]["te"] if d["te"][k] > 0 else 0.0
        wet = np.array([d["wet"].get(k, False) for k in range(len(states))])
        pp = kp[assign] * p_off
        hh = kh[assign] * rec["hs"]; tt = kt[assign] * rec["te"]
        # dry by depth: left out. Wet, but the state sends no waves here: zero, as in the maps
        dry = ~wet[assign]
        calm = ~dry & ((hh <= 0) | (tt <= 0))
        hh = np.where(dry, np.nan, np.where(calm, 0.0, hh))
        tt = np.where(dry | calm, np.nan, tt)
        pp = np.where(dry | calm, 0.0, pp)
        dropped = float(dry.sum()) * step_h
        no_waves = float(calm.sum()) * step_h
        if dry.all():
            _remove_point_folder(out / "points", nm)                     # an earlier run's results
            summary["dry_points"][nm] = {"xy": d["xy"], "dropped_hours": dropped}
            notes.append(f"Point {nm}: dry in every sea state, so it has no point results "
                         "(move it to deeper water or use a finer grid).")
            continue
        if dropped:
            notes.append(f"Point {nm}: dry in {dropped:g} of {len(t) * step_h:g} record hours; they are left out "
                         "of its statistics, so its mean power, P / offshore and annual energy are too high as "
                         "whole-year values.")
        if no_waves:
            notes.append(f"Point {nm}: no waves reach it in {no_waves:g} of {len(t) * step_h:g} record hours; they "
                         "count as zero power and zero Hs (mean Te uses the other hours).")
        d["depth"] = next(d["depths"][k] for k in ks if d["wet"][k])
        res = EN.analyse(t, hh, te=tt, depth=d["depth"], site=nm, p=pp, datum_args=datum_args)
        res["xy"] = d["xy"]
        res["spectrum_sources"] = d["spectrum_sources"]
        if req.get("coordinates") == "spherical":
            res["location"] = {"lon": d["xy"][0], "lat": d["xy"][1]}
        EN.write_outputs(res, out / "points" / nm, plots=not a.no_plot)
        # per-state transfer and the transferred series, for scripts/operations.py nearshore
        kd = np.full(len(states), np.nan)
        for k, v in d["dir"].items():
            kd[k] = v
        np.savez_compressed(out / "points" / nm / "transfer.npz",
                            state_hs=np.array([s["hs"] for s in states]),
                            state_te=np.array([s["te"] for s in states]),
                            state_dir=np.array([s["dir"] for s in states]),
                            kh=kh, kt=kt, near_dir=kd, ran=np.isin(np.arange(len(states)), ks), depth=d["depth"],
                            state_dry=np.isin(np.arange(len(states)), ks) & ~wet,
                            time=t, hs=hh, te=tt, dir=kd[assign], dry=dry,
                            assign=assign, p_off=p_off)
        summary["points"][nm] = {k: res[k] for k in ("mean_power_kw", "median_power_kw", "p90_kw",
                                                    "annual_energy_mwh_per_m", "seasonal_mean_kw",
                                                    "mean_hs", "mean_te", "cov_annual")}
        summary["points"][nm]["depth_m"] = d["depth"]; summary["points"][nm]["xy"] = d["xy"]
        summary["points"][nm]["dropped_hours"] = dropped
        summary["points"][nm]["hours_without_waves"] = no_waves
        sm = res["seasonal_mean_kw"]
        lines.append(f"| {nm} | {d['depth']:.0f} | {res['mean_power_kw']:.1f} | {res['mean_power_kw'] / off_mean:.2f} | "
                     f"{sm['DJF']:.1f} | {sm['MAM']:.1f} | {sm['JJA']:.1f} | {sm['SON']:.1f} | "
                     f"{res['annual_energy_mwh_per_m']:.0f} |")
    summary["offshore_mean_kw"] = off_mean
    na = ["tide_and_currents", "directionally_resolved_power_J_theta_max", "wec_aep"]
    if not meta.get("wind"):
        na.append("local_wind")
    summary["standards_meta"] = standards_meta(
        workflow="wave_energy_nearshore",
        standards=["IEC TS 62600-101 Cl. 5, 7.4, 9, 10"],
        **datum_args,
        iec_class="Class 1 (Reconnaissance)",
        not_assessed=na,
        caveats=["Stationary SWAN sea states represent transformed offshore energy; no local wind unless --wind set"],
    )
    (out / "energy_maps.json").write_text(json.dumps(summary, indent=1, default=float), encoding="utf-8")
    md = [f"# Wave power at the output points, {meta.get('site') or ''}", "",
          f"{len(ok_states)} of {len(states)} SWAN sea states run ({100 * meta['coverage']:.1f}% of the offshore "
          f"energy in the kept bins; every record sample is mapped to its nearest state). Offshore ERA5 mean "
          f"{off_mean:.1f} kW/m over {meta['record'][0][:10]} to {meta['record'][1][:10]}.", "", *lines]
    for note in notes:
        md += ["", note]
    if missing:
        md += ["", f"Missing state runs (their samples went to the nearest state): {', '.join(missing)}"]
    (out / "energy_points.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


def _plot_maps(run, m, wm, out: Path, tag: str, site: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize

    from swanagent import plots as PL
    from swanagent import style
    plt = style.use()          # keeps the theme main() applied from --style
    vmax = float(np.nanpercentile(wm["year"], 99.5)) if np.isfinite(wm["year"]).any() else 1.0
    vmax = max(vmax, max(float(np.nanpercentile(wm[s], 99.5)) for s in EN.SEASONS))
    norm = Normalize(0, vmax)

    def panel(ax, v, title):
        pc = PL._draw_scalar_map(ax, m, v, style.cmap("power"), norm)
        PL._draw_land_and_depth(ax, run, m, contours=False)
        PL._draw_points(ax, run, m)
        x = m.x if m.x.ndim == 1 else m.x[0]; y = m.y if m.y.ndim == 1 else m.y[:, 0]
        PL._setup_xy_axes(ax, run, x, y)
        ax.set_title(title, fontsize=9)
        return pc

    fig, ax = plt.subplots(figsize=(7, 6), constrained_layout=True)
    pc = panel(ax, wm["year"], f"Mean wave power, {site} ({tag})")
    fig.colorbar(pc, ax=ax, label="kW/m", shrink=0.8)
    style.save(fig, out / f"power_map_year_{tag}.png", close=True, meta={
        "figure_id": "F1",
        "caption": f"Annual mean wave power map, {site} ({tag}).",
        "units": {"P": "kW/m"},
        "source_footer": "Source: SWAN 41.51 wave energy resource",
    })

    fig, axs = plt.subplots(2, 2, figsize=(10, 8.5), constrained_layout=True)
    for a_, s in zip(axs.ravel(), EN.SEASONS):
        pc = panel(a_, wm[s], f"{s} mean wave power")
    fig.colorbar(pc, ax=axs, label="kW/m", shrink=0.7)
    style.save(fig, out / f"power_map_seasons_{tag}.png", close=True, meta={
        "figure_id": "F2",
        "caption": f"Seasonal mean wave power maps, {site} ({tag}).",
        "units": {"P": "kW/m"},
        "source_footer": "Source: SWAN 41.51 wave energy resource",
    })

    fig, axs = plt.subplots(3, 4, figsize=(14, 9.5), constrained_layout=True)
    for a_, s in zip(axs.ravel(), EN.MONTHS):
        pc = panel(a_, wm[s], s)
        a_.set_xlabel(""); a_.set_ylabel("")
    fig.colorbar(pc, ax=axs, label="kW/m", shrink=0.6)
    fig.suptitle(f"Monthly mean wave power, {site} ({tag})")
    style.save(fig, out / f"power_map_months_{tag}.png", close=True, meta={
        "figure_id": "F2",
        "caption": f"Monthly mean wave power maps, {site} ({tag}).",
        "units": {"P": "kW/m"},
        "source_footer": "Source: SWAN 41.51 wave energy resource",
    })


def yield_cmd(a):
    path = Path(a.energy_json)
    if path.is_dir():
        path = path / "energy.json"
    out = Path(a.out)
    matrix = None
    if a.capture_curve:
        if a.capture_width is not None:
            raise ValueError("--capture-width is only for --matrix")
        res, matrix = EN.spectral_yield_assessment(
            path, a.capture_curve, states_dir=a.states_dir, record=a.record,
            axis_deg=a.axis_deg, pto_eff=a.pto_eff, availability=a.availability, rated_kw=a.rated_kw,
            cut_in_hs=a.cut_in_hs, cut_out_hs=a.cut_out_hs, name=a.name)
    else:
        if a.states_dir or a.axis_deg is not None or a.pto_eff != 1 or a.cut_in_hs or a.cut_out_hs is not None:
            raise ValueError("state, axis, PTO and cut options require --capture-curve")
        res = EN.wec_yield_assessment(path, a.matrix, rated_power_kw=a.rated_kw, availability=a.availability,
                                      capture_width_m=a.capture_width, device_name=a.name, record=a.record)
    out.mkdir(parents=True, exist_ok=True)
    if matrix is not None:
        if (out / "power_matrix.yaml").resolve() == Path(a.capture_curve).resolve():
            raise ValueError("choose another output folder to avoid overwriting the capture curve")
        (out / "power_matrix.yaml").write_text(yaml.safe_dump(matrix, sort_keys=False), encoding="utf-8")
    (out / "wec_yield.json").write_text(json.dumps(res, indent=1, allow_nan=False), encoding="utf-8")
    rating = f"{res['rated_power_kw']:g} kW" if res["rated_power_kw"] is not None else "unrated"
    cf = f"{res['capacity_factor_pct']:.1f}%" if res["capacity_factor_pct"] is not None else "unavailable"
    lines = [
        f"# WEC device yield for {res['device']}", "",
        f"- Source `{res.get('capture_source', res.get('matrix_source'))}`, {rating}, availability {res['availability']:.1%}.",
        f"- Net AEP **{res['net_aep_mwh']:.2f} MWh/yr** (gross {res['gross_aep_mwh']:.2f} MWh/yr).",
        f"- Mean electrical power {res['mean_power_kw']:.2f} kW, capacity factor {cf}.",
        f"- Operating hours {res['operating_hours_per_yr']:.0f} h/yr.",
    ]
    if matrix is not None:
        bias = res["spectral_vs_matrix_bias_pct"]
        text = "undefined at zero spectral power" if bias is None else f"{bias:+.2f}%"
        lines += [f"- Aligned JONSWAP matrix AEP {res['matrix_net_aep_mwh']:.2f} MWh/yr.",
                  f"- `spectral_vs_matrix_bias_pct` {text} (positive means the matrix overpredicts).",
                  "- Model settings " + ", ".join(f"{k}={v}" for k, v in res["standards_meta"]["settings"].items())]
    if "monthly_aep_mwh" in res:
        lines.append(f"- Record coverage {res['valid_hours']:g} valid hours, {res['excluded_hours']:g} excluded.")
        lines += ["", "## Monthly contributions to net AEP (MWh)", "",
                  " | ".join(f"{m} {v:.2f}" for m, v in res["monthly_aep_mwh"].items()), ""]
        if res.get("missing_months"):
            lines.append("- Annualised over represented months only. Missing " + ", ".join(res["missing_months"]))
        stats = res["interannual"]
        if stats:
            lines += [f"- Net AEP exceedance estimates over {stats['n_years']} complete years (MWh).",
                      f"- P10 {stats['p10_exceedance_mwh']:.2f}, P50 {stats['p50_mwh']:.2f}, P90 {stats['p90_exceedance_mwh']:.2f}."]
            if stats.get("caveat"):
                lines.append("- " + stats["caveat"])
        else:
            lines.append("- Exceedance estimates require two years with at least 90% coverage each.")
    meta = res["standards_meta"]
    for note in res.get("warnings", []) + meta["defaulted_inputs"] + meta["caveats"] + meta["extrapolated"]:
        if f"- {note}" not in lines:
            lines.append(f"- {note}")
    if res.get("capture_width_ratio") is not None:
        lines.append(f"- **Capture width ratio:** {res['capture_width_ratio']:.3f}.")
    md = "\n".join(lines) + "\n"
    (out / "wec_yield.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def main(argv=None):
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("offshore", help="ERA5 statistics and SWAN state requests")
    o.add_argument("record", nargs="+", help="era5-record folder(s)")
    o.add_argument("--lon", type=float, required=True)
    o.add_argument("--lat", type=float, required=True)
    o.add_argument("--site", default="")
    o.add_argument("--template", help="site request (grids, bathymetry, points) for the SWAN states")
    o.add_argument("--coverage", type=float, default=0.99, help="share of the energy the kept states hold")
    o.add_argument("--max-states", type=int, default=80)
    o.add_argument("--spread", type=float, default=SPREAD_DEFAULT, help="directional spread of the states (deg)")
    o.add_argument("--wind", action="store_true", help="keep the template's wind (default: no local wind)")
    o.add_argument("--style", default=None, help="figure style theme name or YAML path")
    o.add_argument("-o", "--out", required=True)
    m = sub.add_parser("maps", help="power maps and point statistics from the state runs")
    m.add_argument("runs", help="the folder `offshore` wrote")
    m.add_argument("--out-runs", help="batch output folder (default RUNS/out)")
    m.add_argument("--no-plot", action="store_true")
    m.add_argument("--style", default=None, help="figure style theme name or YAML path")
    m.add_argument("-o", "--out", required=True)
    y = sub.add_parser("yield", help="WEC annual energy yield (AEP) & capacity factor from energy.json + matrix or spectral response")
    y.add_argument("energy_json", help="energy.json or its point directory")
    device = y.add_mutually_exclusive_group(required=True)
    device.add_argument("--matrix", help="electrical power matrix YAML or CSV")
    device.add_argument("--capture-curve", help="mechanical capture curve YAML or CSV")
    y.add_argument("--states-dir", help="offshore folder containing states.json and out/")
    y.add_argument("--record", help="point NPZ or CSV with time, hs, te (default adjacent transfer.npz)")
    y.add_argument("--axis-deg", type=float, help="nautical device heading in degrees")
    y.add_argument("--pto-eff", type=float, default=1., help="PTO efficiency 0..1")
    y.add_argument("--cut-in-hs", type=float, default=0., help="minimum operating Hs in m")
    y.add_argument("--cut-out-hs", type=float, help="shutdown Hs in m")
    y.add_argument("--rated-kw", type=float, default=None, help="device rated electrical power (kW)")
    y.add_argument("--availability", type=float, default=1.0, help="availability factor 0..1 (default 1.0 = gross)")
    y.add_argument("--capture-width", type=float, default=None, help="characteristic device width (m) for capture width ratio")
    y.add_argument("--name", default=None, help="device name")
    y.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if getattr(a, "style", None):
        from swanagent import style
        style.use(a.style)
    if a.cmd == "offshore":
        return offshore(a)
    if a.cmd == "yield":
        try:
            return yield_cmd(a)
        except (ValueError, KeyError, OSError, yaml.YAMLError) as exc:
            ap.error(str(exc))
    return maps(a)


if __name__ == "__main__":
    sys.exit(main())
