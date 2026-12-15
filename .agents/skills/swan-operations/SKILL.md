---
name: swan-operations
description: >-
  Weather windows and operational downtime at any coastal or offshore site: workable
  hours per month, window and stoppage lengths, operability for an operation of a
  given length, and waiting time, offshore from ERA5 and at nearshore points through
  SWAN sea states. Use when the user asks how many days a vessel, dredger, barge or
  crew can work, about downtime, weather windows, workability, operability,
  persistence, waiting on weather, or the best months for marine works.
---

# SWAN Weather Windows and Downtime

**Knowledge base.** Before running or changing this workflow, read `docs/kb/operations.md`
and `docs/kb/guides/weather-windows-global.md` (installed copies: `kb/` next to this file).
Take methods, defaults, limits and references from there. If the code and the page
disagree, the code is right and the page needs a fix: say so to the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the engineering
question, the decision it supports, and any pass/fail limit — plus site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on, answer that decision directly
at the top of your summary, and disclose every missing item as guessed or defaulted.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Workable share, persistence, operability and waiting time by month with
`swanagent.operations` and `scripts/operations.py`. Everything runs on the user's own
computer. Requires a set-up machine (`python -m swanagent setup --check`); SWAN is needed
only for the nearshore step.

From outside the `swan-agent` clone, find `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## 1. Get the limits from the user (never invent them)

Ask, for each operation: the vessel or equipment, its limits (Hs, Tp or Te, wind,
direction sector if a headland or breakwater shelters part of the sea), how long the
operation takes, the contingency, and where the limits come from. The code refuses an
operation without limits or without `source`. If the user has no limits and wants a first
look, write clearly guessed limits with `source: "GUESSED example ..."` and say so in every
answer.

Use the guide to choose what to ask for: on swell coasts the period limit often decides; in
monsoon and enclosed seas low small-craft Hs limits decide, and a wind limit adds downtime only
when it is stricter than the Hs limit implies (check by running with and without it); in cyclone basins the longest stoppage and the
P90 wait matter more than the mean.

Write the operations file (format and keys in `docs/kb/operations.md`; examples
`examples/operations_pelabuhanratu.yaml`, `examples/operations_demak.yaml`).

## 2. Offshore (ERA5)

```bash
python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start Y0 --end Y1 --vars hs,tp,u10,v10 -o rec/
python scripts/operations.py offshore rec/ --lon LON --lat LAT --ops ops.yaml -o ops/
```

- Fetch only the variables the limits need: `hs` always, `tp` (or `te`) for a period
  limit, `dir` for a sector, `u10,v10` for wind. Hourly (the default `--every 1`): persistence
  needs hourly data.
- Each hourly variable costs about 10 to 20 minutes per year on a good link. Tell the user
  the time before a long fetch, and offer fewer years (10 to 20 years still gives the
  across-year spread). Split year ranges over 2 to 4 processes (same `-o`); more processes
  need more memory.
- An hourly Hs record from `swan-design-waves` can be reused; add the other variables as a
  second folder.

## 3. Nearshore (SWAN sea states)

Run the wave-energy states first (skill `swan-wave-energy`: `wave_energy.py offshore`
with a site template, `swanagent batch`, `wave_energy.py maps`). `maps` writes
`points/<NAME>/transfer.npz`, then:

```bash
python scripts/operations.py nearshore energy/results --record rec/ --ops ops.yaml -o ops_near/
```

`--record` maps an hourly offshore record (`hs`, `dir`, `tp` or `te`, plus `u10,v10` for
wind limits) onto the SWAN states. Without it the energy record is used (usually 3-hourly:
add `--allow-coarse`, and say that window lengths are approximate).

## 4. Report

- Lead with the monthly table (`<operation>/<point>/operations.md`): workable %, operability
  for TR %, downtime %, waits. Give the best and worst months and the across-year spread
  (P10 to P90), not one annual number.
- Always state the limits and their source, TR (and whether it defaulted to 2 x duration),
  the record years and the ERA5 cell, and whether the values are offshore or nearshore.
- Say what is not assessed: vessel motions and mooring, tidal access and under-keel
  clearance, forecast uncertainty.
- For a site report, put the results in Section 6 of the `swan-site-report` template
  ("Operational downtime") and keep `standards_meta` from `operations.json`.

## Fast path: a record the user already has

```python
from swanagent import operations as OP
op = OP.parse_operation({"name": "boat", "limits": {"hs_max": 1.5}, "duration_h": 6,
                         "contingency_h": 6, "source": "user's vessel spec"})
res = OP.analyse(time, {"hs": hs, "tp": tp}, op, label="BUOY")   # hourly numpy arrays
OP.write_outputs(res, "ops/boat/BUOY")
print(OP.to_markdown(res))
```

## Guesses, defaults and extrapolation

Say it whenever a number rests on something nobody measured. Rule in
`docs/kb/guides/conventions.md`.

- Read `standards_meta` in every result JSON: `guessed_inputs`, `defaulted_inputs` and
  `extrapolated`. Carry each item into the reply or report next to the number it affects
  ("GUESSED", "code default", "extrapolated from 47 years").
- Never present a code default as the user's input, and never fill a missing input with a guess
  without saying so. Ask for it first when it drives the answer.
- Return periods longer than about 3 times the record, and results outside a method's tested
  range, are extrapolations: name them as such.

## Tool notes

- **Claude:** look at `monthly_operability.png` and `waiting_time.png` with the Read tool
  before describing them.
- **Antigravity:** open images with `read_file`.
- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).
