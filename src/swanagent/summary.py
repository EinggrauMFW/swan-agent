"""Wave summary of a finished run: Hs, period and direction at the output locations.

Reads the .swn to learn which tables exist and what location set each one uses,
then reports:
  - point sets (POINTS): one row per point, with the point's coordinates;
  - curves, frames and the computational grid: min / mean / max of Hs and where
    the maximum is.
Non-stationary tables keep only the last time level (marked in the summary).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np


from swancheck import parsers as P

PERIODS = ("TPS", "RTP", "TM01", "TM02", "PER", "RPER", "TMM10")   # first found = headline period
DIRS = ("DIR", "PDIR")
EXTRA = ("DEP", "TM01", "PDIR", "DSPR", "TM02", "WLEN", "SETUP")


@dataclass
class PointRow:
    name: str
    x: float | None
    y: float | None
    hs: float | None
    period: float | None
    direction: float | None
    extra: dict = field(default_factory=dict)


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
            for line in p.read_text(errors="replace").splitlines():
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
        names = [l.strip() for l in p.read_text().splitlines() if l.strip()]
        if len(names) == n:
            return names
    return [f"{sname}#{i + 1}" for i in range(n)]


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
        if kind == "points":
            xy = _point_coords(run_dir, info)
            n = len(xy) or data.shape[0]
            if data.shape[0] > n and data.shape[0] % n == 0:
                data = data[-n:]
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
        else:
            hs = tab["HS"]
            ok = ~np.isnan(hs)
            if not ok.any():
                ts.note = "all points dry or exception"
            else:
                i = int(np.nanargmax(hs))
                s = {"n_wet": int(ok.sum()), "n": int(hs.size), "hs_min": float(np.nanmin(hs)),
                     "hs_mean": float(np.nanmean(hs)), "hs_max": float(hs[i])}
                for c in ("DIST", "XP", "YP"):
                    if tab.has(c):
                        s[f"at_max_{c.lower()}"] = _f(tab[c][i])
                if per:
                    s[f"{per.lower()}_at_max"] = _f(tab[per][i])
                    s[f"{per.lower()}_mean"] = float(np.nanmean(tab[per]))
                if dr:
                    s[f"{dr.lower()}_at_max"] = _f(tab[dr][i])
                ts.stats = s
        out.append(ts)
    return out


def _fmt(v, nd=2):
    return "-" if v is None else f"{v:.{nd}f}"


def to_text(summaries: list[TableSummary], convention: str | None = None) -> str:
    lines = []
    dnote = {"nautical": "deg, coming from, clockwise from N",
             "cartesian": "deg, going to, counter-clockwise from x-axis"}.get(convention or "cartesian")
    for s in summaries:
        head = f"{s.file} ({s.kind} '{s.location}')" + (f", {s.note}" if s.note else "")
        lines.append(head)
        if s.kind == "points":
            ex = [q for q in ("TM01", "PDIR", "DSPR", "DEP") if any(q in r.extra for r in s.rows)]
            lines.append(f"  {'point':<12}{'x':>11}{'y':>11}{'Hs m':>8}{(s.period_name or 'T') + ' s':>9}"
                         f"{(s.dir_name or 'Dir'):>8}" + "".join(f"{q:>8}" for q in ex))
            for r in s.rows:
                lines.append(f"  {r.name:<12}{_fmt(r.x, 1):>11}{_fmt(r.y, 1):>11}{_fmt(r.hs):>8}"
                             f"{_fmt(r.period):>9}{_fmt(r.direction, 1):>8}"
                             + "".join(f"{_fmt(r.extra.get(q), 1 if q in ('PDIR', 'DSPR') else 2):>8}" for q in ex))
        elif s.stats:
            st = s.stats
            where = ", ".join(f"{k[7:]}={v:.0f}" for k, v in st.items() if k.startswith("at_max_") and v is not None)
            lines.append(f"  Hs min/mean/max {st['hs_min']:.2f}/{st['hs_mean']:.2f}/{st['hs_max']:.2f} m"
                         f" over {st['n_wet']}/{st['n']} wet points; max at {where or '?'}")
            if s.period_name:
                p = s.period_name.lower()
                lines.append(f"  {s.period_name} at max {_fmt(st.get(p + '_at_max'))} s, mean {_fmt(st.get(p + '_mean'))} s")
            if s.dir_name:
                lines.append(f"  {s.dir_name} at max {_fmt(st.get(s.dir_name.lower() + '_at_max'), 1)}")
        else:
            lines.append(f"  {s.note}")
    if summaries:
        lines.append(f"Directions in {dnote}.")
    return "\n".join(lines)


def to_dict(summaries: list[TableSummary]) -> list[dict]:
    return [asdict(s) for s in summaries]
