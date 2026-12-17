"""Split quality record for SWAN runs and reports (RUN-03).

Keeps the legacy ``status`` (``PASS`` / ``WARN`` / ``FAIL``) while reporting six separate
quality dimensions so a synthetic calculation success is never conflated with field
validation or engineering qualification:

* ``execution``: did SWAN finish normally without fatal errors?
* ``numerical_checks``: convergence, iterations, Courant, frequency tail, nest boundary, NaNs.
* ``physical_plausibility``: near-dry Hs/d, DISSURF, surf-zone pumping, obstacles, setup, analytic checks.
* ``input_quality``: whether inputs rest on defaults, guesses, extrapolations, omitted datums, or unresolved manifest entries.
* ``observational_validation``: ``NOT_PERFORMED`` unless compared against independent field observations (buoy/altimetry/gauge).
* ``engineering_qualification``: ``NOT_ESTABLISHED`` unless explicitly established by engineering review.
"""
from __future__ import annotations

import json
from pathlib import Path

QUALITY_DIMENSIONS = (
    "execution",
    "numerical_checks",
    "physical_plausibility",
    "input_quality",
    "observational_validation",
    "engineering_qualification",
)

_NUMERICAL_PREFIXES = (
    "norm_end",
    "errors",
    "warnings",
    "accuracy",
    "iterations",
    "courant",
    "resolution",
    "nest_boundary",
    "time_steps",
    "stationary",
    "nan_output",
    "checker",
    "spectrum",
    "spc",
    "fhigh",
)

_PHYSICAL_PREFIXES = (
    "near_dry",
    "surf_zone",
    "point_state",
    "hs_d",
    "dissurf",
    "qb",
    "pumping",
    "drying",
    "depth_limit",
    "obstacle",
    "setup",
    "analytic",
    "reference",
    "bounds",
    "conservation",
    "no_waves",
)


def _as_dict(outcome_or_dict) -> dict:
    if isinstance(outcome_or_dict, dict):
        return outcome_or_dict
    if hasattr(outcome_or_dict, "to_dict"):
        return outcome_or_dict.to_dict()
    return dict(getattr(outcome_or_dict, "__dict__", {}))


def _worst_status(statuses: list[str]) -> str:
    if not statuses:
        return "NOT_PERFORMED"
    up = [str(s).upper() for s in statuses]
    if "FAIL" in up:
        return "FAIL"
    if "WARN" in up:
        return "WARN"
    if "PASS" in up:
        return "PASS"
    return "NOT_PERFORMED"


def _classify_check(name: str) -> str:
    low = str(name or "").strip().lower()
    head = low.split(":", 1)[0]
    if any(low.startswith(p) or head == p for p in _PHYSICAL_PREFIXES):
        return "physical"
    if any(low.startswith(p) or head == p for p in _NUMERICAL_PREFIXES):
        return "numerical"
    # Default unknown checks to numerical so nothing is silently dropped
    return "numerical"


def legacy_status(outcome_or_dict) -> str:
    """Return the legacy single-string run status (PASS | WARN | FAIL)."""
    d = _as_dict(outcome_or_dict)
    st = d.get("status")
    if st in ("PASS", "WARN", "FAIL"):
        return st
    if d.get("error") or d.get("check_status") == "FAIL":
        return "FAIL"
    if d.get("check_status") == "WARN" or not d.get("summary"):
        return "WARN"
    return "PASS"


def _input_quality(standards_meta: dict | None, manifest: dict | None) -> str:
    if isinstance(manifest, dict):
        if manifest.get("unresolved_inputs") or manifest.get("missing_inputs") or manifest.get("mismatched_inputs"):
            return "REVIEW_REQUIRED"
    if not isinstance(standards_meta, dict):
        return "UNKNOWN"
    for key in ("guessed_inputs", "defaulted_inputs", "extrapolated"):
        if standards_meta.get(key):
            return "REVIEW_REQUIRED"
    datum = standards_meta.get("datum")
    if datum is None or str(datum).strip().lower() in ("", "unspecified", "unknown"):
        return "REVIEW_REQUIRED"
    prov = standards_meta.get("provenance")
    if isinstance(prov, dict):
        for entry in prov.values():
            if isinstance(entry, dict) and entry.get("source") in ("default", "unknown"):
                return "REVIEW_REQUIRED"
    return "PASS"


def _observational_validation(validation: dict | None, checks: list[dict]) -> str:
    if isinstance(validation, dict):
        n = validation.get("n") or validation.get("n_points") or validation.get("count") or 0
        if isinstance(n, (int, float)) and n > 0:
            return "PERFORMED"
    for c in checks:
        name = str(c.get("name") or "").lower()
        if name.startswith("measured") or name.startswith("insitu") or name.startswith("altimetry"):
            st = str(c.get("status") or "").upper()
            if st in ("PASS", "WARN", "FAIL"):
                return st
    return "NOT_PERFORMED"


def build_quality_record(
    outcome_or_dict,
    *,
    manifest: dict | None = None,
    validation: dict | None = None,
    qualification: str | None = None,
) -> dict[str, str]:
    """Build the six-dimension split quality record from a run outcome (or legacy dict).

    Synthetic benchmark passes still report ``observational_validation: "NOT_PERFORMED"``
    and ``engineering_qualification: "NOT_ESTABLISHED"``.
    """
    d = _as_dict(outcome_or_dict)
    run = d.get("run") if isinstance(d.get("run"), dict) else {}
    error = d.get("error")
    stage = d.get("stage")
    checks = [c for c in (d.get("checks") or []) if isinstance(c, dict)]

    # 1. Execution
    if error or not run.get("completed") or (stage is not None and stage not in ("done", "check", "summary")):
        execution = "FAIL"
    else:
        execution = "PASS"

    # 2 & 3. Numerical vs physical checks
    num_statuses: list[str] = []
    phys_statuses: list[str] = []
    for c in checks:
        st = c.get("status")
        if not st:
            continue
        cat = _classify_check(c.get("name", ""))
        if cat == "physical":
            phys_statuses.append(st)
        else:
            num_statuses.append(st)

    numerical_checks = _worst_status(num_statuses)
    physical_plausibility = _worst_status(phys_statuses)

    # 4. Input quality
    input_quality = _input_quality(d.get("standards_meta"), manifest)

    # 5. Observational validation
    obs_val = _observational_validation(validation, checks)

    # 6. Engineering qualification (never automatically established)
    eng_qual = str(qualification) if qualification else "NOT_ESTABLISHED"

    return {
        "execution": execution,
        "numerical_checks": numerical_checks,
        "physical_plausibility": physical_plausibility,
        "input_quality": input_quality,
        "observational_validation": obs_val,
        "engineering_qualification": eng_qual,
    }


def format_quality_summary(quality: dict[str, str], *, status: str | None = None) -> str:
    """Format the split quality record as human- and AI-readable text lines."""
    lines: list[str] = []
    if status:
        lines.append(f"  legacy_status: {status}")
    for dim in QUALITY_DIMENSIONS:
        lines.append(f"  {dim}: {quality.get(dim, 'UNKNOWN')}")
    return "\n".join(lines)


def quality_from_outcome_file(path: str | Path, *, manifest: dict | None = None,
                              validation: dict | None = None) -> dict:
    """Read an ``outcome.json`` (v0.3+ or legacy v0.2.x) and return ``{status, quality}``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    st = legacy_status(data)
    q = data.get("quality")
    if not isinstance(q, dict) or not all(k in q for k in QUALITY_DIMENSIONS):
        q = build_quality_record(data, manifest=manifest, validation=validation)
    return {"status": st, "quality": q}
