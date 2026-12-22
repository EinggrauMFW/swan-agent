#!/usr/bin/env python3
"""Compare two runs of one site, without and with obstacles (breakwaters): what they shelter.

  python scripts/compare_obstacles.py NO_OBST_RUN_GRID OBST_RUN_GRID -o OUTDIR

Each argument is one grid's run folder (the one holding the obstacles, e.g. RUN/pratu_port).
Both runs must have the same grid, points and map output. Writes to OUTDIR:
  obstacles_points.md     Hs, mean period and direction at every point in both runs
  obstacles_compare.png   Hs without, Hs with, and the ratio with/without around the obstacles
  obstacles_summary.json  the numbers above
Time-varying runs: the table is for the storm peak (largest mean Hs over the points in the run
without obstacles), the figure for the map output nearest to it; both say their time.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from swanagent import style
from swanagent.plots import load_run, _draw_land_and_depth, _draw_obstacles, _draw_points, _setup_xy_axes, \
    _draw_arrows, _hs_norm, MapData


def _peak(hs) -> int:
    """Time level with the largest mean Hs."""
    hs = np.asarray(hs, float).reshape(len(hs), -1)
    n = np.isfinite(hs).sum(axis=1)
    return int(np.argmax(np.nansum(hs, axis=1) / np.maximum(n, 1)))


def _same_times(a, b, what):
    if a.times != b.times:
        raise SystemExit(f"the two runs have different output times for the {what}")


def _points(run, k):
    if not run.points:
        return {}
    p = run.points[0]
    out = {}
    for i, n in enumerate(p.names):
        out[n] = {q: float(p.var[q][k, i]) for q in ("HS", "TM01", "DIR", "DEP") if q in p.var}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("without")
    ap.add_argument("with_")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--style", default=None, help="figure style theme name or YAML path")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    r0, r1 = load_run(a.without), load_run(a.with_)
    maps = bool(r0.maps and r1.maps and r1.obstacles)
    k = km = 0                       # time levels of the table and of the maps, the same in both runs
    peak = map_time = None
    if r0.points and r1.points:
        _same_times(r0.points[0], r1.points[0], "points")
        if r0.points[0].times:
            k = _peak(r0.points[0].var["HS"])
            peak = r0.points[0].times[k]
    if maps:
        _same_times(r0.maps[0], r1.maps[0], "maps")
        mt = r0.maps[0].times
        if mt:
            km = _peak(r0.maps[0]["HS"]) if peak is None else \
                min(range(len(mt)), key=lambda i: abs((mt[i] - peak).total_seconds()))
            map_time = mt[km]
    p0, p1 = _points(r0, k), _points(r1, k)
    rows = ["| point | depth (m) | Hs without (m) | Hs with (m) | change | Tm01 with (s) | dir with (deg) |",
            "|---|---|---|---|---|---|---|"]
    summ = {"points": {}}
    if peak:
        summ["time"] = peak.isoformat()
    if map_time:
        summ["map_time"] = map_time.isoformat()
    for n in p1:
        if n not in p0:
            continue
        h0, h1 = p0[n]["HS"], p1[n]["HS"]
        ch = (h1 - h0) / h0 if h0 > 0 else float("nan")
        rows.append(f"| {n} | {p1[n].get('DEP', float('nan')):.1f} | {h0:.2f} | {h1:.2f} | {ch:+.0%} | "
                    f"{p1[n].get('TM01', float('nan')):.1f} | {p1[n].get('DIR', float('nan')):.0f} |")
        summ["points"][n] = {"hs_without": round(h0, 3), "hs_with": round(h1, 3), "change": round(ch, 3),
                             "depth": round(p1[n].get("DEP", float("nan")), 2)}
    if peak:
        rows += ["", f"At {peak:%Y-%m-%d %H:%M} UTC, the storm peak at the points in the run without obstacles."
                 + (f" The maps are for {map_time:%Y-%m-%d %H:%M} UTC, the nearest map output."
                    if map_time and map_time != peak else "")]
    (out / "obstacles_points.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    if maps:
        plt = style.use(a.style)
        from matplotlib.colors import Normalize
        m0, m1 = r0.maps[0], r1.maps[0]
        xy = np.vstack([np.asarray(o["line"], float) for o in r1.obstacles])
        (x0, y0), (x1, y1) = xy.min(axis=0), xy.max(axis=0)
        pad = 0.6 * max(x1 - x0, y1 - y0)
        ix = (m1.x >= x0 - pad) & (m1.x <= x1 + pad)
        iy = (m1.y >= y0 - pad) & (m1.y <= y1 + pad)

        def cut(m):
            return MapData(m.name, m.x[ix], m.y[iy], m.times[km:km + 1],
                           {q: v[km:km + 1][:, iy][:, :, ix] for q, v in m.var.items()})
        c0, c1 = cut(m0), cut(m1)
        norm = _hs_norm(c0, c1)
        fig, axs = plt.subplots(1, 3, figsize=(16, 5.4), layout="constrained")
        for ax, r, c, ttl in ((axs[0], r0, c0, "Hs without obstacles"), (axs[1], r1, c1, "Hs with obstacles")):
            pc = ax.pcolormesh(c.x, c.y, np.ma.masked_invalid(c["HS"][0]), shading="nearest",
                               cmap=style.cmap("hs"), norm=norm)
            _draw_land_and_depth(ax, r, c, contours=False)
            _draw_arrows(ax, r, c, c["HS"][0], c["DIR"][0] if c.has("DIR") else None, n_across=20)
            _draw_obstacles(ax, r1.obstacles, label=(ax is axs[1]))
            _draw_points(ax, r, c)
            _setup_xy_axes(ax, r, c.x, c.y)
            ax.set_title(ttl, loc="left")
        fig.colorbar(pc, ax=axs[:2], shrink=0.85, pad=0.02).set_label("Hs (m)")
        with np.errstate(all="ignore"):
            ratio = c1["HS"][0] / c0["HS"][0]
        ax = axs[2]
        pr = ax.pcolormesh(c1.x, c1.y, np.ma.masked_invalid(ratio), shading="nearest",
                           cmap=style.cmap("difference"), norm=Normalize(0, 2))
        _draw_land_and_depth(ax, r1, c1, contours=False)
        _draw_obstacles(ax, r1.obstacles, label=False)
        _draw_points(ax, r1, c1)
        _setup_xy_axes(ax, r1, c1.x, c1.y)
        ax.set_title("Hs with / without (blue: sheltered)", loc="left")
        fig.colorbar(pr, ax=ax, shrink=0.85, pad=0.02).set_label("ratio")
        when = ""
        if map_time:
            when = f"{map_time:%Y-%m-%d %H:%M} UTC"
            if peak:
                when += ", storm peak" if map_time == peak else \
                    f", the map output nearest the storm peak ({peak:%Y-%m-%d %H:%M} UTC, used in the table)"
            fig.suptitle(when)
        saved = style.save(fig, out / "obstacles_compare.png", close=True, meta={
            "figure_id": "D2",
            "caption": "Hs without obstacles, with obstacles, and transmission/sheltering ratio"
                       + (f" at {when}." if when else "."),
            "units": {"Hs": "m", "ratio": "-"},
            "source_footer": "Source: SWAN 41.51 obstacle comparison",
        })
        summ["figure"] = saved.name
    (out / "obstacles_summary.json").write_text(json.dumps(summ, indent=2), encoding="utf-8")
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
