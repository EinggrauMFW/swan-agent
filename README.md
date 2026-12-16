# swan-agent

Run the [SWAN](https://swanmodel.sourceforge.io/) spectral wave model from a short YAML
request and get back a checked run and a plain wave summary (Hs, period, direction) at the
points you care about. Built to be driven by an AI assistant (Claude, Antigravity) through the
included skills, but it is an ordinary Python package and CLI.

```
site request (YAML) --swanagent.request--> swangen spec --swangen--> .swn --swan_runner--> SWAN 41.51
      --swancheck--> PASS / WARN / FAIL --swanagent.summary--> Hs, period, direction at your points
```

| Package | What it does |
|---|---|
| `swanagent` | The pipeline and CLI: request -> spec -> run -> check -> summary; data providers (depth, wind, boundary waves); benchmark harness |
| `swangen` | Writes a SWAN command file (`.swn`) from a YAML spec, in SWAN's command order, and validates it against the user manual |
| `swan_runner` | Runs `swan.exe` the way `swanrun` does and parses `.prt`, TABLE and SPEC output |
| `swancheck` | Checks a run: normal end, errors, convergence, outputs present, and Hs/Tm01 vs reference, analytical or buoy data |

**New here?** [docs/cheatsheet.md](docs/cheatsheet.md) lists every workflow with an example request,
the command, its inputs and outputs, and where it runs.
[docs/methods.md](docs/methods.md) gives the method behind each workflow (equations, defaults,
primary references, and where the code departs from the papers).

**Example output:** a full site report for Pelabuhan Ratu, West Java
([PDF](docs/examples/pelabuhanratu/report.pdf), [Markdown](docs/examples/pelabuhanratu/report.md)):
wave climate, 100-year design waves and water levels, wave energy, longshore drift and breakwater
overtopping, every number traced to the run that produced it. It is a demonstration built from
open global data with no local measurements and guessed structure and beach inputs, so it is not
for design.

> **Status: research and demonstration tool, not for engineering design.** swan-agent sets up
> and checks SWAN runs; it does not replace a coastal engineer's judgement. Its checks are the
> SWAN test bench (analytical cases and the Haringvliet buoys) and, for real sites, offshore
> satellite altimetry at one site (Pelabuhan Ratu, Jan-Mar 2024). It has not been calibrated
> against a wave buoy, tide gauge or survey at any real site. Inputs you do not give are
> guessed and marked as such in every output. Check the results before you rely on them;
> the software comes with no warranty (see [Licence](#licence)).

> **Tell the agent what you are really working on.** Without full context the agent fills
> every gap with open global data and code defaults: global bathymetry (GMRT about 61 m,
> GEBCO about 450 m), ERA5 waves and wind, a global tide model, a 0.3 mm grain size, a 1:20
> beach, guessed structure crests. The run still works and the guesses are listed, but the
> numbers answer a generic question, not yours. Before your first request, fill in
> [docs/kb/guides/project-context-template.md](docs/kb/guides/project-context-template.md)
> (purpose, site and key points, project stage and structures, standards and criteria, the
> data you have) and give it to the agent. See a [filled example](docs/examples/project-context-pelabuhanratu.md)
> and, for every workflow, which high-resolution or measured inputs make results reliable
> and what the agent falls back to: [docs/kb/guides/project-context.md](docs/kb/guides/project-context.md).

## Install

Everything runs on your own computer (Windows, Linux or macOS): SWAN, data downloads,
figures and long jobs. Needs Python 3.10+ and git. One command after the clone sets up the rest:

```bash
git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
python -m venv .venv               # optional but recommended: keeps the packages separate
#   then activate it: .venv\Scripts\activate (Windows) or source .venv/bin/activate (Linux/macOS)
python scripts/setup.py            # python3 on Linux/macOS; add --spectra for the CDS packages
```

Then try the demo, a 4 km sloping beach with a 2 m swell (about 10 seconds):

```bash
python -m swanagent request examples/sloping_beach.yaml -o runs/beach
```

It prints `PASS`, Hs, period and direction at three points and along a transect, the
assumptions it made, and draws five figures in `runs/beach/figures/`.

It pip-installs the package with its extras, then runs `python -m swanagent setup`, which

1. downloads and installs the official SWAN 41.51 build for your system when no working SWAN
   is found (asks first; `--yes` skips the question): the Windows installer
   (`SWAN-41.51-Windows.exe`, then the gfortran/OpenMP runtime DLLs it lacks, from MSYS2),
   or the prebuilt Linux x86-64 / macOS Intel / macOS Apple Silicon tarball, unpacked to
   `~/.local/share/swanagent` (where swanagent looks; on macOS it also needs Homebrew's gcc
   runtime, which setup adds with `brew install gcc`);
2. runs a 2-second test case and a small benchmark with a known answer (SWAN test A21:
   shoaling on a slope, Hs against linear wave theory, a few seconds);
3. checks your Copernicus CDS key if you have one (`~/.cdsapirc` or `CDSAPI_KEY`): that
   the CDS accepts it and that the ERA5 licence is accepted. The key is never printed or
   copied. Only ERA5 2D spectra and GTSM surge need it.

To add your key: make a free account at the [CDS](https://cds.climate.copernicus.eu),
copy the Personal Access Token from your profile page, accept the ERA5 licence once (the
Download tab of the ERA5 dataset page), then in your own terminal

```bash
python -m swanagent setup --cds-key      # asks for the token with hidden typing, writes ~/.cdsapirc, tests it
```

or write `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc` on Windows) yourself with the two lines
`url: https://cds.climate.copernicus.eu/api` and `key: <your token>`, or set `CDSAPI_KEY`.

It ends with an OK / MISSING / FAIL line per step and what to do about each. Run it again any
time; it changes nothing that already works. Other forms:

```bash
python -m swanagent setup --check                  # report only, install and run nothing
python -m swanagent setup --swan-from FILE         # offline: a SWAN installer or tarball you downloaded
                                                   # (swan4151.tar.gz source is built with build_swan.sh)
python -m swanagent setup --swan-from conda        # conda-forge swan (Linux, Intel macOS)
SWAN_REPO=... python -m swanagent setup --bench full   # also the 12 SWAN test-bench runs (~8 min)
python -m swanagent doctor        # later: finds SWAN, runs the 2-second test case
```

`python -m swanagent` works everywhere; the plain `swanagent` command needs pip's script
folder on `PATH`, which the Microsoft Store Python on Windows does not set up.

### SWAN itself

SWAN is not bundled; `swanagent setup` gets it from the [SWAN download page](https://swanmodel.sourceforge.io/download/download.htm)
for you. By hand:

- **Windows:** run the installer `SWAN-41.51-Windows.exe`. It installs an OpenMP `swan.exe`
  to `%LOCALAPPDATA%\Programs\swan` (where swanagent looks) but not the gfortran runtime DLLs
  it needs, so it stops at once with status 0xC0000135. `python -m swanagent doctor --fix-dlls`
  downloads the MSYS2 ucrt64 runtime packages (libgfortran, libgomp, libwinpthread and their
  dependencies, a few MB from [repo.msys2.org](https://repo.msys2.org/mingw/ucrt64/)) and
  copies their DLLs next to `swan.exe`. A `swan.exe` under Program Files needs an
  administrator shell for that.
- **Linux / macOS:** `swanagent setup` unpacks the official prebuilt tarball (Linux x86-64,
  macOS Intel or Apple Silicon). On other systems, or to build it yourself, build from the
  source `swan4151.tar.gz` with `gfortran`, `make` and `perl` (`apt install gfortran make
  perl`, or `brew install gcc`):

  ```bash
  scripts/build_swan.sh swan4151.tar.gz omp      # OpenMP; no 2nd argument = serial, 'mpi' = MPI
  ```

  This installs `swan.exe` to `~/.local/share/swanagent/bin/` (or `$SWANAGENT_HOME/bin`).
  The runtime libraries come with gfortran.
- Anywhere: a `swan.exe` on your `PATH`, or `SWAN_EXE=/path/to/swan.exe`.

Tested with SWAN 41.51AB built with gfortran 13 on Ubuntu 24.04, and with the official
Windows installer plus the MSYS2 gcc 16 runtime on Windows 11.

OpenMP uses every core by default; `--threads N` on `request`, `run`, `swn`, `batch` and
`doctor` sets the number.

**MPI** (big grids, many-core servers, clusters): `python -m swanagent setup --mpi --yes`
builds SWAN with MPI (none of the official downloads is) into
`~/.local/share/swanagent/mpi/bin/`, linked with Metis when found so unstructured meshes run in
parallel too, and tests it on 2 processes. Needs gfortran and Open MPI or MPICH on Linux
(`sudo apt install gfortran make perl openmpi-bin libopenmpi-dev libmetis-dev`), `brew install
gcc open-mpi metis` on macOS, MSYS2 + Microsoft MPI on Windows (setup installs the packages).
Then add `--mpi N` to any run command (`--machinefile HOSTS` for several machines). Many
separate runs over several servers: `swanagent batch LIST -o OUT --shard K/N` on server K.
See [docs/kb/guides/parallel-runs.md](docs/kb/guides/parallel-runs.md).

## Use

```bash
swanagent request examples/sloping_beach.yaml -o runs/beach   # plain request -> run -> report
swanagent spec    examples/sloping_beach.yaml -o tmp/          # show the spec and assumptions only
swanagent run  SPEC.yaml -o runs/x --inputs DIR                # full swangen spec
swanagent swn  FILE.swn  -o runs/x --inputs DIR                # existing command file
swanagent batch runs/requests.txt -o runs/out                  # many requests; rerun to resume
swanagent sweep base.yaml --set obstacles.west_bw.crest=2,3,4 -o runs/sw   # sensitivity sweep + table
swanagent setup [--yes] [--check]                              # first-time setup (SWAN, benchmark, CDS key)
swanagent doctor [--fix-dlls]                                  # check the SWAN install
swanagent summary runs/beach                                   # re-print a report
swanagent results runs/beach                                   # (re)build results.csv/.parquet
swanagent plot runs/beach                                      # (re)draw the figures of a run
swangen spec.yaml -o out.swn                                   # just write the .swn
swancheck check RUN_DIR --case refrac --ref REF_DIR            # just check a run
```

Every run folder ends with `outcome.json` (all stages, machine readable) and `report.txt`,
and `results.parquet` (with pyarrow) or `results.csv` plus `results_meta.json`: every point,
transect and map value of every grid, one row per location and time (columns `grid`, `kind`,
`location`, `name`, `time`, then `xp`, `yp`, `dep`, `hs`, `tps`, `tm01`, `dir` ...). Load it
with `swanagent.results.load(RUNDIR)` (pandas); `swanagent results RUNDIR` rebuilds it for
older runs.
Exit code 1 when anything failed; `--json` prints the outcome instead of the text.
From Python: `from swanagent.pipeline import run_request, run_spec`.

### Request format

```yaml
name: beach1                       # <= 16 chars, used for file names
domain: {origin: [0, 0], length: [4000, 2000], resolution: 50, angle: 0}   # metres
bathymetry: {slope: {start: 20, end: -2, axis: x}}   # or {depth: 15}, {file: {...}}, {esri: grid.asc}, {gebco: gebco.nc}
water_level: 0.3                   # optional, m above datum; or tide, see below
waves: {hs: 2.0, tp: 10, dir: 250, spread: 25, gamma: 3.3, sides: auto}   # or {file: spectra.bnd}
wind: {speed: 12, dir: 260}        # optional
physics: coastal                   # coastal | ocean | swell | propagation | a swangen physics dict
points: [{name: P1, x: 2000, y: 1000}]
transects: [{name: T1, start: [0, 1000], end: [4000, 1000], n: 80}]
map: true                          # whole-grid table, for the maps
zones: [{name: basin, polygon: [[100, 100], [900, 100], [900, 600]]}]   # optional: Hs mean/p90/max per polygon
spectra: 2d                        # point spectra: 2d (default, for polar plots) or 1d
energy: true                       # optional: add Te (TMM10) and TRANSP for wave power
```

Directions are nautical, *coming from*, clockwise from north. Depth is positive below
datum, negative on land. Every choice the builder makes (grid, spectral grid, boundary
sides, physics, time step, scheme) is listed as an `assumption:` line in the report.
Relative file paths are read from the request file's folder.

`zones` (top level or in a nest) are named polygons in the grid's coordinates (a corner list,
several, or a GeoJSON file): the report gives each one's mean, 90th percentile and maximum
Hs over the wet map cells inside it, and where the maximum is (time-varying runs also the
highest zone mean and when). One output point can mislead in a basin; a zone mean does not.
Zones switch the map output on for their grid.

#### Lon/lat (spherical) grids

```yaml
coordinates: spherical
domain: {origin: [105.8, -7.7], length: [1.1, 0.9], resolution: 0.01}   # degrees; or resolution_m: 1000
bathymetry: {esri: {path: data/gmrt.asc, stride: 2}}   # ESRI ASCII elevation (GMRT, GEBCO export), positive up
  # or {gebco: {path: data/gebco.nc, stride: 1, tid: data/gebco_tid.nc}}   # GEBCO NetCDF (cropped, optional TID summary)
points: [{name: PORT, lon: 106.535, lat: -6.9997}]     # lon/lat or x/y
```

`resolution_m` converts metres to degrees at the domain's mid latitude. Spherical regular
grids are unrotated (Cartesian regular grids may set `angle`, and `type: curvilinear`
domains work in either coordinate system).

#### Time-varying (non-stationary) runs

Add a `time` block; wind and boundary waves may then change in time.

```yaml
time:
  start: 2024-03-08T00:00          # UTC
  end: 2024-03-14T00:00
  step: 20 min                     # computational step (default 10 min; bare numbers are minutes)
  output: 1 hr                     # points and transects (default 1 hr)
  map_output: 6 hr                 # map (default 3 hr; maps get big)
  nest_output: 1 hr                # boundary spectra for nests (default = output)
  spinup: true                     # stationary run at the start time first (default)
wind: {series: [{time: 2024-03-08T00:00, speed: 5, dir: 250}, {time: 2024-03-09T00:00, speed: 15, dir: 270}]}
  # or {speed: 12, dir: 260}              constant
  # or {series: wind.csv}                 CSV with columns time,speed,dir (uniform in space)
  # or {era5: data/era5.nc}               ERA5 hourly 10 m wind on its own grid (pip install .[era5])
waves: {series: [{time: 2024-03-08T00:00, hs: 1.0, tp: 8, dir: 260, spread: 25}, ...], sides: auto}
  # or {hs: 2, tp: 10, dir: 250}          constant
  # or {series: waves.csv}                CSV with columns time,hs,tp,dir[,spread]; TPAR file on all open sides
  # or {era5: data/era5.nc, spacing: 0.25, sides: [S, E, W]}
  #                                       ERA5 Hs/Tp/mean dir/spread every `spacing` deg along the open sides
  # or {era5_spectra: data/spec.grib, spacing: 0.25, sides: [S, E, W]}
  #                                       ERA5 2D spectra (30 freq x 24 dir) at the same points, one SWAN
  #                                       spectral file each: keeps swell + wind sea apart (pip install .[spectra])
  # or {ww3: data/ww3.nc, spacing: 0.25, sides: [S, E, W]}
  #                                       WAVEWATCH III 2D spectra (NetCDF or ASCII transfer file): converts
  #                                       frequency/direction conventions (going-to -> nautical coming-from)
  #                                       and m2/Hz/rad -> m2/Hz/deg into one .sp2 per point (also works stationary)
  # sides: auto = sides facing the (Hs-weighted mean) wave direction, or a list
```

Series are interpolated linearly in time (directions as vectors) onto their smallest step
and must cover the whole run. Tables get a `TIME` column; the report shows the last time
step plus, for each point, the highest Hs of the run and when it happened. When the
Courant number (deep-water group speed x step / cell size) is above ~10 the builder picks
the first-order `PROP BSBT` scheme, because SWAN 41.51 stops on its default higher-order
scheme there; a shorter `step` keeps the higher-order scheme.

#### Water level and tide

The still-water level is added to the depth everywhere (positive up, metres relative to
the bathymetry's datum). A run reports `WATLEV` in its tables whenever the level changes.

```yaml
water_level: 0.3                         # constant (SET LEVEL); also {level: 0.3}
water_level: {series: [{time: 2024-03-08T00:00, level: 0.4}, {time: 2024-03-08T01:00, level: 0.6}, ...]}
  # or {series: tide.csv}                 CSV with columns time,level: one level for the whole grid
water_level: {grid: data/tide.nc, var: zeta}
  # netCDF with dims time and lat/lon (or y/x): a level that changes in time and space
water_level: {stofs: htp, file: data/stofs_htp.nc}
  # NOAA STOFS-2D-Global from AWS Open Data (no key): htp = astronomical tide,
  # cwl = tide + storm surge, swl = surge only; downloaded once to `file` (pip install .[tide])
  # add offset: 0.2 to any of these to raise the level by a constant
```

Series and grids need a `time` block and must cover the run; they are passed to SWAN as
`INPGRID WLEVEL ... NONSTAT` (series on one cell over the grid, grids cropped to the grid
plus one cell; SWAN interpolates in space and time). Nested grids get the same water level.

STOFS-2D-Global is NOAA's global ADCIRC tide and surge model (about 1-5 km near most
coasts, hourly, from 2023). Its levels are relative to the model's mean sea level, which is
close to the mean sea level of GMRT/GEBCO bathymetry. Its `cwl` carries a steady offset of
some tens of centimetres in places (sea-level anomaly); `htp` is the safer choice for tide
alone. For dates before 2023 use another tide model (e.g. pyTMD with TPXO, FES or GOT
files) and pass its output as a `series` or `grid`. Get a STOFS grid by hand with
`python -m swanagent.fetch tide --bbox LON0 LAT0 LON1 LAT1 --start .. --end .. -o tide.nc`.

Example: `examples/pelabuhanratu_tide.yaml`.

#### Ambient currents

Currents can be supplied as a constant vector, a time series, or a 2D/3D netCDF grid; SWAN
receives `INPGRID CURRENT` + `READINP CURRENT`, tables add `VEL`, and nested grids inherit the
same current field:

```yaml
currents: {u: 0.5, v: 0.0}                              # constant east/north m/s
currents: {speed: 0.8, dir: 90}                         # constant m/s, going-towards (deg CW from N)
currents: {series: currents.csv}                        # CSV with time,u,v or time,speed,dir
currents: {grid: data/currents.nc, u_var: u, v_var: v}  # 2D static or 3D time-varying netCDF
```

For `currents`, `dir` uses the oceanographic **going-towards** convention (unlike waves and
wind, which are coming-from).

#### Vegetation, mud and sea ice

```yaml
vegetation:                              # VEGE (+ INPGRID NPLANTS when spatial)
  height: 0.8                            # m; or layers: [{height, diameter, nstems, drag}, ...]
  diameter: 0.01                         # m (or diamtr)
  nstems: 100                            # integer stems/m2 (or multiplier when gridded; default 1)
  drag: 1.0                              # Cd; method: suzuki (1, default) or jacobsen (2, single layer)
  # zones: [{box: [400, 0, 1600, 1000], nstems: 100}]    # or polygon: [[x,y],...] / GeoJSON
  # grid: data/nplants.nc                # 2D/3D netCDF (optional var); or file: {path, origin, cells, spacing}

mud:                                     # MUD (+ INPGRID MUDLAYER when spatial; Ng 2000)
  layer: 0.5                             # m (or thickness); omit when using grid/file/zones
  rhom: 1300                             # kg/m3 (default 1300); viscm: 0.0076 m2/s (default 0.0076)
  # zones: [...]  or  grid: data/mud.nc  or  file: {...}

ice:                                     # ICE / INPGRID AICE+HICE + SICE
  aice: 0.8                              # 0..1 (or {grid: ..., var: ...} or {file: {...}})
  hice: 0.5                              # m (required for d15/m18/r21b; optional for r19)
  method: d15                            # r19 (default Meylan 2014) | d15 | m18 | r21b
  # chf: 0.1  (d15/m18/r21b), npf: 4.5 (r21b), coeffs: [c0..c6] (r19), icewind: 0|1
  # or grid: data/seaice.nc  or  zones: [{box: [...], aice: 0.8, hice: 0.5}]
```

Top-level `vegetation`, `mud`, and `ice` propagate to nested grids (or a nest can override
them, or pass `false` to disable). Tables automatically gain `DISVEG` (`+ NPLANTS` when
gridded), `DISMUD`, and `AICE` / `HICE` / `DISICE`.

#### Breakwaters, diffraction and wave setup

```yaml
obstacles:                               # lines that block, pass or reflect waves (OBSTACLE)
  - name: south_arm
    line: [[106.5332, -7.0217], [106.5401, -7.0264], [106.5434, -7.0256]]   # x,y or lon,lat corners
    transmission: 0.0                    # share of Hs let through (default 0 = blocks all);
                                         # or: transmission: goda, crest: 2.5 (crest m above datum)
                                         # or: transmission: dangremond, crest: 2.5, slope: 30, width: 5
                                         # or TRANS1D: {freqs|periods: [...], values: [...]} / {file: kt.csv} / [k0..kmsc]
                                         # or TRANS2D: {dirs: [...], freqs|periods: [...], values: [[...]]} / {file: kt2d.csv}
    reflection: 0.3                      # share of Hs reflected (default 0; Kr^2 + max(Kt)^2 <= 1); diffuse: true for RDIFF
    estimated: true                      # position not surveyed: marked in the report and dashed on maps
    note: "OpenStreetMap way 705330571"
diffraction: true                        # DIFFRAC, with smoothing; or a dict {idiffr, smpar, smnum, cgmod}
setup: true                              # wave-induced setup (SETUP); cartesian grids only
```

All three work at the top level (every grid) and inside a nest (that nest only; a nest gets
the top-level obstacles that cross it plus its own). Obstacles go only into the grids they
cross. Corners that sit on a computational grid line are moved a quarter cell off it: SWAN
applies the transmission twice to a line lying along a grid line (0.2 becomes 0.04).
`diffraction: true` adds SWAN's smoothing (`DIFFRAC 1 0.2 n 1`, n from the wavelength and
cell size) and, in stationary runs, under-relaxation (`NUM STOPC STAT 50 0.01`): without
them SWAN's diffraction did not converge in our tests and grew spikes at grid edges. Cells
should be L/10 to L/5 near breakwater tips; the report says when they are coarser. Setup
adds `SETUP` to every table; SWAN sets it to zero at the deepest grid point, computes it for
open coasts only (not lakes or closed basins), and not on lon/lat grids, so the builder
refuses `setup` with `coordinates: spherical`. It runs with the OpenMP build (same result as
serial in our test) but not with MPI.

The checker reports Hs on both sides of every obstacle (`obstacle:<name>`, WARN when the line
has no visible effect, which happens when it misses the wet grid lines) and the setup range
(`setup:<table>`). Maps draw the obstacles; `obstacles_zoom.png` is a close-up around them,
`obstacles_transmission.png` plots `TRANS1D`/`TRANS2D` $K_t(f, \theta)$ curves/heatmaps when used,
and `setup_map.png` maps the setup. Nests can hold their own `nests` (bay, harbour, port).
`scripts/compare_obstacles.py` compares runs with and without the obstacles.

Validated against reference solutions on synthetic cases: [docs/kb/coastal-structures.md](docs/kb/coastal-structures.md).
Examples: `examples/pelabuhanratu_port.yaml` (PPN Palabuhanratu fishing port, ~7 m grid,
documented basin depths) and `examples/pelabuhanratu_pltu.yaml` (the coal power plant
harbour 3.5 km south, breakwaters from OpenStreetMap).

#### Harbour-scale bathymetry

Global grids (GMRT ~60-120 m, GEBCO ~450 m) do not know a dredged basin, an entrance
channel or where a mole ends. On a fine nest, resample the elevation grid and correct it:

```yaml
bathymetry:
  esri: {path: ../data/gmrt.asc}
  resample: 0.00003                        # degrees; interpolated onto this grid over the nest
  edits:                                   # applied in order, each listed in the report
    - {name: spike, polygon: [[lon, lat], ...], mode: fill}     # replace by the depths around it
    - {name: land, land: ../data/land.geojson, min_depth: 0.5, slope: 0.02}
    - {name: basin, polygon: [[lon, lat], ...], depth: 3.0}     # set the depth (m below datum)
    - {name: channel, polygon: [[lon, lat], ...], depth: 5.0, mode: min}   # deepen to at least
```

`land` makes the cells inside dry and gives sea cells that the source grid has dry (its
shoreline is often 100 m off at this scale) `min_depth + slope x distance to land`.
`python -m swanagent.fetch osm-land --bbox ... -o land.geojson` writes the land polygons
from the OpenStreetMap coastline. Polygons are corner lists or GeoJSON files.

#### Nested grids

```yaml
nests:
  - name: harbour                  # <= 16 chars; becomes a sub-folder of the run folder
    domain: {origin: [14000, 3000], length: [4000, 4000], resolution: 100}
    bathymetry: {...}              # optional, default: the main grid's
    physics: coastal               # optional, default: the main grid's
    points: [...]                  # outputs of the nested run
    transects: [...]
    map: true
```

For regular grids and rectangular-bounded curvilinear nests on a regular parent, the coarse run
writes 2D spectra along each nest's outline (`NGRID` + `NESTOUT`); for curved/warped curvilinear
nests (`type: curvilinear` with `corners`, `x`/`y`, or external `.grd` files) or curvilinear
parents, it writes 2D spectra around the nest perimeter (`POINTS` + `SPECOUT`). Each nested
run reads those spectra (`BOUN NEST`) with the same wind, times, water levels, currents, and
physics. Cartesian domains and nests may be rotated (`angle`), and curvilinear domains accept
`file`/`read` (SWAN `READGRID COOR`), inline `x`/`y`, 4 `corners` (`[SW, SE, NE, NW]`), or
`origin`/`length` with `stretch: [rx, ry]`. Nests must lie inside the parent grid and have
cells no larger than the parent's. After each nested run the agent compares Hs on the nest's
outer ring with the coarse run's map at the same times (`nest_boundary` check via
`swancheck.checks.nest_consistency`, handling unrotated, rotated, and curvilinear grids; WARN
above a 10% median difference). The report has one section per run; the overall status is the
worst of them. Example: `examples/storm_nested.yaml` (12-hour synthetic storm, about 2 minutes).

#### One unstructured mesh instead of nests

`domain.type: unstructured` builds a triangular mesh from the request (needs
`pip install -e ".[mesh]"`, or `python scripts/setup.py --mesh`): the coastline from Overture
Maps (OpenStreetMap land, downloaded once), a user GeoJSON, GSHHG or the 0 m depth contour,
cleaned so the mesher can use it; element sizes from the distance to the coast, the change in
wavelength and local zones; a Triangle mesh checked against SWAN's rules (angles under 143°,
4–10 triangles per vertex); depths at the nodes; and boundary markers so the usual `waves.sides`
work. Every removal (a mole or channel narrower than an element, a tiny island) is listed in
`mesh/mesh_report.md`.

```yaml
domain:
  type: unstructured
  origin: [105.8, -7.7]
  length: [1.1, 0.9]
  mesh:
    coastline: {source: overture}
    open_sides: [S, E, W]
    size: {coast: 1100, max: 1100,              # metres
           zones: [{name: harbour, polygon: [[106.38, -7.13], [106.60, -7.13], [106.60, -6.94], [106.38, -6.94]], coast: 165}]}
```

`swanagent mesh build REQUEST -o DIR` builds only the mesh, `swanagent mesh check FILE` checks
any Triangle, Easymesh or `fort.14` mesh, and `swanagent mesh plot FILE -o mesh.png` draws it.
SWAN does not allow wave setup, diffraction or nests on meshes. Example:
`examples/pelabuhanratu_mesh.yaml`; method, limits and results:
[docs/kb/meshing.md](docs/kb/meshing.md).

### Figures

With matplotlib installed (`pip install "swan-agent[plot]"`), every run draws its figures
into `RUNDIR/figures` (nested runs into their own sub-folder) and lists them in the report.
`--no-plot` skips them; `--no-animation` and `--no-3d` skip the two slower ones.

| figure | needs | shows |
|---|---|---|
| `hs_map_peak.png` | `map` | Hs (viridis, m) at the peak time, mean-direction arrows (where waves go), coastline, depth contours, output points, nest outlines |
| `hs_map_max.png` | `map`, `time` | highest Hs in every cell over the run |
| `hs_map_nested.png` | `map`, `nests` | the nested grids' finer Hs drawn over the coarse map, same colour scale |
| `hs_animation.gif` | `map`, `time` | Hs and direction at every map time, one fixed colour scale |
| `hs_3d.png` | `map` | 3D seabed relief (to 200 m depth) painted with Hs at the peak time |
| `timeseries.png` | `points`, `time` | Hs, peak period and direction (dots, so 0/360 does not jump); the deepest point dashed grey as offshore reference |
| `spectra_polar.png` | `points` | directional spectrum at each point at the peak time (angle: direction, rings: period, log colour) |
| `spectra_1d.png` | `points` | E(f) at each point at the peak time |
| `spectrogram.png` | `points`, `time` | E(f, t) per point: swell arrivals and wind-sea growth |
| `transect_<name>.png` | `transects` | Hs along the line (peak time and run maximum) above the depth profile |
| `transect_<name>_time.png` | `transects`, `time` | Hs along the line against time |
| `bench_analytic.png`, `bench_measured.png` | benchmark run | SWAN vs analytical solution; SWAN vs buoys with 1:1 line, bias, RMSE, scatter index |

"Peak time" is the map (or point) output time with the highest mean Hs. Map figures
(`hs_map_peak.png`, `hs_map_max.png`, `hs_map_nested.png`, `hs_animation.gif`, `hs_3d.png`)
render unrotated regular grids, rotated regular grids, curvilinear `COMPGRID` outputs, and
unstructured triangular meshes (`fort.14`, Triangle `.node`/`.ele`, Easymesh `.n`/`.e`,
`BLOCK ... .mat`, or nodal tables via Delaunay fallback with spatially thinned arrows).

#### Check against satellite altimetry

`swanagent validate RUNDIR` compares the run's Hs map with significant wave height measured
by satellite radar altimeters along their tracks (lon/lat runs with a map table). It
downloads the IMOS / Ribal & Young multi-mission altimeter database from AWS S3 (all
missions since 1985, calibrated against buoys, no key), matches each altimeter point to the
model in space and time, and writes `RUNDIR/validation/`: `altimetry.md` (bias, RMSE,
scatter index, correlation, per pass), `stats.json`, `colocated.csv` and three figures
(scatter, track map coloured by model minus altimeter, Hs along each pass).
`--era5 auto` (or an ERA5 file) also scores the ERA5 forcing at the same points, which shows
whether SWAN improves on its own boundary data. Altimeter points within 15 km of the coast
(`--min-coast-km`) are drawn but not scored, since land spoils the radar echo. Several run
folders (e.g. consecutive months) are scored together. Details: [docs/kb/validation.md](docs/kb/validation.md).

#### Data downloads

`python -m swanagent.fetch era5|era5-record|gmrt|tide|altimetry|osm-land|landcover` downloads the open
data a request needs (ERA5 from ARCO on Google Cloud, GMRT, NOAA STOFS and IMOS altimetry
on AWS, the OpenStreetMap coastline, Overture Maps land cover such as mangroves on AWS), no keys. `fetch era5-spectra` gets ERA5 2D wave
spectra from the Copernicus CDS and needs your own free CDS key in `~/.cdsapirc`
(`%USERPROFILE%\.cdsapirc` on Windows) or the `CDSAPI_KEY` environment variable; see
<https://cds.climate.copernicus.eu/how-to-api>. CDS requests queue for an hour or more, and
a rerun picks up the same queued jobs.

#### Sensitivity sweeps

`swanagent sweep BASE.yaml --set PATH=V1,V2,... -o OUT` writes one variant request per value
to `OUT/variants/`, runs them through `swanagent batch` (so a stopped sweep resumes; `--jobs`,
`--threads`, `--redo` as there) and compares Hs, period and direction at every output point
of every grid in `OUT/sweep.md`, `OUT/sweep.csv` and `OUT/sweep.json`, with the change from
the first variant. A path step is a key, a list index (`obstacles.0`) or an item's `name`
(`obstacles.west_bw`, `nests.harbour`); a path that only one nest has is found in that nest.
Several `--set` give every combination (`--zip` pairs them). `--dry-run` only writes the
variants.

#### Long and many runs

`swanagent batch LIST.txt -o runs/out` runs every request listed (one path per line, `#`
comments) into `runs/out/<file stem>`, one line per finished run in `runs/out/batch.log`.
Requests that finished (`batch_done.json` in their folder) are skipped, so the same command
resumes after a stop or a reboot. `--jobs N` runs N at a time with the cores split between
them; `--mpi P` runs each on P MPI processes; `--shard K/N` runs only requests K, K+N, ... so
N servers can share one list. To keep it going after you close the terminal:

```powershell
# Windows
Start-Process python -ArgumentList '-m','swanagent','batch','runs/requests.txt','-o','runs/out' -WindowStyle Hidden -RedirectStandardOutput runs/batch.out -RedirectStandardError runs/batch.err
taskkill /T /F /PID (Get-Content runs/out/batch.pid)      # stop it, SWAN included
```

```bash
# Linux / macOS
nohup python3 -m swanagent batch runs/requests.txt -o runs/out > runs/batch.out 2>&1 &
```

The computer must not go to sleep meanwhile.

Optional: `.github/workflows/site-run.yml` runs the same kind of `runs/` folder on GitHub's
runners when you push it on a `run/<anything>` branch, for when your machine cannot stay on;
see [docs/site-runs.md](docs/site-runs.md).

#### Design waves (1-, 10-, 50-, 100-year Hs)

`swanagent.extremes` fits annual maxima (GEV) and storm peaks over a threshold (GPD) with
bootstrap intervals and draws a return-level plot (`pip install -e ".[extremes,plot]"`).
`scripts/design_waves.py` takes a 40+ year ERA5 record (`python -m swanagent.fetch
era5-record`), runs SWAN only for a selection of its storms (`swanagent batch`), fits an
offshore-to-nearshore transfer per point and gives design values at every output point;
see [docs/kb/design-waves.md](docs/kb/design-waves.md). `scripts/design_waves.py water-levels` adds
tide (harmonic fit to STOFS) and surge (GTSM reanalysis, `python -m swanagent.fetch gtsm`, CDS
key) to every storm and reports extreme still water levels.

#### Wave energy resource

`swanagent.energy` computes wave power (kW/m) from Hs and the energy period Te, from a SWAN
or ERA5 spectrum, or from SWAN's TRANSP output, and the resource statistics: Hs-Te and
Hs-Tp occurrence and energy tables (IEC bins), monthly and seasonal means with their
year-to-year range, exceedance curves, the directional distribution and the trend of the
annual means. `scripts/wave_energy.py` runs it on an ERA5 record (`python -m swanagent.fetch
era5-record --every 3 --vars hs,te,tp,dir`) and turns the record into a set of stationary
SWAN sea states whose runs give mean power maps (year, season, month) and nearshore
statistics at every output point. `energy: true` in a request adds TMM10 and TRANSP to the
outputs. See [docs/kb/wave-energy.md](docs/kb/wave-energy.md).

#### Coastal impact: sediment transport, run-up, overtopping

`scripts/coastal_impact.py stations` puts shore stations along a coast (0 m contour or your
polyline) on the 10 m contour and adds them as output points to a site template; the wave
energy sea states (`scripts/wave_energy.py offshore --template`) then carry a 47-year ERA5
record to every station. `coastal_impact.py longshore` gives potential longshore transport
(CERC and Kamphuis; net, gross, monthly, year to year), the closure depth and one-line
shoreline change hotspots (`swanagent.sediment`). `coastal_impact.py overtopping
structures.yaml` gives EurOtop (2018) run-up and mean overtopping of breakwaters, slopes and
vertical walls, and Stockdon run-up on beaches, for design waves and water levels, with the
tolerable limits and a crest-level sensitivity (`swanagent.overtopping`). Inputs the user did
not give (grain size, beach slope, crest level, armour) are marked as guessed in every
output. See [docs/kb/coastal-impact.md](docs/kb/coastal-impact.md).

#### Weather windows and downtime

`swanagent.operations` counts, for operations whose limits you give (Hs, Tp or Te, wind,
direction sector, with their source), the workable hours per month, windows and stoppages,
the share of start times from which an operation of a given length can finish, and the
waiting time, with the spread across years. `scripts/operations.py offshore` runs it on an
hourly ERA5 record; `scripts/operations.py nearshore` runs it at the output points of the
wave-energy SWAN sea states. There are no default limits. See
[docs/kb/operations.md](docs/kb/operations.md) and, for what drives downtime in each ocean,
[docs/kb/guides/weather-windows-global.md](docs/kb/guides/weather-windows-global.md).

## Use it from an AI assistant (Antigravity, Claude and others)

Seven skills tell an assistant how to turn a plain-language ask ("what are the waves at the
harbour mouth for a 3 m swell from the south-west?") into a run and report the result with
its assumptions. They live in one place, `.agents/skills/`, in the open `SKILL.md` format
that Antigravity and Claude both read:

| Skill | Use it for |
|---|---|
| `.agents/skills/swan-wave-model/` | Run SWAN from a plain-language request, check the run, show figures, long batch runs, data downloads. |
| `.agents/skills/swan-design-waves/` | 1-, 10-, 50- and 100-year design wave heights offshore and nearshore (ERA5 record, GEV/GPD, SWAN storm transfer). |
| `.agents/skills/swan-wave-energy/` | Wave energy resource: wave power statistics, occurrence tables, monthly and seasonal means, exceedance, SWAN power maps. |
| `.agents/skills/swan-coastal-impact/` | Longshore sediment transport and shoreline change hotspots; run-up and overtopping of breakwaters, seawalls and beaches (EurOtop 2018, Stockdon). |
| `.agents/skills/swan-operations/` | Weather windows and downtime: workable hours, windows, operability and waiting time by month, offshore and nearshore, for limits the user gives. |
| `.agents/skills/swan-validate/` | Satellite altimetry validation, coastal-physics checks, SWAN test-bench benchmarks. |
| `.agents/skills/swan-site-report/` | Formal 13-section site report (Markdown, HTML, PDF) aligned with coastal/metocean standards (`docs/report_template.md`), every number traced `[Sn]` and unrun sections marked `Not assessed`. Example: `docs/examples/pelabuhanratu/`. |

- **Antigravity:** open this repository as the workspace; it finds `.agents/skills/` by
  itself. For every workspace on your machine: `python scripts/install_skills.py antigravity`
  (copies them to `~/.gemini/config/skills/`).
- **Claude Code:** `python scripts/install_skills.py claude` (copies them to
  `~/.claude/skills/`).
- **Claude (claude.ai or the desktop app):** `python scripts/install_skills.py zip -o dist/skills`
  writes one zip per skill; upload each under Settings > Capabilities > Skills.
- **Claude Science:** `python scripts/install_skills.py claude-science` writes the zips to
  `dist/claude-science/`; upload each under Settings > Skills > Add skill > Upload a skill
  (or use Import from GitHub). Then follow `docs/kb/guides/claude-science.md`: the app's
  sandbox needs its own Python environment, granted folders, network hosts and the CDS key.
- **Other tools:** `python scripts/install_skills.py PATH/TO/skills`.

Install the package from a clone first (see Install): the skills run `python -m swanagent`
and cite `docs/`, `examples/` and `scripts/` from the clone. Edit a skill only in
`.agents/skills/` and re-run the install command; `tests/test_skills.py` fails if a second
copy appears in the repo or a skill names a file that does not exist.

## Tests and benchmarks

```bash
pytest -q
```

Without SWAN and test data, the generator, request builder, time series, nesting, checker
and figure tests run on synthetic data. Two more groups switch on by themselves:

- with a SWAN executable: three small end-to-end SWAN runs, one of them a 3-hour storm with
  a nested grid;
- with `SWAN_REPO` pointing at a folder holding the SWAN test-case tarballs (`refrac.tar.gz`,
  `shoal.tar.gz`, `slancur.tar.gz`, `ring.tar.gz`, `haringvliet.tar.gz`, `f32harin.tar.gz`,
  from the SWAN test bench, not included here): byte-for-byte `.swn` regeneration of the 11
  test-bench command files and the checker on the reference outputs.

`SWAN_REPO=... swanagent bench -o runs/bench` runs all 12 test-bench runs through the full
pipeline (about 8 minutes). Last result: 10 PASS, 2 WARN, 0 FAIL; see
[docs/kb/validation.md](docs/kb/validation.md). The two warnings are the Haringvliet field runs,
which differ from their 41.41 reference outputs because SWAN changed the GEN3, wind drag and TRIAD
defaults in 41.45; they are within 25% of the buoy measurements.

Two checks guard the written outputs. `python -m swanagent.numcheck REPORT --root DIR` finds
every number a report tags with `[Sn]` in the files its source register names (within the
printed rounding), and fails when a result lists guessed, defaulted or extrapolated inputs that
the report leaves unsaid. `python -m swanagent.refcheck lint` checks that every `verified`
reference in `docs/kb/references.bib` carries a recorded DOI, source or clause check
([docs/kb/guides/references.md](docs/kb/guides/references.md)); it runs in `pytest`.

## Not covered yet

Wave setup on lon/lat grids; wave setup, diffraction and nests on unstructured meshes. A swangen spec (`swanagent run`) or raw `.swn` (`swanagent swn`) can still reach SWAN
features the request format leaves out (including `INITIAL` / `HOTSTART`, 1D mode, unstructured computational meshes, and alternate `GEN`/`FRICTION` formulations), and `swanagent plot` plots unstructured outputs automatically.

## Licence

This repository is licensed under the GNU GPL v3 or later (see `LICENSE`). SWAN is developed
by Delft University of Technology and distributed under its own GPL terms; it is not
included here and runs as a separate program. The swangen specs in `src/swangen/specs/`
describe the SWAN test-bench cases; cite SWAN as its developers ask when you publish results.
