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
    "solver bad digest": (["solver", "exe", "sha256"], "x", "solver_unknown", "solver.exe.sha256"),
    "solver threads unknown": (["solver", "mode", "effective", "omp_threads"], None, "solver_threads_unknown",
                               "solver.mode.effective.omp_threads"),
    "outputs used": (["outputs"], {"maps": []}, "record_corrupt", "outputs"),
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
