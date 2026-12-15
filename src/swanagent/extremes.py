"""Extreme-value statistics for wave heights: design waves from a long record.

Two standard methods, each with bootstrap confidence intervals:

* **Annual maxima + GEV** (generalised extreme value): the largest value of every year,
  fitted by maximum likelihood (started from L-moment estimates, which also serve as the
  fallback when the likelihood fit fails).
* **Peaks over threshold + GPD** (generalised Pareto): independent storm peaks above a
  threshold (storms closer together than ``min_gap_h`` hours count as one), with the
  number of peaks per year as a Poisson rate.

A return period of T years means here the *average time between exceedances*: the level
that is exceeded on average once every T years. For POT that is the natural definition;
for the GEV the annual-maximum probability is converted with ``F = exp(-1/T)``, so both
methods answer the same question and the 1-year value is defined (an annual-maximum
``F = 1 - 1/T`` would put the 1-year level at the lower end of the distribution). For
T >= 10 the two conventions differ by less than 1 %.

    from swanagent.extremes import analyse
    res = analyse(time, hs, periods=(1, 10, 50, 100))
    print(to_text(res))

Needs scipy (``pip install "swan-agent[extremes]"``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

DEFAULT_PERIODS = (1, 2, 5, 10, 25, 50, 100)


# --------------------------------------------------------------------------- samples

def _years(time) -> np.ndarray:
    t = np.asarray(time, "datetime64[h]")
    return t.astype("datetime64[Y]").astype(int) + 1970


def annual_maxima(time, x, min_coverage: float = 0.8, season_start_month: int = 1):
    """Largest value of each year with at least ``min_coverage`` of its samples present.

    ``season_start_month`` shifts the 'year' (e.g. 7 = July-June years, so one southern
    winter is not split over two years). Returns (years, maxima, index of each maximum).
    """
    t = np.asarray(time, "datetime64[h]")
    x = np.asarray(x, float)
    shifted = t - (np.datetime64("2001-%02d-01" % season_start_month, "h") - np.datetime64("2001-01-01", "h")) \
        if season_start_month != 1 else t
    yr = _years(shifted)
    step = np.median(np.diff(t)).astype(float) if len(t) > 1 else 1.0
    out_y, out_x, out_i = [], [], []
    for y in np.unique(yr):
        sel = np.flatnonzero(yr == y)
        ok = sel[np.isfinite(x[sel])]
        expected = 8766.0 / step
        if len(ok) < min_coverage * expected:
            continue
        k = ok[np.argmax(x[ok])]
        out_y.append(int(y)); out_x.append(x[k]); out_i.append(int(k))
    return np.array(out_y), np.array(out_x), np.array(out_i, int)


def storm_peaks(time, x, threshold: float, min_gap_h: float = 48.0):
    """Independent storm peaks above ``threshold``.

    Exceedances closer than ``min_gap_h`` hours (below-threshold gap) belong to the same
    storm; each storm gives its maximum. Returns the indices of the peaks.
    """
    t = np.asarray(time, "datetime64[h]").astype("int64")
    x = np.asarray(x, float)
    above = np.flatnonzero(np.isfinite(x) & (x > threshold))
    if len(above) == 0:
        return np.array([], int)
    breaks = np.flatnonzero(np.diff(t[above]) > min_gap_h) + 1
    peaks = [grp[np.argmax(x[grp])] for grp in np.split(above, breaks)]
    return np.array(peaks, int)


def record_years(time, x) -> float:
    """Length of the record in years, counting only samples that are present."""
    t = np.asarray(time, "datetime64[h]")
    ok = np.isfinite(np.asarray(x, float))
    step = float(np.median(np.diff(t).astype(float))) if len(t) > 1 else 1.0
    return ok.sum() * step / 8766.0


def pot_sample(time, x, rate: float = 3.0, min_gap_h: float = 48.0, years: float | None = None):
    """Storm peaks above the threshold that keeps on average ``rate`` storms per year.

    Peaks are found above a low base threshold (the 90th percentile), then the threshold
    is put halfway between the n-th and (n+1)-th largest peak, n = rate * years.
    Returns (threshold, peak indices sorted by time, years of record).
    """
    x = np.asarray(x, float)
    years = years or record_years(time, x)
    base = np.nanpercentile(x, 90)
    idx = storm_peaks(time, x, base, min_gap_h)
    n = int(round(rate * years))
    if n >= len(idx):
        raise ValueError(f"only {len(idx)} storms above the 90th percentile; lower the rate")
    order = idx[np.argsort(x[idx])[::-1]]
    u = 0.5 * (x[order[n - 1]] + x[order[n]])
    keep = np.sort(order[:n])
    return float(u), keep, years


# --------------------------------------------------------------------------- fits

def _lmoments(x):
    x = np.sort(np.asarray(x, float))
    n = len(x)
    j = np.arange(n)
    b0 = x.mean()
    b1 = np.sum(j / (n - 1) * x) / n
    b2 = np.sum(j * (j - 1) / ((n - 1) * (n - 2)) * x) / n
    l1, l2, l3 = b0, 2 * b1 - b0, 6 * b2 - 6 * b1 + b0
    return l1, l2, l3 / l2


def gev_lmom(x):
    """GEV parameters (xi, loc, scale) by L-moments (Hosking 1985). xi > 0: heavy tail."""
    l1, l2, t3 = _lmoments(x)
    c = 2 / (3 + t3) - math.log(2) / math.log(3)
    k = 7.8590 * c + 2.9554 * c * c            # Hosking's k = -xi
    if abs(k) < 1e-6:
        scale = l2 / math.log(2)
        return 0.0, l1 - 0.5772 * scale, scale
    g = math.gamma(1 + k)
    scale = l2 * k / ((1 - 2 ** (-k)) * g)
    loc = l1 - scale * (1 - g) / k
    return -k, loc, scale


def gpd_lmom(exc):
    """GPD parameters (xi, scale) of threshold excesses by L-moments."""
    l1, l2, _ = _lmoments(exc)
    k = l1 / l2 - 2                              # Hosking k = -xi
    return -k, l1 * (1 + k)


def _gev_nll(p, x):
    xi, loc, ls = p
    s = math.exp(ls)
    z = (x - loc) / s
    if abs(xi) < 1e-6:
        return len(x) * ls + np.sum(z + np.exp(-z))
    w = 1 + xi * z
    if np.any(w <= 0):
        return np.inf
    return len(x) * ls + (1 + 1 / xi) * np.sum(np.log(w)) + np.sum(w ** (-1 / xi))


def _gpd_nll(p, y):
    xi, ls = p
    s = math.exp(ls)
    if abs(xi) < 1e-6:
        return len(y) * ls + np.sum(y) / s
    w = 1 + xi * y / s
    if np.any(w <= 0):
        return np.inf
    return len(y) * ls + (1 + 1 / xi) * np.sum(np.log(w))


XI_MAX = 0.5      # |shape| beyond this is not physical for wave heights; MLE is kept inside


def fit_gev(x, method: str = "mle"):
    """(xi, loc, scale). MLE from the L-moment start; the shape is kept in [-0.5, 0.5]."""
    x = np.asarray(x, float)
    xi, loc, scale = gev_lmom(x)
    if method == "lmom":
        return xi, loc, scale
    from scipy.optimize import minimize
    p0 = [float(np.clip(xi, -0.45, 0.45)), loc, math.log(scale)]
    if not np.isfinite(_gev_nll(p0, x)):
        p0 = [0.0, loc, math.log(scale)]
    r = minimize(_gev_nll, p0, args=(x,), method="Nelder-Mead",
                 bounds=[(-XI_MAX, XI_MAX), (None, None), (None, None)],
                 options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 4000})
    if not np.isfinite(r.fun):
        return float(np.clip(xi, -XI_MAX, XI_MAX)), loc, scale
    return float(r.x[0]), float(r.x[1]), float(math.exp(r.x[2]))


def fit_gpd(exc, method: str = "mle"):
    """(xi, scale) of the excesses over the threshold; shape kept in [-0.5, 0.5]."""
    y = np.asarray(exc, float)
    xi, scale = gpd_lmom(y)
    if method == "lmom":
        return xi, scale
    from scipy.optimize import minimize
    p0 = [float(np.clip(xi, -0.45, 0.45)), math.log(max(scale, 1e-6))]
    if not np.isfinite(_gpd_nll(p0, y)):
        p0 = [0.0, math.log(max(np.mean(y), 1e-6))]
    r = minimize(_gpd_nll, p0, args=(y,), method="Nelder-Mead",
                 bounds=[(-XI_MAX, XI_MAX), (None, None)],
                 options={"xatol": 1e-7, "fatol": 1e-9, "maxiter": 4000})
    if not np.isfinite(r.fun):
        return float(np.clip(xi, -XI_MAX, XI_MAX)), scale
    return float(r.x[0]), float(math.exp(r.x[1]))


def gev_level(params, T):
    """Level exceeded on average once every T years (annual maxima ~ GEV)."""
    xi, loc, scale = params
    T = np.asarray(T, float)
    F = np.exp(-1.0 / T)
    if abs(xi) < 1e-6:
        return loc - scale * np.log(-np.log(F))
    return loc + scale / xi * ((-np.log(F)) ** (-xi) - 1)


def gpd_level(params, u, rate, T):
    """Level exceeded on average once every T years (peaks over u ~ GPD, ``rate`` per year)."""
    xi, scale = params
    m = rate * np.asarray(T, float)
    if abs(xi) < 1e-6:
        return u + scale * np.log(m)
    return u + scale / xi * (m ** xi - 1)


# --------------------------------------------------------------------------- results

@dataclass
class EVResult:
    method: str                      # "GEV (annual maxima)" or "GPD (peaks over threshold)"
    params: dict
    periods: np.ndarray
    levels: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    sample: np.ndarray               # the fitted values (annual maxima or storm peaks)
    years: float
    conf: float
    threshold: float | None = None
    rate: float | None = None
    notes: list = field(default_factory=list)

    def level(self, T) -> float:
        return float(np.interp(T, self.periods, self.levels))

    def curve(self, T):
        T = np.asarray(T, float)
        if self.threshold is None:
            return gev_level((self.params["xi"], self.params["loc"], self.params["scale"]), T)
        return gpd_level((self.params["xi"], self.params["scale"]), self.threshold, self.rate, T)

    def to_dict(self) -> dict:
        return {"method": self.method, "params": self.params, "years": round(self.years, 2),
                "n": int(len(self.sample)), "threshold": self.threshold, "rate": self.rate,
                "conf": self.conf, "notes": self.notes,
                "return_levels": [{"T": float(T), "level": float(v), "lower": float(lo), "upper": float(hi)}
                                  for T, v, lo, hi in zip(self.periods, self.levels, self.lower, self.upper)]}


def gev_analysis(ann_max, periods=DEFAULT_PERIODS, n_boot: int = 1000, conf: float = 0.90,
                 seed: int = 1, method: str = "mle", noise_log: float = 0.0) -> EVResult:
    """GEV fit of annual maxima with nonparametric bootstrap intervals.

    ``noise_log``: standard deviation (log units) of a multiplicative error on every value,
    e.g. the scatter of an offshore-to-nearshore transfer; each bootstrap sample gets a new
    draw, so the intervals include it.
    """
    x = np.asarray(ann_max, float)
    x = x[np.isfinite(x)]
    T = np.asarray(periods, float)
    p = fit_gev(x, method)
    lev = gev_level(p, T)
    rng = np.random.default_rng(seed)
    def draw():
        xb = rng.choice(x, len(x))
        return xb * np.exp(rng.normal(0, noise_log, len(xb))) if noise_log else xb
    boot = np.array([gev_level(fit_gev(draw(), method), T) for _ in range(n_boot)])
    a = (1 - conf) / 2
    notes = []
    if len(x) < 20:
        notes.append(f"only {len(x)} annual maxima: GEV shape is poorly constrained")
    if max(T) > 3 * len(x):
        notes.append(f"{max(T):.0f}-year level is extrapolated from {len(x)} years")
    return EVResult("GEV (annual maxima)", {"xi": p[0], "loc": p[1], "scale": p[2]}, T, lev,
                    np.quantile(boot, a, axis=0), np.quantile(boot, 1 - a, axis=0), x, float(len(x)),
                    conf, notes=notes)


def gpd_analysis(peaks, threshold: float, years: float, periods=DEFAULT_PERIODS, n_boot: int = 1000,
                 conf: float = 0.90, seed: int = 2, method: str = "mle", noise_log: float = 0.0) -> EVResult:
    """GPD fit of storm peaks over ``threshold``; the storm count is resampled too (Poisson).

    ``noise_log`` as in :func:`gev_analysis` (perturbed peaks that fall below the threshold drop out).
    """
    x = np.asarray(peaks, float)
    x = x[np.isfinite(x) & (x > threshold)]
    T = np.asarray(periods, float)
    rate = len(x) / years
    p = fit_gpd(x - threshold, method)
    lev = gpd_level(p, threshold, rate, T)
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(n_boot):
        n = max(5, rng.poisson(len(x)))
        xb = rng.choice(x, n)
        if noise_log:
            xb = xb * np.exp(rng.normal(0, noise_log, n))
            xb = xb[xb > threshold]
            n = len(xb)
        boot.append(gpd_level(fit_gpd(xb - threshold, method), threshold, n / years, T))
    boot = np.array(boot)
    a = (1 - conf) / 2
    notes = []
    if max(T) > 3 * years:
        notes.append(f"{max(T):.0f}-year level is extrapolated from {years:.0f} years")
    if 1 / rate > min(T):
        notes.append(f"{min(T):g}-year level is below the threshold rate ({rate:.2f}/yr): not reliable")
    return EVResult("GPD (peaks over threshold)", {"xi": p[0], "scale": p[1]}, T, lev,
                    np.quantile(boot, a, axis=0), np.quantile(boot, 1 - a, axis=0), x, years, conf,
                    threshold=float(threshold), rate=float(rate), notes=notes)


def threshold_stability(time, x, rates=(1.5, 2, 3, 4, 5, 6, 8), min_gap_h: float = 48.0,
                        T: float = 100.0) -> list[dict]:
    """GPD shape and T-year level for a range of thresholds (storms per year).

    A good threshold sits where the shape and the level stop drifting.
    """
    out = []
    years = record_years(time, x)
    for r in rates:
        try:
            u, idx, _ = pot_sample(time, x, r, min_gap_h, years)
        except ValueError:
            continue
        xs = np.asarray(x, float)[idx]
        p = fit_gpd(xs - u)
        out.append({"rate": r, "threshold": u, "n": len(idx), "xi": p[0], "scale": p[1],
                    "level": float(gpd_level(p, u, len(idx) / years, T))})
    return out


def analyse(time, x, periods=DEFAULT_PERIODS, rate: float = 3.0, min_gap_h: float = 48.0,
            n_boot: int = 1000, conf: float = 0.90, season_start_month: int = 1) -> dict:
    """Both methods on one hourly (or regular) series. Returns {'gev': EVResult, 'gpd': EVResult, ...}."""
    yrs, am, am_i = annual_maxima(time, x, season_start_month=season_start_month)
    gev = gev_analysis(am, periods, n_boot, conf)
    u, pk, years = pot_sample(time, x, rate, min_gap_h)
    gpd = gpd_analysis(np.asarray(x, float)[pk], u, years, periods, n_boot, conf)
    return {"gev": gev, "gpd": gpd, "annual_max_years": yrs, "annual_max_index": am_i,
            "peak_index": pk, "stability": threshold_stability(time, x, min_gap_h=min_gap_h,
                                                                T=max(periods))}


def plotting_positions(sample, years: float, rate_based: bool):
    """Empirical return periods (Gringorten) of a sample, for the return-level plot."""
    x = np.sort(np.asarray(sample, float))[::-1]
    n = len(x)
    i = np.arange(1, n + 1)
    p = (i - 0.44) / (n + 0.12)                      # exceedance probability per event
    if rate_based:                                   # POT: events per year = n / years
        T = 1.0 / (p * n / years)
    else:                                            # annual maxima: F = exp(-1/T)
        T = -1.0 / np.log(1 - p)
    return T, x


def to_text(res: dict, unit: str = "m", label: str = "Hs") -> str:
    lines = []
    for key in ("gev", "gpd"):
        r: EVResult = res[key]
        par = ", ".join(f"{k} {v:.3f}" for k, v in r.params.items())
        extra = f", threshold {r.threshold:.2f} {unit}, {r.rate:.2f} storms/yr" if r.threshold is not None else ""
        lines.append(f"{r.method}: {len(r.sample)} values over {r.years:.1f} yr{extra}; {par}")
        lines.append(f"    T (yr)   {label} {unit}   {int(r.conf * 100)}% interval")
        for T, v, lo, hi in zip(r.periods, r.levels, r.lower, r.upper):
            lines.append(f"    {T:6g}   {v:6.2f}     {lo:5.2f} - {hi:5.2f}")
        lines.extend(f"    note: {n}" for n in r.notes)
    return "\n".join(lines)


# --------------------------------------------------------------------------- figure

def return_level_plot(res: dict, path, title: str = "", unit: str = "m", label: str = "Hs",
                      mark=(1, 10, 50, 100), sample_labels=("annual maxima", "storm peaks"),
                      ref_lines=(), theme=None):
    """Return-level plot: both fits with their intervals and the empirical points.

    ``ref_lines``: (value, label) pairs drawn as dashed horizontal lines.
    """
    import matplotlib.ticker
    from . import style
    plt = style.use(theme)
    colors = {"gev": style.series(0, theme), "gpd": style.series(1, theme)}
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    Tc = np.logspace(np.log10(0.5), np.log10(max(200, max(res["gev"].periods) * 2)), 200)
    for idx, key in enumerate(("gev", "gpd")):
        r: EVResult = res[key]
        c = colors[key]
        lo = np.interp(np.log(Tc), np.log(r.periods), r.lower, left=np.nan)
        hi = np.interp(np.log(Tc), np.log(r.periods), r.upper, left=np.nan)
        inside = (Tc >= r.periods.min()) & (Tc <= r.periods.max())
        ax.fill_between(Tc[inside], lo[inside], hi[inside], color=c, alpha=0.15, lw=0)
        cv = r.curve(Tc)
        ok = Tc >= (1.0 if key == "gev" else 1.0 / r.rate)
        ax.plot(Tc[ok], cv[ok], color=c, lw=1.8, ls=style.line_style(idx, theme),
                label=f"{r.method}, {int(r.conf * 100)}% interval shaded")
        Te, xe = plotting_positions(r.sample, r.years, rate_based=key == "gpd")
        ax.plot(Te, xe, "o" if key == "gev" else "s", ms=3.5, mfc="none", mec=c, mew=0.9,
                label=sample_labels[0] if key == "gev" else sample_labels[1])
    for v, lab in ref_lines:
        ax.axhline(v, color=style.color("reference", theme), lw=0.9, ls="--", label=lab)
    for T in mark:
        ax.axvline(T, color=style.color("grid", theme), lw=0.8, zorder=0)
        v = res["gev"].level(T)
        ax.annotate(f"{v:.2f}", (T, v), textcoords="offset points", xytext=(4, -12), fontsize=8,
                    color=colors["gev"])
    ax.set_xscale("log")
    ax.set_xlim(0.5, Tc.max())
    ax.set_xlabel("return period (years, mean time between exceedances)")
    ax.set_ylabel(f"{label} ({unit})")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.set_title(title)
    ax.grid(True, which="major", color=style.color("grid", theme))
    ax.legend(loc="upper left")
    fig.tight_layout()
    return style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "A7",
        "caption": f"Return-level plot for {label} ({unit}): GEV and GPD fits with 95% confidence bands (n={res['gev'].years:.0f} yr).",
        "units": {label: unit, "T": "yr"},
        "source_footer": "Source: swan-agent extreme value analysis",
    })


# ---------------------------------------------------------------------------
# Phase 2 P1 metocean figures: A1, A2, A3, A4, A5, E3
# ---------------------------------------------------------------------------
def _plot_rose(mag, direction, out, *, sectors: int = 16, bins, unit: str, var_name: str,
               fig_id: str, title: str = "", theme=None):
    from . import style
    plt = style.use(theme)
    m = np.asarray(mag, dtype=float)
    d = np.asarray(direction, dtype=float) % 360.0
    ok = np.isfinite(m) & np.isfinite(d) & (m >= 0)
    m, d = m[ok], d[ok]
    if m.size == 0:
        raise ValueError(f"no finite samples for {var_name} rose")

    edges = np.asarray(bins, dtype=float)
    width_deg = 360.0 / sectors
    sec_idx = np.floor(((d + 0.5 * width_deg) % 360.0) / width_deg).astype(int)
    centres = np.deg2rad(np.arange(sectors) * width_deg)
    bar_w = np.deg2rad(width_deg * 0.85)

    fig = plt.figure(figsize=(5.6, 5.2))
    ax = fig.add_subplot(projection="polar")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    bottom = np.zeros(sectors, dtype=float)
    n_classes = len(edges) - 1
    for i in range(n_classes):
        lo, hi = edges[i], edges[i + 1]
        in_bin = (m >= lo) & (m < hi if i < n_classes - 1 else m <= hi)
        pct = np.array([100.0 * np.sum(in_bin & (sec_idx == s)) / m.size for s in range(sectors)])
        lbl = f"{lo:g}–{hi:g} {unit}" if np.isfinite(hi) else f">= {lo:g} {unit}"
        ax.bar(centres, pct, width=bar_w, bottom=bottom, color=style.series(i, theme),
               edgecolor=style.color("background", theme), lw=0.4, label=lbl)
        bottom += pct

    ax.set_xticks(np.deg2rad([0, 45, 90, 135, 180, 225, 270, 315]))
    ax.set_xticklabels(["N", "NE", "E", "SE", "S", "SW", "W", "NW"])
    ax.set_ylabel("% occurrence", labelpad=24)
    ax.legend(loc="center left", bbox_to_anchor=(1.12, 0.5), title=f"{var_name} ({unit})")
    ax.set_title(title or f"{var_name} rose (coming from, n={m.size})", pad=22)
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": fig_id,
        "caption": f"{var_name} directional rose ({sectors} sectors, nautical coming-from, n={m.size}).",
        "units": {var_name: unit, "occurrence": "%"},
        "direction_convention": "nautical coming-from (clockwise from N)",
        "source_footer": "Source: swan-agent metocean climate",
    })


def plot_wave_rose(hs, direction, out, *, sectors: int = 16, bins=(0.0, 0.5, 1.0, 2.0, 3.0, 4.0, np.inf),
                   title: str = "", theme=None):
    """Wave rose (A1): polar stacked bars of Hs classes by nautical coming-from direction."""
    return _plot_rose(hs, direction, out, sectors=sectors, bins=bins, unit="m", var_name="Hs",
                      fig_id="A1", title=title, theme=theme)


def plot_wind_rose(u10, v10, out, *, sectors: int = 16, bins=(0.0, 3.0, 6.0, 9.0, 12.0, 15.0, np.inf),
                   title: str = "", theme=None):
    """Wind rose (A2) from (u10, v10) components in m/s (converted to nautical coming-from)."""
    u = np.asarray(u10, dtype=float)
    v = np.asarray(v10, dtype=float)
    speed = np.hypot(u, v)
    dir_from = (180.0 + np.degrees(np.arctan2(u, v))) % 360.0
    return _plot_rose(speed, dir_from, out, sectors=sectors, bins=bins, unit="m/s", var_name="U10",
                      fig_id="A2", title=title, theme=theme)


def plot_scatter_hs_tp(hs, tp, out, *, hs_step: float = 0.5, tp_step: float = 1.0,
                       title: str = "", theme=None):
    """Joint Hs-Tp occurrence scatter (A3) with log colour, steepness isolines, and marginals."""
    from . import style
    plt = style.use(theme)
    h = np.asarray(hs, dtype=float)
    t = np.asarray(tp, dtype=float)
    ok = np.isfinite(h) & np.isfinite(t) & (h > 0) & (t > 0)
    h, t = h[ok], t[ok]
    if h.size < 10:
        raise ValueError("plot_scatter_hs_tp requires at least 10 finite (Hs, Tp) pairs")

    he = np.arange(0.0, float(np.ceil(h.max() / hs_step) + 1) * hs_step, hs_step)
    te = np.arange(max(0.0, float(np.floor(t.min() / tp_step)) * tp_step),
                   float(np.ceil(t.max() / tp_step) + 1) * tp_step, tp_step)
    H2d, _, _ = np.histogram2d(h, t, bins=[he, te])
    pct = 100.0 * H2d / h.size
    vm = np.where(pct > 0, pct, np.nan)

    fig = plt.figure(figsize=(7.0, 5.8))
    gs = fig.add_gridspec(2, 2, width_ratios=[4.2, 1.0], height_ratios=[1.0, 4.2], hspace=0.06, wspace=0.06)
    ax = fig.add_subplot(gs[1, 0])
    ax_top = fig.add_subplot(gs[0, 0], sharex=ax)
    ax_right = fig.add_subplot(gs[1, 1], sharey=ax)

    pc = ax.pcolormesh(te, he, vm, cmap=style.cmap("occurrence", theme),
                       norm=style.norm("occurrence", max(float(np.nanmin(vm)), 1e-3), float(np.nanmax(vm))))
    # Wave steepness isolines s = Hs / (g * Tp^2 / (2*pi))
    tp_line = np.linspace(max(te[0], 1.0), te[-1], 120)
    l0 = 9.81 * tp_line ** 2 / (2.0 * np.pi)
    for steep, lbl in ((1 / 10, "1:10"), (1 / 15, "1:15"), (1 / 20, "1:20"), (1 / 30, "1:30")):
        hs_line = steep * l0
        vis = hs_line <= he[-1]
        if vis.sum() > 2:
            ax.plot(tp_line[vis], hs_line[vis], color=style.color("reference", theme), ls="--", lw=0.7)
            idx = int(np.where(vis)[0][-1])
            ax.annotate(f"s={lbl}", (tp_line[idx], hs_line[idx]), fontsize=6.5,
                        color=style.color("muted", theme), xytext=(-18, -4), textcoords="offset points")
    ax.set_xlabel("Tp (s)")
    ax.set_ylabel("Hs (m)")
    ax.set_xlim(te[0], te[-1])
    ax.set_ylim(he[0], he[-1])

    ax_top.hist(t, bins=te, color=style.series(0, theme), alpha=0.75, edgecolor=style.color("background", theme), lw=0.4)
    ax_top.tick_params(labelbottom=False)
    ax_top.set_ylabel("count")
    ax_top.set_title(title or f"Joint Hs–Tp occurrence (n={h.size})", loc="left")

    ax_right.hist(h, bins=he, orientation="horizontal", color=style.series(0, theme), alpha=0.75,
                  edgecolor=style.color("background", theme), lw=0.4)
    ax_right.tick_params(labelleft=False)
    ax_right.set_xlabel("count")

    cax = fig.add_axes([0.93, 0.12, 0.022, 0.62])
    fig.colorbar(pc, cax=cax, label="% occurrence")
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "A3",
        "caption": f"Joint Hs–Tp occurrence scatter ({hs_step:g} m × {tp_step:g} s bins, steepness isolines, n={h.size}).",
        "units": {"Hs": "m", "Tp": "s", "occurrence": "%"},
        "source_footer": "Source: swan-agent metocean climate",
    })


def plot_env_contours(hs, tp, out, *, periods=(1, 10, 50, 100), dt_hours: float = 3.0,
                      title: str = "", theme=None):
    """IFORM environmental contours (A4) for Hs-Tp (Weibull Hs + conditional lognormal Tp)."""
    from scipy import stats
    from . import style
    plt = style.use(theme)
    h = np.asarray(hs, dtype=float)
    t = np.asarray(tp, dtype=float)
    ok = np.isfinite(h) & np.isfinite(t) & (h > 0) & (t > 0)
    h, t = h[ok], t[ok]
    if h.size < 50:
        raise ValueError("plot_env_contours requires at least 50 finite (Hs, Tp) pairs")

    # 1. Fit 2-parameter Weibull to Hs (loc=0)
    shape_w, _, scale_w = stats.weibull_min.fit(h, floc=0.0)
    # 2. Conditional lognormal Tp | Hs: mu(h) = a1 + a2 * h^a3 (linear in log(h+1)), sigma(h) = smooth
    log_t = np.log(t)
    # Bin Hs to fit smooth mean & std of ln(Tp)
    q_edges = np.unique(np.percentile(h, np.linspace(0, 99, 14)))
    hc, mu_b, sd_b = [], [], []
    for lo, hi in zip(q_edges[:-1], q_edges[1:]):
        sel = (h >= lo) & (h <= hi)
        if sel.sum() >= 8:
            hc.append(float(np.mean(h[sel])))
            mu_b.append(float(np.mean(log_t[sel])))
            sd_b.append(max(float(np.std(log_t[sel], ddof=1)), 0.04))
    hc_arr = np.asarray(hc)
    c_mu = np.polyfit(np.log1p(hc_arr), np.asarray(mu_b), 1)
    c_sd = np.polyfit(hc_arr, np.asarray(sd_b), 1)

    n_per_yr = 8766.0 / float(dt_hours)
    theta = np.linspace(0, 2 * np.pi, 240)

    fig, ax = plt.subplots(figsize=(7.2, 5.4))
    ax.scatter(t, h, s=4, alpha=0.18, color=style.color("reference", theme), rasterized=True, label=f"Data (n={h.size})")
    for idx, T_yr in enumerate(periods):
        p_exc = 1.0 / (float(T_yr) * n_per_yr)
        beta = float(stats.norm.isf(p_exc))
        u1 = beta * np.cos(theta)
        u2 = beta * np.sin(theta)
        p1 = np.clip(stats.norm.cdf(u1), 1e-12, 1.0 - 1e-12)
        hs_c = stats.weibull_min.ppf(p1, shape_w, loc=0.0, scale=scale_w)
        mu_c = np.polyval(c_mu, np.log1p(hs_c))
        sd_c = np.clip(np.polyval(c_sd, hs_c), 0.04, 0.35)
        tp_c = np.exp(mu_c + sd_c * u2)
        col = style.series(idx, theme)
        ax.plot(tp_c, hs_c, color=col, lw=1.6, ls=style.line_style(idx, theme), label=f"{T_yr:g}-yr IFORM")
        kmax = int(np.argmax(hs_c))
        ax.scatter([tp_c[kmax]], [hs_c[kmax]], color=col, s=28, zorder=5)
        ax.annotate(f"{hs_c[kmax]:.2f} m", (tp_c[kmax], hs_c[kmax]), xytext=(4, 2),
                    textcoords="offset points", fontsize=7, color=col)

    ax.set_xlabel("Tp (s)")
    ax.set_ylabel("Hs (m)")
    ax.set_xlim(left=max(0.0, float(np.percentile(t, 0.5)) - 1.0))
    ax.set_ylim(bottom=0.0)
    ax.grid(True)
    ax.legend(loc="upper left")
    ax.set_title(title or f"IFORM environmental contours (Weibull Hs + cond. lognormal Tp, n={h.size})")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "A4",
        "caption": f"IFORM environmental contours ({', '.join(f'{p:g}' for p in periods)} yr) from Weibull Hs + conditional lognormal Tp (n={h.size}).",
        "units": {"Hs": "m", "Tp": "s"},
        "source_footer": "Source: swan-agent metocean extremes (IFORM)",
    })


def plot_monthly_box(times, values, out, *, ylabel: str = "Hs (m)", title: str = "", theme=None):
    """Monthly climate box plots (A5): P25–P75 box, P5–P95 whiskers, median line."""
    from . import style
    plt = style.use(theme)
    t = np.asarray(times, dtype="datetime64[M]")
    v = np.asarray(values, dtype=float)
    months = (t.astype("int64") % 12) + 1
    labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    groups = [v[(months == m) & np.isfinite(v)] for m in range(1, 13)]

    fig, ax = plt.subplots(figsize=(8.0, 4.2))
    bp = ax.boxplot(groups, positions=np.arange(1, 13), whis=(5, 95), showfliers=False, patch_artist=True,
                    medianprops=dict(color=style.series(1, theme), lw=1.6),
                    whiskerprops=dict(color=style.color("coast", theme), lw=0.9),
                    capprops=dict(color=style.color("coast", theme), lw=0.9),
                    boxprops=dict(facecolor=style.series(0, theme), alpha=0.35, edgecolor=style.series(0, theme), lw=1.1))
    _ = bp
    ax.set_xticks(np.arange(1, 13))
    ax.set_xticklabels(labels)
    ax.set_ylabel(ylabel)
    ax.set_ylim(bottom=0)
    ax.grid(True, axis="y")
    ax.set_title(title or f"Monthly distribution (box: P25–P75, whiskers: P5–P95, n={int(np.isfinite(v).sum())})")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "A5",
        "caption": f"Monthly box plots of {ylabel} (P25–P75 box, P5–P95 whiskers, median line).",
        "units": {"value": ylabel},
        "source_footer": "Source: swan-agent metocean climate",
    })


def plot_design_spectrum(hs: float, tp: float, out, *, gamma: float = 3.3, title: str = "", theme=None):
    """Design JONSWAP 1D spectrum E(f) for a target (Hs, Tp, gamma) sea state (E3)."""
    from . import style
    plt = style.use(theme)
    fp = 1.0 / float(tp)
    f = np.linspace(max(0.02, 0.35 * fp), min(0.8, 4.5 * fp), 400)
    sigma = np.where(f <= fp, 0.07, 0.09)
    a_exp = np.exp(-0.5 * ((f - fp) / (sigma * fp)) ** 2)
    s_raw = (f ** -5) * np.exp(-1.25 * (fp / f) ** 4) * (float(gamma) ** a_exp)
    m0 = float(np.trapezoid(s_raw, f)) if hasattr(np, "trapezoid") else float(np.trapz(s_raw, f))
    E = s_raw * ((float(hs) / 4.0) ** 2 / max(m0, 1e-12))

    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    ax.fill_between(f, 0, E, color=style.series(0, theme), alpha=0.22)
    ax.plot(f, E, color=style.series(0, theme), lw=1.8, label=f"JONSWAP (Hs={hs:.2f} m, Tp={tp:.1f} s, γ={gamma:g})")
    ax.axvline(fp, color=style.series(1, theme), ls="--", lw=1.0, label=f"fp = {fp:.3f} Hz (Tp = {tp:.1f} s)")
    ax.set_xlabel("Frequency f (Hz)")
    ax.set_ylabel("Spectral density E(f) (m²/Hz)")
    ax.set_xlim(f[0], f[-1])
    ax.set_ylim(bottom=0)
    ax.grid(True)
    sec = ax.secondary_xaxis("top", functions=(lambda x: 1.0 / np.maximum(x, 1e-3), lambda p: 1.0 / np.maximum(p, 1e-3)))
    sec.set_xticks([20, 14, 10, 8, 6, 4, 3])
    sec.set_xlabel("Period T (s)")
    ax.legend(loc="upper right")
    ax.set_title(title or f"Design JONSWAP spectrum (Hs={hs:.2f} m, Tp={tp:.1f} s, γ={gamma:g})", loc="left")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "E3",
        "caption": f"Design JONSWAP 1D wave spectrum (Hs={hs:.2f} m, Tp={tp:.1f} s, gamma={gamma:g}).",
        "units": {"f": "Hz", "E": "m2/Hz", "Hs": "m", "Tp": "s"},
        "source_footer": "Source: swan-agent design spectrum (JONSWAP)",
    })
