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
    kw.setdefault("omp_effective", "1")      # known threads, so each test isolates one variable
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
    assert d["reasons"][0]["side"] == "new" and d["reasons"][0]["field"] == "exe.sha256"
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


# ------------------------------------------------------------------ R08-01: validate each side
import copy  # noqa: E402

SERIAL = json.loads((FIX / "serial_reference.json").read_text(encoding="utf-8"))
MPI2 = json.loads((FIX / "mpi_2.json").read_text(encoding="utf-8"))


def _mut(base, path, value=KeyError):
    r = copy.deepcopy(base)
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
    "no exe": (SERIAL, ["exe"], KeyError, "solver_unknown"),
    "exe not a dict": (SERIAL, ["exe"], "swan.exe", "solver_unknown"),
    "short digest": (SERIAL, ["exe", "sha256"], "bad", "solver_unknown"),
    "non-hex digest": (SERIAL, ["exe", "sha256"], "z" * 64, "solver_unknown"),
    "digest not str": (SERIAL, ["exe", "sha256"], 12, "solver_unknown"),
    "state missing but hash": (SERIAL, ["exe", "state"], "missing", "solver_unknown"),
    "exe changed during run": (SERIAL, ["exe", "sha256_after"], "b" * 64, "solver_unstable"),
    "exe gone after run": (SERIAL, ["exe", "sha256_after"], None, "solver_unstable"),
    "no mode.effective": (SERIAL, ["mode", "effective"], KeyError, "mode_unknown"),
    "mode not dict": (SERIAL, ["mode"], [], "mode_unknown"),
    "mpi zero": (SERIAL, ["mode", "effective", "mpi"], 0, "mode_unknown"),
    "mpi negative": (SERIAL, ["mode", "effective", "mpi"], -2, "mode_unknown"),
    "mpi bool": (SERIAL, ["mode", "effective", "mpi"], True, "mode_unknown"),
    "threads unknown": (SERIAL, ["mode", "effective", "omp_threads"], None, "threads_unknown"),
    "threads zero": (SERIAL, ["mode", "effective", "omp_threads"], "0", "threads_unknown"),
    "threads false": (SERIAL, ["mode", "effective", "omp_threads"], False, "threads_unknown"),
    "mpi without launcher": (MPI2, ["launcher"], None, "launcher_unknown"),
    "launcher unhashed": (MPI2, ["launcher", "sha256"], None, "launcher_unknown"),
    "launcher bad digest": (MPI2, ["launcher", "sha256"], "bad", "launcher_unknown"),
    "launcher changed during run": (MPI2, ["launcher", "sha256_after"], "d" * 64, "launcher_unstable"),
    "schema unsupported": (SERIAL, ["schema"], "swan_runner.solver_identity/0", "schema_unknown"),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_invalid_evidence_never_reuses(name):
    base, path, value, code = BAD[name]
    bad = _mut(base, path, value)
    for a, b, sides in ((bad, copy.deepcopy(bad), {"old", "new"}), (base, bad, {"new"}), (bad, base, {"old"})):
        before = copy.deepcopy((a, b))
        d = ID.compare(a, b)
        assert (a, b) == before                                   # pure
        assert d["decision"] == "rerun", (name, d)
        hits = [r for r in d["reasons"] if r["code"] == code]
        assert {r["side"] for r in hits} == sides, (name, d)
        assert all(r["code"] and r["field"] for r in d["reasons"])


@pytest.mark.parametrize("rec", [None, [], "x", 3])
def test_non_record_inputs_rerun(rec):
    for a, b in ((rec, SERIAL), (SERIAL, rec), (rec, rec)):
        d = ID.compare(a, b)
        assert d["decision"] == "rerun" and d["reasons"][0]["code"] == "solver_unknown"


def test_complete_profiles_reuse_and_change_reasons_survive_unknowns():
    assert ID.compare(SERIAL, copy.deepcopy(SERIAL))["decision"] == "reuse"
    assert ID.compare(MPI2, copy.deepcopy(MPI2))["decision"] == "reuse"
    other = _mut(_mut(SERIAL, ["exe", "sha256"], "b" * 64), ["mode", "effective", "omp_threads"], None)
    codes = [r["code"] for r in ID.compare(SERIAL, other)["reasons"]]
    assert "threads_unknown" in codes and "solver_changed" in codes


def test_threads_given_as_int_or_numeric_string_both_valid():
    a = _mut(SERIAL, ["mode", "effective", "omp_threads"], 4)
    assert ID.validate(a) == [] and ID.validate(SERIAL) == []


def test_fallback_to_serial_needs_no_launcher():
    fb = json.loads((FIX / "mpi_requested_serial_fallback.json").read_text(encoding="utf-8"))
    assert fb["launcher"] is None and ID.validate(fb) == []
    assert ID.compare(SERIAL, fb)["decision"] == "reuse"


# ------------------------------------------------------------------ R08-02: launcher lifecycle
import subprocess  # noqa: E402


@pytest.fixture
def mocked_mpi(tmp_path, monkeypatch):
    """Two-rank run through the real command builder with dispatch intercepted (any OS)."""
    import platform
    solver = tmp_path / "solver.exe"
    solver.write_bytes(b"solver libmpi.so.40")
    launcher = tmp_path / "mpiexec.exe"
    launcher.write_bytes(b"original")
    deck = tmp_path / "flat.swn"
    deck.write_text("COMPUTE\nSTOP\n")
    state = {"calls": [], "during": None, "rank_error": False}

    def dispatch(cmd, **kw):
        if cmd[1:2] == ["--version"]:
            raise AssertionError("launcher probed for metadata after selection")
        assert Path(cmd[0]) == launcher and Path(cmd[-1]) == solver
        state["calls"].append(cmd)
        wd = Path(kw["cwd"])
        (wd / "PRINT-001").write_text(" SWAN version: 41.51AB\n")
        (wd / "PRINT-002").write_text(" SWAN version: 41.51AB\n" +
                                      (" ** Severe error     : rank two\n" if state["rank_error"] else ""))
        (wd / "norm_end").write_text("x")
        if state["during"]:
            state["during"]()
        if state.get("timeout"):
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(SR, "find_mpi_swan_exe", lambda *a, **k: solver)
    monkeypatch.setattr(SR, "find_mpiexec", lambda *a, **k: launcher)
    monkeypatch.setattr(SR, "_mpi_flavour", lambda *a, **k: "openmpi")
    platform.uname()
    monkeypatch.setattr(SR.subprocess, "run", dispatch)
    state.update(solver=solver, launcher=launcher, deck=deck,
                 run=lambda: SR.run_swan(deck, exe=solver, mpi=2, mpiexec=launcher, timeout=5))
    return state


def _swap(p, data):
    def f():
        st = p.stat()
        p.write_bytes(data)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    return f


def test_stable_mpi_run_records_launcher(mocked_mpi):
    res = mocked_mpi["run"]()
    assert res.ok, res.errors
    assert len(mocked_mpi["calls"]) == 1 and res.solver["mode"]["effective"]["mpi"] == 2
    assert res.solver["launcher"]["sha256"] == ID.sha256_file(mocked_mpi["launcher"])
    assert ID.validate(res.solver) == [] and res.solver["launcher"]["flavour"] == "openmpi"


@pytest.mark.parametrize("change", ["launcher_replaced", "launcher_gone", "solver_replaced", "both_replaced"])
def test_changes_during_run_fail_and_never_reuse(mocked_mpi, change):
    L, S = mocked_mpi["launcher"], mocked_mpi["solver"]
    acts = {"launcher_replaced": [_swap(L, b"replaced")], "launcher_gone": [L.unlink],
            "solver_replaced": [_swap(S, b"solver libmpi.so.41")],
            "both_replaced": [_swap(L, b"replaced"), _swap(S, b"solver libmpi.so.41")]}[change]
    mocked_mpi["during"] = lambda: [a() for a in acts]
    res = mocked_mpi["run"]()
    assert not res.ok
    want = {"launcher_replaced": ["MPI launcher"], "launcher_gone": ["MPI launcher"],
            "solver_replaced": ["SWAN executable"], "both_replaced": ["SWAN executable", "MPI launcher"]}[change]
    for w in want:
        assert any(w in e and "changed during the run" in e for e in res.errors), res.errors
    for other in (copy.deepcopy(res.solver), ID.capture(S, mpi_requested=2, mpi_effective=2, omp_effective="1",
                                                        launcher=L if L.exists() else None)):
        assert ID.compare(res.solver, other)["decision"] == "rerun"
    persisted = json.loads(json.dumps(res.summary(), default=str))
    assert persisted["ok"] is False and ID.compare(persisted["solver"], persisted["solver"])["decision"] == "rerun"


def test_timeout_path_still_checks_launcher(mocked_mpi):
    mocked_mpi["timeout"] = True
    mocked_mpi["during"] = _swap(mocked_mpi["launcher"], b"replaced")
    res = mocked_mpi["run"]()
    assert res.returncode == -9 and not res.ok
    assert any("MPI launcher" in e for e in res.errors)


def test_rank_errors_still_parsed_with_identity(mocked_mpi):
    mocked_mpi["rank_error"] = True
    res = mocked_mpi["run"]()
    assert not res.ok and any(e.startswith("[flat.prt-002]") for e in res.errors), res.errors
    assert ID.validate(res.solver) == []


def test_unreadable_solver_refused_before_launch(mocked_mpi, monkeypatch):
    real = ID.sha256_file
    monkeypatch.setattr(ID, "sha256_file", lambda p: (_ for _ in ()).throw(PermissionError(p))
                        if Path(p) == mocked_mpi["solver"] else real(p))
    with pytest.raises(PermissionError):
        mocked_mpi["run"]()
    assert mocked_mpi["calls"] == []


def test_unreadable_launcher_refused_before_launch(mocked_mpi, monkeypatch):
    real = ID.sha256_file
    monkeypatch.setattr(ID, "sha256_file", lambda p: (_ for _ in ()).throw(PermissionError(p))
                        if Path(p) == mocked_mpi["launcher"] else real(p))
    with pytest.raises(PermissionError):
        mocked_mpi["run"]()
    assert mocked_mpi["calls"] == []


def test_serial_fallback_does_not_touch_launcher(mocked_mpi, monkeypatch):
    deck = mocked_mpi["deck"]
    deck.write_text("SETUP\nCOMPUTE\nSTOP\n")
    monkeypatch.setattr(SR, "find_swan_exe", lambda *a, **k: mocked_mpi["solver"])

    def serial(cmd, **kw):
        assert cmd == [str(mocked_mpi["solver"])]
        wd = Path(kw["cwd"])
        (wd / "PRINT").write_text(" SWAN version: 41.51AB\n")
        (wd / "norm_end").write_text("x")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(SR.subprocess, "run", serial)
    mocked_mpi["launcher"].unlink()                      # unused launcher may even be gone
    res = SR.run_swan(deck, exe=mocked_mpi["solver"], mpi=2)
    assert res.ok, res.errors
    assert res.solver["launcher"] is None and res.solver["mode"]["effective"]["mpi"] == 1
    assert res.solver["mode"]["fallback_reason"]


# ------------------------------------------------------------------ R08-01B: thread count bounds
class _Huge:
    """Wraps 10**5000 so the test id never renders it."""
    def __repr__(self):
        return "huge-int"


THREADS_BAD = {
    "superscript-two": "²", "arabic-indic-two": "٢", "fullwidth-two": "２",
    "mixed-ascii-unicode": "1٢", "5000-digits": "1" * 5000, "5000-padded-one": "0" * 4999 + "1",
    "1000-digits": "1" * 1000, "zero": "0", "blank": "   ", "empty": "", "negative": "-2",
    "decimal": "1.5", "bool": True, "null": None, "zero-int": 0, "over-max-str": str(ID.MAX_COUNT + 1),
    "over-max-int": ID.MAX_COUNT + 1, "raw-length-33": " " * 32 + "1", "unicode-space": " 2",
    "list": [1], "dict": {"n": 1}, "float": 2.0, "nan": float("nan"), "inf": float("inf"),
    "huge-native-int": _Huge,
}


@pytest.mark.parametrize("name", sorted(THREADS_BAD))
def test_bad_thread_counts_rerun_with_bounded_detail(name):
    v = THREADS_BAD[name]
    v = 10 ** 5000 if v is _Huge else v
    bad = _mut(SERIAL, ["mode", "effective", "omp_threads"], v)
    good = _mut(SERIAL, ["mode", "effective", "omp_threads"], "1")
    assert [r["code"] for r in ID.validate(bad)] == ["threads_unknown"]
    for a, b, sides in ((bad, copy.deepcopy(bad), {"old", "new"}), (bad, good, {"old"}), (good, bad, {"new"})):
        before = copy.deepcopy((a, b))
        d = ID.compare(a, b)
        assert (a, b) == before and d["decision"] == "rerun" and d["policy"] == ID.POLICY
        hit = [r for r in d["reasons"] if r["code"] == "threads_unknown" and r["field"] == "mode.effective.omp_threads"]
        assert {r["side"] for r in hit} == sides, (name, d)
        assert all(len(r["detail"]) < 200 for r in d["reasons"]), name


@pytest.mark.parametrize("v", [1, "1", "8", " 2 ", "\t3\n", ID.MAX_COUNT, str(ID.MAX_COUNT),
                               " " * 22 + str(ID.MAX_COUNT)])
def test_good_thread_counts_reuse(v):
    r = _mut(SERIAL, ["mode", "effective", "omp_threads"], v)
    assert ID.validate(r) == [] and ID.compare(r, copy.deepcopy(r))["decision"] == "reuse"


def test_thread_change_reason_names_both_values():
    a = _mut(SERIAL, ["mode", "effective", "omp_threads"], "1")
    b = _mut(SERIAL, ["mode", "effective", "omp_threads"], "2")
    r = [x for x in ID.compare(a, b)["reasons"] if x["code"] == "mode_changed"][0]
    assert r["detail"] == "mpi 1, threads '1' -> mpi 1, threads '2'"


def test_huge_mpi_count_is_mode_unknown_not_formatted():
    bad = _mut(SERIAL, ["mode", "effective", "mpi"], 10 ** 5000)
    d = ID.compare(bad, SERIAL)
    assert d["decision"] == "rerun" and d["reasons"][0]["code"] == "mode_unknown"
    assert all(len(r["detail"]) < 200 for r in d["reasons"])
