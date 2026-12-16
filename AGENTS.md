# AGENTS.md

Guide for coding agents (Antigravity, Codex, Claude Code, Cursor and others) working in this
repository. Read these first:

1. [README.md](README.md): what the package does and where the docs are;
   [docs/install.md](docs/install.md) (setup, SWAN itself), [docs/usage.md](docs/usage.md)
   (every command, the request format) and [docs/ai-assistants.md](docs/ai-assistants.md).
2. [docs/kb/README.md](docs/kb/README.md): per-workflow knowledge base (one page per workflow,
   single verified bibliography in `docs/kb/references.bib`, site pages under `docs/kb/sites/`).
3. [docs/cheatsheet.md](docs/cheatsheet.md): every workflow with an example ask, the command,
   inputs, outputs and where it runs.
4. [docs/notes.md](docs/notes.md): project-wide decisions, cross-cutting open work, and the
   Claude/Antigravity handoff log.
5. [.agents/skills/](.agents/skills/): the assistant skills (`swan-wave-model`,
   `swan-design-waves`, `swan-validate`, `swan-wave-energy`, `swan-coastal-impact`, `swan-operations`,
   `swan-site-report`): how to turn a plain-language ask into a run and report it. Antigravity
   loads them from here; other assistants get copies with `scripts/install_skills.py` (see
   `docs/ai-assistants.md`).

Supporting docs: `docs/report_template.md`, `docs/high-resolution-checklist.md`,
`docs/site-runs.md`, and `docs/methods.md` (stub index redirecting to `docs/kb/`).

## Project context from the user

Before a run for a real site, ask for the user's project context (purpose, site and key
points, project stage and structures, standards and criteria, data they have) if they have
not given it: point them to `docs/kb/guides/project-context-template.md`, or read their filled
`project-context.md` if they name one. Ask once, then carry on with what you have. Every
item they could not give is a guess or default and must be disclosed as such
(`docs/kb/guides/project-context.md` lists, per workflow, the reliable inputs and the code's
fallbacks).

## Working rules

- Layout: `src/swanagent` (pipeline, CLI, providers, plots, fetch, extremes),
  `src/swangen` (.swn writer), `src/swan_runner` (runs SWAN, parses output),
  `src/swancheck` (checks runs), `examples/`, `scripts/`, `tests/`.
- Setup: `python scripts/setup.py` (pip install with extras, then `python -m swanagent
  setup`: installs SWAN if missing, runs a test case and a benchmark, checks the CDS key).
  `python -m swanagent doctor` re-checks SWAN later.
- Tests: `pytest -q`. SWAN runs and test-bench tests skip themselves without a SWAN
  executable or `SWAN_REPO`.
- Everything must run on the user's own machine (Windows, Linux, macOS): no hard-coded
  user paths, no cloud-only steps. GitHub Actions runs are optional.
- Never commit SWAN binaries or sources, test-case tarballs, downloaded data, run folders
  (`runs/` is gitignored) or keys (CDS keys live in `~/.cdsapirc` or `CDSAPI_KEY`).
- Directions are nautical, coming-from. Durations without a unit are minutes.
- **Knowledge base update rule:** Every PR that changes a method, default, coefficient,
  data source, SWAN workaround or output of a workflow updates that workflow's page in
  `docs/kb/` in the same PR, and bumps its `verified` line (checked in CI by
  `scripts/check_kb_touch.py`; add `KB-skip: <reason>` to the PR body for refactors, typos,
  or test-only changes). New workflow: copy `docs/kb/_template.md`, add it to
  `docs/kb/README.md`, own its modules in front matter, and update `docs/cheatsheet.md`,
  `docs/usage.md` (and the workflow table in `README.md`), and the skill in `.agents/skills/` that covers it. New citation: add it to
  `docs/kb/references.bib` with its `x-status` (`verified` or `unverified`).
- **Guesses, defaults and extrapolation:** every result says where it does not rest on
  measured or user-given data. Workflow JSONs build `standards_meta` with
  `swanagent.standards.standards_meta` (lists `guessed_inputs`, `defaulted_inputs`,
  `extrapolated`, always present); skills and reports carry each item next to the number it
  affects. Reports must pass `python -m swanagent.numcheck`; references are `verified` only
  with recorded evidence (`python -m swanagent.refcheck lint`). See
  `docs/kb/guides/conventions.md` and `docs/kb/guides/references.md`. Never invent a DOI,
  clause or number.
- Skills: `.agents/skills/<name>/SKILL.md` is the only copy. Do not add a second one (a
  `skill/` or `.claude/skills/` folder): install copies with `scripts/install_skills.py`
  (which also bundles each skill's `docs/kb/` pages into `<dest>/<skill>/kb/`).
  Keep them tool-neutral (tool-specific tips go in a short "Tool notes" list), cite repo
  files as plain paths such as `docs/kb/swan-runs.md` (relative links outside the skill folder
  break once copied), and keep each `SKILL.md` under 500 lines. `tests/test_skills.py` and
  `tests/test_kb.py` check this.
- **Cross-agent handoff (Claude + Antigravity):** whenever you improve skills, scripts, or
  workflows, record a brief dated note in `docs/notes.md` under *Skill & agent handoff log*
  so the other agent picks it up on its next session. `CLAUDE.md` imports this file for
  Claude Code.
