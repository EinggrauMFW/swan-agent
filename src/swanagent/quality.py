"""Split quality record for SWAN runs and reports (RUN-03).

Keeps the legacy ``status`` (``PASS`` / ``WARN`` / ``FAIL``) while reporting six separate
quality dimensions so a synthetic calculation success is never conflated with field
validation or engineering qualification:

* ``execution``: did SWAN finish normally, with no error recorded by the runner?
* ``numerical_checks``: solver/grid/spectral checks (``input``, ``norm_end``, ``prt*``,
  ``accuracy``, ``output``, ``consistency``, ``resolution``, ``nest_boundary``, ``nan_output``,
  ``checker``).
* ``physical_plausibility``: coastal/physical checks (``near_dry``, ``surf_dissipation``,
  ``points``, ``obstacle``, ``setup``, ``analytic``, ``reference``, ``no_waves``).
* ``input_quality``: whether inputs rest on defaults, guesses, extrapolations, omitted or
  conflicting vertical datums (consuming structured ``datum_alignment`` as well as legacy
  ``provenance`` datum labels), or unresolved manifest entries.
* ``observational_validation``: ``NOT_PERFORMED`` unless compared against independent field
  observations (``measured``, ``insitu``, ``altimetry``, or an explicit validation dict).
* ``engineering_qualification``: ``NOT_ESTABLISHED`` unless explicitly established by
  engineering review.

Unknown check families
----------------------
If a check name's family (the token before the first ``:``) is not in the audited numerical,
physical, or observational sets, a ``WARN`` or ``FAIL`` is propagated conservatively to both
``numerical_checks`` and ``physical_plausibility`` so a new check family can never silently
imply physical success; an unknown ``PASS`` does not synthesize a physical ``PASS``.
Skipped-only checks (``SKIP``) do not count as performed (``NOT_PERFORMED``).

Stored-quality precedence (``quality_from_outcome_file``)
---------------------------------------------------------
When ``quality_from_outcome_file()`` is given fresh ``manifest``, ``validation``, or
``standards_meta`` evidence, or when the stored ``quality`` record lacks any dimension or
contradicts the file's own recomputed ``input_quality`` / ``numerical_checks`` /
``physical_plausibility``, the quality record is recomputed from current evidence rather than
reusing a stale stored dict.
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

NUMERICAL_FAMILIES = frozenset({
    "input",
    "norm_end",
    "prt",
    "prt_errors",
    "prt_warnings",
    "prt_stop",
    "prt_nan",
    "errors",
    "warnings",
    "accuracy",
    "output",
    "consistency",
    "resolution",
    "nest_boundary",
    "nan_output",
    "checker",
    "courant",
    "iterations",
    "time_steps",
    "stationary",
    "spectrum",
    "spc",
    "fhigh",
})

PHYSICAL_FAMILIES = frozenset({
    "near_dry",
    "surf_dissipation",
    "points",
    "obstacle",
    "setup",
    "analytic",
    "reference",
    "no_waves",
    "surf_zone",
    "point_state",
    "hs_d",
    "dissurf",
    "qb",
    "pumping",
    "drying",
    "depth_limit",
    "bounds",
    "conservation",
})

OBSERVATIONAL_FAMILIES = frozenset({
    "measured",
    "insitu",
    "altimetry",
})

_UNSPECIFIED_DATUMS = {"", "unspecified", "unknown", "none"}


def _as_dict(outcome_or_dict) -> dict:
    if isinstance(outcome_or_dict, dict):
        return outcome_or_dict
    if hasattr(outcome_or_dict, "to_dict"):
        return outcome_or_dict.to_dict()
    return dict(getattr(outcome_or_dict, "__dict__", {}))


def _worst_status(statuses: list[str]) -> str:
    # SKIP is ignored: skipped-only checks yield NOT_PERFORMED
    performed = [str(s).upper() for s in statuses if str(s).upper() in ("PASS", "WARN", "FAIL")]
    if not performed:
        return "NOT_PERFORMED"
    if "FAIL" in performed:
        return "FAIL"
    if "WARN" in performed:
        return "WARN"
    return "PASS"


def check_family(name: str) -> str:
    """Return the normalized check family (the prefix before the first ``:``)."""
    return str(name or "").strip().lower().split(":", 1)[0]


def classify_check(name: str) -> str:
    """Classify a check name into ``'numerical'``, ``'physical'``, ``'observational'``, or ``'unknown'``."""
    fam = check_family(name)
    if fam in OBSERVATIONAL_FAMILIES:
        return "observational"
    if fam in PHYSICAL_FAMILIES:
        return "physical"
    if fam in NUMERICAL_FAMILIES:
        return "numerical"
    return "unknown"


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


def _has_legacy_datum_conflict(standards_meta: dict) -> bool:
    """Detect conflicting vertical datum labels directly from provenance when datum_alignment is absent."""
    prov = standards_meta.get("provenance")
    if not isinstance(prov, dict):
        return False
    labels: set[str] = set()
    for key, entry in prov.items():
        if key != "datum" and not str(key).endswith("_datum"):
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("source") == "unknown":
            return True
        val = entry.get("value")
        if val is None or str(val).strip().lower() in _UNSPECIFIED_DATUMS:
            return True
        labels.add(str(val).strip().lower())
    return len(labels) > 1


def _input_quality(standards_meta: dict | None, manifest: dict | None) -> str:
    if isinstance(manifest, dict):
        if manifest.get("unresolved_inputs") or manifest.get("missing_inputs") or manifest.get("mismatched_inputs"):
            return "REVIEW_REQUIRED"
    if not isinstance(standards_meta, dict):
        return "UNKNOWN"
    for key in ("guessed_inputs", "defaulted_inputs", "extrapolated"):
        if standards_meta.get(key):
            return "REVIEW_REQUIRED"
    # Consume structured datum_alignment from RUN-09 without parsing prose
    da = standards_meta.get("datum_alignment")
    if isinstance(da, dict):
        if da.get("status") == "unresolved":
            return "REVIEW_REQUIRED"
        if da.get("missing_components"):
            return "REVIEW_REQUIRED"
        for c in da.get("conflicts") or []:
            if isinstance(c, dict) and not c.get("resolved", False):
                return "REVIEW_REQUIRED"
    else:
        # Backward-compatible guard for metadata lacking datum_alignment
        if _has_legacy_datum_conflict(standards_meta):
            return "REVIEW_REQUIRED"
    datum = standards_meta.get("datum")
    if datum is None or str(datum).strip().lower() in _UNSPECIFIED_DATUMS:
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
    obs_statuses = []
    for c in checks:
        if classify_check(c.get("name", "")) == "observational":
            st = str(c.get("status") or "").upper()
            if st in ("PASS", "WARN", "FAIL"):
                obs_statuses.append(st)
    if obs_statuses:
        return _worst_status(obs_statuses)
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
    if error or not run.get("completed") or run.get("ok") is False or (stage is not None and stage not in ("done", "check", "summary")):
        execution = "FAIL"
    else:
        execution = "PASS"

    # 2 & 3. Numerical vs physical checks (audited family routing)
    num_statuses: list[str] = []
    phys_statuses: list[str] = []
    for c in checks:
        st = str(c.get("status") or "").upper()
        if st not in ("PASS", "WARN", "FAIL"):
            continue
        cat = classify_check(c.get("name", ""))
        if cat == "physical":
            phys_statuses.append(st)
        elif cat == "numerical":
            num_statuses.append(st)
        elif cat == "unknown":
            # Unknown WARN/FAIL conservatively flags both dimensions so it never implies physical PASS
            if st in ("WARN", "FAIL"):
                num_statuses.append(st)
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


def quality_from_outcome_file(
    path: str | Path,
    *,
    manifest: dict | None = None,
    validation: dict | None = None,
    standards_meta: dict | None = None,
) -> dict:
    """Read an ``outcome.json`` (v0.3+ or legacy v0.2.x) and return ``{status, quality}``.

    Precedence rule: if fresh ``manifest``, ``validation``, or ``standards_meta`` evidence is
    supplied, or if the stored ``quality`` record is incomplete or disagrees with recomputed
    dimensions from the file's own checks/metadata, the quality record is recomputed rather
    than returning a stale stored value.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if standards_meta is not None:
        data = {**data, "standards_meta": standards_meta}
    st = legacy_status(data)
    stored = data.get("quality")
    recomputed = build_quality_record(data, manifest=manifest, validation=validation)
    if (
        manifest is not None
        or validation is not None
        or standards_meta is not None
        or not isinstance(stored, dict)
        or not all(k in stored for k in QUALITY_DIMENSIONS)
        or any(stored.get(k) != recomputed.get(k) for k in ("execution", "numerical_checks", "physical_plausibility", "input_quality"))
    ):
        q = recomputed
    else:
        q = stored
    return {"status": st, "quality": q}
