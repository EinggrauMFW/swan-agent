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


# SWAN 41.51 defaults the request builder leaves in place unless the request sets them
SWAN_FRICTION_DEFAULT = ("bottom friction: SWAN default JONSWAP 0.038 m2/s3 (a sandy-shelf swell value, "
                         "not calibrated for this site)")
SWAN_BREAKING_DEFAULT = ("depth-induced breaking: SWAN default Battjes-Janssen, alpha 1, constant "
                         "gamma 0.73 (not calibrated for this site)")
SWAN_DATUM_DEFAULT = ("vertical datum: not stated (request key datum); depths and water levels are taken "
                      "as relative to the same MSL")
ROCKY_CAVEAT = ("On rocky, coral-reef or volcanic coasts the bed is much rougher than the default friction "
                "assumes and breaking on steep reef faces differs from a sandy beach: there, friction, breaking "
                "and vertical-datum errors can be as large as bathymetry errors (docs/kb/guides/project-context.md)")


def swan_run_meta(spec: dict, request: dict | None = None) -> dict:
    """``standards_meta`` of one SWAN run built from a request: which physics settings are
    SWAN defaults rather than site values (bottom friction, breaking), and the vertical datum.

    ``spec`` is the run's swangen spec (``physics`` and ``inputs``), ``request`` the top-level
    request (its optional ``datum`` names the vertical datum of depths and levels)."""
    request = request or {}
    ph = spec.get("physics") if isinstance(spec.get("physics"), dict) else {}
    defaulted, caveats = [], []
    friction_grid = any(isinstance(i, dict) and str(i.get("quantity", "")).lower().startswith("fric")
                        for i in spec.get("inputs") or [])
    fr = ph.get("friction")
    if fr and not friction_grid:
        frd = fr if isinstance(fr, dict) else {}
        if not frd.get("type") or (str(frd.get("type")).upper() == "JONSWAP" and "cfjon" not in frd):
            defaulted.append(SWAN_FRICTION_DEFAULT)
    br = ph.get("breaking")
    if br and not (isinstance(br, dict) and ("alpha" in br or "gamma" in br)):
        defaulted.append(SWAN_BREAKING_DEFAULT)
    datum = request.get("datum")
    if not datum:
        defaulted.append(SWAN_DATUM_DEFAULT)
    if defaulted:
        caveats.append(ROCKY_CAVEAT)
    return standards_meta(workflow="swan_run", standards=[], datum=str(datum) if datum else None,
                          defaulted_inputs=defaulted, caveats=caveats)
