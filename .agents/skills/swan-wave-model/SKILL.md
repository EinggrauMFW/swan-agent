---
name: swan-wave-model
description: >-
  Run the SWAN 41.51 spectral wave model from a plain-language request (site,
  bathymetry, waves, wind, output points, time-varying storms, nested grids,
  lon/lat spherical domains, tides, breakwaters, diffraction, wave setup) on
  the user's machine and report Hs, period, direction, and figures. Use when
  the user asks to model waves, nearshore wave transformation, harbour
  agitation, storm hindcasts, or run a SWAN simulation.
---

# SWAN Wave Modelling (Antigravity)

Runs the local `swan-agent` package (`swangen` -> `swan_runner` -> `swancheck`)
with SWAN 41.51 on the user's own machine (Windows, Linux, or macOS).
Always invoke commands with `python -m swanagent ...` (`python3` on Linux/macOS)
so they work even when pip's scripts folder is not on `PATH`.

For the full workflow catalogue and examples, read
[docs/cheatsheet.md](../../../docs/cheatsheet.md) and
[docs/notes.md](../../../docs/notes.md). For return-period design waves, use the
`swan-design-waves` skill; for satellite altimetry or benchmark validation, use
the `swan-validate` skill.

## 1. Environment Check (Once per Machine)

1. Verify `swanagent` and SWAN:
   ```bash
   python -m swanagent doctor
   ```
   - If `No module named swanagent`, install the repo in editable mode:
     ```bash
     python -m pip install -e ".[plot,era5,tide,validate,extremes,test]"
     ```
     (Add `spectra` only if the user needs ERA5 2D boundary spectra via CDS.)
   - If SWAN is missing:
     - **Windows**: ask the user to install `SWAN-41.51-Windows.exe` from
       <https://swanmodel.sourceforge.io/download/download.htm> (installs to
       `%LOCALAPPDATA%\Programs\swan`). If `doctor` reports missing gfortran
       DLLs (status `0xC0000135` / `3221225781`), ask the user before running
       `python -m swanagent doctor --fix-dlls`.
     - **Linux / macOS**: build OpenMP SWAN from `swan4151.tar.gz` with
       `scripts/build_swan.sh swan4151.tar.gz omp` (needs `gfortran`, `make`,
       `perl`).
     - Or point `SWAN_EXE` to an existing `swan.exe`.
2. `python -m swanagent doctor` must finish with `PASS test run`.

## 2. Translate the Request into Site YAML

Write a request YAML (schema in [README.md](../../../README.md), starter in
[examples/sloping_beach.yaml](../../../examples/sloping_beach.yaml)):

- **Conventions**:
  - Directions are **nautical, coming-from**, clockwise from north (convert if
    the user specifies "going towards").
  - Depth is **positive below datum**, negative on land.
  - Bare numeric durations are **minutes**.
  - Relative paths in a request resolve from the request YAML's folder.
- **Grid sizing**: aim for at least ~10 cells per wavelength in the area of
  interest and at most ~200x200 cells for an initial run.
- **Outputs**: if the user does not name points, add 2-4 representative points
  (offshore, mid-way, nearshore) and a transect along the main wave direction.
  List every guessed value in your final reply.
- **Real sites (lon/lat)**: set `coordinates: spherical`, domain and points in
  lon/lat degrees, `resolution_m` for cell size in metres, and
  `bathymetry: {esri: data/gmrt.asc}` fetched via
  `python -m swanagent.fetch gmrt --bbox LON0 LAT0 LON1 LAT1 -o data/gmrt.asc`.
- **Storms / time-varying runs**: add a `time` block (`start`, `end`, `step`
  10-20 min, `output`, sparse `map_output: 3 hr` or more) and supply `wind` /
  `waves` as `series`, `era5` (`python -m swanagent.fetch era5`, no key), or
  `era5_spectra` (when swell and wind sea arrive together).
- **Nesting**: keep the main grid coarse and add a `nests` entry inside wet,
  resolved water (typically 3-10x finer; nests can be nested for bay -> harbour
  -> port).
- **Tides / water level**: for lon/lat time-varying runs from 2023 onward, use
  `water_level: {stofs: htp, file: data/stofs_htp.nc}` (`htp` = tide, `cwl` =
  tide + surge); otherwise use a constant, `series`, or `grid`. Compare with
  and without tide using `scripts/compare_tide.py`.
- **Breakwaters, diffraction, setup**:
  - Add `obstacles` (transmission `0..1` or `goda` / `dangremond` with `crest`
    and `reflection`) and `diffraction: true` on the harbour-resolving grid
    (cells `L/10` to `L/5`).
  - Mark any map-traced or guessed obstacle geometry/crest with
    `estimated: true` and a `note`, and state it clearly to the user.
  - Compare with and without obstacles using `scripts/compare_obstacles.py`.
  - Wave setup (`setup: true`) works on Cartesian grids only (not spherical).

## 3. Preview, Run, and Diagnose

1. **Preview first** (validates YAML and prints every assumption without running
   SWAN):
   ```bash
   python -m swanagent spec REQUEST.yaml -o tmp/spec
   ```
2. **Run**:
   ```bash
   python -m swanagent request REQUEST.yaml -o RUNDIR
   ```
   - Note: `RUNDIR` is emptied before running; keep outputs under `runs/`
     (gitignored).
   - OpenMP uses all CPU cores by default; pass `--threads N` if requested.
   - For runs expected to take more than ~1-2 minutes, pass a generous
     `NotificationTimeoutSeconds` when invoking `run_command`, or use
     `swanagent batch` (section 5) so the job is resumable.
3. **Inspect `RUNDIR/report.txt`** (or use `--json` / `RUNDIR/outcome.json`):
   - `FAIL` at `request`/`generate`: fix the named YAML key.
   - `FAIL` with `prt_errors`: quote the SWAN error and adjust the setup.
   - Windows exit code `3221225781` or `3221225785`: missing/wrong runtime DLLs
     -> run `python -m swanagent doctor`.
   - `accuracy` below 99.5%: not converged -> refine grid or add
     `numerics: {stat: {mxitst: 50}}`.
   - `nest_boundary` `WARN`: nested edge disagrees >10% with coarse grid ->
     check that the nest lies in wet, resolved cells and times align.
   - `prt_warnings` `WARN` ("boundary file exhausted"): forcing file ends
     before `time.end` -> extend data or shorten the run.

## 4. Inspect Figures and Report Results

Figures are written to `RUNDIR/figures/` (nested grids: `RUNDIR/<nest>/figures/`).
Use `read_file` to inspect every image you plan to reference before replying:

- Always check `hs_map_peak.png` (or `hs_map_nested.png` when nested).
- Time-varying runs: `timeseries.png`, `hs_map_max.png` (and offer
  `hs_animation.gif`).
- Swell vs wind sea / sheltering: `spectra_polar.png`.
- Beach profile / breaking / setup: `transect_<name>.png`, `setup_map.png`.
- Breakwaters: `obstacles_zoom.png` and `obstacle:<name>` lines in `report.txt`.

Redraw figures anytime with `python -m swanagent plot RUNDIR` (`--no-plot`,
`--no-animation`, `--no-3d` skip slow outputs).

In your final response to the user, include:
- Status (`PASS` / `WARN` / `FAIL`) and the run folder path.
- Hs, period (`TPS` peak, `Tm01` mean), and coming-from direction at each point,
  plus transect/map maxima and locations.
- For time-varying runs: peak Hs and UTC timestamp at each point, plus the last
  time step.
- For nested runs: coarse first, then nested values for points inside the nest.
- All `assumption:` lines and any values you estimated.

## 5. Long Runs, Batch Jobs, and Data Fetches

Rough OpenMP runtimes on a 12-thread desktop: test beach seconds; 12 h nested
storm ~1 min; 3-grid stationary harbour 2-5 min; design storm on 7 m port grid
~2.5 min; 1 week nested harbour 15-60 min. Tell the user the estimate before
starting a long run.

For long or multi-case jobs, put request paths in `runs/requests.txt` (one per
line) and run `python -m swanagent batch runs/requests.txt -o runs/out`:
- Finished folders (`batch_done.json`) are skipped, so rerunning the same
  command resumes cleanly.
- `--jobs 2` runs two requests in parallel with threads split between them.
- To outlive the chat session, detach the process and remind the user to keep
  the machine awake:
  - **Windows (PowerShell)**:
    ```powershell
    Start-Process python -ArgumentList '-m','swanagent','batch','runs/requests.txt','-o','runs/out' -WindowStyle Hidden -RedirectStandardOutput runs/batch.out -RedirectStandardError runs/batch.err
    ```
    Stop with: `taskkill /T /F /PID (Get-Content runs/out/batch.pid)`
  - **Linux / macOS**:
    ```bash
    nohup python3 -m swanagent batch runs/requests.txt -o runs/out > runs/batch.out 2>&1 &
    ```
    Stop with: `pkill -P $(cat runs/out/batch.pid); kill $(cat runs/out/batch.pid)`
- Monitor progress via `runs/out/batch.log` (and `runs/batch.err` on early exit).

### Data Fetchers
`python -m swanagent.fetch KIND --bbox LON0 LAT0 LON1 LAT1 [--start T0 --end T1] -o FILE`:
- Open (no key): `gmrt`, `era5`, `era5-record`, `tide`, `altimetry`, `osm-land`.
- Copernicus CDS (`era5-spectra`): requires `pip install -e ".[spectra]"` and
  the user's own CDS key in `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc`) or
  `CDSAPI_KEY`. Never ask for the key in chat and never print `~/.cdsapirc`.

## 6. Known Limits

Not supported by the request format: vegetation, mud, ice, wave setup on
lon/lat grids, currents, WAVEWATCH III boundary spectra, rotated nests, and
maps of unstructured meshes. If asked for one, state the limit and offer the
closest supported alternative (or a direct `swangen` spec via
`python -m swanagent run SPEC.yaml`).
