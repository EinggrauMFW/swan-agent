"""RUN-01 PR 1: run record schema, serialization and published fixtures."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from swanagent import runrecord as RR

FIX = Path(__file__).parent / "fixtures" / "runrecord"
VALID = ["complete", "missing_input", "mismatched_input", "unresolved_input", "solver_changed",
         "presentation_only"]


def load(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="ascii"))


BASE = load("complete")


@pytest.mark.parametrize("name", VALID)
def test_published_fixtures_are_valid_and_canonical(name):
    raw = (FIX / f"{name}.json").read_bytes().replace(b"\r\n", b"\n")   # autocrlf checkouts
    rec = json.loads(raw)
    assert RR.validate(rec) == []
    assert RR.dumps(rec).encode("ascii") == raw          # fixtures are stored canonically


def test_legacy_marker_is_named_not_corrupt():
    assert [p["code"] for p in RR.validate(load("legacy_marker_v2"))] == ["legacy_marker"]
    assert [p["code"] for p in RR.validate({"status": "PASS", "minutes": 1})] == ["legacy_marker"]


def test_physics_digest_ignores_key_order_and_refuses_nan():
    a = {"waves": {"hs": 1.0, "tp": 8}, "physics": "propagation"}
    b = {"physics": "propagation", "waves": {"tp": 8, "hs": 1.0}}
    assert RR.physics_sha256(a) == RR.physics_sha256(b)
    assert RR.physics_sha256(a) != RR.physics_sha256({**a, "physics": "full"})
    with pytest.raises(ValueError):
        RR.physics_sha256({"hs": float("nan")})


def test_write_read_roundtrip_is_atomic_and_byte_stable(tmp_path):
    digest = RR.write(tmp_path, BASE)
    data = (tmp_path / RR.NAME).read_bytes()
    assert digest == hashlib.sha256(data).hexdigest() and b"\r" not in data
    assert not list(tmp_path.glob("*.tmp"))
    rec, problems = RR.read(tmp_path)
    assert problems == [] and rec == BASE
    assert RR.write(tmp_path, copy.deepcopy(rec)) == digest


def test_write_refuses_invalid_and_keeps_old(tmp_path):
    RR.write(tmp_path, BASE)
    before = (tmp_path / RR.NAME).read_bytes()
    bad = copy.deepcopy(BASE)
    bad["inputs"][0]["locator"] = "C:/Users/someone/bathy.xyz"
    with pytest.raises(ValueError):
        RR.write(tmp_path, bad)
    assert (tmp_path / RR.NAME).read_bytes() == before


def test_read_missing_and_garbled(tmp_path):
    assert RR.read(tmp_path) == (None, [{"code": "record_corrupt", "field": "", "detail": "no run_record.json"}])
    (tmp_path / RR.NAME).write_bytes(b'{"schema": "swanagent.run_rec')
    rec, problems = RR.read(tmp_path)
    assert rec is None and problems[0]["code"] == "record_corrupt"


def _mut(path, value=KeyError):
    r = copy.deepcopy(BASE)
    *head, last = path
    t = r
    for k in head:
        t = t[k]
    if value is KeyError:
        del t[last]
    else:
        t[last] = value
    return r


BAD = {
    "schema": (["schema"], "swanagent.run_record/0", "schema_unknown", "schema"),
    "no case": (["case"], KeyError, "record_corrupt", "case"),
    "bad state": (["case", "state"], "done", "record_corrupt", "case.state"),
    "short raw digest": (["request", "raw_sha256"], "abc", "record_corrupt", "request.raw_sha256"),
    "upper digest": (["request", "physics_sha256"], "A" * 64, "record_corrupt", "request.physics_sha256"),
    "normalization": (["request", "normalization"], "x/9", "record_corrupt", "request.normalization"),
    "inputs not list": (["inputs"], {}, "record_corrupt", "inputs"),
    "bad role": (["inputs", 0, "role"], "dem", "record_corrupt", "inputs[0].role"),
    "required not bool": (["inputs", 0, "required"], 1, "record_corrupt", "inputs[0].required"),
    "posix absolute": (["inputs", 0, "locator"], "/home/u/bathy.xyz", "record_corrupt", "inputs[0].locator"),
    "windows drive": (["inputs", 0, "locator"], "D:\\data\\bathy.xyz", "record_corrupt", "inputs[0].locator"),
    "unc path": (["inputs", 0, "locator"], "\\\\server\\share\\b.xyz", "record_corrupt", "inputs[0].locator"),
    "parent escape": (["inputs", 0, "locator"], "data/../../secret", "record_corrupt", "inputs[0].locator"),
    "resolved no hash": (["inputs", 0, "sha256"], None, "record_corrupt", "inputs[0].sha256"),
    "negative bytes": (["inputs", 0, "bytes"], -1, "record_corrupt", "inputs[0].bytes"),
    "missing but hashed": (["inputs", 0, "state"], "missing", "record_corrupt", "inputs[0].sha256"),
    "duplicate id": (["inputs", 1, "id"], "bathy", "record_corrupt", "inputs[1].id"),
    "no solver": (["solver"], KeyError, "record_corrupt", "solver"),
    "solver bad digest": (["solver", "exe", "sha256"], "x", "record_corrupt", "solver.exe.sha256"),
    "solver threads negative": (["solver", "mode", "effective", "omp_threads"], "-2", "record_corrupt",
                                "solver.mode.effective.omp_threads"),
    "solver threads bool": (["solver", "mode", "effective", "omp_threads"], True, "record_corrupt",
                            "solver.mode.effective.omp_threads"),
    "solver threads absent": (["solver", "mode", "effective", "omp_threads"], KeyError, "record_corrupt",
                              "solver.mode.effective"),
    "solver mpi zero": (["solver", "mode", "effective", "mpi"], 0, "record_corrupt", "solver.mode.effective.mpi"),
    "solver host locator": (["solver", "exe", "locator"], "/home/u/bin/swan", "record_corrupt",
                            "solver.exe.locator"),
    "id list": (["inputs", 0, "id"], [], "record_corrupt", "inputs[0].id"),
    "id object": (["inputs", 0, "id"], {}, "record_corrupt", "inputs[0].id"),
    "id null": (["inputs", 0, "id"], None, "record_corrupt", "inputs[0].id"),
    "id empty": (["inputs", 0, "id"], "", "record_corrupt", "inputs[0].id"),
    "id number": (["inputs", 0, "id"], 3, "record_corrupt", "inputs[0].id"),
    "input not object": (["inputs", 0], "bathy", "record_corrupt", "inputs[0]"),
    "file uri": (["inputs", 0, "locator"], "file:///C:/Users/x/grid.xyz", "record_corrupt", "inputs[0].locator"),
    "mixed separators": (["inputs", 0, "locator"], "data\\bathy.xyz", "record_corrupt", "inputs[0].locator"),
    "control char": (["inputs", 0, "locator"], "data/ba\x00thy", "record_corrupt", "inputs[0].locator"),
    "dot segment": (["inputs", 0, "locator"], "./bathy.xyz", "record_corrupt", "inputs[0].locator"),
    "unknown scheme": (["inputs", 0, "locator"], "s3:bucket/bathy", "record_corrupt", "inputs[0].locator"),
    "bare provider": (["inputs", 0, "locator"], "provider:", "record_corrupt", "inputs[0].locator"),
    "evidence drive": (["evidence", "quality"], "C:/Users/x/outcome.json", "record_corrupt", "evidence.quality"),
    "evidence posix": (["evidence", "provider_history"], "/home/x/h.json", "record_corrupt",
                       "evidence.provider_history"),
    "evidence escape": (["evidence", "provenance"], "../outside.json", "record_corrupt", "evidence.provenance"),
    "evidence provider": (["evidence", "quality"], "provider:gebco/2024", "record_corrupt", "evidence.quality"),
    "evidence extra": (["evidence", "notes"], "x", "record_corrupt", "evidence.notes"),
    "compat empty": (["compat"], {}, "record_corrupt", "compat.decision"),
    "compat typo code": (["compat"], {"decision": "reuse", "policy": "swanagent.compat/0", "reasons": [{"code": "typo"}]},
                         "record_corrupt", "compat.reasons[0].code"),
    "compat policy junk": (["compat"], {"decision": "rerun", "policy": "", "reasons": []}, "record_corrupt",
                           "compat.policy"),
    "compat absent": (["compat"], KeyError, "record_corrupt", "compat"),
    "nested nan": (["request", "defaults_applied", "nested"], [{"hs": float("nan")}], "record_corrupt",
                   "request.defaults_applied.nested[0].hs"),
    "nested inf": (["request", "defaults_applied", "x"], -float("inf"), "record_corrupt", "request.defaults_applied.x"),
    "tuple value": (["request", "defaults_applied", "x"], (1, 2), "record_corrupt", "request.defaults_applied.x"),
    "int key": (["request", "defaults_applied"], {1: "a"}, "record_corrupt", "request.defaults_applied"),
    "outputs not object": (["outputs"], ["maps"], "record_corrupt", "outputs"),   # RUN-07: dict checked in batchrecord
    "complete no completion": (["completion"], None, "record_corrupt", "completion"),
    "bad status": (["completion", "status"], "OK", "record_corrupt", "completion.status"),
    "bad decision": (["compat"], {"decision": "maybe", "policy": "p", "reasons": []}, "record_corrupt",
                     "compat.decision"),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_invalid_records_name_code_and_field(name):
    path, value, code, field = BAD[name]
    rec = _mut(path, value)
    before = copy.deepcopy(rec)
    problems = RR.validate(rec)
    assert rec == before
    assert {"code": code, "field": field} in [{"code": p["code"], "field": p["field"]} for p in problems], problems


@pytest.mark.parametrize("junk", [None, [], "x", 3, {"schema": None}, {"schema": RR.SCHEMA}])
def test_junk_never_raises(junk):
    assert RR.validate(junk)


# ------------------------------------------------------------------ R01A review regressions
from swan_runner import identity as ID  # noqa: E402

SID = Path(__file__).parent / "fixtures" / "solver_identity"


def sid(name):
    return json.loads((SID / f"{name}.json").read_text(encoding="utf-8"))


def test_duplicate_still_found_after_malformed_id():
    r = copy.deepcopy(BASE)
    r["inputs"].insert(0, {**r["inputs"][0], "id": []})
    r["inputs"][2]["id"] = "bathy"
    fields = [(p["code"], p["field"]) for p in RR.validate(r)]
    assert ("record_corrupt", "inputs[0].id") in fields and ("record_corrupt", "inputs[2].id") in fields


@pytest.mark.parametrize("v", [[], {}])
def test_malformed_id_on_disk_reads_as_problem(tmp_path, v):
    r = copy.deepcopy(BASE)
    r["inputs"][0]["id"] = v
    (tmp_path / RR.NAME).write_text(json.dumps(r), encoding="ascii")
    rec, problems = RR.read(tmp_path)
    assert rec == r and {"code": "record_corrupt", "field": "inputs[0].id"} in [
        {"code": p["code"], "field": p["field"]} for p in problems]


@pytest.mark.parametrize("loc", ["data/bathy.xyz", "outcome.json", "a/b c/d-1.nc"])
def test_valid_relative_locators(loc):
    assert RR.validate(_mut(["inputs", 0, "locator"], loc)) == []


@pytest.mark.parametrize("name,state,status", [("serial_threads_unknown", "complete", "PASS"),
                                               ("serial_threads_unknown", "failed", "FAIL"),
                                               ("missing_exe", "failed", "FAIL"),
                                               ("mpi_2", "complete", "PASS")])
def test_honest_attempts_store_but_reuse_follows_run08(tmp_path, name, state, status):
    r = copy.deepcopy(BASE)
    r["case"]["state"], r["completion"]["status"], r["solver"] = state, status, sid(name)
    RR.write(tmp_path, r)
    saved, problems = RR.read(tmp_path)
    assert saved == r and problems == []
    assert (RR.reuse_gaps(saved) == []) == (ID.compare(saved["solver"], saved["solver"])["decision"] == "reuse")
    if name == "serial_threads_unknown":
        assert saved["solver"]["mode"]["effective"]["omp_threads"] is None
        assert [g["code"] for g in RR.reuse_gaps(saved)] == ["threads_unknown"]


def test_solver_changed_during_run_is_stored_on_failed_attempt(tmp_path):
    r = copy.deepcopy(BASE)
    r["case"]["state"], r["completion"]["status"] = "failed", "FAIL"
    r["solver"]["exe"]["sha256_after"] = "b" * 64
    RR.write(tmp_path, r)
    assert [g["code"] for g in RR.reuse_gaps(RR.read(tmp_path)[0])] == ["solver_unstable"]


@pytest.mark.parametrize("state,ok", [("planned", True), ("running", True), ("failed", True), ("complete", False)])
def test_no_solver_only_before_or_without_launch(state, ok):
    r = _mut(["solver"], None)
    r["case"]["state"] = state
    if state == "planned" or state == "running":
        r["completion"] = None
    assert (RR.validate(r) == []) is ok
    assert RR.reuse_gaps(r)[0]["code"] == "solver_unknown"


def test_portable_solver_projection_keeps_evidence_and_decision():
    for raw in (sid("serial_reference"), sid("mpi_2")):
        host = copy.deepcopy(raw)
        host["exe"]["locator"] = "C:\\Users\\op\\AppData\\swan\\swan.exe"
        if host["launcher"]:
            host["launcher"]["locator"] = "/opt/openmpi/bin/mpiexec"
        before = copy.deepcopy(host)
        p = RR.portable_solver(host)
        assert host == before
        assert p["exe"]["locator"] == "<SWAN_HOME>/bin/swan.exe"
        assert p["launcher"] is None or p["launcher"]["locator"] == "<MPI>/mpiexec"
        strip = lambda d: {k: ({kk: vv for kk, vv in v.items() if kk != "locator"} if isinstance(v, dict) and k in ("exe", "launcher") else v)
                           for k, v in d.items()}
        assert strip(p) == strip(host)
        assert ID.compare(p, p)["decision"] == ID.compare(host, host)["decision"]
        r = copy.deepcopy(BASE)
        r["solver"] = p
        text = RR.dumps(r)
        assert RR.validate(r) == [] and "Users" not in text and "/opt/" not in text


def test_compat_null_and_documented_decisions_roundtrip(tmp_path):
    d = ID.compare(sid("serial_reference"), sid("serial_relocated"))
    for compat in (None, {"decision": "reuse", "policy": ID.POLICY, "reasons": []},
                   {"decision": d["decision"], "policy": d["policy"], "reasons": d["reasons"]}):
        r = _mut(["compat"], compat)
        RR.write(tmp_path, r)
        assert RR.read(tmp_path) == (r, [])


@pytest.mark.parametrize("text", [b'{"x": NaN}', b'{"x": Infinity}', b'{"x": -Infinity}'])
def test_nonfinite_json_on_disk_is_unreadable(tmp_path, text):
    (tmp_path / RR.NAME).write_bytes(text)
    assert RR.read(tmp_path)[1][0]["code"] == "record_corrupt"


def test_overflowing_exponent_on_disk_is_corrupt(tmp_path):
    r = copy.deepcopy(BASE)
    (tmp_path / RR.NAME).write_text(RR.dumps(r).replace('"1 hr"', "1e999"), encoding="ascii")
    rec, problems = RR.read(tmp_path)
    assert {"code": "record_corrupt", "field": "request.defaults_applied.time.output"} in [
        {"code": p["code"], "field": p["field"]} for p in problems]


def test_overlapping_writers_own_their_temp_files(tmp_path, monkeypatch):
    import os
    a, b = BASE, load("solver_changed")
    real, seen = os.replace, []

    def interleave(src, dst):
        seen.append(src)
        if len(seen) == 1:
            assert RR.write(tmp_path, b) == hashlib.sha256(RR.dumps(b).encode()).hexdigest()
        return real(src, dst)
    monkeypatch.setattr(os, "replace", interleave)
    digest = RR.write(tmp_path, a)
    assert len(seen) == 2 and seen[0] != seen[1]
    assert (tmp_path / RR.NAME).read_bytes() == RR.dumps(a).encode() and digest == hashlib.sha256(RR.dumps(a).encode()).hexdigest()
    assert list(tmp_path.iterdir()) == [tmp_path / RR.NAME]


@pytest.mark.parametrize("where", ["replace", "fsync"])
def test_failed_publish_keeps_old_record_and_others_files(tmp_path, monkeypatch, where):
    import os
    RR.write(tmp_path, BASE)
    old = (tmp_path / RR.NAME).read_bytes()
    other = tmp_path / ".run_record.json.other.tmp"
    other.write_bytes(b"keep")
    monkeypatch.setattr(os, where, lambda *a: (_ for _ in ()).throw(OSError(f"injected {where}")))
    with pytest.raises(OSError, match=f"injected {where}"):
        RR.write(tmp_path, load("solver_changed"))
    assert (tmp_path / RR.NAME).read_bytes() == old and other.read_bytes() == b"keep"
    assert set(tmp_path.iterdir()) == {tmp_path / RR.NAME, other}


# ------------------------------------------------------------------ PR 108 sign-off regressions
@pytest.mark.parametrize("depth", [3000, 100000])
def test_nesting_beyond_decoder_reads_as_corrupt(tmp_path, depth):
    (tmp_path / RR.NAME).write_text('{"schema":"%s","x":%s0%s}' % (RR.SCHEMA, "[" * depth, "]" * depth),
                                    encoding="ascii")
    rec, problems = RR.read(tmp_path)
    assert rec is None or problems
    assert problems[0]["code"] == "record_corrupt" and len(problems[0]["detail"]) < 500


@pytest.mark.parametrize("depth,ok", [(RR.MAX_DEPTH - 3, True), (RR.MAX_DEPTH + 2, False)])
def test_schema_depth_guard(depth, ok):
    v = 0
    for _ in range(depth):
        v = [v]
    r = _mut(["request", "defaults_applied", "deep"], v)
    assert (RR.validate(r) == []) is ok


@pytest.mark.parametrize("make", [lambda: 10 ** 5000, lambda: "x" * 10000, lambda: [1], lambda: True, lambda: 3.5,
                                  lambda: None, lambda: 0])
def test_odd_marker_versions_give_bounded_diagnostic(make):
    p = RR.validate({"marker_version": make(), "status": "PASS"})
    assert p[0]["code"] == "legacy_marker" and p[0]["field"] == "marker_version" and len(p[0]["detail"]) < 100


@pytest.mark.parametrize("v", [1, 2])
def test_real_marker_versions_named(v):
    assert RR.validate({"marker_version": v, "status": "PASS"}) == [
        {"code": "legacy_marker", "field": "", "detail": f"batch_done.json marker v{v}"}]


@pytest.mark.parametrize("loc", ["provider:gebco/.", "provider:gebco/..", "provider:gebco/./2024",
                                 "provider:gebco/v1/../2024", "provider:gebco/2024/.", "provider:gebco//2024",
                                 "provider:gebco/", "provider:gebco", "provider:GEBCO/2024",
                                 "provider:gebco/.hidden", "provider:gebco/a\\b", "provider:gebco/" + "a" * 1100])
def test_provider_ids_reject_dot_and_empty_segments(tmp_path, loc):
    r = _mut(["inputs", 0, "locator"], loc)
    r["inputs"][0]["origin"] = "provider"
    assert {"code": "record_corrupt", "field": "inputs[0].locator"} in [
        {"code": p["code"], "field": p["field"]} for p in RR.validate(r)]
    RR.write(tmp_path, BASE)
    old = (tmp_path / RR.NAME).read_bytes()
    with pytest.raises(ValueError):
        RR.write(tmp_path, r)
    assert (tmp_path / RR.NAME).read_bytes() == old
    (tmp_path / RR.NAME).write_text(json.dumps(r), encoding="ascii")
    assert any(p["field"] == "inputs[0].locator" for p in RR.read(tmp_path)[1])


@pytest.mark.parametrize("loc", ["provider:gebco/2024", "provider:gebco/release.v2/grid.nc", "provider:era5/2024-01"])
def test_provider_id_controls(loc):
    assert RR.validate(_mut(["inputs", 0, "locator"], loc)) == []


@pytest.mark.parametrize("make,ok", [(lambda: 2 ** 1024 - 1, True), (lambda: -(2 ** 1024 - 1), True),
                                     (lambda: 2 ** 1024, False), (lambda: -(2 ** 1024), False),
                                     (lambda: 10 ** 5000, False), (lambda: [1, 10 ** 400], False),
                                     (lambda: True, True), (lambda: 2 ** 62, True)])
def test_integer_bound(tmp_path, make, ok):
    r = _mut(["request", "defaults_applied", "n"], make())
    problems = RR.validate(r)
    assert (problems == []) is ok, problems
    RR.write(tmp_path, BASE)
    old = (tmp_path / RR.NAME).read_bytes()
    if ok:
        digest = RR.write(tmp_path, r)
        data = (tmp_path / RR.NAME).read_bytes()
        assert digest == hashlib.sha256(data).hexdigest() and RR.read(tmp_path) == (r, [])
    else:
        assert problems[0]["code"] == "record_corrupt"
        assert problems[0]["field"].startswith("request.defaults_applied.n") and len(problems[0]["detail"]) < 100
        with pytest.raises(ValueError):
            RR.write(tmp_path, r)
        assert (tmp_path / RR.NAME).read_bytes() == old
    assert list(tmp_path.iterdir()) == [tmp_path / RR.NAME]


def test_large_byte_count_still_valid():
    assert RR.validate(_mut(["inputs", 0, "bytes"], 2 ** 50)) == []


def test_huge_integer_on_disk_is_corrupt(tmp_path):
    (tmp_path / RR.NAME).write_text(RR.dumps(BASE).replace('"1 hr"', "1" * 400), encoding="ascii")
    rec, problems = RR.read(tmp_path)
    assert problems and problems[0]["code"] == "record_corrupt"
