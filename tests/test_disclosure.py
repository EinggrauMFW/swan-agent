"""The guesses/defaults/extrapolation rule: every workflow JSON discloses them, every skill says so."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import yaml

from swanagent import extremes, numcheck
from swanagent.overtopping import assess_config
from swanagent.standards import DISCLOSURE_KEYS, ev_flags, missing_disclosure, standards_meta

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))


def test_standards_meta_always_has_the_disclosure_lists():
    m = standards_meta(workflow="x", standards=[])
    assert all(m[k] == [] for k in DISCLOSURE_KEYS)
    assert missing_disclosure(m) == []
    assert missing_disclosure({"guessed_inputs": []}) == ["defaulted_inputs", "extrapolated"]


def test_every_workflow_builds_meta_through_standards_meta():
    # a hand-written standards_meta dict would skip the disclosure lists
    for f in list((ROOT / "src").rglob("*.py")) + list((ROOT / "scripts").glob("*.py")):
        txt = f.read_text(encoding="utf-8")
        for m in re.finditer(r"[\"']standards_meta[\"']\]?\s*[:=]\s*(\{)", txt):
            raise AssertionError(f"{f.name}: standards_meta written as a literal dict; use standards_meta()")


def test_ev_flags_marks_extrapolation_from_a_short_record():
    rng = np.random.default_rng(0)
    r = extremes.gev_analysis(3 + rng.gumbel(0, 0.3, 12), periods=(10, 100), n_boot=50)
    flags = ev_flags({"gev": r}, "OFFSHORE ")
    assert any("100-year level is extrapolated from 12 years" in f for f in flags)
    assert any("poorly constrained" in f for f in flags)
    long = extremes.gev_analysis(3 + rng.gumbel(0, 0.3, 50), periods=(10, 100), n_boot=50)
    assert ev_flags({"gev": long.to_dict()}) == []


def test_overtopping_reports_code_defaults():
    cfg = yaml.safe_load((ROOT / "examples" / "pelabuhanratu_structures.yaml").read_text())
    out = assess_config(cfg, ROOT / "examples")
    meta = out["standards_meta"]
    assert missing_disclosure(meta) == []
    assert any("foreshore_slope = 0.02 (code default)" in d for d in meta["defaulted_inputs"])
    s = dict(cfg["structures"][0])
    s["foreshore_slope"] = 0.03
    out2 = assess_config({**cfg, "structures": [s] + cfg["structures"][1:]}, ROOT / "examples")
    assert not any("foreshore_slope" in d for d in out2["standards_meta"]["defaulted_inputs"])


def test_numcheck_fails_a_report_that_hides_a_guess(tmp_path):
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "res.json").write_text(
        '{"hs": 2.21, "standards_meta": {"guessed_inputs": ["toe level"], "defaulted_inputs": [], '
        '"extrapolated": []}}')
    reg = "\n## Appendix A\n\n| Tag | File | What it gives |\n|---|---|---|\n| S1 | `run/res.json` | toe Hs |\n"
    bad = tmp_path / "bad.md"
    bad.write_text("Toe Hm0 is 2.21 m [S1].\n" + reg)
    res = numcheck.check_report(bad, [tmp_path])
    assert not res["ok"] and res["undisclosed"][0]["tag"] == "S1"
    good = tmp_path / "good.md"
    good.write_text("Toe Hm0 is 2.21 m; the toe level is **GUESSED** [S1].\n" + reg)
    assert numcheck.check_report(good, [tmp_path])["ok"]


def test_every_skill_states_the_rule():
    assert len(SKILLS) >= 7
    for f in SKILLS:
        txt = f.read_text(encoding="utf-8")
        assert "Guesses, defaults and extrapolation" in txt, f"{f.parent.name}: missing the disclosure rule"
        assert "docs/kb/guides/conventions.md" in txt, f"{f.parent.name}: rule must point to conventions.md"
