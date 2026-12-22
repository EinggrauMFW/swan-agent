"""A run its own runner rejects must end FAIL, and batch must never reuse it.

SWAN can write `norm_end` while `swan_runner` records an error (input or executable changed
during the run, serial copies instead of MPI) or the process exits non-zero. These tests use a
fake solver process, so they also run where SWAN is not installed (the CI `test` jobs)."""
import json
import os
import subprocess as sp
from pathlib import Path

import pytest

import swan_runner as SR
from swanagent import batch as B, pipeline as PL
from swanagent.quality import build_quality_record

REQUEST = """name: flat
domain: {length: [4000, 4000], resolution: 100}
bathymetry: {depth: 50}
waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}
physics: propagation
points: [{name: C, x: 2000, y: 2000}]
map: false
"""
PRT = """ SWAN version: 41.51AB
 iteration    2; sweep 4
 accuracy OK in 100.00 % of wet grid points ( 99.50 % required)
 STOP
"""
TAB = """%
% Run:A1    Table:PTS               SWAN version:41.51AB
%
%       Xp            Yp            Depth         Hsig          TPsmoo        Tm01          Dir
%       [m]           [m]           [m]           [m]           [sec]         [sec]         [degr]
%
        2000.         2000.       50.0000       1.00284        7.9580        6.6732       270.000
"""


@pytest.fixture
def solver(tmp_path, monkeypatch):
    """A fake SWAN that ends normally. `solver["rc"]` is its exit code, `solver["during"](folder)`
    runs while it 'computes'."""
    exe = tmp_path / "bin" / "swan.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"solver A")
    exe.chmod(0o755)
    monkeypatch.setattr(PL, "swan_exe", lambda: exe)
    monkeypatch.setattr("swanagent.paths.swan_exe", lambda: exe)
    monkeypatch.delenv("SWAN_MPI", raising=False)
    ctl = {"rc": 0, "during": None, "exe": exe}
    real = sp.run

    def run(cmd, cwd=None, **k):
        if cwd is None or not Path(cwd, "INPUT").is_file():
            return real(cmd, cwd=cwd, **k)
        folder = Path(cwd)
        for f in SR.declared_outputs((folder / "INPUT").read_text()):
            (folder / f).write_text(TAB)
        (folder / "PRINT").write_text(PRT)
        (folder / "norm_end").write_text("")
        if ctl["during"]:
            ctl["during"](folder)
        return sp.CompletedProcess(cmd, ctl["rc"], "", "")
    monkeypatch.setattr(SR.subprocess, "run", run)
    # the table is all these tests need; the fake spectrum is not a spectrum
    monkeypatch.setattr(PL.C, "check_run", lambda *a, **k: _Report())
    return ctl


class _Report:
    checks, status = [], "PASS"


def _run(tmp_path, name="o"):
    req = tmp_path / "flat.yaml"
    req.write_text(REQUEST)
    return PL.run_request(str(req), tmp_path / name, omp_threads=1)


def _rewrite_input(folder):
    """Change what the solver reads and put it back, as root or a chmod can."""
    p = folder / "INPUT"
    before = p.read_bytes()
    os.chmod(p, 0o644)
    p.write_bytes(before.replace(b"PAR 1.", b"PAR 2."))
    p.write_bytes(before)
    os.chmod(p, 0o444)


def test_clean_run_still_passes(tmp_path, solver):
    out = _run(tmp_path)
    assert out.status == "PASS" and out.error is None and out.run["ok"], out.report_text()


@pytest.mark.skipif(os.name == "nt", reason="Windows locks INPUT: the write itself is refused")
def test_input_changed_during_run_fails(tmp_path, solver):
    solver["during"] = _rewrite_input
    out = _run(tmp_path)
    assert out.run["completed"] and out.run["errors"]
    assert out.status == "FAIL" and "not trusted" in out.error
    assert out.quality["execution"] == "FAIL"
    assert json.loads((tmp_path / "o" / "outcome.json").read_text())["status"] == "FAIL"
    assert "not trusted" in (tmp_path / "o" / "report.txt").read_text()


def test_executable_swapped_during_run_fails(tmp_path, solver):
    solver["during"] = lambda folder: solver["exe"].write_bytes(b"solver B")
    out = _run(tmp_path)
    assert out.status == "FAIL" and "changed during the run" in out.error


def test_nonzero_exit_code_fails(tmp_path, solver):
    solver["rc"] = 139
    out = _run(tmp_path)
    assert out.run["completed"] and not out.run["errors"]
    assert out.status == "FAIL" and "exit code 139" in out.error


def test_untrusted_spinup_fails_the_main_run(tmp_path, solver, monkeypatch):
    from swanagent import request as RQ
    real = RQ.build_runs

    def with_spinup(req, folder):
        runs = real(req, folder)
        runs[0].spinup, runs[0].hot_file = dict(runs[0].spec), "flat_spin.hot"
        return runs
    monkeypatch.setattr(RQ, "build_runs", with_spinup)

    def during(folder):
        if folder.name == "spinup":
            (folder / "flat_spin.hot").write_text("hot")
            solver["rc"] = solver["spin_rc"]
        else:
            solver["rc"] = 0
    solver["during"] = during
    solver["spin_rc"] = 0
    assert _run(tmp_path, "good").status == "PASS"
    solver["spin_rc"] = 3
    out = _run(tmp_path, "bad")
    assert out.run["ok"] and out.status == "FAIL" and "spin-up failed" in out.error
    # nested grids must not run from it either
    monkeypatch.setitem(globals(), "REQUEST", REQUEST + "nests: [{name: fine, bathymetry: {depth: 50}, domain: "
                                                        "{origin: [1000, 1000], length: [1000, 1000], resolution: 50}}]\n")
    solver["spin_rc"] = 0
    assert [n.run is not None for n in _run(tmp_path, "good2").nests] == [True]
    solver["spin_rc"] = 3
    nest, = _run(tmp_path, "bad2").nests
    assert nest.run is None and nest.status == "FAIL"


def test_quality_of_a_stored_untrusted_run():
    old = {"status": "PASS", "stage": "done", "error": None, "checks": [], "run": {"completed": True, "ok": False}}
    assert build_quality_record(old)["execution"] == "FAIL"
    old["run"] = {"completed": True}                    # records from before `ok` was stored
    assert build_quality_record(old)["execution"] == "PASS"


# ------------------------------------------------------------------ batch
def _batch(tmp_path):
    req = tmp_path / "flat.yaml"
    req.write_text(REQUEST)
    return B.run_batch([str(req)], tmp_path / "out", threads=1, plot=False, log=lambda *a, **k: None)["flat"]


class _Here:
    """ProcessPoolExecutor stand-in: runs in this process, so the fake solver is seen."""
    def __init__(self, max_workers=None): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def submit(self, fn, *a):
        from concurrent.futures import Future
        f = Future()
        try:
            f.set_result(fn(*a))
        except Exception as e:                          # noqa: BLE001
            f.set_exception(e)
        return f


def test_batch_reruns_an_untrusted_run(tmp_path, solver, monkeypatch):
    monkeypatch.setattr(B, "ProcessPoolExecutor", _Here)
    solver["rc"] = 139
    assert _batch(tmp_path)["status"] == "FAIL"
    solver["rc"] = 0
    second = _batch(tmp_path)
    assert (second["action"], second["status"]) == ("ran", "PASS"), second
    assert _batch(tmp_path)["action"] == "reused"


@pytest.mark.parametrize("where", ["main", "nest", "spinup"])
def test_batch_does_not_reuse_a_pass_stored_by_v030(tmp_path, solver, monkeypatch, where):
    """v0.3.0 stored PASS with run.ok false; such a case must rerun after upgrading."""
    monkeypatch.setattr(B, "ProcessPoolExecutor", _Here)
    real = B._run_pipeline

    def v030(req, rd, *a):
        res = real(req, rd, *a)
        f = Path(rd, "outcome.json")
        o = json.loads(f.read_text())
        bad = {"name": "bad", "status": "PASS", "run": {"completed": True, "ok": False}, "nests": []}
        if where == "main":
            o["run"]["ok"] = False
        elif where == "nest":
            o["nests"] = [bad]
        else:
            Path(rd, "spinup").mkdir()
            Path(rd, "spinup", "outcome.json").write_text(json.dumps(bad))
        f.write_text(json.dumps(o))
        late = res["produced"]["late"]
        late.update(B.BR.produced(rd, ["outcome.json"])["files"])
        return res
    v030.bindings = B._plan_bindings
    monkeypatch.setattr(B, "_run_pipeline", v030)
    assert _batch(tmp_path)["status"] == "PASS"
    monkeypatch.setattr(B, "_run_pipeline", real)
    again = _batch(tmp_path)
    assert again["action"] == "ran" and again["reasons"] == ["status_fail"], again
    assert "not trusted" in again["reason"]
    assert _batch(tmp_path)["action"] == "reused"
