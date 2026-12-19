"""Batch resume and case ledger (FIX-01..FIX-05, v0.2.1). Offline: a fake runner stands in for
SWAN. It reads `fake:` from the request (PASS, WARN, FAIL, raise, die) and writes outcome.json
like the pipeline does; `die` writes half the outputs and kills its worker process."""
import json
import os
import time
from pathlib import Path

import pytest

from swanagent import batch as B
from swanagent import cli

QUIET = dict(log=lambda *a, **k: None, plot=False)


def fake_runner(req, rundir, threads, timeout, plot, theme=None):
    import yaml
    spec = yaml.safe_load(Path(req).read_text())
    what = str(spec.get("fake", "PASS"))
    rd = Path(rundir)
    rd.mkdir(parents=True, exist_ok=True)
    with open(rd / "calls.txt", "a") as f:      # how many times this folder was run
        f.write("x\n")
    if what == "raise":
        raise RuntimeError("broken request")
    if what == "die":
        (rd / "outcome.json").write_text('{"status": "PA')      # mid-write
        os._exit(3)
    (rd / "outcome.json").write_text(json.dumps({"status": what, "hs": spec.get("hs")}))
    return what



def _fixture_solver(threads, mpi):
    return json.loads((Path(__file__).parent / "fixtures" / "solver_identity" / "serial_reference.json").read_text())


fake_runner.bindings = lambda req: []          # picks nothing itself: request-named inputs only
fake_runner.solver = _fixture_solver

def req(folder: Path, name: str, **kw) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{name}.yaml"
    p.write_text("".join(f"{k}: {v}\n" for k, v in {"name": name, **kw}.items()))
    return p


def run(paths, out, **kw):
    return B.run_batch([str(p) for p in paths], out, runner=fake_runner, **{**QUIET, **kw})


def calls(out, name):
    f = Path(out) / name / "calls.txt"
    return len(f.read_text().split()) if f.exists() else 0


# ------------------------------------------------------------------ FIX-01 collisions
def test_same_stem_in_two_folders_is_rejected_before_any_write(tmp_path):
    a = req(tmp_path / "siteA", "storm")
    b = req(tmp_path / "siteB", "storm")
    out = tmp_path / "out"
    with pytest.raises(ValueError) as e:
        run([a, b], out)
    assert str(a) in str(e.value) and str(b) in str(e.value)
    assert not out.exists()                                     # nothing written at all


def test_collision_ignores_case_and_checks_whole_list_under_shard(tmp_path):
    a = req(tmp_path / "x", "Storm")
    b = req(tmp_path / "y", "storm")
    c = req(tmp_path / "z", "other")
    with pytest.raises(ValueError, match="share an output folder"):
        run([a, c, b], tmp_path / "out", shard="2/2")          # clash spans two shards
    assert B.find_collisions([a, a])[0].endswith("(the same file listed twice)")
    with pytest.raises(ValueError, match="reserved"):
        run([req(tmp_path, B.PREVIOUS)], tmp_path / "out")


def test_cli_collision_exit_2(tmp_path, capsys):
    a = req(tmp_path / "siteA", "storm")
    b = req(tmp_path / "siteB", "storm")
    assert cli.main(["batch", str(a), str(b), "-o", str(tmp_path / "o")]) == 2
    assert "siteA" in capsys.readouterr().err


# ------------------------------------------------------------------ FIX-02 reuse rules
@pytest.mark.parametrize("jobs", [1, 2])
def test_unchanged_pass_is_reused(tmp_path, jobs):
    rs = [req(tmp_path, n, fake="PASS") for n in ("a", "b", "c")]
    out = tmp_path / "out"
    led = run(rs, out, jobs=jobs)
    assert {c["action"] for c in led.values()} == {"ran"}
    led = run(rs, out, jobs=jobs)
    assert {c["action"] for c in led.values()} == {"reused"}
    assert all(c["status"] == "PASS" and c["reason"] == "unchanged PASS" for c in led.values())
    assert [calls(out, n) for n in "abc"] == [1, 1, 1]


@pytest.mark.parametrize("jobs", [1, 2])
def test_previous_fail_is_rerun_never_reused(tmp_path, jobs):
    r = req(tmp_path, "a", fake="FAIL")
    out = tmp_path / "out"
    assert run([r], out, jobs=jobs)["a"]["status"] == "FAIL"
    assert B.read_marker(out / "a")["status"] == "FAIL"        # recorded, but not reusable
    led = run([r], out, jobs=jobs)
    assert led["a"]["action"] == "ran" and led["a"]["reason"] == "previous status FAIL"
    assert B.failed(led) == ["a"]


def test_edited_request_is_rerun(tmp_path):
    r = req(tmp_path, "a", fake="PASS", hs=1.0)
    out = tmp_path / "out"
    run([r], out)
    req(tmp_path, "a", fake="PASS", hs=2.0)                     # corrected in place
    led = run([r], out)
    assert led["a"]["action"] == "ran" and led["a"]["reason"] == "request file changed"
    assert json.loads((out / "a" / "outcome.json").read_text())["hs"] == 2.0


def test_replaced_data_file_is_rerun(tmp_path):
    (tmp_path / "bathy.dep").write_text("1 2 3\n")
    r = req(tmp_path, "a", fake="PASS", domain="{file: bathy.dep}")
    out = tmp_path / "out"
    run([r], out)
    rec = json.loads((out / "a" / "run_record.json").read_text())
    assert [e["locator"] for e in rec["inputs"]] == ["bathy.dep"]
    assert run([r], out)["a"]["action"] == "reused"
    (tmp_path / "bathy.dep").write_text("9 9 9\n")              # same path, new contents
    led = run([r], out)
    assert led["a"]["action"] == "ran" and "bathy.dep" in led["a"]["reason"]


def test_truncated_marker_and_missing_output_are_rerun(tmp_path):
    rs = [req(tmp_path, n, fake="PASS") for n in ("a", "b")]
    out = tmp_path / "out"
    run(rs, out)
    m = (out / "a" / B.DONE).read_text()
    (out / "a" / B.DONE).write_text(m[: len(m) // 2])
    (out / "b" / "outcome.json").unlink()
    led = run(rs, out)
    assert led["a"]["action"] == led["b"]["action"] == "ran"
    assert "unreadable" in led["a"]["reason"] and "output_missing" in led["b"]["reason"]  # RUN-07


def test_warn_reused_by_default_rerun_with_flag(tmp_path):
    r = req(tmp_path, "a", fake="WARN")
    out = tmp_path / "out"
    run([r], out)
    led = run([r], out)
    assert led["a"]["action"] == "reused" and led["a"]["status"] == "WARN"   # warning kept
    led = run([r], out, rerun_warn=True)
    assert led["a"]["action"] == "ran" and led["a"]["reason"] == "previous status WARN"


def test_explicit_redo_reruns_and_keeps_old_result(tmp_path):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    run([r], out)
    led = run([r], out, redo=True)
    assert led["a"]["action"] == "ran" and led["a"]["reason"] == "--redo"
    prev = Path(led["a"]["previous"])
    assert prev.parent == out / B.PREVIOUS / "a" and (prev / B.DONE).exists()


def test_legacy_results_folder_is_rerun_not_deleted(tmp_path):
    """A v0.2.0 batch folder: marker {"status": "PASS"} only. Unverified -> rerun; the old folder
    is moved under _previous with every file in it."""
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    (out / "a").mkdir(parents=True)
    (out / "a" / B.DONE).write_text(json.dumps({"status": "PASS", "minutes": 3.0}))
    (out / "a" / "outcome.json").write_text(json.dumps({"status": "PASS"}))
    (out / "a" / "storm.mat").write_text("old output")
    led = run([r], out)
    assert led["a"]["action"] == "ran" and "legacy marker" in led["a"]["reason"]
    prev = Path(led["a"]["previous"])
    assert (prev / "storm.mat").read_text() == "old output"
    assert json.loads((prev / B.DONE).read_text())["minutes"] == 3.0
    assert B.read_marker(out / "a")["marker_version"] == B.MARKER_VERSION


# ------------------------------------------------------------------ FIX-03 interrupted runs
def test_killed_worker_leaves_no_false_success_and_old_result_survives(tmp_path):
    r = req(tmp_path, "a", fake="PASS", hs=1.0)
    out = tmp_path / "out"
    run([r], out, jobs=2)
    good = (out / "a" / "outcome.json").read_text()
    req(tmp_path, "a", fake="die", hs=2.0)                       # edited, then the rerun is killed
    led = run([r], out, jobs=2)
    assert led["a"]["action"] == "error" and B.failed(led) == ["a"]
    assert not (out / "a" / B.DONE).exists()                     # no completion record
    assert (Path(led["a"]["previous"]) / "outcome.json").read_text() == good
    req(tmp_path, "a", fake="PASS", hs=2.0)
    led = run([r], out, jobs=2)                                  # resume finishes it
    assert led["a"]["action"] == "ran" and "no completion record" in led["a"]["reason"]
    assert len(list((out / B.PREVIOUS / "a").iterdir())) == 2   # both earlier attempts kept


def test_marker_written_atomically_and_only_with_outputs(tmp_path, monkeypatch):
    rd = tmp_path / "rd"
    rd.mkdir()
    B.write_marker(rd, {"marker_version": 2, "status": "PASS"})
    assert not (rd / (B.DONE + ".tmp")).exists() and B.read_marker(rd)["status"] == "PASS"
    r = req(tmp_path, "a")

    def no_outcome(req_, rundir, *a):
        Path(rundir).mkdir(parents=True, exist_ok=True)
        return "PASS"
    with pytest.raises(RuntimeError, match="outcome.json"):
        B._case(no_outcome, str(r), str(tmp_path / "x"), None, 1, False)
    assert not (tmp_path / "x" / B.DONE).exists()


# ------------------------------------------------------------------ FIX-04 ledger and exit code
@pytest.mark.parametrize("jobs", [1, 2])
def test_ledger_reconciles_mixed_batch(tmp_path, jobs):
    rs = [req(tmp_path, "ok", fake="PASS"), req(tmp_path, "warn", fake="WARN"),
          req(tmp_path, "bad", fake="FAIL"), req(tmp_path, "boom", fake="raise")]
    out = tmp_path / "out"
    run(rs[:1], out, jobs=jobs)                                  # 'ok' already done
    led = run(rs, out, jobs=jobs)
    assert list(led) == ["ok", "warn", "bad", "boom"]            # every requested case, list order
    assert [led[k]["action"] for k in led] == ["reused", "ran", "ran", "error"]
    assert sorted(B.failed(led)) == ["bad", "boom"]
    s = json.loads((out / "batch_summary.json").read_text())
    assert s["requests"] == 4 and s["counts"] == {"reused": 1, "ran": 2, "error": 1, "unresolved": 0}
    assert "4 requests = 1 reused + 2 ran + 1 error + 0 unresolved" in (out / "batch.log").read_text()


def test_all_reused_batch_and_cli_exit_codes(tmp_path, monkeypatch):
    rs = [req(tmp_path, n, fake="PASS") for n in ("a", "b")]
    out = tmp_path / "out"
    run(rs, out)
    led = run(rs, out)
    assert len(led) == 2 and B.failed(led) == []
    s = json.loads((out / "batch_summary.json").read_text())
    assert s["counts"]["reused"] == 2 and s["not_ok"] == []
    monkeypatch.setattr(B, "_run_pipeline", fake_runner)
    lst = tmp_path / "list.txt"
    lst.write_text("\n".join(str(p) for p in rs))
    assert cli.main(["batch", str(lst), "-o", str(out), "--no-plot"]) == 0
    req(tmp_path, "b", fake="FAIL")
    assert cli.main(["batch", str(lst), "-o", str(out), "--no-plot"]) == 1


def test_interrupt_marks_remaining_cases_unresolved(tmp_path):
    rs = [req(tmp_path, n, fake="PASS") for n in ("a", "b")]
    out = tmp_path / "out"
    seen = []

    def stop(msg, **k):
        seen.append(msg)
        if msg.startswith("[1/"):
            raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        B.run_batch([str(p) for p in rs], out, runner=fake_runner, log=stop, plot=False)
    s = json.loads((out / "batch_summary.json").read_text())
    assert s["counts"]["unresolved"] >= 1 and s["requests"] == 2
    assert set(s["not_ok"]) >= {k for k, c in s["cases"].items() if c["action"] == "unresolved"}
