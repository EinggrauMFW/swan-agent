---
workflow: <workflow-id>                # = file stem (kebab-case)
title: <Workflow Title>
skills: [<skill-name>]                 # skills in .agents/skills/ that must read this page
modules: [<src/...>]                   # owned Python modules under src/
scripts: [<scripts/...>]               # owned scripts under scripts/
tests: [<tests/...>]                   # test files covering this workflow
related: [<other-workflow-id>]         # other pages in docs/kb/
verified: YYYY-MM-DD <short-commit>    # date + commit last checked against the code
---

# <Workflow Title>

One paragraph: what the workflow answers, and when not to use it.

## Scope

Questions it answers (as a user would ask them), questions it does not, and which other pages to use instead.

## Inputs and outputs

Request keys or CLI arguments that matter, output files, and JSON fields (including `standards_meta` where written). Link `.agents/skills/swan-wave-model/references/request-schema.md` or `docs/cheatsheet.md` instead of restating the full schema.

## Method

Steps and equations in LaTeX (`$...$`), as the code implements them, with citations `[@key]`. Where the code departs from the paper, state how and why.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Example parameter | 1.0 | `swanagent.module.CONST` | `key` | published |

(`Code` is a dotted Python path or `-`. `Source` is a citation key, `SWAN 41.51 default`, or `this project`. `Status` is one of `published`, `swan-default`, `fitted`, `heuristic`, `guess`. Every `heuristic` and `guess` row also appears under Limitations.)

## Data sources and access

Host, dataset id, auth (anonymous, CDS key), request limits, measured speeds with date and network, and fallbacks. Write `None known.` if not applicable.

## SWAN quirks and workarounds

One bullet per quirk: symptom, cause, what the code does, and the test that guards it. Write `None known.` if none.

## Checks and validation

What verifies the workflow (tests, benchmarks, analytic cases, measured data) and the latest result with date.

## Limitations and open issues

Heuristics, guessed inputs, untested paths, unimplemented features, and known bugs.

## Lessons from sites

General lessons, each linking `sites/<site>.md#anchor`. Write `None known.` if none yet.

## Decisions

Dated decisions with who decided, e.g. `YYYY-MM-DD (Name): decision and rationale.`

## References

- [@key]
