# Spec: unstructured mesh generation (`meshing`)

Status: **proposed** (2026-12-12). Written against `main` at `da13598` (after PR 60).
Owner: Faris. Intended builder: any coding agent (Antigravity orchestrator, Claude Code).
This file is a self-contained brief: an agent should not need the project chat or Claude's
project memory to build it.

---

## 1. Why

High coastal detail today means nesting: a coarse regular grid, then one or more finer regular
grids (`nests:` in the request, `docs/kb/swan-runs.md`). Each nest is a separate SWAN run,
the fine grid spends most of its cells on open water and land, and every nest edge is a place
where the two runs can disagree. The Pelabuhan Ratu nested example
(`examples/pelabuhanratu_nested.yaml`) needs a 0.01° bay grid (110 × 90, 21 min serial) plus a
0.0015° harbour grid (147 × 127, 40 min serial) for one 6-day event.

SWAN can instead run on one triangular mesh that is fine at the coast and coarse offshore
[@zijlema2010computation]. The SWAN 41.51 user manual (Section 2.1) presents this as an
alternative to nesting. `swan-agent` can already **run and plot** such meshes (`swangen`
writes `CGRID UNSTRUCTURED` + `READGRID UNSTRUCTURED`; `swancheck` and `plots` read Triangle,
Easymesh and ADCIRC meshes, PR 28), but it cannot **make** one: `docs/kb/swan-runs.md` says
"Creating unstructured meshes is not supported in request YAML".

Goals:

1. Build a SWAN-ready triangular mesh for any coastal site from a request: coastline,
   cleaning, size function, triangulation, quality checks, boundary markers, bathymetry at
   the nodes.
2. Run it through the existing request path (`swanagent request`), with the same forcing
   providers, points, plots and checks as regular grids.
3. Refuse to write a mesh that SWAN would reject or that breaks the quality rules in
   section 6, and say why.
4. General: one method for any site. Site names and coordinates appear only in examples,
   KB site pages and tests.

Non-goals (version 1): no hybrid (quad + triangle) meshes (SWAN 41.51 accepts triangles
only), no ADCIRC coupling, no mesh adaptation during a run, no change to any regular-grid
result, no new physics.

---

## 2. Questions answered and not answered

Answers:

- "Make me a mesh for this bay that is about 150 m at the coast and 2 km offshore, finer
  around the port."
- "Run this event on an unstructured mesh instead of the nested grids."
- "Is this mesh (mine or the agent's) acceptable to SWAN, and where is it poor?"
- "How many nodes, and how long will a run take compared with nesting?"

Does not answer (version 1): wave setup, diffraction, infragravity waves (SWAN 41.51 refuses
or cannot smooth them on unstructured meshes, section 8), harbour resonance, and the
downstream workflows that read regular `BLOCK` maps (section 10).

---

## 3. Inputs

### 3.1 Request keys

A new grid type in the request. Everything not listed keeps its current meaning
(`.agents/skills/swan-wave-model/references/request-schema.md`).

```yaml
name: bay_mesh
coordinates: spherical
domain:                                  # outer box, as today (origin + length), or
  origin: [105.8, -7.7]                  #   polygon: [[lon, lat], ...] for a non-rectangular domain
  length: [1.1, 0.9]
grid:
  type: unstructured                     # new; "regular" stays the default
  mesh:                                  # build a mesh, or
    coastline: {source: overture}        #   overture | osm | gshhg | file | contour (3.2)
    open_sides: [S, E, W]                #   box sides (or polygon edge indices) that are open sea;
                                         #   "auto" = every side that is mostly water
    size:                                # all lengths in m, also for spherical runs
      coast: 150                         #   target size at the shoreline
      max: 2000                          #   largest element
      min: 50                            #   smallest element (floor for every criterion)
      growth: 0.15                       #   distance criterion slope (section 5.1)
      wave: {period: auto, change: 0.15} #   wavelength-change criterion (5.2); period auto = boundary Tp
      shallow: {depth: 5, size: 150}     #   floor in shallow water (5.3); null to disable
      grade: 0.2                         #   gradient limit |grad h| (5.5)
      zones:                             #   optional local refinement (5.4)
        - {name: port, center: [106.542, -6.989], radius: 1500, size: 40}
        - {name: reef, polygon: [[...], ...], size: 80}
      points: 100                        #   size at every output point; null = no point refinement
    clean: {}                            # thresholds, all "auto" by default (section 4)
  # or reuse a mesh made before (by this workflow or by hand):
  # mesh: {file: meshes/bay_mesh}        #   Triangle basename (.node/.ele[/.bot]); sides.json if present
```

Rules:

- `grid.type: unstructured` without `mesh` is an error.
- Every size default is a **heuristic** until the early tests of section 9 set it (KB
  parameter table status `heuristic`). The request echo and the mesh report always print the
  sizes used, so a user sees what was chosen.
- Nests: an unstructured grid can be the top-level grid only in version 1. Regular child
  nests inside it, and an unstructured child in a regular parent (`NGRID ... UNSTRUCTURED
  TRIANGLE`), are allowed by SWAN and listed in section 12.
- `bathymetry`, `wind`, `waves`, `current`, `water_level`, `points`, `transects` keep their
  current keys and providers.

### 3.2 Coastline sources

| `source` | What | Access | Licence |
|---|---|---|---|
| `overture` (default) | Overture Maps `base/land` polygons (derived from the OpenStreetMap coastline) | S3 `overturemaps-us-west-2`, anonymous, `pyarrow`; same row-group pruning by bbox as `fetch.landcover`. Release `2026-11-18.0` has `theme=base/type=land`, files of 0.4–0.65 GB each (listed 2026-12-12), so pruning is required | ODbL (attribution in every output) |
| `osm` | OSM `natural=coastline` ways via the editing API (`fetch osm-land`, `bathyedit.osm_land`) | anonymous, **small boxes only** (harbours) | ODbL |
| `gshhg` | GSHHG shoreline shapefile, level 1 (land) and optionally 2 (lakes), resolution `f`/`h`/`i` [@wessel1996gshhg] | the user downloads it once and gives `path:`; not reachable from the cloud sandbox (not tested) | LGPL |
| `file` | the user's own GeoJSON or shapefile of land polygons (survey, as-built port) | local `path:` | user's |
| `contour` | the 0 m contour of the request's bathymetry grid | no download | as the bathymetry |

`contour` is the fallback when nothing else is available and keeps coast and depths
consistent, but is only as fine as the bathymetry grid. GMRT coastlines can sit 100–200 m off
OSM (`docs/kb/forcing.md`), so with `overture`/`osm` some coastal nodes fall on GMRT "land":
section 7 handles them.

New fetch subcommand: `python -m swanagent.fetch coast --source overture --bbox W S E N -o
land.geojson` (also used by the request path, cached next to the run).

---

## 4. Coastline cleaning

Real coastlines are messy: duplicate and near-duplicate vertices, self-intersections, tile
seams, aquaculture ponds and river mouths (the Demak coast is full of them,
`docs/kb/sites/demak.md`), islands of a few metres, and moles and breakwaters narrower than
one element. Each step below is logged with counts and areas in `mesh_report.json`, so
nothing is dropped silently. `h_c(x)` is the target size at the coast from section 5.

1. **Repair.** Clip land polygons to the domain plus a margin of `size.max`, `make_valid`,
   dissolve (`unary_union`), remove duplicate vertices.
2. **Water body.** `water = domain − land`. Keep only the water parts connected to an open
   side; drop the rest (lakes, enclosed ponds and lagoons) and list them.
3. **Islands.** Drop holes with area below `clean.min_island_area` (auto: `(2 h_c)²`) or
   narrower than `h_c`; keep the rest as holes. `clean.keep_islands: [polygon names or
   points]` overrides.
4. **Narrow features.** A morphological opening/closing of the water body with radius
   `h_c/2` finds land features narrower than about one element (moles, jetties, breakwaters,
   sand spits) and channels narrower than about two elements (river mouths, pond inlets).
   Default: thin land features are removed from the coastline and, where they match an
   Overture `base/infrastructure` breakwater or pier, offered as `obstacles:` lines (the
   existing coastal-structures workflow, `docs/kb/coastal-structures.md`); narrow channels
   are closed. `clean.resolve: [names or polygons]` instead keeps a feature and adds a
   refinement zone of size `width/3` so it is resolved.
5. **Simplify and resample.** Topology-preserving simplification with tolerance `h_c/4`,
   then resample every boundary ring at about the local size, merging segments shorter than
   `size.min/2`. Very sharp boundary angles (below 20°) are cut back, because Triangle cannot
   guarantee the minimum angle near small input angles [@shewchuk1996triangle].
6. **Checks.** The result is one valid polygon (with holes), every ring simple, no segment
   shorter than `size.min/2`. Otherwise stop with the failing location.

All thresholds are `auto` (from the size function) and can be set by hand in `clean:`.

---

## 5. Size function

The target element size `h(x)` (edge length, m) is evaluated on a background regular grid
(spacing `min(size.min, bathymetry cell)/2`) in a local metric projection (section 6.1),
then sampled at element centroids. It is the minimum of the criteria below, clipped to
`[size.min, size.max]`, then gradient-limited. The structure (distance, bathymetry-feature,
zone criteria, then gradient limiting) follows OceanMesh2D [@roberts2019oceanmesh2d] and
Persson's gradient limiting [@persson2006mesh]; the wave criterion is specific to a spectral
wave model.

1. **Distance to coast:** `h_dist = size.coast + size.growth · dist(x, coast)`.
2. **Wavelength change (depth and bathymetry gradient):** with `L(d)` the linear-theory
   wavelength at the reference period `T_ref` (`size.wave.period`; `auto` = peak period of
   the boundary forcing, else 10 s),
   `h_wave = ε · L / |∇L|`, `|∇L| = |dL/dd| · |∇d|`, `ε = size.wave.change`.
   This keeps the relative change of wavelength (so of shoaling and refraction) over one
   element below `ε`. In deep water `dL/dd → 0` and the criterion switches off; in shallow
   water `L ∝ √d` and it becomes `h_wave = 2ε · d / |∇d|`, a depth-over-slope criterion.
   SWAN is phase-averaged, so the mesh does **not** need to resolve the wavelength itself.
3. **Shallow floor:** where `0 < d < size.shallow.depth`, `h ≤ size.shallow.size`, so the
   surf zone stays fine on gentle slopes where criterion 2 is weak.
4. **Zones and points:** inside each zone `h ≤ zone.size`; around each output point a disc
   of radius `3 · size.points` with `h ≤ size.points`.
5. **Gradient limiting:** enforce `|∇h| ≤ g` (`size.grade`) by repeated min-sweeps on the
   background grid, `h_i ← min(h_i, h_j + g · |x_i − x_j|)`, until no change. This gives
   smooth grading, which SWAN needs (the manual warns of accuracy loss on sharply varying
   grids and SWAN uses a first-order upwind scheme on unstructured meshes).

`size.max` also caps the size where the boundary forcing varies along a side (ERA5 points
are 0.25° apart; one element per forcing point is enough).

---

## 6. Mesh

### 6.1 Projection

Meshing is done in metres. For spherical requests, a local equirectangular projection about
the domain centre (`x = R cos φ0 (λ − λ0)`, `y = R (φ − φ0)`); nodes are written back in
degrees. Its scale error across 1° of latitude near the equator is under 2%, which changes
angles by much less than the quality limits. Domains taller than 5° of latitude get a warning
(a UTM-style projection is section 12). Cartesian requests mesh in their own coordinates.

### 6.2 Mesher

**Triangle** [@shewchuk1996triangle] through the `triangle` package on PyPI (wrapper LGPL-3.0;
wheels for CPython 3.7–3.13 on Windows, Linux x86_64 and macOS arm64, checked 2026-12-12; no
macOS Intel wheel, so it builds from source there). Reasons:

- It writes `.node`/`.ele` with boundary markers, the format SWAN reads natively and the
  only format (with Easymesh) that `NGRID ... UNSTRUCTURED` accepts for later nesting.
- It installs without system libraries. The `gmsh` wheel (4.15.2) failed to import in the
  cloud sandbox without the system `libGLU.so.1` (2026-12-12), and is 36–42 MB.
- Quick check 2026-12-12 (synthetic 20 × 15 km domain, wavy coast, one island, distance size
  function 100–1500 m): 5,994 nodes in 0.2 s, minimum angle 27°, maximum 120°, interior
  valence 4–9, so inside SWAN's limits.

Triangle has no size callback, so sizes are applied by refinement: triangulate the cleaned
polygon with `pq30`, then repeat `rpq30a` with a per-triangle maximum area
`(√3/4) h(centroid)²` until every triangle is within 1.2 × its target area or 10 passes.

Licence: the Triangle C code is free to use, but may be distributed as part of a commercial
system only by arrangement with its author (licence header in `triangle.c`). `swan-agent`
does not vendor or ship it; it is an optional dependency the user installs from PyPI, which
the licence allows. The KB page and README say so.

**Gmsh** [@geuzaine2009gmsh] (GPL-2.0-or-later, compatible with this repo's GPL-3.0-or-later)
stays an optional second backend (`mesh.mesher: gmsh`, extra `gmsh`) for later (section 12):
it has native size fields but the system-library issue above. The output format is always
Triangle `.node`/`.ele`, whatever the backend.

### 6.3 Quality rules

From the SWAN 41.51 manual, Section 4.5 (`READGRID UNSTRUCTURED`), SWAN prints an error if
any interior vertex has fewer than 4 or more than 10 triangles, or any triangle angle exceeds
143°. These are **hard rules**: `mesh` refuses to write a mesh that breaks them.

| Check | Limit | Kind |
|---|---|---|
| Max angle per triangle | ≤ 143° | hard (SWAN) |
| Triangles per interior vertex | 4 to 10 | hard (SWAN) |
| Orientation | counter-clockwise (SWAN reads CCW connectivity) | hard (fixed on write) |
| Duplicates, zero-area triangles, single connected water body | none / one | hard |
| Min angle | ≥ 25° (warn), ≥ 20° (hard) | heuristic |
| Max angle | ≤ 120° (warn) | heuristic |
| Size ratio between neighbouring triangles | ≤ 1 + 2g (warn) | heuristic |
| Elements across any open channel kept by cleaning | ≥ 3 (warn) | heuristic |

Repair before refusing: up to 5 passes of constrained Laplacian smoothing of interior nodes
(a move is kept only if it does not lower the worst local quality), and edge flips or vertex
removal at valence outliers. What is left is reported with coordinates.

`python -m swanagent mesh check PATH` runs the same checks on any Triangle, Easymesh or
`fort.14` mesh, including hand-made ones, and is called before every unstructured run.

### 6.4 Boundary markers

SWAN applies `BOUNDSPEC SIDE k` to all boundary vertices with marker `k` and expects one
marker per side (manual, `BOUNDSPEC`). Rules:

- Each contiguous open stretch of the domain boundary gets one marker, `1..k`, in
  counter-clockwise order starting at the south-west; the name (S, E, W, or polygon edge
  index) is kept in `sides.json`.
- Corner vertices where an open side meets land belong to the open side.
- Mainland coast and island vertices get marker 999, which equals SWAN's default
  `[excmark]` (`SET`): vertices with markers ≥ `excmark` are left out of boundary-condition
  processing (the manual names islands as the example). Early test R2 (section 9) confirms
  this on SWAN 41.51; the fallback is mainland `k + 1`, islands 999.
- `sides.json`: for each marker its name, vertex indices in CCW order and cumulative length
  along the side, in m (Cartesian) or degrees (spherical), because the `[len]` of `BOUNDSPEC
  ... VARIABLE` is a distance in those units (manual, `BOUNDSPEC`).

---

## 7. Bathymetry at the nodes

Depths come from the request's existing bathymetry provider (GMRT, GEBCO, ESRI ASCII, file),
with `bathymetry.edits` applied to the source grid first, as today.

- Where the local element size is at most 2 × the source cell size: bilinear interpolation.
- Where elements are coarser: the mean of source cells within `h/2` of the node, so a coarse
  element does not pick up a single spike.
- Coastal nodes that the source marks dry or shallower than `min_depth` (because the mesh
  coast comes from OSM and the bathymetry coast from GMRT): the same minimum-depth ramp as
  `bathyedit` (`d = d_min + s · r`, `docs/kb/coastal-structures.md`). Their count goes in the
  report.
- Written as `<name>.bot`, one value per vertex in `.node` order, read with
  `INPGRID BOTTOM UNSTRUCTURED EXCEPTION -99` + `READINP BOTTOM 1 '<name>.bot' 1 0 FREE`
  (the manual allows an input grid identical to the unstructured grid).

Wind, currents, water level, vegetation and mud stay on regular input grids, which SWAN
interpolates to the mesh (manual, Section 2.6.1).

---

## 8. Run path

`swanagent request` with `grid.type: unstructured`:

1. Builds the mesh into `RUN/mesh/` (or reuses `mesh.file`); a hash of the `mesh` section,
   coastline file and bathymetry file is stored, so an unchanged request reuses the mesh.
2. Runs `mesh check`; stops on any hard failure.
3. Writes the swangen spec: `grid: {type: unstructured, read: {format: triangle, file:
   mesh/<name>}}`, bottom as in section 7, and each boundary condition on the numeric side
   from `sides.json`. All existing wave providers keep working: constant and TPAR series use
   `SIDE k CONSTANT`; ERA5 and WW3 point forcing uses `SIDE k VARIABLE` with `[len]` from
   `sides.json`. `waves.sides: auto` picks open sides by their outward normal, as
   `request.pick_sides` does for boxes.
4. Runs SWAN, then `swancheck`, `summary` and `plots` as for any run (they already read
   unstructured output).

SWAN 41.51 limits on unstructured meshes, enforced with a clear message:

| Feature | SWAN 41.51 on unstructured | What the request does |
|---|---|---|
| `SETUP` | not allowed (manual) | refuse |
| `DIFFRACTION` | smoothing not available (manual); unsmoothed diffraction failed to converge in our tests (`docs/kb/coastal-structures.md`) | refuse |
| `SURFBEAT`, output `GROUP` | not allowed | refuse |
| `OBSTACLE` | allowed, but SWAN does not move an obstacle off a vertex (it does on regular grids) | builder shifts obstacle lines off vertices by 1% of local size; test |
| `BOUNDSPEC SEGMENT` / `VARIABLE` | not supported in the MPI build | run serial or OpenMP (the project default), refuse MPI |
| Propagation scheme | lowest-order upwind (manual, `PROP`), implicit and unconditionally stable [@zijlema2010computation] | note in run report; time step unchanged for comparisons |

---

## 9. Early tests (do first, before the full build)

The two known risks are messy coastlines and SWAN's sensitivity to mesh quality. Test both
on throw-away code before writing the full module, report to Faris, and only then fix the
defaults in section 3.1.

- **R1 Messy coastlines.** Fetch Overture `base/land` for the Pelabuhan Ratu bay box
  (105.8–106.9°E, 7.7–6.8°S) and the Demak example box (`examples/demak_mangrove.yaml`;
  fishponds, mangroves, river mouths), run the section 4 cleaning, and plot before and after.
  Done when both build a valid water polygon with no hand edits, or the hand edits needed are
  listed and turned into `clean:` options.
- **R2 SWAN mesh sensitivity.** (a) SWAN test case A21 (shoaling, `a21sho03`/`a21sho04` run
  on a supplied Triangle mesh and PASS today in `swancheck bench`) on generated meshes with
  minimum angle 20/30/33°, grade 0.1/0.2/0.4 and size × 0.5/1/2: Hs against linear theory.
  (b) The Pelabuhan Ratu peak hour (11 Mar 2024 23:00 UTC) as a stationary run on three
  meshes (coarse, default, fine). (c) A deliberately bad mesh (one 150° angle, one valence-12
  vertex): confirm SWAN's error and that `mesh check` catches it first. (d) Confirm marker
  999 behaviour (6.4) and `VARIABLE [len]` in degrees on a spherical mesh. The results set
  the defaults for `grade`, `wave.change`, `coast` and `shallow`.

---

## 10. Code layout

- `src/swanagent/coast.py`: `load_coast(source, bbox, path=None)`, `clean(land, domain,
  open_sides, hfun, opts) -> (water, log)`. Uses `shapely>=2`, `pyarrow` (Overture).
- `src/swanagent/mesh.py`: `size_function(...)`, `triangulate(water, hfun, backend)`,
  `quality(nodes, tris)`, `repair(...)`, `markers(...)`, `bathy_at_nodes(...)`,
  `write_triangle(stem, ...)` / reuse `plots.read_triangle_mesh`, `build(request) ->
  MeshResult`, `report(res, out)`. Optional imports (`triangle`, `shapely`, `scipy`) only
  inside functions, so `import swanagent.mesh` works without the extra.
- `src/swanagent/request.py`: `_grid` accepts `type: unstructured`; boundary conditions on
  numeric sides; refusals of section 8.
- `src/swanagent/cli.py`: `swanagent mesh build REQUEST -o OUT`, `swanagent mesh check PATH`,
  `swanagent mesh plot PATH`.
- `src/swanagent/fetch.py`: `coast` subcommand (3.2).
- Outputs in `RUN/mesh/`: `<name>.node`, `<name>.ele`, `<name>.bot`, `sides.json`,
  `mesh_report.json` (sizes used, node/triangle counts, size and quality statistics,
  cleaning log, coastline source and attribution, repaired and refused items),
  `mesh_report.md`, figures: mesh coloured by size, quality histograms, coastline before and
  after cleaning, zoom on each zone.
- `pyproject.toml`: new extra `mesh = ["triangle", "shapely>=2", "pyarrow", "scipy"]`.
  Not added to `BASE_EXTRAS` in `src/swanagent/setup.py` (no macOS Intel wheel); `setup
  --mesh` installs it. The CI `test` job installs `.[test,plot,spectra,mesh]` so the mesh
  tests run; every mesh test uses `pytest.importorskip("triangle")`, so a local env without
  the extra still passes.

Version 1 leaves the workflows that read regular `BLOCK` maps (`scripts/wave_energy.py maps`,
`scripts/coastal_impact.py` map steps, `swanagent validate` map sampling) unchanged: they
refuse an unstructured run with a clear message. Point, table, curve and spectrum outputs
work as for any run.

---

## 11. Tests (`tests/test_mesh.py`, `tests/test_coast.py`)

Synthetic inputs with known answers, no downloads:

1. Cleaning: a coastline with a self-intersection, duplicate points, a tiny island
   (dropped), a large island (kept), a one-element mole (removed and logged), an enclosed
   lake (dropped) and a narrow channel (closed, or refined with `clean.resolve`).
2. Size function: `h_dist` is linear in distance; on a uniform slope in shallow water
   `h_wave = 2ε d/|∇d|`; on a flat bottom `h_wave` is off; after limiting `|∇h| ≤ g`
   everywhere on the background grid.
3. Every generated mesh passes the hard rules; a hand-made bad mesh (150° angle, valence 12)
   fails `mesh check` with the right location.
4. Markers: a box with land on the north side gives markers 1..3 for S, E, W, contiguous,
   corners on the open sides, coast 999; `sides.json` lengths in m and in degrees.
5. Round trip: `write_triangle` then `plots.read_triangle_mesh`, 1-based ids, CCW triangles.
6. Bathymetry: exact on a plane (bilinear), averaging on coarse nodes, the ramp on coastal
   nodes that the source marks dry.
7. Request: an unstructured request writes `CGRID UNSTRUCTURED`, `READGRID UNSTRUCTURED
   TRIANGLE`, `INPGRID BOTTOM UNSTRUCTURED`, `BOUNDSPEC SIDE k`; `setup` or `diffraction`
   is refused.
8. Live SWAN (skips without an executable): A21 shoaling on a generated mesh within the same
   tolerance as the `a21sho03` bench case.
9. `import swanagent.mesh` without `triangle` installed does not fail.

`tests/test_kb.py` keeps passing once the KB page (section 13) exists.

---

## 12. Later (not in this spec)

- Regular child nests inside an unstructured parent (port grids), and an unstructured
  child in a regular parent (`NGRID ... UNSTRUCTURED TRIANGLE`).
- Gmsh backend (`mesh.mesher: gmsh`).
- Map-reading workflows on unstructured output (wave-energy maps, coastal-impact,
  validation sampling).
- UTM-style projection for domains taller than 5°.
- Mesh from a user-drawn polygon in a GIS (QGIS export) with per-edge open/closed flags.

---

## 13. Docs and skills (same PR as the code, per `AGENTS.md`)

- New KB page `docs/kb/meshing.md` from `docs/kb/_template.md`: method, parameters (sizes
  `heuristic` until R2), the SWAN limits of 6.3 and 8, the Triangle licence note; owns
  `src/swanagent/mesh.py`, `src/swanagent/coast.py`; added to `docs/kb/README.md`.
  Site numbers only in `docs/kb/sites/pelabuhanratu.md` and `docs/kb/sites/demak.md`.
- `docs/kb/swan-runs.md`: replace "not created from request YAML" with a link to the new page.
- `docs/kb/forcing.md`: the `coast` fetch and Overture `base/land`.
- `docs/kb/coastal-structures.md`: setup and diffraction refused on unstructured meshes;
  obstacle shift.
- Skill `.agents/skills/swan-wave-model/` (SKILL.md and `references/request-schema.md`):
  when to choose a mesh over nesting, and that the agent shows the mesh report and asks
  before a long run.
- `docs/cheatsheet.md`, `README.md`, a dated line in `docs/notes.md` (handoff log).
- `docs/kb/references.bib`: add the keys in section 14.

---

## 14. References

| Key | Reference | Status |
|---|---|---|
| `swanteam2024manual` | SWAN 41.51 user manual: Section 2.1 (unstructured as alternative to nesting), 2.6.1 (input grids on unstructured meshes), 4.5 `CGRID`/`READGRID UNSTRUCTURED` (143°, 4–10 rule), `INPGRID ... UNSTRUCTURED`, `BOUNDSPEC SIDE k`, `[len]` units, `SET [excmark]`, `SETUP`/`DIFFRACTION`/`SURFBEAT`/`GROUP` limits, `PROP` note on the first-order scheme | already in bib; clauses read from `swanuse.pdf` (41.51) on 2026-12-12 |
| `zijlema2010computation` | Zijlema, M. (2010). Computation of wind-driven wave spectra in coastal waters with SWAN on unstructured grids. Coastal Engineering 57(3), 267–277 | title matched in a web search 2026-12-12; volume and pages to confirm when added to the bib |
| `shewchuk1996triangle` | Shewchuk, J. R. (1996). Triangle: Engineering a 2D quality mesh generator and Delaunay triangulator. In Applied Computational Geometry, LNCS 1148, 203–222. Springer. doi:10.1007/BFb0014497 | title and DOI matched in a web search 2026-12-12; pages to confirm |
| `roberts2019oceanmesh2d` | Roberts, K. J., Pringle, W. J., Westerink, J. J. (2019). OceanMesh2D 1.0: MATLAB-based software for two-dimensional unstructured mesh generation in coastal ocean modeling. Geoscientific Model Development 12, 1847–1868. doi:10.5194/gmd-12-1847-2019 | title, journal, volume and first page matched in a web search 2026-12-12 |
| `persson2006mesh` | Persson, P.-O. (2006). Mesh size functions for implicit geometries and PDE-based gradient limiting. Engineering with Computers 22, 95–109. doi:10.1007/s00366-006-0014-1 | title and DOI matched in a web search 2026-12-12; volume and pages to confirm |
| `wessel1996gshhg` | Wessel, P., Smith, W. H. F. (1996). A global, self-consistent, hierarchical, high-resolution shoreline database. Journal of Geophysical Research 101(B4), 8741–8743 | title matched in a web search 2026-12-12; volume and pages to confirm |
| `geuzaine2009gmsh` | Geuzaine, C., Remacle, J.-F. (2009). Gmsh: a 3-D finite element mesh generator with built-in pre- and post-processing facilities. International Journal for Numerical Methods in Engineering 79(11), 1309–1331 | **unverified**; add only with the Gmsh backend |

No numbers are taken from OceanMesh2D or Persson: the defaults in 3.1 are this project's
heuristics until R2.

---

## 15. Acceptance criteria

Criterion 2 is a worked example that tests the general method; it does not make the method
site-specific.

1. `pytest -q` passes in CI (`test (3.10)`, `test (3.13)`) with the `mesh` extra, including
   `tests/test_mesh.py`, `tests/test_coast.py` and `tests/test_kb.py`; without the extra the
   mesh tests skip and the rest passes.
2. **Worked example, Pelabuhan Ratu, unstructured vs nested.** One mesh over the domain of
   `examples/pelabuhanratu_nested.yaml` (105.8–106.9°E, 7.7–6.8°S), at most 165 m (the
   harbour nest's 0.0015°) along the coast inside the harbour nest box and at most about
   1.1 km (the bay grid's 0.01°) offshore. Same event (8–14 Mar 2024), ERA5 wind and
   boundary, GMRT bathymetry, physics, time step and output points. Reference: the existing
   nested run (project files `swan-site/pelabuhanratu/nested/`), harbour-grid values for
   points inside the harbour box (PRATU_PORT, CIMAJA, CISOLOK), bay-grid values elsewhere
   (OFFSHORE, BAYCENTRE, UJUNGGENT).
   - Peak Hs within 5% at every station that is wet on both.
   - Hs time series bias and RMS difference within 5% of the reference mean, over hours with
     reference Hs > 0.5 m.
   - Tp at the peak within one frequency bin, mean direction within 10°.
   - Wall time of the unstructured run lower than the nested total (21 + 40 = 61 min serial
     in the cloud sandbox on 2026-12-08), on the same machine and thread count, with node
     counts reported (nested: 9,900 + 18,669 ≈ 28,600 grid points).
   Where a station misses 5%, the report says why (coast position OSM vs GMRT,
   first-order scheme diffusion, different depth at the node) instead of tuning the mesh to
   the answer; Faris decides whether that is acceptable. For scale: the two nested grids
   themselves differ by 8% at PRATU_PORT (1.68 vs 1.82 m) and 17% at CISOLOK (1.23 vs 1.05 m).
3. **Messy coast, Demak.** A mesh builds from Overture `base/land` for the Demak example
   domain with no hand edits and passes `mesh check` (run optional).
4. `mesh check` reports the A21 supplied mesh (`a21shoa`) as valid, and a hand-made bad mesh
   as invalid.
5. No site names or site coordinates in `src/swanagent/mesh.py` or `src/swanagent/coast.py`.
6. KB, skill, cheatsheet, README and notes updated as in section 13.
