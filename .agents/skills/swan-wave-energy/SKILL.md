---
name: swan-wave-energy
description: >-
  Assess the wave energy resource at a coastal site: wave power (kW/m) from a long
  ERA5 record and SWAN, Hs-Te / Hs-Tp occurrence and energy tables, monthly and
  seasonal means, exceedance curves, directional distribution, and mean power maps
  from SWAN sea-state runs. Use when the user asks about wave power, wave energy
  potential or resource, kW/m, scatter or occurrence tables, or where to put a
  wave energy converter.
---

# SWAN Wave Energy Resource

**Knowledge base.** Before running or changing this workflow, read `docs/kb/wave-energy.md`
(installed copies: `kb/` next to this file). Take methods, defaults, limits and references
from there. If the code and the page disagree, the code is right and the page needs a fix:
say so to the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the engineering
question, the decision it supports, and any pass/fail limit — plus site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on, answer that decision directly
at the top of your summary, and disclose every missing item as guessed or defaulted.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Offshore wave power statistics from ERA5 and nearshore power maps from SWAN, with
`swanagent.energy` and `scripts/wave_energy.py`. Everything runs on the user's own computer.

Requires a set-up machine (`python -m swanagent setup --check` without FAIL / MISSING;
otherwise follow setup in the `swan-wave-model` skill). No key is needed.

From outside the `swan-agent` clone, find `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## Fast path: statistics on a record the user already has

```python
from swanagent.energy import analyse, write_outputs, to_text
res = analyse(time, hs, te=te, direction=mwd, site="NAME")   # te = energy period Tm-1,0
write_outputs(res, "energy/offshore")                          # json, md tables, csv, figures
print(to_text(res))
```

Only Tp? Pass `tp=` instead of `te=`: Te = 0.9 Tp (JONSWAP, IEC TS 62600-101), and the
result says so in `te_source`. Buoy or model at a known depth: pass `depth=` (finite-depth
group velocity); otherwise deep water is assumed.

## Full workflow (offshore statistics + SWAN power maps)

Before a long fetch or batch, confirm with the user: the box, the ERA5 reference point,
the output points in the site template, and the run time.

### 1. ERA5 record with the energy period

```bash
python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 --every 3 --vars hs,te,tp,dir -o rec_energy/
```

- `te` is ERA5's mean wave period (mwp), which is Tm-1,0, the energy period.
- 3-hourly is enough for resource statistics and needs a third of the downloads. Split the
  years over 4 to 8 processes (one command per year range, same `-o`); finished years
  are skipped on rerun. Tell the user the time: on a fast link about 1 h for 47 years
  and 4 variables.
- An existing hourly Hs record (from `swan-design-waves`) can be reused: fetch only
  `--vars te,tp,dir` and give both folders to the next step.

### 2. Offshore statistics and SWAN sea states

```bash
python scripts/wave_energy.py offshore rec_energy/ [rec/] --lon LON --lat LAT --site "NAME" --template TEMPLATE.yaml -o energy/
```

Gives `energy/offshore/`: `energy.txt` (mean, median, P10/P90/P99, annual energy, CoV,
seasonal index, trend), `energy.md` (Hs-Te hours and MWh/m tables, Hs-Tp table),
`occurrence_hs_te.csv`, `energy.json`, and figures `occurrence_hs_te.png`,
`monthly_power.png`, `exceedance.png`, `power_rose.png`.

With `--template` (a site request with grid, bathymetry and output points; example
`examples/pelabuhanratu_energy.yaml`): one stationary request per representative sea state
(Hs x Te x direction bins holding 99 % of the energy, at most 80; `--coverage`,
`--max-states`), plus `requests.txt` and `report.sh`. The template's `time` and `wind` are
dropped (swell transfer, no local wind) unless `--wind`.

### 3. Run the states

```bash
python -m swanagent batch energy/requests.txt -o energy/out
```

In the background (see `docs/cheatsheet.md` section 11). Each stationary state on a
~110 x 90 grid takes 15 to 60 s; rerun the same command to resume.

### 4. Power maps and nearshore statistics

```bash
python scripts/wave_energy.py maps energy/ -o energy/results
```

Gives `energy_points.md` (mean power, ratio to offshore, seasonal means and annual energy
per output point), `points/<NAME>/` (the full statistics of the transferred series at each
point), `power_map_year_*.png`, `power_map_seasons_*.png`, `power_map_months_*.png` and the
maps as `power_maps_*.npz` (keys `year`, `DJF`..`SON`, `Jan`..`Dec`).

Read the notes below the table and the matching fields of `energy_maps.json`, and report them:
- `dry_points`: the point is dry on the SWAN grid in every state and has no results. Move it to
  deeper water or use a finer grid.
- `points.<NAME>.hours_without_waves`: a wet point that no waves reach in these hours (sheltered).
  They count as zero power and Hs, as in the maps; mean Te covers the other hours.
- `points.<NAME>.dropped_hours`: dry in some states only. Those hours are left out, so mean power,
  P / offshore and annual energy are too high as whole-year values: say so.

## Reporting

- Give mean power in kW/m with the record years and the ERA5 cell; give annual energy in
  MWh/m per year; quote the seasonal range (most and least energetic month), since a
  steady resource is worth more than a peaky one with the same mean.
- Say which power: omnidirectional (default, from Hs, Te and depth; IEC) or net flux
  (TRANSP magnitude; smaller by the directional spreading).
- Nearshore numbers come from stationary SWAN runs without local wind, scaled per sample:
  they miss wind growth inside the domain and tide. Say so.
- For a site report, populate Section 9 of the `swan-site-report` template and preserve
  `"standards_meta"` (`iec_class`, `datum`, `not_assessed`) from `energy.json` and
  `energy_maps.json`. The nearshore datum is the template's `datum` key (`unspecified` without it):
  name it in the template when you know it.

## Wave energy converter yield

For spectral yield, use `python scripts/wave_energy.py yield energy/results/points/P1 --capture-curve response.yaml --states-dir energy -o energy/device`.
Ask for measured or modelled capture widths or absorbed W/m², frequency units, device heading,
PTO efficiency, rating, operating limits and availability. Never invent a curve. Use SPEC2D
for directional response. Check bound warnings and the aligned JONSWAP bias. Explain that
the underlying SWAN forcing may already omit crossing seas. Report defaults and complete-year
count alongside P90 (lower estimate). Treat this as screening. Report missing months and bilateral heading assumptions.
SAM excludes dry hours. Set first-cell power to zero for calm hours and check matrix dimensions.

```bash
python scripts/wave_energy.py yield energy/results/points/<NAME>/energy.json --matrix device.yaml --availability 0.95 -o energy/yield
```

Writes `wec_yield.md` / `.json`: gross and net annual energy (MWh), mean power, capacity factor
and operating hours. The power matrix (YAML with `hs_centres`, `te_centres`, `power_kw`, or CSV)
must come from the user or a cited source; never invent one. The availability default is 1.0
(gross): say so when the user gives none.

In Python, `swanagent.energy.device_yield(table, power_matrix)` multiplies an occurrence table (hours per
year in Hs x Te bins) with a device power matrix (kW) on the same bins, or on its own bin
centres with `matrix_hs`/`matrix_te`. Use the occurrence table of a nearshore point
(`points/<NAME>/energy.json`, key `occurrence`) for a device placed there.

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

- **Claude:** look at `occurrence_hs_te.png` and the power maps with the Read tool before
  describing them.
- **Antigravity:** open images with `read_file`.
- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).
