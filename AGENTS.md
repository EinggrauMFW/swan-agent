# AGENTS.md

Guide for coding agents (Antigravity, Codex, Claude Code, Cursor and others) working in this
repository. Read these first:

1. [README.md](README.md): what the package does, install, the request format, every command.
2. [docs/cheatsheet.md](docs/cheatsheet.md): every workflow with an example ask, the command,
   inputs, outputs and where it runs.
3. [docs/notes.md](docs/notes.md): decisions already made, SWAN 41.51 quirks the code works
   around, data sources and their limits, Pelabuhan Ratu results and caveats, open work.
4. [.agents/skills/](.agents/skills/): the assistant skills (`swan-wave-model`,
   `swan-design-waves`, `swan-validate`): how to turn a plain-language ask into a run and
   report it. Antigravity loads them from here; other assistants get copies with
   `scripts/install_skills.py` (see the README).

Topic docs: `docs/benchmarks.md`, `docs/coastal.md`, `docs/validation.md`,
`docs/design-waves.md`, `docs/site-runs.md`. Methods and references for every workflow:
`docs/methods.md`.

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
- When you add a workflow, update `docs/cheatsheet.md`, the README, `docs/notes.md` and the
  skill in `.agents/skills/` that covers it.
- Skills: `.agents/skills/<name>/SKILL.md` is the only copy. Do not add a second one (a
  `skill/` or `.claude/skills/` folder): install copies with `scripts/install_skills.py`.
  Keep them tool-neutral (tool-specific tips go in a short "Tool notes" list), cite repo
  files as plain paths such as `docs/notes.md` (relative links outside the skill folder break
  once copied), and keep each `SKILL.md` under 500 lines. `tests/test_skills.py` checks this.
- **Cross-agent handoff (Claude + Antigravity):** whenever you improve skills, scripts, or
  workflows, record a brief dated note in `docs/notes.md` under *Skill & agent handoff log*
  so the other agent picks it up on its next session. `CLAUDE.md` imports this file for
  Claude Code.
