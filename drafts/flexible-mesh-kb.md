## Flexible mesh (`domain.type: flexible`)

`domain.type: flexible` is a higher-level shorthand that translates into the existing
`domain.type: unstructured` Triangle pipeline [@shewchuk1996triangle; @zijlema2010computation].
Instead of filling out `domain.mesh.size` by hand, a request names the offshore, nearshore,
and point/obstacle target element sizes in metres, plus optional named refinement zones; any
`domain.mesh` key (`coastline`, `open_sides`, `clean`, `file`, `min_angle`, etc.) remains
available alongside it.

```yaml
domain:
  type: flexible                 # translated into domain.type: unstructured
  origin: [x0, y0]
  length: [lx, ly]
  resolution:                    # all optional
    offshore_m: 1000             # -> mesh.size.max
    nearshore_m: 100             # -> mesh.size.coast (and shallow size)
    poi_m: 50                    # -> mesh.size.points, and along obstacles
    growth_rate: 1.2             # max neighbour size ratio
  refinement_zones:              # optional; bbox | polygon | center+radius
    - {name: harbour, bbox: [x0, y0, x1, y1], resolution_m: 30}
  mesh: {coastline: {source: contour}, open_sides: [W]}
```

### Resolution keys and defaults

| Flexible key | Maps to | Meaning | Default |
|---|---|---|---|
| `resolution.offshore_m` | `mesh.size.max` | Maximum element size in open/deep water (m) | `TODO(Claude)` |
| `resolution.nearshore_m` | `mesh.size.coast` (and `shallow.size`) | Element size along the shoreline and in shallow water (m) | `TODO(Claude)` |
| `resolution.poi_m` | `mesh.size.points` (and obstacle refinement) | Element size around output points and along `obstacles` lines (m) | `TODO(Claude)` |
| `resolution.growth_rate` | `mesh.size.grade` (gradient limiting) | Maximum neighbour element size ratio [@persson2006mesh; @roberts2019oceanmesh2d] | `TODO(Claude)` |

`TODO(Claude)`: fill in the exact default formulas (domain-extent scaling, minimum-size
floor, obstacle refinement buffer, and `growth_rate` to `grade` mapping) once the core
translation lands.

### Refinement zones

`domain.refinement_zones` accepts a list of local refinement targets with `name`,
`resolution_m` (metres, also on spherical domains), and one geometry specification:

- `bbox: [x0, y0, x1, y1]` (axis-aligned box in domain coordinates),
- `polygon: [[x, y], ...]` (closed or open ring in domain coordinates), or
- `center: [x, y]` with `radius` (metres).

Zones lower the background target size field inside the region and transition smoothly out
to the surrounding mesh under the gradient limit [@persson2006mesh; @roberts2019oceanmesh2d].
Global coastline-cleaning thresholds still use `nearshore_m` unless `mesh.clean` or
`mesh.clean.resolve` is set; give a `clean.resolve` polygon when small harbour moles or
narrow channels must survive cleaning.

### QA checks and runtime estimate

Every flexible mesh passes the `swanagent.mesh.quality` suite before SWAN runs, plus
flexible-mesh pre-flight checks:

- **SWAN hard limits** [@swanteam2024manual]: maximum interior angle $\le 143^\circ$ and
  4–10 triangles per interior vertex (enforced as hard errors here; SWAN 41.51 itself only
  warns), counter-clockwise orientation, single connected component, no duplicate/unused
  nodes, and every boundary vertex marked.
- **Minimum angle:** hard floor $20^\circ$ (`HARD_MIN_ANGLE`), warning below $25^\circ$
  (`WARN_MIN_ANGLE`); warning above $120^\circ$ (`WARN_MAX_ANGLE`).
- **Neighbour size ratio:** $\sqrt{A_1 / A_2}$ across every shared interior edge reported as
  99th percentile (`size_ratio_p99`) and maximum (`size_ratio_max`) so abrupt transitions
  show up immediately.
- **Output points in wet elements:** every requested point is verified to lie inside the
  meshed wet water polygon so no point silently falls on dry land or outside the domain.
- **Run-time warning** (`swanagent.mesh_cost.estimate_runtime`, status `heuristic`):
  estimates serial/OpenMP wall-clock time as
  $t = c \, N_{\text{nodes}} \, N_f \, N_\theta \, W / N_{\text{threads}}^{0.8}$,
  calibrated from two Linux SWAN 41.51 serial runs at Pelabuhan Ratu (5,529 nodes $\times$
  216 steps $\to$ 16 min; 9,926 nodes stationary $\to$ 41 s; 38 frequencies $\times$ 36
  directions). The thread-scaling exponent 0.8 is a guess. Sets `warn = True` above 50,000
  nodes or 1 hour estimated.

### Diagnostic figure (I3)

`swanagent.mesh_figure.plot_mesh_diagnostic(stem, out=None, zones=None, points=None, theme=None)`
produces figure `I3` (default `<stem>_mesh_diag.png` plus `<stem>_mesh_diag.json` sidecar):

- **Main panel:** node bathymetry from `<stem>.bot` (`tripcolor`, bathymetry colormap from
  `swanagent.style.cmap("depth")`; falls back to element size if `.bot` is absent) with a
  thin mesh wireframe overlay, land and open-side boundary markers, dashed refinement zone
  boxes, and labelled output points, in equal metric aspect ($\cos\varphi_0$ correction on
  spherical meshes).
- **Zoom insets (up to 4):** one per refinement zone (bbox padded by 10%), then one per
  output point (window of 15 local element sizes) until 4 insets are filled; with neither,
  one inset centred on the finest elements.
- **Quality box:** node and triangle counts, projected edge length min/max (m), min/max
  angle (deg), neighbour size ratio p99 and max, and the `PASS` / `FAIL` verdict from
  `mesh.quality`.

### SWAN 41.51 limits on unstructured and flexible meshes

The SWAN 41.51 manual and implementation restrict several features on unstructured meshes
[@swanteam2024manual]:

- **Forbidden by SWAN 41.51 on meshes:** `SETUP` (wave-induced set-up), `SURFBEAT`,
  `GROUP` output, and diffraction smoothing (`DIFFRACTION ... smpar`/`smnum`) are not
  supported on unstructured grids.
- **Diffraction refused by `swan-agent`:** SWAN 41.51 permits unsmoothed phase-decoupled
  diffraction [@holthuijsen2003phase] on unstructured meshes, but without smoothing the
  scheme does not reliably converge on real coastal meshes; `swan-agent` therefore refuses
  `diffraction: true` on unstructured and flexible meshes. Use a regular or nested grid for
  harbour diffraction or wave setup.
- **Nesting:** SWAN 41.51 allows a regular grid nested inside an unstructured mesh, but
  regular-in-mesh nesting is not yet built in `swan-agent`; use `refinement_zones` inside
  one mesh or nested regular grids instead.
- **Parallel execution:** unstructured meshes do not work with SWAN's MPI build; run serial
  or OpenMP.
- **Synthetic example:** `examples/flexible_bay.yaml` (bathymetry generated deterministically
  by `scripts/make_flexible_bay.py` into `examples/flexible_bay/bay_bathy.asc`, 6 km $\times$
  4 km Cartesian bay with headland, 400 m $\times$ 300 m harbour basin, and breakwater
  obstacle; no downloads, runs in under 30 s).
