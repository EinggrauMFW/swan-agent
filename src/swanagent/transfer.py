"""Offshore-to-nearshore transfer for design waves (storm-event method).

Running SWAN for every hour of 40+ years is too expensive, so the usual engineering route:

1. take a long offshore record (ERA5) and list its independent storms;
2. run SWAN (with the real ERA5 wind and boundary waves) for a sample of those storms that
   covers the largest ones and the range of directions and periods;
3. fit, for every nearshore point, the storm-peak Hs there against the offshore storm
   peak (Hs, peak period, direction): ``log Hs_near = a + b log Hs_off + c log Tp +
   d cos(dir) + e sin(dir)``, plus ``f * wl`` when the storms carry a still water level
   (tide + surge at the storm peak), so depth-limited points see the level they met;
4. push every storm of the record through that fit and run the extreme-value analysis on
   the nearshore storm peaks (annual maxima and peaks over threshold).

The fit's scatter (leave-one-out) is reported, and added to the bootstrap of the design
values so the intervals include the transfer uncertainty.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def _design(hs, tp, dirn, terms=("hs", "tp", "dir"), wl=None):
    hs, tp, d = (np.asarray(v, float) for v in (hs, tp, dirn))
    cols = [np.ones_like(hs)]
    if "hs" in terms:
        cols.append(np.log(hs))
    if "tp" in terms:
        cols.append(np.log(tp))
    if "dir" in terms:
        r = np.radians(d)
        cols += [np.cos(r), np.sin(r)]
    if "wl" in terms:
        if wl is None:
            raise ValueError("this transfer has a water level term: give wl")
        cols.append(np.broadcast_to(np.asarray(wl, float), hs.shape))
    return np.column_stack(cols)


@dataclass
class Transfer:
    point: str
    coef: np.ndarray
    terms: tuple
    sigma: float          # leave-one-out residual standard deviation (log units)
    r2: float
    n: int
    hs_range: tuple       # offshore Hs range of the training storms
    wl_range: tuple = ()  # water level range of the training storms (wl term only)
    wl_se: float = 0.0    # standard error of the wl coefficient (log units per m)

    def predict(self, hs, tp, dirn, wl=None):
        return np.exp(_design(hs, tp, dirn, self.terms, wl) @ self.coef)

    def wl_effect(self, dz: float = 0.5) -> float:
        """Relative change of nearshore Hs (%) per ``dz`` m of water level (0 without wl term)."""
        if "wl" not in self.terms:
            return 0.0
        return float(100 * (np.exp(self.coef[-1] * dz) - 1))

    def wl_effect_se(self, dz: float = 0.5) -> float:
        """Standard error of wl_effect (%), to first order."""
        return float(100 * abs(dz) * self.wl_se * np.exp(self.coef[-1] * dz)) if "wl" in self.terms else 0.0

    def to_dict(self):
        return {"point": self.point, "coef": [float(c) for c in self.coef], "terms": list(self.terms),
                "loo_sigma_log": self.sigma, "loo_rmse_pct": float(100 * (np.exp(self.sigma) - 1)),
                "r2": self.r2, "n": self.n, "hs_range": list(self.hs_range),
                **({"wl_range": list(self.wl_range), "pct_per_0.5m": self.wl_effect(),
                    "pct_per_0.5m_se": self.wl_effect_se()} if self.wl_range else {})}


def fit_transfer(point, hs_off, tp_off, dir_off, hs_near, terms=("hs", "tp", "dir"), wl=None) -> Transfer:
    """Least-squares fit in log space; falls back to fewer terms with few storms. With
    ``wl`` (still water level of each storm, m) a linear water level term is added."""
    hs_off, tp_off, dir_off, hs_near = (np.asarray(v, float) for v in (hs_off, tp_off, dir_off, hs_near))
    wl = None if wl is None else np.asarray(wl, float)
    ok = np.isfinite(hs_off) & np.isfinite(tp_off) & np.isfinite(dir_off) & np.isfinite(hs_near) & (hs_near > 0)
    if wl is not None:
        ok &= np.isfinite(wl)
        wl = wl[ok]
    hs_off, tp_off, dir_off, hs_near = hs_off[ok], tp_off[ok], dir_off[ok], hs_near[ok]
    n = len(hs_near)
    terms = tuple(t for t in terms if t != "wl")
    if n < 3 * (len(terms) + 2 + (wl is not None)):     # keep at least ~3 storms per coefficient
        terms = ("hs", "dir") if n >= 12 else ("hs",)
    if wl is not None:
        terms += ("wl",)
    X = _design(hs_off, tp_off, dir_off, terms, wl)
    y = np.log(hs_near)
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    # leave-one-out residuals via the hat matrix
    H = X @ np.linalg.pinv(X.T @ X) @ X.T
    res = y - X @ coef
    loo = res / np.clip(1 - np.diag(H), 1e-6, None)
    sigma = float(np.sqrt(np.mean(loo ** 2)))
    r2 = float(1 - np.sum(res ** 2) / max(np.sum((y - y.mean()) ** 2), 1e-12))
    se = 0.0
    if wl is not None and n > X.shape[1]:
        s2 = float(np.sum(res ** 2) / (n - X.shape[1]))
        se = float(np.sqrt(s2 * np.linalg.pinv(X.T @ X)[-1, -1]))
    return Transfer(point, coef, terms, sigma, r2, n, (float(hs_off.min()), float(hs_off.max())),
                    () if wl is None else (float(wl.min()), float(wl.max())), se)


def direction_bins(dirn, n_bins: int = 5) -> np.ndarray:
    """Direction bin edges (deg, nautical from) that split the storms into ``n_bins`` groups
    of about equal size, for :func:`select_storms`.

    The directions are unwrapped at the largest empty arc of the circle first, so a storm
    climate that straddles north (e.g. 330-30 deg) gets contiguous bins. Edges increase from
    the first to the last and may go past 360 (they are compared on the same unwrapped axis).
    """
    d = np.sort(np.asarray(dirn, float)[np.isfinite(dirn)] % 360.0)
    if d.size == 0:
        raise ValueError("no storm directions")
    if d.size == 1 or np.ptp(d) == 0:
        return np.array([d[0] - 0.5, d[0] + 0.5])
    gaps = np.diff(np.concatenate([d, [d[0] + 360.0]]))
    k = int(np.argmax(gaps))                      # largest empty arc runs from d[k] to d[k+1]
    start = d[(k + 1) % d.size]
    u = np.sort((d - start) % 360.0 + start)
    edges = np.quantile(u, np.linspace(0, 1, max(1, int(n_bins)) + 1))
    edges[0] -= 0.5; edges[-1] += 0.5             # keep the extreme storms inside
    return np.unique(np.round(edges, 1))


def select_storms(hs, tp, dirn, n_top: int = 30, n_dir: int = 8, n_mid: int = 4,
                  dir_bins=None, n_bins: int = 5):
    """Indices (into the storm list) of the storms to run in SWAN.

    ``n_top`` largest storms by offshore Hs; then up to ``n_dir`` more, the largest storm
    of each direction bin not yet represented twice; then ``n_mid`` moderate storms
    (around the median storm) spread over direction, so the fit also sees smaller seas.

    ``dir_bins``: increasing bin edges in degrees (nautical, from). None (default) takes
    ``n_bins`` bins of about equal storm count from this site's own storm directions
    (:func:`direction_bins`). Edges may pass 360 for a sector that straddles north.
    """
    hs, tp, d = (np.asarray(v, float) for v in (hs, tp, dirn))
    edges = direction_bins(d, n_bins) if dir_bins is None else np.asarray(dir_bins, float)
    if edges.size < 2 or np.any(np.diff(edges) <= 0):
        raise ValueError(f"dir_bins must be at least two increasing edges, got {list(edges)}")
    du = (d - edges[0]) % 360.0 + edges[0]       # same unwrapped axis as the edges
    order = np.argsort(hs)[::-1]
    chosen = list(order[:n_top])
    for _ in range(2):
        for lo, hi in zip(edges[:-1], edges[1:]):
            if len(chosen) >= n_top + n_dir:
                break
            inbin = [i for i in order if lo <= du[i] < hi]
            have = [i for i in chosen if lo <= du[i] < hi]
            if len(have) < 2:
                extra = [i for i in inbin if i not in chosen]
                if extra:
                    chosen.append(extra[0])
    rest = [i for i in order if i not in chosen]
    if rest and n_mid:
        mid = sorted(rest, key=lambda i: abs(hs[i] - np.median(hs)))[:max(4 * n_mid, n_mid)]
        mid = sorted(mid, key=lambda i: du[i])
        step = max(1, len(mid) // n_mid)
        chosen += mid[::step][:n_mid]
    return np.array(sorted(set(int(i) for i in chosen)))


def nearshore_extremes(time, pred, sigma: float, years: float, periods, rate: float = 3.0,
                       n_rep: int = 50, n_boot: int = 1000, conf: float = 0.90, seed: int = 11):
    """GEV and GPD design values from transfer predictions of every storm, with the scatter.

    A regression prediction is smoother than the real storm-to-storm response, so using
    the predictions as they are biases the extremes low. Instead every storm gets a
    multiplicative error exp(N(0, sigma)) (sigma = leave-one-out scatter of the fit):
    the central values are fitted to ``n_rep`` pooled replicates of the noisy record, and
    the intervals come from a bootstrap that resamples years (GEV) or storms (GPD) and
    draws new errors each time, its spread centred on the pooled value (single-record fits
    of a bounded tail are biased low, which would otherwise put the interval below it).
    """
    from . import extremes as EV
    t = np.asarray(time, "datetime64[h]")
    pred = np.asarray(pred, float)
    yr = t.astype("datetime64[Y]").astype(int) + 1970
    years_u, inv = np.unique(yr, return_inverse=True)
    T = np.asarray(periods, float)
    rng = np.random.default_rng(seed)
    noisy = lambda v: v * np.exp(rng.normal(0, sigma, v.shape)) if sigma else v

    def ann_max(v, ix=inv, ny=len(years_u)):
        out = np.full(ny, -np.inf)
        np.maximum.at(out, ix, v)
        return out[np.isfinite(out)]

    def pot(v, yrs):
        n = int(round(rate * yrs))
        s = np.sort(v)[::-1]
        u = 0.5 * (s[n - 1] + s[n])
        return u, v[v > u]

    # central values: pooled replicates
    am = np.concatenate([ann_max(noisy(pred)) for _ in range(n_rep)])
    pg = EV.fit_gev(am)
    pool = np.concatenate([noisy(pred) for _ in range(n_rep)])
    u, exc = pot(pool, years * n_rep)
    pp = EV.fit_gpd(exc - u)
    rate_eff = len(exc) / (years * n_rep)
    # bootstrap
    bg, bp = [], []
    for _ in range(n_boot):
        pick = rng.integers(0, len(years_u), len(years_u))          # resample whole years
        sel = np.concatenate([np.flatnonzero(inv == k) for k in pick])
        ix = np.repeat(np.arange(len(pick)), [np.sum(inv == k) for k in pick])
        bg.append(EV.gev_level(EV.fit_gev(ann_max(noisy(pred[sel]), ix, len(pick))), T))
        vb = noisy(rng.choice(pred, max(10, rng.poisson(len(pred)))))
        ub, eb = pot(vb, years)
        bp.append(EV.gpd_level(EV.fit_gpd(eb - ub), ub, len(eb) / years, T))
    a = (1 - conf) / 2
    bg, bp = np.array(bg), np.array(bp)
    # The pooled fit (n_rep x the record) is less biased than one-record fits, whose
    # bounded-tail shapes come out too negative; centre the bootstrap spread on it.
    lg, lp = EV.gev_level(pg, T), EV.gpd_level(pp, u, rate_eff, T)
    bg = bg - np.median(bg, axis=0) + lg
    bp = bp - np.median(bp, axis=0) + lp
    note = f"transfer scatter {100 * (np.exp(sigma) - 1):.0f}% included ({n_rep} noisy replicates)"
    gev = EV.EVResult("GEV (annual maxima)", {"xi": pg[0], "loc": pg[1], "scale": pg[2]}, T, EV.gev_level(pg, T),
                      np.quantile(bg, a, axis=0), np.quantile(bg, 1 - a, axis=0), ann_max(pred),
                      float(len(years_u)), conf, notes=[note])
    gpd = EV.EVResult("GPD (peaks over threshold)", {"xi": pp[0], "scale": pp[1]}, T,
                      EV.gpd_level(pp, u, rate_eff, T), np.quantile(bp, a, axis=0), np.quantile(bp, 1 - a, axis=0),
                      pot(pred, years)[1], years, conf, threshold=float(u), rate=float(rate_eff),
                      notes=[note])
    return {"gev": gev, "gpd": gpd}


@dataclass
class LevelResponse:
    """Transfer fitted to storm runs at mean sea level, times a water level response
    ``exp(k * wl)`` measured on the same storms run again with their water level (paired
    runs, so the response is not confounded with the storms' other differences)."""
    base: Transfer
    k: float              # log Hs change per m of water level
    k_se: float
    n_pairs: int
    wl_range: tuple

    def __getattr__(self, name):           # point, coef, sigma, r2, n, hs_range ... of the base fit
        if name == "base":
            raise AttributeError(name)
        return getattr(self.base, name)

    @property
    def terms(self):
        return tuple(self.base.terms) + ("wl (paired)",)

    def predict(self, hs, tp, dirn, wl=None):
        p = self.base.predict(hs, tp, dirn)
        return p if wl is None else p * np.exp(self.k * np.asarray(wl, float))

    def wl_effect(self, dz: float = 0.5) -> float:
        return float(100 * (np.exp(self.k * dz) - 1))

    def wl_effect_se(self, dz: float = 0.5) -> float:
        return float(100 * abs(dz) * self.k_se * np.exp(self.k * dz))

    def to_dict(self):
        return self.base.to_dict() | {"wl_response": "paired runs", "k_per_m": self.k, "k_se": self.k_se,
                                      "n_pairs": self.n_pairs, "wl_range": list(self.wl_range),
                                      "pct_per_0.5m": self.wl_effect(), "pct_per_0.5m_se": self.wl_effect_se()}


def level_response(base: Transfer, wl, hs_with, hs_msl) -> LevelResponse:
    """``k`` in Hs_with / Hs_msl = exp(k * wl) by least squares through the origin (no level,
    no change), from storms run both ways."""
    wl, a, b = (np.asarray(v, float) for v in (wl, hs_with, hs_msl))
    ok = np.isfinite(wl) & (a > 0) & (b > 0)
    x, y = wl[ok], np.log(a[ok] / b[ok])
    sxx = float(np.sum(x * x))
    if len(x) < 3 or sxx <= 0:
        return LevelResponse(base, 0.0, float("nan"), int(len(x)), ())
    k = float(np.sum(x * y) / sxx)
    se = float(np.sqrt(np.sum((y - k * x) ** 2) / (len(x) - 1) / sxx))
    return LevelResponse(base, k, se, int(len(x)), (float(x.min()), float(x.max())))
