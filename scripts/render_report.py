"""Render and validate a formal 13-section site report (Markdown -> HTML / PDF).

    python scripts/render_report.py docs/examples/pelabuhanratu/report.md -o out/
    python scripts/render_report.py REPORT.md --check --strict
    python scripts/render_report.py --scaffold reports/mysite/report.md --site "My Site"

Needs pandoc on PATH (https://pandoc.org/installing.html) for HTML/PDF rendering;
``--check`` and ``--scaffold`` work without pandoc. The PDF is printed by Chrome,
Chromium or Microsoft Edge in headless mode; without one you get the self-contained
HTML only and can print it from any browser. Pandoc citations such as ``[@hersbach2020era5]``
are resolved against ``docs/kb/references.bib`` (``--bibliography`` to change it,
``--no-citeproc`` to skip); a report without them renders as before.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REQUIRED_SECTIONS: list[tuple[int, str]] = [
    (1, "Executive Summary"),
    (2, "Site Description"),
    (3, "Data Sources and QA"),
    (4, "Model Setup"),
    (5, "Calibration and Validation"),
    (6, "Wave Climate"),
    (7, "Extremes and Design Conditions"),
    (8, "Water Levels"),
    (9, "Wave Energy Resource"),
    (10, "Coastal Impact"),
    (11, "Assumptions, Limitations and Uncertainty"),
    (12, "References"),
    (13, "Appendices"),
]

CANONICAL_HEADINGS: list[str] = [f"{num}. {title}" for num, title in REQUIRED_SECTIONS]

_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_NOT_ASSESSED_RE = re.compile(r"\bnot\s+assessed\b", re.IGNORECASE)
# Whole-section status: a "Status: Not assessed" line, or a body that opens with "Not assessed".
_SECTION_NOT_ASSESSED_RE = re.compile(
    r"(status\W*\s*not\s+assessed\b)|(\A[\s>*_]*not\s+assessed\b)", re.IGNORECASE)

CSS = """
@page {
  size: A4;
  margin: 18mm 15mm 18mm 15mm;
  @bottom-left { content: "swan-agent formal site report"; font-size: 7.5pt; color: #666; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font-size: 7.5pt; color: #666; }
}
body {
  font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  font-size: 9.8pt;
  line-height: 1.42;
  color: #1a1a1a;
  max-width: 180mm;
  margin: 0 auto;
}
header#title-block-header {
  margin-bottom: 10pt;
  padding-bottom: 8pt;
  border-bottom: 2px solid #1f4e79;
}
h1.title { font-size: 16.5pt; color: #123456; margin: 0 0 3pt 0; }
p.subtitle { font-size: 10.2pt; color: #3a4a5a; margin: 0 0 3pt 0; }
p.date, p.author { font-size: 8.8pt; color: #555; margin: 1pt 0 0 0; }
nav#TOC {
  background: #f7f9fb;
  border: 1px solid #d5e0ea;
  border-radius: 3pt;
  padding: 6pt 10pt;
  margin: 8pt 0 12pt 0;
  font-size: 8.8pt;
  page-break-inside: avoid;
}
nav#TOC > h2, nav#TOC #toc-title {
  font-size: 10pt;
  border-bottom: none;
  margin: 0 0 4pt 0;
  padding: 0;
  color: #123456;
}
nav#TOC ul { margin: 2pt 0; padding-left: 14pt; list-style: none; }
nav#TOC li { margin: 1.5pt 0; }
nav#TOC a { color: #1f4e79; text-decoration: none; }
h2 {
  font-size: 12pt;
  color: #123456;
  margin: 14pt 0 5pt 0;
  border-bottom: 1.2px solid #b8c9d9;
  padding-bottom: 2pt;
  page-break-after: avoid;
}
h3 {
  font-size: 10.4pt;
  color: #1f4e79;
  margin: 10pt 0 3pt 0;
  page-break-after: avoid;
}
p { margin: 4pt 0; }
blockquote {
  border-left: 3px solid #2b5b84;
  background: #f4f7fa;
  padding: 5pt 9pt;
  margin: 6pt 0;
  color: #22303c;
  font-size: 9.2pt;
}
blockquote p { margin: 2pt 0; }
table {
  border-collapse: collapse;
  width: 100%;
  margin: 6pt 0 8pt 0;
  font-size: 8.6pt;
}
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td {
  overflow-wrap: break-word;
  word-wrap: break-word;
  border-bottom: 1px solid #d8dee4;
  padding: 3pt 4.5pt;
  text-align: left;
  vertical-align: top;
}
td code { word-break: break-all; }
th { background: #eef3f8; color: #123456; font-weight: 600; }
code { font-size: 8.2pt; background: #f3f5f7; padding: 0.5pt 2pt; border-radius: 2pt; }
pre {
  font-size: 7.5pt;
  background: #f6f8fa;
  border: 1px solid #e1e4e8;
  padding: 6pt;
  white-space: pre-wrap;
  page-break-inside: avoid;
}
pre code { background: none; padding: 0; }
figure { margin: 8pt 0; page-break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 92mm; }
figcaption { font-size: 8.3pt; color: #333; text-align: left; margin-top: 3pt; }
ol, ul { margin: 3pt 0; padding-left: 18pt; }
li { margin: 1.5pt 0; }
"""

DEFAULT_FOOTER = "swan-agent formal site report"
_FOOTER_LINE = f'  @bottom-left {{ content: "{DEFAULT_FOOTER}"; font-size: 7.5pt; color: #666; }}\n'


def report_css(footer: str = DEFAULT_FOOTER) -> str:
    """``CSS`` with ``footer`` as the bottom-left page text (empty: none). In other than the default
    text, every character except letters and digits becomes a six-digit CSS escape: it cannot end
    the string, the rule or the style element or name a URL, and holds no space for pandoc's
    embedding to squeeze."""
    if footer == DEFAULT_FOOTER:
        return CSS
    if not footer:
        return CSS.replace(_FOOTER_LINE, "")
    text = "\n".join(footer.splitlines())
    line = _FOOTER_LINE.replace(DEFAULT_FOOTER,
                                re.sub(r"[^A-Za-z0-9]", lambda m: f"\\{ord(m[0]):06x}", text))
    if "\n" in text:
        line = line.replace("color: #666;", "color: #666; white-space: pre-wrap;")
    return CSS.replace(_FOOTER_LINE, line)


_TOC_BEFORE_H1_RE = re.compile(
    r'(<nav id="TOC".*?</nav>\s*)((?:<!--.*?-->\s*)*<h1\b.*?</h1>[^\S\n]*\n?)', re.DOTALL)


def move_toc_after_title(html: str) -> str:
    """Put the Contents box below the Markdown's own first heading, when that is a level-1
    heading and pandoc wrote the box above it. Otherwise ``html`` is returned unchanged."""
    m = _TOC_BEFORE_H1_RE.search(html)
    if not m or "<h1" in html[:m.start()]:  # a front-matter title is already above the box
        return html
    return html[:m.start()] + m[2] + m[1] + html[m.end():]


BROWSERS = [
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def _strip_front_matter(md_text: str) -> str:
    lines = md_text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                return "\n".join(lines[i + 1:])
    return md_text


def _clean_body(body: str) -> str:
    return _HTML_COMMENT_RE.sub("", body).strip()


def _normalize_heading(heading: str) -> str:
    return " ".join(heading.strip().split())


def parse_h2_sections(md_text: str) -> list[tuple[str, str]]:
    """Return ordered ``(heading, body)`` pairs for every ``## `` heading outside code fences."""
    text = _strip_front_matter(md_text)
    sections: list[tuple[str, str]] = []
    current_heading: str | None = None
    current_lines: list[str] = []
    in_fence = False
    fence_char = ""

    for line in text.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = token[0]
            elif line.lstrip().startswith(fence_char * 3):
                in_fence = False
                fence_char = ""
            if current_heading is not None:
                current_lines.append(line)
            continue

        if not in_fence:
            h2_match = _H2_RE.match(line)
            if h2_match:
                if current_heading is not None:
                    sections.append((current_heading, "\n".join(current_lines).strip()))
                current_heading = _normalize_heading(h2_match.group(1))
                current_lines = []
                continue

        if current_heading is not None:
            current_lines.append(line)

    if current_heading is not None:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    return sections


def check_report(md_text: str) -> dict:
    """Validate that a site report contains all 13 canonical sections in order and non-empty."""
    parsed = parse_h2_sections(md_text)
    by_norm: dict[str, list[tuple[int, str]]] = {}
    for idx, (heading, body) in enumerate(parsed):
        by_norm.setdefault(heading.lower(), []).append((idx, body))

    present: list[str] = []
    missing: list[str] = []
    empty: list[str] = []
    out_of_order: list[str] = []
    not_assessed: list[str] = []
    partly_assessed: list[str] = []
    duplicates: list[str] = []

    last_idx = -1
    for canonical in CANONICAL_HEADINGS:
        hits = by_norm.get(canonical.lower(), [])
        if not hits:
            missing.append(canonical)
            continue
        if len(hits) > 1:
            duplicates.append(canonical)
        idx, body = hits[0]
        present.append(canonical)
        if idx < last_idx:
            out_of_order.append(canonical)
        last_idx = idx
        cleaned = _clean_body(body)
        if not cleaned:
            empty.append(canonical)
        elif _SECTION_NOT_ASSESSED_RE.search(re.split(r"^###\s", cleaned, maxsplit=1, flags=re.M)[0]):
            not_assessed.append(canonical)
        elif _NOT_ASSESSED_RE.search(cleaned):
            partly_assessed.append(canonical)

    ok = not missing and not out_of_order and not empty and not duplicates
    return {
        "ok": ok,
        "present": present,
        "missing": missing,
        "out_of_order": out_of_order,
        "empty": empty,
        "duplicates": duplicates,
        "not_assessed": not_assessed,
        "partly_assessed": partly_assessed,
        "found_headings": [h for h, _ in parsed],
    }


def fill_missing_sections(md_text: str) -> tuple[str, list[str]]:
    """Insert missing canonical ``## N. Title`` sections in canonical order as Not assessed.

    Returns ``(updated_markdown, inserted_headings)``.
    """
    lines = md_text.splitlines()
    # Locate start index of each H2 line outside front matter and fences.
    h2_positions: list[tuple[int, str]] = []
    in_front_matter = bool(lines and lines[0].strip() == "---")
    in_fence = False
    fence_char = ""
    for i, line in enumerate(lines):
        if i == 0 and in_front_matter:
            continue
        if in_front_matter:
            if line.strip() in ("---", "..."):
                in_front_matter = False
            continue
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = token[0]
            elif line.lstrip().startswith(fence_char * 3):
                in_fence = False
                fence_char = ""
            continue
        if not in_fence:
            h2_match = _H2_RE.match(line)
            if h2_match:
                h2_positions.append((i, _normalize_heading(h2_match.group(1))))

    if h2_positions:
        preamble = "\n".join(lines[: h2_positions[0][0]]).rstrip()
        chunks_by_norm: dict[str, list[str]] = {}
        extra_chunks: list[str] = []
        canonical_lower = {c.lower(): c for c in CANONICAL_HEADINGS}
        for pos_idx, (start, heading) in enumerate(h2_positions):
            end = h2_positions[pos_idx + 1][0] if pos_idx + 1 < len(h2_positions) else len(lines)
            block = "\n".join(lines[start:end]).rstrip()
            key = heading.lower()
            if key in canonical_lower and key not in chunks_by_norm:
                chunks_by_norm[key] = [block]
            else:
                extra_chunks.append(block)
    else:
        preamble = md_text.rstrip()
        chunks_by_norm = {}
        extra_chunks = []

    inserted: list[str] = []
    ordered_blocks: list[str] = []
    for canonical in CANONICAL_HEADINGS:
        key = canonical.lower()
        if key in chunks_by_norm:
            ordered_blocks.extend(chunks_by_norm[key])
        else:
            inserted.append(canonical)
            ordered_blocks.append(
                f"## {canonical}\n\n"
                "> **Status: Not assessed.** Not assessed in this study."
            )

    parts = []
    if preamble:
        parts.append(preamble)
    parts.extend(ordered_blocks)
    parts.extend(extra_chunks)
    return "\n\n".join(parts).rstrip() + "\n", inserted


def _repo_template_path() -> Path:
    return (
        Path(__file__).resolve().parent.parent
        / ".agents"
        / "skills"
        / "swan-site-report"
        / "references"
        / "report-template.md"
    )


def scaffold_report(site: str = "<Site name>", date: str | None = None) -> str:
    """Return a blank 13-section Markdown report skeleton ready to fill in."""
    date_str = date or _dt.date.today().strftime("%d %B %Y")
    tmpl_path = _repo_template_path()
    if tmpl_path.is_file():
        text = tmpl_path.read_text(encoding="utf-8")
        text = text.replace("<Site>, <Region>", site)
        text = text.replace("<Site name, coordinates>", site)
        text = text.replace("<Site name, asset, coordinates>", site)
        text = text.replace("<DD Month YYYY>", date_str)
        return text

    lines = [
        "---",
        f'title: "{site}: Metocean, Wave Climate, Design Conditions and Coastal Impact Report"',
        'subtitle: "Formal site report prepared with swan-agent"',
        f'site: "{site}"',
        f'date: "{date_str}"',
        'status: "Draft model study — pending independent engineering review"',
        "---",
        "",
    ]
    for canonical in CANONICAL_HEADINGS:
        lines.extend([
            f"## {canonical}",
            "",
            "> **Status: Not assessed.** Workflow not yet run or data pending.",
            "",
        ])
    return "\n".join(lines)


def find_browser() -> str | None:
    env = os.environ.get("REPORT_BROWSER")
    for cand in ([env] if env else []) + BROWSERS:
        path = shutil.which(cand) or (cand if Path(cand).is_file() else None)
        if path:
            return path
    return None


def _format_check_report(res: dict) -> str:
    lines = [f"Sections present: {len(res['present'])}/{len(CANONICAL_HEADINGS)}"]
    if res["missing"]:
        lines.append("Missing sections: " + ", ".join(res["missing"]))
    if res["out_of_order"]:
        lines.append("Out-of-order sections: " + ", ".join(res["out_of_order"]))
    if res["empty"]:
        lines.append("Empty sections: " + ", ".join(res["empty"]))
    if res["duplicates"]:
        lines.append("Duplicate sections: " + ", ".join(res["duplicates"]))
    if res["not_assessed"]:
        lines.append("Whole section Not assessed: " + ", ".join(res["not_assessed"]))
    if res.get("partly_assessed"):
        lines.append("Some items Not assessed: " + ", ".join(res["partly_assessed"]))
    if res["ok"]:
        lines.append("Structure check: OK")
    else:
        lines.append("Structure check: FAILED")
    return "\n".join(lines)


def _pandoc_embed_flag() -> str:
    """Return ``--embed-resources`` on pandoc >= 3, ``--self-contained`` on pandoc 2.x."""
    try:
        out = subprocess.check_output(["pandoc", "--version"], text=True, stderr=subprocess.DEVNULL)
        m = re.search(r"pandoc(?:\.exe)?\s+(\d+)\.", out)
        if m and int(m.group(1)) >= 3:
            return "--embed-resources"
    except Exception:
        pass
    return "--self-contained"


DEFAULT_BIB = Path(__file__).resolve().parents[1] / "docs" / "kb" / "references.bib"
_CITE_RE = re.compile(r"\[[^\[\]]*(?<![\w.])@[A-Za-z0-9_]+[^\[\]]*\]")


def _pandoc_version() -> tuple[int, int]:
    try:
        out = subprocess.check_output(["pandoc", "--version"], text=True, stderr=subprocess.DEVNULL)
        m = re.search(r"pandoc(?:\.exe)?\s+(\d+)\.(\d+)", out)
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return (0, 0)


def citation_args(text: str, bib: Path | None, pandoc_version: tuple[int, int] | None = None) -> list[str]:
    """Pandoc arguments that resolve ``[@key]`` citations against ``bib``.

    Empty when ``bib`` is None or missing, or when the report (outside code blocks) has no
    pandoc citation, so reports with hand-written references render exactly as before.
    Pandoc >= 2.11 uses ``--citeproc``; older pandoc needs the ``pandoc-citeproc`` filter.
    """
    if bib is None or not Path(bib).is_file():
        return []
    if not _CITE_RE.search(re.sub(r"```.*?```", "", text, flags=re.DOTALL)):
        return []
    ver = _pandoc_version() if pandoc_version is None else pandoc_version
    proc = ["--citeproc"] if ver >= (2, 11) else ["--filter", "pandoc-citeproc"]
    return proc + ["--bibliography", str(Path(bib).resolve())]


def render(
    md: Path,
    outdir: Path,
    pdf: bool = True,
    *,
    strict: bool = False,
    fill_missing: bool = False,
    toc: bool = True,
    bibliography: Path | None = DEFAULT_BIB,
    footer: str = DEFAULT_FOOTER,
    toc_after_title: bool = False,
) -> list[Path]:
    if not shutil.which("pandoc"):
        sys.exit("pandoc not found: install it from https://pandoc.org/installing.html")

    raw_text = md.read_text(encoding="utf-8")
    res = check_report(raw_text)
    render_text = raw_text

    if fill_missing and res["missing"]:
        render_text, inserted = fill_missing_sections(raw_text)
        print(
            "Warning: filled missing sections as Not assessed: " + ", ".join(inserted),
            file=sys.stderr,
        )
        res = check_report(render_text)

    if not res["ok"]:
        summary = _format_check_report(res)
        if strict:
            sys.exit(summary)
        print(f"Warning: {summary}", file=sys.stderr)

    outdir.mkdir(parents=True, exist_ok=True)
    html = outdir / (md.stem + ".html")
    embed_flag = _pandoc_embed_flag()
    with tempfile.TemporaryDirectory() as tmp:
        css = Path(tmp) / "report.css"
        css.write_text(report_css(footer), encoding="utf-8")
        cmd = [
            "pandoc", "-", "-f", "markdown", "-t", "html5", "-s", embed_flag,
            "--css", str(css), "-o", str(html.resolve()),
        ]
        if toc:
            cmd.extend(["--toc", "--toc-depth=2", "--metadata=toc-title:Contents"])
        cmd.extend(citation_args(render_text, bibliography))
        subprocess.run(cmd, input=render_text.encode("utf-8"), cwd=md.parent, check=True)
    if toc and toc_after_title:
        html.write_bytes(move_toc_after_title(html.read_bytes().decode("utf-8")).encode("utf-8"))

    made = [html]
    if pdf:
        browser = find_browser()
        if browser is None:
            print("no Chrome/Chromium/Edge found: HTML only (print it to PDF from a browser)")
        else:
            out_pdf = outdir / (md.stem + ".pdf")
            subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-sandbox",
                 "--no-pdf-header-footer", f"--print-to-pdf={out_pdf.resolve()}",
                 html.resolve().as_uri()],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            made.append(out_pdf)
    return made


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report", nargs="?", type=Path, help="report Markdown file (figures relative to it)")
    ap.add_argument("-o", "--outdir", type=Path, default=None, help="default: next to the report")
    ap.add_argument("--no-pdf", action="store_true", help="HTML only")
    ap.add_argument("--no-toc", action="store_true", help="omit the automatic table of contents")
    ap.add_argument("--toc-after-title", action="store_true",
                    help="put the Contents box below the report's own first '# ' heading")
    ap.add_argument("--footer", default=DEFAULT_FOOTER, metavar="TEXT",
                    help='PDF page footer (default: "%(default)s"; "" for none; '
                         "write --footer=-x for a text that starts with '-')")
    ap.add_argument("--check", action="store_true", help="validate the 13-section structure and exit")
    ap.add_argument("--strict", action="store_true", help="fail if any required section is missing, out of order, or empty")
    ap.add_argument("--fill-missing", action="store_true", help="insert missing required sections as Not assessed before rendering")
    ap.add_argument("--bibliography", type=Path, default=DEFAULT_BIB, metavar="BIB",
                    help="BibTeX file for [@key] citations (default: docs/kb/references.bib)")
    ap.add_argument("--no-citeproc", action="store_true", help="leave [@key] citations unresolved")
    ap.add_argument("--scaffold", type=Path, metavar="OUT_MD", default=None, help="write a blank 13-section report template and exit")
    ap.add_argument("--site", default="<Site name>", help="site label used with --scaffold")
    a = ap.parse_args(argv)

    if a.scaffold is not None:
        a.scaffold.parent.mkdir(parents=True, exist_ok=True)
        a.scaffold.write_text(scaffold_report(site=a.site), encoding="utf-8")
        print(a.scaffold.resolve())
        return

    if a.report is None:
        ap.error("provide a report Markdown file or --scaffold OUT_MD")

    if a.check:
        text = a.report.read_text(encoding="utf-8")
        res = check_report(text)
        print(_format_check_report(res))
        if a.strict and not res["ok"]:
            sys.exit(1)
        return

    for p in render(
        a.report.resolve(),
        (a.outdir or a.report.parent).resolve(),
        not a.no_pdf,
        strict=a.strict,
        fill_missing=a.fill_missing,
        toc=not a.no_toc,
        bibliography=None if a.no_citeproc else a.bibliography,
        footer=a.footer,
        toc_after_title=a.toc_after_title,
    ):
        print(p)


if __name__ == "__main__":
    main()
