"""Operational weather windows and downtime from an hourly wave (and wind) record.

One method for any site (see docs/kb/operations.md and docs/kb/guides/weather-windows-global.md):

- ``workable``: an hour is workable when every limit of the operation is met (Hs, Tp or Te,
  wind; wave limits optionally only inside a direction sector). Limits always come from the
  user, with their source; this module has no default limits, vessel tables or alpha tables.
- ``runs``: windows (workable runs) and stoppages (non-workable runs). Runs never cross a gap
  in the record: missing hours or a time step other than 1 h end the run.
- ``feasible``: an operation needing a reference period TR (operation time plus contingency)
  can start at hour t when the next TR hours are all workable and contiguous.
- ``waiting_time``: hours from each hour to the next feasible start.
- ``analyse``: all of the above by calendar month, with P10/P50/P90 across years.

Persistence depends on the sampling interval (Jenkins 2002), so it is computed from hourly
data only; ``to_hourly`` refuses coarser records unless asked to hold values.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from swanagent.energy import MONTHS, SEASONS, TE_OVER_TP
from swanagent.names import unsafe_name

LIMIT_KEYS = ("hs_max", "tp_max", "tp_min", "te_max", "te_min", "wind_max", "dir_from")
WINDOW_HOURS = (6, 12, 24, 48, 72)      # window lengths always reported, besides the operation's own
MIN_MONTH_COVERAGE = 0.8                 # share of valid hours a year-month needs to enter the across-year spread
HOUR = np.timedelta64(1, "h")


# --------------------------------------------------------------------------- operations file

@dataclass
class Operation:
    name: str
    limits: dict
    duration_h: float
    contingency_h: float | None = None
    alpha: float | None = None
    source: str = ""
    notes: list = field(default_factory=list)

    @property
    def tr_h(self) -> int:
        """Reference period TR = duration + contingency (2 x duration when no contingency is given)."""
        c = self.contingency_h if self.contingency_h is not None else self.duration_h
        return int(math.ceil(self.duration_h + c))

    @property
    def tr_defaulted(self) -> bool:
        return self.contingency_h is None

    def needs(self) -> set:
        """Record variables the limits need (``hs`` always)."""
        v = {"hs"}
        lim = self.limits
        if any(k in lim for k in ("tp_max", "tp_min", "te_max", "te_min")):
            v.add("period")
        if "wind_max" in lim:
            v |= {"u10", "v10"}
        if "dir_from" in lim:
            v.add("dir")
        return v

    def to_dict(self) -> dict:
        return {"name": self.name, "limits": self.limits, "duration_h": self.duration_h,
                "contingency_h": self.contingency_h, "tr_h": self.tr_h, "tr_defaulted": self.tr_defaulted,
                "alpha": self.alpha, "source": self.source}


def parse_operation(d: dict) -> Operation:
    """One entry of the ``operations`` list, checked: limits and source are required."""
    if not isinstance(d, dict) or not d.get("name"):
        raise ValueError("every operation needs a name")
    name = str(d["name"])
    why = unsafe_name(name)             # the results go to <out>/<name>/
    if why:
        raise ValueError(f"operation name {name!r} {why}; rename the operation")
    lim = {k: v for k, v in (d.get("limits") or {}).items() if v is not None}
    bad = set(lim) - set(LIMIT_KEYS)
    if bad:
        raise ValueError(f"operation {name}: unknown limit(s) {sorted(bad)}; allowed {list(LIMIT_KEYS)}")
    if not lim:
        raise ValueError(f"operation {name}: no limits given (there are no default limits)")
    if "dir_from" in lim:
        sec = lim["dir_from"]
        if not (isinstance(sec, (list, tuple)) and len(sec) == 2):
            raise ValueError(f"operation {name}: dir_from must be [from_deg, to_deg] (clockwise)")
        lim["dir_from"] = [float(sec[0]) % 360, float(sec[1]) % 360]
        if set(lim) == {"dir_from"}:
            raise ValueError(f"operation {name}: dir_from needs a wave limit to apply to")
    for k in set(lim) - {"dir_from"}:
        lim[k] = float(lim[k])
    src = str(d.get("source") or "").strip()
    if not src:
        raise ValueError(f"operation {name}: 'source' is required (where the limits come from, "
                         f"e.g. 'vessel spec sheet' or 'GUESSED example')")
    dur = d.get("duration_h")
    if dur is None or float(dur) <= 0:
        raise ValueError(f"operation {name}: duration_h (hours, > 0) is required")
    cont = d.get("contingency_h")
    alpha = d.get("alpha")
    if alpha is not None and not 0 < float(alpha) <= 1:
        raise ValueError(f"operation {name}: alpha must be in (0, 1]")
    return Operation(name=name, limits=lim, duration_h=float(dur),
                     contingency_h=None if cont is None else float(cont),
                     alpha=None if alpha is None else float(alpha), source=src)


def load_operations(path) -> dict:
    """Read an operations YAML: ``{site, operations: [...], points, months}``."""
    import yaml
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    ops = [parse_operation(o) for o in (raw.get("operations") or [])]
    if not ops:
        raise ValueError(f"{path}: no operations")
    names = [o.name.lower() for o in ops]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: operation names must be unique (upper and lower case are the same)")
    months = raw.get("months", "all")
    if months in (None, "all"):
        months = list(range(1, 13))
    else:
        months = [MONTHS.index(m[:3].title()) + 1 if isinstance(m, str) else int(m) for m in months]
    return {"site": raw.get("site", ""), "operations": ops, "points": raw.get("points"),
            "months": months}


# --------------------------------------------------------------------------- record handling

def sampling_hours(time) -> float:
    t = np.asarray(time, "datetime64[h]")
    if len(t) < 2:
        return 1.0
    return float(np.median(np.diff(t) / HOUR))


def to_hourly(time, series: dict, allow_coarse: bool = False):
    """Return ``(time, series, sampling_h)`` on an hourly axis.

    Hourly input is returned as it is. A coarser record is refused unless ``allow_coarse``;
    then every value is held for its own interval (no interpolation), never across a gap
    longer than the record's step.
    """
    t = np.asarray(time, "datetime64[h]")
    dt = sampling_hours(t)
    if dt <= 1.0:
        return t, {k: np.asarray(v, float) for k, v in series.items()}, dt
    if not allow_coarse:
        raise ValueError(f"record is {dt:g}-hourly; persistence needs hourly data "
                         f"(fetch hourly, or pass allow_coarse / --allow-coarse to hold values)")
    step = int(round(dt))
    nt = np.concatenate([t[i] + np.arange(step) * HOUR for i in range(len(t))])
    out = {k: np.repeat(np.asarray(v, float), step) for k, v in series.items()}
    # drop held hours that run into the next sample (irregular steps)
    keep = np.ones(len(nt), bool)
    keep[:-1] = np.diff(nt) > np.timedelta64(0, "h")
    return nt[keep], {k: v[keep] for k, v in out.items()}, dt


def _in_sector(d, sec):
    a, b = sec
    d = np.asarray(d, float) % 360
    return (d >= a) & (d <= b) if a <= b else (d >= a) | (d <= b)


def workable(series: dict, limits: dict, alpha: float | None = None, spectrum: str = "jonswap"):
    """Hourly workable flag and the valid-data mask: ``(w, valid, notes)``.

    ``series``: ``hs`` and as needed ``tp`` or ``te``, ``dir``, ``u10`` and ``v10`` (or ``wind``).
    ``alpha`` multiplies ``hs_max`` (planned operations). A ``dir_from`` sector makes the wave
    limits (Hs, period) apply only to hours whose wave direction lies inside it; wind limits
    apply always. ``calm`` (optional) marks the hours when no waves reach the point; with ``hs`` 0
    they pass the period and direction limits, which they have no value for. Without it, as for an
    offshore or measured record, a missing period or direction is missing data.
    """
    notes = []
    hs = np.asarray(series["hs"], float)
    n = len(hs)
    valid = np.isfinite(hs)
    no_waves = (np.asarray(series.get("calm", np.zeros(n)), float) > 0) & (hs == 0)
    wave_ok = np.ones(n, bool)
    other_ok = np.ones(n, bool)
    if "hs_max" in limits:
        lim = limits["hs_max"] * (alpha if alpha else 1.0)
        wave_ok &= hs <= lim
    ratio = TE_OVER_TP[spectrum]
    tp = series.get("tp"); te = series.get("te")
    for key in ("tp_max", "tp_min", "te_max", "te_min"):
        if key not in limits:
            continue
        want = key[:2]
        x = tp if want == "tp" else te
        if x is None:
            other = te if want == "tp" else tp
            if other is None:
                raise ValueError(f"limit {key} needs tp or te in the record")
            other = np.asarray(other, float)
            x = other / ratio if want == "tp" else other * ratio
            notes.append(f"{key}: {want.upper()} derived from {'Te' if want == 'tp' else 'Tp'} "
                         f"with Te/Tp = {ratio} ({spectrum})")
        x = np.asarray(x, float)
        calm = no_waves & ~np.isfinite(x)
        valid &= np.isfinite(x) | calm
        wave_ok &= ((x <= limits[key]) if key.endswith("max") else (x >= limits[key])) | calm
    if "dir_from" in limits:
        if series.get("dir") is None:
            raise ValueError("limit dir_from needs dir in the record")
        d = np.asarray(series["dir"], float)
        valid &= np.isfinite(d) | no_waves
        wave_ok |= ~_in_sector(d, limits["dir_from"])
    if "wind_max" in limits:
        if series.get("wind") is not None:
            ws = np.asarray(series["wind"], float)
        elif series.get("u10") is not None and series.get("v10") is not None:
            ws = np.hypot(np.asarray(series["u10"], float), np.asarray(series["v10"], float))
        else:
            raise ValueError("limit wind_max needs u10 and v10 (or wind) in the record")
        valid &= np.isfinite(ws)
        other_ok &= ws <= limits["wind_max"]
    w = wave_ok & other_ok & valid
    return w, valid, notes


# --------------------------------------------------------------------------- runs, feasibility, waiting

def _segments(time, valid):
    """Index ranges [i0, i1) of contiguous hourly valid data."""
    t = np.asarray(time, "datetime64[h]")
    v = np.asarray(valid, bool)
    brk = np.ones(len(t), bool)                    # True where a new segment may start
    brk[1:] = (np.diff(t) != HOUR)
    segs, i = [], 0
    n = len(t)
    while i < n:
        if not v[i]:
            i += 1; continue
        j = i + 1
        while j < n and v[j] and not brk[j]:
            j += 1
        segs.append((i, j)); i = j
    return segs


def runs(time, w, valid):
    """Windows and stoppages: list of ``(start_index, length_h, workable)``, never across gaps."""
    w = np.asarray(w, bool)
    out = []
    for i0, i1 in _segments(time, valid):
        k = i0
        while k < i1:
            j = k + 1
            while j < i1 and w[j] == w[k]:
                j += 1
            out.append((k, j - k, bool(w[k])))
            k = j
    return out


def feasible(time, w, valid, tr_h: int) -> np.ndarray:
    """True at hours where an operation needing ``tr_h`` contiguous workable hours can start."""
    f = np.zeros(len(w), bool)
    for s, L, ok in runs(time, w, valid):
        if ok and L >= tr_h:
            f[s:s + L - tr_h + 1] = True
    return f


def waiting_time(time, feas, valid) -> np.ndarray:
    """Hours from each valid hour to the next feasible start (0 when feasible now).

    NaN after the last feasible start of the record (the wait is not known). Waits are counted
    in clock hours, including any data gap in between.
    """
    t = (np.asarray(time, "datetime64[h]") - np.datetime64("1970-01-01T00", "h")) / HOUR
    t = t.astype(float)
    feas = np.asarray(feas, bool)
    nxt = np.full(len(t), np.nan)
    last = np.nan
    for i in range(len(t) - 1, -1, -1):
        if feas[i]:
            last = t[i]
        nxt[i] = last
    wt = nxt - t
    wt[~np.asarray(valid, bool)] = np.nan
    return wt


# --------------------------------------------------------------------------- statistics

def _months(t):
    return (np.asarray(t, "datetime64[M]").astype(int) % 12) + 1


def _years(t):
    return np.asarray(t, "datetime64[Y]").astype(int) + 1970


def _pct(x, qs=(10, 50, 90)):
    x = np.asarray([v for v in x if np.isfinite(v)], float)
    if not len(x):
        return {f"p{q}": None for q in qs}
    return {f"p{q}": float(np.percentile(x, q)) for q in qs}


def _f(x):
    return None if x is None or not np.isfinite(x) else float(x)


def analyse(time, series: dict, op: Operation, label: str = "", allow_coarse: bool = False,
            spectrum: str = "jonswap", window_hours=WINDOW_HOURS) -> dict:
    """Workable share, windows, operability and waiting time by calendar month for one operation."""
    t, s, dt = to_hourly(time, series, allow_coarse=allow_coarse)
    w, valid, notes = workable(s, op.limits, None, spectrum)
    tr = op.tr_h
    if op.alpha:
        w_plan, _, _ = workable(s, op.limits, op.alpha, spectrum)
        notes.append(f"alpha {op.alpha:g} applied to hs_max for operability and waiting time "
                     f"(limit {op.limits.get('hs_max', float('nan')) * op.alpha:.2f} m)")
    else:
        w_plan = w
    feas = feasible(t, w_plan, valid, tr)
    wait = waiting_time(t, feas, valid)
    rr = runs(t, w, valid)
    mon = _months(t); yr = _years(t)
    years = sorted(set(yr[valid].tolist()))
    if dt > 1:
        notes.append(f"record is {dt:g}-hourly; values held for each interval, so window and "
                     f"stoppage lengths are approximate (persistence depends on sampling)")
    if op.tr_defaulted:
        notes.append(f"no contingency_h given: TR = 2 x duration_h = {tr} h")
    dset = sorted({int(round(op.duration_h)), tr, *window_hours})

    run_start_m = np.array([mon[r[0]] for r in rr], int) if rr else np.zeros(0, int)
    run_start_y = np.array([yr[r[0]] for r in rr], int) if rr else np.zeros(0, int)
    run_len = np.array([r[1] for r in rr], float) if rr else np.zeros(0)
    run_ok = np.array([r[2] for r in rr], bool) if rr else np.zeros(0, bool)

    monthly = []
    for m in range(1, 13):
        sel = (mon == m) & valid
        n = int(sel.sum())
        row = {"month": MONTHS[m - 1], "hours": n}
        if n == 0:
            monthly.append(row); continue
        row["workable"] = float(w[sel].mean())
        row["operability"] = float(feas[sel].mean())
        row["downtime"] = 1.0 - row["operability"]
        ws = wait[sel]
        row["wait_median_h"] = _f(np.nanmedian(ws)) if np.isfinite(ws).any() else None
        row["wait_p90_h"] = _f(np.nanpercentile(ws, 90)) if np.isfinite(ws).any() else None
        # across years
        per_w, per_o = [], []
        for y in years:
            sy = (mon == m) & (yr == y)
            hv = sy & valid
            if sy.sum() == 0 or hv.sum() < MIN_MONTH_COVERAGE * _hours_in_month(y, m):
                continue
            per_w.append(float(w[hv].mean())); per_o.append(float(feas[hv].mean()))
        row["workable_years"] = _pct(per_w)
        row["operability_years"] = _pct(per_o)
        row["n_years"] = len(per_w)
        # windows starting in this month, per year
        wins = {}
        for D in dset:
            counts = [int(np.sum((run_start_m == m) & (run_start_y == y) & run_ok & (run_len >= D)))
                      for y in years if any((mon == m) & (yr == y) & valid)]
            wins[str(D)] = {"mean": float(np.mean(counts)) if counts else None, **_pct(counts)}
        row["windows_per_month"] = wins
        st = run_len[(run_start_m == m) & ~run_ok]
        row["stoppage_mean_h"] = _f(st.mean()) if len(st) else 0.0
        row["stoppage_p90_h"] = _f(np.percentile(st, 90)) if len(st) else 0.0
        monthly.append(row)

    seasons = {}
    for sname, ms in SEASONS.items():
        sm = np.isin(run_start_m, ms)
        wl = run_len[sm & run_ok]; sl = run_len[sm & ~run_ok]
        seasons[sname] = {
            "window_lengths_h": {"n": int(len(wl)), **_pct(wl, (50, 90)), "max": _f(wl.max()) if len(wl) else None},
            "stoppage_lengths_h": {"n": int(len(sl)), **_pct(sl, (50, 90)), "max": _f(sl.max()) if len(sl) else None},
            "window_exceedance": _exceedance(wl), "stoppage_exceedance": _exceedance(sl),
        }
    longest = []
    for y in years:
        sl = run_len[(run_start_y == y) & ~run_ok]
        longest.append(float(sl.max()) if len(sl) else 0.0)
    worst = max((r for r in monthly if r.get("hours")), key=lambda r: r.get("wait_p90_h") or 0, default=None)
    annual = {
        "workable": float(w[valid].mean()) if valid.any() else None,
        "operability": float(feas[valid].mean()) if valid.any() else None,
        "downtime": float(1 - feas[valid].mean()) if valid.any() else None,
        "longest_stoppage_h": {"p50": _f(np.median(longest)) if longest else None,
                               "max": _f(max(longest)) if longest else None},
        "worst_month_wait_p90": None if worst is None else {"month": worst["month"], "hours": worst.get("wait_p90_h")},
    }
    return {
        "label": label, "operation": op.to_dict(),
        "record": {"start": str(t[0]), "end": str(t[-1]), "hours": int(len(t)), "valid_hours": int(valid.sum()),
                   "years": [years[0], years[-1]] if years else None, "sampling_h": dt},
        "window_hours": dset, "monthly": monthly, "seasons": seasons, "annual": annual,
        "longest_stoppage_per_year": dict(zip([str(y) for y in years], longest)), "notes": notes,
    }


def _hours_in_month(y, m) -> int:
    a = np.datetime64(f"{y:04d}-{m:02d}", "M")
    return int(((a + np.timedelta64(1, "M")).astype("datetime64[h]") - a.astype("datetime64[h]")) / HOUR)


def _exceedance(lengths, levels=(1, 3, 6, 12, 24, 48, 72, 120, 168, 336)):
    x = np.asarray(lengths, float)
    if not len(x):
        return {}
    return {str(L): float(np.mean(x >= L)) for L in levels}


# --------------------------------------------------------------------------- output

def fmt_hours(h) -> str:
    """Hours for tables: 'n/a' when unknown, '> 1 yr' beyond a year (no window that season)."""
    if h is None or not np.isfinite(h):
        return "n/a"
    return "> 1 yr" if h > 8766 else f"{h:.0f}"


def to_markdown(res: dict) -> str:
    op = res["operation"]
    lim = ", ".join(f"{k} {v}" for k, v in op["limits"].items())
    rec = res["record"]
    L = [f"# Operation `{op['name']}` at {res.get('label') or 'point'}", "",
         f"Limits: {lim}. Duration {op['duration_h']:g} h, reference period TR {op['tr_h']} h"
         + (" (2 x duration, no contingency given)" if op["tr_defaulted"] else "")
         + (f", alpha {op['alpha']:g}" if op.get("alpha") else "") + ".",
         f"Source of the limits: **{op['source']}**.", "",
         f"Record {rec['start'][:10]} to {rec['end'][:10]}, {rec['valid_hours']} valid hours, "
         f"sampling {rec['sampling_h']:g} h.", ""]
    a = res["annual"]
    L += [f"Whole year: workable {100 * a['workable']:.0f}% of hours, operability for TR "
          f"{100 * a['operability']:.0f}% of start hours (downtime {100 * a['downtime']:.0f}%). "
          f"Longest stoppage per year: median {a['longest_stoppage_h']['p50']:.0f} h, "
          f"max {a['longest_stoppage_h']['max']:.0f} h.", ""]
    D = str(op["tr_h"])
    L += ["| Month | workable % (P10–P90 across years) | operability for TR % (P10–P90) | downtime % "
          f"| windows ≥ {D} h per month (mean) | wait median / P90 (h) |",
          "|---|---|---|---|---|---|"]
    for r in res["monthly"]:
        if not r.get("hours"):
            L.append(f"| {r['month']} | no data | | | | |"); continue
        wy, oy = r["workable_years"], r["operability_years"]
        rng = lambda d: "" if d["p10"] is None else f" ({100 * d['p10']:.0f}–{100 * d['p90']:.0f})"  # noqa: E731
        win = r["windows_per_month"].get(D, {}).get("mean")
        wm = r.get("wait_median_h"); wp = r.get("wait_p90_h")
        L.append(f"| {r['month']} | {100 * r['workable']:.0f}{rng(wy)} | {100 * r['operability']:.0f}{rng(oy)} "
                 f"| {100 * r['downtime']:.0f} | {'' if win is None else f'{win:.1f}'} "
                 f"| {fmt_hours(wm)} / {fmt_hours(wp)} |")
    if res.get("notes"):
        L += ["", "Notes:", *[f"- {n}" for n in res["notes"]]]
    return "\n".join(L) + "\n"


def write_outputs(res: dict, out, meta: dict | None = None, plots: bool = True) -> list[Path]:
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    doc = dict(res)
    if meta:
        doc["standards_meta"] = meta
    files = [out / "operations.json", out / "operations.md"]
    files[0].write_text(json.dumps(doc, indent=1, default=float), encoding="utf-8")
    files[1].write_text(to_markdown(res), encoding="utf-8")
    if plots:
        try:
            files += plot_all(res, out)
        except ImportError:
            pass
    return files


def plot_all(res: dict, out, theme=None) -> list[Path]:
    from . import style
    plt = style.use(theme)
    out = Path(out)
    op = res["operation"]
    rows = [r for r in res["monthly"] if r.get("hours")]
    x = np.arange(len(rows)); names = [r["month"] for r in rows]
    sm = res.get("standards_meta") or {}
    base_meta = {
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "extrapolated": sm.get("extrapolated", []),
        "source_footer": "Source: swan-agent operations analysis",
    }
    files = []

    fig, ax = plt.subplots(figsize=(8, 4))
    for idx, (key, lab, off) in enumerate((("workable", "workable hours", -0.2),
                                           ("operability", f"start hours feasible for TR {op['tr_h']} h", 0.2))):
        v = np.array([100 * r[key] for r in rows])
        yrs = [r[f"{key}_years"] for r in rows]
        lo = np.array([100 * (y["p10"] if y["p10"] is not None else r[key]) for y, r in zip(yrs, rows)])
        hi = np.array([100 * (y["p90"] if y["p90"] is not None else r[key]) for y, r in zip(yrs, rows)])
        ax.bar(x + off, v, 0.4, color=style.series(idx, theme), label=lab)
        ax.errorbar(x + off, v, yerr=[np.clip(v - lo, 0, None), np.clip(hi - v, 0, None)], fmt="none",
                    ecolor=style.color("coast", theme), capsize=2, lw=0.8)
    ax.set_xticks(x, names); ax.set_ylim(0, 100); ax.set_ylabel("% of hours")
    ax.set_title(f"{op['name']} at {res.get('label') or 'point'} (bars: P10–P90 across years)")
    ax.legend(fontsize=8, loc="lower left"); fig.tight_layout()
    files.append(style.save(fig, out / "monthly_operability.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "E5_mon",
        "caption": f"Monthly workability and operability for {op['name']} (TR {op['tr_h']} h).",
        "units": {"operability": "%"},
    }))

    fig, ax = plt.subplots(figsize=(8, 4))
    med = [r.get("wait_median_h") or np.nan for r in rows]; p90 = [r.get("wait_p90_h") or np.nan for r in rows]
    ax.plot(x, med, marker="o", color=style.series(0, theme), ls=style.line_style(0, theme), label="median")
    ax.plot(x, p90, "s--", color=style.series(1, theme), label="P90")
    ax.set_xticks(x, names); ax.set_ylabel("hours"); ax.set_title(f"Waiting time to start {op['name']} (TR {op['tr_h']} h)")
    ax.legend(fontsize=8); fig.tight_layout()
    files.append(style.save(fig, out / "waiting_time.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "E5",
        "caption": f"Median and P90 waiting time to start {op['name']} (TR {op['tr_h']} h).",
        "units": {"waiting_time": "h"},
    }))

    fig, ax = plt.subplots(figsize=(7, 4))
    for idx, (sname, sd) in enumerate(res["seasons"].items()):
        ex = sd["window_exceedance"]
        if ex:
            ax.plot([float(k) for k in ex], [100 * v for v in ex.values()], marker="o",
                    color=style.series(idx, theme), ls=style.line_style(idx, theme), label=sname)
    ax.set_xscale("log"); ax.set_xlabel("window length (h)"); ax.set_ylabel("% of windows at least this long")
    ax.set_title(f"Workable window lengths, {op['name']}"); ax.legend(fontsize=8); fig.tight_layout()
    files.append(style.save(fig, out / "window_lengths.png", theme=theme, close=True, meta={
        **base_meta,
        "figure_id": "E5_win",
        "caption": f"Seasonal exceedance of workable weather-window lengths for {op['name']}.",
        "units": {"window_length": "h", "exceedance": "%"},
    }))
    return files


def plot_berth_operability(results_by_berth: dict[str, dict], out, *, metric: str = "operability",
                           title: str = "", theme=None) -> Path:
    """Month x berth heatmap of % workable or operable hours (D4)."""
    from . import style
    plt = style.use(theme)
    berths = list(results_by_berth.keys())
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    mat = np.full((len(berths), 12), np.nan)
    for i, b in enumerate(berths):
        by_m = {r["month"]: r for r in results_by_berth[b].get("monthly", [])}
        for j, mn in enumerate(months):
            if mn in by_m and by_m[mn].get(metric) is not None:
                mat[i, j] = 100.0 * float(by_m[mn][metric])

    fig, ax = plt.subplots(figsize=(8.6, max(2.8, 0.55 * len(berths) + 1.5)))
    im = ax.imshow(mat, aspect="auto", cmap=style.cmap("probability", theme), vmin=0.0, vmax=100.0)
    ax.set_xticks(range(12)); ax.set_xticklabels(months)
    ax.set_yticks(range(len(berths))); ax.set_yticklabels(berths)
    for i in range(len(berths)):
        for j in range(12):
            if np.isfinite(mat[i, j]):
                txt_col = style.color("white", theme) if mat[i, j] < 55 else style.color("coast", theme)
                ax.text(j, i, f"{mat[i, j]:.0f}", ha="center", va="center", fontsize=7.5, color=txt_col)
    fig.colorbar(im, ax=ax, label=f"{metric} (%)", shrink=0.9)
    ax.set_title(title or f"Monthly berth {metric} (%)")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "D4",
        "caption": f"Monthly berth {metric} heatmap (%) across {len(berths)} berths.",
        "units": {metric: "%"},
        "source_footer": "Source: swan-agent operations analysis",
    })


def plot_operability_heatmap(times, hs, out, *, hs_limits=(0.5, 1.0, 1.5, 2.0, 2.5, 3.0),
                             title: str = "", theme=None) -> Path:
    """Month x Hs limit heatmap of % workable hours (E6)."""
    from . import style
    plt = style.use(theme)
    t = np.asarray(times, dtype="datetime64[M]")
    h = np.asarray(hs, dtype=float)
    m_idx = (t.astype("int64") % 12) + 1
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    lims = [float(x) for x in hs_limits]
    mat = np.full((len(lims), 12), np.nan)
    for i, lim in enumerate(lims):
        for j in range(12):
            sel = (m_idx == (j + 1)) & np.isfinite(h)
            if sel.any():
                mat[i, j] = 100.0 * float(np.mean(h[sel] <= lim))

    fig, ax = plt.subplots(figsize=(8.6, max(3.2, 0.5 * len(lims) + 1.4)))
    im = ax.imshow(mat, aspect="auto", origin="lower", cmap=style.cmap("probability", theme), vmin=0.0, vmax=100.0)
    ax.set_xticks(range(12)); ax.set_xticklabels(months)
    ax.set_yticks(range(len(lims))); ax.set_yticklabels([f"Hs <= {v:g} m" for v in lims])
    for i in range(len(lims)):
        for j in range(12):
            if np.isfinite(mat[i, j]):
                txt_col = style.color("white", theme) if mat[i, j] < 55 else style.color("coast", theme)
                ax.text(j, i, f"{mat[i, j]:.0f}", ha="center", va="center", fontsize=7.5, color=txt_col)
    fig.colorbar(im, ax=ax, label="Workable hours (%)", shrink=0.9)
    ax.set_title(title or "Workability (%) by month and Hs limit")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "E6",
        "caption": "Monthly workability heatmap (%) across operational Hs thresholds.",
        "units": {"Hs_limit": "m", "workable": "%"},
        "source_footer": "Source: swan-agent operations analysis",
    })
