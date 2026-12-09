"""The agent skills in .agents/skills/ are the single source for every assistant: check that
each one is well formed, stays within size limits, stays self-contained, and points at real files."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")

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
def test_front_matter_and_size(skill_md: Path):
    fm = install_skills.front_matter(skill_md)
    assert fm.get("name") == skill_md.parent.name
    assert re.fullmatch(r"[a-z0-9-]{1,64}", fm["name"])
    assert 20 < len(fm.get("description", "")) <= 1024
    assert len(skill_md.read_bytes()) < 24000           # Antigravity preload limit
    assert len(skill_md.read_text(encoding="utf-8").splitlines()) < 500


@pytest.mark.parametrize("skill_md", SKILLS, ids=lambda p: p.parent.name)
def test_repo_paths_and_links_exist(skill_md: Path):
    """Repo files a skill names (docs/, examples/, scripts/) must exist, and any relative
    markdown links must stay inside the skill's own directory so copies remain self-contained."""
    text = skill_md.read_text(encoding="utf-8")
    assert "](../" not in text
    for path in set(re.findall(r"`((?:docs|examples|scripts)/[\w./-]+\.\w+)", text)):
        assert (ROOT / path).exists(), path
    for raw_target in LINK_RE.findall(text):
        target = raw_target.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        resolved = (skill_md.parent / target).resolve()
        assert resolved.exists(), f"{skill_md} has broken link: {raw_target}"
        assert skill_md.parent.resolve() in resolved.parents, (
            f"{skill_md} links outside its skill directory: {raw_target}"
        )


def test_bundled_skill_examples_parse():
    examples = sorted((ROOT / ".agents" / "skills").glob("*/examples/*.yaml"))
    assert examples, "expected at least one bundled example YAML"
    for path in examples:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert "name" in data and "domain" in data


def test_install_and_zip(tmp_path: Path):
    install_skills.main([str(tmp_path / "skills")])
    for p in SKILLS:
        assert (tmp_path / "skills" / p.parent.name / "SKILL.md").read_bytes() == p.read_bytes()
    install_skills.main([str(tmp_path / "skills")])      # re-run replaces cleanly
    install_skills.main(["zip", "-o", str(tmp_path / "zips")])
    assert len(list((tmp_path / "zips").glob("*.zip"))) == len(SKILLS)
