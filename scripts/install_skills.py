"""Install the agent skills from .agents/skills/ into an assistant's skills folder.

The skills live in one place, .agents/skills/<name>/SKILL.md, which Antigravity (and other
tools that read .agents/skills/) picks up when this repository is the open workspace. To use
them in every workspace, or in Claude, copy them with this script:

    python scripts/install_skills.py claude          # ~/.claude/skills/ (Claude Code)
    python scripts/install_skills.py antigravity     # ~/.gemini/config/skills/ (all workspaces)
    python scripts/install_skills.py DIR             # any other skills folder
    python scripts/install_skills.py zip -o dist     # one .zip per skill, to upload in Claude
    python scripts/install_skills.py claude-science  # zips in dist/claude-science/ for Claude Science
    python scripts/install_skills.py list            # names and descriptions

Re-run it after pulling changes to the skills: an installed copy of the same name is replaced.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".agents" / "skills"
KB = ROOT / "docs" / "kb"
SITE_LINK_RE = re.compile(r"(?<![A-Za-z0-9_/-])sites/([A-Za-z0-9_.-]+\.md)")
TARGETS = {
    "claude": Path.home() / ".claude" / "skills",
    "antigravity": Path.home() / ".gemini" / "config" / "skills",
}


def front_matter(skill_md: Path) -> dict[str, str]:
    """name and description from a SKILL.md front matter (plain or folded '>-' values)."""
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return {}
    out: dict[str, str] = {}
    key = None
    for line in m.group(1).splitlines():
        km = re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", line)
        if km and not line.startswith(" "):
            key, val = km.group(1), km.group(2).strip()
            out[key] = "" if val in (">", ">-", "|", "|-") else val
        elif key and line.strip():
            out[key] = (out[key] + " " + line.strip()).strip()
    return out


def skills() -> list[Path]:
    return sorted(p.parent for p in SKILLS.glob("*/SKILL.md"))


def kb_front_matter(md_path: Path) -> dict:
    """Parse YAML front matter from a docs/kb/*.md page with yaml.safe_load."""
    text = md_path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return {}
    data = yaml.safe_load(m.group(1))
    return data if isinstance(data, dict) else {}


def kb_files_for_skill(skill_name: str, kb_dir: Path | None = None) -> list[Path]:
    """Return docs/kb/ files to bundle into <skill>/kb/: matching workflow pages,
    site pages linked from them, every guide in guides/, plus README.md and references.bib."""
    kb = KB if kb_dir is None else kb_dir
    if not kb.is_dir():
        return []
    workflow_pages = sorted(
        p for p in kb.glob("*.md")
        if p.name not in {"README.md", "_template.md"}
    )
    if skill_name == "swan-site-report":
        selected = list(workflow_pages)
    else:
        selected = [
            p for p in workflow_pages
            if skill_name in (kb_front_matter(p).get("skills") or [])
        ]
    files: dict[str, Path] = {p.relative_to(kb).as_posix(): p for p in selected}
    sites_dir = kb / "sites"
    if sites_dir.is_dir():
        for page in selected:
            text = page.read_text(encoding="utf-8")
            for site_name in SITE_LINK_RE.findall(text):
                site_path = sites_dir / site_name
                if site_path.is_file():
                    files[site_path.relative_to(kb).as_posix()] = site_path
    for common in ("README.md", "references.bib"):
        p = kb / common
        if p.is_file():
            files[common] = p
    guides_dir = kb / "guides"
    if guides_dir.is_dir():
        for p in sorted(guides_dir.glob("*.md")):
            files[p.relative_to(kb).as_posix()] = p
    return [files[k] for k in sorted(files)]


def kb_page_count(skill_name: str, kb_dir: Path | None = None) -> int:
    """Count bundled KB workflow, site and guide pages (excluding README.md and references.bib)."""
    return sum(
        1 for p in kb_files_for_skill(skill_name, kb_dir=kb_dir)
        if p.suffix == ".md" and p.name != "README.md"
    )


def install(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for src in skills():
        tgt = dest / src.name
        if tgt.is_symlink() or tgt.is_file():
            tgt.unlink()
        elif tgt.exists():
            shutil.rmtree(tgt)
        shutil.copytree(src, tgt, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for kb_file in kb_files_for_skill(src.name):
            dst_file = tgt / "kb" / kb_file.relative_to(KB)
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(kb_file, dst_file)
        print(f"installed {src.name} -> {tgt}")


def make_zips(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for src in skills():
        z = out / f"{src.name}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(src.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    zf.write(f, Path(src.name) / f.relative_to(src))
            for kb_file in kb_files_for_skill(src.name):
                zf.write(kb_file, Path(src.name) / "kb" / kb_file.relative_to(KB))
        print(f"wrote {z}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="claude, antigravity, zip, claude-science, list, or a skills folder path")
    ap.add_argument("-o", "--out", default=None,
                    help="output folder for 'zip' (default dist/skills) and 'claude-science' "
                         "(default dist/claude-science)")
    a = ap.parse_args(argv)
    if not skills():
        print(f"no skills found under {SKILLS}", file=sys.stderr)
        return 1
    if a.target == "list":
        for s in skills():
            n = kb_page_count(s.name)
            label = "1 KB page" if n == 1 else f"{n} KB pages"
            print(f"{s.name} ({label}): {front_matter(s / 'SKILL.md').get('description', '')}")
    elif a.target == "zip":
        make_zips(Path(a.out or "dist/skills"))
    elif a.target == "claude-science":
        out = Path(a.out or "dist/claude-science")
        make_zips(out)
        print(f"In Claude Science: Settings > Skills > Add skill > Upload a skill, once per zip in {out}.")
        print("Then see docs/kb/guides/claude-science.md (folders, network hosts, CDS key).")
    else:
        install(TARGETS.get(a.target, Path(a.target).expanduser()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
