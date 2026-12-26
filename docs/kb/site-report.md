---
workflow: site-report
title: Formal site report
skills: [swan-site-report]
modules: [src/swanagent/standards.py, src/swanagent/numcheck.py, src/swanagent/refcheck.py, src/swanagent/bundle.py]
scripts: [scripts/render_report.py]
tests: [tests/test_report.py, tests/test_numcheck.py, tests/test_refcheck.py, tests/test_disclosure.py, tests/test_provenance.py, tests/test_bundle.py]
related: [swan-runs, forcing, water-levels, coastal-structures, validation, design-waves, wave-energy, coastal-impact, figures]
verified: 2026-12-26 ff09138
---

# Formal site report

Assembles, validates, and renders a traceable 13-section engineering site report (Markdown $\to$ self-contained HTML $\to$ A4 PDF) from finished `swan-agent` workflow outputs, mapped to seven coastal, maritime, and marine-energy standards. This page covers the renderer, `standards_meta`, workflow-to-section mapping, and known reporting traps; the full section specification and clause-by-clause verification matrix live in [`../report_template.md`](../report_template.md). Do not use this workflow to run simulations or invent missing numbers — every unrun workflow must be reported as `Not assessed`.

## Scope

Questions this workflow answers:
- How do I structure a formal site report covering wave climate, design waves, water levels, validation, wave energy, and coastal impact with full source traceability?
- How do I scaffold a blank 13-section report, check heading order/completeness, insert missing sections as `Not assessed`, and render HTML/PDF?
- Which `swan-agent` JSON/Markdown outputs and `standards_meta` blocks populate each section?

Questions it does **not** answer:
- Clause-by-clause standards verification tables (see [`../report_template.md`](../report_template.md)).
- How to run any individual physics, validation, extreme-value, energy, or coastal-impact workflow (see the corresponding `docs/kb/<workflow>.md` page).

## Inputs and outputs

**CLI (`scripts/render_report.py`):**
- Scaffold a blank 13-section Markdown skeleton from [`.agents/skills/swan-site-report/references/report-template.md`](../../.agents/skills/swan-site-report/references/report-template.md):
  `python scripts/render_report.py --scaffold reports/mysite/report.md --site "My Site"`
- Validate structure offline (no pandoc needed):
  `python scripts/render_report.py REPORT.md --check [--strict]`
- Render to self-contained HTML and A4 PDF:
  `python scripts/render_report.py REPORT.md [-o OUTDIR] [--no-pdf] [--no-toc] [--toc-after-title] [--footer TEXT] [--strict] [--fill-missing] [--bibliography BIB | --no-citeproc]`

**CLI (`swanagent export`, `src/swanagent/bundle.py`):**
- Package finished runs, requests, specs/command files, reproduction commands, software/git/SWAN versions, figure sidecars, aggregated `standards_meta`, and SHA-256 hashes of all inputs and outputs into one folder or `.zip` archive:
  `python -m swanagent export RUNDIR [reports/mysite] -o exports/mysite.zip --zip [--context project-context.md] [--command "..."] [--include-large-data] [--max-copy-mb 25] [--no-figures]`
- Verify SHA-256 integrity of a folder or `.zip` bundle:
  `python -m swanagent export --verify exports/mysite.zip [--json]`
- Large binary/grid data files (`.nc`, `.mat`, `.hot`, `.bot`, `.wnd`, `.spc`, `.gif`, or files larger than `max_copy_mb`) are hashed in `manifest.json` (`copied: false`) without bloating the archive unless `--include-large-data` is set.

**Outputs:** `<outdir>/<stem>.html` (self-contained HTML5 with embedded figures and A4 print CSS) and `<outdir>/<stem>.pdf` (when Chrome, Chromium, or Edge is found; HTML-only otherwise). For `export`: `manifest.json`, `README.md`, `checksums.sha256`, optional `commands.txt` and `project-context.md`, and `artifacts/<source>/...` (or a single `.zip`).

**`standards_meta` (`src/swanagent/standards.py`):**
Every analysis workflow attaches a uniform `standards_meta` dict to its JSON output via `standards_meta(workflow=..., standards=..., datum=..., iec_class=..., guessed_inputs=..., not_assessed=..., caveats=...)`. Fields `guessed_inputs` and `not_assessed` are deduplicated and sorted; `datum` defaults to `"unspecified"`; `iec_class` is included only when provided. `standards.request_datum(request)` gives the `datum`, `datum_verified` and `datums` arguments from a request (used by SWAN runs and by `wave_energy.py maps`). Every SWAN request run also carries one in `outcome.json` (`standards.swan_run_meta`, workflow `swan_run`): `defaulted_inputs` lists SWAN's default bottom friction (JONSWAP 0.038) and depth-induced breaking (Battjes-Janssen, $\gamma$ 0.73) when the request does not set them, and the vertical datum unless the request names it (`datum:`); `caveats` then adds the rocky/reef/volcanic-coast warning. A report citing a run's `outcome.json` must disclose these next to the numbers (`numcheck`).

| Workflow JSON | Emitter | Feeds report sections |
|---|---|---|
| `outcome.json`, `report.txt`, `summary.md`, `*.swn` | `swanagent.pipeline` / `summary` | 2, 3, 4, 6, 11, 13 |
| `validation/stats.json`, `altimetry.md` | `swanagent.validate` | 1, 3, 5, 11 |
| `offshore/offshore.json`, `storm_catalogue.csv` | `scripts/design_waves.py` | 1, 2, 7 |
| `results/design.json`, `design_hs.md` | `scripts/design_waves.py` | 1, 7, 8 |
| `results/water_levels.json`, `water_levels.md` | `scripts/design_waves.py` | 1, 3, 8 |
| `energy/offshore/energy.json`, `energy/results/energy_maps.json` | `swanagent.energy`, `scripts/wave_energy.py` | 1, 6, 9 |
| `coast/longshore/longshore.json`, `coast/overtopping/overtopping.json` | `scripts/coastal_impact.py`, `swanagent.overtopping` | 1, 3, 10, 11 |

## Method

### Canonical 13-section structure and `"Not assessed"` rule

All 13 numbered `##` headings (`1. Executive Summary` through `13. Appendices`, defined in `scripts/render_report.py:REQUIRED_SECTIONS`) are mandatory and must appear in exact order; never delete a section because a workflow was not run. Section 1 opens with a **Decision framing** table (engineering question, decision supported, pass/fail criterion from `project-context.md`, and the direct answer citing `[Sn]`, stating whether `GUESSED` inputs or unassessed processes block a final decision). `check_report()` strips YAML front matter, fenced code blocks, and HTML comments, checks presence, order, non-emptiness, and duplicates, and distinguishes:
- **`not_assessed`** (whole section): the text before the first `###` matches `Status: Not assessed` or opens with `Not assessed`.
- **`partly_assessed`**: `Not assessed` appears elsewhere in the section (e.g. a subsection or table row).

`--fill-missing` inserts any omitted canonical sections in canonical order with `> **Status: Not assessed.** Not assessed in this study.` before rendering.

Every quantitative claim, table value, and derived ratio carries a `[Sn]` tag mapped in Section 13 (Appendix A — Source Register) to exact run files, commit hash, and reproduction commands.

### Standards framework

The 13-section template aligns with seven coastal, maritime, and marine-energy standards:
- **Wave energy:** IEC TS 62600-101 Ed. 1 (2015; Ed. 2 published 2024) [@iects62600_101_2015].
- **Metocean and offshore/maritime design:** ISO 19901-1:2015 (2nd ed.; superseded by 2026) [@iso19901_1_2015], DNVGL-RP-C205 August 2017 edition (checked against full text; 2019/2021 editions not checked) [@dnvrpc205_2017], BS 6349-1-1:2013 (checked against full text; superseded by 2025) [@bs6349_1_1_2013].
- **Coastal engineering and overtopping:** USACE Coastal Engineering Manual EM 1110-2-1100 [@usace2002cem] and EurOtop 2nd Ed. (2018) [@eurotop2018].
- **Indonesian coastal and hydrographic standards:** Permen PU No. 09/PRT/M/2010 [@pu_permen09_2010], SE Dirjen SDA No. 11/SE/D/2021 [@pupr_se11_2021], SNI 7646:2010 [@sni7646_2010], SNI 7988:2014 [@sni7988_2014], and SNI 7963:2014 [@sni7963_2014].

Clause-level verification status (including `[unverified]` markers for paywalled or uninspected texts) is maintained in [`../report_template.md`](../report_template.md) and echoed in `.agents/skills/swan-site-report/references/standards-checklist.md`.

### HTML and PDF rendering

`render_report.py` runs `pandoc - -f markdown -t html5 -s` with `cwd=md.parent` so relative figure paths resolve, auto-detecting `--embed-resources` (pandoc $\ge 3$) vs `--self-contained` (pandoc 2.x), adding `--toc --toc-depth=2 --metadata=toc-title:Contents` unless `--no-toc`, and injecting A4 print CSS (`CSS`). The PDF footer text is `swan-agent formal site report`; `--footer TEXT` replaces it (an empty TEXT leaves only the page numbers; write `--footer=-x` for a text that starts with `-`), and `report_css()` writes it as an escaped CSS string. A report whose title is its own `# ` heading instead of YAML front matter gets Contents above that title; `--toc-after-title` moves the box below it (`move_toc_after_title`; the title is still listed in Contents). When the report (outside code blocks) holds a pandoc citation (a bib key after `@` inside square brackets), `citation_args()` adds `--citeproc --bibliography docs/kb/references.bib` (pandoc $\ge 2.11$; older pandoc gets `--filter pandoc-citeproc`), so citations resolve from the KB bibliography and pandoc appends the formatted list at the end of the document; `--bibliography BIB` picks another file and `--no-citeproc` turns it off. Reports without citations get no extra arguments and render as before. For PDF, `find_browser()` checks `REPORT_BROWSER` first, then standard `PATH` names and Windows/macOS install locations for Chrome, Chromium, and Edge, and runs `--headless --disable-gpu --no-sandbox --no-pdf-header-footer --print-to-pdf=...`.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Canonical section count | 13 | `-` | `this project` | published |
| Default `standards_meta` datum | `unspecified` | `-` | `this project` | heuristic |
| Table of contents heading depth | 2 | `-` | `this project` | heuristic |
| Print page size and margins | A4, 18 mm $\times$ 15 mm | `-` | `this project` | heuristic |
| Max figure image height in PDF | 92 mm | `-` | `this project` | heuristic |
| Headless browser override env var | `REPORT_BROWSER` | `-` | `this project` | heuristic |

## Data sources and access

Offline tool; no remote data fetched. Rendering requires `pandoc` on `PATH` for HTML, plus Chrome, Chromium, or Microsoft Edge for PDF (`--check` and `--scaffold` require only Python).

## SWAN quirks and workarounds

None known.

## Checks and validation

`tests/test_report.py` (10 tests, all passing on 2026-12-12; one needs pandoc and skips without it):
- `test_canonical_sections_in_sync`: verifies exact 13-heading parity across `scripts/render_report.py`, `docs/report_template.md`, `.agents/skills/swan-site-report/references/report-template.md`, and `docs/examples/pelabuhanratu/report.md`.
- `test_pelabuhanratu_example_passes_strict_check`: worked example passes `check_report` with zero missing, empty, duplicate, or out-of-order sections.
- `test_check_report_detects_missing_empty_and_order`, `test_fill_missing_sections_inserts_not_assessed_in_order`, `test_scaffold_report_and_cli_check`, `test_check_report_separates_whole_and_partial_not_assessed`.
- `test_standards_checklist_portable_and_complete` and `test_standards_meta_helper_and_workflow_emitters`.
- `test_citation_args_only_when_report_cites` (no citation, code block, e-mail address or missing bib gives no pandoc arguments; old pandoc gets the filter) and `test_render_resolves_citations_from_kb_bib` (pandoc renders a citation of `hersbach2020era5` as Hersbach et al., and leaves it unresolved with `bibliography=None`).

**Number check (`python -m swanagent.numcheck REPORT --root DIR [--root DIR] [-v] [--strict] [--mutants]`).**
Reads the Appendix A source register, finds every number in a block that cites a tag, and looks
for it in that tag's files (text lines, JSON values, `.npz` arrays) within the rounding the
report prints. Table rows and short blocks that name one point (`PRATU_PORT`, `S022`) must match
on a line or JSON object that names the same point; a value found only in bulk arrays or at
another point is "weak". Units are rescaled only when the text hints them (%, cm, mm, kW,
million, 1:N), and S/W coordinates are negative. Integers below 10, years, dates, clause,
figure and table numbers are skipped. Results: found, weak, accepted (by a
`<!-- numcheck: ok N (sum) -->` comment in the block), NOT FOUND (fails), unverifiable (a cited
file is missing, or the tag is marked `<!-- numcheck: stale Sn (reason) -->` in the register).
It also fails when a tag's JSON lists guessed, defaulted or extrapolated items that no text
citing the tag mentions. `--mutants` nudges each found number by a few units in its last digit
and reports how many wrong values still pass (39% on the Pelabuhan Ratu report on 2026-12-12:
33% in tables, 46% in prose; a value from the same point's other row can still pass).
`tests/test_numcheck.py` (13 tests) and `tests/test_disclosure.py` (6 tests).

**Reference check (`python -m swanagent.refcheck lint|cited|doi|source|clauses`).** Process in
[Checking references, DOIs and clauses](guides/references.md); `lint` runs in CI through
`tests/test_refcheck.py` (8 tests).

**Reproducibility bundle (`swanagent export` / `src/swanagent/bundle.py`).** `tests/test_bundle.py` (5 tests) checks folder and `.zip` bundle creation, SHA-256 verification and tampering detection, large-data hash-only vs copy behaviour, figure sidecar & `standards_meta` aggregation, command extraction, and CLI `export` / `export --verify`.

## Limitations and open issues

- **Stale vs corrected run folders:** when a site has multiple iterations (e.g. a corrected output point or a water-level rerun), pulling from the wrong `design_hs.md` silently reports old numbers; always verify point coordinates and run dates in Section 13 (see [`sites/pelabuhanratu.md#port-point-correction`](sites/pelabuhanratu.md#port-point-correction)).
- **Edition and paywall status:** DNVGL-RP-C205 is verified only against the August 2017 edition (2019 and 2021 editions unchecked); ISO 19901-1:2015 and BS 6349-1-1:2013 have been superseded (2026 and 2025); paywalled normative text (ISO, IEC) and full Indonesian ministry PDFs remain `[unverified]` — confirm wording before formal regulatory sign-off.
- **Citations are optional:** `render_report.py` resolves pandoc citations against `docs/kb/references.bib`, but the Pelabuhan Ratu example and the template still write Section 12 references by hand. pandoc places the resolved list at the end of the document (after Section 13) unless the report holds a `::: {#refs}` div, for example inside Section 12.
- **Unimplemented metocean deliverables:** climate-change/SLR projections, directional/joint environmental contours, and cross-shore/armour stability are not computed by `swan-agent` and must be marked `Not assessed` in reports.
- **Heuristic layout defaults:** TOC depth, A4 margins, max figure height, and default `"unspecified"` datum are project conventions.

## Lessons from sites

- **Track point corrections and stale figures across iterations:** at Pelabuhan Ratu, `nearshore/design_hs.md` held an outdated port point while `water_levels/design_hs.md` held the corrected one, and updating a sediment coefficient later left one figure lagging behind its table ([`sites/pelabuhanratu.md#worked-example-report-and-caveats`](sites/pelabuhanratu.md#worked-example-report-and-caveats)).

## Decisions

- `2026-12-18 (Antigravity, RUN-04 / R01A-05 / R04-110-01 / R04-110-01B)`: `bundle.export_bundle` now skips unfinished atomic run-record temp files (`.run_record.json.*.tmp`) in `_iter_source_files` while packaging `run_record.json` with its exact SHA-256, and classifies the aggregate eligible selection across all sources before creating or modifying any destination — requiring at least one qualifying non-context manifest entry (so discovered/direct/nested `project-context.md` or `project_context.md`, explicit `project_context`, credentials, and `.run_record.json.*.tmp` alone never create or mutate any folder/ZIP and raise `ValueError("No eligible files to export after filtering")`, mapped to exit `2` on stderr in `cli.py` without traceback). Covered by `tests/test_bundle.py`.
- `2026-12-18 (Claude, RUN-01 PR 3)`: `.batch_done.json.*.tmp` (unfinished batch marker writes) is skipped the same way. Covered by `tests/test_batch_matrix.py::test_c24_*`.
- `2026-12-17 (Antigravity, RUN-04)`: extended `bundle.py` with `recovery_notes`, shared manifest validation (`SUPPORTED_BUNDLE_VERSIONS`, 64-hex SHA-256, non-empty file list, validated runnable `.swn` / request YAML / spec YAML entry point rejecting unrelated YAMLs and ambiguous multi-entry bundles), `restore_bundle` (`archive_ok` vs `ready_to_run`, `omitted_optional` for excluded figures, exact SHA-256 recovery across `--data-dir`s), `check_restored_inputs`, `launch_restored_bundle` (dispatches `.swn` decks via `pipeline.run_spec(swn=..., input_dir=...)` into a disjoint workdir with pre-flight `RestoredInputError` gate), and CLI `swanagent export --restore`. Covered by `tests/test_bundle.py` including a live SWAN restored-deck round-trip.
- `2026-12-17 (Antigravity, RUN-09)`: extended `standards_meta` with structured `provenance` (`provenance_entry`, `summarize_provenance`, canonical sources `user` / `provider` / `default` / `unknown`), machine-readable `datum_alignment` (`status`: `aligned` / `unresolved` / `not_applicable`, `conflicts`, `conversions`, `missing_components`; verified labels alone never resolve a vertical datum conflict without applied conversion evidence), and explicit provider-key vs local-file classification in `swan_run_meta` (without inferring upstream origin from filename substrings). Omitted datums stay `"unspecified"` (`source: "unknown"`), and `numcheck` flags reports citing `unknown` provenance without disclosure. Covered by `tests/test_provenance.py`.
- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- 2026-12-22 (Claude): the bundle `manifest.json` also stores `sources` and `original_path` with the home folder as `~`. Copied run files (`outcome.json`, `report.txt`) keep their exact bytes, since their SHA-256 is the evidence, so they can still name it: `swanagent export` lists how many do (`home_paths`). Paths outside the home folder are kept as they are.
- 2026-12-15 (Claude, review of PR 78): bundles never copy `.cdsapirc`, `.env`, `.netrc` or `credentials.json`; Python and SWAN paths are stored with the home folder as `~`; the git commit is the swan-agent checkout's, not the working folder's; the aggregated `standards_meta` is built with `standards_meta()`.
- 2026-12-09 (Claude): Added `swan-site-report` skill, `scripts/render_report.py` (pandoc + headless browser PDF), and the Pelabuhan Ratu worked example (`docs/examples/pelabuhanratu/`).
- 2026-12-11 (Antigravity): Standardized the mandatory 13-section structure (`docs/report_template.md`), `"Not assessed"` policy, `standards_meta` helper (`src/swanagent/standards.py`), `--check`/`--strict`/`--fill-missing`/`--scaffold` flags, and `tests/test_report.py`.
- 2026-12-11 (Claude): Verified DNVGL-RP-C205 (August 2017) and BS 6349-1-1:2013 against full texts supplied by Faris; cited DNV as the 2017 edition (2019/2021 unchecked) and separated whole-section vs partial `Not assessed` in `render_report.py --check`.
- 2026-12-12 (Claude): `render_report.py` passes `docs/kb/references.bib` to pandoc citeproc when a report holds pandoc citations (KB review structure fix); reports without citations are unchanged.

- 2026-12-12 (Claude): Added `swanagent.numcheck` (every tagged number against its cited files, plus the guesses/defaults/extrapolation disclosure check) and `swanagent.refcheck` (DOI metadata, reference-list, title-page and clause evidence in `references.bib`). Ran both on the Pelabuhan Ratu example: fixed wrong or unsupported numbers and tags, marked the unarchived `K = 2.27` longshore run (S14) stale, and found that EurOtop (2018) has no table numbered 3.4 (people limits are in its Table 3.3). `standards_meta` gained `defaulted_inputs` and `extrapolated`.

## References

- [@bs6349_1_1_2013]
- [@dnvrpc205_2017]
- [@eurotop2018]
- [@iects62600_101_2015]
- [@iso19901_1_2015]
- [@pu_permen09_2010]
- [@pupr_se11_2021]
- [@sni7646_2010]
- [@sni7963_2014]
- [@sni7988_2014]
- [@usace2002cem]
