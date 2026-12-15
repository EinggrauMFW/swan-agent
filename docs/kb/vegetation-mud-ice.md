---
workflow: vegetation-mud-ice
title: Vegetation, mud, and sea ice
skills: [swan-wave-model]
modules: []
scripts: []
tests:
  - tests/test_request_veg_mud_ice.py
  - tests/test_swangen_veg_mud_ice.py
  - tests/test_mud_nonstat.py
  - tests/test_second_site.py
related: [swan-runs, forcing, water-levels]
verified: 2026-12-12 d053401
---

# Vegetation, mud, and sea ice

Configures SWAN 41.51 wave dissipation and wind-scaling source terms for aquatic/coastal vegetation canopies (`VEGETATION`, `INPGRID NPLANTS`), viscous fluid-mud beds (`MUD`, `INPGRID MUDLAYER`), and sea-ice cover (`ICE`, `INPGRID AICE`/`HICE`, `SET ICEWIND`, `SICE`). Use this page when modelling mangrove fringes, seagrass/saltmarsh attenuation, muddy coasts, or marginal ice zones; use [`swan-runs.md`](swan-runs.md) for general SWAN setup and [`forcing.md`](forcing.md) for fetching Overture Maps mangrove polygons.

## Scope

Answers:
- How do I specify uniform, zoned, or gridded vegetation (`VEGETATION`), mud layers (`MUD`), or sea ice (`ICE` / `SICE`) in a request YAML or `swangen` spec?
- Which physical formulations are implemented for each process in SWAN 41.51?
- Why and how does `swan-agent` cap mud-layer thickness relative to water depth?
- Which extra output columns (`DISVEG`, `NPLANTS`, `DISMUD`, `AICE`, `HICE`, `DISICE`) are added automatically?

Does not cover:
- General SWAN physics, grids, nesting, and numerics ([`swan-runs.md`](swan-runs.md)).
- Bathymetry editing to carve intertidal depths inside mangrove polygons ([`coastal-structures.md`](coastal-structures.md)).
- Downloading Overture land-cover polygons (`fetch landcover`, documented in [`forcing.md`](forcing.md)).
- **Out of scope (not in SWAN):** cohesive mud transport, consolidation, and mud-coast / mangrove-coast morphological accretion (SWAN `MUD` computes wave dissipation only; use **Delft3D-FM** D-Morphology or **MIKE 21 MT**).

## Inputs and outputs

Implementation lives in:
- Request resolution (`src/swanagent/request.py`): `_resolve_vegetation()`, `_resolve_mud()`, `_cap_mud()`, `_ArrayField`, `_resolve_ice()`, `_ice_field()`, `_scalar_file_provider()`, `_apply_scalar_provider()`, constants `VEG_KEYS`, `MUD_KEYS`, `MUD_MAX_FRACTION`, `ICE_KEYS`.
- Spatial field providers (`src/swanagent/providers.py`): `ZoneScalarField`, `GriddedScalarFile`, `ScalarGridFile`, `netcdf_has_var()`, `Bathymetry.min_depth_around()` (implemented on `ElevationGrid`, `GEBCO`, `BottomFile`), and NetCDF variable auto-detection tuples `NPLANTS_NAMES`, `MUD_NAMES`, `AICE_NAMES`, `HICE_NAMES`.
- `.swn` generation (`src/swangen/generator.py`): `Generator._vegetation()`, `Generator._mud()`, `Generator._ice_input()`, `Generator._sice()`, and `Generator.startup()` (`SET ... ICEWIND`).

Request keys (also valid per-nest in `nests`; see [`.agents/skills/swan-wave-model/references/request-schema.md`](../../.agents/skills/swan-wave-model/references/request-schema.md)):
- `vegetation`: `height`, `diameter` (or `diamtr`), `drag`, `nstems` (or multi-layer `layers: [...]`), optional `iveg`/`method` (`1`/`suzuki` or `2`/`jacobsen`), and optional spatial density via `zones`, `grid` (2D/3D NetCDF, optional `var`), or `file` (raw SWAN grid).
- `mud`: `layer` (or `thickness`) or spatial `zones`/`grid`/`file`, optional `rhom`, `viscm`, `rhow`, `viscw`, and `max_fraction` (default `0.5`, set `null` to disable).
- `ice`: `aice` (`0..1` scalar or `{grid|file}`), optional `hice` (m, scalar or `{grid|file}`), or top-level `grid` (`aice_var`/`hice_var`) or `zones`, optional `method` (`r19`, `d15`, `m18`, `r21b`, or `none`), method parameters (`coeffs`/`c0`..`c6` for `r19`; `chf` for `d15`/`m18`; `chf` and `npf` for `r21b`), and `icewind` (`0` = wind scaled by $1 - a_{\text{ice}}$, `1` = unscaled).

Automatic output columns appended to point, transect, and map tables (`request._one_grid()`):
- Vegetation: `DISVEG` (plus `NPLANTS` when spatially varying).
- Mud: `DISMUD`.
- Sea ice: `AICE`, `HICE` (when ice thickness is given), and `DISICE` (when `SICE` is active).

## Method

### Vegetation (`VEGETATION`)

Writes `VEGE <iveg> <height> <diamtr> <nstems> <drag> [...]` [@swanteam2024manual]:
- **Method 1 (`iveg=1`, default, Suzuki et al.):** Multi-layer vertical schematization [@suzuki2012wave] extending the Mendez & Losada random-wave cylinder-drag model [@mendez2004empirical]. Accepts a single layer or a list of vertical `layers`.
- **Method 2 (`iveg=2`, Jacobsen et al.):** Frequency-distributed canopy dissipation [@jacobsen2019frequency]. Single-layer only (enforced in both `request._resolve_vegetation` and `swangen.generator._vegetation`).
- When spatial `zones`, `grid`, or `file` is supplied, `INPGRID NPLANTS` provides the spatially varying stem density (stems/m²) and `nstems` in `VEGETATION` acts as an integer multiplier (default `1`). There are no physical defaults for `height`, `diameter`, `drag`, or `nstems`: all must come from the request.

### Fluid mud (`MUD`)

Writes `MUD` using SWAN 41.51's Ng (2000) two-layer viscous Stokes boundary-layer model [@ng2000water; @swanteam2024manual]. SWAN defaults are $\rho_m = 1300\ \text{kg/m}^3$ and $\nu_m = 0.0076\ \text{m}^2/\text{s}$.

**Mud depth cap (`request._cap_mud`):** Ng's model assumes a mud layer thin compared with the water depth. For long waves, the modified wave number scales approximately as $k_{\text{mud}} \approx k\bigl(1 - (\rho_w / \rho_m)\, d_m / (2h)\bigr)$, which turns negative once the mud layer $d_m$ is thicker than the water depth $h$. For constant or zoned mud layers, `_cap_mud()` evaluates the shallowest bathymetry depth `bathy.min_depth_around()` (minimum of the 4 source pixels around each query point) over the $3 \times 3$ neighbourhood of computational cells around every node, adds the minimum run water level `wl_min`, and caps the layer thickness at $d_m \le f_{\max} \max(h_{\min}, 0)$ with $f_{\max} = \texttt{MUD\_MAX\_FRACTION} = 0.5$. If any wet node is capped, the mud layer is written as an `INPGRID MUDLAYER` (`_ArrayField`) and an `assumption:` note is logged. This cap is a numerical guard; Ng (2000) specifies no threshold.

### Sea ice (`ICE` and `SICE`)

- Input block `(c)` writes `ICE <aice> <hice>` for scalar components and/or `INPGRID AICE` / `INPGRID HICE` for gridded/zoned fields (`GriddedScalarFile` enforces $0 \le a_{\text{ice}} \le 1$ and $h_{\text{ice}} \ge 0$, replacing NaNs with `0.0`).
- Physics block `(e)` writes `SICE <method> [...]` [@swanteam2024manual]:
  - `R19` (default): empirical polynomial attenuation with 7 coefficients $c_0 \dots c_6$ (does not require `hice`).
  - `D15`, `M18`: ice-thickness-dependent formulations accepting optional `chf` (require `hice`).
  - `R21B`: accepts optional `chf` (default `2.9` inserted by `swangen` when only `npf` is given) and `npf` (SWAN default 4.5; requires `hice`).
  - SWAN defaults for `D15` and `M18` are `chf` 0.1 and 0.059.
  - `method: none`: suppresses `SICE` so sea ice acts only through `SET ICEWIND` wind scaling.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Mud thickness cap fraction of min depth | 0.5 | `swanagent.request.MUD_MAX_FRACTION` | this project | heuristic |
| Mud density $\rho_m$ ($\text{kg/m}^3$) | 1300 | - | `swanteam2024manual` | swan-default |
| Mud kinematic viscosity $\nu_m$ ($\text{m}^2/\text{s}$) | 0.0076 | - | `swanteam2024manual` | swan-default |
| Vegetation default method `iveg` | 1 | - | `suzuki2012wave` | published |
| Vegetation multiplier `nstems` with spatial grid | 1 | - | `swanteam2024manual` | swan-default |
| `SICE R21B` fallback `chf` when `npf` set | 2.9 | - | `swanteam2024manual` | swan-default |
| `ZoneScalarField` background default | 0.0 | - | this project | heuristic |

## Data sources and access

- **Mangrove land cover:** Overture Maps `base/land_cover` (ESA WorldCover, 10 m generalised polygons) on public S3 `overturemaps-us-west-2` (anonymous), fetched via `python -m swanagent.fetch landcover --kind mangrove` (requires `landcover` extra). Full dataset is 128 files (~100 GB); the fetcher prunes row groups by bbox statistics directly (pyarrow's struct filter did not prune on Windows), reading ~3 row groups in 1–2 min for a coastal box. See [`forcing.md`](forcing.md) for fetch options.
- **Mud thickness / rheology and sea-ice grids:** User-supplied (zones, NetCDF, or SWAN ASCII grids); no built-in global fetcher exists.

## SWAN quirks and workarounds

- **`VEGETATION` requires integer `iveg` and integer `nstems`:** SWAN 41.51 raises `Wrong type of data` if `iveg` is omitted before floats or if `nstems` has a decimal point (`100.`), and rejects multiple layers for `iveg=2`. `swangen.generator._vegetation()` always writes integer `iveg` and `nstems` and validates single-layer for `iveg=2`. Guarded by `tests/test_swangen_veg_mud_ice.py`.
- **`MUD` reads `[layer]` as its first positional argument:** With `INPGRID MUDLAYER`, writing `MUD 1300. 0.0076` silently sets `layer=1300` and `rhom=0.0076`. `swangen.generator._mud()` writes bare `MUD` or keyworded `MUD RHOM ... VISCM ...` whenever `layer` is omitted. Guarded by `tests/test_swangen_veg_mud_ice.py`.
- **`MUD` (Ng 2000) blows up with silent `Hs = 0` when mud is thicker than water:** A 0.3 m layer turns $k_{\text{mud}}$ negative below ~0.1 m water depth; NaN spreads over all wet cells within one time step while SWAN still writes `norm_end`. In time-varying runs, SWAN's bilinear interpolation of the bottom grid can flood a node next to a 1-pixel island to a few cm on a rising tide. `request._cap_mud()` uses `Bathymetry.min_depth_around()` across a $3 \times 3$ cell neighbourhood at `wl_min`, and `pipeline.run_spec()` adds `nan_output` and `no_waves` FAIL checks. Guarded by `tests/test_mud_nonstat.py`.
- **`ICE` vs `SICE` placement and `R19` coefficient padding:** `ICE [aice] [hice]` belongs in input block `(c)` and requires both numbers even when one is gridded or unused (`swangen` writes `0.`). `SICE` belongs in physics block `(e)`, and partial `R19` coefficients leave SWAN's built-in defaults ($c_2 = 1.06 \times 10^{-3}$, $c_4 = 2.3 \times 10^{-2}$, Meylan et al. 2014 polynomial; user manual, `SICE`) active unless all 7 slots are written (`swangen` pads unspecified slots with `0.`). `SET ... ICEWIND` must appear after `NAUTICAL`/`CARTESIAN`. Guarded by `tests/test_swangen_veg_mud_ice.py`.

## Checks and validation

- Offline unit tests: `tests/test_request_veg_mud_ice.py` (request validation, zones, NetCDF, mud cap), `tests/test_swangen_veg_mud_ice.py` (command formatting, integer `iveg`/`nstems`, keyworded `MUD`, `R19` padding, `ICEWIND` order), `tests/test_mud_nonstat.py` (1-pixel island rising-tide NaN reproduction and `MUD_MAX_FRACTION = 0.5` fix), and `tests/test_second_site.py` (Demak configuration).
- Live site check: 6-day Demak nonstationary nest with mud (after PR 37 `min_depth_around` fix) ran 6403 s with zero NaNs and 0.1% median nest-boundary mismatch ([`sites/demak.md`](sites/demak.md)).

## Limitations and open issues

- **Mangroves sit on dry cells in global bathymetry:** Global DEMs (GMRT/GEBCO) classify mangrove fringes as land (at Demak, 93% of WorldCover mangrove cells were dry on GMRT), so `vegetation.zones` from `fetch landcover` barely act without a local intertidal DEM or `bathymetry.edits` lowering mangrove cells below water.
- **`MUD_MAX_FRACTION = 0.5` is a numerical heuristic**, not derived from Ng (2000). Furthermore, `_cap_mud()` only applies to constant `mud.layer` and `mud.zones` (`ZoneScalarField`), not to external `mud.grid` (NetCDF) or `mud.file` inputs, and requires a vectorised `depth_at`/`min_depth_around`.
- **No physical defaults or site calibration** exist for vegetation geometry (`height`, `diameter`, `drag`, `nstems`) or mud rheology (`layer`, `rhom`, `viscm`); Demak values were guessed, and no field buoy validation exists yet for vegetation, mud, or sea-ice attenuation.
- **Sea ice (`ICE`/`SICE`)** has unit tests for `.swn` generation and request parsing, but has not yet been validated on a real polar/marginal-ice-zone site run.

## Lessons from sites

- On muddy coasts with shallow flats and tidal wetting/drying, mud thickness must be capped using the shallowest bottom-grid pixel SWAN can bilinearly interpolate (`min_depth_around`) at the lowest water level, or a single sub-cell island flooding on a rising tide triggers a grid-wide NaN ([`sites/demak.md`](sites/demak.md)).
- Overture WorldCover mangrove polygons mostly overlap dry land on GMRT (~61 m); combine with local intertidal bathymetry or `bathymetry.edits` before interpreting mangrove attenuation ([`sites/demak.md`](sites/demak.md)).
- Fluid mud dissipation is highly sensitive to layer thickness and viscosity (a 0.3 m layer cut nearshore $H_s$ by 60–75% at Demak); treat guessed mud parameters as indicative only ([`sites/demak.md`](sites/demak.md)).

## Decisions

- **2026-12-12 (Claude):** Checked against the SWAN 41.51 user manual: `MUD` defaults ($\rho_m$ 1300, $\nu_m$ 0.0076), `VEGETATION` `iveg` default 1 and `nstems` default 1 (multiplied by `NPLANTS`), Jacobsen method single-layer only, and `SICE` defaults (R19 $c_2$/$c_4$, D15 0.1, M18 0.059, R21B 2.9/4.5). The R19 quirk now names both non-zero defaults.
- **2026-12-11 (Claude):** Confirmed that only Ng (2000) [@ng2000water] is implemented for fluid mud (SWAN 41.51's `MUD` command); earlier chat overview mention of Dalrymple & Liu (1978) was removed as unsupported.
- **2026-12-09 (Claude):** Set `MUD_MAX_FRACTION = 0.5` and switched `_cap_mud()` to `Bathymetry.min_depth_around()` across a $3 \times 3$ cell neighbourhood after diagnosing the Demak rising-tide NaN with an instrumented SWAN build.

## References

- [@jacobsen2019frequency]
- [@mendez2004empirical]
- [@ng2000water]
- [@suzuki2012wave]
- [@swanteam2024manual]
