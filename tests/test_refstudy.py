"""RUN-10: Portable offline synthetic reference study, internal rehearsal, and negative controls."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from swanagent.bundle import RestoredInputError
from swanagent.paths import swan_exe
from swanagent.refstudy import (
    STUDY_SCHEMA_VERSION,
    build_reference_study,
    compare_case_records,
    rehearse_reference_study,
    verify_study_package,
)


def _make_fake_flat_case(case_dir: Path) -> Path:
    """Create a minimal synthetic flat-deck SWAN case directory for offline unit tests."""
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "flat.swn").write_text(
        "PROJ 'flat' 'A1'\n"
        "CGRID 0. 0. 0. 4000. 4000. 40 40 CIRCLE 36 0.03 1. 37\n"
        "INPGRID BOTTOM 0. 0. 0. 1 1 4000. 4000.\n"
        "READINP BOTTOM 1. 'flat.bot' 3 0 FREE\n"
        "POINTS 'PTS' 2000. 2000.\n"
        "TABLE 'PTS' HEAD 'pts.tab' XP YP DEP HS TPS DIR\n"
        "COMPUTE\n"
        "STOP\n",
        encoding="utf-8",
    )
    (case_dir / "flat.bot").write_text("50.0 50.0\n50.0 50.0\n", encoding="utf-8")
    (case_dir / "PTS.names").write_text("C\n", encoding="utf-8")
    (case_dir / "pts.tab").write_text(
        "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n"
        "% Xp Yp Depth Hsig TPsmoo Dir\n"
        "% [m] [m] [m] [m] [sec] [degr]\n%\n"
        "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n",
        encoding="utf-8",
    )
    (case_dir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
    return case_dir


def test_build_and_verify_portable_study_no_personal_paths_or_creds(tmp_path):
    src_flat = _make_fake_flat_case(tmp_path / "src" / "flat")
    # Drop a credential file next to source to verify it is excluded
    (src_flat / ".cdsapirc").write_text("url: https://example\nkey: secret-token\n", encoding="utf-8")

    pkg_zip = tmp_path / "out" / "study_flat.zip"
    info = build_reference_study(
        {"flat": src_flat},
        pkg_zip,
        study_id="run10-flat-test",
    )
    assert info["schema_version"] == STUDY_SCHEMA_VERSION
    assert info["package_zip"].exists()
    assert info["sha256_file"].exists()
    assert len(info["package_sha256"]) == 64

    # Verify external SHA-256 and package structure
    ver = verify_study_package(info["package_zip"], expected_sha256=info["package_sha256"])
    assert ver["ok"] is True
    manifest = ver["manifest"]
    assert manifest["observational_validation"] == "NOT_PERFORMED"
    assert manifest["engineering_qualification"] == "NOT_ESTABLISHED"
    assert manifest["independent_replication_status"] == "PENDING_SECOND_RESEARCHER"
    assert "flat" in manifest["cases"]

    # Ensure no credential or user home path leaked into text files inside zip
    import zipfile

    home_str = str(Path.home())
    with zipfile.ZipFile(info["package_zip"], "r") as zf:
        names = zf.namelist()
        assert "README.md" in names
        assert "REPLICATION_REPORT_TEMPLATE.md" in names
        assert "study_manifest.json" in names
        assert not any(".cdsapirc" in n for n in names)
        for n in names:
            if n.endswith((".md", ".json", ".txt")):
                body = zf.read(n).decode("utf-8", errors="replace")
                assert "secret-token" not in body
                if len(home_str) > 3:
                    assert home_str not in body


def test_internal_rehearsal_with_original_source_removed_and_negative_controls(tmp_path):
    src_flat = _make_fake_flat_case(tmp_path / "orig_src" / "flat")
    pkg_zip = tmp_path / "pkg" / "study_flat.zip"
    info = build_reference_study({"flat": src_flat}, pkg_zip, study_id="run10-rehearsal-test")

    # Remove original source completely before rehearsing
    shutil.rmtree(tmp_path / "orig_src")
    assert not src_flat.exists()

    # Fake solver that writes identical pts.tab & norm_end into its workdir
    calls: list[Path] = []

    def fake_runner(workdir: Path, swn_name: str, **_kw):
        calls.append(workdir)
        (workdir / "pts.tab").write_text(
            "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n"
            "% Xp Yp Depth Hsig TPsmoo Dir\n"
            "% [m] [m] [m] [m] [sec] [degr]\n%\n"
            "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n",
            encoding="utf-8",
        )
        (workdir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0}

    rehearsal_dir = tmp_path / "clean_room"
    rep = rehearse_reference_study(
        info["package_zip"],
        rehearsal_dir,
        expected_sha256=info["package_sha256"],
        runner=fake_runner,
    )
    assert rep["ok"] is True
    assert rep["rehearsal_mode"] == "INTERNAL_REHEARSAL"
    assert rep["independent_replication"] is False
    assert rep["observational_validation"] == "NOT_PERFORMED"
    assert rep["engineering_qualification"] == "NOT_ESTABLISHED"
    assert len(calls) == 1
    assert (rehearsal_dir / "rehearsal_report.json").exists()
    assert (rehearsal_dir / "rehearsal_report.md").exists()

    # Negative control 1: mutate required input in disposable copy -> 0 solver calls
    neg1_calls: list[Path] = []

    def mutating_hook(restored_dir: Path) -> None:
        (restored_dir / "flat.bot").write_text("999.0 999.0\n999.0 999.0\n", encoding="utf-8")

    with pytest.raises(RestoredInputError):
        rehearse_reference_study(
            info["package_zip"],
            tmp_path / "neg1_mutated",
            expected_sha256=info["package_sha256"],
            runner=lambda wd, swn, **kw: neg1_calls.append(wd) or {"ok": True},
            post_restore_hook=mutating_hook,
        )
    assert len(neg1_calls) == 0

    # Negative control 2: perturbed output beyond tolerance -> comparison fails
    def perturbed_runner(workdir: Path, swn_name: str, **_kw):
        (workdir / "pts.tab").write_text(
            "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n"
            "% Xp Yp Depth Hsig TPsmoo Dir\n"
            "% [m] [m] [m] [m] [sec] [degr]\n%\n"
            "2000.0000 2000.0000 50.0000 1.25000 7.9580 270.000\n",
            encoding="utf-8",
        )
        (workdir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0}

    rep_neg2 = rehearse_reference_study(
        info["package_zip"],
        tmp_path / "neg2_perturbed",
        expected_sha256=info["package_sha256"],
        runner=perturbed_runner,
    )
    assert rep_neg2["ok"] is False
    assert rep_neg2["cases"]["flat"]["comparison"]["status"] == "FAIL"
    f0 = rep_neg2["cases"]["flat"]["comparison"]["failures"][0]
    assert f0["variable"] == "hs"
    assert f0["residual"] > f0["limit"]

    # Negative control 3: missing required output table -> INCOMPLETE
    def missing_table_runner(workdir: Path, swn_name: str, **_kw):
        (workdir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0}

    rep_neg3 = rehearse_reference_study(
        info["package_zip"],
        tmp_path / "neg3_missing_table",
        expected_sha256=info["package_sha256"],
        runner=missing_table_runner,
    )
    assert rep_neg3["ok"] is False
    assert rep_neg3["cases"]["flat"]["comparison"]["status"] == "INCOMPLETE"


def test_live_swan_flat_reference_study_internal_rehearsal(tmp_path):
    """Live SWAN clean-room internal rehearsal of the flat synthetic case."""
    try:
        swan_exe()
    except FileNotFoundError:
        pytest.skip("SWAN executable not available")

    from swanagent.pipeline import run_request

    src_dir = tmp_path / "source_flat"
    req = dict(
        name="flat",
        map=False,
        domain=dict(length=[4000, 4000], resolution=100),
        bathymetry=dict(depth=50),
        waves=dict(hs=1.0, tp=8, dir=270, spread=10),
        physics="propagation",
        points=[dict(name="C", x=2000, y=2000)],
    )
    out = run_request(req, src_dir, omp_threads=1, mpi=1)
    assert out.status == "PASS", out.report_text()

    pkg_zip = tmp_path / "dist" / "flat_reference_study.zip"
    info = build_reference_study({"flat": src_dir}, pkg_zip, study_id="run10-live-flat")

    # Remove original source directory so rehearsal cannot touch it
    shutil.rmtree(src_dir)
    assert not src_dir.exists()

    rehearsal_dir = tmp_path / "clean_room_live"
    rep = rehearse_reference_study(
        info["package_zip"],
        rehearsal_dir,
        expected_sha256=info["package_sha256"],
        omp_threads=1,
        mpi=1,
    )
    assert rep["ok"] is True, json.dumps(rep, indent=2)
    assert rep["rehearsal_mode"] == "INTERNAL_REHEARSAL"
    assert rep["cases"]["flat"]["comparison"]["status"] == "PASS"
    assert rep["cases"]["flat"]["expected_untouched"] is True
