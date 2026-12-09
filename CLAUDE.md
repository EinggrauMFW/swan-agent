# CLAUDE.md

@AGENTS.md

Claude Code reads this file; every other assistant reads `AGENTS.md`. Keep the rules in
`AGENTS.md` (one copy for all agents) and add only Claude-specific notes here.

- Before editing skills, workflows or pipeline behaviour, read the **Skill & agent handoff
  log** in `docs/notes.md` for recent changes made in Antigravity, and add a dated entry
  there for your own changes (see AGENTS.md).
- Skills live only in `.agents/skills/`. To use them in Claude Code, install copies with
  `python scripts/install_skills.py claude`; edit the `.agents/skills/` copy, never the
  installed one.
