"""RUN-05: Justified numerical tolerances and reproducible output comparator.

Provides:
- ``CANDIDATE_POLICY``: candidate same-profile tolerance policy grounded in
  measured repeat SWAN 41.51AB trials (1 warm-up + 5 measured + 2 holdout) and
  SWAN ``.tab`` text output resolution. Explicitly marked ``review_status:
  "candidate"`` awaiting peer review and RUN-08 solver-identity integration.
- ``angular_diff_deg``: shortest circular arc difference in degrees in [0, 180].
- ``scalar_within_tolerance``: symmetric scalar rule
  ``|a - b| <= atol + rtol * max(|a|, |b|)``.
- ``check_profile_compatibility``: validates each solver profile individually
  (nonblank ``profile_id``, 64-hex ``swan_exe_sha256``, positive integer
  ``omp_threads`` and ``mpi`` excluding booleans) before comparing equality.
- ``compare_records``: structural-first comparison (nonempty evidence,
  missing/duplicate keys, coordinate convention and finite X/Y alignment within
  ``COORD_ATOL``, wet/dry mask, NaN/Inf/sentinel, unit presence/compatibility,
  unambiguous key reordering without interpolation, negligible-Hs direction
  handling, and residual checks).
- ``compare_tables``: read-only comparison of two SWAN run directories (validates
  declared point-table inventory, parses actual header units and coordinates,
  and never mutates either directory).
- ``policy_digest``, ``format_comparison_report``, and CLI (``python -m
  swanagent.tolerances``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

POLICY_VERSION = "0.3.0-candidate.1"
NEGLIGIBLE_HS_M = 0.01
COORD_ATOL = 1e-4  # native coordinate units (m for Cartesian, deg for Spherical)

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_BRACKET_RE = re.compile(r"\[([^\]]*)\]")

# SWAN sentinel values commonly written to .tab files for dry/missing points
_SENTINEL_ABS = 999.0

# Canonical unit aliases for strictly identical SI/SWAN units only (never guess conversions)
_UNIT_ALIASES: dict[str, str] = {
    "m": "m",
    "meter": "m",
    "meters": "m",
    "metre": "m",
    "metres": "m",
    "s": "s",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "deg": "deg",
    "degr": "deg",
    "degree": "deg",
    "degrees": "deg",
}

# SWAN .tab header column name -> canonical variable name
_HEADER_COL_TO_VAR: dict[str, str] = {
    "hsig": "hs",
    "hs": "hs",
    "tpsmoo": "period",
    "tps": "period",
    "rtpeak": "period",
    "rtp": "period",
    "tm01": "period",
    "tm02": "period",
    "per": "period",
    "rper": "period",
    "tmm10": "period",
    "dir": "direction",
    "pkdir": "direction",
    "pdir": "direction",
    "depth": "depth",
    "dep": "depth",
    "botlev": "depth",
}

# SWAN period/dir short names -> matching .tab header aliases (lowercase)
_PERIOD_COL_ALIASES: dict[str, set[str]] = {
    "TPS": {"tpsmoo", "tps"},
    "RTP": {"rtpeak", "rtp"},
    "TM01": {"tm01"},
    "TM02": {"tm02"},
    "PER": {"per"},
    "RPER": {"rper"},
    "TMM10": {"tmm10"},
}

_DIR_COL_ALIASES: dict[str, set[str]] = {
    "DIR": {"dir"},
    "PDIR": {"pkdir", "pdir"},
}

# Supported canonical coordinate units by coordinate convention (R05-03B)
_COORD_ALLOWED_UNITS: dict[str, set[str]] = {
    "cartesian": {"m"},
    "spherical": {"deg"},
}

CANDIDATE_POLICY: dict[str, Any] = {
    "policy_version": POLICY_VERSION,
    "review_status": "candidate",
    "reviewed_by": None,
    "scope": "same_profile_exact_repeat",
    "evidence": {
        "experiment_id": "run05-exp-20261217T093741Z",
        "evidence_hash": "4f97775da41427152199f9f9e465f4db98f214bffa76750fef7df65abd3de044",
        "source_commit": "de164e13ee8c3a5dc7de958c30050781dd9c69d6b8c70aa4b55e0decbfb96033",
        "profile_id": "win-amd64-swan41.51AB-omp1-mpi1-1de4a41bbcd2",
        "swan_version": "41.51AB",
        "swan_exe_sha256": "1de4a41bbcd2b1c66386da274fc15706c391557b6530b940b0c6fc70ee587904",
        "omp_threads": 1,
        "mpi": 1,
        "cases": ["flat", "beach", "a21"],
        "warmup_trials": 1,
        "measured_trials": 5,
        "holdout_trials": 2,
        "raw_tab_hashes_identical": True,
        "holdout_result": "PASS (0.0 max abs diff across all 2 holdout trials)",
    },
    "negligible_hs_m": NEGLIGIBLE_HS_M,
    "coord_atol": COORD_ATOL,
    "variables": {
        "hs": {
            "kind": "scalar",
            "units": "m",
            "atol": 1e-4,
            "rtol": 1e-4,
            "observed_max_abs_diff": 0.0,
            "output_precision": 1e-5,
            "rationale": (
                "Measured 0.0 spread across 5 measured + 2 holdout same-profile "
                "SWAN 41.51AB runs; set to 10x .tab text resolution (1e-5 m)."
            ),
        },
        "period": {
            "kind": "scalar",
            "units": "s",
            "atol": 1e-3,
            "rtol": 1e-4,
            "observed_max_abs_diff": 0.0,
            "output_precision": 1e-4,
            "rationale": (
                "Measured 0.0 spread across 5 measured + 2 holdout same-profile "
                "SWAN 41.51AB runs; set to 10x .tab text resolution (1e-4 s)."
            ),
        },
        "direction": {
            "kind": "circular_deg",
            "units": "deg",
            "atol": 0.05,
            "rtol": 0.0,
            "observed_max_abs_diff": 0.0,
            "output_precision": 1e-3,
            "rationale": (
                "Measured 0.0 deg spread across 5 measured + 2 holdout same-profile "
                "SWAN 41.51AB runs; circular shortest-arc limit with negligible-Hs "
                f"guard (Hs < {NEGLIGIBLE_HS_M} m)."
            ),
        },
        "depth": {
            "kind": "scalar",
            "units": "m",
            "atol": 1e-3,
            "rtol": 1e-4,
            "observed_max_abs_diff": 0.0,
            "output_precision": 1e-3,
            "rationale": "Static bathymetry output precision check.",
        },
    },
    "pending_dependencies": [
        "RUN-08 solver identity schema for cross-profile calibration and matching",
        "Peer review by Claude before promoting review_status from candidate to approved",
    ],
}


def policy_digest(policy: Mapping[str, Any] = CANDIDATE_POLICY) -> str:
    """Return canonical SHA-256 hex digest of a tolerance policy dictionary."""
    blob = json.dumps(policy, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def angular_diff_deg(a: float, b: float) -> float:
    """Return symmetric shortest circular arc difference in degrees in [0.0, 180.0]."""
    diff = (float(a) - float(b) + 180.0) % 360.0 - 180.0
    return abs(diff)


def scalar_within_tolerance(
    expected: float,
    observed: float,
    *,
    atol: float,
    rtol: float,
) -> tuple[bool, float, float]:
    """Symmetric scalar tolerance check: |a - b| <= atol + rtol * max(|a|, |b|).

    Returns ``(passed, residual, limit)``.
    """
    a = float(expected)
    b = float(observed)
    residual = abs(a - b)
    limit = float(atol) + float(rtol) * max(abs(a), abs(b))
    passed = residual <= limit + 1e-15 * max(1.0, abs(a), abs(b))
    return passed, residual, limit


def _validate_profile(profile: Mapping[str, Any] | None, side: str) -> list[dict[str, Any]]:
    """Validate one solver execution profile individually (R05-02)."""
    if not isinstance(profile, Mapping) or not profile:
        return [{"side": side, "field": "profile", "issue": "missing", "value": None}]

    errors: list[dict[str, Any]] = []

    pid = profile.get("profile_id")
    if pid is None:
        errors.append({"side": side, "field": "profile_id", "issue": "missing", "value": None})
    elif not isinstance(pid, str) or not pid.strip():
        errors.append({"side": side, "field": "profile_id", "issue": "invalid", "value": pid})

    sha = profile.get("swan_exe_sha256")
    if sha is None:
        errors.append({"side": side, "field": "swan_exe_sha256", "issue": "missing", "value": None})
    elif not isinstance(sha, str) or not _SHA256_RE.match(sha.strip()):
        errors.append({"side": side, "field": "swan_exe_sha256", "issue": "invalid", "value": sha})

    for int_field in ("omp_threads", "mpi"):
        val = profile.get(int_field)
        if val is None:
            errors.append({"side": side, "field": int_field, "issue": "missing", "value": None})
        elif isinstance(val, bool) or not isinstance(val, int) or val < 1:
            errors.append({"side": side, "field": int_field, "issue": "invalid", "value": val})

    return errors


def check_profile_compatibility(
    expected_profile: Mapping[str, Any] | None,
    observed_profile: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Verify solver execution profile compatibility (RUN-08 hook).

    Validates each profile individually before checking equality so missing,
    unrelated, or malformed profile dicts never return ``EXACT_PROFILE``.
    """
    invalid_fields = _validate_profile(expected_profile, "expected") + _validate_profile(
        observed_profile, "observed"
    )
    if invalid_fields:
        return {
            "compatible": False,
            "status": "UNKNOWN_PROFILE",
            "reason": "Incomplete or malformed solver profile evidence",
            "invalid_fields": invalid_fields,
            "mismatches": [],
        }

    assert expected_profile is not None and observed_profile is not None
    mismatches: list[dict[str, Any]] = []
    for field in ("profile_id", "swan_exe_sha256", "omp_threads", "mpi"):
        ev = expected_profile[field]
        ov = observed_profile[field]
        if field == "swan_exe_sha256":
            ev_cmp, ov_cmp = ev.strip().lower(), ov.strip().lower()
        elif field == "profile_id":
            ev_cmp, ov_cmp = ev.strip(), ov.strip()
        else:
            ev_cmp, ov_cmp = ev, ov
        if ev_cmp != ov_cmp:
            mismatches.append({"field": field, "expected": ev, "observed": ov})

    if mismatches:
        return {
            "compatible": False,
            "status": "INCOMPATIBLE_PROFILE",
            "reason": "Solver profile differs between baseline and observed run",
            "invalid_fields": [],
            "mismatches": mismatches,
        }

    return {
        "compatible": True,
        "status": "EXACT_PROFILE",
        "reason": "Solver profiles match",
        "invalid_fields": [],
        "mismatches": [],
    }


def _norm_unit(unit: Any) -> str | None:
    if unit is None:
        return None
    s = str(unit).strip().lower()
    if not s:
        return None
    return _UNIT_ALIASES.get(s, s)


def _is_nonfinite_or_sentinel(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return True
    try:
        v = float(value)
    except (TypeError, ValueError):
        return True
    if not math.isfinite(v):
        return True
    if abs(v) >= _SENTINEL_ABS and v in (-999.0, 999.0, -9999.0, 9999.0, -99.0):
        return True
    return False


def _is_finite_number(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _index_records(
    records: Sequence[Mapping[str, Any]],
    side: str,
) -> tuple[dict[str, Mapping[str, Any]], list[dict[str, Any]]]:
    indexed: dict[str, Mapping[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        key = rec.get("key")
        if not key or not isinstance(key, str):
            errors.append({
                "reason": "missing_key_field",
                "side": side,
                "index": idx,
                "message": f"{side} record at index {idx} has no string 'key'",
            })
            continue
        if key in indexed:
            errors.append({
                "reason": "duplicate_key",
                "side": side,
                "key": key,
                "message": f"Duplicate key {key!r} in {side} records",
            })
            continue
        indexed[key] = rec
    return indexed, errors


def compare_records(
    expected: Sequence[Mapping[str, Any]],
    observed: Sequence[Mapping[str, Any]],
    *,
    policy: Mapping[str, Any] = CANDIDATE_POLICY,
    expected_profile: Mapping[str, Any] | None = None,
    observed_profile: Mapping[str, Any] | None = None,
    allow_cross_profile: bool = False,
    require_coordinates: bool = False,
    require_units: bool = False,
) -> dict[str, Any]:
    """Compare expected vs observed point records with structural checks first.

    Never mutates ``expected`` or ``observed``.
    - Profile compatibility is checked first; unknown or mismatched profiles fail
      as top-level ``INCOMPATIBLE_PROFILE`` unless ``allow_cross_profile=True``
      (which still preserves the nested ``UNKNOWN_PROFILE``/``INCOMPATIBLE_PROFILE``
      diagnostic label).
    - Empty record sets or wet records with zero comparable quantities return
      ``ok=False, status="INCOMPLETE"`` (never a vacuous ``PASS``).
    - Coordinate alignment (``x``, ``y``, ``coord_system``) and unit checks run
      before numerical residuals; ``compare_tables`` enables both
      ``require_coordinates=True`` and ``require_units=True``.
    """
    p_digest = policy_digest(policy)
    prof_check = check_profile_compatibility(expected_profile, observed_profile)

    if not prof_check["compatible"] and not allow_cross_profile:
        reason_code = "unknown_profile" if prof_check["status"] == "UNKNOWN_PROFILE" else "incompatible_profile"
        return {
            "ok": False,
            "status": "INCOMPATIBLE_PROFILE",
            "policy_version": policy.get("policy_version", POLICY_VERSION),
            "policy_digest": p_digest,
            "review_status": policy.get("review_status", "candidate"),
            "profile_compatibility": prof_check,
            "compared_keys": 0,
            "per_variable": {},
            "failures": [
                {
                    "reason": reason_code,
                    "message": prof_check["reason"],
                    "invalid_fields": prof_check["invalid_fields"],
                    "mismatches": prof_check["mismatches"],
                }
            ],
        }

    exp_map, exp_errs = _index_records(expected, "expected")
    obs_map, obs_errs = _index_records(observed, "observed")

    failures: list[dict[str, Any]] = []
    failures.extend(exp_errs)
    failures.extend(obs_errs)

    if not exp_map and not obs_map:
        failures.append({
            "reason": "empty_records",
            "side": "both",
            "message": "Both expected and observed record sets are empty; no usable data to compare",
        })
    elif not exp_map:
        failures.append({
            "reason": "empty_records",
            "side": "expected",
            "message": "Expected baseline record set is empty",
        })
    elif not obs_map:
        failures.append({
            "reason": "empty_records",
            "side": "observed",
            "message": "Observed record set is empty",
        })

    exp_keys = set(exp_map)
    obs_keys = set(obs_map)

    for k in sorted(exp_keys - obs_keys):
        failures.append({
            "reason": "missing_key",
            "key": k,
            "message": f"Expected key {k!r} is missing from observed outputs",
        })
    for k in sorted(obs_keys - exp_keys):
        failures.append({
            "reason": "unexpected_key",
            "key": k,
            "message": f"Observed key {k!r} is not present in expected baseline",
        })

    var_specs: Mapping[str, Mapping[str, Any]] = policy.get("variables", {})
    neg_hs = float(policy.get("negligible_hs_m", NEGLIGIBLE_HS_M))
    coord_atol = float(policy.get("coord_atol", COORD_ATOL))

    per_variable: dict[str, dict[str, Any]] = {}
    common_keys = sorted(exp_keys & obs_keys)
    evaluated_quantities = 0
    valid_dry_points = 0

    for k in common_keys:
        er = exp_map[k]
        or_ = obs_map[k]

        # 1. Coordinate convention and X/Y location alignment (before residuals)
        e_cs = er.get("coord_system")
        o_cs = or_.get("coord_system")
        if (e_cs is not None or o_cs is not None) and (
            str(e_cs or "").strip().lower() != str(o_cs or "").strip().lower()
        ):
            failures.append({
                "reason": "coord_system_mismatch",
                "key": k,
                "field": "coord_system",
                "expected": e_cs,
                "observed": o_cs,
                "message": f"Coordinate convention mismatch at {k!r}: expected={e_cs!r}, observed={o_cs!r}",
            })
            continue

        check_coords = require_coordinates or any(c in er or c in or_ for c in ("x", "y"))
        if check_coords:
            coord_failed = False
            coord_sys = str(e_cs or o_cs or "cartesian").strip().lower()
            allowed_cu = _COORD_ALLOWED_UNITS.get(coord_sys)
            e_units_c = er.get("units") or {}
            o_units_c = or_.get("units") or {}
            tbl_name = er.get("table") or or_.get("table")
            pt_name = er.get("point") or or_.get("point")

            # R05-03B: validate coordinate units independently against convention and each other BEFORE numeric delta
            for axis in ("x", "y"):
                eu_raw = e_units_c.get(axis)
                ou_raw = o_units_c.get(axis)
                check_axis_unit = require_units or (axis in e_units_c) or (axis in o_units_c)
                if not check_axis_unit:
                    continue
                eu = _norm_unit(eu_raw)
                ou = _norm_unit(ou_raw)
                if eu is None or ou is None:
                    coord_failed = True
                    missing_side = "both" if (eu is None and ou is None) else ("expected" if eu is None else "observed")
                    failures.append({
                        "reason": "missing_coordinate_unit",
                        "key": k,
                        "table": tbl_name,
                        "point": pt_name,
                        "axis": axis,
                        "side": missing_side,
                        "coord_system": coord_sys,
                        "expected_unit": eu_raw,
                        "observed_unit": ou_raw,
                        "message": (
                            f"Missing coordinate unit for {axis} at {k!r} ({missing_side} side): "
                            f"expected={eu_raw!r}, observed={ou_raw!r}"
                        ),
                    })
                    continue
                if allowed_cu is None:
                    coord_failed = True
                    failures.append({
                        "reason": "unsupported_coord_system",
                        "key": k,
                        "table": tbl_name,
                        "point": pt_name,
                        "axis": axis,
                        "coord_system": coord_sys,
                        "expected_unit": eu_raw,
                        "observed_unit": ou_raw,
                        "message": f"Unsupported coordinate convention {coord_sys!r} at {k!r}",
                    })
                    continue
                bad_sides = [
                    (side_lbl, raw_u)
                    for side_lbl, norm_u, raw_u in (("expected", eu, eu_raw), ("observed", ou, ou_raw))
                    if norm_u not in allowed_cu
                ]
                if bad_sides:
                    coord_failed = True
                    side_str = "both" if len(bad_sides) == 2 else bad_sides[0][0]
                    failures.append({
                        "reason": "unsupported_coordinate_unit",
                        "key": k,
                        "table": tbl_name,
                        "point": pt_name,
                        "axis": axis,
                        "side": side_str,
                        "coord_system": coord_sys,
                        "expected_unit": eu_raw,
                        "observed_unit": ou_raw,
                        "allowed_units": sorted(allowed_cu),
                        "message": (
                            f"Unsupported {coord_sys} coordinate unit for {axis} at {k!r} ({side_str} side): "
                            f"expected={eu_raw!r}, observed={ou_raw!r}, allowed={sorted(allowed_cu)}"
                        ),
                    })
                    continue
                if eu != ou:
                    coord_failed = True
                    failures.append({
                        "reason": "coordinate_unit_mismatch",
                        "key": k,
                        "table": tbl_name,
                        "point": pt_name,
                        "axis": axis,
                        "side": "observed",
                        "coord_system": coord_sys,
                        "expected_unit": eu_raw,
                        "observed_unit": ou_raw,
                        "message": (
                            f"Coordinate unit mismatch for {axis} at {k!r}: "
                            f"expected={eu_raw!r}, observed={ou_raw!r}"
                        ),
                    })

            if coord_failed:
                continue

            for axis in ("x", "y"):
                ev_c = er.get(axis)
                ov_c = or_.get(axis)
                if ev_c is None or ov_c is None:
                    coord_failed = True
                    failures.append({
                        "reason": "missing_coordinate",
                        "key": k,
                        "field": axis,
                        "expected": ev_c,
                        "observed": ov_c,
                        "message": f"Missing coordinate {axis!r} at {k!r}: expected={ev_c}, observed={ov_c}",
                    })
                elif not (_is_finite_number(ev_c) and _is_finite_number(ov_c)):
                    coord_failed = True
                    failures.append({
                        "reason": "nonfinite_coordinate",
                        "key": k,
                        "field": axis,
                        "expected": None if (isinstance(ev_c, float) and not math.isfinite(ev_c)) else ev_c,
                        "observed": None if (isinstance(ov_c, float) and not math.isfinite(ov_c)) else ov_c,
                        "message": f"Non-finite coordinate {axis!r} at {k!r}",
                    })
                else:
                    delta = abs(float(ev_c) - float(ov_c))
                    if delta > coord_atol + 1e-12:
                        coord_failed = True
                        failures.append({
                            "reason": "location_mismatch",
                            "key": k,
                            "field": axis,
                            "expected": float(ev_c),
                            "observed": float(ov_c),
                            "delta": delta,
                            "limit": coord_atol,
                            "message": (
                                f"Location mismatch for {axis} at {k!r}: "
                                f"expected={float(ev_c):.6g}, observed={float(ov_c):.6g}, "
                                f"delta={delta:.6g} > limit={coord_atol:.6g}"
                            ),
                        })
            if coord_failed:
                continue

        # 2. Wet/dry mask check
        e_wet = er.get("wet")
        o_wet = or_.get("wet")
        if e_wet is not None or o_wet is not None:
            if bool(e_wet) != bool(o_wet):
                failures.append({
                    "reason": "wet_dry_mismatch",
                    "key": k,
                    "expected_wet": bool(e_wet),
                    "observed_wet": bool(o_wet),
                    "message": f"Wet/dry state changed at {k!r}: expected={e_wet}, observed={o_wet}",
                })
                continue
            if e_wet is False and o_wet is False:
                valid_dry_points += 1
                continue

        # 3. Unit checks (before residuals)
        e_units = er.get("units") or {}
        o_units = or_.get("units") or {}
        unit_failed_vars: set[str] = set()
        for vname, spec in var_specs.items():
            has_val = (er.get(vname) is not None) or (or_.get(vname) is not None)
            if not has_val:
                continue
            eu_raw = e_units.get(vname)
            ou_raw = o_units.get(vname)
            eu = _norm_unit(eu_raw)
            ou = _norm_unit(ou_raw)
            if require_units and (eu is None or ou is None):
                unit_failed_vars.add(vname)
                failures.append({
                    "reason": "missing_unit",
                    "key": k,
                    "variable": vname,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Missing required unit for {vname} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
            elif eu is not None and ou is not None and eu != ou:
                unit_failed_vars.add(vname)
                failures.append({
                    "reason": "unit_mismatch",
                    "key": k,
                    "variable": vname,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Unit mismatch for {vname} at {k!r}: expected {eu_raw!r}, observed {ou_raw!r}",
                })
            else:
                pol_u = _norm_unit(spec.get("units"))
                if pol_u is not None and eu is not None and eu != pol_u:
                    unit_failed_vars.add(vname)
                    failures.append({
                        "reason": "unsupported_unit",
                        "key": k,
                        "variable": vname,
                        "expected_unit": spec.get("units"),
                        "observed_unit": eu_raw,
                        "message": f"Unsupported unit {eu_raw!r} for {vname} at {k!r} (policy expects {spec.get('units')!r})",
                    })

        # Determine Hs for negligible-Hs direction guard
        e_hs = er.get("hs")
        o_hs = or_.get("hs")
        hs_pair_valid = (
            e_hs is not None
            and o_hs is not None
            and not _is_nonfinite_or_sentinel(e_hs)
            and not _is_nonfinite_or_sentinel(o_hs)
        )
        max_hs = max(abs(float(e_hs)), abs(float(o_hs))) if hs_pair_valid else None

        # 4. Numerical residuals
        for vname, spec in var_specs.items():
            if vname in unit_failed_vars:
                continue
            if vname not in er and vname not in or_:
                continue
            ev = er.get(vname)
            ov = or_.get(vname)
            if ev is None and ov is None:
                continue
            if ev is None or ov is None:
                failures.append({
                    "reason": "missing_value",
                    "key": k,
                    "variable": vname,
                    "expected": ev,
                    "observed": ov,
                    "message": f"Missing value for {vname} at {k!r}: expected={ev}, observed={ov}",
                })
                continue
            if _is_nonfinite_or_sentinel(ev) or _is_nonfinite_or_sentinel(ov):
                failures.append({
                    "reason": "nonfinite_value",
                    "key": k,
                    "variable": vname,
                    "expected": None if (isinstance(ev, float) and not math.isfinite(ev)) else ev,
                    "observed": None if (isinstance(ov, float) and not math.isfinite(ov)) else ov,
                    "message": f"Non-finite or sentinel value for {vname} at {k!r}",
                })
                continue

            kind = spec.get("kind", "scalar")
            if kind == "circular_deg":
                if max_hs is not None and max_hs < neg_hs:
                    continue
                residual = angular_diff_deg(float(ev), float(ov))
                limit = float(spec["atol"])
                passed = residual <= limit + 1e-12
            else:
                passed, residual, limit = scalar_within_tolerance(
                    float(ev),
                    float(ov),
                    atol=float(spec["atol"]),
                    rtol=float(spec["rtol"]),
                )

            evaluated_quantities += 1
            vstat = per_variable.setdefault(
                vname,
                {"count": 0, "passed": 0, "failed": 0, "max_residual": 0.0, "max_limit": 0.0},
            )
            vstat["count"] += 1
            if residual > vstat["max_residual"]:
                vstat["max_residual"] = residual
            if limit > vstat["max_limit"]:
                vstat["max_limit"] = limit

            if passed:
                vstat["passed"] += 1
            else:
                vstat["failed"] += 1
                failures.append({
                    "reason": "tolerance_exceeded",
                    "key": k,
                    "variable": vname,
                    "expected": float(ev),
                    "observed": float(ov),
                    "residual": residual,
                    "limit": limit,
                    "atol": float(spec["atol"]),
                    "rtol": float(spec.get("rtol", 0.0)),
                    "units": spec.get("units"),
                    "message": (
                        f"{vname} at {k!r} exceeded tolerance: "
                        f"expected={float(ev):.6g}, observed={float(ov):.6g}, "
                        f"residual={residual:.6g} > limit={limit:.6g}"
                    ),
                })

    if not failures and evaluated_quantities == 0 and valid_dry_points == 0:
        failures.append({
            "reason": "no_comparable_quantities",
            "message": "Matched wet records contained zero comparable numerical quantities",
        })

    _incomplete_reasons = {
        "empty_records",
        "missing_key",
        "missing_value",
        "no_comparable_quantities",
        "missing_table",
        "empty_table",
    }
    if not failures:
        status = "PASS"
    elif all(f["reason"] in _incomplete_reasons for f in failures):
        status = "INCOMPLETE"
    else:
        status = "FAIL"

    return {
        "ok": len(failures) == 0,
        "status": status,
        "policy_version": policy.get("policy_version", POLICY_VERSION),
        "policy_digest": p_digest,
        "review_status": policy.get("review_status", "candidate"),
        "profile_compatibility": prof_check,
        "compared_keys": len(common_keys),
        "per_variable": per_variable,
        "failures": failures,
    }


def _parse_tab_header_units(
    tab_path: Path,
    *,
    period_name: str | None = None,
    dir_name: str | None = None,
) -> dict[str, str | None]:
    """Parse actual column-to-unit associations from a SWAN ``.tab`` header (R05-03).

    Handles bracketed blanks such as ``[ ]`` and SWAN aliases (``Hsig``,
    ``TPsmoo``, ``Dir``, ``Depth``). Never assumes metres when units are absent.
    """
    comment_lines: list[str] = []
    for raw in tab_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if s.startswith("%"):
            comment_lines.append(s.lstrip("%").strip())
        elif s:
            break

    col_names: list[str] = []
    unit_tokens: list[str] = []
    for i, ln in enumerate(comment_lines):
        brackets = _BRACKET_RE.findall(ln)
        if brackets and i > 0:
            prev_tokens = comment_lines[i - 1].split()
            if prev_tokens:
                col_names = prev_tokens
                unit_tokens = [b.strip() for b in brackets]
                break

    if not col_names or len(col_names) != len(unit_tokens):
        return {}

    period_aliases = _PERIOD_COL_ALIASES.get((period_name or "").upper(), set())
    dir_aliases = _DIR_COL_ALIASES.get((dir_name or "").upper(), set())

    units: dict[str, str | None] = {}
    for col, utok in zip(col_names, unit_tokens):
        cl = col.lower()
        val = utok if utok else None
        if cl in ("xp", "x", "lon", "longitude"):
            units["x"] = val
        elif cl in ("yp", "y", "lat", "latitude"):
            units["y"] = val
        elif cl in ("hsig", "hs"):
            units["hs"] = val
        elif cl in ("depth", "dep", "botlev"):
            units["depth"] = val
        elif period_aliases and cl in period_aliases:
            units["period"] = val
        elif dir_aliases and cl in dir_aliases:
            units["direction"] = val
        elif cl in _HEADER_COL_TO_VAR:
            vname = _HEADER_COL_TO_VAR[cl]
            units.setdefault(vname, val)

    return units


def _detect_coord_system(swn_path: Path) -> str:
    """Detect COORD CARTESIAN vs SPHERICAL from a .swn deck (default cartesian)."""
    for raw in swn_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("$", 1)[0].strip().upper()
        if line.startswith("COORD"):
            if "SPHE" in line:
                return "spherical"
            if "CART" in line:
                return "cartesian"
    return "cartesian"


def _inspect_run_dir(
    run_dir: str | Path,
    *,
    case_prefix: str = "",
    side: str = "run",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read a SWAN run directory without modifying it, returning (records, inventory_issues)."""
    from swanagent.summary import summarize
    from swancheck import parsers as P

    rdir = Path(run_dir)
    swn_files = sorted(rdir.glob("*.swn"))
    if not swn_files:
        raise FileNotFoundError(f"No .swn file found in {rdir}")
    swn_path = swn_files[0]
    swn = P.parse_swn(swn_path)
    coord_system = _detect_coord_system(swn_path)

    issues: list[dict[str, Any]] = []
    declared_point_tables = [
        t for t in swn.tables
        if t.fname and swn.points.get(t.sname, {}).get("type", "") == "POIN"
    ]
    tables = summarize(rdir, swn_path.name)
    by_file = {tbl.file: tbl for tbl in tables}

    for dt in declared_point_tables:
        tab_path = rdir / dt.fname
        if not tab_path.is_file():
            issues.append({
                "reason": "missing_table",
                "side": side,
                "case": case_prefix or rdir.name,
                "table": dt.fname,
                "message": f"Declared point table {dt.fname!r} is missing on {side} side ({case_prefix or rdir.name})",
            })
        else:
            tbl = by_file.get(dt.fname)
            if tbl is None or not tbl.rows:
                issues.append({
                    "reason": "empty_table",
                    "side": side,
                    "case": case_prefix or rdir.name,
                    "table": dt.fname,
                    "message": f"Declared point table {dt.fname!r} has zero usable rows on {side} side ({case_prefix or rdir.name})",
                })

    records: list[dict[str, Any]] = []
    for tbl in tables:
        tab_path = rdir / tbl.file
        parsed_units = _parse_tab_header_units(
            tab_path, period_name=tbl.period_name, dir_name=tbl.dir_name
        ) if tab_path.is_file() else {}
        for row in tbl.rows:
            key = f"{case_prefix}:{tbl.file}:{row.name}" if case_prefix else f"{tbl.file}:{row.name}"
            wet = row.hs is not None
            rec: dict[str, Any] = {
                "key": key,
                "table": tbl.file,
                "point": row.name,
                "coord_system": coord_system,
                "x": row.x,
                "y": row.y,
                "hs": row.hs,
                "period": row.period,
                "direction": row.direction,
                "wet": wet,
                "units": dict(parsed_units),
            }
            if row.extra and "DEP" in row.extra:
                rec["depth"] = row.extra["DEP"]
            records.append(rec)
    return records, issues


def read_run_tables(
    run_dir: str | Path,
    *,
    case_prefix: str = "",
    side: str = "run",
) -> dict[str, Any]:
    """Public validated SWAN point-table reader returning records, units, convention, and inventory issues."""
    from swancheck import parsers as P

    rdir = Path(run_dir)
    swn_files = sorted(rdir.glob("*.swn"))
    if not swn_files:
        raise FileNotFoundError(f"No .swn file found in {rdir}")
    swn_path = swn_files[0]
    swn = P.parse_swn(swn_path)
    declared = [
        t.fname for t in swn.tables
        if t.fname and swn.points.get(t.sname, {}).get("type", "") == "POIN"
    ]
    records, issues = _inspect_run_dir(rdir, case_prefix=case_prefix, side=side)
    return {
        "records": records,
        "issues": issues,
        "coord_system": _detect_coord_system(swn_path),
        "declared_tables": declared,
    }


def extract_run_records(run_dir: str | Path, *, case_prefix: str = "") -> list[dict[str, Any]]:
    """Extract normalized point records from a finished SWAN run directory (read-only)."""
    records, _ = _inspect_run_dir(run_dir, case_prefix=case_prefix)
    return records


def compare_tables(
    expected_dir: str | Path,
    observed_dir: str | Path,
    *,
    case_prefix: str = "",
    policy: Mapping[str, Any] = CANDIDATE_POLICY,
    expected_profile: Mapping[str, Any] | None = None,
    observed_profile: Mapping[str, Any] | None = None,
    allow_cross_profile: bool = False,
) -> dict[str, Any]:
    """Compare point tables from two finished SWAN run directories without modifying either."""
    exp_records, exp_issues = _inspect_run_dir(expected_dir, case_prefix=case_prefix, side="expected")
    obs_records, obs_issues = _inspect_run_dir(observed_dir, case_prefix=case_prefix, side="observed")
    res = compare_records(
        exp_records,
        obs_records,
        policy=policy,
        expected_profile=expected_profile,
        observed_profile=observed_profile,
        allow_cross_profile=allow_cross_profile,
        require_coordinates=True,
        require_units=True,
    )
    inv_issues = exp_issues + obs_issues
    if inv_issues and res["status"] != "INCOMPATIBLE_PROFILE":
        # Merge table-inventory diagnostics cleanly
        res["failures"] = inv_issues + [
            f for f in res["failures"] if f.get("reason") != "empty_records" or not inv_issues
        ]
        res["ok"] = False
        _incomplete_reasons = {
            "empty_records",
            "missing_key",
            "missing_value",
            "no_comparable_quantities",
            "missing_table",
            "empty_table",
        }
        res["status"] = "INCOMPLETE" if all(f["reason"] in _incomplete_reasons for f in res["failures"]) else "FAIL"

    res["expected_dir"] = str(Path(expected_dir).name)
    res["observed_dir"] = str(Path(observed_dir).name)
    return res


def format_comparison_report(result: Mapping[str, Any]) -> str:
    """Render a concise human-readable report for a comparison result."""
    prof = result.get("profile_compatibility") or {}
    lines = [
        f"Status: {result.get('status')} (ok={result.get('ok')})",
        f"Policy: {result.get('policy_version')} [{result.get('review_status', 'candidate')}] digest={str(result.get('policy_digest', ''))[:12]}",
        f"Profile: {prof.get('status', 'UNKNOWN')} ({prof.get('reason', '')})",
    ]
    per_var = result.get("per_variable") or {}
    if per_var:
        lines.append("Per-variable residuals:")
        for vname, st in sorted(per_var.items()):
            lines.append(
                f"  - {vname}: count={st['count']} passed={st['passed']} failed={st['failed']} "
                f"max_residual={st['max_residual']:.6g} (limit={st['max_limit']:.6g})"
            )
    failures = result.get("failures") or []
    if failures:
        lines.append(f"Failures ({len(failures)}):")
        for f in failures:
            lines.append(f"  - [{f.get('reason')}] {f.get('message', f)}")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: ``python -m swanagent.tolerances EXPECTED_DIR OBSERVED_DIR``."""
    ap = argparse.ArgumentParser(description="Compare two SWAN run directories under RUN-05 candidate tolerances.")
    ap.add_argument("expected_dir", help="Read-only baseline SWAN run directory")
    ap.add_argument("observed_dir", help="Observed SWAN run directory to check")
    ap.add_argument("--case-prefix", default="", help="Optional key prefix for reporting")
    ap.add_argument("--expected-profile", help="Path to expected solver profile JSON")
    ap.add_argument("--observed-profile", help="Path to observed solver profile JSON")
    ap.add_argument("--allow-cross-profile", action="store_true", help="Allow comparing across mismatched/missing profiles")
    ap.add_argument("--json-out", help="Write full machine-readable comparison JSON to this path")
    args = ap.parse_args(argv)

    exp_prof = json.loads(Path(args.expected_profile).read_text(encoding="utf-8")) if args.expected_profile else None
    obs_prof = json.loads(Path(args.observed_profile).read_text(encoding="utf-8")) if args.observed_profile else None

    res = compare_tables(
        args.expected_dir,
        args.observed_dir,
        case_prefix=args.case_prefix,
        expected_profile=exp_prof,
        observed_profile=obs_prof,
        allow_cross_profile=args.allow_cross_profile,
    )
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(format_comparison_report(res))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
