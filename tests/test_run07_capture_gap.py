"""RUN-07 R07-01C capture-gap regression tests (Antigravity test handoff).

Base: PR #123 head 8038fb361820fd29beab913acc76fd677a23cdebd77ac14a849d0e5c0ba783ef.
Scope: tests only (C01-C06). Leaves tests/test_run07_outputs.py,
tests/test_run07_prepublication.py, and tests/test_run07_preinventory.py unchanged.

Defect tested (R07-01C):
- During early producer capture (`pipeline.py:240` calling `batchrecord.produced`), if a
  declared solver output is transiently absent or fails to read (`OSError`), `produced()`
  omits it from `out._produced`.
- On 8038fb3, `batch._run_pipeline` (`batch.py:183-194`) runs a late `BR.produced` scan
  over every `required` inventory file and silently backfills the missing declared output
  from whatever bytes are on disk after `run_request()` returns — allowing a late-edited
  or uncaptured declared output to be published as a trusted `PASS` and falsely reused.

Both live SWAN cases (C01-C06) and fast solver-free cases exercising the real
`batch._run_pipeline` merge boundary (C02b, C03b, C05b, C06b) are included.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import swan_runner as SR
from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import pipeline as PL
from swanagent import runinputs as RI
from swanagent import runrecord as RR
import test_run07_outputs as t


# ------------------------------------------------------------------ Helpers
_CAPTURE_DIAG_TOKENS = (
    "producer evidence",
    "output_changed",
    "output_unreadable",
    "missing",
    "capture",
    "declared",
    "unreadable",
    "permission",
    "oserror",
    "_pts.tab",
)
_FIXTURE_ERR_PREFIXES = (
    "AssertionError:",
    "KeyError:",
    "AttributeError:",
    "NameError:",
    "TypeError:",
    "ImportError:",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _flat_request(tmp_path: Path, name: str = "flat", *, hs: float = 1.0) -> Path:
    return t._write_yaml(
        tmp_path / f"{name}.yaml",
        {
            "name": name,
            "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50},
            "waves": {"hs": hs, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation",
            "points": [{"name": "C", "x": 2000, "y": 2000}],
            "map": False,
        },
    )


def _setup_gap(req: Path, *, mode: str, target: str) -> Path:
    """Write a one-shot capture-gap config beside `req` inside pytest's tmp_path."""
    saved = req.parent / f"{req.stem}.orig_target.bin"
    cfg = {
        "mode": mode,
        "target": target,
        "saved": str(saved),
        "early_json": str(req.parent / f"{req.stem}.early.json"),
        "state_json": str(req.parent / f"{req.stem}.gap_state.json"),
    }
    (req.parent / f"{req.stem}.gap.json").write_text(json.dumps(cfg), encoding="utf-8")
    return saved


def _assert_not_trusted_pass(ledger: dict, rd: Path, *, context: str) -> None:
    """Require refusal of trusted PASS/WARN publication with a real capture/evidence
    diagnostic (never an arbitrary fixture exception)."""
    err = ledger.get("error") or ""
    for bad in _FIXTURE_ERR_PREFIXES:
        assert not err.startswith(bad), f"{context}: unexpected fixture exception: {ledger}"

    marker_p = rd / BR.DONE
    if marker_p.is_file():
        marker = json.loads(marker_p.read_text(encoding="utf-8"))
        assert marker.get("status") not in ("PASS", "WARN"), (
            f"{context}: trusted {marker.get('status')} marker published despite capture gap: {marker}"
        )

    if ledger.get("action") == "error":
        low = err.lower()
        assert any(tok in low for tok in _CAPTURE_DIAG_TOKENS), (
            f"{context}: error action lacks specific capture/evidence diagnostic: {ledger}"
        )
    else:
        assert ledger.get("status") not in ("PASS", "WARN"), (
            f"{context}: ledger reported trusted {ledger.get('status')} despite capture gap: {ledger}"
        )


def _assert_marker_pins_record(rd: Path) -> None:
    marker_p = rd / BR.DONE
    rec_p = rd / RR.NAME
    assert marker_p.is_file() and rec_p.is_file()
    marker = json.loads(marker_p.read_text(encoding="utf-8"))
    assert marker.get("status") == "PASS"
    assert marker.get("run_record_sha256") == _sha256(rec_p)
    rec = json.loads(rec_p.read_text(encoding="utf-8"))
    assert rec["outputs"]["schema"] == BR.OUT_SCHEMA_PRODUCER


# ------------------------------------------------------------------ Live SWAN capture-gap wrapper
def _live_capture_gap_runner(req, rundir, threads, timeout, plot, theme=None):
    """Top-level picklable wrapper exercising real SWAN + real `batch._run_pipeline`.

    Modes (configured via `<stem>.gap.json` in `req.parent`):
      - ``absent_then_edit`` (C01, C06): rename declared target out during early `BR.produced`,
        restore exact bytes in `finally`, then equal-length Hsig edit after `PL.run_request`.
      - ``absent_restored`` (C02): rename declared target out during early `BR.produced`,
        restore exact bytes in `finally`, NO late edit.
      - ``read_error`` (C03): raise `PermissionError` in `RI.hash_file` for the target ONLY
        during early `BR.produced` (other declared outputs hash cleanly), NO late edit.
      - ``complete_then_edit`` (C04): normal complete early capture, then equal-length Hsig
        edit after `PL.run_request` (D03 preservation control).
      - ``healthy_with_plot`` (C05): normal complete early capture plus legitimate post-SWAN
        optional plot write.
    """
    req_p = Path(req)
    cfg_p = req_p.parent / f"{req_p.stem}.gap.json"
    if not cfg_p.is_file():
        return t._live_swan_runner(req, rundir, threads, timeout, plot, theme)

    cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
    mode = cfg["mode"]
    target_rel = cfg["target"]
    saved = Path(cfg["saved"])
    early_p = Path(cfg["early_json"])
    state_p = Path(cfg["state_json"])
    if saved.exists() and mode != "healthy_with_plot":
        return t._live_swan_runner(req, rundir, threads, timeout, plot, theme)

    rd = Path(rundir)
    target = rd / target_rel
    state = {
        "mode": mode,
        "target": target_rel,
        "early_capture_fired": False,
        "declared_in_swn": False,
        "absent_during_capture": False,
        "read_error_injected": False,
        "late_hook_fired": False,
        "restored_before_late": False,
    }

    orig_produced = BR.produced
    orig_hash_file = RI.hash_file
    orig_run_request = PL.run_request

    def _observe_produced(folder, names):
        norm = [str(n).replace("\\", "/") for n in names]
        if target_rel in norm and not state["early_capture_fired"]:
            state["early_capture_fired"] = True
            swn_files = list(Path(folder).glob("*.swn"))
            assert swn_files, f"expected generated .swn deck in {folder}"
            declared = SR.declared_outputs(swn_files[0].read_text(encoding="utf-8"))
            state["declared_in_swn"] = target_rel in declared
            assert state["declared_in_swn"], f"{target_rel} not in declared outputs {declared}"
            assert target.is_file() and target.stat().st_size > 0, (
                f"expected nonempty {target_rel} before capture"
            )
            raw = target.read_bytes()
            saved.write_bytes(raw)

            if mode in ("absent_then_edit", "absent_restored"):
                staged_away = req_p.parent / f"{req_p.stem}.transient_move.bin"
                target.rename(staged_away)
                state["absent_during_capture"] = not target.exists()
                assert state["absent_during_capture"]
                try:
                    ev = orig_produced(folder, names)
                finally:
                    staged_away.replace(target)
                assert target.read_bytes() == raw
                early_p.write_text(json.dumps(ev), encoding="utf-8")
                state_p.write_text(json.dumps(state), encoding="utf-8")
                return ev

            if mode == "read_error":
                target_res = target.resolve()

                def _fail_one_hash(path):
                    if Path(path).resolve() == target_res:
                        state["read_error_injected"] = True
                        raise PermissionError(f"simulated transient read failure on {target_rel}")
                    return orig_hash_file(path)

                RI.hash_file = _fail_one_hash
                try:
                    ev = orig_produced(folder, names)
                finally:
                    RI.hash_file = orig_hash_file
                early_p.write_text(json.dumps(ev), encoding="utf-8")
                state_p.write_text(json.dumps(state), encoding="utf-8")
                return ev

            ev = orig_produced(folder, names)
            early_p.write_text(json.dumps(ev), encoding="utf-8")
            state_p.write_text(json.dumps(state), encoding="utf-8")
            return ev
        return orig_produced(folder, names)

    def _after_run_request(*a, **kw):
        result = orig_run_request(*a, **kw)
        state["late_hook_fired"] = True
        if mode in ("absent_then_edit", "complete_then_edit"):
            raw = target.read_bytes()
            orig_raw = saved.read_bytes()
            state["restored_before_late"] = raw == orig_raw
            assert state["restored_before_late"], "target bytes were not restored before late edit"
            info = t._mutate_hsig_in_swan_table(target, delta=1.0)
            edited = target.read_bytes()
            assert len(edited) == len(raw) and edited != raw
            state["hsig_edit"] = info
        elif mode == "healthy_with_plot":
            (rd / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\nhealthy-optional-plot")
        state_p.write_text(json.dumps(state), encoding="utf-8")
        return result

    BR.produced = _observe_produced
    PL.run_request = _after_run_request
    try:
        return t._live_swan_runner(req, rundir, threads, timeout, plot, theme)
    finally:
        BR.produced = orig_produced
        RI.hash_file = orig_hash_file
        PL.run_request = orig_run_request
        state_p.write_text(json.dumps(state), encoding="utf-8")


_live_capture_gap_runner.bindings = PL.plan_bindings


# ------------------------------------------------------------------ Solver-free real merge-path runner
_OFFLINE_TABLE = (
    "% SWAN 41.51AB offline fixture\n"
    "% Xp            Yp            Depth         Hsig          Tp\n"
    "% [m]           [m]           [m]           [m]           [s]\n"
    "  2000.0000     2000.0000     50.0000       1.00284       8.0000\n"
)


def _offline_decks_for_spec(spec: dict) -> dict[str, str]:
    """Return `{rel_swn_path: deck_text}` for single-stage or two-stage offline specs."""
    name = spec["name"]
    if spec.get("stages") == "nested":
        return {
            f"{name}.swn": (
                f"PROJECT '{name}' '01'\n"
                f"TABLE 'PTS' HEAD '{name}_pts.tab' XP YP DEPTH HSIG TP\n"
                "COMPUTE\nSTOP\n"
            ),
            "nested/fine.swn": (
                "PROJECT 'fine' '01'\n"
                "TABLE 'FPTS' HEAD 'fine_pts.tab' XP YP DEPTH HSIG TP\n"
                "COMPUTE\nSTOP\n"
            ),
        }
    return {
        f"{name}.swn": (
            f"PROJECT '{name}' '01'\n"
            f"TABLE 'PTS' HEAD '{name}_pts.tab' XP YP DEPTH HSIG TP\n"
            f"SPECOUT 'PTS' SPEC1D ABS '{name}_pts.spc'\n"
            "COMPUTE\nSTOP\n"
        )
    }


def _offline_merge_bindings(req):
    import tempfile

    spec = yaml.safe_load(Path(req).read_text(encoding="utf-8"))
    name = str(spec.get("name", "case"))
    tmp = Path(tempfile.mkdtemp(prefix="r07_01c_plan_"))
    out = []
    for idx, (rel, text) in enumerate(sorted(_offline_decks_for_spec(spec).items())):
        deck = tmp / rel
        deck.parent.mkdir(parents=True, exist_ok=True)
        deck.write_text(text, encoding="utf-8")
        out.append({
            "id": f"plan.{name}.stage{idx}.deck",
            "role": "deck",
            "origin": "generated",
            "path": deck,
            "locator": f"generated/{rel}",
            "scratch": str(tmp),
        })
    return out


def _offline_merge_runner(req, rundir, threads, timeout, plot, theme=None):
    """Solver-free runner that drives REAL `batch._run_pipeline` merge & `BR.publish`.

    Monkeypatches `PL.run_request` so it writes genuine planned decks, declared outputs,
    and `outcome.json`, runs real `BR.produced` for early capture (with optional gap
    injection), and lets real `batch._run_pipeline` execute its late scan and merge.
    """
    req_p = Path(req)
    spec = yaml.safe_load(req_p.read_text(encoding="utf-8"))
    t._log_dispatch(req)
    rd = Path(rundir)
    cfg_p = req_p.parent / f"{req_p.stem}.gap.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.is_file() else None
    saved = Path(cfg["saved"]) if cfg else None
    active = bool(cfg and not saved.exists())
    mode = cfg["mode"] if active else "clean"
    target_rel = cfg["target"] if cfg else None
    early_p = Path(cfg["early_json"]) if cfg else None
    state_p = Path(cfg["state_json"]) if cfg else None
    state = {"mode": mode, "target": target_rel, "early_capture_fired": False}

    orig_run_request = PL.run_request
    orig_hash_file = RI.hash_file

    def _stub_run_request(rq, rdir, omp_threads=None, timeout=None):
        work = Path(rdir).resolve()
        work.mkdir(parents=True, exist_ok=True)
        decks = _offline_decks_for_spec(spec)
        produced_map = {}

        for rel_swn, text in sorted(decks.items()):
            swn_path = work / rel_swn
            swn_path.parent.mkdir(parents=True, exist_ok=True)
            swn_path.write_text(text, encoding="utf-8")
            stage_dir = swn_path.parent
            declared = SR.declared_outputs(text)
            for out_name in declared:
                out_p = stage_dir / out_name
                if out_name.endswith(".tab"):
                    out_p.write_text(_OFFLINE_TABLE, encoding="utf-8")
                else:
                    out_p.write_text("SWAN   1\n$ offline spectrum\n", encoding="utf-8")

            # Early stage capture right after stage solver finishes (mirrors pipeline.py:240)
            rel_prefix = swn_path.parent.relative_to(work).as_posix()
            stage_targets = {
                (f"{rel_prefix}/{d}" if rel_prefix != "." else d): d for d in declared
            }
            if active and target_rel in stage_targets:
                state["early_capture_fired"] = True
                tgt = work / target_rel
                raw = tgt.read_bytes()
                saved.write_bytes(raw)
                if mode == "absent_restored":
                    away = req_p.parent / f"{req_p.stem}.offline_move.bin"
                    tgt.rename(away)
                    try:
                        ev = BR.produced(stage_dir, declared)
                    finally:
                        away.replace(tgt)
                    assert tgt.read_bytes() == raw
                elif mode == "read_error":
                    tgt_res = tgt.resolve()

                    def _fail_one(p):
                        if Path(p).resolve() == tgt_res:
                            state["read_error_injected"] = True
                            raise PermissionError(f"simulated read failure on {target_rel}")
                        return orig_hash_file(p)

                    RI.hash_file = _fail_one
                    try:
                        ev = BR.produced(stage_dir, declared)
                    finally:
                        RI.hash_file = orig_hash_file
                else:
                    ev = BR.produced(stage_dir, declared)
                if early_p:
                    early_p.write_text(json.dumps(ev), encoding="utf-8")
            else:
                ev = BR.produced(stage_dir, declared)

            for k, v in ev["files"].items():
                produced_map[str(stage_dir / k)] = v

        # Legitimate post-solver writes (outcome.json + optional plot)
        (work / "outcome.json").write_text(json.dumps({"status": "PASS", "hs": 1.00284}), encoding="utf-8")
        if cfg and cfg["mode"] == "healthy_with_plot":
            (work / "hs_map.png").write_bytes(b"\x89PNG\r\n\x1a\noffline-optional-plot")
        if state_p:
            state_p.write_text(json.dumps(state), encoding="utf-8")
        return SimpleNamespace(
            status="PASS",
            run={"solver": t._fixture_solver(threads, 1)},
            _produced=produced_map,
        )

    PL.run_request = _stub_run_request
    try:
        return B._run_pipeline(req, rundir, threads, timeout, False, theme)
    finally:
        PL.run_request = orig_run_request
        RI.hash_file = orig_hash_file


_offline_merge_runner.bindings = _offline_merge_bindings
_offline_merge_runner.solver = t._fixture_solver


# ------------------------------------------------------------------ C01: Live SWAN transient absence + late Hsig edit
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c01_live_swan_transient_absence_then_hsig_edit(tmp_path):
    """C01 (real SWAN): Declared flat_pts.tab transiently absent during early capture, restored
    in finally, then edited at equal length (Hsig +1.0 m) before late scan.
    Must refuse trusted publication; clean retry restores exact original bytes and then reuses."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_gap(req, mode="absent_then_edit", target="flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)["flat"]
    state = json.loads((tmp_path / "flat.gap_state.json").read_text(encoding="utf-8"))
    assert state["early_capture_fired"] and state["declared_in_swn"] and state["absent_during_capture"]
    if (tmp_path / "flat.early.json").is_file():
        early = json.loads((tmp_path / "flat.early.json").read_text(encoding="utf-8"))
        assert "flat_pts.tab" not in early["files"]
        assert "flat_pts.spc" in early["files"]
    _assert_not_trusted_pass(first, rd, context="C01")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran" and retry["status"] == "PASS", f"C01 clean retry failed: {retry}"
    assert t._dispatch_count(req) == 2
    assert (rd / "flat_pts.tab").read_bytes() == saved.read_bytes()
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and reuse["status"] == "PASS"
    assert t._dispatch_count(req) == 2


# ------------------------------------------------------------------ C02: Transient absence restored UNCHANGED (live + offline)
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c02_live_swan_transient_absence_restored_unchanged(tmp_path):
    """C02 (real SWAN): Declared flat_pts.tab transiently absent during early capture and
    restored with exact original bytes (NO late edit). Missing early evidence must NOT be
    silently backfilled by the late scan."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_gap(req, mode="absent_restored", target="flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)["flat"]
    state = json.loads((tmp_path / "flat.gap_state.json").read_text(encoding="utf-8"))
    assert state["early_capture_fired"] and state["absent_during_capture"]
    _assert_not_trusted_pass(first, rd, context="C02")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "flat_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


def test_r07_c02b_offline_merge_path_missing_early_capture_not_backfilled(tmp_path):
    """C02b (solver-free, real B._run_pipeline): Early capture omits declared case_pts.tab while
    capturing case_pts.spc; table is restored unchanged before late scan. B._run_pipeline must
    not backfill the missing declared output."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case"})
    saved = _setup_gap(req, mode="absent_restored", target="case_pts.tab")
    out = tmp_path / "out"
    rd = out / "case"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    early = json.loads((tmp_path / "case.early.json").read_text(encoding="utf-8"))
    assert "case_pts.tab" not in early["files"] and "case_pts.spc" in early["files"]
    _assert_not_trusted_pass(first, rd, context="C02b")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "case_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ C03: Controlled read failure during early capture (live + offline)
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c03_live_swan_controlled_read_failure_during_early_capture(tmp_path):
    """C03 (real SWAN): Controlled PermissionError hashing flat_pts.tab during early capture
    while flat_pts.spc succeeds. Other captures and the late scan cannot supply the missing digest."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_gap(req, mode="read_error", target="flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)["flat"]
    state = json.loads((tmp_path / "flat.gap_state.json").read_text(encoding="utf-8"))
    assert state["early_capture_fired"] and state["read_error_injected"]
    if (tmp_path / "flat.early.json").is_file():
        early = json.loads((tmp_path / "flat.early.json").read_text(encoding="utf-8"))
        assert "flat_pts.tab" not in early["files"] and "flat_pts.spc" in early["files"]
    _assert_not_trusted_pass(first, rd, context="C03")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "flat_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


def test_r07_c03b_offline_controlled_read_failure_not_backfilled(tmp_path):
    """C03b (solver-free, real B._run_pipeline): Controlled PermissionError on case_pts.tab
    during early capture while case_pts.spc hashes cleanly. Late scan must not backfill it."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case"})
    saved = _setup_gap(req, mode="read_error", target="case_pts.tab")
    out = tmp_path / "out"
    rd = out / "case"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    state = json.loads((tmp_path / "case.gap_state.json").read_text(encoding="utf-8"))
    assert state["early_capture_fired"] and state.get("read_error_injected")
    _assert_not_trusted_pass(first, rd, context="C03b")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "case_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ C04: Complete early capture + late Hsig edit (D03 preservation)
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c04_live_swan_complete_early_capture_with_late_hsig_edit_preserves_d03(tmp_path):
    """C04 (positive regression control): Complete early capture followed by same late Hsig
    edit preserves D03 rejection and recovers cleanly."""
    req = _flat_request(tmp_path, "flat")
    saved = _setup_gap(req, mode="complete_then_edit", target="flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)["flat"]
    early = json.loads((tmp_path / "flat.early.json").read_text(encoding="utf-8"))
    assert "flat_pts.tab" in early["files"] and "flat_pts.spc" in early["files"]
    assert first["action"] == "error" and "output_changed" in (first.get("error") or "")
    assert not (rd / BR.DONE).exists()

    retry = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "flat_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ C05: Healthy case with legitimate outcome/plot writes (live + offline)
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c05_live_swan_healthy_case_with_outcome_and_plot_reuses(tmp_path):
    """C05 (positive control, real SWAN): Healthy case with legitimate post-SWAN outcome.json
    and optional plot write publishes cleanly and reuses on unchanged resume."""
    req = _flat_request(tmp_path, "flat")
    _setup_gap(req, mode="healthy_with_plot", target="flat_pts.tab")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch([str(req)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)["flat"]
    assert first["action"] == "ran" and first["status"] == "PASS"
    assert (rd / "hs_map.png").is_file()
    _assert_marker_pins_record(rd)
    assert t._dispatch_count(req) == 1

    reuse = B.run_batch([str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)["flat"]
    assert reuse["action"] == "reused" and reuse["status"] == "PASS"
    assert t._dispatch_count(req) == 1


def test_r07_c05b_offline_merge_path_healthy_outcome_and_plot_reuses(tmp_path):
    """C05b (positive control, solver-free): Healthy real B._run_pipeline case with legitimate
    post-solver outcome.json and optional plot publishes swanagent.outputs/2 and reuses."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case"})
    _setup_gap(req, mode="healthy_with_plot", target="case_pts.tab")
    out = tmp_path / "out"
    rd = out / "case"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert first["action"] == "ran" and first["status"] == "PASS"
    assert (rd / "hs_map.png").is_file()
    _assert_marker_pins_record(rd)
    assert t._dispatch_count(req) == 1

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 1


# ------------------------------------------------------------------ C06: Clean peer isolation & multi-stage no cross-stage substitution
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_c06_live_swan_damaged_case_alongside_clean_peer(tmp_path):
    """C06 (real SWAN): Capture-gap case alongside clean peer in one batch. Only the damaged
    case is refused and retries; the clean peer stays reused at 1 dispatch."""
    bad = _flat_request(tmp_path, "bad", hs=1.0)
    peer = _flat_request(tmp_path, "peer", hs=1.5)
    saved = _setup_gap(bad, mode="absent_then_edit", target="bad_pts.tab")
    out = tmp_path / "out"

    led1 = B.run_batch([str(bad), str(peer)], out, jobs=1, threads=1, runner=_live_capture_gap_runner, **t.QUIET)
    _assert_not_trusted_pass(led1["bad"], out / "bad", context="C06 bad")
    assert led1["peer"]["action"] == "ran" and led1["peer"]["status"] == "PASS"
    _assert_marker_pins_record(out / "peer")
    assert t._dispatch_count(bad) == 1 and t._dispatch_count(peer) == 1

    led2 = B.run_batch([str(bad), str(peer)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)
    assert led2["bad"]["action"] == "ran" and led2["bad"]["status"] == "PASS"
    assert led2["peer"]["action"] == "reused" and led2["peer"]["status"] == "PASS"
    assert (out / "bad" / "bad_pts.tab").read_bytes() == saved.read_bytes()
    _assert_marker_pins_record(out / "bad")
    assert t._dispatch_count(bad) == 2 and t._dispatch_count(peer) == 1

    led3 = B.run_batch([str(bad), str(peer)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET)
    assert led3["bad"]["action"] == "reused" and led3["peer"]["action"] == "reused"
    assert t._dispatch_count(bad) == 2 and t._dispatch_count(peer) == 1


def test_r07_c06b_offline_multi_stage_no_cross_stage_substitution(tmp_path):
    """C06b (solver-free, real B._run_pipeline): Two-stage (coarse + nested/fine) planned decks.
    Coarse stage captures coarse_pts.tab cleanly, but nested/fine_pts.tab is absent during its
    stage capture and restored before late scan. Neither coarse evidence nor late scan may
    substitute for the missing nested stage capture."""
    req = t._write_yaml(tmp_path / "coarse.yaml", {"name": "coarse", "stages": "nested"})
    saved = _setup_gap(req, mode="absent_restored", target="nested/fine_pts.tab")
    out = tmp_path / "out"
    rd = out / "coarse"

    first = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["coarse"]
    early = json.loads((tmp_path / "coarse.early.json").read_text(encoding="utf-8"))
    assert "fine_pts.tab" not in early["files"]
    _assert_not_trusted_pass(first, rd, context="C06b")
    assert t._dispatch_count(req) == 1

    retry = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["coarse"]
    assert retry["action"] == "ran" and retry["status"] == "PASS"
    assert (rd / "nested" / "fine_pts.tab").read_bytes() == saved.read_bytes()
    assert t._dispatch_count(req) == 2
    _assert_marker_pins_record(rd)

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_offline_merge_runner, **t.QUIET)["coarse"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2
