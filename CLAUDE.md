# CLAUDE.md

@AGENTS.md

## Cross-agent handoff

This repository is maintained with both Claude and Antigravity. Before editing
skills, workflows, or pipeline behaviour, read [docs/notes.md](docs/notes.md)
(especially the **Skill & agent handoff log** section) to see recent changes
made by the other agent.

When you improve skills, scripts, or workflows:
1. Keep `.agents/skills/` (Antigravity) and `skill/swan-wave-model/SKILL.md`
   (Claude) aligned where changes apply to both.
2. Record a short dated entry in `docs/notes.md` under **Skill & agent handoff
   log** noting what changed, which files were touched, and any follow-ups.
3. Run `pytest -q` (which includes `tests/test_skills.py`) to verify frontmatter,
   links, and references.
