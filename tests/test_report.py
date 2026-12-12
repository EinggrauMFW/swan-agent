"""Tests for the formal 13-section site report specification, template, and renderer."""
from __future__ import annotations

import importlib.util
import re
import shutil
from pathlib import Path

import pytest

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


def test_standards_checklist_portable_and_complete():
    checklist = ROOT / ".agents" / "skills" / "swan-site-report" / "references" / "standards-checklist.md"
    assert checklist.is_file()
    text = checklist.read_text(encoding="utf-8")
    for token in (
        "IEC TS 62600-101",
        "ISO 19901-1",
        "DNV-RP-C205",
        "BS 6349-1-1",
        "USACE EM 1110-2-1100",
        "EurOtop",
        "SE Dirjen SDA",
        "[unverified",
        "standards_meta",
    ):
        assert token in text, f"missing {token} in standards-checklist.md"


def test_standards_meta_helper_and_workflow_emitters():
    import numpy as np
    from swanagent.standards import standards_meta
    from swanagent import energy as EN
    from swanagent import overtopping as OT

    m = standards_meta(
        workflow="test",
        standards=["IEC TS 62600-101"],
        datum="MSL",
        iec_class="Class 1 (Reconnaissance)",
        guessed_inputs=["crest", "crest", ""],
        not_assessed=["wec_aep", "buoy"],
        caveats=["draft"],
    )
    assert m["workflow"] == "test"
    assert m["iec_class"] == "Class 1 (Reconnaissance)"
    assert m["guessed_inputs"] == ["crest"]
    assert m["not_assessed"] == ["buoy", "wec_aep"]

    t = np.arange("2024-01-01", "2024-01-03", dtype="datetime64[h]")
    hs = np.full(len(t), 1.5)
    te = np.full(len(t), 9.0)
    eres = EN.analyse(t, hs, te=te, site="Test")
    assert eres["standards_meta"]["iec_class"] == "Class 1 (Reconnaissance)"
    assert "wec_aep" in eres["standards_meta"]["not_assessed"]

    cfg = {
        "site": "Test",
        "datum": "MSL 1986-2005",
        "water_levels": {"MHWS": 0.6},
        "structures": [{
            "name": "bw",
            "type": "rubble_mound",
            "crest": 3.0,
            "toe": -5.0,
            "slope": 1.5,
            "armour": "xbloc",
            "estimated": ["crest"],
            "waves": {"hs": {100: 2.0}, "tp": 12.0, "depth": 8.0},
        }],
    }
    ores = OT.assess_config(cfg)
    sm = ores["standards_meta"]
    assert sm["datum"] == "MSL 1986-2005"
    assert "bw:crest" in sm["guessed_inputs"]
    assert "armour_unit_stability_hudson_vandermeer" in sm["not_assessed"]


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


def test_citation_args_only_when_report_cites(tmp_path: Path):
    bib = ROOT / "docs" / "kb" / "references.bib"
    assert render_report.citation_args("No citations here.", bib) == []
    assert render_report.citation_args("Mail me at a@b.org [see a@b.org].", bib) == []
    assert render_report.citation_args("```\n[@hersbach2020era5]\n```\n", bib) == []
    assert render_report.citation_args("ERA5 [@hersbach2020era5].", None) == []
    assert render_report.citation_args("ERA5 [@hersbach2020era5].", tmp_path / "missing.bib") == []
    new = render_report.citation_args("ERA5 [@hersbach2020era5, sec. 2].", bib, pandoc_version=(3, 1))
    assert new == ["--citeproc", "--bibliography", str(bib.resolve())]
    old = render_report.citation_args("ERA5 [@hersbach2020era5].", bib, pandoc_version=(2, 9))
    assert old[:2] == ["--filter", "pandoc-citeproc"]


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="pandoc not installed")
def test_render_resolves_citations_from_kb_bib(tmp_path: Path):
    text = "".join(f"## {h}\n\nText for this section.\n\n" for h in render_report.CANONICAL_HEADINGS)
    text = text.replace("Text for this section.", "ERA5 is the offshore source [@hersbach2020era5].", 1)
    md = tmp_path / "report.md"
    md.write_text(text, encoding="utf-8")
    html = render_report.render(md, tmp_path / "out", pdf=False)[0].read_text(encoding="utf-8")
    assert "Hersbach" in html and "[@hersbach2020era5]" not in html
    plain = render_report.render(md, tmp_path / "plain", pdf=False, bibliography=None)[0]
    assert "@hersbach2020era5" in plain.read_text(encoding="utf-8")
