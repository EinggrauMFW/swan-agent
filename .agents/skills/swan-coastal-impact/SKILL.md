---
name: swan-coastal-impact
description: >-
  Coastal impact from SWAN and ERA5: longshore sediment transport (CERC and Kamphuis) along
  shore stations with net and gross annual rates, drift divergence and shoreline erosion or
  accretion hotspots; wave run-up and overtopping of breakwaters, revetments and seawalls
  (EurOtop 2018) and beach run-up (Stockdon) for design waves and water levels; preliminary port
  design: breakwater armour rock, required crest level, wave agitation at berths. Use when the
  user asks about littoral drift, sediment budget, beach erosion, shoreline change, run-up,
  overtopping, crest level, armour or rock size, harbour or berth agitation, or whether a
  structure or beach floods.
---

# SWAN Coastal Impact

**Knowledge base.** Before running or changing this workflow, read `docs/kb/coastal-impact.md` for
transport and shoreline change, or `docs/kb/runup-overtopping.md` for run-up, overtopping
and coastal flooding. See also `docs/kb/water-levels.md` (installed copies: `kb/` next to
this file). Take methods,
defaults, limits and references from there. If the code and the page disagree, the code is
right and the page needs a fix: say so to the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the engineering
question, the decision it supports, and any pass/fail limit — plus site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on, answer that decision directly
at the top of your summary, and disclose every missing item as guessed or defaulted.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Longshore transport and shoreline change from a long wave record transferred to the coast
with SWAN, and run-up / overtopping for the design waves, with `swanagent.sediment`,
`swanagent.overtopping` and `scripts/coastal_impact.py`. Everything runs on the user's own
computer; no key is needed.

Requires a set-up machine (`python -m swanagent setup --check` without FAIL / MISSING;
otherwise follow setup in the `swan-wave-model` skill).

From outside the `swan-agent` clone, find `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## Ask before running

Site inputs decide the answer more than the model does. Ask the user for these, and use the
defaults only when they have nothing; every default is written to the outputs as GUESSED:

| Input | Used for | Default (guess) |
|---|---|---|
| Median grain size D50 | Kamphuis | 0.3 mm |
| Beach slope, breaker line to shoreline | Kamphuis | 1:20 |
| Berm height | shoreline change | +2 m |
| Which stretches are sandy (not rock, mangrove, seawall) | which stations count | all |
| Structure type, crest level, toe level, front slope, armour, crest width | overtopping | none: must be given or marked `estimated` |
| Beach foreshore slope, berm / dune toe and crest levels | beach run-up | none: same |

## A. Longshore transport and shoreline change

Before a long batch, confirm with the user: the stretch of coast (box or polyline), station
spacing, the grid that holds the stations, and the run time.

1. **Stations** on the coast, each an output point on the reference depth contour:

   ```bash
   python scripts/coastal_impact.py stations --template SITE_TEMPLATE.yaml --nest NEST --box LON0 LAT0 LON1 LAT1 --spacing 1000 --depth 10 -o coast/
   ```

   The template is a site request with grids and bathymetry (example
   `examples/pelabuhanratu_coast.yaml`: bay grid + 165 m harbour nest). The shoreline is
   the longest 0 m contour in the box (or `--coast FILE` with lon lat per line). Stations
   stay at least two cells of the grid from the shore (`--min-distance`), else SWAN returns
   exception values. Gives `coast/stations.json`, `stations.png` (look at it: every normal
   should point straight out to sea) and `coast/template.yaml`.

2. **Sea states**: the same ERA5 record and state selection as `swan-wave-energy`:

   ```bash
   python scripts/wave_energy.py offshore REC_HS/ REC_TE_TP_DIR/ --lon LON --lat LAT --site "NAME" --template coast/template.yaml -o coast/states
   python -m swanagent batch coast/states/requests.txt -o coast/states/out --jobs 2 --threads 2
   ```

   The record needs `hs`, `te` (or `tp`) and `dir` (`python -m swanagent.fetch era5-record
   ... --vars hs,te,tp,dir`, see `swan-wave-energy`). About 0.5-1 min per state with a
   165 m nest; 77 states at Pelabuhan Ratu took about 45 min on 4 cores. Rerun the batch
   to resume.

3. **Transport and shoreline change**:

   ```bash
   python scripts/coastal_impact.py longshore coast/states --stations coast/stations.json --d50 0.3 --slope 0.05 -o coast/longshore
   ```

   `--only S010,S011,...` keeps the sandy stations; `--formula cerc` bases the shoreline
   rates on CERC (default Kamphuis); `--threshold` sets the hotspot rate (m/yr).
   Gives `longshore.md` (per station: coast bearing, mean Hs, closure depth, CERC and
   Kamphuis net / gross / each side, year-to-year spread; hotspots), `longshore.json`
   (with monthly and yearly series), `longshore_profile.png`, `longshore_map.png`,
   `longshore_monthly.png`.

## B. Run-up and overtopping

Write a structures file (copy `examples/pelabuhanratu_structures.yaml`): water levels
(for example MHWS and the 100-yr still water level from `swan-design-waves` /
`water_levels.md`), then per structure `type` (`rubble_mound`, `slope` for dikes and
revetments, `vertical` with optional `foreshore`, `mound_crest`/`mound_depth`, `batter`,
or `beach`), geometry, `estimated: [...]`, optional `foreshore_slope` (default `0.02` for
Goda 2000 toe breaking, or `toe_method: swan` / `at_toe: true` for direct SWAN toe waves),
tolerable `limits` (keys in `swanagent.overtopping.LIMITS`, e.g. `breakwater_no_damage`,
`people`, `small_boats`), and `waves`: return-period Hs at the nearest design point with Tp,
direction and point depth, or `design_json: PATH, point: NAME` to read them from
`design.json` of `scripts/design_waves.py`.

```bash
python scripts/coastal_impact.py overtopping structures.yaml -o coast/overtopping
```

Gives `overtopping.md` / `.json` (per return period and water level: toe Hm0, freeboard,
Ru2% for slopes/rubble mounds and `-` for vertical walls, mean and design-approach
overtopping, limit checks with `required_crest_m`; crest sensitivity; beach R2, total water
level and Sallenger regime) and figures `overtopping_<name>.png`, `runup_<name>.png`. Pass
`--legacy` to reproduce the earlier `0.55*h` toe cap, `1.8*Hm0` vertical run-up proxy, and
Eq. 7.1-only vertical overtopping.

## Onshore interface: toe table, TWL screening, joint Hs–SWL, and SLR scenarios

- **Structure-toe design table:**
  `python scripts/coastal_impact.py toe runs/results/design.json --point <NAME> --water-levels runs/results/water_levels.json --toe-depth <D> -o coast/toe`
- **Total water level (TWL) flooding screening & joint Hs–SWL:**
  `python scripts/coastal_impact.py twl series.csv --beach-slope <B> --dune-toe <DT> --crest <C> --slr 0,0.3,0.5,1.0 --hs-depth <H> --joint -o coast/twl`
  (writes `twl_screening.json` and `twl_timeseries.png`).
- **Sea-level rise (SLR) scenarios** (always ask the user for SLR offsets; never invent IPCC projections silently):
  `python scripts/coastal_impact.py slr --slr 0,0.3,0.5,1.0 --hs <H> --tp <T> --swl <Z> --structure-type rubble_mound --crest <C> -o coast/slr`
  (beach run-up: add `--beach-slope <B> --hs-depth <H>`).
- `--hs-depth` is the water depth where Hs applies (a SWAN output point). Leave it out only when Hs
  is a deep-water value; the output then says so.

## Port and breakwater design (preliminary)

Read `docs/kb/coastal-structures.md` first. All three commands take seconds:

- **Armour and toe rock:**
  `python scripts/port_design.py armour --hm0 <H> --tm10 <Tm-1,0> --slope 0.5 --h-toe <D> --toe-ht <T> -o port/armour`
- **Crest level per return period and overtopping limit:**
  `python scripts/port_design.py crest --periods 1,10,50,100 --hm0 <..> --tm10 <..> --swl <..> -o port/crest`
  (one value per return period, from the structure-toe table above)
- **Agitation at the berths:** `python scripts/port_design.py agitation cases.yaml -o port/agitation`,
  with `cases:` a list of finished SWAN run folders (one per offshore direction and period, run
  with the `swan-wave-model` skill). Runs without one constant offshore wave need
  `{run: FOLDER, hs_off: M, tp: S, dir: DEG}`.

Call the result preliminary: rock sizes and crest levels need physical model tests before design.

## Reporting

- Quote transport as potential rates in 1000 m3/yr with the direction in words (towards
  the port, eastwards). Give Kamphuis as the main value and CERC as the upper estimate; say
  the formulas differ by a factor 2-5 and that without measured volumes neither is
  calibrated.
- Name every GUESSED input next to the numbers it drives.
- Hotspots come from one-line theory: they show where the drift gradient would move the
  shoreline, not a forecast. Rocky or armoured stretches, river mouths and harbour moles
  break the potential-transport assumption: say which stations they affect.
- Overtopping: compare the design-approach q with the limits; give the crest level that
  meets the limit from the crest sensitivity; say that EurOtop q scatters by a factor 2-3.
- For a site report, populate Section 10 of the `swan-site-report` template and preserve
  `"standards_meta"` (`datum`, `guessed_inputs`, `not_assessed`) from `longshore.json`
  and `overtopping.json`.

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

- **Claude:** look at `stations.png`, `longshore_map.png` and the overtopping figures with
  the Read tool before describing them.
- **Antigravity:** open images with `read_file`.
- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).
