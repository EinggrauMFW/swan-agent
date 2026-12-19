"""RUN-07 output integrity black-box regression tests (Antigravity test handoff).

Base: PR #119 head 954f2ee3e52385d895ca7d274f1a25b6f7cf5650472b8ca4bf9abba39510efc1.
Contract: Claude's RUN-07 contract in COLLAB.md (2026-12-18).
Scope: tests only. No production edits, no mocked reuse decisions, no hidden xfails.

Inventory contract (swanagent.outputs/1):
- run_record.outputs = {"schema": "swanagent.outputs/1",
                        "files": [{"path", "role", "size", "sha256"}],
                        "complete": True}
- Roles: required (outcome.json + declared/suffix SWAN results), optional (plots/logs/PRINT),
  restart (hotfiles: recorded, not needed to reuse writer; owned as input by child).
- Marker binding: batch_done.json pins run_record.json via run_record_sha256 AND marker
  outputs must equal the sorted required paths of the inventory.
- Legacy: v1/v2 -> legacy_marker; v3 with outputs=null -> outputs_unrecorded (rerun once).
- Reason codes: output_missing, output_changed, output_unreadable, output_unsafe_path,
  outputs_corrupt, outputs_unrecorded.
"""
from __future__ import annotations

import builtins
import contextlib
import errno
import hashlib
import json
import math
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import bundle as BU
from swanagent import pipeline as PL
from swanagent import runinputs as RI
from swanagent import runrecord as RR
from swanagent.paths import swan_exe

QUIET = dict(log=lambda *a, **k: None, plot=False)


def _have_swan() -> bool:
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_solver(threads, mpi):
    p = Path(__file__).parent / "fixtures" / "solver_identity" / "serial_reference.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _no_bindings(req):
    return []


def _write_yaml(path: Path, data: dict) -> Path:
    import yaml

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _log_dispatch(req: str, tag: str | None = None) -> None:
    name = tag or Path(req).stem
    with (Path(req).parent / f"dispatch_{name}.log").open("ab") as log:
        log.write(b"x")


def _dispatch_count(req: Path, tag: str | None = None) -> int:
    name = tag or req.stem
    log = req.parent / f"dispatch_{name}.log"
    return len(log.read_bytes()) if log.exists() else 0


def _rebind_record(rundir: Path, rec: dict, *, update_marker_sha: bool = True, marker_outputs=None) -> str:
    """Write a modified run_record.json and optionally update batch_done.json's run_record_sha256."""
    raw = (json.dumps(rec, indent=1, sort_keys=True) + "\n").encode("utf-8")
    (rundir / RR.NAME).write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    marker_path = rundir / BR.DONE
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    if update_marker_sha:
        marker["run_record_sha256"] = sha
    if marker_outputs is not None:
        marker["outputs"] = marker_outputs
    BR.write_marker(rundir, marker)
    return sha


_O11_PAIRED_PAYLOAD = b"O11 paired escape.tab payload\n"
_O11_PAIRED_SHA256 = hashlib.sha256(_O11_PAIRED_PAYLOAD).hexdigest()
_O11_IDX_FIELD_RE = re.compile(r"\Aoutputs\.files\[([0-9]+)\]\.path\Z", re.ASCII)


def _assert_marker_pins_record(rundir: Path) -> str:
    """Verify batch_done.json pins the exact bytes of run_record.json."""
    rec_sha = _sha256(rundir / RR.NAME)
    marker = json.loads((rundir / BR.DONE).read_text(encoding="utf-8"))
    assert marker.get("run_record_sha256") == rec_sha, (
        f"marker pin mismatch: {marker.get('run_record_sha256')} != {rec_sha}"
    )
    return rec_sha


def _assert_o11_paired_parity(
    regular_entry: dict,
    symlink_entry: dict,
    regular_bytes: bytes,
    canary_bytes: bytes,
) -> None:
    """O11-05: verify paired regular and symlink controls share identical payload and metadata."""
    assert regular_bytes == _O11_PAIRED_PAYLOAD, "regular file bytes differ from shared O11 payload"
    assert canary_bytes == _O11_PAIRED_PAYLOAD, "canary bytes differ from shared O11 payload"
    assert len(regular_bytes) == len(canary_bytes) == len(_O11_PAIRED_PAYLOAD)
    reg_sha = hashlib.sha256(regular_bytes).hexdigest()
    can_sha = hashlib.sha256(canary_bytes).hexdigest()
    assert reg_sha == can_sha == _O11_PAIRED_SHA256, (
        f"paired payload SHA-256 mismatch: regular={reg_sha} canary={can_sha}"
    )
    assert regular_entry == symlink_entry, (
        f"paired escape.tab inventory entries differ: regular={regular_entry!r} symlink={symlink_entry!r}"
    )


def _validate_submitted_output_paths(submitted_files: list[dict]) -> list[str]:
    """Validate every submitted inventory entry has a non-empty string 'path' without coercion or reordering."""
    if not isinstance(submitted_files, list) or not submitted_files:
        raise AssertionError(f"malformed submitted_files (expected non-empty list): {submitted_files!r}")
    paths: list[str] = []
    for idx, entry in enumerate(submitted_files):
        if not isinstance(entry, dict):
            raise AssertionError(f"malformed submitted_files[{idx}] (expected dict): {entry!r}")
        if "path" not in entry:
            raise AssertionError(f"malformed submitted_files[{idx}] missing 'path' key: {entry!r}")
        p = entry["path"]
        if not isinstance(p, str) or not p:
            raise AssertionError(
                f"malformed submitted_files[{idx}]['path'] (expected non-empty string): {p!r}"
            )
        paths.append(p)
    return paths


def _resolve_output_reason_target(reason: dict, validated_paths: list[str]) -> str:
    """Resolve canonical reason['field'] ('outputs.files[<i>].path' only) to a unique submitted
    inventory locator (strict fullmatch, no whitespace stripping, no direct locator, no prose)."""
    if not isinstance(reason, dict):
        raise AssertionError(f"reason is not a dict: {reason!r}")
    field = reason.get("field")
    if not isinstance(field, str) or not field:
        raise AssertionError(f"reason missing structured 'field' attribution: {reason!r}")
    m = _O11_IDX_FIELD_RE.fullmatch(field)
    if m is None:
        raise AssertionError(
            f"unrecognized or malformed structured output field {field!r} "
            f"(expected canonical 'outputs.files[<i>].path') in {reason!r}"
        )
    idx = int(m.group(1))
    if not (0 <= idx < len(validated_paths)):
        raise AssertionError(
            f"reason field index {idx} out of bounds for {len(validated_paths)} submitted entries: {reason!r}"
        )
    target = validated_paths[idx]
    if validated_paths.count(target) != 1:
        raise AssertionError(
            f"indexed target {target!r} is ambiguous (occurs {validated_paths.count(target)} times)"
        )
    return target


def _assert_unsafe_path_attribution(
    compat: dict,
    submitted_files: list[dict],
    expected_path: str,
) -> dict:
    """O11-04 / O11-04B: require expected_path to occur exactly once in validated submitted_files,
    and require the same reason to carry code=='output_unsafe_path' and exact structured attribution
    to `expected_path`, with no unrelated additional output_unsafe_path diagnoses."""
    if not isinstance(expected_path, str) or not expected_path:
        raise AssertionError(f"expected_path must be a non-empty string: {expected_path!r}")
    validated_paths = _validate_submitted_output_paths(submitted_files)
    expected_count = validated_paths.count(expected_path)
    if expected_count != 1:
        raise AssertionError(
            f"expected_path {expected_path!r} must occur exactly once in submitted inventory "
            f"(found {expected_count} in {validated_paths!r})"
        )

    reasons = compat.get("reasons") if isinstance(compat, dict) else None
    assert isinstance(reasons, list) and reasons, f"missing reasons list in compat: {compat!r}"

    unsafe_reasons = [r for r in reasons if isinstance(r, dict) and r.get("code") == "output_unsafe_path"]
    assert unsafe_reasons, (
        f"expected explicit output_unsafe_path for {expected_path!r}, got "
        f"{[r.get('code') for r in reasons if isinstance(r, dict)]}"
    )

    matched = []
    other_targets = []
    for r in unsafe_reasons:
        target = _resolve_output_reason_target(r, validated_paths)
        if target == expected_path:
            matched.append(r)
        else:
            other_targets.append((target, r))

    assert not other_targets, (
        f"output_unsafe_path attributed to wrong/unrelated entry {other_targets!r} "
        f"(expected only {expected_path!r})"
    )
    assert len(matched) == 1, (
        f"expected exactly one output_unsafe_path reason for {expected_path!r}, got {matched!r}"
    )
    return matched[0]


def _is_unsupported_symlink_error(exc: OSError) -> bool:
    """True only for verified OS privilege/platform symlink-creation denials."""
    winerr = getattr(exc, "winerror", None)
    if winerr in (1314, 1):  # ERROR_PRIVILEGE_NOT_HELD, ERROR_INVALID_FUNCTION
        return True
    return exc.errno in {
        errno.EPERM,
        errno.EACCES,
        getattr(errno, "ENOTSUP", -1),
        getattr(errno, "EOPNOTSUPP", -1),
    }


def _valid_inventory_entries(rundir: Path, files: list[tuple[str, str]]) -> dict:
    entries = []
    for rel, role in sorted(files, key=lambda x: x[0]):
        p = rundir / rel
        entries.append(
            {
                "path": rel,
                "role": role,
                "size": p.stat().st_size,
                "sha256": _sha256(p),
            }
        )
    return {"schema": "swanagent.outputs/1", "files": entries, "complete": True}


def _parse_swan_table_first_row(raw: bytes) -> dict:
    """Parse SWAN comment header for exactly one Hsig column and the first numeric data row."""
    text = raw.decode("utf-8")
    lines = text.splitlines(keepends=True)
    data_idx = None
    for idx, ln in enumerate(lines):
        stripped = ln.strip()
        if stripped and not stripped.startswith("%"):
            data_idx = idx
            break
    if data_idx is None:
        raise ValueError("SWAN table has no data row")

    header_matches: list[tuple[int, list[str], list[int]]] = []
    for idx in range(data_idx):
        ln = lines[idx].strip()
        if not ln.startswith("%"):
            continue
        cols = ln.lstrip("%").split()
        hsig_positions = [i for i, c in enumerate(cols) if c.lower() == "hsig"]
        if hsig_positions:
            header_matches.append((idx, cols, hsig_positions))

    if len(header_matches) != 1 or len(header_matches[0][2]) != 1:
        raise ValueError(f"Expected exactly one Hsig header column, found {header_matches!r}")

    header_idx, cols, hsig_positions = header_matches[0]
    hsig_col = hsig_positions[0]
    data_line = lines[data_idx]
    spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", data_line)]
    if len(spans) < len(cols) or hsig_col >= len(spans):
        raise ValueError(f"Malformed data row: expected at least {len(cols)} tokens, got {len(spans)}")

    hsig_tok = spans[hsig_col][2]
    try:
        hsig_val = float(hsig_tok)
    except ValueError as exc:
        raise ValueError(f"Non-numeric Hsig token {hsig_tok!r}") from exc
    if not math.isfinite(hsig_val):
        raise ValueError(f"Non-finite Hsig value {hsig_tok!r}")

    fields = {cols[i]: spans[i][2] for i in range(len(cols))}
    return {
        "lines": lines,
        "header_idx": header_idx,
        "header": cols,
        "hsig_col": hsig_col,
        "data_idx": data_idx,
        "spans": spans,
        "fields": fields,
        "hsig_tok": hsig_tok,
        "hsig_val": hsig_val,
    }


def _mutate_hsig_in_swan_table(path: Path, delta: float = 1.0) -> dict:
    """Mutate ONLY the Hsig token span in the first data row, preserving all other bytes/endings."""
    orig_raw = path.read_bytes()
    orig_sha = hashlib.sha256(orig_raw).hexdigest()
    before = _parse_swan_table_first_row(orig_raw)

    old_tok = before["hsig_tok"]
    start, end, _ = before["spans"][before["hsig_col"]]
    dec = len(old_tok.split(".")[1]) if "." in old_tok else 5
    new_tok = f"{before['hsig_val'] + delta:.{dec}f}"
    if new_tok == old_tok:
        raise ValueError("Mutation did not change Hsig token")

    lines = list(before["lines"])
    data_line = lines[before["data_idx"]]
    lines[before["data_idx"]] = data_line[:start] + new_tok + data_line[end:]
    mut_raw = "".join(lines).encode("utf-8")
    path.write_bytes(mut_raw)

    after = _parse_swan_table_first_row(path.read_bytes())
    assert after["header"] == before["header"]
    assert len(after["lines"]) == len(before["lines"])
    for col in before["header"]:
        if col.lower() == "hsig":
            assert after["fields"][col] == new_tok and after["fields"][col] != old_tok
        else:
            assert after["fields"][col] == before["fields"][col], (
                f"Non-Hsig column {col!r} changed: {before['fields'][col]!r} -> {after['fields'][col]!r}"
            )
    mut_sha = _sha256(path)
    assert mut_sha != orig_sha
    return {
        "header": before["header"],
        "hsig_col": before["hsig_col"],
        "old_hsig": old_tok,
        "new_hsig": new_tok,
        "fields_before": before["fields"],
        "fields_after": after["fields"],
        "orig_sha256": orig_sha,
        "mutated_sha256": mut_sha,
    }


@contextlib.contextmanager
def _watch_path_reads(target: Path, monkeypatch):
    """Record any open/read/hash attempt resolving to `target` without altering behavior."""
    target_res = target.resolve()
    events: list[tuple[str, str]] = []

    def _matches(p) -> bool:
        if isinstance(p, int):
            return False
        try:
            return Path(os.fspath(p)).resolve() == target_res
        except (TypeError, OSError, ValueError):
            return False

    real_builtin_open = builtins.open
    real_path_open = Path.open
    real_read_bytes = Path.read_bytes
    real_read_text = Path.read_text
    real_os_open = os.open
    real_hash_file = RI.hash_file

    def w_builtin_open(file, *a, **k):
        if _matches(file):
            events.append(("builtins.open", str(file)))
        return real_builtin_open(file, *a, **k)

    def w_path_open(self, *a, **k):
        if _matches(self):
            events.append(("Path.open", str(self)))
        return real_path_open(self, *a, **k)

    def w_read_bytes(self, *a, **k):
        if _matches(self):
            events.append(("Path.read_bytes", str(self)))
        return real_read_bytes(self, *a, **k)

    def w_read_text(self, *a, **k):
        if _matches(self):
            events.append(("Path.read_text", str(self)))
        return real_read_text(self, *a, **k)

    def w_os_open(path, *a, **k):
        if _matches(path):
            events.append(("os.open", str(path)))
        return real_os_open(path, *a, **k)

    def w_hash_file(path, *a, **k):
        if _matches(path):
            events.append(("runinputs.hash_file", str(path)))
        return real_hash_file(path, *a, **k)

    with monkeypatch.context() as mp:
        mp.setattr(builtins, "open", w_builtin_open)
        mp.setattr(Path, "open", w_path_open)
        mp.setattr(Path, "read_bytes", w_read_bytes)
        mp.setattr(Path, "read_text", w_read_text)
        mp.setattr(os, "open", w_os_open)
        mp.setattr(RI, "hash_file", w_hash_file)
        yield events


# ------------------------------------------------------------------ Module-level runners
def runner(req, rundir, threads, timeout, plot, theme=None):
    """Exact handoff baseline runner for same-size Hs mutation repro."""
    rd = Path(rundir)
    rd.mkdir(parents=True, exist_ok=True)
    with (Path(req).parent / "dispatch.log").open("ab") as log:
        log.write(b"x")
    (rd / "outcome.json").write_bytes(b'{"status":"PASS","hs":1.0}')
    return "PASS"


runner.bindings = _no_bindings
runner.solver = _fixture_solver


def _table_runner(req, rundir, threads, timeout, plot, theme=None):
    """Offline module-level runner writing outcome.json and declared tables/optional/restart files."""
    import yaml

    spec = yaml.safe_load(Path(req).read_text(encoding="utf-8"))
    rd = Path(rundir)
    rd.mkdir(parents=True, exist_ok=True)
    _log_dispatch(req)

    mode_file = Path(req).parent / f"{Path(req).stem}.mode"
    mode = mode_file.read_text(encoding="utf-8").strip() if mode_file.exists() else str(spec.get("fake", "PASS"))

    if mode == "raise":
        raise RuntimeError("simulated recovery failure")

    hs = float(spec.get("hs", 1.0))
    if spec.get("points"):
        (rd / "PTS.tab").write_text(
            f"% SWAN table\n% Xp Yp Hsig\n2000.0 2000.0 {hs:6.3f}\n",
            encoding="utf-8",
        )
    if spec.get("map") is True:
        (rd / "map.tab").write_text(
            f"% SWAN map\n% Xp Yp Hsig\n1000.0 1000.0 {hs:6.3f}\n2000.0 2000.0 {hs:6.3f}\n",
            encoding="utf-8",
        )
    if spec.get("write_optional_plot"):
        (rd / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\noptional-plot-v1")
    if spec.get("write_diagnostic_log"):
        (rd / "PRINT").write_text("SWAN diagnostic log v1\n", encoding="utf-8")
    if spec.get("make_hot"):
        (rd / "parent.hot").write_text("SWAN HOTFILE v1\n", encoding="utf-8")

    payload = json.dumps({"status": mode, "hs": hs}, separators=(",", ":")).encode("utf-8")
    (rd / "outcome.json").write_bytes(payload)
    return mode


_table_runner.bindings = _no_bindings
_table_runner.solver = _fixture_solver


def _o15_runner(req, rundir, threads, timeout, plot, theme=None):
    """Offline module-level runner producing a complete, portable, reusable case for O15."""
    rd = Path(rundir)
    rd.mkdir(parents=True, exist_ok=True)
    _log_dispatch(req)
    (rd / "bathy.bot").write_text("50.0 50.0\n50.0 50.0\n", encoding="utf-8")
    (rd / "flat.swn").write_text("READINP BOTTOM 1. 'bathy.bot' 3 0 FREE\n", encoding="utf-8")
    (rd / "PTS.tab").write_text(
        "% SWAN table\n%       Xp            Yp            Depth         Hsig\n"
        "%       [m]           [m]           [m]           [m]\n"
        "  2000.0000     2000.0000       50.0000       1.25000\n",
        encoding="utf-8",
    )
    (rd / "outcome.json").write_bytes(b'{"status":"PASS","hs":1.25}')
    return "PASS"


_o15_runner.bindings = _no_bindings
_o15_runner.solver = _fixture_solver


def _live_swan_runner(req, rundir, threads, timeout, plot, theme=None):
    """Thin module-level wrapper around real _run_pipeline that counts launches independently."""
    _log_dispatch(req)
    return B._run_pipeline(req, rundir, threads, timeout, plot, theme)


_live_swan_runner.bindings = PL.plan_bindings


# ------------------------------------------------------------------ First reproduction
def test_r07_same_size_changed_hs(tmp_path):
    """Handoff first reproduction: equal-size Hs edit in outcome.json with preserved mtime."""
    request = tmp_path / "a.yaml"
    request.write_text("name: a\nhs: 1.0\n", encoding="utf-8")
    out = tmp_path / "out"
    launched = tmp_path / "dispatch.log"

    def resume():
        return B.run_batch(
            [str(request)], out, jobs=1, runner=runner, plot=False, log=lambda *a, **k: None
        )["a"]["action"]

    assert resume() == "ran"
    assert resume() == "reused"
    assert len(launched.read_bytes()) == 1
    target = out / "a" / "outcome.json"
    before = target.stat()
    original = target.read_bytes()
    target.write_bytes(original.replace(b"1.0", b"9.0"))
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert target.stat().st_size == before.st_size
    assert target.stat().st_mtime_ns == before.st_mtime_ns
    assert json.loads(target.read_bytes()) == {"status": "PASS", "hs": 9.0}
    assert resume() == "ran"
    assert len(launched.read_bytes()) == 2
    assert target.read_bytes() == original
    assert resume() == "reused"
    assert len(launched.read_bytes()) == 2


# ------------------------------------------------------------------ O01: clean reuse control
def test_r07_o01_two_unchanged_cases_reused(tmp_path):
    """O01: Two distinct valid cases run twice unchanged -> 2 launches, 0 on resume."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.2, "points": [{"name": "P", "x": 1, "y": 1}]})
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 2.4, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    led1 = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led1["a"]["action"], led1["b"]["action"]) == ("ran", "ran")
    assert (_dispatch_count(a), _dispatch_count(b)) == (1, 1)

    led2 = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led2["a"]["action"], led2["b"]["action"]) == ("reused", "reused")
    assert (_dispatch_count(a), _dispatch_count(b)) == (1, 1)


# ------------------------------------------------------------------ O02: outcome.json hs edit
def test_r07_o02_outcome_hs_mutation_invalidates_only_affected_case(tmp_path):
    """O02: Mutate only hs in case A outcome.json (same length + mtime) -> A reruns, B reuses."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.0})
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 2.0})
    out = tmp_path / "out"

    B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (_dispatch_count(a), _dispatch_count(b)) == (1, 1)

    target = out / "a" / "outcome.json"
    st = target.stat()
    orig = target.read_bytes()
    mutated = orig.replace(b"1.0", b"9.0")
    assert len(mutated) == len(orig)
    target.write_bytes(mutated)
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))

    led = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert led["b"]["action"] == "reused"
    assert (_dispatch_count(a), _dispatch_count(b)) == (2, 1)
    assert target.read_bytes() == orig

    led_clean = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led_clean["a"]["action"], led_clean["b"]["action"]) == ("reused", "reused")
    assert (_dispatch_count(a), _dispatch_count(b)) == (2, 1)


# ------------------------------------------------------------------ O03: outcome.json damage
@pytest.mark.parametrize(
    "damage",
    ["deleted", "truncated", "malformed_json", "status_disagreement"],
)
def test_r07_o03_outcome_json_damage_blocks_reuse(tmp_path, damage):
    """O03: Missing, truncated, malformed, or status-mismatched outcome.json blocks reuse cleanly."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.5})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert _dispatch_count(a) == 1

    target = out / "a" / "outcome.json"
    if damage == "deleted":
        target.unlink()
    elif damage == "truncated":
        target.write_bytes(b'{"status":"PA')
    elif damage == "malformed_json":
        target.write_text("{not valid json", encoding="utf-8")
    elif damage == "status_disagreement":
        target.write_text(json.dumps({"status": "FAIL", "hs": 1.5}), encoding="utf-8")

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert isinstance(led["a"]["reason"], str) and 0 < len(led["a"]["reason"]) < 200
    assert _dispatch_count(a) == 2


# ------------------------------------------------------------------ O04: missing required table
def test_r07_o04_missing_required_table_blocks_reuse(tmp_path):
    """O04: Delete required scientific table while keeping PASS outcome.json -> rerun."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 2.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (out / "a" / "PTS.tab").is_file()
    (out / "a" / "PTS.tab").unlink()
    assert json.loads((out / "a" / "outcome.json").read_text(encoding="utf-8"))["status"] == "PASS"

    led = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert led["b"]["action"] == "reused"
    assert (_dispatch_count(a), _dispatch_count(b)) == (2, 1)


# ------------------------------------------------------------------ O05: table byte mutation & swap
def test_r07_o05_table_equal_length_digit_mutation_invalidates_only_affected(tmp_path):
    """O05a: Equal-length digit edit in required table with preserved mtime -> only A reruns."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 2.75, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    tab_a, tab_b = out / "a" / "PTS.tab", out / "b" / "PTS.tab"
    assert _sha256(tab_a) != _sha256(tab_b)

    st = tab_a.stat()
    orig = tab_a.read_bytes()
    mutated = orig.replace(b"1.250", b"8.250")
    assert len(mutated) == len(orig)
    tab_a.write_bytes(mutated)
    os.utime(tab_a, ns=(st.st_atime_ns, st.st_mtime_ns))

    led = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert led["b"]["action"] == "reused"
    assert (_dispatch_count(a), _dispatch_count(b)) == (2, 1)


def test_r07_o05_cross_case_table_swap_invalidates_both(tmp_path):
    """O05b: Swap two distinct cases' required tables -> both affected cases rerun."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 2.75, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    tab_a, tab_b = out / "a" / "PTS.tab", out / "b" / "PTS.tab"
    bytes_a, bytes_b = tab_a.read_bytes(), tab_b.read_bytes()
    assert _sha256(tab_a) != _sha256(tab_b)

    tab_a.write_bytes(bytes_b)
    tab_b.write_bytes(bytes_a)

    led = B.run_batch([str(a), str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led["a"]["action"], led["b"]["action"]) == ("ran", "ran")
    assert (_dispatch_count(a), _dispatch_count(b)) == (2, 2)


# ------------------------------------------------------------------ O06: empty, truncated, dir table
@pytest.mark.parametrize("corruption", ["empty", "truncated_last_row", "replaced_with_directory"])
def test_r07_o06_corrupt_or_directory_table_blocks_reuse(tmp_path, corruption):
    """O06: Empty table, truncated last row, or directory at table path prevents reuse."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    tab = out / "a" / "PTS.tab"
    if corruption == "empty":
        tab.write_bytes(b"")
    elif corruption == "truncated_last_row":
        lines = tab.read_text(encoding="utf-8").splitlines(keepends=True)
        tab.write_text("".join(lines[:-1]), encoding="utf-8")
    elif corruption == "replaced_with_directory":
        tab.unlink()
        tab.mkdir()

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert _dispatch_count(a) == 2


# ------------------------------------------------------------------ O07: optional plot & log
@pytest.mark.parametrize("edit_kind", ["remove_plot", "regenerate_plot", "edit_diagnostic_log"])
def test_r07_o07_optional_plot_and_diagnostic_log_do_not_force_rerun(tmp_path, edit_kind):
    """O07: Optional plot removal/regeneration or diagnostic log edit must not trigger scientific rerun."""
    a = _write_yaml(
        tmp_path / "a.yaml",
        {
            "name": "a",
            "hs": 1.25,
            "points": [{"name": "P", "x": 1, "y": 1}],
            "write_optional_plot": True,
            "write_diagnostic_log": True,
        },
    )
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert _dispatch_count(a) == 1

    if edit_kind == "remove_plot":
        (out / "a" / "hs_map.png").unlink()
    elif edit_kind == "regenerate_plot":
        (out / "a" / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\noptional-plot-v2-rethemed")
    elif edit_kind == "edit_diagnostic_log":
        (out / "a" / "PRINT").write_text("SWAN diagnostic log edited\n", encoding="utf-8")

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "reused"
    assert _dispatch_count(a) == 1


# ------------------------------------------------------------------ O08: request-specific outputs
def test_r07_o08_no_table_request_stays_reusable(tmp_path):
    """O08a: Request with no declared table stays reusable without a hard-coded table filename."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "map": False})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert not (out / "a" / "PTS.tab").exists()
    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "reused"
    assert _dispatch_count(a) == 1


def test_r07_o08_two_table_request_detects_missing_second_table(tmp_path):
    """O08b: Request requiring two tables detects removal of only the second required table."""
    a = _write_yaml(
        tmp_path / "a.yaml",
        {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}], "map": True},
    )
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (out / "a" / "PTS.tab").is_file() and (out / "a" / "map.tab").is_file()
    (out / "a" / "map.tab").unlink()

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert _dispatch_count(a) == 2


# ------------------------------------------------------------------ O09: inventory schema validation
@pytest.mark.parametrize(
    "defect",
    ["omit_required_entry", "duplicate_locator", "corrupt_digest", "wrong_type", "incomplete_flag"],
)
def test_r07_o09_invalid_inventory_rejected(tmp_path, defect):
    """O09: Incomplete, duplicate, corrupt-digest, wrong-type, or incomplete inventory fails closed."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    inv = _valid_inventory_entries(rd, [("PTS.tab", "required"), ("outcome.json", "required")])

    if defect == "omit_required_entry":
        inv["files"] = [f for f in inv["files"] if f["path"] != "outcome.json"]
    elif defect == "duplicate_locator":
        dup = dict(inv["files"][0])
        dup["path"] = dup["path"].lower()
        inv["files"].append(dup)
    elif defect == "corrupt_digest":
        inv["files"][0]["sha256"] = "not-a-valid-sha256"
    elif defect == "wrong_type":
        inv["files"][0]["size"] = str(inv["files"][0]["size"])
    elif defect == "incomplete_flag":
        inv["complete"] = False

    rec["outputs"] = inv
    _rebind_record(rd, rec, update_marker_sha=True, marker_outputs=["PTS.tab", "outcome.json"])

    cur = BR.current(a, _table_runner, None, 1, "a")
    reuse, why, compat, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert not reuse, f"invalid inventory ({defect}) was falsely reused: {why}"
    codes = {r["code"] for r in compat["reasons"]}
    assert "outputs_corrupt" in codes, f"expected outputs_corrupt for {defect}, got {codes} ({why})"


# ------------------------------------------------------------------ O10: digest binding & coverage
def test_r07_o10_tampered_file_and_inventory_without_marker_update_rejected(tmp_path):
    """O10a: Mutating output file AND inventory digest while leaving marker run_record_sha256 unchanged
    must be rejected by record binding."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"
    tab = rd / "PTS.tab"
    tab.write_text(tab.read_text(encoding="utf-8").replace("1.250", "9.250"), encoding="utf-8")

    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    rec["outputs"] = _valid_inventory_entries(rd, [("PTS.tab", "required"), ("outcome.json", "required")])
    _rebind_record(rd, rec, update_marker_sha=False)

    cur = BR.current(a, _table_runner, None, 1, "a")
    reuse, why, _, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert not reuse, f"tampered inventory without marker update was reused: {why}"

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert _dispatch_count(a) == 2


def test_r07_o10_valid_outer_binding_with_marker_inventory_mismatch_rejected(tmp_path):
    """O10b: Valid outer run_record_sha256 binding where marker outputs != inventory required paths
    must fail closed with outputs_corrupt."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    # Inventory only covers outcome.json, while marker lists PTS.tab + outcome.json
    rec["outputs"] = _valid_inventory_entries(rd, [("outcome.json", "required")])
    _rebind_record(rd, rec, update_marker_sha=True, marker_outputs=["PTS.tab", "outcome.json"])

    cur = BR.current(a, _table_runner, None, 1, "a")
    reuse, why, compat, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert not reuse, f"marker/inventory required mismatch was reused: {why}"
    codes = {r["code"] for r in compat["reasons"]}
    assert "outputs_corrupt" in codes, f"expected outputs_corrupt, got {codes} ({why})"


# ------------------------------------------------------------------ O11: unsafe output locators
def test_r07_o11_read_observer_catches_real_reads(tmp_path, monkeypatch):
    """O11 positive control: confirm read instrumentation intercepts real production reads."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25})
    out = tmp_path / "out"
    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"
    cur = BR.current(a, _table_runner, None, 1, "a")

    with _watch_path_reads(rd / "outcome.json", monkeypatch) as events:
        reuse, why, _, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert reuse, f"clean control failed reuse: {why}"
    assert len(events) >= 1, "read observer failed to intercept production read of outcome.json"


def test_r07_o11_read_observer_detects_relative_alias_read(tmp_path, monkeypatch):
    """O11 positive observer control: confirm _watch_path_reads catches reads via an unnormalized
    relative path alias (case/../canary_alias.txt) on every OS."""
    case = tmp_path / "case"
    case.mkdir()
    canary = tmp_path / "canary_alias.txt"
    canary.write_bytes(b"O11 alias observer canary")

    rel_alias = case / ".." / "canary_alias.txt"
    with _watch_path_reads(canary, monkeypatch) as events_rel:
        assert rel_alias.read_bytes() == b"O11 alias observer canary"
    assert len(events_rel) >= 1, "observer missed read via unnormalized relative alias"


def test_r07_o11_read_observer_detects_symlink_alias_read(tmp_path, monkeypatch):
    """O11 positive observer control: confirm _watch_path_reads catches an intentional read via a
    genuine file symlink alias. Never silently succeeds; never skips on Linux."""
    case = tmp_path / "case"
    case.mkdir()
    canary = tmp_path / "canary_sym_alias.txt"
    canary.write_bytes(b"O11 symlink observer canary")

    link = case / "alias.tab"
    try:
        link.symlink_to(canary)
    except OSError as exc:
        if not sys.platform.startswith("linux") and _is_unsupported_symlink_error(exc):
            pytest.skip(f"host cannot create file symlinks ({exc})")
        raise
    assert link.is_symlink()
    assert link.resolve(strict=True) == canary.resolve(strict=True)
    assert not link.resolve(strict=True).is_relative_to(case.resolve())
    with _watch_path_reads(canary, monkeypatch) as events_sym:
        assert link.read_bytes() == b"O11 symlink observer canary"
    assert len(events_sym) >= 1, "observer missed read via symlink alias"


def test_r07_o11_regular_in_case_file_with_same_name_accepted(tmp_path, monkeypatch):
    """O11 positive control (O11-05): a regular in-case file named escape.tab with the shared
    paired payload, valid swanagent.outputs/1 inventory, and pinned aligned marker must be
    accepted for reuse and read by the verifier."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25})
    out = tmp_path / "out"
    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"

    reg = rd / "escape.tab"
    reg.write_bytes(_O11_PAIRED_PAYLOAD)
    assert reg.is_file() and not reg.is_symlink()
    reg_bytes = reg.read_bytes()
    assert reg_bytes == _O11_PAIRED_PAYLOAD and _sha256(reg) == _O11_PAIRED_SHA256

    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    rec["outputs"] = _valid_inventory_entries(rd, [("escape.tab", "required"), ("outcome.json", "required")])
    _rebind_record(rd, rec, update_marker_sha=True, marker_outputs=["escape.tab", "outcome.json"])
    _assert_marker_pins_record(rd)

    esc_entry = next(f for f in rec["outputs"]["files"] if f["path"] == "escape.tab")
    expected_entry = {
        "path": "escape.tab",
        "role": "required",
        "size": len(_O11_PAIRED_PAYLOAD),
        "sha256": _O11_PAIRED_SHA256,
    }
    _assert_o11_paired_parity(esc_entry, expected_entry, reg_bytes, _O11_PAIRED_PAYLOAD)

    cur = BR.current(a, _table_runner, None, 1, "a")
    with _watch_path_reads(reg, monkeypatch) as reg_reads:
        reuse, why, _, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert reuse, f"regular in-case escape.tab with valid swanagent.outputs/1 inventory rejected: {why}"
    assert len(reg_reads) >= 1, "verifier did not read/hash regular required escape.tab"


def test_r07_o11_paired_payload_parity_catches_one_byte_mutation():
    """O11-05 regression: changing one byte without changing length must fail parity before verifier."""
    mutated = bytearray(_O11_PAIRED_PAYLOAD)
    mutated[0] = ord("X") if mutated[0] != ord("X") else ord("Y")
    mutated_bytes = bytes(mutated)
    assert len(mutated_bytes) == len(_O11_PAIRED_PAYLOAD) and mutated_bytes != _O11_PAIRED_PAYLOAD

    reg_entry = {
        "path": "escape.tab",
        "role": "required",
        "size": len(_O11_PAIRED_PAYLOAD),
        "sha256": _O11_PAIRED_SHA256,
    }
    mut_entry = {
        "path": "escape.tab",
        "role": "required",
        "size": len(mutated_bytes),
        "sha256": hashlib.sha256(mutated_bytes).hexdigest(),
    }
    with pytest.raises(AssertionError):
        _assert_o11_paired_parity(reg_entry, mut_entry, _O11_PAIRED_PAYLOAD, mutated_bytes)


@pytest.mark.parametrize(
    "case_id,submitted,expected,reason",
    [
        (
            "absolute_indexed",
            [{"path": "/tmp/canary"}, {"path": "outcome.json"}],
            "/tmp/canary",
            {"code": "output_unsafe_path", "field": "outputs.files[0].path", "detail": "absolute path"},
        ),
        (
            "parent_relative_indexed",
            [{"path": "../../canary"}, {"path": "outcome.json"}],
            "../../canary",
            {"code": "output_unsafe_path", "field": "outputs.files[0].path", "detail": "parent escape"},
        ),
        (
            "symlink_indexed",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            "escape.tab",
            {"code": "output_unsafe_path", "field": "outputs.files[0].path", "detail": "symlink escape"},
        ),
        (
            "sorted_position_shifted",
            sorted([{"path": "z_escape.tab"}, {"path": "a_outcome.json"}], key=lambda x: x["path"]),
            "z_escape.tab",
            {"code": "output_unsafe_path", "field": "outputs.files[1].path", "detail": "shifted index"},
        ),
    ],
    ids=["absolute_indexed", "parent_relative_indexed", "symlink_indexed", "sorted_position_shifted"],
)
def test_r07_o11_attribution_helper_accepts_valid_entries(case_id, submitted, expected, reason):
    """O11-04 helper positive control: accepts exact code + exact structured attribution."""
    matched = _assert_unsafe_path_attribution({"reasons": [reason]}, submitted, expected)
    assert matched is reason


@pytest.mark.parametrize(
    "bad_id,reasons",
    [
        (
            "wrong_entry_outcome_json",
            [{"code": "output_unsafe_path", "field": "outputs.files[1].path", "detail": "wrong file"}],
        ),
        (
            "wrong_entry_unsafe_plus_unrelated_code_on_target",
            [
                {"code": "output_unsafe_path", "field": "outputs.files[1].path"},
                {"code": "output_changed", "field": "outputs.files[0].path"},
            ],
        ),
        (
            "missing_field",
            [{"code": "output_unsafe_path", "detail": "escape.tab"}],
        ),
        (
            "out_of_bounds_index",
            [{"code": "output_unsafe_path", "field": "outputs.files[9].path"}],
        ),
        (
            "similar_suffix_escape_tab_bak",
            [{"code": "output_unsafe_path", "field": "outputs.files[2].path"}],
        ),
        (
            "wrong_code_record_corrupt",
            [{"code": "record_corrupt", "field": "outputs.files[0].path"}],
        ),
        (
            "wrong_code_output_changed",
            [{"code": "output_changed", "field": "outputs.files[0].path"}],
        ),
        (
            "no_reasons",
            [],
        ),
        (
            "extra_unrelated_unsafe_path",
            [
                {"code": "output_unsafe_path", "field": "outputs.files[0].path"},
                {"code": "output_unsafe_path", "field": "outputs.files[1].path"},
            ],
        ),
        (
            "unstructured_path_key_wrong_file",
            [{"code": "output_unsafe_path", "path": "outcome.json"}],
        ),
    ],
    ids=[
        "wrong_entry_outcome_json",
        "wrong_entry_unsafe_plus_unrelated_code_on_target",
        "missing_field",
        "out_of_bounds_index",
        "similar_suffix_escape_tab_bak",
        "wrong_code_record_corrupt",
        "wrong_code_output_changed",
        "no_reasons",
        "extra_unrelated_unsafe_path",
        "unstructured_path_key_wrong_file",
    ],
)
def test_r07_o11_attribution_helper_rejects_invalid_cases(bad_id, reasons):
    """O11-04 helper negative control: rejects wrong entry, missing/bad field, similar suffix, wrong code."""
    submitted = [{"path": "escape.tab"}, {"path": "outcome.json"}, {"path": "escape.tab.bak"}]
    with pytest.raises(AssertionError):
        _assert_unsafe_path_attribution({"reasons": reasons}, submitted, "escape.tab")


@pytest.mark.parametrize(
    "case_id,submitted,reasons,expected,err_match",
    [
        (
            "b01_missing_target",
            [{"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)exactly once|missing|not found|absent",
        ),
        (
            "b02_duplicate_indexed_target_idx0",
            [{"path": "escape.tab"}, {"path": "escape.tab"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)exactly once|duplicate|ambiguous",
        ),
        (
            "b03_indexed_trailing_lf",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path\n"}],
            "escape.tab",
            r"(?i)unrecognized|ambiguous|malformed|syntax",
        ),
        (
            "b04_duplicate_nonadjacent_idx0",
            [{"path": "escape.tab"}, {"path": "outcome.json"}, {"path": "escape.tab"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)exactly once|duplicate|ambiguous",
        ),
        (
            "b05_duplicate_indexed_idx1",
            [{"path": "escape.tab"}, {"path": "escape.tab"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[1].path"}],
            "escape.tab",
            r"(?i)exactly once|duplicate|ambiguous",
        ),
        (
            "b05_duplicate_nonadjacent",
            [{"path": "escape.tab"}, {"path": "outcome.json"}, {"path": "escape.tab"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[2].path"}],
            "escape.tab",
            r"(?i)exactly once|duplicate|ambiguous",
        ),
        (
            "b06_indexed_trailing_crlf",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path\r\n"}],
            "escape.tab",
            r"(?i)unrecognized|ambiguous|malformed|syntax",
        ),
        (
            "b06_indexed_trailing_space",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path "}],
            "escape.tab",
            r"(?i)unrecognized|ambiguous|malformed|syntax",
        ),
        (
            "b06_indexed_trailing_junk",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path.extra"}],
            "escape.tab",
            r"(?i)unrecognized|ambiguous|malformed|syntax",
        ),
        (
            "b07_missing_path_key",
            [{"role": "required"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)malformed|non-empty string|path",
        ),
        (
            "b07_non_string_path",
            [{"path": 123}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)malformed|non-empty string|path",
        ),
        (
            "b07_malformed_entry_non_dict",
            ["escape.tab", {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
            r"(?i)malformed|dict",
        ),
        (
            "b09_sorted_wrong_index_0",
            sorted([{"path": "z_escape.tab"}, {"path": "a_outcome.json"}], key=lambda x: x["path"]),
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "z_escape.tab",
            r"(?i)wrong|unrelated",
        ),
        (
            "b10_duplicate_unsafe_reasons",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [
                {"code": "output_unsafe_path", "field": "outputs.files[0].path"},
                {"code": "output_unsafe_path", "field": "outputs.files[0].path"},
            ],
            "escape.tab",
            r"(?i)exactly one",
        ),
        (
            "c01_bare_indexed_field_rejected",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0]"}],
            "escape.tab",
            r"(?i)unrecognized|malformed|syntax",
        ),
        (
            "c02_direct_locator_field_rejected",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.escape.tab"}],
            "escape.tab",
            r"(?i)unrecognized|malformed|syntax",
        ),
    ],
    ids=[
        "b01_missing_target",
        "b02_duplicate_indexed_target_idx0",
        "b03_indexed_trailing_lf",
        "b04_duplicate_nonadjacent_idx0",
        "b05_duplicate_indexed_idx1",
        "b05_duplicate_nonadjacent",
        "b06_indexed_trailing_crlf",
        "b06_indexed_trailing_space",
        "b06_indexed_trailing_junk",
        "b07_missing_path_key",
        "b07_non_string_path",
        "b07_malformed_entry_non_dict",
        "b09_sorted_wrong_index_0",
        "b10_duplicate_unsafe_reasons",
        "c01_bare_indexed_field_rejected",
        "c02_direct_locator_field_rejected",
    ],
)
def test_r07_o11_attribution_lookup_and_uniqueness_rejected(case_id, submitted, reasons, expected, err_match):
    """O11-04B/04C negative controls: reject missing/duplicate targets, malformed entries,
    trailing LF/CRLF/space/junk, and prohibited non-canonical field forms."""
    with pytest.raises(AssertionError, match=err_match):
        _assert_unsafe_path_attribution({"reasons": reasons}, submitted, expected)


@pytest.mark.parametrize(
    "case_id,submitted,reasons,expected",
    [
        (
            "b08_valid_indexed_path_unique",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "escape.tab",
        ),
        (
            "b08_valid_indexed_path_absolute",
            [{"path": "/tmp/canary"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "/tmp/canary",
        ),
        (
            "b08_valid_indexed_path_parent_rel",
            [{"path": "../../canary"}, {"path": "outcome.json"}],
            [{"code": "output_unsafe_path", "field": "outputs.files[0].path"}],
            "../../canary",
        ),
        (
            "b09_sorted_index_1_accepted",
            sorted([{"path": "z_escape.tab"}, {"path": "a_outcome.json"}], key=lambda x: x["path"]),
            [{"code": "output_unsafe_path", "field": "outputs.files[1].path"}],
            "z_escape.tab",
        ),
        (
            "b10_valid_unsafe_plus_unrelated_info",
            [{"path": "escape.tab"}, {"path": "outcome.json"}],
            [
                {"code": "info_version", "field": "solver.version", "detail": "41.51AB"},
                {"code": "output_unsafe_path", "field": "outputs.files[0].path"},
            ],
            "escape.tab",
        ),
    ],
    ids=[
        "b08_valid_indexed_path_unique",
        "b08_valid_indexed_path_absolute",
        "b08_valid_indexed_path_parent_rel",
        "b09_sorted_index_1_accepted",
        "b10_valid_unsafe_plus_unrelated_info",
    ],
)
def test_r07_o11_attribution_lookup_and_uniqueness_accepted(case_id, submitted, reasons, expected):
    """O11-04B positive controls (B08-B10): accept unique direct/indexed forms and unrelated info."""
    matched = _assert_unsafe_path_attribution({"reasons": reasons}, submitted, expected)
    assert matched["code"] == "output_unsafe_path"


@pytest.mark.parametrize("locator_kind", ["absolute", "parent_relative"])
def test_r07_o11_unsafe_output_locator_in_marker_rejected(tmp_path, monkeypatch, locator_kind):
    """O11a (marker-level): Absolute or parent-relative output locators in batch_done.json rejected
    by batchrecord.prior before any canary read or modification."""
    canary = tmp_path / "canary.txt"
    canary.write_text("DO_NOT_TRUST_EXTERNAL_CANARY", encoding="utf-8")
    canary_before = canary.read_bytes()

    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25})
    out = tmp_path / "out"
    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)

    rd = out / "a"
    marker_path = rd / BR.DONE
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    unsafe = str(canary.resolve()) if locator_kind == "absolute" else "../../canary.txt"
    marker["outputs"] = ["outcome.json", unsafe]
    BR.write_marker(rd, marker)

    with _watch_path_reads(canary, monkeypatch) as canary_reads:
        rec, problems, _, why = BR.prior(rd, "a")
    assert canary_reads == [], f"canary was accessed during marker validation: {canary_reads}"
    assert canary.read_bytes() == canary_before
    assert problems, f"batchrecord.prior accepted unsafe {locator_kind} marker locator {unsafe!r}: {why}"
    assert "safe relative" in why.lower() or "unsafe" in why.lower(), f"unexpected marker diagnostic: {why}"


@pytest.mark.parametrize("locator_kind", ["absolute", "parent_relative", "symlink_escape"])
def test_r07_o11_unsafe_output_locator_in_inventory_rejected(tmp_path, monkeypatch, locator_kind):
    """O11b (inventory-level, O11-04 + O11-05): Absolute, parent-relative, or symlink-escape paths
    in run_record.outputs with aligned marker required paths must be rejected specifically via
    output_unsafe_path attributed to the exact offending entry, with zero external canary reads."""
    canary = tmp_path / "canary_inv.txt"
    canary.write_bytes(_O11_PAIRED_PAYLOAD)
    canary_before = canary.read_bytes()
    canary_sha = _sha256(canary)
    assert canary_before == _O11_PAIRED_PAYLOAD and canary_sha == _O11_PAIRED_SHA256

    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25})
    out = tmp_path / "out"
    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"

    if locator_kind == "absolute":
        unsafe_path = str(canary.resolve())
        entry_role = "restart"      # keeps marker required == inventory required == ["outcome.json"]
        marker_outs = ["outcome.json"]
    elif locator_kind == "parent_relative":
        unsafe_path = "../../canary_inv.txt"
        entry_role = "restart"      # keeps marker required == inventory required == ["outcome.json"]
        marker_outs = ["outcome.json"]
    else:
        link = rd / "escape.tab"
        try:
            link.symlink_to(canary)
        except OSError as exc:
            if not sys.platform.startswith("linux") and _is_unsupported_symlink_error(exc):
                pytest.skip(f"host cannot create file symlinks ({exc})")
            raise
        assert link.is_symlink()
        assert link.resolve(strict=True) == canary.resolve(strict=True)
        assert not link.resolve(strict=True).is_relative_to(rd.resolve())
        unsafe_path = "escape.tab"  # syntactically safe relative name in BOTH marker and inventory
        entry_role = "required"
        marker_outs = ["escape.tab", "outcome.json"]

    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    inv = _valid_inventory_entries(rd, [("outcome.json", "required")])
    unsafe_entry = {
        "path": unsafe_path,
        "role": entry_role,
        "size": len(canary_before),
        "sha256": canary_sha,
    }
    if locator_kind == "symlink_escape":
        regular_expected = {
            "path": "escape.tab",
            "role": "required",
            "size": len(_O11_PAIRED_PAYLOAD),
            "sha256": _O11_PAIRED_SHA256,
        }
        _assert_o11_paired_parity(regular_expected, unsafe_entry, _O11_PAIRED_PAYLOAD, canary_before)

    inv["files"].append(unsafe_entry)
    inv["files"].sort(key=lambda x: x["path"])
    rec["outputs"] = inv
    _rebind_record(rd, rec, update_marker_sha=True, marker_outputs=marker_outs)
    _assert_marker_pins_record(rd)

    cur = BR.current(a, _table_runner, None, 1, "a")
    with _watch_path_reads(canary, monkeypatch) as canary_reads:
        reuse, why, compat, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert canary_reads == [], f"canary was read for {locator_kind}: {canary_reads}"
    assert canary.read_bytes() == canary_before and _sha256(canary) == canary_sha
    assert not reuse, f"unsafe inventory locator ({locator_kind}) was reused: {why}"
    _assert_unsafe_path_attribution(compat, inv["files"], unsafe_path)


# ------------------------------------------------------------------ O12: legacy & interrupted
def test_r07_o12_legacy_v1_and_failed_and_interrupted_never_reused(tmp_path):
    """O12a: Legacy v1 record, failed attempt, and interrupted partial attempt must all rerun."""
    out = tmp_path / "out"

    # 1. Legacy v1 marker without input/output identity
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.0})
    (out / "a").mkdir(parents=True)
    (out / "a" / BR.DONE).write_text(json.dumps({"status": "PASS", "minutes": 1.0}), encoding="utf-8")
    (out / "a" / "outcome.json").write_text(json.dumps({"status": "PASS", "hs": 1.0}), encoding="utf-8")

    # 2. Failed attempt with partial output
    b = _write_yaml(tmp_path / "b.yaml", {"name": "b", "hs": 1.0})
    (tmp_path / "b.mode").write_text("FAIL", encoding="utf-8")
    led_fail = B.run_batch([str(b)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led_fail["b"]["status"] == "FAIL"
    (tmp_path / "b.mode").write_text("PASS", encoding="utf-8")

    # 3. Interrupted attempt with partial output and no marker
    c = _write_yaml(tmp_path / "c.yaml", {"name": "c", "hs": 1.0})
    (out / "c").mkdir(parents=True)
    (out / "c" / "outcome.json").write_text('{"status":"PA', encoding="utf-8")

    led = B.run_batch([str(a), str(b), str(c)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led["a"]["action"], led["b"]["action"], led["c"]["action"]) == ("ran", "ran", "ran")
    assert Path(led["b"]["previous"]).is_dir()
    assert json.loads((Path(led["b"]["previous"]) / "outcome.json").read_text(encoding="utf-8"))["status"] == "FAIL"


def test_r07_o12_v3_null_outputs_reruns_with_outputs_unrecorded(tmp_path):
    """O12b: Valid v3 record written before RUN-07 (outputs: null) must rerun once with
    outputs_unrecorded, keeping old folder under _previous/ (no retroactive blessing)."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.0, "points": [{"name": "P", "x": 1, "y": 1}]})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    rd = out / "a"
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    rec["outputs"] = None
    _rebind_record(rd, rec, update_marker_sha=True, marker_outputs=["outcome.json"])

    cur = BR.current(a, _table_runner, None, 1, "a")
    reuse, why, compat, _ = BR.decide(rd, "a", cur, B.ACCEPT, False)
    assert not reuse, f"v3 record with outputs=null was falsely reused: {why}"
    codes = {r["code"] for r in compat["reasons"]}
    assert "outputs_unrecorded" in codes, f"expected outputs_unrecorded, got {codes} ({why})"

    led = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led["a"]["action"] == "ran"
    assert "outputs_unrecorded" in (led["a"].get("reasons") or [])
    assert Path(led["a"]["previous"]).is_dir()
    assert _dispatch_count(a) == 2


# ------------------------------------------------------------------ O13: parent restart & child input
def test_r07_o13_parent_restart_change_invalidates_child_not_unrelated(tmp_path):
    """O13: Parent hotfile is role='restart' (not needed to reuse parent); child consumes parent's
    hotfile as an input (RUN-01). Mutating parent.hot invalidates child while unrelated & parent stay reusable."""
    out = tmp_path / "out"
    parent = _write_yaml(
        tmp_path / "parent.yaml",
        {"name": "parent", "hs": 1.0, "make_hot": True},
    )
    other = _write_yaml(tmp_path / "other.yaml", {"name": "other", "hs": 2.0})

    # Run parent + other first so parent.hot exists on disk for child's input path.
    led1 = B.run_batch([str(parent), str(other)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led1["parent"]["action"], led1["other"]["action"]) == ("ran", "ran")
    hotfile = out / "parent" / "parent.hot"
    assert hotfile.is_file()

    child = _write_yaml(
        tmp_path / "child.yaml",
        {"name": "child", "hs": 1.0, "restart_input": {"file": str(hotfile)}},
    )
    led2 = B.run_batch([str(parent), str(child), str(other)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led2["parent"]["action"], led2["child"]["action"], led2["other"]["action"]) == ("reused", "ran", "reused")

    led3 = B.run_batch([str(parent), str(child), str(other)], out, jobs=1, runner=_table_runner, **QUIET)
    assert (led3["parent"]["action"], led3["child"]["action"], led3["other"]["action"]) == ("reused", "reused", "reused")

    # Mutate parent's restart hotfile -> child MUST rerun (input_changed); unrelated & parent stay reused.
    hotfile.write_text("SWAN HOTFILE v2 MUTATED\n", encoding="utf-8")
    led4 = B.run_batch([str(parent), str(child), str(other)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led4["child"]["action"] == "ran"
    assert "input_changed" in (led4["child"].get("reasons") or [])
    assert led4["other"]["action"] == "reused"
    assert led4["parent"]["action"] == "reused"


# ------------------------------------------------------------------ O14: read error & failed recovery
def test_r07_o14_read_error_and_failed_recovery_then_clean_reuse(tmp_path, monkeypatch):
    """O14: Verification read error blocks stale PASS reuse; failed recovery preserves evidence;
    subsequent clean recovery runs once and reuses cleanly."""
    a = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.5})
    out = tmp_path / "out"

    B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert _dispatch_count(a) == 1
    good_outcome = (out / "a" / "outcome.json").read_bytes()

    real_read_text = Path.read_text
    real_read_bytes = Path.read_bytes
    target = (out / "a" / "outcome.json").resolve()

    def failing_read_text(self, *args, **kwargs):
        if self.resolve() == target:
            raise PermissionError("simulated read error on outcome.json")
        return real_read_text(self, *args, **kwargs)

    def failing_read_bytes(self, *args, **kwargs):
        if self.resolve() == target:
            raise PermissionError("simulated read error on outcome.json")
        return real_read_bytes(self, *args, **kwargs)

    (tmp_path / "a.mode").write_text("raise", encoding="utf-8")
    monkeypatch.setattr(Path, "read_text", failing_read_text)
    monkeypatch.setattr(Path, "read_bytes", failing_read_bytes)
    led_err = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    monkeypatch.undo()

    assert led_err["a"]["action"] == "error"
    assert _dispatch_count(a) == 2
    assert (Path(led_err["a"]["previous"]) / "outcome.json").read_bytes() == good_outcome
    assert not (out / "a" / BR.DONE).exists()

    (tmp_path / "a.mode").write_text("PASS", encoding="utf-8")
    led_rec = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led_rec["a"]["action"] == "ran"
    assert _dispatch_count(a) == 3

    led_reuse = B.run_batch([str(a)], out, jobs=1, runner=_table_runner, **QUIET)
    assert led_reuse["a"]["action"] == "reused"
    assert _dispatch_count(a) == 3


# ------------------------------------------------------------------ O15: bundle portability & post-restore tamper
def _make_o15_bundle(tmp_path: Path, as_zip: bool) -> dict:
    """Create a real reusable case via run_batch, export it, and verify the bundle."""
    req_path = _write_yaml(tmp_path / "a.yaml", {"name": "a", "hs": 1.25})
    out_root = tmp_path / "orig_out"
    led1 = B.run_batch([str(req_path)], out_root, jobs=1, runner=_o15_runner, **QUIET)
    assert led1["a"]["action"] == "ran" and led1["a"]["status"] == "PASS"
    led2 = B.run_batch([str(req_path)], out_root, jobs=1, runner=_o15_runner, **QUIET)
    assert led2["a"]["action"] == "reused" and led2["a"]["status"] == "PASS"

    case_dir = out_root / "a"
    bundle_target = tmp_path / ("portable.zip" if as_zip else "portable_dir")
    BU.export_bundle([case_dir], bundle_target, zip_archive=as_zip, include_large_data=True)
    ver = BU.verify_bundle(bundle_target)
    assert ver["ok"], ver
    return {
        "req": req_path,
        "case_dir": case_dir,
        "bundle": bundle_target,
        "record_sha": _sha256(case_dir / RR.NAME),
        "marker_sha": _sha256(case_dir / BR.DONE),
        "bathy_sha": _sha256(case_dir / "bathy.bot"),
        "tab_sha": _sha256(case_dir / "PTS.tab"),
    }


def _locate_restored_case(restored_root: Path) -> tuple[Path, Path]:
    """Identify the restored case folder and PTS.tab via the restored manifest.json."""
    manifest = json.loads((restored_root / "manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    tab_entries = [e for e in files if str(e.get("bundle_path") or "").endswith("/PTS.tab")]
    assert len(tab_entries) == 1, tab_entries
    restored_tab = (restored_root / tab_entries[0]["bundle_path"]).resolve()
    assert restored_root.resolve() in restored_tab.parents
    assert restored_tab.is_file()
    return restored_tab.parent, restored_tab


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_r07_o15_bundle_clean_control(tmp_path, as_zip):
    """O15a (clean control): Export, verify, and restore produce an intact, reusable restored case."""
    ctx = _make_o15_bundle(tmp_path, as_zip)
    restored = tmp_path / "restored_clean"
    res = BU.restore_bundle(ctx["bundle"], restored)
    assert res["ok"] and res["ready_to_run"], res

    restored_case, restored_tab = _locate_restored_case(restored)
    assert restored_case != ctx["case_dir"].resolve()
    assert _sha256(restored_case / RR.NAME) == ctx["record_sha"]
    assert _sha256(restored_case / BR.DONE) == ctx["marker_sha"]
    assert _sha256(restored_tab) == ctx["tab_sha"]

    cur = BR.current(ctx["req"], _o15_runner, None, 1, "a")
    reuse, why, _, _ = BR.decide(restored_case, "a", cur, B.ACCEPT, False)
    assert reuse, f"clean restored case should be reusable: {why}"


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_r07_o15_restored_output_tamper_rejected(tmp_path, as_zip):
    """O15b (restored output): Mutating only Hsig in restored PTS.tab leaves archive and inputs
    valid, while output integrity rejects reuse with output_changed."""
    ctx = _make_o15_bundle(tmp_path, as_zip)
    restored = tmp_path / "restored_out_tamper"
    res = BU.restore_bundle(ctx["bundle"], restored)
    assert res["ok"] and res["ready_to_run"], res

    restored_case, restored_tab = _locate_restored_case(restored)
    info = _mutate_hsig_in_swan_table(restored_tab, delta=1.0)
    assert info["old_hsig"] != info["new_hsig"]

    # Original archive still verifies and restored inputs/record/marker remain byte-exact.
    assert BU.verify_bundle(ctx["bundle"])["ok"]
    assert _sha256(restored_case / "bathy.bot") == ctx["bathy_sha"]
    assert _sha256(restored_case / RR.NAME) == ctx["record_sha"]
    assert _sha256(restored_case / BR.DONE) == ctx["marker_sha"]

    cur = BR.current(ctx["req"], _o15_runner, None, 1, "a")
    reuse, why, compat, _ = BR.decide(restored_case, "a", cur, B.ACCEPT, False)
    assert not reuse, f"tampered restored PTS.tab was falsely reused: {why}"
    codes = {r["code"] for r in compat["reasons"]}
    assert "output_changed" in codes, f"expected output_changed on restored PTS.tab, got {codes} ({why})"


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_r07_o15_restored_input_tamper_blocks_readiness(tmp_path, as_zip):
    """O15c (restored input): Mutating restored bathy.bot blocks check_restored_inputs despite valid marker."""
    ctx = _make_o15_bundle(tmp_path, as_zip)
    restored = tmp_path / "restored_in_tamper"
    res = BU.restore_bundle(ctx["bundle"], restored)
    assert res["ok"] and res["ready_to_run"], res

    restored_case, _ = _locate_restored_case(restored)
    (restored_case / "bathy.bot").write_text("99.0 99.0\n99.0 99.0\n", encoding="utf-8")
    chk = BU.check_restored_inputs(restored)
    assert not chk["ok"] and not chk["ready_to_run"]
    assert BU.verify_bundle(ctx["bundle"])["ok"]


@pytest.mark.parametrize("as_zip", [False, True], ids=["folder", "zip"])
def test_r07_o15_archive_output_tamper_fails_verify(tmp_path, as_zip):
    """O15d (archive output): Tampering PTS.tab in a disposable copy of the bundle fails verify_bundle
    while the clean original bundle stays intact."""
    ctx = _make_o15_bundle(tmp_path, as_zip)
    if as_zip:
        bad_zip = tmp_path / "tampered_copy.zip"
        with zipfile.ZipFile(ctx["bundle"], "r") as zin, zipfile.ZipFile(bad_zip, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.endswith("/PTS.tab"):
                    data = data.replace(b"1.25000", b"9.25000")
                zout.writestr(item, data)
        assert not BU.verify_bundle(bad_zip)["ok"]
    else:
        bad_dir = tmp_path / "tampered_copy_dir"
        shutil.copytree(ctx["bundle"], bad_dir)
        bundled_tab = next(bad_dir.rglob("PTS.tab"))
        _mutate_hsig_in_swan_table(bundled_tab, delta=1.0)
        assert not BU.verify_bundle(bad_dir)["ok"]
    assert BU.verify_bundle(ctx["bundle"])["ok"]


# ------------------------------------------------------------------ O16: Hsig selector offline tests + live SWAN
@pytest.mark.parametrize(
    "variant,content,expected_old,expected_unchanged",
    [
        (
            "with_depth_lf",
            "% Run: flat\n%       Xp            Yp            Depth         Hsig\n"
            "  2000.0000     2000.0000       50.0000       1.00284\n",
            "1.00284",
            {"Xp": "2000.0000", "Yp": "2000.0000", "Depth": "50.0000"},
        ),
        (
            "without_depth_lf",
            "% Xp Yp Hsig Tps\n2000.0 2000.0 1.250 8.000\n",
            "1.250",
            {"Xp": "2000.0", "Yp": "2000.0", "Tps": "8.000"},
        ),
        (
            "rearranged_columns_crlf",
            "% Hsig Xp Yp Depth\r\n% [m] [m] [m] [m]\r\n1.500 100.0 200.0 25.00\r\n",
            "1.500",
            {"Xp": "100.0", "Yp": "200.0", "Depth": "25.00"},
        ),
        (
            "repeated_numeric_tokens",
            "% Xp Yp Depth Hsig\n2000.0 2000.0 1.500 1.500\n",
            "1.500",
            {"Xp": "2000.0", "Yp": "2000.0", "Depth": "1.500"},
        ),
    ],
    ids=["with_depth_lf", "without_depth_lf", "rearranged_columns_crlf", "repeated_numeric_tokens"],
)
def test_r07_o16_hsig_selector_mutates_only_hsig_preserves_format(
    tmp_path, variant, content, expected_old, expected_unchanged
):
    """O16 offline selector control: locates Hsig by header, mutates only its token span,
    preserves CRLF/LF and identical sibling numeric values."""
    tab = tmp_path / f"{variant}.tab"
    tab.write_bytes(content.encode("utf-8"))
    had_crlf = b"\r\n" in tab.read_bytes()

    info = _mutate_hsig_in_swan_table(tab, delta=1.0)
    assert info["old_hsig"] == expected_old
    assert info["new_hsig"] != expected_old
    for k, v in expected_unchanged.items():
        assert info["fields_after"][k] == v
    assert (b"\r\n" in tab.read_bytes()) == had_crlf


@pytest.mark.parametrize(
    "bad_kind,content",
    [
        ("missing_hsig", "% Xp Yp Depth Tps\n2000.0 2000.0 50.0 8.0\n"),
        ("duplicate_hsig", "% Xp Hsig Depth Hsig\n2000.0 1.0 50.0 1.0\n"),
        ("non_numeric_hsig", "% Xp Yp Depth Hsig\n2000.0 2000.0 50.0 NaN\n"),
        ("too_few_columns", "% Xp Yp Depth Hsig\n2000.0 2000.0\n"),
        ("absent_data_row", "% Xp Yp Depth Hsig\n% [m] [m] [m] [m]\n"),
    ],
    ids=["missing_hsig", "duplicate_hsig", "non_numeric_hsig", "too_few_columns", "absent_data_row"],
)
def test_r07_o16_hsig_selector_rejects_invalid_tables(tmp_path, bad_kind, content):
    """O16 offline selector negative control: rejects missing/duplicate Hsig, malformed or absent rows."""
    tab = tmp_path / f"{bad_kind}.tab"
    tab.write_bytes(content.encode("utf-8"))
    with pytest.raises(ValueError):
        _mutate_hsig_in_swan_table(tab, delta=1.0)


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_o16_live_swan_output_table_mutation(tmp_path):
    """O16: Real SWAN flat propagation run: ran -> reused -> mutate ONLY Hsig (not Depth) -> ran -> reused,
    with an unaffected control case staying reused."""
    flat_req = _write_yaml(
        tmp_path / "flat.yaml",
        {
            "name": "flat",
            "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50},
            "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation",
            "points": [{"name": "C", "x": 2000, "y": 2000}],
            "map": False,
        },
    )
    ctrl_req = _write_yaml(
        tmp_path / "ctrl.yaml",
        {
            "name": "ctrl",
            "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50},
            "waves": {"hs": 1.2, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation",
            "points": [{"name": "C", "x": 2000, "y": 2000}],
            "map": False,
        },
    )
    out = tmp_path / "out"

    led1 = B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=_live_swan_runner, **QUIET
    )
    assert (led1["flat"]["action"], led1["ctrl"]["action"]) == ("ran", "ran")
    assert led1["flat"]["status"] == "PASS" and led1["ctrl"]["status"] == "PASS"
    assert (_dispatch_count(flat_req), _dispatch_count(ctrl_req)) == (1, 1)

    led2 = B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=_live_swan_runner, **QUIET
    )
    assert (led2["flat"]["action"], led2["ctrl"]["action"]) == ("reused", "reused")
    assert (_dispatch_count(flat_req), _dispatch_count(ctrl_req)) == (1, 1)

    # Locate declared point table unambiguously by name; preserve control bytes.
    tab_candidates = sorted((out / "flat").glob("*.tab"))
    assert len(tab_candidates) == 1 and tab_candidates[0].name == "flat_pts.tab", tab_candidates
    tab = tab_candidates[0]
    ctrl_tab = out / "ctrl" / "ctrl_pts.tab"
    assert ctrl_tab.is_file()
    ctrl_before = ctrl_tab.read_bytes()
    orig_bytes = tab.read_bytes()

    info = _mutate_hsig_in_swan_table(tab, delta=1.0)
    assert "Depth" in info["header"]
    assert info["fields_after"]["Depth"] == info["fields_before"]["Depth"]
    assert float(info["fields_before"]["Hsig"]) != float(info["fields_after"]["Hsig"])

    led3 = B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=_live_swan_runner, **QUIET
    )
    assert led3["flat"]["action"] == "ran", (
        f"mutated SWAN Hsig ({info['old_hsig']} -> {info['new_hsig']}, Depth unchanged {info['fields_after']['Depth']}) "
        f"in {tab.name} was falsely reused: {led3['flat']}"
    )
    assert "output_changed" in (led3["flat"].get("reasons") or [])
    assert led3["ctrl"]["action"] == "reused"
    assert ctrl_tab.read_bytes() == ctrl_before
    assert (_dispatch_count(flat_req), _dispatch_count(ctrl_req)) == (2, 1)
    assert tab.read_bytes() == orig_bytes

    led4 = B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=_live_swan_runner, **QUIET
    )
    assert (led4["flat"]["action"], led4["ctrl"]["action"]) == ("reused", "reused")
    assert (_dispatch_count(flat_req), _dispatch_count(ctrl_req)) == (2, 1)
