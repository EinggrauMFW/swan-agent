"""Onshore interface analyses: structure-toe design table, joint Hs-SWL probability,
total water level (TWL) flooding screening, and sea-level rise (SLR) scenarios.

Builds on ``swanagent.extremes``, ``swanagent.overtopping``, and ``swanagent.waterlevel``:

1. **Structure-toe design table** (``toe_design_table``): combines return-period Hm0,
   Tm-1,0 (or Tp / 1.1), wave direction, and SWL at a structure toe with water depth
   and depth-limited breaking check.
2. **Joint probability of waves and water level** (``joint_hs_swl``): concurrent Hs-SWL
   analysis using a Gaussian copula with semi-parametric (empirical body + GPD upper tail)
   marginals (JOIN-SEA / Hawkes 2002 style), producing joint return-period (Hs, SWL) design
   pairs under observed dependence vs independence.
3. **Total water level & coastal flooding screening** (``twl_flooding_screening``):
   hourly TWL(t) = SWL(t) + Stockdon (2006) R2%(t) against dune toe / crest levels,
   exceedance hours/yr, declustered event counts, Sallenger (2000) regimes, and optional
   SLR sensitivity.
4. **Sea-level rise scenarios** (``slr_scenarios``): evaluates user-selected SLR offsets
   on toe Hs (via paired water-level response k and depth limit), EurOtop (2018)
   overtopping discharge q, required crest raise, and Stockdon beach run-up / TWL.

Needs scipy for ``joint_hs_swl`` and TWL extreme fits (``pip install "swan-agent[extremes]"``).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from . import extremes as EV
from . import overtopping as OT
from .standards import standards_meta

G = 9.81
DEFAULT_PERIODS = (1, 10, 50, 100)


# --------------------------------------------------------------------------- 1. Design conditions at structure toe

def _goda_toe_cap(hs: float, tp: float, h_toe: float, slope: float) -> float:
    """Goda (2000) surf-zone limited Hs at the toe, with ``hs`` taken as given at the toe depth."""
    hm0, _, _ = OT.goda_hm0_toe(hs, tp, h_toe, h_toe, slope)
    return float(min(hm0, hs))


def _return_levels(fit: dict | None) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """(periods, levels, lower, upper) of a fit, or None when it holds no return levels.

    Reads what ``extremes.EVResult.to_dict`` writes (``return_levels: [{T, level, lower, upper}]``)
    and the column form ``{periods, levels, lower, upper}``.
    """
    fit = fit or {}
    rows = fit.get("return_levels")
    if isinstance(rows, list) and rows:
        cols = [[r["T"] for r in rows], [r["level"] for r in rows],
                [r.get("lower", r["level"]) for r in rows], [r.get("upper", r["level"]) for r in rows]]
    elif fit.get("periods") and fit.get("levels"):
        cols = [fit["periods"], fit["levels"], fit.get("lower", fit["levels"]), fit.get("upper", fit["levels"])]
    else:
        return None
    return tuple(np.asarray(c, dtype=float) for c in cols)


def _point_peaks(storm_peaks: dict | None, point: str) -> list[tuple]:
    """(tp, dir) of each SWAN storm at ``point``.

    ``design_waves.py nearshore`` writes ``{storm: {point: [hs, tp, dir]}}``; the form
    ``{point: [{tp, dir}, ...]}`` is read too.
    """
    peaks = storm_peaks or {}
    if isinstance(peaks.get(point), list):
        return [(r.get("tp"), r.get("dir")) for r in peaks[point] if isinstance(r, dict)]
    return [(by_point[point][1], by_point[point][2]) for by_point in peaks.values()
            if isinstance(by_point, dict) and by_point.get(point)]


def toe_design_table(
    design: dict | str | Path,
    water_levels: dict | str | Path | None = None,
    *,
    point: str,
    periods=DEFAULT_PERIODS,
    method: str = "gpd",
    toe_depth: float | None = None,
    foreshore_slope: float | None = None,
    tp_by_period: dict | None = None,
    dir_deg: float | None = None,
    datum: str | None = None,
    swl_fixed: float | None = None,
    guessed: list[str] | tuple[str, ...] = (),
) -> dict:
    """Combine return-period Hm0, Tm-1,0, direction, and SWL into one structure-toe design table.

    Parameters
    ----------
    design : dict or path to ``design.json``
        Output from ``scripts/design_waves.py nearshore``.
    water_levels : dict or path to ``water_levels.json``, optional
        Output from ``scripts/design_waves.py water-levels``.
    point : str
        Output point name inside ``design["points"]``.
    periods : tuple of float
        Return periods in years.
    method : {"gpd", "gev"}
        Which extreme fit to read from ``design["points"][point]`` (default ``"gpd"``).
    toe_depth : float, optional
        Seabed depth at the structure toe below datum (positive down, m).
    foreshore_slope : float, optional
        Foreshore slope (tan beta) for Goda depth-limited breaking check.
    tp_by_period : dict, optional
        Mapping ``{T: Tp_s}`` or scalar Tp; if omitted, uses median peak period from
        ``design["storm_peaks_swan"]`` (disclosed as defaulted).
    dir_deg : float, optional
        Dominant wave direction (nautical coming-from, deg); if omitted, uses circular
        mean of storm peaks at ``point`` if present.
    datum : str, optional
        Vertical datum label (auto-read from ``water_levels`` / ``design`` if omitted).
    swl_fixed : float, optional
        Constant SWL (m above datum) if ``water_levels`` is not supplied.
    """
    d_obj = json.loads(Path(design).read_text(encoding="utf-8")) if isinstance(design, (str, Path)) else dict(design)
    wl_obj = None
    if water_levels is not None:
        wl_obj = json.loads(Path(water_levels).read_text(encoding="utf-8")) if isinstance(water_levels, (str, Path)) else dict(water_levels)

    pts = d_obj.get("points") or {}
    if point not in pts:
        raise KeyError(f"Point {point!r} not found in design.json (available: {list(pts.keys())})")
    pt_data = pts[point]
    method = next((m for m in (method, "gpd", "gev") if pt_data.get(m)), method)
    hs_levels = _return_levels(pt_data.get(method))
    if hs_levels is None:
        raise ValueError(f"No '{method}' return levels found for point {point!r}")
    p_arr, lv_arr, lo_arr, hi_arr = hs_levels

    defaulted: list[str] = []
    # Extract SWL curve from water_levels.json if present
    wl_periods = wl_levels = None
    if wl_obj is not None:
        rl = wl_obj.get("still_water_level") or wl_obj.get("return_levels") or {}
        swl_levels = _return_levels(rl.get("gev")) or _return_levels(rl.get("gpd")) or _return_levels(rl)
        if swl_levels is not None:
            wl_periods, wl_levels = swl_levels[:2]
        elif swl_fixed is None:
            raise ValueError(
                "the water levels hold no still-water return levels (a tide-only `design_waves.py "
                "water-levels` run has none): give the still water level with --swl / swl_fixed"
            )
        if datum is None:
            cand = (wl_obj.get("standards_meta") or {}).get("datum") or wl_obj.get("datum")
            if cand and str(cand).strip().lower() not in ("unspecified", "unknown"):
                datum = cand
    if datum is None:
        cand = (d_obj.get("standards_meta") or {}).get("datum")
        if cand and str(cand).strip().lower() not in ("unspecified", "unknown"):
            datum = cand
        else:
            datum = "unspecified"
            defaulted.append("datum=unspecified (not stated; assumed common reference, not surveyed)")

    # Default Tp and direction from storm_peaks_swan if not explicitly passed
    default_tp = None
    default_dir = dir_deg
    peaks = _point_peaks(d_obj.get("storm_peaks_swan"), point)
    if peaks:
        tps = [float(tp) for tp, _ in peaks if tp]
        if tps:
            default_tp = float(np.median(tps))
        if default_dir is None:
            drs = [float(d) for _, d in peaks if d is not None]
            if drs:
                rad = np.deg2rad(drs)
                default_dir = float(np.degrees(np.arctan2(np.mean(np.sin(rad)), np.mean(np.cos(rad)))) % 360.0)

    if tp_by_period is None and default_tp is None:
        default_tp = 10.0
        defaulted.append("tp=10.0s (no storm peak periods found)")
    elif tp_by_period is None:
        defaulted.append(f"tp={default_tp:.2f}s (median storm peak)")
    defaulted.append(f"tm10=tp/{OT.TP_OVER_TM10}")
    slope_toe = OT.DEFAULT_FORESHORE_SLOPE if foreshore_slope is None else float(foreshore_slope)
    if foreshore_slope is None and toe_depth is not None:
        defaulted.append(f"foreshore_slope={OT.DEFAULT_FORESHORE_SLOPE:g} (code default)")

    rows = []
    for T in periods:
        T_f = float(T)
        hm0 = float(np.interp(T_f, p_arr, lv_arr))
        hm0_lo = float(np.interp(T_f, p_arr, lo_arr))
        hm0_hi = float(np.interp(T_f, p_arr, hi_arr))

        if isinstance(tp_by_period, dict):
            tp_val = float(tp_by_period.get(T_f, tp_by_period.get(f"{T_f:g}", default_tp or 10.0)))
        elif isinstance(tp_by_period, (int, float)):
            tp_val = float(tp_by_period)
        else:
            tp_val = float(default_tp)
        tm10 = tp_val / OT.TP_OVER_TM10

        if wl_periods is not None and wl_levels is not None:
            swl_val = float(np.interp(T_f, wl_periods, wl_levels))
            swl_src = "water_levels.json (marginal T-yr)"
        elif swl_fixed is not None:
            swl_val = float(swl_fixed)
            swl_src = "fixed user SWL"
        else:
            swl_val = 0.0
            swl_src = "MSL (0.0 m default)"
            if "swl=0.0m" not in defaulted:
                defaulted.append("swl=0.0m")

        h_toe = float(toe_depth + swl_val) if toe_depth is not None else None
        hm0_toe = hm0
        depth_limited = False
        if h_toe is not None and h_toe > 0:
            # EurOtop / Goda depth-limited check at toe
            hm0_cap = _goda_toe_cap(hm0, tp_val, h_toe, slope_toe)
            if hm0_cap < hm0 - 1e-4:
                depth_limited = True
                hm0_toe = float(hm0_cap)

        rows.append({
            "return_period_yr": T_f,
            "hm0": round(hm0, 3),
            "hm0_ci90": [round(hm0_lo, 3), round(hm0_hi, 3)],
            "hm0_toe": round(hm0_toe, 3),
            "depth_limited": depth_limited,
            "tp": round(tp_val, 2),
            "tm10": round(tm10, 2),
            "dir_deg": round(float(default_dir), 1) if default_dir is not None else None,
            "swl": round(swl_val, 3),
            "swl_source": swl_src,
            "water_depth_toe": round(h_toe, 3) if h_toe is not None else None,
        })

    return {
        "point": point,
        "method": method,
        "datum": datum,
        "toe_depth": toe_depth,
        "rows": rows,
        "standards_meta": standards_meta(
            workflow="toe_design_conditions",
            standards=["EurOtop (2018) Ch. 2", "BS 6349-1-1:2013 Cl. 10", "DNVGL-RP-C205 (2017) Sec. 3.4 & 4.2"],
            datum=datum,
            guessed_inputs=list(guessed),
            defaulted_inputs=defaulted,
            caveats=[
                "Combining marginal T-yr Hs with marginal T-yr SWL is conservative unless joint "
                "probability (joint_hs_swl) shows near-full dependence."
            ],
        ),
    }


# --------------------------------------------------------------------------- 2. Joint probability of waves & water level

def _fit_semiparametric_marginal(x: np.ndarray, tail_q: float = 0.90) -> dict:
    """Empirical CDF below ``tail_q`` spliced with GPD MLE above ``u = quantile(x, tail_q)``."""
    arr = np.sort(np.asarray(x, dtype=float))
    u = float(np.quantile(arr, tail_q))
    exc = arr[arr > u] - u
    if exc.size < 20:
        tail_q = max(0.75, 1.0 - 25.0 / max(arr.size, 30))
        u = float(np.quantile(arr, tail_q))
        exc = arr[arr > u] - u
    xi, scale = EV.fit_gpd(exc, method="mle")
    p_u = float(np.mean(arr <= u))
    return {"sorted": arr, "u": u, "p_u": p_u, "xi": float(xi), "scale": float(scale)}


def _semiparametric_ppf(marg: dict, p: np.ndarray) -> np.ndarray:
    """Inverse CDF of semi-parametric empirical + GPD tail marginal."""
    p_arr = np.clip(np.asarray(p, dtype=float), 1e-12, 1.0 - 1e-12)
    out = np.empty_like(p_arr)
    body = p_arr <= marg["p_u"]
    if np.any(body):
        out[body] = np.quantile(marg["sorted"], p_arr[body])
    if np.any(~body):
        q_tail = (p_arr[~body] - marg["p_u"]) / max(1.0 - marg["p_u"], 1e-12)
        q_tail = np.clip(q_tail, 0.0, 1.0 - 1e-12)
        xi, scale, u = marg["xi"], marg["scale"], marg["u"]
        if abs(xi) < 1e-6:
            out[~body] = u - scale * np.log(1.0 - q_tail)
        else:
            out[~body] = u + (scale / xi) * ((1.0 - q_tail) ** (-xi) - 1.0)
    return out


def _bivariate_normal_survival(z1: float, z2: float, rho: float) -> float:
    """P(Z1 > z1, Z2 > z2) for standard bivariate normal with correlation ``rho``."""
    from scipy import stats

    r = float(np.clip(rho, -0.995, 0.995))
    if abs(r) < 1e-6:
        return float(stats.norm.sf(z1) * stats.norm.sf(z2))
    # P(Z1 > z1, Z2 > z2) = P(-Z1 < -z1, -Z2 < -z2) with same correlation r
    return float(stats.multivariate_normal.cdf([-z1, -z2], mean=[0.0, 0.0], cov=[[1.0, r], [r, 1.0]]))


def joint_hs_swl(
    time,
    hs,
    swl,
    *,
    periods=DEFAULT_PERIODS,
    dt_hours: float | None = None,
    n_pairs: int = 7,
    tail_q: float = 0.90,
    datum: str = "MSL",
) -> dict:
    """Concurrent Hs-SWL joint probability analysis (Gaussian copula + GPD-tail marginals).

    Computes design ``(Hs, SWL)`` pairs along the joint exceedance curve
    ``P(Hs > h, SWL > z) = 1 / (T * N_yr)`` for each return period ``T`` (JOIN-SEA /
    Hawkes 2002 style), comparing the observed dependence ``rho = sin(pi/2 * tau)``
    against the independent (``rho = 0``) baseline.
    """
    from scipy import optimize, stats

    h = np.asarray(hs, dtype=float)
    w = np.asarray(swl, dtype=float)
    dt_given = dt_hours is not None
    if not dt_given:
        # sea-state step from the time stamps (an hourly record has 8766 states a year, not 2922)
        t_all = np.asarray(time, dtype="datetime64[s]")
        steps = np.diff(t_all).astype(float) / 3600.0
        steps = steps[steps > 0]
        if steps.size == 0:
            raise ValueError("joint_hs_swl needs increasing time stamps or an explicit dt_hours")
        dt_hours = float(np.median(steps))
    ok = np.isfinite(h) & np.isfinite(w) & (h > 0)
    h, w = h[ok], w[ok]
    if h.size < 100:
        raise ValueError("joint_hs_swl requires at least 100 concurrent finite (Hs, SWL) pairs")

    tau, tau_p = stats.kendalltau(h, w)
    spearman_r, spearman_p = stats.spearmanr(h, w)
    rho_gauss = float(np.clip(math.sin(0.5 * math.pi * float(tau)), -0.99, 0.99))

    marg_h = _fit_semiparametric_marginal(h, tail_q=tail_q)
    marg_w = _fit_semiparametric_marginal(w, tail_q=tail_q)

    n_per_yr = 8766.0 / float(dt_hours)

    def _solve_curve(T_yr: float, rho: float) -> list[dict]:
        p_joint = 1.0 / (float(T_yr) * n_per_yr)
        # Marginal z for p_joint (upper limit on z1 or z2 alone)
        z_max = float(stats.norm.isf(p_joint))
        # Sweep z1 from moderate (z_min where P(Z1 > z1) = sqrt(p_joint) / ...) up to near z_max
        z_lo = float(stats.norm.isf(min(0.25, math.sqrt(p_joint) * 3.0)))
        z_hi = z_max - 0.05
        if z_hi <= z_lo:
            z_lo = max(0.0, z_hi - 1.5)
        z1_grid = np.linspace(z_lo, z_hi, max(int(n_pairs), 3))
        pairs = []
        for z1 in z1_grid:
            # Find z2 such that P(Z1 > z1, Z2 > z2) = p_joint
            def f(z2):
                return _bivariate_normal_survival(float(z1), float(z2), rho) - p_joint

            # Bracket z2 in [-4, z_max + 1]
            a_br, b_br = -4.0, z_max + 1.0
            if f(a_br) * f(b_br) > 0:
                continue
            z2 = float(optimize.brentq(f, a_br, b_br, xtol=1e-5))
            p1 = float(stats.norm.cdf(z1))
            p2 = float(stats.norm.cdf(z2))
            hs_v = float(_semiparametric_ppf(marg_h, np.array([p1]))[0])
            swl_v = float(_semiparametric_ppf(marg_w, np.array([p2]))[0])
            pairs.append({
                "hs": round(hs_v, 3),
                "swl": round(swl_v, 3),
                "t_hs_marginal_yr": round(1.0 / max((1.0 - p1) * n_per_yr, 1e-12), 2),
                "t_swl_marginal_yr": round(1.0 / max((1.0 - p2) * n_per_yr, 1e-12), 2),
            })
        return pairs

    curves: dict[str, dict] = {}
    for T in periods:
        T_f = float(T)
        key = f"{T_f:g}"
        p_m = 1.0 - 1.0 / (T_f * n_per_yr)
        curves[key] = {
            "return_period_yr": T_f,
            "marginal_hs": round(float(_semiparametric_ppf(marg_h, np.array([p_m]))[0]), 3),
            "marginal_swl": round(float(_semiparametric_ppf(marg_w, np.array([p_m]))[0]), 3),
            "pairs_dependent": _solve_curve(T_f, rho_gauss),
            "pairs_independent": _solve_curve(T_f, 0.0),
        }

    return {
        "n": int(h.size),
        "dt_hours": float(dt_hours),
        "datum": datum,
        "dependence": {
            "kendall_tau": round(float(tau), 4),
            "kendall_pvalue": round(float(tau_p), 5),
            "spearman_r": round(float(spearman_r), 4),
            "spearman_pvalue": round(float(spearman_p), 5),
            "gaussian_copula_rho": round(rho_gauss, 4),
        },
        "marginals": {
            "hs": {"u": round(marg_h["u"], 3), "xi": round(marg_h["xi"], 4), "scale": round(marg_h["scale"], 4)},
            "swl": {"u": round(marg_w["u"], 3), "xi": round(marg_w["xi"], 4), "scale": round(marg_w["scale"], 4)},
        },
        "curves": curves,
        "standards_meta": standards_meta(
            workflow="joint_hs_swl",
            standards=["BS 6349-1-1:2013 Cl. 10", "DNVGL-RP-C205 (2017) Sec. 3.6 & 4.2"],
            datum=datum,
            defaulted_inputs=([f"dt_hours={dt_hours:g}"] if dt_given else []) + [f"tail_q={tail_q:g}", "copula=gaussian"],
            caveats=[
                "Gaussian copula has zero asymptotic upper-tail dependence; if severe storms drive "
                "both surge and wave extremes together, check empirical upper-tail concordance."
            ],
        ),
    }


# --------------------------------------------------------------------------- 3. Total water level & coastal flooding screening

HS_DEEP_DEFAULT = ("wave depth not given: Hs taken as deep-water Hs in the Stockdon run-up "
                   "(give hs_depth / --hs-depth for a nearshore Hs)")


def _stockdon_series(hs: np.ndarray, tp: np.ndarray, beach_slope: float,
                     depth: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized Stockdon et al. (2006) wave setup and 2% run-up R2% (with dissipative switch).
    Hs at ``depth`` (m) is converted to deep water first, as in ``overtopping.stockdon``."""
    h0 = np.maximum(np.asarray(hs, dtype=float), 0.0)
    if depth is not None:
        if not depth > 0:
            raise ValueError(f"hs_depth must be a positive water depth, got {depth}")
        h0 = np.asarray(OT.deshoal(h0, np.maximum(np.asarray(tp, dtype=float), 0.5), float(depth)))
    l0 = G * np.maximum(np.asarray(tp, dtype=float), 0.5) ** 2 / (2.0 * math.pi)
    hl = np.maximum(h0 * l0, 0.0)
    beta = float(beach_slope)
    xi0 = beta / np.sqrt(np.maximum(h0 / np.maximum(l0, 1e-6), 1e-9))
    setup = 0.35 * beta * np.sqrt(hl)
    swash = np.sqrt(hl * (0.563 * beta ** 2 + 0.004))
    r2_gen = 1.1 * (setup + 0.5 * swash)
    r2_diss = 0.043 * np.sqrt(hl)
    r2 = np.where(xi0 < 0.3, r2_diss, r2_gen)
    return setup, r2


def twl_flooding_screening(
    time,
    swl,
    hs,
    tp,
    *,
    beach_slope: float,
    dune_toe: float | None = None,
    crest: float | None = None,
    datum: str = "MSL",
    periods=DEFAULT_PERIODS,
    slr_offsets: list[float] | tuple[float, ...] | None = None,
    min_gap_h: float = 48.0,
    guessed: list[str] | tuple[str, ...] = (),
    hs_depth: float | None = None,
) -> dict:
    """Screen coastal flooding from TWL(t) = SWL(t) + Stockdon (2006) R2%(t) against dune/crest levels.
    ``hs_depth``: water depth (m) where ``hs`` applies; None = ``hs`` is the deep-water Hs."""
    t = np.asarray(time, dtype="datetime64[h]")
    swl_a = np.asarray(swl, dtype=float)
    hs_a = np.asarray(hs, dtype=float)
    tp_a = np.asarray(tp, dtype=float)
    ok = np.isfinite(swl_a) & np.isfinite(hs_a) & np.isfinite(tp_a) & (hs_a >= 0) & (tp_a > 0)
    t, swl_a, hs_a, tp_a = t[ok], swl_a[ok], hs_a[ok], tp_a[ok]
    if t.size < 24:
        raise ValueError("twl_flooding_screening requires at least 24 finite hourly/step samples")

    dt_h = float(np.median(np.diff(t).astype(float))) if t.size > 1 else 1.0
    years = max(t.size * dt_h / 8766.0, 1e-6)
    setup, r2 = _stockdon_series(hs_a, tp_a, beach_slope, hs_depth)
    twl = swl_a + r2

    def _exceedance_stats(series: np.ndarray, level: float | None) -> dict | None:
        if level is None:
            return None
        exc = series >= float(level)
        hours = float(np.sum(exc)) * dt_h
        pk = EV.storm_peaks(t, series, float(level), min_gap_h=min_gap_h)
        return {
            "threshold": round(float(level), 3),
            "hours_total": round(hours, 1),
            "hours_per_yr": round(hours / years, 2),
            "pct_time": round(100.0 * float(np.mean(exc)), 3),
            "events_total": int(len(pk)),
            "events_per_yr": round(float(len(pk)) / years, 2),
        }

    # Sallenger (2000) regime shares if dune_toe and crest are provided
    regimes = None
    if dune_toe is not None and crest is not None:
        n_tot = float(twl.size)
        overwash = float(np.sum(twl >= crest))
        collision = float(np.sum((twl >= dune_toe) & (twl < crest)))
        swash = n_tot - overwash - collision
        regimes = {
            "swash_pct": round(100.0 * swash / n_tot, 3),
            "collision_pct": round(100.0 * collision / n_tot, 3),
            "overwash_pct": round(100.0 * overwash / n_tot, 3),
        }

    # Return-period TWL if record >= 3 years
    twl_extremes = None
    if years >= 3.0:
        try:
            ev = EV.analyse(t, twl, periods=periods, rate=3.0, min_gap_h=min_gap_h, n_boot=200)
            twl_extremes = {k: ev[k].to_dict() for k in ("gev", "gpd")}
        except Exception:
            twl_extremes = None

    slr_table = []
    if slr_offsets is not None:
        for dz in slr_offsets:
            twl_s = twl + float(dz)
            slr_table.append({
                "slr_m": round(float(dz), 3),
                "max_twl": round(float(np.max(twl_s)), 3),
                "p99_twl": round(float(np.percentile(twl_s, 99)), 3),
                "dune_toe": _exceedance_stats(twl_s, dune_toe),
                "crest": _exceedance_stats(twl_s, crest),
            })

    return {
        "n": int(t.size),
        "dt_hours": round(dt_h, 3),
        "years": round(years, 3),
        "datum": datum,
        "beach_slope": float(beach_slope),
        "summary": {
            "mean_swl": round(float(np.mean(swl_a)), 3),
            "max_swl": round(float(np.max(swl_a)), 3),
            "mean_setup": round(float(np.mean(setup)), 3),
            "max_setup": round(float(np.max(setup)), 3),
            "mean_r2": round(float(np.mean(r2)), 3),
            "max_r2": round(float(np.max(r2)), 3),
            "p90_twl": round(float(np.percentile(twl, 90)), 3),
            "p99_twl": round(float(np.percentile(twl, 99)), 3),
            "max_twl": round(float(np.max(twl)), 3),
        },
        "dune_toe_exceedance": _exceedance_stats(twl, dune_toe),
        "crest_exceedance": _exceedance_stats(twl, crest),
        "sallenger_regimes": regimes,
        "twl_extremes": twl_extremes,
        "slr_screening": slr_table,
        "standards_meta": standards_meta(
            workflow="twl_flooding_screening",
            standards=["EurOtop (2018) Ch. 2", "USACE EM 1110-2-1100 Part II Ch. II-4"],
            datum=datum,
            guessed_inputs=list(guessed),
            defaulted_inputs=[f"min_gap_h={min_gap_h:g}h"] + ([HS_DEEP_DEFAULT] if hs_depth is None else []),
            caveats=[
                "Stockdon (2006) assumes an open sandy beach without reef/structure attenuation; "
                "SLR screening shifts SWL linearly without morphodynamic beach retreat."
            ],
        ),
    }


# --------------------------------------------------------------------------- 4. Sea-level rise scenarios

def slr_scenarios(
    slr_offsets: list[float] | tuple[float, ...],
    *,
    baseline_hs: float,
    baseline_tp: float,
    baseline_swl: float,
    structure: dict | None = None,
    beach_slope: float | None = None,
    dune_toe: float | None = None,
    crest: float | None = None,
    toe_depth: float | None = None,
    foreshore_slope: float = 0.02,
    wl_response_k: float = 0.0,
    q_limit: float = 1.0,
    datum: str = "MSL",
    scenario_labels: list[str] | None = None,
    guessed: list[str] | tuple[str, ...] = (),
    hs_depth: float | None = None,
) -> dict:
    """Evaluate user-picked sea-level rise (SLR) offsets on toe Hs, overtopping q, and beach run-up.

    ``hs_depth``: water depth (m, at ``baseline_swl``) where ``baseline_hs`` applies, for the beach
    run-up (None = deep-water Hs). SLR offsets must always be supplied explicitly by the user (never silently invented).
    """
    offsets = [float(v) for v in slr_offsets]
    if not offsets:
        raise ValueError("slr_offsets must contain at least one SLR offset (m), e.g. [0.0, 0.3, 0.5, 1.0]")
    if scenario_labels is not None and len(scenario_labels) != len(offsets):
        raise ValueError("scenario_labels must have the same length as slr_offsets")

    labels = list(scenario_labels) if scenario_labels is not None else [
        "Baseline" if abs(dz) < 1e-9 else f"SLR +{dz:g} m" for dz in offsets
    ]

    tm10 = float(baseline_tp) / OT.TP_OVER_TM10
    rows = []
    q0_design = None

    for lbl, dz in zip(labels, offsets):
        swl = float(baseline_swl) + dz
        hs_scaled = float(baseline_hs) * math.exp(float(wl_response_k) * dz)
        h_toe = float(toe_depth + swl) if toe_depth is not None else None
        hs_eff = hs_scaled
        depth_limited = False
        if h_toe is not None and h_toe > 0:
            cap = _goda_toe_cap(hs_scaled, float(baseline_tp), h_toe, foreshore_slope)
            if cap < hs_scaled - 1e-4:
                hs_eff = float(cap)
                depth_limited = True

        entry: dict = {
            "label": lbl,
            "slr_m": round(dz, 3),
            "swl": round(swl, 3),
            "water_depth_toe": round(h_toe, 3) if h_toe is not None else None,
            "hs_toe": round(hs_eff, 3),
            "delta_hs_pct": round(100.0 * (hs_eff - float(baseline_hs)) / max(float(baseline_hs), 1e-9), 2),
            "depth_limited": depth_limited,
        }

        if structure is not None:
            stype = str(structure.get("type", "rubble_mound"))
            s_crest = float(structure["crest"])
            rc = s_crest - swl
            slope = float(structure.get("slope", 0.5))
            gf = float(structure.get("gamma_f", OT.GAMMA_F.get(str(structure.get("armour", "rock_2_layers_permeable")), 0.40)))
            beta = float(structure.get("beta", 0.0))
            gc = float(structure.get("crest_width", 0.0))

            gbeta_kind = "rubble_mound" if stype == "rubble_mound" else ("vertical" if stype == "vertical" else "slope")
            gb = OT.gamma_beta(beta, gbeta_kind)
            if stype == "rubble_mound":
                q_m = float(OT.q_rubble_mound(hs_eff, max(rc, 0.0), gf=gf, gbeta=gb, crest_width=gc or None, approach="mean")) * 1000.0
                q_d = float(OT.q_rubble_mound(hs_eff, max(rc, 0.0), gf=gf, gbeta=gb, crest_width=gc or None, approach="design")) * 1000.0
            elif stype == "slope":
                q_m = float(OT.q_slope(hs_eff, tm10, slope, max(rc, 0.0), gf=gf, gbeta=gb, approach="mean")) * 1000.0
                q_d = float(OT.q_slope(hs_eff, tm10, slope, max(rc, 0.0), gf=gf, gbeta=gb, approach="design")) * 1000.0
            else:
                h_eff = h_toe if (h_toe is not None and h_toe > 0) else max(3.0 * hs_eff, 5.0)
                q_m = float(OT.q_vertical_eurotop(hs_eff, tm10, max(rc, 0.0), h_eff, beta=beta, approach="mean")[0]) * 1000.0
                q_d = float(OT.q_vertical_eurotop(hs_eff, tm10, max(rc, 0.0), h_eff, beta=beta, approach="design")[0]) * 1000.0

            if q0_design is None:
                q0_design = max(q_d, 1e-6)

            # Simple bisection for required crest elevation to meet q_design <= q_limit
            req_crest = _required_crest(stype, hs_eff, tm10, swl, slope, gf, beta, gc, h_toe, float(q_limit))
            entry["overtopping"] = {
                "rc_m": round(rc, 3),
                "q_mean_l_s_m": round(q_m, 3),
                "q_design_l_s_m": round(q_d, 3),
                "ratio_to_baseline": round(q_d / q0_design, 2) if q0_design else None,
                "exceeds_limit": bool(q_d > float(q_limit)),
                "required_crest_m": round(req_crest, 3) if req_crest is not None else None,
                "crest_raise_needed_m": round(max(0.0, req_crest - s_crest), 3) if req_crest is not None else None,
            }

        if beach_slope is not None:
            # Stockdon takes the deep-water wave: not the breaking-limited height at the structure toe
            setup_v, r2_v = _stockdon_series(np.array([hs_scaled]), np.array([float(baseline_tp)]), float(beach_slope),
                                             None if hs_depth is None else float(hs_depth) + dz)
            twl_v = swl + float(r2_v[0])
            entry["beach"] = {
                "setup_m": round(float(setup_v[0]), 3),
                "r2_m": round(float(r2_v[0]), 3),
                "twl_m": round(twl_v, 3),
                "margin_to_dune_toe_m": round(float(dune_toe) - twl_v, 3) if dune_toe is not None else None,
                "margin_to_crest_m": round(float(crest) - twl_v, 3) if crest is not None else None,
            }

        rows.append(entry)

    return {
        "datum": datum,
        "baseline": {
            "hs": float(baseline_hs),
            "tp": float(baseline_tp),
            "swl": float(baseline_swl),
            "toe_depth": toe_depth,
            "wl_response_k": float(wl_response_k),
        },
        "q_limit_l_s_m": float(q_limit),
        "scenarios": rows,
        "standards_meta": standards_meta(
            workflow="slr_scenarios",
            standards=["EurOtop (2018) Ch. 2, 5-7", "BS 6349-1-1:2013 Cl. 8.1"],
            datum=datum,
            guessed_inputs=list(guessed),
            defaulted_inputs=[f"foreshore_slope={foreshore_slope:g}", f"wl_response_k={wl_response_k:g}"]
            + ([HS_DEEP_DEFAULT] if beach_slope is not None and hs_depth is None else []),
            caveats=[
                "SLR offsets are user-selected scenarios; wave height scaling uses exponential "
                "water-level response k and depth-limit capping rather than full SWAN re-runs at each SLR."
            ],
        ),
    }


def _required_crest(stype, hm0, tm10, swl, slope, gf, beta, gc, h_toe, q_limit_l_s_m: float) -> float | None:
    """Bisection for crest elevation (m datum) where EurOtop design q <= q_limit_l_s_m."""
    gbeta_kind = "rubble_mound" if stype == "rubble_mound" else ("vertical" if stype == "vertical" else "slope")
    gb = OT.gamma_beta(beta, gbeta_kind)
    h_eff = h_toe if (h_toe is not None and h_toe > 0) else max(3.0 * hm0, 5.0)

    def _q_lsm(rc: float) -> float:
        if stype == "rubble_mound":
            return float(OT.q_rubble_mound(hm0, rc, gf=gf, gbeta=gb, crest_width=gc or None, approach="design")) * 1000.0
        if stype == "slope":
            return float(OT.q_slope(hm0, tm10, slope, rc, gf=gf, gbeta=gb, approach="design")) * 1000.0
        return float(OT.q_vertical_eurotop(hm0, tm10, rc, h_eff, beta=beta, approach="design")[0]) * 1000.0

    lo, hi = 0.0, max(15.0, 8.0 * hm0)
    if _q_lsm(hi) > q_limit_l_s_m:
        return None
    if _q_lsm(lo) <= q_limit_l_s_m:
        return float(swl)
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if _q_lsm(mid) > q_limit_l_s_m:
            lo = mid
        else:
            hi = mid
    return float(swl + hi)
