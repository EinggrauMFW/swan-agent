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

import math

DISCLOSURE_KEYS = ("guessed_inputs", "defaulted_inputs", "extrapolated")
PROVENANCE_SOURCES = ("user", "provider", "default", "unknown")
_UNSPECIFIED_DATUMS = {"", "unspecified", "unknown", "none"}
# words in extreme-value notes (swanagent.extremes) that mark a result as an extrapolation
# or as poorly constrained
EV_FLAG_WORDS = ("extrapolated", "not reliable", "poorly constrained")

_PROVIDER_BATHY = {"gebco", "gmrt", "batnas", "emodnet", "etopo", "srtm", "copernicus", "ncei"}
_PROVIDER_FORCING = {"era5", "era5_spectra", "ww3", "cfsr", "cmems", "gtsm", "tpxo", "fes", "stofs", "noaa"}


_LOCAL_FORMAT_KEYS = ("esri", "geotiff", "netcdf", "bot", "tpar", "spectrum")
_GENERIC_FILE_KEYS = ("file", "path", "files")


def _parse_strict_bool(val: object, field_name: str) -> bool:
    """Strictly validate boolean flags: only ``True``, ``False``, or ``None`` (as ``False``).

    Rejects strings (e.g. ``"false"``, ``"0"``, ``"no"``) and integers so invalid inputs can
    never silently coerce to ``True``.
    """
    if val is None:
        return False
    if isinstance(val, bool):
        return val
    raise ValueError(f"{field_name} must be a boolean (True/False) or None, got {type(val).__name__}: {val!r}")


def provenance_entry(
    source: str,
    *,
    value: object = None,
    detail: str | None = None,
    verified: bool | None = False,
    **extra,
) -> dict:
    """Build one validated structured-provenance entry.

    ``source`` must be one of ``PROVENANCE_SOURCES``:
    ``"user"`` (user-supplied), ``"provider"`` (provider-derived),
    ``"default"`` (code/SWAN default), or ``"unknown"`` (omitted/unestablished).
    """
    src = str(source).strip().lower()
    if src not in PROVENANCE_SOURCES:
        raise ValueError(f"provenance source must be one of {PROVENANCE_SOURCES}, got {source!r}")
    out = {
        "source": src,
        "value": value,
        "detail": str(detail) if detail else None,
        "verified": _parse_strict_bool(verified, "verified"),
    }
    for k, v in extra.items():
        if v is not None:
            out[str(k)] = v
    return out


def _normalize_provenance_entry(entry: dict) -> dict:
    if not isinstance(entry, dict) or "source" not in entry:
        raise ValueError(f"provenance entry must be a dict with 'source', got {entry!r}")
    extra = {k: v for k, v in entry.items() if k not in ("source", "value", "detail", "verified")}
    return provenance_entry(
        entry["source"],
        value=entry.get("value"),
        detail=entry.get("detail"),
        verified=_parse_strict_bool(entry.get("verified", False), "verified"),
        **extra,
    )


def _is_omitted_datum(datum: str | None) -> bool:
    if datum is None:
        return True
    return str(datum).strip().lower() in _UNSPECIFIED_DATUMS


def summarize_provenance(meta: dict) -> dict[str, list[str]]:
    """Group ``standards_meta['provenance']`` parameter names by canonical source."""
    prov = (meta or {}).get("provenance")
    out: dict[str, list[str]] = {s: [] for s in PROVENANCE_SOURCES}
    if not isinstance(prov, dict):
        return out
    for name, entry in prov.items():
        if isinstance(entry, dict) and entry.get("source") in out:
            out[entry["source"]].append(str(name))
    for s in out:
        out[s].sort()
    return out


SUPPORTED_DATUM_UNITS = frozenset({"m"})
SUPPORTED_DATUM_DIRECTIONS = frozenset({"add_to_source"})


def _is_finite_offset(val: object) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val))


def _clean_conv_token(val: object, field_name: str) -> str | None:
    """Validate a conversion convention token (units or direction): str or None only."""
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError(f"datum conversion {field_name} must be a string or None, got {type(val).__name__}")
    cleaned = val.strip().lower()
    return cleaned or None


def _normalize_conversion(conv: dict) -> dict:
    if not isinstance(conv, dict):
        raise ValueError(f"datum conversion must be a dict, got {type(conv).__name__}")
    off = conv.get("offset")
    return {
        "from_datum": str(conv.get("from_datum") or "").strip(),
        "to_datum": str(conv.get("to_datum") or "").strip(),
        "method": str(conv.get("method") or "").strip() or None,
        "offset": float(off) if _is_finite_offset(off) else None,
        "units": _clean_conv_token(conv.get("units"), "units"),
        "direction": _clean_conv_token(conv.get("direction"), "direction"),
        "evidence": str(conv.get("evidence") or "").strip() or None,
        "applied": _parse_strict_bool(conv.get("applied", False), "applied"),
    }


def _conversion_resolves_pair(
    a: str,
    b: str,
    conversions: list[dict],
    *,
    target_datum: str | None = None,
) -> tuple[bool, str]:
    """Check whether applied conversion evidence resolves a conflict between ``a`` and ``b``.

    Supported convention: ``units == "m"`` and ``direction == "add_to_source"`` (meaning
    ``target_value = source_value + signed_offset``). When a top-level ``target_datum`` is
    present and matches one side of the conflict, conversion must explicitly map from the
    conflicting component datum (``from_datum``) to ``target_datum`` (``to_datum``); reversed
    evidence is not silently sign-flipped.
    """
    al, bl = a.strip().lower(), b.strip().lower()
    pair = {al, bl}
    tl = target_datum.strip().lower() if target_datum else None
    reason = "conflicting vertical references without applied conversion evidence"
    for c in conversions:
        fa = str(c.get("from_datum") or "").strip().lower()
        tb = str(c.get("to_datum") or "").strip().lower()
        if not (fa and tb and fa != tb and {fa, tb} == pair):
            continue
        if c.get("applied") is not True:
            reason = "datum conversion evidence is not marked applied=True"
            continue
        if not c.get("evidence"):
            reason = "datum conversion is missing evidence reference"
            continue
        if not _is_finite_offset(c.get("offset")):
            reason = "datum conversion requires a finite numeric offset"
            continue
        if c.get("units") not in SUPPORTED_DATUM_UNITS:
            reason = f"unsupported datum conversion units {c.get('units')!r} (supported: {sorted(SUPPORTED_DATUM_UNITS)})"
            continue
        if c.get("direction") not in SUPPORTED_DATUM_DIRECTIONS:
            reason = (
                f"unsupported datum conversion direction {c.get('direction')!r} "
                f"(supported: {sorted(SUPPORTED_DATUM_DIRECTIONS)})"
            )
            continue
        if tl and tl in pair:
            other = bl if tl == al else al
            if fa != other or tb != tl:
                reason = (
                    f"conversion direction {c.get('from_datum')}->{c.get('to_datum')} does not convert "
                    f"component datum into target datum {target_datum!r}"
                )
                continue
        return True, "resolved by applied datum conversion"
    return False, reason


def _build_datum_alignment(
    datum_str: str,
    prov: dict[str, dict],
    datums: dict[str, dict] | None,
    datum_conversions: list[dict] | None,
) -> dict:
    """Build machine-readable vertical datum alignment record shared with RUN-03."""
    conversions = [_normalize_conversion(c) for c in (datum_conversions or [])]
    refs: dict[str, dict] = {}
    if datum_str != "n/a" and "datum" in prov:
        d = prov["datum"]
        refs["datum"] = {
            "value": d.get("value"),
            "source": d.get("source"),
            "verified": bool(d.get("verified", False)),
        }
    for k, v in (datums or {}).items():
        comp = str(k)[:-6] if str(k).endswith("_datum") else str(k)
        key = str(k) if str(k).endswith("_datum") else f"{k}_datum"
        d = prov[key]
        refs[comp] = {
            "value": d.get("value"),
            "source": d.get("source"),
            "verified": bool(d.get("verified", False)),
        }

    if not refs:
        return {
            "status": "not_applicable",
            "all_verified": False,
            "references": {},
            "conflicts": [],
            "conversions": conversions,
            "missing_components": [],
        }

    missing: list[str] = []
    present: list[tuple[str, str]] = []
    for comp, info in refs.items():
        if info["source"] == "unknown" or _is_omitted_datum(info["value"]):
            missing.append(comp)
        else:
            present.append((comp, str(info["value"]).strip()))

    # Group by normalized label so every distinct label pair is checked
    by_label: dict[str, tuple[str, list[str]]] = {}
    for comp, val in present:
        norm = val.lower()
        if norm not in by_label:
            by_label[norm] = (val, [comp])
        else:
            by_label[norm][1].append(comp)

    target_datum = None
    if "datum" in refs and not _is_omitted_datum(refs["datum"].get("value")):
        target_datum = str(refs["datum"]["value"]).strip()

    conflicts: list[dict] = []
    keys = list(by_label.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            la, comps_a = by_label[keys[i]]
            lb, comps_b = by_label[keys[j]]
            resolved, reason = _conversion_resolves_pair(la, lb, conversions, target_datum=target_datum)
            conflicts.append(
                {
                    "components": comps_a + comps_b,
                    "labels": [la, lb],
                    "resolved": resolved,
                    "reason": reason,
                }
            )

    unresolved_conflicts = [c for c in conflicts if not c["resolved"]]
    status = "unresolved" if (missing or unresolved_conflicts) else "aligned"
    all_verified = (
        status == "aligned"
        and bool(refs)
        and all(bool(info["verified"]) for info in refs.values())
    )
    return {
        "status": status,
        "all_verified": all_verified,
        "references": refs,
        "conflicts": conflicts,
        "conversions": conversions,
        "missing_components": missing,
    }


def standards_meta(
    *,
    workflow: str,
    standards: list[str],
    datum: str | None = None,
    datum_source: str | None = None,
    datum_verified: bool = False,
    datums: dict[str, dict] | None = None,
    datum_conversions: list[dict] | None = None,
    provenance: dict[str, dict] | None = None,
    iec_class: str | None = None,
    guessed_inputs: list[str] | None = None,
    defaulted_inputs: list[str] | None = None,
    extrapolated: list[str] | None = None,
    not_assessed: list[str] | None = None,
    caveats: list[str] | None = None,
) -> dict:
    """Build a uniform ``standards_meta`` block for ``swan-site-report`` traceability."""
    prov: dict[str, dict] = {}
    for k, v in (provenance or {}).items():
        prov[str(k)] = _normalize_provenance_entry(v)

    caveat_list = [str(x) for x in (caveats or []) if x]

    datum_verified_bool = _parse_strict_bool(datum_verified, "datum_verified")
    if _is_omitted_datum(datum):
        datum_str = "unspecified"
        prov.setdefault(
            "datum",
            provenance_entry(
                "unknown",
                value=None,
                detail="vertical datum not stated; not a surveyed reference",
                verified=False,
            ),
        )
    elif str(datum).strip().lower() == "n/a":
        datum_str = "n/a"
    else:
        datum_str = str(datum)
        prov.setdefault(
            "datum",
            provenance_entry(
                datum_source or "user",
                value=datum_str,
                verified=datum_verified_bool,
            ),
        )

    if datums:
        for k, v in datums.items():
            norm = _normalize_provenance_entry(v)
            key = str(k) if str(k).endswith("_datum") else f"{k}_datum"
            prov[key] = norm

    alignment = _build_datum_alignment(datum_str, prov, datums, datum_conversions)
    if alignment["status"] == "unresolved":
        unresolved_conflicts = [c for c in alignment["conflicts"] if not c["resolved"]]
        if unresolved_conflicts:
            labels = ", ".join(f"{c['labels'][0]} vs {c['labels'][1]}" for c in unresolved_conflicts)
            msg = (f"Unresolved vertical datum conflict ({labels}): verified labels alone do not "
                   "prove offset conversion was applied.")
            if msg not in caveat_list:
                caveat_list.append(msg)
        elif datums and alignment["missing_components"]:
            miss = ", ".join(alignment["missing_components"])
            msg = (f"Independent vertical datums include unknown component(s) ({miss}); "
                   "do not treat assumed common MSL as a surveyed transformation.")
            if msg not in caveat_list:
                caveat_list.append(msg)

    meta = {
        "workflow": workflow,
        "standards": list(standards),
        "datum": datum_str,
        "guessed_inputs": sorted({str(x) for x in (guessed_inputs or []) if x}),
        "defaulted_inputs": sorted({str(x) for x in (defaulted_inputs or []) if x}),
        "extrapolated": list(dict.fromkeys(str(x) for x in (extrapolated or []) if x)),
        "not_assessed": sorted({str(x) for x in (not_assessed or []) if x}),
        "caveats": caveat_list,
        "provenance": prov,
        "datum_alignment": alignment,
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


def _extract_local_file(val: dict) -> tuple[str | None, str | None]:
    """Return ``(local_file, fmt)`` for file/format keys without inferring upstream provider."""
    for fk in _LOCAL_FORMAT_KEYS:
        if fk in val and val[fk]:
            return str(val[fk]), fk
    for gk in _GENERIC_FILE_KEYS:
        if gk in val and val[gk]:
            v = val[gk]
            return (str(v[0]) if isinstance(v, list) and v else str(v)), None
    return None, None


def _classify_request_input(val, provider_names: set[str], kind: str) -> dict:
    """Classify a request input section (bathymetry, waves, wind, water_level) into provenance.

    Checks explicit provider keys before generic file fields, preserves declared provider and
    local file path separately, and never infers upstream origin from filename substrings.
    """
    if val is None:
        return provenance_entry("unknown", value=None, detail=f"{kind} not specified in request")
    if isinstance(val, dict):
        local_file, fmt = _extract_local_file(val)
        # 1. Explicit source/provider field (exact provider token match, never filename substring)
        src_raw = val.get("source") or val.get("provider")
        if src_raw is not None:
            src_tok = str(src_raw).strip().lower()
            if src_tok in provider_names:
                return provenance_entry(
                    "provider",
                    value=str(src_raw),
                    detail=f"provider-derived {kind}",
                    provider=src_tok,
                    local_file=local_file,
                )
        # 2. Explicit provider-named key (e.g. waves: {era5: file.nc}, water_level: {stofs: htp, file: ...})
        for k, v in val.items():
            kl = str(k).strip().lower()
            if kl in provider_names and v is not None:
                p_file = local_file
                if p_file is None and isinstance(v, str) and ("/" in v or "\\" in v or "." in v):
                    p_file = v
                return provenance_entry(
                    "provider",
                    value=kl,
                    detail=f"provider-derived {kind} ({kl})",
                    provider=kl,
                    local_file=p_file,
                )
        # 3. Local file / format key (never infer upstream origin from filename substrings)
        if local_file is not None or fmt is not None:
            return provenance_entry(
                "user",
                value=local_file or "local file",
                detail=f"user-supplied {kind} file" + (f" ({fmt})" if fmt else ""),
                format=fmt,
                local_file=local_file,
                upstream_origin="unknown",
            )
        # 4. User-supplied analytical/parametric values
        if any(k in val for k in ("hs", "tp", "speed", "u10", "slope", "depth", "constant", "level", "levels", "synthetic")):
            return provenance_entry("user", value=kind, detail=f"user-supplied {kind} parameters")
        return provenance_entry("unknown", value=None, detail=f"{kind} source not identifiable")
    if isinstance(val, (int, float)):
        return provenance_entry("user", value=float(val), detail=f"user-supplied constant {kind}")
    if isinstance(val, str):
        low = val.strip().lower()
        if low in provider_names:
            return provenance_entry("provider", value=val, detail=f"provider-derived {kind}", provider=low)
        return provenance_entry("user", value=val, detail=f"user-supplied {kind}", upstream_origin="unknown")
    return provenance_entry("unknown", value=None, detail=f"{kind} source not identifiable")


def request_datum(request: dict, provenance: dict | None = None) -> dict:
    """The ``datum``, ``datum_verified`` and ``datums`` arguments of :func:`standards_meta` that a
    request gives: the top-level ``datum`` and the ``datum`` of its bathymetry and water level.
    ``provenance`` is the run's, when already built; else each section is classified here."""
    sub_datums: dict[str, dict] = {}
    for sec_key, d_key, names in (("bathymetry", "bathymetry", _PROVIDER_BATHY),
                                  ("water_level", "water_level", _PROVIDER_FORCING),
                                  ("tide", "water_level", _PROVIDER_FORCING)):
        sec = request.get(sec_key)
        if isinstance(sec, dict) and sec.get("datum"):
            entry = (provenance or {}).get(d_key) or _classify_request_input(sec, names, d_key)
            src = "provider" if entry.get("source") == "provider" else "user"
            sec_verified = _parse_strict_bool(sec.get("datum_verified"), f"{sec_key}.datum_verified")
            sub_datums[d_key] = provenance_entry(src, value=str(sec["datum"]), verified=sec_verified)
    datum = request.get("datum")
    return {"datum": str(datum) if datum else None,
            "datum_verified": _parse_strict_bool(request.get("datum_verified"), "datum_verified"),
            "datums": sub_datums or None}


def swan_run_meta(spec: dict, request: dict | None = None) -> dict:
    """``standards_meta`` of one SWAN run built from a request: which physics settings are
    SWAN defaults rather than site values (bottom friction, breaking), the vertical datum,
    and structured provenance (user / provider / default / unknown).

    ``spec`` is the run's swangen spec (``physics`` and ``inputs``), ``request`` the top-level
    request (its optional ``datum`` names the vertical datum of depths and levels)."""
    request = request or {}
    ph = spec.get("physics") if isinstance(spec.get("physics"), dict) else {}
    defaulted, caveats = [], []
    prov: dict[str, dict] = {}
    friction_grid = any(isinstance(i, dict) and str(i.get("quantity", "")).lower().startswith("fric")
                        for i in spec.get("inputs") or [])
    fr = ph.get("friction")
    if fr and not friction_grid:
        frd = fr if isinstance(fr, dict) else {}
        if not frd.get("type") or (str(frd.get("type")).upper() == "JONSWAP" and "cfjon" not in frd):
            defaulted.append(SWAN_FRICTION_DEFAULT)
            prov["bottom_friction"] = provenance_entry("default", value="JONSWAP 0.038", detail=SWAN_FRICTION_DEFAULT)
        else:
            prov["bottom_friction"] = provenance_entry("user", value=frd.get("type"), detail="user-configured bottom friction")
    elif friction_grid:
        prov["bottom_friction"] = provenance_entry("user", value="spatially varying grid", detail="friction input grid")
    elif fr is False:
        prov["bottom_friction"] = provenance_entry("user", value="disabled", detail="friction explicitly disabled")
    else:
        prov["bottom_friction"] = provenance_entry("default", value="SWAN default", detail="friction not explicitly set")

    br = ph.get("breaking")
    if br and not (isinstance(br, dict) and ("alpha" in br or "gamma" in br)):
        defaulted.append(SWAN_BREAKING_DEFAULT)
        prov["depth_breaking"] = provenance_entry("default", value="Battjes-Janssen alpha=1, gamma=0.73", detail=SWAN_BREAKING_DEFAULT)
    elif isinstance(br, dict):
        prov["depth_breaking"] = provenance_entry(
            "user",
            value={"alpha": br.get("alpha"), "gamma": br.get("gamma")},
            detail="user-configured depth-induced breaking",
        )
    elif br is False:
        prov["depth_breaking"] = provenance_entry("user", value="disabled", detail="breaking explicitly disabled")
    else:
        prov["depth_breaking"] = provenance_entry("default", value="SWAN default", detail="breaking not explicitly set")

    if "bathymetry" in request:
        prov["bathymetry"] = _classify_request_input(request.get("bathymetry"), _PROVIDER_BATHY, "bathymetry")
    if "waves" in request:
        prov["waves"] = _classify_request_input(request.get("waves"), _PROVIDER_FORCING, "waves")
    if "wind" in request and request.get("wind") is not None:
        prov["wind"] = _classify_request_input(request.get("wind"), _PROVIDER_FORCING, "wind")
    wl = request.get("water_level") if "water_level" in request else request.get("tide")
    if wl is None:
        prov["water_level"] = provenance_entry("default", value=0.0, detail="still water level omitted (0.0 m default)")
    else:
        prov["water_level"] = _classify_request_input(wl, _PROVIDER_FORCING, "water_level")

    datum_args = request_datum(request, prov)
    if not datum_args["datum"]:
        defaulted.append(SWAN_DATUM_DEFAULT)
    if defaulted:
        caveats.append(ROCKY_CAVEAT)
    return standards_meta(
        workflow="swan_run",
        standards=[],
        **datum_args,
        provenance=prov,
        defaulted_inputs=defaulted,
        caveats=caveats,
    )
