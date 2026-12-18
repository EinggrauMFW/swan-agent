"""MPI runs (swan_runner.run_swan mpi=N, --mpi, batch --shard, setup --mpi; docs/kb/swan-runs.md).

The unit tests use a fake launcher and a fake swan.exe (Python scripts) that write the files
an MPI run of SWAN writes (PRINT-001.., Errfile-00k, hot files NAME-00k), so they need no MPI.
The live tests run when an MPI build of SWAN and mpiexec/mpirun are found (the MPI build
from `swanagent setup --mpi`, or SWAN_MPI_EXE); the mesh one also needs SWAN built with Metis.
"""
import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

import swan_runner as SR
from swanagent import batch as B

POSIX = sys.platform != "win32"


# ------------------------------------------------------------------ fakes
def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n" + textwrap.dedent(body))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


FAKE_SWAN = """
# fake SWAN; the marker below makes mpi_build_kind call it an MPI build: {mark}
import os, pathlib
rank = int(os.environ.get("FAKE_RANK", "0")); n = int(os.environ.get("FAKE_N", "1"))
txt = pathlib.Path("INPUT").read_text()
name = "PRINT" if n == 1 else f"PRINT-{{rank + 1:03d}}"
err = os.environ.get("FAKE_ERROR_RANK")
lines = [" SWAN version: 41.51AB", " iteration 1; accuracy OK in 100.00 % of wet grid points"]
if err is not None and int(err) == rank:
    lines.append(" ** Severe error     : fake failure on this process")
    pathlib.Path(f"Errfile-{{rank + 1:03d}}").write_text("fake failure")
pathlib.Path(name).write_text("\\n".join(lines) + "\\n")
if rank == 0:
    pathlib.Path("out.tab").write_text("% fake\\n 1.0 2.0\\n")
    pathlib.Path("norm_end").write_text("Normal end of run")
"""

FAKE_MPIEXEC = """
# fake mpiexec: mpiexec -n N [--oversubscribe] EXE -> N copies with FAKE_RANK set
import os, subprocess, sys
args = sys.argv[1:]
if args and args[0] == "--version":
    print("mpiexec (OpenRTE) 4.1.6  Open MPI"); sys.exit(0)
n = int(args[args.index("-n") + 1]); exe = args[-1]
pathlib_log = os.environ.get("FAKE_LOG")
if pathlib_log:
    open(pathlib_log, "w").write(" ".join(args))
procs = [subprocess.Popen([sys.executable, exe], env=dict(os.environ, FAKE_RANK=str(r), FAKE_N=str(n)))
         for r in range(n)]
sys.exit(max(p.wait() for p in procs))
"""


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    mpi_exe = _script(d / "swan_mpi.exe", FAKE_SWAN.format(mark="libmpi.so.40"))
    ser_exe = _script(d / "swan.exe", FAKE_SWAN.format(mark="serial"))
    launcher = _script(d / "mpiexec", FAKE_MPIEXEC)
    monkeypatch.setenv("SWAN_MPIEXEC", str(launcher))
    monkeypatch.setenv("SWANAGENT_HOME", str(tmp_path / "home"))
    for v in ("SWAN_MPI", "SWAN_MPI_EXE", "SWAN_EXE", "SWAN_MACHINEFILE"):
        monkeypatch.delenv(v, raising=False)
    return {"mpi": mpi_exe, "ser": ser_exe, "mpiexec": launcher, "dir": d}


def _swn(tmp_path, body="CGRID REG 0 0 0 100 100 10 10 CIRCLE 36 0.05 1 30\nCOMPUTE\nSTOP\n",
         name="t"):
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    p = run / f"{name}.swn"
    p.write_text(body)
    return p


# ------------------------------------------------------------------ build detection
def test_mpi_build_kind(tmp_path):
    for content, want in ((b"x libmpi.so.40 y", (True, False)), (b"msmpi.dll", (True, False)),
                          (b"MPI_Init METIS_PartGraphKway", (True, True)), (b"gfortran only", (False, False))):
        f = tmp_path / "exe"
        f.write_bytes(content)
        os.utime(f, (1, hash(content) % 10**6 + 1))
        k = SR.mpi_build_kind(f)
        assert (k["mpi"], k["metis"]) == want, content


def test_find_mpi_swan_exe_order(fakes, monkeypatch):
    assert SR.find_mpi_swan_exe(fakes["ser"]) is None
    assert SR.find_mpi_swan_exe(fakes["mpi"]) == fakes["mpi"].resolve()
    monkeypatch.setenv("SWAN_MPI_EXE", str(fakes["mpi"]))
    assert SR.find_mpi_swan_exe(fakes["ser"]) == fakes["mpi"].resolve()


def test_find_mpiexec(fakes, monkeypatch):
    assert SR.find_mpiexec() == fakes["mpiexec"].resolve()
    monkeypatch.setenv("SWAN_MPIEXEC", str(fakes["dir"] / "nope"))
    with pytest.raises(FileNotFoundError):
        SR.find_mpiexec()


@pytest.mark.skipif(not POSIX, reason="fake launcher is a POSIX script")
def test_launch_command_openmpi(fakes, monkeypatch):
    env = {}
    cmd = SR.mpi_launch_command(fakes["mpi"], 4096, env=env, machinefile=fakes["mpi"])
    assert cmd[:3] == [str(fakes["mpiexec"].resolve()), "-n", "4096"]
    assert "--oversubscribe" in cmd and "--hostfile" in cmd and cmd[-1] == str(fakes["mpi"])
    if os.geteuid() == 0:
        assert env["OMPI_ALLOW_RUN_AS_ROOT"] == "1"


def test_mpi_unsupported():
    assert "SETUP" in SR.mpi_unsupported("CGRID REG 0 0 0 1 1 1 1 CIRCLE 36 .05 1 30\nSETUP\n")
    assert SR.mpi_unsupported("$ SETUP is off\nGEN3\n") is None
    mesh = "CGRID UNSTRUC CIRCLE 36 .05 1 30\nREAD UNSTRUC TRIANGLE 'm'\n"
    assert SR.mpi_unsupported(mesh + "BOUN SIDE 1 CCW CON PAR 1 10 270 10\n") is None
    assert "SEGMENT" in SR.mpi_unsupported(mesh + "BOUN SEGMENT IJ 1 2 CON PAR 1 10 270 10\n")
    assert "VARIABLE" in SR.mpi_unsupported(mesh + "BOUN SIDE 2 CCW VAR PAR 0 1 10 270 10\n")
    assert SR.mpi_unsupported("CGRID REG 0 0 0 1 1 1 1 CIRCLE 36 .05 1 30\n"
                              "BOUN SEGMENT XY 0 0 1 0 CON PAR 1 10 270 10\n") is None


# ------------------------------------------------------------------ run_swan with fakes
needs_posix = pytest.mark.skipif(not POSIX, reason="fake executables are POSIX scripts")


@needs_posix
def test_run_swan_mpi_needs_mpi_build(fakes, tmp_path):
    with pytest.raises(FileNotFoundError, match="setup --mpi"):
        SR.run_swan(_swn(tmp_path), exe=fakes["ser"], mpi=3)


@needs_posix
def test_run_swan_mpi_files(fakes, tmp_path, monkeypatch):
    log = tmp_path / "launch.txt"
    monkeypatch.setenv("FAKE_LOG", str(log))
    res = SR.run_swan(_swn(tmp_path), exe=fakes["ser"].parent / "swan_mpi.exe", mpi=3)
    assert res.ok and res.completed and res.mpi == 3, res.summary()
    run = tmp_path / "run"
    assert res.prt == run / "t.prt" and res.version == "41.51AB"
    assert [p.name for p in res.prt_ranks] == ["t.prt-002", "t.prt-003"]
    assert not list(run.glob("PRINT*")) and not (run / "INPUT").exists()
    assert set(res.outputs) == {"out.tab"}                 # rank print files are not outputs
    assert log.read_text().split()[:2] == ["-n", "3"]
    assert res.summary()["mpi"] == 3


@needs_posix
def test_run_swan_mpi_from_env_and_rank_errors(fakes, tmp_path, monkeypatch):
    monkeypatch.setenv("SWAN_MPI", "2")
    monkeypatch.setenv("SWAN_MPI_EXE", str(fakes["mpi"]))
    monkeypatch.setenv("FAKE_ERROR_RANK", "1")
    res = SR.run_swan(_swn(tmp_path), exe=fakes["ser"])
    assert res.mpi == 2 and not res.ok
    assert any(e.startswith("[t.prt-002]") and "fake failure" in e for e in res.errors)
    assert any(e.startswith("[t.erf-002]") for e in res.errors)
    # a second run in the same folder clears the old rank files
    monkeypatch.delenv("FAKE_ERROR_RANK")
    res = SR.run_swan(_swn(tmp_path), exe=fakes["ser"])
    assert res.ok and not (tmp_path / "run" / "t.erf-002").exists()


@needs_posix
def test_run_swan_setup_falls_back_to_one_process(fakes, tmp_path, monkeypatch):
    log = tmp_path / "launch.txt"
    monkeypatch.setenv("FAKE_LOG", str(log))
    res = SR.run_swan(_swn(tmp_path, "CGRID REG 0 0 0 1 1 1 1 CIRCLE 36 .05 1 30\nSETUP\nCOMPUTE\n"),
                      exe=fakes["mpi"], mpi=4)
    assert res.ok and res.mpi == 1 and not log.exists()
    assert "set-up" in res.warnings[0]


@needs_posix
def test_run_swan_detects_serial_copies(fakes, tmp_path, monkeypatch):
    # an "MPI" exe that ignores the launcher (e.g. mpiexec from another MPI library)
    bad = _script(fakes["dir"] / "swan_bad.exe",
                  FAKE_SWAN.format(mark="libmpi").replace('int(os.environ.get("FAKE_N", "1"))', "1"))
    res = SR.run_swan(_swn(tmp_path), exe=bad, mpi=2)
    assert not res.ok and any("separate serial copies" in e for e in res.errors)


@needs_posix
def test_run_swan_mesh_needs_metis(fakes, tmp_path):
    swn = _swn(tmp_path, "CGRID UNSTRUC CIRCLE 36 .05 1 30\nREAD UNSTRUC TRIANGLE 'm'\nCOMPUTE\n")
    with pytest.raises(RuntimeError, match="Metis"):
        SR.run_swan(swn, exe=fakes["mpi"], mpi=2)
    metis = _script(fakes["dir"] / "swan_metis.exe", FAKE_SWAN.format(mark="libmpi METIS_PartGraphKway"))
    assert SR.run_swan(swn, exe=metis, mpi=2).ok


@needs_posix
def test_runner_cli_mpi(fakes, tmp_path, capsys):
    rc = SR._main([str(_swn(tmp_path)), "--exe", str(fakes["mpi"]), "--mpi", "2"])
    assert rc == 0 and json.loads(capsys.readouterr().out)["mpi"] == 2


def test_bad_mpi_values(fakes, tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        SR.run_swan(_swn(tmp_path), exe=fakes["mpi"], mpi=0)
    monkeypatch.setenv("SWAN_MPI", "four")
    with pytest.raises(ValueError, match="SWAN_MPI"):
        SR.run_swan(_swn(tmp_path), exe=fakes["mpi"])


# ------------------------------------------------------------------ batch --shard
def test_parse_shard():
    assert B.parse_shard(None) is None and B.parse_shard("2/4") == (2, 4)
    for bad in ("0/4", "5/4", "x", "1-4"):
        with pytest.raises(ValueError):
            B.parse_shard(bad)


def _done_runner(req, rundir, threads, timeout, plot, theme=None):
    Path(rundir).mkdir(parents=True, exist_ok=True)
    (Path(rundir) / "outcome.json").write_text('{"status": "PASS"}')
    return "PASS"


def _fixture_solver(threads, mpi):
    import json
    return json.loads((Path(__file__).parent / "fixtures" / "solver_identity" / "serial_reference.json").read_text())


_done_runner.bindings = lambda req: []
_done_runner.solver = _fixture_solver


def test_batch_shard_picks_every_nth(tmp_path):
    out = tmp_path / "out"
    names = [f"r{i}" for i in range(1, 8)]
    lst = tmp_path / "requests.txt"
    lst.write_text("\n".join(str(tmp_path / f"{n}.yaml") for n in names))
    for n in names:
        (tmp_path / f"{n}.yaml").write_text(f"name: {n}\n")
    B.run_batch([lst], out, runner=_done_runner, plot=False, log=lambda m, **k: None)   # all finished
    lines = []
    B.run_batch([lst], out, shard="1/3", runner=_done_runner, log=lambda m, **k: lines.append(m))
    assert "3 requests (shard 1/3), 3 already done, 0 to run" in lines[0]    # r1, r4, r7
    assert (out / "batch-1-of-3.log").exists() and (out / "batch-1-of-3.pid").exists()
    lines.clear()
    B.run_batch([lst], out, shard="2/3", runner=_done_runner, log=lambda m, **k: lines.append(m))
    assert "2 requests (shard 2/3)" in lines[0]                               # r2, r5


def test_cli_batch_bad_shard(tmp_path, capsys):
    from swanagent import cli
    (tmp_path / "a.yaml").write_text("name: a\n")
    assert cli.main(["batch", str(tmp_path / "a.yaml"), "-o", str(tmp_path / "o"), "--shard", "3/2"]) == 2


# ------------------------------------------------------------------ live (real MPI build)
def _live():
    if os.environ.get("SWANAGENT_SKIP_SWAN") == "1":
        return None
    exe = SR.find_mpi_swan_exe()
    try:
        SR.find_mpiexec()
    except FileNotFoundError:
        return None
    return exe


LIVE = _live()


def test_mpi_build_present_when_required():
    """CI's MPI jobs set SWANAGENT_REQUIRE_MPI=1 so the live tests cannot skip silently."""
    if os.environ.get("SWANAGENT_REQUIRE_MPI") != "1":
        pytest.skip("SWANAGENT_REQUIRE_MPI not set")
    assert LIVE is not None, "no MPI build of SWAN or no mpiexec"
    if os.environ.get("SWANAGENT_REQUIRE_METIS") == "1":
        assert SR.mpi_build_kind(LIVE)["metis"], f"{LIVE} has no Metis"


@pytest.mark.skipif(LIVE is None, reason="no MPI build of SWAN or no mpiexec")
def test_live_shoaling_mpi_matches_serial(tmp_path):
    from swanagent.setup import OK, run_shoaling
    from swancheck.parsers import parse_table
    st1, _ = run_shoaling(tmp_path / "ser", mpi=1)
    st2, msg = run_shoaling(tmp_path / "mpi", mpi=2)
    assert st1 == OK and st2 == OK, msg
    assert (tmp_path / "mpi" / "setupA21.prt-002").exists()
    a = parse_table(tmp_path / "ser" / "shoal.tab")["HS"]
    b = parse_table(tmp_path / "mpi" / "shoal.tab")["HS"]
    assert np.allclose(a, b, equal_nan=True, atol=1e-4)


@pytest.mark.skipif(LIVE is None or not SR.mpi_build_kind(LIVE)["metis"],
                    reason="no MPI + Metis build of SWAN")
def test_live_mesh_hotstart_mpi(tmp_path):
    """Unstructured, time-varying: the spin-up writes one hot file per process and the main
    run reads them with INITIAL HOTSTART MULTIPLE."""
    pytest.importorskip("triangle")
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    land = tmp_path / "noland.geojson"
    land.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    req = {"name": "fl", "domain": {"type": "unstructured", "origin": [0, 0], "length": [4000, 4000],
                                    "mesh": {"coastline": {"source": "file", "path": str(land)},
                                             "open_sides": ["W"],
                                             "size": {"coast": 100, "max": 100, "wave": None, "shallow": None}}},
           "bathymetry": {"slope": {"start": 20, "end": 2, "axis": "x"}},
           "waves": {"hs": 1.0, "tp": 10, "dir": 270, "spread": 10, "sides": ["W"]},
           "physics": "propagation",
           "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T01:00", "step": "20 min", "output": "1 hr"},
           "points": [{"name": "D5", "x": 3600, "y": 2000}]}
    o = run_request(req, tmp_path / "run", mpi=2)
    spin = tmp_path / "run" / "spinup"
    files = sorted(p.name for p in spin.iterdir()) if spin.exists() else []
    prt = "".join(f"--- {p.name}\n" + p.read_text(errors="replace")[-3000:]
                  for p in sorted(spin.glob("*.[pe]r[tfp]*")) + sorted(spin.glob("Errfile*")))
    assert o.status in ("PASS", "WARN"), f"{o.report_text()}\nspin-up files: {files}\n{prt}"
    assert (o.run or {}).get("mpi") == 2
    assert (tmp_path / "run" / "spinup" / "fl_spin.hot-002").exists()
    assert "HOTSTART MULTIPLE" in (tmp_path / "run" / "fl.swn").read_text()
    hs = np.ravel(parse_table(tmp_path / "run" / "fl_pts.tab")["HS"])
    assert hs[0] > 1.0
