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
without deleting prior evidence, validates launch success explicitly, and
verifies declared baseline SHA-256 digests before and after execution.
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

# Default candidate same-profile tolerances (mirrors RUN-05 CANDIDATE_POLICY;
# delegates directly to swanagent.tolerances when present).
_FALLBACK_POLICY: dict[str, Any] = {
    "policy_version": "0.3.0-candidate.1",
    "review_status": "candidate",
    "negligible_hs_m": 0.01,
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


def _evaluate_launch_result(launch_res: Any) -> dict[str, Any]:
    """Normalize built-in and injected runner return contracts (R10-01).

    Requires an affirmative success indicator and zero conflicting failure
    signals. Rejects None, non-mappings, ok=False, nonzero returncode, and
    non-passing status strings.
    """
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


def _extract_case_records(run_dir: Path, case_name: str) -> list[dict[str, Any]]:
    swn_files = sorted(run_dir.glob("*.swn"))
    if not swn_files:
        raise FileNotFoundError(f"No .swn file found in {run_dir}")
    tables = summarize(run_dir, swn_files[0].name)
    records: list[dict[str, Any]] = []
    for tbl in tables:
        for row in tbl.rows:
            rec: dict[str, Any] = {
                "key": f"{case_name}:{tbl.file}:{row.name}",
                "table": tbl.file,
                "point": row.name,
                "x": row.x,
                "y": row.y,
                "hs": row.hs,
                "period": row.period,
                "direction": row.direction,
                "wet": row.hs is not None,
                "units": {"hs": "m", "period": "s", "direction": "deg", "depth": "m"},
            }
            if row.extra and "DEP" in row.extra:
                rec["depth"] = row.extra["DEP"]
            records.append(rec)
    return records


def compare_case_records(
    expected: Sequence[Mapping[str, Any]],
    observed: Sequence[Mapping[str, Any]],
    *,
    expected_profile: Mapping[str, Any] | None = None,
    observed_profile: Mapping[str, Any] | None = None,
    allow_cross_profile: bool = True,
) -> dict[str, Any]:
    """Compare expected vs observed case records (delegates to swanagent.tolerances if installed)."""
    try:
        from . import tolerances as tol

        return tol.compare_records(
            expected,
            observed,
            expected_profile=expected_profile,
            observed_profile=observed_profile,
            allow_cross_profile=allow_cross_profile,
        )
    except ImportError:
        pass

    # Standalone compatible fallback when RUN-05 module is not yet merged on this branch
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
        if bool(er.get("wet", True)) != bool(or_.get("wet", True)):
            failures.append({"reason": "wet_dry_mismatch", "key": k, "message": f"Wet/dry mismatch at {k!r}"})
            continue
        e_hs, o_hs = er.get("hs"), or_.get("hs")
        max_hs = max(abs(float(e_hs)), abs(float(o_hs))) if (e_hs is not None and o_hs is not None) else None
        for vname, spec in var_specs.items():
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
                    "variable": vname,
                    "expected": fv_e,
                    "observed": fv_o,
                    "residual": residual,
                    "limit": limit,
                    "message": f"{vname} at {k!r} exceeded tolerance ({residual:.6g} > {limit:.6g})",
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

            # Export portable offline bundle (copies all inputs, excludes credentials, sanitizes paths)
            export_bundle(
                [src_dir],
                bundle_dir,
                zip_archive=False,
                name=f"{study_id}-{cname}",
                include_large_data=True,
                include_figures=False,
                notes=f"Synthetic reference case {cname}",
            )

            # Extract normalized expected records and snapshot raw .tab files (read-only baseline)
            expected_records = _extract_case_records(src_dir, cname)
            if not expected_records:
                raise ValueError(f"Case {cname!r} produced zero expected point records from {src_dir}")
            rec_path = expected_dir / "expected_records.json"
            rec_path.write_text(json.dumps(expected_records, indent=2) + "\n", encoding="utf-8")

            expected_files: dict[str, str] = {
                "expected_records.json": _sha256_file(rec_path),
            }
            for tab in sorted(src_dir.glob("*.tab")):
                dst_tab = expected_dir / tab.name
                shutil.copy2(tab, dst_tab)
                expected_files[tab.name] = _sha256_file(dst_tab)

            manifest_cases[cname] = {
                "bundle_relpath": f"cases/{cname}/bundle",
                "expected_relpath": f"cases/{cname}/expected",
                "expected_records_count": len(expected_records),
                "expected_files_sha256": expected_files,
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

        # Deterministic sorted zip packaging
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


def verify_study_package(
    package_zip: str | Path,
    *,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify archive SHA-256 (if supplied or sidecar present), structure, and declared baseline SHA-256s (R10-03)."""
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
                    if isinstance(exp_count, bool) or not isinstance(exp_count, int) or exp_count < 1:
                        errors.append(f"Case {cname!r} has invalid expected_records_count: {exp_count!r}")
                    if not isinstance(exp_hashes, dict) or not exp_hashes:
                        errors.append(f"Case {cname!r} missing expected_files_sha256 inventory")
                        continue
                    if "expected_records.json" not in exp_hashes:
                        errors.append(f"Case {cname!r} missing required expected_records.json digest")
                    if not any(fname.lower().endswith(".tab") for fname in exp_hashes):
                        errors.append(f"Case {cname!r} missing required .tab baseline file in expected_files_sha256")

                    prefix = exp_rel.rstrip("/")
                    for fname, declared_sha in sorted(exp_hashes.items()):
                        member = f"{prefix}/{fname}"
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
                                elif isinstance(exp_count, int) and not isinstance(exp_count, bool) and len(recs) != exp_count:
                                    errors.append(
                                        f"Case {cname!r} expected_records_count mismatch: "
                                        f"declared={exp_count}, actual={len(recs)}"
                                    )
                            except Exception as exc:
                                errors.append(f"Case {cname!r} invalid expected_records.json: {exc}")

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

    # R10-02: exclusive attempt directory preserves all prior evidence under dest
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

        # R10-03: verify staged expected/ bytes against declared manifest SHA-256s BEFORE execution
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

        # Fresh, exclusive solver workdir for this attempt (never inherits old .tab files)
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
                    return {"ok": out.status == "PASS", "status": out.status, "version": (out.run or {}).get("version")}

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

        # R10-01: never let matching outputs mask a failed launch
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
            expected_records = json.loads((expected_dir / "expected_records.json").read_text(encoding="utf-8"))
            obs_records = _extract_case_records(solver_workdir, cname)
            cmp_res = compare_case_records(expected_records, obs_records, allow_cross_profile=True)

        # R10-03: re-verify expected/ files against manifest after execution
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
        md_lines.append(
            f"- `{cname}`: ok=`{cr['ok']}`, launch_ok=`{cr['launch_ok']}`, "
            f"comparison=`{cr['comparison']['status']}`, expected_untouched=`{cr['expected_untouched']}`"
        )
    rep_md = "\n".join(md_lines) + "\n"

    # Write per-attempt reports (preserved across attempts) and latest summary at dest root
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
            )
        except Exception as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 1
        sys.stdout.write(json.dumps(res, indent=2) + "\n")
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
