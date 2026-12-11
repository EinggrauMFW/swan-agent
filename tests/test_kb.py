"""Consistency checks for the per-workflow knowledge base (docs/kb/).

Runs offline in normal `pytest -q` (< 5 s). Checks all 10 invariants in
docs/specs/knowledge-base.md section 7.
"""
from __future__ import annotations

import ast
import fnmatch
import importlib
import math
import re
import tokenize
from io import StringIO
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
KB_DIR = ROOT / "docs" / "kb"
SITES_DIR = KB_DIR / "sites"
SKILLS_DIR = ROOT / ".agents" / "skills"

REQUIRED_WORKFLOW_KEYS = {
    "workflow",
    "title",
    "skills",
    "modules",
    "scripts",
    "tests",
    "related",
    "verified",
}

REQUIRED_SITE_KEYS = {
    "site",
    "region",
    "bbox",
    "examples",
    "periods",
    "workflows",
}

REQUIRED_HEADINGS = [
    "Scope",
    "Inputs and outputs",
    "Method",
    "Parameters and defaults",
    "Data sources and access",
    "SWAN quirks and workarounds",
    "Checks and validation",
    "Limitations and open issues",
    "Lessons from sites",
    "Decisions",
    "References",
]

EXEMPT_MODULES = {
    "src/swanagent/cli.py",
    "src/swanagent/__init__.py",
    "src/swanagent/__main__.py",
    "src/swancheck/__init__.py",
    "src/swancheck/__main__.py",
    "src/swangen/__init__.py",
    "src/swangen/__main__.py",
}

EXEMPT_SCRIPTS = {
    "scripts/install_skills.py",
    "scripts/check_kb_touch.py",
}

MOVED_DOCS = [
    "docs/design-waves.md",
    "docs/coastal.md",
    "docs/validation.md",
    "docs/benchmarks.md",
    "docs/wave-energy.md",
    "docs/coastal-impact.md",
]


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _workflow_pages() -> list[Path]:
    return sorted(
        p for p in KB_DIR.glob("*.md")
        if p.name not in {"README.md", "_template.md"}
    )


def _site_pages() -> list[Path]:
    if not SITES_DIR.exists():
        return []
    return sorted(SITES_DIR.glob("*.md"))


def _parse_front_matter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", text, re.DOTALL)
    assert m, f"{_rel(path)}: missing YAML front matter"
    meta = yaml.safe_load(m.group(1))
    assert isinstance(meta, dict), f"{_rel(path)}: front matter must be a mapping"
    return meta, m.group(2)


def _split_sections(body: str) -> dict[str, str]:
    """Return mapping of level-2 heading title -> section text."""
    parts = re.split(r"^##\s+(.+?)\s*$", body, flags=re.MULTILINE)
    sections: dict[str, str] = {}
    for i in range(1, len(parts), 2):
        sections[parts[i].strip()] = parts[i + 1]
    return sections


def _parse_bib(path: Path) -> dict[str, dict[str, str]]:
    """Lightweight regex BibTeX parser (no external dependency)."""
    text = path.read_text(encoding="utf-8")
    entries: dict[str, dict[str, str]] = {}
    # Split on @type{key,
    entry_re = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.MULTILINE)
    matches = list(entry_re.finditer(text))
    for idx, m in enumerate(matches):
        etype = m.group(1).lower()
        if etype in {"comment", "preamble", "string"}:
            continue
        key = m.group(2).strip()
        assert key not in entries, f"Duplicate BibTeX key: {key}"
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]
        fields: dict[str, str] = {"_type": etype}
        # Parse field = {value} with nested braces or field = "value"
        pos = 0
        field_re = re.compile(r"([a-zA-Z0-9_-]+)\s*=\s*")
        while pos < len(block):
            fm = field_re.search(block, pos)
            if not fm:
                break
            fname = fm.group(1).lower()
            vpos = fm.end()
            while vpos < len(block) and block[vpos].isspace():
                vpos += 1
            if vpos >= len(block):
                break
            ch = block[vpos]
            if ch == "{":
                depth = 1
                j = vpos + 1
                while j < len(block) and depth > 0:
                    if block[j] == "{":
                        depth += 1
                    elif block[j] == "}":
                        depth -= 1
                    j += 1
                fields[fname] = block[vpos + 1 : j - 1].strip()
                pos = j
            elif ch == '"':
                j = vpos + 1
                while j < len(block) and block[j] != '"':
                    if block[j] == "\\":
                        j += 2
                    else:
                        j += 1
                fields[fname] = block[vpos + 1 : j].strip()
                pos = j + 1
            else:
                j = vpos
                while j < len(block) and block[j] not in ",\r\n}":
                    j += 1
                fields[fname] = block[vpos:j].strip()
                pos = j
        entries[key] = fields
    return entries


def _extract_cite_keys(text: str) -> set[str]:
    """Extract pandoc citation keys from [@key], [@key, ch. 3], [@a; @b]."""
    keys: set[str] = set()
    # Strip fenced code blocks so template examples don't false-trigger
    cleaned = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    for bracket in re.finditer(r"\[([^\[\]]*@[^\[\]]+)\]", cleaned):
        inner = bracket.group(1)
        for km in re.finditer(r"@([a-zA-Z0-9_]+)", inner):
            keys.add(km.group(1))
    return keys


def _index_pages_from_readme() -> list[str]:
    text = (KB_DIR / "README.md").read_text(encoding="utf-8")
    # Match rows in the Workflow pages table: | [`page`](page.md) | ...
    pages = re.findall(r"^\|\s*\[`([^`]+)`\]\(([^)]+\.md)\)\s*\|", text, flags=re.MULTILINE)
    return [p[1] for p in pages if not p[1].startswith("sites/")]


# 1. Pages exist
def test_pages_exist_and_indexed():
    indexed = _index_pages_from_readme()
    assert indexed, "docs/kb/README.md has no indexed workflow pages"
    for fname in indexed:
        assert (KB_DIR / fname).is_file(), f"Indexed page missing: docs/kb/{fname}"
    actual = {p.name for p in _workflow_pages()}
    assert actual == set(indexed), (
        f"Index mismatch. Missing from README: {actual - set(indexed)}; "
        f"missing files: {set(indexed) - actual}"
    )


# 2. Template
def test_workflow_pages_follow_template():
    pages = _workflow_pages()
    assert pages, "No workflow pages found in docs/kb/"
    for page in pages:
        meta, body = _parse_front_matter(page)
        missing = REQUIRED_WORKFLOW_KEYS - set(meta.keys())
        assert not missing, f"{_rel(page)}: missing front matter keys {missing}"
        assert meta["workflow"] == page.stem, (
            f"{_rel(page)}: workflow '{meta['workflow']}' != stem '{page.stem}'"
        )
        headings = re.findall(r"^##\s+(.+?)\s*$", body, flags=re.MULTILINE)
        assert headings == REQUIRED_HEADINGS, (
            f"{_rel(page)}: headings mismatch.\n  got:  {headings}\n  want: {REQUIRED_HEADINGS}"
        )


def test_site_pages_front_matter():
    sites = _site_pages()
    assert sites, "No site pages found in docs/kb/sites/"
    for page in sites:
        meta, _ = _parse_front_matter(page)
        missing = REQUIRED_SITE_KEYS - set(meta.keys())
        assert not missing, f"{_rel(page)}: missing site front matter keys {missing}"


# 3. Paths
def test_front_matter_paths_exist():
    all_pages = {p.stem for p in _workflow_pages()}
    skill_dirs = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    for page in _workflow_pages():
        meta, _ = _parse_front_matter(page)
        for field in ("modules", "scripts", "tests"):
            for item in meta.get(field) or []:
                assert (ROOT / item).is_file(), f"{_rel(page)}: {field} path not found: {item}"
        for skill in meta.get("skills") or []:
            assert skill in skill_dirs, f"{_rel(page)}: unknown skill '{skill}'"
        for rel_page in meta.get("related") or []:
            assert rel_page in all_pages, f"{_rel(page)}: unknown related page '{rel_page}'"


# 4. Ownership
def test_module_and_script_ownership():
    owners: dict[str, list[str]] = {}
    for page in _workflow_pages():
        meta, _ = _parse_front_matter(page)
        for item in (meta.get("modules") or []) + (meta.get("scripts") or []):
            owners.setdefault(item, []).append(page.stem)

    src_files = {
        _rel(p)
        for p in (ROOT / "src").rglob("*.py")
        if "__pycache__" not in p.parts and _rel(p) not in EXEMPT_MODULES
    }
    script_files = {
        _rel(p)
        for p in (ROOT / "scripts").iterdir()
        if p.is_file() and _rel(p) not in EXEMPT_SCRIPTS
    }
    expected = src_files | script_files

    unowned = sorted(expected - set(owners.keys()))
    assert not unowned, f"Unowned modules/scripts: {unowned}"

    duplicates = {k: v for k, v in owners.items() if len(v) > 1}
    assert not duplicates, f"Files owned by multiple pages: {duplicates}"


# 5. Skills link
def test_skills_link_to_kb_and_no_repo_kb_copies():
    for skill_dir in sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()):
        assert not (skill_dir / "kb").exists(), (
            f"Repo must not contain { _rel(skill_dir / 'kb') } (installed copies only)"
        )

    skill_texts = {
        p.name: (p / "SKILL.md").read_text(encoding="utf-8")
        for p in SKILLS_DIR.iterdir()
        if p.is_dir() and (p / "SKILL.md").is_file()
    }
    for page in _workflow_pages():
        meta, _ = _parse_front_matter(page)
        needle = f"docs/kb/{page.name}"
        for skill in meta.get("skills") or []:
            text = skill_texts.get(skill, "")
            assert needle in text, f".agents/skills/{skill}/SKILL.md must mention `{needle}`"


# 6. Citations
def test_citations_and_bibliography():
    bib = _parse_bib(KB_DIR / "references.bib")
    assert bib, "references.bib is empty"

    for key, fields in bib.items():
        status = fields.get("x-status", "")
        assert status in {"verified", "unverified"}, (
            f"references.bib:{key}: x-status must be verified or unverified, got {status!r}"
        )
        assert fields.get("x-checked"), f"references.bib:{key}: missing x-checked"
        if status == "unverified":
            assert fields.get("x-note"), f"references.bib:{key}: unverified entry needs x-note"

    all_cited: set[str] = set()

    # Check workflow pages (body vs References section)
    for page in _workflow_pages():
        _, body = _parse_front_matter(page)
        sections = _split_sections(body)
        ref_sec = sections.get("References", "")
        body_without_refs = body.split("## References", 1)[0]
        body_keys = _extract_cite_keys(body_without_refs)
        ref_lines = re.findall(r"^\s*-\s*\[@([a-zA-Z0-9_]+)\]\s*$", ref_sec, flags=re.MULTILINE)
        ref_keys = set(ref_lines)
        assert len(ref_lines) == len(ref_keys), f"{_rel(page)}: duplicate entries in ## References"
        assert body_keys == ref_keys, (
            f"{_rel(page)}: ## References mismatch.\n"
            f"  in body only: {sorted(body_keys - ref_keys)}\n"
            f"  in refs only: {sorted(ref_keys - body_keys)}"
        )
        all_cited |= body_keys

    # Also collect citations from site pages, report_template.md, and skills
    extra_files = (
        list(_site_pages())
        + [ROOT / "docs" / "report_template.md"]
        + list(SKILLS_DIR.rglob("*.md"))
    )
    for path in extra_files:
        if path.is_file():
            all_cited |= _extract_cite_keys(path.read_text(encoding="utf-8"))

    missing_in_bib = sorted(all_cited - set(bib.keys()))
    assert not missing_in_bib, f"Cited keys missing from references.bib: {missing_in_bib}"

    uncited = sorted(set(bib.keys()) - all_cited)
    assert not uncited, f"Uncited entries in references.bib: {uncited}"


# 7. Constants match code
def _resolve_code_path(dotted: str):
    """Resolve `pkg.mod.ATTR` or `pkg.mod.DICT['key']`."""
    m = re.match(r"^([a-zA-Z_][\w.]*)\[(['\"])([^'\"]+)\2\]$", dotted)
    dict_key = None
    if m:
        dotted, dict_key = m.group(1), m.group(3)
    parts = dotted.split(".")
    for split in range(len(parts) - 1, 0, -1):
        mod_name = ".".join(parts[:split])
        try:
            obj = importlib.import_module(mod_name)
        except ImportError:
            continue
        for attr in parts[split:]:
            obj = getattr(obj, attr)
        if dict_key is not None:
            obj = obj[dict_key]
        return obj
    raise ImportError(f"Could not resolve code path: {dotted}")


def _parse_plain_number(val: str) -> float | None:
    s = val.strip().strip("`")
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", s):
        return float(s)
    return None


def test_parameters_match_code():
    checked = 0
    for page in _workflow_pages():
        _, body = _parse_front_matter(page)
        sec = _split_sections(body).get("Parameters and defaults", "")
        for line in sec.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 5:
                continue
            if cells[0] in {"Parameter", "---"} or set(cells[0]) <= {"-", ":"}:
                continue
            val_str, code_str = cells[1], cells[2].strip("`")
            if code_str in {"-", "", "—"}:
                continue
            expected_num = _parse_plain_number(val_str)
            if expected_num is None:
                continue
            actual = _resolve_code_path(code_str)
            assert isinstance(actual, (int, float)), (
                f"{_rel(page)}: {code_str} resolved to non-number {actual!r}"
            )
            assert math.isclose(float(actual), expected_num, rel_tol=1e-9, abs_tol=1e-12), (
                f"{_rel(page)}: {code_str} is {actual} in code, but page says {expected_num}"
            )
            checked += 1
    assert checked > 0, "Expected at least one numeric code constant to be checked"


# 8. No stale values
def _extract_python_comments_and_docstrings(path: Path) -> str:
    src = path.read_text(encoding="utf-8")
    pieces: list[str] = []
    # Docstrings via AST
    try:
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node)
                if doc:
                    pieces.append(doc)
    except SyntaxError:
        pass
    # Comments via tokenize
    try:
        for tok in tokenize.generate_tokens(StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                pieces.append(tok.string)
    except tokenize.TokenError:
        pass
    return "\n".join(pieces)


def _text_excluding_allowed_sections(rel_path: str, text: str, allows: list[str]) -> str | None:
    """Return text to scan, or None if the entire file is allowed."""
    allowed_sections: set[str] = set()
    for pat in allows:
        if "#" in pat:
            file_pat, sec_name = pat.split("#", 1)
            if fnmatch.fnmatch(rel_path, file_pat):
                allowed_sections.add(sec_name)
        else:
            if fnmatch.fnmatch(rel_path, pat):
                return None
    if not allowed_sections:
        return text
    # Strip allowed ## sections from Markdown text
    parts = re.split(r"(^##\s+.+?$)", text, flags=re.MULTILINE)
    kept: list[str] = [parts[0]]
    for i in range(1, len(parts), 2):
        heading = parts[i].lstrip("#").strip()
        content = parts[i + 1] if i + 1 < len(parts) else ""
        if heading not in allowed_sections:
            kept.append(parts[i])
            kept.append(content)
    return "".join(kept)


def test_no_stale_values():
    cfg = yaml.safe_load((KB_DIR / "stale.yaml").read_text(encoding="utf-8"))
    rules = cfg.get("rules", [])
    assert rules, "docs/kb/stale.yaml has no rules"

    md_targets = (
        list((ROOT / "docs").rglob("*.md"))
        + list(SKILLS_DIR.rglob("*.md"))
        + [ROOT / "README.md", ROOT / "AGENTS.md"]
    )
    py_targets = [p for p in (ROOT / "src").rglob("*.py") if "__pycache__" not in p.parts]

    violations: list[str] = []
    for rule in rules:
        rx = re.compile(rule["pattern"])
        allows = rule.get("allow") or []
        reason = rule["reason"]
        for path in md_targets:
            if not path.is_file():
                continue
            rel_p = _rel(path)
            scan = _text_excluding_allowed_sections(rel_p, path.read_text(encoding="utf-8"), allows)
            if scan is None:
                continue
            m = rx.search(scan)
            if m:
                violations.append(f"{rel_p}: matched {m.group(0)!r} ({reason})")
        for path in py_targets:
            rel_p = _rel(path)
            if any(fnmatch.fnmatch(rel_p, a.split("#", 1)[0]) for a in allows if "#" not in a):
                continue
            scan = _extract_python_comments_and_docstrings(path)
            m = rx.search(scan)
            if m:
                violations.append(f"{rel_p} (docstring/comment): matched {m.group(0)!r} ({reason})")

    assert not violations, "Stale values found:\n  " + "\n  ".join(violations)


# 9. Sizes
def test_page_and_stub_sizes():
    for page in _workflow_pages():
        raw = page.read_bytes()
        lines = raw.decode("utf-8").splitlines()
        assert len(raw) < 24 * 1024, f"{_rel(page)} is {len(raw)} bytes (>= 24 KB)"
        assert len(lines) < 400, f"{_rel(page)} has {len(lines)} lines (>= 400)"

    methods = ROOT / "docs" / "methods.md"
    assert methods.is_file()
    size = methods.stat().st_size
    assert size < 6 * 1024, f"docs/methods.md stub is {size} bytes (>= 6 KB)"


# 10. No dangling links
def test_no_dangling_links_or_moved_doc_refs():
    link_re = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
    dangling: list[str] = []
    for md in (ROOT / "docs").rglob("*.md"):
        text = md.read_text(encoding="utf-8")
        text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
        for m in link_re.finditer(text):
            target = m.group(1)
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = target.split("#", 1)[0]
            if not path_part:
                continue
            resolved = (md.parent / path_part).resolve()
            if not resolved.exists():
                dangling.append(f"{_rel(md)} -> {target}")
    assert not dangling, "Dangling relative links in docs/:\n  " + "\n  ".join(dangling)

    # Check no references to moved docs remain (outside docs/specs/knowledge-base.md)
    search_files = (
        list((ROOT / "docs").rglob("*.md"))
        + list(SKILLS_DIR.rglob("*.md"))
        + [ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "CLAUDE.md"]
        + [p for p in (ROOT / "src").rglob("*.py") if "__pycache__" not in p.parts]
        + [p for p in (ROOT / "scripts").rglob("*.py") if "__pycache__" not in p.parts]
    )
    stale_refs: list[str] = []
    for path in search_files:
        if not path.is_file():
            continue
        rel_p = _rel(path)
        if rel_p in {"docs/specs/knowledge-base.md", "docs/notes.md"} or rel_p.startswith("docs/examples/"):
            continue
        text = path.read_text(encoding="utf-8")
        for moved in MOVED_DOCS:
            if moved in text:
                stale_refs.append(f"{rel_p} still references {moved}")
    assert not stale_refs, "References to moved docs remain:\n  " + "\n  ".join(stale_refs)
