"""Core metocean statistics, environmental contours, wind extremes, and EVA diagnostics.

Extends ``swanagent.extremes`` with standard metocean consultancy deliverables:

1. **Joint Hs-Tp model & environmental contours** (DNV-RP-C205 Sec. 3.6.3, 3.7.2):
   Hs marginal (observed sea states joined to the storm GPD, or one Weibull) + conditional
   lognormal Tp | Hs, IFORM and ISORM contours checked against the storm return
   levels, and extracted design sea states (max Hs, steepest, longest Tp) per return period.
2. **Wind statistics & extremes**:
   U10 directional rose table, Weibull marginal fit, and GEV/GPD return levels for
   1-h mean (ERA5 native), 10-min mean, and 3-s gust (configurable gust factors,
   disclosed in ``standards_meta.defaulted_inputs``).
3. **Directional & seasonal extremes**:
   Per-sector and per-season GPD/GEV extreme value fits with bootstrap intervals and
   omni-directional consistency checks.
4. **Wave climate summary tables**:
   Hs-Dir and Hs-Tp percentage occurrence tables and monthly statistics (mean, P10,
   P50, P90, P95, P99, max) with Markdown and CSV export.
5. **EVA uncertainty & diagnostics**:
   Kolmogorov-Smirnov (KS) and Anderson-Darling (AD) goodness-of-fit tests with
   parametric bootstrap p-values, threshold stability, and declustering sensitivity.

Needs scipy (``pip install "swan-agent[extremes]"``).
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

from . import extremes as EV
from .standards import ev_flags, standards_meta

G = 9.81
DEFAULT_PERIODS = (1, 10, 50, 100)
HS_BODY_Q = 0.90             # contours use the observed Hs up to this quantile, then join the storm GPD
CONTOUR_BELOW = 0.05         # warn when a contour's top is this far below the storm return levels
DEFAULT_GUST_10MIN = 1.06    # 1-h mean to 10-min mean (open-sea default; user-overridable)
DEFAULT_GUST_3S = 1.35       # 1-h mean to 3-s gust (open-sea default; user-overridable)
DEFAULT_SEASONS = {
    "DJF": (12, 1, 2),
    "MAM": (3, 4, 5),
    "JJA": (6, 7, 8),
    "SON": (9, 10, 11),
}
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

SECTOR_LABELS_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
SECTOR_LABELS_12 = ("N", "NNE/NE", "ENE/E", "E", "ESE/SE", "SSE/S",
                    "S", "SSW/SW", "WSW/W", "W", "WNW/NW", "NNW/N")
SECTOR_LABELS_16 = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
                    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def _sector_labels(n: int) -> list[str]:
    if n == 8:
        return list(SECTOR_LABELS_8)
    if n == 16:
        return list(SECTOR_LABELS_16)
    width = 360.0 / n
    return [f"{(i * width) % 360:.0f}deg" for i in range(n)]


def _sector_indices(direction: np.ndarray, sectors: int) -> np.ndarray:
    width = 360.0 / sectors
    d = np.asarray(direction, dtype=float) % 360.0
    return np.floor(((d + 0.5 * width) % 360.0) / width).astype(int) % sectors


def _months(time) -> np.ndarray:
    t = np.asarray(time, dtype="datetime64[M]")
    return (t.astype("int64") % 12) + 1


# --------------------------------------------------------------------------- 1. Joint Hs-Tp & contours

def _storm_marginal(h: np.ndarray, storms, dt_hours: float) -> dict:
    """Hs marginal whose T-year level is the GPD storm return level.

    A storm lasts many sea states, so a distribution fitted to all of them either misses the storms
    (one Weibull, set by the bulk of the record) or counts each storm several times. Here a level x
    above the storm threshold is exceeded with probability (storms per year above x) / (sea states
    per year); the observed sea states are used up to ``HS_BODY_Q``, and a monotone cubic in ln(p)
    joins the two.
    """
    ev = storms.to_dict() if isinstance(storms, EV.EVResult) else storms
    # quantiles stand in for the sample (small enough for JSON); denser at the calm end
    body_p = np.concatenate([[0.0], np.logspace(-5, -2, 31), np.linspace(0.015, HS_BODY_Q, 178)])
    m = {
        "kind": "storm_gpd", "threshold": float(ev["threshold"]), "rate": float(ev["rate"]),
        "xi": float(ev["params"]["xi"]), "scale": float(ev["params"]["scale"]),
        "sea_states_per_yr": 8766.0 / float(dt_hours),
        "body_p": [float(v) for v in body_p],
        "body_hs": [float(v) for v in np.quantile(h, body_p)],
    }
    if m["threshold"] < m["body_hs"][-1] or m["rate"] / m["sea_states_per_yr"] >= 1.0 - HS_BODY_Q:
        raise ValueError("storm threshold lies inside the body of the Hs record: fit the storms to the same "
                         "record with a lower rate (storms per year)")
    return m


def _hs_isf(fit: dict, p_exc) -> np.ndarray:
    """Hs exceeded with probability ``p_exc`` per sea state, for a :func:`fit_joint_hs_tp` model."""
    p = np.asarray(p_exc, dtype=float)
    m = fit.get("hs_marginal") or {"kind": "weibull"}
    if m["kind"] == "weibull":
        from scipy import stats
        w = fit["weibull"]
        return stats.weibull_min.isf(p, w["shape"], loc=w["loc"], scale=w["scale"])
    from scipy.interpolate import CubicHermiteSpline
    p_body, p_storm = 1.0 - HS_BODY_Q, m["rate"] / m["sea_states_per_yr"]
    body = np.interp(1.0 - p, m["body_p"], m["body_hs"])
    # join in y = -ln(p) with the slopes of both sides; 3 x the mean slope keeps it monotone
    y0, y1, x0, x1 = -math.log(p_body), -math.log(p_storm), m["body_hs"][-1], m["threshold"]
    steepest = 3.0 * (x1 - x0) / (y1 - y0)
    k = 10                                       # body slope over the last few quantiles
    slope0 = (x0 - m["body_hs"][-1 - k]) / (y0 + math.log(1.0 - m["body_p"][-1 - k]))
    join = CubicHermiteSpline([y0, y1], [x0, x1], [min(slope0, steepest), min(m["scale"], steepest)])(
        np.clip(-np.log(p), y0, y1))
    tail = EV.gpd_level((m["xi"], m["scale"]), m["threshold"], m["rate"],
                        1.0 / (np.minimum(p, p_storm) * m["sea_states_per_yr"]))
    return np.where(p >= p_body, body, np.where(p > p_storm, join, tail))


def fit_joint_hs_tp(hs, tp, *, weibull_loc: float | None = 0.0, n_bins: int = 14,
                    storms=None, dt_hours: float = 3.0) -> dict:
    """Fit the Hs marginal and conditional lognormal Tp | Hs (DNV-RP-C205 3.6.3).

    Parameters
    ----------
    hs, tp : array-like
        Paired significant wave height (m) and peak period (s).
    weibull_loc : float or None
        Fixed location parameter for Weibull (default 0.0 = 2-parameter Weibull;
        pass None for free 3-parameter Weibull).
    n_bins : int
        Number of quantile bins of Hs used to fit conditional ln(Tp) mean and std.
    storms : extremes.EVResult or dict, optional
        GPD fit of the storm peaks of the same record (``extremes.analyse(...)["gpd"]`` or its
        ``to_dict()``). With it the Hs marginal follows the storm return levels in the tail.
        Without it the marginal is one Weibull through all sea states, which can fall well below
        the storms.
    dt_hours : float
        Sea-state duration in hours; used with ``storms``.

    Returns
    -------
    dict
        Hs marginal, Weibull parameters, conditional lognormal polynomial
        coefficients ``mu(h) = c_mu[0]*ln(1+h) + c_mu[1]`` and
        ``sd(h) = clip(c_sd[0]*h + c_sd[1], 0.04, 0.35)``, and bin diagnostics.
    """
    from scipy import stats

    h = np.asarray(hs, dtype=float)
    t = np.asarray(tp, dtype=float)
    ok = np.isfinite(h) & np.isfinite(t) & (h > 0) & (t > 0)
    h, t = h[ok], t[ok]
    if h.size < 50:
        raise ValueError("fit_joint_hs_tp requires at least 50 finite (Hs, Tp) pairs")

    if weibull_loc is not None:
        shape_w, loc_w, scale_w = stats.weibull_min.fit(h, floc=float(weibull_loc))
    else:
        shape_w, loc_w, scale_w = stats.weibull_min.fit(h)

    log_t = np.log(t)
    q_edges = np.unique(np.percentile(h, np.linspace(0, 99, max(int(n_bins), 5))))
    hc, mu_b, sd_b, counts = [], [], [], []
    for lo, hi in zip(q_edges[:-1], q_edges[1:]):
        sel = (h >= lo) & (h <= hi)
        if int(sel.sum()) >= 8:
            hc.append(float(np.mean(h[sel])))
            mu_b.append(float(np.mean(log_t[sel])))
            sd_b.append(max(float(np.std(log_t[sel], ddof=1)), 0.04))
            counts.append(int(sel.sum()))
    if len(hc) < 2:
        # Degenerate narrow-range sample: fall back to constant conditional moments
        c_mu = [0.0, float(np.mean(log_t))]
        c_sd = [0.0, max(float(np.std(log_t, ddof=1)), 0.04)]
    else:
        hc_arr = np.asarray(hc)
        c_mu = [float(v) for v in np.polyfit(np.log1p(hc_arr), np.asarray(mu_b), 1)]
        c_sd = [float(v) for v in np.polyfit(hc_arr, np.asarray(sd_b), 1)]

    return {
        "n": int(h.size),
        "hs_marginal": {"kind": "weibull"} if storms is None else _storm_marginal(h, storms, dt_hours),
        "weibull": {"shape": float(shape_w), "loc": float(loc_w), "scale": float(scale_w)},
        "cond_lognormal": {
            "mu_coeffs_log1p_hs": c_mu,
            "sd_coeffs_hs": c_sd,
            "sd_clip": [0.04, 0.35],
        },
        "bins": [
            {"hs_mean": hc[i], "mu_log_tp": mu_b[i], "sd_log_tp": sd_b[i], "n": counts[i]}
            for i in range(len(hc))
        ],
    }


def environmental_contours(
    hs,
    tp,
    *,
    periods=DEFAULT_PERIODS,
    method: str = "iform",
    dt_hours: float = 3.0,
    n_angles: int = 360,
    weibull_loc: float | None = 0.0,
    model: dict | None = None,
    storms=None,
) -> dict:
    """Compute IFORM or ISORM environmental contours and design sea states (DNV-RP-C205 3.7.2).

    Parameters
    ----------
    hs, tp : array-like
        Paired Hs (m) and Tp (s). Ignored if ``model`` is provided.
    periods : tuple of float
        Return periods in years.
    method : {"iform", "isorm"}
        ``"iform"`` uses reliability index ``beta = norm.isf(p_exc)`` (1D hyperplane
        exceedance); ``"isorm"`` uses ``beta = sqrt(chi2(df=2).isf(p_exc))`` (2D
        circle exceedance, more conservative).
    dt_hours : float
        Sea-state duration in hours (default 3.0 h per DNV-RP-C205).
    n_angles : int
        Number of points along each contour.
    weibull_loc : float or None
        Passed to :func:`fit_joint_hs_tp` when ``model`` is None.
    model : dict, optional
        Pre-fitted output of :func:`fit_joint_hs_tp`.
    storms : extremes.EVResult or dict, optional
        Storm GPD fit passed to :func:`fit_joint_hs_tp` when ``model`` is None. Give it for design
        values: the top of an IFORM contour is then the GPD return level.

    Returns
    -------
    dict
        Contains ``method``, ``dt_hours``, ``model``, ``contours`` (keyed by string
        return period), and ``standards_meta``.
    """
    from scipy import stats

    meth = method.lower().strip()
    if meth not in ("iform", "isorm"):
        raise ValueError(f"method must be 'iform' or 'isorm', got {method!r}")

    fit = model if model is not None else fit_joint_hs_tp(
        hs, tp, weibull_loc=weibull_loc, storms=storms, dt_hours=dt_hours)
    marginal = fit.get("hs_marginal") or {"kind": "weibull"}
    c_mu = fit["cond_lognormal"]["mu_coeffs_log1p_hs"]
    c_sd = fit["cond_lognormal"]["sd_coeffs_hs"]
    sd_lo, sd_hi = fit["cond_lognormal"]["sd_clip"]

    n_per_yr = 8766.0 / float(dt_hours)
    theta = np.linspace(0.0, 2.0 * np.pi, int(n_angles), endpoint=False)
    contours: dict[str, dict] = {}

    for T_yr in periods:
        T_f = float(T_yr)
        p_exc = 1.0 / (T_f * n_per_yr)
        if meth == "iform":
            beta = float(stats.norm.isf(p_exc))
        else:
            beta = float(math.sqrt(stats.chi2.isf(p_exc, df=2)))

        u1 = beta * np.cos(theta)
        u2 = beta * np.sin(theta)
        p1 = np.clip(stats.norm.sf(u1), 1e-12, 1.0 - 1e-12)
        hs_c = np.maximum(_hs_isf(fit, p1), 1e-4)
        mu_c = np.polyval(c_mu, np.log1p(hs_c))
        sd_c = np.clip(np.polyval(c_sd, hs_c), sd_lo, sd_hi)
        tp_c = np.exp(mu_c + sd_c * u2)
        steep = hs_c / (G * tp_c ** 2 / (2.0 * np.pi))

        k_hs = int(np.argmax(hs_c))
        k_st = int(np.argmax(steep))
        k_tp = int(np.argmax(tp_c))
        high_mask = hs_c >= 0.90 * hs_c[k_hs]
        tp_band = [float(np.min(tp_c[high_mask])), float(np.max(tp_c[high_mask]))]

        key = f"{T_f:g}"
        contours[key] = {
            "return_period_yr": T_f,
            "p_exc": float(p_exc),
            "beta": beta,
            "hs": [round(float(v), 4) for v in hs_c],
            "tp": [round(float(v), 4) for v in tp_c],
            "design_states": {
                "max_hs": {
                    "hs": round(float(hs_c[k_hs]), 3),
                    "tp": round(float(tp_c[k_hs]), 2),
                    "steepness": round(float(steep[k_hs]), 5),
                },
                "steepest": {
                    "hs": round(float(hs_c[k_st]), 3),
                    "tp": round(float(tp_c[k_st]), 2),
                    "steepness": round(float(steep[k_st]), 5),
                },
                "longest_tp": {
                    "hs": round(float(hs_c[k_tp]), 3),
                    "tp": round(float(tp_c[k_tp]), 2),
                    "steepness": round(float(steep[k_tp]), 5),
                },
                "tp_range_at_90pct_max_hs": [round(tp_band[0], 2), round(tp_band[1], 2)],
            },
        }

    defaulted = [f"dt_hours={dt_hours:g}", f"contour_method={meth}"]
    caveats = []
    if marginal["kind"] == "weibull":
        defaulted.append(f"hs_marginal=one Weibull through all sea states (loc={fit['weibull']['loc']:.3g})")
        caveats.append("The Weibull Hs marginal is set by the bulk of the record and can fall well below the "
                       "GEV/GPD storm return levels: compare them (contour_check) before using the contours.")

    return {
        "method": meth,
        "dt_hours": float(dt_hours),
        "model": fit,
        "contours": contours,
        "standards_meta": standards_meta(
            workflow="environmental_contours",
            standards=["DNVGL-RP-C205 (2017) Sec. 3.6.3 & 3.7.2", "ISO 19901-1:2015 Cl. 5.7 & 8"],
            defaulted_inputs=defaulted,
            caveats=caveats + [
                "Joint Hs-Tp fit assumes a single unimodal sea-state population; "
                "bimodal swell/wind-sea climates should also be checked per partition or sector.",
                "Conditional ln(Tp) moments use fitted forms mu = a ln(1+Hs) + b and sigma = c Hs + d "
                "(clipped 0.04-0.35), not DNV-RP-C205's a0 + a1 Hs^a2 and b0 + b1 exp(-b2 Hs).",
            ],
        ),
    }


def contour_check(contours: dict, ev: dict) -> dict:
    """Compare each contour's largest Hs with the GEV and GPD storm return levels.

    Parameters
    ----------
    contours : dict
        Output of :func:`environmental_contours`.
    ev : dict
        ``{"gev": ..., "gpd": ...}`` as written by ``EVResult.to_dict`` for the same record
        (e.g. :func:`eva_diagnostics`) and periods.

    Returns
    -------
    dict
        ``rows`` per return period and ``warnings`` for contours more than ``CONTOUR_BELOW``
        below the higher of the two.
    """
    levels = {m: {float(r["T"]): float(r["level"]) for r in ev[m]["return_levels"]} for m in ("gev", "gpd")}
    rows, warnings = [], []
    for c in contours["contours"].values():
        T = float(c["return_period_yr"])
        top, gev, gpd = float(c["design_states"]["max_hs"]["hs"]), levels["gev"][T], levels["gpd"][T]
        diff = top / max(gev, gpd) - 1.0
        rows.append({"return_period_yr": T, "contour_max_hs": round(top, 3), "gev": round(gev, 3),
                     "gpd": round(gpd, 3), "diff_pct": round(100.0 * diff, 1) + 0.0})
        if diff < -CONTOUR_BELOW:
            warnings.append(
                f"{contours['method'].upper()} {T:g}-yr contour tops out at {top:.2f} m, {-100.0 * diff:.0f}% below "
                f"the higher storm return level ({max(gev, gpd):.2f} m): use the return level as the design Hs."
            )
    return {"rows": rows, "warnings": warnings}


# --------------------------------------------------------------------------- 2. Wind statistics & extremes

def wind_statistics(
    time,
    u10,
    v10,
    *,
    periods=DEFAULT_PERIODS,
    sectors: int = 16,
    speed_bins=(0.0, 3.0, 6.0, 9.0, 12.0, 15.0, np.inf),
    rate: float = 3.0,
    min_gap_h: float = 48.0,
    n_boot: int = 500,
    gust_factor_10min: float = DEFAULT_GUST_10MIN,
    gust_factor_3s: float = DEFAULT_GUST_3S,
    seed: int = 0,
) -> dict:
    """Wind speed/direction statistics, Weibull fit, rose table, and U10 return levels.

    ERA5 10 m winds are treated as 1-h mean winds; 10-min mean and 3-s gust extremes
    are scaled by ``gust_factor_10min`` and ``gust_factor_3s`` (disclosed in
    ``standards_meta.defaulted_inputs``).
    """
    from scipy import stats

    t = np.asarray(time, dtype="datetime64[h]")
    u = np.asarray(u10, dtype=float)
    v = np.asarray(v10, dtype=float)
    ok = np.isfinite(u) & np.isfinite(v)
    t_ok, u_ok, v_ok = t[ok], u[ok], v[ok]
    if u_ok.size < 100:
        raise ValueError("wind_statistics requires at least 100 finite (u10, v10) samples")

    speed = np.hypot(u_ok, v_ok)
    dir_from = (180.0 + np.degrees(np.arctan2(u_ok, v_ok))) % 360.0

    pos = speed[speed > 0]
    w_shape, _, w_scale = stats.weibull_min.fit(pos, floc=0.0)

    rose = hs_dir_table(speed, dir_from, sectors=sectors, hs_bins=speed_bins, var_name="U10")
    monthly = monthly_statistics(t_ok, speed, name="U10")

    ev = EV.analyse(t_ok, speed, periods=periods, rate=rate, min_gap_h=min_gap_h,
                    n_boot=n_boot)

    def _scaled_levels(ev_res: EV.EVResult, factor: float) -> dict:
        return {
            f"{float(T):g}": {
                "level": round(float(val) * factor, 2),
                "lower": round(float(lo) * factor, 2),
                "upper": round(float(hi) * factor, 2),
            }
            for T, val, lo, hi in zip(ev_res.periods, ev_res.levels, ev_res.lower, ev_res.upper)
        }

    extremes_out = {}
    for key in ("gev", "gpd"):
        r = ev[key]
        extremes_out[key] = {
            "fit": r.to_dict(),
            "u10_1h": _scaled_levels(r, 1.0),
            "u10_10min": _scaled_levels(r, float(gust_factor_10min)),
            "u10_3s_gust": _scaled_levels(r, float(gust_factor_3s)),
        }

    return {
        "n": int(speed.size),
        "years": round(float(EV.record_years(t_ok, speed)), 3),
        "summary": {
            "mean": round(float(np.mean(speed)), 3),
            "std": round(float(np.std(speed)), 3),
            "p50": round(float(np.percentile(speed, 50)), 3),
            "p90": round(float(np.percentile(speed, 90)), 3),
            "p99": round(float(np.percentile(speed, 99)), 3),
            "max": round(float(np.max(speed)), 3),
        },
        "weibull": {"shape": round(float(w_shape), 4), "scale": round(float(w_scale), 4)},
        "gust_factors": {
            "1h_to_10min": float(gust_factor_10min),
            "1h_to_3s": float(gust_factor_3s),
        },
        "rose": rose,
        "monthly": monthly,
        "extremes": extremes_out,
        "standards_meta": standards_meta(
            workflow="wind_statistics",
            standards=["DNVGL-RP-C205 (2017) Sec. 2"],
            defaulted_inputs=[
                f"gust_factor_10min={gust_factor_10min:g}",
                f"gust_factor_3s={gust_factor_3s:g}",
                f"pot_rate={rate:g}/yr",
                f"min_gap_h={min_gap_h:g}h",
            ],
            extrapolated=ev_flags({k: ev[k] for k in ("gev", "gpd")}, "wind U10 "),
            caveats=[
                "ERA5 10 m winds represent ~0.25 deg grid-cell averages; local coastal orography "
                "and sheltering are not resolved.",
                "ERA5 u10/v10 are hourly instantaneous model values, taken here as 1-h means for the gust factors.",
            ],
        ),
    }


# --------------------------------------------------------------------------- 3. Directional & seasonal extremes

def _gpd_sector_fit(
    time_sub,
    x_sub,
    total_years: float,
    periods,
    *,
    rate: float,
    min_gap_h: float,
    n_boot: int,
    min_storms: int,
    seed: int,
) -> dict:
    """Fit POT/GPD to a directional or seasonal subset over ``total_years``."""
    x_arr = np.asarray(x_sub, dtype=float)
    t_arr = np.asarray(time_sub, dtype="datetime64[h]")
    ok = np.isfinite(x_arr)
    x_arr, t_arr = x_arr[ok], t_arr[ok]
    if x_arr.size < 30:
        return {"status": "insufficient_data", "n_samples": int(x_arr.size), "n_storms": 0}

    base = float(np.nanpercentile(x_arr, 85))
    pk = EV.storm_peaks(t_arr, x_arr, base, min_gap_h=min_gap_h)
    if len(pk) < min_storms:
        # Try lower base (75th percentile) before declaring insufficient
        base = float(np.nanpercentile(x_arr, 75))
        pk = EV.storm_peaks(t_arr, x_arr, base, min_gap_h=min_gap_h)
    if len(pk) < min_storms:
        return {
            "status": "insufficient_data",
            "n_samples": int(x_arr.size),
            "n_storms": int(len(pk)),
            "max": round(float(np.max(x_arr)), 3),
        }

    n_target = max(min_storms, int(round(rate * total_years)))
    if n_target >= len(pk):
        n_target = len(pk) - 1
    order = pk[np.argsort(x_arr[pk])[::-1]]
    u = float(0.5 * (x_arr[order[n_target - 1]] + x_arr[order[n_target]]))
    sample = x_arr[np.sort(order[:n_target])]
    lam = len(sample) / float(total_years)
    xi, scale = EV.fit_gpd(sample - u, method="mle")
    periods_arr = np.asarray(periods, dtype=float)
    levels = EV.gpd_level((xi, scale), u, lam, periods_arr)

    rng = np.random.default_rng(seed)
    boot = np.full((n_boot, len(periods_arr)), np.nan)
    for b in range(n_boot):
        nb = max(5, int(rng.poisson(len(sample))))
        yb = rng.choice(sample - u, size=nb, replace=True)
        try:
            pb = EV.fit_gpd(yb, method="mle")
            boot[b] = EV.gpd_level(pb, u, nb / float(total_years), periods_arr)
        except Exception:
            continue
    lo = np.nanpercentile(boot, 5.0, axis=0)
    hi = np.nanpercentile(boot, 95.0, axis=0)

    return {
        "status": "ok",
        "n_samples": int(x_arr.size),
        "n_storms": int(len(sample)),
        "threshold": round(u, 4),
        "rate_per_yr": round(lam, 4),
        "params": {"xi": round(float(xi), 4), "scale": round(float(scale), 4)},
        "max": round(float(np.max(x_arr)), 3),
        "levels": {
            f"{float(T):g}": {
                "level": round(float(lv), 3),
                "lower": round(float(l0), 3),
                "upper": round(float(u0), 3),
            }
            for T, lv, l0, u0 in zip(periods_arr, levels, lo, hi)
        },
    }


def _gpd_annual_nonexc(fit: dict, x_val: float) -> float:
    """Annual non-exceedance probability exp(-lambda * P(X > x_val | X > u)) for a fitted sector/season."""
    if fit.get("status") != "ok":
        return 1.0
    u = float(fit["threshold"])
    lam = float(fit["rate_per_yr"])
    xi = float(fit["params"]["xi"])
    scale = float(fit["params"]["scale"])
    if x_val <= u:
        return math.exp(-lam)
    y = x_val - u
    if abs(xi) < 1e-6:
        surv = math.exp(-y / scale)
    else:
        w = 1.0 + xi * y / scale
        if w <= 0.0:
            surv = 0.0
        else:
            surv = w ** (-1.0 / xi)
    return math.exp(-lam * surv)


def _omni_consistency_check(omni_gpd: EV.EVResult, sub_fits: dict[str, dict], periods) -> dict:
    """Compare subset (directional/seasonal) extremes against omni-directional GPD fit."""
    checks = {}
    warnings: list[str] = []
    for T in periods:
        key = f"{float(T):g}"
        omni_val = float(omni_gpd.curve(T))
        sub_vals = {
            k: v["levels"][key]["level"]
            for k, v in sub_fits.items()
            if v.get("status") == "ok" and key in v.get("levels", {})
        }
        if not sub_vals:
            checks[key] = {"omni": round(omni_val, 3), "status": "no_valid_subsets"}
            continue
        max_name = max(sub_vals, key=sub_vals.get)
        max_val = float(sub_vals[max_name])
        ratio = max_val / max(omni_val, 1e-9)

        # Product of annual non-exceedance probabilities across subsets at x = omni_val
        p_nonexc = 1.0
        for v in sub_fits.values():
            p_nonexc *= _gpd_annual_nonexc(v, omni_val)
        p_nonexc = min(max(p_nonexc, 1e-12), 1.0 - 1e-12)
        implied_T = -1.0 / math.log(p_nonexc)

        flag = "ok"
        if ratio > 1.05:
            flag = "sector_exceeds_omni"
            warnings.append(
                f"T={key} yr: dominant subset '{max_name}' ({max_val:.2f}) exceeds omni ({omni_val:.2f}) by {(ratio - 1)*100:.1f}%"
            )
        elif ratio < 0.80:
            flag = "subsets_below_omni"
            warnings.append(
                f"T={key} yr: largest subset '{max_name}' ({max_val:.2f}) is {(1 - ratio)*100:.1f}% below omni ({omni_val:.2f})"
            )

        checks[key] = {
            "omni": round(omni_val, 3),
            "max_subset": max_name,
            "max_subset_value": round(max_val, 3),
            "ratio_max_to_omni": round(ratio, 3),
            "implied_combined_T_at_omni": round(float(implied_T), 2),
            "flag": flag,
        }
    return {"by_period": checks, "warnings": warnings}


def directional_extremes(
    time,
    x,
    direction,
    *,
    sectors: int = 8,
    periods=DEFAULT_PERIODS,
    rate: float = 2.0,
    min_gap_h: float = 48.0,
    n_boot: int = 300,
    min_storms: int = 15,
    seed: int = 0,
) -> dict:
    """Directional-sector POT/GPD extreme values with omni-directional consistency check."""
    t = np.asarray(time, dtype="datetime64[h]")
    v = np.asarray(x, dtype=float)
    d = np.asarray(direction, dtype=float)
    ok = np.isfinite(v) & np.isfinite(d)
    t, v, d = t[ok], v[ok], d[ok]
    total_years = float(EV.record_years(t, v))
    omni = EV.analyse(t, v, periods=periods, rate=max(rate, 3.0), min_gap_h=min_gap_h,
                      n_boot=n_boot)

    labels = _sector_labels(sectors)
    sec_idx = _sector_indices(d, sectors)
    width = 360.0 / sectors
    sector_results: dict[str, dict] = {}
    for s, lbl in enumerate(labels):
        sel = sec_idx == s
        res = _gpd_sector_fit(
            t[sel], v[sel], total_years, periods,
            rate=rate, min_gap_h=min_gap_h, n_boot=n_boot,
            min_storms=min_storms, seed=seed + 100 + s,
        )
        res["centre_deg"] = round(s * width, 2)
        res["width_deg"] = round(width, 2)
        res["occurrence_pct"] = round(100.0 * float(sel.sum()) / max(v.size, 1), 2)
        sector_results[lbl] = res

    consistency = _omni_consistency_check(omni["gpd"], sector_results, periods)
    return {
        "sectors": sectors,
        "years": round(total_years, 3),
        "omni_gpd": omni["gpd"].to_dict(),
        "by_sector": sector_results,
        "consistency": consistency,
        "standards_meta": standards_meta(
            workflow="directional_extremes",
            standards=["DNVGL-RP-C205 (2017) Sec. 3.6.5", "ISO 19901-1:2015 Cl. 5.6"],
            defaulted_inputs=[f"sectors={sectors}", f"sector_pot_rate={rate:g}/yr", f"min_gap_h={min_gap_h:g}h"],
            extrapolated=ev_flags({"omni_gpd": omni["gpd"]}, "directional "),
            caveats=["Consistency check assumes independent sector exceedances (product of annual non-exceedance probabilities)."],
        ),
    }


def seasonal_extremes(
    time,
    x,
    *,
    seasons: dict[str, tuple[int, ...]] | None = None,
    periods=DEFAULT_PERIODS,
    rate: float = 1.5,
    min_gap_h: float = 48.0,
    n_boot: int = 300,
    min_storms: int = 15,
    seed: int = 0,
) -> dict:
    """Seasonal POT/GPD extreme values with omni-directional consistency check."""
    t = np.asarray(time, dtype="datetime64[h]")
    v = np.asarray(x, dtype=float)
    ok = np.isfinite(v)
    t, v = t[ok], v[ok]
    total_years = float(EV.record_years(t, v))
    omni = EV.analyse(t, v, periods=periods, rate=max(rate, 3.0), min_gap_h=min_gap_h,
                      n_boot=n_boot)

    season_map = seasons or DEFAULT_SEASONS
    months = _months(t)
    season_results: dict[str, dict] = {}
    for idx, (sname, mlist) in enumerate(season_map.items()):
        sel = np.isin(months, list(mlist))
        res = _gpd_sector_fit(
            t[sel], v[sel], total_years, periods,
            rate=rate, min_gap_h=min_gap_h, n_boot=n_boot,
            min_storms=min_storms, seed=seed + 200 + idx,
        )
        res["months"] = [int(m) for m in mlist]
        season_results[sname] = res

    consistency = _omni_consistency_check(omni["gpd"], season_results, periods)
    return {
        "years": round(total_years, 3),
        "omni_gpd": omni["gpd"].to_dict(),
        "by_season": season_results,
        "consistency": consistency,
        "standards_meta": standards_meta(
            workflow="seasonal_extremes",
            standards=["DNVGL-RP-C205 (2017) Sec. 3.6", "ISO 19901-1:2015 Cl. 5.5"],
            defaulted_inputs=[f"seasons={list(season_map.keys())}", f"season_pot_rate={rate:g}/yr"],
            extrapolated=ev_flags({"omni_gpd": omni["gpd"]}, "seasonal "),
        ),
    }


# --------------------------------------------------------------------------- 4. Wave climate summary tables

def _bin_labels(edges: np.ndarray) -> list[str]:
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        if np.isfinite(hi):
            out.append(f"{lo:g}-{hi:g}")
        else:
            out.append(f">={lo:g}")
    return out


def hs_dir_table(
    hs,
    direction,
    *,
    sectors: int = 16,
    hs_bins=(0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, np.inf),
    var_name: str = "Hs",
) -> dict:
    """Standard Hs (or U10) vs nautical coming-from direction percentage occurrence table."""
    h = np.asarray(hs, dtype=float)
    d = np.asarray(direction, dtype=float) % 360.0
    ok = np.isfinite(h) & np.isfinite(d) & (h >= 0)
    h, d = h[ok], d[ok]
    if h.size == 0:
        raise ValueError("hs_dir_table received no finite data")

    edges = np.asarray(hs_bins, dtype=float)
    row_labels = _bin_labels(edges)
    col_labels = _sector_labels(sectors)
    sec_idx = _sector_indices(d, sectors)
    n_rows = len(edges) - 1
    pct = np.zeros((n_rows, sectors), dtype=float)

    for i in range(n_rows):
        lo, hi = edges[i], edges[i + 1]
        in_row = (h >= lo) & (h < hi if i < n_rows - 1 else h <= hi)
        for s in range(sectors):
            pct[i, s] = 100.0 * float(np.sum(in_row & (sec_idx == s))) / h.size

    row_totals = pct.sum(axis=1)
    col_totals = pct.sum(axis=0)
    sector_stats = {}
    for s, lbl in enumerate(col_labels):
        vals = h[sec_idx == s]
        if vals.size:
            sector_stats[lbl] = {
                "pct": round(float(col_totals[s]), 2),
                "mean": round(float(np.mean(vals)), 3),
                "p90": round(float(np.percentile(vals, 90)), 3),
                "p99": round(float(np.percentile(vals, 99)), 3),
                "max": round(float(np.max(vals)), 3),
            }
        else:
            sector_stats[lbl] = {"pct": 0.0, "mean": None, "p90": None, "p99": None, "max": None}

    return {
        "var_name": var_name,
        "n": int(h.size),
        "direction_convention": "nautical coming-from (clockwise from N)",
        "row_labels": row_labels,
        "col_labels": col_labels,
        "pct": [[round(float(v), 3) for v in row] for row in pct],
        "row_totals": [round(float(v), 3) for v in row_totals],
        "col_totals": [round(float(v), 3) for v in col_totals],
        "sector_stats": sector_stats,
    }


def hs_tp_table(
    hs,
    tp,
    *,
    hs_step: float = 0.5,
    tp_step: float = 2.0,
    hs_bins=None,
    tp_bins=None,
) -> dict:
    """Standard Hs x Tp percentage occurrence scatter table with marginals."""
    h = np.asarray(hs, dtype=float)
    t = np.asarray(tp, dtype=float)
    ok = np.isfinite(h) & np.isfinite(t) & (h > 0) & (t > 0)
    h, t = h[ok], t[ok]
    if h.size == 0:
        raise ValueError("hs_tp_table received no finite data")

    he = np.asarray(hs_bins, dtype=float) if hs_bins is not None else np.arange(
        0.0, float(np.ceil(h.max() / hs_step) + 1) * hs_step, hs_step
    )
    te = np.asarray(tp_bins, dtype=float) if tp_bins is not None else np.arange(
        max(0.0, float(np.floor(t.min() / tp_step)) * tp_step),
        float(np.ceil(t.max() / tp_step) + 1) * tp_step,
        tp_step,
    )
    H2d, _, _ = np.histogram2d(h, t, bins=[he, te])
    pct = 100.0 * H2d / h.size
    return {
        "n": int(h.size),
        "hs_edges": [float(v) for v in he],
        "tp_edges": [float(v) for v in te],
        "row_labels": _bin_labels(he),
        "col_labels": _bin_labels(te),
        "pct": [[round(float(v), 3) for v in row] for row in pct],
        "row_totals": [round(float(v), 3) for v in pct.sum(axis=1)],
        "col_totals": [round(float(v), 3) for v in pct.sum(axis=0)],
    }


def monthly_statistics(time, values, *, name: str = "Hs") -> dict:
    """Monthly (Jan-Dec) and Annual summary statistics: n, mean, std, P10, P50, P90, P95, P99, max."""
    v = np.asarray(values, dtype=float)
    months = _months(time)

    def _stats(arr: np.ndarray) -> dict:
        arr = arr[np.isfinite(arr)]
        if arr.size == 0:
            return {"n": 0, "mean": None, "std": None, "p10": None, "p50": None,
                    "p90": None, "p95": None, "p99": None, "max": None}
        return {
            "n": int(arr.size),
            "mean": round(float(np.mean(arr)), 3),
            "std": round(float(np.std(arr)), 3),
            "p10": round(float(np.percentile(arr, 10)), 3),
            "p50": round(float(np.percentile(arr, 50)), 3),
            "p90": round(float(np.percentile(arr, 90)), 3),
            "p95": round(float(np.percentile(arr, 95)), 3),
            "p99": round(float(np.percentile(arr, 99)), 3),
            "max": round(float(np.max(arr)), 3),
        }

    rows = {MONTH_NAMES[m - 1]: _stats(v[months == m]) for m in range(1, 13)}
    rows["Annual"] = _stats(v)
    return {"name": name, "months": rows}


def write_table_csv(table: dict, path: str | Path) -> Path:
    """Write an ``hs_dir_table`` or ``hs_tp_table`` dict to a CSV file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Bin"] + list(table["col_labels"]) + ["Total_%"])
        for rlbl, row, rtot in zip(table["row_labels"], table["pct"], table["row_totals"]):
            w.writerow([rlbl] + [f"{v:.3f}" for v in row] + [f"{rtot:.3f}"])
        w.writerow(["Total_%"] + [f"{v:.3f}" for v in table["col_totals"]] + ["100.000"])
    return p


def write_monthly_csv(monthly: dict, path: str | Path) -> Path:
    """Write a ``monthly_statistics`` dict to a CSV file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    cols = ["Month", "n", "mean", "std", "p10", "p50", "p90", "p95", "p99", "max"]
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for m, st in monthly["months"].items():
            w.writerow([m] + [st[c] for c in cols[1:]])
    return p


# --------------------------------------------------------------------------- 5. EVA uncertainty & diagnostics

def _gev_cdf(x: np.ndarray, params: tuple[float, float, float]) -> np.ndarray:
    xi, loc, scale = params
    z = (np.asarray(x, dtype=float) - loc) / scale
    if abs(xi) < 1e-6:
        return np.exp(-np.exp(-z))
    w = np.maximum(1.0 + xi * z, 1e-12)
    return np.exp(-(w ** (-1.0 / xi)))


def _gpd_cdf(y: np.ndarray, params: tuple[float, float]) -> np.ndarray:
    xi, scale = params
    y = np.asarray(y, dtype=float)
    if abs(xi) < 1e-6:
        return 1.0 - np.exp(-y / scale)
    w = np.maximum(1.0 + xi * y / scale, 1e-12)
    return 1.0 - (w ** (-1.0 / xi))


def _ks_and_ad(cdf_vals: np.ndarray) -> tuple[float, float]:
    """Compute Kolmogorov-Smirnov D_n and Anderson-Darling A^2 on sorted CDF values."""
    u = np.clip(np.sort(np.asarray(cdf_vals, dtype=float)), 1e-12, 1.0 - 1e-12)
    n = u.size
    i = np.arange(1, n + 1, dtype=float)
    d_plus = float(np.max(i / n - u))
    d_minus = float(np.max(u - (i - 1.0) / n))
    ks = max(d_plus, d_minus)
    ad = float(-n - np.mean((2.0 * i - 1.0) * (np.log(u) + np.log(1.0 - u[::-1]))))
    return ks, ad


def goodness_of_fit(
    sample,
    dist: str,
    params,
    *,
    n_boot: int = 200,
    seed: int = 0,
) -> dict:
    """KS and Anderson-Darling goodness-of-fit test with parametric bootstrap p-values.

    Parameters
    ----------
    sample : array-like
        Annual maxima (for ``dist='gev'``) or threshold excesses ``x - u`` (for ``dist='gpd'``).
    dist : {"gev", "gpd"}
        Distribution family.
    params : tuple
        ``(xi, loc, scale)`` for GEV or ``(xi, scale)`` for GPD.
    n_boot : int
        Parametric bootstrap replicates for valid p-values when parameters are estimated
        from the same sample.
    """
    from scipy import stats

    arr = np.asarray(sample, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = arr.size
    if n < 5:
        raise ValueError("goodness_of_fit requires at least 5 observations")

    dname = dist.lower().strip()
    if dname == "gev":
        xi, loc, scale = params
        cdf_obs = _gev_cdf(arr, (xi, loc, scale))
    elif dname == "gpd":
        xi, scale = params
        cdf_obs = _gpd_cdf(arr, (xi, scale))
    else:
        raise ValueError(f"dist must be 'gev' or 'gpd', got {dist!r}")

    ks_obs, ad_obs = _ks_and_ad(cdf_obs)

    rng = np.random.default_rng(seed)
    ks_boot = np.empty(n_boot, dtype=float)
    ad_boot = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        if dname == "gev":
            # scipy genextreme uses c = -xi
            sim = stats.genextreme.rvs(-xi, loc=loc, scale=scale, size=n, random_state=rng)
            p_b = EV.fit_gev(sim, method="mle")
            cdf_b = _gev_cdf(sim, p_b)
        else:
            sim = stats.genpareto.rvs(xi, loc=0.0, scale=scale, size=n, random_state=rng)
            p_b = EV.fit_gpd(sim, method="mle")
            cdf_b = _gpd_cdf(sim, p_b)
        ks_boot[b], ad_boot[b] = _ks_and_ad(cdf_b)

    ks_p = float((np.sum(ks_boot >= ks_obs) + 1) / (n_boot + 1))
    ad_p = float((np.sum(ad_boot >= ad_obs) + 1) / (n_boot + 1))
    return {
        "dist": dname,
        "n": int(n),
        "ks_stat": round(ks_obs, 4),
        "ks_pvalue": round(ks_p, 4),
        "ad_stat": round(ad_obs, 4),
        "ad_pvalue": round(ad_p, 4),
        "n_boot": int(n_boot),
    }


def declustering_sensitivity(
    time,
    x,
    *,
    gaps_h=(24.0, 36.0, 48.0, 72.0, 96.0),
    rate: float = 3.0,
    periods=DEFAULT_PERIODS,
) -> list[dict]:
    """Evaluate POT/GPD sensitivity to storm declustering gap ``min_gap_h``."""
    years = float(EV.record_years(time, x))
    rows = []
    for gap in gaps_h:
        try:
            u, pk, _ = EV.pot_sample(time, x, rate=rate, min_gap_h=float(gap), years=years)
            sample = np.asarray(x, dtype=float)[pk]
            xi, scale = EV.fit_gpd(sample - u, method="mle")
            lam = len(sample) / years
            levels = EV.gpd_level((xi, scale), u, lam, np.asarray(periods, dtype=float))
            rows.append({
                "min_gap_h": float(gap),
                "n_storms": int(len(sample)),
                "threshold": round(float(u), 4),
                "xi": round(float(xi), 4),
                "scale": round(float(scale), 4),
                "levels": {f"{float(T):g}": round(float(lv), 3) for T, lv in zip(periods, levels)},
            })
        except Exception as exc:
            rows.append({"min_gap_h": float(gap), "error": str(exc)})
    return rows


def eva_diagnostics(
    time,
    x,
    *,
    periods=DEFAULT_PERIODS,
    rate: float = 3.0,
    min_gap_h: float = 48.0,
    rates=(1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0),
    gaps_h=(24.0, 36.0, 48.0, 72.0, 96.0),
    n_boot_gof: int = 200,
    n_boot_ev: int = 500,
    seed: int = 0,
) -> dict:
    """Full EVA diagnostic bundle: GEV/GPD fits, KS & AD GoF, threshold stability, declustering sensitivity."""
    ev = EV.analyse(time, x, periods=periods, rate=rate, min_gap_h=min_gap_h,
                    n_boot=n_boot_ev)
    gev = ev["gev"]
    gpd = ev["gpd"]

    gof_gev = goodness_of_fit(
        gev.sample, "gev",
        (gev.params["xi"], gev.params["loc"], gev.params["scale"]),
        n_boot=n_boot_gof, seed=seed + 11,
    )
    gof_gpd = goodness_of_fit(
        gpd.sample - gpd.threshold, "gpd",
        (gpd.params["xi"], gpd.params["scale"]),
        n_boot=n_boot_gof, seed=seed + 22,
    )
    stab = EV.threshold_stability(time, x, rates=rates, min_gap_h=min_gap_h, T=float(max(periods)))
    decluster = declustering_sensitivity(time, x, gaps_h=gaps_h, rate=rate, periods=periods)

    # Summary spread metrics for the longest return period
    t_max_key = f"{float(max(periods)):g}"
    stab_vals = [float(r["level"]) for r in stab if "level" in r and np.isfinite(r["level"])]
    dec_vals = [float(r["levels"][t_max_key]) for r in decluster
                if "levels" in r and t_max_key in r["levels"]]

    def _spread(vals: list[float]) -> dict:
        if len(vals) < 2:
            return {"min": None, "max": None, "spread_pct": None}
        mn, mx, med = min(vals), max(vals), float(np.median(vals))
        return {
            "min": round(mn, 3),
            "max": round(mx, 3),
            "spread_pct": round(100.0 * (mx - mn) / max(med, 1e-9), 2),
        }

    return {
        "gev": gev.to_dict(),
        "gpd": gpd.to_dict(),
        "gof": {"gev": gof_gev, "gpd": gof_gpd},
        "threshold_stability": stab,
        "threshold_spread_Tmax": _spread(stab_vals),
        "declustering_sensitivity": decluster,
        "declustering_spread_Tmax": _spread(dec_vals),
        "standards_meta": standards_meta(
            workflow="eva_diagnostics",
            standards=["DNVGL-RP-C205 (2017) Sec. 3.7", "ISO 19901-1:2015 Cl. 5.7"],
            defaulted_inputs=[f"pot_rate={rate:g}/yr", f"min_gap_h={min_gap_h:g}h", f"n_boot_gof={n_boot_gof}"],
            extrapolated=ev_flags({"gev": gev, "gpd": gpd}, "offshore "),
        ),
    }


# --------------------------------------------------------------------------- markdown report helper

NOT_ASSESSED_WHY = {
    "hs_tp_table": "Hs-Tp table: the record has no `tp`.",
    "environmental_contours": "Environmental contours: the record has no `tp`.",
    "hs_dir_table": "Hs-direction table: the record has no `dir`.",
    "directional_extremes": "Directional extremes: the record has no `dir`.",
    "wind_statistics": "Wind statistics and extremes: the record has no `u10` and `v10`.",
}


def format_metocean_markdown(results: dict, *, site: str = "Site") -> str:
    """Render a concise engineering Markdown summary of metocean core results."""
    lines = [f"# Metocean Summary: {site}", ""]

    if "eva_diagnostics" in results:
        diag = results["eva_diagnostics"]
        gof = diag["gof"]
        lines.extend([
            "## 1. EVA Diagnostics (Goodness-of-Fit, Threshold & Declustering)",
            "",
            "| Fit | n | KS stat | KS p-value | AD stat | AD p-value |",
            "|---|---|---|---|---|---|",
            f"| GEV (annual maxima) | {gof['gev']['n']} | {gof['gev']['ks_stat']:.4f} | "
            f"{gof['gev']['ks_pvalue']:.3f} | {gof['gev']['ad_stat']:.4f} | {gof['gev']['ad_pvalue']:.3f} |",
            f"| GPD (POT) | {gof['gpd']['n']} | {gof['gpd']['ks_stat']:.4f} | "
            f"{gof['gpd']['ks_pvalue']:.3f} | {gof['gpd']['ad_stat']:.4f} | {gof['gpd']['ad_pvalue']:.3f} |",
            "",
        ])
        ts = diag.get("threshold_spread_Tmax") or {}
        ds = diag.get("declustering_spread_Tmax") or {}
        if ts.get("spread_pct") is not None:
            lines.append(f"- Threshold stability spread (T_max): {ts['min']:.2f}–{ts['max']:.2f} m ({ts['spread_pct']:.1f}%).")
        if ds.get("spread_pct") is not None:
            lines.append(f"- Declustering gap spread (T_max): {ds['min']:.2f}–{ds['max']:.2f} m ({ds['spread_pct']:.1f}%).")
        lines.append("")

    for key in ("contours_iform", "contours_isorm"):
        if key in results:
            c = results[key]
            lines.extend([
                f"## Environmental Contours ({c['method'].upper()}, dt={c['dt_hours']:g} h)",
                "",
                "| Return period (yr) | Max Hs (m) | Assoc. Tp (s) | Tp range at 90% Hs_max (s) | Steepest Hs/Tp (m / s) |",
                "|---|---|---|---|---|",
            ])
            for pk, cv in c["contours"].items():
                ds = cv["design_states"]
                mh = ds["max_hs"]
                st = ds["steepest"]
                tr = ds["tp_range_at_90pct_max_hs"]
                lines.append(
                    f"| {pk} | {mh['hs']:.2f} | {mh['tp']:.1f} | {tr[0]:.1f}–{tr[1]:.1f} | "
                    f"{st['hs']:.2f} / {st['tp']:.1f} |"
                )
            lines.append("")

    for key, chk in (results.get("contour_check") or {}).items():
        lines.extend([
            f"## Contours against storm return levels ({key.upper()})",
            "",
            "| Return period (yr) | Contour max Hs (m) | GEV (m) | GPD (m) | Contour vs higher (%) |",
            "|---|---|---|---|---|",
        ])
        for r in chk["rows"]:
            lines.append(f"| {r['return_period_yr']:g} | {r['contour_max_hs']:.2f} | {r['gev']:.2f} | "
                         f"{r['gpd']:.2f} | {r['diff_pct']:+.1f} |")
        lines.extend(f"- **WARNING:** {w}" for w in chk["warnings"])
        lines.append("")

    if "directional" in results:
        dr = results["directional"]
        lines.extend([
            f"## Directional Extremes ({dr['sectors']} sectors, POT/GPD)",
            "",
            "| Sector | Occ. (%) | Storms | T=10 yr | T=50 yr | T=100 yr |",
            "|---|---|---|---|---|---|",
        ])
        for sec, sv in dr["by_sector"].items():
            if sv.get("status") != "ok":
                lines.append(f"| {sec} | {sv.get('occurrence_pct', 0):.1f} | {sv.get('n_storms', 0)} | — | — | — |")
                continue
            lv = sv["levels"]
            def _fmt(k):
                return f"{lv[k]['level']:.2f}" if k in lv else "—"
            lines.append(f"| {sec} | {sv['occurrence_pct']:.1f} | {sv['n_storms']} | {_fmt('10')} | {_fmt('50')} | {_fmt('100')} |")
        for w in dr.get("consistency", {}).get("warnings", []):
            lines.append(f"- **Consistency warning:** {w}")
        lines.append("")

    if "seasonal" in results:
        sr = results["seasonal"]
        lines.extend([
            "## Seasonal Extremes (POT/GPD)",
            "",
            "| Season | Months | Storms | T=10 yr | T=50 yr | T=100 yr |",
            "|---|---|---|---|---|---|",
        ])
        for sname, sv in sr["by_season"].items():
            mlist = ",".join(str(m) for m in sv.get("months", []))
            if sv.get("status") != "ok":
                lines.append(f"| {sname} | {mlist} | {sv.get('n_storms', 0)} | — | — | — |")
                continue
            lv = sv["levels"]
            def _fmt(k):
                return f"{lv[k]['level']:.2f}" if k in lv else "—"
            lines.append(f"| {sname} | {mlist} | {sv['n_storms']} | {_fmt('10')} | {_fmt('50')} | {_fmt('100')} |")
        lines.append("")

    if "wind" in results:
        wd = results["wind"]
        gf = wd["gust_factors"]
        gpd_w = wd["extremes"]["gpd"]
        lines.extend([
            "## Wind Statistics & Extremes (U10)",
            "",
            f"- Mean: {wd['summary']['mean']:.2f} m/s, P90: {wd['summary']['p90']:.2f} m/s, "
            f"P99: {wd['summary']['p99']:.2f} m/s, Max: {wd['summary']['max']:.2f} m/s "
            f"(Weibull shape={wd['weibull']['shape']:.2f}, scale={wd['weibull']['scale']:.2f} m/s).",
            f"- Gust factors (code defaults): 1h→10min = {gf['1h_to_10min']:g}, 1h→3s = {gf['1h_to_3s']:g}.",
            "",
            "| Return period (yr) | U10 1-h GPD (m/s) | U10 10-min (m/s) | U10 3-s gust (m/s) |",
            "|---|---|---|---|",
        ])
        for pk in gpd_w["u10_1h"]:
            u1 = gpd_w["u10_1h"][pk]["level"]
            u10m = gpd_w["u10_10min"][pk]["level"]
            u3 = gpd_w["u10_3s_gust"][pk]["level"]
            lines.append(f"| {pk} | {u1:.1f} | {u10m:.1f} | {u3:.1f} |")
        lines.append("")

    if "monthly_hs" in results:
        lines.extend([
            "## Monthly Hs Statistics (m)",
            "",
            "| Month | n | Mean | P50 | P90 | P99 | Max |",
            "|---|---|---|---|---|---|---|",
        ])
        for m, st in results["monthly_hs"]["months"].items():
            if st["n"] == 0:
                lines.append(f"| {m} | 0 | — | — | — | — | — |")
            else:
                lines.append(
                    f"| {m} | {st['n']} | {st['mean']:.2f} | {st['p50']:.2f} | "
                    f"{st['p90']:.2f} | {st['p99']:.2f} | {st['max']:.2f} |"
                )
        lines.append("")

    left_out = (results.get("standards_meta") or {}).get("not_assessed") or []
    if left_out:
        lines.extend(["## Not assessed", ""])
        lines.extend(f"- {NOT_ASSESSED_WHY.get(k, k)}" for k in left_out)
        lines.extend(["", "Fetch the missing variables with `python -m swanagent.fetch era5-record ... --vars tp,dir,u10,v10` "
                      "and give that folder as a second record.", ""])

    return "\n".join(lines)
