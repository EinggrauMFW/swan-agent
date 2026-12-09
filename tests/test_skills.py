"""Validate bundled agent skills (.agents/skills/ and skill/)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
ANTIGRAVITY_SKILLS = sorted((REPO_ROOT / ".agents" / "skills").glob("*/SKILL.md"))
CLAUDE_SKILLS = sorted((REPO_ROOT / "skill").glob("*/SKILL.md"))
ALL_SKILLS = ANTIGRAVITY_SKILLS + CLAUDE_SKILLS

LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
SCRIPT_RE = re.compile(r"\bscripts/([A-Za-z0-9_.-]+\.(?:py|sh))\b")


def _parse_frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---"), f"{path} missing YAML frontmatter"
    parts = text.split("---", 2)
    assert len(parts) >= 3, f"{path} malformed YAML frontmatter"
    meta = yaml.safe_load(parts[1])
    assert isinstance(meta, dict), f"{path} frontmatter must be a mapping"
    return meta, parts[2]


@pytest.mark.parametrize("skill_md", ALL_SKILLS, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_skill_frontmatter(skill_md: Path) -> None:
    meta, _ = _parse_frontmatter(skill_md)
    name = meta.get("name")
    desc = meta.get("description")
    assert isinstance(name, str) and name == skill_md.parent.name
    assert re.fullmatch(r"[a-z0-9-]+", name), f"invalid skill name: {name}"
    assert isinstance(desc, str) and len(desc.strip()) >= 20


@pytest.mark.parametrize("skill_md", ALL_SKILLS, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_skill_links_and_scripts(skill_md: Path) -> None:
    _, body = _parse_frontmatter(skill_md)

    for raw_target in LINK_RE.findall(body):
        target = raw_target.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        resolved = (skill_md.parent / target).resolve()
        assert resolved.exists(), f"{skill_md} has broken link: {raw_target}"
        if skill_md in ANTIGRAVITY_SKILLS:
            # Antigravity skills should stay self-contained when copied globally.
            assert skill_md.parent.resolve() in resolved.parents, (
                f"{skill_md} links outside its skill directory: {raw_target}"
            )

    for script_name in set(SCRIPT_RE.findall(body)):
        assert (REPO_ROOT / "scripts" / script_name).is_file(), (
            f"{skill_md} references missing script: scripts/{script_name}"
        )


def test_bundled_skill_examples_parse() -> None:
    examples = sorted((REPO_ROOT / ".agents" / "skills").glob("*/examples/*.yaml"))
    assert examples, "expected at least one bundled example YAML"
    for path in examples:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert "name" in data and "domain" in data
