"""RUN-03: Split quality record (execution / numerical / physical / input / validation / qualification)."""
from __future__ import annotations

import json
from pathlib import Path

from swanagent.pipeline import RunOutcome, _finish
from swanagent.summary import PointRow, TableSummary
from swanagent.quality import (
    QUALITY_DIMENSIONS,
    build_quality_record,
    format_quality_summary,
    legacy_status,
    quality_from_outcome_file,
)
from swanagent.standards import standards_meta


def test_synthetic_pass_still_reports_no_field_validation_or_qualification():
    outcome = {
        "name": "sloping_beach",
        "status": "PASS",
        "stage": "done",
        "error": None,
        "run": {"completed": True, "errors": [], "warnings": [], "final_accuracy_pct": 100.0},
        "checks": [
            {"name": "norm_end", "status": "PASS", "detail": "normal end"},
            {"name": "accuracy", "status": "PASS", "detail": "100%"},
            {"name": "analytic:shoaling", "status": "PASS", "detail": "within 2%"},
        ],
        "summary": [{"file": "tab.tab", "points": [{"name": "P1", "hs": 1.2}]}],
        "standards_meta": standards_meta(
            workflow="swan_run",
            standards=[],
            datum=None,
            defaulted_inputs=["bottom friction: SWAN default JONSWAP"],
        ),
    }
    q = build_quality_record(outcome)
    assert tuple(q.keys()) == QUALITY_DIMENSIONS
    assert legacy_status(outcome) == "PASS"
    assert q == {
        "execution": "PASS",
        "numerical_checks": "PASS",
        "physical_plausibility": "PASS",
        "input_quality": "REVIEW_REQUIRED",
        "observational_validation": "NOT_PERFORMED",
        "engineering_qualification": "NOT_ESTABLISHED",
    }

    txt = format_quality_summary(q, status="PASS")
    assert "observational_validation: NOT_PERFORMED" in txt
    assert "engineering_qualification: NOT_ESTABLISHED" in txt


def test_near_dry_warn_matches_split_dimensions():
    outcome = {
        "name": "rocky_coast",
        "status": "WARN",
        "stage": "done",
        "error": None,
        "run": {"completed": True, "errors": [], "warnings": [], "final_accuracy_pct": 99.5},
        "checks": [
            {"name": "norm_end", "status": "PASS", "detail": "normal end"},
            {"name": "accuracy", "status": "PASS", "detail": "99.5%"},
            {"name": "near_dry:hs_d", "status": "WARN", "detail": "Hs/d = 1.8 at edge cell"},
        ],
        "summary": [{"file": "tab.tab", "points": [{"name": "P1", "hs": 0.9}]}],
        "standards_meta": standards_meta(
            workflow="swan_run",
            standards=[],
            datum=None,
            defaulted_inputs=["depth-induced breaking: SWAN default"],
        ),
    }
    q = build_quality_record(outcome)
    assert q == {
        "execution": "PASS",
        "numerical_checks": "PASS",
        "physical_plausibility": "WARN",
        "input_quality": "REVIEW_REQUIRED",
        "observational_validation": "NOT_PERFORMED",
        "engineering_qualification": "NOT_ESTABLISHED",
    }


def test_failed_execution_sets_execution_fail():
    outcome = {
        "name": "bad_run",
        "status": "FAIL",
        "stage": "run",
        "error": "SWAN aborted",
        "run": {"completed": False, "errors": ["Severe error"]},
        "checks": [],
        "summary": [],
    }
    q = build_quality_record(outcome)
    assert q["execution"] == "FAIL"
    assert q["observational_validation"] == "NOT_PERFORMED"
    assert q["engineering_qualification"] == "NOT_ESTABLISHED"


def test_observational_validation_and_clean_inputs():
    outcome = {
        "name": "calibrated_site",
        "status": "PASS",
        "stage": "done",
        "error": None,
        "run": {"completed": True, "errors": []},
        "checks": [{"name": "norm_end", "status": "PASS", "detail": "ok"}],
        "summary": [{"file": "tab.tab", "points": [{"name": "P1", "hs": 1.1}]}],
        "standards_meta": standards_meta(
            workflow="swan_run",
            standards=[],
            datum="MSL (local gauge)",
            defaulted_inputs=[],
            guessed_inputs=[],
            extrapolated=[],
        ),
    }
    q = build_quality_record(outcome, validation={"n": 87, "r": 0.88, "si": 0.19})
    assert q["input_quality"] == "PASS"
    assert q["observational_validation"] == "PERFORMED"
    assert q["engineering_qualification"] == "NOT_ESTABLISHED"


def test_manifest_unresolved_inputs_marks_review_required():
    outcome = {
        "name": "run_with_manifest",
        "status": "PASS",
        "stage": "done",
        "error": None,
        "run": {"completed": True, "errors": []},
        "checks": [{"name": "norm_end", "status": "PASS", "detail": "ok"}],
        "summary": [{"file": "tab.tab"}],
        "standards_meta": standards_meta(workflow="swan_run", standards=[], datum="MSL"),
    }
    q = build_quality_record(outcome, manifest={"unresolved_inputs": ["auto_forcing.nc"]})
    assert q["input_quality"] == "REVIEW_REQUIRED"


def test_legacy_outcome_json_and_pipeline_finish(tmp_path: Path):
    # 1. Legacy v0.2.x outcome.json without 'quality'
    legacy_path = tmp_path / "legacy_outcome.json"
    legacy_path.write_text(
        json.dumps(
            {
                "name": "old_run",
                "status": "PASS",
                "stage": "done",
                "error": None,
                "run": {"completed": True},
                "checks": [{"name": "norm_end", "status": "PASS", "detail": "ok"}],
                "summary": [{"file": "t.tab"}],
            }
        ),
        encoding="utf-8",
    )
    rec = quality_from_outcome_file(legacy_path)
    assert rec["status"] == "PASS"
    assert rec["quality"]["execution"] == "PASS"
    assert rec["quality"]["observational_validation"] == "NOT_PERFORMED"
    assert rec["quality"]["engineering_qualification"] == "NOT_ESTABLISHED"

    # 2. Pipeline _finish writes both legacy status and split quality to outcome.json & report.txt
    rd = tmp_path / "new_run"
    out = RunOutcome(
        name="synthetic_beach",
        workdir=rd,
        stage="done",
        run={"completed": True, "version": "41.51", "elapsed_s": 1.0, "final_accuracy_pct": 100.0, "errors": [], "warnings": []},
        checks=[
            {"name": "norm_end", "status": "PASS", "detail": "normal end"},
            {"name": "analytic:shoaling", "status": "PASS", "detail": "ok"},
        ],
        check_status="PASS",
        summary=[
            TableSummary(
                file="tab.tab",
                location="PTS",
                kind="points",
                period_name="TPS",
                dir_name="DIR",
                rows=[PointRow("P1", 0.0, 0.0, 1.2, 10.0, 270.0)],
            )
        ],
        standards_meta=standards_meta(workflow="swan_run", standards=[], datum=None),
    )
    _finish(out)
    assert out.status == "PASS"
    assert out.quality is not None
    assert out.quality["observational_validation"] == "NOT_PERFORMED"

    saved = json.loads((rd / "outcome.json").read_text(encoding="utf-8"))
    assert saved["status"] == "PASS"
    assert saved["quality"]["execution"] == "PASS"
    assert saved["quality"]["observational_validation"] == "NOT_PERFORMED"
    assert saved["quality"]["engineering_qualification"] == "NOT_ESTABLISHED"

    rep = (rd / "report.txt").read_text(encoding="utf-8")
    assert "observational_validation: NOT_PERFORMED" in rep
    assert "engineering_qualification: NOT_ESTABLISHED" in rep
