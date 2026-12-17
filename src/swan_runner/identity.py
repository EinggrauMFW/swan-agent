"""Solver identity (RUN-08): which SWAN binary actually ran, and how.

``capture`` records the executable's SHA-256 (content, never size or mtime), the version SWAN
printed, the requested and effective MPI processes / OpenMP threads, any fallback, the build
kind and the MPI launcher. ``compare`` decides whether a result made under one identity may
be reused under another (POLICY below); unknown evidence always means rerun.

Policy swan_runner.solver_compat/2. Each record is validated on its own first; any missing,
malformed or unstable critical evidence means rerun, with a reason naming side and field:
  record / schema                          -> solver_unknown / schema_unknown
  exe.sha256 not 64 hex, state not present -> solver_unknown
  exe or launcher hash changed during run  -> solver_unstable / launcher_unstable
  mode.effective.mpi not an integer >= 1   -> mode_unknown
  mode.effective.omp_threads unknown (null, runtime default), or not a positive int / ASCII
    decimal string (<= MAX_RAW chars, ASCII whitespace stripped) in 1..MAX_COUNT
                                           -> threads_unknown (unknown on both sides is still
                                              not evidence of equal threading)
  MPI > 1 without a hashed launcher        -> launcher_unknown
Then, for fields valid on both sides: exe digest, launcher digest, effective mode differ
-> solver_changed / launcher_changed / mode_changed (rerun). Path, platform, Python,
version label and requested-only differences are informational (info_*).
Two point-in-time hashes (before launch, after exit) cannot see a swap restored in between.
"""
from __future__ import annotations

import hashlib
import platform as _platform
import sys
from pathlib import Path

SCHEMA = "swan_runner.solver_identity/1"
POLICY = "swan_runner.solver_compat/2"
_CHUNK = 1 << 20


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(_CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def _file(p, before: str | None = None) -> dict:
    """Digest of ``p`` now; with ``before`` (the pre-launch digest) ``sha256`` is what ran and
    ``sha256_after`` what is there at the end (None if gone or unreadable)."""
    p = Path(p)
    try:
        now = {"sha256": sha256_file(p), "bytes": p.stat().st_size, "state": "present"}
    except OSError:
        now = {"sha256": None, "bytes": None, "state": "missing"}
    if before is None:
        return {"locator": str(p), **now}
    return {"locator": str(p), "sha256": before, "bytes": now["bytes"], "state": "present",
            "sha256_after": now["sha256"]}


def capture(exe, *, mpi_requested, mpi_effective, omp_requested=None, omp_effective=None,
            fallback_reason=None, launcher=None, launcher_flavour=None, build=None,
            version=None, version_source=None, exe_sha256=None, launcher_sha256=None) -> dict:
    """``omp_effective`` is the OMP_NUM_THREADS SWAN saw, or None (runtime default, unknown).
    ``exe_sha256`` / ``launcher_sha256``: digests taken just before launch (run_swan)."""
    return {
        "schema": SCHEMA,
        "exe": _file(exe, exe_sha256),
        "version": {"reported": version, "source": version_source if version else "unknown"},
        "build": build,
        "mode": {"requested": {"mpi": mpi_requested, "omp_threads": omp_requested},
                 "effective": {"mpi": mpi_effective, "omp_threads": omp_effective},
                 "fallback_reason": fallback_reason},
        "launcher": None if launcher is None else dict(_file(launcher, launcher_sha256),
                                                       flavour=launcher_flavour),
        "platform": f"{_platform.system().lower()}-{_platform.machine().lower()}",
        "python": "%d.%d" % sys.version_info[:2],
    }


_HEX = set("0123456789abcdef")


def _digest_ok(d) -> bool:
    return isinstance(d, str) and len(d) == 64 and set(d) <= _HEX


def _posint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


MAX_COUNT = 2**31 - 1   # storage-policy bound on a saved MPI or thread count (not a SWAN limit)
MAX_RAW = 32            # longest saved thread string looked at; longer is invalid unparsed
_DIGITS = frozenset("0123456789")
_ASCII_WS = " \t\r\n\f\v"


def _threads_ok(v) -> bool:
    """Positive int (not bool) or ASCII-decimal string, 1..MAX_COUNT; anything else invalid."""
    if _posint(v):
        return v <= MAX_COUNT
    if not isinstance(v, str) or len(v) > MAX_RAW:
        return False
    t = v.strip(_ASCII_WS)
    return bool(t) and set(t) <= _DIGITS and 1 <= int(t) <= MAX_COUNT   # t <= 32 ASCII digits


def _show(v) -> str:
    """Bounded description of a saved value: never echoes a malformed or huge one."""
    if (_posint(v) and v <= MAX_COUNT) or (isinstance(v, str) and _threads_ok(v)):
        return repr(v)
    if v is None:
        return "null"
    return f"invalid {type(v).__name__}" + (f" ({len(v)} chars)" if isinstance(v, str) else "")


def _mode_text(eff) -> str:
    if not isinstance(eff, dict):
        return "missing"
    return f"mpi {_show(eff.get('mpi'))}, threads {_show(eff.get('omp_threads'))}"


def _file_problems(f, name, side, unknown, unstable) -> list:
    if not isinstance(f, dict):
        return [{"code": unknown, "field": name, "side": side, "detail": "missing or not an object"}]
    if f.get("state") != "present" or not _digest_ok(f.get("sha256")):
        return [{"code": unknown, "field": f"{name}.sha256", "side": side,
                 "detail": f"state {f.get('state')!r}, no valid SHA-256"}]
    if "sha256_after" in f and f["sha256_after"] != f["sha256"]:
        return [{"code": unstable, "field": f"{name}.sha256_after", "side": side,
                 "detail": "changed or gone between launch and exit"}]
    return []


def validate(rec, side: str = "") -> list:
    """Problems that make ``rec`` unusable as reuse evidence (empty list = usable)."""
    if not isinstance(rec, dict):
        return [{"code": "solver_unknown", "field": "record", "side": side, "detail": "no solver identity"}]
    if rec.get("schema") != SCHEMA:
        return [{"code": "schema_unknown", "field": "schema", "side": side, "detail": str(rec.get("schema"))}]
    out = _file_problems(rec.get("exe"), "exe", side, "solver_unknown", "solver_unstable")
    mode = rec.get("mode")
    eff = mode.get("effective") if isinstance(mode, dict) else None
    if not isinstance(eff, dict) or not _posint(eff.get("mpi")) or eff["mpi"] > MAX_COUNT:
        out.append({"code": "mode_unknown", "field": "mode.effective.mpi", "side": side,
                    "detail": "effective MPI processes not a positive integer"})
        return out
    if not _threads_ok(eff.get("omp_threads")):
        out.append({"code": "threads_unknown", "field": "mode.effective.omp_threads", "side": side,
                    "detail": f"{_show(eff.get('omp_threads'))} (need 1..{MAX_COUNT}; an unknown "
                              "runtime default is not evidence)"})
    if eff["mpi"] > 1:
        out += _file_problems(rec.get("launcher"), "launcher", side, "launcher_unknown", "launcher_unstable")
    return out


def _get(rec, *path):
    for k in path:
        rec = rec.get(k) if isinstance(rec, dict) else None
    return rec


def compare(old, new) -> dict:
    """May a result made with ``old`` be reused with ``new``? -> {policy, decision, reasons}.
    Pure: inputs are not changed. Any problem from ``validate`` on either side means rerun."""
    bad = validate(old, "old") + validate(new, "new")
    bad_fields = {(r["field"].split(".")[0]) for r in bad}
    rerun, info = [], []
    if isinstance(old, dict) and isinstance(new, dict) and "record" not in bad_fields and "schema" not in bad_fields:
        if "exe" not in bad_fields and _get(old, "exe", "sha256") != _get(new, "exe", "sha256"):
            rerun.append({"code": "solver_changed", "field": "exe.sha256", "side": "both",
                          "detail": f"{str(_get(old, 'exe', 'sha256'))[:12]} -> {str(_get(new, 'exe', 'sha256'))[:12]}"})
        if "launcher" not in bad_fields and _get(old, "launcher", "sha256") != _get(new, "launcher", "sha256"):
            rerun.append({"code": "launcher_changed", "field": "launcher.sha256", "side": "both",
                          "detail": "MPI launcher differs"})
        eo, en = _get(old, "mode", "effective"), _get(new, "mode", "effective")
        if eo != en:
            rerun.append({"code": "mode_changed", "field": "mode.effective", "side": "both",
                          "detail": f"{_mode_text(eo)} -> {_mode_text(en)}"})
        if _get(old, "exe", "locator") != _get(new, "exe", "locator"):
            info.append({"code": "info_exe_locator", "field": "exe.locator", "side": "both", "detail": "other path"})
        for k in ("platform", "python", "version"):
            if old.get(k) != new.get(k):
                info.append({"code": f"info_{k}", "field": k, "side": "both", "detail": "informational"})
        if _get(old, "mode", "requested") != _get(new, "mode", "requested"):
            info.append({"code": "info_requested", "field": "mode.requested", "side": "both",
                         "detail": "requested settings differ"})
    reasons = bad + rerun + info
    return {"policy": POLICY, "decision": "rerun" if bad or rerun else "reuse", "reasons": reasons}
