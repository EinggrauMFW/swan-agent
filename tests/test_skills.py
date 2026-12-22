"""The agent skills in .agents/skills/ are the single source for every assistant: check that
each one is well formed, stays within size limits, stays self-contained, and points at real files."""
from __future__ import annotations

import importlib.util
import re
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "docs" / "kb"
SKILLS = sorted((ROOT / ".agents" / "skills").glob("*/SKILL.md"))
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")

spec = importlib.util.spec_from_file_location("install_skills", ROOT / "scripts" / "install_skills.py")
install_skills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_skills)


def test_skills_present():
    assert {p.parent.name for p in SKILLS} >= {"swan-wave-model", "swan-design-waves", "swan-validate"}


def test_every_workflow_script_is_in_the_cheatsheet_and_a_skill():
    """An assistant finds a command only there (port_design.py was in neither)."""
    not_workflows = {"make_flexible_bay.py", "verify_refrac.py", "check_kb_touch.py", "install_skills.py"}
    scripts = {p.name for p in (ROOT / "scripts").glob("*.py")} - not_workflows
    sheet = (ROOT / "docs" / "cheatsheet.md").read_text(encoding="utf-8")
    skills = "".join(p.read_text(encoding="utf-8") for p in SKILLS)
    assert sorted(n for n in scripts if n not in sheet) == []
    assert sorted(n for n in scripts if n not in skills) == []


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


def _expected_kb_relpaths(skill_name: str, kb_dir: Path) -> list[str]:
    workflow_pages = sorted(
        p for p in kb_dir.glob("*.md")
        if p.name not in {"README.md", "_template.md"}
    )
    selected: list[Path] = []
    for p in workflow_pages:
        if skill_name == "swan-site-report":
            selected.append(p)
            continue
        m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", p.read_text(encoding="utf-8"), re.S)
        meta = yaml.safe_load(m.group(1)) if m else {}
        if isinstance(meta, dict) and skill_name in (meta.get("skills") or []):
            selected.append(p)

    rels: set[str] = {p.relative_to(kb_dir).as_posix() for p in selected}
    for p in selected:
        for site_name in re.findall(r"(?<![A-Za-z0-9_/-])sites/([A-Za-z0-9_.-]+\.md)", p.read_text(encoding="utf-8")):
            if (kb_dir / "sites" / site_name).is_file():
                rels.add(f"sites/{site_name}")
    for common in ("README.md", "references.bib"):
        if (kb_dir / common).is_file():
            rels.add(common)
    for guide in (kb_dir / "guides").glob("*.md"):
        rels.add(guide.relative_to(kb_dir).as_posix())
    return sorted(rels)


def test_claude_science_zips(tmp_path: Path, capsys):
    """claude-science writes the same self-contained zips and says where to upload them."""
    install_skills.main(["claude-science", "-o", str(tmp_path / "cs")])
    assert sorted(z.stem for z in (tmp_path / "cs").glob("*.zip")) == sorted(p.parent.name for p in SKILLS)
    out = capsys.readouterr().out
    assert "Upload a skill" in out and "docs/kb/guides/claude-science.md" in out
    with zipfile.ZipFile(tmp_path / "cs" / "swan-wave-model.zip") as zf:
        assert "swan-wave-model/kb/guides/claude-science.md" in zf.namelist()


def test_install_and_zip(tmp_path: Path, capsys):
    install_skills.main([str(tmp_path / "skills")])
    install_skills.main([str(tmp_path / "skills")])      # re-run replaces cleanly
    install_skills.main(["zip", "-o", str(tmp_path / "zips")])
    assert len(list((tmp_path / "zips").glob("*.zip"))) == len(SKILLS)

    for p in SKILLS:
        name = p.parent.name
        skill_dir = tmp_path / "skills" / name
        assert (skill_dir / "SKILL.md").read_bytes() == p.read_bytes()

        expected_rels = _expected_kb_relpaths(name, KB)
        assert "README.md" in expected_rels
        assert "references.bib" in expected_rels
        assert "guides/start-here.md" in expected_rels
        assert "guides/troubleshooting.md" in expected_rels

        kb_dir = skill_dir / "kb"
        actual_rels = sorted(
            f.relative_to(kb_dir).as_posix()
            for f in kb_dir.rglob("*")
            if f.is_file()
        )
        assert actual_rels == expected_rels
        for rel in expected_rels:
            assert (kb_dir / rel).read_bytes() == (KB / rel).read_bytes()

        with zipfile.ZipFile(tmp_path / "zips" / f"{name}.zip") as zf:
            names = set(zf.namelist())
            assert zf.read(f"{name}/SKILL.md") == p.read_bytes()
            zip_kb_rels = sorted(
                n[len(f"{name}/kb/"):]
                for n in names
                if n.startswith(f"{name}/kb/") and not n.endswith("/")
            )
            assert zip_kb_rels == expected_rels
            for rel in expected_rels:
                assert zf.read(f"{name}/kb/{rel}") == (KB / rel).read_bytes()

    capsys.readouterr()
    assert install_skills.main(["list"]) == 0
    out = capsys.readouterr().out
    for p in SKILLS:
        assert f"{p.parent.name} (" in out
        assert "KB page" in out


def test_install_kb_selection_and_sites(tmp_path: Path, monkeypatch, capsys):
    """Verify front-matter filtering, linked site pages, swan-site-report all-pages, and list counts."""
    fake_kb = tmp_path / "kb"
    (fake_kb / "sites").mkdir(parents=True)
    (fake_kb / "README.md").write_text("# KB\n", encoding="utf-8")
    (fake_kb / "_template.md").write_text("---\nworkflow: template\n---\n", encoding="utf-8")
    (fake_kb / "references.bib").write_text("@misc{ref1, title={Ref}}\n", encoding="utf-8")
    (fake_kb / "alpha.md").write_text(
        "---\nworkflow: alpha\nskills: [swan-wave-energy]\n---\nSee [Site A](sites/site_a.md#sec).\n",
        encoding="utf-8",
    )
    (fake_kb / "beta.md").write_text(
        "---\nworkflow: beta\nskills: [swan-design-waves, swan-coastal-impact]\n---\nNo site link.\n",
        encoding="utf-8",
    )
    (fake_kb / "sites" / "site_a.md").write_text("---\nsite: site_a\n---\nDetails.\n", encoding="utf-8")
    (fake_kb / "sites" / "unused.md").write_text("---\nsite: unused\n---\nUnused.\n", encoding="utf-8")

    monkeypatch.setattr(install_skills, "KB", fake_kb)

    install_skills.main([str(tmp_path / "skills")])
    install_skills.main(["zip", "-o", str(tmp_path / "zips")])

    energy_kb = tmp_path / "skills" / "swan-wave-energy" / "kb"
    assert sorted(f.relative_to(energy_kb).as_posix() for f in energy_kb.rglob("*") if f.is_file()) == [
        "README.md",
        "alpha.md",
        "references.bib",
        "sites/site_a.md",
    ]
    assert (energy_kb / "sites" / "site_a.md").read_bytes() == (fake_kb / "sites" / "site_a.md").read_bytes()

    design_kb = tmp_path / "skills" / "swan-design-waves" / "kb"
    assert sorted(f.relative_to(design_kb).as_posix() for f in design_kb.rglob("*") if f.is_file()) == [
        "README.md",
        "beta.md",
        "references.bib",
    ]

    report_kb = tmp_path / "skills" / "swan-site-report" / "kb"
    assert sorted(f.relative_to(report_kb).as_posix() for f in report_kb.rglob("*") if f.is_file()) == [
        "README.md",
        "alpha.md",
        "beta.md",
        "references.bib",
        "sites/site_a.md",
    ]

    with zipfile.ZipFile(tmp_path / "zips" / "swan-wave-energy.zip") as zf:
        assert zf.read("swan-wave-energy/kb/sites/site_a.md") == (fake_kb / "sites" / "site_a.md").read_bytes()
        assert "swan-wave-energy/kb/sites/unused.md" not in zf.namelist()
        assert "swan-wave-energy/kb/_template.md" not in zf.namelist()

    capsys.readouterr()
    assert install_skills.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "swan-wave-energy (2 KB pages):" in out
    assert "swan-design-waves (1 KB page):" in out
    assert "swan-site-report (3 KB pages):" in out
