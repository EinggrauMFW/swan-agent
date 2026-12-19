"""Run record: one JSON file per case attempt, `<rundir>/run_record.json` (RUN-01, PR 1 of 3).

This module only defines the record, checks it and reads/writes it. Filling it from a run
(content hashing, dependency tracing) and deciding reuse are RUN-01 PR 2; wiring it into
`batch.py` is PR 3. The contract is PROVISIONAL until reviewed by the RUN-03/04 consumers.

The record is distinct from a bundle archive's `manifest.json` (RUN-04 may embed it by path
and SHA-256) and from `batch_done.json` (the completion pointer, which will carry
`run_record_sha256`). The `solver` section is a `swan_runner.solver_identity/1` record passed
through `portable_solver()`: a copy with only the exe and launcher display locators replaced
by tokens (`<SWAN_HOME>/bin/<name>`, `<MPI>/<name>`); digests, mode, stability evidence and
schema are kept. Its reuse policy stays owned by `swan_runner.identity`.

Storage is not reuse. `validate()` checks structure only, so an honest attempt (unknown
thread count, failed run, solver replaced during the run, no solver dispatched yet) can be
stored. `reuse_gaps()` lists the RUN-08 reasons the solver evidence is not reuse-grade.
`solver` may be null only when the case is planned or running, or failed before launch.

References. `inputs[].locator`: a record-relative path or a provider id
(`provider:<name>/<id>`). `evidence.*`: null or a record-relative path. Relative paths use
`/` only, no root, drive, URI scheme, `:`, backslash, control character, empty, `.` or `..`
segment; provider ids follow the same segment rule. Integers must fit in MAX_INT_BITS (1024)
bits, so every valid record encodes; deeper nesting than the JSON decoder handles reads as
`record_corrupt`. Solver locators: a token `<UPPER_NAME>` optionally followed by `/`-path segments.

`compat`: null (no decision yet) or `{"decision": "reuse"|"rerun", "policy": "<ns>/<n>",
"reasons": [{"code": <REASON_CODES>, ...string fields}]}`.

`write()` publishes by atomic replace from a writer-owned temporary file and returns the
SHA-256 of the exact bytes it published. Last successful replace wins; there is no lock.

Physics identity (used by PR 2) = `request.physics_sha256` + the `sha256` of every required
input + the solver's exe digest and effective mode. Timestamps, host paths, locators and
presentation keys are not part of it.

`validate(rec)` returns problems as `{"code", "field", "detail"}` and never raises:
  not a JSON object / missing or wrong-typed field / bad enum / bad digest -> record_corrupt
  schema other than SCHEMA                                                 -> schema_unknown
  a batch_done.json marker (v1/v2) instead of a run record                 -> legacy_marker
  absolute, drive-letter or `..` locator (host path leak)                  -> record_corrupt
  solver section rejected by swan_runner.identity.validate                 -> solver_<code>
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

from swan_runner import identity as _identity

SCHEMA = "swanagent.run_record/1"
NAME = "run_record.json"
NORMALIZATION = "swanagent.normalize/0"

CASE_STATES = ("planned", "running", "complete", "failed")
ROLES = ("bathymetry", "forcing", "spectra", "mesh", "mask", "restart", "parent_boundary",
         "deck", "other")
ORIGINS = ("user", "provider", "generated", "cache")
INPUT_STATES = ("resolved", "missing", "mismatched", "unresolved")
STATUSES = ("PASS", "WARN", "FAIL")
DECISIONS = ("reuse", "rerun")
# Stable reason codes for compat.reasons (PR 2 emits them; solver codes come from identity).
REASONS = ("identical", "input_changed", "input_missing", "input_unresolved", "physics_changed",
           "record_corrupt", "schema_unknown", "legacy_marker", "status_fail", "forced",
           # RUN-07 output inventory (swanagent.outputs/1, checked in batchrecord)
           "output_missing", "output_changed", "output_unreadable", "output_unsafe_path",
           "outputs_corrupt", "outputs_unrecorded", "outputs_unverified")
# RUN-08 swan_runner.identity.compare codes (policy swan_runner.solver_compat/2).
SOLVER_REASONS = ("solver_unknown", "solver_unstable", "solver_changed", "mode_unknown",
                  "threads_unknown", "launcher_unknown", "launcher_unstable", "launcher_changed",
                  "mode_changed", "info_exe_locator", "info_platform", "info_python",
                  "info_version", "info_requested")
REASON_CODES = frozenset(REASONS + SOLVER_REASONS)

_HEX = re.compile(r"[0-9a-f]{64}")
_SEG = r"[A-Za-z0-9_][A-Za-z0-9._ -]*"            # no leading dot: no '.', '..' or hidden root
_REL = re.compile(rf"{_SEG}(/{_SEG})*")
_PROVIDER = re.compile(r"provider:[a-z0-9_-]+(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+")   # no "."/".." segment
_TOKEN = re.compile(rf"<[A-Z][A-Z0-9_]*>(/{_SEG})*")
_POLICY = re.compile(r"[a-z0-9_.]+/[0-9]+")
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")
MAX_DEPTH = 32
MAX_INT_BITS = 1024     # |int| < 2**1024 (<= 309 digits): portable, encodable on every Python


def _rel_ok(v) -> bool:
    return isinstance(v, str) and len(v) <= 1024 and bool(_REL.fullmatch(v)) and not v.endswith((" ", "."))


def _token_ok(v) -> bool:
    return isinstance(v, str) and len(v) <= 1024 and bool(_TOKEN.fullmatch(v))


def portable_solver(ident: dict) -> dict:
    """Copy of a RUN-08 identity with host display paths replaced by tokens. Input untouched."""
    out = copy.deepcopy(ident)
    for key, root in (("exe", "<SWAN_HOME>/bin"), ("launcher", "<MPI>")):
        f = out.get(key)
        if isinstance(f, dict) and "locator" in f and not _token_ok(f["locator"]):
            name = re.split(r"[\\/]", str(f["locator"]))[-1]
            f["locator"] = f"{root}/{name}" if _NAME.fullmatch(name) else root
    return out


def reuse_gaps(rec) -> list[dict]:
    """RUN-08 reasons the stored solver evidence cannot support reuse ([] = reuse-grade)."""
    s = rec.get("solver") if isinstance(rec, dict) else None
    return _identity.validate(s, "record") if s is not None else [
        {"code": "solver_unknown", "field": "solver", "side": "record", "detail": "no solver dispatched"}]


def physics_sha256(physics) -> str:
    """Digest of the normalised physics request: canonical JSON, so key order never matters."""
    return hashlib.sha256(json.dumps(physics, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def dumps(rec: dict) -> str:
    """Canonical text: sorted keys, ASCII, LF, trailing newline. Same record, same bytes."""
    return json.dumps(rec, sort_keys=True, indent=1, ensure_ascii=True, allow_nan=False) + "\n"


def write(rundir, rec: dict) -> str:
    """Atomic write of a valid record; returns the SHA-256 of the bytes written."""
    bad = validate(rec)
    if bad:
        raise ValueError(f"refusing to write an invalid run record: {bad[0]}")
    data = dumps(rec).encode("ascii")
    path = Path(rundir) / NAME
    fd, tmp = tempfile.mkstemp(prefix="." + NAME + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):          # only this writer's own unfinished temporary file
            os.unlink(tmp)
    return hashlib.sha256(data).hexdigest()


def read(rundir) -> tuple[dict | None, list[dict]]:
    """(record, problems). A missing, unreadable or invalid file gives (None or rec, problems)."""
    try:
        rec = json.loads((Path(rundir) / NAME).read_bytes(), parse_constant=_no_constant)
    except FileNotFoundError:
        return None, [_p("record_corrupt", "", "no run_record.json")]
    except (OSError, ValueError, RecursionError) as e:   # RecursionError: nesting beyond the decoder
        return None, [_p("record_corrupt", "", f"unreadable: {type(e).__name__}")]
    return rec, validate(rec)


def _no_constant(name):
    raise ValueError(f"non-finite JSON constant {name}")


def _p(code, field, detail):
    return {"code": code, "field": field, "detail": detail}


def _json_problems(v, field, depth=0) -> list[dict]:
    """Values dumps() cannot write deterministically: non-finite, non-JSON types, odd keys."""
    if depth > MAX_DEPTH:
        return [_p("record_corrupt", field, "nested too deeply")]
    if v is None or isinstance(v, (bool, str)):
        return []
    if isinstance(v, int):
        return [] if v.bit_length() <= MAX_INT_BITS else [
            _p("record_corrupt", field, f"integer beyond {MAX_INT_BITS} bits")]
    if isinstance(v, float):
        return [] if math.isfinite(v) else [_p("record_corrupt", field, "non-finite number")]
    if isinstance(v, list):
        return [p for i, x in enumerate(v) for p in _json_problems(x, f"{field}[{i}]", depth + 1)]
    if isinstance(v, dict):
        out = []
        for k, x in v.items():
            if not isinstance(k, str):
                out.append(_p("record_corrupt", field, f"non-string key ({type(k).__name__})"))
            else:
                out += _json_problems(x, f"{field}.{k}" if field else k, depth + 1)
        return out
    return [_p("record_corrupt", field, f"not a JSON value ({type(v).__name__})")]


def validate(rec) -> list[dict]:
    if not isinstance(rec, dict):
        return [_p("record_corrupt", "", f"not a JSON object ({type(rec).__name__})")]
    if "marker_version" in rec or ("schema" not in rec and "status" in rec):
        v = rec.get("marker_version", 1)
        known = type(v) is int and v in (1, 2)
        return [_p("legacy_marker", "marker_version" if not known else "",
                   f"batch_done.json marker v{v}" if known else "batch_done.json marker, unsupported version")]
    if rec.get("schema") != SCHEMA:
        return [_p("schema_unknown", "schema", f"need {SCHEMA}")]
    out = _json_problems(rec, "")
    if out:
        return out

    def need(field, cond, detail):
        if not cond:
            out.append(_p("record_corrupt", field, detail))
        return cond

    def obj(name):
        v = rec.get(name)
        return v if need(name, isinstance(v, dict), "missing or not an object") else {}

    def enum(field, v, allowed):
        need(field, v in allowed, f"not one of {', '.join(allowed)}")

    def digest(field, v):
        need(field, isinstance(v, str) and bool(_HEX.fullmatch(v)), "not a 64-hex SHA-256")

    prod = obj("producer")
    need("producer.version", isinstance(prod.get("version"), str), "missing")
    c = prod.get("commit")
    need("producer.commit", c is None or (isinstance(c, str) and bool(re.fullmatch(r"[0-9a-f]{7,64}", c))),
         "not a commit id or null")

    case = obj("case")
    need("case.key", isinstance(case.get("key"), str) and bool(case.get("key")), "missing")
    need("case.attempt", isinstance(case.get("attempt"), str) and bool(case.get("attempt")), "missing")
    need("case.parent", case.get("parent") is None or isinstance(case.get("parent"), str), "not a key or null")
    enum("case.state", case.get("state"), CASE_STATES)

    req = obj("request")
    digest("request.raw_sha256", req.get("raw_sha256"))
    digest("request.physics_sha256", req.get("physics_sha256"))
    need("request.normalization", req.get("normalization") == NORMALIZATION, f"need {NORMALIZATION}")
    pk = req.get("presentation_keys")
    need("request.presentation_keys", isinstance(pk, list) and all(isinstance(k, str) for k in pk),
         "not a list of names")
    need("request.defaults_applied", isinstance(req.get("defaults_applied"), dict), "not an object")

    inputs = rec.get("inputs")
    if need("inputs", isinstance(inputs, list), "not a list"):
        ids = set()
        for i, it in enumerate(inputs):
            f = f"inputs[{i}]"
            if not need(f, isinstance(it, dict), "not an object"):
                continue
            iid = it.get("id")
            if need(f + ".id", isinstance(iid, str) and bool(iid), "not a nonempty string"):
                need(f + ".id", iid not in ids, "duplicate")
                ids.add(iid)
            enum(f + ".role", it.get("role"), ROLES)
            enum(f + ".origin", it.get("origin"), ORIGINS)
            enum(f + ".state", it.get("state"), INPUT_STATES)
            need(f + ".required", isinstance(it.get("required"), bool), "not true/false")
            loc = it.get("locator")
            need(f + ".locator", _rel_ok(loc) or (isinstance(loc, str) and len(loc) <= 1024
                                                    and bool(_PROVIDER.fullmatch(loc))),
                 "not a portable relative path or provider:<name>/<id>")
            if it.get("state") in ("resolved", "mismatched"):
                digest(f + ".sha256", it.get("sha256"))
                b = it.get("bytes")
                need(f + ".bytes", isinstance(b, int) and not isinstance(b, bool) and b >= 0, "not a byte count")
            else:
                need(f + ".sha256", it.get("sha256") is None, f"must be null when {it.get('state')}")
            need(f + ".produced_by", it.get("produced_by") is None or isinstance(it.get("produced_by"), str),
                 "not a key or null")
            ub = it.get("used_by")
            need(f + ".used_by", isinstance(ub, list) and all(isinstance(k, str) for k in ub), "not a list of keys")

    solver = rec.get("solver")
    if solver is None:
        need("solver", case.get("state") in ("planned", "running", "failed"),
             "required unless the case is planned, running or failed before launch")
    elif need("solver", isinstance(solver, dict), "not an object or null"):
        out += _solver_shape(solver)

    if need("compat", "compat" in rec and (rec["compat"] is None or isinstance(rec["compat"], dict)),
            "not an object or null") and rec["compat"] is not None:
        compat = rec["compat"]
        enum("compat.decision", compat.get("decision"), DECISIONS)
        need("compat.policy", isinstance(compat.get("policy"), str) and bool(_POLICY.fullmatch(compat["policy"])),
             "not a <namespace>/<n> policy id")
        rs = compat.get("reasons")
        if need("compat.reasons", isinstance(rs, list), "not a list"):
            for i, r in enumerate(rs):
                f = f"compat.reasons[{i}]"
                if need(f, isinstance(r, dict) and all(isinstance(x, str) for x in r.values()),
                        "not an object of strings"):
                    need(f + ".code", r.get("code") in REASON_CODES, "unknown reason code")

    need("outputs", "outputs" in rec and (rec["outputs"] is None or isinstance(rec["outputs"], dict)),
         "not an object or null")        # RUN-07: shape checked by batchrecord (outputs_corrupt)
    ev = rec.get("evidence")
    if need("evidence", isinstance(ev, dict), "not an object"):
        for k in ("provenance", "provider_history", "quality"):
            need("evidence." + k, ev.get(k) is None or _rel_ok(ev.get(k)), "not null or a record-relative path")
        for k in ev:
            need("evidence." + k, k in ("provenance", "provider_history", "quality"), "unknown evidence field")

    comp = rec.get("completion")
    if need("completion", comp is None or isinstance(comp, dict), "not an object or null"):
        if case.get("state") in ("complete", "failed"):
            need("completion", isinstance(comp, dict), f"required when case is {case.get('state')}")
        if isinstance(comp, dict):
            enum("completion.status", comp.get("status"), STATUSES)
            need("completion.codes", isinstance(comp.get("codes"), list), "not a list")
    return out


def _solver_shape(s: dict) -> list[dict]:
    """Structure of an embedded RUN-08 identity. Unknown evidence is allowed; malformed is not."""
    out = []

    def need(field, cond, detail):
        if not cond:
            out.append(_p("record_corrupt", "solver." + field, detail))
        return cond

    def count(field, v, nullable):
        need(field, (v is None and nullable) or (isinstance(v, int) and not isinstance(v, bool)
                                                 and 1 <= v <= _identity.MAX_COUNT),
             "not a positive count" + (" or null" if nullable else ""))

    def threads(field, v):
        need(field, v is None or _identity._threads_ok(v), "not a positive thread count or null")

    def digest(field, v, nullable):
        need(field, (v is None and nullable) or (isinstance(v, str) and bool(_HEX.fullmatch(v))),
             "not a 64-hex SHA-256" + (" or null" if nullable else ""))

    if not need("schema", s.get("schema") == _identity.SCHEMA, f"need {_identity.SCHEMA}"):
        return out
    exe = s.get("exe")
    if need("exe", isinstance(exe, dict), "not an object"):
        need("exe.locator", _token_ok(exe.get("locator")), "not a <TOKEN>/... display locator")
        need("exe.state", exe.get("state") in ("present", "missing"), "not present or missing")
        digest("exe.sha256", exe.get("sha256"), exe.get("state") == "missing")
        if exe.get("state") == "missing":
            need("exe.sha256", exe.get("sha256") is None, "must be null when missing")
        digest("exe.sha256_after", exe.get("sha256_after"), True)
        b = exe.get("bytes")
        need("exe.bytes", b is None or (isinstance(b, int) and not isinstance(b, bool) and b >= 0), "not a byte count")
    mode = s.get("mode")
    if need("mode", isinstance(mode, dict), "not an object"):
        for side in ("requested", "effective"):
            m = mode.get(side)
            if need(f"mode.{side}", isinstance(m, dict) and "mpi" in m and "omp_threads" in m,
                    "not an object with mpi and omp_threads"):
                count(f"mode.{side}.mpi", m["mpi"], side == "requested")
                threads(f"mode.{side}.omp_threads", m["omp_threads"])
        need("mode.fallback_reason", mode.get("fallback_reason") is None or isinstance(mode.get("fallback_reason"), str),
             "not text or null")
    if need("launcher", "launcher" in s, "missing (null for serial runs)") and s["launcher"] is not None:
        la = s["launcher"]
        if need("launcher", isinstance(la, dict), "not an object or null"):
            need("launcher.locator", _token_ok(la.get("locator")), "not a <TOKEN>/... display locator")
            digest("launcher.sha256", la.get("sha256"), la.get("state") == "missing")
            digest("launcher.sha256_after", la.get("sha256_after"), True)
    for k in ("platform", "python"):
        need(k, s.get(k) is None or isinstance(s.get(k), str), "not text or null")
    v = s.get("version")
    need("version", v is None or isinstance(v, dict), "not an object or null")
    return out
