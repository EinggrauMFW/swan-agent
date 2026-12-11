#!/usr/bin/env python3
"""Check that changes to workflow modules/scripts also update their docs/kb/ page.

Usage:
    python scripts/check_kb_touch.py BASE_REF

Compares changed files against `BASE_REF` (via `git diff --name-only BASE_REF`).
For each changed file owned by a page in `docs/kb/*.md` (front matter `modules`
and `scripts`), that KB page must also be in the changed set, unless the `PR_BODY`
environment variable contains a line `KB-skip: <reason>`.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
KB_DIR = ROOT / "docs" / "kb"


def load_ownership() -> dict[str, str]:
    """Return mapping of repo-relative module/script path -> repo-relative KB page path."""
    owners: dict[str, str] = {}
    for page in sorted(KB_DIR.glob("*.md")):
        if page.name in {"README.md", "_template.md"}:
            continue
        text = page.read_text(encoding="utf-8")
        m = re.match(r"^---\r?\n(.*?)\r?\n---", text, re.DOTALL)
        if not m:
            continue
        meta = yaml.safe_load(m.group(1)) or {}
        rel_page = page.relative_to(ROOT).as_posix()
        for item in (meta.get("modules") or []) + (meta.get("scripts") or []):
            owners[item] = rel_page
    return owners


def has_kb_skip(pr_body: str) -> str | None:
    """Return the skip reason if PR_BODY contains a `KB-skip: <reason>` line."""
    for line in pr_body.splitlines():
        m = re.match(r"^\s*KB-skip:\s*(.+?)\s*$", line, flags=re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def changed_files(base_ref: str) -> set[str]:
    """Return set of changed repo-relative paths between base_ref and working tree."""
    res = subprocess.run(
        ["git", "diff", "--name-only", base_ref],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return {line.strip() for line in res.stdout.splitlines() if line.strip()}


def check(base_ref: str, pr_body: str | None = None) -> int:
    body = pr_body if pr_body is not None else os.environ.get("PR_BODY", "")
    reason = has_kb_skip(body)
    if reason:
        print(f"KB touch check skipped (KB-skip: {reason}).")
        return 0

    changed = changed_files(base_ref)
    owners = load_ownership()

    missing: dict[str, list[str]] = {}
    for path in sorted(changed):
        page = owners.get(path)
        if page and page not in changed:
            missing.setdefault(page, []).append(path)

    if not missing:
        print("KB touch check passed.")
        return 0

    print("KB touch check FAILED. Owned modules/scripts changed without updating their KB page:")
    for page, files in sorted(missing.items()):
        print(f"  - {page}  (triggered by: {', '.join(files)})")
    print(
        "\nUpdate the page(s) above and bump their `verified:` line, "
        "or add `KB-skip: <reason>` to the PR body for refactors/typos/test-only changes."
    )
    return 1


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] in {"-h", "--help"}:
        print(__doc__.strip())
        return 0 if len(argv) == 2 else 2
    return check(argv[1])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
