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

