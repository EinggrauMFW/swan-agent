---
name: swan-site-report
description: >-
  Write a formal, traceable 13-section site report (Markdown, HTML, PDF) from finished
  swan-agent results following coastal and metocean standards. Every number is tagged with
  the file it came from, and unrun sections are marked "Not assessed". Use when the user asks
  for a site report, a formal engineering summary of a site's wave climate, design
  conditions, water levels, wave energy resource, or coastal impact.
---

# SWAN Site Report

**Knowledge base.** Before running or changing this workflow, read `docs/kb/site-report.md`
and `docs/kb/README.md` (all pages; installed copies: `kb/` next to this file), and keep
`docs/report_template.md` for the standards clause matrix. Take methods, defaults, limits
and references from there. If the code and the page disagree, the code is right and the
page needs a fix: say so to the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the **engineering
question, the decision it supports, and the pass/fail criterion** — along with site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on and disclose every missing item
as guessed or defaulted. State the direct answer to that decision at the top of Section 1.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Turns finished `swan-agent` outputs into a formal, standards-aligned 13-section report
(Markdown, self-contained HTML, and PDF) on the user's own computer. It writes no new
model results: if a workflow has not been run, either run it first (skills `swan-wave-model`,
`swan-validate`, `swan-design-waves`, `swan-wave-energy`, `swan-coastal-impact`) or keep
the section in place and mark it `Not assessed`.

- **Fill-in-the-blanks skeleton:** [report-template.md](./references/report-template.md)
- **Standards & `standards_meta` checklist:** [standards-checklist.md](./references/standards-checklist.md)
- **Standards specification & output mapping (in repo):** `docs/report_template.md`
- **Methods and references (in repo):** `docs/kb/README.md` and `docs/kb/references.bib`
  (equations, defaults, checked references with DOIs, limitations; `docs/methods.md` is a
  legacy anchor stub)
- **Worked example (in repo):** `docs/examples/pelabuhanratu/report.md` and `docs/examples/pelabuhanratu/report.pdf`
- **Renderer & validator:** `python scripts/render_report.py REPORT.md -o OUTDIR`
  (supports `--check`, `--strict`, `--fill-missing`, `--scaffold`, `--no-toc`, `--no-pdf`;
  needs `pandoc` plus Chrome, Chromium, or Edge for PDF).

## Guesses, defaults and extrapolation

Say it whenever a number rests on something nobody measured. Rule in
`docs/kb/guides/conventions.md`.

- Read `standards_meta` in every result JSON: `guessed_inputs`, `defaulted_inputs` and
  `extrapolated`. Carry each item into the reply or report next to the number it affects
  ("GUESSED", "code default", "extrapolated from 47 years").
- Never present a code default as the user's input, and never fill a missing input with a guess
  without saying so. Ask for it first when it drives the answer.
- Return periods longer than about 3 times the record, and results outside a method's tested
  range, are extrapolations: name them as such.

## Tool notes

- **Claude:** look at every figure with the Read tool before citing it; inspect rendered PDF
  pages as images after rendering.
- **Antigravity:** open figures with `read_file`.
- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).

## 1. Mandatory 13-Section Structure & "Not assessed" Policy

Every report MUST contain all 13 level-2 headings in this exact order:

1. `## 1. Executive Summary`
2. `## 2. Site Description`
3. `## 3. Data Sources and QA`
4. `## 4. Model Setup`
5. `## 5. Calibration and Validation`
6. `## 6. Wave Climate`
7. `## 7. Extremes and Design Conditions`
8. `## 8. Water Levels`
9. `## 9. Wave Energy Resource`
10. `## 10. Coastal Impact`
11. `## 11. Assumptions, Limitations and Uncertainty`
12. `## 12. References`
13. `## 13. Appendices`

- **Never omit a section.** If a workflow was not run or data is unavailable, keep the
  heading and write `> **Status: Not assessed.** <reason>` (and mark any corresponding
  rows in Table 1.1 as `Not assessed`).
- **Never guess missing values.** Mark any estimated geometry or sediment inputs (`D50`,
  beach slope, berm height, crest elevation, armour roughness) explicitly as `GUESSED`.
- See `docs/report_template.md` for clause citations from IEC TS 62600-101, ISO 19901-1,
  DNV-RP-C205, BS 6349-1-1, USACE EM 1110-2-1100, EurOtop (2018), and Indonesian PUPR/SNI
  coastal guidelines.
- Cite methods and literature from `docs/kb/` and `docs/kb/references.bib`, not from older
  topic docs. Several standards cited there have newer editions (ISO 19901-1:2026,
  BS 6349-1-1:2025): say which edition the report follows.

## 2. Collect the Sources

List the result files before writing a word. Typical inputs per section:

| Report Section | Files (in the run or results folder) |
|---|---|
| 2–4, 6 (Site, QA, Setup, Event/Climate) | `summary.md` or `swanagent summary RUNDIR`, `report.txt`, `outcome.json`, `figures/hs_map_peak.png` |
| 5 (Calibration & Validation) | `validation/altimetry.md`, `stats.json`, `altimetry_scatter.png` |
| 7 (Offshore & Nearshore Extremes) | `offshore/offshore.txt`, `offshore.json`; `results/design_hs.md`, `design.json` (`storm_peaks_swan`, `points`), `return_levels_<point>.png` |
| 8 (Water Levels) | `water_levels.md`, `water_levels.json`, `still_water_level_return_levels.png`, `water_level_response.png` |
| 6 / 10 (Harbour Structures) | coastal run point table, `obstacles_zoom.png`, `docs/kb/coastal-structures.md` |
| 9 (Wave Energy Resource) | `energy/offshore/energy.txt`, `energy.md`, `energy.json`, `occurrence_hs_te.png`, `monthly_power.png`; `energy/results/energy_points.md`, `energy_maps.json`, `power_map_seasons_*.png` |
| 10 (Coastal Impact) | `coast/stations.json`, `stations.png`; `coast/longshore/longshore.md`, `longshore.json`, `longshore_map.png`, `longshore_profile.png`; `coast/overtopping/overtopping.md`, `overtopping.json`, `overtopping_<structure>.png`, `runup_<beach>.png` |

Give each file an ID (`S1`, `S2`, ...) in Section 13 (Appendix A). Read numbers directly from
these files (use Python for JSON values not printed in Markdown tables). Also inspect each
JSON's `"standards_meta"` object (`datum`, `iec_class`, `guessed_inputs`, `not_assessed`,
`caveats`) so every datum, `GUESSED` item, and unassessed gap is carried verbatim into the
report (see [standards-checklist.md](./references/standards-checklist.md)). Never pull
numbers from memory or chat history.

**Figure sidecars (`<figure>.json`).** Every figure saved through `swanagent.style` writes a
`<stem>.json` sidecar (`<stem>.figure.json` when `<stem>.json` holds results) next to the image with `caption`, `units`, `direction_convention`,
`vertical_datum`, `sources`, `guessed_inputs`, `defaulted_inputs`, `extrapolated`, and `theme`.
Read the sidecar (or call `swanagent.style.read_sidecar(path)`) to draft each figure caption,
populate the `[Sn]` source register, and carry any `guessed_inputs` or `unsafe_palette` flags
into the caption and Section 11. When regenerating figures specifically for a site report, pass
`--style report` (or the theme listed in `project-context.md`). See `docs/kb/figures.md`.

## 3. Draft the Report

Generate a blank skeleton or copy [report-template.md](./references/report-template.md) into
a new folder (for example `reports/<site>/report.md`) with figures in `figures/` beside it:

```bash
python scripts/render_report.py --scaffold reports/<site>/report.md --site "<Site name>"
```

When filling it in:

- Start Section 1 with the **Decision framing** table (engineering question, decision supported,
  criterion, and direct answer citing `[Sn]`, stating clearly whether `GUESSED` inputs or
  unassessed workflows prevent a final design decision).
- Tag every number and derived ratio with `[Sn]`.
- Keep all 13 sections in order; mark unrun workflows and unmeasured parameters `Not assessed`.
- State vertical datum, coordinate system, point roles, and any old-vs-new marker differences
  in figure captions.
- Copy all `GUESSED` lists from `longshore.md` and `overtopping.md`, and include every
  site-specific caveat listed in `docs/kb/sites/` (and `docs/notes.md` for cross-cutting
  notes).
- Record the exact commands run (from `docs/cheatsheet.md`) and `git rev-parse --short HEAD`
  in Section 13 (Appendix C).

## 4. Style Pass

Plain technical English. Before rendering, verify:

- no vague claims without a number, place, or date;
- no inflated filler words (crucial, robust, comprehensive, significant without a test);
- no "not X but Y" constructions, em dashes (use commas, colons, or brackets), or filler
  transitions (Furthermore, Moreover, Additionally).

## 5. Validate and Render

Run the structure validator first, then render HTML and PDF:

```bash
python scripts/render_report.py reports/<site>/report.md --check --strict
python scripts/render_report.py reports/<site>/report.md -o reports/<site>/ --strict
```

Then check every tagged number against the files in Appendix A, with the folders the register
paths are relative to:

```bash
python -m swanagent.numcheck reports/<site>/report.md --root . --root <run outputs folder> -v
```

It fails on a number not found in its cited files (within the printed rounding), on a tag
missing from the register, and on a tag whose JSON lists guessed, defaulted or extrapolated
inputs that the text citing it does not mention. Fix the text, not the check. Numbers it
cannot reach (files not archived) are reported as unverifiable: say so in the report. Mark a
tag whose archived files are not the run you used with
`<!-- numcheck: stale S14 (reason) -->` in its register row, and accept a derived number
(a ratio, a difference) with `<!-- numcheck: ok 80 (3.36/4.20) -->` in the same paragraph,
showing the sum. Check reference status with `python -m swanagent.refcheck lint`: only mark a
reference ✓ when its entry in `docs/kb/references.bib` is `verified`.

If an earlier draft omits sections, `--fill-missing` injects `Not assessed` placeholders
into the rendered output and prints a warning. After rendering, inspect the PDF pages as
images: confirm tables do not overflow, figures are legible, and every `[Sn]` tag appears
in Appendix A. Deliver the Markdown and PDF and state clearly that the report is a draft
pending independent engineer review.

## 6. Export Reproducibility Bundle

When the user asks to archive, hand over, or export the analysis, package the requests,
generated `.swn`/specs, commands, software/git/SWAN versions, figure sidecars, aggregated
`standards_meta`, and SHA-256 hashes of all inputs and outputs into one portable folder or
`.zip` archive:

```bash
python -m swanagent export <run_or_results_dir> [reports/<site>] -o exports/<site>_bundle.zip --zip --context project-context.md
python -m swanagent export --verify exports/<site>_bundle.zip
```

Large binary/grid files (`.nc`, `.bot`, `.spc`, `.mat`, or files > 25 MB) are hashed in
`manifest.json` without inflating the archive unless `--include-large-data` is passed.
