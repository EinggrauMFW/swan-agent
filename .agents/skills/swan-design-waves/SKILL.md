---
name: swan-design-waves
description: >-
  Estimate extreme / return-period design wave heights (1-, 10-, 50-, 100-year
  Hs) offshore and nearshore using ERA5 long records, GEV/GPD extreme value
  analysis, selected SWAN storm simulations, and offshore-to-nearshore transfer
  fits. Use when the user asks for return periods, extreme wave statistics, or
  design wave heights at a coastal site or port.
---

# SWAN Design Waves (Return Periods)

**Knowledge base.** Before running or changing this workflow, read `docs/kb/design-waves.md`
and `docs/kb/water-levels.md` (installed copies: `kb/` next to this file). Take methods,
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

End-to-end workflow for offshore and nearshore design wave heights (1-, 10-,
50-, 100-year Hs) using `swanagent.extremes`, `swanagent.transfer`, and
`scripts/design_waves.py`.

Requires: a set-up machine (`python -m swanagent setup --check` ends with no FAIL /
MISSING; if not, follow setup in the `swan-wave-model` skill) and, for step 3b (GTSM
surge), a CDS key line that is `OK`.

If running from outside the `swan-agent` repository, locate `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## Fast Path: Statistics on an Existing Record

If the user already has an hourly/storm Hs time series and only wants extreme
return levels (no SWAN storm transfer):
```python
from swanagent.extremes import analyse
res = analyse(time, hs, periods=(1, 10, 50, 100))
```

## Full Offshore-to-Nearshore Workflow

Before starting multi-hour fetches or batches, confirm with the user:
- Bounding box, offshore reference point (`--lon`, `--lat`), and output points
  in the site template YAML.
- Estimated total runtime (ERA5 record ~45 min + storm batch ~2-5 hours).

### 1. Fetch a Multi-Decade Offshore ERA5 Record
Fetch hourly ERA5 Hs (1979 onward is the satellite era; resumable by year):
```bash
python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 -o rec/
```
Inform the user of the time estimate (~45 min for 47 years with 6 processes).
Finished years are skipped on rerun.

### 2. Offshore Extreme Analysis and Storm Selection
Generate offshore GEV + GPD return levels, a storm catalogue, and per-storm
SWAN requests from a site template (e.g. `examples/pelabuhanratu_design.yaml`):
```bash
python scripts/design_waves.py offshore rec/ --lon LON --lat LAT --template TEMPLATE.yaml -o runs/
```
This writes:
- Offshore return-level figures and statistics (GEV annual maxima + GPD peaks
  over threshold with 90% bootstrap intervals).
- One SWAN request per selected storm (30 largest + directional coverage +
  moderate storms; the direction bins come from the site's own storms, or
  `--dir-bins` to set them), plus `runs/fetch.sh`, `runs/requests.txt`, and
  `runs/report.sh`.

### 3. Fetch Storm Forcing, Smoke-Test 1 Storm, and Run the Batch
1. **Fetch storm ERA5 forcing** from `runs/fetch.sh`:
   - **Linux / macOS**: `sh runs/fetch.sh`
   - **Windows (PowerShell)**: do not invoke `bash runs/fetch.sh` directly—read
     the `python -m swanagent.fetch ...` commands from `runs/fetch.sh` and run
     them in PowerShell (e.g. loop over non-comment lines with `Invoke-Expression`
     or run them via a short Python snippet).
2. **Smoke-test 1 storm first** before launching all ~38 storms:
   - Run the first request from `runs/requests.txt` into a scratch folder
     (`python -m swanagent request <first_storm.yaml> -o runs/smoke --no-animation --no-3d`).
   - Verify `report.txt` (`PASS`, stationary spin-up `accuracy >= 99.5%`, no dry
     output points) and inspect `hs_map_peak.png` / `hs_map_nested.png`.
3. **Run the full storm batch** via `swanagent batch` (resumable; skips
   finished folders):
   ```bash
   python -m swanagent batch runs/requests.txt -o runs/out
   ```
   - Tell the user the runtime estimate (`storms x minutes per storm`, e.g.
     ~2.5 min/storm on 12 threads for a fine port grid -> ~5 h for 38 storms)
     and remind them to keep the machine awake.
   - For multi-hour batches, detach with `Start-Process` (Windows PowerShell)
     or `nohup` (Linux/macOS) and monitor `runs/out/batch.log`.
   - If the user's PC cannot stay awake, offer the optional GitHub Actions
     offload (`docs/site-runs.md`, pushing `runs/` on a `run/<name>` branch).
4. **Check batch health**: inspect `runs/out/batch.log` and individual
   `outcome.json` / `report.txt` files for unconverged stationary spin-ups
   (`accuracy < 99.5%`, which can cause a storm's nested grid to be skipped).
   Note any skipped or warned storms before fitting the transfer.

### 3b. Optional: Tide and Surge at Each Storm
Use when the user asks about tide, surge or water level in the design storms
(method, data limits and speeds: `docs/kb/water-levels.md`).
1. Hourly tide for the harmonic fit (a year, no key):
   `python -m swanagent.tide --bbox LON0 LAT0 LON1 LAT1 --start 2024-01-01 --end 2024-12-31T23 --kind htp -o tide/htp_2024.nc`
   (small box around the port; split by month to run in parallel).
2. Surge and mean sea level, GTSM daily maxima (needs a CDS key, ~1 h; avoid `--agg hourly` at scale):
   `python -m swanagent.fetch gtsm --bbox LON0 LAT0 LON1 LAT1 --agg daily_maximum --start 1979 --end 2024 -o gtsm/`.
3. Before the storm batch:
   `python scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon LON --lat LAT`
   (writes `runs/wl/<storm>.csv`, adds `water_level: {series}` to every request, `wl` columns to the catalogue, `runs/results/water_levels.md`).
   If the storms already ran at mean sea level, run them again with the levels in a new folder and keep the old one for the comparison.
4. In step 4 add `--msl-runs OLD_RUNS/ --baseline OLD_RUNS/results/design.json`: the water level response is then measured on paired runs. Without pairs the regression term can be spurious; say so.
Report the still-water design levels (`water_levels.md`) next to the Hs: they matter for crest freeboard and shallow basins even where Hs does not change.

### 4. Nearshore Transfer Fit and Design Values
Run the transfer fit and nearshore GEV/GPD analysis (matching the command in
`runs/report.sh`):
```bash
python scripts/design_waves.py nearshore runs/ -o runs/results
```

Run it only after **all** storms in `requests.txt` have finished: a partial set can miss
the directions that load a sheltered point. Read every `WARNING` it prints (also under
`## Warnings` in `design_hs.md` and in `design.json` `warnings`). A point marked
IMPLAUSIBLE must not be reported as a design value; add SWAN storms from the directions
and periods the warning names, rerun the batch and the nearshore step. `fetch.sh` never
fetches GMRT over a depth grid that already exists (that line is left as a comment).

## Step 5 (Optional): Full Metocean Core Suite

For environmental contours (IFORM & ISORM), wind statistics and extremes (1-h, 10-min, 3-s gust),
directional-sector and seasonal extremes with omni-directional consistency checks, standard
wave-climate summary tables (`Hs-Dir`, `Hs-Tp`, monthly P10/P50/P90/P99), and EVA goodness-of-fit
diagnostics (KS, Anderson-Darling, threshold stability, declustering sensitivity):

```bash
python scripts/design_waves.py metocean rec/ --lon <LON> --lat <LAT> -o runs/metocean --site "<Site>"
```

`metocean` takes several record folders (e.g. `rec/ rec_energy/`) when Hs, period, direction and wind
were fetched separately. Parts it could not do are listed under "Not assessed": pass them on.

Writes `metocean.json` (with `standards_meta`), `metocean.md`, CSV appendix tables, and figures
(`wave_rose.png`, `wind_rose.png`, `scatter_hs_tp.png`, `env_contours_iform.png`,
`env_contours_isorm.png`, `monthly_hs_box.png`). Disclose the code-default gust factors
(`1.06`, `1.35`) and sea-state duration (`3 h`) whenever wind extremes or contours are reported.

## Inspect and Report

Inspect the generated plots in `runs/results/` (offshore and per-point
return-level plots, transfer scatter plots) before replying, and read
`runs/results/design_hs.md`.

Always report:
- Both **GEV** and **GPD** design Hs values with their **90% confidence
  intervals** for each requested return period and point (noting whether GEV and
  GPD agree within their intervals).
- The **offshore-to-nearshore transfer quality** (R2 and leave-one-out scatter)
  per point, plus any storms that failed or warned during spin-up.
- Every transfer coverage warning from `design_hs.md`, next to the point it affects.
- Key **assumptions and caveats**:
  - ERA5 is treated as offshore truth.
  - Mean sea level unless tide/surge is explicitly included (step 3b).
  - Stationary climate (no long-term trend).
  - Return periods beyond ~2-3x the record length are extrapolation.
  - Preserve `"standards_meta"` (`datum`, `not_assessed`, `caveats`) from `offshore.json`,
    `water_levels.json`, and `design.json` when compiling a `swan-site-report`.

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
