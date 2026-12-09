"""Install the agent skills from .agents/skills/ into an assistant's skills folder.

The skills live in one place, .agents/skills/<name>/SKILL.md, which Antigravity (and other
tools that read .agents/skills/) picks up when this repository is the open workspace. To use
them in every workspace, or in Claude, copy them with this script:

    python scripts/install_skills.py claude          # ~/.claude/skills/ (Claude Code)
    python scripts/install_skills.py antigravity     # ~/.gemini/config/skills/ (all workspaces)
    python scripts/install_skills.py DIR             # any other skills folder
    python scripts/install_skills.py zip -o dist     # one .zip per skill, to upload in Claude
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

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".agents" / "skills"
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


def install(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for src in skills():
        tgt = dest / src.name
        if tgt.is_symlink() or tgt.is_file():
            tgt.unlink()
        elif tgt.exists():
            shutil.rmtree(tgt)
        shutil.copytree(src, tgt, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        print(f"installed {src.name} -> {tgt}")


def make_zips(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for src in skills():
        z = out / f"{src.name}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(src.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    zf.write(f, Path(src.name) / f.relative_to(src))
        print(f"wrote {z}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="claude, antigravity, zip, list, or a skills folder path")
    ap.add_argument("-o", "--out", default="dist/skills", help="output folder for 'zip' (default dist/skills)")
    a = ap.parse_args(argv)
    if not skills():
        print(f"no skills found under {SKILLS}", file=sys.stderr)
        return 1
    if a.target == "list":
        for s in skills():
            print(f"{s.name}: {front_matter(s / 'SKILL.md').get('description', '')}")
    elif a.target == "zip":
        make_zips(Path(a.out))
    else:
        install(TARGETS.get(a.target, Path(a.target).expanduser()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
