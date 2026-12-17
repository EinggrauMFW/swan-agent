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
