"""Minimal Python runner for SWAN (Cycle III, 41.x).

Writes a .swn command file, runs swan.exe in a work directory the same way the
official ``swanrun`` script does (copy <name>.swn to INPUT, run, rename PRINT to
<name>.prt, look for norm_end), then collects and parses the outputs:

* print file (.prt)        -> errors, warnings, convergence lines, SWAN version
* TABLE output (.tab/.tbl) -> columns as lists of floats (HEAD or NOHEAD)
* SPEC output (.spc)       -> SPEC1D / SPEC2D spectra per location
* norm_end                 -> run finished normally

Only the standard library is needed. Pass the executable with ``exe=`` or the
``SWAN_EXE`` environment variable, or put ``swan.exe`` on PATH.

Parallel runs: ``omp_threads=`` sets OMP_NUM_THREADS (OpenMP build, one machine).
``mpi=N`` (or the ``SWAN_MPI`` environment variable) launches N MPI processes with
``mpiexec -n N swan.exe``, like ``swanrun -mpi N`` / ``swanrun.bat name N``. That needs a
swan.exe built with MPI (``make mpi``; see ``mpi_build_kind``) and an MPI launcher
(Open MPI, MPICH, Intel MPI or MS-MPI; see ``find_mpiexec``). SWAN then writes one print
file per process (PRINT-001, PRINT-002, ...): the first becomes <name>.prt, the others
<name>.prt-002, ... (errors and warnings are read from all of them). Table, spectrum and
block output are gathered by SWAN itself into the usual files.
"""
from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import identity as _identity

__all__ = [
    "SwanResult", "find_swan_exe", "write_swn", "run_swan",
    "parse_prt", "parse_table", "parse_spec", "declared_outputs",
    "find_mpiexec", "mpi_build_kind", "find_mpi_swan_exe", "mpi_launch_command",
    "mpi_unsupported",
]

EXCEPTION_ABS = 1e-6  # tolerance when matching exception values


# --------------------------------------------------------------------------
# command file
# --------------------------------------------------------------------------
def write_swn(path, commands, project: str | None = None, run_id: str = "1") -> Path:
    """Write a SWAN command file.

    ``commands`` is either one string (written as is) or a list of command
    lines. With a list, a ``PROJ`` line is added when ``project`` is given and
    none is present, and ``COMPUTE``/``STOP`` are appended when missing.
    """
    path = Path(path)
    if isinstance(commands, str):
        text = commands if commands.endswith("\n") else commands + "\n"
    else:
        lines = [str(c).rstrip() for c in commands]
        upper = [l.strip().upper() for l in lines]
        if project and not any(u.startswith("PROJ") for u in upper):
            lines.insert(0, f"PROJ '{project[:16]}' '{run_id[:4]}'")
        if not any(u.startswith("COMP") for u in upper):
            lines.append("COMPUTE")
        if not any(u == "STOP" for u in upper):
            lines.append("STOP")
        text = "\n".join(lines) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


_QUOTED = re.compile(r"'([^']*)'")
_STRING = re.compile(r"'([^']*)'|\"([^\"]*)\"")      # SWAN strings: single or double quotes
_OUTPUT_CMDS = ("TAB", "SPEC", "BLOCK", "NEST")
_INPUT_CMDS = ("READ", "BOUNDSPEC", "BOUN", "BOUNDNEST", "POINTS", "CURVE")


def _command_lines(swn_text: str):
    """Yield SWAN command lines with comments removed and & / _ continuation
    lines joined."""
    buf = ""
    for raw in swn_text.splitlines():
        line = raw.split("$", 1)[0]
        # text between paired '!' marks is also a comment; keep it simple
        line = line.rstrip()
        if not line.strip():
            if buf:
                yield buf
                buf = ""
            continue
        if line.endswith("&") or line.endswith("_"):
            buf += " " + line[:-1]
            continue
        yield (buf + " " + line).strip()
        buf = ""
    if buf:
        yield buf.strip()


def declared_outputs(swn_text: str, cmds=_OUTPUT_CMDS) -> list[str]:
    """File names named in TABLE / SPEC / BLOCK / NEST output requests (``cmds`` narrows it,
    e.g. ("TAB",) for tables only)."""
    files = []
    for line in _command_lines(swn_text):
        key = line.split()[0].upper() if line.split() else ""
        if key.startswith(tuple(cmds)):
            q = [a or b for a, b in _STRING.findall(line)]      # single or double quotes
            # first quoted string is the point-set name, second the file name
            if len(q) >= 2 and q[1]:
                files.append(q[1])
    return list(dict.fromkeys(files))


def declared_inputs(swn_text: str) -> list[str]:
    """File names that the command file reads (READINP, POINTS FILE, ...)."""
    files = []
    for line in _command_lines(swn_text):
        parts = line.split()
        if not parts:
            continue
        key = parts[0].upper()
        q = [a or b for a, b in _STRING.findall(line)]
        words = _STRING.sub(" ", line).upper().split()      # R01C-03E: keywords, never file names
        if key.startswith("READ") and len(words) > 1 and words[1].startswith("UNSTRUC"):
            # R01C-03C: SWAN reads the mesh from companions of the stem it is given
            fmt = words[2] if len(words) > 2 else ""
            if fmt.startswith("TRIA") and q:
                files += [q[0] + ".node", q[0] + ".ele"]
            elif fmt.startswith("EASY") and q:
                files += [q[0] + ".n", q[0] + ".e"]
            elif fmt.startswith("ADC"):
                files.append(q[0] if q else "fort.14")
        elif key.startswith("READ") and q:
            files.extend(s for s in q if s and not s.startswith("("))  # skip '(fmt)'
        elif key.startswith(("POI", "CURVE")) and "FILE" in line.upper() and len(q) >= 2:
            files.append(q[1])
        elif key.startswith("BOU") and ("FILE" in line.upper() or " NE" in line.upper()):
            files.extend(s for s in q if "." in s)
    return list(dict.fromkeys(files))


# --------------------------------------------------------------------------
# running
# --------------------------------------------------------------------------
def _ansi_code_page() -> int | None:
    """Windows' ANSI code page (1252 in Western Europe, 65001 = UTF-8), None elsewhere."""
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.kernel32.GetACP()


def _unopenable_names(swn: Path, text: str) -> list[str]:
    """File names of a UTF-8 command file that SWAN cannot open here: on Windows the Fortran
    runtime reads their bytes in the ANSI code page. A deck saved in that code page is fine."""
    names = [f for f in dict.fromkeys(declared_inputs(text) + declared_outputs(text)) if not f.isascii()]
    if not names or _ansi_code_page() in (None, 65001):
        return []
    try:
        swn.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return []
    return names


def find_swan_exe(exe: str | os.PathLike | None = None) -> Path:
    for cand in (exe, os.environ.get("SWAN_EXE")):
        if cand:   # an explicit choice is never swapped for another binary on PATH
            if Path(cand).is_file():
                return Path(cand).resolve()
            raise FileNotFoundError(f"SWAN executable {cand} (from {'exe=' if cand == exe else 'SWAN_EXE'}) "
                                    "is not a file")
    for name in ("swan.exe", "swan"):
        hit = shutil.which(name)
        if hit:
            return Path(hit).resolve()
    raise FileNotFoundError(
        "SWAN executable not found: pass exe=, set SWAN_EXE, or put swan.exe on PATH")


# --------------------------------------------------------------------------
# MPI
# --------------------------------------------------------------------------
# byte strings an MPI build of swan.exe carries: the MPI library it loads (Linux, macOS,
# Windows), or the MPI entry points of a static build
_MPI_MARKS = (b"libmpi", b"msmpi.dll", b"impi.dll", b"libmpich", b"mpich", b"MPI_Init",
              b"mpi_init_", b"MPI_INIT")
_METIS_MARKS = (b"METIS_PartGraph", b"libmetis", b"metis.dll")
_KIND_CACHE: dict = {}


def mpi_build_kind(exe) -> dict:
    """What a SWAN executable was built with: {"mpi": bool, "metis": bool}.

    Read from the file itself (the MPI library name in its import table, or MPI symbols).
    A serial or OpenMP build started under mpiexec runs N independent copies that all write
    the same files, so MPI runs check this first.
    """
    exe = Path(exe).resolve()
    data = exe.read_bytes()
    key = (str(exe), hashlib.sha256(data).hexdigest())   # content, not mtime/size (RUN-08)
    if key not in _KIND_CACHE:
        _KIND_CACHE[key] = {"mpi": any(m in data for m in _MPI_MARKS),
                            "metis": any(m in data for m in _METIS_MARKS)}
    return dict(_KIND_CACHE[key])


def find_mpiexec(mpiexec: str | os.PathLike | None = None) -> Path:
    """The MPI launcher: ``mpiexec=``, $SWAN_MPIEXEC, mpiexec/mpirun on PATH, then the
    default MS-MPI (``%MSMPI_BIN%``, ``C:\\Program Files\\Microsoft MPI\\Bin``) and Intel
    MPI (``%I_MPI_ROOT%\\bin``) folders on Windows."""
    for cand in (mpiexec, os.environ.get("SWAN_MPIEXEC")):
        if cand:
            if Path(cand).is_file():
                return Path(cand).resolve()
            hit = shutil.which(str(cand))
            if hit:
                return Path(hit).resolve()
            raise FileNotFoundError(f"MPI launcher {cand} not found")
    for name in ("mpiexec", "mpirun"):
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    dirs = [os.environ.get("MSMPI_BIN"),
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft MPI" / "Bin",
            Path(os.environ["I_MPI_ROOT"]) / "bin" if os.environ.get("I_MPI_ROOT") else None]
    for d in dirs:
        if d and (Path(d) / "mpiexec.exe").is_file():
            return Path(d) / "mpiexec.exe"
    raise FileNotFoundError(
        "no MPI launcher (mpiexec/mpirun): install Open MPI or MPICH (Linux: apt install "
        "openmpi-bin; macOS: brew install open-mpi) or MS-MPI on Windows, or set SWAN_MPIEXEC")


def find_mpi_swan_exe(exe=None) -> Path | None:
    """An MPI build of SWAN: ``exe=`` or $SWAN_EXE when it is one, else $SWAN_MPI_EXE, else
    $SWANAGENT_HOME/mpi/bin/swan.exe (where ``swanagent setup --mpi`` builds it), else
    swan.exe on PATH when it is an MPI build. None when there is none."""
    home = Path(os.environ.get("SWANAGENT_HOME", Path.home() / ".local" / "share" / "swanagent"))
    cands = [exe, os.environ.get("SWAN_MPI_EXE"), home / "mpi" / "bin" / "swan.exe",
             os.environ.get("SWAN_EXE"), shutil.which("swan.exe"), shutil.which("swan")]
    for c in cands:
        if c and Path(c).is_file():
            try:
                if mpi_build_kind(c)["mpi"]:
                    return Path(c).resolve()
            except OSError:
                pass
    return None


def _mpi_flavour(mpiexec: Path) -> str:
    """openmpi, mpich, intel, msmpi or unknown (from ``mpiexec --version``)."""
    if mpiexec.name.lower() == "mpiexec.exe" and "microsoft mpi" in str(mpiexec).lower():
        return "msmpi"
    try:
        out = subprocess.run([str(mpiexec), "--version"], capture_output=True, text=True,
                             timeout=30, stdin=subprocess.DEVNULL)
        text = (out.stdout + out.stderr).lower()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if "open mpi" in text or "open-mpi" in text or "openrte" in text:
        return "openmpi"
    if "intel" in text:
        return "intel"
    if "hydra" in text or "mpich" in text:
        return "mpich"
    if "microsoft" in text:
        return "msmpi"
    return "unknown"


def mpi_launch_command(exe, nprocs: int, mpiexec=None, machinefile=None,
                       env: dict | None = None) -> list[str]:
    """``[mpiexec, -n, N, (machinefile), swan.exe]``; with Open MPI also lets more processes
    than cores start (``--oversubscribe``) and, as root (containers), sets the two
    OMPI_ALLOW_RUN_AS_ROOT variables in ``env``."""
    launcher = find_mpiexec(mpiexec)
    flav = _mpi_flavour(launcher)
    cmd = [str(launcher), "-n", str(int(nprocs))]
    if flav == "openmpi":
        if nprocs > (os.cpu_count() or 1):
            cmd.append("--oversubscribe")
        if env is not None and hasattr(os, "geteuid") and os.geteuid() == 0:
            env.setdefault("OMPI_ALLOW_RUN_AS_ROOT", "1")
            env.setdefault("OMPI_ALLOW_RUN_AS_ROOT_CONFIRM", "1")
    if machinefile:
        opt = {"openmpi": "--hostfile", "msmpi": "/machinefile"}.get(flav, "-machinefile")
        cmd += [opt, str(Path(machinefile).resolve())]
    cmd.append(str(exe))
    return cmd


def _mpi_from_env() -> int | None:
    v = os.environ.get("SWAN_MPI", "").strip()
    if not v:
        return None
    try:
        return int(v)
    except ValueError:
        raise ValueError(f"SWAN_MPI={v!r} is not a number of processes") from None


_UNSTRUC = re.compile(r"^\s*CGRID\s+UNSTRUC", re.I | re.M)
_SETUP = re.compile(r"^\s*SETUP\b", re.I | re.M)
_BOUND_SEG = re.compile(r"^\s*BOU\w*\s+(SEGM\w*|.*\bVAR\w*)", re.I | re.M)


def mpi_unsupported(text: str) -> str | None:
    """Why a command file cannot run under MPI (SWAN 41.51 user manual), or None.

    * SETUP: "set-up is not supported in case of parallel runs using either MPI or OpenMP"
    * unstructured mesh with BOUNDSPEC SEGMENT or VARIABLE: "not supported in case of
      unstructured mesh version of SWAN in parallel mode"
    """
    body = "\n".join(l.split("$", 1)[0] for l in text.splitlines())
    if _SETUP.search(body):
        return "wave set-up (SETUP) is not supported in MPI runs (SWAN user manual, SETUP)"
    if _UNSTRUC.search(body) and _BOUND_SEG.search(body):
        return ("BOUNDSPEC SEGMENT/VARIABLE is not supported on an unstructured mesh in "
                "parallel mode (SWAN user manual, BOUNDSPEC)")
    return None


def setup_threads_note(text: str, omp_threads) -> str | None:
    """Note for a SETUP run that may have used several OpenMP threads, else None.

    ``omp_threads``: OMP_NUM_THREADS SWAN saw, or None (unset: an OpenMP build uses every core)."""
    body = "\n".join(l.split("$", 1)[0] for l in text.splitlines())
    if not _SETUP.search(body) or str(omp_threads).strip() == "1":
        return None
    n = f"{omp_threads} OpenMP threads" if omp_threads else "the default number of OpenMP threads (all cores)"
    return (f"wave set-up (SETUP) was allowed {n}: the SWAN manual says set-up is not supported in parallel "
            "runs; our check gave results identical to one thread (docs/kb/coastal-structures.md). "
            "Use --threads 1 to stay within the manual")


@dataclass
class SwanResult:
    name: str
    workdir: Path
    returncode: int
    elapsed_s: float
    completed: bool                      # norm_end present
    prt: Path | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    accuracy: list[float] = field(default_factory=list)  # % wet points OK per iteration
    version: str | None = None
    iterations: int = 0                   # stationary iterations (or 0)
    outputs: dict[str, Path] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    mpi: int = 1                          # MPI processes (1 = not an MPI run)
    exe: str = ""
    prt_ranks: list[Path] = field(default_factory=list)  # print files of processes 2..N
    solver: dict | None = None            # identity of what actually ran (swan_runner.identity)

    @property
    def ok(self) -> bool:
        return self.completed and self.returncode == 0 and not self.errors

    def tables(self) -> dict[str, dict]:
        return {k: parse_table(p) for k, p in self.outputs.items()
                if p.suffix.lower() in (".tab", ".tbl")}

    def spectra(self) -> dict[str, dict]:
        return {k: parse_spec(p) for k, p in self.outputs.items()
                if p.suffix.lower() in (".spc", ".sp1", ".sp2")}

    def summary(self) -> dict:
        return {
            "name": self.name, "workdir": str(self.workdir), "ok": self.ok,
            "completed": self.completed, "returncode": self.returncode,
            "elapsed_s": round(self.elapsed_s, 2), "version": self.version,
            "errors": self.errors, "warnings": self.warnings,
            "final_accuracy_pct": self.accuracy[-1] if self.accuracy else None,
            "iterations": self.iterations, "mpi": self.mpi, "exe": self.exe,
            "outputs": {k: str(v) for k, v in self.outputs.items()},
            "solver": self.solver,
        }


_EXPECTED = contextvars.ContextVar("swan_runner_expected_inputs", default=None)


def _key(p) -> str:
    return os.path.normcase(os.path.abspath(p))


def _stage_inputs(workdir: Path, swn: Path, text: str, plan: dict) -> list[Path]:
    """Files this stage reads: every planned file of this stage (R01C-03B: whether or not it is
    there now) plus what the deck names. A planned file belongs to another stage when a planned
    deck sits in a folder between it and ``workdir`` (nests, spin-up)."""
    wd = Path(_key(workdir))
    decks = {Path(k).parent for k in plan if k.endswith(".swn")}
    me = _key(workdir / swn.name)
    out = {}
    for k in plan:
        p = Path(k)
        if k == me or p.name.lower() in ("input",) or wd not in p.parents:
            continue
        if any(d in decks for d in p.parents if d != wd and wd in d.parents):
            continue
        if p.suffix.lower() == ".swn":
            continue
        out[k] = workdir / p.relative_to(wd)
    for f in declared_inputs(text):
        p = workdir / f
        if _key(p) not in out and (p.is_file() or _key(p) in plan):
            out[_key(p)] = p
    return list(out.values())


@contextlib.contextmanager
def expected_inputs(planned: dict):
    """R01C-03: within this block, run_swan launches only if each staged command file and data
    copy listed here ({path: sha256}) holds exactly those bytes."""
    tok = _EXPECTED.set({_key(k): v for k, v in (planned or {}).items()})
    try:
        yield
    finally:
        _EXPECTED.reset(tok)


def run_swan(swn, workdir=None, exe=None, inputs=(), timeout: float | None = None,
             omp_threads: int | None = None, clean: bool = True, mpi: int | None = None,
             mpiexec=None, machinefile=None) -> SwanResult:
    """Run SWAN on a command file.

    swn      : path to <name>.swn
    workdir  : directory to run in (default: the .swn's own directory). The
               .swn and the files in ``inputs`` are copied there if needed.
    inputs   : extra input files (bottom, locations, boundary spectra...).
               Files the .swn reads from its own directory are copied too.
    mpi      : number of MPI processes (default $SWAN_MPI, else 1 = no MPI). Needs an MPI
               build of SWAN: when ``exe`` is not one, $SWAN_MPI_EXE or
               $SWANAGENT_HOME/mpi/bin/swan.exe is used (see ``find_mpi_swan_exe``).
               Unstructured meshes also need SWAN built with Metis.
    mpiexec  : MPI launcher (default $SWAN_MPIEXEC, else mpiexec/mpirun on PATH, MS-MPI).
    machinefile : host list for runs over several machines (passed to the launcher).
    """
    swn = Path(swn).resolve()
    name = swn.stem
    workdir = Path(workdir).resolve() if workdir else swn.parent
    workdir.mkdir(parents=True, exist_ok=True)
    text = swn.read_text(errors="replace", encoding="utf-8")
    bad = _unopenable_names(swn, text)
    if bad:
        raise ValueError(f"SWAN on Windows cannot open file names with accented or non-Latin letters: "
                         f"{', '.join(bad[:5])}. Rename them with plain letters (a-z, 0-9) in {swn.name} "
                         "and on disk; folder and point names may keep theirs. SWAN not launched")
    nproc = mpi if mpi is not None else _mpi_from_env()
    nproc = 1 if nproc is None else int(nproc)
    mpi_requested = nproc
    if nproc < 1:
        raise ValueError(f"mpi={nproc}: give 1 or more processes")
    serial_why = mpi_unsupported(text) if nproc > 1 else None
    if serial_why:
        nproc = 1
    if nproc > 1:
        given = find_swan_exe(exe) if (exe or os.environ.get("SWAN_EXE")) else None
        mexe = find_mpi_swan_exe(given)
        if mexe is None:
            raise FileNotFoundError(
                f"mpi={nproc} needs SWAN built with MPI, but "
                + (f"{given} is a serial/OpenMP build" if given else "no MPI build was found")
                + ": build one with `python -m swanagent setup --mpi` (or scripts/build_swan.sh "
                "SRC.tar.gz mpi), or set SWAN_MPI_EXE")
        if _UNSTRUC.search(text) and not mpi_build_kind(mexe)["metis"]:
            raise RuntimeError(
                f"MPI runs on an unstructured mesh need SWAN built with MPI and Metis; {mexe} has "
                "no Metis (see the SWAN implementation manual, 'Building with Metis support'). "
                "Run this mesh with OpenMP threads instead (mpi=1).")
        exe = mexe
    else:
        exe = find_swan_exe(exe)

    # stage inputs
    if swn.parent != workdir:
        shutil.copy2(swn, workdir / swn.name)
        for f in declared_inputs(text):
            src = swn.parent / f
            if src.is_file() and not (workdir / f).exists():
                (workdir / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, workdir / f)
    for f in inputs:
        f = Path(f)
        if f.resolve().parent != workdir:
            shutil.copy2(f, workdir / f.name)

    # same housekeeping as swanrun
    if clean:
        for f in ("INPUT", "PRINT", "norm_end", "Errfile", "ERRFILE", "ERRPTS", "swaninit"):
            (workdir / f).unlink(missing_ok=True)
        for pat in ("PRINT-*", "Errfile-*", "ERRPTS-*", f"{name}.prt-*", f"{name}.erf-*",
                    f"{name}.erp-*"):
            for p in workdir.glob(pat):
                p.unlink(missing_ok=True)
        (workdir / f"{name}.prt").unlink(missing_ok=True)
        (workdir / f"{name}.erf").unlink(missing_ok=True)
    # R01C-01B: SWAN reads INPUT, not <name>.swn. Hash the command file once, stage it, and
    # refuse to launch unless INPUT holds exactly those bytes; re-checked before INPUT is
    # removed. R01C-01C: between the two, an OS guard (inputguard) keeps INPUT from being
    # written, renamed or deleted (Windows) or detects any change even if restored (POSIX).
    import hashlib
    from . import inputguard as _guard

    def _sha(p):
        try:
            return hashlib.sha256(Path(p).read_bytes()).hexdigest()
        except OSError:
            return None
    deck_sha = _sha(workdir / swn.name)
    shutil.copy2(workdir / swn.name, workdir / "INPUT")
    # R01C-03: the data copies SWAN reads are guarded too, and a batch plan (expected_inputs)
    # names the bytes each staged file must hold; any difference stops the launch.
    plan = _EXPECTED.get() or {}
    data = _stage_inputs(workdir, swn, text, plan)
    guards, guard_err, plan_err = [], None, None
    try:
        gone = [str(gp.relative_to(workdir)) for gp in data if not gp.is_file()]
        if gone:
            plan_err = f"planned input {gone[0]} missing or not a file; SWAN not launched"
        try:                         # R01C-03D: every planned file is guarded, no second filter
            for gp in (() if gone else (workdir / "INPUT", *data)):
                guards.append(_guard.InputGuard(gp))
        except (OSError, _guard.GuardError) as e:
            guard_err = f"INPUT or a data file could not be guarded ({type(e).__name__}); SWAN not launched"
        staged_sha = _sha(workdir / "INPUT")
        data_sha = {gp: _sha(gp) for gp in data}
        for gp, have in ((workdir / swn.name, deck_sha), *data_sha.items()):
            if plan_err:
                break
            want = plan.get(_key(gp))
            if want and want != have:
                plan_err = (f"{gp.name} is not the planned file (planned {want[:12]}, staged "
                            f"{(have or 'missing')[:12]}); SWAN not launched")
                break
        env = os.environ.copy()
        if omp_threads:
            env["OMP_NUM_THREADS"] = str(omp_threads)
        elif nproc > 1:
            env["OMP_NUM_THREADS"] = "1"   # one thread per MPI process unless asked otherwise
        machinefile = machinefile or os.environ.get("SWAN_MACHINEFILE") or None
        cmd = mpi_launch_command(exe, nproc, mpiexec, machinefile, env) if nproc > 1 else [str(exe)]
        # RUN-08: hash exactly what is dispatched, just before launch (no second PATH lookup)
        launcher = Path(cmd[0]) if nproc > 1 else None
        exe_sha_before = _identity.sha256_file(exe)          # unreadable -> OSError before launch
        launcher_sha_before = _identity.sha256_file(launcher) if launcher else None
        launcher_flavour = _mpi_flavour(launcher) if launcher else None
        before = {p: p.stat().st_mtime for p in workdir.iterdir() if p.is_file()}
        t0 = time.time()
        try:
            if guard_err:
                rc, out, err = -1, "", guard_err
            elif plan_err:
                rc, out, err = -1, "", plan_err
            elif staged_sha != deck_sha:
                rc, out = -1, ""
                err = (f"staged INPUT is not the command file {swn.name} (INPUT "
                       f"{(staged_sha or 'missing')[:12]}, deck {deck_sha[:12]}); SWAN not launched")
            else:
                proc = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True,
                                      text=True, timeout=timeout, stdin=subprocess.DEVNULL)
                rc, out, err = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as e:
            rc = -9
            out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            err = f"timeout after {timeout}s"
        except OSError as e:                     # launch failed (or a write hit the INPUT guard)
            rc, out, err = -1, "", f"launch failed: {type(e).__name__}"
        elapsed = time.time() - t0

        prt, ranks = None, []
        if (workdir / "PRINT").exists():
            prt = workdir / f"{name}.prt"
            shutil.move(workdir / "PRINT", prt)
        elif (workdir / "PRINT-001").exists():
            # MPI run: PRINT-001 (the master) -> <name>.prt, PRINT-00k -> <name>.prt-00k
            prt = workdir / f"{name}.prt"
            shutil.move(workdir / "PRINT-001", prt)
            for p in sorted(workdir.glob("PRINT-*")):
                dest = workdir / f"{name}.prt-{p.name.split('-', 1)[1]}"
                shutil.move(p, dest)
                ranks.append(dest)
        for ef in ("Errfile", "ERRFILE"):
            if (workdir / ef).exists():
                shutil.move(workdir / ef, workdir / f"{name}.erf")
        for p in sorted(workdir.glob("Errfile-*")):
            shutil.move(p, workdir / f"{name}.erf-{p.name.split('-', 1)[1]}")
        if (workdir / "ERRPTS").exists():
            shutil.move(workdir / "ERRPTS", workdir / f"{name}.erp")
        for p in sorted(workdir.glob("ERRPTS-*")):
            shutil.move(p, workdir / f"{name}.erp-{p.name.split('-', 1)[1]}")
        guard_ok = (len(guards) == 1 + len(data) and not guard_err
                    and all(g.intact() for g in guards))
        input_after = _sha(workdir / "INPUT")
        data_changed = [gp.name for gp in data if _sha(gp) != data_sha[gp]]
    finally:                         # R01C-06: release on every exit, also Ctrl+C / errors
        for g in guards:
            g.release()
        (workdir / "INPUT").unlink(missing_ok=True)

    res = SwanResult(name=name, workdir=workdir, returncode=rc, elapsed_s=elapsed,
                     completed=(workdir / "norm_end").exists(), prt=prt,
                     stdout=out, stderr=err, mpi=nproc, exe=str(exe), prt_ranks=ranks)
    if prt:
        info = parse_prt(prt)
        res.errors, res.warnings = info["errors"], info["warnings"]
        res.accuracy, res.version = info["accuracy"], info["version"]
        res.iterations = info["iterations"]
        for rp in ranks:   # errors raised on another process only show in its print file
            ri = parse_prt(rp)
            res.errors += [f"[{rp.name}] {e}" for e in ri["errors"] if e not in res.errors]
            res.warnings += [w for w in ri["warnings"] if w not in res.warnings]
    if guard_err or plan_err or staged_sha != deck_sha:
        res.errors.append("swan-agent: " + err)
    elif not guard_ok:
        res.errors.append("swan-agent: INPUT guard lost or INPUT written/replaced during the run "
                          "(even if restored); result not trusted")
    elif rc == -1 and err.startswith("launch failed"):
        res.errors.append("swan-agent: " + err)
    elif input_after != deck_sha:
        res.errors.append(f"swan-agent: INPUT changed or disappeared during the run (deck {deck_sha[:12]}, "
                          f"after {(input_after or 'missing')[:12]}); result not trusted")
    elif data_changed:
        res.errors.append(f"swan-agent: input file(s) changed during the run: {', '.join(data_changed[:5])}; "
                          "result not trusted")
    try:
        build = mpi_build_kind(exe)
    except OSError:
        build = None
    res.solver = _identity.capture(
        exe, mpi_requested=mpi_requested, mpi_effective=nproc, omp_requested=omp_threads,
        omp_effective=env.get("OMP_NUM_THREADS"), fallback_reason=serial_why,
        launcher=launcher, launcher_flavour=launcher_flavour, build=build,
        version=res.version, version_source="PRINT" if res.version else None,
        exe_sha256=exe_sha_before, launcher_sha256=launcher_sha_before)
    for what, f in (("SWAN executable", res.solver["exe"]), ("MPI launcher", res.solver["launcher"])):
        if f and f["sha256_after"] != f["sha256"]:
            after = "gone or unreadable" if f["sha256_after"] is None else f"SHA-256 {f['sha256_after'][:12]}"
            res.errors.append(f"swan-agent: the {what} {f['locator']} changed during the run (launched "
                              f"with SHA-256 {f['sha256'][:12]}, now {after}); the result cannot be "
                              "attributed to one solver and is not reusable")
    if serial_why:
        res.warnings.insert(0, f"swan-agent: ran as 1 process instead of MPI: {serial_why}")
    if nproc > 1 and prt is not None and not ranks and (workdir / f"{name}.prt").exists() \
            and not (workdir / f"{name}.prt-002").exists():
        res.errors.append(f"mpi={nproc} but SWAN wrote one PRINT file, not PRINT-001..: {exe} "
                          f"ran as {nproc} separate serial copies (not an MPI build, or a "
                          "launcher from another MPI library)")
    for ef in [workdir / f"{name}.erf", *sorted(workdir.glob(f"{name}.erf-*"))]:
        if ef.exists():
            txt = ef.read_text(errors="replace", encoding="utf-8").strip()
            if txt:
                res.errors.append(txt if ef.name.endswith(".erf") else f"[{ef.name}] {txt}")
    if nproc > 1 and any("SwanBpntlist" in e for e in res.errors):
        res.errors.append(
            "SWAN could not trace the boundary of one of the Metis subdomains (a known SWAN limit "
            "on small or coarse meshes, where a part can touch itself at one vertex); try another "
            "number of MPI processes, a finer mesh, or OpenMP threads (mpi=1)")
    if nproc > 1 and res.returncode not in (0, None) and not res.errors and \
            all(p.stat().st_size == 0 for p in [workdir / f"{name}.prt", *ranks] if p.exists()):
        res.errors.append(
            f"SWAN stopped all {nproc} MPI processes (exit code {res.returncode}) before its "
            "message reached the PRINT files; rerun with the environment variable "
            "GFORTRAN_UNBUFFERED_ALL=1 to see it")

    # outputs: what the .swn asked for, plus anything new or changed
    for f in declared_outputs(text):
        p = workdir / f
        if p.exists() and p.stat().st_mtime >= t0 - 1:
            res.outputs[f] = p
    skip = {swn.name, "norm_end", "swaninit"}
    rank_file = re.compile(rf"^{re.escape(name)}\.(prt|erf|erp)-\d+$|^{re.escape(name)}\.erp$")
    for p in workdir.iterdir():
        if p.is_file() and p.name not in skip and p.name not in res.outputs \
                and not rank_file.match(p.name) \
                and p != prt and (p not in before or p.stat().st_mtime > before[p]):
            res.outputs[p.name] = p
    return res


# --------------------------------------------------------------------------
# parsers
# --------------------------------------------------------------------------
_ITER = re.compile(r"^iteration\s+(\d+)")
_ACC = re.compile(r"accuracy OK in\s+([\d.]+)\s*%")
_VER = re.compile(r"(?:SWAN\s+version[:\s]+|VERSION NUMBER\s+)([\d.A-Z]+)", re.I)


def parse_prt(path) -> dict:
    """Errors, warnings, accuracy per iteration and version from a print file."""
    errors, warnings, acc, version, nit = [], [], [], None, 0
    for line in Path(path).read_text(errors="replace", encoding="utf-8").splitlines():
        s = line.strip()
        low = s.lower()
        if "** error" in low or "** severe error" in low or "terminating error" in low:
            errors.append(s)
        elif "** warning" in low:
            warnings.append(s)
        m = _ACC.search(s)
        if m:
            acc.append(float(m.group(1)))
        m = _ITER.match(s)
        if m:
            nit = max(nit, int(m.group(1)))
        if version is None:
            m = _VER.search(s)
            if m:
                version = m.group(1)
    return {"errors": errors, "warnings": warnings, "accuracy": acc, "version": version,
            "iterations": nit}


def _num(tok: str) -> float:
    try:
        return float(tok)
    except ValueError:
        return float(tok.replace("D", "E").replace("d", "e"))


def parse_table(path, columns: list[str] | None = None) -> dict:
    """Parse a SWAN TABLE file.

    HEAD tables carry column names and units in '%' lines. For NOHEAD tables
    pass ``columns`` (e.g. the quantities from the TABLE command), else the
    columns are named c0, c1, ...
    Returns {"columns": [...], "units": [...], "data": {name: [floats]}}.
    """
    header, rows = [], []
    for line in Path(path).read_text(errors="replace", encoding="utf-8").splitlines():
        if line.startswith("%"):
            header.append(line[1:].rstrip())
        elif line.strip():
            rows.append([_num(t) for t in line.split()])
    names, units = None, None
    content = [h for h in header if h.strip()]
    for i, h in enumerate(content):
        if "[" in h and i > 0:
            names = content[i - 1].split()
            units = re.findall(r"\[([^\]]*)\]", h)
            break
    ncol = len(rows[0]) if rows else 0
    if columns:
        names = list(columns)
    if not names or len(names) != ncol:
        names = names if names and len(names) == ncol else [f"c{i}" for i in range(ncol)]
    data = {n: [r[i] for r in rows] for i, n in enumerate(names)}
    return {"columns": names, "units": units or [], "data": data,
            "meta": [h.strip() for h in content if ":" in h]}


def parse_spec(path) -> dict:
    """Parse a SWAN standard spectral file (SPEC1D or SPEC2D, one time level
    or many). Returns locations, frequencies, directions, quantities and, per
    output time, a list with one spectrum per location (None for NODATA)."""
    lines = [l.rstrip("\n") for l in Path(path).read_text(errors="replace", encoding="utf-8").splitlines()]
    lines = [l for l in lines if not l.startswith("$")]
    i = 0
    out = {"locations": [], "freq": [], "freq_type": None, "dirs": [],
           "quantities": [], "times": [], "spectra": [], "kind": None}

    def tok(k):
        return lines[k].split()

    def count(k):
        return int(tok(k)[0])

    while i < len(lines):
        key = tok(i)[0] if tok(i) else ""
        ku = key.upper()
        if ku in ("LOCATIONS", "LONLAT"):
            n = count(i + 1)
            out["locations"] = [tuple(map(_num, tok(i + 2 + k)[:2])) for k in range(n)]
            i += 2 + n
        elif ku in ("AFREQ", "RFREQ"):
            n = count(i + 1)
            out["freq_type"] = ku
            out["freq"] = [_num(tok(i + 2 + k)[0]) for k in range(n)]
            i += 2 + n
        elif ku in ("CDIR", "NDIR"):
            n = count(i + 1)
            out["dir_type"] = ku
            out["dirs"] = [_num(tok(i + 2 + k)[0]) for k in range(n)]
            i += 2 + n
        elif ku == "QUANT":
            n = count(i + 1)
            i += 2
            for _ in range(n):
                out["quantities"].append({"name": tok(i)[0], "unit": tok(i + 1)[0],
                                          "exception": _num(tok(i + 2)[0])})
                i += 3
            out["kind"] = "SPEC2D" if out["dirs"] else "SPEC1D"
        elif re.fullmatch(r"\d{8}\.\d{6}", key):
            out["times"].append(key)
            out["spectra"].append([])
            i += 1
        elif ku in ("LOCATION", "FACTOR", "NODATA", "ZERO") and out["kind"]:
            if not out["times"] or (out["spectra"] and len(out["spectra"][-1]) == len(out["locations"])):
                out["times"].append(None)
                out["spectra"].append([])
            cur = out["spectra"][-1]
            nf, nd = len(out["freq"]), len(out["dirs"])
            if ku == "LOCATION":
                i += 1
                block = []
                for k in range(nf):
                    block.append([_num(t) for t in tok(i + k)])
                i += nf
                names = [q["name"] for q in out["quantities"]]
                cur.append({n: [row[j] for row in block] for j, n in enumerate(names)})
            elif ku == "FACTOR":
                fac = _num(tok(i + 1)[0])
                i += 2
                mat = []
                while len(mat) < nf:
                    vals = [int(t) for t in tok(i)]
                    i += 1
                    # rows may wrap; gather nd values per frequency
                    while len(vals) < nd:
                        vals += [int(t) for t in tok(i)]
                        i += 1
                    mat.append([v * fac for v in vals])
                cur.append({"density": mat})
            elif ku == "ZERO":
                cur.append({"density": [[0.0] * nd for _ in range(nf)]} if nd else
                           {q["name"]: [0.0] * nf for q in out["quantities"]})
                i += 1
            else:  # NODATA
                cur.append(None)
                i += 1
        else:
            i += 1
    if out["times"] == [None]:
        out["times"] = []
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _main(argv=None):
    ap = argparse.ArgumentParser(description="Run SWAN on a .swn file and summarise the results")
    ap.add_argument("swn")
    ap.add_argument("--exe", help="path to swan.exe (else $SWAN_EXE or PATH)")
    ap.add_argument("--workdir", help="run directory (default: the .swn's directory)")
    ap.add_argument("--input", action="append", default=[], help="extra input file to copy")
    ap.add_argument("--threads", type=int, help="OMP_NUM_THREADS")
    ap.add_argument("--mpi", type=int, help="MPI processes (needs an MPI build; default $SWAN_MPI)")
    ap.add_argument("--mpiexec", help="MPI launcher (default $SWAN_MPIEXEC, mpiexec, mpirun)")
    ap.add_argument("--machinefile", help="host file for MPI runs over several machines")
    ap.add_argument("--timeout", type=float)
    a = ap.parse_args(argv)
    res = run_swan(a.swn, workdir=a.workdir, exe=a.exe, inputs=a.input,
                   timeout=a.timeout, omp_threads=a.threads, mpi=a.mpi,
                   mpiexec=a.mpiexec, machinefile=a.machinefile)
    print(json.dumps(res.summary(), indent=2))
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(_main())
