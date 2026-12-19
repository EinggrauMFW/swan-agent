"""RUN-01 PR 3 regression matrix C02-C25 (C01, C11, C26 live in test_batch_runrecord.py;
C24 waits for the RUN-04 bundle change in #110). Offline: test_batch.fake_runner stands in for
SWAN; each case asserts actual dispatches (calls.txt), the ledger and the stored record."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import runrecord as RR
from test_batch import QUIET, calls, fake_runner, req, run

HERE = Path(__file__).parent


class Runner:
    """fake_runner plus configurable self-picked inputs and solver identity (picklable)."""

    def __init__(self, picks=(), solver=None):
        self.picks, self.solver_over = list(picks), solver

    def __call__(self, *a, **k):
        return fake_runner(*a, **k)

    def bindings(self, req):
        return [dict(b) for b in self.picks]

    def solver(self, threads, mpi):
        s = json.loads((HERE / "fixtures" / "solver_identity" / "serial_reference.json").read_text())
        for path, v in (self.solver_over or {}).items():
            d = s
            *head, last = path.split(".")
            for h in head:
                d = d[h]
            d[last] = v
        return s


def go(paths, out, runner=fake_runner, **kw):
    return B.run_batch([str(p) for p in paths], out, runner=runner, **{**QUIET, **kw})


# C02 ------------------------------------------------------------------------------------
def test_c02_unchanged_repeat_in_new_process_reuses_without_dispatch(tmp_path):
    r = req(tmp_path, "a", fake="PASS", hs=1.0)
    out = tmp_path / "out"
    go([r], out)
    code = ("import sys, json; sys.path[:0] = [sys.argv[1]]; from swanagent import batch as B; "
            "from test_batch import fake_runner; "
            "led = B.run_batch([sys.argv[2]], sys.argv[3], runner=fake_runner, plot=False, log=lambda *a, **k: None); "
            "print(json.dumps(led['a']))")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(HERE.parent / "src"), os.environ.get("PYTHONPATH", "")])}
    led = json.loads(subprocess.run([sys.executable, "-c", code, str(HERE), str(r), str(out)], env=env,
                                    capture_output=True, text=True, check=True).stdout.splitlines()[-1])
    assert led["action"] == "reused" and calls(out, "a") == 1


# C03 ------------------------------------------------------------------------------------
def test_c03_multichunk_change_with_same_size_and_mtime_reruns(tmp_path, monkeypatch):
    big = tmp_path / "bathy.dep"
    data = bytearray(os.urandom(3 * 1024 * 1024 + 17))
    big.write_bytes(data)
    r = req(tmp_path, "a", fake="PASS", domain="{file: bathy.dep}")
    out = tmp_path / "out"
    go([r], out)
    monkeypatch.setattr(B, "fingerprint", lambda *a, **k: pytest.fail("legacy fingerprint consulted"))
    st = big.stat()
    data[2 * 1024 * 1024 + 5] ^= 0xFF                                       # one byte, third chunk
    big.write_bytes(data)
    os.utime(big, ns=(st.st_atime_ns, st.st_mtime_ns))
    led = go([r], out)
    assert led["a"]["action"] == "ran" and "input_changed" in led["a"]["reasons"], led["a"]
    assert calls(out, "a") == 1                                             # fresh folder after move


# C04 ------------------------------------------------------------------------------------
def test_c04_key_order_alone_reuses_physics_change_reruns(tmp_path):
    p = tmp_path / "a.yaml"
    p.write_text("name: a\nfake: PASS\nhs: 1.0\ntp: 8\n")
    out = tmp_path / "out"
    go([p], out)
    raw1 = json.loads((out / "a" / "run_record.json").read_text())["request"]
    p.write_text("tp: 8\nhs: 1.0\nfake: PASS\nname: a\n")                  # same science, other bytes
    led = go([p], out)
    assert led["a"]["action"] == "reused", led["a"]
    p.write_text("name: a\nfake: PASS\nhs: 1.5\ntp: 8\n")
    led = go([p], out)
    assert led["a"]["action"] == "ran" and "physics_changed" in led["a"]["reasons"]
    raw3 = json.loads((out / "a" / "run_record.json").read_text())["request"]
    assert raw3["physics_sha256"] != raw1["physics_sha256"]


# C05 ------------------------------------------------------------------------------------
def _deck_runner(tmp_path, text):
    d = tmp_path / "plan.swn"
    d.write_text(text)
    return Runner([{"id": "plan.a.run.deck", "role": "deck", "origin": "cache", "path": str(d),
                    "locator": "provider:deck/a"}])


def test_c05_deck_change_with_identical_request_reruns(tmp_path):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out, runner=_deck_runner(tmp_path, "BOUN PAR 1.\n"))
    assert go([r], out, runner=_deck_runner(tmp_path, "BOUN PAR 1.\n"))["a"]["action"] == "reused"
    led = go([r], out, runner=_deck_runner(tmp_path, "BOUN PAR 1.5\n"))
    assert led["a"]["action"] == "ran" and "input_changed" in led["a"]["reasons"]


def test_c05_plan_bindings_hash_the_generated_deck(monkeypatch):
    from swanagent import pipeline as PL
    spec = {"name": "flat", "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50}, "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation", "points": [{"name": "C", "x": 2000, "y": 2000}], "map": False}
    from swanagent import runinputs as RI

    def deck_sha():
        bs = PL.plan_bindings(spec)
        try:
            return [RI.hash_file(b["path"])[0] for b in bs if b["role"] == "deck"]
        finally:
            import shutil
            shutil.rmtree(bs[0]["scratch"], ignore_errors=True)
    a = deck_sha()
    real = PL.generate
    monkeypatch.setattr(PL, "generate", lambda s: (real(s)[0] + "$ changed\n", real(s)[1]))
    assert deck_sha() != a and len(a) == 1


# C06 / C07 ------------------------------------------------------------------------------
def test_c06_missing_selected_provider_file_blocks_before_dispatch(tmp_path):
    f = tmp_path / "tile.asc"
    f.write_text("1\n")
    pick = {"id": "bathymetry.cache", "role": "bathymetry", "origin": "cache", "path": str(f),
            "locator": "provider:testcache/tile"}
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out, runner=Runner([pick]))
    f.unlink()
    led = go([r], out, runner=Runner([pick]))
    assert led["a"]["action"] == "error" and "tile" in led["a"]["reason"], led["a"]
    assert led["a"]["reasons"] == ["input_missing"] and calls(out, "a") == 1   # old folder kept


def test_c07_missing_request_file_never_reuses_and_names_it(tmp_path):
    (tmp_path / "bathy.dep").write_text("1\n")
    r = req(tmp_path, "a", fake="PASS", domain="{file: bathy.dep}")
    out = tmp_path / "out"
    go([r], out)
    (tmp_path / "bathy.dep").unlink()
    led = go([r], out)
    assert led["a"]["action"] == "error" and "bathy.dep" in led["a"]["reason"], led["a"]
    assert calls(out, "a") == 1 and (out / "a" / B.DONE).exists()         # earlier result kept


# C08 / C09 ------------------------------------------------------------------------------
def test_c08_duplicate_picked_id_is_blocked_without_traceback(tmp_path):
    f = tmp_path / "t.asc"
    f.write_text("1\n")
    pick = {"id": "x.cache", "role": "other", "origin": "cache", "path": str(f), "locator": "provider:t"}
    r = req(tmp_path, "a", fake="PASS")
    led = go([r], tmp_path / "out", runner=Runner([pick, pick]))
    assert led["a"]["action"] == "error" and "not run" in led["a"]["reason"]
    assert calls(tmp_path / "out", "a") == 0


@pytest.mark.parametrize("body", ["name: a\nfake: PASS\nbathymetry.esri.path: b.dep\nbathymetry: {esri: {path: b.dep}}\n",
                                  "name: a\nfake: PASS\nbathymetry: {esri: {path: b.dep}}\nbathymetry.esri.path: b.dep\n"],
                         ids=["dotted_first", "nested_first"])
def test_c09_dotted_nested_collision_blocks_before_swan(tmp_path, body):
    (tmp_path / "b.dep").write_text("1\n")
    (tmp_path / "a.yaml").write_text(body)
    led = go([tmp_path / "a.yaml"], tmp_path / "out")
    assert led["a"]["action"] == "error" and "ambiguous input id" in led["a"]["reason"], led["a"]
    assert calls(tmp_path / "out", "a") == 0


# C10 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("over,code", [({"exe.sha256": "0" * 64}, "solver_changed"),
                                       ({"mode.effective.omp_threads": None}, "threads_unknown")],
                         ids=["exe_changed", "threads_unknown"])
def test_c10_solver_identity_change_reruns(tmp_path, over, code):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out, runner=Runner())
    assert go([r], out, runner=Runner())["a"]["action"] == "reused"
    led = go([r], out, runner=Runner(solver=over))
    assert led["a"]["action"] == "ran", led["a"]
    assert code in led["a"]["reasons"], led["a"]


# C12 ------------------------------------------------------------------------------------
def test_c12_marker_pass_with_fail_outcome_and_fail_in_accept_never_reuses(tmp_path):
    r = req(tmp_path, "a", fake="FAIL")
    out = tmp_path / "out"
    go([r], out)
    assert go([r], out)["a"]["action"] == "ran"                             # FAIL never reused
    req(tmp_path, "a", fake="PASS")
    go([r], out)
    (out / "a" / "outcome.json").write_text('{"status": "FAIL"}')          # outcome disagrees
    led = go([r], out)
    assert led["a"]["action"] == "ran" and {"record_corrupt", "output_changed"} & set(led["a"]["reasons"])


# C14 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("marker", [None, {"marker_version": 99, "status": "PASS"}],
                         ids=["missing_marker", "unknown_version"])
def test_c14_missing_or_unknown_marker_explained_then_migrates(tmp_path, marker):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out)
    if marker is None:
        (out / "a" / B.DONE).unlink()
    else:
        (out / "a" / B.DONE).write_text(json.dumps(marker))
    led = go([r], out)
    assert led["a"]["action"] == "ran" and led["a"]["reason"], led["a"]
    assert ("no completion record" if marker is None else "unknown version") in led["a"]["reason"]
    assert go([r], out)["a"]["action"] == "reused"


# C15 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("damage", ["whitespace", "swap_attempt", "swap_case"])
def test_c15_record_edits_without_digest_never_reuse(tmp_path, damage):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out)
    rec_p, mk_p = out / "a" / RR.NAME, out / "a" / B.DONE
    if damage == "whitespace":
        rec_p.write_bytes(rec_p.read_bytes() + b"\n")
    else:
        rec = json.loads(rec_p.read_bytes())
        key = "attempt" if damage == "swap_attempt" else "key"
        rec["case"][key] = "a" + "f" * 32 if key == "attempt" else "b"
        raw = json.dumps(rec).encode()
        rec_p.write_bytes(raw)
        m = json.loads(mk_p.read_bytes())
        import hashlib
        m["run_record_sha256"] = hashlib.sha256(raw).hexdigest()          # digest consistent
        mk_p.write_text(json.dumps(m))
    led = go([r], out)
    assert led["a"]["action"] == "ran" and "record_corrupt" in led["a"]["reasons"], led["a"]


# C16 ------------------------------------------------------------------------------------
def test_c16_marker_listing_no_outcome_still_requires_it(tmp_path):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out)
    m = json.loads((out / "a" / B.DONE).read_bytes())
    m["outputs"] = ["run_record.json"]                                    # omits outcome.json
    (out / "a" / B.DONE).write_text(json.dumps(m))
    (out / "a" / "outcome.json").unlink()
    led = go([r], out)
    assert led["a"]["action"] == "ran" and {"record_corrupt", "outputs_corrupt"} & set(led["a"]["reasons"])


# C17 ------------------------------------------------------------------------------------
def test_c17_crash_between_record_and_marker_is_not_success(tmp_path, monkeypatch):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out)
    good = (out / "a" / B.DONE).read_bytes()
    rd = out / "a"
    cur = BR.current(r, fake_runner, None, 1, "a")
    monkeypatch.setattr(BR, "write_marker", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        BR.publish(rd, "a", BR.new_attempt(), cur, None, "PASS", cur["solver"], 0.0, r)
    assert (rd / B.DONE).read_bytes() == good                             # old marker untouched
    monkeypatch.undo()                                                    # fork workers inherit it
    led = go([r], out)                                                    # new record, old marker
    assert led["a"]["action"] == "ran" and "record_corrupt" in led["a"]["reasons"], led["a"]


# C18 ------------------------------------------------------------------------------------
def test_c18_preservation_failure_is_per_case_error_and_not_dispatched(tmp_path, monkeypatch):
    rs = [req(tmp_path, n, fake="PASS", hs=1.0) for n in ("a", "b")]
    out = tmp_path / "out"
    go(rs, out)
    req(tmp_path, "a", fake="PASS", hs=2.0)
    real = B._set_aside
    monkeypatch.setattr(B, "_set_aside", lambda rd, root: (_ for _ in ()).throw(PermissionError("locked"))
                        if Path(rd).name == "a" else real(rd, root))
    led = go(rs, out)
    assert led["a"]["action"] == "error" and "not run" in led["a"]["reason"]
    assert led["b"]["action"] == "reused" and calls(out, "a") == 1


# C23 ------------------------------------------------------------------------------------
def test_c23_plot_theme_change_and_missing_figure_do_not_dispatch(tmp_path):
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out)
    (out / "a" / "fig.png").write_bytes(b"png")
    go([r], out)
    (out / "a" / "fig.png").unlink()
    led = go([r], out, plot=True, theme="dark")
    assert led["a"]["action"] == "reused" and calls(out, "a") == 1
    # ponytail: figures are not refreshed on reuse; regenerate with --redo or the plot command.


# C25 ------------------------------------------------------------------------------------
def test_c25_retry_metadata_does_not_invalidate_and_no_host_paths_stored(tmp_path):
    f = tmp_path / "tile.asc"
    f.write_text("1\n")
    base = {"id": "bathymetry.cache", "role": "bathymetry", "origin": "cache", "path": str(f),
            "locator": "provider:gebco/tile"}
    r = req(tmp_path, "a", fake="PASS")
    out = tmp_path / "out"
    go([r], out, runner=Runner([{**base, "retrieved": "2026-12-18T00:00:00Z", "attempts": 1}]))
    led = go([r], out, runner=Runner([{**base, "retrieved": "2026-12-18T05:00:00Z", "attempts": 3}]))
    assert led["a"]["action"] == "reused", led["a"]
    raw = (out / "a" / RR.NAME).read_text()
    assert str(tmp_path) not in raw and str(tmp_path).replace("\\", "/") not in raw


# C19 / C20 ------------------------------------------------------------------------------
def _plan(example):
    from swanagent import pipeline as PL
    return PL.plan_bindings(str(HERE.parent / "examples" / example))


def test_c19_nested_plan_covers_child_stage_and_is_deterministic():
    import shutil
    from swanagent import runinputs as RI
    hashes = []
    for _ in range(2):
        b = _plan("storm_nested.yaml")
        try:
            hashes.append({x["locator"]: RI.hash_file(x["path"])[0] for x in b})
        finally:
            shutil.rmtree(b[0]["scratch"], ignore_errors=True)
    assert hashes[0] == hashes[1]
    locs = set(hashes[0])
    assert {"generated/stormbay.swn", "generated/harbour/harbour.swn", "generated/harbour/harbour.bot"} <= locs


class NestRunner(Runner):
    """Copies the planned files where run_request would; optionally corrupts one child file."""

    def __init__(self, corrupt=None):
        super().__init__()
        self.corrupt = corrupt

    def bindings(self, req):
        return _plan("storm_nested.yaml")

    def __call__(self, req, rundir, *a, **k):
        import shutil
        rd = Path(rundir)
        for b in _plan("storm_nested.yaml"):
            dst = rd / b["locator"][len("generated/"):]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(b["path"], dst)
            if b["locator"] == self.corrupt:
                dst.write_bytes(dst.read_bytes() + b"\n$ changed child\n")
            if b["role"] == "deck":                 # RUN-07: a PASS has the files its deck names
                import swan_runner as SR
                for f in SR.declared_outputs(Path(b["path"]).read_text()):
                    (dst.parent / f).write_text("% fake table\n1.0\n")
        (rd / "outcome.json").write_text('{"status": "PASS"}')
        from swanagent import batchrecord as BR     # R07-01B: the producer vouches for its files
        return {"status": "PASS", "produced": BR.produced(rd, [str(p.relative_to(rd).as_posix())
                                                               for p in rd.rglob("*") if p.is_file()])}


def test_c19_changed_child_stage_input_never_reusable(tmp_path):
    r = req(tmp_path, "stormbay", fake="PASS")
    out = tmp_path / "out"
    bad = go([r], out, runner=NestRunner(corrupt="generated/harbour/harbour.swn"))["stormbay"]
    assert bad["action"] == "error" and "not recorded as reusable" in bad["error"], bad
    assert go([r], out, runner=NestRunner())["stormbay"]["action"] == "ran"
    assert go([r], out, runner=NestRunner())["stormbay"]["action"] == "reused"


def test_c20_mesh_plan_is_deterministic_without_diagnostic_figures():
    import shutil
    from swanagent import runinputs as RI
    hashes = []
    for _ in range(2):
        b = _plan("flexible_bay.yaml")
        try:
            hashes.append({x["locator"]: RI.hash_file(x["path"])[0] for x in b})
        finally:
            shutil.rmtree(b[0]["scratch"], ignore_errors=True)
    assert hashes[0] == hashes[1] and not any("/figures/" in k for k in hashes[0])
    assert {"generated/flexible_bay.node", "generated/flexible_bay.ele"} <= set(hashes[0])


# C24 ------------------------------------------------------------------------------------
@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_c24_bundle_keeps_record_digest_drops_tmp_and_restored_input_change_blocks(tmp_path, as_zip):
    import hashlib
    from swanagent.bundle import export_bundle, restore_bundle
    (tmp_path / "bathy.dep").write_text("1 2 3\n")
    r = req(tmp_path, "a", fake="PASS", domain="{file: bathy.dep}")
    out = tmp_path / "out"
    go([r], out)
    rd = out / "a"
    digest = json.loads((rd / B.DONE).read_bytes())["run_record_sha256"]
    (rd / ".run_record.json.dead01.tmp").write_text("{partial")          # abandoned writer temp
    (rd / ".batch_done.json.dead02.tmp").write_text("{partial")          # abandoned marker temp
    bundle = tmp_path / ("b.zip" if as_zip else "b")
    export_bundle([rd], bundle, zip_archive=as_zip, include_large_data=True)
    dest = tmp_path / "restored"
    res = restore_bundle(bundle, dest, verify_first=True)
    assert res["archive_ok"] is True and not res["mismatched_inputs"]   # fake run has no .swn entry
    recs = list(dest.rglob(RR.NAME))
    assert len(recs) == 1 and hashlib.sha256(recs[0].read_bytes()).hexdigest() == digest
    assert list(dest.rglob(".run_record.json.*.tmp")) == []
    assert list(dest.rglob(".batch_done.json.*.tmp")) == []
    # the restored record still says what it was made from: a changed input blocks reuse
    rec = json.loads(recs[0].read_bytes())
    cur = BR.current(r, fake_runner, None, 1, "a")
    from swanagent import runcompat as RC
    assert RC.decide(rec, cur)["decision"] == "reuse"
    (tmp_path / "bathy.dep").write_text("9 9 9\n")
    cur2 = BR.current(r, fake_runner, None, 1, "a")
    d = RC.decide(rec, cur2)
    assert d["decision"] != "reuse" and any(x["code"] == "input_changed" for x in d["reasons"])
