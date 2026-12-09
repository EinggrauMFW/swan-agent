# AGENTS.md

Guide for coding agents (Antigravity, Codex, Claude Code, Cursor and others) working in this
repository. Read these first:

1. [README.md](README.md): what the package does, install, the request format, every command.
2. [docs/cheatsheet.md](docs/cheatsheet.md): every workflow with an example ask, the command,
   inputs, outputs and where it runs.
3. [docs/notes.md](docs/notes.md): decisions already made, SWAN 41.51 quirks the code works
   around, data sources and their limits, Pelabuhan Ratu results and caveats, open work.
4. [skill/swan-wave-model/SKILL.md](skill/swan-wave-model/SKILL.md) (Claude) and
   [.agents/skills/](.agents/skills/) (`swan-wave-model`, `swan-design-waves`,
   `swan-validate` for Antigravity and `.agents/skills/`-compatible agents): how an
   assistant should turn a plain-language ask into a run and report it.

Topic docs: `docs/benchmarks.md`, `docs/coastal.md`, `docs/validation.md`,
`docs/design-waves.md`, `docs/site-runs.md`.

## Working rules

- Layout: `src/swanagent` (pipeline, CLI, providers, plots, fetch, extremes),
  `src/swangen` (.swn writer), `src/swan_runner` (runs SWAN, parses output),
  `src/swancheck` (checks runs), `examples/`, `scripts/`, `tests/`.
- Setup: `python -m pip install -e ".[plot,era5,tide,validate,extremes,test]"`, then
  `python -m swanagent doctor` to find SWAN.
- Tests: `pytest -q`. SWAN runs and test-bench tests skip themselves without a SWAN
  executable or `SWAN_REPO`.
- Everything must run on the user's own machine (Windows, Linux, macOS): no hard-coded
  user paths, no cloud-only steps. GitHub Actions runs are optional.
- Never commit SWAN binaries or sources, test-case tarballs, downloaded data, run folders
  (`runs/` is gitignored) or keys (CDS keys live in `~/.cdsapirc` or `CDSAPI_KEY`).
- Directions are nautical, coming-from. Durations without a unit are minutes.
- When you add a workflow, update `docs/cheatsheet.md`, the README and `docs/notes.md`.
- **Cross-agent handoff (Claude + Antigravity):** whenever you improve skills,
  scripts, or workflows, record a brief dated note in `docs/notes.md` under
  *Skill & agent handoff log* (what changed, files touched, and any sync needed
  between `.agents/skills/` and `skill/swan-wave-model/SKILL.md`) so the other
  agent picks it up on its next session. `CLAUDE.md` imports this file for
  Claude Code.
