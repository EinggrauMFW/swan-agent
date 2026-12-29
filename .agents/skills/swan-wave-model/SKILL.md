---
name: swan-wave-model
description: >-
  Run the SWAN 41.51 spectral wave model from a plain-language request (site,
  bathymetry, waves, wind, currents, output points, time-varying storms, nested
  grids, unstructured meshes, lon/lat spherical domains, tides, breakwaters,
  harbour bathymetry edits, diffraction, wave setup) on the user's own computer and report Hs,
  period, direction, and figures. Use when the user asks to model waves,
  nearshore wave transformation, harbour agitation, storm hindcasts, or run a
  SWAN simulation.
---

# SWAN Wave Modelling

**Knowledge base.** Before running or changing this workflow, read `docs/kb/setup.md`,
`docs/kb/swan-runs.md`, `docs/kb/forcing.md`, `docs/kb/water-levels.md`,
`docs/kb/vegetation-mud-ice.md`, `docs/kb/coastal-structures.md`, `docs/kb/meshing.md` and
`docs/kb/run-checks.md` (what each check means), and `docs/kb/convert.md` before converting a
run to other file formats (installed copies: `kb/` next to this file). Take methods, defaults, limits and references from there. If
the code and the page disagree, the code is right and the page needs a fix: say so to
the user.
If a run fails or a result looks wrong, read `docs/kb/guides/troubleshooting.md` before
changing inputs; for datums, directions and time zones see `docs/kb/guides/conventions.md`.
`docs/kb/guides/start-here.md` maps other questions to the right page.
For a real site, ask the user once for their project context — starting with the engineering
question, the decision it supports, and any pass/fail limit — plus site, key points,
stage and structures, standards, and data they have (`docs/kb/guides/project-context-template.md`),
or read the `project-context.md` they point to; then carry on, answer that decision directly
at the top of your summary, and disclose every missing item as guessed or defaulted.
`docs/kb/guides/project-context.md` lists reliable inputs and fallbacks per workflow.

Uses the `swan-agent` Python package (https://github.com/EinggrauMFW/swan-agent):
`swangen` writes the SWAN command file, `swan_runner` runs SWAN 41.51, `swancheck`
checks the run. Everything runs on the user's own machine (Windows, Linux, or macOS):
SWAN, data downloads, figures, and long jobs. Always use `python -m swanagent ...`
(`python3` on Linux/macOS) so commands work even when pip's scripts folder is not on
`PATH`.

- **Bundled references** (self-contained when installed outside the repo):
  - [Request YAML Schema](./references/request-schema.md)
  - [Manual SWAN & swangen Reference](./references/manual-swan.md)
  - [Troubleshooting & SWAN 41.51 Quirks](./references/troubleshooting.md)
  - Starters: [sloping_beach.yaml](./examples/sloping_beach.yaml),
    [spherical_nested_storm.yaml](./examples/spherical_nested_storm.yaml)
- **Related skills**: `swan-design-waves` for return-period design waves (1-, 10-,
  50-, 100-year Hs); `swan-validate` for satellite altimetry, A/B comparisons,
  coastal-physics checks, and the SWAN test bench.
- **Repo docs** (paths relative to the `swan-agent` clone): `docs/cheatsheet.md`
  (all workflows at a glance) and `docs/notes.md` (project-wide decisions and handoff log).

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

- **Antigravity:** open images with `read_file`; for a command that may take more than
  a minute or two, give `run_command` a generous `NotificationTimeoutSeconds` or use
  `swanagent batch` in the background (section 5).
- **Claude:** look at images with the Read tool; a command that may outlast your tool's
  time limit (a few minutes) goes in the background with `swanagent batch` (section 5).
- **Claude Science:** code runs in the app's sandbox, with its own Python environment,
  granted folders and network hosts. If `python -m swanagent` is missing, SWAN is not
  found, or a download is refused, read `docs/kb/guides/claude-science.md` (installed
  copies: `kb/guides/claude-science.md`).

## 1. Setup (Once per Machine)

1. Check what is there (changes nothing):
   ```bash
   python -m swanagent setup --check
   ```
   - If `No module named swanagent`, the package is not installed. With the user's OK,
     clone and run the one-command setup (it pip-installs the package with its extras,
     then runs `swanagent setup`):
     ```bash
     git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
     python scripts/setup.py --yes
     ```
     Add `--spectra` only if the user needs ERA5 2D boundary spectra or GTSM surge (CDS).
2. If `SWAN` is `MISSING` or the Windows `runtime DLLs` line fails, tell the user that
   setup will download the official SWAN 41.51 build from SourceForge (GPL, TU Delft) and
   install any required runtime DLLs (see `docs/kb/setup.md` for platform details). Ask
   before running it, then:
   ```bash
   python -m swanagent setup --yes
   ```
   Without `--yes` and without a terminal, setup installs nothing (it cannot ask).
   - Offline, Linux ARM, or existing binary: pass `--swan-from PATH|conda` or set
     `SWAN_EXE` (see `docs/kb/setup.md`).
3. Setup ends with `Ready` when SWAN runs and the shoaling benchmark passes. Report each
   line to the user in plain words.
4. `CDS key` line: `INFO` (no key) is fine unless the user wants ERA5 2D spectra or
   GTSM surge; then have them run `python -m swanagent setup --cds-key` **in their own
   terminal** (it refuses to run without a terminal, so do not run it for them; see
   `docs/kb/setup.md` for `~/.cdsapirc` and `CDSAPI_KEY`). Never ask for, read out, print,
   or store the key.
5. Later sessions: `python -m swanagent doctor` is a quicker check of SWAN alone.

## 2. Translate the Request into Site YAML

Read [references/request-schema.md](./references/request-schema.md) for exact
keys (and `examples/sloping_beach.yaml` as a starter):

- **Conventions**:
  - Wave and wind directions are **nautical, coming-from**, clockwise from north
    (convert if the user specifies "towards"). Current `dir` uses oceanographic
    **going-towards** (or pass `{u, v}` east/north m/s).
  - Depth is **positive below datum**, negative on land.
  - Bare numeric durations are **minutes**.
  - Relative paths in a request resolve from the request YAML's folder.
  - Never use bare `name: OFF` (YAML parses `OFF` as `false`).
- **Grid sizing**: aim for at least ~10 cells per wavelength in the area of
  interest and at most ~200x200 cells for an initial run.
- **Outputs**: if the user does not name points, add 2-4 representative points
  (offshore, mid-way, nearshore) and a transect along the main wave direction.
  List every guessed value in your final reply.
- **Basins and zones**: for harbours, basins or other areas the user cares about,
  add `zones: [{name, polygon}]` on that grid (nest) and report the zone mean and
  max Hs next to the point values; single points can mislead (one basin point fell
  much faster than its basin mean between crest variants at PPN Palabuhanratu).
- **Real sites (lon/lat)**: set `coordinates: spherical`, domain and points in
  lon/lat degrees, `resolution_m` for cell size in metres, and
  `bathymetry: {esri: data/gmrt.asc}` (fetched via
  `python -m swanagent.fetch gmrt --bbox LON0 LAT0 LON1 LAT1 -o data/gmrt.asc`)
  or `bathymetry: {gebco: data/gebco.nc}` (with optional `tid` for source-type summary).
- **Harbour-scale bathymetry**: global grids miss dredged basins and exact shorelines
  (`docs/kb/forcing.md`, `docs/kb/coastal-structures.md`); on a fine nest, use
  `bathymetry.resample` + `bathymetry.edits` (`fill`, `land` via
  `python -m swanagent.fetch osm-land`, `depth`, `mode: min`).
- **Storms / time-varying runs**: add a `time` block (`start`, `end`, `step`
  10-20 min, `output`, sparse `map_output: 3 hr` or more) and supply `wind` /
  `waves` as `series`, `era5` (`python -m swanagent.fetch era5`, no key),
  `era5_spectra`, or `ww3` (WAVEWATCH III 2D spectra, when swell and wind sea arrive together).
- **Nesting**: keep the main grid coarse and add a `nests` entry inside wet,
  resolved water (typically 3-10x finer; nests can be nested for bay -> harbour
  -> port).
- **Unstructured mesh or nests?** Offer a mesh when the user wants coastal detail along a
  long or irregular coast, several harbours or points far apart, or a faster time-varying run
  than nests; it needs `pip install -e .[mesh]` (or `python scripts/setup.py --mesh`). Keep
  regular grids/nests when the run needs `setup`, `diffraction`, nests, boundary
  `segments`, the MPI build, or a narrow flume-like domain (closed mesh sides drain energy).
  Request: `domain: {type: unstructured, origin, length, mesh: {coastline: {source:
  overture}, open_sides: [S, E, W], size: {coast: M, max: M, points: M, zones: [...]}}}`
  (sizes in metres, also on lon/lat runs; template `examples/pelabuhanratu_mesh.yaml`).
  Starting sizes: `coast` near the wanted coastal detail (fine `coast` only inside a
  `zones` polygon around the area of interest), `max` 2-3 km offshore, `points` equal to the
  finest coast size (sheltered nearshore points read 5-10% off without it). Time-varying
  runs: 30-40 min steps (implicit scheme, no CFL limit); at a new site, rerun the peak days
  with half the step and report the difference. Ports with moles narrower than one element
  need a `clean.resolve` zone and a finer `coast`, or the user's own coastline file
  (`docs/kb/meshing.md`).
- **Flexible mesh (short form)**: when the user talks in target resolutions ("1 km offshore,
  100 m at the coast, 30 m in the harbour"), write `domain: {type: flexible, origin, length,
  resolution: {offshore_m, nearshore_m, poi_m, growth_rate}, refinement_zones: [{name, bbox,
  resolution_m}], mesh: {coastline: ..., open_sides: ...}}` (template
  `examples/flexible_bay.yaml`). Breakwaters in `obstacles` get `poi_m` elements automatically.
  Report every "default (not from data)" note next to the results it affects, show
  `figures/<name>_mesh_diag.png`, and fix any point the build says is outside the mesh (on
  land) rather than dropping it.
- **Tides / water level**: for lon/lat time-varying runs from 2023 onward, use
  `water_level: {stofs: htp, file: data/stofs_htp.nc}` (`htp` = tide, `cwl` =
  tide + surge); otherwise use a constant, `series`, or `grid`.
- **Ambient currents**: use `currents:` (constant `{u, v}` or `{speed, dir}`,
  `series`, or 2D/3D netCDF `grid`); tables gain `VEL` and nests inherit it.
- **Vegetation, mud, and sea ice**: use `vegetation:` (`height`, `diameter`, `nstems`,
  `drag`, or `layers`, plus optional `zones`/`grid`/`file`), `mud:` (`layer`, `rhom`,
  `viscm`, or `zones`/`grid`/`file`), and `ice:` (`aice`, `hice`, `method:
  r19|d15|m18|r21b`, `icewind`, or `grid`/`zones`). All propagate to nests (set
  `false` on a nest to disable) and add `DISVEG`/`NPLANTS`, `DISMUD`, and
  `AICE`/`HICE`/`DISICE` to tables. Mangrove polygons: `python -m swanagent.fetch landcover
  --bbox ... --kind mangrove -o data/mangroves.geojson` (see `examples/demak_mangrove.yaml`).
  Mangroves only act on wet cells; check `NPLANTS` on wet cells in the report before
  claiming a mangrove effect (`docs/kb/vegetation-mud-ice.md`).
- **Wave power**: `energy: true` adds `TMM10` (energy period) and `TRANSP` to the tables;
  `swanagent.energy.power_from_table` turns them into kW/m. For a resource assessment over
  years, use the `swan-wave-energy` skill.
- **Sediment transport, shoreline change, run-up, overtopping**: use the
  `swan-coastal-impact` skill (shore stations + sea states, EurOtop / Stockdon).
- **Breakwaters, diffraction, setup**:
  - Add `obstacles` (transmission `0..1`, `goda` / `dangremond` with `crest`,
    frequency-dependent `TRANS1D` `{freqs|periods, values|table|file}`, or 2D
    `TRANS2D` `{dirs, freqs|periods, values|file}`, plus `reflection`) and
    `diffraction: true` on the harbour-resolving grid (cells `L/10` to `L/5`).
  - Mark any map-traced or guessed obstacle geometry/crest with
    `estimated: true` and a `note`, and state it clearly to the user.
  - Wave setup (`setup: true`) works on Cartesian grids only (not spherical).

## 3. Preview, Run, and Diagnose

1. **Preview & pre-flight check first** (validates YAML and prints every
   assumption without running SWAN):
   ```bash
   python -m swanagent spec REQUEST.yaml -o tmp/spec
   ```
   Before launching a long run, verify:
   - Output points lie inside the domain (and not on dry land).
   - Cell size meets `L/10` to `L/5` near breakwaters/diffraction zones.
   - Check whether the builder switched to `PROP BSBT` (Courant > ~10) and
     shorten `time.step` if higher-order propagation is needed.
   - Unstructured mesh: `python -m swanagent mesh build REQUEST.yaml -o tmp/mesh`, then
     read `tmp/mesh/mesh/mesh_report.md` (what the coastline cleaning removed, node count,
     angles) and look at `swanagent mesh plot tmp/mesh/<name>.node -o tmp/mesh.png`. A
     mesh that breaks SWAN's rules is refused before the run. Tell the user what the
     cleaning removed near their points (a mole or channel gone changes the answer), and
     report the coastline source and its licence (Overture/OSM: ODbL).
2. **Run**:
   ```bash
   python -m swanagent request REQUEST.yaml -o RUNDIR
   ```
   - `RUNDIR` is emptied before running; keep outputs under `runs/`
     (gitignored).
   - OpenMP uses all CPU cores by default; pass `--threads N` if requested.
   - MPI only when asked or on a many-core server/cluster: `--mpi N` (needs
     `python -m swanagent setup --mpi`; `doctor --mpi 2` shows if it is there).
     Runs with wave set-up run on 1 process (SWAN limit). Several machines:
     `--machinefile HOSTS`; many runs over several servers: `batch --shard K/N`.
     See `docs/kb/guides/parallel-runs.md`.
   - During iterative grid/bathymetry tuning, pass `--no-animation --no-3d`
     (or `--no-plot`) to save time, then redraw full figures on the final run.
   - On Windows PowerShell 5.1, chain commands with `;` (not `&&`).
3. **Inspect `RUNDIR/report.txt`** (or `--json` / `RUNDIR/outcome.json`).
   Consult [references/troubleshooting.md](./references/troubleshooting.md) for
   fixes to `FAIL` / `WARN` statuses (`prt_errors`, Windows DLL exit codes,
   `accuracy < 99.5%`, `nest_boundary`, `obstacle:<name>`, boundary file
   exhausted, dry points).
   - `near_dry` / `surf_dissipation` WARN: $H_s/d$ or surf dissipation spikes at the
     wet/dry edge (numerical, not waves). Never quote Hs, setup or run-up from the named
     cells; keep points and zones off them.
   - `points` WARN: a point is dry in some states (report it for its wet states only) or
     its Hs follows the water level inside the breaker zone (`pumping`): say that its Hs is
     set by local depth and datum, give QB, and suggest a point further offshore.
   - `default:` lines (`standards_meta.defaulted_inputs`): SWAN's default friction and
     breaking, and an unnamed vertical datum. Carry them into the reply; on rocky, reef or
     volcanic coasts say that friction and datum can matter as much as bathymetry, and
     ask for the datum (`datum:` in the request).

## 4. Inspect Figures and Report Results

Figures are written to `RUNDIR/figures/` (nested grids: `RUNDIR/<nest>/figures/`).
Inspect every image you plan to reference before replying:

- Always check `hs_map_peak.png` (or `hs_map_nested.png` when nested).
- Time-varying runs: `timeseries.png`, `hs_map_max.png` (and offer
  `hs_animation.gif`).
- Swell vs wind sea / sheltering: `spectra_polar.png`, `spectrogram.png`.
- Beach profile / breaking / setup: `transect_<name>.png`, `setup_map.png`.
- Breakwaters: `obstacles_zoom.png`, `obstacles_transmission.png` (for `TRANS1D/2D`),
  and `obstacle:<name>` lines in `report.txt`.

For your own analysis or a notebook, load all points, transects and maps of every grid
with `from swanagent.results import load; df = load(RUNDIR)` (columns `grid`, `kind`,
`name`, `time`, `hs`, `tps`, `dir` ...) instead of parsing SWAN tables.

Redraw figures anytime with `python -m swanagent plot RUNDIR` (or re-print a
report with `python -m swanagent summary RUNDIR`). For accuracy scoring against
satellite altimetry or A/B comparisons (`compare_tide.py`,
`compare_obstacles.py`, `compare_spectra.py`), use the `swan-validate` skill.

For files other programs open, run
`python -m swanagent convert RUNDIR --to netcdf,geotiff,gpkg,xlsx` (pick what the user needs:
QGIS/ArcGIS `geotiff,gpkg`; MATLAB/Python `netcdf`; Excel `xlsx`). For SPEC1D or SPEC2D use
`--to spectra` for NetCDF and peak-Hm0 CSVs. Add `--spectra-all-times` for full CSV time series.
Report Parseval checks and any Hsig differences above 2%. For a run in metres ask the user
for the projection and pass `--epsg CODE`; never guess a UTM zone. Say so when a GeoTIFF is
interpolated (rotated, curvilinear or triangular grid), and pass on every `note:` it prints.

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
- Rerunning the same command resumes: only unchanged PASS/WARN cases are reused
  (FAIL, edited requests or data files rerun, old folders kept in `_previous/`;
  `--redo` reruns all). Give each request a unique file name. Before using the
  results, read `batch_summary.json` (every case, reused/ran/error/unresolved) or
  check the exit code: 1 means some case did not end PASS or WARN.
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
- **Optional cloud offload (only when user asks)**: if the user's machine cannot
  stay awake, `docs/site-runs.md` documents pushing a `runs/` folder on a
  `run/<name>` branch to run via GitHub Actions.

### Sensitivity Sweeps
When the user wants the same run with a few values of one input (crest 2/3/4 m, wind
10/15 m/s), do not hand-edit copies: run
`python -m swanagent sweep REQUEST.yaml --set obstacles.<name>.crest=2,3,4 -o runs/sweep_<what>`
(repeat `--set` for combinations, `--zip` to pair). Read `runs/sweep_<what>/sweep.md` and
report the Hs change per point from the first variant; say which values were guessed. For
water-level sweeps also report the wet count, QB and flags per point (table in `sweep.md`). Long
sweeps go in the background like `batch` (same resume and stop rules).

### Data Fetchers
`python -m swanagent.fetch KIND --bbox LON0 LAT0 LON1 LAT1 [--start T0 --end T1] -o FILE`:
- Open (no key): `gmrt`, `era5`, `era5-record`, `tide`, `altimetry`, `osm-land`,
  `landcover` (`--kind mangrove`: mangrove polygons for `vegetation.zones`).
- Copernicus CDS (`era5-spectra`): requires `pip install -e ".[spectra]"` and
  the user's own CDS key in `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc`) or
  `CDSAPI_KEY`. Never ask for the key in chat and never print `~/.cdsapirc`.
  CDS queues `era5-complete` for hours—run it in the background and see
  `docs/kb/forcing.md` for limits.

## 6. Expert Entry Points & Known Limits

- **Full `swangen` spec**: `python -m swanagent run SPEC.yaml -o RUNDIR --inputs DIR`
  (supports `boundary.initial` for `INITIAL` / `HOTSTART` restarts, 1D mode,
  curvilinear/unstructured meshes, ST6/Janssen/Komen, freeboard obstacles, and
  more; see [references/manual-swan.md](./references/manual-swan.md)).
- **Existing `.swn` file**: `python -m swanagent swn FILE.swn -o RUNDIR --inputs DIR`
  (RUNDIR is cleared first: use a new folder, never DIR or the .swn's folder).
- **Standalone CLI tools**: `swangen spec.yaml -o out.swn` (or
  `python -m swangen ...`) to generate a `.swn` directly, and
  `swancheck check RUN_DIR --case NAME [--ref REF_DIR]` (or
  `python -m swancheck ...`) to verify a run against SWAN test-bench references.
- **Meshes**: `swanagent mesh build REQUEST -o DIR` builds only the mesh;
  `swanagent mesh check FILE` checks any Triangle, Easymesh or `fort.14` mesh against SWAN's
  rules; `swanagent mesh plot FILE -o mesh.png` shows sizes, angles and valence. Reuse a mesh
  with `domain.mesh.file`.
- **Not supported by the request format**: wave setup on
  lon/lat grids, and setup, diffraction or nests on unstructured meshes. If asked for an unsupported option, state the limit and offer
  the closest supported alternative, a direct `swangen` spec, or a raw `.swn` file.
