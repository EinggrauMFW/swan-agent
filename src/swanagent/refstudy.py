"""RUN-10: Portable offline synthetic reference study, packaging, and internal rehearsal.

Builds a self-contained, offline synthetic SWAN reference study package
(``.zip`` + external ``.sha256`` sidecar) with:
- ``study_manifest.json`` (package schema, per-case bundle & expected SHA-256s,
  explicit non-validation / non-qualification disclosures, and pending RUN-01 /
  RUN-08 dependencies),
- ``README.md`` (offline runbook for a second researcher on Windows/Linux/macOS),
- ``REPLICATION_REPORT_TEMPLATE.md`` (blank template for independent replication),
- ``cases/<name>/bundle/`` (exported via ``swanagent.bundle.export_bundle`` with
  ``include_large_data=True`` and no personal paths or credentials), and
- ``cases/<name>/expected/`` (read-only expected outputs and normalized records).

Also provides ``rehearse_reference_study`` for clean-room **internal rehearsal**
(explicitly marked ``rehearsal_mode: "INTERNAL_REHEARSAL"`` and
``independent_replication: False`` so a self-run is never mislabelled as an
independent replication). Each attempt runs in an exclusive attempt directory
without deleting prior evidence, validates launch success explicitly, parses
actual table header units and coordinates without fabricating metres, and
cross-checks all required baseline tables and SHA-256 digests before and after
execution.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import re
import shutil
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import __version__ as SWANAGENT_VERSION
from .bundle import (
    RestoredInputError,
    check_restored_inputs,
    export_bundle,
    launch_restored_bundle,
    restore_bundle,
    verify_bundle,
)
from .summary import summarize

STUDY_SCHEMA_VERSION = "0.3.0-refstudy.1"
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_BRACKET_RE = re.compile(r"\[([^\]]*)\]")
_COORD_ATOL = 1e-4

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

_COORD_ALLOWED_UNITS: dict[str, set[str]] = {
    "cartesian": {"m"},
    "spherical": {"deg"},
}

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

# Default candidate same-profile tolerances (mirrors RUN-05 CANDIDATE_POLICY;
# delegates directly to swanagent.tolerances when present).
_FALLBACK_POLICY: dict[str, Any] = {
    "policy_version": "0.3.0-candidate.1",
    "review_status": "candidate",
    "negligible_hs_m": 0.01,
    "coord_atol": _COORD_ATOL,
    "variables": {
        "hs": {"kind": "scalar", "units": "m", "atol": 1e-4, "rtol": 1e-4},
        "period": {"kind": "scalar", "units": "s", "atol": 1e-3, "rtol": 1e-4},
        "direction": {"kind": "circular_deg", "units": "deg", "atol": 0.05, "rtol": 0.0},
        "depth": {"kind": "scalar", "units": "m", "atol": 1e-3, "rtol": 1e-4},
    },
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_pos_int(value: Any) -> int | None:
    """Parse a positive integer (excluding booleans) or ASCII decimal string."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            iv = int(s)
            return iv if iv >= 1 else None
    return None


def profile_from_solver_identity(solver: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Derive a path-free RUN-05 solver profile dict from a RUN-08 ``run.solver`` record.

    Returns ``None`` if critical identity fields (64-hex ``exe.sha256``,
    positive integer ``omp_threads`` and ``mpi``, or stable executable hash)
    are missing or invalid. Never includes local filesystem paths.
    """
    if not isinstance(solver, Mapping):
        return None

    exe = solver.get("exe")
    if not isinstance(exe, Mapping):
        return None
    if exe.get("state") != "present":
        return None
    sha_raw = exe.get("sha256")
    if not isinstance(sha_raw, str) or not _SHA256_RE.match(sha_raw.strip()):
        return None
    sha = sha_raw.strip().lower()
    if "sha256_after" in exe and exe.get("sha256_after") is not None:
        if str(exe.get("sha256_after")).strip().lower() != sha:
            return None

    mode = solver.get("mode")
    eff = mode.get("effective") if isinstance(mode, Mapping) else None
    if not isinstance(eff, Mapping):
        return None
    mpi_int = _parse_pos_int(eff.get("mpi"))
    omp_int = _parse_pos_int(eff.get("omp_threads"))
    if mpi_int is None or omp_int is None:
        return None

    plat_raw = solver.get("platform")
    plat = str(plat_raw).strip().lower() if isinstance(plat_raw, str) and plat_raw.strip() else "unknown"
    ver_obj = solver.get("version")
    ver_raw = ver_obj.get("reported") if isinstance(ver_obj, Mapping) else ver_obj
    ver_str = str(ver_raw).strip() if isinstance(ver_raw, str) and ver_raw.strip() else "unknown"
    ver_slug = re.sub(r"[^0-9A-Za-z._-]+", "", ver_str) or "unknown"

    profile_id = f"{plat}-swan{ver_slug}-omp{omp_int}-mpi{mpi_int}-{sha[:12]}"
    profile: dict[str, Any] = {
        "profile_id": profile_id,
        "swan_exe_sha256": sha,
        "omp_threads": omp_int,
        "mpi": mpi_int,
        "swan_version": None if ver_str == "unknown" else ver_str,
        "platform": plat,
    }
    if solver.get("build") is not None:
        profile["build"] = solver.get("build")
    if solver.get("python") is not None:
        profile["python"] = solver.get("python")
    return profile


def _extract_profile_from_outcome(outcome_path: Path) -> dict[str, Any] | None:
    if not outcome_path.is_file():
        return None
    try:
        data = json.loads(outcome_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, Mapping):
        return None
    run_info = data.get("run")
    if not isinstance(run_info, Mapping):
        return None
    return profile_from_solver_identity(run_info.get("solver"))


def _extract_profile_from_dir(case_dir: Path) -> dict[str, Any] | None:
    direct = case_dir / "outcome.json"
    if direct.is_file():
        return _extract_profile_from_outcome(direct)
    for candidate in sorted(case_dir.rglob("outcome.json")):
        prof = _extract_profile_from_outcome(candidate)
        if prof is not None:
            return prof
    return None


def _norm_unit(unit: Any) -> str | None:
    if unit is None:
        return None
    s = str(unit).strip().lower()
    if not s:
        return None
    return _UNIT_ALIASES.get(s, s)


def _parse_tab_header_units(
    tab_path: Path,
    *,
    period_name: str | None = None,
    dir_name: str | None = None,
) -> dict[str, str | None]:
    """Parse real column-to-unit associations from a SWAN .tab header (never assumes metres)."""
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
            units.setdefault(_HEADER_COL_TO_VAR[cl], val)
    return units


def _detect_coord_system(swn_path: Path) -> str:
    for raw in swn_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("$", 1)[0].strip().upper()
        if line.startswith("COORD"):
            if "SPHE" in line:
                return "spherical"
            if "CART" in line:
                return "cartesian"
    return "cartesian"


def _evaluate_launch_result(launch_res: Any) -> dict[str, Any]:
    """Normalize built-in and injected runner return contracts (R10-01)."""
    if not isinstance(launch_res, Mapping) or not launch_res:
        return {
            "ok": False,
            "reason": f"Invalid or empty runner result: {launch_res!r}",
            "raw": repr(launch_res),
        }

    raw_dict = dict(launch_res)
    conflicts: list[str] = []
    affirmatives: list[str] = []

    if "ok" in raw_dict:
        ok_val = raw_dict["ok"]
        if ok_val is True:
            affirmatives.append("ok=True")
        else:
            conflicts.append(f"ok={ok_val!r}")

    if "returncode" in raw_dict and raw_dict["returncode"] is not None:
        rc = raw_dict["returncode"]
        if isinstance(rc, bool) or not isinstance(rc, int):
            conflicts.append(f"invalid returncode={rc!r}")
        elif rc == 0:
            affirmatives.append("returncode=0")
        else:
            conflicts.append(f"returncode={rc}")

    if "status" in raw_dict and raw_dict["status"] is not None:
        st = str(raw_dict["status"]).strip().upper()
        if st in ("PASS", "OK"):
            affirmatives.append(f"status={st}")
        else:
            conflicts.append(f"status={raw_dict['status']!r}")

    if conflicts:
        return {
            "ok": False,
            "reason": "Launch reported failure: " + ", ".join(conflicts),
            "raw": raw_dict,
        }
    if not affirmatives:
        return {
            "ok": False,
            "reason": "Launch result contained no affirmative success indicator (ok/returncode/status)",
            "raw": raw_dict,
        }
    return {
        "ok": True,
        "reason": "Launch succeeded (" + ", ".join(affirmatives) + ")",
        "raw": raw_dict,
    }


def _read_case_tables(run_dir: Path, case_name: str, *, side: str = "run") -> dict[str, Any]:
    """Read SWAN point tables using tolerances.read_run_tables when available, else equivalent real header parser."""
    try:
        from . import tolerances as tol

        if hasattr(tol, "read_run_tables"):
            res = tol.read_run_tables(run_dir, case_prefix=case_name, side=side)
            res["reader"] = "swanagent.tolerances.read_run_tables"
            return res
    except ImportError:
        pass

    from swancheck import parsers as P

    swn_files = sorted(run_dir.glob("*.swn"))
    if not swn_files:
        raise FileNotFoundError(f"No .swn file found in {run_dir}")
    swn_path = swn_files[0]
    swn = P.parse_swn(swn_path)
    coord_system = _detect_coord_system(swn_path)
    declared = [
        t.fname for t in swn.tables
        if t.fname and swn.points.get(t.sname, {}).get("type", "") == "POIN"
    ]
    tables = summarize(run_dir, swn_path.name)
    by_file = {tbl.file: tbl for tbl in tables}

    issues: list[dict[str, Any]] = []
    for fname in declared:
        tab_path = run_dir / fname
        if not tab_path.is_file():
            issues.append({
                "reason": "missing_table",
                "side": side,
                "case": case_name,
                "table": fname,
                "message": f"Declared point table {fname!r} is missing on {side} side ({case_name})",
            })
        else:
            tbl = by_file.get(fname)
            if tbl is None or not tbl.rows:
                issues.append({
                    "reason": "empty_table",
                    "side": side,
                    "case": case_name,
                    "table": fname,
                    "message": f"Declared point table {fname!r} has zero usable rows on {side} side ({case_name})",
                })

    records: list[dict[str, Any]] = []
    for tbl in tables:
        tab_path = run_dir / tbl.file
        parsed_units = _parse_tab_header_units(
            tab_path, period_name=tbl.period_name, dir_name=tbl.dir_name
        ) if tab_path.is_file() else {}
        for row in tbl.rows:
            rec: dict[str, Any] = {
                "key": f"{case_name}:{tbl.file}:{row.name}",
                "table": tbl.file,
                "point": row.name,
                "coord_system": coord_system,
                "x": row.x,
                "y": row.y,
                "hs": row.hs,
                "period": row.period,
                "direction": row.direction,
                "wet": row.hs is not None,
                "units": dict(parsed_units),
            }
            if row.extra and "DEP" in row.extra:
                rec["depth"] = row.extra["DEP"]
            records.append(rec)

    return {
        "records": records,
        "issues": issues,
        "coord_system": coord_system,
        "declared_tables": declared,
        "reader": "swanagent.refstudy._read_case_tables",
    }


def _extract_case_records(run_dir: Path, case_name: str) -> list[dict[str, Any]]:
    return _read_case_tables(run_dir, case_name)["records"]


def _enrich_legacy_expected_records(
    expected_records: list[dict[str, Any]],
    expected_dir: Path,
    bundle_swn: Path | None,
) -> list[dict[str, Any]]:
    """Derive missing coord_system / header units for legacy archives ONLY from verified expected .tab & .swn files."""
    coord_sys = _detect_coord_system(bundle_swn) if (bundle_swn and bundle_swn.is_file()) else "cartesian"
    unit_cache: dict[str, dict[str, str | None]] = {}
    enriched: list[dict[str, Any]] = []
    for rec in expected_records:
        r_copy = dict(rec)
        tname = r_copy.get("table")
        if tname and tname not in unit_cache:
            tpath = expected_dir / tname
            unit_cache[tname] = _parse_tab_header_units(tpath) if tpath.is_file() else {}
        if not r_copy.get("coord_system"):
            r_copy["coord_system"] = coord_sys
        cur_u = dict(r_copy.get("units") or {})
        parsed_u = unit_cache.get(tname or "", {})
        for k in ("x", "y", "hs", "period", "direction", "depth"):
            if k not in cur_u and k in parsed_u:
                cur_u[k] = parsed_u[k]
        r_copy["units"] = cur_u
        enriched.append(r_copy)
    return enriched


def compare_case_records(
    expected: Sequence[Mapping[str, Any]],
    observed: Sequence[Mapping[str, Any]],
    *,
    expected_profile: Mapping[str, Any] | None = None,
    observed_profile: Mapping[str, Any] | None = None,
    allow_cross_profile: bool = True,
) -> dict[str, Any]:
    """Compare expected vs observed case records with mandatory coordinate & unit checks (R10-04)."""
    try:
        from . import tolerances as tol

        return tol.compare_records(
            expected,
            observed,
            expected_profile=expected_profile,
            observed_profile=observed_profile,
            allow_cross_profile=allow_cross_profile,
            require_coordinates=True,
            require_units=True,
        )
    except ImportError:
        pass

    # Standalone compatible path enforcing equivalent coordinate + unit + residual checks
    if not expected:
        return {
            "ok": False,
            "status": "INCOMPLETE",
            "policy_version": _FALLBACK_POLICY["policy_version"],
            "review_status": _FALLBACK_POLICY["review_status"],
            "compared_keys": 0,
            "per_variable": {},
            "failures": [{"reason": "empty_expected", "message": "Expected baseline has zero records"}],
        }
    exp_map = {r["key"]: r for r in expected}
    obs_map = {r["key"]: r for r in observed}
    failures: list[dict[str, Any]] = []
    per_variable: dict[str, dict[str, Any]] = {}

    for k in sorted(set(exp_map) - set(obs_map)):
        failures.append({"reason": "missing_key", "key": k, "message": f"Missing observed key {k!r}"})
    for k in sorted(set(obs_map) - set(exp_map)):
        failures.append({"reason": "unexpected_key", "key": k, "message": f"Unexpected observed key {k!r}"})

    var_specs = _FALLBACK_POLICY["variables"]
    neg_hs = float(_FALLBACK_POLICY["negligible_hs_m"])
    common = sorted(set(exp_map) & set(obs_map))

    for k in common:
        er, or_ = exp_map[k], obs_map[k]
        tbl_name = er.get("table") or or_.get("table")
        pt_name = er.get("point") or or_.get("point")

        # 1. Coordinate convention & coordinate unit checks (before numeric delta or residuals)
        e_cs = str(er.get("coord_system") or "cartesian").strip().lower()
        o_cs = str(or_.get("coord_system") or "cartesian").strip().lower()
        if e_cs != o_cs:
            failures.append({
                "reason": "coord_system_mismatch",
                "key": k,
                "table": tbl_name,
                "point": pt_name,
                "expected": e_cs,
                "observed": o_cs,
                "message": f"Coordinate convention mismatch at {k!r}: expected={e_cs!r}, observed={o_cs!r}",
            })
            continue

        allowed_cu = _COORD_ALLOWED_UNITS.get(e_cs)
        e_units = er.get("units") or {}
        o_units = or_.get("units") or {}
        coord_failed = False
        for axis in ("x", "y"):
            eu_raw, ou_raw = e_units.get(axis), o_units.get(axis)
            eu, ou = _norm_unit(eu_raw), _norm_unit(ou_raw)
            if eu is None or ou is None:
                coord_failed = True
                failures.append({
                    "reason": "missing_coordinate_unit",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "axis": axis,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Missing coordinate unit for {axis} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
            elif allowed_cu is None or eu not in allowed_cu or ou not in allowed_cu:
                coord_failed = True
                failures.append({
                    "reason": "unsupported_coordinate_unit",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "axis": axis,
                    "coord_system": e_cs,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Unsupported {e_cs} coordinate unit for {axis} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
            elif eu != ou:
                coord_failed = True
                failures.append({
                    "reason": "coordinate_unit_mismatch",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "axis": axis,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Coordinate unit mismatch for {axis} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
        if coord_failed:
            continue

        for axis in ("x", "y"):
            ev_c, ov_c = er.get(axis), or_.get(axis)
            if ev_c is None or ov_c is None:
                coord_failed = True
                failures.append({
                    "reason": "missing_coordinate",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "field": axis,
                    "message": f"Missing coordinate {axis} at {k!r}",
                })
            elif not (math.isfinite(float(ev_c)) and math.isfinite(float(ov_c))):
                coord_failed = True
                failures.append({
                    "reason": "nonfinite_coordinate",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "field": axis,
                    "message": f"Non-finite coordinate {axis} at {k!r}",
                })
            elif abs(float(ev_c) - float(ov_c)) > _COORD_ATOL + 1e-12:
                coord_failed = True
                failures.append({
                    "reason": "location_mismatch",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "field": axis,
                    "expected": float(ev_c),
                    "observed": float(ov_c),
                    "message": f"Location mismatch for {axis} at {k!r}: expected={float(ev_c)}, observed={float(ov_c)}",
                })
        if coord_failed:
            continue

        # 2. Wet/dry mask
        if bool(er.get("wet", True)) != bool(or_.get("wet", True)):
            failures.append({"reason": "wet_dry_mismatch", "key": k, "message": f"Wet/dry mismatch at {k!r}"})
            continue
        if er.get("wet") is False and or_.get("wet") is False:
            continue

        # 3. Variable units (before residuals)
        unit_failed_vars: set[str] = set()
        for vname, spec in var_specs.items():
            if er.get(vname) is None and or_.get(vname) is None:
                continue
            eu_raw, ou_raw = e_units.get(vname), o_units.get(vname)
            eu, ou = _norm_unit(eu_raw), _norm_unit(ou_raw)
            if eu is None or ou is None:
                unit_failed_vars.add(vname)
                failures.append({
                    "reason": "missing_unit",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "variable": vname,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Missing required unit for {vname} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
            elif eu != ou:
                unit_failed_vars.add(vname)
                failures.append({
                    "reason": "unit_mismatch",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "variable": vname,
                    "expected_unit": eu_raw,
                    "observed_unit": ou_raw,
                    "message": f"Unit mismatch for {vname} at {k!r}: expected={eu_raw!r}, observed={ou_raw!r}",
                })
            else:
                pol_u = _norm_unit(spec.get("units"))
                if pol_u is not None and eu != pol_u:
                    unit_failed_vars.add(vname)
                    failures.append({
                        "reason": "unsupported_unit",
                        "key": k,
                        "table": tbl_name,
                        "point": pt_name,
                        "variable": vname,
                        "expected_unit": spec.get("units"),
                        "observed_unit": eu_raw,
                        "message": f"Unsupported unit {eu_raw!r} for {vname} at {k!r} (expected {spec.get('units')!r})",
                    })

        # 4. Numerical residuals
        e_hs, o_hs = er.get("hs"), or_.get("hs")
        max_hs = max(abs(float(e_hs)), abs(float(o_hs))) if (e_hs is not None and o_hs is not None) else None
        for vname, spec in var_specs.items():
            if vname in unit_failed_vars:
                continue
            if vname not in er and vname not in or_:
                continue
            ev, ov = er.get(vname), or_.get(vname)
            if ev is None and ov is None:
                continue
            if ev is None or ov is None:
                failures.append({"reason": "missing_value", "key": k, "variable": vname, "message": f"Missing {vname} at {k!r}"})
                continue
            fv_e, fv_o = float(ev), float(ov)
            if not (math.isfinite(fv_e) and math.isfinite(fv_o)):
                failures.append({"reason": "nonfinite_value", "key": k, "variable": vname, "message": f"Non-finite {vname} at {k!r}"})
                continue
            if spec["kind"] == "circular_deg":
                if max_hs is not None and max_hs < neg_hs:
                    continue
                residual = abs(((fv_e - fv_o + 180.0) % 360.0) - 180.0)
                limit = float(spec["atol"])
                passed = residual <= limit + 1e-12
            else:
                residual = abs(fv_e - fv_o)
                limit = float(spec["atol"]) + float(spec["rtol"]) * max(abs(fv_e), abs(fv_o))
                passed = residual <= limit + 1e-15 * max(1.0, abs(fv_e), abs(fv_o))
            st = per_variable.setdefault(vname, {"count": 0, "passed": 0, "failed": 0, "max_residual": 0.0, "max_limit": 0.0})
            st["count"] += 1
            st["max_residual"] = max(st["max_residual"], residual)
            st["max_limit"] = max(st["max_limit"], limit)
            if passed:
                st["passed"] += 1
            else:
                st["failed"] += 1
                failures.append({
                    "reason": "tolerance_exceeded",
                    "key": k,
                    "table": tbl_name,
                    "point": pt_name,
                    "variable": vname,
                    "expected": fv_e,
                    "observed": fv_o,
                    "residual": residual,
                    "limit": limit,
                    "message": f"{vname} at {k!r} exceeded tolerance ({residual:.6g} > {limit:.6g})",
                })

    _incomplete_reasons = {"empty_expected", "missing_key", "missing_value", "missing_table", "empty_table"}
    if not failures:
        status = "PASS"
    elif all(f["reason"] in _incomplete_reasons for f in failures):
        status = "INCOMPLETE"
    else:
        status = "FAIL"

    return {
        "ok": len(failures) == 0,
        "status": status,
        "policy_version": _FALLBACK_POLICY["policy_version"],
        "review_status": _FALLBACK_POLICY["review_status"],
        "compared_keys": len(common),
        "per_variable": per_variable,
        "failures": failures,
    }


def _render_runbook(study_id: str, case_names: Sequence[str]) -> str:
    cases_md = "\n".join(f"- `{c}`" for c in case_names)
    return (
        f"# swan-agent Synthetic Reference Study (`{study_id}`)\n\n"
        "> **Scope notice:** This package tests **synthetic numerical reproducibility** only.\n"
        "> - **Observational / field validation:** `NOT_PERFORMED`\n"
        "> - **Engineering qualification:** `NOT_ESTABLISHED`\n"
        "> - **Independent replication:** `PENDING_SECOND_RESEARCHER`\n\n"
        "## Included cases\n\n"
        f"{cases_md}\n\n"
        "## Offline replication steps (Windows, Linux, macOS)\n\n"
        "1. Verify the package archive SHA-256 against the accompanying `.sha256` file before unpacking.\n"
        "2. Run the offline verification & clean-room rehearsal command into a fresh directory:\n"
        "   ```bash\n"
        "   python -m swanagent.refstudy verify <study.zip> --sha256 <expected_sha256>\n"
        "   python -m swanagent.refstudy rehearse <study.zip> --dest <clean_room_dir> --omp-threads 1 --mpi 1\n"
        "   ```\n"
        "3. Inspect `<clean_room_dir>/rehearsal_report.json` and `<clean_room_dir>/rehearsal_report.md`.\n"
        "4. Record your machine, OS, SWAN binary version/SHA-256, and results in `REPLICATION_REPORT_TEMPLATE.md`.\n"
    )


def _render_replication_template(study_id: str, case_names: Sequence[str]) -> str:
    rows = "\n".join(f"| `{c}` | | | |" for c in case_names)
    return (
        f"# Independent Replication Report — `{study_id}`\n\n"
        "## Researcher & Environment\n"
        "- **Researcher:** \n"
        "- **Date (UTC):** \n"
        "- **OS / Architecture:** \n"
        "- **Python / NumPy version:** \n"
        "- **SWAN version & binary SHA-256:** \n"
        "- **OpenMP threads / MPI ranks:** \n\n"
        "## Package Integrity\n"
        "- **Archive filename:** \n"
        "- **Verified SHA-256 matches external `.sha256`:** [ ] Yes  [ ] No\n\n"
        "## Case Results\n\n"
        "| Case | Status (PASS/FAIL/INCOMPLETE) | Max Hs residual (m) | Notes |\n"
        "|---|---|---|---|\n"
        f"{rows}\n\n"
        "## Deviations & Observations\n"
        "- \n"
    )


def build_reference_study(
    cases: Mapping[str, str | Path],
    out_zip: str | Path,
    *,
    study_id: str = "swan-agent-v03-reference-study",
    notes: str | None = None,
) -> dict[str, Any]:
    """Build an immutable offline synthetic reference study ``.zip`` + external ``.sha256``."""
    if not cases:
        raise ValueError("At least one case must be provided")

    out_path = Path(out_zip).resolve()
    if out_path.suffix.lower() != ".zip":
        out_path = out_path.with_suffix(".zip")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    case_names = sorted(cases.keys())
    with tempfile.TemporaryDirectory(prefix="swan_refstudy_build_") as tmp:
        stage = Path(tmp) / "study"
        stage.mkdir(parents=True, exist_ok=True)
        manifest_cases: dict[str, Any] = {}

        for cname in case_names:
            src_dir = Path(cases[cname]).resolve()
            if not src_dir.is_dir():
                raise FileNotFoundError(f"Case source directory not found: {src_dir}")

            c_root = stage / "cases" / cname
            bundle_dir = c_root / "bundle"
            expected_dir = c_root / "expected"
            expected_dir.mkdir(parents=True, exist_ok=True)

            export_bundle(
                [src_dir],
                bundle_dir,
                zip_archive=False,
                name=f"{study_id}-{cname}",
                include_large_data=True,
                include_figures=False,
                notes=f"Synthetic reference case {cname}",
            )

            read_info = _read_case_tables(src_dir, cname, side="expected")
            if read_info["issues"]:
                raise ValueError(f"Case {cname!r} has incomplete outputs: {read_info['issues']}")
            expected_records = read_info["records"]
            if not expected_records:
                raise ValueError(f"Case {cname!r} produced zero expected point records from {src_dir}")

            rec_path = expected_dir / "expected_records.json"
            rec_path.write_text(json.dumps(expected_records, indent=2) + "\n", encoding="utf-8")

            expected_files: dict[str, str] = {
                "expected_records.json": _sha256_file(rec_path),
            }
            for fname in sorted(set(read_info["declared_tables"]) | {p.name for p in src_dir.glob("*.tab")}):
                src_tab = src_dir / fname
                if src_tab.is_file():
                    dst_tab = expected_dir / fname
                    shutil.copy2(src_tab, dst_tab)
                    expected_files[fname] = _sha256_file(dst_tab)

            baseline_profile = _extract_profile_from_dir(src_dir)

            manifest_cases[cname] = {
                "bundle_relpath": f"cases/{cname}/bundle",
                "expected_relpath": f"cases/{cname}/expected",
                "expected_records_count": len(expected_records),
                "expected_files_sha256": expected_files,
                "baseline_profile": baseline_profile,
            }

        manifest: dict[str, Any] = {
            "schema_version": STUDY_SCHEMA_VERSION,
            "study_id": study_id,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "package_role": "synthetic_reference_study",
            "swanagent_version": SWANAGENT_VERSION,
            "builder_platform": platform.system(),
            "observational_validation": "NOT_PERFORMED",
            "engineering_qualification": "NOT_ESTABLISHED",
            "rehearsal_status": "NOT_YET_REHEARSED",
            "independent_replication_status": "PENDING_SECOND_RESEARCHER",
            "pending_dependencies": [
                "RUN-01 resolved-input manifest schema (owned by Claude)",
                "RUN-08 solver identity schema (owned by Claude)",
            ],
            "notes": notes or "Portable offline synthetic reference study package.",
            "cases": manifest_cases,
        }
        (stage / "study_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (stage / "README.md").write_text(_render_runbook(study_id, case_names), encoding="utf-8")
        (stage / "REPLICATION_REPORT_TEMPLATE.md").write_text(
            _render_replication_template(study_id, case_names), encoding="utf-8"
        )

        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    zf.write(p, p.relative_to(stage).as_posix())

    pkg_sha = _sha256_file(out_path)
    sha_file = out_path.with_suffix(out_path.suffix + ".sha256")
    sha_file.write_text(f"{pkg_sha}  {out_path.name}\n", encoding="utf-8")

    return {
        "schema_version": STUDY_SCHEMA_VERSION,
        "study_id": study_id,
        "package_zip": out_path,
        "sha256_file": sha_file,
        "package_sha256": pkg_sha,
        "cases": case_names,
    }


def _declared_tables_from_zip_bundle(zf: zipfile.ZipFile, bundle_relpath: str, member_names: Sequence[str]) -> set[str]:
    """Parse bundled .swn deck inside the ZIP to obtain required point-table filenames independently (R10-03B)."""
    from swancheck import parsers as P

    bprefix = bundle_relpath.rstrip("/") + "/"
    swn_members = sorted(m for m in member_names if m.startswith(bprefix) and m.lower().endswith(".swn"))
    if not swn_members:
        return set()
    declared: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="swan_swn_parse_") as tmp:
        tmp_swn = Path(tmp) / Path(swn_members[0]).name
        tmp_swn.write_bytes(zf.read(swn_members[0]))
        swn = P.parse_swn(tmp_swn)
        for t in swn.tables:
            if t.fname and swn.points.get(t.sname, {}).get("type", "") == "POIN":
                declared.add(t.fname)
    return declared


def _validate_case_records_against_raw(
    zf: zipfile.ZipFile,
    cname: str,
    bundle_relpath: str,
    expected_relpath: str,
    expected_records: Sequence[Mapping[str, Any]],
    member_names: Sequence[str],
    expected_tab_files: Sequence[str],
) -> list[str]:
    """Validate saved expected_records.json against verified bundled .swn and expected/*.tab (R10-04B).

    Uses tolerances.read_run_tables (via _read_case_tables) in an isolated temp
    directory containing ONLY the verified deck, point-name files, and expected/
    raw tables (never stale .tab files from bundle/). Separates recoverable
    legacy omissions from semantic unit/convention conflicts.
    """
    errs: list[str] = []
    bprefix = bundle_relpath.rstrip("/") + "/"
    eprefix = expected_relpath.rstrip("/") + "/"

    swn_members = sorted(m for m in member_names if m.startswith(bprefix) and m.lower().endswith(".swn"))
    if not swn_members:
        return [f"Case {cname!r} has no bundled .swn deck for semantic baseline validation"]

    with tempfile.TemporaryDirectory(prefix="swan_verify_raw_") as tmp:
        stage = Path(tmp)
        # Stage verified .swn deck and .names files from bundle (never .tab from bundle/)
        deck_member = swn_members[0]
        deck_parent = str(Path(deck_member).parent).replace("\\", "/") + "/"
        (stage / Path(deck_member).name).write_bytes(zf.read(deck_member))
        for m in member_names:
            if m.startswith(deck_parent) and m.lower().endswith(".names"):
                (stage / Path(m).name).write_bytes(zf.read(m))
        # Stage ONLY verified expected/*.tab files
        for tf in sorted(expected_tab_files):
            member = f"{eprefix}{tf}"
            if member in member_names:
                (stage / tf).write_bytes(zf.read(member))

        raw_info = _read_case_tables(stage, cname, side="expected")
        for iss in raw_info.get("issues") or []:
            errs.append(f"Case {cname!r} raw expected table issue: {iss.get('message', iss)}")

        raw_cs = str(raw_info.get("coord_system") or "cartesian").strip().lower()
        allowed_cu = _COORD_ALLOWED_UNITS.get(raw_cs)
        raw_by_tp: dict[tuple[str, str], Mapping[str, Any]] = {}
        for r in raw_info.get("records") or []:
            raw_by_tp[(str(r.get("table") or ""), str(r.get("point") or ""))] = r

        var_expected_units = {
            v: _norm_unit(spec.get("units")) for v, spec in _FALLBACK_POLICY["variables"].items()
        }

        for idx, srec in enumerate(expected_records):
            if not isinstance(srec, Mapping):
                errs.append(f"Case {cname!r} expected_records[{idx}] is not a mapping")
                continue
            tname = str(srec.get("table") or "")
            pname = str(srec.get("point") or "")
            raw_rec = raw_by_tp.get((tname, pname))
            if raw_rec is None:
                errs.append(
                    f"baseline_record_mismatch: {cname} / {tname} / {pname} not found in verified raw table"
                )
                continue

            # 1. Coordinate convention check (omission is recoverable; conflict is rejected)
            saved_cs_raw = srec.get("coord_system")
            if saved_cs_raw is not None and str(saved_cs_raw).strip():
                saved_cs = str(saved_cs_raw).strip().lower()
                if saved_cs != raw_cs:
                    errs.append(
                        f"baseline_unit_conflict: {cname} / {tname} / {pname} / coord_system — "
                        f"saved {saved_cs_raw}, raw {raw_cs}"
                    )

            # 2. Coordinate & wave variable unit checks
            raw_units = raw_rec.get("units") or {}
            saved_units = srec.get("units") or {}

            for var in ("x", "y", "hs", "period", "direction", "depth"):
                is_coord = var in ("x", "y")
                has_val = is_coord or (raw_rec.get(var) is not None) or (srec.get(var) is not None)
                if not has_val:
                    continue

                raw_u_raw = raw_units.get(var)
                saved_u_raw = saved_units.get(var)
                raw_u_norm = _norm_unit(raw_u_raw)
                saved_u_norm = _norm_unit(saved_u_raw)

                if raw_u_norm is None:
                    errs.append(
                        f"baseline_unit_conflict: {cname} / {tname} / {pname} / {var} — "
                        f"raw unit missing/blank (saved {saved_u_raw!r})"
                    )
                    continue

                # Check saved vs raw BEFORE/ALONGSIDE supported-unit check so conflicts always report both units
                if saved_u_raw is not None and str(saved_u_raw).strip():
                    if saved_u_norm != raw_u_norm:
                        errs.append(
                            f"baseline_unit_conflict: {cname} / {tname} / {pname} / {var} — "
                            f"saved {saved_u_raw}, raw {raw_u_raw}"
                        )
                        continue

                # Check raw unit is supported by convention / policy
                if is_coord:
                    if allowed_cu is None or raw_u_norm not in allowed_cu:
                        errs.append(
                            f"baseline_unit_conflict: {cname} / {tname} / {pname} / {var} — "
                            f"unsupported {raw_cs} raw unit {raw_u_raw} (saved {saved_u_raw!r})"
                        )
                else:
                    pol_u = var_expected_units.get(var)
                    if pol_u is not None and raw_u_norm != pol_u:
                        errs.append(
                            f"baseline_unit_conflict: {cname} / {tname} / {pname} / {var} — "
                            f"unsupported raw unit {raw_u_raw} (expected {pol_u}, saved {saved_u_raw!r})"
                        )

    return errs


def verify_study_package(
    package_zip: str | Path,
    *,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify archive SHA-256, complete baseline table inventory, and declared SHA-256s (R10-03 / R10-03B)."""
    pkg = Path(package_zip).resolve()
    errors: list[str] = []
    if not pkg.is_file():
        return {
            "ok": False,
            "package_sha256": None,
            "external_digest_checked": False,
            "external_digest_ok": None,
            "errors": [f"Package not found: {pkg}"],
            "manifest": None,
        }

    actual_sha = _sha256_file(pkg)
    external_checked = False
    external_ok: bool | None = None
    if expected_sha256 is None:
        sidecar = pkg.with_suffix(pkg.suffix + ".sha256")
        if sidecar.is_file():
            toks = sidecar.read_text(encoding="utf-8").strip().split()
            if toks:
                expected_sha256 = toks[0]

    if expected_sha256 is not None:
        external_checked = True
        if actual_sha.lower() != expected_sha256.strip().lower():
            external_ok = False
            errors.append(f"Package SHA-256 mismatch: expected {expected_sha256}, got {actual_sha}")
        else:
            external_ok = True

    manifest = None
    with zipfile.ZipFile(pkg, "r") as zf:
        infolist = zf.infolist()
        member_names = [i.filename for i in infolist]
        seen_names: set[str] = set()
        for m in member_names:
            if m in seen_names:
                errors.append(f"Duplicate ZIP member: {m}")
            seen_names.add(m)

        for req in ("study_manifest.json", "README.md", "REPLICATION_REPORT_TEMPLATE.md"):
            if req not in seen_names:
                errors.append(f"Missing required package file: {req}")

        if "study_manifest.json" in seen_names:
            try:
                manifest = json.loads(zf.read("study_manifest.json").decode("utf-8"))
            except Exception as exc:
                errors.append(f"Invalid study_manifest.json: {exc}")
                manifest = None

        if isinstance(manifest, dict):
            if manifest.get("schema_version") != STUDY_SCHEMA_VERSION:
                errors.append(f"Unsupported schema_version: {manifest.get('schema_version')}")

            cases = manifest.get("cases")
            if not isinstance(cases, dict) or not cases:
                errors.append("Manifest has empty or missing 'cases' mapping")
            else:
                for cname, cmeta in sorted(cases.items()):
                    if not isinstance(cmeta, dict):
                        errors.append(f"Case {cname!r} metadata is not a mapping")
                        continue
                    exp_rel = cmeta.get("expected_relpath")
                    bun_rel = cmeta.get("bundle_relpath")
                    exp_hashes = cmeta.get("expected_files_sha256")
                    exp_count = cmeta.get("expected_records_count")

                    if not isinstance(exp_rel, str) or not exp_rel.strip():
                        errors.append(f"Case {cname!r} missing expected_relpath")
                        continue
                    if not isinstance(bun_rel, str) or not bun_rel.strip():
                        errors.append(f"Case {cname!r} missing bundle_relpath")
                        continue
                    if isinstance(exp_count, bool) or not isinstance(exp_count, int) or exp_count < 1:
                        errors.append(f"Case {cname!r} has invalid expected_records_count: {exp_count!r}")
                    if not isinstance(exp_hashes, dict) or not exp_hashes:
                        errors.append(f"Case {cname!r} missing expected_files_sha256 inventory")
                        continue
                    if "expected_records.json" not in exp_hashes:
                        errors.append(f"Case {cname!r} missing required expected_records.json digest")

                    prefix = exp_rel.rstrip("/") + "/"
                    actual_exp_members = {
                        m[len(prefix):]
                        for m in seen_names
                        if m.startswith(prefix) and not m.endswith("/")
                    }
                    declared_deck_tables = _declared_tables_from_zip_bundle(zf, bun_rel, member_names)
                    record_tables: set[str] = set()

                    parsed_expected_records: list[Any] | None = None
                    # Verify every declared digest member
                    for fname, declared_sha in sorted(exp_hashes.items()):
                        member = f"{prefix}{fname}"
                        if not isinstance(declared_sha, str) or not _SHA256_RE.match(declared_sha.strip()):
                            errors.append(
                                f"Case {cname!r} member {member!r} has invalid SHA-256 digest: {declared_sha!r}"
                            )
                            continue
                        if member not in seen_names:
                            errors.append(f"Case {cname!r} declared baseline member missing from ZIP: {member}")
                            continue
                        raw_bytes = zf.read(member)
                        actual_m_sha = _sha256_bytes(raw_bytes)
                        if actual_m_sha.lower() != declared_sha.strip().lower():
                            errors.append(
                                f"Case {cname!r} baseline digest mismatch for {member}: "
                                f"expected={declared_sha.strip().lower()}, actual={actual_m_sha}"
                            )
                        if fname == "expected_records.json":
                            try:
                                recs = json.loads(raw_bytes.decode("utf-8"))
                                if not isinstance(recs, list) or len(recs) == 0:
                                    errors.append(f"Case {cname!r} expected_records.json must be a non-empty list")
                                else:
                                    parsed_expected_records = recs
                                    for r_item in recs:
                                        if isinstance(r_item, dict) and r_item.get("table"):
                                            record_tables.add(str(r_item["table"]))
                                    if isinstance(exp_count, int) and not isinstance(exp_count, bool) and len(recs) != exp_count:
                                        errors.append(
                                            f"Case {cname!r} expected_records_count mismatch: "
                                            f"declared={exp_count}, actual={len(recs)}"
                                        )
                            except Exception as exc:
                                errors.append(f"Case {cname!r} invalid expected_records.json: {exc}")

                    # R10-03B: cross-check required tables independently of expected_files_sha256
                    required_files = {"expected_records.json"} | declared_deck_tables | record_tables
                    if not (declared_deck_tables | record_tables):
                        errors.append(f"Case {cname!r} has no required baseline tables declared in deck or records")

                    declared_keys = set(exp_hashes.keys())
                    case_err_count_before = len(errors)
                    for req_f in sorted(required_files - declared_keys):
                        errors.append(f"Case {cname!r} missing required baseline digest for {req_f!r}")
                    for req_f in sorted(required_files - actual_exp_members):
                        errors.append(f"Case {cname!r} missing required baseline member {prefix}{req_f}")
                    for untracked in sorted(actual_exp_members - declared_keys):
                        errors.append(f"Case {cname!r} has untracked expected baseline file {prefix}{untracked} without digest")

                    # R10-04B: semantic consistency check of saved records vs verified raw expected tables & deck
                    if parsed_expected_records is not None and len(errors) == case_err_count_before:
                        tab_files = sorted(f for f in actual_exp_members if f != "expected_records.json")
                        errors.extend(
                            _validate_case_records_against_raw(
                                zf,
                                cname,
                                bun_rel,
                                exp_rel,
                                parsed_expected_records,
                                member_names,
                                tab_files,
                            )
                        )

    return {
        "ok": len(errors) == 0,
        "package_sha256": actual_sha,
        "external_digest_checked": external_checked,
        "external_digest_ok": external_ok,
        "errors": errors,
        "manifest": manifest,
    }


def rehearse_reference_study(
    package_zip: str | Path,
    dest_dir: str | Path,
    *,
    expected_sha256: str | None = None,
    runner: Callable[..., Any] | None = None,
    omp_threads: int = 1,
    mpi: int = 1,
    allow_cross_profile: bool = True,
    post_restore_hook: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Run a clean-room INTERNAL REHEARSAL of a reference study package into an exclusive attempt dir.

    Always labeled ``rehearsal_mode: "INTERNAL_REHEARSAL"`` and
    ``independent_replication: False``. Never mutates prior evidence or the
    ``expected/`` snapshot.
    """
    ver = verify_study_package(package_zip, expected_sha256=expected_sha256)
    if not ver["ok"]:
        raise RuntimeError(f"Reference study verification failed: {ver['errors']}")

    manifest = ver["manifest"]
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    attempt_id = f"attempt-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    attempt_dir = dest / "attempts" / attempt_id
    attempt_dir.mkdir(parents=True, exist_ok=False)

    unpack_dir = attempt_dir / "unpacked"
    with zipfile.ZipFile(package_zip, "r") as zf:
        zf.extractall(unpack_dir)

    case_results: dict[str, Any] = {}
    all_ok = True

    for cname, cmeta in sorted(manifest["cases"].items()):
        bundle_dir = unpack_dir / cmeta["bundle_relpath"]
        expected_dir = unpack_dir / cmeta["expected_relpath"]

        declared_hashes: dict[str, str] = {
            fname: sha.strip().lower() for fname, sha in cmeta["expected_files_sha256"].items()
        }
        exp_hashes_before = {
            fname: _sha256_file(expected_dir / fname) for fname in declared_hashes
        }
        if exp_hashes_before != declared_hashes:
            raise RuntimeError(
                f"Staged expected baseline for case {cname!r} does not match manifest SHA-256"
            )

        bver = verify_bundle(bundle_dir)
        if not bver["ok"]:
            raise RuntimeError(f"Bundle verification failed for case {cname}: {bver}")

        restored_dir = attempt_dir / "restored" / cname
        rres = restore_bundle(bundle_dir, restored_dir, verify_first=True)
        if not rres["ok"]:
            raise RuntimeError(f"Bundle restore failed for case {cname}: {rres}")

        swn_matches = sorted(restored_dir.rglob("*.swn"))
        if not swn_matches:
            raise FileNotFoundError(f"No restored .swn file found in {restored_dir}")
        restored_case_dir = swn_matches[0].parent

        if post_restore_hook is not None:
            post_restore_hook(restored_case_dir)

        solver_workdir = attempt_dir / "workdir" / cname
        solver_workdir.mkdir(parents=True, exist_ok=False)
        entry_swn = swn_matches[0]
        excluded_outputs = [p.name for p in restored_case_dir.glob("*.tab")] + ["norm_end"]

        launch_eval: dict[str, Any]
        try:
            if runner is not None:
                def _staged_runner(entry: Path):
                    for f in entry.parent.iterdir():
                        if f.is_file() and f.suffix.lower() != ".tab" and f.name != "norm_end":
                            shutil.copy2(f, solver_workdir / f.name)
                    return runner(solver_workdir, entry.name)

                raw_launch = launch_restored_bundle(
                    restored_dir,
                    entry_point=entry_swn,
                    runner=_staged_runner,
                    workdir=solver_workdir,
                )
            else:
                def _default_swan_runner(entry: Path):
                    from . import pipeline

                    out = pipeline.run_spec(
                        swn=entry,
                        workdir=solver_workdir,
                        input_dir=entry.parent,
                        exclude=excluded_outputs,
                        omp_threads=omp_threads,
                        mpi=mpi,
                    )
                    return {
                        "ok": out.status == "PASS",
                        "status": out.status,
                        "version": (out.run or {}).get("version"),
                        "solver_profile": profile_from_solver_identity((out.run or {}).get("solver")),
                    }

                raw_launch = launch_restored_bundle(
                    restored_dir,
                    entry_point=entry_swn,
                    runner=_default_swan_runner,
                    workdir=solver_workdir,
                )
            launch_eval = _evaluate_launch_result(raw_launch)
        except RestoredInputError:
            raise
        except Exception as exc:
            launch_eval = {
                "ok": False,
                "reason": f"Runner raised {type(exc).__name__}: {exc}",
                "raw": None,
            }

        expected_profile = cmeta.get("baseline_profile")
        if not isinstance(expected_profile, Mapping):
            expected_profile = _extract_profile_from_dir(restored_dir)
        else:
            expected_profile = dict(expected_profile)

        observed_profile: dict[str, Any] | None = None
        raw_launch_dict = launch_eval.get("raw")
        if isinstance(raw_launch_dict, Mapping) and isinstance(raw_launch_dict.get("solver_profile"), Mapping):
            observed_profile = dict(raw_launch_dict["solver_profile"])
        if observed_profile is None:
            observed_profile = _extract_profile_from_dir(solver_workdir)

        reader_used = None
        if not launch_eval["ok"]:
            cmp_res = {
                "ok": False,
                "status": "SKIPPED_LAUNCH_FAILED",
                "compared_keys": 0,
                "per_variable": {},
                "failures": [
                    {
                        "reason": "launch_failed",
                        "message": launch_eval["reason"],
                    }
                ],
            }
        else:
            if not list(solver_workdir.glob("*.swn")):
                shutil.copy2(entry_swn, solver_workdir / entry_swn.name)
            raw_expected = json.loads((expected_dir / "expected_records.json").read_text(encoding="utf-8"))
            expected_records = _enrich_legacy_expected_records(raw_expected, expected_dir, entry_swn)
            obs_read = _read_case_tables(solver_workdir, cname, side="observed")
            reader_used = obs_read.get("reader")
            cmp_res = compare_case_records(
                expected_records,
                obs_read["records"],
                expected_profile=expected_profile,
                observed_profile=observed_profile,
                allow_cross_profile=allow_cross_profile,
            )
            if obs_read["issues"]:
                cmp_res["failures"] = obs_read["issues"] + list(cmp_res.get("failures") or [])
                cmp_res["ok"] = False
                _inc = {"empty_expected", "empty_records", "missing_key", "missing_value", "missing_table", "empty_table"}
                cmp_res["status"] = "INCOMPLETE" if all(f.get("reason") in _inc for f in cmp_res["failures"]) else "FAIL"

        exp_hashes_after = {
            fname: _sha256_file(expected_dir / fname) for fname in declared_hashes
        }
        expected_untouched = (exp_hashes_after == declared_hashes)

        case_ok = bool(launch_eval["ok"]) and bool(cmp_res["ok"]) and expected_untouched
        if not case_ok:
            all_ok = False

        case_results[cname] = {
            "ok": case_ok,
            "launch_ok": bool(launch_eval["ok"]),
            "expected_untouched": expected_untouched,
            "reader": reader_used,
            "expected_profile": expected_profile,
            "observed_profile": observed_profile,
            "launch": launch_eval,
            "comparison": cmp_res,
        }

    if not case_results:
        all_ok = False

    report: dict[str, Any] = {
        "ok": all_ok,
        "schema_version": STUDY_SCHEMA_VERSION,
        "study_id": manifest["study_id"],
        "attempt_id": attempt_id,
        "attempt_dir": str(attempt_dir),
        "package_sha256": ver["package_sha256"],
        "external_digest_checked": ver["external_digest_checked"],
        "external_digest_ok": ver["external_digest_ok"],
        "rehearsal_mode": "INTERNAL_REHEARSAL",
        "independent_replication": False,
        "observational_validation": "NOT_PERFORMED",
        "engineering_qualification": "NOT_ESTABLISHED",
        "executed_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cases": case_results,
    }

    rep_json = json.dumps(report, indent=2) + "\n"
    md_lines = [
        f"# Internal Rehearsal Report — `{manifest['study_id']}`",
        "",
        f"- **Attempt ID:** `{attempt_id}`",
        "- **Mode:** `INTERNAL_REHEARSAL` (NOT an independent second-researcher replication)",
        f"- **Overall OK:** `{all_ok}`",
        f"- **Package SHA-256:** `{ver['package_sha256']}`",
        f"- **External digest verified:** `{ver['external_digest_checked']}` (`{ver['external_digest_ok']}`)",
        "- **Observational validation:** `NOT_PERFORMED`",
        "- **Engineering qualification:** `NOT_ESTABLISHED`",
        "",
        "## Cases",
    ]
    for cname, cr in case_results.items():
        pc = (cr["comparison"].get("profile_compatibility") or {}).get("status", "UNKNOWN_PROFILE")
        ep_id = (cr.get("expected_profile") or {}).get("profile_id")
        op_id = (cr.get("observed_profile") or {}).get("profile_id")
        md_lines.append(
            f"- `{cname}`: ok=`{cr['ok']}`, launch_ok=`{cr['launch_ok']}`, "
            f"comparison=`{cr['comparison']['status']}`, profile=`{pc}`, "
            f"expected_untouched=`{cr['expected_untouched']}`"
        )
        if ep_id or op_id:
            md_lines.append(f"  - baseline profile: `{ep_id}` | observed profile: `{op_id}`")
        for f in cr["comparison"].get("failures") or []:
            md_lines.append(f"  - [{f.get('reason')}] {f.get('message', f)}")
    rep_md = "\n".join(md_lines) + "\n"

    (attempt_dir / "rehearsal_report.json").write_text(rep_json, encoding="utf-8")
    (attempt_dir / "rehearsal_report.md").write_text(rep_md, encoding="utf-8")
    (dest / "rehearsal_report.json").write_text(rep_json, encoding="utf-8")
    (dest / "rehearsal_report.md").write_text(rep_md, encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point: ``python -m swanagent.refstudy {verify,rehearse} ...``."""
    ap = argparse.ArgumentParser(description="Verify or rehearse a swan-agent synthetic reference study.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("verify", help="Verify reference study archive SHA-256 and structure")
    p_ver.add_argument("package_zip")
    p_ver.add_argument("--sha256", default=None)

    p_reh = sub.add_parser("rehearse", help="Run clean-room internal rehearsal of a reference study")
    p_reh.add_argument("package_zip")
    p_reh.add_argument("--dest", required=True)
    p_reh.add_argument("--sha256", default=None)
    p_reh.add_argument("--omp-threads", type=int, default=1)
    p_reh.add_argument("--mpi", type=int, default=1)
    p_reh.add_argument(
        "--strict-profile",
        action="store_true",
        help="Fail comparison if baseline and observed solver profiles do not match exactly",
    )

    args = ap.parse_args(argv)
    if args.cmd == "verify":
        res = verify_study_package(args.package_zip, expected_sha256=args.sha256)
        sys.stdout.write(json.dumps(res, indent=2) + "\n")
        return 0 if res["ok"] else 1
    if args.cmd == "rehearse":
        try:
            res = rehearse_reference_study(
                args.package_zip,
                args.dest,
                expected_sha256=args.sha256,
                omp_threads=args.omp_threads,
                mpi=args.mpi,
                allow_cross_profile=not args.strict_profile,
            )
        except Exception as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 1
        sys.stdout.write(json.dumps(res, indent=2) + "\n")
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
