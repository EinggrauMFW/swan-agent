#!/usr/bin/env python3
"""Operational weather windows and downtime at any site, offshore and at nearshore points.

  offshore   python -m swanagent.fetch era5-record --bbox ... --start 1979 --end 2025 --vars hs,tp,dir,u10,v10 -o rec/
             python scripts/operations.py offshore rec/ --lon LON --lat LAT --ops ops.yaml -o ops_out/
     Workable share, windows, operability for the reference period and waiting time by month
     (P10-P90 across years) at the ERA5 cell nearest (LON, LAT), for every operation in ops.yaml.

  nearshore  python scripts/operations.py nearshore energy/results --ops ops.yaml -o ops_out/ \\
                 [--record rec/ --lon LON --lat LAT]
     The same at the output points of the wave-energy sea-state runs (scripts/wave_energy.py maps
     writes points/<name>/transfer.npz). With --record, an hourly offshore record is mapped onto
     the same SWAN states (nearest state in Hs, Te, direction; each sample keeps its own Hs and Te
     ratio); without it the transferred series of the energy record is used (often 3-hourly, so
     --allow-coarse is needed and persistence is approximate).

The operations file holds the limits, with their source; there are no default limits. See
docs/kb/operations.md (method, limits) and docs/kb/guides/weather-windows-global.md (what drives
downtime in each ocean).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import energy as EN            # noqa: E402
from swanagent import operations as OP        # noqa: E402
from swanagent.standards import standards_meta  # noqa: E402

STANDARDS = ["BS 6349-1-1:2013 Cl. 21 (operability and weather downtime), Annex E"]
NOT_ASSESSED = ["vessel_motions_and_mooring", "water_level_and_under_keel_limits", "forecast_uncertainty"]


def _meta(op, caveats, guessed):
    dflt = [f"{op.name}: reference period Tr = 2 x duration (no contingency given)"] if op.tr_defaulted else []
    return standards_meta(workflow="operations", standards=STANDARDS, datum="n/a",
                          guessed_inputs=[f"{op.name} limits"] if guessed else [],
                          defaulted_inputs=dflt,
                          not_assessed=NOT_ASSESSED, caveats=caveats)


def _guessed(op):
    return "guess" in op.source.lower()


def _record_vars(ops):
    need = set().union(*(o.needs() for o in ops))
    return need


def _load_offshore(folders, lon, lat, need):
    """Hourly offshore series with every variable the operations need."""
    base = ["hs"]
    if "dir" in need:
        base.append("dir")
    if "u10" in need:
        base += ["u10", "v10"]
    if "period" in need:
        for per in (("tp",), ("te",)):
            try:
                return EN.load_record(folders, lon, lat, tuple(base) + per)
            except SystemExit:
                continue
        raise SystemExit(f"a period limit needs tp or te in {folders}")
    return EN.load_record(folders, lon, lat, tuple(base))


def _months_filter(t, months):
    return np.isin(OP._months(t), months)


def _run(series_by_point, ops, months, out: Path, allow_coarse, caveats_extra, plots, site):
    rows = []
    for op in ops:
        for label, (t, s, cav) in series_by_point.items():
            keep = _months_filter(t, months)
            tt = t[keep]; ss = {k: v[keep] for k, v in s.items()}
            res = OP.analyse(tt, ss, op, label=label, allow_coarse=allow_coarse)
            res["site"] = site
            caveats = list(caveats_extra) + list(cav)
            OP.write_outputs(res, out / op.name / label, meta=_meta(op, caveats, _guessed(op)), plots=plots)
            a = res["annual"]
            worst = a["worst_month_wait_p90"] or {}
            rows.append(f"| {op.name} | {label} | {100 * a['workable']:.0f} | {100 * a['operability']:.0f} | "
                        f"{100 * a['downtime']:.0f} | {worst.get('month', '')} {OP.fmt_hours(worst.get('hours'))} | "
                        f"{a['longest_stoppage_h']['p50']:.0f} / {a['longest_stoppage_h']['max']:.0f} | {op.source} |")
            print(f"{op.name} at {label}: workable {100 * a['workable']:.0f}%, downtime for TR {op.tr_h} h "
                  f"{100 * a['downtime']:.0f}% -> {out / op.name / label}")
    md = [f"# Operations summary{', ' + site if site else ''}", "",
          "| Operation | Point | workable % | operability for TR % | downtime % | worst month P90 wait "
          "| longest stoppage per year median / max (h) | limits source |",
          "|---|---|---|---|---|---|---|---|", *rows, "",
          "Per-month tables and figures are in `<operation>/<point>/`."]
    (out / "operations_summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return 0


def offshore(a):
    cfg = OP.load_operations(a.ops)
    ops = cfg["operations"]
    t, x, (clat, clon) = _load_offshore(a.record, a.lon, a.lat, _record_vars(ops))
    print(f"ERA5 cell {clat:.2f}N {clon:.2f}E: {len(t)} samples {str(t[0])[:10]} to {str(t[-1])[:10]}, "
          f"variables {', '.join(x)}")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cav = [f"offshore ERA5 cell {clat:.2f}, {clon:.2f}; ERA5 treated as truth (no bias correction)"]
    return _run({"OFFSHORE": (t, x, cav)}, ops, cfg["months"], out, a.allow_coarse, [], not a.no_plot,
                cfg["site"] or a.site)


def nearshore(a):
    cfg = OP.load_operations(a.ops)
    ops = cfg["operations"]
    res_dir = Path(a.results)
    pts = sorted(p.parent.name for p in (res_dir / "points").glob("*/transfer.npz"))
    if not pts:
        raise SystemExit(f"no points/<name>/transfer.npz in {res_dir}: rerun scripts/wave_energy.py maps")
    want = cfg.get("points")
    if want:
        missing = [p for p in want if p not in pts and p != "OFFSHORE"]
        if missing:
            raise SystemExit(f"points {missing} not in {res_dir}/points (have {pts})")
        pts = [p for p in pts if p in want]
    need = _record_vars(ops)
    hourly = None
    if a.record:
        if a.lon is None or a.lat is None:
            meta = json.loads((res_dir.parent / "states.json").read_text(encoding="utf-8")) if (res_dir.parent / "states.json").is_file() else {}
            cell = meta.get("era5_cell") or {}
            a.lon = a.lon if a.lon is not None else cell.get("lon")
            a.lat = a.lat if a.lat is not None else cell.get("lat")
            if a.lon is None:
                raise SystemExit("--record needs --lon/--lat (or states.json next to the results folder)")
        base = ("hs", "dir") + (("u10", "v10") if "u10" in need else ())
        for per in (("te",), ("tp",)):
            try:
                hourly = EN.load_record(a.record, a.lon, a.lat, base + per)
                break
            except SystemExit:
                continue
        if hourly is None:
            raise SystemExit(f"--record needs hs, dir and te or tp in {a.record}")
    series = {}
    for nm in pts:
        z = np.load(res_dir / "points" / nm / "transfer.npz")
        cav = [f"nearshore point {nm} ({float(z['depth']):.0f} m) from stationary single-peak SWAN sea states; "
               "no local wind or tide in the states unless the energy run used --wind",
               "wind limits use the offshore ERA5 wind unchanged"]
        if hourly is not None:
            t, x, _ = hourly
            te = x["te"] if "te" in x else EN.te_from_tp(x["tp"])
            ok = np.isfinite(x["hs"]) & np.isfinite(te) & np.isfinite(x["dir"])
            ok &= (x["hs"] > 0) & (te > 0)      # a measured 0 may be "no data": left out
            ran = z["ran"].astype(bool)
            states = [{"hs": h, "te": e, "dir": d} for h, e, d in zip(z["state_hs"][ran], z["state_te"][ran], z["state_dir"][ran])]
            idx = np.flatnonzero(ran)
            asg = np.zeros(len(t), int)
            asg[ok] = idx[EN.assign_states(x["hs"][ok], te[ok], x["dir"][ok], states)]
            hs = np.where(ok, z["kh"][asg] * x["hs"], np.nan)
            ten = np.where(ok, z["kt"][asg] * te, np.nan)
            calm = ok & ((hs <= 0) | (ten <= 0))
            if "state_dry" in z.files:                 # dry by depth; else wet with no waves (Hs 0)
                dry = ok & z["state_dry"][asg]
                calm &= ~dry
            else:                                      # results of an older maps run: not told apart
                dry, calm = calm, np.zeros(len(t), bool)
            s = {"hs": np.where(dry, np.nan, np.where(calm, 0.0, hs)), "te": np.where(dry | calm, np.nan, ten),
                 "dir": np.where(np.isfinite(z["near_dir"][asg]), z["near_dir"][asg], x["dir"]), "calm": calm}
            if "u10" in x:
                s["u10"], s["v10"] = x["u10"], x["v10"]
            cav.append("hourly offshore record mapped onto the SWAN states (nearest state in Hs, Te, direction)")
            ndry, ncalm = int(dry.sum()), int(calm.sum())
        else:
            if "u10" in need:
                raise SystemExit("a wind limit at nearshore points needs --record with u10,v10")
            t = z["time"].astype("datetime64[h]")
            s = {"hs": z["hs"], "te": z["te"], "dir": np.where(np.isfinite(z["dir"]), z["dir"], np.nan),
                 "calm": z["hs"] == 0}                     # maps writes 0 where no waves reach the point
            ndry, ncalm = int(z["dry"].sum()), int((z["hs"] == 0).sum())
        if ndry:
            cav.append(f"{ndry} record samples are dry at this point and left out")
        if ncalm:
            cav.append(f"{ncalm} record samples have no waves at this point and count as Hs 0")
        series[nm] = (t, s, cav)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    return _run(series, ops, cfg["months"], out, a.allow_coarse, [], not a.no_plot, cfg["site"] or a.site)


def main(argv=None):
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("offshore", help="weather windows at the ERA5 cell")
    o.add_argument("record", nargs="+", help="era5-record folder(s) (hourly)")
    o.add_argument("--lon", type=float, required=True)
    o.add_argument("--lat", type=float, required=True)
    n = sub.add_parser("nearshore", help="weather windows at the wave-energy output points")
    n.add_argument("results", help="the folder `wave_energy.py maps` wrote (with points/<name>/transfer.npz)")
    n.add_argument("--record", nargs="+", help="hourly era5-record folder(s) to map onto the SWAN states")
    n.add_argument("--lon", type=float); n.add_argument("--lat", type=float)
    for p in (o, n):
        p.add_argument("--ops", required=True, help="operations YAML (limits with their source)")
        p.add_argument("--site", default="")
        p.add_argument("--allow-coarse", action="store_true",
                       help="accept a record coarser than hourly (values held; persistence approximate)")
        p.add_argument("--no-plot", action="store_true")
        p.add_argument("--style", default=None, help="figure style theme name or YAML path")
        p.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if a.style:
        from swanagent import style
        style.use(a.style)
    try:
        return offshore(a) if a.cmd == "offshore" else nearshore(a)
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    sys.exit(main())
