---
workflow: coastal-structures
title: Coastal structures, diffraction, wave setup and harbour bathymetry edits
skills: [swan-wave-model, swan-validate]
modules: [src/swanagent/bathyedit.py, src/swancheck/coastal.py, src/swanagent/port.py]
scripts: [scripts/validate_coastal.py, scripts/check_setup_openmp.py, scripts/compare_obstacles.py, scripts/port_design.py]
tests: [tests/test_coastal.py, tests/test_obstacles_trans.py, tests/test_bathyedit.py, tests/test_port.py, tests/test_compare_scripts.py]
related: [swan-runs, forcing, validation, coastal-impact]
verified: 2026-12-28 SETUP triad selection
---

# Coastal structures, diffraction, wave setup and harbour bathymetry edits

Models sub-grid breakwaters and piers (`OBSTACLE`), phase-decoupled diffraction (`DIFFRACTION`), radiation-stress wave setup (`SETUP`), and local harbour-scale bathymetry edits (`bathyedit.py`) inside SWAN 41.51 runs, and verifies them against analytic/reference solutions and A/B comparisons. Do not use a phase-averaged SWAN model for harbour resonance (seiching), wave agitation inside narrow harbour mouths (< 1–2 wavelengths) requiring phase-resolving Boussinesq/mild-slope models, or structural stability/overtopping calculations (use [`coastal-impact`](coastal-impact.md) for EurOtop run-up and overtopping).

## Scope

Answers:

- How much do breakwaters shelter a harbour basin or entrance (`obstacles:`, `scripts/compare_obstacles.py`), what are the directional/period agitation coefficients $K_d$ and berth downtime (`swanagent.port`, `scripts/port_design.py agitation`)?
- What preliminary rock armour mass ($M_{50}$, $D_{n50}$, Hudson / Van der Meer / Van Gent, toe rock) and crest elevation matrix (EurOtop 2018) does a breakwater require (`scripts/port_design.py armour|crest`)?
- How do waves diffract around a breakwater tip or through a gap (`diffraction: true`)?
- How much wave setup and setdown develops across an open-coast surf zone (`setup: true`, Cartesian grids only)?
- How do I refine a coarse global bathymetry (GMRT/GEBCO) with an OpenStreetMap coastline, dredged basins, entrance channels, or spike removal for a harbour nest (`bathymetry.resample` and `bathymetry.edits`)?
- Do SWAN's obstacle transmission/reflection, diffraction, and setup match reference solutions (`scripts/validate_coastal.py`)?

Does not answer:

- Mean overtopping discharge, crest sensitivity, or beach run-up — use [`coastal-impact`](coastal-impact.md).
- General SWAN grid setup, nesting, and non-coastal physics — use [`swan-runs`](swan-runs.md).
- Fetching Overture/OSM breakwaters or global bathymetry — use [`forcing`](forcing.md).
- Satellite altimetry and SWAN test-bench validation — use [`validation`](validation.md).
- **Out of scope (not in SWAN):** 2D wave-driven currents and circulation (**Delft3D-FM**, **XBeach**, **ADCIRC+SWAN**), long waves / seiching / harbour resonance (**SWASH**, **FUNWAVE-TVD**, **MIKE 21 BW**), moored ship motions (**AQWA**, **OrcaFlex**, **WAMIT**, **aNySIM**), harbour siltation (**Delft3D-FM**, **TELEMAC/SISYPHE**, **MIKE 21 MT**), and detailed 3D overtopping or impulsive loads (**OpenFOAM** / **DualSPHysics** CFD or physical wave-flume/basin tests).

## Inputs and outputs

Request keys (full schema in [request-schema.md](../../.agents/skills/swan-wave-model/references/request-schema.md); CLI examples in [cheatsheet.md](../cheatsheet.md)):

- `obstacles`: list of dicts on the top-level request and/or per nest (`_obstacle` and `_coastal` in `src/swanagent/request.py`). Allowed keys: `name`, `line` (at least two `[x, y]` or `[lon, lat]` corners), `transmission` (scalar `0..1`, `"goda"`, `"dangremond"`, or 1D/2D spectral table/list/CSV), `crest` (m above datum), `slope` (deg, for d'Angremond), `width` (m crest width, for d'Angremond), `alpha`, `beta` (Goda coefficients), `reflection` (`0..1`), `diffuse` (`bool` or `RDIFF` factor), `estimated`, `note`. Run notes describe each obstacle from the values the run uses (crest, transmission, reflection); `estimated: true` adds a separate "position and shape are ESTIMATED" note. `note` is printed as "user note: ...", and when it states a crest, reflection or transmission number that differs from the value used (a note copied from another sensitivity variant), the note is flagged `[NOTE OUT OF DATE: ...]` (`request._note_clashes`).
- `diffraction`: `true` (auto-smoothed `DIFFRAC 1 0.2 smnum 1`) or a dict `{idiffr, smpar, smnum, cgmod}` (per-grid or inherited by nests).
- `setup`: `true` or `{supcor: float}` (Cartesian grids only; automatically adds `SETUP` to output tables).
- `bathymetry.resample` (step in degrees) and `bathymetry.edits`: ordered list of `{land, min_depth, slope}` or `{polygon, depth, mode: set|min|fill}` dicts (`src/swanagent/bathyedit.py`).

Scripts and outputs:

- `python scripts/validate_coastal.py -o runs/coastal [--fig PATH]`: runs four synthetic SWAN cases (`transmission`, `reflection`, `diffraction` with/without `DIFFRACTION`, `setup`) and writes `results.json` (metrics and `verdict: PASS|FAIL`) and `coastal_validation.png`.
- `python scripts/compare_obstacles.py NO_OBST_GRID OBST_GRID -o OUTDIR`: compares paired runs without and with obstacles and writes `obstacles_points.md`, `obstacles_summary.json`, and `obstacles_compare.png` (three-panel map of $H_s$ without, $H_s$ with, and ratio with/without). Time-varying runs: the table is for the storm peak (largest mean $H_s$ over the points without obstacles), the maps for the map output nearest to it; both state their time (`time`, `map_time`).
- `python scripts/port_design.py armour|crest|agitation ... -o OUTDIR`: preliminary rock armour & toe sizing (Hudson, Van der Meer 1988, Van Gent 2003, Gerding 1993), EurOtop 2018 required crest elevation matrix (`crest_design.png`), and harbour agitation coefficient ($K_d$) tables from cases in the YAML or finished run folders (offshore wave from the run's `request.yaml`; for a run without one constant wave, `{run: FOLDER, hs_off: M, tp: S, dir: DEG}`) (`swanagent.port` also provides `berth_downtime` per named berth).
- `swanagent plot` also renders `obstacles_transmission.png` for `TRANS1D`/`TRANS2D` obstacles.

## Method

### Obstacles (sub-grid breakwaters)

Breakwaters are written as SWAN `OBSTACLE` polylines (`Generator.obstacle` in `src/swangen/generator.py`) [@swanteam2024manual]. Four transmission modes are supported:

1. **Constant (`TRANSM Kt`)**: scalar $K_t \in [0, 1]$ (default `0.0` when neither `transmission` nor `crest` is given).
2. **Goda (`DAM GODA hgt [alpha beta]`)** (default when `crest` is given): height-dependent transmission over a dam or breakwater crest [@goda1967laboratory; @seelig1980laboratory; @swanteam2024manual, eq. 2.131]:
   $$K_t = 0.5\left[1 - \sin\left(\frac{\pi}{2\alpha}\left(\frac{F}{H_i} + \beta\right)\right)\right], \qquad -\beta - \alpha \le \frac{F}{H_i} \le \alpha - \beta$$
   with $K_t = 1$ below the lower bound and $K_t = 0$ above the upper bound, where $F$ is the freeboard (crest minus water level) and $H_i$ is incident $H_s$. Default $\alpha = 2.6$, $\beta = 0.15$ (1:1.5 slope). Valid for slopes gentler than about 1:0.7 [@swanteam2024manual].
3. **d'Angremond (`DAM DANGREMOND hgt slope Bk`)** [@dangremond1996wave; @swanteam2024manual, eq. 2.132–2.133]:
   $$K_t = -0.4\frac{F}{H_i} + 0.64\left(\frac{B}{H_i}\right)^{-0.31}\left(1 - e^{-0.5\xi_p}\right)$$
   clamped to $[0.075, 0.9]$, with crest width $B$ (`width` / `bk`) and $\xi_p = \tan\alpha / \sqrt{H_i / L_{0p}}$; SWAN switches to the wide-crest form when $B > 10 H_i$.
4. **Frequency- and direction-dependent (`TRANS1D` / `TRANS2D`)** [@swanteam2024manual]: `resolve_obstacle_transmission` in `src/swangen/generator.py` interpolates user frequency/period tables or CSV files onto SWAN's spectral grid (`spectral_grid_bins`), yielding `msc + 1` frequency coefficients for `TRANS1D`, or `mdc` (`CIRCLE`) / `mdc + 1` (`SECTOR`) direction rows × `msc + 1` frequencies for `TRANS2D`. Direction rows match SWAN's internal spectral bin order: `cdir[j] = alpc + (j + 0.5) * 360 / mdc`, mapped to nautical coming-from via $(180 + \text{nor} - \text{cdir}) \bmod 360$.

Reflection writes `REFL coef [RDIFF fac]` (specular by default; diffuse when `diffuse` is set). Energy conservation is enforced per bin: $K_r^2 + \max(K_t)^2 \le 1$, and `REFL` requires a `CIRCLE` spectrum. For `goda`/`dangremond` obstacles with `reflection > 0`, `_obstacle` in `src/swanagent/request.py` rejects crests at or below the constant/default water level (`crest <= level`) before SWAN runs, because submerged crests can yield $K_t \to 1$ and abort SWAN with `Kt^2 + Kr^2 > 1` (set `reflection: 0` for submerged reefs or raise `crest` above water level). For rubble mounds under swell, reflection is typically $0.38$–$0.53$ [@zanuttigh2008reflection].

### Diffraction

`diffraction: true` enables SWAN's phase-decoupled refraction–diffraction approximation [@holthuijsen2003phase; @swanteam2024manual]. `_coastal` in `src/swanagent/request.py` writes `DIFFRAC 1 0.2 smnum 1` with:

- smoothing parameter $a = 0.2$ (`smpar`);
- number of smoothing passes $n = \mathrm{clamp}\!\left(\mathrm{round}\!\left(L^2 / (12\,\Delta x^2)\right),\, 1,\, 20\right)$ (`smnum`), where $L$ is the wavelength at $T_{p,\max}$ and the median wet depth (`_typical_depth`, fallback 10 m), giving a filter width $\varepsilon_x = \tfrac{1}{2}\sqrt{3n}\,\Delta x \approx L/4$;
- in stationary runs without explicit `numerics.stat`, under-relaxation `NUM STOPC STAT 50 0.01`.

**Departure from the SWAN manual:** the manual suggests under-relaxation first and smoothing as an alternative. `swanagent` always enables smoothing because testing showed under-relaxation alone failed to converge and grew edge spikes (see SWAN quirks). The builder warns when $\Delta x > L/5$ (SWAN recommends $L/10$ to $L/5$ near tips).

### Wave setup

`setup: true` writes `SETUP [supcor]`, adding wave-induced setup from radiation-stress divergence [@longuethiggins1964radiation; @swanteam2024manual] to the water depth during computation (zero at the deepest grid point unless `supcor` is given). Refused on `spherical` grids; intended for open coasts only, not closed basins.

### Harbour bathymetry edits

`src/swanagent/bathyedit.py` refines a coarse elevation grid (positive up) for harbour nests via bilinear resampling (`resample`) and sequential edits (`apply`):

- `land`: cells inside land polygons (GeoJSON or corner lists; `osm_land` converts OSM `natural=coastline` ways keeping land on the left) are raised to at least `LAND_ELEV` (+3.0 m). Wet cells outside the polygons that the source grid marks dry or shallower than `min_depth` (0.5 m) are assigned a chamfer-distance ramp $d = d_{\min} + s \cdot r$ (default $s = 0.02$).
- `polygon` with `mode: set` (default) sets depth to $D$; `mode: min` deepens cells to at least $D$ (dredged channel); `mode: fill` replaces cells inside the polygon by inverse-distance-weighted ($1/(r^2 + 10^{-6})$) interpolation from wet cells within $2.5\,\max(\Delta x, \Delta y)$ outside it.

All edits are engineering adjustments with no literature formula; every edit is logged in the run notes.

### Reference solutions (`src/swancheck/coastal.py`)

- `transmitted_hs` / `reflected_hs`: $H_{s,t} = K_t H_{s,i}$ and $H_{s,r} = \sqrt{1 + K_r^2}\,H_{s,i}$.
- `transmitted_hs_1d` / `transmitted_hs_2d`: $H_s = 4\sqrt{\int K_t^2 E\,df}$ (and over direction for 2D).
- `fresnel_kd`: Fresnel half-plane amplitude averaged in energy over a JONSWAP spectrum ($\gamma = 3.3$) [@hasselmann1973jonswap] and Gaussian directional spread (Goda's random-wave diffraction [@goda2010random]).
- `bj_setup_1d`: 1D cross-shore Battjes–Janssen energy balance ($\alpha = 1.0$, $\gamma = 0.73$, $T_{m01} \approx T_p/1.2$) [@battjes1978energy] coupled with $dS_{xx}/dx = -\rho g (h + \eta)\,d\eta/dx$ [@longuethiggins1964radiation].

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Gravity $g$ | 9.81 | `swancheck.coastal.G` | standard | published |
| Land edit elevation (m) | 3.0 | `swanagent.bathyedit.LAND_ELEV` | this project | heuristic |
| Land edit minimum wet depth $d_{\min}$ (m) | 0.5 | - | this project | heuristic |
| Land edit nearshore ramp slope $s$ | 0.02 | - | this project | heuristic |
| Fill-mode neighbour ring (cells) | 2.5 | - | this project | heuristic |
| Default obstacle transmission $K_t$ | 0.0 | - | this project | heuristic |
| Goda transmission default $\alpha, \beta$ | 2.6, 0.15 | - | `seelig1980laboratory` | published |
| Obstacle grid-line nudge threshold (cells) | 0.05 | - | this project | heuristic |
| Obstacle grid-line nudge offset (cells) | 0.25 | - | this project | heuristic |
| Diffraction smoothing `smpar` (SWAN default 0 = no smoothing; manual recommends 0.2) | 0.2 | - | `swanteam2024manual` | published |
| Diffraction smoothing passes `smnum` | `clamp(round(L^2/(12 dx^2)), 1, 20)` | - | `swanteam2024manual` | heuristic |
| Diffraction stationary under-relaxation `mxitst`, `alfa` (SWAN defaults 50, 0.00; manual suggests `alfa` 0.01 for diffraction) | 50, 0.01 | - | `swanteam2024manual` | published |
| Typical depth fallback for diffraction $L$ (m) | 10.0 | - | this project | guess |
| Rubble-mound reflection guidance $K_r$ | 0.38–0.53 | - | `zanuttigh2008reflection` | published |

## Data sources and access

- **Breakwaters and piers:** Overture Maps (`base/infrastructure`, class `breakwater`/`pier`, derived from OSM) on S3 `overturemaps-us-west-2` (anonymous via `pyarrow`, ~2 s for a coastal bbox); see [`forcing`](forcing.md#data-sources-and-access).
- **Coastline / land polygons:** OpenStreetMap editing API (`https://api.openstreetmap.org/api/0.6/map?bbox=...`, anonymous, small boxes only, `python -m swanagent.fetch osm-land` -> `bathyedit.osm_land`, ODbL).

## SWAN quirks and workarounds

- **Obstacle on a grid line gets double transmission:** SWAN 41.51 tests every link between neighbouring grid points; a breakwater sitting on a grid row with $K_t = 0.2$ transmitted $0.04$ of $H_s$. `_off_grid_lines` in `src/swanagent/request.py` nudges corners within 0.05 cells of a regular grid line by +0.25 cells and logs a note. Guarded by `tests/test_coastal.py::test_request_obstacles_and_diffraction` and `tests/test_obstacles_trans.py::test_request_trans1d_2d_nudging_and_modes`.
- **Diffraction without smoothing diverges:** with `NUM STOPC STAT 50 0.01` alone, the breakwater-tip case reached only 55–72% wet convergence after 50 iterations and grew 20–260 m edge spikes. Adding `DIFFRAC 1 0.2 smnum 1` converged in 8 iterations and matched Fresnel. Guarded by `tests/test_coastal.py::test_request_obstacles_and_diffraction` and `scripts/validate_coastal.py`.
- **No setup or diffraction on unstructured meshes:** SWAN 41.51 does not support `SETUP` or diffraction smoothing on meshes and does not move obstacles off mesh vertices, so `request.py` refuses `setup` and `diffraction` with `domain.type: unstructured` ([`meshing.md`](meshing.md); `tests/test_mesh.py::test_request_refuses_setup_and_diffraction`). Use a regular harbour grid for them.
- **`NUM STAT` requires `STOPC`:** SWAN 41.51 rejects `NUM STAT 50 0.01` ("Illegal keyword: STAT"); `swangen` writes `NUM STOPC STAT 50 0.01`. Guarded by `tests/test_coastal.py::test_generator_stat_needs_stopc`.
- **`OBSTACLE` option order:** SWAN 41.51AB requires `TRANS1D|TRANS2D` -> `REFL` -> `FREEBOARD` -> `LINE` (putting `REFL` before `TRANS1D` fails). `Generator.obstacle` enforces this order and wraps lines at 160 chars (`&`). Guarded by `tests/test_obstacles_trans.py::test_swangen_trans1d_direct_wrapping_and_order`.
- **`FREEBOARD` with `TRANS1D`/`TRANS2D`:** SWAN warns because freeboard modifiers only apply to constant transmission; `swangen` emits a generator warning. Guarded by `tests/test_obstacles_trans.py::test_swangen_obstacle_validation_and_freeboard_warning`.
- **`SETUP` on spherical grids and MPI:** SWAN 41.51 does not compute setup correctly on lon/lat grids and flags it as an error (level 2: "setup will not be compute correctly with spherical coordinates"), so with the default `SET MAXERR 1` it does not start the computation (checked with SWAN 41.51AB); so `request.py` refuses `setup` with `coordinates: spherical` (`tests/test_coastal.py::test_setup_request`).
- **`SETUP` on several OpenMP threads:** the manual says set-up is not supported in parallel runs (MPI or OpenMP), but the 41.51 source only refuses it under MPI, and computes set-up on one thread while the others wait. Checked 2026-12-25 with `scripts/check_setup_openmp.py`: no difference on 2, 3, 4 and 8 threads (table below), so runs keep their threads and the report carries a note (`swan_runner.setup_threads_note`). `--threads 1` stays within the manual.
- **`SETUP` with `TRIAD`:** SWAN 41.51 DCTA [@booij2009distributed] stores NaN factors at dry points before setup. Flooding can spread NaN even on one thread (`accuracy`, `nan_output`). Requests with setup and triads on use `TRIAD LTA` [@eldeberky1996nonlinear] unless a method is specified. Explicit DCTA gets a warning.
- **Obstacles past grid edge or shorter than one cell:** SWAN ignores reflection at the grid edge and may miss obstacles shorter than one cell; `_coastal` logs warnings for both.

## Checks and validation

Unit and live-SWAN tests: `tests/test_coastal.py`, `tests/test_obstacles_trans.py` (11 unit + live SWAN 41.51 `TRANS1D` low-pass and `TRANS2D` directional-filter tests matching `transmitted_hs_1d`/`transmitted_hs_2d` and showing behind-breakwater `TM01` increase), and `tests/test_bathyedit.py`.

Full synthetic validation (`python scripts/validate_coastal.py -o runs/coastal`, ~1.5 min serial SWAN; last run 2026-12-08, SWAN 41.51AB, gfortran 13):

| Case | Reference | SWAN result | Tolerance | Verdict |
|---|---|---|---|---|
| `transmission` ($K_t = 0.5$, 15 m) | 0.500 | 0.497 | 5% | PASS |
| `reflection` ($K_r = 0.5$, $K_t = 0$) | 1.118 | 1.118 | 5% | PASS |
| `diffraction` (tip, $T_p = 8$ s, spread 10°, 10 m cells) | Fresnel + JONSWAP | RMSE 0.026, 0.014, 0.011 at $3L, 6L, 9L$ (no `DIFFRAC`: 0.068, 0.062, 0.053) | 0.10 | PASS |
| `setup` (1:50 beach, $H_s = 1.5$ m, $T_p = 8$ s) | 1D Battjes–Janssen + momentum | $H_s$ within 3.3%; setup at $h = 0.5$ m: 0.111 vs 0.110 m; setdown -0.010 vs -0.014 m | 10% $H_s$, 20% setup | PASS |

`SETUP` on one thread against 2, 3, 4 and 8 (2 runs each; official SWAN 41.51AB Linux build, also against our own serial gfortran 13 build; 4-core Linux, 2026-12-25). Hs, Tm01, Tm02, peak period, direction, depth and setup at every grid point, and the full spectra in the hotfile. The official Windows and Apple-silicon macOS builds also gave identical results on 2 and 4 threads (beach and storm, GitHub runners):

| Case | Setup range (m) | Largest difference |
|---|---|---|
| 1:50 beach | -0.012 to 0.185 | 0 |
| Bars, rip channels, shoal, island; oblique waves, wind | -0.018 to 0.163 | 0 |
| Same coast, 6 h storm with a moving water level | -0.024 to 0.232 | 0 |
| Same coast, breakwater and diffraction | -0.012 to 0.170 | 0 |

## Limitations and open issues

- **Phase-averaged diffraction limits:** SWAN's phase-decoupled diffraction does not resolve harbour resonance, standing-wave patterns in front of reflectors, or diffraction through very narrow mouths (~30 m); treat inner-basin $H_s$ as indicative [@holthuijsen2003phase].
- **Quarter-cell nudging skipped on curvilinear grids:** `_off_grid_lines` returns the line unchanged when `g.is_curvilinear` is true; check obstacle placement manually on curvilinear grids.
- **Setup unavailable on spherical grids and MPI builds:** open-coast Cartesian runs only. Threads were not compared on Intel Macs or on curvilinear grids.
- **Engineering heuristics in `bathyedit.py`:** `LAND_ELEV = 3.0` m, `min_depth = 0.5` m, `slope = 0.02`, and the 2.5-cell `fill` ring are arbitrary heuristics, not surveyed bathymetry.
- **Guessed inputs in typical runs:** breakwater crest elevations, reflection coefficients, and un-surveyed basin depths (e.g. silted harbours) are often guesses; `_typical_depth` falls back to 10.0 m if bathymetry sampling fails.

## Lessons from sites

- **Verify which harbour you are modelling and check basin siltation:** coarse global imagery and bathymetry can confuse neighbouring industrial and fishing harbours, and registry design depths can differ sharply from silted depths; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#harbour-and-breakwaters).
- **Run crest-height sensitivity when as-built crest elevation is unknown:** behind a low-crested breakwater, basin $H_s$ scales directly with the assumed crest height; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#harbour-and-breakwaters).
- **Directional spreading already fills part of the shadow:** even without `DIFFRACTION`, spreading carries energy behind a breakwater tip, but `DIFFRACTION` with smoothing is needed to avoid ragged shadow edges.

## Decisions

- `2026-12-28 (Codex)`: Select LTA per setup grid to avoid NaN. Nearshore Hs, mean periods and setup can change even on a bed that stays wet.

- `2026-12-22 (Claude)`: `compare_obstacles.py` maps the storm peak; it mapped the first output hour next to a table of the peak, and took each run's own peak hour. Redo such figures of time-varying runs.
- `2026-12-22 (Claude)`: `agitation` takes the offshore wave of a run folder from its `request.yaml` and stops when there is none; it assumed 1 m, 10 s, 0 deg, so $K_d$ was the local $H_s$. Recompute $K_d$ tables made from run folders before this date. `crest_design.json` is no longer overwritten by its figure's sidecar.
- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- **2026-12-15 (Claude, PR 81 review):** Van der Meer (1988) now uses the mean period $T_m$ it was fitted with: given as `tm`, or estimated as $1.1\,T_{m-1,0}\,T_z/T_p$ with DNV-RP-C205 Sec. 3.5.5's JONSWAP $T_z/T_p$ (0.778 at $\gamma = 3.3$, so $T_m \approx 0.86\,T_{m-1,0}$), disclosed. Hudson discloses that $K_D$ is applied with $H_{m0}$ (SPM 1984 uses $H_{1/10}$, about twice the mass). Agitation reports `coverage` (share of offshore sea states more than 22.5 deg or 1 s outside the modelled cases) and lists it under `extrapolated`. BS 6349-1-1 Cl 20 and 22 checked against the full text.
- **2026-12-15 (Claude):** Obstacle run notes no longer pass the free-text `note` off as the run's values: the PPN `ppn_c2` variant (crest 2 m) printed "crest +3.0 m estimated" copied from the +3 m variant's note. Notes now come from the inputs, and a contradicting `note` is flagged. Guarded by `tests/test_coastal.py::test_obstacle_note_built_from_inputs_not_copied_text`.
- `2026-12-12 (Claude)`: checked against the SWAN 41.51 manual, source and a live 41.51AB run: `smpar` 0.2 and `alfa` 0.01 are the manual's recommendations, not SWAN defaults (defaults are 0 and 0.00); `SETUP` on a spherical grid stops SWAN before computing (error level 2) instead of warning and running; `SETUP` is refused only under MPI in the source (`PARLL`), and on unstructured grids it is switched off with an error.
- `2026-12-08 (Claude)`: always enable smoothing (`DIFFRAC 1 0.2 smnum 1`) when `diffraction: true` rather than relying on under-relaxation alone, because the breakwater-tip test diverged without smoothing.
- `2026-12-08 (Claude)`: automatically nudge obstacle corners lying within 0.05 cells of a regular grid line by 0.25 cells to prevent SWAN 41.51 double transmission.
- `2026-12-09 (Antigravity)`: support `TRANS1D` and `TRANS2D` spectral obstacle transmission with strict SWAN 41.51AB option ordering (`TRANS1D|TRANS2D` -> `REFL` -> `FREEBOARD` -> `LINE`) and 160-character `&` line wrapping.
- `2026-12-09 (Claude)`: keep the PLTU coal power plant harbour as its own example (`examples/pelabuhanratu_pltu.yaml`) after separating it from the PPN fishing port.

## References

- [@battjes1978energy]
- [@booij2009distributed]
- [@dangremond1996wave]
- [@eldeberky1996nonlinear]
- [@goda1967laboratory]
- [@goda2010random]
- [@hasselmann1973jonswap]
- [@holthuijsen2003phase]
- [@longuethiggins1964radiation]
- [@seelig1980laboratory]
- [@swanteam2024manual]
- [@zanuttigh2008reflection]
