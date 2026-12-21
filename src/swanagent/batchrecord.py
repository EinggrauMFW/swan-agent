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
import posixpath
import shutil
import stat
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
# RUN-07 output inventory: run_record.outputs = {"schema", "files": [{path, role, size, sha256}],
# "complete": true}, sorted by path. Role by rule: outcome.json and SWAN result files are
# required (checked before reuse), hotfiles are restart (recorded only), the rest optional.
OUT_SCHEMA = "swanagent.outputs/1"
OUT_ROLES = ("required", "optional", "restart")
RESULT_SUFFIXES = (".tab", ".mat", ".nc", ".spc", ".sp1", ".sp2", ".blk", ".csv")


def _role(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1].lower()
    if rel in REQUIRED or name.endswith(RESULT_SUFFIXES):
        return "required"
    if ".hot" in name or name.startswith("hotfile"):
        return "restart"
    return "optional"


PRODUCED = "swanagent.produced/1"
OUT_SCHEMA_PRODUCER = "swanagent.outputs/3"     # R07-01C: inventory checked against producer evidence
OUT_SCHEMA_FALLBACK = "swanagent.outputs/2"     # 8038fb3 only: a late scan could stand in for solver evidence


def out_rel(name) -> str:
    """A declared output name as the case-relative key evidence uses."""
    return posixpath.normpath(str(name).replace("\\", "/"))


def produced(rundir, names) -> dict:
    """R07-01B producer evidence: size and SHA-256 of each named case-relative file that is a
    plain regular file now. The producer calls this while it still owns its results; anything
    absent, unsafe or unreadable is left out (publication then refuses the case)."""
    rundir = Path(rundir)
    files = {}
    for f in names:
        rel = out_rel(f)
        if not (RR._rel_ok(rel) and _contained(rundir, rel)):
            continue
        try:
            st = os.lstat(rundir / rel)
            if not stat.S_ISREG(st.st_mode):
                continue
            sha, n = RI.hash_file(rundir / rel)
        except (OSError, RI.Unstable):
            continue
        files[rel] = {"size": n, "sha256": sha}
    return {"schema": PRODUCED, "files": files}


def _check_produced(rundir, inv, ev, inputs) -> None:
    """Every required file must be exactly what the producer reported, and every declared
    table must hold a data row. Raises RuntimeError (the case is not published)."""
    tail = "; result not recorded as reusable"
    files = ev.get("files") if isinstance(ev, dict) and ev.get("schema") == PRODUCED else None
    late = ev.get("late", {}) if isinstance(files, dict) else None
    if not (isinstance(files, dict) and isinstance(late, dict)):
        raise RuntimeError(f"the run returned no producer evidence for its outputs{tail}")
    declared = set(expected_outputs(rundir, inputs) or ())
    for e in inv["files"]:
        if e["role"] != "required":
            continue
        if e["path"] in files and files[e["path"]] is None:
            raise RuntimeError(f"output_missing at capture: {e['path'][:120]} was not a plain file "
                               f"when its SWAN run ended{tail}")
        # R07-01C: a file the deck names needs the solver-time capture; late evidence is only
        # for files written after it (outcome.json, results files)
        p = files.get(e["path"]) if e["path"] in declared else files.get(e["path"], late.get(e["path"]))
        if not (isinstance(p, dict) and type(p.get("size")) is int and isinstance(p.get("sha256"), str)):
            raise RuntimeError(f"producer evidence does not cover {e['path'][:120]}{tail}")
        if (p["size"], p["sha256"]) != (e["size"], e["sha256"]):
            raise RuntimeError(f"output_changed before publication: {e['path'][:120]} is not what "
                               f"the run produced{tail}")
    for f in expected_outputs(rundir, inputs, ("TAB",)) or ():
        if not any(ln.strip() and not ln.lstrip().startswith(b"%")
                   for ln in (Path(rundir) / f).read_bytes().splitlines()):
            raise RuntimeError(f"output_unreadable before publication: table {f[:120]} has no data rows{tail}")


def expected_outputs(rundir, inputs, cmds=None) -> list | None:
    """R07-01: the result files the run's planned decks name (TABLE / BLOCK / SPECOUT / NESTOUT
    with a file), as case-relative paths, read from the staged deck copies after checking each
    holds its planned bytes. None when the plan has no generated deck (a custom runner: then only
    outcome.json and the suffix rule apply). Raises ValueError when a deck cannot be trusted."""
    import swan_runner as SR
    rundir = Path(rundir)
    decks = [e for e in (inputs or []) if isinstance(e, dict) and e.get("role") == "deck"
             and str(e.get("locator") or "").startswith("generated/")]
    if not decks:
        return None
    out = set()
    for e in decks:
        rel = e["locator"][len("generated/"):]
        if not _contained(rundir, rel):
            raise ValueError(f"deck {rel[:120]} is not a plain file in the case folder")
        try:
            raw = (rundir / rel).read_bytes()
        except OSError as x:
            raise ValueError(f"deck {rel[:120]} unreadable ({type(x).__name__})") from None
        if hashlib.sha256(raw).hexdigest() != e.get("sha256"):
            raise ValueError(f"deck {rel[:120]} is not the planned deck")
        base = posixpath.dirname(rel)
        text = raw.decode("utf-8", "replace")
        for f in (SR.declared_outputs(text, cmds) if cmds else SR.declared_outputs(text)):
            p = posixpath.normpath(posixpath.join(base, out_rel(f)))
            if not RR._rel_ok(p):
                raise ValueError(f"deck {rel[:120]} names an output outside the case folder")
            out.add(p)
    return sorted(out)


def inventory(rundir, expected=None) -> dict:
    """Every regular file the run left in its folder (not the record, marker, temp files or
    symlinks), hashed now, right after the run. ``expected`` (from the decks) are required
    whatever their suffix. Raises RuntimeError if outcome.json or an expected file is missing."""
    rundir = Path(rundir)
    expected = set(expected or ())
    files = []
    for p in rundir.rglob("*"):
        rel = p.relative_to(rundir).as_posix()
        if rel in (DONE, RR.NAME) or (p.name.startswith(".") and p.name.endswith(".tmp")):
            continue
        if p.is_symlink() or not p.is_file():
            continue
        sha, n = RI.hash_file(p)
        role = "required" if rel in expected else _role(rel)
        files.append({"path": rel, "role": role, "size": n, "sha256": sha})
    files.sort(key=lambda e: e["path"])
    have = {e["path"] for e in files}
    for f in [*REQUIRED, *sorted(expected)]:
        if f not in have:
            raise RuntimeError(f"output {f[:120]} missing or not a regular file; result not recorded as reusable")
    return {"schema": OUT_SCHEMA, "files": files, "complete": True}


def _contained(rundir: Path, rel: str) -> bool:
    """Safe relative path whose every existing component is a plain directory or file in the
    case folder (no symlink, no escape). Uses lstat only: nothing is opened."""
    if not RR._rel_ok(rel):
        return False
    p = rundir
    for part in rel.split("/"):
        p = p / part
        try:
            if stat.S_ISLNK(os.lstat(p).st_mode):
                return False
        except FileNotFoundError:
            return True                       # missing: reported as output_missing
        except OSError:
            return True                       # reported as output_unreadable
    return True


def check_outputs(rundir, inv, marker_outputs, inputs=None) -> list:
    """Problems with the recorded inventory against the folder now (empty = intact)."""
    rundir = Path(rundir)
    P = lambda c, f, d: {"code": c, "field": f, "detail": d}  # noqa: E731
    if inv is None:
        return [P("outputs_unrecorded", "outputs", "run record written before output inventories")]
    files = inv.get("files") if isinstance(inv, dict) else None
    if not (isinstance(inv, dict) and set(inv) == {"schema", "files", "complete"}
            and inv["schema"] in (OUT_SCHEMA, OUT_SCHEMA_FALLBACK, OUT_SCHEMA_PRODUCER) and inv["complete"] is True
            and isinstance(files, list)):
        return [P("outputs_corrupt", "outputs", "not a complete swanagent.outputs/1 inventory")]
    for i, e in enumerate(files):
        if not (isinstance(e, dict) and set(e) == {"path", "role", "size", "sha256"}
                and isinstance(e["path"], str) and e["path"] and e["role"] in OUT_ROLES
                and type(e["size"]) is int and e["size"] >= 0
                and isinstance(e["sha256"], str) and _HEX.fullmatch(e["sha256"])):
            return [P("outputs_corrupt", f"outputs.files[{i}]", "malformed inventory entry")]
    paths = [e["path"] for e in files]
    if paths != sorted(paths) or len({x.lower() for x in paths}) != len(paths):
        return [P("outputs_corrupt", "outputs.files", "inventory not sorted or lists a path twice")]
    unsafe = [P("output_unsafe_path", f"outputs.files[{i}].path", "absolute, outside the case or a symlink")
              for i, e in enumerate(files) if not _contained(rundir, e["path"])]
    if unsafe:
        return unsafe
    required = [e["path"] for e in files if e["role"] == "required"]
    if "outcome.json" not in required or marker_outputs != required:
        return [P("outputs_corrupt", "outputs", "completion record and inventory disagree on required outputs")]
    try:                                             # R07-01: inventory covers every declared output
        expected = expected_outputs(rundir, inputs)
    except ValueError as x:
        return [P("outputs_corrupt", "outputs", f"declared outputs cannot be established: {x}")]
    lost = [f for f in expected or () if f not in required]
    if lost:
        return [P("outputs_corrupt", "outputs", f"inventory does not cover declared output {lost[0][:120]}")]
    if expected is not None and inv["schema"] != OUT_SCHEMA_PRODUCER:      # R07-01B
        return [P("outputs_unverified", "outputs.schema",
                  "inventory was not checked against what the run produced (written before R07-01C)")]
    out = []
    for i, e in enumerate(files):
        if e["role"] != "required":
            continue
        f, p = f"outputs.files[{i}].path", rundir / e["path"]
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            out.append(P("output_missing", f, "required output missing"))
            continue
        except OSError as x:
            out.append(P("output_unreadable", f, type(x).__name__))
            continue
        if not stat.S_ISREG(st.st_mode):
            out.append(P("output_unreadable", f, "not a regular file"))
        elif st.st_size != e["size"]:
            out.append(P("output_changed", f, "size differs"))
        else:
            try:
                sha = RI.hash_file(p)[0]
            except (OSError, RI.Unstable) as x:
                out.append(P("output_unreadable", f, type(x).__name__))
                continue
            if sha != e["sha256"]:
                out.append(P("output_changed", f, "SHA-256 differs"))
    return out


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


def _untrusted(rundir: Path, oc: dict) -> str | None:
    """The first run of a stored outcome (main, nests, spin-up) whose runner result was not ok."""
    todo = [oc]
    try:
        todo.append(json.loads((rundir / "spinup" / "outcome.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        pass                                  # no spin-up in this case
    while todo:
        o = todo.pop(0)
        if not isinstance(o, dict):
            continue
        run = o.get("run")
        if isinstance(run, dict) and run.get("ok") is False:
            return str(o.get("name"))[:120]
        todo += o.get("nests") if isinstance(o.get("nests"), list) else []
    return None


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
    out_problems = check_outputs(rundir, rec.get("outputs"), outs,                      # RUN-07
                                 rec.get("inputs") if st in RC.ACCEPT else None)
    if out_problems:
        p = out_problems[0]
        return rec, out_problems, m, f"{p['code']}: {p['field']} ({p['detail']})"
    try:
        oc = json.loads((rundir / "outcome.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return bad("outcome.json unreadable")
    if not isinstance(oc, dict) or oc.get("status") != st:
        return bad(f"outcome.json status differs from the record ({st})")
    if st in RC.ACCEPT and (where := _untrusted(rundir, oc)):
        # v0.3.0 and earlier could record PASS for a run its own runner had rejected
        why = f"previous {st} is not trusted: the runner recorded an error in {where}"
        return rec, [{"code": "status_fail", "field": "", "detail": why}], m, why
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


def publish(rundir, key, attempt, cur, compat, status, solver, minutes, req, produced=None) -> str:
    """Write run_record.json (atomic), then the v3 marker last. Returns the record SHA-256."""
    from . import __version__
    rundir = Path(rundir)
    try:                     # a FAIL is never reused, so its declared outputs need not exist
        expected = expected_outputs(rundir, cur["inputs"]) if status in RC.ACCEPT else None
    except ValueError as x:
        raise RuntimeError(f"{x}; result not recorded as reusable") from None
    inv = inventory(rundir, expected)
    if expected is not None:             # R07-01B: a planned deck = the producer must vouch for it
        _check_produced(rundir, inv, produced, cur["inputs"])
        inv["schema"] = OUT_SCHEMA_PRODUCER
    rec = {"schema": RR.SCHEMA, "producer": {"version": __version__, "commit": None},
           "case": {"key": key, "attempt": attempt, "parent": None, "state": "complete"},
           "request": cur["request"], "inputs": cur["inputs"],
           "solver": RR.portable_solver(solver) if solver else None,
           "compat": compat, "outputs": inv,
           "evidence": {"provenance": None, "provider_history": None, "quality": None},
           "completion": {"status": status, "codes": [], "text": ""}}
    sha = RR.write(rundir, rec)
    if hashlib.sha256((rundir / RR.NAME).read_bytes()).hexdigest() != sha:
        raise RuntimeError("run_record.json changed while it was published")
    required = [e["path"] for e in inv["files"] if e["role"] == "required"]
    lost = check_outputs(rundir, inv, required, cur["inputs"] if expected is not None else None)  # R07-01: again, before the marker
    if lost:
        raise RuntimeError(f"{lost[0]['code']} before publication ({lost[0]['detail']}); "
                           "result not recorded as reusable")
    marker = {"marker_version": MARKER_VERSION, "case": key, "attempt": attempt, "run_record_sha256": sha,
              "status": status, "minutes": minutes, "request": str(Path(req).resolve()),
              "outputs": required,
              "swanagent_version": __version__,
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
