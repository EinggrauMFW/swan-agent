"""Locate the SWAN executable, the benchmark data and the cache folder.

Environment variables:
  SWAN_EXE         SWAN executable to run (else swan.exe / swan on PATH, else
                   $SWANAGENT_HOME/bin/swan.exe as installed by scripts/build_swan.sh, else
                   the Windows installer's %LOCALAPPDATA%\\Programs\\swan or %ProgramFiles%\\swan)
  SWAN_REPO        folder with the SWAN test-case tarballs (refrac.tar.gz, shoal.tar.gz, ...)
                   used by the benchmarks; not shipped with this package
  SWANAGENT_HOME   default ~/.local/share/swanagent
  SWANAGENT_CACHE  default ~/.cache/swanagent (unpacked benchmark references)
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

SPEC_DIR = Path(__file__).resolve().parent.parent / "swangen" / "specs"
HOME = Path(os.environ.get("SWANAGENT_HOME", Path.home() / ".local" / "share" / "swanagent"))
CACHE = Path(os.environ.get("SWANAGENT_CACHE", Path.home() / ".cache" / "swanagent"))


def swan_repo() -> Path:
    env = os.environ.get("SWAN_REPO")
    if not env:
        raise FileNotFoundError(
            "set SWAN_REPO to the folder holding the SWAN test-case tarballs "
            "(refrac.tar.gz, shoal.tar.gz, slancur.tar.gz, ring.tar.gz, haringvliet.tar.gz, f32harin.tar.gz)")
    return Path(env)


def swan_exe() -> Path:
    """Return a runnable SWAN executable."""
    env = os.environ.get("SWAN_EXE")
    if env:
        if Path(env).is_file() and os.access(env, os.X_OK):
            return Path(env)
        raise FileNotFoundError(f"SWAN_EXE={env} is not an executable file")
    hit = shutil.which("swan.exe") or shutil.which("swan")
    if hit:
        return Path(hit)
    local = HOME / "bin" / "swan.exe"
    # the SWAN Windows installer's default folders (it adds them to PATH, but only for new shells)
    for d in (local.parent, Path(os.environ.get("LOCALAPPDATA", "~")) / "Programs" / "swan",
              Path(os.environ.get("ProgramFiles", "~")) / "swan"):
        if (d / "swan.exe").is_file() and os.access(d / "swan.exe", os.X_OK):
            return d / "swan.exe"
    raise FileNotFoundError(
        "no SWAN executable: build one with scripts/build_swan.sh (installs to "
        f"{local}), put swan.exe on PATH, or set SWAN_EXE")
