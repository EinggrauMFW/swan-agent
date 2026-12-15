---
workflow: swan-runs
title: SWAN runs (request, generator, runner, checks, plots)
skills: [swan-wave-model]
modules:
  - src/swanagent/request.py
  - src/swanagent/pipeline.py
  - src/swanagent/batch.py
  - src/swanagent/summary.py
  - src/swanagent/plots.py
  - src/swangen/compare.py
  - src/swangen/generator.py
  - src/swangen/keywords.py
  - src/swan_runner/__init__.py
  - src/swancheck/checks.py
  - src/swancheck/parsers.py
scripts: []
tests:
  - tests/test_swanagent.py
  - tests/test_swangen.py
  - tests/test_swangen_initial.py
  - tests/test_nonstat_nesting.py
  - tests/test_plots.py
  - tests/test_swn_inputs_folder.py
  - tests/test_request_currents.py
  - tests/test_zones.py
related: [setup, forcing, water-levels, vegetation-mud-ice, coastal-structures, validation]
verified: 2026-12-15 c3a1ae0
---

# SWAN runs (request, generator, runner, checks, plots)

Turns a plain YAML site request (or lower-level `swangen` spec or raw `.swn` command file) into SWAN 41.51 inputs, executes SWAN locally (single run, multi-level nested hierarchy, or resumable batch), runs automated sanity and consistency checks, summarizes wave parameters, and draws maps, transects, spectra, and 3D figures. Use this page for core SWAN modelling, physics presets, grids, nesting, numerics, and run diagnostics; use [`forcing.md`](forcing.md) for data providers, [`water-levels.md`](water-levels.md) for tides/surge, [`vegetation-mud-ice.md`](vegetation-mud-ice.md) for canopies/mud/ice, and [`coastal-structures.md`](coastal-structures.md) for breakwaters, diffraction, and setup.

## Scope

Answers:
- How does `swan-agent` translate a request YAML into a `.swn` file, run SWAN 41.51, check convergence, and summarize outputs?
- What physics formulations and coefficients do the `coastal`, `swell`, `ocean`, and `propagation` presets actually run in SWAN 41.51?
- How are spectral grids, regular/rotated/curvilinear computational grids, multi-level nests, and time-varying runs configured?
- How do `INITIAL` / `HOTSTART`, `PROP BSBT`, resumable `batch` runs, and automated `plots` work?
- How do I debug a SWAN NaN or run failure?

Does not cover:
- Machine setup and SWAN installation ([`setup.md`](setup.md)).
- Downloading bathymetry, ERA5, WW3, or Overture data ([`forcing.md`](forcing.md)).
- Breakwater transmission/reflection, diffraction benchmarks, and wave setup ([`coastal-structures.md`](coastal-structures.md)).
- Satellite altimetry validation and the 12-case SWAN test bench ([`validation.md`](validation.md)).

## Inputs and outputs

Entry points (full request schema in [`.agents/skills/swan-wave-model/references/request-schema.md`](../../.agents/skills/swan-wave-model/references/request-schema.md); CLI examples in [`../cheatsheet.md`](../cheatsheet.md); fine-scale QA in [`../high-resolution-checklist.md`](../high-resolution-checklist.md); optional GitHub Actions offload in [`../site-runs.md`](../site-runs.md)):
- `swanagent request REQUEST.yaml -o RUNDIR [--threads N] [--timeout S] [--no-animation] [--no-3d]` -> `pipeline.run_request()`.
- `swanagent spec REQUEST.yaml -o OUTDIR` -> dry-run `request.build_runs()` without executing SWAN.
- `swanagent run SPEC.yaml -o RUNDIR --inputs DIR` -> `pipeline.run_spec()` from a `swangen` spec.
- `swanagent swn FILE.swn -o RUNDIR --inputs DIR [--timeout 21600]` -> `pipeline.run_spec(swn=...)` on a raw `.swn` (default timeout 6 h).
- `swanagent batch LIST.txt -o OUTROOT [--jobs J] [--threads N] [--timeout 21600] [--redo]` -> `batch.run_batch()` (resumable via `batch_done.json`, logs to `batch.log`, PID in `batch.pid`).
- `swanagent plot RUNDIR` -> `plots.plot_run()`; `swanagent summary RUNDIR` -> reprints stored report (does not re-run checks).

Per-run outputs in `<workdir>` (and `<workdir>/<nest>/` for each nest):
- `<name>.swn`, `spec.yaml`, `request.yaml` (top-level), `<name>.prt`, `norm_end`, `<name>_pts.tab`, `<name>_pts.spc`, `<name>_<transect>.tab`, `<name>_map.tab`.
- `outcome.json`: machine-readable `RunOutcome` (`status` in `PASS|WARN|FAIL`, `stage`, `run`, `checks`, `summary`, `notes`, `nests`, `figures`).
- `report.txt`: human summary with `assumption:` lines, check results, and point/map wave tables.
- `zones.json` (grids with `zones:`): the zone polygons; `summary.zone_stats` adds per-zone `n_cells`, `n_wet`, `hs_mean`, `hs_p90`, `hs_min`, `hs_max` and its position (and `run_hs_mean_max`, `run_hs_max` with times in time-varying runs) to the map table's summary (`outcome.json` `summary[].zones`, `report.txt`). Cells are equally weighted (regular frames; on an unstructured mesh a node average). A zone with no map cell inside (smaller than a cell) says so instead of giving numbers.
- `figures/`: `hs_map_peak.png`, `hs_map_max.png`, `hs_map_nested.png`, `hs_animation.gif`, `hs_3d.png`, `timeseries.png`, `spectra_polar.png`, `spectra_1d.png`, `spectrogram.png`, `transect_<n>.png`, `setup_map.png`, `obstacles_zoom.png`.

## Method

`swan-agent` drives SWAN 41.51 [@booij1999third; @ris1999third; @swanteam2024manual], a third-generation spectral wave action balance model.

### Physics presets and SWAN 41.51 defaults

`request.PRESETS` maps preset names to bare SWAN keywords so SWAN 41.51 applies its built-in defaults [@swanteam2024manual]:
- `coastal` (default) and `swell`: `GEN3`, `BREAKING`, `FRICTION`, `TRIAD`.
- `ocean`: `GEN3` (note: SWAN 41.51 still applies depth-induced breaking unless `OFF BREAKING` is given; only `coastal`/`swell` add friction and triads).
- `propagation`: `OFF WINDG`, `OFF QUAD`, `OFF WCAP` (linear propagation only).

The SWAN 41.51 defaults active under those bare keywords are:
- **Wind input (`GEN3 WESTH`):** modified Yan (1987) [@yan1987improved] with Wu (1982) wind drag (`DRAG WU`) [@wu1982wind].
- **Whitecapping (`GEN3 WESTH`):** saturation-based dissipation [@alves2003performance; @vanderwesthuysen2007nonlinear], $S_{ds,\text{break}}(\sigma,\theta) = -C'_{ds}\left(B(k)/B_r\right)^{p/2}(\tanh kh)^{(2-p_0)/4}\sqrt{gk}\,E(\sigma,\theta)$ with $B(k) = \int_0^{2\pi} c_g k^3 E(\sigma,\theta)\,d\theta$.
- **Quadruplets (`QUAD`, `iquad=2`):** Discrete Interaction Approximation (DIA) [@hasselmann1985computations]. Automatically disabled (`OFF QUAD`) by `request._one_grid()` when no wind is supplied.
- **Depth-induced breaking (`BREAKING CONSTANT`):** Battjes–Janssen bore model [@battjes1978energy], $D_{\text{tot}} = -\tfrac{1}{4}\alpha_{BJ} Q_b (\bar\sigma / 2\pi) H_{\max}^2$, $H_{\max} = \gamma d$, $(1-Q_b)/\ln Q_b = -(H_{\text{rms}}/H_{\max})^2$.
- **Bottom friction (`FRICTION JONSWAP CONSTANT`):** $S_{ds,b}(\sigma,\theta) = -C_f \frac{\sigma^2}{g^2 \sinh^2 kd} E(\sigma,\theta)$ [@hasselmann1973jonswap] with $C_f = 0.038\ \text{m}^2/\text{s}^3$ [@zijlema2012bottom].
- **Triads (`TRIAD DCTA`):** Distributed Collinear Triad Approximation [@booij2009distributed].

### Grids, boundaries, nesting, and numerics

- **Conventions:** Requests always write `SET NAUTICAL` (coming-from, clockwise from north), except ambient `currents` which use oceanographic going-towards (`u` east, `v` north). Spherical runs with `ElevationGrid` bathymetry set `SET DEPMIN 0.05`. Bare numeric durations default to minutes (`providers.parse_duration`). Relative paths resolve from the request file's directory (`request.resolve_paths`).
- **Computational grid (`request._grid`):** Supports `regular` (optionally rotated in Cartesian; unrotated in spherical) and `curvilinear` (from external coordinate file, inline 2D `x`/`y`, 4 `corners`, or stretched box; validated for positive CCW cell Jacobian). Unstructured meshes: `domain.type: unstructured` builds a Triangle mesh from the request (coastline, size function, SWAN rules; [`meshing.md`](meshing.md)), or reuses one (`domain.mesh.file`). The builder maps box-side boundary conditions to the mesh markers (`BOUN SIDE k CCW`, `VARIABLE` lengths shifted to each stretch), reads depths per node (`INPGRID BOTTOM UNSTRUCTURED`), writes map output on `COMPGRID`, refuses `setup`, `diffraction` and nests, and runs the stationary start of a time-varying run as a separate hotstart run (`spinup/`), because SWAN 41.51 aborts on a second `COMPUTE` on a mesh. `swangen`, `swancheck` and `plots` also take hand-made meshes.
- **Spectral grid (`request._spectrum`):** Full circle, `mdc = 36` (10°), $f_{\text{low}} = \min(0.03,\ 0.5/T_{p,\max})\ \text{Hz}$ (with $T_{p,\max} = 15\ \text{s}$ fallback for ERA5/file forcing, $8\ \text{s}$ if no waves), $f_{\text{high}} = 1.0\ \text{Hz}$, or $2.0\ \text{Hz}$ on grids whose larger cell side is at most 20 m (`FINE_GRID_M`, `FHIGH_FINE`; harbour basins, where short local wind sea and triad harmonics peak near 1-1.5 Hz; logged as a run note), $msc = \mathrm{round}(\ln(f_{\text{high}}/f_{\text{low}})/\ln 1.1)$ (~10% frequency step required by DIA [@swanteam2024manual]). A `spectrum:` override of `flow` or `fhigh` without `msc` gets `msc` recomputed, so the step stays 10% (before 2026-12-15 it kept the 1 Hz count). Nests may use a different spectral grid from their parent: SWAN interpolates the nest boundary spectra to the nest's frequencies (user manual, `BOUNDNEST1`).
- **Open boundary sides (`request.pick_sides`):** Selects every grid side whose outward normal is within `75°` of the incoming mean wave direction and is at least `50%` wet (`depth > 0.5 m`). On curvilinear grids, `BOUNDSPEC SIDE` is converted to `SEGMENT XY`.
- **Nesting (`request.build_runs`):** Multi-level nests are checked to lie inside their parent (`_inside`) with cells no coarser than the parent (`_too_coarse`, tolerance 1%). Regular rectangular nests inside regular parents use `NGRID` + `NESTOUT`; curvilinear parents or non-rectangular nests use perimeter `POINTS` + `SPECOUT`. Children read `BOUNDNEST1 NEST '<file>' CLOSED` and inherit parent wind, water levels, currents, time, and default physics.
- **Time-varying runs and Courant guard (`request._timing`, `_one_grid`):** Default `step = 10 min`, `output = 1 hr`, `map_output = max(output, 3 hr)`, `nest_output = output`, `spinup = True` (`COMPUTE STAT <start>` before `COMPUTE NONSTAT`). If the deep-water Courant number $C = c_{g,\text{deep}}\,\Delta t / \Delta x_{\min}$ (with $c_{g,\text{deep}} = g T_{p,\max} / 4\pi$) exceeds `10`, the builder sets `PROP BSBT` instead of SWAN's default higher-order Stelling–Leendertse (S&L) scheme.
- **Initial conditions (`swangen.generator._initial`):** `swangen` specs support `INITIAL DEFAULT`, `ZERO`, `PAR`, and `HOTSTART [SINGLE|MULTIPLE] '<file>' [FREE|UNFORMATTED]`, plus `HOTFILE '<file>'` in `compute`.
- **Execution (`swan_runner.run_swan`):** Copies `<name>.swn` to `INPUT`, sets `OMP_NUM_THREADS`, runs `swan.exe`, moves `PRINT` to `<name>.prt` and `Errfile` to `<name>.erf`, removes `INPUT`, and checks `norm_end`.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Gravity $g$ ($\text{m/s}^2$) | 9.81 | `swanagent.request.G` | `swanteam2024manual` | published |
| Metres per degree latitude | 111320.0 | `swanagent.request.M_PER_DEG` | this project | published |
| Whitecapping $C_{ds}$ (`GEN3 WESTH`) | 5.0e-5 | - | `vanderwesthuysen2007nonlinear` | swan-default |
| Whitecapping $B_r$ (`GEN3 WESTH`) | 1.75e-3 | - | `vanderwesthuysen2007nonlinear` | swan-default |
| Quadruplet DIA $\lambda$ | 0.25 | - | `hasselmann1985computations` | swan-default |
| Quadruplet DIA $C_{nl4}$ | 3.0e7 | - | `hasselmann1985computations` | swan-default |
| Breaking $\alpha_{BJ}$ (`BREAKING CONSTANT`) | 1.0 | - | `battjes1978energy` | swan-default |
| Breaking breaker index $\gamma$ | 0.73 | - | `battjes1978energy` | swan-default |
| Bottom friction $C_f$ ($\text{m}^2/\text{s}^3$) | 0.038 | - | `zijlema2012bottom` | swan-default |
| Triad DCTA `trfac` | 4.4 | - | `booij2009distributed` | swan-default |
| Default directional bins `mdc` | 36 | - | this project | heuristic |
| Default upper frequency $f_{\text{high}}$ (Hz) | 1.0 | - | this project | heuristic |
| Auto boundary side max angle (deg) | 75.0 | - | this project | heuristic |
| Auto boundary side min wet depth (m) | 0.5 | - | this project | heuristic |
| Courant switch threshold to `PROP BSBT` | 10 | - | `swanteam2024manual` | heuristic |
| Exception-value match tolerance | 1e-6 | `swan_runner.EXCEPTION_ABS` | this project | heuristic |
| Reference check $H_s$ relative tolerance | 0.05 | `swancheck.checks.Options.hs_rtol` | this project | heuristic |
| Reference check $T_{m01}$ relative tolerance | 0.05 | `swancheck.checks.Options.tm01_rtol` | this project | heuristic |
| Reference check absolute floor (m or s) | 0.02 | `swancheck.checks.Options.abs_floor` | this project | heuristic |
| Spectra vs table $H_s$ relative tolerance (tail added) | 0.05 | `swancheck.checks.Options.spc_hs_rtol` | this project | heuristic |
| Share of $m_0$ in SWAN's diagnostic tail before `resolution:` WARN | 0.25 | `swancheck.checks.Options.tail_share_max` | this project | heuristic |
| High-frequency tail power `pwtail` (read from the `.swn`) | 4 (`GEN3` KOMEN/WESTH), 5 (`GEN1`, `GEN2`, `GEN3 JANSSEN`), or `SET PWTAIL` | `swancheck.parsers.SwnInput.pwtail` | `swanteam2024manual` (SET) | documented |
| Nest boundary median $H_s$ WARN tolerance | 0.10 | - | this project | heuristic |

## Data sources and access

None known. (See [`forcing.md`](forcing.md) and [`water-levels.md`](water-levels.md) for all external datasets.)

## SWAN quirks and workarounds

- **Quadruplets with zero wind stop SWAN 41.51:** SWAN exits with an error when `QUAD` is active and wind is zero. `request._one_grid()` appends `OFF QUAD` automatically when no `wind` is present. Guarded by `tests/test_swanagent.py`.
- **Higher-order nonstationary propagation stops above Courant ~10:** SWAN 41.51 does not start a nonstationary S&L run when its rough Courant number exceeds 10 (error "It is inadvisable to use the higher order scheme for nonstationary computation with CFL greater than 10. Consider using PROP BSBT."; `swancom5.ftn` of the 41.51 source). SWAN computes that number from the group speed of the lowest computed frequency at each point, $\Delta t\, c_g(f_{\text{low}}) / \min(\Delta x, \Delta y)$, and its source notes there is no hard stability limit. `request._one_grid()` switches to `PROP BSBT` above `cfl > 10` and records an `assumption:` note. Guarded by `tests/test_nonstat_nesting.py`. Our estimate uses the deep-water group speed at $T_{p,\max}$, which is slower than SWAN's lowest-frequency speed in deep water, so the guard can miss a case SWAN rejects (see Limitations).
- **One boundary file cannot be opened twice:** SWAN fails with `"File is already opened"` if two `BOUNDSPEC` entries reference the same file. Providers write one `.tpar`/`.sp2` file per point or side.
- **`NUM STAT` / `NONSTAT` must follow `STOPC` or `ACCUR`:** in the 41.51 syntax `STAT`/`NONSTAT` are options of `STOPC` (or the legacy `ACCUR`); a bare `NUM STAT 50 0.01` gives "Illegal keyword: STAT" and SWAN does not start (checked with SWAN 41.51AB). `swangen.generator.Generator.numerics()` inserts `STOPC` automatically when neither `stopc` nor `accur` is specified. Guarded by `tests/test_swangen.py`.
- **A `nan` in an input file zeroes the run without an error:** SWAN reads `nan` in a TPAR or other input file, reports `norm_end`, and writes $H_s = 0$ everywhere. `pipeline.run_spec()` adds `nan_output` (FAIL on any `nan` token in output tables) and `no_waves` (FAIL when every point and last-step map cell has $H_s = 0$). Guarded by `tests/test_swanagent.py`.
- **YAML parses bare `OFF`/`ON`/`YES`/`NO` as booleans:** `swangen` uses `physics.switch_off` instead of `off`, and `request._outputs()` rejects boolean point names. Windows UTF-8 BOMs from PowerShell 5.1/Notepad are stripped via `encoding="utf-8-sig"` in `pipeline.load_spec()` and `batch.read_list()`.
- **Clearing `-o` when it holds inputs:** `pipeline.run_spec()` calls `_inputs_inside()` before `shutil.rmtree(workdir)` and fails at stage `setup` without deleting anything if `-o` contains the `.swn`, spec, `--inputs`, or reference folder. Guarded by `tests/test_swn_inputs_folder.py`.
- **SWAN string length limits:** `swangen` enforces project name <= 16 chars, `nr` <= 4, location `SNAME` <= 8, file name `FNAME` <= 36, and line length <= 180 chars (auto-wrapping with ` &`).
- **SWAN's table $H_s$ includes a diagnostic tail:** SWAN adds an $E \propto f^{-p}$ tail above the highest computed frequency to every integral output (user manual, output warning and `SET pwtail`; technical manual eqs. 3.77 and 3.81), so $H_s$ integrated from the written `.spc` alone comes out low where energy sits near the top frequency. On the PPN Palabuhanratu port grid (6.6 m cells, `fhigh` 1 Hz, local wind sea at about 1.3 Hz) the bare integral was 45% low at one basin point; with the tail all six points match the table to 0.02 m. `swancheck.spectra.hs_tm01(..., pwtail=)` adds the tail; guarded by `tests/test_swancheck.py::test_spectral_tail_matches_swan` and `test_spc_hs_matches_table`.
- **Debugging a SWAN NaN:** Build SWAN with `gfortran` in debug mode and add a per-grid-point NaN check after `WINDP3` in `SWOMPU`. Do **not** rely on `-ffpe-trap=invalid`: SWAN routinely produces harmless NaNs in `FAC3WW` and in the Ursell-number computation that trip FPE traps before the real failure.

## Checks and validation

`swancheck.checks.check_run()` and `pipeline.run_spec()` run on every execution:
- `norm_end`, `prt_errors`, `prt_warnings` (flags `SERIOUS_WARNINGS`: boundary file exhausted, outside comp./bottom grid, no boundary), `prt_stop`, `prt_nan`.
- `accuracy`: checks every stationary computation block reaches required convergence (default 99.5%); nonstationary runs with `mxitns=1` (no convergence lines) emit a `WARN`.
- `output:<file>` and `consistency:<spc>` (integrates `.spc` plus SWAN's $f^{-p}$ tail above the top frequency, $E(f_h) f_h / (p-1)$ added to $m_0$, vs table `HS` within `spc_hs_rtol = 5%`).
- `resolution:<spc>` (WARN when more than `tail_share_max = 25%` of a point's $m_0$ lies in that tail: SWAN does not propagate the tail, so the top frequency `fhigh` is too low for that point).
- `nan_output` (FAIL on any NaN in tables) and `no_waves` (FAIL if all $H_s = 0$ at points and last map time).
- `nest_boundary` (`checks.nest_consistency`): compares child outer-ring $H_s$ against bilinearly (regular/rotated) or barycentrically (curvilinear) interpolated parent $H_s$ at shared times where parent $H_s > 0.1\ \text{m}$ (`PASS` <= 10% median diff, `WARN` > 10%, `FAIL` >= 90%).
- `swangen` regenerates 11 of 12 SWAN test-bench `.swn` files byte-exact (`ring` is command-identical via `swangen.compare.same_commands`).
- Offline unit suites: `tests/test_swanagent.py`, `tests/test_swangen.py`, `tests/test_swangen_initial.py`, `tests/test_nonstat_nesting.py`, `tests/test_plots.py`, `tests/test_swn_inputs_folder.py`, `tests/test_request_currents.py`.

## Limitations and open issues

- Unstructured meshes from the request: no nests, no `setup` or `diffraction` ([`meshing.md`](meshing.md)).
- `numerics.prop` in `swangen` currently only exposes `BSBT` (otherwise SWAN uses its defaults: SORDUP for stationary and S&L for nonstationary runs on structured grids; `PROP` itself only offers `BSBT` and `GSE`).
- The Courant guard estimates $c_g$ from $T_{p,\max}$ in deep water, while SWAN checks the group speed of the lowest computed frequency ($f_{\text{low}}$, often 0.03 Hz, about twice as fast in deep water). A deep, fine, long-step run can pass our guard and still be refused by SWAN; shorten `time.step` or set `numerics.prop: bsbt` if the `.prt` shows the CFL error.
- Stationary spin-ups on steep or complex domains can fail to reach 99.5% convergence (blocking child nests); check `accuracy` in `report.txt` and increase `numerics.stat.mxitst` if needed.
- Uncertainty quantification on SWAN physics settings, bathymetry, or forcing is not implemented.
- CMIP6 climate wave scenarios are not implemented (weather windows and downtime: [`operations.md`](operations.md)).
- Heuristic defaults in the Parameters table (`mdc`, `fhigh`, `75°` side angle, `0.5 m` wet depth, `CFL = 10`, check tolerances) may need site-specific adjustment for narrow swell or fine harbour grids (see [`../high-resolution-checklist.md`](../high-resolution-checklist.md)).

## Lessons from sites

- PPN Palabuhanratu port grid (6.6 m cells, wind 13 m/s): at `fhigh` 1 Hz, 70% of the inner-basin point's energy (KOLAM1) was in SWAN's diagnostic tail and its peak period was undefined. Rerun at 2 Hz (msc 44, same convergence, 99.77%): tail share 12%, Hs 0.092 -> 0.104 m, peak 0.98 s; the five other points changed by under 1%. This set the 2 Hz fine-grid default ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md)).
- Multi-level nesting achieves < 0.1% median boundary $H_s$ mismatch when parent and child grids share forcing and the child edge lies in wet, well-resolved parent cells ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md), [`sites/demak.md`](sites/demak.md)).
- A stationary spin-up that stalls below 99.5% convergence aborts child nests; always inspect `accuracy` before running large batches ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md)).
- Silent `Hs = 0` runs with `norm_end` can occur from a single `nan` in forcing or a mid-run instability; `nan_output`, `no_waves`, and the 90% `nest_boundary` FAIL threshold were added after observing this in production ([`sites/demak.md`](sites/demak.md)).
- Default 1-hour timeout for `swanagent swn` was too short for fine multi-day nests; raised to 6 hours to match `batch` ([`sites/demak.md`](sites/demak.md)).

## Decisions

- **2026-12-15 (Claude):** Default top frequency 2 Hz on grids with cells <= 20 m (about 20% more frequencies, msc 37 -> 44 for flow 0.03); `msc` recomputed when a user overrides `flow`/`fhigh`. Suggested by the Claude Science session on the PPN port runs and checked by rerunning that grid.
- **2026-12-15 (Claude):** The spectra-vs-table check now adds SWAN's high-frequency tail (`pwtail` read from the `.swn`) and a separate `resolution:` WARN flags points whose energy is mostly in that tail, instead of a false `consistency` WARN (found in Claude Science on the PPN port grid, where the bare integral was 45% low at KOLAM1).
- **2026-12-15 (Claude):** Added `zones:` (named polygons, per grid) with mean/p90/max Hs in every report, after the PPN crest sweep showed the KOLAM2 point dropping 0.34 -> 0.10 m from crest 2 to 4 m while the west-basin mean only went 0.59 -> 0.51 m.
- **2026-12-12 (Claude):** Checked this page against the SWAN 41.51 user and technical manuals (the same 41.51 text as the official online docs linked from https://delftwaves.github.io/swan-docs/), the 41.51 source (`swanmain.ftn` initial values, `swanpre1.ftn` command parsing) and live SWAN 41.51AB runs. Confirmed: `GEN3` default `WESTH` with $C_{ds} = 5.0 \times 10^{-5}$, $B_r = 1.75 \times 10^{-3}$; `DRAG WU` default; DIA `iquad 2`, $\lambda = 0.25$, $C_{nl4} = 3 \times 10^7$; `BREAKING CONSTANT` $\alpha = 1.0$, $\gamma = 0.73$ (on by default); `FRICTION JONSWAP CONSTANT` 0.038; `TRIAD` default DCTA, `trfac` 4.4 ($p = 4/3$); `STOPC` $npnts = 99.5\%$; string limits. These defaults date from 41.45 (SWAN change log: Westhuysen, Wu drag and DCTA became default then); 41.01 to 41.41 used Komen, the Zijlema (2012) drag fit and LTA. Note the 41.51 technical manual still says the Zijlema fit is used "since version 41.01"; the user manual and the code say `WU`. Corrected the Courant and `NUM STAT` quirks.
- **2026-12-11 (Claude):** Corrected earlier project overview statements: SWAN 41.51's default `GEN3` is `WESTH` (Van der Westhuysen et al. whitecapping + Yan wind input), not Komen [@komen1984existence]; default triads are `DCTA` [@booij2009distributed], not LTA [@eldeberky1996nonlinear]. `GEN3 KOMEN` and `TRIAD LTA` are only used when written explicitly.
- **2026-12-10 (Claude):** Added `_inputs_inside()` guard in `pipeline.run_spec()` so `-o DIR --inputs DIR` fails safely instead of deleting inputs.
- **2026-12-09 (Claude):** Added `nan_output` and `no_waves` FAIL checks, set `nest_boundary` >= 90% median diff to FAIL, and raised `swanagent swn --timeout` default to 6 h.
- **2026-12-08 (Faris):** 3D figures plot the seabed painted with $H_s$ (not a flat plane or $H_s$-height surface); maps, animations, and 3D views are all generated by default unless `--no-animation`/`--no-3d` is passed.

## References

- [@alves2003performance]
- [@battjes1978energy]
- [@booij1999third]
- [@booij2009distributed]
- [@eldeberky1996nonlinear]
- [@hasselmann1973jonswap]
- [@hasselmann1985computations]
- [@komen1984existence]
- [@ris1999third]
- [@swanteam2024manual]
- [@vanderwesthuysen2007nonlinear]
- [@wu1982wind]
- [@yan1987improved]
- [@zijlema2012bottom]
