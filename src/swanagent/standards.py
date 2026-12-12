"""Lightweight standards-traceability metadata attached to workflow JSON outputs.

Every workflow JSON carries a ``standards_meta`` block. Three of its lists disclose where a
result does not rest on measured or user-given data (see "Guesses, defaults and
extrapolation" in ``docs/kb/guides/conventions.md``); they are always present, and an empty
list means the workflow checked and found nothing to declare:

* ``guessed_inputs``: inputs nobody measured (estimated geometry, grain size, limits marked
  as examples...), whether the user or the code supplied them;
* ``defaulted_inputs``: inputs the request left out, so the code used its default;
* ``extrapolated``: results outside the range the method was fitted or tested on (return
  periods beyond ~3x the record, EurOtop factors outside their tested range...).

Reports must carry every item of these lists into the text that cites the file
(``swanagent.numcheck`` checks this).
"""
from __future__ import annotations

DISCLOSURE_KEYS = ("guessed_inputs", "defaulted_inputs", "extrapolated")
# words in extreme-value notes (swanagent.extremes) that mark a result as an extrapolation
# or as poorly constrained
EV_FLAG_WORDS = ("extrapolated", "not reliable", "poorly constrained")


def standards_meta(
    *,
    workflow: str,
    standards: list[str],
    datum: str | None = None,
    iec_class: str | None = None,
    guessed_inputs: list[str] | None = None,
    defaulted_inputs: list[str] | None = None,
    extrapolated: list[str] | None = None,
    not_assessed: list[str] | None = None,
    caveats: list[str] | None = None,
) -> dict:
    """Build a uniform ``standards_meta`` block for ``swan-site-report`` traceability."""
    meta = {
        "workflow": workflow,
        "standards": list(standards),
        "datum": datum or "unspecified",
        "guessed_inputs": sorted({str(x) for x in (guessed_inputs or []) if x}),
        "defaulted_inputs": sorted({str(x) for x in (defaulted_inputs or []) if x}),
        "extrapolated": list(dict.fromkeys(str(x) for x in (extrapolated or []) if x)),
        "not_assessed": sorted({str(x) for x in (not_assessed or []) if x}),
        "caveats": [str(x) for x in (caveats or []) if x],
    }
    if iec_class is not None:
        meta["iec_class"] = iec_class
    return meta


def ev_flags(results: dict, prefix: str = "") -> list[str]:
    """Extreme-value notes that flag extrapolation or weak fits, as ``extrapolated`` items.

    ``results`` maps a label (``"gev"``, ``"PRATU_PORT gpd"``...) to an
    ``extremes.EVResult`` or its ``to_dict()``.
    """
    out = []
    for label, r in results.items():
        notes = r.get("notes", []) if isinstance(r, dict) else getattr(r, "notes", [])
        for n in notes or []:
            if any(w in n for w in EV_FLAG_WORDS):
                out.append(f"{prefix}{label}: {n}".strip())
    return out


def missing_disclosure(meta: dict) -> list[str]:
    """Disclosure keys a ``standards_meta`` block lacks (empty when it follows the rule)."""
    return [k for k in DISCLOSURE_KEYS if not isinstance(meta.get(k), list)]
