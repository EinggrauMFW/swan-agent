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


def test_checker_family_routing_matrix_and_edge_cases():
    # Probe matrix: surf_dissipation:map, points:station -> physical; accuracy -> numerical
    expected = {
        "surf_dissipation:map": ("PASS", "WARN"),
        "points:station": ("PASS", "WARN"),
        "accuracy": ("WARN", "PASS"),
    }
    for warning, (exp_num, exp_phys) in expected.items():
        checks = [
            {"name": "norm_end", "status": "PASS"},
            {"name": "near_dry:map", "status": "PASS"},
            {"name": warning, "status": "WARN"},
        ]
        q = build_quality_record({"run": {"completed": True}, "checks": checks})
        assert (q["numerical_checks"], q["physical_plausibility"]) == (exp_num, exp_phys), warning

    # Mixed severity and failure case
    q_fail = build_quality_record(
        {
            "run": {"completed": True},
            "checks": [
                {"name": "norm_end", "status": "PASS"},
                {"name": "accuracy", "status": "WARN"},
                {"name": "near_dry:map", "status": "WARN"},
                {"name": "no_waves", "status": "FAIL"},
            ],
        }
    )
    assert q_fail["numerical_checks"] == "WARN"
    assert q_fail["physical_plausibility"] == "FAIL"

    # Skipped-only checks -> NOT_PERFORMED
    q_skip = build_quality_record(
        {
            "run": {"completed": True},
            "checks": [
                {"name": "reference:tab.tab", "status": "SKIP"},
                {"name": "analytic", "status": "SKIP"},
            ],
        }
    )
    assert q_skip["numerical_checks"] == "NOT_PERFORMED"
    assert q_skip["physical_plausibility"] == "NOT_PERFORMED"

    # Unknown check family WARN must not silently imply physical PASS
    q_unk = build_quality_record(
        {
            "run": {"completed": True},
            "checks": [
                {"name": "norm_end", "status": "PASS"},
                {"name": "near_dry:map", "status": "PASS"},
                {"name": "future_coastal_check:map", "status": "WARN"},
            ],
        }
    )
    assert q_unk["physical_plausibility"] == "WARN"


def test_real_swancheck_near_dry_and_points_output_through_quality(tmp_path: Path):
    from swancheck import checks as C
    from swancheck import parsers as P

    # Build a real SWAN folder using SWAN's standard 7-line table header
    (tmp_path / "demo.swn").write_text(
        "PROJ 'T' 'A1'\n"
        "CGRID 0 0 0 100 100 10 10 CIRCLE 36 0.05 1.0 30\n"
        "FRAME 'MAP' 0 0 0 100 100 10 10\n"
        "TABLE 'MAP' HEAD 'map.tab' XP YP DEP HS QB DISSURF\n"
        "POINTS 'PTS' 20 50 95 50\n"
        "TABLE 'PTS' HEAD 'pts.tab' TIME XP YP DEP HS QB\n"
        "COMPUTE STAT\n"
        "STOP\n",
        encoding="utf-8",
    )
    def _write_tab(path: Path, name: str, labels: list[str], rows):
        head = [
            "%", "%", f"% Run:A1    Table:{name:<16}SWAN version:41.51AB", "%",
            "%  " + "  ".join(labels), "%  " + "  ".join("[ ]" for _ in labels), "%",
        ]
        path.write_text("\n".join(head + ["  ".join(f"{v:g}" for v in r) for r in rows]) + "\n", encoding="utf-8")

    map_rows = []
    for j in range(11):
        for i in range(11):
            x, y = 10.0 * i, 10.0 * j
            d = 10.0 - 0.105 * x
            if d <= 0:
                map_rows.append([x, y, -99, -9, -1, -9])
                continue
            hs = min(2.0, 0.8 * d)
            qb = 0.3 if hs < 2.0 else 0.0
            ds = 0.01 * (1 + 0.01 * i * j) if qb else 0.0
            if (i, j) == (9, 5):
                d, hs = 0.055, 0.40  # Hs/d > 1.5 near-dry spike
            if (i, j) == (9, 3):
                ds = 2.0  # DISSURF spike
            map_rows.append([x, y, round(d, 3), hs, qb, ds])
    _write_tab(tmp_path / "map.tab", "MAP", ["Xp", "Yp", "Depth", "Hsig", "Qb", "Ssurf"], map_rows)
    _write_tab(
        tmp_path / "pts.tab",
        "PTS",
        ["Time", "Xp", "Yp", "Depth", "Hsig", "Qb"],
        [[20240101.0, 20, 50, 8.0, 1.6, 0.0], [20240101.0, 95, 50, -99.0, -9.0, -1.0]],
    )
    (tmp_path / "PTS.names").write_text("OFF\nDRY_EDGE\n", encoding="utf-8")
    swn = P.parse_swn(tmp_path / "demo.swn")
    tables = {t.fname: C._load_table(tmp_path / t.fname, swn) for t in swn.tables}
    rep = C.RunReport("demo", "demo.swn", tmp_path)
    rep.add("norm_end", C.PASS, "normal end")
    C._check_near_dry(rep, swn, tables, C.Options())
    C._check_point_states(rep, tmp_path, swn, tables, C.Options())

    checks = [c.__dict__ for c in rep.checks]
    names = [c["name"] for c in checks]
    assert "near_dry:map.tab" in names
    assert "surf_dissipation:map.tab" in names
    assert "points:pts.tab" in names

    q = build_quality_record({"run": {"completed": True}, "checks": checks})
    assert q["numerical_checks"] == "PASS"
    assert q["physical_plausibility"] == "WARN"
    assert q["observational_validation"] == "NOT_PERFORMED"


def test_input_quality_consumes_datum_alignment_and_legacy_conflicts():
    # 1. Structured datum_alignment unresolved (both verified=False and verified=True)
    for verified in (False, True):
        sm = {
            "workflow": "test",
            "datum": "MSL",
            "guessed_inputs": [],
            "defaulted_inputs": [],
            "extrapolated": [],
            "provenance": {
                "datum": {"source": "user", "value": "MSL", "verified": verified},
                "bathymetry_datum": {"source": "user", "value": "MSL", "verified": verified},
                "water_level_datum": {"source": "user", "value": "LAT", "verified": verified},
            },
            "datum_alignment": {
                "status": "unresolved",
                "all_verified": False,
                "conflicts": [{"components": ["bathymetry", "water_level"], "labels": ["MSL", "LAT"], "resolved": False}],
                "missing_components": [],
            },
        }
        q = build_quality_record({"standards_meta": sm})
        assert q["input_quality"] == "REVIEW_REQUIRED"

    # 2. Legacy metadata lacking datum_alignment but with conflicting component datum labels
    sm_legacy_conflict = {
        "workflow": "test",
        "datum": "MSL",
        "guessed_inputs": [],
        "defaulted_inputs": [],
        "extrapolated": [],
        "provenance": {
            "datum": {"source": "user", "value": "MSL", "verified": True},
            "bathymetry_datum": {"source": "user", "value": "MSL", "verified": True},
            "water_level_datum": {"source": "user", "value": "LAT", "verified": True},
        },
    }
    assert build_quality_record({"standards_meta": sm_legacy_conflict})["input_quality"] == "REVIEW_REQUIRED"

    # 3. Aligned verified clean inputs -> PASS
    sm_clean = {
        "workflow": "test",
        "datum": "MSL",
        "guessed_inputs": [],
        "defaulted_inputs": [],
        "extrapolated": [],
        "provenance": {
            "datum": {"source": "user", "value": "MSL", "verified": True},
            "bathymetry_datum": {"source": "user", "value": "MSL", "verified": True},
            "water_level_datum": {"source": "user", "value": "MSL", "verified": True},
        },
        "datum_alignment": {"status": "aligned", "all_verified": True, "conflicts": [], "missing_components": []},
    }
    assert build_quality_record({"standards_meta": sm_clean})["input_quality"] == "PASS"


def test_stored_quality_recomputed_when_new_conflicting_evidence_supplied(tmp_path: Path):
    p = tmp_path / "outcome.json"
    p.write_text(
        json.dumps(
            {
                "name": "stale_case",
                "status": "PASS",
                "stage": "done",
                "error": None,
                "run": {"completed": True},
                "checks": [{"name": "norm_end", "status": "PASS"}],
                "standards_meta": {
                    "datum": "MSL",
                    "guessed_inputs": [],
                    "defaulted_inputs": [],
                    "extrapolated": [],
                },
                "quality": {
                    "execution": "PASS",
                    "numerical_checks": "PASS",
                    "physical_plausibility": "NOT_PERFORMED",
                    "input_quality": "PASS",
                    "observational_validation": "NOT_PERFORMED",
                    "engineering_qualification": "NOT_ESTABLISHED",
                },
            }
        ),
        encoding="utf-8",
    )
    # Supplying newly discovered unresolved manifest inputs must invalidate stale input_quality=PASS
    rec = quality_from_outcome_file(p, manifest={"unresolved_inputs": ["bathy.bot"]})
    assert rec["quality"]["input_quality"] == "REVIEW_REQUIRED"

