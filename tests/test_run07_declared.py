"""R07-01: outputs named by the planned deck are required before a PASS is published or reused.

Offline. A deck runner plans one generated deck (role "deck", as pipeline.plan_bindings does),
copies it into the case folder and writes the files it names unless told to drop some.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import swan_runner as SR
from swanagent import batch as B
from swanagent import batchrecord as BR
from swanagent import runrecord as RR

QUIET = dict(log=lambda *a, **k: None, plot=False)
DECK = ("PROJ 'x' '1'\n"
        "POINTS 'P' 2000. 2000.\n"
        "TABLE 'P' HEAD 'flat_pts.tab' HSIGN\n"
        "SPECOUT 'P' SPEC2D 'flat_pts.spc'\n"
        "COMPUTE\nSTOP\n")


def _solver(threads, mpi):
    p = Path(__file__).parent / "fixtures" / "solver_identity" / "serial_reference.json"
    return json.loads(p.read_text(encoding="utf-8"))


class DeckRunner:
    """Module-level class so ProcessPool workers can pickle it."""

    def __init__(self, deck=DECK, drop=(), as_dir=(), status="PASS", damage=None, evidence=True,
                 body="% table\n1.0\n", gap=None):
        self.deck, self.drop, self.as_dir, self.status = deck, set(drop), set(as_dir), status
        self.damage, self.evidence, self.body, self.gap = damage, evidence, body, gap

    def bindings(self, req):
        d = Path(req).parent / "_plan" / "flat.swn"
        d.parent.mkdir(exist_ok=True)
        d.write_text(self.deck)
        return [{"id": "plan.flat.run.deck", "role": "deck", "origin": "generated", "path": d,
                 "locator": "generated/flat.swn"}]

    def solver(self, threads, mpi):
        return _solver(threads, mpi)

    def __call__(self, req, rundir, threads, timeout, plot, theme=None):
        rd = Path(rundir)
        rd.mkdir(parents=True, exist_ok=True)
        with (Path(req).parent / "dispatch.log").open("ab") as f:
            f.write(b"x")
        (rd / "flat.swn").write_text(self.deck)
        for f in SR.declared_outputs(self.deck):
            if f in self.as_dir:
                (rd / f).mkdir(parents=True)
            elif f not in self.drop:
                (rd / f).parent.mkdir(parents=True, exist_ok=True)
                (rd / f).write_text(self.body)
        (rd / "outcome.json").write_text(json.dumps({"status": self.status}))
        names = ["outcome.json", *SR.declared_outputs(self.deck)]
        ev = BR.produced(rd, names)
        if self.gap == "none":                   # R07-01C: capture missed the table (None)
            ev["files"]["flat_pts.tab"] = None
            ev["late"] = BR.produced(rd, ["flat_pts.tab"])["files"]
        elif self.gap == "late_only":            # table only in late evidence
            ev["late"] = {"flat_pts.tab": ev["files"].pop("flat_pts.tab")}
        if self.damage is not None:              # R07-01B: changed after the producer vouched
            (rd / "flat_pts.tab").write_bytes(self.damage)
        return {"status": self.status, "produced": ev} if self.evidence else self.status


def _go(tmp_path, runner):
    req = tmp_path / "flat.yaml"
    if not req.exists():
        req.write_text("name: flat\n")
    return B.run_batch([str(req)], tmp_path / "out", jobs=1, runner=runner, **QUIET)["flat"]


def _launches(tmp_path):
    p = tmp_path / "dispatch.log"
    return len(p.read_bytes()) if p.exists() else 0


@pytest.mark.parametrize("line, want", [
    ("TABLE 'P' HEAD 'a.tab' HSIGN", ["a.tab"]),
    ("TABLE 'P' NOHEAD 'out/b.tbl' HSIGN", ["out/b.tbl"]),
    ("TAB 'P' INDEXED \"c.txt\" HSIGN", ["c.txt"]),
    ("TABLE 'P' HEAD HSIGN", []),                               # to PRINT: no file
    ("BLOCK 'COMPGRID' NOHEAD 'map.mat' LAYOUT 3 HSIGN", ["map.mat"]),
    ("SPECOUT 'P' SPEC1D 'p.sp1'", ["p.sp1"]),
    ("NESTOUT 'harbour' 'harbour.nst'", ["harbour.nst"]),
    ("TABLE 'P' HEAD &\n 'cont.tab' HSIGN", ["cont.tab"]),
    ("$ TABLE 'P' HEAD 'comment.tab' HSIGN", []),
])
def test_declared_outputs_grammar(line, want):
    assert SR.declared_outputs(line + "\n") == want


def test_missing_declared_table_is_not_published_then_recovers(tmp_path):
    bad = _go(tmp_path, DeckRunner(drop={"flat_pts.tab"}))
    assert bad["action"] == "error" and "flat_pts.tab" in bad["error"], bad
    assert not (tmp_path / "out" / "flat" / BR.DONE).exists()
    again = _go(tmp_path, DeckRunner())
    assert again["action"] == "ran" and again["status"] == "PASS", again
    assert _go(tmp_path, DeckRunner())["action"] == "reused"
    assert _launches(tmp_path) == 2
    marker = json.loads((tmp_path / "out" / "flat" / BR.DONE).read_text())
    assert marker["outputs"] == ["flat_pts.spc", "flat_pts.tab", "outcome.json"]


def test_declared_file_with_any_suffix_is_required(tmp_path):
    deck = DECK.replace("'flat_pts.tab'", "'flat_pts.tbl'")
    assert _go(tmp_path, DeckRunner(deck=deck, drop={"flat_pts.tbl"}))["action"] == "error"
    assert _go(tmp_path, DeckRunner(deck=deck))["status"] == "PASS"
    marker = json.loads((tmp_path / "out" / "flat" / BR.DONE).read_text())
    assert "flat_pts.tbl" in marker["outputs"]


def test_directory_at_declared_path_is_not_published(tmp_path):
    r = _go(tmp_path, DeckRunner(as_dir={"flat_pts.tab"}))
    assert r["action"] == "error" and not (tmp_path / "out" / "flat" / BR.DONE).exists(), r


def test_no_table_deck_stays_reusable(tmp_path):
    deck = "PROJ 'x' '1'\nCOMPUTE\nSTOP\n"
    assert _go(tmp_path, DeckRunner(deck=deck))["status"] == "PASS"
    assert _go(tmp_path, DeckRunner(deck=deck))["action"] == "reused"


def test_fail_without_tables_is_recorded_not_reused(tmp_path):
    r = _go(tmp_path, DeckRunner(drop={"flat_pts.tab", "flat_pts.spc"}, status="FAIL"))
    assert r["action"] == "ran" and r["status"] == "FAIL", r
    assert _go(tmp_path, DeckRunner())["action"] == "ran"


def test_previously_incomplete_inventory_is_not_reused(tmp_path):
    """A pinned inventory that omits a declared table (as 05ceb2b could write) reruns."""
    assert _go(tmp_path, DeckRunner())["status"] == "PASS"
    rd = tmp_path / "out" / "flat"
    rec = json.loads((rd / RR.NAME).read_text())
    rec["outputs"]["files"] = [e for e in rec["outputs"]["files"] if e["path"] != "flat_pts.tab"]
    raw = (json.dumps(rec, indent=1) + "\n").encode()
    (rd / RR.NAME).write_bytes(raw)
    (rd / "flat_pts.tab").unlink()
    m = json.loads((rd / BR.DONE).read_text())
    m["run_record_sha256"] = hashlib.sha256(raw).hexdigest()
    m["outputs"] = ["flat_pts.spc", "outcome.json"]
    BR.write_marker(rd, m)
    r = _go(tmp_path, DeckRunner())
    assert r["action"] == "ran" and "outputs_corrupt" in r["reasons"], r


def test_loss_after_record_before_marker_fails_closed(tmp_path, monkeypatch):
    assert _go(tmp_path, DeckRunner())["status"] == "PASS"
    rd = tmp_path / "out" / "flat"
    rec = json.loads((rd / RR.NAME).read_text())
    (rd / BR.DONE).unlink()
    real = RR.write

    def write_then_lose(rundir, record):
        sha = real(rundir, record)
        (Path(rundir) / "flat_pts.tab").unlink()
        return sha
    monkeypatch.setattr(RR, "write", write_then_lose)
    req = tmp_path / "flat.yaml"
    cur = BR.current(req, DeckRunner(), None, 1, "flat")
    ev = BR.produced(rd, ["outcome.json", "flat_pts.tab", "flat_pts.spc"])
    with pytest.raises(RuntimeError, match="output_missing"):
        BR.publish(rd, "flat", "a1", cur, rec["compat"], "PASS", _solver(None, 1), 0, req, produced=ev)
    assert not (rd / BR.DONE).exists()
    monkeypatch.undo()
    assert _go(tmp_path, DeckRunner())["action"] == "ran"
    assert _go(tmp_path, DeckRunner())["action"] == "reused"


def test_changed_deck_in_folder_blocks_reuse(tmp_path):
    """Declared outputs cannot be established from a deck that is not the planned one."""
    assert _go(tmp_path, DeckRunner())["status"] == "PASS"
    rd = tmp_path / "out" / "flat"
    (rd / "flat.swn").write_text(DECK + "$ edited\n")
    r = _go(tmp_path, DeckRunner())
    assert r["action"] == "ran" and "outputs_corrupt" in r["reasons"], r


# ---------------------------------------------------------------- R07-01B producer evidence
@pytest.mark.parametrize("damage", [b"", b"% table\n", b"% table\n2.0\n"])
def test_damage_after_producer_is_not_published(tmp_path, damage):
    """Empty, header-only and same-size edits after the producer hashed the table."""
    bad = _go(tmp_path, DeckRunner(damage=damage))
    assert bad["action"] == "error" and "output_changed before publication" in bad["error"], bad
    assert not (tmp_path / "out" / "flat" / BR.DONE).exists()
    assert _go(tmp_path, DeckRunner())["action"] == "ran"
    assert (tmp_path / "out" / "flat" / "flat_pts.tab").read_text() == "% table\n1.0\n"
    assert _go(tmp_path, DeckRunner())["action"] == "reused"
    assert _launches(tmp_path) == 2


def test_missing_producer_evidence_is_not_published(tmp_path):
    bad = _go(tmp_path, DeckRunner(evidence=False))
    assert bad["action"] == "error" and "no producer evidence" in bad["error"], bad


def test_table_without_data_rows_is_not_published(tmp_path):
    bad = _go(tmp_path, DeckRunner(body="% header only\n"))
    assert bad["action"] == "error" and "no data rows" in bad["error"], bad


class Plain(DeckRunner):
    """A custom runner with no generated deck in its plan."""

    def bindings(self, req):
        return []


def test_custom_runner_without_deck_keeps_suffix_rule(tmp_path):
    assert _go(tmp_path, Plain(evidence=False))["status"] == "PASS"
    rec = json.loads((tmp_path / "out" / "flat" / RR.NAME).read_text())
    assert rec["outputs"]["schema"] == "swanagent.outputs/1"
    assert _go(tmp_path, Plain(evidence=False))["action"] == "reused"


def test_record_without_producer_check_reruns_once(tmp_path):
    """Migration: a deck-planned PASS pinned before R07-01B (outputs/1) is outputs_unverified."""
    assert _go(tmp_path, DeckRunner())["status"] == "PASS"
    rd = tmp_path / "out" / "flat"
    rec = json.loads((rd / RR.NAME).read_text())
    assert rec["outputs"]["schema"] == "swanagent.outputs/3"
    rec["outputs"]["schema"] = "swanagent.outputs/1"
    raw = (json.dumps(rec, indent=1) + "\n").encode()
    (rd / RR.NAME).write_bytes(raw)
    m = json.loads((rd / BR.DONE).read_text())
    m["run_record_sha256"] = hashlib.sha256(raw).hexdigest()
    BR.write_marker(rd, m)
    r = _go(tmp_path, DeckRunner())
    assert r["action"] == "ran" and "outputs_unverified" in r["reasons"], r
    assert _go(tmp_path, DeckRunner())["action"] == "reused"


# ---------------------------------------------------------------- R07-01C capture gap
@pytest.mark.parametrize("gap, why", [("none", "output_missing at capture"),
                                      ("late_only", "producer evidence does not cover flat_pts.tab")])
def test_late_evidence_never_covers_a_declared_output(tmp_path, gap, why):
    bad = _go(tmp_path, DeckRunner(gap=gap))
    assert bad["action"] == "error" and why in bad["error"], bad
    assert not (tmp_path / "out" / "flat" / BR.DONE).exists()
    assert _go(tmp_path, DeckRunner())["action"] == "ran"
    assert _go(tmp_path, DeckRunner())["action"] == "reused"


def test_fallback_era_inventory_reruns_once(tmp_path):
    """outputs/2 (8038fb3, late scan could stand in for solver evidence) is outputs_unverified."""
    assert _go(tmp_path, DeckRunner())["status"] == "PASS"
    rd = tmp_path / "out" / "flat"
    rec = json.loads((rd / RR.NAME).read_text())
    rec["outputs"]["schema"] = "swanagent.outputs/2"
    raw = (json.dumps(rec, indent=1) + "\n").encode()
    (rd / RR.NAME).write_bytes(raw)
    m = json.loads((rd / BR.DONE).read_text())
    m["run_record_sha256"] = hashlib.sha256(raw).hexdigest()
    BR.write_marker(rd, m)
    r = _go(tmp_path, DeckRunner())
    assert r["action"] == "ran" and "outputs_unverified" in r["reasons"], r
    assert _go(tmp_path, DeckRunner())["action"] == "reused"
