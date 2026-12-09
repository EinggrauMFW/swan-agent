"""The agent skills in .agents/skills/ are the single source for every assistant: check that
each one is well formed, stays within Antigravity's size limits and points at real files."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))

spec = importlib.util.spec_from_file_location("install_skills", ROOT / "scripts" / "install_skills.py")
install_skills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_skills)


def test_skills_present():
    assert {p.parent.name for p in SKILLS} >= {"swan-wave-model", "swan-design-waves", "swan-validate"}


def test_single_source():
    """No second copy of a skill elsewhere in the repo (old skill/ folder, .claude/skills)."""
    others = [p for p in ROOT.rglob("SKILL.md")
              if ".agents" not in p.parts and ".git" not in p.parts]
    assert others == []


@pytest.mark.parametrize("skill_md", SKILLS, ids=lambda p: p.parent.name)
def test_front_matter_and_size(skill_md):
    fm = install_skills.front_matter(skill_md)
    assert fm.get("name") == skill_md.parent.name
    assert re.fullmatch(r"[a-z0-9-]{1,64}", fm["name"])
    assert 20 < len(fm.get("description", "")) <= 1024
    assert len(skill_md.read_bytes()) < 24000           # Antigravity preload limit
    assert len(skill_md.read_text(encoding="utf-8").splitlines()) < 500


@pytest.mark.parametrize("skill_md", SKILLS, ids=lambda p: p.parent.name)
def test_repo_paths_exist(skill_md):
    """Repo files a skill names (docs/, examples/, scripts/) must exist. Skills cite them as
    plain paths, not relative links, so they still read right once copied out of the repo."""
    text = skill_md.read_text(encoding="utf-8")
    assert "](../" not in text
    for path in set(re.findall(r"`((?:docs|examples|scripts)/[\w./-]+\.\w+)", text)):
        assert (ROOT / path).exists(), path


def test_install_and_zip(tmp_path):
    install_skills.main([str(tmp_path / "skills")])
    for p in SKILLS:
        assert (tmp_path / "skills" / p.parent.name / "SKILL.md").read_bytes() == p.read_bytes()
    install_skills.main([str(tmp_path / "skills")])      # re-run replaces cleanly
    install_skills.main(["zip", "-o", str(tmp_path / "zips")])
    assert len(list((tmp_path / "zips").glob("*.zip"))) == len(SKILLS)
