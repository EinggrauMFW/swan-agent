"""Port and harbour engineering workflows: agitation study, breakwater armour sizing,
crest level design matrix, and berth-by-berth operational downtime.

Covers the four P1 port-engineering deliverables:

1. **Harbour agitation study** (``agitation_study``): agitation coefficients
   ``Kd = Hs_berth / Hs_off`` across offshore directions and periods, plus % exceedance
   of user-supplied berth wave limits when an offshore record is provided.
2. **Breakwater armour & toe stability** (``armour_design``): Hudson (1959 / SPM 1984),
   Van der Meer (1988, plunging & surging rock), Van Gent et al. (2003, shallow-water
   rock), layer thickness, underlayer/core sizing, and Gerding (1993) / Van der Meer
   (1998) toe rock stability.
3. **Crest level design matrix** (``crest_design_matrix``): required crest elevation
   ``SWL + Rc`` across return periods and EurOtop (2018) tolerable overtopping limits
   ``q_max``, feeding ``overtopping.plot_crest_design`` (D6).
4. **Berth downtime by berth** (``berth_downtime``): per-berth workable %, downtime %,
   and downtime days/yr for vessel-specific limits (user-supplied with source), feeding
   ``operations.plot_berth_operability`` (D4).

Phase-averaged SWAN does **not** resolve long waves, seiching, harbour resonance, or
moored ship motions (see ``docs/kb/guides/start-here.md``).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import yaml

from . import onshore as ON
from . import overtopping as OT
from .standards import standards_meta

G = 9.81
DEFAULT_RHO_ROCK = 2650.0
DEFAULT_RHO_WATER = 1025.0


# --------------------------------------------------------------------------- 1. Harbour agitation study

def _offshore_wave(folder: Path, given: dict) -> dict:
    """{dir, tp, hs_off} of a run: the values stated in the case, else the run's request.yaml."""
    req = folder / "request.yaml"
    waves = {}
    if req.is_file():
        waves = (yaml.safe_load(req.read_text(encoding="utf-8")) or {}).get("waves") or {}
    out = {}
    for key, req_key in (("dir", "dir"), ("tp", "tp"), ("hs_off", "hs")):
        value = given.get(key, waves.get(req_key))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(
                f"{folder}: no single offshore wave found for this run (its request.yaml must have waves with "
                f"hs, tp and dir; missing: {req_key}). State it in the case instead: "
                "{run: FOLDER, hs_off: M, tp: S, dir: DEG}"
            )
        out[key] = float(value)
    return out


def _extract_case_points(case: dict | str | Path) -> dict:
    """Normalise a case dict or SWAN run folder (outcome.json) to {name, dir, tp, hs_off, points}.

    A run is given as its path, or as ``{run: path}`` with ``hs_off``, ``tp`` and ``dir`` stated.
    """
    given = {}
    if isinstance(case, dict) and "run" in case:
        given, case = case, case["run"]
    if isinstance(case, (str, Path)):
        p = Path(case)
        oc_path = p / "outcome.json" if p.is_dir() else p
        oc = json.loads(oc_path.read_text(encoding="utf-8"))
        pts = {}
        def _walk(node):
            for tab in node.get("summary") or []:
                if tab.get("kind") == "points":
                    for row in tab.get("rows", []):
                        pk = row.get("peak") or {}
                        val = pk.get("hs") if pk.get("hs") is not None else row.get("hs")
                        if val is not None:
                            pts[row["name"]] = float(val)
            for n in node.get("nests") or []:
                _walk(n)
        _walk(oc)
        return {"name": str(given.get("name") or oc_path.resolve().parent.name),
                **_offshore_wave(oc_path.parent, given), "points": pts}
    return {
        "name": str(case.get("name", f"dir{case['dir']}_tp{case['tp']}")),
        "dir": float(case["dir"]),
        "tp": float(case["tp"]),
        "hs_off": float(case["hs_off"]),
        "points": {k: float(v) for k, v in case["points"].items()},
    }


def _ang_diff(a: np.ndarray, b: float) -> np.ndarray:
    return np.abs(((np.asarray(a, dtype=float) - float(b) + 180.0) % 360.0) - 180.0)


def agitation_study(
    cases: list[dict | str | Path],
    *,
    berths: dict[str, dict] | None = None,
    offshore_record: dict | None = None,
) -> dict:
    """Compute harbour agitation coefficients Kd = Hs_berth / Hs_off and berth exceedance %.

    Parameters
    ----------
    cases : list of dict or run-folder paths
        Each case provides ``dir`` (nautical coming-from deg), ``tp`` (s), ``hs_off`` (m),
        and ``points: {berth_name: hs_berth}``. A finished run folder takes them from its
        ``request.yaml`` and output points; ``{run: folder, hs_off, tp, dir}`` states the offshore
        wave of a run without one (time-varying, ERA5 or spectra boundary).
    berths : dict, optional
        Mapping ``{berth_name: {"hs_max": float, "tp_max": float (opt), "source": str}}``.
    offshore_record : dict, optional
        Dict with arrays ``hs``, ``tp``, ``dir`` (and optional ``time``) used to transfer
        each sea state via nearest ``(dir, tp)`` agitation coefficient and compute % exceedance.
    """
    norm = [_extract_case_points(c) for c in cases]
    if not norm:
        raise ValueError("agitation_study requires at least one directional/period case")

    berth_names = list(berths.keys()) if berths else sorted({p for c in norm for p in c["points"]})
    case_dirs = np.array([c["dir"] for c in norm], dtype=float)
    case_tps = np.array([c["tp"] for c in norm], dtype=float)

    matrix: dict[str, list[dict]] = {}
    summary: dict[str, dict] = {}
    for b in berth_names:
        rows = []
        kds = []
        for c in norm:
            if b not in c["points"] or c["hs_off"] <= 0:
                continue
            kd = float(c["points"][b]) / float(c["hs_off"])
            kds.append(kd)
            rows.append({
                "case": c["name"],
                "dir_deg": round(c["dir"], 1),
                "tp_s": round(c["tp"], 2),
                "hs_off": round(c["hs_off"], 3),
                "hs_berth": round(float(c["points"][b]), 3),
                "kd": round(kd, 4),
            })
        matrix[b] = rows
        if rows:
            worst = max(rows, key=lambda r: r["kd"])
            summary[b] = {
                "n_cases": len(rows),
                "kd_mean": round(float(np.mean(kds)), 4),
                "kd_max": round(float(np.max(kds)), 4),
                "kd_min": round(float(np.min(kds)), 4),
                "worst_case": {"dir_deg": worst["dir_deg"], "tp_s": worst["tp_s"], "kd": worst["kd"]},
            }
        else:
            summary[b] = {"n_cases": 0}

    # Optional climate transfer to compute % exceedance of berth limits
    exceedance: dict[str, dict] = {}
    if offshore_record is not None and berths:
        hs_rec = np.asarray(offshore_record["hs"], dtype=float)
        tp_rec = np.asarray(offshore_record["tp"], dtype=float)
        dr_rec = np.asarray(offshore_record["dir"], dtype=float)
        ok = np.isfinite(hs_rec) & np.isfinite(tp_rec) & np.isfinite(dr_rec)
        hs_rec, tp_rec, dr_rec = hs_rec[ok], tp_rec[ok], dr_rec[ok]

        # Nearest (dir, tp) case index for each offshore sample (normalised distance)
        tp_scale = max(float(np.ptp(case_tps)), 4.0)
        d_ang = np.stack([_ang_diff(dr_rec, cd) / 30.0 for cd in case_dirs], axis=1)
        d_tp = np.stack([np.abs(tp_rec - ct) / tp_scale for ct in case_tps], axis=1)
        nearest = np.argmin(d_ang ** 2 + d_tp ** 2, axis=1)
        # sea states the modelled cases do not cover: nearest case > half a 45-deg step away in
        # direction, or Tp outside the modelled range by more than 1 s
        ang_off = np.array([_ang_diff(np.array([dr]), case_dirs[k])[0] for dr, k in zip(dr_rec, nearest)])
        outside = (ang_off > 22.5) | (tp_rec < case_tps.min() - 1.0) | (tp_rec > case_tps.max() + 1.0)
        coverage = {
            "outside_pct": round(100.0 * float(np.mean(outside)), 2) if outside.size else 0.0,
            "max_dir_gap_deg": round(float(np.max(ang_off)), 1) if ang_off.size else 0.0,
        }

        for b, lim in berths.items():
            if "hs_max" not in lim:
                raise ValueError(f"Berth {b!r} limit dict must include 'hs_max'")
            if not lim.get("source"):
                raise ValueError(f"Berth {b!r} limit dict must include 'source' citing the vessel limit")
            kd_vec = np.array([
                (c["points"][b] / c["hs_off"]) if (b in c["points"] and c["hs_off"] > 0) else np.nan
                for c in norm
            ], dtype=float)
            hs_b = hs_rec * kd_vec[nearest]
            valid = np.isfinite(hs_b)
            hs_b = hs_b[valid]
            tp_b = tp_rec[valid]
            exc = hs_b > float(lim["hs_max"])
            if lim.get("tp_max") is not None:
                exc = exc | (tp_b > float(lim["tp_max"]))
            exc_pct = 100.0 * float(np.mean(exc)) if hs_b.size else 0.0
            exceedance[b] = {
                "hs_max_limit": float(lim["hs_max"]),
                "tp_max_limit": float(lim["tp_max"]) if lim.get("tp_max") is not None else None,
                "limit_source": str(lim["source"]),
                "n_samples": int(hs_b.size),
                "exceedance_pct": round(exc_pct, 2),
                "workable_pct": round(100.0 - exc_pct, 2),
                "downtime_days_per_yr": round(365.25 * exc_pct / 100.0, 1),
                "hs_berth_p90": round(float(np.percentile(hs_b, 90)), 3) if hs_b.size else None,
                "hs_berth_p99": round(float(np.percentile(hs_b, 99)), 3) if hs_b.size else None,
                "hs_berth_max": round(float(np.max(hs_b)), 3) if hs_b.size else None,
                "coverage": coverage,
            }

    return {
        "n_cases": len(norm),
        "berths": berth_names,
        "summary": summary,
        "matrix": matrix,
        "exceedance": exceedance,
        "standards_meta": standards_meta(
            workflow="harbour_agitation",
            standards=["BS 6349-1-1:2013 Cl. 10, 20-22 & Annex E", "USACE EM 1110-2-1100 Part II Ch. II-7"],
            extrapolated=[
                f"{b}: {v['coverage']['outside_pct']:g}% of offshore sea states outside the modelled "
                f"directions/periods (nearest case up to {v['coverage']['max_dir_gap_deg']:g} deg away)"
                for b, v in exceedance.items() if v["coverage"]["outside_pct"] > 0
            ],
            caveats=[
                "Berth Hs is offshore Hs times the agitation coefficient of the nearest modelled "
                "(direction, Tp) case, which assumes linear transfer (no wind growth or breaking change).",
                "Phase-averaged SWAN agitation does not resolve harbour resonance, seiching, "
                "or moored ship motions; use SWASH/Boussinesq + vessel-motion model for final design."
            ],
        ),
    }


# --------------------------------------------------------------------------- 2. Breakwater armour & toe design

def armour_design(
    hm0: float,
    tm10: float,
    *,
    slope: float = 0.5,
    rho_s: float = DEFAULT_RHO_ROCK,
    rho_w: float = DEFAULT_RHO_WATER,
    kd: float = 4.0,
    permeability: float = 0.4,
    damage_s: float = 2.0,
    n_waves: int = 3000,
    h_toe: float | None = None,
    h2_over_hs: float = 1.4,
    n_layers: int = 2,
    layer_coeff: float = 1.0,
    porosity: float = 0.37,
    toe_ht: float | None = None,
    toe_nod: float = 0.5,
    tm: float | None = None,
    gamma: float = 3.3,
    guessed: list[str] | tuple[str, ...] = (),
) -> dict:
    """Breakwater rock armour sizing (Hudson, Van der Meer 1988, Van Gent 2003) and toe stability.

    Parameters
    ----------
    hm0 : float
        Design significant wave height at structure toe (m).
    tm10 : float
        Spectral energy period Tm-1,0 at toe (s).
    slope : float
        Front armour slope tan(alpha) (e.g. 0.5 = 1:2, 0.667 = 1:1.5).
    rho_s, rho_w : float
        Rock density (default 2650 kg/m3) and seawater density (default 1025 kg/m3).
    kd : float
        Hudson stability coefficient K_D (default 4.0 for rough angular rock trunk, non-breaking).
    permeability : float
        Notional permeability P (0.1 impermeable core .. 0.6 homogeneous; default 0.4).
    damage_s : float
        Van der Meer damage level S (default 2.0 = start of damage on 1:2 slope).
    n_waves : int
        Number of storm waves N (default 3000, capped at 7500 in Van der Meer).
    h_toe : float, optional
        Water depth at toe (m); enables Van Gent shallow-water check and toe stability.
    h2_over_hs : float
        Ratio H2% / Hm0 (default 1.4 Rayleigh deep water; lower in shallow surf zones).
    toe_ht : float, optional
        Water depth above toe berm (m) for Gerding (1993) / Van der Meer (1998) toe sizing.
    toe_nod : float
        Toe damage number N_od (default 0.5 = start of damage).
    tm : float, optional
        Mean (zero-crossing) period Tm at the toe (s) for Van der Meer (1988), which was fitted
        with Tm, not Tm-1,0. If omitted it is estimated from ``tm10`` for a JONSWAP spectrum of
        peak enhancement ``gamma``: Tp = 1.1 Tm-1,0 (EurOtop) and Tz/Tp from DNV-RP-C205 Sec. 3.5.5
        (0.778 for gamma 3.3, so Tm ~ 0.86 Tm-1,0); the estimate is disclosed.
    """
    hs = float(hm0)
    t_m10 = float(tm10)
    tan_a = float(slope)
    if hs <= 0 or t_m10 <= 0 or tan_a <= 0:
        raise ValueError("hm0, tm10, and slope must be positive")
    cot_a = 1.0 / tan_a
    delta = (float(rho_s) - float(rho_w)) / float(rho_w)
    if delta <= 0:
        raise ValueError("rho_s must exceed rho_w")

    l0 = G * t_m10 ** 2 / (2.0 * math.pi)
    s_m10 = hs / l0
    xi_m10 = tan_a / math.sqrt(max(s_m10, 1e-9))

    # 1. Hudson (SPM 1984 / CEM)
    m50_hud = (float(rho_s) * hs ** 3) / (float(kd) * (delta ** 3) * cot_a)
    dn50_hud = (m50_hud / float(rho_s)) ** (1.0 / 3.0)

    # 2. Van der Meer (1988) deep-water rock, with the mean period Tm it was fitted with
    if tm is None:
        g_ = float(gamma)
        tz_over_tp = 0.6673 + 0.05037 * g_ - 0.006230 * g_ ** 2 + 0.0003341 * g_ ** 3
        t_m = 1.1 * t_m10 * tz_over_tp
    else:
        t_m = float(tm)
    xi_m = tan_a / math.sqrt(max(hs / (G * t_m ** 2 / (2.0 * math.pi)), 1e-9))
    P = float(permeability)
    S = float(damage_s)
    N_eff = min(float(n_waves), 7500.0)
    sn = (S / math.sqrt(N_eff)) ** 0.2
    xi_cr = (6.2 * (P ** 0.31) * math.sqrt(tan_a)) ** (1.0 / (P + 0.5))
    ns_pl = 6.2 * (P ** 0.18) * sn / math.sqrt(max(xi_m, 1e-6))
    ns_su = 1.0 * (P ** -0.13) * sn * math.sqrt(cot_a) * (xi_m ** P)
    if xi_m < xi_cr:
        vdm_regime = "plunging"
        ns_vdm = ns_pl
    else:
        vdm_regime = "surging"
        ns_vdm = ns_su
    dn50_vdm = hs / (delta * ns_vdm)
    m50_vdm = float(rho_s) * dn50_vdm ** 3

    # 3. Van Gent et al. (2003) shallow-water rock (uses H2% and Tm-1,0)
    h2 = float(h2_over_hs) * hs
    xi_cr_vg = ((8.4 / 1.3) * (P ** 0.31) * math.sqrt(tan_a)) ** (1.0 / (P + 0.5))
    ns_vg_pl = 8.4 * (P ** 0.18) * sn / math.sqrt(max(xi_m10, 1e-6))
    ns_vg_su = 1.3 * (P ** -0.13) * sn * math.sqrt(cot_a) * (xi_m10 ** P)
    if xi_m10 < xi_cr_vg:
        vg_regime = "plunging"
        ns_vg = ns_vg_pl
    else:
        vg_regime = "surging"
        ns_vg = ns_vg_su
    dn50_vg = h2 / (delta * ns_vg)
    m50_vg = float(rho_s) * dn50_vg ** 3

    # Governing rock size (Van der Meer primary; also report layer geometry from it)
    dn_gov = max(dn50_vdm, dn50_vg)
    m_gov = float(rho_s) * dn_gov ** 3
    layer_thick = float(n_layers) * float(layer_coeff) * dn_gov
    units_per_m2 = float(n_layers) * float(layer_coeff) * (1.0 - float(porosity)) / (dn_gov ** 2)

    # 4. Toe rock stability (Gerding 1993 / Van der Meer 1998)
    toe_out = None
    extrapolated: list[str] = []
    if h_toe is not None and toe_ht is not None and h_toe > 0 and toe_ht > 0:
        ht_h = float(toe_ht) / float(h_toe)
        if ht_h < 0.4 or ht_h > 0.9:
            extrapolated.append(f"toe ht/h={ht_h:.2f} outside Gerding (1993) range [0.4, 0.9]")
        ns_toe = (2.0 + 6.2 * (ht_h ** 2.7)) * (float(toe_nod) ** 0.15)
        dn50_toe = hs / (delta * ns_toe)
        m50_toe = float(rho_s) * dn50_toe ** 3
        toe_out = {
            "h_toe_m": round(float(h_toe), 3),
            "h_t_m": round(float(toe_ht), 3),
            "ht_over_h": round(ht_h, 3),
            "nod": float(toe_nod),
            "ns_toe": round(ns_toe, 3),
            "dn50_m": round(dn50_toe, 3),
            "m50_kg": round(m50_toe, 1),
            "m50_tonnes": round(m50_toe / 1000.0, 3),
        }

    return {
        "inputs": {
            "hm0_m": round(hs, 3),
            "tm10_s": round(t_m10, 2),
            "slope_tan": round(tan_a, 4),
            "cot_alpha": round(cot_a, 3),
            "delta": round(delta, 4),
            "xi_m10": round(xi_m10, 3),
        },
        "hudson": {
            "kd": float(kd),
            "dn50_m": round(dn50_hud, 3),
            "m50_kg": round(m50_hud, 1),
            "m50_tonnes": round(m50_hud / 1000.0, 3),
        },
        "van_der_meer": {
            "regime": vdm_regime,
            "tm_s": round(t_m, 2),
            "xi_m": round(xi_m, 3),
            "xi_cr": round(xi_cr, 3),
            "ns": round(ns_vdm, 3),
            "dn50_m": round(dn50_vdm, 3),
            "m50_kg": round(m50_vdm, 1),
            "m50_tonnes": round(m50_vdm / 1000.0, 3),
        },
        "van_gent": {
            "regime": vg_regime,
            "h2_m": round(h2, 3),
            "ns": round(ns_vg, 3),
            "dn50_m": round(dn50_vg, 3),
            "m50_kg": round(m50_vg, 1),
            "m50_tonnes": round(m50_vg / 1000.0, 3),
        },
        "layer_geometry": {
            "governing_dn50_m": round(dn_gov, 3),
            "governing_m50_tonnes": round(m_gov / 1000.0, 3),
            "thickness_m": round(layer_thick, 3),
            "units_per_m2": round(units_per_m2, 3),
            "underlayer_m50_kg": round(m_gov / 10.0, 1),
            "core_m50_kg": round(m_gov / 200.0, 1),
        },
        "toe": toe_out,
        "standards_meta": standards_meta(
            workflow="breakwater_armour_design",
            standards=["USACE EM 1110-2-1100 Part VI Ch. VI-5", "Rock Manual (CIRIA/CUR/CETMEF 2007)"],
            guessed_inputs=list(guessed),
            defaulted_inputs=[
                f"rho_s={rho_s:g}kg/m3", f"kd={kd:g}", f"P={P:g}",
                f"S={S:g}", f"N={n_waves}", f"H2%/Hs={h2_over_hs:g}",
            ] + ([] if tm is not None else [f"Tm={t_m:.2f}s from Tm-1,0 (JONSWAP gamma={gamma:g})"]),
            extrapolated=extrapolated,
            caveats=[
                "Preliminary trunk rock sizing only; breakwater heads require higher stability "
                "(lower K_D / larger mass) and physical model testing for major structures.",
                "Hudson K_D is applied with H = Hm0 (SPM 1977 pairing); SPM (1984) applies K_D with "
                "H1/10 (about 1.27 Hs), which roughly doubles the mass.",
            ],
        ),
    }


# --------------------------------------------------------------------------- 3. Crest level design matrix

def crest_design_matrix(
    return_periods,
    hm0_by_T,
    tm10_by_T,
    swl_by_T,
    *,
    structure_type: str = "rubble_mound",
    slope: float = 0.5,
    armour: str = "rock_2_layers_permeable",
    gamma_f: float | None = None,
    beta: float = 0.0,
    crest_width: float = 0.0,
    h_toe_by_T=None,
    q_limits=(0.1, 1.0, 5.0, 10.0),
    existing_crest: float | None = None,
    datum: str = "MSL",
    guessed: list[str] | tuple[str, ...] = (),
) -> dict:
    """Compute required crest elevation (m datum) across return periods and EurOtop q limits."""
    T_arr = [float(v) for v in return_periods]
    H_arr = [float(v) for v in hm0_by_T]
    Tm_arr = [float(v) for v in tm10_by_T]
    Z_arr = [float(v) for v in swl_by_T]
    if not (len(T_arr) == len(H_arr) == len(Tm_arr) == len(Z_arr)):
        raise ValueError("return_periods, hm0_by_T, tm10_by_T, and swl_by_T must have equal length")

    gf = float(gamma_f) if gamma_f is not None else float(OT.GAMMA_F.get(armour, 0.40))
    req_by_q: dict[str, list[float]] = {}
    deficits_by_q: dict[str, list[float | None]] = {}

    for ql in q_limits:
        q_key = f"{float(ql):g} l/s/m"
        crests = []
        deficits = []
        for idx in range(len(T_arr)):
            h_toe = float(h_toe_by_T[idx]) if h_toe_by_T is not None else None
            rc_crest = ON._required_crest(
                structure_type, H_arr[idx], Tm_arr[idx], Z_arr[idx],
                slope, gf, beta, crest_width, h_toe, float(ql),
            )
            val = round(float(rc_crest), 3) if rc_crest is not None else None
            crests.append(val)
            deficits.append(
                round(max(0.0, val - float(existing_crest)), 3)
                if (val is not None and existing_crest is not None) else None
            )
        req_by_q[q_key] = crests
        deficits_by_q[q_key] = deficits

    return {
        "structure_type": structure_type,
        "datum": datum,
        "existing_crest": existing_crest,
        "return_periods": T_arr,
        "req_crest_by_q": req_by_q,
        "crest_raise_by_q": deficits_by_q,
        "standards_meta": standards_meta(
            workflow="crest_level_design",
            standards=["EurOtop (2018) Ch. 3, 5-7"],
            datum=datum,
            guessed_inputs=list(guessed),
            defaulted_inputs=[f"gamma_f={gf:g}", f"slope={slope:g}", f"beta={beta:g}deg"],
        ),
    }


# --------------------------------------------------------------------------- 4. Berth downtime by berth

def berth_downtime(
    berth_series: dict[str, dict],
    berth_limits: dict[str, dict],
) -> dict:
    """Compute annual and monthly operability/downtime per named berth with vessel-specific limits.

    Parameters
    ----------
    berth_series : dict
        ``{berth_name: {"time": array, "hs": array, "tp": array (opt), "wind": array (opt)}}``.
    berth_limits : dict
        ``{berth_name: {"hs_max": float, "tp_max": float (opt), "wind_max": float (opt), "source": str}}``.
    """
    out_berths: dict[str, dict] = {}
    monthly_operability: dict[str, list[float]] = {}

    for bname, lim in berth_limits.items():
        if bname not in berth_series:
            raise KeyError(f"Berth {bname!r} missing from berth_series")
        if not lim.get("source"):
            raise ValueError(f"Berth {bname!r} limits must cite a 'source'")
        s = berth_series[bname]
        t = np.asarray(s["time"], dtype="datetime64[h]")
        hs = np.asarray(s["hs"], dtype=float)
        ok = np.isfinite(hs)
        work = np.ones_like(hs, dtype=bool)
        if lim.get("hs_max") is not None:
            work &= hs <= float(lim["hs_max"])
        if lim.get("tp_max") is not None and s.get("tp") is not None:
            tp = np.asarray(s["tp"], dtype=float)
            ok &= np.isfinite(tp)
            work &= tp <= float(lim["tp_max"])
        if lim.get("wind_max") is not None and s.get("wind") is not None:
            w = np.asarray(s["wind"], dtype=float)
            ok &= np.isfinite(w)
            work &= w <= float(lim["wind_max"])

        t, work, hs = t[ok], work[ok], hs[ok]
        months = (t.astype("datetime64[M]").astype("int64") % 12) + 1
        ann_work_pct = 100.0 * float(np.mean(work)) if work.size else 0.0
        ann_down_pct = 100.0 - ann_work_pct

        m_list = []
        for m in range(1, 13):
            sel = months == m
            pct = 100.0 * float(np.mean(work[sel])) if np.any(sel) else float("nan")
            m_list.append(round(pct, 2) if np.isfinite(pct) else None)
        monthly_operability[bname] = [v if v is not None else 0.0 for v in m_list]

        out_berths[bname] = {
            "limits": {k: v for k, v in lim.items() if k != "source"},
            "limit_source": str(lim["source"]),
            "n_samples": int(work.size),
            "workable_pct": round(ann_work_pct, 2),
            "downtime_pct": round(ann_down_pct, 2),
            "downtime_days_per_yr": round(365.25 * ann_down_pct / 100.0, 1),
            "monthly_workable_pct": m_list,
        }

    return {
        "berths": out_berths,
        "monthly_operability": monthly_operability,
        "standards_meta": standards_meta(
            workflow="berth_downtime",
            standards=["BS 6349-1-1:2013 Cl. 20-22 & Annex E"],
            caveats=[
                "Wave-height and period threshold screening only; moored vessel motions and "
                "long-wave harbour resonance are not modelled."
            ],
        ),
    }
