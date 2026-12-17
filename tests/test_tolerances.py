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

    prof = {
        "profile_id": "local-omp1",
        "swan_exe_sha256": hashlib.sha256(Path(swan_exe()).read_bytes()).hexdigest(),
        "omp_threads": 1,
        "mpi": 1,
    }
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



# ---------------------------------------------------------------------------
# Permanent regression tests for R05-01, R05-02, R05-03
# ---------------------------------------------------------------------------

_VALID_PROFILE = {
    "profile_id": "fixture-omp1-mpi1",
    "swan_exe_sha256": "a" * 64,
    "omp_threads": 1,
    "mpi": 1,
}

_MULTI_COL_HEADER = (
    "%\n%\n% Run:A1    Table:PTS               SWAN version:41.51AB\n%\n"
    "%       Xp            Yp            Depth         Hsig          TPsmoo        RTpeak        Tm01          Dir           PkDir         Dspr          Qb\n"
    "%       [m]           [m]           [m]           [m]           [sec]         [sec]         [sec]         [degr]        [degr]        [degr]        [ ]\n"
    "%\n"
)


def _write_deck(root: Path, *, rows: str | None = None, header: str | None = None, extra_table: bool = False) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    swn = (
        "PROJ 'flat' 'A1'\n"
        "COORD CARTESIAN\n"
        "POINTS 'PTS' 2000. 2000.\n"
        "TABLE 'PTS' HEAD 'pts.tab' XP YP DEP HS TPS DIR\n"
    )
    if extra_table:
        swn += "POINTS 'PTS2' 2500. 2000.\nTABLE 'PTS2' HEAD 'pts2.tab' XP YP DEP HS TPS DIR\n"
    swn += "COMPUTE\nSTOP\n"
    (root / "flat.swn").write_text(swn, encoding="utf-8")
    (root / "PTS.names").write_text("C\n", encoding="utf-8")
    if rows is not None:
        hdr = header or (
            "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n"
            "% Xp Yp Depth Hsig TPsmoo Dir\n"
            "% [m] [m] [m] [m] [sec] [degr]\n%\n"
        )
        (root / "pts.tab").write_text(hdr + rows, encoding="utf-8")
    return root


def test_r05_01_empty_records_and_missing_tables(tmp_path):
    from swanagent.tolerances import main as tol_main

    # Raw record API: both empty, one empty, wet with zero comparable values
    r_both = compare_records([], [], expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_both["ok"] is False and r_both["status"] == "INCOMPLETE" and r_both["compared_keys"] == 0
    assert any(f["reason"] == "empty_records" for f in r_both["failures"])

    valid_rec = [{"key": "flat:C", "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    r_exp_empty = compare_records([], valid_rec, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_exp_empty["ok"] is False and r_exp_empty["status"] == "FAIL" or r_exp_empty["status"] == "INCOMPLETE"

    r_obs_empty = compare_records(valid_rec, [], expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_obs_empty["ok"] is False and r_obs_empty["status"] == "INCOMPLETE"

    wet_no_vals = [{"key": "flat:C", "wet": True, "units": {}}]
    r_noval = compare_records(wet_no_vals, wet_no_vals, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_noval["ok"] is False and r_noval["status"] == "INCOMPLETE"
    assert any(f["reason"] == "no_comparable_quantities" for f in r_noval["failures"])

    # Valid dry-mask control still passes
    dry_rec = [{"key": "dry:P1", "wet": False, "hs": None, "period": None, "direction": None, "units": {}}]
    r_dry = compare_records(dry_rec, dry_rec, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_dry["ok"] is True and r_dry["status"] == "PASS"

    # Both tables missing
    a_miss = _write_deck(tmp_path / "a_miss", rows=None)
    b_miss = _write_deck(tmp_path / "b_miss", rows=None)
    res_miss = compare_tables(a_miss, b_miss, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert res_miss["ok"] is False and res_miss["status"] == "INCOMPLETE" and res_miss["compared_keys"] == 0
    assert any(f["reason"] == "missing_table" for f in res_miss["failures"])

    # Missing data still fails with allow_cross_profile=True
    res_override = compare_tables(a_miss, b_miss, allow_cross_profile=True)
    assert res_override["ok"] is False and res_override["status"] == "INCOMPLETE"

    # Header-only tables
    a_hdr = _write_deck(tmp_path / "a_hdr", rows="")
    b_hdr = _write_deck(tmp_path / "b_hdr", rows="")
    res_hdr = compare_tables(a_hdr, b_hdr, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert res_hdr["ok"] is False and res_hdr["status"] == "INCOMPLETE"
    assert any(f["reason"] == "empty_table" for f in res_hdr["failures"])

    # Missing second declared table while first table is populated
    row = "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n"
    a_part = _write_deck(tmp_path / "a_part", rows=row, extra_table=True)
    b_part = _write_deck(tmp_path / "b_part", rows=row, extra_table=True)
    res_part = compare_tables(a_part, b_part, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert res_part["ok"] is False and res_part["status"] == "INCOMPLETE"
    assert any(f["reason"] == "missing_table" and f["table"] == "pts2.tab" for f in res_part["failures"])

    # CLI with valid profile JSONs and --json-out outside inputs
    prof_path = tmp_path / "prof.json"
    prof_path.write_text(json.dumps(_VALID_PROFILE), encoding="utf-8")
    out_json = tmp_path / "cli_out.json"
    rc = tol_main([str(a_miss), str(b_miss), "--expected-profile", str(prof_path), "--observed-profile", str(prof_path), "--json-out", str(out_json)])
    assert rc != 0
    cli_data = json.loads(out_json.read_text(encoding="utf-8"))
    assert cli_data["ok"] is False and cli_data["status"] == "INCOMPLETE"


@pytest.mark.parametrize("field", ["profile_id", "swan_exe_sha256", "omp_threads", "mpi"])
def test_r05_02_missing_required_profile_field(field):
    p_missing = {k: v for k, v in _VALID_PROFILE.items() if k != field}
    r_both = check_profile_compatibility(p_missing, p_missing)
    assert r_both["compatible"] is False and r_both["status"] == "UNKNOWN_PROFILE"
    r_one = check_profile_compatibility(_VALID_PROFILE, p_missing)
    assert r_one["compatible"] is False and r_one["status"] == "UNKNOWN_PROFILE"


@pytest.mark.parametrize(
    "bad_profile",
    [
        {"note": 1},
        {**_VALID_PROFILE, "profile_id": "   "},
        {**_VALID_PROFILE, "profile_id": None},
        {**_VALID_PROFILE, "swan_exe_sha256": "not-a-hex-digest"},
        {**_VALID_PROFILE, "swan_exe_sha256": "z" * 64},
        {**_VALID_PROFILE, "omp_threads": 0},
        {**_VALID_PROFILE, "omp_threads": True},
        {**_VALID_PROFILE, "mpi": False},
        {**_VALID_PROFILE, "mpi": -1},
    ],
)
def test_r05_02_malformed_profiles_never_return_exact(bad_profile):
    rec = [{"key": "flat:C", "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    chk = check_profile_compatibility(bad_profile, bad_profile)
    assert chk["compatible"] is False and chk["status"] == "UNKNOWN_PROFILE"
    res = compare_records(rec, rec, expected_profile=bad_profile, observed_profile=bad_profile)
    assert res["ok"] is False and res["status"] == "INCOMPATIBLE_PROFILE"
    assert res["profile_compatibility"]["status"] == "UNKNOWN_PROFILE"

    # Explicit override retains UNKNOWN_PROFILE label and does not promote policy
    diag = compare_records(rec, rec, expected_profile=bad_profile, observed_profile=bad_profile, allow_cross_profile=True)
    assert diag["ok"] is True
    assert diag["profile_compatibility"]["status"] == "UNKNOWN_PROFILE"
    assert diag["review_status"] == "candidate"
    assert "UNKNOWN_PROFILE" in format_comparison_report(diag)


def test_r05_02_changed_hash_under_same_label_fails():
    rec = [{"key": "flat:C", "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    p2 = {**_VALID_PROFILE, "swan_exe_sha256": "b" * 64}
    res = compare_records(rec, rec, expected_profile=_VALID_PROFILE, observed_profile=p2)
    assert res["ok"] is False and res["status"] == "INCOMPATIBLE_PROFILE"
    assert any(m["field"] == "swan_exe_sha256" for m in res["profile_compatibility"]["mismatches"])


def test_r05_03_coordinates_units_multicol_header_and_cli(tmp_path):
    from swanagent.tolerances import main as tol_main

    # Multi-column real SWAN header including [ ] blank for Qb passes when identical
    row_multi = "        2000.         2000.       50.0000       1.00284        7.9580        8.0444        6.6732       270.000       275.000       10.0625      0.000000\n"
    a_mc = _write_deck(tmp_path / "a_mc", rows=row_multi, header=_MULTI_COL_HEADER)
    b_mc = _write_deck(tmp_path / "b_mc", rows=row_multi, header=_MULTI_COL_HEADER)
    res_mc = compare_tables(a_mc, b_mc, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert res_mc["ok"] is True and res_mc["compared_keys"] == 1

    # X-only shift, Y-only shift, Hsig in [ft], Period in [min], missing Hsig unit [ ]
    base_row = "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n"
    a = _write_deck(tmp_path / "a", rows=base_row)
    a_before = hashlib.sha256((a / "pts.tab").read_bytes()).hexdigest()

    cases = [
        ("x_shift", "2000.0000 2000.0000", "3000.0000 2000.0000", "location_mismatch"),
        ("y_shift", "2000.0000 2000.0000", "2000.0000 2500.0000", "location_mismatch"),
        ("hs_ft", "[m] [sec]", "[ft] [sec]", "unit_mismatch"),
        ("per_min", "[sec] [degr]", "[min] [degr]", "unit_mismatch"),
        ("hs_missing_unit", "[m] [sec]", "[ ] [sec]", "missing_unit"),
    ]
    prof_path = tmp_path / "prof.json"
    prof_path.write_text(json.dumps(_VALID_PROFILE), encoding="utf-8")

    for name, old, new, expected_reason in cases:
        b = _write_deck(tmp_path / f"b_{name}", rows=base_row)
        tab = b / "pts.tab"
        txt = tab.read_text(encoding="utf-8")
        assert old in txt
        tab.write_text(txt.replace(old, new, 1), encoding="utf-8")
        b_before = hashlib.sha256(tab.read_bytes()).hexdigest()

        res = compare_tables(a, b, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
        assert res["ok"] is False, (name, res)
        assert any(f["reason"] == expected_reason for f in res["failures"]), (name, res["failures"])

        rc = tol_main([str(a), str(b), "--expected-profile", str(prof_path), "--observed-profile", str(prof_path)])
        assert rc != 0
        assert hashlib.sha256((a / "pts.tab").read_bytes()).hexdigest() == a_before
        assert hashlib.sha256(tab.read_bytes()).hexdigest() == b_before

    # Record-level missing coordinate and nonfinite coordinate
    r_base = [{"key": "p:1", "x": 2000.0, "y": 2000.0, "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}}]
    r_no_y = [{**r_base[0], "y": None}]
    assert any(f["reason"] == "missing_coordinate" for f in compare_records(r_base, r_no_y, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["failures"])
    r_nan_x = [{**r_base[0], "x": float("nan")}]
    assert any(f["reason"] == "nonfinite_coordinate" for f in compare_records(r_base, r_nan_x, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["failures"])

    # Two-point unambiguous reorder control still passes
    r_two = [
        {"key": "p:A", "x": 1000.0, "y": 500.0, "hs": 1.0, "period": 8.0, "direction": 270.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
        {"key": "p:B", "x": 2000.0, "y": 500.0, "hs": 0.8, "period": 8.2, "direction": 268.0, "wet": True, "units": {"hs": "m", "period": "s", "direction": "deg"}},
    ]
    assert compare_records(r_two, [r_two[1], r_two[0]], expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["ok"] is True


# ---------------------------------------------------------------------------
# Permanent regression tests for R05-03B (coordinate units & read_run_tables)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("axis", ["x", "y"])
def test_r05_03b_coordinate_unit_mismatch_and_cli(tmp_path, axis):
    from swanagent.tolerances import main as tol_main

    base_row = "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n"
    a = _write_deck(tmp_path / f"a_{axis}", rows=base_row)
    b = _write_deck(tmp_path / f"b_{axis}", rows=base_row)
    assert compare_tables(a, b, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["ok"] is True

    tab = b / "pts.tab"
    hdr = "% [m] [m] [m] [m] [sec] [degr]"
    toks = hdr.split()
    toks[1 if axis == "x" else 2] = "[ft]"
    tab.write_text(tab.read_text(encoding="utf-8").replace(hdr, " ".join(toks), 1), encoding="utf-8")

    a_sha = hashlib.sha256((a / "pts.tab").read_bytes()).hexdigest()
    b_sha = hashlib.sha256(tab.read_bytes()).hexdigest()

    res = compare_tables(a, b, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert res["ok"] is False and res["per_variable"] == {}
    f0 = res["failures"][0]
    assert f0["reason"] == "unsupported_coordinate_unit"
    assert f0["axis"] == axis and f0["side"] == "observed"
    assert f0["table"] == "pts.tab" and f0["point"] == "C"
    assert f0["expected_unit"] == "m" and f0["observed_unit"] == "ft"

    # Profile override cannot mask coordinate unit error
    res_ovr = compare_tables(a, b, allow_cross_profile=True)
    assert res_ovr["ok"] is False and res_ovr["per_variable"] == {}

    # CLI exits nonzero and JSON agrees without modifying inputs
    prof_path = tmp_path / "prof.json"
    prof_path.write_text(json.dumps(_VALID_PROFILE), encoding="utf-8")
    out_json = tmp_path / f"cli_{axis}.json"
    rc = tol_main([str(a), str(b), "--expected-profile", str(prof_path), "--observed-profile", str(prof_path), "--json-out", str(out_json)])
    assert rc != 0
    assert json.loads(out_json.read_text(encoding="utf-8"))["ok"] is False
    assert hashlib.sha256((a / "pts.tab").read_bytes()).hexdigest() == a_sha
    assert hashlib.sha256(tab.read_bytes()).hexdigest() == b_sha


def test_r05_03b_both_unsupported_blank_spherical_aliases_and_reordered_cols(tmp_path):
    from swanagent.tolerances import read_run_tables

    base_row = "2000.0000 2000.0000 50.0000 1.00284 7.9580 270.000\n"
    # Both sides carrying [ft] in Cartesian fails structurally
    ft_hdr = "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n% Xp Yp Depth Hsig TPsmoo Dir\n% [ft] [ft] [m] [m] [sec] [degr]\n%\n"
    a_ft = _write_deck(tmp_path / "a_ft", rows=base_row, header=ft_hdr)
    b_ft = _write_deck(tmp_path / "b_ft", rows=base_row, header=ft_hdr)
    r_ft = compare_tables(a_ft, b_ft, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_ft["ok"] is False and any(f["reason"] == "unsupported_coordinate_unit" and f["side"] == "both" for f in r_ft["failures"])

    # Blank [ ] coordinate unit fails structurally
    blank_hdr = "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n% Xp Yp Depth Hsig TPsmoo Dir\n% [ ] [m] [m] [m] [sec] [degr]\n%\n"
    a_bl = _write_deck(tmp_path / "a_bl", rows=base_row, header=blank_hdr)
    b_ok = _write_deck(tmp_path / "b_ok", rows=base_row)
    r_bl = compare_tables(a_bl, b_ok, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_bl["ok"] is False and any(f["reason"] == "missing_coordinate_unit" and f["axis"] == "x" for f in r_bl["failures"])

    # Equivalent alias [metre] vs [m] passes
    alias_hdr = "%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n% Xp Yp Depth Hsig TPsmoo Dir\n% [metre] [meters] [m] [m] [sec] [degr]\n%\n"
    a_al = _write_deck(tmp_path / "a_al", rows=base_row, header=alias_hdr)
    assert compare_tables(a_al, b_ok, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["ok"] is True

    # Spherical deck with [degr] passes; spherical deck with [m] fails
    def _write_sph(root: Path, xy_unit: str) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        (root / "sph.swn").write_text(
            "PROJ 'sph' 'A1'\nCOORD SPHERICAL\nPOINTS 'PTS' 106.5 -7.0\n"
            "TABLE 'PTS' HEAD 'pts.tab' XP YP DEP HS TPS DIR\nCOMPUTE\nSTOP\n",
            encoding="utf-8",
        )
        (root / "PTS.names").write_text("S1\n", encoding="utf-8")
        (root / "pts.tab").write_text(
            f"%\n%\n% Run:A1 Table:PTS SWAN version:41.51AB\n%\n% Xp Yp Depth Hsig TPsmoo Dir\n"
            f"% [{xy_unit}] [{xy_unit}] [m] [m] [sec] [degr]\n%\n"
            "106.5000 -7.0000 50.0000 1.00284 7.9580 270.000\n",
            encoding="utf-8",
        )
        return root

    s1 = _write_sph(tmp_path / "sph1", "degr")
    s2 = _write_sph(tmp_path / "sph2", "deg")
    s_bad = _write_sph(tmp_path / "sph_bad", "m")
    assert compare_tables(s1, s2, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)["ok"] is True
    r_sph_bad = compare_tables(s1, s_bad, expected_profile=_VALID_PROFILE, observed_profile=_VALID_PROFILE)
    assert r_sph_bad["ok"] is False and any(f["reason"] == "unsupported_coordinate_unit" for f in r_sph_bad["failures"])

    # Public read_run_tables returns coord_system, declared_tables, and parsed x/y units
    info = read_run_tables(s1, case_prefix="sph")
    assert info["coord_system"] == "spherical"
    assert info["declared_tables"] == ["pts.tab"]
    assert info["records"][0]["units"]["x"] == "degr" and info["records"][0]["units"]["y"] == "degr"
