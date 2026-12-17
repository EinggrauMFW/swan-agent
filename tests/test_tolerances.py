"""RUN-05: Justified numerical tolerances, circular direction, structural guards, and read-only baselines."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from swanagent.tolerances import (
    CANDIDATE_POLICY,
    angular_diff_deg,
    check_profile_compatibility,
    compare_records,
    compare_tables,
    format_comparison_report,
    policy_digest,
    scalar_within_tolerance,
)


def test_angular_wrap_and_symmetry():
    assert angular_diff_deg(359.0, 1.0) == pytest.approx(2.0)
    assert angular_diff_deg(1.0, 359.0) == pytest.approx(2.0)
    assert angular_diff_deg(0.0, 360.0) == pytest.approx(0.0)
    assert angular_diff_deg(0.0, 180.0) == pytest.approx(180.0)
    assert angular_diff_deg(90.0, 270.0) == pytest.approx(180.0)


def test_scalar_boundary_and_near_zero():
    # Exact boundary passes, strictly outside fails
    ok_eq, res_eq, lim_eq = scalar_within_tolerance(1.0, 1.001, atol=1e-3, rtol=0.0)
    assert ok_eq is True and res_eq == pytest.approx(1e-3) and lim_eq == pytest.approx(1e-3)

    ok_out, res_out, lim_out = scalar_within_tolerance(1.0, 1.0011, atol=1e-3, rtol=0.0)
    assert ok_out is False and res_out > lim_out

    # Near zero handled cleanly by atol without division by zero
    ok_z, _, _ = scalar_within_tolerance(0.0, 5e-5, atol=1e-4, rtol=1e-3)
    assert ok_z is True


def test_positive_equivalent_control_and_reordered_keys():
    ref = [
        {"key": "flat:C", "hs": 1.00284, "period": 7.9580, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
        {"key": "beach:off", "hs": 1.94126, "period": 9.8135, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
    ]
    # Reordered rows with identical unambiguous keys must still match cleanly
    obs = [dict(ref[1]), dict(ref[0])]
    prof = {"profile_id": "win-amd64-swan41.51AB-omp1-mpi1", "swan_exe_sha256": "a" * 64, "omp_threads": 1, "mpi": 1}
    res = compare_records(ref, obs, expected_profile=prof, observed_profile=prof)
    assert res["ok"] is True
    assert res["status"] == "PASS"
    assert res["failures"] == []


def test_perturbed_output_fails_with_location_and_does_not_mutate_baseline(tmp_path):
    ref = [
        {"key": "beach:surf", "hs": 0.29841, "period": 10.1048, "direction": 267.954, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
    ]
    obs = [
        {"key": "beach:surf", "hs": 0.35000, "period": 10.1048, "direction": 267.954, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
    ]
    base_file = tmp_path / "baseline.json"
    base_file.write_text(json.dumps(ref, indent=2), encoding="utf-8")
    before_sha = hashlib.sha256(base_file.read_bytes()).hexdigest()

    prof = {"profile_id": "p1", "swan_exe_sha256": "a" * 64, "omp_threads": 1, "mpi": 1}
    res = compare_records(json.loads(base_file.read_text(encoding="utf-8")), obs, expected_profile=prof, observed_profile=prof)
    assert res["ok"] is False
    assert res["status"] == "FAIL"
    f = res["failures"][0]
    assert f["variable"] == "hs"
    assert f["key"] == "beach:surf"
    assert f["expected"] == pytest.approx(0.29841)
    assert f["observed"] == pytest.approx(0.35000)
    assert f["residual"] > f["limit"]
    # Baseline file untouched
    assert hashlib.sha256(base_file.read_bytes()).hexdigest() == before_sha


def test_structural_guards_missing_duplicate_nan_units_wet_dry():
    prof = {"profile_id": "p1", "swan_exe_sha256": "a" * 64, "omp_threads": 1, "mpi": 1}
    base = [{"key": "flat:C", "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]

    # Missing key
    r_miss = compare_records(base, [], expected_profile=prof, observed_profile=prof)
    assert not r_miss["ok"] and any(f["reason"] == "missing_key" for f in r_miss["failures"])

    # Duplicate key
    r_dup = compare_records(base, [base[0], base[0]], expected_profile=prof, observed_profile=prof)
    assert not r_dup["ok"] and any(f["reason"] == "duplicate_key" for f in r_dup["failures"])

    # Nonfinite NaN
    bad_nan = [{**base[0], "hs": float("nan")}]
    r_nan = compare_records(base, bad_nan, expected_profile=prof, observed_profile=prof)
    assert not r_nan["ok"] and any(f["reason"] == "nonfinite_value" for f in r_nan["failures"])

    # Unit mismatch
    bad_unit = [{**base[0], "units": {"hs": "cm", "period": "s", "direction": "deg"}}]
    r_unit = compare_records(base, bad_unit, expected_profile=prof, observed_profile=prof)
    assert not r_unit["ok"] and any(f["reason"] == "unit_mismatch" for f in r_unit["failures"])

    # Wet/dry mask change
    bad_dry = [{**base[0], "wet": False, "hs": None}]
    r_dry = compare_records(base, bad_dry, expected_profile=prof, observed_profile=prof)
    assert not r_dry["ok"] and any(f["reason"] == "wet_dry_mismatch" for f in r_dry["failures"])


def test_negligible_hs_ignores_undefined_direction_and_incompatible_profile_fails():
    prof1 = {"profile_id": "win-omp1", "swan_exe_sha256": "a" * 64, "omp_threads": 1, "mpi": 1}
    prof2 = {"profile_id": "linux-omp4", "swan_exe_sha256": "b" * 64, "omp_threads": 4, "mpi": 1}

    # Negligible Hs: direction difference ignored
    ref_calm = [{"key": "calm:P1", "hs": 0.002, "period": 8.0, "direction": 10.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    obs_calm = [{"key": "calm:P1", "hs": 0.002, "period": 8.0, "direction": 190.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    r_calm = compare_records(ref_calm, obs_calm, expected_profile=prof1, observed_profile=prof1)
    assert r_calm["ok"] is True

    # Unknown or mismatched profile cannot silently pass
    assert check_profile_compatibility(prof1, None)["compatible"] is False
    assert check_profile_compatibility(prof1, prof2)["compatible"] is False
    r_prof = compare_records(ref_calm, ref_calm, expected_profile=prof1, observed_profile=prof2)
    assert r_prof["ok"] is False and r_prof["status"] == "INCOMPATIBLE_PROFILE"


def test_candidate_policy_metadata_and_digest():
    assert CANDIDATE_POLICY["review_status"] == "candidate"
    d1 = policy_digest(CANDIDATE_POLICY)
    assert len(d1) == 64
    txt = format_comparison_report({"ok": True, "status": "PASS", "policy_version": CANDIDATE_POLICY["policy_version"], "policy_digest": d1, "profile_compatibility": {"status": "EXACT_PROFILE"}, "per_variable": {}, "failures": []})
    assert "PASS" in txt and d1[:12] in txt


def test_live_swan_compare_tables_and_cli_nonzero_on_perturbation(tmp_path):
    """Live SWAN comparison: repeat passes, perturbed copy fails with nonzero exit, baseline untouched."""
    from swanagent.paths import swan_exe
    from swanagent.tolerances import main as tol_main

    try:
        swan_exe()
    except FileNotFoundError:
        pytest.skip("SWAN executable not available")

    from swanagent.pipeline import run_request

    req = dict(
        name="flat",
        map=False,
        domain=dict(length=[4000, 4000], resolution=100),
        bathymetry=dict(depth=50),
        waves=dict(hs=1.0, tp=8, dir=270, spread=10),
        physics="propagation",
        points=[dict(name="C", x=2000, y=2000)],
    )
    d1 = tmp_path / "run1"
    d2 = tmp_path / "run2"
    r1 = run_request(req, d1, omp_threads=1, mpi=1)
    r2 = run_request(req, d2, omp_threads=1, mpi=1)
    assert r1.status == "PASS" and r2.status == "PASS"

    tab1 = next(d1.glob("*.tab"))
    before_sha = hashlib.sha256(tab1.read_bytes()).hexdigest()

    prof = {"profile_id": "local-omp1", "swan_exe_sha256": "x" * 64, "omp_threads": 1, "mpi": 1}
    prof_path = tmp_path / "prof.json"
    prof_path.write_text(json.dumps(prof), encoding="utf-8")

    # Identical repeat passes via compare_tables and CLI
    res_ok = compare_tables(d1, d2, case_prefix="flat", expected_profile=prof, observed_profile=prof)
    assert res_ok["ok"] is True and res_ok["status"] == "PASS"
    rc_ok = tol_main([str(d1), str(d2), "--expected-profile", str(prof_path), "--observed-profile", str(prof_path)])
    assert rc_ok == 0

    # Perturb Hs in d2's .tab file -> fails with nonzero CLI exit and baseline untouched
    tab2 = next(d2.glob("*.tab"))
    txt = tab2.read_text(encoding="utf-8")
    lines = txt.splitlines()
    hs_col = 2
    for ln in lines:
        if ln.strip().startswith("%") and "Hsig" in ln:
            hdr = ln.lstrip("%").split()
            if "Hsig" in hdr:
                hs_col = hdr.index("Hsig")
                break
    for i, ln in enumerate(lines):
        if ln.strip() and not ln.strip().startswith("%"):
            parts = ln.split()
            parts[hs_col] = f"{float(parts[hs_col]) + 0.15:.5f}"
            lines[i] = " ".join(parts)
            break
    tab2.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res_fail = compare_tables(d1, d2, case_prefix="flat", expected_profile=prof, observed_profile=prof)
    assert res_fail["ok"] is False and res_fail["status"] == "FAIL"
    assert any(f["variable"] == "hs" and f["reason"] == "tolerance_exceeded" for f in res_fail["failures"])
    rc_fail = tol_main([str(d1), str(d2), "--expected-profile", str(prof_path), "--observed-profile", str(prof_path)])
    assert rc_fail != 0
    assert hashlib.sha256(tab1.read_bytes()).hexdigest() == before_sha

