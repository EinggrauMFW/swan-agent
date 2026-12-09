---
name: swan-wave-model
description: >-
  Run the SWAN 41.51 spectral wave model from a plain-language request (site,
  bathymetry, waves, wind, output points, time-varying storms, nested grids,
  lon/lat spherical domains, tides, breakwaters, diffraction, wave setup) on
  the user's own computer and report Hs, period, direction and figures. Use
  for wave modelling, nearshore wave transformation, harbour agitation, storm
  hindcasts or SWAN benchmark runs.
---

# SWAN wave modelling

Uses the `swan-agent` Python package (https://github.com/EinggrauMFW/swan-agent):
`swangen` writes the SWAN command file, `swan_runner` runs SWAN 41.51, `swancheck`
checks the run. Everything runs on the user's own machine (Windows, Linux or macOS):
SWAN, data downloads, figures and long jobs. Always use `python -m swanagent ...`
(`python3` on Linux/macOS): it works even when pip's script folder is not on `PATH`,
which is common on Windows.

Paths below (`docs/`, `examples/`, `scripts/`) are relative to the swan-agent clone.
Related skills: `swan-design-waves` for return-period design waves, `swan-validate` for
satellite altimetry, coastal-physics checks and the SWAN test bench.
All workflows at a glance (example asks, commands, inputs, outputs): `docs/cheatsheet.md`.
Decisions, SWAN quirks and data limits: `docs/notes.md`.

## Tool notes

- **Antigravity:** open images with `read_file`; for a command that may take more than
  a minute or two, give `run_command` a generous `NotificationTimeoutSeconds` or use
  `swanagent batch` in the background (section 5).
- **Claude:** look at images with the Read tool; a command that may outlast your tool's
  time limit (a few minutes) goes in the background with `swanagent batch` (section 5).

## 1. Setup (once per machine)

1. Python package, from a clone (so `examples/` and `scripts/` are at hand):
   ```
   git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
   python -m pip install -e ".[plot,era5,tide,validate,extremes]"
   ```
   Add `test` for the test suite, `spectra` only for ERA5 2D boundary spectra (CDS).
2. SWAN itself, if `python -m swanagent doctor` finds none:
   - **Windows:** the user runs the official installer `SWAN-41.51-Windows.exe` from
     https://swanmodel.sourceforge.io/download/download.htm (installs to
     `%LOCALAPPDATA%\Programs\swan`, where swanagent looks). That `swan.exe` is an OpenMP
     build but ships without its gfortran runtime DLLs, and `doctor` says so (exit status
     `0xC0000135` / `3221225781`). Then ask the user before running
     `python -m swanagent doctor --fix-dlls`: it downloads the MSYS2 ucrt64 runtime
     packages (libgfortran, libgomp, libwinpthread and their dependencies, a few MB from
     repo.msys2.org) and copies the DLLs next to `swan.exe`.
   - **Linux / macOS:** build with OpenMP from the source tarball `swan4151.tar.gz` (same
     page; needs gfortran, make, perl: `apt install gfortran make perl`, or
     `brew install gcc`): `scripts/build_swan.sh swan4151.tar.gz omp` installs to
     `~/.local/share/swanagent/bin`. The runtime libraries come with gfortran.
   - An existing executable anywhere: set `SWAN_EXE` to its path.
3. `python -m swanagent doctor` must end with `PASS test run`. It prints the SWAN path and
   how many CPU threads OpenMP will use.

## 2. From a plain request to a request YAML

Format in the README, starter in `examples/sloping_beach.yaml`. Rules:

- Directions are nautical, coming from, clockwise from north. Convert if the user says
  "towards".
- Depth positive below datum; land negative.
- Bare numbers for durations are minutes.
- Relative paths in a request resolve from the request YAML's folder.
- Pick a resolution giving at least ~10 cells per wavelength in the area of interest and
  at most ~200x200 cells for a first run.
- If the user gives no output points, add 2 to 4 that answer their question (offshore,
  mid-way, nearshore) and a transect along the main wave direction.
- Anything you had to guess: say so in your reply.
- **Real site:** `coordinates: spherical`, domain and points in lon/lat degrees,
  `resolution_m` for a cell size in metres, `bathymetry: {esri: data/gmrt.asc}` for a
  GMRT/GEBCO elevation grid
  (`python -m swanagent.fetch gmrt --bbox LON0 LAT0 LON1 LAT1 -o data/gmrt.asc`).
- **A storm or any period of time** (wind or waves change): add a `time` block (`start`,
  `end`, `step`, `output`) and give wind/waves as `series` (inline list or CSV) or `era5`
  (netCDF from `python -m swanagent.fetch era5`, no key); waves also as `era5_spectra`
  (ERA5 2D spectra GRIB) when swell and wind sea arrive together. Pick `step` 10-20 min;
  the builder switches to PROP BSBT when the Courant number is high and says so. Keep maps
  sparse (`map_output: 3 hr` or more).
- **Detail near a harbour or beach inside a big domain:** keep the main grid coarse and
  add a `nests` entry with a finer domain inside it (its own points/transects/map). Cells
  3-10x finer than the main grid are typical; the nest must lie fully inside, in wet,
  resolved water. Nests can be nested (bay -> harbour -> port).
- **Tide or a changing water level** (matters in water a few metres deep): in a
  time-varying lon/lat run from 2023 on, `water_level: {stofs: htp, file: data/stofs_htp.nc}`
  downloads NOAA STOFS-2D-Global (`htp` = astronomical tide, the default; `cwl` = tide +
  surge, `swl` = surge only; `cwl` carried a steady offset at Pelabuhan Ratu). Otherwise
  `water_level` takes a number, a `series` (time, level) or a `grid` netCDF. Tables then
  get WATLEV. To show the tide's effect, run with and without it and use
  `scripts/compare_tide.py`.
- **Harbours and breakwaters:** `obstacles` (lines; transmission a number 0..1, or `goda`
  with `crest`, or `dangremond` with `crest`, `slope`, `width`; `reflection`), and
  `diffraction: true` in the grid that resolves the harbour (cells L/10-L/5), usually a
  nest inside a nest. If you take a breakwater from a map or OpenStreetMap, or guess crest
  height/reflection, set `estimated: true` and a `note`, and say so. Show the effect by
  running with and without the obstacles and `scripts/compare_obstacles.py`.
- **Wave setup on a beach:** `setup: true` (cartesian grids only, not spherical).

## 3. Preview, run and diagnose

1. Preview without running: `python -m swanagent spec REQUEST.yaml -o tmp/spec` (checks
   the YAML and prints the spec and the builder's assumptions).
2. Run: `python -m swanagent request REQUEST.yaml -o RUNDIR`. The folder is emptied first;
   keep run folders under `runs/` (gitignored). OpenMP uses every core by default;
   `--threads N` leaves some free. A run that may outlast your tool's time limit goes in
   the background (section 5).
3. Read `RUNDIR/report.txt` (or `--json`, or `RUNDIR/outcome.json`). Status is PASS, WARN
   or FAIL:
   - FAIL at `request`/`generate`: fix the YAML (the message names the key).
   - FAIL with `prt_errors`: SWAN refused the setup; quote the error and adjust.
   - FAIL with exit code 3221225781 or 3221225785 (Windows): missing or wrong runtime
     DLLs; run `python -m swanagent doctor`.
   - `accuracy` below 99.5%: not converged; refine, or add
     `numerics: {stat: {mxitst: 50}}`.
   - `nest_boundary` WARN: the nested run's edge disagrees with the coarse run (>10%);
     check that the nest lies in wet, resolved water and that times match.
   - `prt_warnings` WARN "boundary file exhausted": a series/ERA5/nest file ends before
     the run does; extend the data or shorten `time`.

## 4. Figures and the report to the user

Figures are drawn into `RUNDIR/figures` (nested runs: `RUNDIR/<nest>/figures`) and listed
on the report's `figures:` line. Look at each image before you send or cite it. Show the
ones that answer the question:

- always `hs_map_peak.png` (or `hs_map_nested.png` when there are nests);
- time-varying runs: `timeseries.png` and `hs_map_max.png`; offer `hs_animation.gif`;
- swell vs wind sea or sheltering: `spectra_polar.png`;
- a beach profile or breaking: `transect_<name>.png` (with a setup panel when `setup` is
  on) and `setup_map.png`;
- breakwaters: `obstacles_zoom.png` and the `obstacle:<name>` lines of the report (Hs on
  the exposed and the sheltered side);
- benchmarks: `bench_analytic.png` / `bench_measured.png`.

Redraw with `python -m swanagent plot RUNDIR`; `--no-plot` skips figures,
`--no-animation` / `--no-3d` the slow ones.

How accurate is it at a real site: use the `swan-validate` skill (satellite altimetry).

Report to the user:
- status (PASS / WARN / FAIL) and the run folder path (nested runs are sub-folders);
- Hs, period (TPS = smoothed peak, Tm01 = mean) and coming-from direction at each point,
  max Hs along transects/map and where;
- time-varying runs: the highest Hs of the run at each point and when it happened (UTC),
  and the last time step;
- nested runs: each run, coarse first, and the nested values for points inside the nest;
- every `assumption:` line and any value you estimated.

## 5. Long runs and many runs (on this machine)

Rough times with OpenMP on a 12-thread desktop: a test beach seconds; a 12-hour nested
storm about a minute; a stationary harbour with 3 grids 2-5 min; a design storm on a 7 m
port grid about 2.5 min; a week with a nested harbour grid 15-60 min. Tell the user the
estimate before a long job.

Put the requests in a list file (one path per line, `#` comments), e.g.
`runs/requests.txt`, and run `python -m swanagent batch runs/requests.txt -o runs/out`.
Each request goes to `runs/out/<file stem>`; one line per finished run is appended to
`runs/out/batch.log`; the process id is in `runs/out/batch.pid`. Requests that already
finished (a `batch_done.json` in their folder) are skipped, so **the same command
resumes** after a stop, crash or reboot. `--jobs 2` runs two at a time with the threads
split between them (often faster for small grids); `--redo` reruns everything. A single
long request runs the same way, as a one-line list.

Start it in the background so it outlives your turn:
- Windows (PowerShell):
  ```powershell
  Start-Process python -ArgumentList '-m','swanagent','batch','runs/requests.txt','-o','runs/out' -WindowStyle Hidden -RedirectStandardOutput runs/batch.out -RedirectStandardError runs/batch.err
  ```
  Stop with `taskkill /T /F /PID (Get-Content runs/out/batch.pid)`: this stops SWAN too; a
  plain Stop-Process leaves swan.exe running.
- Linux / macOS:
  ```bash
  nohup python3 -m swanagent batch runs/requests.txt -o runs/out > runs/batch.out 2>&1 &
  ```
  Stop with `pkill -P $(cat runs/out/batch.pid); kill $(cat runs/out/batch.pid)`.

Check progress in `runs/out/batch.log` (and `runs/batch.err` if it stops early). The
computer must not sleep: tell the user to switch sleep off for a long job.

## 6. Data (downloaded from this machine)

`python -m swanagent.fetch KIND --bbox LON0 LAT0 LON1 LAT1 [--start T0 --end T1] -o FILE`:
`gmrt` (depth, gmrt.org), `era5` (wind and wave parameters, ARCO-ERA5 on Google Cloud),
`era5-record` (decades of Hs for design waves; resumes), `tide` (NOAA STOFS-2D-Global on
AWS, from 2023), `altimetry` (IMOS on AWS), `osm-land` (OpenStreetMap coastline). No keys.

`era5-spectra` (Copernicus CDS) needs `pip install -e ".[spectra]"` and the user's own
free CDS key in `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc` on Windows) or the `CDSAPI_KEY`
environment variable. Never ask for the key in chat and never print that file; if it is
missing, send the user to https://cds.climate.copernicus.eu/how-to-api to set it up
themselves. CDS requests wait in a queue (often an hour or more), so run that fetch in the
background like a batch; rerunning it picks up the same queued jobs.

Some networks block one of these servers: then the user downloads the file by hand and
the request points at it.

## 7. Other entry points

- Full swangen spec: `python -m swanagent run SPEC.yaml -o RUNDIR --inputs DIR`
- Existing .swn: `python -m swanagent swn FILE.swn -o RUNDIR --inputs DIR`
- Design waves ("1-in-50 year wave"): the `swan-design-waves` skill.
- Accuracy, coastal checks, SWAN test bench: the `swan-validate` skill.
- Optional, only when the user asks for it (e.g. the machine cannot stay on): GitHub
  Actions runs a `runs/` folder pushed on a `run/<name>` branch (`docs/site-runs.md`).

## 8. Limits

Not covered by the request format: vegetation, mud, ice, wave setup on lon/lat grids,
currents, WAVEWATCH III boundary spectra, rotated nests, maps of unstructured meshes. Say
so if asked and offer the closest setup (e.g. a constant water level for high tide, or a
direct swangen spec via `python -m swanagent run SPEC.yaml`).
