"""RUN-07 R07-01B pre-inventory content-damage regression tests (Antigravity test handoff).

Base: PR #123 head 181323a81a63cf35af495da326ad0a3861a4b39de8d66189b4549373f2525685.
Scope: tests only (D01-D12). Leaves tests/test_run07_outputs.py and
tests/test_run07_prepublication.py unchanged.

Interception boundary:
- Top-level picklable wrappers invoke the genuine producer (`_live_swan_runner` or offline
  planned-deck runner), capture original output bytes/SHA-256/mtime outside the case folder,
  and mutate ONLY the declared output file AFTER the producer returns and BEFORE
  `batchrecord.inventory()` first hashes it.
- Hsig mutations use `test_run07_outputs._mutate_hsig_in_swan_table` (header-based column
  selection, preserving Depth, total length, and line endings without hardcoded offsets).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import runrecord as RR
import test_run07_outputs as t
import test_run07_prepublication as p


# ------------------------------------------------------------------ Helpers
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _flat_request(tmp_path: Path, name: str = "flat", *, hs: float = 1.0, map_out: bool = False) -> Path:
    return t._write_yaml(
        tmp_path / f"{name}.yaml",
        {
            "name": name,
            "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50},
            "waves": {"hs": hs, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation",
            "points": [{"name": "C", "x": 2000, "y": 2000}],
            "map": map_out,
        },
    )


def _truncate_final_numeric_row(raw: bytes) -> bytes:
    """Cut the final non-empty numeric data row mid-row while retaining the header (OS-agnostic)."""
    lines = raw.decode("utf-8").splitlines(keepends=True)
    data_indices = [i for i, ln in enumerate(lines) if ln.strip() and not ln.lstrip().startswith("%")]
    assert data_indices, "expected at least one numeric data row in SWAN table"
    last_idx = data_indices[-1]
    row = lines[last_idx]
    cut = max(1, len(row.rstrip("\r\n")) // 2)
    lines[last_idx] = row[:cut]
    out = "".join(lines).encode("utf-8")
    assert 0 < len(out) < len(raw)
    return out


def _setup_preinv_damage(req: Path, mode: str, target_rel: str = "flat_pts.tab") -> Path:
    """Write external damage config outside the case folder; returns saved original-bytes path."""
    saved = req.parent / f"{req.stem}_original.bin"
    cfg = req.parent / f"{req.stem}.preinv.json"
    cfg.write_text(
        json.dumps(
            {
                "mode": mode,
                "target": target_rel,
                "saved": str(saved),
                "meta": str(req.parent / f"{req.stem}_preinv_meta.json"),
            }
        ),
        encoding="utf-8",
    )
    return saved


def _verify_repaired_record_and_marker(rd: Path, expected_rel: str, expected_bytes: bytes) -> None:
    """Verify repaired marker pins exact run_record.json bytes and inventory matches restored file."""
    t._assert_marker_pins_record(rd)
    marker = json.loads((rd / BR.DONE).read_text(encoding="utf-8"))
    assert expected_rel in marker["outputs"], marker["outputs"]
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    item = next((e for e in rec["outputs"]["files"] if e["path"] == expected_rel), None)
    assert item is not None and item["role"] == "required", rec["outputs"]["files"]
    actual = (rd / expected_rel).read_bytes()
    assert actual == expected_bytes
    assert item["size"] == len(expected_bytes)
    assert item["sha256"] == hashlib.sha256(expected_bytes).hexdigest()


# ------------------------------------------------------------------ Top-level picklable wrappers
def _live_preinv_wrapper(req, rundir, threads, timeout, plot, theme=None):
    """Real SWAN wrapper that applies one-shot pre-inventory damage when configured outside case."""
    result = t._live_swan_runner(req, rundir, threads, timeout, plot, theme)
    req_p = Path(req)
    cfg_path = req_p.parent / f"{req_p.stem}.preinv.json"
    if not cfg_path.is_file():
        return result

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    mode = cfg["mode"]
    saved = Path(cfg["saved"])
    meta_path = Path(cfg["meta"])
    if mode == "none" or saved.exists():
        return result

    target = Path(rundir) / cfg["target"]
    assert target.is_file() and target.stat().st_size > 0, f"expected nonempty {target}"
    st_before = target.stat()
    orig_raw = target.read_bytes()
    orig_sha = hashlib.sha256(orig_raw).hexdigest()
    saved.write_bytes(orig_raw)

    meta = {
        "mode": mode,
        "target": cfg["target"],
        "orig_size": len(orig_raw),
        "orig_sha256": orig_sha,
        "orig_mtime_ns": st_before.st_mtime_ns,
    }

    if mode == "empty":
        target.write_bytes(b"")
    elif mode == "truncated":
        target.write_bytes(_truncate_final_numeric_row(orig_raw))
    elif mode in ("same_size_hsig", "same_size_hsig_mtime"):
        info = t._mutate_hsig_in_swan_table(target, delta=1.0)
        assert "Depth" in info["header"]
        assert info["fields_after"]["Depth"] == info["fields_before"]["Depth"]
        assert len(target.read_bytes()) == len(orig_raw)
        meta["hsig_before"] = info["old_hsig"]
        meta["hsig_after"] = info["new_hsig"]
        meta["depth"] = info["fields_after"]["Depth"]
        if mode == "same_size_hsig_mtime":
            os.utime(target, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
            assert target.stat().st_mtime_ns == st_before.st_mtime_ns
    elif mode == "optional_edit":
        (Path(rundir) / "optional_note.log").write_text("optional diagnostic log\n", encoding="utf-8")
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        return result
    else:
        raise ValueError(f"unknown preinv mode {mode!r}")

    assert target.is_file()
    mut_raw = target.read_bytes()
    mut_sha = hashlib.sha256(mut_raw).hexdigest()
    assert mut_sha != orig_sha
    meta["mut_size"] = len(mut_raw)
    meta["mut_sha256"] = mut_sha
    meta["mut_mtime_ns"] = target.stat().st_mtime_ns
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return result


_live_preinv_wrapper.bindings = t.PL.plan_bindings


def _offline_preinv_wrapper(req, rundir, threads, timeout, plot, theme=None):
    """Fast solver-free planned-deck runner with optional one-shot pre-inventory damage."""
    result = p._deck_clean_runner(req, rundir, threads, timeout, plot, theme)
    req_p = Path(req)
    cfg_path = req_p.parent / f"{req_p.stem}.preinv.json"
    if not cfg_path.is_file():
        return result
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    mode = cfg["mode"]
    saved = Path(cfg["saved"])
    if mode == "none" or saved.exists():
        return result

    target = Path(rundir) / cfg["target"]
    assert target.is_file() and target.stat().st_size > 0
    orig_raw = target.read_bytes()
    saved.write_bytes(orig_raw)
    if mode == "empty":
        target.write_bytes(b"")
    elif mode == "optional_edit":
        (Path(rundir) / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\noptional-v1")
    else:
        raise ValueError(f"unsupported offline mode {mode!r}")
    return result


_offline_preinv_wrapper.bindings = p._deck_bindings
_offline_preinv_wrapper.solver = t._fixture_solver


def _offline_no_evidence_runner(req, rundir, threads, timeout, plot, theme=None):
    """Negative planned-deck runner that deliberately omits 'produced' evidence (tests no-fallback)."""
    res = p._deck_clean_runner(req, rundir, threads, timeout, plot, theme)
    return res["status"] if isinstance(res, dict) else res


_offline_no_evidence_runner.bindings = p._deck_bindings
_offline_no_evidence_runner.solver = t._fixture_solver


# ------------------------------------------------------------------ D01-D04: real SWAN pre-inventory damage
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d01_live_swan_empty_table_before_inventory(tmp_path):
    """D01: Real SWAN flat_pts.tab emptied (0 B) before inventory -> no trusted PASS, clean retry
    restores exact bytes, then reuses."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_preinv_damage(req, "empty", "flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    original = saved.read_bytes()
    assert len(original) > 0

    second = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert second["action"] == "ran", f"empty pre-inventory flat_pts.tab was falsely reused: first={first} second={second}"
    assert second["status"] == "PASS"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", original)

    third = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert third["action"] == "reused" and third["status"] == "PASS"
    assert t._dispatch_count(req) == 2


@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d02_live_swan_truncated_row_before_inventory(tmp_path):
    """D02: Real SWAN flat_pts.tab final numeric row cut mid-row before inventory -> rejected,
    clean retry restores exact bytes, then reuses."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_preinv_damage(req, "truncated", "flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    original = saved.read_bytes()

    second = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert second["action"] == "ran", f"truncated pre-inventory flat_pts.tab was falsely reused: first={first} second={second}"
    assert second["status"] == "PASS"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", original)

    third = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert third["action"] == "reused" and third["status"] == "PASS"
    assert t._dispatch_count(req) == 2


@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d03_live_swan_same_size_hsig_before_inventory(tmp_path):
    """D03: Real SWAN Hsig changed by +1 m (same byte length, Depth unchanged) before inventory ->
    rejected despite valid syntax and size, clean retry restores exact bytes, then reuses."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_preinv_damage(req, "same_size_hsig", "flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    original = saved.read_bytes()

    second = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert second["action"] == "ran", (
        f"same-size Hsig mutation before inventory was falsely reused: first={first} second={second}"
    )
    assert second["status"] == "PASS"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", original)

    third = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert third["action"] == "reused" and third["status"] == "PASS"
    assert t._dispatch_count(req) == 2


@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d04_live_swan_same_size_hsig_mtime_restored_before_inventory(tmp_path):
    """D04: Repeat D03 with original mtime restored to filesystem precision -> hash-backed detection
    still rejects pre-inventory Hsig mutation."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_preinv_damage(req, "same_size_hsig_mtime", "flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    original = saved.read_bytes()
    meta = json.loads((tmp_path / "flat_preinv_meta.json").read_text(encoding="utf-8"))
    assert meta["mut_mtime_ns"] == meta["orig_mtime_ns"]
    assert meta["mut_size"] == meta["orig_size"]

    second = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert second["action"] == "ran", (
        f"same-size + restored-mtime Hsig mutation before inventory was falsely reused: first={first} second={second}"
    )
    assert second["status"] == "PASS"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", original)

    third = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert third["action"] == "reused" and third["status"] == "PASS"
    assert t._dispatch_count(req) == 2


# ------------------------------------------------------------------ D05: clean no-damage wrapper controls
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d05_live_swan_wrapper_no_damage_reuses_cleanly(tmp_path):
    """D05a: Same live SWAN wrapper with damage disabled runs once and reuses cleanly."""
    req = _flat_request(tmp_path, "flat")
    _setup_preinv_damage(req, "none", "flat_pts.tab")
    out = tmp_path / "out"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    assert first["action"] == "ran" and first["status"] == "PASS"
    assert t._dispatch_count(req) == 1

    second = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    assert second["action"] == "reused" and second["status"] == "PASS"
    assert t._dispatch_count(req) == 1


def test_r07_d05_offline_deck_wrapper_no_damage_reuses_cleanly(tmp_path):
    """D05b: Fast solver-free planned-deck wrapper with damage disabled runs once and reuses cleanly."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    _setup_preinv_damage(req, "none", "case_pts.tab")
    out = tmp_path / "out"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_preinv_wrapper, **t.QUIET)["case"]
    assert first["action"] == "ran" and first["status"] == "PASS"
    assert t._dispatch_count(req) == 1

    second = B.run_batch([str(req)], out, jobs=1, runner=_offline_preinv_wrapper, **t.QUIET)["case"]
    assert second["action"] == "reused" and second["status"] == "PASS"
    assert t._dispatch_count(req) == 1


# ------------------------------------------------------------------ D06: damaged case + clean peer
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d06_live_swan_damaged_case_alongside_clean_peer(tmp_path):
    """D06: Damaged flat case alongside clean ctrl peer -> only damaged case reruns; peer marker
    and dispatch count stay unchanged."""
    flat_req = _flat_request(tmp_path, "flat", hs=1.0)
    ctrl_req = _flat_request(tmp_path, "ctrl", hs=1.2)
    saved = _setup_preinv_damage(flat_req, "same_size_hsig", "flat_pts.tab")
    out = tmp_path / "out"

    B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET
    )
    peer_marker_sha = _sha256(out / "ctrl" / BR.DONE)
    peer_tab_sha = _sha256(out / "ctrl" / "ctrl_pts.tab")

    led2 = B.run_batch(
        [str(flat_req), str(ctrl_req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET
    )
    assert led2["flat"]["action"] == "ran", f"damaged peer case falsely reused: {led2['flat']}"
    assert led2["ctrl"]["action"] == "reused", f"clean peer unnecessarily rerun: {led2['ctrl']}"
    assert (t._dispatch_count(flat_req), t._dispatch_count(ctrl_req)) == (2, 1)
    assert _sha256(out / "ctrl" / BR.DONE) == peer_marker_sha
    assert _sha256(out / "ctrl" / "ctrl_pts.tab") == peer_tab_sha
    _verify_repaired_record_and_marker(out / "flat", "flat_pts.tab", saved.read_bytes())


# ------------------------------------------------------------------ D07: prior PASS + forced damaged
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d07_live_swan_prior_pass_not_rescued_by_forced_damaged_attempt(tmp_path):
    """D07: Prior valid PASS followed by redo=True attempt with pre-inventory Hsig damage ->
    no stale marker rescues the damaged attempt; clean resume reruns and restores."""
    req = _flat_request(tmp_path, "flat")
    out = tmp_path / "out"
    rd = out / "flat"

    assert B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]["action"] == "ran"
    assert B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]["action"] == "reused"
    assert t._dispatch_count(req) == 1

    saved = _setup_preinv_damage(req, "same_size_hsig", "flat_pts.tab")
    B.run_batch([str(req)], out, jobs=1, threads=1, redo=True, runner=_live_preinv_wrapper, **t.QUIET)
    assert t._dispatch_count(req) == 2

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran", f"forced damaged attempt was falsely reused: {retry}"
    assert t._dispatch_count(req) == 3
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", saved.read_bytes())

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 3


# ------------------------------------------------------------------ D08: offline empty table on planned deck
def test_r07_d08_offline_planned_deck_empty_table_rejected_before_reuse(tmp_path):
    """D08 (solver-free): Planned-deck offline runner leaving an empty 0 B declared point table
    must not publish a reusable PASS; clean retry runs and restores."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    saved = _setup_preinv_damage(req, "empty", "case_pts.tab")
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=_offline_preinv_wrapper, **t.QUIET)
    original = saved.read_bytes()

    retry = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"empty 0 B declared table on planned deck was falsely reused: {retry}"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "case_pts.tab", original)

    reuse = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


def test_r07_d08b_offline_planned_deck_missing_producer_evidence_refused(tmp_path):
    """D08b (solver-free): Planned-deck runner returning bare 'PASS' without 'produced' evidence
    must be refused (no silent fallback to scanning disk); clean retry with evidence recovers."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    out = tmp_path / "out"
    rd = out / "case"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_no_evidence_runner, **t.QUIET)["case"]
    assert first["action"] == "error" and "producer evidence" in (first.get("error") or "").lower()
    assert not (rd / BR.DONE).exists()

    retry = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert t._dispatch_count(req) == 2

    reuse = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ D09: different declared output (map)
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_d09_live_swan_declared_map_output_damaged_before_inventory(tmp_path):
    """D09: Real SWAN flat case with map=True; emptying the declared map output (not flat_pts.tab)
    before inventory must be rejected and repaired on clean retry."""
    req = _flat_request(tmp_path, "flat", map_out=True)
    saved = _setup_preinv_damage(req, "empty", "flat_map.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)["flat"]
    original_map = saved.read_bytes()
    assert len(original_map) > 0
    assert (rd / "flat_pts.tab").stat().st_size > 0

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran", f"empty declared map output was falsely reused: first={first} retry={retry}"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_map.tab", original_map)

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ D10: optional plot/log change
def test_r07_d10_optional_plot_and_log_changes_do_not_force_rerun(tmp_path):
    """D10: Optional plot/log written or removed does not trigger false rerun."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    _setup_preinv_damage(req, "optional_edit", "case_pts.tab")
    out = tmp_path / "out"
    rd = out / "case"

    led1 = B.run_batch([str(req)], out, jobs=1, runner=_offline_preinv_wrapper, **t.QUIET)["case"]
    assert led1["action"] == "ran" and led1["status"] == "PASS"
    assert (rd / "hs_map.png").is_file()
    (rd / "hs_map.png").unlink()
    (rd / "extra.log").write_text("diagnostic log edited\n", encoding="utf-8")

    led2 = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert led2["action"] == "reused" and led2["status"] == "PASS"
    assert t._dispatch_count(req) == 1


# ------------------------------------------------------------------ D11: old record/marker agreeing on 0 B table
def test_r07_d11_old_record_and_marker_agreeing_on_empty_table_repaired(tmp_path):
    """D11: Pre-existing record and marker agreeing on a 0 B declared point table must not be
    trusted on resume; resume must repair by running and restoring valid content."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)
    orig_bytes = (rd / "case_pts.tab").read_bytes()
    assert len(orig_bytes) > 0

    # Overwrite case_pts.tab with 0 B and re-bind record + marker to agree on the damaged 0 B file.
    (rd / "case_pts.tab").write_bytes(b"")
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    rec["outputs"] = t._valid_inventory_entries(
        rd,
        [("case_pts.spc", "required"), ("case_pts.tab", "required"), ("outcome.json", "required")],
    )
    t._rebind_record(
        rd,
        rec,
        update_marker_sha=True,
        marker_outputs=["case_pts.spc", "case_pts.tab", "outcome.json"],
    )
    t._assert_marker_pins_record(rd)

    retry = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"old record/marker agreeing on 0 B table was falsely reused: {retry}"
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "case_pts.tab", orig_bytes)

    reuse = B.run_batch([str(req)], out, jobs=1, runner=p._deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ D12: repair & pin across all 3 modes
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
@pytest.mark.parametrize("mode", ["empty", "truncated", "same_size_hsig"])
def test_r07_d12_repair_and_exact_pin_across_all_damage_variants(tmp_path, mode):
    """D12: Across empty, truncated, and same-size Hsig pre-inventory damage: exactly 2 total
    launches, exact restored bytes, valid marker pin, and stable reuse with no 3rd launch."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_preinv_damage(req, mode, "flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_preinv_wrapper, **t.QUIET)
    original = saved.read_bytes()

    led2 = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert led2["action"] == "ran" and led2["status"] == "PASS", (mode, led2)
    assert t._dispatch_count(req) == 2
    _verify_repaired_record_and_marker(rd, "flat_pts.tab", original)

    led3 = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert led3["action"] == "reused" and led3["status"] == "PASS", (mode, led3)
    assert t._dispatch_count(req) == 2
