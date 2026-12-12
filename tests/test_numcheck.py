"""Tests for swanagent.numcheck: every number in a report must be in the files it cites."""
from __future__ import annotations

import json
from pathlib import Path

from swanagent import numcheck as N

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "docs" / "examples" / "pelabuhanratu" / "report.md"

REPORT = """---
title: test
---

## 1. Results

The 100-year Hs offshore is 4.79 m (90% CI 4.16–5.44 m) from 47 years of data [S1].
Power averages 19.0 kW/m [S2].

| Point | Hs 100-yr (m) | Source |
|---|---|---|
| `PORT_A` | 1.99 | [S2] |
| `PORT_B` | 2.13 | [S2] |

The ERA5 cell is 7.75S 106.25E [S1].

## Appendix A

| Tag | File | What it gives |
|---|---|---|
| S1 | `run/offshore.txt` | Offshore extremes |
| S2 | `run/points.md`, `points.json` | Point values |
| S3 | `missing/nothing.md` | Not archived |
"""


def _write(tmp_path: Path, report: str = REPORT) -> Path:
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "offshore.txt").write_text(
        "GEV 47 values, 100 yr Hs 4.7912 (4.1588 - 5.4401), cell -7.75 106.25\n")
    (tmp_path / "run" / "points.md").write_text(
        "| point | Hs100 |\n|---|---|\n| PORT_A | 1.9912 |\n| PORT_B | 2.1349 |\n| PORT_C | 2.50 |\n")
    (tmp_path / "run" / "points.json").write_text(json.dumps({"mean_power_kw": 19.04}))
    p = tmp_path / "report.md"
    p.write_text(report, encoding="utf-8")
    return p


def test_register_and_resolution(tmp_path):
    p = _write(tmp_path)
    reg = N.parse_register(p.read_text())
    assert reg == {"S1": ["run/offshore.txt"], "S2": ["run/points.md", "points.json"],
                   "S3": ["missing/nothing.md"]}
    files, missing = N.resolve_register(reg, [tmp_path])
    assert [f.name for f in files["S2"]] == ["points.md", "points.json"]  # second path next to the first
    assert missing["S3"] == ["missing/nothing.md"]


def test_clean_report_passes(tmp_path):
    res = N.check_report(_write(tmp_path), [tmp_path])
    assert res["ok"], N.format_result(res, True)
    assert res["mismatches"] == [] and res["found"] >= 7


def test_wrong_number_is_caught(tmp_path):
    bad = REPORT.replace("| `PORT_A` | 1.99 |", "| `PORT_A` | 2.07 |")
    res = N.check_report(_write(tmp_path, bad), [tmp_path])
    assert not res["ok"]
    assert [m["number"] for m in res["mismatches"]] == ["2.07"]


def test_value_of_another_point_is_not_accepted(tmp_path):
    # 2.50 is in the file, but on PORT_C's line: a table row naming PORT_A must match PORT_A's line
    bad = REPORT.replace("| `PORT_A` | 1.99 |", "| `PORT_A` | 2.50 |")
    res = N.check_report(_write(tmp_path, bad), [tmp_path])
    assert [w["number"] for w in res["weak"]] == ["2.50"]
    assert res["ok"]  # weak is a warning...
    assert N.main([str(tmp_path / "report.md"), "--root", str(tmp_path), "--strict"]) == 1  # ...strict fails


def test_rounding_tolerance_and_hemisphere():
    n = N.report_numbers("Hs 1.99 m at 7.75S")
    assert [(x.text, x.decimals) for x in n] == [("1.99", 2), ("-7.75", 2)]
    vals = [1.9949, -7.7512]
    assert N.value_in(n[0], vals) and N.value_in(n[1], vals)
    assert N.value_in(n[0], [1.9951]) is None  # rounds to 2.00


def test_units_only_when_the_text_says_so():
    pct = N.report_numbers("bias 12.3% lower")[0]
    plain = N.report_numbers("bias 12.3 lower")[0]
    assert N.value_in(pct, [0.123]) == "x100"
    assert N.value_in(plain, [0.123]) is None
    slope = N.report_numbers("beach slope 1:20")
    assert [x.text for x in slope] == ["20"] and N.value_in(slope[0], [0.05]) == "1/x"
    mill = N.report_numbers("| +0.43 |", header="Net (10^6 m3/yr)")[0]
    assert N.value_in(mill, [430.0]) == "thousand->million"


def test_skips_years_dates_refs_and_counts():
    txt = ("In 2017 (Figure 3, Table 7.1, eqs. 3.31–3.34, Cl. 8.2, PR 12) on 30 Nov 2017 at 12:00 UTC, "
           "SWAN 41.51 with v4.5.1 ran 2 passes over `S022` and Tm01 [S4].")
    assert N.report_numbers(txt) == []


def test_numcheck_comment_accepts_derived_numbers(tmp_path):
    rep = REPORT.replace("Power averages 19.0 kW/m [S2].",
                         "Power averages 19.0 kW/m, 2.4x the bay [S2]. <!-- numcheck: ok 2.4 (19.0 / 7.9) -->")
    res = N.check_report(_write(tmp_path, rep), [tmp_path])
    assert res["ok"] and res["accepted"] == 1
    assert res["accepted_items"][0]["reason"].startswith("2.4")


def test_missing_source_is_unverifiable_not_failed(tmp_path):
    rep = REPORT.replace("Power averages 19.0 kW/m [S2].", "Something else measured 33.3 m [S3].")
    res = N.check_report(_write(tmp_path, rep), [tmp_path])
    assert res["ok"] and [u["number"] for u in res["unverifiable"]] == ["33.3"]


def test_untagged_numbers_are_listed(tmp_path):
    rep = REPORT.replace("Power averages 19.0 kW/m [S2].", "\nPower averages 19.0 kW/m.")
    res = N.check_report(_write(tmp_path, rep), [tmp_path])
    assert res["untagged"] and res["untagged"][0]["numbers"] == ["19.0"]


def test_each_sentence_is_checked_against_its_own_tags(tmp_path):
    # 19.0 is only in S2's files: cited to S1 it must fail even though S2 is cited in the same paragraph
    rep = REPORT.replace("Power averages 19.0 kW/m [S2].", "Power averages 19.0 kW/m [S1]. Hs is 1.99 m [S2].")
    res = N.check_report(_write(tmp_path, rep), [tmp_path])
    assert [m["number"] for m in res["mismatches"]] == ["19.0"]


def test_pelabuhanratu_example_has_no_mismatch_in_repo_sources():
    """Numbers whose cited files are all in the repository (KB site page, notes, example YAMLs,
    forcing fixtures) must match them. Run outputs archived outside the repo are checked with
    ``--root ARCHIVE`` on the machine that holds them (see docs/kb/site-report.md)."""
    res = N.check_report(EXAMPLE, [ROOT])
    assert res["mismatches"] == [], N.format_result(res, True)
    assert res["unknown_tags"] == []
    assert res["found"] > 200


def test_stale_tag_makes_numbers_unverifiable(tmp_path):
    rep = REPORT.replace("| Point values |", "| Point values <!-- numcheck: stale S2 (old run) --> |")
    rep = rep.replace("| `PORT_A` | 1.99 |", "| `PORT_A` | 9.99 |")
    res = N.check_report(_write(tmp_path, rep), [tmp_path])
    assert res["ok"] and not res["mismatches"]
    assert any(it["number"] == "9.99" for it in res["unverifiable"])
    assert res["stale_tags"] == {"S2": "(old run)"}
