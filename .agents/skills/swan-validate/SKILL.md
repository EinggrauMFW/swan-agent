---
name: swan-validate
description: >-
  Validate SWAN wave model runs against IMOS satellite altimetry (and ERA5
  forcing), compare A/B sensitivity runs (tide, breakwaters, 2D spectra), run
  synthetic coastal physics benchmarks (transmission, reflection, diffraction,
  wave setup), or run the official SWAN test-bench suite. Use when the user
  asks how accurate a run is, wants satellite validation, A/B comparisons, or
  SWAN verification benchmarks.
---

# SWAN Model Validation, Comparisons & Benchmarks

**Knowledge base.** Before running or changing this workflow, read `docs/kb/validation.md`,
`docs/kb/run-checks.md` and `docs/kb/coastal-structures.md` (installed copies: `kb/` next to this file). Take
methods, defaults, limits and references from there. If the code and the page disagree,
the code is right and the page needs a fix: say so to the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the engineering
question, the decision it supports, and any pass/fail limit — plus site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on, answer that decision directly
at the top of your summary, and disclose every missing item as guessed or defaulted.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Use this skill to score the accuracy of a completed SWAN run, compare two runs
(e.g. with/without tide, breakwaters, or 2D spectra), or verify the SWAN
installation against analytical and field benchmarks. Always use
`python -m swanagent ...` (`python3` on Linux/macOS).

If running from outside the `swan-agent` repository, locate `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## 1. Satellite Altimetry Validation (Real Sites)

Applies to lon/lat (`coordinates: spherical`), time-varying runs with `map: true`.
Method and limits: `docs/kb/validation.md`.
Requires `pip install -e ".[validate,plot,era5]"`.

```bash
python -m swanagent validate RUNDIR --era5 auto
```
- Score multiple consecutive runs (e.g. a 3-month hindcast) together:
  ```bash
  python -m swanagent validate runs/jan runs/feb runs/mar -o runs/q1_check --title "Q1" --era5 auto
  ```
- For offline/repeated scoring, save altimetry first with
  `python -m swanagent.fetch altimetry --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o alt.csv`
  and pass `--obs alt.csv`.

### What to Inspect and Report
1. Read `RUNDIR/validation/altimetry.md` (and `stats.json` if needed).
2. Inspect `RUNDIR/validation/altimetry_scatter.png`,
   `altimetry_tracks.png`, and `altimetry_passes.png`.
3. Report:
   - Bias, RMSE, scatter index (SI), Pearson r, and symmetric slope for SWAN
     and (with `--era5 auto`) for ERA5 at the same co-located points.
   - **Interpretation**: offshore SI around `0.12-0.20` and `r > 0.85` is
     typical for a well-forced regional hindcast. If SWAN and ERA5 share a
     similar bias (e.g. both underpredicting large swell), the error comes from
     offshore forcing rather than local bathymetry/physics.
   - **Sample size**: state the number of satellite passes and points clearly.
     Points along one pass are correlated; a 1-week run on a ~1 deg domain
     often has only 1-3 passes (indicative only), whereas a month or more gives
     a firm skill score.
   - **Coastal caveat**: points within 15 km of the coast (`--min-coast-km`)
     and within the first 12 h (`--spinup`) are excluded from scoring, so
     altimetry validates offshore/bay skill, not inside a harbour.
   - Acknowledge IMOS when presenting altimetry results: *"Data was sourced
     from Australia's Integrated Marine Observing System (IMOS)."*

### In-situ records (buoy, ADCP, AWAC)

```bash
python -m swanagent validate RUNDIR --insitu obs.csv --point NAME
```
`NAME` is the request's output point at the instrument, required when the run has several; for a
point in a nest use the nest's folder. Times are UTC or carry an offset (`+07:00`): ask which time
zone the instrument used. Formats and outputs: `docs/kb/validation.md`.

## 2. Sensitivity & A/B Run Comparisons

Use the repo comparison scripts to quantify the effect of a single model change
between two completed runs (inspect generated tables and plots before replying):

- **With vs. without tide / water level**:
  ```bash
  python scripts/compare_tide.py runs/notide runs/tide -o runs/tide_compare
  ```
- **With vs. without breakwaters / obstacles**:
  ```bash
  python scripts/compare_obstacles.py runs/noobst/<grid> runs/port/<grid> -o runs/obst_compare
  ```
- **Parametric ERA5 vs. ERA5 2D boundary spectra**:
  ```bash
  python scripts/compare_spectra.py --era5 data/era5.nc --spectra data/spec.grib --bbox LON0 LAT0 LON1 LAT1 --param-run RUN_A --spectra-run RUN_B -o runs/spectra_compare
  ```

## 3. Synthetic Coastal Physics Verification

Verify breakwater transmission, reflection, diffraction, and wave setup against
textbook analytical solutions (~5 min; reference: `docs/kb/coastal-structures.md`):
```bash
python scripts/validate_coastal.py -o runs/coastal
python scripts/check_setup_openmp.py -o runs/setup-omp   # SETUP: 1 thread vs 2-8, about 10 min
```
Read the summary output and inspect the generated figures in `runs/coastal/`.

## 4. Official SWAN Test-Bench Suite

Requires `SWAN_REPO` pointing to a local directory containing the SWAN
test-case tarballs (`refrac.tar.gz`, `shoal.tar.gz`, `slancur.tar.gz`,
`ring.tar.gz`, `haringvliet.tar.gz`, `f32harin.tar.gz`, not committed to the
repo). Runs 12 cases (~8 min; reference: `docs/kb/validation.md`):
- **Linux / macOS**:
  ```bash
  SWAN_REPO=/path/to/tarballs python3 -m swanagent bench -o runs/bench
  ```
- **Windows (PowerShell)**:
  ```powershell
  $env:SWAN_REPO="C:\path\to\tarballs"; python -m swanagent bench -o runs/bench
  ```

- Inspect `runs/bench/bench.md` and `bench_analytic.png` /
  `bench_measured.png`.
- Expected baseline on SWAN 41.51: 10 PASS, 2 WARN, 0 FAIL (see `docs/kb/validation.md`
  for the Haringvliet field-case decision).

Note: `stats.json` includes a `"standards_meta"` block recording `not_assessed` items
(such as `in_situ_wave_buoy` and `in_situ_tide_gauge`) for `swan-site-report`.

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

- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).
