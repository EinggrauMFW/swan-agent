"""Tests: the checker passes the reference outputs and catches broken runs.

Reference data are unpacked from SWAN-Repo (set SWAN_REPO to override).
"""
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from swancheck import parsers as P
from swancheck.checks import Options, check_case
from swancheck.cli import case_dir, extract_reference, main
from swancheck.spectra import hs_tm01, tail_moment, tail_share

REPO = Path(os.environ.get("SWAN_REPO", "/nonexistent"))


@pytest.fixture(scope="session")
def ref_root(tmp_path_factory):
    if not REPO.exists():
        pytest.skip("SWAN_REPO (test-case tarballs) not set")
    return extract_reference(REPO, tmp_path_factory.mktemp("ref"))


@pytest.fixture
def run_copy(ref_root, tmp_path):
    """A fresh copy of the refrac reference run, posing as a new SWAN run."""
    def make(case="refrac"):
        dst = tmp_path / case
        shutil.copytree(case_dir(ref_root, case), dst)
        if not (dst / "norm_end").exists():
            (dst / "norm_end").write_text("  Normal end of run A11 \n")
        return dst
    return make


def status(reports, name):
    return {c.name: c.status for r in reports for c in r.checks}.get(name)


# ---- parsers ---------------------------------------------------------------
def test_parse_swn_tables(ref_root):
    s = P.parse_swn(case_dir(ref_root, "refrac") / "a11refr.swn")
    t = s.table_for_file("a11ref01.tab")
    assert not t.header and t.quantities == ["DIST", "HS", "TM01", "DIR", "DEP", "RTP"]
    assert [x.fname for x in s.specs] == ["a11ref01.spc"]


def test_parse_prt_accuracy(ref_root):
    prt = P.parse_prt(case_dir(ref_root, "haringvliet") / "f31har01.prt")
    assert prt.stopped and not prt.errors
    assert prt.blocks[-1].iterations == 18
    assert prt.blocks[-1].final_accuracy == pytest.approx(99.52)
    assert prt.blocks[-1].required == pytest.approx(99.5)


def test_header_table_vector_columns(ref_root):
    t = P.parse_table(case_dir(ref_root, "haringvliet") / "f31har01.tab")
    assert t.columns[:3] == ["DIST", "DEP", "HS"] and "FORCE_Y" in t.columns
    assert t.version == "41.41" and t["HS"][0] == pytest.approx(3.18749)


def test_exception_values_become_nan(ref_root):
    tabs = P.tables_in_prt(case_dir(ref_root, "refrac") / "a11refr.prt")
    assert np.isnan(tabs[0]["HS"][-1])          # dry point at the shore, written as -9


def test_spc_hs_matches_table(ref_root):
    d = case_dir(ref_root, "shoal")
    sp = P.parse_spc(d / "a21sho01.spc")
    tab = P.parse_table(d / "a21sho01.tbl")
    hs = [hs_tm01(sp.freqs, sp.energy_1d(0, i), pwtail=4)[0] for i in range(len(sp.locations))]
    np.testing.assert_allclose(hs, tab["HS"], rtol=1e-3)


def test_spectral_tail_matches_swan():
    # E ~ f^-4 above the top frequency: the tail adds E(fh) fh / 3 to m0, E(fh) fh^2 / 2 to m1
    f = np.geomspace(0.05, 1.0, 32)
    e = np.where(f < 0.8, 0.0, 1.0)              # all energy at the top: short local wind sea
    assert tail_moment(f, e, 0, 4) == pytest.approx(1.0 / 3)
    assert tail_moment(f, e, 1, 4) == pytest.approx(0.5)
    assert tail_moment(f, e, 0, 1) == 0.0       # not integrable: no tail
    hs0, _ = hs_tm01(f, e)
    hs4, _ = hs_tm01(f, e, pwtail=4)
    m0 = np.trapezoid(e, f)
    assert hs4 == pytest.approx(4 * np.sqrt(m0 + 1 / 3)) and hs4 > hs0
    assert hs_tm01(f, e, fmax=0.9, pwtail=4) == hs_tm01(f, e, fmax=0.9)   # band-limited: no tail
    assert tail_share(f, e, 4) == pytest.approx((1 / 3) / (m0 + 1 / 3))


def test_pwtail_from_swn(tmp_path):
    def pw(body):
        p = tmp_path / "t.swn"
        p.write_text("PROJ 'x' 'A1'\n" + body + "\nCOMPUTE\nSTOP\n")
        return P.parse_swn(p).pwtail
    assert pw("GEN3") == 4 and pw("GEN3 WESTH") == 4 and pw("") == 4
    assert pw("GEN3 JANSSEN") == 5 and pw("GEN1") == 5
    assert pw("GEN3\nSET PWTAIL=4.5") == 4.5 and pw("SET PWTAIL 3\nGEN3 JANS") == 5


def test_spc_2d_synthetic(tmp_path):
    f = np.array([0.1, 0.2])
    txt = ["SWAN   1", "$ Data produced by SWAN version 41.51", "LOCATIONS", "1", "0. 0.",
           "AFREQ", "2", "0.1", "0.2", "NDIR", "4", "0.", "90.", "180.", "270.",
           "QUANT", "1", "VaDens", "m2/Hz/degr", "-99.", "FACTOR", "0.01",
           "1 1 1 1", "2 2 2 2"]
    (tmp_path / "x.spc").write_text("\n".join(txt) + "\n")
    sp = P.parse_spc(tmp_path / "x.spc")
    assert sp.is_2d and sp.version == "41.51"
    np.testing.assert_allclose(sp.energy_1d(0, 0), [0.01 * 4 * 90, 0.02 * 4 * 90])


def test_nonstationary_blocks(tmp_path):
    lines = []
    for t, acc in (("20200101.000000", 99.8), ("20200101.010000", 97.0)):
        lines += [f" Time of computation ->  {t}", " iteration    1; sweep 1",
                  " not possible to compute, first iteration", " iteration    2; sweep 1",
                  f" accuracy OK in  {acc:.2f} % of wet grid points ( 99.50 % required)"]
    lines += [" STOP"]
    (tmp_path / "a.prt").write_text("\n".join(lines))
    prt = P.parse_prt(tmp_path / "a.prt")
    assert [b.final_accuracy for b in prt.blocks] == [99.8, 97.0]


# ---- checks: reference outputs pass ---------------------------------------
def test_selftest_has_no_failures(ref_root, capsys):
    assert main(["selftest", "--ref-root", str(ref_root)]) == 0


def test_identical_copy_passes_reference(run_copy, ref_root):
    reps = check_case("refrac", run_copy(), case_dir(ref_root, "refrac"))
    assert all(r.status == "PASS" for r in reps), [c for r in reps for c in r.checks if c.status != "PASS"]
    assert status(reps, "reference:a11ref01.tab:HS") == "PASS"


# ---- checks: broken runs are caught ---------------------------------------
def test_missing_norm_end_fails(run_copy, ref_root):
    d = run_copy()
    (d / "norm_end").unlink()
    assert status(check_case("refrac", d, case_dir(ref_root, "refrac")), "norm_end") == "FAIL"


def test_error_in_prt_fails(run_copy, ref_root):
    d = run_copy()
    with open(d / "a11refr.prt", "a") as f:
        f.write("\n ** Severe error     : grid file not found\n")
    assert status(check_case("refrac", d, case_dir(ref_root, "refrac")), "prt_errors") == "FAIL"


def test_low_accuracy_fails(run_copy, ref_root):
    d = run_copy()
    p = d / "a11refr.prt"
    p.write_text(p.read_text().replace("accuracy OK in  99.97 %", "accuracy OK in  98.10 %"))
    assert status(check_case("refrac", d, case_dir(ref_root, "refrac")), "accuracy") == "FAIL"


def test_aborted_run_fails(run_copy, ref_root):
    d = run_copy()
    p = d / "a11refr.prt"
    p.write_text(p.read_text().replace(" STOP", ""))
    assert status(check_case("refrac", d, case_dir(ref_root, "refrac")), "prt_stop") == "FAIL"


def test_missing_output_fails(run_copy, ref_root):
    d = run_copy()
    (d / "a11ref01.spc").unlink()
    assert status(check_case("refrac", d, case_dir(ref_root, "refrac")), "output:a11ref01.spc") == "FAIL"


def test_hs_drift_fails_reference_and_analytic(run_copy, ref_root):
    d = run_copy()
    p = d / "a11ref01.tab"
    rows = [l.split() for l in p.read_text().splitlines() if l.strip()]
    out = []
    for r in rows:
        r[1] = f"{float(r[1]) * 1.08:.4E}" if float(r[1]) > 0 else r[1]   # +8% Hs
        out.append("  ".join(r))
    p.write_text("\n".join(out) + "\n")
    reps = check_case("refrac", d, case_dir(ref_root, "refrac"))
    assert status(reps, "reference:a11ref01.tab:HS") == "FAIL"
    assert status(reps, "analytic:HS") == "FAIL"
    assert status(reps, "reference:a11ref01.tab:TM01") == "PASS"


def test_tm01_drift_fails(run_copy, ref_root):
    d = run_copy("shoal")
    p = d / "a21sho01.tbl"
    lines = p.read_text().splitlines()
    out = []
    for l in lines:
        if l.startswith("%") or not l.strip():
            out.append(l)
        else:
            v = l.split()
            v[2] = f"{float(v[2]) * 1.1:.4f}"
            out.append("  ".join(v))
    p.write_text("\n".join(out) + "\n")
    reps = check_case("shoal", d, case_dir(ref_root, "shoal"))
    assert status(reps, "reference:a21sho01.tbl:TM01") == "FAIL"


def _nonstat_run(tmp_path, n_steps_done, mxitns_lines=True):
    d = tmp_path / "ns"
    d.mkdir()
    (d / "ns.swn").write_text("PROJECT 'p' 'A1'\nMODE NONSTATIONARY TWODIMENSIONAL\n"
                              "CGRID UNSTRUCTURED CIRCLE 36 0.05 1.0 30\nREADGRID UNSTRUC TRIANGLE 'ns'\n"
                              "COMPUTE NONSTAT 19961228.030000 30. MIN 19961228.050000\nSTOP\n")
    lines = [" MODE NONSTATIONARY TWODIMENSIONAL"]
    for k in range(n_steps_done):
        lines += [f" Time of computation ->  19961228.{3 + (k + 1) // 2:02d}{30 * ((k + 1) % 2):02d}00      in sec: 1.",
                  "       not possible to compute accuracy, first iteration"]
    lines += ["", " STOP"]
    (d / "ns.prt").write_text("\n".join(lines) + "\n")
    (d / "norm_end").write_text("Normal end of run A1\n")
    return d


def test_flexible_mesh_nonstationary_checks_time_steps(tmp_path):
    """Sumba: unstructured time-varying runs print no convergence lines (one iteration per
    step), so every run came out WARN. Now every time step must be there instead."""
    from swancheck.checks import check_run
    swn = P.parse_swn(_nonstat_run(tmp_path, 4) / "ns.swn")
    assert swn.nonstationary and swn.nonstat_steps == 4
    rep = check_run(tmp_path / "ns", "ns.swn")
    acc = next(c for c in rep.checks if c.name == "accuracy")
    assert acc.status == "PASS" and acc.metrics == {"time_steps": 4, "expected_steps": 4}


def test_nonstationary_missing_steps_fail(tmp_path):
    from swancheck.checks import check_run
    _nonstat_run(tmp_path, 2)
    rep = check_run(tmp_path / "ns", "ns.swn")
    acc = next(c for c in rep.checks if c.name == "accuracy")
    assert acc.status == "FAIL" and "only 2 of 4" in acc.detail
