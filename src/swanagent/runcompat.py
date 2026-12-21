"""Reuse decision between a stored run record and the current case (RUN-01, PR 2 of 3).

`decide(prior, current, ...)` is pure: no file writes, no SWAN, no network, inputs untouched.
It returns a `compat` object for `swanagent.run_record/1`:
`{"decision": "reuse"|"rerun", "policy": POLICY, "reasons": [...]}`, each reason a dict of
strings with a code from `runrecord.REASON_CODES`. A stored `compat` is never trusted.

Rules, in this order (any blocker means rerun; reasons keep this order, inputs by id):
  prior unreadable / invalid / legacy marker / unknown schema -> record_corrupt / legacy_marker
                                                                 / schema_unknown
  prior attempt not complete, or status outside PASS/WARN or outside `accept`  -> status_fail
                                     (`accept` can only narrow ACCEPT: FAIL never reuses)
  force                                                          -> forced
  physics digest differs                                         -> physics_changed
  current inputs not a list of objects with unique nonempty string ids, non-boolean
  `required`, or a required row with an unknown state or a resolved row without a valid
  SHA-256                                                        -> record_corrupt
                                     (side new; the inventory is then not compared)
  required input added, removed, role or digest changed, made optional -> input_changed
  required input missing now                                     -> input_missing
  required input unresolved or mismatched (either side)          -> input_unresolved / input_changed
  solver: swan_runner.identity.compare(prior, current), all its reasons kept (info ones too)
Reuse only when there is no blocker; it then starts with `identical`.
Optional inputs never decide. A positive decision does not by itself let a batch skip work:
PR 3 wires this in and checks outputs (RUN-07).
"""
from __future__ import annotations

from swan_runner import identity as _identity

from . import runrecord as RR

POLICY = "swanagent.compat/1"
ACCEPT = ("PASS", "WARN")


def _r(code, field, detail, side="both"):
    return {"code": code, "field": field, "side": side, "detail": str(detail)}


def _record_reason(problems):
    outs = [p for p in problems if p["code"].startswith("output")]       # RUN-07: one reason each
    if outs:
        return [_r(p["code"], p["field"], p["detail"], "old") for p in outs]
    for code in ("legacy_marker", "schema_unknown"):
        if any(p["code"] == code for p in problems):
            return _r(code, "record", code.replace("_", " "), "old")
    for p in problems:
        if p["code"] == "status_fail":       # stored PASS/WARN of a run its runner did not trust
            return _r("status_fail", "completion.status", p["detail"], "old")
    p = problems[0]
    return _r("record_corrupt", "record." + p["field"] if p["field"] else "record", p["code"], "old")


def _current_ids(new):
    """First problem with the current inventory, else None. Runs before any lookup table, so a
    duplicate can never be hidden by a dict or a required filter (PR 1 id semantics). A required
    row must also carry a known state, and a resolved one a valid SHA-256: anything else is
    malformed evidence (record_corrupt), not a known unresolved dependency (input_unresolved)."""
    if not isinstance(new, list):
        return _r("record_corrupt", "inputs", "not a list", "new")
    seen = set()
    for i, e in enumerate(new):
        if not isinstance(e, dict):
            return _r("record_corrupt", f"inputs[{i}]", "not an object", "new")
        iid = e.get("id")
        if not (isinstance(iid, str) and iid):
            return _r("record_corrupt", f"inputs[{i}].id", "not a nonempty string", "new")
        if iid in seen:
            return _r("record_corrupt", f"inputs[{i}].id", "duplicate input id", "new")
        seen.add(iid)
        req = e.get("required")
        if not isinstance(req, bool):
            return _r("record_corrupt", f"inputs[{i}].required", "not a boolean", "new")
        if not req:
            continue
        state = e.get("state")
        if not (isinstance(state, str) and state in RR.INPUT_STATES):
            return _r("record_corrupt", f"inputs[{i}].state", "unknown input state", "new")
        sha = e.get("sha256")
        if state == "resolved" and not (isinstance(sha, str) and RR._HEX.fullmatch(sha)):
            return _r("record_corrupt", f"inputs[{i}].sha256", "resolved without a sha256 digest", "new")
    return None


def _inputs(old, new):
    out = []
    o = {e["id"]: e for e in old if isinstance(e, dict) and e.get("required")}
    n = {e["id"]: e for e in new if isinstance(e, dict) and e.get("required")}
    allnew = {e["id"]: e for e in new if isinstance(e, dict)}
    for iid in sorted(set(o) | set(n)):
        f = "inputs." + iid
        a, b = o.get(iid), n.get(iid)
        if b is None:
            what = "no longer required" if iid in allnew else "removed"
            out.append(_r("input_changed", f, what))
            continue
        if b["state"] == "missing":
            out.append(_r("input_missing", f, "missing now", "new"))
        elif b["state"] == "unresolved":
            out.append(_r("input_unresolved", f, "cannot be verified now", "new"))
        elif b["state"] == "mismatched":
            out.append(_r("input_changed", f, "does not match the expected digest", "new"))
        if a is None:
            out.append(_r("input_changed", f, "added"))
            continue
        if a["state"] != "resolved":
            out.append(_r("input_unresolved", f, f"was {a['state']}", "old"))
        if a.get("role") != b.get("role"):
            out.append(_r("input_changed", f, "role changed"))
        if a["state"] == b["state"] == "resolved" and a["sha256"] != b["sha256"]:
            out.append(_r("input_changed", f, "content differs"))
    return out


def decide(prior, current: dict, *, prior_problems=None, accept=ACCEPT, force=False) -> dict:
    """prior: stored record (or None); current: {"request", "inputs", "solver"} of this case."""
    reasons = []
    problems = RR.validate(prior) if prior_problems is None else list(prior_problems)
    if prior is None and not problems:
        problems = [{"code": "record_corrupt", "field": "", "detail": "no run record"}]
    if problems:
        r = _record_reason(problems)
        reasons += r if isinstance(r, list) else [r]
        return {"decision": "rerun", "policy": POLICY, "reasons": reasons}
    case, comp = prior["case"], prior.get("completion") or {}
    status = comp.get("status")
    if case["state"] != "complete" or status not in ACCEPT or status not in accept:   # caller may narrow, never widen
        reasons.append(_r("status_fail", "completion.status", f"{case['state']}/{status}", "old"))
    if force:
        reasons.append(_r("forced", "force", "rerun requested"))
    if prior["request"]["physics_sha256"] != current["request"]["physics_sha256"]:
        reasons.append(_r("physics_changed", "request.physics_sha256", "normalized request differs"))
    bad = _current_ids(current.get("inputs"))
    reasons += [bad] if bad else _inputs(prior["inputs"], current["inputs"])
    info = []
    if prior.get("solver") is None or current.get("solver") is None:
        reasons.append(_r("solver_unknown", "solver", "no solver identity",
                          "old" if prior.get("solver") is None else "new"))
    else:
        d = _identity.compare(prior["solver"], current["solver"])
        for x in d["reasons"]:
            x = {k: str(v) for k, v in x.items()}
            (info if x["code"].startswith("info_") else reasons).append(x)
        if d["decision"] != "reuse" and not any(not x["code"].startswith("info_") for x in d["reasons"]):
            reasons.append(_r("solver_unknown", "solver", "identity compare said rerun"))
    if reasons:
        return {"decision": "rerun", "policy": POLICY, "reasons": reasons + info}
    return {"decision": "reuse", "policy": POLICY,
            "reasons": [_r("identical", "record", "physics, required inputs and solver match")] + info}
