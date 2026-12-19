"""RUN-01 PR 3: batch reuse bound to resolved inputs and completed attempts (C01-C26)."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from swanagent import batch as B

HERE = Path(__file__).parent


def cache_runner(req, rundir, threads, timeout, plot, theme=None):
    """Offline stand-in for an automatic provider: the bathymetry it consumes is chosen from
    $SWANAGENT_CACHE/<stem>.asc, never named in the request. Every dispatch is appended to
    $SWANAGENT_TEST_DISPATCH_LOG (outside the case folders, so _previous moves keep it)."""
    stem = Path(req).stem
    picked = _picked(req)
    data = picked.read_bytes()
    with open(os.environ["SWANAGENT_TEST_DISPATCH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"case": stem, "consumed": picked.name,
                            "sha256": hashlib.sha256(data).hexdigest()}) + "\n")
    rd = Path(rundir)
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "outcome.json").write_text(json.dumps({"status": "PASS"}))
    return "PASS"


def _picked(req):
    return Path(os.environ["SWANAGENT_CACHE"]) / f"{Path(req).stem}.asc"


def _bindings(req):
    """What the stand-in provider would pick for this request, reported before dispatch."""
    return [{"id": "bathymetry.cache", "role": "bathymetry", "origin": "cache", "path": _picked(req),
             "locator": f"provider:testcache/{Path(req).stem}"}]


def fixture_solver(threads, mpi):
    return json.loads((HERE / "fixtures" / "solver_identity" / "serial_reference.json").read_text())


cache_runner.bindings = _bindings
cache_runner.solver = fixture_solver


def setup_cases(tmp_path, monkeypatch):
    cache, reqs = tmp_path / "cache", tmp_path / "reqs"
    cache.mkdir()
    reqs.mkdir()
    paths = []
    for c in "AB":
        (cache / f"{c}.asc").write_bytes(f"ncols 2\nnrows 2\n{c} 10 10\n".encode() * 50)
        p = reqs / f"{c}.yaml"
        p.write_text(f"name: {c}\ndomain: {{length: [4000, 4000], resolution: 100}}\n"
                     "waves: {hs: 1.0, tp: 8, dir: 270}\n")
        paths.append(str(p))
    log = tmp_path / "dispatch.jsonl"
    monkeypatch.setenv("SWANAGENT_CACHE", str(cache))
    monkeypatch.setenv("SWANAGENT_TEST_DISPATCH_LOG", str(log))
    return paths, cache, log


def dispatches(log):
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return {c: sum(r["case"] == c for r in rows) for c in "AB"}, rows


def batch(paths, out, evidence, n):
    led = B.run_batch(paths, out, runner=cache_runner, threads=1, plot=False, log=lambda *a, **k: None)
    (evidence / f"summary_{n}.json").write_bytes((out / "batch_summary.json").read_bytes())
    return led


def test_c01_auto_selected_cache_change_reruns_only_that_case(tmp_path, monkeypatch):
    paths, cache, log = setup_cases(tmp_path, monkeypatch)
    out, ev = tmp_path / "out", tmp_path / "evidence"
    ev.mkdir()
    first = batch(paths, out, ev, 1)
    assert {c: first[c]["action"] for c in "AB"} == {"A": "ran", "B": "ran"}
    second = batch(paths, out, ev, 2)
    assert {c: second[c]["action"] for c in "AB"} == {"A": "reused", "B": "reused"}
    # replace only A's selected bytes: same length, original nanosecond mtime
    a = cache / "A.asc"
    st, old = a.stat(), a.read_bytes()
    a.write_bytes(old.replace(b"A 10 10", b"A 11 11"))
    os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert a.stat().st_size == st.st_size and a.stat().st_mtime_ns == st.st_mtime_ns
    assert hashlib.sha256(a.read_bytes()).hexdigest() != hashlib.sha256(old).hexdigest()
    # third invocation in a fresh process
    code = ("import json,sys; sys.path.insert(0, sys.argv[3]); import test_batch_runrecord as T;"
            "from swanagent import batch as B;"
            "led = B.run_batch(json.loads(sys.argv[1]), sys.argv[2], runner=T.cache_runner, threads=1,"
            " plot=False, log=lambda *a, **k: None);"
            "print(json.dumps({c: led[c]['action'] for c in 'AB'}))")
    r = subprocess.run([sys.executable, "-c", code, json.dumps(paths), str(out), str(HERE)],
                       capture_output=True, text=True, env=os.environ.copy())
    assert r.returncode == 0, r.stderr[-2000:]
    third = json.loads(r.stdout.strip().splitlines()[-1])
    counts, rows = dispatches(log)
    assert third == {"A": "ran", "B": "reused"}, (third, counts)
    assert counts == {"A": 2, "B": 1}
    assert rows[-1]["consumed"] == "A.asc" and rows[-1]["sha256"] == hashlib.sha256(a.read_bytes()).hexdigest()
    assert list((out / B.PREVIOUS / "A").iterdir()), "earlier A attempt preserved"
    assert (out / "A" / "run_record.json").is_file()


# ------------------------------------------------------------------ C26 real SWAN through run_batch
def counting_pipeline(req, rundir, threads, timeout, plot, theme=None):
    """The real default pipeline, with each dispatch appended to the test log (process-safe)."""
    with open(os.environ["SWANAGENT_TEST_DISPATCH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"case": Path(req).stem}) + "\n")
    return B._run_pipeline(req, rundir, threads, timeout, plot, theme)


counting_pipeline.bindings = B._plan_bindings


def _have_swan():
    try:
        from swanagent.paths import swan_exe
        swan_exe()
        return True
    except FileNotFoundError:
        return False


import pytest  # noqa: E402


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_c26_real_swan_batch_run_reuse_then_rerun(tmp_path, monkeypatch):
    log = tmp_path / "dispatch.jsonl"
    monkeypatch.setenv("SWANAGENT_TEST_DISPATCH_LOG", str(log))
    req = tmp_path / "flat.yaml"
    body = ("name: flat\ndomain: {{length: [4000, 4000], resolution: 100}}\nbathymetry: {{depth: 50}}\n"
            "waves: {{hs: {hs}, tp: 8, dir: 270, spread: 10}}\nphysics: propagation\n"
            "points: [{{name: C, x: 2000, y: 2000}}]\nmap: false\n")
    req.write_text(body.format(hs=1.0))
    out, ev = tmp_path / "out", tmp_path / "evidence"
    ev.mkdir()
    run = lambda n: (B.run_batch([str(req)], out, runner=counting_pipeline, threads=1, plot=False,  # noqa: E731
                                 log=lambda *a, **k: None), (ev / f"summary_{n}.json").write_bytes(
                                 (out / "batch_summary.json").read_bytes()))[0]
    n = lambda: len(log.read_text().splitlines()) if log.exists() else 0  # noqa: E731
    first = run(1)
    assert first["flat"]["action"] == "ran" and first["flat"]["status"] in ("PASS", "WARN"), first
    rec1 = (out / "flat" / "run_record.json").read_bytes()
    r1 = json.loads(rec1)
    assert n() == 1 and any(e["role"] == "deck" for e in r1["inputs"]) and r1["solver"]["mode"]["effective"]["omp_threads"] == "1"
    second = run(2)
    assert second["flat"]["action"] == "reused", second["flat"]
    assert n() == 1 and (out / "flat" / "run_record.json").read_bytes() == rec1
    req.write_text(body.format(hs=1.5))
    third = run(3)
    assert third["flat"]["action"] == "ran" and "physics_changed" in third["flat"]["reasons"], third["flat"]
    r3 = json.loads((out / "flat" / "run_record.json").read_bytes())
    assert n() == 2 and r3["case"]["attempt"] != r1["case"]["attempt"]
    assert r3["request"]["physics_sha256"] != r1["request"]["physics_sha256"]
    prev = list((out / B.PREVIOUS / "flat").iterdir())
    assert len(prev) == 1 and (prev[0] / "run_record.json").read_bytes() == rec1


# ------------------------------------------------------------------ R01C-01 consumed bytes
class _GenRunner:
    """Plans `data.bin` (content b"plan") plus a spin-up deck; the run hands the case `actual`
    (rel path -> bytes) in its run folder. The planned files never change on disk."""

    def __init__(self, tmp, actual):
        self.plan, self.actual = Path(tmp) / "plan", actual
        self.plan.mkdir(exist_ok=True)
        (self.plan / "data.bin").write_bytes(b"plan")
        (self.plan / "spin.swn").write_bytes(b"spin plan")

    def __call__(self, req, rundir, threads, timeout, plot, theme=None):
        rd = Path(rundir)
        rd.mkdir(parents=True, exist_ok=True)
        for rel, data in self.actual.items():
            (rd / rel).parent.mkdir(parents=True, exist_ok=True)
            (rd / rel).write_bytes(data)
        (rd / "outcome.json").write_text('{"status": "PASS"}')
        from swanagent import batchrecord as BR     # R07-01B: planned decks = producer evidence
        return {"status": "PASS", "produced": BR.produced(rd, ["outcome.json"])}

    def bindings(self, req):
        return [{"id": "plan.x.run.files.data.bin", "role": "other", "origin": "generated",
                 "path": self.plan / "data.bin", "locator": "generated/data.bin"},
                {"id": "plan.x.spinup.deck", "role": "deck", "origin": "generated",
                 "path": self.plan / "spin.swn", "locator": "generated/spinup/x_spin.swn"}]

    def solver(self, threads, mpi):
        return fixture_solver(threads, mpi)


_gen_runner = _GenRunner


def _one(tmp_path, runner):
    req = tmp_path / "x.yaml"
    if not req.exists():
        req.write_text("name: x\n")
    return B.run_batch([str(req)], tmp_path / "out", runner=runner, plot=False, log=lambda *a, **k: None)["x"]


import pytest as _pt  # noqa: E402


@_pt.mark.parametrize("actual", [{"data.bin": b"SWAPPED", "spinup/x_spin.swn": b"spin plan"},
                                 {"data.bin": b"plan", "spinup/x_spin.swn": b"spin CHANGED"},
                                 {"spinup/x_spin.swn": b"spin plan"}],
                      ids=["provider_swap", "spinup_deck_changed", "consumed_copy_missing"])
def test_r01c01_consumed_bytes_differ_from_plan_never_reusable(tmp_path, actual):
    first = _one(tmp_path, _gen_runner(tmp_path, actual))
    assert first["action"] == "error" and "not recorded as reusable" in first["error"], first
    rd = tmp_path / "out" / "x"
    assert not (rd / "batch_done.json").exists() and not (rd / "run_record.json").exists()
    assert (tmp_path / "plan" / "data.bin").read_bytes() == b"plan"          # plan untouched
    honest = _gen_runner(tmp_path, {"data.bin": b"plan", "spinup/x_spin.swn": b"spin plan"})
    assert _one(tmp_path, honest)["action"] == "ran"
    assert _one(tmp_path, honest)["action"] == "reused"


def test_r01c01_clean_control_reuses(tmp_path):
    honest = _gen_runner(tmp_path, {"data.bin": b"plan", "spinup/x_spin.swn": b"spin plan"})
    assert _one(tmp_path, honest)["action"] == "ran"
    again = _one(tmp_path, honest)
    assert again["action"] == "reused", again


def switch(r, *a):
    """Real pipeline; the request reads Hs 1.5 only while the pipeline runs."""
    old = Path(r).read_bytes()
    try:
        Path(r).write_bytes(old.replace(b"hs: 1.0", b"hs: 1.5"))
        return B._run_pipeline(r, *a)
    finally:
        Path(r).write_bytes(old)


switch.bindings = B._plan_bindings


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_r01c01_real_swan_transient_request_change(tmp_path):
    """Request is Hs 1.0 before and after the run, 1.5 while the pipeline read it."""
    req = tmp_path / "flat.yaml"
    req.write_text("name: flat\ndomain: {length: [4000, 4000], resolution: 100}\nbathymetry: {depth: 50}\n"
                   "waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}\nphysics: propagation\n"
                   "points: [{name: C, x: 2000, y: 2000}]\nmap: false\n")

    out = tmp_path / "out"
    run = lambda rn=None: B.run_batch([str(req)], out, runner=rn, threads=1, plot=False,  # noqa: E731
                                      log=lambda *a, **k: None)["flat"]
    first = run(switch)
    deck = (out / "flat" / "flat.swn").read_text()
    assert any("BOUN" in s and "1.5" in s for s in deck.splitlines())          # altered run happened
    assert first["action"] == "error" and "other bytes than planned" in first["error"], first
    assert not (out / "flat" / "batch_done.json").exists()
    again = run()
    assert again["action"] == "ran" and again["status"] in ("PASS", "WARN"), again
    assert any("BOUN" in s and "PAR 1. " in s for s in (out / "flat" / "flat.swn").read_text().splitlines())
    rec = json.loads((out / "flat" / "run_record.json").read_bytes())
    deck_sha = [e["sha256"] for e in rec["inputs"] if e["role"] == "deck"]
    assert deck_sha == [hashlib.sha256((out / "flat" / "flat.swn").read_bytes()).hexdigest()]
    assert run()["action"] == "reused"


# ------------------------------------------------------------------ R01C-02 malformed marker isolated
def _ok_runner(req, rundir, threads, timeout, plot, theme=None):
    Path(rundir).mkdir(parents=True, exist_ok=True)
    (Path(rundir) / "outcome.json").write_text('{"status": "PASS"}')
    return "PASS"


_ok_runner.bindings = lambda req: []
_ok_runner.solver = fixture_solver
_MISSING = object()


@_pt.mark.parametrize("outputs", [_MISSING, None, True, 1, 1.5, "outcome.json", {"a": 1}, [], [1], [None],
                                  ["/etc/passwd"], ["../x"], ["C:/x"], ["a\\..\\b"], ["con:"]],
                      ids=lambda v: "missing" if v is _MISSING else repr(v))
def test_r01c02_malformed_marker_outputs_isolated(tmp_path, outputs):
    reqs = []
    for n in ("flat", "other"):
        (tmp_path / f"{n}.yaml").write_text(f"name: {n}\n")
        reqs.append(str(tmp_path / f"{n}.yaml"))
    out = tmp_path / "out"
    go = lambda: B.run_batch(reqs, out, runner=_ok_runner, jobs=2, plot=False, log=lambda *a, **k: None)  # noqa: E731
    assert {k: v["action"] for k, v in go().items()} == {"flat": "ran", "other": "ran"}
    marker = out / "flat" / "batch_done.json"
    m = json.loads(marker.read_bytes())
    if outputs is _MISSING:
        del m["outputs"]
    else:
        m["outputs"] = outputs
    marker.write_text(json.dumps(m))
    damaged = marker.read_bytes()
    res = go()
    assert res["flat"]["action"] == "ran" and "record_corrupt" in res["flat"]["reasons"], res["flat"]
    assert res["other"]["action"] == "reused"
    assert res["flat"]["attempt"] != m["attempt"]
    assert (Path(res["flat"]["previous"]) / marker.name).read_bytes() == damaged
    s = json.loads((out / "batch_summary.json").read_bytes())
    assert s["counts"]["ran"] == s["counts"]["reused"] == 1
    for v in ("passwd", "con:"):
        assert v not in res["flat"].get("reason", "")


def test_r01c02_deeply_nested_marker_and_outcome(tmp_path):
    (tmp_path / "flat.yaml").write_text("name: flat\n")
    out = tmp_path / "out"
    go = lambda: B.run_batch([str(tmp_path / "flat.yaml")], out, runner=_ok_runner, plot=False,  # noqa: E731
                             log=lambda *a, **k: None)["flat"]
    go()
    (out / "flat" / "batch_done.json").write_text("[" * 100000 + "]" * 100000)
    assert go()["action"] == "ran"
    (out / "flat" / "outcome.json").write_text("[" * 100000 + "]" * 100000)
    r = go()
    assert r["action"] == "ran" and {"record_corrupt", "output_changed"} & set(r["reasons"]), r  # RUN-07


# ------------------------------------------------------------------ R01C-01B staged INPUT
import shutil as _sh  # noqa: E402
import subprocess as _sp  # noqa: E402

import swan_runner as _SR  # noqa: E402


def _fake_run_swan(tmp_path, monkeypatch, on_copy=None, during=None):
    """run_swan with a fake process boundary: records launches, optionally alters INPUT right
    after staging (on_copy) or while the 'solver' runs (during)."""
    deck = tmp_path / "w" / "flat.swn"
    deck.parent.mkdir()
    deck.write_text("PROJ 'x' '1'\nBOUN SIDE W CCW CON PAR 1. 8. 270. 10.\nCOMPUTE\nSTOP\n")
    launched = []
    real_copy = _sh.copy2

    def copy(src, dst, *a, **k):
        r = real_copy(src, dst, *a, **k)
        if Path(dst).name == "INPUT" and on_copy:
            on_copy(Path(dst))
        return r

    def run(cmd, cwd=None, **k):
        launched.append(Path(cwd, "INPUT").read_bytes())
        if during:
            during(Path(cwd, "INPUT"))
        Path(cwd, "norm_end").write_text("")
        return _sp.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(_SR.shutil, "copy2", copy)
    monkeypatch.setattr(_SR.subprocess, "run", run)
    exe = tmp_path / "fake_swan.exe"
    exe.write_bytes(b"not a solver")
    exe.chmod(0o755)
    res = _SR.run_swan(deck, workdir=deck.parent, exe=exe, mpi=1)
    return res, launched, deck


_alter = lambda p: p.write_bytes(p.read_bytes().replace(b"PAR 1.", b"PAR 1.5"))  # noqa: E731
_same_size = lambda p: p.write_bytes(p.read_bytes().replace(b"PAR 1.", b"PAR 2."))  # noqa: E731


@_pt.mark.parametrize("on_copy", [_alter, _same_size, lambda p: p.unlink()],
                      ids=["altered", "same_size_replacement", "removed"])
def test_r01c01b_staged_input_differs_never_launched(tmp_path, monkeypatch, on_copy):
    res, launched, deck = _fake_run_swan(tmp_path, monkeypatch, on_copy=on_copy)
    assert launched == [] and not res.ok
    assert any("staged INPUT is not the command file" in e or "could not be guarded" in e
               for e in res.errors), res.errors
    assert b"PAR 1. " in deck.read_bytes() and not (deck.parent / "INPUT").exists()


@_pt.mark.parametrize("during", [_alter, lambda p: p.unlink()], ids=["changed", "removed"])
def test_r01c01b_input_changed_during_run_not_trusted(tmp_path, monkeypatch, during):
    res, launched, _ = _fake_run_swan(tmp_path, monkeypatch, during=during)
    assert len(launched) == 1 and b"PAR 1. " in launched[0]
    # since R01C-01C the OS guard refuses the write/delete (launch fails) or the change is flagged
    assert not res.ok and any(k in e for e in res.errors for k in (
        "INPUT changed or disappeared during the run", "guard lost or INPUT written", "launch failed")), res.errors


def test_r01c01b_clean_input_launches_once(tmp_path, monkeypatch):
    res, launched, deck = _fake_run_swan(tmp_path, monkeypatch)
    assert launched == [deck.read_bytes()] and not any("INPUT" in e for e in res.errors)


def altered_input(req, rd, *args):
    """Real pipeline; INPUT is changed to Hs 1.5 right after run_swan stages it."""
    real = _sh.copy2

    def copy(src, dst, *a, **k):
        r = real(src, dst, *a, **k)
        if Path(dst).name == "INPUT":
            data = Path(dst).read_bytes()
            assert b"CON PAR 1." in data
            Path(dst).write_bytes(data.replace(b"CON PAR 1.", b"CON PAR 1.5"))
            (Path(dst).parent / "observed_input.txt").write_bytes(Path(dst).read_bytes())
        return r
    _sh.copy2 = copy
    try:
        return B._run_pipeline(req, rd, *args)
    finally:
        _sh.copy2 = real


altered_input.bindings = B._plan_bindings


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_r01c01b_real_swan_altered_input_rejected_then_recovered(tmp_path):
    req = tmp_path / "flat.yaml"
    req.write_text("name: flat\ndomain: {length: [4000, 4000], resolution: 100}\nbathymetry: {depth: 50}\n"
                   "waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}\nphysics: propagation\n"
                   "points: [{name: C, x: 2000, y: 2000}]\nmap: false\n")
    out, rd = tmp_path / "out", tmp_path / "out" / "flat"
    run = lambda rn=None: B.run_batch([str(req)], out, runner=rn, threads=1, plot=False,  # noqa: E731
                                      log=lambda *a, **k: None)["flat"]
    first = run(altered_input)
    assert b"CON PAR 1.5" in (rd / "observed_input.txt").read_bytes()        # injection fired
    assert b"CON PAR 1. " in (rd / "flat.swn").read_bytes()
    assert first["status"] == "FAIL" and not list(rd.glob("*.tab")), first   # never launched
    second = run()
    assert second["action"] == "ran" and second["status"] in ("PASS", "WARN"), second
    assert second["attempt"] != first["attempt"]
    tab = next(rd.glob("*.tab")).read_text().split()
    assert "1.5" not in " ".join(tab[-12:])
    assert run()["action"] == "reused"


# ------------------------------------------------------------------ R01C-01C transient write + restore
import stat as _stat  # noqa: E402


def _write_restore(p, log):
    """Change INPUT, then put the original bytes (and mtime) back; record what happened."""
    before, st = p.read_bytes(), p.stat()
    try:
        p.write_bytes(before.replace(b"PAR 1.", b"PAR 2."))      # same size
        log.append("written")
        p.write_bytes(before)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    except PermissionError:
        log.append("denied")


def _chmod_write_restore(p, log):
    before, st = p.read_bytes(), p.stat()
    try:
        os.chmod(p, _stat.S_IRUSR | _stat.S_IWUSR)
        p.write_bytes(before.replace(b"PAR 1.", b"PAR 2."))
        log.append("written")
        p.write_bytes(before)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.chmod(p, _stat.S_IMODE(st.st_mode))
    except PermissionError:
        log.append("denied")


def _rename_restore(p, log):
    before = p.read_bytes()
    other = p.with_name("INPUT.other")
    other.write_bytes(before.replace(b"PAR 1.", b"PAR 2."))
    keep = p.with_name("INPUT.keep")
    try:
        os.replace(p, keep)
        os.replace(other, p)
        log.append("written")
        os.replace(keep, p)                  # original file object back on the path
    except PermissionError:
        log.append("denied")


@_pt.mark.parametrize("attack", [_write_restore, _chmod_write_restore, _rename_restore],
                      ids=["write_restore_same_size_mtime", "chmod_write_restore", "rename_restore"])
@_pt.mark.parametrize("when", ["before_launch", "before_return"])
def test_r01c01c_transient_change_denied_or_detected(tmp_path, monkeypatch, attack, when):
    log, seen = [], []

    def during(p):
        if when == "before_launch":
            attack(p, log)
            seen.append(p.read_bytes())          # what the 'solver' reads
        else:
            seen.append(p.read_bytes())
            attack(p, log)
    res, launched, deck = _fake_run_swan(tmp_path, monkeypatch, during=during)
    assert log in (["denied"], ["written"])
    if log == ["denied"]:                            # OS refused the write (Windows handle, POSIX 0o444)
        assert seen == [deck.read_bytes()]          # solver read only the authorised bytes
    else:                                            # change happened: must be flagged, never ok
        assert not res.ok and any("guard lost or INPUT written" in e for e in res.errors), res.errors
    assert not (deck.parent / "INPUT").exists()      # guard released, INPUT cleaned up


def test_r01c01c_guard_released_on_timeout_and_launch_error(tmp_path, monkeypatch):
    def boom(p):
        raise _sp.TimeoutExpired("swan", 1)
    res, _, deck = _fake_run_swan(tmp_path, monkeypatch, during=boom)
    assert res.returncode == -9 and not (deck.parent / "INPUT").exists()
    t2 = tmp_path / "b"
    t2.mkdir()

    def gone(p):
        raise FileNotFoundError("no solver")
    res, _, deck = _fake_run_swan(t2, monkeypatch, during=gone)
    assert not res.ok and any("launch failed" in e for e in res.errors)
    assert not (deck.parent / "INPUT").exists()


def test_r01c01c_guard_unavailable_fails_closed(tmp_path, monkeypatch):
    from swan_runner import inputguard as G

    def no(self, p):
        raise G.GuardError("unsupported")
    monkeypatch.setattr(G.InputGuard, "__init__", no)
    res, launched, _ = _fake_run_swan(tmp_path, monkeypatch)
    assert launched == [] and not res.ok and any("could not be guarded" in e for e in res.errors)


def transient_input(req, rd, *args):
    """Real pipeline; at dispatch, try to put Hs 1.5 into INPUT and restore it after the solver."""
    real = _sp.run

    def run(cmd, *a, **kw):
        inp = Path(kw.get("cwd") or ".") / "INPUT"
        if Path(kw.get("cwd") or ".").resolve() != Path(rd).resolve() or not inp.is_file():
            return real(cmd, *a, **kw)
        before = inp.read_bytes()
        try:
            inp.write_bytes(before.replace(b"CON PAR 1. ", b"CON PAR 1.5 "))
            (inp.parent / "probe.txt").write_text("written")
        except PermissionError:
            (inp.parent / "probe.txt").write_text("denied")
            return real(cmd, *a, **kw)               # solver gets the authorised bytes
        try:
            return real(cmd, *a, **kw)
        finally:
            inp.write_bytes(before)
    _sp.run = run
    try:
        return B._run_pipeline(req, rd, *args)
    finally:
        _sp.run = real


transient_input.bindings = B._plan_bindings


def _hs(rd):
    rows = [ln.split() for ln in next(Path(rd).glob("*.tab")).read_text().splitlines()
            if ln.strip() and not ln.lstrip().startswith("%")]
    return float(rows[-1][3])


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_r01c01c_real_swan_transient_input_write(tmp_path):
    req = tmp_path / "flat.yaml"
    req.write_text("name: flat\ndomain: {length: [4000, 4000], resolution: 100}\nbathymetry: {depth: 50}\n"
                   "waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}\nphysics: propagation\n"
                   "points: [{name: C, x: 2000, y: 2000}]\nmap: false\n")
    out, rd = tmp_path / "out", tmp_path / "out" / "flat"
    run = lambda rn=None: B.run_batch([str(req)], out, runner=rn, threads=1, plot=False,  # noqa: E731
                                      log=lambda *a, **k: None)["flat"]
    first = run(transient_input)
    probe = (rd / "probe.txt").read_text()
    if probe == "denied":
        assert first["status"] in ("PASS", "WARN") and abs(_hs(rd) - 1.0) < 0.05, first
        assert run()["action"] == "reused"           # same physics as the request: reuse is right
    else:
        assert first["status"] == "FAIL", first
        second = run()
        assert second["action"] == "ran" and abs(_hs(rd) - 1.0) < 0.05, second
        assert run()["action"] == "reused"


# ------------------------------------------------------------------ PR 119 Codex round 1
def _plan_run(tmp_path, monkeypatch, plan_edit=None, during=None, raise_in_run=None):
    """run_swan inside expected_inputs with a deck that reads a bottom file."""
    import hashlib
    w = tmp_path / "w"
    w.mkdir()
    deck, bot = w / "flat.swn", w / "flat.bot"
    deck.write_text("PROJ 'x' '1'\nREADINP BOTTOM 1. 'flat.bot' 3 0 FREE\nCOMPUTE\nSTOP\n")
    bot.write_text("50.0 50.0\n")
    plan = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (deck, bot)}
    if plan_edit:
        plan_edit(deck, bot)                 # changed after planning, before run_swan
    launched = []

    def run(cmd, cwd=None, **k):
        if raise_in_run:
            raise raise_in_run
        launched.append(1)
        if during:
            during(bot)
        Path(cwd, "norm_end").write_text("")
        return _sp.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(_SR.subprocess, "run", run)
    exe = tmp_path / "fake_swan.exe"
    exe.write_bytes(b"not a solver")
    with _SR.expected_inputs(plan):
        res = _SR.run_swan(deck, workdir=w, exe=exe, mpi=1)
    return res, launched, deck, bot


@_pt.mark.parametrize("what", ["deck", "bottom"])
def test_r01c03_changed_after_plan_never_launched(tmp_path, monkeypatch, what):
    def edit(deck, bot):
        p = deck if what == "deck" else bot
        p.write_bytes(p.read_bytes().replace(b"50.0", b"20.0").replace(b"PROJ 'x'", b"PROJ 'y'"))
    res, launched, *_ = _plan_run(tmp_path, monkeypatch, plan_edit=edit)
    assert launched == [] and not res.ok
    assert any("is not the planned file" in e for e in res.errors), res.errors


def test_r01c03_data_copy_guarded_during_run(tmp_path, monkeypatch):
    seen = {}

    def write(bot):
        try:
            bot.write_text("20.0 20.0\n")
            seen["written"] = True
        except OSError:
            seen["written"] = False
    res, launched, _, bot = _plan_run(tmp_path, monkeypatch, during=write)
    assert launched == [1]
    assert seen["written"] is False or not res.ok, res.errors   # denied (Windows) or detected
    assert bot.read_text() == "50.0 50.0\n" or not res.ok


def test_r01c03_clean_plan_launches(tmp_path, monkeypatch):
    res, launched, *_ = _plan_run(tmp_path, monkeypatch)
    assert launched == [1] and not any("swan-agent" in e for e in res.errors), res.errors


def test_r01c06_guards_released_on_keyboard_interrupt(tmp_path, monkeypatch):
    with _pt.raises(KeyboardInterrupt):
        _plan_run(tmp_path, monkeypatch, raise_in_run=KeyboardInterrupt())
    w = tmp_path / "w"
    assert not (w / "INPUT").exists()
    (w / "flat.bot").write_text("ok\n")      # no handle left: the copy can be rewritten at once


def test_r01c04_bad_request_does_not_stop_sibling(tmp_path):
    from test_batch import QUIET, fake_runner, req
    good = req(tmp_path, "good", fake="PASS")
    bad1 = tmp_path / "bad1.yaml"
    bad1.write_text("name: bad1\nwaves: [\n")
    led = B.run_batch([str(bad1), str(good)], tmp_path / "out", runner=fake_runner, **QUIET)
    assert led["good"]["action"] == "ran" and led["good"]["status"] == "PASS"
    assert led["bad1"]["action"] == "error"     # domain: null is covered with the real planner below
    assert not (tmp_path / "out" / "bad1").exists()


def test_r01c05_title_only_edit_keeps_plan(tmp_path):
    from swanagent import pipeline as PL
    base = ("name: t\ndomain: {length: [4000, 4000], resolution: 100}\nbathymetry: {depth: 50}\n"
            "waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}\nphysics: propagation\n"
            "points: [{name: C, x: 2000, y: 2000}]\nmap: false\n")
    a, b = tmp_path / "a" / "t.yaml", tmp_path / "b" / "t.yaml"
    for p, extra in ((a, ""), (b, "title: New title only\n")):
        p.parent.mkdir()
        p.write_text(base + extra)
    sha = lambda r: sorted(hashlib.sha256(Path(e["path"]).read_bytes()).hexdigest()  # noqa: E731
                           for e in PL.plan_bindings(r) if e["role"] == "deck")
    assert sha(a) == sha(b)


@_pt.mark.parametrize("change", ["version_float", "version_bool", "duplicate_output"])
def test_r01c07_marker_must_be_canonical(tmp_path, change):
    from test_batch import QUIET, fake_runner, req
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    B.run_batch([str(r)], out, runner=fake_runner, **QUIET)
    mp = out / "a" / B.DONE
    m = json.loads(mp.read_bytes())
    if change == "version_float":
        m["marker_version"] = 3.0
    elif change == "version_bool":
        m["marker_version"] = True
    else:
        m["outputs"] = m["outputs"] + m["outputs"][:1]
    mp.write_text(json.dumps(m))
    led = B.run_batch([str(r)], out, runner=fake_runner, **QUIET)
    assert led["a"]["action"] == "ran", led["a"]      # never reused (True is read as legacy v1)
    assert {"record_corrupt", "legacy_marker"} & set(led["a"]["reasons"]), led["a"]


def test_r01c04_schema_error_isolated_with_real_planner(tmp_path):
    from test_batch import QUIET
    good = tmp_path / "good.yaml"
    good.write_text("name: good\ndomain: {length: [4000, 4000], resolution: 100}\nbathymetry: {depth: 50}\n"
                    "waves: {hs: 1.0, tp: 8, dir: 270, spread: 10}\nphysics: propagation\n"
                    "points: [{name: C, x: 2000, y: 2000}]\nmap: false\n")
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: bad\ndomain: null\n")
    led = B.run_batch([str(bad), str(good)], tmp_path / "out", runner=_PlanRunner(), **QUIET)
    assert led["bad"]["action"] == "error" and "could not be resolved" in led["bad"]["reason"]
    assert "attempt" in led["good"], led["good"]      # planned and dispatched (no SWAN offline)
    assert not (tmp_path / "out" / "bad").exists()


class _PlanRunner:
    """Picklable offline runner with the real planner (no SWAN)."""
    def __call__(self, req, rundir, *a, **k):
        Path(rundir).mkdir(parents=True, exist_ok=True)
        Path(rundir, "outcome.json").write_text('{"status": "PASS"}')
        return "PASS"

    def bindings(self, req):
        return B._plan_bindings(req)


# ------------------------------------------------------------------ PR 119 Codex round 2
def _stage(tmp_path, deck_text, files):
    import hashlib
    w = tmp_path / "w"
    w.mkdir(exist_ok=True)
    (w / "case.swn").write_text(deck_text)
    for name, body in files.items():
        (w / name).parent.mkdir(parents=True, exist_ok=True)
        (w / name).write_text(body)
    plan = {str(w / n): hashlib.sha256((w / n).read_bytes()).hexdigest() for n in ["case.swn", *files]}
    return w, plan


def _launch(monkeypatch, w, plan, before=None, during=None):
    launched = []

    def run(cmd, cwd=None, **k):
        launched.append(1)
        if during:
            during(Path(cwd))
        Path(cwd, "norm_end").write_text("")
        return _sp.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(_SR.subprocess, "run", run)
    if before:
        before(w)
    exe = w.parent / "fake_swan.exe"
    exe.write_bytes(b"not a solver")
    with _SR.expected_inputs(plan):
        res = _SR.run_swan(w / "case.swn", workdir=w, exe=exe, mpi=1)
    return res, launched


_FLAT = "PROJ 'x' '1'\nREADINP BOTTOM 1. 'flat.bot' 3 0 FREE\nCOMPUTE\nSTOP\n"
_TRI = "PROJ 'x' '1'\nCGRID UNSTRUC CIRCLE 36 0.05 1. 24\nREADGRID UNSTRUCTURED TRIANGLE 'mesh/bay'\nCOMPUTE\nSTOP\n"


def test_r01c03b_planned_file_missing_at_guard_time_blocks(tmp_path, monkeypatch):
    w, plan = _stage(tmp_path, _FLAT, {"flat.bot": "50.0\n"})
    res, launched = _launch(monkeypatch, w, plan, before=lambda w: (w / "flat.bot").unlink(),
                            during=lambda wd: (wd / "flat.bot").write_text("20.0\n"))
    assert launched == [] and not res.ok
    assert any("planned input flat.bot missing" in e for e in res.errors), res.errors


@_pt.mark.parametrize("damage", ["directory", "guard_fails"])
def test_r01c03b_unguardable_planned_file_blocks_and_releases(tmp_path, monkeypatch, damage):
    from swan_runner import inputguard as G
    w, plan = _stage(tmp_path, _FLAT, {"flat.bot": "50.0\n"})
    if damage == "directory":
        before = lambda w: ((w / "flat.bot").unlink(), (w / "flat.bot").mkdir())  # noqa: E731
    else:
        real = G.InputGuard.__init__

        def init(self, p):
            if Path(p).name == "flat.bot":
                raise G.GuardError("simulated")
            real(self, p)
        monkeypatch.setattr(G.InputGuard, "__init__", init)
        before = None
    res, launched = _launch(monkeypatch, w, plan, before=before)
    assert launched == [] and not res.ok and not (w / "INPUT").exists()


def test_r01c03c_triangle_stem_is_its_companions():
    got = _SR.declared_inputs(_TRI + "READGRID UNSTRUC EASYMESH 'em'\nREADGRID UNSTRUC ADCIRC\n")
    assert got == ["mesh/bay.node", "mesh/bay.ele", "em.n", "em.e", "fort.14"]
    assert "mesh/bay" not in got


@_pt.mark.parametrize("which", [".node", ".ele"])
@_pt.mark.parametrize("how", ["missing", "replaced", "changed_during_run"])
def test_r01c03c_triangle_companions_guarded(tmp_path, monkeypatch, which, how):
    w, plan = _stage(tmp_path, _TRI, {"mesh/bay.node": "3 2 0 0\n1 0 0\n", "mesh/bay.ele": "1 3 0\n1 1 2 3\n"})
    f = w / ("mesh/bay" + which)
    state = {}
    before = during = None
    if how == "missing":
        before = lambda w: f.unlink()  # noqa: E731
    elif how == "replaced":
        before = lambda w: f.write_text(f.read_text() + "#\n")  # noqa: E731
    else:
        def during(wd):
            old = f.read_bytes()
            try:
                f.write_bytes(old + b"#")
                f.write_bytes(old)                 # restored
                state["written"] = True
            except OSError:
                state["written"] = False
    res, launched = _launch(monkeypatch, w, plan, before=before, during=during)
    if how == "changed_during_run":
        assert launched == [1] and (state["written"] is False or not res.ok), res.errors
    else:
        assert launched == [] and not res.ok, res.errors


def test_r01c03c_clean_triangle_launches(tmp_path, monkeypatch):
    w, plan = _stage(tmp_path, _TRI, {"mesh/bay.node": "3 2 0 0\n", "mesh/bay.ele": "1 3 0\n"})
    res, launched = _launch(monkeypatch, w, plan)
    assert launched == [1] and not any("swan-agent" in e for e in res.errors), res.errors


def test_r01c03b_other_stage_files_not_required(tmp_path, monkeypatch):
    """A nest's (or spin-up's) planned files are not inputs of the main stage."""
    import hashlib
    w, plan = _stage(tmp_path, _FLAT, {"flat.bot": "50.0\n"})
    (w / "nest").mkdir()
    for n in ("nest/child.swn", "nest/child.bot"):
        plan[str(w / n)] = hashlib.sha256(n.encode()).hexdigest()       # not there yet
    res, launched = _launch(monkeypatch, w, plan)
    assert launched == [1], res.errors


# ------------------------------------------------------------------ PR 119 Codex round 3
def test_r01c03d_existence_check_lying_still_blocks(tmp_path, monkeypatch):
    """A planned file that passes the first is_file but is gone at guard time is never skipped."""
    w, plan = _stage(tmp_path, _FLAT, {"flat.bot": "50.0\n"})
    (w / "flat.bot").unlink()
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if self.name == "flat.bot" else real(self))
    res, launched = _launch(monkeypatch, w, plan)
    assert launched == [] and not res.ok and not (w / "INPUT").exists(), res.errors


@_pt.mark.parametrize("name", [".node", ".ele"])
def test_r01c03d_every_companion_guarded(tmp_path, monkeypatch, name):
    from swan_runner import inputguard as G
    w, plan = _stage(tmp_path, _TRI, {"mesh/bay.node": "3 2 0 0\n", "mesh/bay.ele": "1 3 0\n"})
    seen = []
    real = G.InputGuard.__init__
    monkeypatch.setattr(G.InputGuard, "__init__", lambda self, p: (seen.append(Path(p).name), real(self, p))[1])
    res, launched = _launch(monkeypatch, w, plan)
    assert launched == [1] and "bay" + name in seen and "INPUT" in seen, (seen, res.errors)


@_pt.mark.parametrize("line, want", [
    ("READINP BOTTOM 1. 'unstructured.bot' 3 0 FREE", ["unstructured.bot"]),
    ("READ BOT 1. 'Triangle_ADCIRC_easymesh.dep' 3 0 FREE", ["Triangle_ADCIRC_easymesh.dep"]),
    ('READINP WIND 1. "unstruc wind.dat" 3 0 FREE', ["unstruc wind.dat"]),
    ("READGRID UNSTRUCTURED TRIANGLE 'Mesh/Bay'", ["Mesh/Bay.node", "Mesh/Bay.ele"]),
    ("readgrid unstruc tria 'm'", ["m.node", "m.ele"]),
    ("READGRID UNSTRUC EASY 'em'", ["em.n", "em.e"]),
    ("READGRID UNSTRUC ADCIRC", ["fort.14"]),
    ("READGRID UNSTRUC ADCIRC 'grid.14'", ["grid.14"]),
    ("$ READGRID UNSTRUC TRIANGLE 'commented'", []),
])
def test_r01c03e_declared_inputs_grammar(line, want):
    assert _SR.declared_inputs(line + "\n") == want


def test_r01c03e_ordinary_unstructured_name_is_staged(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    (src / "unstructured.bot").write_text("50.0\n")
    (src / "flat.swn").write_text(_FLAT.replace("flat.bot", "unstructured.bot"))
    out = tmp_path / "fresh-run"
    monkeypatch.setattr(_SR.subprocess, "run",
                        lambda cmd, cwd=None, **k: (Path(cwd, "norm_end").write_text(""),
                                                    _sp.CompletedProcess(cmd, 0, "", ""))[1])
    exe = tmp_path / "fake_swan.exe"
    exe.write_bytes(b"x")
    _SR.run_swan(src / "flat.swn", workdir=out, exe=exe, mpi=1)
    assert (out / "unstructured.bot").read_bytes() == (src / "unstructured.bot").read_bytes()
