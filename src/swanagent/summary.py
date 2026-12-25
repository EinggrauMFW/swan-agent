"""Wave summary of a finished run: Hs, period and direction at the output locations.

Reads the .swn to learn which tables exist and what location set each one uses,
then reports:
  - point sets (POINTS): one row per point, with the point's coordinates;
  - curves, frames and the computational grid: min / mean / max of Hs and where
    the maximum is;
  - named zones (``zones:`` in the request, saved as zones.json): mean, max and 90th
    percentile Hs over the wet map cells inside each polygon.
Time-varying (non-stationary) tables with a TIME column: the rows show the last time
level, and each point (or the whole curve/frame) also gets the highest Hs of the run and
when it happened.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np


from swancheck import parsers as P

PERIODS = ("TPS", "RTP", "TM01", "TM02", "PER", "RPER", "TMM10")   # first found = headline period
DIRS = ("DIR", "PDIR")
EXTRA = ("DEP", "TM01", "PDIR", "DSPR", "TM02", "WLEN", "SETUP", "QB")


@dataclass
class PointRow:
    name: str
    x: float | None
    y: float | None
    hs: float | None
    period: float | None
    direction: float | None
    extra: dict = field(default_factory=dict)
    peak: dict | None = None        # time-varying runs: {hs, time, period, direction} at max Hs


@dataclass
class TableSummary:
    file: str
    location: str
    kind: str                     # points | curve | frame | grid
    period_name: str | None
    dir_name: str | None
    rows: list[PointRow] = field(default_factory=list)     # points only
    stats: dict = field(default_factory=dict)              # curve/frame/grid
    note: str = ""
    times: list[str] = field(default_factory=list)         # time-varying runs: output times
    zones: list[dict] = field(default_factory=list)        # map tables: Hs statistics per named zone


def _f(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _point_coords(run_dir: Path, info: dict) -> list[tuple[float, float]]:
    args = info.get("args", [])
    if args and args[0].upper().startswith("FILE") and len(args) > 1:
        p = run_dir / args[1]
        out = []
        if p.exists():
            for line in p.read_text(errors="replace", encoding="utf-8").splitlines():
                tok = line.split("$", 1)[0].split()
                if len(tok) >= 2:
                    try:
                        out.append((float(tok[0]), float(tok[1])))
                    except ValueError:
                        pass
        return out
    nums = []
    for a in args:
        try:
            nums.append(float(a))
        except ValueError:
            pass
    return list(zip(nums[0::2], nums[1::2]))


def _point_names(run_dir: Path, sname: str, n: int) -> list[str]:
    """Optional names file written by the request builder: <sname>.names, one per line."""
    p = run_dir / f"{sname}.names"
    if p.exists():
        names = [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        if len(names) == n:
            return names
    return [f"{sname}#{i + 1}" for i in range(n)]


def swan_time_text(v) -> str | None:
    """20240308.063000 (as float or text) -> '2024-03-08 06:30'."""
    if v is None:
        return None
    t = f"{float(v):.6f}"
    hh, mm = t[9:11], t[11:13]
    return f"{t[0:4]}-{t[4:6]}-{t[6:8]} {hh}:{mm}"


def minutes(t):
    """SWAN times (YYYYMMDD.HHMMSS) cut to the minute, as ``swan_time_text`` prints them."""
    return np.floor(np.asarray(t, float) * 1e4 + 1e-3) / 1e4


def _time_levels(tab) -> tuple[np.ndarray, list]:
    """Row index -> time-level index, and the list of distinct times in file order."""
    tv = minutes(tab["TIME"])
    uniq = list(dict.fromkeys(tv.tolist()))
    pos = {t: i for i, t in enumerate(uniq)}
    return np.array([pos[t] for t in tv]), uniq


def summarize(run_dir: str | Path, swn_name: str) -> list[TableSummary]:
    run_dir = Path(run_dir)
    swn = P.parse_swn(run_dir / swn_name)
    out: list[TableSummary] = []
    for t in swn.tables:
        if not t.fname or not (run_dir / t.fname).exists():
            continue
        try:
            tab = P.parse_table(run_dir / t.fname, None if t.header else P.expand_quantities(t.quantities))
        except Exception:  # noqa: BLE001
            continue
        if not tab.has("HS") or tab.data.shape[0] == 0:
            continue
        per = next((q for q in PERIODS if tab.has(q)), None)
        dr = next((q for q in DIRS if tab.has(q)), None)
        info = swn.points.get(t.sname, {})
        typ = info.get("type", "")
        kind = {"POIN": "points", "CURV": "curve", "FRAM": "frame"}.get(typ, "grid")
        ts = TableSummary(t.fname, t.sname, kind, per, dr)
        data = tab.data
        cols = {c: i for i, c in enumerate(tab.columns)}
        level, times = (_time_levels(tab) if tab.has("TIME") else (None, []))
        if len(times) > 1:
            ts.times = [swan_time_text(x) for x in times]
            ts.note = f"{len(times)} output times {ts.times[0]} to {ts.times[-1]}; rows show the last"
        if kind == "points":
            xy = _point_coords(run_dir, info)
            n = len(xy) or data.shape[0]
            full = data
            if data.shape[0] > n and data.shape[0] % n == 0:
                data = data[-n:]
                if not ts.times:
                    ts.note = "last time level"
            names = _point_names(run_dir, t.sname, data.shape[0])
            cols = {c: i for i, c in enumerate(tab.columns)}
            for i in range(data.shape[0]):
                x, y = (xy[i] if i < len(xy) else (None, None))
                if "XP" in cols:
                    x, y = data[i, cols["XP"]], data[i, cols["YP"]]
                ts.rows.append(PointRow(
                    names[i], _f(x), _f(y), _f(data[i, cols["HS"]]),
                    _f(data[i, cols[per]]) if per else None,
                    _f(data[i, cols[dr]]) if dr else None,
                    {q: _f(data[i, cols[q]]) for q in EXTRA if q in cols and q not in (per, dr)}))
                if ts.times and full.shape[0] == n * len(times):
                    seg = full[i::n]
                    hs = seg[:, cols["HS"]]
                    if np.isfinite(hs).any():
                        k = int(np.nanargmax(hs))
                        ts.rows[-1].peak = {"hs": _f(hs[k]), "time": swan_time_text(seg[k, cols["TIME"]]),
                                            "period": _f(seg[k, cols[per]]) if per else None,
                                            "direction": _f(seg[k, cols[dr]]) if dr else None}
        else:
            allhs = tab["HS"]
            zones = _load_zones(run_dir) if kind in ("frame", "grid") and tab.has("XP") and tab.has("YP") else []
            if zones:
                ts.zones = zone_stats(zones, tab["XP"], tab["YP"], allhs,
                                      level if ts.times else None, times if ts.times else None,
                                      tab[per] if per else None)
            if ts.times:
                last = level == len(times) - 1
                data = data[last]
            hs = data[:, cols["HS"]]
            ok = ~np.isnan(hs)
            if not ok.any():
                ts.note = "all points dry or exception"
            else:
                i = int(np.nanargmax(hs))
                s = {"n_wet": int(ok.sum()), "n": int(hs.size), "hs_min": float(np.nanmin(hs)),
                     "hs_mean": float(np.nanmean(hs)), "hs_max": float(hs[i])}
                for c in ("DIST", "XP", "YP"):
                    if c in cols:
                        s[f"at_max_{c.lower()}"] = _f(data[i, cols[c]])
                if per:
                    s[f"{per.lower()}_at_max"] = _f(data[i, cols[per]])
                    s[f"{per.lower()}_mean"] = float(np.nanmean(data[:, cols[per]]))
                if dr:
                    s[f"{dr.lower()}_at_max"] = _f(data[i, cols[dr]])
                if ts.times and np.isfinite(allhs).any():
                    k = int(np.nanargmax(allhs))
                    s["run_hs_max"] = float(allhs[k])
                    s["run_hs_max_time"] = swan_time_text(tab["TIME"][k])
                    for c in ("DIST", "XP", "YP"):
                        if c in cols:
                            s[f"run_max_{c.lower()}"] = _f(tab[c][k])
                ts.stats = s
        out.append(ts)
    return out


def _load_zones(run_dir: Path) -> list[dict]:
    p = run_dir / "zones.json"
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def zone_stats(zones: list[dict], x: np.ndarray, y: np.ndarray, hs: np.ndarray,
               level: np.ndarray | None = None, times: list | None = None,
               period: np.ndarray | None = None) -> list[dict]:
    """Hs statistics over the wet cells (Hs not NaN) inside each zone. Cells are equally
    weighted (regular and curvilinear map frames have near-equal cells; on an unstructured
    mesh this is a node average). With time levels: stats at the last level, plus the run's
    highest zone-mean and zone-max Hs and when they happened."""
    from .bathyedit import inside
    out = []
    for z in zones:
        polys = [np.asarray(p, float) for p in z.get("polygons", [])]
        m_all = inside(x, y, polys) if polys else np.zeros(x.shape, bool)
        res = {"name": z.get("name")}
        last = m_all if level is None else (m_all & (level == level.max()))
        h = hs[last]
        ok = np.isfinite(h)
        res["n_cells"] = int(last.sum())
        res["n_wet"] = int(ok.sum())
        if ok.any():
            hw = h[ok]
            i = int(np.argmax(hw))
            res |= {"hs_mean": float(hw.mean()), "hs_max": float(hw[i]), "hs_p90": float(np.percentile(hw, 90)),
                    "hs_min": float(hw.min()), "at_max_xp": float(x[last][ok][i]), "at_max_yp": float(y[last][ok][i])}
            if period is not None:
                pw = period[last][ok]
                if np.isfinite(pw).any():
                    res["period_mean"] = float(np.nanmean(pw))
        else:
            res["note"] = ("no map cell inside the polygon: smaller than a cell or outside the map"
                           if not res["n_cells"] else "all cells inside are dry")
        if level is not None and times and len(times) > 1:
            best_mean, best_max = None, None
            for k in range(int(level.max()) + 1):
                hk = hs[m_all & (level == k)]
                hk = hk[np.isfinite(hk)]
                if not hk.size:
                    continue
                if best_mean is None or hk.mean() > best_mean[0]:
                    best_mean = (float(hk.mean()), k)
                if best_max is None or hk.max() > best_max[0]:
                    best_max = (float(hk.max()), k)
            if best_mean:
                res["run_hs_mean_max"], res["run_hs_mean_max_time"] = best_mean[0], swan_time_text(times[best_mean[1]])
                res["run_hs_max"], res["run_hs_max_time"] = best_max[0], swan_time_text(times[best_max[1]])
        out.append(res)
    return out


def _fmt(v, nd=2):
    return "-" if v is None else f"{v:.{nd}f}"


def to_text(summaries: list[TableSummary], convention: str | None = None,
            coordinates: str | None = None) -> str:
    lines = []
    nd_xy = 4 if coordinates == "spherical" else 1
    xh, yh = ("lon", "lat") if coordinates == "spherical" else ("x", "y")
    dnote = {"nautical": "deg, coming from, clockwise from N",
             "cartesian": "deg, going to, counter-clockwise from x-axis"}.get(convention or "cartesian")
    for s in summaries:
        head = f"{s.file} ({s.kind} '{s.location}')" + (f", {s.note}" if s.note else "")
        lines.append(head)
        if s.kind == "points":
            ex = [q for q in ("TM01", "PDIR", "DSPR", "DEP", "QB") if any(q in r.extra for r in s.rows)]
            lines.append(f"  {'point':<12}{xh:>11}{yh:>11}{'Hs m':>8}{(s.period_name or 'T') + ' s':>9}"
                         f"{(s.dir_name or 'Dir'):>8}" + "".join(f"{q:>8}" for q in ex))
            for r in s.rows:
                lines.append(f"  {r.name:<12}{_fmt(r.x, nd_xy):>11}{_fmt(r.y, nd_xy):>11}{_fmt(r.hs):>8}"
                             f"{_fmt(r.period):>9}{_fmt(r.direction, 1):>8}"
                             + "".join(f"{_fmt(r.extra.get(q), 1 if q in ('PDIR', 'DSPR') else 2):>8}" for q in ex))
            if any(r.peak for r in s.rows):
                lines.append(f"  highest Hs of the run:")
                lines.append(f"  {'point':<12}{'Hs m':>8}{(s.period_name or 'T') + ' s':>9}{(s.dir_name or 'Dir'):>8}  time (UTC)")
                for r in s.rows:
                    if r.peak:
                        p = r.peak
                        lines.append(f"  {r.name:<12}{_fmt(p['hs']):>8}{_fmt(p['period']):>9}"
                                     f"{_fmt(p['direction'], 1):>8}  {p['time']}")
        elif s.stats:
            st = s.stats
            def _w(v, k):
                return f"{v:.{nd_xy if k in ('xp', 'yp') else 0}f}"
            where = ", ".join(f"{k[7:]}={_w(v, k[7:])}" for k, v in st.items() if k.startswith("at_max_") and v is not None)
            lines.append(f"  Hs min/mean/max {st['hs_min']:.2f}/{st['hs_mean']:.2f}/{st['hs_max']:.2f} m"
                         f" over {st['n_wet']}/{st['n']} wet points; max at {where or '?'}")
            if s.period_name:
                p = s.period_name.lower()
                lines.append(f"  {s.period_name} at max {_fmt(st.get(p + '_at_max'))} s, mean {_fmt(st.get(p + '_mean'))} s")
            if s.dir_name:
                lines.append(f"  {s.dir_name} at max {_fmt(st.get(s.dir_name.lower() + '_at_max'), 1)}")
            if "run_hs_max" in st:
                rw = ", ".join(f"{k[8:]}={_w(v, k[8:])}" for k, v in st.items() if k.startswith("run_max_") and v is not None)
                lines.append(f"  highest Hs of the run {st['run_hs_max']:.2f} m at {st['run_hs_max_time']} UTC ({rw})")
        else:
            lines.append(f"  {s.note}")
        for z in s.zones:
            if "hs_mean" in z:
                lines.append(f"  zone {z['name']}: Hs mean/p90/max {z['hs_mean']:.2f}/{z['hs_p90']:.2f}/"
                             f"{z['hs_max']:.2f} m over {z['n_wet']} wet cells"
                             + (f" ({z['n_cells'] - z['n_wet']} dry)" if z['n_cells'] > z['n_wet'] else "")
                             + f"; max at {_fmt(z['at_max_xp'], nd_xy)}, {_fmt(z['at_max_yp'], nd_xy)}")
            else:
                lines.append(f"  zone {z['name']}: {z.get('note', 'no data')}")
            if "run_hs_mean_max" in z:
                lines.append(f"    highest zone-mean Hs {z['run_hs_mean_max']:.2f} m at {z['run_hs_mean_max_time']} UTC, "
                             f"highest Hs {z['run_hs_max']:.2f} m at {z['run_hs_max_time']} UTC")
    if summaries:
        lines.append(f"Directions in {dnote}.")
    return "\n".join(lines)


def to_dict(summaries: list[TableSummary]) -> list[dict]:
    return [asdict(s) for s in summaries]
