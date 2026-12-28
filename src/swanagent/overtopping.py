"""Wave run-up and overtopping: EurOtop (2018) for structures, Stockdon (2006) for beaches.

Formulas (EurOtop 2018 = Van der Meer et al., *Manual on wave overtopping of sea defences
and related structures*, 2nd ed., www.overtopping-manual.com). ``Hm0`` and ``Tm-1,0`` at the
toe of the structure, ``Rc`` crest freeboard above the still water level, ``tan a`` the
front slope, ``xi = tan a / sqrt(Hm0 / L0)`` with ``L0 = g Tm-1,0^2 / (2 pi)``:

* **Run-up** (eq. 5.1-5.2, design 5.4-5.5): ``Ru2% / Hm0 = 1.65 gb gf gbeta xi``, at most
  ``1.0 gf,surging gbeta (4 - 1.5 / sqrt(gb xi))``; design/assessment approach 1.75
  instead of 1.65 and 1.07 instead of 1.0 (one standard deviation up); ``gbeta = 1 - 0.0022
  |beta|`` on smooth slopes (eq. 5.28). ``gf,surging = gf + (xi - 1.8)(1 - gf) / 8.2``
  for ``xi > 1.8``.
* **Sloping dikes, smooth or rough** (eq. 5.10-5.11, mean): ``q / sqrt(g Hm0^3) =
  0.023 / sqrt(tan a) gb xi exp(-(2.7 Rc / (xi Hm0 gb gf gbeta gv))^1.3)``, at most
  ``0.09 exp(-(1.5 Rc / (Hm0 gf gbeta g*))^1.3)``; design approach 0.026 / 2.5 and
  0.1035 / 1.35.
* **Rubble mound breakwaters** (eq. 6.5, steep 1:1.33-1:2 armoured slopes): ``q / sqrt(g
  Hm0^3) = 0.09 exp(-(1.5 Rc / (Hm0 gf gbeta))^1.3)`` (design 0.1035 / 1.35), times the
  crest-width factor ``Cr = 3.06 exp(-1.5 Gc / Hm0)`` (at most 1) when the armour crest is
  ``Gc`` wide; ``gbeta = 1 - 0.0063 |beta|`` (eq. 6.9), dikes ``1 - 0.0033 |beta|`` (eq. 5.29).
* **Vertical, battered and composite walls** (EurOtop 2018 Ch. 7, Fig. 7.2):
  - No influencing foreshore: plain vertical mean **eq. 7.1**, design **eq. 7.2**; battered
    walls **eq. 5.18** (with **eq. 5.19** obliquity).
  - Influencing foreshore, composite mound check ``d / h >= 0.6`` (**eq. 7.3 / 7.12**):
    - Plain vertical (``d / h >= 0.6`` or no mound): impulsive discriminator
      ``h^2 / (Hm0 Lm-1,0) <= 0.23`` (**eq. 7.4**). Non-impulsive: mean **eq. 7.5**,
      design **eq. 7.6** (oblique **eqs. 7.16-7.17**). Impulsive: low freeboard
      ``Rc/Hm0 < 1.35`` mean **eq. 7.7**, design **eq. 7.9**; high freeboard
      ``Rc/Hm0 >= 1.35`` mean **eq. 7.8**, design **eq. 7.10**; battered 10:1 (x1.3) and
      5:1 (x1.9) **eq. 7.11**; oblique impulsive **eqs. 7.18-7.20**.
    - Composite vertical (``d / h < 0.6``): discriminator ``(d / Hm0)(h / Lm-1,0) <= 0.65``
      (**eq. 7.13**). Non-impulsive: **eqs. 7.5-7.6**. Impulsive: ``1.3 (d/h)^0.5`` times
      plain impulsive, **eq. 7.14** (``Rc/Hm0 >= 1.35``) and **eq. 7.15** (``Rc/Hm0 < 1.35``),
      and 1-sigma design counterparts.
  - EurOtop Ch. 7 defines no ``Ru2%`` run-up formula for vertical walls (``ru2 = None``).
* **Toe wave height**: Goda (2000, Ch. 3, **eqs. 3.30-3.34**) surf-zone shoaling and
  depth-limited breaking when shoaling from a deeper point, or direct SWAN output at the toe
  (``toe_method="swan"``). Legacy ``0.55 * h`` cap + ``1.8 * Hm0`` run-up + Eq. 7.1-only
  remains available via ``legacy=True``.
* **Tolerable discharges** (EurOtop 2018 tables 3.1-3.3): ``LIMITS`` and ``people_limit``.

Beaches, Stockdon et al. (2006): ``R2 = 1.1 (0.35 bf sqrt(H0 L0) + sqrt(H0 L0 (0.563 bf^2 +
0.004)) / 2)``, and ``R2 = 0.043 sqrt(H0 L0)`` on dissipative beaches (``xi0 < 0.3``); ``H0``
is the deep-water Hs (the nearshore Hs de-shoaled), ``L0`` from Tp, ``bf`` the foreshore
slope. Total water level = still water level + R2, compared with the dune toe or berm crest
(Sallenger 2000 regimes: swash, collision, overwash).

Roughness factors ``GAMMA_F`` (EurOtop 2018 table 6.2). Only numpy is needed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .names import file_tag

G = 9.81
TP_OVER_TM10 = 1.1         # EurOtop: Tp = 1.1 Tm-1,0 for single-peaked spectra

GAMMA_F = {                # EurOtop 2018 table 6.2 (and 5.x for smooth slopes)
    "smooth": 1.0, "concrete": 1.0, "asphalt": 1.0, "grass": 1.0, "basalt": 0.90,
    "rock_1_layer_impermeable": 0.60, "rock_2_layers_impermeable": 0.55,
    "rock_1_layer_permeable": 0.45, "rock_2_layers_permeable": 0.40,
    "cubes_1_layer": 0.49, "cubes_2_layers": 0.47, "antifer": 0.50, "haro": 0.47,
    "tetrapod": 0.38, "dolos": 0.43, "accropode": 0.46, "xbloc": 0.45, "core-loc": 0.44,
    "cubipod_1_layer": 0.49, "cubipod_2_layers": 0.47,
}

# EurOtop 2018 tolerable mean discharges, l/s per m (tables 3.1, 3.2, 3.3; lower bound of a range)
LIMITS = {
    "breakwater_no_damage": (1.0, "rubble mound breakwater, no damage (Hm0 > 5 m)"),
    "breakwater_rear_designed": (5.0, "rubble mound breakwater, rear side designed for overtopping (5-10)"),
    "grass_maintained": (5.0, "grass crest and landward slope, maintained, Hm0 1-3 m"),
    "grass_unmaintained": (0.1, "grass crest and landward slope, unmaintained"),
    "buildings": (1.0, "building structure elements, Hm0 1-3 m"),
    "equipment": (1.0, "equipment set back 5-10 m"),
    "small_boats": (1.0, "safe for smaller boats 5-10 m behind the wall, Hm0 3-5 m"),
    "large_yachts": (5.0, "safe for larger yachts, Hm0 > 5 m"),
    "people": (None, "people on the crest (limit depends on Hm0: 10-20 l/s/m at 1 m, 1 at 2 m, 0.3 at 3 m)"),
    "cars": (None, "cars on or close behind the crest (75 at Hm0 1 m, 10-20 at 2 m, 5 at 3 m)"),
}


def people_limit(hm0) -> float:
    """EurOtop 2018 table 3.3: tolerable q (l/s/m) for people on a seawall or dike crest (clear view of the sea), by Hm0
    (log-interpolated between 1 m: 10, 2 m: 1, 3 m: 0.3; no limit below 0.5 m)."""
    if hm0 < 0.5:
        return float("inf")
    return float(10 ** np.interp(hm0, [1.0, 2.0, 3.0], np.log10([10.0, 1.0, 0.3])))


def cars_limit(hm0) -> float:
    if hm0 < 0.5:
        return float("inf")
    return float(10 ** np.interp(hm0, [1.0, 2.0, 3.0], np.log10([75.0, 10.0, 5.0])))


def limit_value(key, hm0):
    if key == "people":
        return people_limit(hm0)
    if key == "cars":
        return cars_limit(hm0)
    return LIMITS[key][0]


# --------------------------------------------------------------------------- basics

def l0(tm10):
    return G * np.asarray(tm10, float) ** 2 / (2 * math.pi)


def iribarren(tan_a, hm0, tm10):
    return np.asarray(tan_a, float) / np.sqrt(np.asarray(hm0, float) / l0(tm10))


def gamma_beta(beta, kind="slope"):
    """Oblique waves: |beta| (deg) between the wave direction and the structure normal."""
    b = abs(float(beta))
    if kind in ("vertical", "vertical_non_impulsive"):
        # EurOtop 2018 eq. 7.17: 1 - 0.0062*beta for 0 <= beta < 45, 0.72 for beta >= 45
        return 0.72 if b >= 45.0 else 1.0 - 0.0062 * b
    b = min(b, 80.0)
    # eq. 6.9 rubble mounds; smooth slopes: eq. 5.28 run-up, eq. 5.29 overtopping
    return 1 - {"rubble_mound": 0.0063, "slope_runup": 0.0022}.get(kind, 0.0033) * b


def gamma_f_surging(gf, xi):
    if xi <= 1.8:
        return gf
    return min(1.0, gf + (xi - 1.8) * (1 - gf) / 8.2)


def runup(hm0, tm10, tan_a, gf=1.0, gb=1.0, gbeta=1.0, approach="mean"):
    """EurOtop 2018 Ru2% (m) on a slope: mean (eq. 5.1-5.2) or design approach (eq. 5.4-5.5).
    For ``gbeta`` use ``gamma_beta(beta, "slope_runup")`` on smooth slopes."""
    xi = float(iribarren(tan_a, hm0, tm10))
    c1, c2 = (1.75, 1.07) if approach == "design" else (1.65, 1.0)
    a = c1 * gb * gf * gbeta * xi
    b = c2 * gamma_f_surging(gf, xi) * gbeta * (4 - 1.5 / math.sqrt(gb * xi))
    return hm0 * min(a, b), xi


def q_slope(hm0, tm10, tan_a, rc, gf=1.0, gb=1.0, gbeta=1.0, gv=1.0, gstar=1.0, approach="mean"):
    """EurOtop 2018 mean overtopping (m3/s per m) on a sloping dike or seawall (eq. 5.10-5.13)."""
    xi = float(iribarren(tan_a, hm0, tm10))
    a, b, c, d = (0.026, 2.5, 0.1035, 1.35) if approach == "design" else (0.023, 2.7, 0.09, 1.5)
    rc = max(rc, 0.0)
    qa = a / math.sqrt(tan_a) * gb * xi * math.exp(-(b * rc / (xi * hm0 * gb * gf * gbeta * gv)) ** 1.3)
    qb = c * math.exp(-(d * rc / (hm0 * gf * gbeta * gstar)) ** 1.3)
    return min(qa, qb) * math.sqrt(G * hm0 ** 3)


def q_rubble_mound(hm0, rc, gf=0.4, gbeta=1.0, crest_width=None, approach="mean"):
    """EurOtop 2018 mean overtopping (m3/s per m) on a rubble mound breakwater (eq. 6.5, 6.8)."""
    c, d = (0.1035, 1.35) if approach == "design" else (0.09, 1.5)
    rc = max(rc, 0.0)
    q = c * math.exp(-(d * rc / (hm0 * gf * gbeta)) ** 1.3) * math.sqrt(G * hm0 ** 3)
    if crest_width:
        q *= min(1.0, 3.06 * math.exp(-1.5 * crest_width / hm0))
    return q


def _parse_batter(batter) -> float:
    """Convert a wall batter specification (e.g. '10:1', '5:1', 10, 0.1) to cot(alpha)."""
    if batter is None:
        return 0.0
    if isinstance(batter, str):
        s = batter.strip().lower()
        if s in ("", "vertical", "none"):
            return 0.0
        if ":" in s:
            a, b = [float(x) for x in s.split(":", 1)]
            if a <= 0 or b <= 0:
                raise ValueError(f"invalid batter ratio: {batter!r}")
            return min(a, b) / max(a, b)
        val = float(s)
    else:
        val = float(batter)
    if val <= 0:
        return 0.0
    return 1.0 / val if val >= 1.0 else val


DEFAULT_FORESHORE_SLOPE = 0.02  # Goda toe waves when the structure gives no foreshore_slope (a guess)
BATTER_MAX_COT = 0.2       # EurOtop 2018 eq. 7.11 gives factors for 10:1 and 5:1 walls only


def _batter_factor_impulsive(cot_alpha: float) -> float:
    """EurOtop 2018 eq. 7.11: 10:1 (cot 0.1) -> 1.3, 5:1 (cot 0.2) -> 1.9, linear in between.
    Flatter batters than 5:1 are outside the tested range: the factor is held at 1.9 instead
    of extrapolated (``q_vertical_eurotop`` notes this in ``eq``)."""
    if cot_alpha <= 0.0:
        return 1.0
    if cot_alpha <= 0.1:
        return 1.0 + (cot_alpha / 0.1) * 0.3
    return 1.3 + ((min(cot_alpha, BATTER_MAX_COT) - 0.1) / 0.1) * 0.6


def _q_steep_no_foreshore(hm0, rc, cot_alpha, beta=0.0, approach="mean"):
    """EurOtop 2018 eq. 5.18 (+ eq. 5.19 obliquity) for steep battered walls without foreshore."""
    rc = max(float(rc), 0.0)
    if cot_alpha < 2.0:
        a = 0.09 - 0.01 * (2.0 - cot_alpha) ** 2.1
        b = min(2.35, 1.5 + 0.42 * (2.0 - cot_alpha) ** 1.5)
    else:
        a = 0.09
        b = 1.5
    if approach == "design":
        a *= 1.15
        b *= 0.90
    abs_beta = abs(float(beta))
    if abs_beta == 0.0:
        gb = 1.0
        eq = "Eq. 5.18"
    elif cot_alpha >= 1.0:
        gb = gamma_beta(abs_beta, "slope")
        eq = "Eq. 5.18, Eq. 5.29"
    else:
        gb_v = gamma_beta(abs_beta, "vertical")
        gb_s = gamma_beta(abs_beta, "slope")
        gb = gb_v + cot_alpha * (gb_v - gb_s)
        eq = "Eq. 5.18, Eq. 5.19"
    q = a * math.exp(-((b * rc / (hm0 * gb)) ** 1.3)) * math.sqrt(G * hm0 ** 3)
    return q, eq


def _impulsive_k_oblique(rel_rc: float, imp_plain: float, beta_deg: float) -> float:
    """EurOtop 2018 eq. 7.18 (15 deg) and eq. 7.19 (30 deg) obliquity factor k_beta."""
    if rel_rc <= 0.0 or imp_plain <= 0.0:
        return 1.0
    arg = imp_plain * rel_rc
    if beta_deg == 15.0:
        val = max(0.375 * (arg ** -0.46), math.exp(-0.267 * rel_rc))
    elif beta_deg == 30.0:
        val = max(0.0454 * (arg ** -0.96), math.exp(-0.495 * rel_rc))
    else:
        raise ValueError(f"unsupported discrete angle {beta_deg}")
    return min(1.0, val)


def q_vertical_eurotop(hm0, tm10, rc, h_toe, d_mound=None, foreshore=True, batter=None,
                       beta=0.0, approach="mean"):
    """EurOtop (2018) Ch. 7 mean overtopping discharge (m3/s per m) for vertical, battered,
    and composite vertical walls.

    Returns ``(q_m3_s_m, info)`` where ``info`` has ``regime``, ``impulsive_param``, and ``eq``.
    """
    hm0 = float(hm0)
    tm10 = float(tm10)
    rc = max(float(rc), 0.0)
    h_toe = float(h_toe)
    abs_beta = abs(float(beta))
    cot_alpha = _parse_batter(batter)

    if hm0 <= 0.0 or abs_beta >= 90.0:
        return 0.0, {"regime": "none", "impulsive_param": None, "eq": None}

    if not foreshore:
        if cot_alpha > 0.0:
            q, eq = _q_steep_no_foreshore(hm0, rc, cot_alpha, abs_beta, approach=approach)
            return q, {"regime": "no_foreshore_battered", "impulsive_param": None, "eq": eq}
        gb = gamma_beta(abs_beta, "vertical") if abs_beta > 0.0 else 1.0
        c1, c2 = (0.054, 2.12) if approach == "design" else (0.047, 2.35)
        q = c1 * math.exp(-((c2 * rc / (hm0 * gb)) ** 1.3)) * math.sqrt(G * hm0 ** 3)
        eq = "Eq. 7.2" if approach == "design" else "Eq. 7.1"
        if abs_beta > 0.0:
            eq += ", Eq. 7.17"
        return q, {"regime": "no_foreshore", "impulsive_param": None, "eq": eq}

    if h_toe <= 0.0:
        return 0.0, {"regime": "emergent_toe", "impulsive_param": None, "eq": "Fig. 7.10"}

    l0_m10 = float(l0(tm10))
    sm10 = hm0 / l0_m10
    imp_plain = (h_toe ** 2) / (hm0 * l0_m10)
    composite = d_mound is not None and 0.0 < float(d_mound) < 0.6 * h_toe

    if composite:
        d_mound = float(d_mound)
        imp_param = (d_mound / hm0) * (h_toe / l0_m10)
        is_impulsive = imp_param <= 0.65
    else:
        imp_param = imp_plain
        is_impulsive = imp_param <= 0.23

    if not is_impulsive:
        gb = gamma_beta(abs_beta, "vertical") if abs_beta > 0.0 else 1.0
        c1, c2 = (0.062, 2.61) if approach == "design" else (0.05, 2.78)
        q = c1 * math.exp(-c2 * rc / (gb * hm0)) * math.sqrt(G * hm0 ** 3)
        if abs_beta > 0.0:
            eq = "Eq. 7.6, Eq. 7.17" if approach == "design" else "Eq. 7.16, Eq. 7.17"
        else:
            eq = "Eq. 7.6" if approach == "design" else "Eq. 7.5"
        regime = "composite_non_impulsive" if composite else "non_impulsive"
        return q, {"regime": regime, "impulsive_param": imp_param, "eq": eq}

    # Impulsive conditions (Step 4b)
    rel_rc = rc / hm0
    imp_scale = math.sqrt(hm0 / (h_toe * sm10))
    sqrt_gh3 = math.sqrt(G * hm0 ** 3)

    if composite:
        mound_fac = 1.3 * math.sqrt(d_mound / h_toe)
        if rel_rc < 1.35:
            coef = 0.0155 if approach == "design" else 0.011
            q0 = mound_fac * coef * imp_scale * math.exp(-2.2 * rel_rc) * sqrt_gh3
            eq = "Eq. 7.15 (+1s)" if approach == "design" else "Eq. 7.15"
        else:
            coef = 0.0020 if approach == "design" else 0.0014
            q0 = mound_fac * coef * imp_scale * (rel_rc ** -3) * sqrt_gh3
            eq = "Eq. 7.14 (+1s)" if approach == "design" else "Eq. 7.14"
        regime = "composite_impulsive"
    else:
        if rel_rc < 1.35:
            coef = 0.0155 if approach == "design" else 0.011
            q0 = coef * imp_scale * math.exp(-2.2 * rel_rc) * sqrt_gh3
            eq = "Eq. 7.9" if approach == "design" else "Eq. 7.7"
        else:
            coef = 0.0020 if approach == "design" else 0.0014
            q0 = coef * imp_scale * (rel_rc ** -3) * sqrt_gh3
            eq = "Eq. 7.10" if approach == "design" else "Eq. 7.8"
        regime = "impulsive"

    if cot_alpha > 0.0:
        q0 *= _batter_factor_impulsive(cot_alpha)
        eq += ", Eq. 7.11" + (" (batter flatter than 5:1, factor held at 1.9)" if cot_alpha > BATTER_MAX_COT else "")

    if abs_beta == 0.0:
        return q0, {"regime": regime, "impulsive_param": imp_param, "eq": eq}

    # Oblique wave attack under impulsive conditions (Sec. 7.3.5, Eqs. 7.18-7.20). Data exist
    # only at 15, 30 and 60 deg; the linear interpolation between them is this project's choice.
    k15 = _impulsive_k_oblique(rel_rc, imp_plain, 15.0)
    k30 = _impulsive_k_oblique(rel_rc, imp_plain, 30.0)
    if approach == "design":
        q_nonimp_0 = 0.062 * math.exp(-2.61 * rel_rc) * sqrt_gh3
        if abs_beta <= 15.0:
            q = q0
        elif abs_beta <= 30.0:
            w = (abs_beta - 15.0) / 15.0
            q = q0 * ((1.0 - w) * 1.0 + w * k15)
        elif abs_beta < 60.0:
            w = (abs_beta - 30.0) / 30.0
            q = (1.0 - w) * (q0 * k15) + w * q_nonimp_0
        else:
            q = q_nonimp_0
        eq += ", Eq. 7.20"
    else:
        gb60 = gamma_beta(abs_beta, "vertical")
        q_nonimp_60 = 0.05 * math.exp(-2.78 * rel_rc / gb60) * sqrt_gh3
        if abs_beta <= 15.0:
            w = abs_beta / 15.0
            q = q0 * ((1.0 - w) * 1.0 + w * k15)
            eq += ", Eq. 7.18"
        elif abs_beta <= 30.0:
            w = (abs_beta - 15.0) / 15.0
            q = q0 * ((1.0 - w) * k15 + w * k30)
            eq += ", Eq. 7.18, Eq. 7.19"
        elif abs_beta < 60.0:
            w = (abs_beta - 30.0) / 30.0
            q = (1.0 - w) * (q0 * k30) + w * q_nonimp_60
            eq += ", Eq. 7.19, Eq. 7.16"
        else:
            q = q_nonimp_60
            eq = "Eq. 7.16, Eq. 7.17"
    if abs_beta < 60.0 and not 1.35 <= rel_rc <= 4.0:
        # EurOtop 2018 gives eqs. 7.18-7.19 for 1.35 <= Rc/Hm0 <= 4 only
        eq += " (k_beta extrapolated outside 1.35 <= Rc/Hm0 <= 4)"
    return q, {"regime": regime, "impulsive_param": imp_param, "eq": eq}


def q_vertical(hm0, rc, tm10=None, h_toe=None, d_mound=None, foreshore=False,
               batter=None, beta=0.0, approach="mean"):
    """EurOtop (2018) Ch. 7 mean overtopping (m3/s per m) for vertical walls.

    When called as ``q_vertical(hm0, rc)`` (without ``tm10`` / ``h_toe``), evaluates the
    no-influencing-foreshore equation (Eq. 7.1 mean, Eq. 7.2 design). Otherwise delegates to
    ``q_vertical_eurotop``.
    """
    if tm10 is not None and h_toe is not None:
        return q_vertical_eurotop(hm0, tm10, rc, h_toe, d_mound=d_mound, foreshore=foreshore,
                                  batter=batter, beta=beta, approach=approach)[0]
    rc = max(float(rc), 0.0)
    gb = gamma_beta(beta, "vertical") if abs(float(beta)) > 0.0 else 1.0
    c1, c2 = (0.054, 2.12) if approach == "design" else (0.047, 2.35)
    return c1 * math.exp(-((c2 * rc / (hm0 * gb)) ** 1.3)) * math.sqrt(G * hm0 ** 3)


def goda_hb(h, l0_deep, slope=0.02):
    """Goda (2000, Ch. 3, eq. 3.30) breaker wave height Hb (m) on foreshore ``slope`` (tan theta)."""
    h = float(h)
    l0_deep = float(l0_deep)
    if h <= 0.0 or l0_deep <= 0.0:
        return 0.0
    m = max(float(slope), 0.0)
    return 0.17 * l0_deep * (1.0 - math.exp(-1.5 * math.pi * (h / l0_deep) * (1.0 + 15.0 * (m ** (4.0 / 3.0)))))


def goda_hm0_toe(hs, tp, depth_from, depth_toe, foreshore_slope=0.02):
    """Goda (2000, Ch. 3, eqs. 3.31-3.34) significant wave height at the structure toe.

    De-shoals ``hs`` from ``depth_from`` to equivalent deep-water height ``H'0``, applies
    linear shoaling ``Ks * H'0``, and for ``h / L0 < 0.2`` applies Goda's surf-zone limit
    ``H1/3 = min(beta0 * H'0 + beta1 * h, betamax * H'0, Ks * H'0)``.
    Returns ``(hm0_toe, depth_limited, meta)``.
    """
    from .energy import group_velocity
    hs = float(hs)
    tp = float(tp)
    h = float(depth_toe)
    m = max(float(foreshore_slope), 0.0)
    l0_deep = G * tp ** 2 / (2.0 * math.pi)
    if h <= 0.0 or hs <= 0.0:
        return 0.0, True, {"method": "goda", "h0_prime": 0.0, "l0": l0_deep, "ks": 0.0,
                           "beta0": None, "beta1": None, "betamax": None, "foreshore_slope": m, "h_shoal": 0.0}
    h0_prime = float(deshoal(hs, tp, float(depth_from))) if depth_from is not None else hs
    ks = math.sqrt(float(group_velocity(tp, None)) / float(group_velocity(tp, h)))
    h_shoal = ks * h0_prime
    if h / l0_deep < 0.2:
        steep = max(h0_prime / l0_deep, 1e-12)
        beta0 = 0.028 * (steep ** -0.38) * math.exp(20.0 * (m ** 1.5))
        beta1 = 0.52 * math.exp(4.2 * m)
        betamax = max(0.92, 0.32 * (steep ** -0.29) * math.exp(2.4 * m))
        hm0_toe = min(beta0 * h0_prime + beta1 * h, betamax * h0_prime, h_shoal)
        depth_limited = hm0_toe < h_shoal - 1e-12
    else:
        beta0 = beta1 = betamax = None
        hm0_toe = h_shoal
        depth_limited = False
    meta = {"method": "goda", "h0_prime": h0_prime, "l0": l0_deep, "ks": ks,
            "beta0": beta0, "beta1": beta1, "betamax": betamax,
            "foreshore_slope": m, "h_shoal": h_shoal}
    return float(hm0_toe), bool(depth_limited), meta


def required_crest(q_of_rc, swl: float, limit_l: float, tol: float = 1e-4, max_iter: int = 80) -> float | None:
    """Bisection solver for the minimum crest level ``c`` (m above datum) where ``q(c - swl) <= limit_l``.

    ``q_of_rc(rc)`` returns mean discharge in m3/s per m; ``limit_l`` is in l/s per m.
    Returns ``None`` if ``limit_l`` is non-finite or non-positive.
    """
    if not math.isfinite(limit_l) or limit_l <= 0.0:
        return None
    swl = float(swl)
    if q_of_rc(0.0) * 1000.0 <= limit_l:
        return swl
    lo = swl
    span = 5.0
    while q_of_rc(span) * 1000.0 > limit_l and span < 500.0:
        span *= 2.0
    hi = swl + span
    if q_of_rc(hi - swl) * 1000.0 > limit_l:
        return None
    for _ in range(max_iter):
        if hi - lo <= tol:
            break
        mid = 0.5 * (lo + hi)
        if q_of_rc(mid - swl) * 1000.0 > limit_l:
            lo = mid
        else:
            hi = mid
    return float(hi)


def deshoal(hs, tp, depth):
    """Deep-water equivalent Hs (linear shoaling, normal incidence) of Hs at ``depth``."""
    from .energy import group_velocity
    tp = np.asarray(tp, float)
    r = hs * np.sqrt(group_velocity(tp, depth) / (G * tp / (4 * math.pi)))
    return float(r) if np.ndim(r) == 0 else r


def to_toe(hs, tp, depth_from, depth_toe, breaker=0.55):
    """Carry Hs from ``depth_from`` to the structure toe at ``depth_toe`` by linear shoaling
    (normal incidence) and cap it at ``breaker * depth_toe`` (depth-limited irregular waves).
    Returns (Hm0 at the toe, True if capped)."""
    from .energy import group_velocity
    if depth_toe >= depth_from:
        h = hs
    else:
        h = hs * math.sqrt(float(group_velocity(tp, depth_from)) / float(group_velocity(tp, depth_toe)))
    cap = breaker * depth_toe
    return (min(h, cap), h > cap)


def stockdon(hs, tp, beach_slope, depth=None):
    """Stockdon et al. (2006) 2 % run-up (m above the still water level), set-up and swash,
    from Hs at ``depth`` (de-shoaled to deep water; ``depth`` None = already deep water)."""
    h0 = deshoal(hs, tp, depth) if depth else hs
    L0 = float(l0(tp))
    xi0 = beach_slope / math.sqrt(h0 / L0)
    hl = math.sqrt(h0 * L0)
    setup = 0.35 * beach_slope * hl
    swash = math.sqrt(h0 * L0 * (0.563 * beach_slope ** 2 + 0.004))
    r2 = 0.043 * hl if xi0 < 0.3 else 1.1 * (setup + swash / 2)
    return {"R2": r2, "setup": setup, "swash": swash, "H0": h0, "L0": L0, "xi0": xi0,
            "dissipative": xi0 < 0.3}


def sallenger(twl, dune_toe=None, dune_crest=None):
    if dune_crest is not None and twl > dune_crest:
        return "overwash"
    if dune_toe is not None and twl > dune_toe:
        return "collision"
    return "swash"


# --------------------------------------------------------------------------- design inputs

def design_waves(design_json, point, method="gev", periods=(1, 10, 50, 100), top=5):
    """Return-period Hs at ``point`` from a design.json of scripts/design_waves.py, with the
    Tp and direction of the ``top`` largest SWAN storm peaks at that point (median)."""
    d = json.loads(Path(design_json).read_text(encoding="utf-8"))
    p = d["points"][point][method]
    rl = {float(r["T"]): r for r in p["return_levels"]}
    peaks = sorted([s[point] for s in (d.get("storm_peaks_swan") or {}).values() if point in s], key=lambda r: -r[0])
    tp = float(np.median([r[1] for r in peaks[:top]])) if peaks else None
    dr = float(np.median([r[2] for r in peaks[:top]])) if peaks else None
    out = []
    for T in periods:
        if float(T) not in rl:
            raise ValueError(f"{point}: no {T}-year level in {design_json} (has {sorted(rl)})")
        r = rl[float(T)]
        out.append({"T": float(T), "hs": r["level"], "lower": r.get("lower"), "upper": r.get("upper")})
    return {"point": point, "method": p.get("method", method), "levels": out, "tp": tp, "dir": dr,
            "tp_source": f"median Tp of the {min(top, len(peaks))} largest SWAN storm peaks at {point}",
            "storm_peaks": peaks[:top]}


# --------------------------------------------------------------------------- one structure

def _mound_depth(s: dict, swl: float) -> float | None:
    if s.get("mound_crest") is not None:
        return float(swl) - float(s["mound_crest"])
    if s.get("mound_depth") is not None:
        return float(s["mound_depth"])
    return None


def _toe_hm0(s: dict, waves: dict, tp: float, h_toe: float, legacy: bool = False, est: set | None = None,
             dflt: set | None = None):
    """Determine toe Hm0 (m), depth-limited flag, and toe_method tag.

    ``toe_method: swan`` / ``at_toe: true``: the given Hs is SWAN output at the toe and is used
    as is (SWAN already limits it by depth). Otherwise Goda (2000) is applied: shoaling from the
    design point depth when it is deeper than the toe, and in every case the surf-zone limit
    at the toe depth, so a wave height never passes the toe unlimited by depth."""
    if legacy:
        hm0, capped = to_toe(waves["hs"], tp, float(waves.get("depth") or h_toe), h_toe, s.get("breaker", 0.55))
        return hm0, capped, "legacy_0.55"
    req_method = str(s.get("toe_method") or "").lower()
    if s.get("at_toe") or req_method == "swan":
        return float(waves["hs"]), False, "swan"
    depth_from = waves.get("depth")
    if depth_from is None or float(depth_from) <= h_toe:
        # no deeper point to shoal from: treat Hs as given at the toe, keep the breaking limit
        depth_from = h_toe
        if est is not None and waves.get("depth") is None:
            est.add("waves.depth")
            if dflt is not None:
                dflt.add("waves.depth (Hs taken at the toe)")
    if s.get("foreshore_slope") is not None:
        m = float(s["foreshore_slope"])
    else:
        m = DEFAULT_FORESHORE_SLOPE
        if est is not None:
            est.add("foreshore_slope")
        if dflt is not None:
            dflt.add(f"foreshore_slope = {DEFAULT_FORESHORE_SLOPE} (code default)")
    hm0, capped, _ = goda_hm0_toe(waves["hs"], tp, float(depth_from), h_toe, m)
    return hm0, capped, "goda"


def _eval_structure_q(s: dict, kind: str, hm0: float, tm: float, rc: float, h_toe: float, swl: float,
                      gf: float, tan_a: float | None, gbeta: float, beta: float, legacy: bool,
                      gbeta_ru: float | None = None):
    """Evaluate (q_mean, q_design, ru, ru_design, xi, extra_meta) for one (hm0, swl, rc).
    ``gbeta`` is the obliquity factor of overtopping, ``gbeta_ru`` of run-up (default: the same)."""
    if kind == "vertical":
        if legacy:
            return q_vertical(hm0, rc), None, 1.8 * hm0, None, float("nan"), {
                "regime": "no_foreshore", "impulsive_param": None, "eurotop_eq": "Eq. 7.1"}
        foreshore = bool(s.get("foreshore", True))
        d_mound = _mound_depth(s, swl)
        batter = s.get("batter")
        q_m, info_m = q_vertical_eurotop(hm0, tm, rc, h_toe, d_mound=d_mound, foreshore=foreshore,
                                         batter=batter, beta=beta, approach="mean")
        q_d, info_d = q_vertical_eurotop(hm0, tm, rc, h_toe, d_mound=d_mound, foreshore=foreshore,
                                         batter=batter, beta=beta, approach="design")
        return q_m, q_d, None, None, float("nan"), {
            "regime": info_d["regime"],
            "impulsive_param": info_d["impulsive_param"],
            "eurotop_eq": f"{info_m['eq']} / {info_d['eq']}",
        }
    gb_ru = gbeta if gbeta_ru is None else gbeta_ru
    ru, xi = runup(hm0, tm, tan_a, gf, 1.0, gb_ru)
    ru_d, _ = runup(hm0, tm, tan_a, gf, 1.0, gb_ru, "design")
    if kind == "rubble_mound":
        q_m = q_rubble_mound(hm0, rc, gf, gbeta, s.get("crest_width"))
        q_d = q_rubble_mound(hm0, rc, gf, gbeta, s.get("crest_width"), "design")
    else:
        q_m = q_slope(hm0, tm, tan_a, rc, gf, 1.0, gbeta)
        q_d = q_slope(hm0, tm, tan_a, rc, gf, 1.0, gbeta, approach="design")
    return q_m, q_d, ru, ru_d, xi, {}


def assess_structure(s: dict, waves: dict, levels: dict, legacy: bool = False) -> dict:
    """Run-up and overtopping of one structure for every (return period, water level)."""
    kind = s.get("type", "rubble_mound")
    est = set(s.get("estimated") or [])
    dflt: set = set()
    rows = []
    gf = s.get("gamma_f")
    if isinstance(gf, str):
        gf = GAMMA_F[gf]
    if gf is None:
        gf = GAMMA_F["rock_2_layers_permeable"] if kind == "rubble_mound" else 1.0
        if kind != "beach":
            dflt.add(f"gamma_f = {gf} (code default, " + ("rock 2 layers permeable)" if kind == "rubble_mound"
                                                          else "smooth)"))
    tan_a = 1.0 / float(s["slope"]) if s.get("slope") else None
    beta = 0.0
    if s.get("faces") is not None and waves.get("dir") is not None:
        beta = abs(((waves["dir"] - float(s["faces"])) + 180) % 360 - 180)
    if s.get("beta") is not None:
        beta = float(s["beta"])
    if beta >= 90:
        gbeta = 0.0
    elif kind == "vertical" and not legacy:
        gbeta = gamma_beta(beta, "vertical")
    else:
        gbeta = gamma_beta(beta, "rubble_mound" if kind == "rubble_mound" else "slope")
    gbeta_ru = gamma_beta(beta, "slope_runup") if kind == "slope" and beta < 90 else gbeta
    tp = float(s.get("tp") or waves.get("tp"))
    tm = tp / TP_OVER_TM10
    toe_methods = set()
    extrap: list = []
    for lev_name, swl in levels.items():
        for w in waves["levels"]:
            r = {"T": w["T"], "level": lev_name, "swl": float(swl), "hs_point": w["hs"], "tp": tp, "tm10": tm,
                 "beta": beta, "gamma_beta": gbeta}
            if kind == "beach":
                st = stockdon(w["hs"], tp, float(s["beach_slope"]), waves.get("depth"))
                twl = swl + st["R2"]
                r.update({"R2": st["R2"], "setup": st["setup"], "H0": st["H0"], "xi0": st["xi0"], "twl": twl,
                          "regime": sallenger(twl, s.get("dune_toe"), s.get("dune_crest"))})
                rows.append(r)
                continue
            h_toe = swl - float(s["toe"])
            w_in = {"hs": w["hs"], "depth": waves.get("depth")}
            hm0, capped, toe_method = _toe_hm0(s, w_in, tp, h_toe, legacy=legacy, est=est, dflt=dflt)
            toe_methods.add(toe_method)
            rc = float(s["crest"]) - swl
            r.update({"toe_depth": h_toe, "hm0": hm0, "depth_limited": capped, "toe_method": toe_method, "rc": rc})
            q_m, q_d, ru, ru_d, xi, extra = _eval_structure_q(
                s, kind, hm0, tm, rc, h_toe, swl, gf, tan_a, gbeta, beta, legacy, gbeta_ru)
            if ru is not None and kind != "vertical":
                r["gamma_beta_runup"] = gbeta_ru
            if ru_d is not None:
                r["ru2_design"] = ru_d
            r.update(extra)
            eq = str(extra.get("eurotop_eq") or "")
            if "extrapolated" in eq or "held at" in eq:
                extrap.append(f"T={w['T']:g} yr at {lev_name}: {eq.split('(')[-1].rstrip(')')}")
            r.update({"xi": xi, "ru2": ru, "q_mean_l": q_m * 1000, "q_design_l": None if q_d is None else q_d * 1000})

            def _q_crest(rc_val, _hm0=hm0, _h_toe=h_toe, _swl=swl):
                qm_c, qd_c, *_ = _eval_structure_q(
                    s, kind, _hm0, tm, rc_val, _h_toe, _swl, gf, tan_a, gbeta, beta, legacy)
                return qd_c if qd_c is not None else qm_c

            checks = {}
            for key in s.get("limits") or []:
                lim = limit_value(key, hm0)
                q = r["q_design_l"] if r["q_design_l"] is not None else r["q_mean_l"]
                checks[key] = {"limit_l": lim, "ok": bool(q <= lim),
                               "required_crest_m": required_crest(_q_crest, swl, lim)}
            r["checks"] = checks
            rows.append(r)
    geo_keys = ("crest", "toe", "slope", "crest_width", "faces", "foreshore_slope", "foreshore",
                "mound_depth", "mound_crest", "batter", "beach_slope", "dune_toe", "dune_crest")
    geo = {k: s.get(k) for k in geo_keys if s.get(k) is not None}
    if "goda" in toe_methods and "foreshore_slope" not in geo:
        geo["foreshore_slope"] = DEFAULT_FORESHORE_SLOPE
    out = {"name": s["name"], "type": kind, "estimated": sorted(est), "defaulted": sorted(dflt),
           "extrapolated": list(dict.fromkeys(extrap)), "gamma_f": gf, "beta": beta,
           "gamma_beta": gbeta, "note": s.get("note", ""), "rows": rows, "geometry": geo,
           "toe_method": sorted(toe_methods)[0] if len(toe_methods) == 1 else sorted(toe_methods)}
    if kind != "beach" and s.get("crest") is not None:
        out["crest_sensitivity"] = crest_sensitivity(s, waves, levels, gf, tan_a, gbeta, tp,
                                                     legacy=legacy, beta=beta)
    return out


def crest_sensitivity(s, waves, levels, gf, tan_a, gbeta, tp, span=1.5, n=13, legacy=False, beta=0.0):
    """Overtopping of the largest return period at the highest water level for crest levels
    within +-``span`` m of the given one (the crest is often the least known input)."""
    lev_name, swl = max(levels.items(), key=lambda kv: kv[1])
    w = max(waves["levels"], key=lambda w: w["T"])
    h_toe = swl - float(s["toe"])
    hm0, _, _ = _toe_hm0(s, {"hs": w["hs"], "depth": waves.get("depth")}, tp, h_toe, legacy=legacy)
    tm = tp / TP_OVER_TM10
    kind = s.get("type", "rubble_mound")
    crests = np.linspace(float(s["crest"]) - span, float(s["crest"]) + span, n)
    q = []
    for c in crests:
        rc = c - swl
        qm_c, qd_c, *_ = _eval_structure_q(s, kind, hm0, tm, rc, h_toe, swl, gf, tan_a, gbeta, beta, legacy)
        q.append((qd_c if qd_c is not None else qm_c) * 1000)
    return {"T": w["T"], "level": lev_name, "swl": swl, "hm0": hm0, "crest": crests.tolist(), "q_l": q}


def assess_config(cfg: dict, base: Path | None = None, legacy: bool = False) -> dict:
    """Assess every structure and beach of a structures YAML (see
    examples/pelabuhanratu_structures.yaml)."""
    base = Path(base or ".")
    levels = {str(k): float(v) for k, v in (cfg.get("water_levels") or {"MSL": 0.0}).items()}
    out = {"site": cfg.get("site", ""), "water_levels": levels, "datum": cfg.get("datum", ""),
           "legacy": bool(legacy), "structures": [], "notes": cfg.get("notes", [])}
    for s in cfg.get("structures") or []:
        wv = dict(s.get("waves") or cfg.get("waves") or {})
        if "design_json" in wv:
            p = Path(wv["design_json"])
            p = p if p.is_absolute() else base / p
            dw = design_waves(p, wv["point"], wv.get("method", "gev"), wv.get("periods", (1, 10, 50, 100)))
            dw["depth"] = wv.get("depth")
            if wv.get("tp"):
                dw["tp"] = float(wv["tp"]); dw["tp_source"] = "given"
            if wv.get("dir") is not None:
                dw["dir"] = float(wv["dir"])
        else:
            dw = {"point": wv.get("point", ""), "method": "given", "depth": wv.get("depth"),
                  "tp": wv.get("tp"), "dir": wv.get("dir"), "tp_source": "given",
                  "levels": [{"T": float(T), "hs": float(h)} for T, h in (wv.get("hs") or {}).items()]}
        lv = {str(k): float(v) for k, v in (s.get("water_levels") or levels).items()}
        r = assess_structure(s, dw, lv, legacy=legacy)
        r["waves"] = {k: dw.get(k) for k in ("point", "method", "tp", "dir", "depth", "tp_source")}
        r["waves"]["hs"] = {w["T"]: w["hs"] for w in dw["levels"]}
        out["structures"].append(r)
    from .standards import standards_meta
    guessed = [f"{s['name']}:{g}" for s in out["structures"] for g in (s.get("estimated") or [])]
    stds = ["EurOtop 2018 Ch. 2-7 (Tables 3.1-3.3, 6.2)",
            "USACE EM 1110-2-1100 Part II Ch. II-4 & Part VI Ch. VI-5",
            "SE Menteri PU 07/SE/M/2010", "SE Dirjen SDA 11/SE/D/2021"]
    if not legacy:
        stds.insert(1, "Goda (2000) Ch. 3 (Eqs. 3.30-3.34)")
    datum_raw = out.get("datum") or None
    defaulted_all = [f"{s['name']}: {d}" for s in out["structures"] for d in s.get("defaulted", [])]
    if not datum_raw:
        defaulted_all.append("vertical datum: not stated in structures config; assumed common reference (not surveyed)")
    out["standards_meta"] = standards_meta(
        workflow="overtopping_and_runup",
        standards=stds,
        datum=datum_raw,
        guessed_inputs=guessed,
        defaulted_inputs=defaulted_all,
        extrapolated=[f"{s['name']}: {x}" for s in out["structures"] for x in s.get("extrapolated", [])],
        not_assessed=["armour_unit_stability_hudson_vandermeer", "cross_shore_storm_erosion"],
        caveats=["EurOtop empirical discharges scatter by factor 2-3 around mean; verify guessed geometry by survey"],
    )
    return out


# --------------------------------------------------------------------------- reporting

def _q(v):
    if v is None:
        return "-"
    if v < 0.001:
        return "<0.001"
    return f"{v:.3f}" if v < 0.1 else (f"{v:.2f}" if v < 10 else f"{v:.0f}")


def to_markdown(res: dict) -> str:
    L = [f"# Run-up and overtopping, {res.get('site', '')}", "",
         "Still water levels (m, " + (res.get("datum") or "datum of the bathymetry") + "): "
         + ", ".join(f"{k} {v:+.2f}" for k, v in res["water_levels"].items())
         + (" (legacy mode: 0.55*h cap, 1.8*Hm0 vertical Ru2%, Eq. 7.1 only)." if res.get("legacy") else "."), ""]
    for s in res["structures"]:
        w = s["waves"]
        L += [f"## {s['name']} ({s['type'].replace('_', ' ')})", ""]
        geo = ", ".join(f"{k} {v}" for k, v in s["geometry"].items())
        L.append(f"Geometry: {geo}. Guessed: **{', '.join(s['estimated']) or 'none'}**.")
        if s.get("defaulted"):
            L.append(f"Code defaults used (not given in the request): **{', '.join(s['defaulted'])}**.")
        if s.get("extrapolated"):
            L.append("EXTRAPOLATED (outside the tested range of the method): **"
                     + "; ".join(s["extrapolated"]) + "**.")
        if s.get("note"):
            L.append(s["note"])
        L.append(f"Waves: return-period Hs at {w['point']} ({w['method']}), Tp {w['tp']:.1f} s ({w['tp_source']})"
                 + (f", from {w['dir']:.0f} deg" if w.get("dir") is not None else "")
                 + (f", point depth {w['depth']} m" if w.get("depth") else "") + ".")
        if s["type"] != "beach":
            L.append(f"Wave angle to the structure normal {s['beta']:.0f} deg (gamma_beta {s['gamma_beta']:.2f}); "
                     f"roughness gamma_f {s['gamma_f']:.2f}; toe waves: {s.get('toe_method', '-')}.")
            L += ["", "| T (yr) | water level | SWL (m) | Hm0 toe (m) | Rc (m) | Ru2% (m) | q mean (l/s/m) | q design (l/s/m) | limits |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in s["rows"]:
                ch = "; ".join(
                    f"{k} {'ok' if c['ok'] else 'EXCEEDED'} ({_q(c['limit_l'])}"
                    + (f", req {c['required_crest_m']:+.2f} m)" if c.get("required_crest_m") is not None else ")")
                    for k, c in r["checks"].items()
                )
                ru_str = "-" if r["ru2"] is None else f"{r['ru2']:.2f}"
                L.append(f"| {r['T']:.0f} | {r['level']} | {r['swl']:+.2f} | {r['hm0']:.2f}{' (depth-limited)' if r['depth_limited'] else ''} | "
                         f"{r['rc']:.2f} | {ru_str} | {_q(r['q_mean_l'])} | {_q(r['q_design_l'])} | {ch} |")
            gov = max(s["rows"], key=lambda rr: (rr["T"], rr["swl"])) if s["rows"] else None
            if gov and gov.get("checks"):
                reqs = [f"{k} {c['required_crest_m']:+.2f} m" for k, c in gov["checks"].items()
                        if c.get("required_crest_m") is not None]
                if reqs:
                    L += ["", f"Required crest ({gov['T']:.0f}-yr waves, {gov['level']}): " + ", ".join(reqs) + "."]
            cs = s.get("crest_sensitivity")
            if cs:
                i0 = int(np.argmin(np.abs(np.array(cs["crest"]) - s["geometry"]["crest"])))
                lo, hi = cs["q_l"][max(i0 - 4, 0)], cs["q_l"][min(i0 + 4, len(cs['q_l']) - 1)]
                L += ["", f"Crest sensitivity ({cs['T']:.0f}-yr waves, {cs['level']}): q design {_q(cs['q_l'][i0])} l/s/m at "
                      f"+{s['geometry']['crest']:.1f} m, {_q(lo)} at {cs['crest'][max(i0 - 4, 0)]:+.1f} m, "
                      f"{_q(hi)} at {cs['crest'][min(i0 + 4, len(cs['crest']) - 1)]:+.1f} m."]
        else:
            L += ["", "| T (yr) | water level | SWL (m) | Hs at point (m) | H0 (m) | setup (m) | R2 (m) | total water level (m) | regime |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in s["rows"]:
                L.append(f"| {r['T']:.0f} | {r['level']} | {r['swl']:+.2f} | {r['hs_point']:.2f} | {r['H0']:.2f} | "
                         f"{r['setup']:.2f} | {r['R2']:.2f} | {r['twl']:+.2f} | {r['regime']} |")
        L.append("")
    if res.get("notes"):
        L += ["## Notes", ""] + [f"- {n}" for n in res["notes"]]
    return "\n".join(L) + "\n"


def plot_results(res: dict, out, theme=None) -> list:
    from . import style
    plt = style.use(theme)
    out = Path(out); files = []
    sm = res.get("standards_meta") or {}
    datum = res.get("datum") or sm.get("datum") or "MSL"
    for s in res["structures"]:
        tag = file_tag(s["name"]).replace(" ", "_")
        levels = list(dict.fromkeys(r["level"] for r in s["rows"]))
        guessed = list(s.get("estimated") or [])
        if s["type"] == "beach":
            fig, ax = plt.subplots(figsize=(6.5, 4), constrained_layout=True)
            for idx, lv in enumerate(levels):
                c = style.series(idx, theme)
                rr = [r for r in s["rows"] if r["level"] == lv]
                ax.plot([r["T"] for r in rr], [r["twl"] for r in rr], marker="o", color=c,
                        ls=style.line_style(idx, theme), label=f"SWL {lv} + R2")
            for k, ls in (("dune_toe", "--"), ("dune_crest", ":")):
                if s["geometry"].get(k) is not None:
                    ax.axhline(s["geometry"][k], color=style.color("coast", theme), ls=ls, lw=0.8,
                               label=k.replace("_", " ") + " (guessed)" if k in s["estimated"] else k.replace("_", " "))
            ax.set_xscale("log"); ax.set_xlabel("return period of Hs (years)"); ax.set_ylabel(f"level (m {datum})")
            ax.set_title(f"{s['name']}: total water level (Stockdon 2% run-up)", fontsize=9); ax.legend(fontsize=7)
            files.append(style.save(fig, out / f"runup_{tag}.png", theme=theme, close=True, meta={
                "figure_id": "H5",
                "caption": f"{s['name']}: Stockdon 2% beach run-up and total water level vs return period.",
                "units": {"level": f"m {datum}", "T": "yr"},
                "vertical_datum": datum,
                "guessed_inputs": guessed,
                "defaulted_inputs": sm.get("defaulted_inputs", []),
                "extrapolated": sm.get("extrapolated", []),
                "source_footer": "Source: swan-agent coastal impact (Stockdon 2006)",
            }))
            continue
        fig, axs = plt.subplots(1, 2, figsize=(11, 4.2), constrained_layout=True)
        ax = axs[0]
        for idx, lv in enumerate(levels):
            c = style.series(idx, theme)
            rr = [r for r in s["rows"] if r["level"] == lv]
            T = [r["T"] for r in rr]
            ax.plot(T, [max(r["q_mean_l"], 1e-4) for r in rr], "-o", color=c, label=f"{lv}, mean")
            if rr[0]["q_design_l"] is not None:
                ax.plot(T, [max(r["q_design_l"], 1e-4) for r in rr], "--", color=c, label=f"{lv}, design")
        seen = {}
        for r in s["rows"]:
            for k, ch in r["checks"].items():
                if np.isfinite(ch["limit_l"]) and k not in ("people", "cars"):
                    seen.setdefault(ch["limit_l"], set()).add(k.replace("_", " "))
        ref_col = style.color("reference", theme)
        for v, names in seen.items():
            ax.axhline(v, color=ref_col, lw=0.7, ls=":")
            ax.annotate(", ".join(sorted(names)), (s["rows"][0]["T"], v), fontsize=6, color=ref_col,
                        xytext=(2, 2), textcoords="offset points")
        ax.set_xscale("log"); ax.set_yscale("log"); ax.set_ylim(1e-4, None)
        ax.set_xlabel("return period of Hs (years)"); ax.set_ylabel("mean overtopping q (l/s per m)")
        ax.set_title(f"{s['name']}: EurOtop 2018 overtopping", fontsize=9); ax.legend(fontsize=6)
        cs = s.get("crest_sensitivity")
        ax = axs[1]
        if cs:
            ax.plot(cs["crest"], np.maximum(cs["q_l"], 1e-4), "-", color=style.series(1, theme))
            ax.axvline(s["geometry"]["crest"], color=style.color("coast", theme), lw=0.8, ls="--",
                       label="crest used" + (" (guessed)" if "crest" in s["estimated"] else ""))
            for v in seen:
                ax.axhline(v, color=ref_col, lw=0.7, ls=":")
            ax.set_yscale("log"); ax.set_ylim(1e-4, None)
            ax.set_xlabel(f"crest level (m {datum})"); ax.set_ylabel("q design (l/s per m)")
            ax.set_title(f"Crest sensitivity: {cs['T']:.0f}-yr Hs, {cs['level']} (SWL {cs['swl']:+.2f} m)", fontsize=9)
            ax.legend(fontsize=7)
        files.append(style.save(fig, out / f"overtopping_{tag}.png", theme=theme, close=True, meta={
            "figure_id": "D5",
            "caption": f"{s['name']}: EurOtop 2018 overtopping discharge and crest sensitivity.",
            "units": {"q": "l/s/m", "crest": f"m {datum}", "T": "yr"},
            "vertical_datum": datum,
            "guessed_inputs": guessed,
            "defaulted_inputs": sm.get("defaulted_inputs", []),
            "extrapolated": sm.get("extrapolated", []),
            "source_footer": "Source: swan-agent coastal impact (EurOtop 2018)",
        }))
    return files


def plot_crest_design(return_periods, req_crest_by_q: dict[str, list[float]], out, *,
                      existing_crest: float | None = None, datum: str = "MSL",
                      guessed: list[str] | tuple[str, ...] = (), title: str = "", theme=None) -> Path:
    """Crest level design chart (D6): required crest elevation vs return period per q limit."""
    from . import style
    plt = style.use(theme)
    T = np.asarray(return_periods, dtype=float)
    fig, ax = plt.subplots(figsize=(6.8, 4.4))
    for idx, (qlab, vals) in enumerate(req_crest_by_q.items()):
        c = style.series(idx, theme)
        ax.plot(T, vals, marker=style.marker(idx, theme), color=c, ls=style.line_style(idx, theme),
                lw=1.6, label=f"q <= {qlab}")
    if existing_crest is not None:
        ax.axhline(existing_crest, color=style.color("coast", theme), ls="--", lw=1.0,
                   label=f"Existing crest ({existing_crest:+.2f} m {datum})")
    ax.set_xscale("log")
    ax.set_xlabel("Return period T (yr)")
    ax.set_ylabel(f"Required crest level (m {datum})")
    ax.grid(True)
    ax.legend(loc="upper left")
    ax.set_title(title or f"Required crest level vs return period (EurOtop 2018, datum: {datum})", loc="left")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "D6",
        "caption": f"Required crest elevation (m {datum}) vs return period for tolerable overtopping limits.",
        "units": {"crest": f"m {datum}", "T": "yr"},
        "vertical_datum": datum,
        "guessed_inputs": list(guessed),
        "source_footer": "Source: swan-agent coastal impact (EurOtop 2018)",
    })


def plot_twl_timeseries(times, swl, hs, tp, beach_slope: float, out, *,
                        crest: float | None = None, dune_toe: float | None = None,
                        datum: str = "MSL", guessed: list[str] | tuple[str, ...] = (),
                        title: str = "", theme=None, hs_depth: float | None = None) -> Path:
    """Total water level time series (H4): SWL + Stockdon (2006) setup & R2% vs crest/dune toe.
    ``hs_depth``: water depth (m) of ``hs`` (None = deep water), as in ``onshore.twl_flooding_screening``."""
    from .onshore import _stockdon_series
    import matplotlib.dates as mdates
    from . import style
    plt = style.use(theme)
    t = np.asarray(times)
    swl_a = np.asarray(swl, dtype=float)
    h_a = np.asarray(hs, dtype=float)
    tp_a = np.asarray(tp, dtype=float)
    beta = float(beach_slope)
    setup, r2 = _stockdon_series(h_a, tp_a, beta, hs_depth)
    twl = swl_a + r2

    fig, ax = plt.subplots(figsize=(8.4, 4.4))
    ax.fill_between(t, swl_a, swl_a + setup, color=style.series(0, theme), alpha=0.25, label="Wave setup")
    ax.fill_between(t, swl_a + setup, twl, color=style.series(1, theme), alpha=0.25, label="Swash (to R2%)")
    ax.plot(t, swl_a, color=style.color("reference", theme), lw=1.1, ls="--", label="SWL")
    ax.plot(t, twl, color=style.series(1, theme), lw=1.6, label="TWL (SWL + R2%)")

    notes = []
    dt_h = 1.0
    if len(t) >= 2 and np.issubdtype(t.dtype, np.datetime64):
        dt_h = float((t[1] - t[0]) / np.timedelta64(1, "h"))
    if dune_toe is not None:
        exc_h = float(np.sum(twl >= dune_toe)) * dt_h
        ax.axhline(dune_toe, color=style.series(2, theme), ls="-.", lw=1.1,
                   label=f"Dune toe ({dune_toe:+.2f} m {datum}; exceeded {exc_h:.0f} h)")
        notes.append(f"dune toe exceeded {exc_h:.0f} h")
    if crest is not None:
        exc_c = float(np.sum(twl >= crest)) * dt_h
        ax.axhline(crest, color=style.color("coast", theme), ls=":", lw=1.2,
                   label=f"Crest ({crest:+.2f} m {datum}; exceeded {exc_c:.0f} h)")
        notes.append(f"crest exceeded {exc_c:.0f} h")

    ax.set_ylabel(f"Water level (m {datum})")
    ax.set_xlabel("Time (UTC)")
    ax.grid(True)
    ax.legend(loc="upper left", fontsize=7.5)
    if np.issubdtype(t.dtype, np.datetime64) or (len(t) and hasattr(t[0], "year")):
        loc = mdates.AutoDateLocator()
        ax.xaxis.set_major_locator(loc)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    ax.set_title(title or f"Total water level (Stockdon 2006, slope {beta:g}; {'; '.join(notes) if notes else f'max {np.nanmax(twl):.2f} m'})",
                 loc="left")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "H4",
        "caption": f"Total water level time series (SWL + Stockdon 2006 R2%, datum: {datum}).",
        "units": {"level": f"m {datum}"},
        "vertical_datum": datum,
        "guessed_inputs": list(guessed),
        "source_footer": "Source: swan-agent coastal impact (Stockdon 2006)",
    })
