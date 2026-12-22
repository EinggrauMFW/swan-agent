#!/usr/bin/env python3
"""Compare two runs of one request, without and with tide: what the water level does to Hs.

  python scripts/compare_tide.py NOTIDE_RUN TIDE_RUN -o OUTDIR [--grid pratu_harb]

Each run folder is what `swanagent request` wrote (nested runs in sub-folders; --grid picks
one by name, `.` is the main grid; default the finest). Writes to OUTDIR:
  tide_points.md         per point: depth, tide range, max Hs both runs, Hs change at high
                         and low water, largest change
  tide_timeseries.png    water level, Hs (both runs) and Hs change at the points
  tide_dhs_maps.png      map of the Hs change at the high and the low water nearest the
                         storm peak (needs the map output of both runs)
  tide_summary.json      the numbers above
The first 24 h (spin-up of the swell field) are left out when at least 12 h, about one tide,
remain after them; shorter runs use every hour, and the table says so.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from swanagent import style
from swancheck.parsers import parse_table


SPINUP_H = 24.0        # left out of the statistics ...
MIN_LEFT_H = 12.0      # ... when at least this much of the run remains


def _grid_dir(run: Path, grid: str | None) -> Path:
    if grid == ".":
        return run
    if grid:
        d = run / grid
        if not d.is_dir():
            raise SystemExit(f"{d} not found")
        return d
    subs = sorted(p for p in run.iterdir() if p.is_dir() and list(p.glob("*_pts.tab")))
    return subs[-1] if subs else run


def _t(v) -> datetime:
    return datetime.strptime(f"{v:015.6f}", "%Y%m%d.%H%M%S")


def _points(d: Path):
    tab = parse_table(next(d.glob("*_pts.tab")))
    names = (d / "PTS.names").read_text(encoding="utf-8").split()
    n = len(names)
    t = tab["TIME"].reshape(-1, n)[:, 0]
    get = lambda q: tab[q].reshape(-1, n) if tab.has(q) else None
    return names, [_t(x) for x in t], {q: get(q) for q in ("HS", "DEP", "WATLEV", "TM01", "DIR")}


def _map(d: Path):
    f = next(d.glob("*_map.tab"), None)
    if f is None:
        return None
    tab = parse_table(f)
    tt = tab["TIME"]
    times = np.unique(tt)
    n = int(np.sum(tt == times[0]))
    r = lambda q: tab[q].reshape(len(times), n) if tab.has(q) else None
    return {"time": [_t(x) for x in times], "x": r("XP")[0], "y": r("YP")[0], "hs": r("HS"),
            "dep": r("DEP"), "wl": r("WATLEV")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("notide")
    ap.add_argument("tide")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--grid")
    ap.add_argument("--style", default=None, help="figure style theme name or YAML path")
    a = ap.parse_args(argv)
    plt = style.use(a.style)
    NO_TIDE, TIDE = style.series(0), style.series(1)
    INK, MUTED = style.color("coast"), style.color("muted")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    d0, d1 = _grid_dir(Path(a.notide), a.grid), _grid_dir(Path(a.tide), a.grid)
    names, t0, p0 = _points(d0)
    names1, t1, p1 = _points(d1)
    if names != names1 or t0 != t1:
        raise SystemExit("the two runs have different points or output times")
    if p1["WATLEV"] is None:
        raise SystemExit(f"{d1} has no WATLEV output: is it the run with tide?")
    wl = p1["WATLEV"]
    hs0, hs1 = p0["HS"], p1["HS"]
    dhs = hs1 - hs0
    # skip the first day (spin-up of the swell field) if the run is long enough
    hours = np.array([(t - t0[0]).total_seconds() / 3600 for t in t0])
    skip = SPINUP_H if hours[-1] >= SPINUP_H + MIN_LEFT_H else 0.0
    keep = hours >= skip

    rows, summary = [], {"grid": d1.name, "skipped_hours": skip, "points": {}}
    for i, n in enumerate(names):
        h0, h1, w, dd = hs0[keep, i], hs1[keep, i], wl[keep, i], dhs[keep, i]
        if np.all(~np.isfinite(h0)) or np.nanmax(h0) <= 0:
            rows.append(f"| {n} | dry | | | | | | |")
            continue
        k = int(np.nanargmax(h0))
        hi, lo = w > np.nanpercentile(w, 80), w < np.nanpercentile(w, 20)
        rel = lambda m: float(np.nanmean(dd[m] / np.maximum(h0[m], 1e-3)) * 100)
        kx = int(np.nanargmax(np.abs(dd)))
        s = {"depth_m": float(np.nanmean(p0["DEP"][keep, i])), "tide_min": float(np.nanmin(w)),
             "tide_max": float(np.nanmax(w)), "hs_max_notide": float(np.nanmax(h0)),
             "hs_max_tide": float(np.nanmax(h1)), "dhs_at_storm_peak": float(dd[k]),
             "dhs_high_water_pct": rel(hi), "dhs_low_water_pct": rel(lo),
             "dhs_largest": float(dd[kx]), "dhs_largest_time": t0[np.nonzero(keep)[0][kx]].isoformat()}
        summary["points"][n] = s
        rows.append(f"| {n} | {s['depth_m']:.1f} m | {s['tide_min']:+.2f} to {s['tide_max']:+.2f} m | "
                    f"{s['hs_max_notide']:.2f} m | {s['hs_max_tide']:.2f} m | {s['dhs_high_water_pct']:+.1f}% | "
                    f"{s['dhs_low_water_pct']:+.1f}% | {s['dhs_largest']:+.2f} m ({s['dhs_largest_time'][5:16]}) |")
    md = ["| point | depth (no tide) | water level | max Hs, no tide | max Hs, tide | Hs change near high water "
          "| near low water | largest change (UTC) |", "|---|---|---|---|---|---|---|---|"] + rows
    md += ["", "High/low water: hours with the level in the top/bottom 20% at that point, "
           + ("after the first day. " if skip else
              f"over the whole run: with {hours[-1]:g} h it is too short to leave out the first day, "
              "so the first hours may still hold model spin-up. ")
           + "Change = tide run minus no-tide run."]
    (out / "tide_points.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # ---- time series: one column per point (up to 6), three rows sharing time
    show = [i for i, n in enumerate(names) if n in summary["points"]][:6]
    if show:
        fig, ax = plt.subplots(3, len(show), figsize=(max(7.0, 3.2 * len(show)), 7), sharex=True, squeeze=False,
                               gridspec_kw={"height_ratios": [1, 2, 1.2]})
        for c, i in enumerate(show):
            ax[0, c].plot(t0, wl[:, i], color=MUTED, lw=1.5)
            ax[0, c].set_title(f"{names[i]} ({summary['points'][names[i]]['depth_m']:.0f} m)", fontsize=9, color=INK)
            ax[1, c].plot(t0, hs0[:, i], color=NO_TIDE, lw=2, label="no tide")
            ax[1, c].plot(t0, hs1[:, i], color=TIDE, lw=2, label="with tide")
            ax[2, c].axhline(0, color=style.color("border"), lw=1)
            ax[2, c].plot(t0, dhs[:, i], color=INK, lw=1.5)
            for r in range(3):
                ax[r, c].grid(color=style.color("grid"), lw=0.6)
                ax[r, c].tick_params(labelsize=7, colors=MUTED)
                for sp in ax[r, c].spines.values():
                    sp.set_color(style.color("border"))
            ax[2, c].tick_params(axis="x", rotation=45)
        ax[0, 0].set_ylabel("water level (m)", fontsize=8)
        ax[1, 0].set_ylabel("Hs (m)", fontsize=8)
        ax[2, 0].set_ylabel("Hs change (m)\ntide minus no tide", fontsize=8)
        ax[1, 0].legend(fontsize=8, frameon=False)
        fig.suptitle(f"Effect of the tide on wave height ({d1.name} grid)", fontsize=11, color=INK)
        fig.tight_layout()
        style.save(fig, out / "tide_timeseries.png", close=True, meta={
            "figure_id": "H1",
            "caption": f"Water level and tide effect on Hs at output points ({d1.name} grid).",
            "units": {"wl": "m", "Hs": "m", "dHs": "m"},
            "source_footer": "Source: SWAN 41.51 tide sensitivity",
        })
    else:
        print("no wet output point: no time-series figure")

    # ---- maps of the Hs change at high and low water near the storm peak
    m0, m1 = _map(d0), _map(d1)
    if m0 and m1 and m1["wl"] is not None and m0["time"] == m1["time"]:
        mt = m1["time"]
        mean_hs = np.nanmean(np.where(m0["hs"] > 0, m0["hs"], np.nan), axis=1)
        kp = int(np.nanargmax(mean_hs))
        wl_mean = np.nanmean(m1["wl"], axis=1)
        win = [k for k in range(len(mt)) if abs((mt[k] - mt[kp]).total_seconds()) <= 13 * 3600]
        khi = max(win, key=lambda k: wl_mean[k])
        klo = min(win, key=lambda k: wl_mean[k])
        dmap = m1["hs"] - m0["hs"]
        wet = (m0["hs"] > 0) & (m1["hs"] > 0)
        x, y = m0["x"], m0["y"]
        nx = len(np.unique(np.round(x, 7)))
        ny = len(x) // nx
        X, Y = x.reshape(ny, nx), y.reshape(ny, nx)
        lim = max(0.05, float(np.nanpercentile(np.abs(np.where(wet[[khi, klo]], dmap[[khi, klo]], np.nan)), 99)))
        cmap = style.cmap("difference")
        fig, ax = plt.subplots(1, 2, figsize=(11, 5), sharey=True)
        for c, (k, lab) in enumerate([(khi, "high water"), (klo, "low water")]):
            Z = np.where(wet[k], dmap[k], np.nan).reshape(ny, nx)
            dry = (~wet[k]).reshape(ny, nx)
            ax[c].contourf(X, Y, np.where(dry, 1, np.nan), levels=[0.5, 1.5], colors=[style.color("land")])
            pm = ax[c].pcolormesh(X, Y, Z, cmap=cmap, norm=style.norm("difference", -lim, lim), shading="auto")
            ax[c].set_title(f"{lab}: {mt[k]:%d %b %H:%M} UTC, level {wl_mean[k]:+.2f} m", fontsize=10, color=INK)
            ax[c].set_aspect(1 / np.cos(np.radians(np.mean(y))))
            ax[c].tick_params(labelsize=7, colors=MUTED)
        cb = fig.colorbar(pm, ax=ax, shrink=0.85)
        cb.set_label("Hs change (m), tide minus no tide", fontsize=9)
        fig.suptitle(f"Hs change from the tide around the storm peak ({mt[kp]:%d %b %H:%M} UTC), "
                     f"{d1.name} grid; land grey", fontsize=11, color=INK)
        style.save(fig, out / "tide_dhs_maps.png", close=True, meta={
            "figure_id": "B10",
            "caption": f"Hs change from tide at high and low water around storm peak ({d1.name} grid).",
            "units": {"dHs": "m", "wl": "m"},
            "source_footer": "Source: SWAN 41.51 tide sensitivity",
        })
        summary["maps"] = {"peak": mt[kp].isoformat(), "high_water": mt[khi].isoformat(),
                           "low_water": mt[klo].isoformat(),
                           "dhs_p99_abs_m": lim,
                           "wet_cells_changed_over_5pct_high": float(np.mean(
                               np.abs(dmap[khi][wet[khi]]) > 0.05 * m0["hs"][khi][wet[khi]]) * 100),
                           "wet_cells_changed_over_5pct_low": float(np.mean(
                               np.abs(dmap[klo][wet[klo]]) > 0.05 * m0["hs"][klo][wet[klo]]) * 100)}
        # how much the tide changes Hs by water depth, near the storm peak
        bins = [0, 2, 5, 10, 20, 50]
        lines = ["", "Hs change by depth around the storm peak (wet cells, mean of |tide - no tide| / Hs, "
                 "and the share of cells changed by more than 5%):", "",
                 "| depth (no tide) | cells | high water | low water | >5% at high | >5% at low |",
                 "|---|---|---|---|---|---|"]
        summary["by_depth"] = []
        for lo_, hi_ in zip(bins[:-1], bins[1:]):
            row = {"depth": f"{lo_}-{hi_} m"}
            for k, lab in ((khi, "high"), (klo, "low")):
                d_ = m0["dep"][k]
                sel = wet[k] & (d_ >= lo_) & (d_ < hi_) & (m0["hs"][k] > 0.05)
                r_ = np.abs(dmap[k][sel]) / m0["hs"][k][sel]
                row["cells"] = int(sel.sum())
                row[f"mean_{lab}_pct"] = float(np.mean(r_) * 100) if sel.any() else None
                row[f"over5_{lab}_pct"] = float(np.mean(r_ > 0.05) * 100) if sel.any() else None
            summary["by_depth"].append(row)
            f_ = lambda v: "-" if v is None else f"{v:.1f}%"
            lines.append(f"| {row['depth']} | {row['cells']} | {f_(row['mean_high_pct'])} | {f_(row['mean_low_pct'])} "
                         f"| {f_(row['over5_high_pct'])} | {f_(row['over5_low_pct'])} |")
        lines.append(f"\nHigh water {mt[khi]:%d %b %H:%M} (mean level {wl_mean[khi]:+.2f} m), low water "
                     f"{mt[klo]:%d %b %H:%M} ({wl_mean[klo]:+.2f} m), storm peak {mt[kp]:%d %b %H:%M} UTC.")
        with open(out / "tide_points.md", "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    (out / "tide_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print((out / "tide_points.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
