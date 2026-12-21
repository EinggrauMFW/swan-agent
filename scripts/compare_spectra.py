#!/usr/bin/env python3
"""ERA5 2D spectra vs ERA5 wave parameters at the SWAN boundary, and what it does inside.

  python scripts/compare_spectra.py --era5 ERA5.nc --spectra SPEC.grib -o OUTDIR \\
      [--param-run RUN_A --spectra-run RUN_B [--grid pratu_harb]] [--bbox LON0 LAT0 LON1 LAT1]

1. Input check (needs only the two data files): at every ERA5 cell along the open sides,
   Hs, peak period and mean direction integrated from the 2D spectra against ERA5's own
   parameters (swh, pp1d, mwd). Hs should agree to a few percent; a large bias means the
   spectra were decoded wrongly. It also counts the hours with two wave systems (two
   spectral peaks more than 45 deg or a factor 1.5 in frequency apart), which a single
   JONSWAP from Hs/Tp/dir cannot represent.
2. Run comparison (with both run folders): Hs, Tm01 and direction at the output points,
   parametric boundary run vs spectral boundary run.

Writes boundary_check.md, points_compare.md, spectra_compare.png, boundary_spectrum.png and
spectra_summary.json to OUTDIR.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from swanagent import era5spec as E5
from swanagent import style


def angdiff(a, b):
    return (np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0


def two_systems(e, f, d):
    """True where a spectrum (freq, dir) has a second peak with at least 20% of the main
    peak's density, separated by >45 deg or a factor 1.5 in frequency."""
    from scipy.ndimage import maximum_filter
    pk = (e == maximum_filter(e, size=3, mode=("nearest", "wrap"))) & (e > 0)
    fi, di = np.nonzero(pk)
    if len(fi) < 2:
        return False
    v = e[fi, di]
    o = np.argsort(v)[::-1]
    f0, d0, v0 = f[fi[o[0]]], d[di[o[0]]], v[o[0]]
    for k in o[1:]:
        if v[k] < 0.2 * v0:
            break
        if abs(angdiff(d[di[k]], d0)) > 45 or max(f[fi[k]], f0) / min(f[fi[k]], f0) > 1.5:
            return True
    return False


def boundary_check(era5_nc, spec_file, bbox, start=None, end=None):
    import xarray as xr
    sp = E5.open_spectra(spec_file, start, end)
    e5 = xr.open_dataset(era5_nc)
    lon0, lat0, lon1, lat1 = bbox
    lons, lats = sp.longitude.values, sp.latitude.values
    # ERA5 cells nearest the S, E and W sides (the open sides at Pelabuhan Ratu)
    cells = set()
    for x in np.arange(lon0, lon1 + 1e-9, 0.25):
        cells.add(("S", int(np.argmin(abs(lats - lat0))), int(np.argmin(abs(lons - x)))))
    for y in np.arange(lat0, lat1 + 1e-9, 0.25):
        cells.add(("W", int(np.argmin(abs(lats - y))), int(np.argmin(abs(lons - lon0)))))
        cells.add(("E", int(np.argmin(abs(lats - y))), int(np.argmin(abs(lons - lon1)))))
    times = sp.time.values
    has_mwp = "mean_wave_period" in e5
    rows = []
    allr = {"hs_ratio": [], "hs_diff_pct": [], "tm10_ratio": [], "tm10_diff_pct": [], "tp_diff": [], "dir_diff": []}
    nbi, ntot = 0, 0
    for side, i, j in sorted(cells):
        if not sp.wet.values[i, j]:
            continue
        lon, lat = float(lons[j]), float(lats[i])
        p = E5.integrate(sp.efth.values[:, i, j], sp.freq.values, sp.dir.values)
        q = e5.sel(latitude=lat, longitude=lon, method="nearest").sel(time=times, method="nearest")
        hs = q["significant_height_of_combined_wind_waves_and_swell"].values
        tp = q["peak_wave_period"].values
        md = q["mean_wave_direction"].values
        mwp = q["mean_wave_period"].values if has_mwp else np.full_like(hs, np.nan)
        ok = np.isfinite(hs) & (hs > 0.1)
        if not ok.any():
            continue
        r = p["hs"][ok] / hs[ok]
        hs_pct = (p["hs"][ok] - hs[ok]) / hs[ok] * 100.0
        ok_tm = ok & np.isfinite(mwp) & (mwp > 0) & np.isfinite(p["tm10"])
        tm_r = p["tm10"][ok_tm] / mwp[ok_tm] if ok_tm.any() else np.array([])
        tm_pct = (p["tm10"][ok_tm] - mwp[ok_tm]) / mwp[ok_tm] * 100.0 if ok_tm.any() else np.array([])
        dt = p["tp"][ok] - tp[ok]
        dd = angdiff(p["dir"][ok], md[ok])
        bi = sum(two_systems(sp.efth.values[k, i, j], sp.freq.values, sp.dir.values) for k in np.nonzero(ok)[0])
        nbi += bi
        ntot += int(ok.sum())
        allr["hs_ratio"] += list(r)
        allr["hs_diff_pct"] += list(hs_pct)
        allr["tm10_ratio"] += list(tm_r)
        allr["tm10_diff_pct"] += list(tm_pct)
        allr["tp_diff"] += list(dt)
        allr["dir_diff"] += list(dd)
        rows.append({"side": side, "lon": lon, "lat": lat, "hours": int(ok.sum()),
                     "hs_max_param": float(np.nanmax(hs)), "hs_max_spec": float(np.nanmax(p["hs"])),
                     "hs_ratio_mean": float(np.mean(r)), "hs_diff_pct_mean": float(np.mean(hs_pct)),
                     "tm10_ratio_mean": float(np.mean(tm_r)) if len(tm_r) else float("nan"),
                     "tm10_diff_pct_mean": float(np.mean(tm_pct)) if len(tm_pct) else float("nan"),
                     "tp_diff_mean": float(np.mean(dt)),
                     "dir_diff_mean": float(np.mean(dd)), "dir_diff_absmax": float(np.max(abs(dd))),
                     "two_systems_pct": 100.0 * bi / ok.sum()})
    a = {k: np.array(v) for k, v in allr.items()}
    tm_pct_arr = a["tm10_diff_pct"]
    tm_r_arr = a["tm10_ratio"]
    summ = {"cells": len(rows), "hours": ntot,
            "hs_ratio_mean": float(a["hs_ratio"].mean()), "hs_ratio_p5": float(np.percentile(a["hs_ratio"], 5)),
            "hs_ratio_p95": float(np.percentile(a["hs_ratio"], 95)),
            "hs_diff_pct_mean": float(a["hs_diff_pct"].mean()),
            "hs_diff_pct_p5": float(np.percentile(a["hs_diff_pct"], 5)),
            "hs_diff_pct_p95": float(np.percentile(a["hs_diff_pct"], 95)),
            "tm10_ratio_mean": float(tm_r_arr.mean()) if len(tm_r_arr) else float("nan"),
            "tm10_diff_pct_mean": float(tm_pct_arr.mean()) if len(tm_pct_arr) else float("nan"),
            "tm10_diff_pct_p5": float(np.percentile(tm_pct_arr, 5)) if len(tm_pct_arr) else float("nan"),
            "tm10_diff_pct_p95": float(np.percentile(tm_pct_arr, 95)) if len(tm_pct_arr) else float("nan"),
            "tp_diff_median": float(np.median(a["tp_diff"])),
            "dir_diff_mean": float(a["dir_diff"].mean()), "dir_diff_absp95": float(np.percentile(abs(a["dir_diff"]), 95)),
            "two_systems_pct": 100.0 * nbi / max(ntot, 1)}
    return rows, summ, sp


def _t(v) -> datetime:
    return datetime.strptime(f"{v:015.6f}", "%Y%m%d.%H%M%S")


def _grid_dir(run: Path, grid: str | None) -> Path:
    if grid in (None, "."):
        return run
    return run / grid


def _points(d: Path):
    from swancheck.parsers import parse_table
    tab = parse_table(next(d.glob("*_pts.tab")))
    names = (d / "PTS.names").read_text(encoding="utf-8").split()
    n = len(names)
    t = [_t(x) for x in tab["TIME"].reshape(-1, n)[:, 0]]
    get = lambda q: tab[q].reshape(-1, n) if tab.has(q) else None
    return names, t, {q: get(q) for q in ("HS", "TM01", "DIR", "RTP", "DEP")}


def run_compare(ra: Path, rb: Path, grid):
    da, db = _grid_dir(ra, grid), _grid_dir(rb, grid)
    na, ta, pa = _points(da)
    nb, tb, pb = _points(db)
    if na != nb or ta != tb:
        raise SystemExit("the two runs have different points or output times")
    keep = np.array([(t - ta[0]).total_seconds() >= 86400 for t in ta])     # skip the first day
    if keep.sum() < 2:                                                         # short test runs
        keep[:] = True
    rows = []
    for i, n in enumerate(na):
        ha, hb = pa["HS"][keep, i], pb["HS"][keep, i]
        if not np.nanmax(ha) > 0:
            continue
        k = int(np.nanargmax(ha))
        wet = (ha > 0.05) & (hb > 0.05)
        rows.append({"point": n, "depth": float(np.nanmean(pa["DEP"][keep, i])),
                     "hs_max_param": float(np.nanmax(ha)), "hs_max_spec": float(np.nanmax(hb)),
                     "hs_diff_pct_mean": float(np.mean((hb[wet] - ha[wet]) / ha[wet]) * 100),
                     "hs_diff_pct_at_peak": float((hb[k] - ha[k]) / ha[k] * 100),
                     "tm01_diff_mean": float(np.nanmean(pb["TM01"][keep, i][wet] - pa["TM01"][keep, i][wet])),
                     "dir_diff_mean": float(np.mean(angdiff(pb["DIR"][keep, i][wet], pa["DIR"][keep, i][wet])))})
    return da.name if grid not in (None, ".") else "bay", na, ta, pa, pb, rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--era5", required=True, help="ERA5 wave/wind parameters netCDF (swanagent.fetch era5)")
    ap.add_argument("--spectra", required=True, help="ERA5 2D spectra GRIB (swanagent.fetch era5-spectra)")
    ap.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("LON0", "LAT0", "LON1", "LAT1"),
                    help="the coarse grid's lon/lat box (its S, E and W sides are checked)")
    ap.add_argument("--param-run")
    ap.add_argument("--spectra-run")
    ap.add_argument("--grid", action="append", help="nested grid folder(s) to compare, '.' = main grid")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--style", default=None, help="figure style theme name or YAML path")
    a = ap.parse_args(argv)
    plt = style.use(a.style)
    PARAM, SPEC = style.series(0), style.series(1)
    INK, MUTED = style.color("coast"), style.color("muted")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, summ, sp = boundary_check(a.era5, a.spectra, a.bbox)
    md = ["# ERA5 2D spectra vs ERA5 wave parameters at the boundary", "",
          f"{summ['cells']} ERA5 cells along the S, E and W sides, {summ['hours']} cell-hours.", "",
          f"- Hs from the spectra vs ERA5 swh: mean {summ['hs_diff_pct_mean']:+.2f}% "
          f"(ratio {summ['hs_ratio_mean']:.3f}, 5-95%: {summ['hs_diff_pct_p5']:+.1f}% to {summ['hs_diff_pct_p95']:+.1f}%)",
          f"- Tm-1,0 from the spectra vs ERA5 mwp: mean {summ['tm10_diff_pct_mean']:+.2f}% "
          f"(ratio {summ['tm10_ratio_mean']:.3f}, 5-95%: {summ['tm10_diff_pct_p5']:+.1f}% to {summ['tm10_diff_pct_p95']:+.1f}%)",
          f"- peak period, spectra minus pp1d: median {summ['tp_diff_median']:+.2f} s",
          f"- mean direction, spectra minus mwd: mean {summ['dir_diff_mean']:+.1f} deg, "
          f"95% within {summ['dir_diff_absp95']:.1f} deg",
          f"- hours with two wave systems in the spectrum: {summ['two_systems_pct']:.0f}%", "",
          "| side | lon | lat | hours | max Hs (swh) | max Hs (spectra) | Hs diff | Tm-1,0 diff | Tp diff (s) | dir diff (deg) | two systems |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['side']} | {r['lon']:.2f} | {r['lat']:.2f} | {r['hours']} | {r['hs_max_param']:.2f} | "
                  f"{r['hs_max_spec']:.2f} | {r['hs_diff_pct_mean']:+.2f}% | {r['tm10_diff_pct_mean']:+.2f}% | "
                  f"{r['tp_diff_mean']:+.2f} | {r['dir_diff_mean']:+.1f} | {r['two_systems_pct']:.0f}% |")
    (out / "boundary_check.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    result = {"boundary": summ, "boundary_cells": rows}

    # spectrum at the offshore boundary cell at its peak Hs
    i = int(np.argmin(abs(sp.latitude.values - a.bbox[1])))
    j = int(np.argmin(abs(sp.longitude.values - (a.bbox[0] + a.bbox[2]) / 2)))
    if not sp.wet.values[i, j]:
        wi, wj = np.nonzero(sp.wet.values)
        k = np.argmin((wi - i) ** 2 + (wj - j) ** 2)
        i, j = wi[k], wj[k]
    p = E5.integrate(sp.efth.values[:, i, j], sp.freq.values, sp.dir.values)
    k = int(np.nanargmax(p["hs"]))
    e = sp.efth.values[k, i, j]
    th = np.radians(np.append(sp.dir.values, sp.dir.values[0] + 360))
    fig = plt.figure(figsize=(5.5, 5))
    ax = fig.add_subplot(projection="polar")
    ax.set_theta_zero_location("N"); ax.set_theta_direction(-1)
    E = np.concatenate([e, e[:, :1]], axis=1)
    cs = ax.contourf(th, sp.freq.values, E, levels=np.linspace(E.max() * 0.02, E.max(), 12),
                     cmap=style.cmap("spectrum"))
    ax.set_rlim(0, 0.25); ax.tick_params(labelsize=7, colors=MUTED)
    fig.colorbar(cs, ax=ax, shrink=0.7, label="m2/Hz/deg")
    ax.set_title(f"ERA5 spectrum {sp.longitude.values[j]:.2f}E {abs(sp.latitude.values[i]):.2f}S, "
                 f"{str(sp.time.values[k])[:16]} UTC\nHs {p['hs'][k]:.2f} m, direction waves come FROM, "
                 "radius = frequency (Hz)", fontsize=9, color=INK)
    style.save(fig, out / "boundary_spectrum.png", close=True, meta={
        "figure_id": "I3",
        "caption": "Peak ERA5 2D boundary spectrum (nautical coming-from).",
        "units": {"E": "m2/Hz/deg", "f": "Hz"},
        "direction_convention": "nautical coming-from (clockwise from N)",
        "source_footer": "Source: ERA5 2D wave spectra",
    })

    if a.param_run and a.spectra_run:
        lines = ["# Parametric vs spectral boundary: SWAN output at the points", "",
                 "First day skipped (spin-up). Differences are spectral run minus parametric run.", ""]
        result["points"] = {}
        for grid in a.grid or ["."]:
            gname, names, t, pa, pb, prow = run_compare(Path(a.param_run), Path(a.spectra_run), grid)
            result["points"][gname] = prow
            lines += [f"## {gname} grid", "",
                      "| point | depth | max Hs param | max Hs spectra | Hs diff mean | Hs diff at peak | Tm01 diff | dir diff |",
                      "|---|---|---|---|---|---|---|---|"]
            for r in prow:
                lines.append(f"| {r['point']} | {r['depth']:.0f} m | {r['hs_max_param']:.2f} m | {r['hs_max_spec']:.2f} m | "
                             f"{r['hs_diff_pct_mean']:+.1f}% | {r['hs_diff_pct_at_peak']:+.1f}% | "
                             f"{r['tm01_diff_mean']:+.2f} s | {r['dir_diff_mean']:+.1f} deg |")
            lines.append("")
            show = [names.index(r["point"]) for r in prow][:6]
            fig, ax = plt.subplots(3, len(show), figsize=(max(7.0, 3.2 * len(show)), 7), sharex=True, squeeze=False)
            for c, ii in enumerate(show):
                for r_, q, lab in ((0, "HS", "Hs (m)"), (1, "TM01", "Tm01 (s)"), (2, "DIR", "dir from (deg)")):
                    ax[r_, c].plot(t, pa[q][:, ii], color=PARAM, lw=1.8, label="parametric (Hs, Tp, dir)")
                    ax[r_, c].plot(t, pb[q][:, ii], color=SPEC, lw=1.8, label="2D spectra")
                    ax[r_, c].grid(color=style.color("grid"), lw=0.6)
                    ax[r_, c].tick_params(labelsize=7, colors=MUTED)
                    if c == 0:
                        ax[r_, c].set_ylabel(lab, fontsize=8)
                ax[0, c].set_title(names[ii], fontsize=9, color=INK)
                ax[2, c].tick_params(axis="x", rotation=45)
            ax[0, 0].legend(fontsize=7, frameon=False)
            fig.suptitle(f"ERA5 boundary as parameters vs as 2D spectra ({gname} grid)", fontsize=11, color=INK)
            fig.tight_layout()
            style.save(fig, out / f"spectra_compare_{gname}.png", close=True, meta={
                "figure_id": "I3",
                "caption": f"Parametric vs 2D spectral boundary comparison ({gname} grid).",
                "units": {"Hs": "m", "Tm01": "s", "dir": "deg"},
                "direction_convention": "nautical coming-from (clockwise from N)",
                "source_footer": "Source: SWAN 41.51 + ERA5",
            })
        (out / "points_compare.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "spectra_summary.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    print((out / "boundary_check.md").read_text(encoding="utf-8"))
    if (out / "points_compare.md").exists():
        print((out / "points_compare.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
