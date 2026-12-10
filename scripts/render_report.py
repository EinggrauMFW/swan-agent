"""Render a site report (Markdown) to a self-contained HTML file and, where a Chromium-family
browser is installed, to PDF.

    python scripts/render_report.py docs/examples/pelabuhanratu/report.md -o out/

Needs pandoc on PATH (https://pandoc.org/installing.html). The PDF is printed by Chrome,
Chromium or Microsoft Edge in headless mode; without one you get the HTML only and can print
it from any browser. Figures are embedded, so the HTML can be sent on its own.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CSS = """
@page { size: A4; margin: 16mm 15mm 16mm 15mm; }
body { font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; font-size: 10pt;
       line-height: 1.4; color: #1a1a1a; max-width: 180mm; margin: 0 auto; }
header#title-block-header { margin-bottom: 6pt; }
h1.title { font-size: 17pt; margin: 0 0 2pt 0; }
p.subtitle { font-size: 10.5pt; color: #444; margin: 0; }
p.date { font-size: 9pt; color: #666; margin: 2pt 0 0 0; }
h2 { font-size: 12pt; margin: 12pt 0 4pt 0; border-bottom: 1px solid #ccc; padding-bottom: 2pt; }
p { margin: 4pt 0; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0; font-size: 9pt; }
th, td { word-break: break-word; border-bottom: 1px solid #ddd; padding: 2pt 5pt; text-align: left; vertical-align: top; }
th { background: #f3f3f3; }
code { font-size: 8.5pt; }
pre { font-size: 7.6pt; background: #f6f6f6; padding: 5pt; white-space: pre-wrap; }
figure { margin: 8pt 0; page-break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 88mm; }
figcaption { font-size: 8.5pt; color: #333; text-align: left; }
ol, ul { margin: 3pt 0; padding-left: 18pt; }
li { margin: 1pt 0; }
"""

BROWSERS = [
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def find_browser() -> str | None:
    env = os.environ.get("REPORT_BROWSER")
    for cand in ([env] if env else []) + BROWSERS:
        path = shutil.which(cand) or (cand if Path(cand).is_file() else None)
        if path:
            return path
    return None


def render(md: Path, outdir: Path, pdf: bool = True) -> list[Path]:
    if not shutil.which("pandoc"):
        sys.exit("pandoc not found: install it from https://pandoc.org/installing.html")
    outdir.mkdir(parents=True, exist_ok=True)
    html = outdir / (md.stem + ".html")
    with tempfile.TemporaryDirectory() as tmp:
        css = Path(tmp) / "report.css"
        css.write_text(CSS, encoding="utf-8")
        subprocess.run(
            ["pandoc", md.name, "-f", "markdown", "-t", "html5", "-s", "--embed-resources",
             "--css", str(css), "-o", str(html.resolve())],
            cwd=md.parent, check=True)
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
    ap.add_argument("report", type=Path, help="report Markdown file (figures relative to it)")
    ap.add_argument("-o", "--outdir", type=Path, default=None, help="default: next to the report")
    ap.add_argument("--no-pdf", action="store_true", help="HTML only")
    a = ap.parse_args(argv)
    for p in render(a.report.resolve(), (a.outdir or a.report.parent).resolve(), not a.no_pdf):
        print(p)


if __name__ == "__main__":
    main()
