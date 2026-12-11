"""Lightweight standards-traceability metadata attached to workflow JSON outputs."""
from __future__ import annotations


def standards_meta(
    *,
    workflow: str,
    standards: list[str],
    datum: str | None = None,
    iec_class: str | None = None,
    guessed_inputs: list[str] | None = None,
    not_assessed: list[str] | None = None,
    caveats: list[str] | None = None,
) -> dict:
    """Build a uniform ``standards_meta`` block for ``swan-site-report`` traceability."""
    meta = {
        "workflow": workflow,
        "standards": list(standards),
        "datum": datum or "unspecified",
        "guessed_inputs": sorted({str(x) for x in (guessed_inputs or []) if x}),
        "not_assessed": sorted({str(x) for x in (not_assessed or []) if x}),
        "caveats": [str(x) for x in (caveats or []) if x],
    }
    if iec_class is not None:
        meta["iec_class"] = iec_class
    return meta
