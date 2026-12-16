---
workflow: meshing
title: Unstructured mesh generation (coastline, size function, Triangle, SWAN rules)
skills: [swan-wave-model]
modules: [src/swanagent/mesh.py, src/swanagent/coast.py, src/swanagent/mesh_figure.py, src/swanagent/mesh_cost.py]
scripts: [scripts/make_flexible_bay.py]
tests: [tests/test_mesh.py, tests/test_flexible_mesh.py, tests/test_mesh_figure.py, tests/test_mesh_cost.py]
related: [swan-runs, forcing, coastal-structures]
verified: 2026-12-16 PR 86 + PR 87 + Overture archipelago fix
---

# Unstructured mesh generation (coastline, size function, Triangle, SWAN rules)

Builds a triangular mesh for SWAN from a plain request: a coastline (Overture/OSM, GSHHG, a
user file or the 0 m contour), cleaned so a mesher can use it, element sizes from distance to
the coast, the wavelength change and local zones, a Triangle mesh that passes SWAN's rules,
depths at the nodes and boundary markers that `BOUNDSPEC SIDE k` can use. One mesh replaces a
coarse grid plus nested grids: fine along the coast, coarse offshore. Use regular or nested
grids instead when the run needs wave setup, diffraction or `SURFBEAT`, which SWAN does not
support on meshes (MPI works on meshes with a Metis build, see below). Spec: `docs/specs/meshing.md`.

## Scope

Questions it answers:

- "Run this site on a mesh that is fine along the coast and coarse offshore."
- "Refine the mesh around the harbour (or at the output points) without a nested grid."
- "Is this mesh (mine, or made earlier) valid for SWAN?" (`swanagent mesh check`)
- "Show me the mesh and its sizes." (`swanagent mesh plot`)

Questions it does not answer:

- Wave setup, diffraction, surf beat: refused on meshes (SWAN limit); use a regular grid
  ([`coastal-structures.md`](coastal-structures.md)).
- Nests inside or around a mesh: not in version 1 (refine with `size.zones`).
- Harbour-scale geometry below about one element (moles, narrow channels): removed by the
  cleaning and logged; give a `clean.resolve` zone and a finer `coast` size, or a surveyed
  coastline file.

## Inputs and outputs

Request (full schema: `.agents/skills/swan-wave-model/references/request-schema.md`):

```yaml
domain:
  type: unstructured
  origin: [105.8, -7.7]        # or polygon: [[x, y], ...]
  length: [1.1, 0.9]
  mesh:
    coastline: {source: overture}      # overture | osm | gshhg | file | contour (+ path)
    open_sides: [S, E, W]              # or auto (sides at least 50% water)
    size: {coast: 1100, max: 1100, zones: [{name: harbour, polygon: [...], coast: 165}]}
    clean: {resolve: [[...]]}          # optional thresholds and keep-zones
    # or reuse: file: path/to/stem.node
```

The spec proposed `grid.type: unstructured`; the code uses `domain.type: unstructured`, like
`domain.type: curvilinear`. Sizes are in metres, also for spherical runs.

Outputs in the run folder: `<stem>.node`, `<stem>.ele`, `<stem>.bot` (one depth per node),
`mesh/sides.json` (each open stretch: marker, name, box side, node list, cumulative length in
problem units), `mesh/mesh_report.json` and `mesh/mesh_report.md` (coastline source and
licence, every cleaning removal with position, sizes used, quality, depth ramping), and
`mesh/coast_<source>.geojson` (cached download). `swanagent mesh build REQUEST -o DIR` builds only
the mesh; `swanagent mesh check FILE` and `swanagent mesh plot FILE -o PNG` work on any
Triangle, Easymesh or `fort.14` mesh.

## Method

1. **Projection.** Spherical requests are meshed in metres in a local equirectangular
   projection about the domain centre ($x = R\cos\varphi_0\,\Delta\lambda$, $y = R\,\Delta\varphi$)
   and written back in degrees. Scale error under 2% across one degree near the equator.
2. **Coastline.** Overture `base/land` (subtype `land` only; other subtypes are forest, wetland,
   peaks; class `archipelago` is dropped too, since those OSM outlines cover the sea between islands,
   e.g. 114-128 E over Nusa Tenggara, and left Sumba with no water on its open sides) fetched anonymously from S3 with row-group pruning by bounding box (`fetch coast`), or
   OSM, GSHHG [@wessel1996gshhg], a file, or the 0 m contour of the bathymetry.
3. **Cleaning** (`coast.clean`, $h$ = coast size): repair and dissolve; clip to the domain with a
   $2h$ margin; remove land features thinner than $h$ (morphological opening) and close water
   channels narrower than $2h$; keep the largest water body that touches the open sides; drop
   islands smaller than $(2h)^2$ or thinner than $h$; simplify with tolerance $h/4$; thin
   vertices closer than $h_{min}/2$ and cut spikes sharper than 30° (the wedge is cut where it is
   $h/2$ wide, or the tip is dropped). Everything removed is logged with its position.
   `clean.resolve` polygons are never touched.
4. **Size function** on a background grid (`mesh.size_function`), minimum of:
   distance $h = h_{coast} + g_d\,d$; wavelength change $h = \varepsilon L/|\nabla L|$ with $L$ from
   linear dispersion on a smoothed, nearest-filled depth and floored at the coast size; a shallow
   floor; zones (`size` = whole zone, `coast` = only the coast inside the zone, graded outwards);
   point refinement; clipped to $[h_{min}, h_{max}]$; then the gradient is limited to
   $|\nabla h| \le$ `grade` by an 8-neighbour sweep [@persson2006mesh; @roberts2019oceanmesh2d].
5. **Mesh** with Triangle [@shewchuk1996triangle]: boundary vertices placed where $\int ds/h$ passes
   whole numbers; `pq30`, then refinement passes `rpq30a` with a per-triangle area limit
   $1.7 \cdot \tfrac{\sqrt3}{4} h^2$ until no triangle is too large. Markers: open stretches
   1..k counter-clockwise from the south-west corner (names `S`, `E`, `W`, `W2`...), land and
   islands 999 (SWAN `[excmark]` default).
6. **Quality** (`mesh.quality`): hard rules (ours, taken from the SWAN manual, where SWAN itself
   only warns: max angle 143°, 4–10 triangles per interior vertex) [@swanteam2024manual] plus counter-clockwise, unused or duplicate nodes, one connected piece,
   min angle 20°, and every boundary vertex marked. A constrained Laplacian smoothing pass runs if
   any rule fails; a mesh that still fails is not written.
7. **Depths at nodes:** bilinear where the element is at most two bathymetry cells, else the
   mean of 13 samples within $h/2$; nodes dry or shallower than 0.5 m on the source get
   $0.5 + 0.02\,d_{coast}$ m.
8. **Run path:** `CGRID UNSTRUCTURED`, `READGRID UNSTRUCTURED TRIANGLE`, `INPGRID BOTTOM
   UNSTRUCTURED` + `READINP` of the `.bot`, `BOUNDSPEC SIDE k CCW` per open stretch. Box-side
   boundary conditions are mapped to the stretches; `VARIABLE` lengths are shifted from the box
   corner to the stretch start (m, or degrees on spherical runs). Wind and other gridded inputs
   use the bounding box. Map output uses `COMPGRID` (values at the nodes). SWAN's
   unstructured scheme is first-order upwind, implicit, so no CFL limit [@zijlema2010computation].

### Parallel (MPI) runs on meshes

SWAN 41.45A and later partition an unstructured mesh over the MPI processes with Metis
(multilevel k-way) inside SWAN; ADCIRC's `adcprep` is no longer needed (SWAN implementation
manual 41.51, section 3.2.5). `swanagent setup --mpi` links Metis when `metis.h` is found
(`libmetis-dev`, `brew install metis`, MSYS2 `mingw-w64-ucrt-x86_64-metis`), and
`swanagent request MESH.yaml -o RUN --mpi N` then runs the mesh on N processes. Checked
2026-12-16: SWAN test A21 on its triangle mesh (`a21sho04`) on 3 processes is identical to
serial; a generated 200 m mesh, time-varying with the separate stationary spin-up, on 2
processes reads the spin-up's per-process hot files with `INITIAL HOTSTART MULTIPLE` and gives
Hs within 0.05% of serial. In parallel mode `BOUNDSPEC SEGMENT` and `VARIABLE` are not
supported on meshes, so such runs fall back to 1 process with a warning; see
[Parallel runs](guides/parallel-runs.md).

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Coast size (m) | 150 | `swanagent.mesh.SizeSpec.coast` | this project | heuristic |
| Largest element (m) | 2000 | `swanagent.mesh.SizeSpec.max` | this project | heuristic |
| Smallest element (m) | 50 | `swanagent.mesh.SizeSpec.min` | this project | heuristic |
| Distance growth | 0.15 | `swanagent.mesh.SizeSpec.growth` | this project | heuristic |
| Wavelength change $\varepsilon$ | 0.15 | `swanagent.mesh.SizeSpec.wave_change` | this project | heuristic |
| Shallow floor depth (m) | 5 | `swanagent.mesh.SizeSpec.shallow_depth` | this project | heuristic |
| Gradient limit | 0.2 | `swanagent.mesh.SizeSpec.grade` | this project | heuristic |
| Triangle area factor | 1.7 | `swanagent.mesh.AREA_FACTOR` | this project (measured) | fitted |
| SWAN max angle (deg) | 143 | `swanagent.mesh.SWAN_MAX_ANGLE` | `swanteam2024manual` | swan-default |
| Hard min angle (deg) | 20 | `swanagent.mesh.HARD_MIN_ANGLE` | this project | heuristic |
| Warn min angle (deg) | 25 | `swanagent.mesh.WARN_MIN_ANGLE` | this project | heuristic |
| Warn max angle (deg) | 120 | `swanagent.mesh.WARN_MAX_ANGLE` | this project | heuristic |
| Land/island marker | 999 | `swanagent.mesh.LAND_MARKER` | `swanteam2024manual` | swan-default |
| Minimum node depth (m) | 0.5 | `swanagent.mesh.MIN_DEPTH` | this project | heuristic |
| Coastal depth ramp slope | 0.02 | `swanagent.mesh.RAMP_SLOPE` | this project | heuristic |
| Cleaning thresholds | islands $(2h)^2$, moles $h$, channels $2h$, simplify $h/4$ | - | this project | heuristic |

The area factor was measured: Triangle leaves triangles at about 0.6 of the area limit, and 1.7
brings the median size to about 0.97 of the target.

### Flexible mesh (`domain.type: flexible`)

A short form of the same mesh, in the style of Delft3D FM's flexible meshes: you give target
sizes and zones, the builder works out `domain.mesh.size`. SWAN 41.51 only reads triangles, so the
result is the same Triangle mesh as `type: unstructured` (no quads or mixed cells); one code path
builds, checks and runs both (`mesh.expand_flexible`).

```yaml
domain:
  type: flexible
  origin: [0, 0]
  length: [6000, 4000]
  resolution:                 # all optional
    offshore_m: 350           # -> size.max
    nearshore_m: 100          # -> size.coast (also the shallow-water size)
    poi_m: 40                 # -> size.points and size.obstacles
    growth_rate: 1.2          # -> size.grade = size.growth = growth_rate - 1
  refinement_zones:           # bbox | polygon | center + radius; resolution_m and/or coast_m
    - {name: harbour, bbox: [4700, 400, 5450, 950], resolution_m: 30}
  mesh: {coastline: {source: contour}, open_sides: [W]}   # any unstructured key; these win
```

| Key | Maps to | Default when missing (status `heuristic`) |
|---|---|---|
| `offshore_m` | `size.max` | domain short side / 25, within 100–5000 m, two significant digits |
| `nearshore_m` | `size.coast` | `offshore_m` / 5, within 25–1500 m |
| `poi_m` | `size.points`, `size.obstacles` | `nearshore_m` / 2, at least 10 m |
| `growth_rate` | `size.grade`, `size.growth` | 1.2 |

- `size.min` becomes the finest of `nearshore_m`, `poi_m` and the zone sizes. The wavelength and
  shallow-depth criteria keep their unstructured defaults, so depth still refines the mesh.
- Each default is printed as `default (not from data): ...` in the run notes and listed under
  `flexible.defaulted` in `mesh/mesh_report.json`. Pelabuhan Ratu's domain (0.9° short side)
  would get 4000 / 800 / 400 m; the example there used 3000 / 1100 / 165 m, so give real values
  for a real site.
- **Breakwaters:** every `obstacles` line gets `size.obstacles` elements within three element
  sizes of it (also usable on `type: unstructured`). On meshes obstacle corners are no longer
  shifted a quarter "cell" of the forcing box grid; before this change they were moved by up to
  a quarter of `size.max` (83 m in the bay example, which changed the harbour Hs from 0.94 to
  0.36 m).
- **Checks added before the run:**
  - every output point must lie in a mesh triangle (a point on land or in a basin the cleaning
    removed now stops the build; before, only the bounding box was checked), with a warning when
    its element has a node shallower than 1 m;
  - node-based neighbour size ratio (local size = mean edge length at a node, ratio across each
    edge) in the report; a warning when its 90th percentile exceeds 1 + 2 (growth_rate − 1) + 0.05
    and a hard fail above 3.0 anywhere. Triangle does not hold the growth rate exactly: on the test
    domain grade 0.1/0.2/0.3/0.6 gave p90 1.25/1.34/1.46/1.59, hence the margin (heuristic);
  - a warning above 50,000 nodes, and an estimated serial run time in the notes
    (`mesh_cost.estimate_runtime`, calibrated on the two Pelabuhan Ratu mesh timings; thread
    scaling exponent 0.8 is a guess). On the cloud test machine the bay example took 16.5 s of
    SWAN time against an estimate of 8 s: read it as an order of magnitude.
- **Figure I4** (`figures/<name>_mesh_diag.png`, `mesh_figure.plot_mesh_diagnostic`): wireframe
  over the node depths, zones and points, up to four zoom insets, and a QA box. Drawn on every
  mesh build when matplotlib is installed.
- **Example:** `examples/flexible_bay.yaml`, a synthetic 6 × 4 km bay with a headland, a harbour
  and a breakwater (bathymetry made by `scripts/make_flexible_bay.py`); 2,029 nodes, about 20 s
  in total, no downloads.

## Data sources and access

- Overture Maps `base/land`, release `2026-11-18.0`, S3 bucket `overturemaps-us-west-2`,
  anonymous, `pyarrow` (extra `mesh`). Files are 0.4–0.65 GB; the bounding-box row-group pruning
  reads about 30 s per site box (cloud sandbox, 2026-12-12). ODbL: credit "OpenStreetMap
  contributors, via Overture Maps".
- OSM editing API (`fetch osm-land`): small boxes only.
- GSHHG: the user downloads the shapefile and gives `path` (not reachable or tested from the
  cloud sandbox).
- Triangle (pip `triangle`, wrapper LGPL; wheels for Windows, Linux and macOS arm64 on
  Python 3.7–3.13, none for Intel macOS). The Triangle C code may be used freely but not sold in
  a commercial product without Shewchuk's permission, so it stays an optional dependency the
  user installs (`pip install -e .[mesh]`), not bundled.

## SWAN quirks and workarounds

- **A second `COMPUTE` on a mesh aborts** ("Attempting to allocate already allocated variable
  'nfront'"), so the usual stationary start of a time-varying run cannot be in the same run.
  The request builder makes the stationary start a separate run (folder `spinup/`) that writes
  a `HOTFILE`, and the time loop starts with `INITIAL HOTSTART`. Guarded by
  `tests/test_mesh.py::test_nonstationary_mesh_spins_up_in_separate_run` and the live
  hotstart test.
- **Bad meshes fail silently or not at all.** The manual's 143° and 4–10 triangles-per-vertex
  rules are only warnings in the 41.51 source (`SwanCheckGrid`), and the "fewer than 4" check is
  commented out outside the ADCIRC build. Here a 172° angle gave no SWAN message; 12 triangles
  round a vertex gave a warning and then SWAN stopped with no output. Making them hard rules is
  this project's choice: `mesh.quality` refuses both before the run
  (`test_quality_catches_bad_meshes`).
- **Closed sides drain energy in narrow domains.** In a 1.2 km wide flume the mesh gave Hs 11%
  below a regular grid at 3.6 km (lateral numerical diffusion into the absorbing sides); at 4 km
  width the two agree within 0.1% (`test_live_mesh_matches_regular_grid`). Keep domains wide
  compared with the distance waves travel.
- `SETUP`, `SURFBEAT`, `GROUP` and diffraction smoothing are not available on meshes (manual,
  41.51). Diffraction itself is allowed by SWAN, but the builder refuses `setup` and
  `diffraction` (without smoothing SWAN's diffraction did not converge here). These are software
  limits, not physics: coupled models get set-up on meshes from the flow model. Obstacles are not
  moved off vertices on meshes (fixed 2026-12-16: they were shifted by the box-grid rule before).
- SWAN allows a regular grid nested in a mesh and a mesh nested in a regular SWAN grid (not in
  WAM or WAVEWATCH III); swan-agent does not build mesh nests yet.
- `BOUNDSPEC SIDE k` takes one marker per side, and `[len]` is in degrees on spherical runs
  (checked: Hs 1.14/1.58/1.90 at 0/0.5/1 of a linear `VARIABLE` side).
- `SEGMENT`/`VARIABLE` boundaries on meshes are not in the MPI build: such runs go on one
  process (see "Parallel (MPI) runs on meshes").

## Checks and validation

- `tests/test_flexible_mesh.py` (2026-12-16): resolution and zone translation, disclosed
  defaults, user keys win, errors, point-in-mesh and shallow-point checks, size-ratio warning and
  hard fail, `.swn` content with an unshifted obstacle, refinement along an obstacle, point on
  land refused, `mesh build` on a flexible request, and the live bay example (offshore Hs 2.0 m,
  harbour below 0.75 × bay centre, figure written). `tests/test_mesh_figure.py`,
  `tests/test_mesh_cost.py`: figure and run-time estimate.
- `tests/test_mesh.py` (2026-12-12): cleaning removals and logs, spike cutting, size function
  bounds and grading, zone refinement, Triangle mesh passes every hard rule, side chains,
  bad-mesh detection, file round trip, depth sampling and ramp, request `.swn` content, refusals,
  mesh reuse, spherical lengths in degrees, spin-up split, import without `triangle`, CLI check,
  and two live runs (mesh vs regular grid Hs within 2%, hotstart chain).
- Early test R1 (messy coasts, 2026-12-12): Pelabuhan Ratu (26,355 nodes at coast 150 m) and Demak
  (20,498 nodes at coast 110 m) meshed from Overture with no hand edits and every hard rule passed.
- Early test R2 (SWAN sensitivity, 2026-12-12): shoaling test A21 on generated meshes within 0.34%
  of the analytic Hs for sizes 100–400 m and min angles 20–33°; refraction A11 within 1.0% Hs and
  1.3° for 100–400 m (4.2% at 800 m); graded meshes within 0.4%. Unstructured runs cost about 3.5
  times more per node than regular ones.
- Pelabuhan Ratu acceptance (2026-12-12): over the 6-day March 2024 event the mesh's peak Hs at the
  three coastal stations is within 1.3% of the harbour nest (RMS 0.03–0.05 m) with the nests'
  sizes and 20 min steps, which took 64 min serial (nests 61 min). With 3 km offshore elements
  and 40 min steps the coastal peaks stay within 2.4% (RMS ≤ 0.04 m) and the run takes 16 min
  serial, 3.8 times faster than the nests: the spec's criteria are met.
  Details: [`sites/pelabuhanratu.md`](sites/pelabuhanratu.md#unstructured-mesh-run).

## Limitations and open issues

- Flexible-mesh defaults scale with the domain only, not with the bathymetry or the wave
  climate; the growth rate is a target the size field obeys, not a guarantee on the triangles.

- Each mesh point costs about 3.5 times a regular grid point, so a mesh only beats nesting when it
  has far fewer points: let elements grow offshore (`size.max` well above the coast size) and use
  longer steps than a regular grid would allow (implicit scheme, no CFL limit; 40 min worked at
  Pelabuhan Ratu, check against a shorter step for a new site).
- Every size and cleaning threshold marked `heuristic` above is this project's choice, tuned on
  two sites; check the mesh report and plot.
- The cleaning thresholds use the global `coast` size, also inside zones with a finer `coast`:
  set `clean` thresholds or a `clean.resolve` zone where small features matter.
- The cleaning removes harbour moles and inlets narrower than about one element: a port needs a
  `clean.resolve` zone with a fine `coast` size, or a surveyed coastline file.
- Nests inside or around a mesh, and polygon domains with more than one open stretch per edge
  name, are not done. Gmsh is not used (its pip build needs system OpenGL libraries).
- GSHHG and the Intel macOS path are untested.
- Depth near the coast depends on how well the bathymetry and the coastline agree (GMRT coast can
  be 100–200 m off OSM); the ramp hides dry nodes but does not fix the mismatch.

## Lessons from sites

- Pelabuhan Ratu: one mesh with a harbour-box coast zone gives the nested run's Hs at the stations
  within 3% for fewer points, once the output points get their own fine elements (`size.points`);
  without it a sheltered nearshore station 640 m off the coast read 8.7% high
  ([site page](sites/pelabuhanratu.md#unstructured-mesh-run)).
- Demak: the muddy, fragmented coast needed no hand edits; open sides chosen automatically
  ([site page](sites/demak.md#unstructured-mesh)).

## Decisions

- 2026-12-12 (Faris): build the mesh workflow from the spec in `docs/specs/meshing.md` (PR 61).
- 2026-12-12 (Claude, in the build): Triangle as the mesher (Gmsh pip does not import without
  system OpenGL libraries); `domain.type: unstructured` instead of the spec's `grid.type`, to
  match `domain.type: curvilinear`; zone key `coast` added; stationary start as a separate
  hotstart run because of the SWAN abort on a second `COMPUTE`.

- 2026-12-16 (Faris): add `domain.type: flexible` as a preset on top of the Triangle mesher
  (no second mesher; meshkernel and gmsh considered, quads unusable by SWAN). Claude kept the
  existing stricter angle rules (fail < 20°, warn < 25°) rather than the brief's 5°/20°.

## References

- [@swanteam2024manual]
- [@zijlema2010computation]
- [@shewchuk1996triangle]
- [@persson2006mesh]
- [@roberts2019oceanmesh2d]
- [@wessel1996gshhg]
