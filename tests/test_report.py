"""Tests for the formal 13-section site report specification, template, and renderer."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("render_report", ROOT / "scripts" / "render_report.py")
render_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render_report)

SPEC_DOC = ROOT / "docs" / "report_template.md"
SKILL_TMPL = ROOT / ".agents" / "skills" / "swan-site-report" / "references" / "report-template.md"
EXAMPLE_REPORT = ROOT / "docs" / "examples" / "pelabuhanratu" / "report.md"


def _numbered_h2(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [h for h, _ in render_report.parse_h2_sections(text) if re.match(r"^\d+\.\s+", h)]


def test_canonical_sections_in_sync():
    expected = render_report.CANONICAL_HEADINGS
    assert len(expected) == 13
    assert _numbered_h2(SPEC_DOC) == expected
    assert _numbered_h2(SKILL_TMPL) == expected
    assert _numbered_h2(EXAMPLE_REPORT) == expected


def test_pelabuhanratu_example_passes_strict_check():
    res = render_report.check_report(EXAMPLE_REPORT.read_text(encoding="utf-8"))
    assert res["ok"], res
    assert res["missing"] == []
    assert res["out_of_order"] == []
    assert res["empty"] == []
    assert res["duplicates"] == []


def test_check_report_detects_missing_empty_and_order():
    partial = "\n".join([
        "## 2. Site Description",
        "Some text.",
        "",
        "## 1. Executive Summary",
        "<!-- comment only -->",
    ])
    res = render_report.check_report(partial)
    assert not res["ok"]
    assert "1. Executive Summary" in res["empty"]
    assert "2. Site Description" in res["out_of_order"]
    assert "3. Data Sources and QA" in res["missing"]
    assert len(res["missing"]) == 11


def test_fill_missing_sections_inserts_not_assessed_in_order():
    partial = "---\ntitle: Test\n---\n\n## 2. Site Description\n\nBay site.\n\n## 12. References\n\nRef 1.\n"
    filled, inserted = render_report.fill_missing_sections(partial)
    assert len(inserted) == 11
    res = render_report.check_report(filled)
    assert res["ok"], res
    assert "1. Executive Summary" in res["not_assessed"]
    assert "2. Site Description" not in res["not_assessed"]
    assert "12. References" not in res["not_assessed"]
    assert "13. Appendices" in res["not_assessed"]


def test_scaffold_report_and_cli_check(tmp_path: Path, capsys):
    out_md = tmp_path / "draft.md"
    render_report.main(["--scaffold", str(out_md), "--site", "Test Harbour"])
    assert out_md.is_file()
    text = out_md.read_text(encoding="utf-8")
    assert "Test Harbour" in text
    assert render_report.check_report(text)["ok"]

    render_report.main([str(out_md), "--check", "--strict"])
    captured = capsys.readouterr().out
    assert "Sections present: 13/13" in captured
    assert "Structure check: OK" in captured


def test_check_report_separates_whole_and_partial_not_assessed():
    text = "\n".join(
        f"## {h}\n\nText for this section.\n" for h in render_report.CANONICAL_HEADINGS)
    text = text.replace("## 9. Wave Energy Resource\n\nText for this section.",
                        "## 9. Wave Energy Resource\n\n> **Status: Not assessed.** Workflow not run.")
    text = text.replace("## 10. Coastal Impact\n\nText for this section.",
                        "## 10. Coastal Impact\n\nLongshore drift done.\n\n### 10.3 Cross-shore\n\n"
                        "> **Status: Not assessed.** Not computed.")
    text = text.replace("## 8. Water Levels\n\nText for this section.",
                        "## 8. Water Levels\n\nTide done; wave setup is Not assessed.")
    res = render_report.check_report(text)
    assert res["not_assessed"] == ["9. Wave Energy Resource"]
    assert res["partly_assessed"] == ["8. Water Levels", "10. Coastal Impact"]
