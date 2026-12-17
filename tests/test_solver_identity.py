"""RUN-08: solver identity of the executable that actually ran, and the reuse compatibility rule."""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

import swan_runner as SR
from swan_runner import identity as ID

sys.path.insert(0, str(Path(__file__).parent))
from test_mpi import fakes, _swn, POSIX  # noqa: E402,F401  (fixture + helpers)

FIX = Path(__file__).parent / "fixtures" / "solver_identity"
needs_posix = pytest.mark.skipif(not POSIX, reason="fake executables are POSIX scripts")


def _exe(p: Path, data: bytes) -> Path:
    p.write_bytes(data)
    return p


def _ident(exe, **kw):
    kw.setdefault("mpi_requested", 1)
    kw.setdefault("mpi_effective", 1)
    return ID.capture(exe, **kw)


# ------------------------------------------------------------------ hashing / replacement
def test_same_size_same_mtime_replacement_changes_identity(tmp_path):
    exe = _exe(tmp_path / "swan.exe", b"AAAA libmpi.so.40")
    a = _ident(exe)
    st = exe.stat()
    exe.write_bytes(b"BBBB libmpi.so.40")
    os.utime(exe, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert exe.stat().st_size == st.st_size and exe.stat().st_mtime_ns == st.st_mtime_ns
    b = _ident(exe)
    assert a["exe"]["sha256"] != b["exe"]["sha256"]
    d = ID.compare(a, b)
    assert d["decision"] == "rerun" and [r["code"] for r in d["reasons"]] == ["solver_changed"]


def test_build_kind_not_fooled_by_same_size_same_mtime(tmp_path):
    exe = _exe(tmp_path / "swan.exe", b"xx libmpi.so.40 yy")
    assert SR.mpi_build_kind(exe)["mpi"]
    st = exe.stat()
    exe.write_bytes(b"xx serialonly yy")
    os.utime(exe, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert not SR.mpi_build_kind(exe)["mpi"]


def test_same_version_label_different_bytes_reruns(tmp_path):
    a = _ident(_exe(tmp_path / "a.exe", b"one"), version="41.51AB", version_source="PRINT")
    b = _ident(_exe(tmp_path / "b.exe", b"two"), version="41.51AB", version_source="PRINT")
    assert ID.compare(a, b)["decision"] == "rerun"


def test_relocated_identical_bytes_reuse_with_info_reason(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = _ident(_exe(tmp_path / "a" / "swan.exe", b"same"))
    b = _ident(_exe(tmp_path / "b" / "swan.exe", b"same"))
    d = ID.compare(a, b)
    assert d["decision"] == "reuse"
    assert {r["code"] for r in d["reasons"]} == {"info_exe_locator"}


def test_missing_executable_is_unknown_and_reruns(tmp_path):
    a = _ident(_exe(tmp_path / "swan.exe", b"x"))
    b = _ident(tmp_path / "gone.exe")
    assert b["exe"]["sha256"] is None and b["exe"]["state"] == "missing"
    d = ID.compare(a, b)
    assert d["decision"] == "rerun" and d["reasons"][0]["code"] == "solver_unknown"
    assert ID.compare(None, a)["decision"] == "rerun"


def test_mode_changes_rerun(tmp_path):
    exe = _exe(tmp_path / "swan.exe", b"x")
    base = _ident(exe, omp_effective="4")
    for kw, code in ((dict(omp_effective="8"), "mode_changed"),
                     (dict(omp_effective=None), "mode_changed"),
                     (dict(omp_effective="4", mpi_requested=2, mpi_effective=2), "mode_changed")):
        d = ID.compare(base, _ident(exe, **kw))
        assert d["decision"] == "rerun" and code in [r["code"] for r in d["reasons"]], kw


def test_requested_vs_effective_fallback_recorded(tmp_path):
    i = _ident(_exe(tmp_path / "swan.exe", b"x"), mpi_requested=4, mpi_effective=1,
               fallback_reason="SETUP is not supported under MPI")
    assert i["mode"]["requested"]["mpi"] == 4 and i["mode"]["effective"]["mpi"] == 1
    assert i["mode"]["fallback_reason"].startswith("SETUP")


def test_identity_has_no_environment_dump_or_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("CDSAPI_KEY", "secret-123")
    s = json.dumps(_ident(_exe(tmp_path / "swan.exe", b"x")))
    assert "secret-123" not in s and "CDSAPI" not in s


def test_unknown_schema_is_indeterminate_rerun(tmp_path):
    a = _ident(_exe(tmp_path / "swan.exe", b"x"))
    b = dict(a, schema="swan_runner.solver_identity/999")
    d = ID.compare(a, b)
    assert d["decision"] == "rerun" and d["reasons"][0]["code"] == "schema_unknown"


# ------------------------------------------------------------------ published fixtures
def test_fixtures_decide_as_published():
    cases = json.loads((FIX / "cases.json").read_text(encoding="utf-8"))
    assert len(cases) >= 6
    for c in cases:
        a = json.loads((FIX / c["a"]).read_text(encoding="utf-8"))
        b = json.loads((FIX / c["b"]).read_text(encoding="utf-8")) if c["b"] else None
        d = ID.compare(a, b)
        assert d["decision"] == c["decision"], c["name"]
        assert [r["code"] for r in d["reasons"]] == c["codes"], c["name"]
        assert d["policy"] == ID.POLICY


# ------------------------------------------------------------------ run_swan records what ran
@needs_posix
def test_run_swan_records_serial_identity(fakes, tmp_path):
    res = SR.run_swan(_swn(tmp_path), exe=fakes["ser"], omp_threads=3)
    assert res.ok, res.errors
    s = res.summary()["solver"]
    assert s["exe"]["sha256"] == ID.sha256_file(fakes["ser"])
    assert s["version"] == {"reported": "41.51AB", "source": "PRINT"}
    assert s["mode"]["effective"] == {"mpi": 1, "omp_threads": "3"}
    assert s["launcher"] is None


@needs_posix
def test_run_swan_records_mpi_identity_and_launcher(fakes, tmp_path):
    res = SR.run_swan(_swn(tmp_path), exe=fakes["mpi"], mpi=2)
    assert res.ok, res.errors
    s = res.solver
    assert s["mode"]["effective"] == {"mpi": 2, "omp_threads": "1"} and s["build"]["mpi"]
    assert s["exe"]["sha256"] == ID.sha256_file(fakes["mpi"])
    assert s["launcher"]["sha256"] == ID.sha256_file(fakes["mpiexec"])


@needs_posix
def test_run_swan_mpi_fallback_to_serial_recorded(fakes, tmp_path):
    swn = _swn(tmp_path, body="CGRID REG 0 0 0 100 100 10 10 CIRCLE 36 0.05 1 30\nSETUP\nCOMPUTE\nSTOP\n")
    res = SR.run_swan(swn, exe=fakes["ser"], mpi=4)
    m = res.solver["mode"]
    assert m["requested"]["mpi"] == 4 and m["effective"]["mpi"] == 1 and m["fallback_reason"]


@needs_posix
def test_executable_replaced_during_run_is_not_ok(fakes, tmp_path):
    exe = tmp_path / "bin" / "swap.exe"
    shutil.copy2(fakes["ser"], exe)
    exe.write_text(exe.read_text() + "\nimport pathlib, sys\npathlib.Path(sys.argv[0]).write_text('#!/bin/sh\\n')\n")
    res = SR.run_swan(_swn(tmp_path), exe=exe)
    assert not res.ok and any("changed during the run" in e for e in res.errors), res.errors


def test_run_swan_missing_executable_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("SWAN_EXE", str(tmp_path / "nope.exe"))
    with pytest.raises(FileNotFoundError):
        SR.run_swan(_swn(tmp_path))
