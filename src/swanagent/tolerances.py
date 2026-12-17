"""RUN-05: Justified numerical tolerances and reproducible output comparator.

Provides:
- ``CANDIDATE_POLICY``: candidate same-profile tolerance policy grounded in
  measured repeat SWAN 41.51AB trials (1 warm-up + 5 measured + 2 holdout) and
  SWAN ``.tab`` text output resolution. Explicitly marked ``review_status:
  "candidate"`` awaiting peer review and RUN-08 solver-identity integration.
- ``angular_diff_deg``: shortest circular arc difference in degrees in [0, 180].
- ``scalar_within_tolerance``: symmetric scalar rule
  ``|a - b| <= atol + rtol * max(|a|, |b|)``.
- ``check_profile_compatibility``: solver profile compatibility check (hook for
  RUN-08 solver identity; unknown or mismatched profiles fail by default).
- ``compare_records``: structural-first comparison (missing/duplicate keys,
  wet/dry mask, NaN/Inf/sentinel, unit mismatch, unambiguous key reordering
  without interpolation, negligible-Hs direction handling, and residual checks).
- ``compare_tables``: read-only comparison of two SWAN run directories (never
  mutates the baseline).
- ``policy_digest``, ``format_comparison_report``, and CLI (``python -m
  swanagent.tolerances``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

POLICY_VERSION = "0.3.0-candidate.1"
NEGLIGIBLE_HS_M = 0.01

# SWAN sentinel values commonly written to .tab files for dry/missing points
_SENTINEL_ABS = 999.0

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
    # Tiny float-representation slack (1e-15) only for exact decimal boundary like 1.001 - 1.0
    passed = residual <= limit + 1e-15 * max(1.0, abs(a), abs(b))
    return passed, residual, limit


def check_profile_compatibility(
    expected_profile: Mapping[str, Any] | None,
    observed_profile: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Verify solver execution profile compatibility (RUN-08 hook).

    Unknown/missing profiles or mismatched binary/parallelism profiles fail by
    default so cross-profile differences cannot silently pass under a
    same-profile policy.
    """
    if not expected_profile or not observed_profile:
        return {
            "compatible": False,
            "status": "UNKNOWN_PROFILE",
            "reason": "expected_profile and observed_profile are both required for profile verification",
            "mismatches": [],
        }

    mismatches: list[dict[str, Any]] = []
    for field in ("profile_id", "swan_exe_sha256", "omp_threads", "mpi"):
        ev = expected_profile.get(field)
        ov = observed_profile.get(field)
        if ev is not None or ov is not None:
            if ev != ov:
                mismatches.append({"field": field, "expected": ev, "observed": ov})

    if mismatches:
        return {
            "compatible": False,
            "status": "INCOMPATIBLE_PROFILE",
            "reason": "Solver profile differs between baseline and observed run",
            "mismatches": mismatches,
        }

    return {
        "compatible": True,
        "status": "EXACT_PROFILE",
        "reason": "Solver profiles match",
        "mismatches": [],
    }


def _is_nonfinite_or_sentinel(value: Any) -> bool:
    if value is None:
        return False
    try:
        v = float(value)
    except (TypeError, ValueError):
        return True
    if not math.isfinite(v):
        return True
    if abs(v) >= _SENTINEL_ABS and v in (-999.0, 999.0, -9999.0, 9999.0, -99.0):
        return True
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
) -> dict[str, Any]:
    """Compare expected vs observed point records with structural checks first.

    Never mutates ``expected`` or ``observed``.
    """
    p_digest = policy_digest(policy)
    prof_check = check_profile_compatibility(expected_profile, observed_profile)

    if not prof_check["compatible"] and not allow_cross_profile:
        status = "INCOMPATIBLE_PROFILE"
        return {
            "ok": False,
            "status": status,
            "policy_version": policy.get("policy_version", POLICY_VERSION),
            "policy_digest": p_digest,
            "review_status": policy.get("review_status", "candidate"),
            "profile_compatibility": prof_check,
            "compared_keys": 0,
            "per_variable": {},
            "failures": [
                {
                    "reason": "incompatible_profile",
                    "message": prof_check["reason"],
                    "mismatches": prof_check["mismatches"],
                }
            ],
        }

    exp_map, exp_errs = _index_records(expected, "expected")
    obs_map, obs_errs = _index_records(observed, "observed")

    failures: list[dict[str, Any]] = []
    failures.extend(exp_errs)
    failures.extend(obs_errs)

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

    per_variable: dict[str, dict[str, Any]] = {}
    common_keys = sorted(exp_keys & obs_keys)

    for k in common_keys:
        er = exp_map[k]
        or_ = obs_map[k]

        # Wet/dry mask check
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
                continue

        # Unit checks
        e_units = er.get("units") or {}
        o_units = or_.get("units") or {}
        unit_failed_vars: set[str] = set()
        for vname in var_specs:
            if vname in er or vname in or_:
                eu = e_units.get(vname)
                ou = o_units.get(vname)
                if eu is not None and ou is not None and eu != ou:
                    unit_failed_vars.add(vname)
                    failures.append({
                        "reason": "unit_mismatch",
                        "key": k,
                        "variable": vname,
                        "expected_unit": eu,
                        "observed_unit": ou,
                        "message": f"Unit mismatch for {vname} at {k!r}: expected {eu!r}, observed {ou!r}",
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
                    # Wave direction is physically undefined when Hs is negligible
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

    if not failures:
        status = "PASS"
    elif any(f["reason"] in ("missing_key", "missing_value") for f in failures) and not any(
        f["reason"] == "tolerance_exceeded" for f in failures
    ):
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


def extract_run_records(run_dir: str | Path, *, case_prefix: str = "") -> list[dict[str, Any]]:
    """Extract normalized point records from a finished SWAN run directory (read-only)."""
    from swanagent.summary import summarize

    rdir = Path(run_dir)
    swn_files = sorted(rdir.glob("*.swn"))
    if not swn_files:
        raise FileNotFoundError(f"No .swn file found in {rdir}")
    tables = summarize(rdir, swn_files[0].name)
    records: list[dict[str, Any]] = []
    for tbl in tables:
        for row in tbl.rows:
            key = f"{case_prefix}:{tbl.file}:{row.name}" if case_prefix else f"{tbl.file}:{row.name}"
            wet = row.hs is not None
            rec: dict[str, Any] = {
                "key": key,
                "table": tbl.file,
                "point": row.name,
                "x": row.x,
                "y": row.y,
                "hs": row.hs,
                "period": row.period,
                "direction": row.direction,
                "wet": wet,
                "units": {"hs": "m", "period": "s", "direction": "deg", "depth": "m"},
            }
            if row.extra and "DEP" in row.extra:
                rec["depth"] = row.extra["DEP"]
            records.append(rec)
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
    exp_records = extract_run_records(expected_dir, case_prefix=case_prefix)
    obs_records = extract_run_records(observed_dir, case_prefix=case_prefix)
    res = compare_records(
        exp_records,
        obs_records,
        policy=policy,
        expected_profile=expected_profile,
        observed_profile=observed_profile,
        allow_cross_profile=allow_cross_profile,
    )
    res["expected_dir"] = str(Path(expected_dir).name)
    res["observed_dir"] = str(Path(observed_dir).name)
    return res


def format_comparison_report(result: Mapping[str, Any]) -> str:
    """Render a concise human-readable report for a comparison result."""
    lines = [
        f"Status: {result.get('status')} (ok={result.get('ok')})",
        f"Policy: {result.get('policy_version')} [{result.get('review_status', 'candidate')}] digest={str(result.get('policy_digest', ''))[:12]}",
        f"Profile: {result.get('profile_compatibility', {}).get('status', 'UNKNOWN')}",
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
