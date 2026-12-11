# Spec: per-workflow knowledge base (`docs/kb/`)

Status: **proposed** (2026-12-11). Written against `main` at `a468306` (after PR 45).
Owner: Faris. Intended builder: any coding agent (Antigravity orchestrator, Claude Code).
This file is a self-contained brief: an agent should not need the project chat or Claude's
project memory to build it. Section 11 carries the facts that so far exist only in that memory.

---

## 1. Why

Facts about each workflow are spread over `docs/methods.md` (48 KB), `docs/notes.md` (45 KB),
five topic docs, `docs/report_template.md`, the skills and Claude's private project memory.
Agents (Claude and Antigravity) re-derive them, and copies drift: the Kamphuis coefficient
was 2.33 in code and 2.27 in the paper, and old citations (Komen/LTA as the 41.51 defaults, a
wrong Ng 2000 DOI) survived in several places at once.

The knowledge base (KB) gives every workflow **one page** holding what an agent must know
before it runs or changes that workflow, with **one bibliography**, and a test that fails when
the pages, the bibliography and the code disagree.

Goals:

1. One page per workflow, same section layout on every page.
2. Each fact lives in one place. Pages replace the overlapping parts of `methods.md`,
   `notes.md` and the topic docs; they do not copy them.
3. Each skill points at its pages and ships them when installed outside the repo.
4. Code constants quoted in a page are checked against the code by a test.
5. Every PR that changes a method updates its page (CI-enforced).

Non-goals: no new research, no new methods, no change to numerical results. Where a page
finds the code and the literature disagree, it records an open issue; fixing the code is a
separate PR.

---

## 2. Layout

```
docs/kb/
  README.md               index: workflow -> page -> skills -> modules; how to read and cite
  _template.md            the page template (section 4), copied for new workflows
  references.bib          the single verified bibliography (section 5)
  stale.yaml              known-wrong values and citations the test must not find (section 7)
  setup.md
  swan-runs.md
  forcing.md
  water-levels.md
  vegetation-mud-ice.md
  coastal-structures.md
  validation.md
  design-waves.md
  wave-energy.md
  coastal-impact.md
  site-report.md
  sites/
    pelabuhanratu.md
    demak.md
docs/specs/
  knowledge-base.md       this file
```

File names are the workflow ids used everywhere else (front matter, skills, tests).

### 2.1 Workflow pages and what they own

Every module under `src/` and every script under `scripts/` is owned by exactly one page
(`tests/test_kb.py` checks this, section 7). `cli.py`, `__init__.py`, `__main__.py` and
`scripts/install_skills.py` are exempt.

| Page | Covers | Modules | Scripts | Tests | Skills |
|---|---|---|---|---|---|
| `setup` | install, finding SWAN, Windows DLLs, doctor, CDS key, conda-forge, build from source | `swanagent/setup.py`, `doctor.py`, `paths.py` | `setup.py`, `build_swan.sh` | `test_setup.py`, `test_local.py` | swan-wave-model |
| `swan-runs` | request -> spec -> `.swn` -> run -> check -> summary; physics presets, spectral/computational grids, nesting (regular, rotated, curvilinear), spherical, nonstationary, INITIAL/HOTSTART, numerics, batch, plots | `swanagent/request.py`, `pipeline.py`, `batch.py`, `summary.py`, `plots.py`; `swangen/*`; `swan_runner/*`; `swancheck/checks.py`, `parsers.py` | none | `test_swanagent.py`, `test_swangen*.py`, `test_nonstat_nesting.py`, `test_plots.py`, `test_swn_inputs_folder.py`, `test_request_currents.py` | swan-wave-model |
| `forcing` | bathymetry (GMRT, GEBCO, ESRI, files), parametric and ERA5 TPAR boundaries, ERA5 2D spectra, WW3 spectra, wind, currents, OSM/Overture land, breakwater and land-cover fetches | `swanagent/providers.py`, `fetch.py`, `era5spec.py` | `compare_spectra.py` | `test_era5spec.py`, `test_gebco_ww3.py` | swan-wave-model |
| `water-levels` | STOFS-2D-Global, GTSM reanalysis, harmonic fit, water level in requests, tide and surge in design storms | `swanagent/tide.py`, `waterlevel.py`, `gtsm.py` | `compare_tide.py` | `test_water_level.py`, `test_waterlevel.py`, `test_gtsm.py` | swan-wave-model, swan-design-waves, swan-coastal-impact |
| `vegetation-mud-ice` | `VEGETATION`, `MUD` (Ng 2000), `ICE`; zone fields, mud depth cap, land-cover input | (request/provider code paths; name the functions in the page) | none | `test_request_veg_mud_ice.py`, `test_swangen_veg_mud_ice.py`, `test_mud_nonstat.py`, `test_second_site.py` | swan-wave-model |
| `coastal-structures` | obstacles (constant, Goda, d'Angremond, TRANS1D/2D), diffraction, wave setup, harbour bathymetry edits | `swanagent/bathyedit.py`; `swancheck/coastal.py` | `validate_coastal.py`, `compare_obstacles.py` | `test_coastal.py`, `test_obstacles_trans.py`, `test_bathyedit.py` | swan-wave-model, swan-validate |
| `validation` | satellite altimetry, SWAN test bench, reference/analytic checks, A/B comparisons | `swanagent/validate.py`, `bench.py`; `swancheck/cases.py`, `spectra.py`, `swancheck/cli.py` | `verify_refrac.py` | `test_validate.py`, `test_swancheck.py` | swan-validate |
| `design-waves` | ERA5 long record, GEV/GPD, bootstrap, storm selection, offshore-to-nearshore transfer | `swanagent/extremes.py`, `transfer.py` | `design_waves.py` | `test_extremes.py` | swan-design-waves |
| `wave-energy` | wave power, statistics, occurrence tables, sea-state selection, power maps, device yield hook | `swanagent/energy.py` | `wave_energy.py` | `test_energy.py` | swan-wave-energy |
| `coastal-impact` | shore stations, longshore transport (CERC, Kamphuis), shoreline change, EurOtop overtopping, Stockdon run-up | `swanagent/sediment.py`, `overtopping.py` | `coastal_impact.py` | `test_coastal_impact.py` | swan-coastal-impact |
| `site-report` | 13-section report, `standards_meta`, renderer, "Not assessed" rule | `swanagent/standards.py` | `render_report.py` | `test_report.py` | swan-site-report |

The builder checks this table against the code once more before writing (modules added after
`a468306` go to the page that fits; if none fits, add a page with the template). The table
then lives in `docs/kb/README.md`, not here.

### 2.2 Site pages

`docs/kb/sites/<site>.md` holds facts about one place: domain and grids, data choices,
points and their coordinates, results with dates and caveats, guessed inputs, and what went
wrong there. Workflow pages link to site pages under "Lessons from sites" and keep only the
general lesson ("stations closer than two cells to the GMRT shoreline return exception
values"), not the site numbers.

Site page front matter: `site`, `region`, `bbox` (lon/lat), `examples` (request YAMLs in
`examples/`), `periods` (events modelled), `workflows` (pages it has results for).

---

## 3. What moves and what stays

Rule: content moves, it is not copied. After the move the source keeps a one-line pointer
or nothing. The builder uses `git mv` where a whole file becomes a page, so history follows.

| Source | Goes to | Source afterwards |
|---|---|---|
| `docs/methods.md` sections 1-8 | Method and Parameters sections of the matching page (1 -> swan-runs and vegetation-mud-ice, 1.3 nesting -> swan-runs, 2 -> forcing, 3 -> water-levels, 4 + 9 -> validation, 5 -> design-waves, 6 -> coastal-structures, 7 -> wave-energy, 8 -> coastal-impact) | **Stub index**, under 80 lines: purpose, conventions (nautical coming-from, datum, g, rho), and a table old section number -> page anchor. It stays because the example report and earlier outputs cite `docs/methods.md`. |
| `docs/methods.md` section 10 (corrections) | Decisions section of swan-runs (Westhuysen/DCTA defaults), vegetation-mud-ice (Ng only), coastal-impact (Kamphuis 2.27) | removed |
| `docs/methods.md` section 11 (not implemented) | Limitations section of each page | removed |
| `docs/methods.md` section 12 (references) | `docs/kb/references.bib` | removed |
| `docs/notes.md` section 1 (decisions) | Workflow-specific rows -> page Decisions. Project-wide rows (agent via assistant, one skills folder, local-first, public repo/licence, CDS keys never stored) stay. | kept, shorter |
| `docs/notes.md` section 2 (SWAN quirks) | Quirks section of the page whose code works around each quirk | one pointer line |
| `docs/notes.md` section 3 (data sources) | Data sources section of forcing, water-levels, validation, vegetation-mud-ice, coastal-structures | one pointer line |
| `docs/notes.md` section 4 (Pelabuhan Ratu) | `sites/pelabuhanratu.md` | one pointer line |
| `docs/notes.md` section 5 (open work) | Limitations section of each page; cross-cutting items stay | kept, shorter |
| `docs/notes.md` section 6 (handoff log) | stays | kept |
| `docs/design-waves.md` | `git mv` -> `docs/kb/design-waves.md`, restructured to the template; its "Tide and storm surge in the design storms" method part -> water-levels, Pelabuhan Ratu results -> site page | gone |
| `docs/wave-energy.md` | `git mv` -> `docs/kb/wave-energy.md` | gone |
| `docs/coastal-impact.md` | `git mv` -> `docs/kb/coastal-impact.md`; Pelabuhan Ratu part -> site page | gone |
| `docs/validation.md`, `docs/benchmarks.md` | `git mv validation.md` -> `docs/kb/validation.md`; benchmarks.md merged into it (bench result and the 2026-12-08 decision) | gone |
| `docs/coastal.md` | `git mv` -> `docs/kb/coastal-structures.md`; PPN and PLTU sections -> site page | gone |
| `docs/report_template.md` | **stays** (it is the report specification and the standards/clause matrix). `site-report.md` links to it and holds only the workflow knowledge: renderer behaviour, `standards_meta`, which outputs feed which section, known traps (old vs corrected port point files). Standards get bibliography entries; clause-level verification stays in the template's matrix. | kept; its `docs/methods.md` pointers change to `docs/kb/` |
| `docs/cheatsheet.md`, `README.md` | stay (how to run). Replace links to moved docs. | kept |
| `docs/high-resolution-checklist.md`, `docs/site-runs.md` | stay. Link from `swan-runs` and `setup`. | kept |
| `AGENTS.md`, `CLAUDE.md` | stay; add the KB to "Read these first" and the update rule (section 8) | kept |
| Claude project memory | facts listed in section 11 go to the named pages | n/a |

Every inbound link to a moved file is updated (grep `docs/design-waves.md`, `docs/coastal.md`,
`docs/validation.md`, `docs/benchmarks.md`, `docs/wave-energy.md`, `docs/coastal-impact.md`,
`docs/methods.md` across `*.md`, `*.py`, `*.yaml`, `.agents/`). Exception: the example report
in `docs/examples/` keeps its `docs/methods.md` reference (the stub resolves it).

---

## 4. Page template (`docs/kb/_template.md`)

Every workflow page has YAML front matter and these level-2 headings, **in this order, with
these exact titles**. A section with nothing to say says `None known.` and stays.

```markdown
---
workflow: design-waves                 # = file name
title: Design waves (return periods)
skills: [swan-design-waves]            # skills that must read this page
modules: [src/swanagent/extremes.py, src/swanagent/transfer.py]
scripts: [scripts/design_waves.py]
tests: [tests/test_extremes.py]
related: [water-levels, swan-runs]     # other pages
verified: 2026-12-11 a468306           # date + commit the page was last checked against the code
---

# Design waves (return periods)

One paragraph: what the workflow answers, and when not to use it.

## Scope
## Inputs and outputs
## Method
## Parameters and defaults
## Data sources and access
## SWAN quirks and workarounds
## Checks and validation
## Limitations and open issues
## Lessons from sites
## Decisions
## References
```

What each section holds:

- **Scope.** Questions it answers (as a user would ask them), questions it does not, other
  pages to use instead.
- **Inputs and outputs.** Request keys or CLI arguments that matter, output files and JSON
  fields (including `standards_meta` where written). Do not restate the full request schema:
  link `.agents/skills/swan-wave-model/references/request-schema.md` or the cheatsheet.
- **Method.** Steps and equations in LaTeX (`$...$`), as the code implements them, with
  citations `[@key]`. Where the code departs from the paper, say how and why.
- **Parameters and defaults.** One table, columns exactly:
  `| Parameter | Value | Code | Source | Status |`.
  `Code` is a dotted Python path to the constant (`swanagent.sediment.K_KAMPHUIS`,
  `swanagent.sediment.GUESS["beach_slope"]`) or `-` when the value is not a constant (SWAN
  default, CLI default). `Source` is a citation key or "SWAN 41.51 default" or "this
  project". `Status` is one of `published`, `swan-default`, `fitted`, `heuristic`, `guess`.
  Every `heuristic` and `guess` row also appears under Limitations.
- **Data sources and access.** Host, dataset id, auth (anonymous, CDS key), request limits,
  measured speeds with date and network ("~5 min per day from Indonesia, Dec 2026"), and
  fallbacks.
- **SWAN quirks and workarounds.** One bullet per quirk: symptom, cause, what the code does,
  the test that guards it.
- **Checks and validation.** What verifies the workflow (tests, benchmarks, analytic cases,
  measured data) and the latest result with date.
- **Limitations and open issues.** Heuristics, guessed inputs, untested paths, not
  implemented features, known bugs.
- **Lessons from sites.** General lessons, each linking `sites/<site>.md#anchor`.
- **Decisions.** Dated, with who decided: `2026-12-08 (Faris): field cases judged on buoys`.
- **References.** The list of keys cited on the page, one per line as `- [@key]`. The test
  checks that it equals the set of keys cited in the body.

Size: each page under 24 KB and 400 lines (same budget as a skill, so an agent can load it
whole). If a page grows past that, split a sub-page `docs/kb/<workflow>-<topic>.md` with the
same template and list it in `related`.

---

## 5. Bibliography (`docs/kb/references.bib`)

- BibTeX, one entry per work, keys `lastnameYEARword` in lower case ASCII
  (`kamphuis1991alongshore`, `vanderwesthuysen2007nonlinear`, `eurotop2018`,
  `iects62600_101_2024`).
- Seed it from `docs/methods.md` section 12 (53 entries), the references in the topic docs,
  `docs/report_template.md` (standards), `docs/high-resolution-checklist.md` and the skills'
  `references/` files. Merge duplicates.
- Every entry carries three extra fields:
  - `x-status = {verified}` (the ✓ case: authors, year, venue, volume, pages and DOI checked
    against a publisher page, library index, the SWAN 41.51 manual's reference list, or a
    full text) or `{unverified}` (the ○ case).
  - `x-checked = {2026-12-11}` and `x-checked-against = {publisher page | doi.org | SWAN
    41.51 technical manual | full text supplied by Faris | public table of contents}`.
  - `unverified` entries add `x-note = {what is missing, e.g. DOI not resolved here}`.
- Standards use `@techreport` or `@manual` with `edition` and, when superseded, `x-note`
  naming the newer edition (ISO 19901-1:2015 -> 2026; BS 6349-1-1:2013 -> 2025). Clause-level
  status stays in `docs/report_template.md`.
- Carry the ✓/○ marks over from `methods.md` as they are. Do not upgrade ○ to ✓ without
  checking; do not invent DOIs. A builder that can resolve DOIs may verify ○ entries and
  record how.
- Pages cite with pandoc syntax `[@key]` or `[@key, ch. 3]`, so `scripts/render_report.py`
  can later pass `--bibliography docs/kb/references.bib` (optional, not part of this spec).
- No entry without a citing page. Entries only the site report template cites count as cited.

---

## 6. Skills and installation

### 6.1 SKILL.md

Each skill in `.agents/skills/` gets a short block right after its first heading:

```markdown
**Knowledge base.** Before running or changing this workflow, read `docs/kb/design-waves.md`
and `docs/kb/water-levels.md` (installed copies: `kb/` next to this file). Take methods,
defaults, limits and references from there. If the code and the page disagree, the code is
right and the page needs a fix: say so to the user.
```

The pages named are those whose front matter `skills` lists the skill. Existing skill text
that duplicates a page (method summaries, data limits, quirks) is cut to one line plus the
pointer. Skills keep what is specific to talking to the user and running commands. Skills
still cite repo files as plain backticked paths, never `../` links (`tests/test_skills.py`).
`swan-site-report` points at `docs/kb/README.md` (all pages) and keeps
`docs/report_template.md`.

### 6.2 `scripts/install_skills.py`

Installed copies (Claude `~/.claude/skills/`, Antigravity global folder, zips) are outside the
repo and cannot read `docs/kb/`. So for each skill, `install` and `zip` also copy:

- every `docs/kb/*.md` page whose front matter `skills` lists that skill,
- the site pages those pages link to,
- `docs/kb/README.md` and `docs/kb/references.bib`,

into `<dest>/<skill>/kb/`, keeping `sites/` as a subfolder. `swan-site-report` gets all pages.
`list` shows the page count per skill. The repo never holds a `kb/` folder inside
`.agents/skills/` (single source). Re-running replaces the copies cleanly, as now. Read front
matter with `yaml.safe_load` (PyYAML is already a dependency).

---

## 7. Consistency test (`tests/test_kb.py`)

Runs in the normal `pytest -q`, offline, under 5 s. Checks:

1. **Pages exist.** Every page listed in the `docs/kb/README.md` index table exists, and every
   `docs/kb/*.md` page (other than README and `_template`) is in the index.
2. **Template.** Each workflow page has front matter with all keys of section 4, `workflow`
   equal to the file stem, and the 11 level-2 headings in order with exact titles. Site
   pages have their own keys (section 2.2).
3. **Paths.** Every path in `modules`, `scripts`, `tests` exists; every name in `skills`
   is a folder in `.agents/skills/`; every name in `related` is a page.
4. **Ownership.** Every `src/**/*.py` and `scripts/*` file belongs to exactly one page
   (exemptions in section 2.1). A new module without a page fails the test.
5. **Skills link.** Each skill's SKILL.md mentions `docs/kb/<page>.md` for every page that
   lists it, and no skill folder contains a `kb/` directory in the repo.
6. **Citations.** Every `[@key]` in `docs/kb/`, `docs/report_template.md` and
   `.agents/skills/**` exists in `references.bib`; each page's References list equals the keys
   its body cites; every bib entry is cited somewhere; every entry has `x-status` in
   {verified, unverified}, `x-checked`, and `x-note` when unverified. Parse the .bib with a
   small regex reader (no new dependency).
7. **Constants match code.** For each Parameters row with a dotted `Code` path and a plain
   numeric `Value`, import the module, resolve the attribute or dict item, and compare
   (relative tolerance 1e-9). Example: `swanagent.sediment.K_KAMPHUIS` must be 2.27.
8. **No stale values.** `docs/kb/stale.yaml` lists patterns that must not appear in
   `docs/**/*.md`, `.agents/skills/**`, `README.md`, `AGENTS.md` and `src/**/*.py`
   docstrings and comments, each with a reason and an `allow` list of files where it may
   appear (history, the handoff log, the example report that documents the old run).
   Seed entries:

   | pattern (regex) | reason | allow |
   |---|---|---|
   | `(?i)kamphuis[^\n]{0,80}\b2\.33\b` and `K_KAMPHUIS\s*=\s*2\.33` | Kamphuis (1991) coefficient is 2.27; 2.33 was a bug fixed 2026-12-11 | `docs/notes.md`, `docs/examples/**`, `docs/kb/coastal-impact.md` (Decisions only) |
   | `(?i)mil-homens[^\n]{0,60}kamphuis\|kamphuis[^\n]{0,60}mil-homens` | the code's formula is Kamphuis (1991), not Mil-Homens et al. (2013) | `docs/notes.md`, `docs/kb/coastal-impact.md` |
   | `S0378-3839\(00\)00007-7` | wrong DOI for Ng (2000); correct is `...00012-0` | none |
   | `(?i)default[^\n]{0,40}\bkomen\b` | SWAN 41.51 `GEN3` default is Westhuysen | `docs/notes.md`, `docs/kb/swan-runs.md` (Decisions only) |
   | `(?i)default[^\n]{0,40}\bLTA\b` | 41.51 default triads are DCTA | same as above |
   | `SNI 7963:2013` | correct is SNI 7963:2014 | none |
   | `106\.535\D` with `PRATU_PORT` on the same line | old, wrong port point (moved in PR 12) | `docs/kb/sites/pelabuhanratu.md`, `docs/notes.md` |

   Note: 2.27 is the correct Kamphuis value and must not be listed as stale.
9. **Sizes.** Each page < 24 KB and < 400 lines; `docs/methods.md` stub < 6 KB (stops it
   growing back into a second copy).
10. **No dangling links.** Relative Markdown links in `docs/**` resolve; no file references a
    moved doc path (section 3).

`tests/test_skills.py::test_install_and_zip` is extended: installed and zipped copies contain
`kb/` with the expected pages, byte-identical to `docs/kb/`.

---

## 8. Update rule

1. **Rule (AGENTS.md, Working rules):** "Every PR that changes a method, default, coefficient,
   data source, SWAN workaround or output of a workflow updates that workflow's page in
   `docs/kb/` in the same PR, and bumps its `verified` line. New workflow: copy
   `docs/kb/_template.md`, add it to the README index, own its modules in front matter. New
   citation: add it to `references.bib` with its status." Also replace the "update
   `docs/notes.md`" clause for workflow facts; the handoff log entry stays required.
2. **CI check:** `scripts/check_kb_touch.py BASE_REF` lists files changed since `BASE_REF`.
   For each changed file owned by a page (front matter `modules`/`scripts`), that page must
   also be changed, unless the PR body has a line `KB-skip: <reason>` (refactor, typo,
   test-only). Add a job step to `.github/workflows/tests.yml` that runs it on
   `pull_request` events with the base fetched by hand (the repo uses SHA-256 objects, so
   follow the existing manual fetch there) and `PR_BODY` from
   `github.event.pull_request.body` passed through an environment variable, never
   interpolated into the shell script. It is skipped on pushes to `main` and runs locally as
   `python scripts/check_kb_touch.py origin/main`.
3. **Reviews:** a reviewer (human or agent) checks the Parameters table and References of the
   touched page against the diff.

---

## 9. Build plan (for a parallel orchestrator)

Work on one integration branch `feature/kb`; each task is a commit series or a sub-branch
merged into it; one PR to `main` at the end. Tasks touch only the files listed, so the page
tasks run in parallel without conflicts.

| Task | Depends on | Files it may touch | Done when |
|---|---|---|---|
| **T0 Scaffold** | none | `docs/kb/README.md`, `_template.md`, `references.bib`, `stale.yaml`, `tests/test_kb.py` | README index lists the 11 pages and 2 sites (section 2.1 table, rechecked against `src/`); bib seeded per section 5 with ✓/○ carried over; test written; checks 1-4 and 6-10 are expected to fail until the pages land |
| **T1 Runs** | T0 | `docs/kb/setup.md`, `swan-runs.md`, `vegetation-mud-ice.md` | pages complete; bib entries appended in a `% --- T1 ---` block |
| **T2 Forcing + water** | T0 | `docs/kb/forcing.md`, `water-levels.md` | same |
| **T3 Validation + extremes** | T0 | `docs/kb/validation.md` (git mv from `docs/validation.md`, merge `benchmarks.md`), `design-waves.md` (git mv) | same |
| **T4 Coast** | T0 | `docs/kb/coastal-structures.md` (git mv from `docs/coastal.md`), `coastal-impact.md` (git mv) | same |
| **T5 Energy, report, sites** | T0 | `docs/kb/wave-energy.md` (git mv), `site-report.md`, `sites/pelabuhanratu.md`, `sites/demak.md` | same |
| **T6 Skills + install** | T0 | `.agents/skills/*/SKILL.md`, `scripts/install_skills.py`, `tests/test_skills.py` | section 6 done; test_skills passes |
| **T7 Slim sources + rule** | T1-T5 | `docs/methods.md`, `docs/notes.md`, `docs/report_template.md`, `README.md`, `AGENTS.md`, `CLAUDE.md`, `docs/cheatsheet.md`, `scripts/check_kb_touch.py`, `.github/workflows/tests.yml`, `.agents/skills/swan-site-report/references/*` | sections 3 and 8 done; all inbound links fixed; handoff log entry in `docs/notes.md` |
| **T8 Gate** | all | any, for fixes | `pytest -q` green; acceptance criteria (section 10) checked one by one |

Rules for page tasks T1-T5:

- Read the sources named in section 3 for the page, **and the code** of every module the page
  owns. The code wins: where a doc says something the code does not do, write what the code
  does and add an open issue.
- Write each fact once. If it belongs to another page, link it (`forcing.md#data-sources-and-access`).
- Keep dates, numbers and who decided. Write "guessed" for guessed inputs.
- Append new bib entries only in your own `% --- Tn ---` block; T8 sorts and de-duplicates.
- Put the section 11 facts for your pages in, unless the repo already has them.
- Do not change code. Report code/literature disagreements in the PR description.

---

## 10. Acceptance criteria

1. `docs/kb/` holds README, template, references.bib, stale.yaml, the 11 workflow pages and 2
   site pages, all in the template layout.
2. Every `src/` module and `scripts/` file is owned by exactly one page.
3. `docs/methods.md` is a stub (< 6 KB) pointing to KB anchors; topic docs listed in section
   3 are moved; `docs/notes.md` keeps only project-wide decisions, cross-cutting open work, a
   pointer to the KB and the handoff log.
4. No fact from `methods.md` or `notes.md` is lost: the T8 gate lists each heading of the old
   files (as at `a468306`) with where it went.
5. `references.bib` has every reference that was in `methods.md` with the same ✓/○ status,
   plus `x-checked` and notes.
6. Every skill's SKILL.md names its KB pages; `install_skills.py claude|antigravity|zip`
   ships them in `kb/`; installed copies match the repo byte for byte.
7. `tests/test_kb.py` passes, and fails when (spot-checked by T8, then reverted): a page is
   deleted; a heading is renamed; a citation key is removed from the bib;
   `K_KAMPHUIS` is set to 2.33 in code; "2.33" is written next to Kamphuis in a page;
   a new module is added under `src/swanagent/` without a page.
8. `scripts/check_kb_touch.py` fails for a diff that touches `src/swanagent/sediment.py`
   without `docs/kb/coastal-impact.md`, and passes with `KB-skip:` in the PR body.
9. AGENTS.md "Read these first" lists `docs/kb/README.md`, and its Working rules carry the
   update rule.
10. `pytest -q` is green on CI (Windows not needed; tests are offline).
11. A dated handoff-log entry in `docs/notes.md` describes the change.

---

## 11. Facts held only in Claude's project memory

Antigravity cannot read Claude's project memory. These facts were in it on 2026-12-11 and
were not found in the repo docs (checked by text search). Put each on the page named; skip
any the builder finds already stated.

**water-levels**
- GTSM reanalysis on the CDS: dataset `sis-water-level-change-timeseries-cmip6`, experiment
  `reanalysis`, version 3, 1950-2024, global files with no area cut. Hourly data took ~50 min
  per month in the CDS queue (unusable at scale); `daily_maximum` for 46 years took ~1 h.
  Hourly `tidal_elevation` did not come back in the zip (only total water level and surge).
- Only 8 GTSM stations in the Pelabuhan Ratu box; the port station is 13029 at 106.538E 7.017S.
- At the port, GTSM tide is ~17% larger and ~40 min later than STOFS `htp`.
- Working tide route for long periods: one year of STOFS `htp` at the site, then a utide
  harmonic fit (0.7 cm residual after dropping 17 broken days in May 2024).
- A regression water-level term in the transfer gave a spurious +9% / 0.5 m; use paired runs
  (`--msl-runs`).

**forcing**
- ERA5 2D spectra: after ~18 h of attempts (2026-12-08/09) no `era5-complete` spectra request
  ever completed on the CDS; Faris stopped the download. The path is verified only with
  synthetic spectra (Hs 0.2%, direction 0.1 deg against the same sea state through TPAR).

**swan-runs** (debugging)
- To find where SWAN makes a NaN: build SWAN with gfortran in debug mode and add a
  per-grid-point NaN check after `WINDP3` in `SWOMPU`. `-ffpe-trap=invalid` is useless
  because SWAN produces harmless NaNs in `FAC3WW` and `URSELL`.

**design-waves**
- The port tail is bounded (GEV shape xi ~ -0.25).
- The largest ERA5 storm, 2017-11-30 (5.19 m), falls in the period of tropical cyclones
  Cempaka and Dahlia.
- The ERA5 cell for extremes is 7.75S 106.25E; the wave-energy cell is 7.50S 106.25E. They
  differ on purpose; do not mix them in a report.

**site-report / sites/pelabuhanratu**
- For the corrected `PRATU_PORT`, use `water_levels/design_hs.md`; `nearshore/design_hs.md`
  `PRATU_PORT` is the old point.
- Largest SWAN storm at the corrected port point: 1.92 m (30 Nov 2017). Largest GTSM daily
  surge at station 13029: 15.5 cm (2007).
- Example report Figure 7 still comes from the K = 2.33 Kamphuis run; Table 10.1 is scaled by
  2.27/2.33. Re-run open.
- DNV-RP-C205 is cited as the 2017 edition (checked against the full text); the 2019 and 2021
  editions are not checked.

**sites/demak**
- Site and event were Claude's choice, marked as guesses: Sayung-Wedung coast
  (110.1-110.8E, 7.0-6.4S), 26 Jan - 1 Feb 2025 (largest ERA5 Hs 2023-25 off Demak: 2.03 m,
  29 Jan 21 UTC, wind ~11.6 m/s from WNW). Request `examples/demak_mangrove.yaml`; mangrove
  (nstems 20, height 1 m, diameter 0.05 m) and mud layer 0.3 m all guessed.
- Coarse 6-day run: OFFSHORE 2.09 m, 6.5 s, 295 deg (29 Jan 20 UTC; ERA5 2.0 m).
- Nest without mud: DEMAK_OFF 1.40 m 6.5 s, SAYUNG 0.67, TIMBULSLOKO 0.77, MORODEMAK 0.58,
  WEDUNG 0.56 m. Nest with mud (after the PR 37 fix, 6403 s run, no NaN): DEMAK_OFF 1.00 m
  6.4 s, SAYUNG 0.20, TIMBULSLOKO 0.24, MORODEMAK 0.21, WEDUNG 0.22 m (Tp < 2 s nearshore),
  60-70% lower than without mud. Peak 29 Jan 20-21 UTC. Nest edge vs coarse: 0.1% median.
- Only 142 of 1,961 mangrove nest cells are wet on GMRT, so vegetation has almost no effect
  there.
