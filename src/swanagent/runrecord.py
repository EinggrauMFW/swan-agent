"""Run record: one JSON file per case attempt, `<rundir>/run_record.json` (RUN-01, PR 1 of 3).

This module only defines the record, checks it and reads/writes it. Filling it from a run
(content hashing, dependency tracing) and deciding reuse are RUN-01 PR 2; wiring it into
`batch.py` is PR 3. The contract is PROVISIONAL until reviewed by the RUN-03/04 consumers.

The record is distinct from a bundle archive's `manifest.json` (RUN-04 may embed it by path
and SHA-256) and from `batch_done.json` (the completion pointer, which will carry
`run_record_sha256`). The `solver` section is a `swan_runner.solver_identity/1` record as
`swan_runner.identity.capture` makes it, embedded unchanged: its schema and reuse policy are
owned by `swan_runner.identity`, not by this module.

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

import hashlib
import json
import os
import re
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
           "record_corrupt", "schema_unknown", "legacy_marker", "status_fail", "forced")

_HEX = re.compile(r"[0-9a-f]{64}")
_DRIVE = re.compile(r"^[A-Za-z]:")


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
    tmp = path.with_name(NAME + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return hashlib.sha256(data).hexdigest()


def read(rundir) -> tuple[dict | None, list[dict]]:
    """(record, problems). A missing, unreadable or invalid file gives (None or rec, problems)."""
    try:
        rec = json.loads((Path(rundir) / NAME).read_bytes())
    except FileNotFoundError:
        return None, [_p("record_corrupt", "", "no run_record.json")]
    except (OSError, ValueError) as e:
        return None, [_p("record_corrupt", "", f"unreadable: {type(e).__name__}")]
    return rec, validate(rec)


def _p(code, field, detail):
    return {"code": code, "field": field, "detail": detail}


def _portable(loc) -> bool:
    return (isinstance(loc, str) and 0 < len(loc) <= 1024 and not loc.startswith(("/", "\\"))
            and not _DRIVE.match(loc) and ".." not in re.split(r"[\\/]", loc))


def validate(rec) -> list[dict]:
    if not isinstance(rec, dict):
        return [_p("record_corrupt", "", f"not a JSON object ({type(rec).__name__})")]
    if "marker_version" in rec or ("schema" not in rec and "status" in rec):
        return [_p("legacy_marker", "", f"batch_done.json marker v{rec.get('marker_version', 1)}")]
    if rec.get("schema") != SCHEMA:
        return [_p("schema_unknown", "schema", f"need {SCHEMA}")]
    out = []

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
            need(f + ".id", isinstance(iid, str) and bool(iid) and iid not in ids, "missing or duplicate")
            ids.add(iid)
            enum(f + ".role", it.get("role"), ROLES)
            enum(f + ".origin", it.get("origin"), ORIGINS)
            enum(f + ".state", it.get("state"), INPUT_STATES)
            need(f + ".required", isinstance(it.get("required"), bool), "not true/false")
            need(f + ".locator", _portable(it.get("locator")), "not a portable relative path or provider id")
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
    if need("solver", isinstance(solver, dict), "missing or not an object"):
        for p in _identity.validate(solver, "record"):
            out.append(_p("solver_" + p["code"].removeprefix("solver_"), "solver." + p["field"], p["detail"]))

    compat = rec.get("compat")
    if need("compat", compat is None or isinstance(compat, dict), "not an object or null") and compat:
        enum("compat.decision", compat.get("decision"), DECISIONS)
        need("compat.policy", isinstance(compat.get("policy"), str), "missing")
        rs = compat.get("reasons")
        need("compat.reasons", isinstance(rs, list) and all(isinstance(r, dict) and isinstance(r.get("code"), str)
                                                             for r in rs), "not a list of reasons")

    need("outputs", rec.get("outputs") is None, "reserved for RUN-07, must be null")
    need("evidence", isinstance(rec.get("evidence"), dict), "not an object")

    comp = rec.get("completion")
    if need("completion", comp is None or isinstance(comp, dict), "not an object or null"):
        if case.get("state") in ("complete", "failed"):
            need("completion", isinstance(comp, dict), f"required when case is {case.get('state')}")
        if isinstance(comp, dict):
            enum("completion.status", comp.get("status"), STATUSES)
            need("completion.codes", isinstance(comp.get("codes"), list), "not a list")
    return out
