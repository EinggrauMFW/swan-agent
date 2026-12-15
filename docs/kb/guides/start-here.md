# Start here: which knowledge base page to read

This page is the entry point to `docs/kb/`. Find your question in the table, read the page it
names, then run the command from [`docs/cheatsheet.md`](../../cheatsheet.md). The pages hold
methods, defaults, limits and references for code that exists today; the code wins when a page
disagrees with it (see [How to read and cite](../README.md#how-to-read-and-cite)).


Before a run for a real site, ask the user for their project context (purpose, site, project
stage, structures, standards, data they have) with the
[template](project-context-template.md); [project-context.md](project-context.md) says, per
workflow, which inputs make results reliable and what the code falls back to.

## What is where

| Folder or file | Holds | Read it when |
|---|---|---|
| `docs/kb/<workflow>.md` | One page per workflow: scope, inputs and outputs, method, parameter table checked against the code, data sources, SWAN quirks, checks, limitations, decisions, references | Before running or changing that workflow |
| `docs/kb/guides/` | General guidance not owned by one module: this page, [troubleshooting](troubleshooting.md), [datums and conventions](conventions.md), [weather windows per ocean](weather-windows-global.md), [project context and input quality](project-context.md) | When starting out, when a run fails, when mixing data sources |
| `docs/kb/sites/` | Worked examples at real sites (numbers, choices, lessons) | When you want an example of a workflow applied end to end; never as defaults for a new site |
| `docs/kb/references.bib` | The one bibliography, each entry `verified` or `unverified` | When citing a method |
| `docs/kb/stale.yaml` | Known-wrong values that tests must not find | When a number looks familiar but suspicious |
| `docs/cheatsheet.md` | Every workflow as ask, command, needs, gives, where it runs | When you know the workflow and want the command |
| `docs/specs/` | Designs for workflows not built yet | Before building a new workflow |
| `docs/notes.md` | Project decisions and the Claude/Antigravity handoff log | Before changing skills or pipeline behaviour |

## Which page for which question

| Question as a user asks it | Workflow page | Skill | Cheatsheet section |
|---|---|---|---|
| "Set up the SWAN agent on this computer" / "SWAN won't start" | [`setup`](../setup.md) | `swan-wave-model` | 14 |
| "Use these skills in Claude Science" / "the app can't find swan.exe or reach a host" | [Claude Science guide](claude-science.md) | `swan-wave-model` | 14 |
| "What are the waves on this beach / in this bay?" | [`swan-runs`](../swan-runs.md) | `swan-wave-model` | 1, 2 |
| "Run this storm week" / "give me 150 m detail near the harbour" | [`swan-runs`](../swan-runs.md) | `swan-wave-model` | 3, 4, 11 |
| "Use ERA5 (or WAVEWATCH III) spectra at the boundary" / "which bathymetry?" | [`forcing`](../forcing.md) | `swan-wave-model` | 2, 6 |
| "Add the tide" / "what is the storm still-water level?" | [`water-levels`](../water-levels.md) | `swan-wave-model`, `swan-design-waves` | 5 |
| "How much do the mangroves or the mud damp the waves?" | [`vegetation-mud-ice`](../vegetation-mud-ice.md) | `swan-wave-model` | 5 |
| "How calm is the basin behind the breakwater?" | [`coastal-structures`](../coastal-structures.md) | `swan-wave-model`, `swan-validate` | 7 |
| "How good is this run?" / "does the SWAN test bench still pass?" | [`validation`](../validation.md) | `swan-validate` | 9, 12 |
| "What is the 100-year wave at my port?" | [`design-waves`](../design-waves.md) | `swan-design-waves` | 10 |
| "How much wave power is there, and in which months?" | [`wave-energy`](../wave-energy.md) | `swan-wave-energy` | 16 |
| "Which way does the sand move?" / "is this breakwater overtopped?" / "how high is the run-up?" | [`coastal-impact`](../coastal-impact.md) | `swan-coastal-impact` | 17 |
| "Write a formal site report" | [`site-report`](../site-report.md) | `swan-site-report` | 15 |
| "How many workable days at Hs below x?" / "how long do I wait for a 24 h window?" | [`operations`](../operations.md), with the guide [weather windows per ocean](weather-windows-global.md) | `swan-operations` | 18 |
| "Run this `.swn` file I have" | [`swan-runs`](../swan-runs.md) | `swan-wave-model` | 13 |

Most studies chain workflows. A typical coastal study reads `setup`, then `forcing` and
`swan-runs` for the site grid, `water-levels` and `design-waves` for the design conditions,
`coastal-structures` or `coastal-impact` for the effect at the shore, `validation` for the
skill of the runs, and `site-report` to write it up. Each page's `related:` front matter lists
its neighbours.

## How skills use the knowledge base

- The skills in `.agents/skills/` turn a plain-language ask into commands. Each `SKILL.md`
  names the workflow pages to read before running (its "Knowledge base" paragraph), and each
  workflow page lists the skills that read it in its `skills:` front matter.
  `tests/test_kb.py` checks that every skill a page lists names that page.
- `python scripts/install_skills.py claude|antigravity|zip|claude-science|PATH` installs copies of the skills
  for other assistants. Installed copies cannot read the repository, so the installer bundles
  each skill's workflow pages, the site pages they link, `README.md`, `references.bib` and every
  page in `guides/` into `<skill>/kb/`. In an installed copy, read `kb/guides/start-here.md`
  first. `swan-site-report` gets every workflow page.
- Skills take methods, defaults, limits and references from the KB rather than restating
  them, so a change to a method changes one page. When a run fails, the skill should read
  [troubleshooting](troubleshooting.md) before changing inputs.
- Workflow pages stay general. Numbers from one site belong in `sites/<site>.md` as worked
  examples; a new site should not reuse them as defaults.

## Changing the knowledge base

- A PR that changes a workflow's method, default, coefficient, data source, SWAN workaround or
  output updates that workflow's page and its `verified:` line (enforced in CI by
  `scripts/check_kb_touch.py`; `KB-skip: <reason>` in the PR body for refactors and tests).
- A new workflow starts as a spec in `docs/specs/`, then code, then a page copied from
  [`_template.md`](../_template.md) and added to the table in [`README.md`](../README.md).
- `pytest tests/test_kb.py` checks templates, ownership, skill links, citations, code
  constants, stale values, sizes and links.
