"""Solver identity (RUN-08): which SWAN binary actually ran, and how.

``capture`` records the executable's SHA-256 (content, never size or mtime), the version SWAN
printed, the requested and effective MPI processes / OpenMP threads, any fallback, the build
kind and the MPI launcher. ``compare`` decides whether a result made under one identity may
be reused under another (POLICY below); unknown evidence always means rerun.

Comparison fields (POLICY swan_runner.solver_compat/1):
  exe.sha256, launcher.sha256, mode.effective      -> differ: rerun
  exe.sha256 missing / schema unknown / no record  -> rerun (solver_unknown / schema_unknown)
  exe.locator, platform, python, version, requested -> informational only (reasons info_*)
"""
from __future__ import annotations

import hashlib
import platform as _platform
import sys
from pathlib import Path

SCHEMA = "swan_runner.solver_identity/1"
POLICY = "swan_runner.solver_compat/1"
_CHUNK = 1 << 20


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(_CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def _file(p) -> dict:
    p = Path(p)
    try:
        return {"locator": str(p), "sha256": sha256_file(p), "bytes": p.stat().st_size, "state": "present"}
    except OSError:
        return {"locator": str(p), "sha256": None, "bytes": None, "state": "missing"}


def capture(exe, *, mpi_requested, mpi_effective, omp_requested=None, omp_effective=None,
            fallback_reason=None, launcher=None, launcher_flavour=None, build=None,
            version=None, version_source=None) -> dict:
    """``omp_effective`` is the OMP_NUM_THREADS SWAN saw, or None (runtime default, unknown)."""
    return {
        "schema": SCHEMA,
        "exe": _file(exe),
        "version": {"reported": version, "source": version_source if version else "unknown"},
        "build": build,
        "mode": {"requested": {"mpi": mpi_requested, "omp_threads": omp_requested},
                 "effective": {"mpi": mpi_effective, "omp_threads": omp_effective},
                 "fallback_reason": fallback_reason},
        "launcher": None if launcher is None else dict(_file(launcher), flavour=launcher_flavour),
        "platform": f"{_platform.system().lower()}-{_platform.machine().lower()}",
        "python": "%d.%d" % sys.version_info[:2],
    }


def compare(old: dict | None, new: dict | None) -> dict:
    """May a result made with ``old`` be reused with ``new``? -> {policy, decision, reasons}."""
    def out(decision, reasons):
        return {"policy": POLICY, "decision": decision, "reasons": reasons}

    for side in (old, new):
        if not side:
            return out("rerun", [{"code": "solver_unknown", "field": "record", "detail": "no solver identity"}])
        if side.get("schema") != SCHEMA:
            return out("rerun", [{"code": "schema_unknown", "field": "schema", "detail": str(side.get("schema"))}])
    if not old["exe"]["sha256"] or not new["exe"]["sha256"]:
        return out("rerun", [{"code": "solver_unknown", "field": "exe.sha256", "detail": "executable not hashed"}])
    rerun, info = [], []
    if old["exe"]["sha256"] != new["exe"]["sha256"]:
        rerun.append({"code": "solver_changed", "field": "exe.sha256",
                      "detail": f"{old['exe']['sha256'][:12]} -> {new['exe']['sha256'][:12]}"})
    lo, ln = old.get("launcher"), new.get("launcher")
    if (lo or {}).get("sha256") != (ln or {}).get("sha256"):
        rerun.append({"code": "launcher_changed", "field": "launcher.sha256", "detail": "MPI launcher differs"})
    if old["mode"]["effective"] != new["mode"]["effective"]:
        rerun.append({"code": "mode_changed", "field": "mode.effective",
                      "detail": f"{old['mode']['effective']} -> {new['mode']['effective']}"})
    if old["exe"]["locator"] != new["exe"]["locator"]:
        info.append({"code": "info_exe_locator", "field": "exe.locator", "detail": "same bytes, other path"})
    for k in ("platform", "python", "version"):
        if old.get(k) != new.get(k):
            info.append({"code": f"info_{k}", "field": k, "detail": "informational"})
    if old["mode"]["requested"] != new["mode"]["requested"]:
        info.append({"code": "info_requested", "field": "mode.requested", "detail": "effective mode equal"})
    return out("rerun" if rerun else "reuse", rerun + info)
