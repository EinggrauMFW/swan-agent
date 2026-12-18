"""RUN-07 R07-01 pre-publication output-loss regression tests (Antigravity test handoff).

Base: PR #123 head 05ceb2bf77905b8a5ded50983fd4407d8a43d66c13af69bddfb24a8791f0b7ff.
Scope: tests only (P01-P12). Leaves tests/test_run07_outputs.py unchanged.

All runners are top-level picklable callables for Windows multiprocessing.
Offline runners use real generated .swn decks bound via `origin="generated"`,
`role="deck"`, `locator="generated/<stem>.swn"` (matching `pipeline.plan_bindings`),
so declared outputs come directly from SWAN deck declarations (`TABLE`/`BLOCK`/`SPECOUT`).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

import swan_runner as SR
from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import runrecord as RR
import test_run07_outputs as t


# ------------------------------------------------------------------ Helpers
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _flat_request(tmp_path: Path, name: str = "flat") -> Path:
    return t._write_yaml(
        tmp_path / f"{name}.yaml",
        {
            "name": name,
            "domain": {"length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 50},
            "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
            "physics": "propagation",
            "points": [{"name": "C", "x": 2000, "y": 2000}],
            "map": False,
        },
    )


def _deck_text_for_spec(spec: dict) -> str:
    """Build a minimal valid SWAN .swn command deck matching the test request's output mode."""
    name = str(spec.get("name", "case"))
    mode = str(spec.get("deck_mode", "table_and_spec"))
    lines = [
        f"PROJ '{name}' '1'",
        "SET NAUTICAL",
        "MODE STAT TWOD",
        "CGRID 0. 0. 0. 4000. 4000. 40 40 CIRCLE 36 0.05 1.0 24",
    ]
    if mode == "table_and_spec":
        lines.append(f"TABLE 'PTS' HEAD '{name}_pts.tab' XP YP DEP HSIG")
        lines.append(f"SPECOUT 'PTS' SPEC2D ABS '{name}_pts.spc'")
    elif mode == "block_and_table":
        lines.append(f"TABLE 'PTS' HEAD '{name}_pts.tab' XP YP DEP HSIG")
        lines.append(f"BLOCK 'COMPGRID' NOHEADER '{name}_map.mat' LAY 3 XP YP HSIG")
    elif mode == "tbl_extension":
        lines.append(f"TABLE 'PTS' HEAD '{name}_pts.tbl' XP YP DEP HSIG")
    elif mode == "single_table":
        lines.append(f"TABLE 'PTS' HEAD '{name}_pts.tab' XP YP DEP HSIG")
    elif mode == "subdir_table":
        lines.append(f"TABLE 'PTS' HEAD 'sub/{name}_pts.tab' XP YP DEP HSIG")
    elif mode == "no_table":
        pass
    elif mode == "table_to_print":
        lines.append("TABLE 'PTS' HEAD 'PRINT' XP YP DEP HSIG")
    else:
        raise ValueError(f"unknown deck_mode {mode!r}")
    lines.extend(["COMPUTE", "STOP", ""])
    return "\n".join(lines)


def _deck_bindings(req_path: str) -> list[dict]:
    """Plan binding returning the deterministic generated .swn deck (same contract as plan_bindings)."""
    import yaml

    spec = yaml.safe_load(Path(req_path).read_text(encoding="utf-8"))
    name = str(spec.get("name", Path(req_path).stem))
    tmp = Path(tempfile.mkdtemp(prefix="r07prepub_"))
    deck = tmp / f"{name}.swn"
    deck.write_text(_deck_text_for_spec(spec), encoding="utf-8")
    return [
        {
            "id": f"plan.{name}.run.deck",
            "role": "deck",
            "origin": "generated",
            "path": deck,
            "locator": f"generated/{name}.swn",
            "scratch": str(tmp),
        }
    ]


def _write_declared_outputs(rd: Path, spec: dict) -> dict[str, Path]:
    """Write the .swn deck, declared outputs, and outcome.json into `rd`."""
    name = str(spec.get("name", "case"))
    mode = str(spec.get("deck_mode", "table_and_spec"))
    rd.mkdir(parents=True, exist_ok=True)
    (rd / f"{name}.swn").write_text(_deck_text_for_spec(spec), encoding="utf-8")
    written: dict[str, Path] = {}

    tab_body = (
        "% SWAN table\n%       Xp            Yp            Depth         Hsig\n"
        "  2000.0000     2000.0000       50.0000       1.00284\n"
    )
    if mode in ("table_and_spec", "block_and_table", "single_table"):
        p = rd / f"{name}_pts.tab"
        p.write_text(tab_body, encoding="utf-8")
        written[p.name] = p
    if mode == "table_and_spec":
        p = rd / f"{name}_pts.spc"
        p.write_text("SWAN   1\nSPEC2D\n", encoding="utf-8")
        written[p.name] = p
    if mode == "block_and_table":
        p = rd / f"{name}_map.mat"
        p.write_bytes(b"MATFILE-BINARY-PLACEHOLDER\x00\x01")
        written[p.name] = p
    if mode == "tbl_extension":
        p = rd / f"{name}_pts.tbl"
        p.write_text(tab_body, encoding="utf-8")
        written[p.name] = p
    if mode == "subdir_table":
        sub = rd / "sub"
        sub.mkdir(parents=True, exist_ok=True)
        p = sub / f"{name}_pts.tab"
        p.write_text(tab_body, encoding="utf-8")
        written[f"sub/{p.name}"] = p
    if mode == "table_to_print":
        p = rd / "PRINT"
        p.write_text("SWAN PRINT TABLE OUTPUT\n", encoding="utf-8")
        written["PRINT"] = p

    (rd / "outcome.json").write_bytes(b'{"status":"PASS","hs":1.0}')
    return written


# ------------------------------------------------------------------ Top-level picklable runners
def _p01_drop_table_once(req, rundir, threads, timeout, plot, theme=None):
    """P01: Real SWAN runner that moves flat_pts.tab aside once before publication."""
    result = t._live_swan_runner(req, rundir, threads, timeout, plot, theme)
    table = Path(rundir) / "flat_pts.tab"
    saved = Path(req).parent / "p01_saved.tab"
    if not saved.exists():
        assert table.is_file() and table.stat().st_size > 0
        table.rename(saved)
    return result


_p01_drop_table_once.bindings = t.PL.plan_bindings


def _deck_clean_runner(req, rundir, threads, timeout, plot, theme=None):
    """Offline clean runner writing a real generated .swn deck and all declared outputs."""
    import yaml

    spec = yaml.safe_load(Path(req).read_text(encoding="utf-8"))
    t._log_dispatch(req)
    rd = Path(rundir)
    written = _write_declared_outputs(rd, spec)
    return {"status": "PASS", "produced": BR.produced(rd, ["outcome.json", *written])}


_deck_clean_runner.bindings = _deck_bindings
_deck_clean_runner.solver = t._fixture_solver


def _deck_damage_once_runner(req, rundir, threads, timeout, plot, theme=None):
    """Offline runner that performs a one-shot pre-publication damage specified in a sidecar JSON."""
    import yaml

    req_p = Path(req)
    spec = yaml.safe_load(req_p.read_text(encoding="utf-8"))
    t._log_dispatch(req)
    rd = Path(rundir)
    written = _write_declared_outputs(rd, spec)
    result = {"status": "PASS", "produced": BR.produced(rd, ["outcome.json", *written])}

    dmg_file = req_p.parent / f"{req_p.stem}.damage.json"
    if dmg_file.is_file():
        cfg = json.loads(dmg_file.read_text(encoding="utf-8"))
        sentinel = Path(cfg["sentinel"])
        if not sentinel.exists():
            target = rd / cfg["target"]
            kind = cfg["kind"]
            assert target.is_file() and target.stat().st_size > 0
            if kind == "move":
                target.rename(sentinel)
            elif kind == "replace_with_dir":
                target.rename(sentinel)
                target.mkdir()
            else:
                raise ValueError(f"unsupported damage kind {kind!r}")
    return result


_deck_damage_once_runner.bindings = _deck_bindings
_deck_damage_once_runner.solver = t._fixture_solver


def _setup_damage(req: Path, target_rel: str, kind: str = "move") -> Path:
    sentinel = req.parent / f"{req.stem}_sentinel.bak"
    (req.parent / f"{req.stem}.damage.json").write_text(
        json.dumps({"target": target_rel, "kind": kind, "sentinel": str(sentinel)}),
        encoding="utf-8",
    )
    return sentinel


# ------------------------------------------------------------------ P01: live SWAN loss
@pytest.mark.skipif(t.SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_r07_p01_live_swan_point_table_missing_before_publication(tmp_path):
    """P01: Real SWAN flat point table removed after pipeline returns and before publication.
    No trusted incomplete PASS; clean retry runs and restores flat_pts.tab; next resume reuses."""
    req = _flat_request(tmp_path, "flat")
    out = tmp_path / "out"
    rd = out / "flat"

    first = B.run_batch(
        [str(req)], out, jobs=1, threads=1, runner=_p01_drop_table_once, **t.QUIET
    )["flat"]
    assert (tmp_path / "p01_saved.tab").is_file()
    assert not (rd / "flat_pts.tab").exists()
    assert (rd / "flat_pts.spc").is_file() and (rd / "outcome.json").is_file()
    first_marker = json.loads((rd / BR.DONE).read_text(encoding="utf-8")) if (rd / BR.DONE).exists() else None

    second = B.run_batch(
        [str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET
    )["flat"]
    assert second["action"] == "ran", (
        f"incomplete pre-publication attempt was falsely reused! first={first} first_marker={first_marker} second={second}"
    )
    assert second["status"] == "PASS"
    assert (rd / "flat_pts.tab").is_file() and (rd / "flat_pts.tab").stat().st_size > 0
    assert t._dispatch_count(req) == 2

    third = B.run_batch(
        [str(req)], out, jobs=1, threads=1, runner=t._live_swan_runner, **t.QUIET
    )["flat"]
    assert third["action"] == "reused" and third["status"] == "PASS"
    assert t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P02: declared TABLE missing
def test_r07_p02_offline_declared_table_missing_with_surviving_spectrum(tmp_path):
    """P02: Offline declared TABLE disappears before publication while SPECOUT + outcome.json survive."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    assert "case_pts.tab" in SR.declared_outputs(_deck_text_for_spec({"name": "case", "deck_mode": "table_and_spec"}))
    sentinel = _setup_damage(req, "case_pts.tab", "move")
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=_deck_damage_once_runner, **t.QUIET)
    assert sentinel.is_file() and not (rd / "case_pts.tab").exists()
    assert (rd / "case_pts.spc").is_file() and (rd / "outcome.json").is_file()

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"missing declared TABLE was falsely reused: {retry}"
    assert (rd / "case_pts.tab").is_file()
    assert t._dispatch_count(req) == 2

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P03: declared BLOCK missing
def test_r07_p03_offline_declared_block_missing_with_surviving_table(tmp_path):
    """P03: Generated BLOCK target removed before publication while TABLE + outcome.json survive."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "block_and_table"})
    declared = SR.declared_outputs(_deck_text_for_spec({"name": "case", "deck_mode": "block_and_table"}))
    assert "case_map.mat" in declared and "case_pts.tab" in declared
    sentinel = _setup_damage(req, "case_map.mat", "move")
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=_deck_damage_once_runner, **t.QUIET)
    assert sentinel.is_file() and not (rd / "case_map.mat").exists()
    assert (rd / "case_pts.tab").is_file()

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"missing declared BLOCK was falsely reused: {retry}"
    assert (rd / "case_map.mat").is_file()
    assert t._dispatch_count(req) == 2

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P04: .tbl outside old suffix list
def test_r07_p04_declared_tbl_outside_suffix_list_missing_before_publication(tmp_path):
    """P04: Declared TABLE with .tbl extension (outside RESULT_SUFFIXES) removed before publication."""
    assert not "case_pts.tbl".endswith(BR.RESULT_SUFFIXES)
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "tbl_extension"})
    assert "case_pts.tbl" in SR.declared_outputs(_deck_text_for_spec({"name": "case", "deck_mode": "tbl_extension"}))
    sentinel = _setup_damage(req, "case_pts.tbl", "move")
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=_deck_damage_once_runner, **t.QUIET)
    assert sentinel.is_file() and not (rd / "case_pts.tbl").exists()

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"missing declared .tbl output was falsely reused: {retry}"
    assert (rd / "case_pts.tbl").is_file()
    assert t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P05: replaced by directory
def test_r07_p05_required_output_replaced_by_directory_before_publication(tmp_path):
    """P05: Required output replaced by a directory before publication -> no trusted PASS, no crash."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "single_table"})
    sentinel = _setup_damage(req, "case_pts.tab", "replace_with_dir")
    out = tmp_path / "out"
    rd = out / "case"

    first = B.run_batch([str(req)], out, jobs=1, runner=_deck_damage_once_runner, **t.QUIET)["case"]
    assert sentinel.is_file() and (rd / "case_pts.tab").is_dir()
    assert first["action"] in ("ran", "error")

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"directory-replaced required output was falsely reused: {retry}"
    assert (rd / "case_pts.tab").is_file() and not (rd / "case_pts.tab").is_dir()
    assert t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P06: symlink file before publication
def test_r07_p06_required_output_replaced_by_symlink_before_publication(tmp_path, monkeypatch):
    """P06: Required output replaced by real symlink to equal-byte sibling canary before publication.
    Must reject without opening/hashing the external canary. Never skips on Linux."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "single_table"})
    cur = BR.current(req, _deck_clean_runner, None, 1, "case")
    rd = tmp_path / "out" / "case"
    written = _write_declared_outputs(rd, {"name": "case", "deck_mode": "single_table"})
    prod = BR.produced(rd, ["outcome.json", *written])

    tab = rd / "case_pts.tab"
    orig_bytes = tab.read_bytes()
    canary = tmp_path / "p06_canary.tab"
    canary.write_bytes(orig_bytes)
    canary_sha = _sha256(canary)

    # Replace required output with real file symlink to equal-byte sibling canary.
    tab.unlink()
    try:
        tab.symlink_to(canary)
    except OSError as exc:
        if not sys.platform.startswith("linux") and t._is_unsupported_symlink_error(exc):
            pytest.skip(f"host cannot create file symlinks ({exc})")
        raise
    assert tab.is_symlink() and tab.resolve(strict=True) == canary.resolve(strict=True)
    assert not tab.resolve(strict=True).is_relative_to(rd.resolve())

    # Positive observer check outside protected measurement (proves observer catches symlink reads).
    with t._watch_path_reads(canary, monkeypatch) as deliberate_reads:
        assert tab.read_bytes() == orig_bytes
    assert len(deliberate_reads) >= 1

    # Protected publication call: must NOT publish a reusable record and must NOT read canary.
    pub_err = None
    with t._watch_path_reads(canary, monkeypatch) as canary_reads:
        try:
            BR.publish(rd, "case", BR.new_attempt(), cur, None, "PASS", cur["solver"], 0.01, req, produced=prod)
        except Exception as exc:
            pub_err = exc
    assert canary_reads == [], f"external canary was read during pre-publication inventory: {canary_reads}"
    assert canary.read_bytes() == orig_bytes and _sha256(canary) == canary_sha

    if pub_err is None:
        reuse, why, _, _ = BR.decide(rd, "case", cur, B.ACCEPT, False)
        assert not reuse, f"symlinked required output published a reusable PASS: {why}"


# ------------------------------------------------------------------ P07: parent dir symlink escape
def test_r07_p07_parent_dir_replaced_by_symlink_escape_before_publication(tmp_path, monkeypatch):
    """P07: Subdirectory holding declared output replaced by symlink to external dir before publication.
    Must reject traversal with zero external reads/writes. Never skips on Linux."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "subdir_table"})
    cur = BR.current(req, _deck_clean_runner, None, 1, "case")
    rd = tmp_path / "out" / "case"
    written = _write_declared_outputs(rd, {"name": "case", "deck_mode": "subdir_table"})
    prod = BR.produced(rd, ["outcome.json", *written])

    ext_dir = tmp_path / "ext_sub"
    ext_dir.mkdir()
    orig_bytes = (rd / "sub" / "case_pts.tab").read_bytes()
    canary = ext_dir / "case_pts.tab"
    canary.write_bytes(orig_bytes)
    canary_sha = _sha256(canary)

    shutil.rmtree(rd / "sub")
    sub_link = rd / "sub"
    try:
        sub_link.symlink_to(ext_dir, target_is_directory=True)
    except OSError as exc:
        if not sys.platform.startswith("linux") and t._is_unsupported_symlink_error(exc):
            pytest.skip(f"host cannot create directory symlinks ({exc})")
        raise
    assert sub_link.is_symlink() and sub_link.resolve(strict=True) == ext_dir.resolve(strict=True)

    pub_err = None
    with t._watch_path_reads(canary, monkeypatch) as canary_reads:
        try:
            BR.publish(rd, "case", BR.new_attempt(), cur, None, "PASS", cur["solver"], 0.01, req, produced=prod)
        except Exception as exc:
            pub_err = exc
    assert canary_reads == [], f"external canary under symlinked parent dir was read: {canary_reads}"
    assert canary.read_bytes() == orig_bytes and _sha256(canary) == canary_sha

    if pub_err is None:
        reuse, why, _, _ = BR.decide(rd, "case", cur, B.ACCEPT, False)
        assert not reuse, f"parent-dir symlink escape published a reusable PASS: {why}"


# ------------------------------------------------------------------ P08: prior PASS + forced loss
def test_r07_p08_prior_valid_pass_not_rescued_after_forced_loss(tmp_path):
    """P08: Prior valid PASS followed by forced attempt losing required output: old marker cannot
    rescue the failed attempt; next clean resume must run and restore."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    out = tmp_path / "out"
    rd = out / "case"

    assert B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]["action"] == "ran"
    assert B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]["action"] == "reused"
    assert t._dispatch_count(req) == 1

    sentinel = _setup_damage(req, "case_pts.tab", "move")
    B.run_batch([str(req)], out, jobs=1, redo=True, runner=_deck_damage_once_runner, **t.QUIET)
    assert sentinel.is_file() and not (rd / "case_pts.tab").exists()
    assert t._dispatch_count(req) == 2

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"forced attempt with lost output was falsely reused: {retry}"
    assert (rd / "case_pts.tab").is_file()
    assert t._dispatch_count(req) == 3

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 3


# ------------------------------------------------------------------ P09: valid positive controls
@pytest.mark.parametrize(
    "deck_mode",
    ["table_and_spec", "no_table", "table_to_print"],
    ids=["paired_valid_table_and_spec", "no_table_request", "table_to_print_optional_absent"],
)
def test_r07_p09_valid_no_table_print_and_optional_controls_reuse_cleanly(tmp_path, deck_mode):
    """P09: Valid paired case, no-table request, and TABLE to PRINT (with optional plots/logs absent)
    must reuse cleanly with zero spurious reruns."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": deck_mode})
    out = tmp_path / "out"

    led1 = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert led1["action"] == "ran" and led1["status"] == "PASS"
    assert t._dispatch_count(req) == 1

    led2 = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert led2["action"] == "reused" and led2["status"] == "PASS"
    assert t._dispatch_count(req) == 1


# ------------------------------------------------------------------ P10: old incomplete marker/inventory
def test_r07_p10_old_incomplete_marker_and_inventory_repaired_on_resume(tmp_path):
    """P10: Marker and inventory both agree on an incomplete required set from an older writer
    (omitting declared case_pts.tab, which is missing on disk). Resume must repair by running."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    out = tmp_path / "out"
    rd = out / "case"

    B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)
    assert (rd / "case_pts.tab").is_file() and (rd / "case_pts.spc").is_file()

    # Simulate old-writer incomplete publication: delete case_pts.tab and re-bind record + marker
    # so both agree on ['case_pts.spc', 'outcome.json'] with a valid run_record_sha256 pin.
    (rd / "case_pts.tab").unlink()
    rec = json.loads((rd / RR.NAME).read_text(encoding="utf-8"))
    rec["outputs"] = t._valid_inventory_entries(
        rd, [("case_pts.spc", "required"), ("outcome.json", "required")]
    )
    t._rebind_record(rd, rec, update_marker_sha=True, marker_outputs=["case_pts.spc", "outcome.json"])
    t._assert_marker_pins_record(rd)

    retry = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert retry["action"] == "ran", f"old incomplete marker/inventory was falsely reused: {retry}"
    assert (rd / "case_pts.tab").is_file()
    assert t._dispatch_count(req) == 2

    reuse = B.run_batch([str(req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET)["case"]
    assert reuse["action"] == "reused" and t._dispatch_count(req) == 2


# ------------------------------------------------------------------ P11: post-inventory pre-marker loss
def test_r07_p11_post_inventory_pre_marker_loss_not_reused(tmp_path, monkeypatch):
    """P11: Deterministic call-through hook removes case_pts.tab AFTER inventory() and RR.write()
    but BEFORE write_marker() commits batch_done.json. Result must never be reusable."""
    req = t._write_yaml(tmp_path / "case.yaml", {"name": "case", "deck_mode": "table_and_spec"})
    cur = BR.current(req, _deck_clean_runner, None, 1, "case")
    rd = tmp_path / "out" / "case"
    written = _write_declared_outputs(rd, {"name": "case", "deck_mode": "table_and_spec"})
    prod = BR.produced(rd, ["outcome.json", *written])

    real_write_marker = BR.write_marker
    hook_fired = []

    def drop_before_marker(rundir, data):
        tab = Path(rundir) / "case_pts.tab"
        if tab.is_file() and not hook_fired:
            tab.unlink()
            hook_fired.append("dropped_before_write_marker")
        return real_write_marker(rundir, data)

    monkeypatch.setattr(BR, "write_marker", drop_before_marker)
    pub_err = None
    try:
        BR.publish(rd, "case", BR.new_attempt(), cur, None, "PASS", cur["solver"], 0.01, req, produced=prod)
    except Exception as exc:
        pub_err = exc
    monkeypatch.undo()

    assert hook_fired == ["dropped_before_write_marker"]
    assert not (rd / "case_pts.tab").exists()
    # Whether publish caught it or deferred detection to decide(), reuse MUST be refused.
    reuse, why, compat, _ = BR.decide(rd, "case", cur, B.ACCEPT, False)
    assert not reuse, f"post-inventory pre-marker loss was falsely reused (pub_err={pub_err}): {why}"
    if pub_err is None:
        codes = {r["code"] for r in compat["reasons"]}
        assert "output_missing" in codes, f"expected output_missing, got {codes} ({why})"


# ------------------------------------------------------------------ P12: peer isolation & repair pin
def test_r07_p12_peer_isolation_and_repaired_marker_pins_record_sha(tmp_path):
    """P12: Damaged case loses declared table before publication; clean peer succeeds.
    On resume, ONLY damaged case reruns, peer stays reused with untouched bytes, and repaired
    marker pins exact run_record.json SHA-256."""
    dmg_req = t._write_yaml(tmp_path / "damaged.yaml", {"name": "damaged", "deck_mode": "table_and_spec"})
    peer_req = t._write_yaml(tmp_path / "peer.yaml", {"name": "peer", "deck_mode": "table_and_spec"})
    sentinel = _setup_damage(dmg_req, "damaged_pts.tab", "move")
    out = tmp_path / "out"

    B.run_batch(
        [str(dmg_req), str(peer_req)], out, jobs=1, runner=_deck_damage_once_runner, **t.QUIET
    )
    assert sentinel.is_file() and not (out / "damaged" / "damaged_pts.tab").exists()
    peer_tab = out / "peer" / "peer_pts.tab"
    assert peer_tab.is_file()
    peer_sha_before = _sha256(peer_tab)

    led2 = B.run_batch(
        [str(dmg_req), str(peer_req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET
    )
    assert led2["damaged"]["action"] == "ran", f"damaged case was falsely reused: {led2['damaged']}"
    assert led2["peer"]["action"] == "reused", f"clean peer was unnecessarily rerun: {led2['peer']}"
    assert (t._dispatch_count(dmg_req), t._dispatch_count(peer_req)) == (2, 1)
    assert _sha256(peer_tab) == peer_sha_before
    assert (out / "damaged" / "damaged_pts.tab").is_file()

    # Repaired marker pins exact run_record.json SHA-256 and includes damaged_pts.tab.
    t._assert_marker_pins_record(out / "damaged")
    repaired_marker = json.loads((out / "damaged" / BR.DONE).read_text(encoding="utf-8"))
    assert "damaged_pts.tab" in repaired_marker["outputs"]

    led3 = B.run_batch(
        [str(dmg_req), str(peer_req)], out, jobs=1, runner=_deck_clean_runner, **t.QUIET
    )
    assert (led3["damaged"]["action"], led3["peer"]["action"]) == ("reused", "reused")
    assert (t._dispatch_count(dmg_req), t._dispatch_count(peer_req)) == (2, 1)
