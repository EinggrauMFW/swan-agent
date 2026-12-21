"""Tests for reproducibility bundle export and verification (swanagent.bundle)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from swanagent import bundle as BN
from swanagent import cli as CLI
from swanagent.standards import standards_meta


def _make_sample_analysis(root: Path) -> Path:
    run = root / "site_run"
    (run / "figures").mkdir(parents=True)
    (run / "request.yaml").write_text("site: demo\ncoordinates: spherical\n", encoding="utf-8")
    (run / "spec.yaml").write_text("project: demo\n", encoding="utf-8")
    (run / "demo.swn").write_text("PROJECT 'demo' '1'\nSTOP\n", encoding="utf-8")
    (run / "bathy.nc").write_bytes(b"FAKE_NETCDF_BINARY_DATA" * 100)
    (run / "outcome.json").write_text(
        json.dumps({
            "status": "PASS",
            "standards_meta": standards_meta(
                workflow="design-waves",
                standards=["DNVGL-RP-C205"],
                datum="MSL",
                guessed_inputs=["crest_level"],
                defaulted_inputs=["gamma=0.73"],
                extrapolated=["100-yr from 30-yr record"],
                not_assessed=["buoy_calibration"],
            ),
        }, indent=2),
        encoding="utf-8",
    )
    (run / "figures" / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
    (run / "figures" / "hs_map.json").write_text(
        json.dumps({
            "figure": "hs_map.png",
            "theme": "report",
            "caption": "Significant wave height Hs (m) at peak storm.",
            "units": "m",
            "direction_convention": "nautical coming-from",
            "vertical_datum": "MSL",
            "sources": ["outcome.json"],
            "guessed_inputs": [],
            "defaulted_inputs": ["gamma=0.73"],
            "extrapolated": [],
            "unsafe_palette": False,
        }, indent=2),
        encoding="utf-8",
    )
    (run / "report.md").write_text(
        "# Demo Report\n\n```bash\nswanagent request request.yaml -o runs/demo\n```\n",
        encoding="utf-8",
    )
    return run


def test_export_folder_and_verify(tmp_path: Path):
    run = _make_sample_analysis(tmp_path)
    ctx = tmp_path / "project-context.md"
    ctx.write_text("# Context\nDecision: check breakwater crest.\n", encoding="utf-8")

    dest = tmp_path / "bundle_out"
    res = BN.export_bundle(
        [run],
        dest,
        name="demo-site",
        commands=["python scripts/design_waves.py offshore --lat -7 --lon 106 -o out"],
        project_context=ctx,
        notes="Batch 1 verification bundle",
    )
    assert res["ok"]
    assert not res["zip"]
    assert res["hashed_only_count"] == 1  # bathy.nc
    assert res["figure_sidecars"] == 1
    assert res["commands"] == 2  # explicit + extracted from report.md

    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["bundle_version"] == BN.BUNDLE_VERSION
    assert manifest["project_context"] == "project-context.md"
    assert "design-waves" in manifest["standards_meta"]["workflows"]
    assert "crest_level" in manifest["standards_meta"]["guessed_inputs"]
    assert "gamma=0.73" in manifest["standards_meta"]["defaulted_inputs"]
    assert "100-yr from 30-yr record" in manifest["standards_meta"]["extrapolated"]
    assert (dest / "README.md").exists()
    assert (dest / "checksums.sha256").exists()
    assert (dest / "commands.txt").exists()
    assert not (dest / "artifacts" / "site_run" / "bathy.nc").exists()

    # Verify passes cleanly
    ver = BN.verify_bundle(dest)
    assert ver["ok"]
    assert ver["hashed_only"] == 1
    assert ver["checked"] == res["copied_count"]
    assert not ver["missing"]
    assert not ver["mismatched"]

    # Tampering a copied file causes verify_bundle to fail
    (dest / "artifacts" / "site_run" / "demo.swn").write_text("TAMPERED\n", encoding="utf-8")
    ver_bad = BN.verify_bundle(dest)
    assert not ver_bad["ok"]
    assert "artifacts/site_run/demo.swn" in ver_bad["mismatched"]


def test_export_zip_and_include_large_data(tmp_path: Path):
    run = _make_sample_analysis(tmp_path)
    zpath = tmp_path / "demo_bundle.zip"
    res = BN.export_bundle([run], zpath, include_large_data=True)
    assert res["ok"]
    assert res["zip"]
    assert zpath.exists()
    assert res["hashed_only_count"] == 0  # bathy.nc copied

    with zipfile.ZipFile(zpath, "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "checksums.sha256" in names
        assert "artifacts/site_run/bathy.nc" in names

    ver = BN.verify_bundle(zpath)
    assert ver["ok"]
    assert ver["hashed_only"] == 0


def test_export_no_figures_and_size_limit(tmp_path: Path):
    run = _make_sample_analysis(tmp_path)
    (run / "big.csv").write_bytes(b"a,b\n" + b"1,2\n" * 40000)  # ~160 KB
    dest = tmp_path / "slim_bundle"
    res = BN.export_bundle([run], dest, include_figures=False, max_copy_mb=0.05)
    assert res["ok"]
    # bathy.nc + hs_map.png + big.csv are all hashed-only
    assert res["hashed_only_count"] == 3
    ver = BN.verify_bundle(dest)
    assert ver["ok"]
    assert ver["hashed_only"] == 3


def test_cli_export_and_verify(tmp_path: Path, capsys):
    run = _make_sample_analysis(tmp_path)
    zpath = tmp_path / "cli_bundle.zip"
    rc = CLI.main(["export", str(run), "-o", str(zpath), "--zip", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"]
    assert Path(out["bundle_path"]).exists()

    rc2 = CLI.main(["export", "--verify", str(zpath), "--json"])
    assert rc2 == 0
    ver = json.loads(capsys.readouterr().out)
    assert ver["ok"]


def test_verify_missing_bundle(tmp_path: Path):
    ver = BN.verify_bundle(tmp_path / "does_not_exist")
    assert not ver["ok"]
    assert ver["errors"]


def test_bundle_skips_credentials_and_hides_home(tmp_path):
    from pathlib import Path
    from swanagent import bundle as BN
    run = tmp_path / "run"
    run.mkdir()
    (run / "request.yaml").write_text("name: x\n", encoding="utf-8")
    (run / ".cdsapirc").write_text("key: secret\n", encoding="utf-8")
    res = BN.export_bundle([run], tmp_path / "out")
    files = [e["bundle_path"] or "" for e in res["manifest"]["files"]]
    assert not any(f.endswith(".cdsapirc") for f in files)
    assert BN._home_relative(str(Path.home() / "a" / "b")).startswith("~")
    other = str(Path.home()) + "2/x"                     # another user's folder, not ours
    assert BN._home_relative(other) == other


def test_bundle_manifest_hides_home_and_names_files_that_show_it(tmp_path, monkeypatch):
    from pathlib import Path
    from swanagent import bundle as BN
    home = tmp_path / "home" / "somebody"
    run = home / "runs" / "beach"
    run.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    (run / "outcome.json").write_text(json.dumps({"status": "PASS", "workdir": str(run)}), encoding="utf-8")
    (run / "request.yaml").write_text("name: beach\n", encoding="utf-8")
    ctx = home / "project-context.md"
    ctx.write_text("# Site\n", encoding="utf-8")
    res = BN.export_bundle([run], tmp_path / "out", project_context=ctx)
    m = res["manifest"]
    assert [s.replace("\\", "/") for s in m["sources"]] == ["~/runs/beach"]
    assert all(e["original_path"].startswith("~") for e in m["files"])
    assert "somebody" not in (tmp_path / "out" / "manifest.json").read_text(encoding="utf-8")
    assert res["home_paths"] == ["artifacts/beach/outcome.json"]      # copied byte for byte, so named
    assert BN.verify_bundle(tmp_path / "out")["ok"]
    meta = res["manifest"]["standards_meta"]
    assert all(k in meta for k in ("guessed_inputs", "defaulted_inputs", "extrapolated"))


def test_restore_bundle_outside_original_dir_and_missing_inputs(tmp_path: Path):
    import shutil

    orig_root = tmp_path / "orig"
    orig_root.mkdir()
    run = _make_sample_analysis(orig_root)
    bathy_bytes = (run / "bathy.nc").read_bytes()

    zpath = tmp_path / "portable.zip"
    res = BN.export_bundle(
        [run],
        zpath,
        recovery_notes={"bathy.nc": "Obtain GEBCO 2024 tile for [106, -8, 107, -7]"},
    )
    assert res["ok"]
    # Recovery instruction recorded in manifest and README
    bathy_entry = [e for e in res["manifest"]["files"] if e["source_rel"].endswith("bathy.nc")][0]
    assert "GEBCO 2024" in bathy_entry["recovery"]

    # Delete original directory completely: restore must work outside original dir
    shutil.rmtree(orig_root)

    # 1. Restore without supplying data_dir -> missing_inputs named before SWAN starts
    dest_missing = tmp_path / "restored_missing"
    r1 = BN.restore_bundle(zpath, dest_missing)
    assert not r1["ok"]
    assert not r1["ready_to_run"]
    assert len(r1["missing_inputs"]) == 1
    assert r1["missing_inputs"][0]["source_rel"] == "site_run/bathy.nc"
    assert r1["missing_inputs"][0]["expected_sha256"] == bathy_entry["sha256"]
    assert "GEBCO 2024" in r1["missing_inputs"][0]["recovery"]
    # Copied files were still restored
    assert (dest_missing / "artifacts" / "site_run" / "demo.swn").exists()

    # 2. Supply a newer/different dataset with the same filename -> MUST NOT silently swap in
    newer_dir = tmp_path / "newer_data"
    newer_dir.mkdir()
    (newer_dir / "bathy.nc").write_bytes(b"NEWER_DIFFERENT_NETCDF_DATASET")
    dest_mismatch = tmp_path / "restored_mismatch"
    r2 = BN.restore_bundle(zpath, dest_mismatch, data_dirs=[newer_dir])
    assert not r2["ok"]
    assert not r2["ready_to_run"]
    assert len(r2["mismatched_inputs"]) == 1
    assert r2["mismatched_inputs"][0]["source_rel"] == "site_run/bathy.nc"
    assert not (dest_mismatch / "artifacts" / "site_run" / "bathy.nc").exists()

    # 3. Supply the exact original dataset -> restore succeeds and pre-flight check passes
    exact_dir = tmp_path / "exact_data"
    exact_dir.mkdir()
    (exact_dir / "bathy.nc").write_bytes(bathy_bytes)
    dest_ok = tmp_path / "restored_ok"
    r3 = BN.restore_bundle(zpath, dest_ok, data_dirs=[exact_dir])
    assert r3["ok"]
    assert r3["ready_to_run"]
    assert len(r3["restored_external"]) == 1
    assert (dest_ok / "artifacts" / "site_run" / "bathy.nc").read_bytes() == bathy_bytes

    chk = BN.check_restored_inputs(dest_ok)
    assert chk["ok"]
    assert not chk["missing"]
    assert not chk["mismatched"]

    # 4. Mutate restored bathy.nc before SWAN starts -> pre-flight check catches it
    (dest_ok / "artifacts" / "site_run" / "bathy.nc").write_bytes(b"SILENTLY_SWAPPED")
    chk_bad = BN.check_restored_inputs(dest_ok)
    assert not chk_bad["ok"]
    assert any("bathy.nc" in m["source_rel"] for m in chk_bad["mismatched"])


def test_cli_restore_bundle(tmp_path: Path, capsys):
    run = _make_sample_analysis(tmp_path / "src")
    bathy_bytes = (run / "bathy.nc").read_bytes()
    zpath = tmp_path / "b.zip"
    assert CLI.main(["export", str(run), "-o", str(zpath), "--zip"]) == 0
    capsys.readouterr()

    # Missing bathy.nc -> exit 1
    rc_miss = CLI.main(["export", "--restore", str(zpath), "-o", str(tmp_path / "out1"), "--json"])
    assert rc_miss == 1
    d1 = json.loads(capsys.readouterr().out)
    assert not d1["ok"] and d1["missing_inputs"]

    # With exact data dir -> exit 0
    ddir = tmp_path / "data"
    ddir.mkdir()
    (ddir / "bathy.nc").write_bytes(bathy_bytes)
    rc_ok = CLI.main(["export", "--restore", str(zpath), "-o", str(tmp_path / "out2"), "--data-dir", str(ddir), "--json"])
    assert rc_ok == 0
    d2 = json.loads(capsys.readouterr().out)
    assert d2["ok"] and d2["ready_to_run"]


def test_empty_and_malformed_manifests_rejected_for_folder_and_zip(tmp_path: Path):
    for label, payload in (
        ("empty_obj", "{}"),
        ("empty_files", '{"files": []}'),
        ("supported_empty", '{"bundle_version": "1.0", "files": []}'),
        ("bad_sha", '{"bundle_version": "1.0", "files": [{"source_rel": "a/x.swn", "bundle_path": "artifacts/a/x.swn", "role": "swn", "copied": true, "sha256": "not-a-sha"}]}'),
        ("unsupported_ver", '{"bundle_version": "9.9", "files": []}'),
    ):
        # Folder
        fdir = tmp_path / f"folder_{label}"
        fdir.mkdir()
        (fdir / "manifest.json").write_text(payload, encoding="utf-8")
        r = BN.restore_bundle(fdir, tmp_path / f"dest_f_{label}")
        assert not r["ok"] and not r["ready_to_run"] and r["errors"], label
        chk = BN.check_restored_inputs(fdir)
        assert not chk["ok"] and not chk["ready_to_run"] and chk["errors"], label

        # ZIP
        zpath = tmp_path / f"zip_{label}.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("manifest.json", payload)
        rz = BN.restore_bundle(zpath, tmp_path / f"dest_z_{label}")
        assert not rz["ok"] and not rz["ready_to_run"] and rz["errors"], label


def test_excluded_figure_is_optional_and_report_only_not_ready_to_run(tmp_path: Path):
    # 1. Case with .swn + excluded PNG -> ready_to_run=True, plot.png in omitted_optional (not missing_inputs)
    src = tmp_path / "case"
    src.mkdir()
    (src / "case.swn").write_text("PROJECT 'c' '1'\nSTOP\n", encoding="utf-8")
    (src / "plot.png").write_bytes(b"\x89PNG\r\n\x1a\nplot")
    pack = tmp_path / "pack"
    BN.export_bundle([src], pack, include_figures=False)

    dest = tmp_path / "dest"
    r = BN.restore_bundle(pack, dest)
    assert r["ok"] and r["ready_to_run"]
    assert r["missing_inputs"] == []
    assert any("plot.png" in o["source_rel"] for o in r["omitted_optional"])

    chk = BN.check_restored_inputs(dest)
    assert chk["ok"] and chk["ready_to_run"]
    assert chk["missing"] == []
    assert any("plot.png" in o["source_rel"] for o in chk["omitted_optional"])

    # 2. Report-only archive -> archive_ok=True, ready_to_run=False
    rep_src = tmp_path / "report_only"
    rep_src.mkdir()
    (rep_src / "report.md").write_text("# Report\n", encoding="utf-8")
    rep_pack = tmp_path / "rep_pack"
    BN.export_bundle([rep_src], rep_pack)
    assert BN.verify_bundle(rep_pack)["ok"]
    r_rep = BN.restore_bundle(rep_pack, tmp_path / "rep_dest")
    assert r_rep["archive_ok"] is True
    assert r_rep["ready_to_run"] is False
    assert r_rep["ok"] is False


def test_later_data_dir_match_and_preflight_launch_gate_spy(tmp_path: Path):
    import shutil

    orig = tmp_path / "orig"
    orig.mkdir()
    run = _make_sample_analysis(orig)
    bathy_bytes = (run / "bathy.nc").read_bytes()
    zpath = tmp_path / "study.zip"
    BN.export_bundle([run], zpath)
    shutil.rmtree(orig)

    # Wrong dir first, exact match in later dir -> must find exact match in later dir
    wrong_dir = tmp_path / "wrong"
    wrong_dir.mkdir()
    (wrong_dir / "bathy.nc").write_bytes(b"NEWER_WRONG_BYTES")
    exact_dir = tmp_path / "exact"
    exact_dir.mkdir()
    (exact_dir / "bathy.nc").write_bytes(bathy_bytes)

    dest = tmp_path / "restored"
    r = BN.restore_bundle(zpath, dest, data_dirs=[wrong_dir, exact_dir])
    assert r["ok"] and r["ready_to_run"]

    # Mutate restored input -> launch gate must block with zero solver calls
    spy_calls: list[Path] = []

    def spy_runner(entry_path: Path):
        spy_calls.append(entry_path)
        return {"status": "PASS"}

    bathy_dst = dest / "artifacts" / "site_run" / "bathy.nc"
    bathy_dst.write_bytes(b"MUTATED_BEFORE_LAUNCH")
    with pytest.raises(BN.RestoredInputError):
        BN.launch_restored_bundle(dest, runner=spy_runner)
    assert spy_calls == []

    # Restore exact bytes -> spy runner reached exactly once
    bathy_dst.write_bytes(bathy_bytes)
    res = BN.launch_restored_bundle(dest, runner=spy_runner)
    assert res == {"status": "PASS"}
    assert len(spy_calls) == 1


def test_unrelated_yaml_rejected_and_ambiguous_entries_explicit(tmp_path: Path):
    # 1. Unrelated YAML must NOT be accepted as a runnable entry
    unrel = tmp_path / "unrel"
    unrel.mkdir()
    (unrel / "notes.yaml").write_text("author: someone\nnote: not a swan request\n", encoding="utf-8")
    pack1 = tmp_path / "pack1"
    BN.export_bundle([unrel], pack1)
    r1 = BN.restore_bundle(pack1, tmp_path / "dest1")
    assert r1["archive_ok"] is True
    assert r1["ready_to_run"] is False
    assert r1["ok"] is False

    # 2. Ambiguous runnable decks require explicit entry_point
    amb = tmp_path / "amb"
    amb.mkdir()
    (amb / "a.swn").write_text("PROJECT 'a' '1'\nSTOP\n", encoding="utf-8")
    (amb / "b.swn").write_text("PROJECT 'b' '1'\nSTOP\n", encoding="utf-8")
    pack2 = tmp_path / "pack2"
    BN.export_bundle([amb], pack2)
    dest2 = tmp_path / "dest2"
    r2 = BN.restore_bundle(pack2, dest2)
    assert r2["ok"] and r2["ready_to_run"]
    with pytest.raises(BN.RestoredInputError, match="[Aa]mbiguous"):
        BN.launch_restored_bundle(dest2, runner=lambda p: p)
    picked = BN.launch_restored_bundle(dest2, entry_point="b.swn", runner=lambda p: p)
    assert picked.name == "b.swn"


def test_default_launcher_uses_pipeline_run_spec_with_disjoint_workdir(tmp_path: Path, monkeypatch):
    src = tmp_path / "deck"
    src.mkdir()
    (src / "case.swn").write_text("PROJECT 'c' '1'\nSTOP\n", encoding="utf-8")
    BN.export_bundle([src], tmp_path / "arch")
    dest = tmp_path / "dest"
    assert BN.restore_bundle(tmp_path / "arch", dest)["ready_to_run"]

    seen: list[dict] = []

    def fake_run_spec(spec=None, workdir=".", **kw):
        seen.append({"spec": spec, "workdir": Path(workdir), **kw})
        return {"status": "PASS"}

    import swanagent.pipeline as PL

    monkeypatch.setattr(PL, "run_spec", fake_run_spec)
    out = BN.launch_restored_bundle(dest)
    assert out == {"status": "PASS"}
    assert len(seen) == 1
    assert seen[0]["swn"].name == "case.swn"
    assert seen[0]["input_dir"] == seen[0]["swn"].parent
    # Default workdir must NOT live inside input_dir (pipeline cleans workdir!)
    assert seen[0]["input_dir"] not in seen[0]["workdir"].parents
    assert seen[0]["workdir"] != seen[0]["input_dir"]


def _have_swan() -> bool:
    import os
    if os.environ.get("SWANAGENT_SKIP_SWAN") == "1":
        return False
    try:
        from swanagent.paths import swan_exe
        return swan_exe() is not None
    except Exception:
        return False


@pytest.mark.skipif(not _have_swan(), reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_restored_deck_real_swan_round_trip(tmp_path: Path, monkeypatch):
    import shutil
    from swanagent.request import build_runs
    from swangen import generate
    import swan_runner as SR

    # Generate flat constant-depth case (deck + bottom grid only; NO request/spec YAML)
    req = {
        "name": "flat",
        "domain": {"length": [4000, 4000], "resolution": 100},
        "bathymetry": {"depth": 50},
        "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
        "physics": "propagation",
        "points": [{"name": "C", "x": 2000, "y": 2000}],
        "map": False,
    }
    gen_dir = tmp_path / "gen"
    plan = build_runs(req, gen_dir)
    main_run = plan[0]
    swn_text, _ = generate(main_run.spec)

    deck_src = tmp_path / "deck_only"
    deck_src.mkdir()
    (deck_src / "flat.swn").write_text(swn_text, encoding="utf-8")
    for f in main_run.folder.iterdir():
        if f.is_file() and f.suffix.lower() not in (".yaml", ".yml"):
            shutil.copy2(f, deck_src / f.name)

    # Export bundle (any .bot / large files are hashed-only); preserve recovery copy separately
    recovery_dir = tmp_path / "recovery_data"
    recovery_dir.mkdir()
    for f in deck_src.iterdir():
        if f.is_file() and f.suffix.lower() in BN.LARGE_DATA_EXTS:
            shutil.copy2(f, recovery_dir / f.name)

    archive = tmp_path / "flat_bundle"
    BN.export_bundle([deck_src], archive)

    # Make original source path unavailable while preserving its contents elsewhere
    archived_orig = tmp_path / "preserved_orig_elsewhere"
    deck_src.rename(archived_orig)

    restored = tmp_path / "restored_flat"
    r = BN.restore_bundle(archive, restored, data_dirs=[recovery_dir])
    assert r["ok"] and r["ready_to_run"], r

    # 1. Mutate one required restored input -> preflight error + zero calls at solver boundary
    solver_calls = []
    orig_run_swan = SR.run_swan

    def spy_run_swan(*args, **kwargs):
        solver_calls.append(args)
        return orig_run_swan(*args, **kwargs)

    monkeypatch.setattr(SR, "run_swan", spy_run_swan)
    restored_swn = Path(r["entry_points"][0])
    orig_swn_bytes = restored_swn.read_bytes()
    restored_swn.write_bytes(orig_swn_bytes + b"\n! mutated\n")
    with pytest.raises(BN.RestoredInputError):
        BN.launch_restored_bundle(restored, workdir=tmp_path / "bad_rerun")
    assert solver_calls == []

    # 2. Restore exact bytes -> production default launcher runs real SWAN and matches bounds
    restored_swn.write_bytes(orig_swn_bytes)
    out = BN.launch_restored_bundle(restored, workdir=tmp_path / "good_rerun")
    assert len(solver_calls) == 1
    assert out.status == "PASS", out.report_text()
    row = out.summary[0].rows[0]
    assert abs(row.hs - 1.0) < 0.02 and abs(row.direction - 270) < 1 and 7.5 < row.period < 8.5





def test_export_bundle_excludes_run_record_atomic_tmp_and_keeps_run_record(tmp_path):
    """R01A-05: bundle export ignores .run_record.json.*.tmp while packaging run_record.json with exact SHA-256."""
    from swanagent import runrecord as rr
    from swanagent.bundle import export_bundle, restore_bundle, verify_bundle

    fix = Path("tests/fixtures/runrecord/complete.json")
    rec = json.loads(fix.read_text(encoding="utf-8"))

    src = tmp_path / "case1"
    src.mkdir()
    (src / "run.swn").write_text(
        "PROJ 't' '1'\nREADINP BOTTOM 1. 'bathy.bot' 3 0 FREE\nCOMPUTE\nSTOP\n",
        encoding="utf-8",
    )
    (src / "bathy.bot").write_text("10.0 10.0\n", encoding="utf-8")
    expected_sha = rr.write(src, rec)

    # Drop stray unfinished writer temp files at top level and in a nested subdirectory
    (src / ".run_record.json.abc123.tmp").write_text("{partial", encoding="utf-8")
    nested = src / "nest1"
    nested.mkdir()
    (nested / ".run_record.json.xyz789.tmp").write_text("{partial2", encoding="utf-8")
    nested_sha = rr.write(nested, rec)

    # Test both folder bundle and .zip bundle
    for is_zip, out_name in ((False, "bundle_dir"), (True, "bundle.zip")):
        out_path = tmp_path / out_name
        export_bundle([src], out_path, zip_archive=is_zip, include_large_data=True)
        ver = verify_bundle(out_path)
        assert ver["ok"] is True

        restored = tmp_path / f"restored_{out_name.replace('.', '_')}"
        rres = restore_bundle(out_path, restored, verify_first=True)
        assert rres["ok"] is True and rres["ready_to_run"] is True

        # No .run_record.json.*.tmp anywhere in manifest or restored files
        man = json.loads((restored / "manifest.json").read_text(encoding="utf-8"))
        rels = [e["source_rel"] for e in man["files"]]
        assert not any(".run_record.json." in r and r.endswith(".tmp") for r in rels), rels
        assert list(restored.rglob(".run_record.json.*.tmp")) == []

        # Both real run_record.json files are packaged with exact write() SHA-256
        rr_entries = {e["source_rel"]: e["sha256"] for e in man["files"] if e["source_rel"].endswith("run_record.json")}
        assert len(rr_entries) == 2
        assert expected_sha in rr_entries.values()
        assert nested_sha in rr_entries.values()


def _snapshot_tree(p: Path) -> list[tuple[str, str]]:
    import hashlib

    files = [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file())
    return [(str(f.relative_to(p.parent)), hashlib.sha256(f.read_bytes()).hexdigest()) for f in files]


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
@pytest.mark.parametrize("kind", ["direct_tmp", "dir_only_tmp", "nested_only_tmp", "empty_dir", "creds_only", "context_only"])
def test_r04_110_01_empty_selection_rejected_without_creating_output(tmp_path, as_zip, kind):
    """R04-110-01: filtered/empty selections raise ValueError before creating any output."""
    from swanagent.bundle import export_bundle

    src = tmp_path / "case"
    src.mkdir()
    ctx = None
    target_src: Path = src

    if kind == "direct_tmp":
        partial = src / ".run_record.json.x.tmp"
        partial.write_bytes(b"{partial")
        target_src = partial
    elif kind == "dir_only_tmp":
        (src / ".run_record.json.x.tmp").write_bytes(b"{partial")
    elif kind == "nested_only_tmp":
        sub = src / "nest"
        sub.mkdir()
        (sub / ".run_record.json.y.tmp").write_bytes(b"{partial2")
    elif kind == "empty_dir":
        pass
    elif kind == "creds_only":
        (src / ".cdsapirc").write_text("url: https://example\nkey: top-secret-token\n", encoding="utf-8")
        (src / ".env").write_text("CDSAPI_KEY=top-secret-token\n", encoding="utf-8")
    elif kind == "context_only":
        (src / ".run_record.json.x.tmp").write_bytes(b"{partial")
        ctx = tmp_path / "project-context.md"
        ctx.write_text("# Context\n", encoding="utf-8")

    out = tmp_path / ("out.zip" if as_zip else "out")
    with pytest.raises(ValueError, match=r"(?i)no eligible files"):
        export_bundle([target_src], out, zip_archive=as_zip, project_context=ctx)
    assert not out.exists()


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_r04_110_01_existing_destination_preserved_and_cli_no_traceback(tmp_path, capsys, as_zip):
    """R04-110-01: rejected empty export preserves pre-existing folder/ZIP and CLI exits nonzero without traceback."""
    from swanagent.bundle import export_bundle, verify_bundle
    from swanagent.cli import main as cli_main

    src = tmp_path / "case"
    src.mkdir()
    partial = src / ".run_record.json.x.tmp"
    partial.write_bytes(b"{partial")
    real = src / "run_record.json"
    real.write_text('{"example":true}\n', encoding="utf-8")

    out = tmp_path / ("out.zip" if as_zip else "out")
    export_bundle([partial, real], out, zip_archive=as_zip)
    assert verify_bundle(out)["ok"] is True
    before = _snapshot_tree(out)

    # API rejection preserves destination byte-for-byte
    with pytest.raises(ValueError, match=r"(?i)no eligible files"):
        export_bundle([partial], out, zip_archive=as_zip)
    assert _snapshot_tree(out) == before
    assert verify_bundle(out)["ok"] is True

    # CLI rejection exits nonzero with concise stderr, no traceback, no 'wrote ', destination intact
    capsys.readouterr()
    argv = ["export", str(partial), "-o", str(out)]
    if as_zip:
        argv.append("--zip")
    rc = cli_main(argv)
    captured = capsys.readouterr()
    assert rc != 0
    assert "wrote " not in captured.out
    assert "Traceback" not in captured.err
    assert "eligible" in captured.err.lower()
    assert _snapshot_tree(out) == before
    assert verify_bundle(out)["ok"] is True


def test_r04_110_01_mixed_order_generator_similar_names_hash_only_and_mutated_restore(tmp_path):
    """R04-110-01: mixed orders, one-shot generator, similar names, hash-only large input, and mutated restore."""
    from swanagent import runrecord as rr
    from swanagent.bundle import check_restored_inputs, export_bundle, restore_bundle, verify_bundle

    fix = json.loads(Path("tests/fixtures/runrecord/complete.json").read_text(encoding="utf-8"))
    rec_root = json.loads(json.dumps(fix))
    rec_nest = json.loads(json.dumps(fix))
    rec_nest["case"]["key"] = "nest_distinct"

    src = tmp_path / "case1"
    src.mkdir()
    (src / "run.swn").write_text("PROJ 't' '1'\nREADINP BOTTOM 1. 'bathy.bot' 3 0 FREE\nCOMPUTE\nSTOP\n", encoding="utf-8")
    (src / "bathy.bot").write_text("10.0 10.0\n", encoding="utf-8")
    (src / "notes.tmp").write_text("keep regular tmp\n", encoding="utf-8")
    (src / "run_record.json.bak").write_text("keep backup\n", encoding="utf-8")
    partial = src / ".run_record.json.tmp1.tmp"
    partial.write_bytes(b"{partial")
    sha_root = rr.write(src, rec_root)

    nest = src / "nest1"
    nest.mkdir()
    (nest / ".run_record.json.tmp2.tmp").write_bytes(b"{partial2")
    sha_nest = rr.write(nest, rec_nest)
    assert sha_root != sha_nest

    # One-shot generator with filtered source first, then valid source
    gen_out = tmp_path / "gen_bundle"
    export_bundle((p for p in [partial, src]), gen_out, include_large_data=True)
    assert verify_bundle(gen_out)["ok"] is True

    # Reversed order (valid first, filtered second)
    rev_out = tmp_path / "rev_bundle.zip"
    export_bundle([src, partial], rev_out, zip_archive=True, include_large_data=True)
    assert verify_bundle(rev_out)["ok"] is True

    # Restore and verify distinct root/nested run_record.json hashes, similar names kept, mutated bathy blocks
    restored = tmp_path / "restored"
    rres = restore_bundle(rev_out, restored, verify_first=True)
    assert rres["ok"] is True and rres["ready_to_run"] is True
    man = json.loads((restored / "manifest.json").read_text(encoding="utf-8"))
    by_rel = {e["source_rel"]: e["sha256"] for e in man["files"]}
    assert by_rel["case1/run_record.json"] == sha_root
    assert by_rel["case1/nest1/run_record.json"] == sha_nest
    assert "case1/notes.tmp" in by_rel and "case1/run_record.json.bak" in by_rel
    assert not any(".run_record.json." in k and k.endswith(".tmp") for k in by_rel)

    bot = next(restored.rglob("bathy.bot"))
    bot.write_text("999.0 999.0\n", encoding="utf-8")
    chk = check_restored_inputs(restored)
    assert chk["ok"] is False and chk["ready_to_run"] is False

    # Valid hash-only large-data file (.nc with include_large_data=False) IS eligible
    big_dir = tmp_path / "big_only"
    big_dir.mkdir()
    (big_dir / "era5.nc").write_bytes(b"fake-netcdf-bytes")
    big_out = tmp_path / "big_bundle"
    export_bundle([big_dir], big_out, include_large_data=False)
    assert verify_bundle(big_out)["ok"] is True


def _snapshot_tree_full(p: Path) -> list[tuple[str, str]]:
    """Snapshot all directories and file hashes so even empty dirs or overwritten targets are detected."""
    import hashlib

    if p.is_file():
        return [(p.name, hashlib.sha256(p.read_bytes()).hexdigest())]
    out: list[tuple[str, str]] = []
    for item in sorted(p.rglob("*")):
        rel = str(item.relative_to(p)).replace("\\", "/")
        if item.is_dir():
            out.append((rel + "/", "<dir>"))
        else:
            out.append((rel, hashlib.sha256(item.read_bytes()).hexdigest()))
    return out


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
@pytest.mark.parametrize(
    "variant",
    ["discovered_hyphen", "discovered_underscore", "direct_context", "nested_context"],
)
def test_r04_110_01b_discovered_context_only_never_touches_destination(tmp_path, capsys, as_zip, variant):
    """R04-110-01B: context-only sources (discovered, direct, nested) fail before creating or mutating destination."""
    from swanagent.bundle import export_bundle
    from swanagent.cli import main as cli_main

    case = tmp_path / "case"
    case.mkdir()
    (case / ".run_record.json.a.tmp").write_bytes(b"{partial")

    if variant == "discovered_hyphen":
        (case / "project-context.md").write_text("context-only\n", encoding="utf-8")
        src = case
    elif variant == "discovered_underscore":
        (case / "project_context.md").write_text("context-only\n", encoding="utf-8")
        src = case
    elif variant == "direct_context":
        ctx = case / "project-context.md"
        ctx.write_text("context-only\n", encoding="utf-8")
        src = ctx
    else:
        sub = case / "sub"
        sub.mkdir()
        (sub / "project-context.md").write_text("context-only\n", encoding="utf-8")
        src = case

    # 1. Nonexistent destination must remain nonexistent
    fresh_out = tmp_path / ("fresh.zip" if as_zip else "fresh_out")
    with pytest.raises(ValueError, match=r"(?i)no eligible files"):
        export_bundle([src], fresh_out, zip_archive=as_zip)
    assert not fresh_out.exists()

    # 2. Pre-existing folder with sentinel + pre-existing file at eventual artifact path must remain untouched
    if not as_zip:
        existing_out = tmp_path / "existing_out"
        existing_out.mkdir()
        (existing_out / "keep").write_text("unchanged\n", encoding="utf-8")
        empty_sub = existing_out / "empty_sub"
        empty_sub.mkdir()
        would_be = existing_out / "artifacts" / "case" / "project-context.md"
        would_be.parent.mkdir(parents=True)
        would_be.write_text("original-protected-bytes\n", encoding="utf-8")
        before = _snapshot_tree_full(existing_out)

        with pytest.raises(ValueError, match=r"(?i)no eligible files"):
            export_bundle([src], existing_out, zip_archive=False)
        assert _snapshot_tree_full(existing_out) == before

        # CLI returns exit 2 with concise stderr, no traceback, no 'wrote ', destination unchanged
        capsys.readouterr()
        rc = cli_main(["export", str(src), "-o", str(existing_out)])
        cap = capsys.readouterr()
        assert rc == 2 and "Traceback" not in cap.err and "wrote " not in cap.out
        assert _snapshot_tree_full(existing_out) == before


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
@pytest.mark.parametrize("ctx_first", [True, False], ids=["ctx_first", "real_first"])
def test_r04_110_01b_context_plus_real_source_succeeds_with_generator(tmp_path, as_zip, ctx_first):
    """R04-110-01B: context-only source paired with a real source succeeds in either order via one-shot generator."""
    from swanagent.bundle import export_bundle, restore_bundle, verify_bundle

    ctx_dir = tmp_path / "ctx_only"
    ctx_dir.mkdir()
    (ctx_dir / "project-context.md").write_text("# Site context\n", encoding="utf-8")
    (ctx_dir / ".run_record.json.z.tmp").write_bytes(b"{partial")

    real_dir = tmp_path / "real_case"
    real_dir.mkdir()
    (real_dir / "run.swn").write_text("PROJ 't' '1'\nCOMPUTE\nSTOP\n", encoding="utf-8")

    ordered = [ctx_dir, real_dir] if ctx_first else [real_dir, ctx_dir]
    out = tmp_path / ("mixed.zip" if as_zip else "mixed_out")
    export_bundle((p for p in ordered), out, zip_archive=as_zip)
    assert verify_bundle(out)["ok"] is True

    restored = tmp_path / "restored"
    rres = restore_bundle(out, restored, verify_first=True)
    assert rres["ok"] is True and rres["ready_to_run"] is True
    man = json.loads((restored / "manifest.json").read_text(encoding="utf-8"))
    rels = [e["source_rel"] for e in man["files"]]
    assert any(r.endswith("project-context.md") for r in rels)
    assert any(r.endswith("run.swn") for r in rels)
    assert not any(".run_record.json." in r and r.endswith(".tmp") for r in rels)
