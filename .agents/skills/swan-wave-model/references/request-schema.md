# Site Request YAML Quick Reference

Minimal, self-contained schema for `python -m swanagent request REQUEST.yaml -o RUNDIR`.
Every choice the builder makes is printed as an `assumption:` line in `report.txt`.

## Conventions
- **Directions**: nautical, *coming from*, clockwise from north (0 = N, 90 = E, 180 = S, 270 = W).
- **Depth**: positive below datum, negative on land.
- **Durations**: bare numbers are **minutes** (`step: 20` = `20 min`).
- **Paths**: relative paths resolve from the request YAML's folder.
- **Names**: `name` and nest `name` must be `<= 16` chars (never bare `OFF`, which YAML parses as `false`).

## Core Keys (Stationary Cartesian)

```yaml
name: beach1
domain: {origin: [0, 0], length: [4000, 2000], resolution: 50, angle: 0}
bathymetry: {slope: {start: 20, end: -2, axis: x}}   # or {depth: 15}, {file: {...}}, {esri: grid.asc}, {gebco: gebco.nc}
water_level: 0.3                                      # optional, m above datum
datum: MSL (BATNAS)                                   # optional: vertical datum of depths/levels (else disclosed as not stated)
waves: {hs: 2.0, tp: 10, dir: 250, spread: 25, gamma: 3.3, sides: auto}
wind: {speed: 12, dir: 260}                           # optional
physics: coastal                                      # coastal | ocean | swell | propagation | swangen dict
points: [{name: P1, x: 2000, y: 1000}]
transects: [{name: T1, start: [0, 1000], end: [4000, 1000], n: 80}]
map: true
zones: [{name: basin, polygon: [[x, y], ...]}]   # optional: mean / p90 / max Hs inside each polygon (from the map)
spectra: 2d                                           # 2d (default) or 1d
energy: true                                          # optional: add TMM10 + TRANSP (wave power, swan-wave-energy)
```

## Spherical (Lon/Lat) Real Sites

```yaml
coordinates: spherical
domain: {origin: [105.8, -7.7], length: [1.1, 0.9], resolution_m: 1000}   # or resolution: 0.01 (deg)
bathymetry: {esri: {path: data/gmrt.asc, stride: 2}}
# or GEBCO NetCDF (cropped to domain, positive-down depth, optional TID summary):
bathymetry: {gebco: {path: data/gebco.nc, stride: 1, tid: data/gebco_tid.nc, tid_var: tid}}
points: [{name: PORT, lon: 106.5400, lat: -6.9885}]                       # lon/lat or x/y
```
- Spherical regular grids are unrotated (`angle` is not supported); `type: curvilinear` works in either Cartesian or spherical coordinates.
- `resolution_m` converts metres to degrees at the domain's mid-latitude.
- Both `esri` and `gebco` support `resample` and `edits`. `tid` (separate NetCDF file) and/or `tid_var` (variable name in the GEBCO or TID file) logs a source-type summary to `report.txt`.

## Time-Varying (Non-Stationary) Runs

```yaml
time:
  start: 2024-03-08T00:00      # UTC
  end: 2024-03-14T00:00
  step: 20 min                 # default 10 min; 10-20 min typical
  output: 1 hr                 # points and transects
  map_output: 6 hr             # keep sparse (>= 3 hr) so maps stay small
  nest_output: 1 hr            # boundary spectra for nests (default = output)
  spinup: true                 # stationary run at start time first (default)

wind:
  era5: data/era5.nc           # or {speed: 12, dir: 260}, {series: wind.csv}, {series: [{time, speed, dir}, ...]}
waves:
  era5: data/era5.nc           # or {era5_spectra: data/spec.grib, spacing: 0.25, sides: [S, E, W]}
                               # or {ww3: data/ww3.nc, spacing: 0.25, sides: [S, E, W]}
  spacing: 0.25                # deg along open boundary sides
  sides: [S, E, W]             # or sides: auto
```
- Series CSVs use columns `time,speed,dir` (wind) and `time,hs,tp,dir[,spread]` (waves), and must cover `[time.start, time.end]`.
- `waves.ww3` (or `ww3_spectra`, string path or `{path, var, convention, spacing}`) reads WW3 2D spectral NetCDF (`ww3_ounp` or gridded) and `'WAVEWATCH III SPECTRA'` ASCII files, converting frequencies/directions (`convention: auto | going_to | coming_from | cartesian`, default `auto` -> `going_to` per WW3 standard) and `m2/Hz/rad` (or packed `log10`) to per-point SWAN `.sp2` files (also works in stationary runs for single-time files).

## Water Level & Tide

```yaml
water_level: 0.3                                               # constant (SET LEVEL)
water_level: {series: tide.csv}                                # CSV columns: time,level
water_level: {grid: data/tide.nc, var: zeta}                   # time+space netCDF
water_level: {stofs: htp, file: data/stofs_htp.nc, offset: 0}  # NOAA STOFS-2D-Global (>= 2023)
```
- `stofs`: `htp` = astronomical tide (safer default), `cwl` = tide + surge (may carry a ~tens-of-cm sea-level offset), `swl` = surge only.

## Ambient Currents

```yaml
currents: {u: 0.5, v: 0.0}                                     # constant east/north m/s
currents: {speed: 0.8, dir: 90}                                # constant m/s, going-towards (deg CW from N)
currents: {series: currents.csv}                               # CSV columns: time,u,v OR time,speed,dir (going-towards)
currents: {grid: data/currents.nc, u_var: u, v_var: v}         # 2D static or 3D time-varying netCDF
```
- `dir` for currents follows the oceanographic **going-towards** convention (unlike wave/wind directions which are coming-from). Tables automatically gain `VEL` (`VEL_X`, `VEL_Y`) when `currents` is set, and currents propagate to nested grids.

## Vegetation, Mud & Sea Ice

```yaml
vegetation:                                                    # VEGE (+ INPGRID NPLANTS when spatial)
  height: 0.8                                                  # m; or layers: [{height, diameter, nstems, drag}, ...]
  diameter: 0.01                                               # m (or diamtr)
  nstems: 100                                                  # integer stems/m2 (default 1 when grid/file/zones set)
  drag: 1.0                                                    # Cd; method: suzuki (1, default) or jacobsen (2, single layer)
  # spatial (at most one): zones: [{box|polygon, nstems}], grid: path.nc (+ optional var), or file: {path, origin, cells, spacing}

mud:                                                           # MUD (+ INPGRID MUDLAYER when spatial; Ng 2000)
  layer: 0.5                                                   # m (or thickness); omit when grid/file/zones set
  rhom: 1300                                                   # kg/m3 (default 1300); viscm: 0.0076 m2/s; optional rhow, viscw
  # max_fraction: 0.5                                          # cap layer at this x depth at lowest level (null = no cap)
  # spatial (at most one): zones: [{box|polygon, layer|thickness}], grid: path.nc (+ optional var), or file: {...}

ice:                                                           # ICE / INPGRID AICE+HICE + SICE
  aice: 0.8                                                    # 0..1, or {grid: path.nc, var}, or {file: {...}}
  hice: 0.5                                                    # m (required for d15/m18/r21b; optional for r19), or {grid}/{file}
  method: d15                                                  # r19 (default Meylan 2014) | d15 | m18 | r21b | none
  # optional: chf, npf (r21b), coeffs: [c0..c6] or c0..c6 (r19), icewind: 0|1 (0 scales wind by 1-aice; 1 unscaled)
  # or top-level spatial: grid: seaice.nc (+ aice_var, hice_var)  OR  zones: [{box|polygon, aice[, hice]}]
```
- Top-level `vegetation`, `mud`, and `ice` propagate to nested grids (a nest can also specify its own block, or `false` to opt out).
- Tables gain `DISVEG` (`+ NPLANTS` when `nplants` is spatially varying), `DISMUD`, and `AICE` / `HICE` / `DISICE`.
- `grid` accepts 2D static `(y, x)` or 3D time-varying `(time, y, x)` NetCDF files (3D requires a `time` block). `zones` accept `box: [x0, y0, x1, y1]` or `polygon: [[x, y], ...]` / GeoJSON path.

## Breakwaters, Diffraction & Wave Setup

```yaml
obstacles:
  - name: south_arm
    line: [[106.5332, -7.0217], [106.5401, -7.0264]]   # x,y or lon,lat corners
    transmission: 0.0                                  # 0..1, goda/dangremond (+ crest[, slope, width]),
                                                       # or spectral TRANS1D / TRANS2D (see forms below)
    reflection: 0.3                                    # 0..1; diffuse: true for RDIFF; Kr^2 + max(Kt)^2 <= 1
    estimated: true                                    # mark map-traced/guessed geometry or crest
    note: "OpenStreetMap / estimated crest +3 m"
diffraction: true                                      # DIFFRAC + smoothing (use on L/10..L/5 harbour grid)
setup: true                                            # wave setup (Cartesian grids ONLY, not spherical)
```

- **Frequency-dependent (`TRANS1D`) and 2D (`TRANS2D`) transmission forms** (all coefficients in `0..1`, paths relative to the request file are resolved cleanly):
  - 1D table: `transmission: {freqs: [0.05, 0.25], values: [0.9, 0.1]}` (or `periods:` in s, `kt:`/`coefs:`, or `table: [[freq, kt], ...]`) — sorted and linearly interpolated onto SWAN's `(flow..fhigh, msc + 1)` bins (clamped at ends).
  - Direct 1D bin list: `transmission: [k0, ..., k_msc]` or `{trans1d: [k0, ..., k_msc]}` (exact `msc + 1` length).
  - 2D table: `transmission: {dirs: [240, 270, 300], freqs: [0.05, 0.25], values: [[...], ...]}` (or `periods:`) — interpolated onto SWAN's internal spectral `(dir, freq)` grid (`mdc` circular bins or `mdc + 1` sector bins; nautical coming-from by default).
  - Direct 2D matrix/flat list: `transmission: {trans2d: [[...]]}` (`n_dir x n_freq` or flat `n_dir * n_freq`).
  - CSV file: `transmission: {file: "breakwater_kt.csv"}` (header `freq`/`period` + `kt`/`trans`/`value`/`coef` for 1D, or long-format `dir, freq|period, kt` rectangular table for 2D).
- `reflection > 0` requires a full `CIRCLE` directional grid and `reflection^2 + max(Kt)^2 <= 1`; combine carefully with `freeboard` (SWAN ignores freeboard factors on non-constant transmission).

## Harbour-Scale Bathymetry Edits

Global grids (GMRT ~60-120 m, GEBCO ~450 m) miss dredged basins, channels, and exact shorelines. On a fine nest:

```yaml
bathymetry:
  esri: {path: ../data/gmrt.asc}
  resample: 0.00003                                    # degrees; interpolate onto finer grid
  edits:                                               # applied in order; each logged in report.txt
    - {name: spike, polygon: [[lon, lat], ...], mode: fill}
    - {name: land, land: ../data/land.geojson, min_depth: 0.5, slope: 0.02}
    - {name: basin, polygon: [[lon, lat], ...], depth: 3.0}
    - {name: channel, polygon: [[lon, lat], ...], depth: 5.0, mode: min}
```
- Fetch coastline polygons with `python -m swanagent.fetch osm-land --bbox LON0 LAT0 LON1 LAT1 -o land.geojson`.

## Nested Grids & Numerics

```yaml
nests:
  - name: harbour
    domain: {origin: [106.48, -7.05], length: [0.09, 0.08], resolution_m: 150}
    bathymetry: {...}          # optional; inherits parent bathymetry by default
    physics: coastal           # optional; inherits parent physics by default
    diffraction: true          # optional; enable on fine harbour/port grid
    obstacles: [...]           # optional; inherits crossing top-level obstacles + adds these
    points: [...]
    transects: [...]
    map: true
    zones: [{name: kolam1, polygon: [[lon, lat], ...]}]   # basin stats on this grid (switches map on)
    nests: [...]               # nests can be nested (bay -> harbour -> port)

numerics:
  stat: {mxitst: 50}           # increase stationary iteration cap when accuracy < 99.5%
```
- **Rotated & curvilinear domains/nests**:
  - Cartesian grids and nests accept non-zero `angle` (CCW degrees); parent/child orientation mismatch is checked automatically.
  - Set `domain: {type: curvilinear, cells: [mx, my], ...}` using any of:
    - external SWAN grid file: `file: grid.grd` (or `read: {file, fac, idla, nhedf, nhedvec}`), optional `exception`
    - inline 2D coordinate arrays: `x: [[...]], y: [[...]]` (shape `(my+1, mx+1)`)
    - 4 quad corners: `corners: [[x_sw, y_sw], [x_se, y_se], [x_ne, y_ne], [x_nw, y_nw]]` (+ optional `stretch: [rx, ry]`)
    - graded rectangular box: `origin: [...], length: [...], angle?: 0, stretch: [rx, ry]`
  - Regular and exact-rectangle curvilinear nests inside a regular parent write `NGRID` + `NESTOUT`; warped curvilinear nests or nests inside a curvilinear parent write perimeter `POINTS` + `SPECOUT` (read by `BOUN NEST`). Top-level curvilinear grids emit `BOUN SEGMENT XY`, `INPGRID ... CURVILINEAR`, and `TABLE 'COMPGRID'`.
- **Unstructured meshes** (`docs/kb/meshing.md`; needs `pip install -e .[mesh]`):
  ```yaml
  domain:
    type: unstructured
    origin: [105.8, -7.7]          # or polygon: [[x, y], ...]
    length: [1.1, 0.9]
    mesh:
      coastline: {source: overture}  # overture (default) | osm | gshhg (path) | file (path, GeoJSON) | contour (level)
                                     #   path on overture/osm = cache file to reuse
      open_sides: [S, E, W]          # box sides (polygon: edge numbers) that are open sea; auto = mostly water
      size:                          # metres, also on spherical runs; every default is a heuristic
        coast: 150                   #   size at the shoreline
        max: 2000                    #   largest element
        min: 50                      #   smallest element
        growth: 0.15                 #   size growth with distance from the coast
        wave: {period: auto, change: 0.15}   # wavelength-change criterion; null = off
        shallow: {depth: 5, size: null}      # floor in shallow water (size null = coast); null = off
        grade: 0.2                   #   gradient limit
        zones:                       #   local refinement: polygon or center (problem units) + radius (m)
          - {name: harbour, polygon: [[...], ...], coast: 165}   # coast: only the coast inside the zone
          - {name: port, center: [106.542, -6.989], radius: 1500, size: 40}   # size: the whole zone
        points: 100                  #   size at every output point (optional)
      clean:                         # optional; defaults: islands < (2 coast)^2, moles < coast,
        resolve: [[[x, y], ...]]     #   channels < 2 coast, simplify coast/4; resolve = keep-zones
      min_angle: 30                  # Triangle quality (deg)
      # or reuse a mesh: file: path/to/stem.node (sides.json next to it or in mesh/)
  ```
  The run writes `<stem>.node/.ele/.bot` and `mesh/` (`sides.json`, `mesh_report.md`). Box-side
  boundary conditions (`waves.sides`, ERA5/TPAR, `variable`) go to the matching open stretches
  (`BOUN SIDE k CCW`). Time-varying runs do the stationary start as a separate run (`spinup/`,
  hot file). Not allowed: `setup`, `diffraction`, `nests`, boundary `segments`.
