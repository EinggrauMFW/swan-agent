"""`swanagent setup --mpi`: build SWAN with MPI and test a 2-process run.

The official SWAN 41.51 builds (Windows installer, Linux and macOS tarballs) are serial or
OpenMP; none is built with MPI. This step builds one from the source tarball
(swan4151.tar.gz, downloaded from SourceForge unless `--swan-from` names it) with
scripts/build_swan.sh into $SWANAGENT_HOME/mpi/bin/swan.exe, next to the normal swan.exe,
which stays the default for runs without --mpi.

What it needs (it says what is missing and how to get it):

* Linux: gfortran, make, perl and an MPI library with its Fortran wrapper
  (`sudo apt install gfortran make perl openmpi-bin libopenmpi-dev`, or MPICH;
  `sudo dnf install gcc-gfortran openmpi-devel` and `module load mpi` on Fedora/RHEL).
* macOS: `brew install gcc open-mpi` (Apple Silicon). Intel Macs: Homebrew would compile gcc
  for hours, so use the conda-forge SWAN, which is an MPI build (see `INTEL_MAC_HINT`).
* Windows: MSYS2 (https://www.msys2.org, default C:\\msys64, or set MSYS2_ROOT) with
  `pacman -S make perl mingw-w64-ucrt-x86_64-gcc-fortran mingw-w64-ucrt-x86_64-msmpi`
  (setup runs pacman when MSYS2 is there), and the Microsoft MPI runtime (msmpisetup.exe,
  gives mpiexec.exe and msmpi.dll; setup downloads it from Microsoft's GitHub releases and
  runs it, which needs an administrator).

Then it runs SWAN test A21 (shoaling) with 2 MPI processes and checks it against linear
theory, the same benchmark as the normal setup.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import paths

SOURCE = "swan4151.tar.gz"
MSMPI_URL = "https://github.com/microsoft/Microsoft-MPI/releases/download/v10.1.1/msmpisetup.exe"
MSYS2_PACKAGES = ["make", "perl", "mingw-w64-ucrt-x86_64-gcc-fortran", "mingw-w64-ucrt-x86_64-msmpi"]


def mpi_home() -> Path:
    return paths.HOME / "mpi"


def msys2_root() -> Path | None:
    for c in (os.environ.get("MSYS2_ROOT"), r"C:\msys64", r"C:\tools\msys64"):
        if c and (Path(c) / "usr" / "bin" / "bash.exe").is_file():
            return Path(c)
    return None


def unix_missing() -> list[str]:
    """Build tools missing on Linux/macOS."""
    need = {"gfortran": "gfortran", "make": "make", "perl": "perl"}
    miss = [k for k, v in need.items() if not shutil.which(v)]
    if not (shutil.which("mpifort") or shutil.which("mpif90")):
        miss.append("mpifort/mpif90")
    if not (shutil.which("mpiexec") or shutil.which("mpirun")):
        miss.append("mpiexec")
    return miss


INTEL_MAC_HINT = (
    "on an Intel Mac use the conda-forge SWAN, which is built with MPI: conda create -n swan-mpi "
    "-c conda-forge swan, then set SWAN_MPI_EXE and SWAN_MPIEXEC to bin/swan.exe and bin/mpiexec "
    "of that environment (`brew install gcc` would compile for hours there)")


def unix_hint() -> str:
    from .setup import intel_mac
    if intel_mac():
        return INTEL_MAC_HINT
    if sys.platform == "darwin":
        return "brew install gcc open-mpi"
    return ("sudo apt install gfortran make perl openmpi-bin libopenmpi-dev  (Debian/Ubuntu), "
            "or sudo dnf install gcc-gfortran make perl openmpi-devel && module load mpi  (Fedora/RHEL)")


def msys2_env(root: Path) -> dict:
    env = dict(os.environ, MSYSTEM="UCRT64", CHERE_INVOKING="1")
    env["PATH"] = os.pathsep.join([str(root / "ucrt64" / "bin"), str(root / "usr" / "bin"),
                                   env.get("PATH", "")])
    return env


def msys2_bash(root: Path, script: str, log=print) -> int:
    return subprocess.run([str(root / "usr" / "bin" / "bash.exe"), "-lc", script],
                          env=msys2_env(root)).returncode


def msys2_missing(root: Path) -> list[str]:
    r = subprocess.run([str(root / "usr" / "bin" / "bash.exe"), "-lc",
                        "pacman -Q " + " ".join(MSYS2_PACKAGES)],
                       env=msys2_env(root), capture_output=True, text=True)
    have = {ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()}
    return [p for p in MSYS2_PACKAGES if p not in have]


def get_source(swan_from: str | None, log=print) -> Path:
    from .setup import SF_PAGE, SF_URLS, download, is_source_tarball
    if swan_from and swan_from != "conda":
        f = Path(swan_from).expanduser()
        if f.is_file() and is_source_tarball(f):
            return f
    f = paths.HOME / "downloads" / SOURCE
    if f.is_file() and is_source_tarball(f):
        return f
    f.parent.mkdir(parents=True, exist_ok=True)
    for url in SF_URLS:
        try:
            download(url.format(SOURCE), f, log)
            if is_source_tarball(f):
                return f
        except (OSError, RuntimeError) as e:
            log(f"  failed: {e}")
    f.unlink(missing_ok=True)
    raise RuntimeError(f"could not download {SOURCE}: get it from {SF_PAGE} and run "
                       f"`swanagent setup --mpi --swan-from PATH/{SOURCE}`")


def build(tarball: Path, log=print) -> Path:
    script = Path(__file__).resolve().parents[2] / "scripts" / "build_swan.sh"
    if not script.exists():
        raise RuntimeError("scripts/build_swan.sh not found: run setup from a clone of swan-agent")
    dest = mpi_home()
    log(f"building SWAN with MPI from {tarball.name} into {dest} (a few minutes)")
    if sys.platform == "win32":
        root = msys2_root()
        cmd = " ".join(_sh(x) for x in (_msys_path(script), _msys_path(tarball), "mpi", _msys_path(dest)))
        code = msys2_bash(root, f"bash {cmd}", log)
    else:
        code = subprocess.run(["bash", str(script), str(tarball), "mpi", str(dest)]).returncode
    exe = dest / "bin" / "swan.exe"
    if code or not exe.is_file():
        raise RuntimeError(f"build_swan.sh mpi failed (status {code})")
    if sys.platform == "win32":
        _copy_msys_dlls(exe)
    return exe


def _sh(s: str) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


def _msys_path(p: Path) -> str:
    p = Path(p).resolve()
    if sys.platform != "win32":
        return str(p)
    drive, rest = p.drive, p.as_posix()[len(p.drive):]
    return f"/{drive[0].lower()}{rest}" if drive else p.as_posix()


def _copy_msys_dlls(exe: Path) -> None:
    """build_swan.sh copies the UCRT64 DLLs the build loads (ldd); add the usual ones if ldd missed any."""
    root = msys2_root()
    if root is None:
        return
    for name in ("libgfortran-5.dll", "libgcc_s_seh-1.dll", "libquadmath-0.dll",
                 "libwinpthread-1.dll", "libgomp-1.dll"):
        src = root / "ucrt64" / "bin" / name
        if src.is_file() and not (exe.parent / name).exists():
            shutil.copy2(src, exe.parent / name)


def install_msmpi(log=print) -> None:
    from .setup import download
    f = paths.HOME / "downloads" / "msmpisetup.exe"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.is_file():
        download(MSMPI_URL, f, log)
    log(f"running {f.name} -unattend (Microsoft MPI runtime; needs an administrator)")
    r = subprocess.run([str(f), "-unattend", "-force"])
    if r.returncode not in (0, 3010):
        raise RuntimeError(f"{f.name} exited with status {r.returncode} (run it as administrator)")


def setup_mpi(yes, check_only, swan_from, threads, report, ask, log=print) -> None:
    """The MPI step of `swanagent setup --mpi`; reports one 'MPI build' and one 'MPI benchmark' row."""
    from swan_runner import find_mpi_swan_exe, find_mpiexec
    from .setup import FAIL, INFO, MISSING, OK, run_shoaling

    exe = find_mpi_swan_exe()
    if exe is None:
        # tools first
        if sys.platform == "win32":
            root = msys2_root()
            if root is None:
                report("MPI build", MISSING, "needs MSYS2 (https://www.msys2.org, installs to C:\\msys64) "
                       "to compile SWAN with MS-MPI; install it and run `swanagent setup --mpi` again")
                return
            miss = msys2_missing(root)
            if miss and ask(f"Install {' '.join(miss)} with MSYS2's pacman?"):
                msys2_bash(root, "pacman -S --needed --noconfirm " + " ".join(miss), log)
                miss = msys2_missing(root)
            if miss:
                report("MPI build", MISSING, f"MSYS2 packages missing: pacman -S {' '.join(miss)} "
                       "(in an MSYS2 UCRT64 shell)")
                return
            try:
                find_mpiexec()
            except FileNotFoundError:
                if ask("Download and run the Microsoft MPI runtime (msmpisetup.exe, from "
                       "github.com/microsoft/Microsoft-MPI; needs an administrator)?"):
                    try:
                        install_msmpi(log)
                    except (OSError, RuntimeError) as e:
                        report("MPI build", FAIL, str(e))
                        return
        else:
            miss = unix_missing()
            if miss:
                report("MPI build", MISSING, f"missing {', '.join(miss)}: {unix_hint()}")
                return
        if not ask("Download the SWAN source (swan4151.tar.gz, SourceForge) and build SWAN with MPI?"):
            report("MPI build", INFO if check_only else MISSING,
                   "no MPI build of SWAN; `swanagent setup --mpi --yes` builds one")
            return
        try:
            exe = build(get_source(swan_from, log), log)
        except (OSError, RuntimeError) as e:
            report("MPI build", FAIL, str(e))
            return
    try:
        launcher = find_mpiexec()
    except FileNotFoundError as e:
        report("MPI build", FAIL, f"{exe} is built, but {e}")
        return
    report("MPI build", OK, f"{exe} (launcher {launcher})")
    if check_only:
        return
    with tempfile.TemporaryDirectory(prefix="swanagent-mpi-") as wd:
        old = os.environ.get("SWAN_MPI_EXE")
        os.environ["SWAN_MPI_EXE"] = str(exe)
        try:
            st, msg = run_shoaling(Path(wd) / "shoaling", threads, mpi=2)
        finally:
            if old is None:
                os.environ.pop("SWAN_MPI_EXE", None)
            else:
                os.environ["SWAN_MPI_EXE"] = old
    report("MPI benchmark", st, "2 MPI processes, " + msg)
