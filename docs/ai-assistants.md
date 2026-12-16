# Use swan-agent from an AI assistant

[Back to the README](../README.md) · [Install](install.md)

Seven skills tell an assistant how to turn a plain-language ask ("what are the waves at the
harbour mouth for a 3 m swell from the south-west?") into a run and report the result with
its assumptions. They live in one place, `.agents/skills/`, in the open `SKILL.md` format
that Antigravity and Claude both read:

| Skill | Use it for |
|---|---|
| `.agents/skills/swan-wave-model/` | Run SWAN from a plain-language request, check the run, show figures, long batch runs, data downloads. |
| `.agents/skills/swan-design-waves/` | 1-, 10-, 50- and 100-year design wave heights offshore and nearshore (ERA5 record, GEV/GPD, SWAN storm transfer). |
| `.agents/skills/swan-wave-energy/` | Wave energy resource: wave power statistics, occurrence tables, monthly and seasonal means, exceedance, SWAN power maps. |
| `.agents/skills/swan-coastal-impact/` | Longshore sediment transport and shoreline change hotspots; run-up and overtopping of breakwaters, seawalls and beaches (EurOtop 2018, Stockdon). |
| `.agents/skills/swan-operations/` | Weather windows and downtime: workable hours, windows, operability and waiting time by month, offshore and nearshore, for limits the user gives. |
| `.agents/skills/swan-validate/` | Satellite altimetry validation, coastal-physics checks, SWAN test-bench benchmarks. |
| `.agents/skills/swan-site-report/` | Formal 13-section site report (Markdown, HTML, PDF) aligned with coastal/metocean standards (`docs/report_template.md`), every number traced `[Sn]` and unrun sections marked `Not assessed`. Example: `docs/examples/pelabuhanratu/`. |

- **Antigravity:** open this repository as the workspace; it finds `.agents/skills/` by
  itself. For every workspace on your machine: `python scripts/install_skills.py antigravity`
  (copies them to `~/.gemini/config/skills/`).
- **Claude Code:** `python scripts/install_skills.py claude` (copies them to
  `~/.claude/skills/`).
- **Claude (claude.ai or the desktop app):** `python scripts/install_skills.py zip -o dist/skills`
  writes one zip per skill; upload each under Settings > Capabilities > Skills.
- **Claude Science:** `python scripts/install_skills.py claude-science` writes the zips to
  `dist/claude-science/`; upload each under Settings > Skills > Add skill > Upload a skill
  (or use Import from GitHub). Then follow `docs/kb/guides/claude-science.md`: the app's
  sandbox needs its own Python environment, granted folders, network hosts and the CDS key.
- **Other tools:** `python scripts/install_skills.py PATH/TO/skills`.

Install the package from a clone first (see [Install](install.md)): the skills run `python -m swanagent`
and cite `docs/`, `examples/` and `scripts/` from the clone. Edit a skill only in
`.agents/skills/` and re-run the install command; `tests/test_skills.py` fails if a second
copy appears in the repo or a skill names a file that does not exist.
