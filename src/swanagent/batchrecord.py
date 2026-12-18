"""Batch reuse bound to a run record (RUN-01, PR 3 of 3).

`batch.run_batch` asks three questions here, in this order, for every case:

1. `current(req, runner, ...)`: what would this case use now? The request (raw bytes and physics
   digest), every input it names plus the bindings the runner reports for inputs it picks itself
   (provider or cache files), and the solver identity it would run with. Pure reads, no SWAN.
   A runner that cannot report its own picks has no `bindings` attribute: its cases are
   `verifiable: False` and always rerun (the default pipeline, until its hook lands).
2. `prior(rundir, key)`: is the stored attempt intact? The completion marker
   (`batch_done.json`, MARKER_VERSION 3) must name this case, an attempt id and the SHA-256 of
   the exact `run_record.json` bytes, which are read once, hashed and parsed from the same bytes.
   The record must name the same case and attempt, and `outcome.json` must agree on the status.
   Markers v1/v2 (no record) are reported as `legacy_marker` and rerun once to migrate.
3. `runcompat.decide(prior, current)`: may it be reused? A stored `compat` is never trusted.

`publish(...)` writes the record first (`runrecord.write`, atomic) and the marker last, so a
crash in between leaves no reusable success.

Runner protocol (all optional, for injected runners and tests):
  runner.bindings(req_path) -> list of runinputs bindings for inputs the runner selects itself
  runner.solver(threads, mpi) -> RUN-08 solver identity it would dispatch (planned)
  runner(...) may return a status string or {"status", "solver"} with the dispatched identity.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path

from . import runcompat as RC
from . import runinputs as RI
from . import runrecord as RR

MARKER_VERSION = 3
DONE = "batch_done.json"
REQUIRED = ("outcome.json",)
_HEX = RR._HEX


def new_attempt() -> str:
    return "a" + uuid.uuid4().hex


def planned_solver(threads, mpi):
    """RUN-08 identity the default runner would dispatch, without launching SWAN. MPI needs a
    launcher picked at run time, so it is unknown here (None: the decision reruns)."""
    if mpi > 1:
        return None
    from swan_runner import identity as ID
    from .paths import swan_exe
    try:
        exe = swan_exe()
    except FileNotFoundError:
        return None
    omp = str(threads) if threads else os.environ.get("OMP_NUM_THREADS")
    return ID.capture(exe, mpi_requested=mpi, mpi_effective=1, omp_requested=threads, omp_effective=omp)


def current(req, runner, threads, mpi, key: str) -> dict:
    """{"request", "inputs", "solver", "problems", "verifiable"}. Raises ValueError/OSError when
    the request cannot be resolved (e.g. ambiguous input ids): the case must not run or reuse."""
    from . import pipeline as PL
    req = Path(req)
    raw = req.read_bytes()
    spec = PL.load_spec(str(req))
    if not isinstance(spec, dict):
        raise ValueError("request is not a mapping")
    pick = getattr(runner, "bindings", None)
    extra = list(pick(str(req)) or []) if pick else []
    try:
        r = RI.resolve(spec, req.resolve().parent, raw=raw, extra=extra, case_key=key)
    finally:
        for d in {b["scratch"] for b in extra if b.get("scratch")}:
            shutil.rmtree(d, ignore_errors=True)
    mk = getattr(runner, "solver", None)
    solver = mk(threads, mpi) if mk else planned_solver(threads, mpi)
    return {"request": r["request"], "inputs": r["inputs"], "problems": r["problems"],
            "solver": RR.portable_solver(solver) if solver else None, "verifiable": pick is not None}


def prior(rundir, key: str) -> tuple[dict | None, list, dict | None, str]:
    """(record or legacy marker, problems, marker, human reason). Problems empty = intact."""
    rundir = Path(rundir)
    bad = lambda why: (None, [{"code": "record_corrupt", "field": "", "detail": why}], None, why)  # noqa: E731
    if not rundir.exists():
        return None, [{"code": "record_corrupt", "field": "", "detail": "new"}], None, "new"
    try:
        m = json.loads((rundir / DONE).read_bytes(), parse_constant=RR._no_constant)
    except FileNotFoundError:
        return bad("no completion record (never finished or stopped mid-run)")
    except (OSError, ValueError, RecursionError):
        return bad("completion record unreadable (truncated?)")
    if not isinstance(m, dict):
        return bad("completion record is not an object")
    v = m.get("marker_version")
    if type(v) is not int or v != MARKER_VERSION:       # R01C-07: 3.0 / true are not version 3
        if v in (1, 2) or "fingerprint" in m or v is None:
            return m, RR.validate(m) or [{"code": "legacy_marker", "field": "", "detail": "legacy"}], m, \
                "completion record from before v0.3 has no run record (legacy marker): rerun once to migrate"
        return bad("completion record has an unknown version")
    att, sha, st, outs = m.get("attempt"), m.get("run_record_sha256"), m.get("status"), m.get("outputs")
    if m.get("case") != key or not isinstance(att, str) or not (isinstance(sha, str) and _HEX.fullmatch(sha)):
        return bad("completion record does not name this case, an attempt and a run record digest")
    if st not in RR.STATUSES:
        return bad("completion record has no valid status")
    if not (isinstance(outs, list) and outs and all(isinstance(f, str) and RR._rel_ok(f) for f in outs)):
        return bad("completion record outputs are not a list of safe relative paths")
    if len({f.lower() for f in outs}) != len(outs):
        return bad("completion record lists an output twice")
    try:
        raw = (rundir / RR.NAME).read_bytes()
    except OSError:
        return bad("run_record.json missing or unreadable")
    if hashlib.sha256(raw).hexdigest() != sha:
        return bad("run_record.json does not match its completion record")
    try:
        rec = json.loads(raw, parse_constant=RR._no_constant)
    except (ValueError, RecursionError):
        return bad("run_record.json unreadable")
    problems = RR.validate(rec)
    if problems:
        return rec, problems, m, "run record invalid: " + problems[0]["code"]
    if rec["case"]["key"] != key or rec["case"]["attempt"] != att:
        return bad("run record belongs to another case or attempt")
    if (rec.get("completion") or {}).get("status") != st:
        return bad("run record and completion record disagree on the status")
    for f in [*outs, *REQUIRED]:
        if not (rundir / f).is_file():
            return bad(f"output {f} missing")
    try:
        oc = json.loads((rundir / "outcome.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return bad("outcome.json unreadable")
    if not isinstance(oc, dict) or oc.get("status") != st:
        return bad(f"outcome.json status differs from the record ({st})")
    return rec, [], m, f"previous {st}"


def decide(rundir, key, cur, accept, force) -> tuple[bool, str, dict, dict | None]:
    """(reuse?, human reason, compat, validated marker). Never reuses an unverifiable case."""
    rec, problems, m, why = prior(rundir, key)
    compat = RC.decide(rec, cur, prior_problems=problems, accept=accept, force=force)
    if problems:
        return False, why, compat, None
    if not cur.get("verifiable"):
        return False, "runner does not report the inputs it selects itself; cannot verify reuse", compat, m
    if compat["decision"] == "reuse":
        return True, f"unchanged {m['status']}", compat, m
    return False, _human(compat["reasons"], m, cur), compat, m


def check_consumed(rundir, cur) -> None:
    """R01C-01: the planned bytes must be the bytes the run was given. Every generated input
    names its consumed copy (`generated/<path in the run folder>`); hash that copy now and
    compare. Raises RuntimeError (bounded text) on a missing or different copy, so no reusable
    record pairs a plan with a run that used something else."""
    rundir = Path(rundir)
    for e in cur["inputs"]:
        loc = e.get("locator") or ""
        if e.get("origin") != "generated" or not loc.startswith("generated/"):
            continue
        f = rundir / loc[len("generated/"):]
        try:
            got = RI.hash_file(f)[0]
        except OSError:
            raise RuntimeError(f"consumed copy of {e['id'][:120]} missing or unreadable; result not "
                               "recorded as reusable") from None
        if got != e.get("sha256"):
            raise RuntimeError(f"SWAN was given {e['id'][:120]} with other bytes than planned "
                               f"({got[:12]} vs {str(e.get('sha256'))[:12]}); result not recorded as reusable")


def _human(reasons, m, cur) -> str:
    """One log line for the first blocker (all codes stay in the ledger)."""
    r = next(x for x in reasons if not x["code"].startswith("info_"))
    code = r["code"]
    if code == "status_fail":
        return f"previous status {m.get('status')}"
    if code == "forced":
        return "--redo"
    if code == "physics_changed":
        return "request file changed"
    if code.startswith("input_"):
        names = {e.get("id"): Path(str(e.get("locator") or "")).name for e in cur["inputs"] if isinstance(e, dict)}
        hit = [names.get(x["field"][7:]) or x["field"][7:] for x in reasons if x["code"] == code][:3]
        what = {"input_changed": "data file changed", "input_missing": "data file missing",
                "input_unresolved": "data file cannot be verified"}[code]
        return f"{what}: " + ", ".join(hit)
    return f"{code}: {r['field']} ({r['detail'][:120]})"


def publish(rundir, key, attempt, cur, compat, status, solver, minutes, req) -> str:
    """Write run_record.json (atomic), then the v3 marker last. Returns the record SHA-256."""
    from . import __version__
    rundir = Path(rundir)
    rec = {"schema": RR.SCHEMA, "producer": {"version": __version__, "commit": None},
           "case": {"key": key, "attempt": attempt, "parent": None, "state": "complete"},
           "request": cur["request"], "inputs": cur["inputs"],
           "solver": RR.portable_solver(solver) if solver else None,
           "compat": compat, "outputs": None,
           "evidence": {"provenance": None, "provider_history": None, "quality": None},
           "completion": {"status": status, "codes": [], "text": ""}}
    sha = RR.write(rundir, rec)
    if hashlib.sha256((rundir / RR.NAME).read_bytes()).hexdigest() != sha:
        raise RuntimeError("run_record.json changed while it was published")
    marker = {"marker_version": MARKER_VERSION, "case": key, "attempt": attempt, "run_record_sha256": sha,
              "status": status, "minutes": minutes, "request": str(Path(req).resolve()),
              "outputs": list(REQUIRED), "swanagent_version": __version__,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    write_marker(rundir, marker)
    return sha


def write_marker(rundir, data: dict) -> None:
    """Atomic: writer-owned temp file, fsync, replace."""
    import tempfile
    rundir = Path(rundir)
    fd, tmp = tempfile.mkstemp(prefix=f".{DONE}.", suffix=".tmp", dir=rundir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, rundir / DONE)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
