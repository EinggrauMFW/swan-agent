"""Check that SWAN runs on this machine, and on Windows add the runtime DLLs it lacks.

  swanagent doctor            find swan.exe, run a 2-second test case, report threads and time
  swanagent doctor --mpi 2    the same test case with 2 MPI processes (needs `setup --mpi`)
  swanagent doctor --fix-dlls Windows: download the gfortran/OpenMP runtime DLLs from MSYS2
                              (repo.msys2.org, ucrt64) and put them next to swan.exe

The Windows installer of SWAN 41.51 ships a swan.exe built with MinGW gfortran but not the
DLLs it loads (libgfortran-5, libgomp-1, libwinpthread-1 and their dependencies); without
them it exits at once with status 0xC0000135 (or 0xC0000139 when an older libgfortran on
PATH is picked up instead). On Linux and macOS the build script links against the gfortran
that compiled it, so there is nothing to fix there.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

MSYS2 = "https://repo.msys2.org/mingw/ucrt64/"
PREFIX = "mingw-w64-ucrt-x86_64-"
ROOTS = ("gcc-libgfortran", "libgomp", "libwinpthread")    # their dependencies are followed
# DLL not found, entry point not found (an older libgfortran elsewhere on PATH), bad image
DLL_ERRORS = {0xC0000135: "missing", 0xC0000139: "the wrong version", 0xC000007B: "the wrong architecture"}

TEST_REQUEST = {
    "name": "doctor",
    "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 50},
    "bathymetry": {"slope": {"start": 20, "end": 2, "axis": "x"}},
    "waves": {"hs": 1.5, "tp": 9, "dir": 260, "spread": 25},
    "points": [{"name": "P1", "x": 1500, "y": 500}],
}


def _natural(s: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]


def package_file(index_html: str, name: str, version: str | None = None) -> str:
    """`<PREFIX><name>-<version>-any.pkg.tar.zst` in the MSYS2 index: that version, else the newest."""
    files = re.findall(rf'href="({PREFIX}{re.escape(name)}-(\d[^"]*)-any\.pkg\.tar\.zst)"', index_html)
    if not files:
        raise RuntimeError(f"no {name} package in {MSYS2}")
    exact = [f for f, v in files if v == version]
    return exact[0] if exact else max((f for f, _ in files), key=_natural)


def _extract(pkg: Path, dest: Path) -> None:
    """Unpack a .pkg.tar.zst: Windows 10/11 tar (bsdtar) reads zstd; else the zstandard module."""
    if shutil.which("tar") and subprocess.run(["tar", "-xf", str(pkg), "-C", str(dest)],
                                              capture_output=True).returncode == 0:
        return
    try:
        import tarfile
        import zstandard
    except ImportError:
        raise RuntimeError("cannot unpack .tar.zst: this tar has no zstd; pip install zstandard") from None
    with open(pkg, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as zs:
        with tarfile.open(fileobj=zs, mode="r|") as tf:
            tf.extractall(dest, filter="data")


def fix_dlls(exe: Path, log=print) -> list[str]:
    """Download the MSYS2 runtime packages (and what they depend on) and copy their DLLs next to `exe`."""
    html = urllib.request.urlopen(MSYS2, timeout=120).read().decode()
    todo, seen, copied = [(n, None) for n in ROOTS], set(), []
    with tempfile.TemporaryDirectory() as tmp:
        while todo:
            name, ver = todo.pop()
            if name in seen or len(seen) > 20:
                continue
            seen.add(name)
            f = package_file(html, name, ver)
            log(f"downloading {f}")
            pkg = Path(tmp) / f
            urllib.request.urlretrieve(MSYS2 + f, pkg)
            d = Path(tmp) / name
            d.mkdir()
            _extract(pkg, d)
            info = (d / ".PKGINFO").read_text(encoding="utf-8") if (d / ".PKGINFO").exists() else ""
            todo += re.findall(rf"^depend = {PREFIX}([\w.+-]+?)(?:[=<>]+([\w.+-]+))?\s*$", info, re.M)
            for dll in sorted((d / "ucrt64" / "bin").glob("*.dll")):
                shutil.copy2(dll, exe.parent / dll.name)
                copied.append(dll.name)
    copied = sorted(set(copied))
    log(f"copied to {exe.parent}: {', '.join(copied)}")
    return copied


def starts(exe: Path) -> int:
    """Return code of a bare start of swan.exe in an empty folder (SWAN stops: no INPUT file).
    PATH is cut to Windows' own folders, so DLLs that only happen to be on this PATH do not count."""
    env = dict(os.environ)
    if sys.platform == "win32":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        env["PATH"] = os.pathsep.join([str(exe.parent), root, os.path.join(root, "System32")])
    with tempfile.TemporaryDirectory() as tmp:
        try:
            return subprocess.run([str(exe)], cwd=tmp, input="", capture_output=True, timeout=60,
                                  env=env).returncode & 0xFFFFFFFF
        except subprocess.TimeoutExpired:
            return 0


def mpi_status() -> str:
    """One line on MPI: the MPI build of SWAN and the launcher, or what is missing."""
    from swan_runner import find_mpi_swan_exe, find_mpiexec
    exe = find_mpi_swan_exe()
    try:
        launcher = str(find_mpiexec())
    except FileNotFoundError:
        launcher = None
    if exe and launcher:
        return f"MPI build {exe}, launcher {launcher} (use --mpi N)"
    return ("no MPI build of SWAN (`swanagent setup --mpi` builds one)" if not exe else
            f"MPI build {exe} but no mpiexec/mpirun found") + "; OpenMP threads still work"


def doctor(fix: bool = False, threads: int | None = None, log=print, mpi: int | None = None) -> int:
    from .paths import swan_exe
    try:
        exe = swan_exe()
    except FileNotFoundError as e:
        log(f"FAIL  {e}")
        return 1
    log(f"swan  {exe}")
    if sys.platform == "win32" and (code := starts(exe)) in DLL_ERRORS:
        if not fix:
            log(f"FAIL  swan.exe cannot start: its runtime DLLs are {DLL_ERRORS[code]} "
                "(libgfortran-5, libgomp-1, libwinpthread-1). Run `swanagent doctor --fix-dlls` "
                f"to copy them from MSYS2 ({MSYS2}) next to swan.exe.")
            return 1
        try:
            fix_dlls(exe, log)
        except (OSError, RuntimeError) as e:
            log(f"FAIL  could not add the DLLs: {e} (a folder under Program Files needs an "
                "administrator shell)")
            return 1
        if (code := starts(exe)) in DLL_ERRORS:
            log(f"FAIL  swan.exe still cannot start (status {code:#x}) after adding the DLLs")
            return 1
    from .pipeline import run_request
    n = threads or os.cpu_count()
    with tempfile.TemporaryDirectory() as tmp:
        t0 = time.time()
        out = run_request(dict(TEST_REQUEST), tmp, omp_threads=threads, timeout=300, mpi=mpi)
        dt = time.time() - t0
    if out.status == "FAIL":
        log(f"FAIL  test run: {out.error or out.report_text()}")
        return 1
    log(f"mpi   {mpi_status()}")
    nmpi = (out.run or {}).get("mpi") or 1
    how = (f"{nmpi} MPI processes" if nmpi > 1 else
           f"{n} CPU threads available; OpenMP uses all of them unless --threads is given")
    log(f"PASS  test run in {dt:.1f} s (SWAN {(out.run or {}).get('version', '?')}, {how})")
    return 0
