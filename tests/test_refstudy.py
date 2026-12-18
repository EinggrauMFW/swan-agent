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
    assert rep["cases"]["flat"]["comparison"]["profile_compatibility"]["status"] == "EXACT_PROFILE"
    assert rep["cases"]["flat"]["expected_profile"] is not None
    assert rep["cases"]["flat"]["observed_profile"] is not None
    assert rep["cases"]["flat"]["expected_untouched"] is True


# ---------------------------------------------------------------------------
# Permanent regression tests for R10-01, R10-02, R10-03
# ---------------------------------------------------------------------------

import zipfile


def _repack_zip(src_zip: Path, dst_zip: Path, mutator) -> Path:
    with zipfile.ZipFile(src_zip, "r") as zin, zipfile.ZipFile(dst_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        mutator(zin, zout)
    return dst_zip


@pytest.mark.parametrize(
    "bad_result",
    [
        {"ok": False, "status": "FAIL", "returncode": 1},
        {"ok": False, "returncode": 0},
        {"ok": True, "returncode": 1},
        {"ok": True, "status": "FAIL"},
        {"status": "ERROR"},
        {},
        None,
    ],
)
def test_r10_01_failed_or_conflicting_launch_never_masked_by_matching_table(tmp_path, bad_result):
    src_flat = _make_fake_flat_case(tmp_path / "src" / "flat")
    table_bytes = (src_flat / "pts.tab").read_bytes()
    pkg = tmp_path / "study.zip"
    build_reference_study({"flat": src_flat}, pkg, study_id="r10-01-test")

    def bad_runner(wd: Path, _swn: str):
        (wd / "pts.tab").write_bytes(table_bytes)
        (wd / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return bad_result

    rep = rehearse_reference_study(pkg, tmp_path / "run", runner=bad_runner)
    assert rep["ok"] is False
    assert rep["cases"]["flat"]["ok"] is False
    assert rep["cases"]["flat"]["launch_ok"] is False
    assert rep["cases"]["flat"]["comparison"]["status"] == "SKIPPED_LAUNCH_FAILED"


def test_r10_01_runner_exception_mixed_cases_and_cli_nonzero(tmp_path, monkeypatch):
    from swanagent import pipeline
    from swanagent.refstudy import main as ref_main

    src_a = _make_fake_flat_case(tmp_path / "src" / "case_a")
    src_b = _make_fake_flat_case(tmp_path / "src" / "case_b")
    table_bytes = (src_a / "pts.tab").read_bytes()
    pkg = tmp_path / "two_case.zip"
    build_reference_study({"case_a": src_a, "case_b": src_b}, pkg, study_id="r10-01-two")

    # Runner raises on case_b while case_a succeeds -> overall ok=False, no success report
    def mixed_runner(wd: Path, _swn: str):
        (wd / "pts.tab").write_bytes(table_bytes)
        (wd / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        if wd.name == "case_b":
            raise RuntimeError("solver crashed")
        return {"ok": True, "returncode": 0}

    rep = rehearse_reference_study(pkg, tmp_path / "mixed_run", runner=mixed_runner)
    assert rep["ok"] is False
    assert rep["cases"]["case_a"]["ok"] is True
    assert rep["cases"]["case_b"]["ok"] is False
    assert rep["cases"]["case_b"]["launch_ok"] is False

    # Mocked default pipeline failure exits nonzero via CLI without needing SWAN
    class _FakeOutcome:
        status = "FAIL"
        run = {"version": "41.51AB"}

    monkeypatch.setattr(pipeline, "run_spec", lambda **kw: _FakeOutcome())
    rc = ref_main(["rehearse", str(pkg), "--dest", str(tmp_path / "cli_fail")])
    assert rc != 0


def test_r10_02_stale_tables_isolated_and_prior_attempts_preserved(tmp_path):
    src_flat = _make_fake_flat_case(tmp_path / "src" / "flat")
    table_bytes = (src_flat / "pts.tab").read_bytes()
    pkg = tmp_path / "study.zip"
    build_reference_study({"flat": src_flat}, pkg, study_id="r10-02-test")

    # Seed matching old table directly in dest/workdir/flat/pts.tab
    dest = tmp_path / "rehearsal_root"
    old_tab = dest / "workdir" / "flat" / "pts.tab"
    old_tab.parent.mkdir(parents=True, exist_ok=True)
    old_tab.write_bytes(table_bytes)
    marker = dest / "unpacked" / "keep_me.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("preserve-prior-evidence\n", encoding="utf-8")

    def no_output(wd: Path, _swn: str):
        return {"ok": True, "returncode": 0}

    rep1 = rehearse_reference_study(pkg, dest, runner=no_output)
    assert rep1["ok"] is False
    assert rep1["cases"]["flat"]["comparison"]["status"] == "INCOMPLETE"
    assert old_tab.read_bytes() == table_bytes
    assert marker.read_text(encoding="utf-8") == "preserve-prior-evidence\n"
    attempt1_dir = Path(rep1["attempt_dir"])
    assert (attempt1_dir / "rehearsal_report.json").is_file()

    # Now run a successful attempt into the same parent, then a third no-output attempt
    def good_runner(wd: Path, _swn: str):
        (wd / "pts.tab").write_bytes(table_bytes)
        (wd / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0}

    rep2 = rehearse_reference_study(pkg, dest, runner=good_runner)
    assert rep2["ok"] is True
    attempt2_dir = Path(rep2["attempt_dir"])
    assert attempt2_dir != attempt1_dir

    rep3 = rehearse_reference_study(pkg, dest, runner=no_output)
    assert rep3["ok"] is False
    assert rep3["cases"]["flat"]["comparison"]["status"] == "INCOMPLETE"
    # Prior successful attempt's report & outputs remain intact
    assert json.loads((attempt2_dir / "rehearsal_report.json").read_text(encoding="utf-8"))["ok"] is True


def test_r10_03_baseline_sha256_verified_and_tampering_rejected_before_launch(tmp_path):
    from swanagent.refstudy import main as ref_main

    src_flat = _make_fake_flat_case(tmp_path / "src" / "flat")
    pkg = tmp_path / "original.zip"
    info = build_reference_study({"flat": src_flat}, pkg, study_id="r10-03-test")

    # Unmodified package passes with correct SHA, without sidecar, and fails with wrong external SHA
    assert verify_study_package(pkg, expected_sha256=info["package_sha256"])["ok"] is True
    assert verify_study_package(pkg, expected_sha256="0" * 64)["ok"] is False
    no_sidecar = tmp_path / "copy_no_sidecar.zip"
    shutil.copy2(pkg, no_sidecar)
    v_ns = verify_study_package(no_sidecar)
    assert v_ns["ok"] is True and v_ns["external_digest_checked"] is False

    # 1. Trailing whitespace in expected_records.json (even with recomputed outer SHA)
    ws_zip = _repack_zip(
        pkg,
        tmp_path / "ws_mutated.zip",
        lambda zin, zout: [
            zout.writestr(m.filename, zin.read(m) + (b" " if m.filename.endswith("expected_records.json") else b""))
            for m in zin.infolist()
        ],
    )
    recomputed_outer = hashlib.sha256(ws_zip.read_bytes()).hexdigest()
    v_ws = verify_study_package(ws_zip, expected_sha256=recomputed_outer)
    assert v_ws["ok"] is False and any("expected_records.json" in e for e in v_ws["errors"])
    assert ref_main(["verify", str(ws_zip), "--sha256", recomputed_outer]) != 0

    # Runner spy confirms 0 solver calls on tampered baseline
    calls: list[Path] = []
    with pytest.raises(RuntimeError):
        rehearse_reference_study(ws_zip, tmp_path / "reh_ws", expected_sha256=recomputed_outer, runner=lambda wd, s: calls.append(wd))
    assert len(calls) == 0

    # 2. Mutated raw .tab baseline
    tab_zip = _repack_zip(
        pkg,
        tmp_path / "tab_mutated.zip",
        lambda zin, zout: [
            zout.writestr(m.filename, zin.read(m) + (b"\n" if "/expected/" in m.filename and m.filename.endswith(".tab") else b""))
            for m in zin.infolist()
        ],
    )
    assert verify_study_package(tab_zip)["ok"] is False

    # 3. Missing declared baseline member
    miss_zip = _repack_zip(
        pkg,
        tmp_path / "miss_member.zip",
        lambda zin, zout: [
            zout.writestr(m.filename, zin.read(m))
            for m in zin.infolist()
            if not (m.filename.endswith("expected_records.json"))
        ],
    )
    assert verify_study_package(miss_zip)["ok"] is False

    # 4. Duplicate ZIP member
    def _dup_mutator(zin, zout):
        for m in zin.infolist():
            data = zin.read(m)
            zout.writestr(m.filename, data)
            if m.filename.endswith("expected_records.json"):
                zout.writestr(m.filename, data)

    dup_zip = _repack_zip(pkg, tmp_path / "dup_member.zip", _dup_mutator)
    assert verify_study_package(dup_zip)["ok"] is False

    # 5. Mismatched expected_records_count in manifest
    def _count_mutator(zin, zout):
        for m in zin.infolist():
            data = zin.read(m)
            if m.filename == "study_manifest.json":
                man = json.loads(data.decode("utf-8"))
                man["cases"]["flat"]["expected_records_count"] = 99
                data = json.dumps(man, indent=2).encode("utf-8")
            zout.writestr(m.filename, data)

    cnt_zip = _repack_zip(pkg, tmp_path / "bad_count.zip", _count_mutator)
    assert verify_study_package(cnt_zip)["ok"] is False


# ---------------------------------------------------------------------------
# Permanent regression tests for R10-03B (complete baseline inventory) & R10-04 (real units)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["omit_digest", "omit_and_mutate", "remove_member_and_digest", "extra_untracked"])
def test_r10_03b_complete_two_table_inventory_and_zero_launches(tmp_path, mode):
    from swanagent.refstudy import main as ref_main

    src = _make_fake_flat_case(tmp_path / "src")
    deck = src / "flat.swn"
    deck.write_text(
        deck.read_text(encoding="utf-8").replace("COMPUTE", "TABLE 'PTS' HEAD 'second.tab' XP YP DEP HS TPS DIR\nCOMPUTE"),
        encoding="utf-8",
    )
    shutil.copyfile(src / "pts.tab", src / "second.tab")

    good = tmp_path / "good.zip"
    build_reference_study({"flat": src}, good, study_id="r10-03b-two")
    assert verify_study_package(good)["ok"] is True

    bad = tmp_path / f"bad_{mode}.zip"

    def _mutate(zin, zout):
        man = json.loads(zin.read("study_manifest.json").decode("utf-8"))
        meta = man["cases"]["flat"]
        hashes = meta["expected_files_sha256"]
        target = meta["expected_relpath"] + "/pts.tab"
        if mode in ("omit_digest", "omit_and_mutate", "remove_member_and_digest"):
            hashes.pop("pts.tab")
        for m in zin.infolist():
            if mode == "remove_member_and_digest" and m.filename == target:
                continue
            data = zin.read(m)
            if m.filename == "study_manifest.json":
                data = json.dumps(man, indent=2).encode("utf-8")
            if m.filename == target and mode == "omit_and_mutate":
                data += b" "
            zout.writestr(m.filename, data)
        if mode == "extra_untracked":
            zout.writestr(meta["expected_relpath"] + "/untracked.tab", b"extra\n")

    _repack_zip(good, bad, _mutate)
    outer = hashlib.sha256(bad.read_bytes()).hexdigest()

    for sha in (None, outer):
        res = verify_study_package(bad, expected_sha256=sha)
        assert res["ok"] is False, (mode, res)
        err_txt = " ".join(res["errors"])
        assert "flat" in err_txt
        assert ("untracked.tab" if mode == "extra_untracked" else "pts.tab") in err_txt

    assert ref_main(["verify", str(bad), "--sha256", outer]) != 0
    assert ref_main(["rehearse", str(bad), "--sha256", outer, "--dest", str(tmp_path / f"cli_{mode}")]) != 0

    calls: list[Path] = []
    with pytest.raises(RuntimeError):
        rehearse_reference_study(bad, tmp_path / f"reh_{mode}", expected_sha256=outer, runner=lambda wd, s: calls.append(wd))
    assert len(calls) == 0


@pytest.mark.parametrize(
    "old,new,expected_reason",
    [
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [m] [m] [ft] [sec] [degr]", "unit_mismatch"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [m] [m] [m] [min] [degr]", "unit_mismatch"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [m] [m] [m] [sec] [rad]", "unit_mismatch"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [m] [ft] [m] [sec] [degr]", "unit_mismatch"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [ft] [m] [m] [m] [sec] [degr]", "unsupported_coordinate_unit"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [ft] [m] [m] [sec] [degr]", "unsupported_coordinate_unit"),
        ("% [m] [m] [m] [m] [sec] [degr]", "% [m] [m] [m] [ ] [sec] [degr]", "missing_unit"),
        ("2000.0000 2000.0000", "3000.0000 2000.0000", "location_mismatch"),
    ],
)
def test_r10_04_rehearsal_enforces_real_header_units_and_coords(tmp_path, old, new, expected_reason):
    src = _make_fake_flat_case(tmp_path / "src")
    pkg = tmp_path / "study.zip"
    build_reference_study({"flat": src}, pkg, study_id="r10-04-units")
    orig_tab = (src / "pts.tab").read_text(encoding="utf-8")
    assert old in orig_tab

    def _run(tag: str, text: str):
        def _runner(wd: Path, _swn: str):
            (wd / "pts.tab").write_text(text, encoding="utf-8")
            (wd / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
            return {"ok": True, "returncode": 0}
        return rehearse_reference_study(pkg, tmp_path / tag, runner=_runner)

    # Alias control ([metre] / [s] / [deg]) passes
    alias_tab = orig_tab.replace("% [m] [m] [m] [m] [sec] [degr]", "% [metre] [m] [m] [m] [s] [deg]")
    assert _run("alias_ok", alias_tab)["ok"] is True

    # Mutated unit / coordinate fails while keeping launch_ok=True and expected_untouched=True
    rep = _run("mutated", orig_tab.replace(old, new, 1))
    case = rep["cases"]["flat"]
    assert case["launch_ok"] is True and case["expected_untouched"] is True
    assert rep["ok"] is False and case["ok"] is False
    assert case["comparison"]["ok"] is False
    assert any(f["reason"] == expected_reason for f in case["comparison"]["failures"]), case["comparison"]["failures"]


# ---------------------------------------------------------------------------
# Permanent regression tests for R10-04B (legacy baseline semantic consistency)
# ---------------------------------------------------------------------------


def _build_legacy_variant(
    tmp_path: Path,
    *,
    raw_header: str | None = None,
    saved_units: dict | None = None,
    saved_coord_system: str | None = None,
    omit_saved_keys: tuple[str, ...] = ("x", "y"),
    extra_case: bool = False,
) -> tuple[Path, str, bytes]:
    src = _make_fake_flat_case(tmp_path / "flat_src")
    observed = (src / "pts.tab").read_bytes()
    cases = {"flat": src}
    if extra_case:
        cases["alpha_ok"] = _make_fake_flat_case(tmp_path / "alpha_src")
    original = tmp_path / "orig.zip"
    build_reference_study(cases, original, study_id="r10-04b-legacy")
    assert verify_study_package(original)["ok"] is True

    with zipfile.ZipFile(original, "r") as z:
        members = {n: z.read(n) for n in z.namelist()}

    manifest = json.loads(members["study_manifest.json"].decode("utf-8"))
    meta = manifest["cases"]["flat"]
    prefix = meta["expected_relpath"] + "/"
    records = json.loads(members[prefix + "expected_records.json"].decode("utf-8"))
    rec = records[0]
    if saved_coord_system is None:
        rec.pop("coord_system", None)
    else:
        rec["coord_system"] = saved_coord_system
    for k in omit_saved_keys:
        rec["units"].pop(k, None)
    if saved_units:
        for k, v in saved_units.items():
            if v is None:
                rec["units"].pop(k, None)
            else:
                rec["units"][k] = v
    members[prefix + "expected_records.json"] = json.dumps(records).encode("utf-8")

    if raw_header is not None:
        raw_txt = members[prefix + "pts.tab"].decode("utf-8")
        members[prefix + "pts.tab"] = raw_txt.replace("% [m] [m] [m] [m] [sec] [degr]", raw_header, 1).encode("utf-8")

    for name in ("expected_records.json", "pts.tab"):
        meta["expected_files_sha256"][name] = hashlib.sha256(members[prefix + name]).hexdigest()
    members["study_manifest.json"] = json.dumps(manifest).encode("utf-8")

    pkg = tmp_path / "legacy_variant.zip"
    with zipfile.ZipFile(pkg, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, contents in members.items():
            z.writestr(name, contents)
    return pkg, hashlib.sha256(pkg.read_bytes()).hexdigest(), observed


@pytest.mark.parametrize(
    "saved_units",
    [
        {"hs": "m"},
        {"hs": None},
        {"hs": "metre", "period": "s", "direction": "deg"},
    ],
    ids=["consistent", "omitted-hs", "valid-aliases"],
)
def test_r10_04b_legacy_valid_omissions_and_aliases_pass(tmp_path, saved_units):
    pkg, digest, observed = _build_legacy_variant(tmp_path, saved_units=saved_units)
    assert verify_study_package(pkg, expected_sha256=digest)["ok"] is True

    calls: list[str] = []

    def runner(wd: Path, name: str):
        calls.append(name)
        (wd / "pts.tab").write_bytes(observed)
        (wd / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0}

    rep = rehearse_reference_study(pkg, tmp_path / "run", runner=runner, expected_sha256=digest)
    assert rep["ok"] is True and len(calls) == 1
    assert rep["cases"]["flat"]["expected_untouched"] is True
    assert hashlib.sha256(pkg.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    "raw_header,saved_units,saved_cs,token",
    [
        ("% [m] [m] [m] [ft] [sec] [degr]", {"hs": "m"}, None, "hs"),
        ("% [m] [m] [m] [m] [sec] [degr]", {"hs": "ft"}, None, "hs"),
        ("% [m] [m] [m] [m] [min] [degr]", {"period": "s"}, None, "period"),
        ("% [m] [m] [m] [m] [sec] [rad]", {"direction": "deg"}, None, "direction"),
        ("% [m] [m] [ft] [m] [sec] [degr]", {"depth": "m"}, None, "depth"),
        ("% [ft] [m] [m] [m] [sec] [degr]", {"x": "m"}, None, "x"),
        ("% [m] [ft] [m] [m] [sec] [degr]", {"y": "m"}, None, "y"),
        ("% [m] [m] [m] [ ] [sec] [degr]", {"hs": "m"}, None, "hs"),
        ("% [m] [m] [m] [m] [sec] [degr]", {"hs": "m"}, "spherical", "coord_system"),
    ],
)
def test_r10_04b_legacy_semantic_conflicts_rejected_before_launch(
    tmp_path, capsys, raw_header, saved_units, saved_cs, token
):
    from swanagent.refstudy import main as ref_main

    pkg, digest, observed = _build_legacy_variant(
        tmp_path,
        raw_header=raw_header,
        saved_units=saved_units,
        saved_coord_system=saved_cs,
        extra_case=True,
    )

    # Fails both without external digest and with matching recomputed digest
    for outer in (None, digest):
        ver = verify_study_package(pkg, expected_sha256=outer)
        assert ver["ok"] is False, ver
        err = " ".join(ver["errors"]).lower()
        assert "flat" in err and "pts.tab" in err and token in err, err

    # Zero solver calls even for the first valid case ("alpha_ok")
    calls: list[str] = []

    def spy_runner(wd: Path, name: str):
        calls.append(name)
        (wd / "pts.tab").write_bytes(observed)
        return {"ok": True, "returncode": 0}

    with pytest.raises(RuntimeError, match="(?i)pts[.]tab"):
        rehearse_reference_study(pkg, tmp_path / "run", runner=spy_runner, expected_sha256=digest)
    assert calls == []

    # CLI verify & rehearse both exit nonzero without traceback
    capsys.readouterr()
    rc_v = ref_main(["verify", str(pkg), "--sha256", digest])
    out_v = capsys.readouterr()
    assert rc_v != 0 and json.loads(out_v.out)["ok"] is False
    assert "pts.tab" in out_v.out and "Traceback" not in out_v.err

    rc_r = ref_main(["rehearse", str(pkg), "--sha256", digest, "--dest", str(tmp_path / "cli_run")])
    out_r = capsys.readouterr()
    assert rc_r != 0 and "pts.tab" in out_r.err and "Traceback" not in out_r.err
    assert not (tmp_path / "cli_run" / "rehearsal_report.json").exists()
    assert hashlib.sha256(pkg.read_bytes()).hexdigest() == digest


def test_profile_from_solver_identity_and_rehearsal_profile_compatibility(tmp_path):
    from swanagent.refstudy import profile_from_solver_identity

    sha_win = "a" * 64
    sha_lin = "b" * 64
    win_solver = {
        "schema": "swan_runner.solver_identity/1",
        "exe": {
            "locator": str(Path.home() / "secret_dir" / "swan.exe"),
            "sha256": sha_win,
            "sha256_after": sha_win,
            "state": "present",
        },
        "version": {"reported": "41.51AB", "source": "PRINT"},
        "build": "omp",
        "mode": {
            "requested": {"mpi": 1, "omp_threads": 1},
            "effective": {"mpi": 1, "omp_threads": "1"},
        },
        "platform": "windows-amd64",
        "python": "3.13",
    }
    prof_win = profile_from_solver_identity(win_solver)
    assert prof_win is not None
    assert prof_win["profile_id"] == f"windows-amd64-swan41.51AB-omp1-mpi1-{sha_win[:12]}"
    assert prof_win["omp_threads"] == 1 and isinstance(prof_win["omp_threads"], int)
    assert prof_win["mpi"] == 1
    assert "locator" not in prof_win
    assert "secret_dir" not in json.dumps(prof_win)

    # Unstable exe hash or invalid threads rejected
    bad_solver = json.loads(json.dumps(win_solver))
    bad_solver["exe"]["sha256_after"] = sha_lin
    assert profile_from_solver_identity(bad_solver) is None

    bad_threads = json.loads(json.dumps(win_solver))
    bad_threads["mode"]["effective"]["omp_threads"] = True
    assert profile_from_solver_identity(bad_threads) is None

    # Build study with outcome.json -> baseline_profile captured in manifest without local paths
    src_flat = _make_fake_flat_case(tmp_path / "src" / "flat")
    (src_flat / "outcome.json").write_text(
        json.dumps({"run": {"solver": win_solver}}, indent=2),
        encoding="utf-8",
    )
    pkg_zip = tmp_path / "pkg" / "study_profiles.zip"
    info = build_reference_study({"flat": src_flat}, pkg_zip, study_id="run10-profiles-test")
    ver = verify_study_package(info["package_zip"], expected_sha256=info["package_sha256"])
    assert ver["ok"] is True
    assert ver["manifest"]["cases"]["flat"]["baseline_profile"] == prof_win

    tab_body = (src_flat / "pts.tab").read_text(encoding="utf-8")

    # 1. Exact matching observed profile -> EXACT_PROFILE
    def same_profile_runner(workdir: Path, swn_name: str, **_kw):
        (workdir / "pts.tab").write_text(tab_body, encoding="utf-8")
        (workdir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0, "solver_profile": prof_win}

    rep_same = rehearse_reference_study(
        info["package_zip"],
        tmp_path / "reh_same",
        expected_sha256=info["package_sha256"],
        runner=same_profile_runner,
        allow_cross_profile=False,
    )
    assert rep_same["ok"] is True
    case_same = rep_same["cases"]["flat"]
    assert case_same["expected_profile"] == prof_win
    assert case_same["observed_profile"] == prof_win
    assert case_same["comparison"]["profile_compatibility"]["status"] == "EXACT_PROFILE"

    # 2. Cross-platform profile (Linux binary) with default allow_cross_profile=True:
    #    residuals still computed and PASS, while profile_compatibility records INCOMPATIBLE_PROFILE
    prof_lin = dict(prof_win)
    prof_lin["profile_id"] = f"linux-x86_64-swan41.51AB-omp1-mpi1-{sha_lin[:12]}"
    prof_lin["swan_exe_sha256"] = sha_lin
    prof_lin["platform"] = "linux-x86_64"

    def cross_profile_runner(workdir: Path, swn_name: str, **_kw):
        (workdir / "pts.tab").write_text(tab_body, encoding="utf-8")
        (workdir / "norm_end").write_text("SWAN normal end\n", encoding="utf-8")
        return {"ok": True, "returncode": 0, "solver_profile": prof_lin}

    rep_cross = rehearse_reference_study(
        info["package_zip"],
        tmp_path / "reh_cross",
        expected_sha256=info["package_sha256"],
        runner=cross_profile_runner,
    )
    assert rep_cross["ok"] is True
    case_cross = rep_cross["cases"]["flat"]
    assert case_cross["comparison"]["compared_keys"] == 1
    assert case_cross["comparison"]["profile_compatibility"]["status"] == "INCOMPATIBLE_PROFILE"
    assert case_cross["expected_profile"]["profile_id"] == prof_win["profile_id"]
    assert case_cross["observed_profile"]["profile_id"] == prof_lin["profile_id"]

    # 3. Cross-platform profile with strict allow_cross_profile=False -> fails INCOMPATIBLE_PROFILE
    rep_strict = rehearse_reference_study(
        info["package_zip"],
        tmp_path / "reh_strict",
        expected_sha256=info["package_sha256"],
        runner=cross_profile_runner,
        allow_cross_profile=False,
    )
    assert rep_strict["ok"] is False
    assert rep_strict["cases"]["flat"]["comparison"]["status"] == "INCOMPATIBLE_PROFILE"
