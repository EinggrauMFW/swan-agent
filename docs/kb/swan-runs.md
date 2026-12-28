---
workflow: swan-runs
title: SWAN runs (request, generator, runner, checks, plots)
skills: [swan-wave-model]
modules:
  - src/swanagent/request.py
  - src/swanagent/pipeline.py
  - src/swanagent/names.py
  - src/swanagent/quality.py
  - src/swanagent/batch.py
  - src/swanagent/runrecord.py
  - src/swanagent/sweep.py
  - src/swanagent/summary.py
  - src/swanagent/results.py
  - src/swanagent/plots.py
  - src/swangen/compare.py
  - src/swangen/generator.py
  - src/swangen/keywords.py
  - src/swan_runner/__init__.py
  - src/swan_runner/identity.py
scripts: []
tests:
  - tests/test_swanagent.py
  - tests/test_swangen.py
  - tests/test_swangen_initial.py
  - tests/test_nonstat_nesting.py
  - tests/test_safe_names.py
  - tests/test_plots.py
  - tests/test_swn_inputs_folder.py
  - tests/test_request_output_folder.py
  - tests/test_request_currents.py
  - tests/test_sweep.py
  - tests/test_zones.py
  - tests/test_results.py
  - tests/test_quality.py
  - tests/test_solver_identity.py
  - tests/test_runrecord.py
related: [setup, forcing, water-levels, vegetation-mud-ice, coastal-structures, validation, run-checks]
verified: 2026-12-28 output folder, results.csv digits, collect(kinds=)
---

# SWAN runs (request, generator, runner, checks, plots)

Turns a YAML site request (or `swangen` spec or raw `.swn`) into SWAN 41.51 inputs, runs SWAN locally (single, nested, or resumable batch), checks the run, summarizes wave parameters, and draws maps, transects, spectra and 3D figures. Use this page for core SWAN modelling, physics presets, grids, nesting, numerics, and run diagnostics; use [`forcing.md`](forcing.md) for data providers, [`water-levels.md`](water-levels.md) for tides/surge, [`vegetation-mud-ice.md`](vegetation-mud-ice.md) for canopies/mud/ice, and [`coastal-structures.md`](coastal-structures.md) for breakwaters, diffraction, and setup.

## Scope

Answers:
- How does a request YAML become a `.swn`, a SWAN 41.51 run, checks and a summary?
- Which physics and coefficients do the `coastal`, `swell`, `ocean` and `propagation` presets run?
- How are spectral and computational grids, nests and time-varying runs set up?
- How do `INITIAL` / `HOTSTART`, `PROP BSBT`, resumable `batch` runs, and automated `plots` work?
- How do I debug a SWAN NaN or run failure?

Does not cover:
- Machine setup and SWAN installation ([`setup.md`](setup.md)).
- Downloading bathymetry, ERA5, WW3, or Overture data ([`forcing.md`](forcing.md)).
- Not in SWAN (see [`start-here.md`](guides/start-here.md)): wave-driven circulation (SWAN gives `FORCE`; Delft3D-FM, XBeach, ADCIRC+SWAN), infragravity waves (XBeach, SWASH), harbour seiching (SWASH, FUNWAVE-TVD, MIKE 21 BW).
- Breakwater transmission/reflection, diffraction benchmarks, and wave setup ([`coastal-structures.md`](coastal-structures.md)).
- Satellite altimetry validation and the 12-case SWAN test bench ([`validation.md`](validation.md)).

## Inputs and outputs

Entry points (full request schema in [`.agents/skills/swan-wave-model/references/request-schema.md`](../../.agents/skills/swan-wave-model/references/request-schema.md); CLI examples in [`../cheatsheet.md`](../cheatsheet.md); fine-scale QA in [`../high-resolution-checklist.md`](../high-resolution-checklist.md); optional GitHub Actions offload in [`../site-runs.md`](../site-runs.md)):
- `swanagent request REQUEST.yaml -o RUNDIR [--threads N] [--timeout S] [--no-animation] [--no-3d]` -> `pipeline.run_request()`.
- `swanagent spec REQUEST.yaml -o OUTDIR` -> dry-run `request.build_runs()` without executing SWAN.
- `swanagent run SPEC.yaml -o RUNDIR --inputs DIR` -> `pipeline.run_spec()` from a `swangen` spec.
- `swanagent swn FILE.swn -o RUNDIR --inputs DIR [--timeout 21600]` -> `pipeline.run_spec(swn=...)` on a raw `.swn`.
- `swanagent batch LIST.txt -o OUTROOT [--jobs J] [--redo] [--rerun-warn]` -> `batch.run_batch()`: same-stem requests rejected; reuse needs marker v3 + `run_record.json` + `runcompat.decide` (see run-checks); reruns move the old folder to `_previous/`; `batch_summary.json` + exit 1 unless all PASS/WARN.
- `swanagent results RUNDIR [--format csv|parquet]` -> `results.write()`; `results.load(RUNDIR)` returns a pandas DataFrame.
- `swanagent plot RUNDIR` -> `plots.plot_run()`; `swanagent summary RUNDIR` -> reprints stored report (does not re-run checks).

Per-run outputs in `<workdir>` (and `<workdir>/<nest>/` for each nest):
- `<name>.swn`, `spec.yaml`, `request.yaml` (top-level), `<name>.prt`, `norm_end`, `<name>_pts.tab`, `<name>_pts.spc`, `<name>_<transect>.tab`, `<name>_map.tab`. Point tables carry `QB` and map tables `QB` and `DISSURF` (for the near-dry and point checks, [`run-checks.md`](run-checks.md)).
- `outcome.json`: machine-readable `RunOutcome` (`status` in `PASS|WARN|FAIL`, `stage`, `run`, `checks`, `summary`, `notes`, `nests`, `figures`, `standards_meta`). Request runs set `standards_meta` with `standards.swan_run_meta`: `defaulted_inputs` lists SWAN's default friction (JONSWAP 0.038) and breaking ($\gamma$ 0.73) when the request does not set them, and the vertical datum unless the request names it (`datum:`); `report.txt` prints them as `default:` lines. Reports citing `outcome.json` must disclose them (`numcheck`).
- `run_record.json` and `batch_done.json` (batch and sweep cases only; `request`, `run` and `swn` write neither): `batchrecord.publish` writes the record (`swanagent.run_record/1`: request, inputs, solver, output inventory) first and the v3 marker last; the marker pins the record's SHA-256. Reuse needs a compatible PASS/WARN and every required output (`outcome.json`, SWAN result files, files the deck names) at its recorded size and SHA-256; an unsafe path or a missing or changed file reruns the case. Plots and logs are optional and never force a rerun; hotfiles are recorded as `restart`. Older markers and records rerun once. Details: [run-checks](run-checks.md#is-an-earlier-run-still-valid-batch-reuse). Schema fixtures: `tests/fixtures/runrecord/`.
- `outcome.json` `run.solver` (RUN-08, `swan_runner.identity`): the exe that ran (SHA-256 of its bytes), the version from `<name>.prt`, requested vs effective MPI processes and `OMP_NUM_THREADS`, fallback reason, MPI launcher digest. Exe and launcher are hashed before launch and after exit; a change makes the run not `ok`. `identity.compare` (policy `swan_runner.solver_compat/2`) validates each side, then reruns on invalid or unknown evidence (unknown `OMP_NUM_THREADS` included) or any digest or effective-mode change; fixtures in `tests/fixtures/solver_identity/`.
- `report.txt`: human summary with `assumption:` lines, check results, and point/map wave tables.
- `results.parquet` (pyarrow) or `results.csv`, plus `results_meta.json` (top folder; `results.write`, from `run_request` and `run`/`swn`): every TABLE of every grid, no spin-up, long form (`grid`, `kind`, `location`, `name`, `time` UTC, SWAN quantities lower-cased, table digits kept; exceptions empty). Meta: run, status, conventions, units, grids, zones. Never fails the run. `collect(kinds=)` reads only some kinds. GIS and Excel files: [`convert`](convert.md).
- `zones.json` (grids with `zones:`): `summary.zone_stats` adds per-zone `n_cells`, `n_wet`, `hs_mean`, `hs_p90`, `hs_min`, `hs_max` and its position (time-varying: `run_hs_mean_max`, `run_hs_max` and times) to the map summary (`outcome.json` `summary[].zones`, `report.txt`). Equal cell weights; a zone with no cell inside says so.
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
- **Computational grid (`request._grid`):** Supports `regular` (optionally rotated in Cartesian; unrotated in spherical) and `curvilinear` (from external coordinate file, inline 2D `x`/`y`, 4 `corners`, or stretched box; validated for positive CCW cell Jacobian). Unstructured meshes: `domain.type: unstructured` builds a Triangle mesh from the request ([`meshing.md`](meshing.md)) or reuses one (`domain.mesh.file`). Box-side boundary conditions map to the mesh markers (`BOUN SIDE k CCW`, `VARIABLE` lengths shifted to each stretch), reads depths per node (`INPGRID BOTTOM UNSTRUCTURED`), writes map output on `COMPGRID`, refuses `setup`, `diffraction` and nests, runs the stationary start of a time-varying run as a separate hotstart run (`spinup/`), because SWAN 41.51 aborts on a second `COMPUTE` on a mesh.
- **Spectral grid (`request._spectrum`):** Full circle, `mdc = 36` (10°), $f_{\text{low}} = \min(0.03,\ 0.5/T_{p,\max})\ \text{Hz}$ (with $T_{p,\max} = 15\ \text{s}$ fallback for ERA5/file forcing, $8\ \text{s}$ if no waves), $f_{\text{high}} = 1.0\ \text{Hz}$, or $2.0\ \text{Hz}$ on grids whose larger cell side is at most 20 m (`FHIGH_FINE`; basin wind sea near 1-1.5 Hz; run note), $msc = \mathrm{round}(\ln(f_{\text{high}}/f_{\text{low}})/\ln 1.1)$ (~10% frequency step required by DIA [@swanteam2024manual]). A `spectrum:` override of `flow` or `fhigh` without `msc` gets `msc` recomputed. Nests may use a different spectral grid from their parent (SWAN interpolates, `BOUNDNEST1`).
- **Open boundary sides (`request.pick_sides`):** Selects every grid side whose outward normal is within `75°` of the incoming mean wave direction and is at least `50%` wet (`depth > 0.5 m`). On curvilinear grids, `BOUNDSPEC SIDE` is converted to `SEGMENT XY`.
- **Names (`request.check_names`):** run, nest and transect names become folders and files; an unsafe one (rules: `names.unsafe_name`) stops the request before `-o` is touched, and `run_spec(inside=)` clears only a folder directly in `-o`.
- **Nesting (`request.build_runs`):** Multi-level nests are checked to lie inside their parent (`_inside`) with cells no coarser than the parent (`_too_coarse`, tolerance 1%). Regular rectangular nests inside regular parents use `NGRID` + `NESTOUT`; curvilinear parents or non-rectangular nests use perimeter `POINTS` + `SPECOUT`. Children read `BOUNDNEST1 NEST '<file>' CLOSED` and inherit parent wind, water levels, currents, time, and default physics.
- **Time-varying runs and Courant guard (`request._timing`, `_one_grid`):** Default `step = 10 min`, `output = 1 hr`, `map_output = max(output, 3 hr)`, `nest_output = output`, `spinup = True` (`COMPUTE STAT <start>` before `COMPUTE NONSTAT`). If the Courant number $C = c_g(f_{\text{low}})\,\Delta t / \Delta x_{\min}$ ($c_g$ largest over the grid's depths) exceeds `10`, the builder sets `PROP BSBT` instead of SWAN's default higher-order Stelling–Leendertse (S&L) scheme.
- **Initial conditions (`swangen.generator._initial`):** `swangen` specs support `INITIAL DEFAULT`, `ZERO`, `PAR`, and `HOTSTART [SINGLE|MULTIPLE] '<file>' [FREE|UNFORMATTED]`, plus `HOTFILE '<file>'` in `compute`.
- **Sensitivity sweeps (`sweep.run_sweep`):** `--set PATH=V1,...` values (YAML) go into copies of the request (absolute paths); a path step is a key, index or item `name`, and a path missing at the top level goes to the one nest that has it. All combinations (or `--zip`) run via `batch.run_batch`; `sweep.collect` reads each `outcome.json` (nests, peak Hs, worst status) into `sweep.md/csv/json` with the change from the first variant, plus per point the wet count, depth range, highest `QB` and `dries`/`surf_zone`/`pumping` flags (`sweep.point_states`, for water-level sweeps).
- **Execution (`swan_runner.run_swan`):** Copies `<name>.swn` to `INPUT` (hash-checked; run-checks), sets `OMP_NUM_THREADS` (a `SETUP` run on several threads gets a report note, [`coastal-structures.md`](coastal-structures.md)), runs `swan.exe`, moves `PRINT` to `<name>.prt` and `Errfile` to `<name>.erf`, removes `INPUT`, and checks `norm_end`. Any runner error or non-zero exit code makes the run FAIL ([run-checks](run-checks.md)).
- **MPI:** [guide](guides/parallel-runs.md).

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

## Data sources and access

None known. (See [`forcing.md`](forcing.md) and [`water-levels.md`](water-levels.md) for all external datasets.)

## SWAN quirks and workarounds

- **Quadruplets with zero wind stop SWAN 41.51:** SWAN exits with an error when `QUAD` is active and wind is zero. `request._one_grid()` appends `OFF QUAD` automatically when no `wind` is present. Guarded by `tests/test_swanagent.py`.
- **Higher-order nonstationary propagation stops above Courant ~10:** SWAN 41.51 refuses a nonstationary S&L run when $\Delta t\, c_g(f_{\text{low}}) / \min(\Delta x, \Delta y) > 10$ ("CFL greater than 10. Consider using PROP BSBT."; `swancom5.ftn`); no hard stability limit. `request._one_grid()` switches to `PROP BSBT` above `cfl > 10` with an `assumption:` note (`tests/test_nonstat_nesting.py`).
- **One boundary file cannot be opened twice:** SWAN fails with `"File is already opened"` if two `BOUNDSPEC` entries reference the same file. Providers write one `.tpar`/`.sp2` file per point or side.
- **`NUM STAT` / `NONSTAT` must follow `STOPC` or `ACCUR`:** in the 41.51 syntax `STAT`/`NONSTAT` are options of `STOPC` (or the legacy `ACCUR`); a bare `NUM STAT 50 0.01` gives "Illegal keyword: STAT" and SWAN does not start (checked with SWAN 41.51AB). `swangen.generator.Generator.numerics()` inserts `STOPC` automatically when neither `stopc` nor `accur` is specified. Guarded by `tests/test_swangen.py`.
- **A `nan` in an input file zeroes the run without an error:** SWAN reads it, reports `norm_end` and writes $H_s = 0$ everywhere. `pipeline.run_spec()` adds `nan_output` (FAIL on any `nan` token in output tables) and `no_waves` (FAIL when every point and last-step map cell has $H_s = 0$). Guarded by `tests/test_swanagent.py`.
- **YAML parses bare `OFF`/`ON`/`YES`/`NO` as booleans:** `swangen` uses `physics.switch_off`, and `request._outputs()` rejects boolean point names. Windows UTF-8 BOMs are stripped (`utf-8-sig`) in `pipeline.load_spec()` and `batch.read_list()`.
- **Clearing `-o` when it holds inputs:** `pipeline.run_spec()` (`_inputs_inside()`) fails at stage `setup`, deleting nothing, if `-o` holds the `.swn`, spec, `--inputs` or reference folder. `run_request()` does the same at stage `request` for the request and every file it names; a request error leaves a non-empty `-o` as it is. Guarded by `tests/test_request_output_folder.py`.
- **SWAN string length limits:** `swangen` enforces project name <= 16 chars, `nr` <= 4, location `SNAME` <= 8, file name `FNAME` <= 36, and line length <= 180 chars (auto-wrapping with ` &`). SWAN counts bytes, so accented letters take 2 or 3.
- **Non-ASCII file names fail on Windows:** SWAN opens them in the ANSI code page. Requests write ASCII names inside the deck (`generator.ascii_name()`: `da nang.bot`); results keep the user's site, nest and point names. `run_swan()` refuses a UTF-8 deck with such names on Windows. Folder names are fine. Guarded by `tests/test_windows_names.py`.
- **SWAN's table $H_s$ includes a diagnostic tail:** SWAN adds an $E \propto f^{-p}$ tail above the top frequency to its integral outputs (user manual, `SET pwtail`; tech. manual eq. 3.77), so $H_s$ from the `.spc` alone is low where energy sits near `fhigh` (45% low at a PPN basin point). `swancheck.spectra.hs_tm01(..., pwtail=)` adds it. Guarded by `tests/test_swancheck.py`.
- **Debugging a SWAN NaN:** Build SWAN with `gfortran` in debug mode and add a per-grid-point NaN check after `WINDP3` in `SWOMPU`. Not `-ffpe-trap=invalid`: harmless NaNs in `FAC3WW` and the Ursell number trip it first.

## Checks and validation

Every run is checked by `swancheck.checks.check_run()` (convergence, outputs, spectra vs tables, top frequency, nest boundary, near-dry and surf-zone points), plus `nan_output` and `no_waves` (quirks above); tolerances in [`run-checks.md`](run-checks.md). `swangen` regenerates 11 of 12 SWAN test-bench `.swn` files byte-exact (`ring` is command-identical via `swangen.compare.same_commands`). Offline suites: `tests/test_swanagent.py`, `tests/test_swangen.py`, `tests/test_swangen_initial.py`, `tests/test_nonstat_nesting.py`, `tests/test_plots.py`, `tests/test_swn_inputs_folder.py`, `tests/test_request_currents.py`.

## Limitations and open issues

- Unstructured meshes from the request: no nests, no `setup` or `diffraction` ([`meshing.md`](meshing.md)).
- `numerics.prop` in `swangen` currently only exposes `BSBT` (otherwise SWAN uses its defaults: SORDUP for stationary and S&L for nonstationary runs on structured grids; `PROP` itself only offers `BSBT` and `GSE`).
- The Courant guard takes the fastest depth and the smallest cell of the grid, so it can choose `PROP BSBT` (more diffusive) slightly before SWAN needs it. Shorten `time.step` for S&L.
- Stationary spin-ups on steep or complex domains can stall below 99.5% convergence and abort child nests ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md)); check `accuracy` in `report.txt` before large batches and raise `numerics.stat.mxitst` if needed.
- Uncertainty quantification on SWAN physics settings, bathymetry, or forcing is not implemented.
- CMIP6 climate wave scenarios are not implemented (weather windows and downtime: [`operations.md`](operations.md)).
- Heuristic defaults (Parameters table, check tolerances) may need site-specific adjustment for narrow swell or fine harbour grids (see [`../high-resolution-checklist.md`](../high-resolution-checklist.md)).

## Lessons from sites

- PPN port grid (6.6 m cells, wind 13 m/s): at `fhigh` 1 Hz, 70% of KOLAM1's energy was in the tail; at 2 Hz 12%, Hs 0.092 -> 0.104 m, other points under 1% change. Set the fine-grid default ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md)). A basin point can mislead: KOLAM2 fell 0.34 -> 0.10 m from crest 2 to 4 m, the west-basin zone mean 0.59 -> 0.51 m.
- Multi-level nesting achieves < 0.1% median boundary $H_s$ mismatch when parent and child grids share forcing and the child edge lies in wet, well-resolved parent cells ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md), [`sites/demak.md`](sites/demak.md)).
- Silent `Hs = 0` runs with `norm_end` (a `nan` in forcing or a mid-run instability) led to `nan_output`, `no_waves` and the 90% `nest_boundary` FAIL ([`sites/demak.md`](sites/demak.md)).
- Default 1-hour timeout for `swanagent swn` was too short for fine multi-day nests; raised to 6 hours to match `batch` ([`sites/demak.md`](sites/demak.md)).

## Decisions

- **2026-12-17 (Claude):** After Enric Günther's review (swanmodel-users): `QB`/`DISSURF` in request outputs, sweep point states, `datum:` key, and `standards_meta` on every request run so default friction, breaking and datum are disclosed. Checks moved to [`run-checks.md`](run-checks.md).
- **2026-12-15 (Claude):** From a Claude Science session on the PPN port runs: tail in the spectra check, fine-grid `fhigh`, `sweep`, `zones:` and one tidy results file (Parquet with pyarrow, else CSV, so the core install stays numpy + PyYAML); all described above.
- **2026-12-12 (Claude):** Checked against the SWAN 41.51 manuals (= https://delftwaves.github.io/swan-docs/), the 41.51 source (`swanmain.ftn`, `swanpre1.ftn`) and live 41.51AB runs. Confirmed every swan-default in the Parameters table, plus `GEN3 WESTH`, `DRAG WU`, DIA `iquad 2` and `STOPC` 99.5%. Default since 41.45 (change log; 41.01-41.41 used Komen [@komen1984existence], Zijlema drag, LTA [@eldeberky1996nonlinear]); the 41.51 technical manual's Zijlema remark is stale. Corrected the Courant and `NUM STAT` quirks.
- **2026-12-11 (Claude):** Corrected the earlier overview: default `GEN3` is `WESTH`, not Komen; default triads are `DCTA` [@booij2009distributed], not LTA. `GEN3 KOMEN` and `TRIAD LTA` run only when written.
- **2026-12-09/10 (Claude):** `nan_output`, `no_waves`, 90% `nest_boundary` FAIL, 6 h `swn` timeout and the `_inputs_inside()` guard (quirks and lessons above).
- **2026-12-08 (Faris):** 3D figures plot the seabed painted with $H_s$ (not a flat plane or $H_s$-height surface); maps, animations, and 3D views are all generated by default unless `--no-animation`/`--no-3d` is passed.
- `2026-12-15 (Antigravity, PR 77)`: new map functions in `swanagent.plots`: set-up domain map (depth, forced sides, nests, obstacles, points), $T_p$ and direction maps, $H_s / H_{s,\text{ref}}$ ratio map and harbour agitation map with operational limit contours. Gallery in `docs/kb/figures.md`.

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
