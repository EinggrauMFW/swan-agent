---
workflow: validation
title: Validation and benchmarks
skills: [swan-validate]
modules: [src/swanagent/validate.py, src/swanagent/bench.py, src/swanagent/tolerances.py, src/swanagent/refstudy.py, src/swancheck/cases.py, src/swancheck/spectra.py, src/swancheck/cli.py]
scripts: [scripts/verify_refrac.py]
tests: [tests/test_validate.py, tests/test_swancheck.py, tests/test_tolerances.py, tests/test_refstudy.py]
related: [swan-runs, forcing, coastal-structures, water-levels]
verified: 2026-12-30 in-situ point selection, Tp and time offsets (Issue #164), checked on a SWAN 41.51AB run with several points
---

# Validation and benchmarks

This workflow measures wave-model accuracy and verifies the SWAN pipeline through two complementary paths: (1) site-run validation against multi-mission satellite altimetry (`swanagent validate`) when no wave buoy is available, and (2) automated regression and physics verification against the official SWAN test bench (`swanagent bench`, `swancheck`, `scripts/verify_refrac.py`). Do not use satellite altimetry to validate nearshore or harbour wave heights within 15 km of the coast; use synthetic coastal benchmarks ([coastal-structures.md](coastal-structures.md)) or in-situ buoy/gauge records instead.

## Scope

**Questions this workflow answers:**
- How accurate is a finished spherical (`lon/lat`) site run against offshore satellite altimeter significant wave height ($H_s$), or against user-supplied in-situ buoy / ADCP / AWAC records (CSV, NDBC, CMEMS NetCDF) with extended skill metrics (HH, Willmott $d$, Q-Q tails, peak & timing errors, circular direction)?
- Do the generated `.swn` files and SWAN 41.51 executable reproduce the 12 official SWAN test-bench runs (analytical solutions, reference outputs, and Haringvliet buoy spectra)?
- How do two runs differ in an A/B sensitivity comparison (tide, breakwaters, 2D spectra)?

**Questions it does not answer:**
- Automated calibration / parameter tuning against observations (not implemented).
- Synthetic coastal structure benchmarks (transmission, reflection, diffraction, wave setup): see [coastal-structures.md](coastal-structures.md).
- A/B comparison scripts themselves live with their respective workflows: `scripts/compare_tide.py` ([water-levels.md](water-levels.md)), `scripts/compare_obstacles.py` ([coastal-structures.md](coastal-structures.md)), and `scripts/compare_spectra.py` ([forcing.md](forcing.md)).
- General per-run health checks (`norm_end`, convergence, NaNs, nest consistency): see [swan-runs.md](swan-runs.md).

## Inputs and outputs

For a runnable CSV example with no SWAN executable or downloads, see the
[buoy validation walkthrough](guides/buoy-validation.md).

See [docs/cheatsheet.md](../cheatsheet.md) for full CLI invocations.

**Altimetry validation (`swanagent validate` / `swanagent.validate.validate_run`):**
- **Inputs:** One or more spherical (`coordinates: spherical`) run directories with Hs map tables (`FRAME`/grid `TABLE` with `XP YP HS`), optional `--obs alt.csv` (for offline or stationary runs), `--era5 FILE|auto` (ERA5 forcing baseline), `--min-coast-km` (default `15.0`), `--qc` (default `1`; e.g. `1,2`), `--spinup` (default `12.0` h), `--missions`, `--no-nested`, `--no-plots`, `-o OUTDIR`, `--title`.
- **Outputs (`RUNDIR/validation/` or `-o`):**
  - `altimetry.md`: summary table (SWAN, ERA5, near-coast `< min_coast_km`), per-pass table, excluded point counts.
  - `stats.json`: overall `swan`, `swan_near_coast`, optional `era5` and `swan_same_points`, `passes`, `by_mission`, `excluded`, `bbox`, `start`/`end`, `grids`, `qc_ok`, `spinup_h`, `figures`, and `standards_meta` (`workflow: "validation"`, citing `[@iects62600_101_2015]`, `[@iso19901_1_2015]`, `[@bs6349_1_1_2013]`, with `not_assessed: ["in_situ_wave_buoy", "in_situ_tide_gauge"]`).
  - `colocated.csv`: all altimeter records in the domain box with `pass`, `grid`, `model_hs`, `era5_hs`, `use`, and `why`.
  - `altimetry_obs.csv`: raw fetched altimeter records (reusable with `--obs`).
  - Figures: `altimetry_scatter.png`, `altimetry_tracks.png`, `altimetry_passes.png`, `qq_hs.png`.

**In-situ buoy / ADCP / AWAC validation (`swanagent validate RUNDIR --insitu FILE [--point NAME] [-o OUTDIR]` / `swanagent.validate.validate_insitu`):**
- **Inputs:** User observation file in generic CSV (`time`, `hs`/`hm0`/`swh`, optional `tp`, `dir`), NDBC standard meteorological `.txt` (`WVHT`, `DPD`, `MWD`, filtering `99.00`/`999`/`MM`), or CMEMS In-Situ TAC NetCDF (`TIME`, `VHM0`, `VTPK`, `VMDR`, `VHM0_QC`; missing samples are skipped). CSV times are UTC; an offset such as `+07:00` is converted, and other text after the time (`WIB`, `PM`) is an error.
- **Point:** exactly one output point is scored (`insitu_series`). `--point` takes its name from the request and is required when the run has several points. For a point in a nest, give the nest's own folder as `RUNDIR`.
- **Quantities:** `HS`, `TPS` (else `RTP`) for Tp, and `DIR`, SWAN's mean direction. Compare it with a mean direction: a peak direction from the instrument differs when wind sea and swell come from different sides.
- **Outputs:** `insitu_stats.json`, `insitu.md`, `insitu_colocated.csv`, `insitu_qq.png` (G2), and `insitu_timeseries.png` (G3; at least three pairs, Q-Q requires five), including `bias`, `mae`, `rmse`, `si`, Hanna–Heinold `hh` [@mentaschi2013problems], Willmott `willmott_d`, Q-Q tail bias/ratios (P90/P95/P99), storm peak & timing errors (`peak_timing_stats`), and circular directional metrics (`dir_stats`).

**SWAN test bench (`swanagent bench`, `python -m swancheck`, `scripts/verify_refrac.py`):**
- **Inputs:** `SWAN_REPO` (or `--ref-root`) holding the six test-case tarballs (`refrac`, `shoal`, `slancur`, `ring`, `haringvliet`, `f32harin`) and a working SWAN executable. `swancheck` subcommands: `check`, `all`, `selftest`, `parse` (`--hs-rtol`, `--tm01-rtol`, `--min-accuracy`, `--allow-missing-norm-end`, `--fail-on-measured`, `--strict-reference`, `--json`). `scripts/verify_refrac.py` takes a `refrac.tar.gz` tarball and `--exe`.
- **Outputs:** `bench.json` and `bench.md` in the `-o` folder (plus per-run `outcome.json` and reports); `swancheck` prints status lines and optionally writes `--json`; `verify_refrac.py` prints a JSON report and exits 0 on pass.

## Method

### Satellite altimetry colocation and scoring (`src/swanagent/validate.py`)

1. **Grid discovery:** Load `HS` map grids from each run directory and (unless `nested=False`) its nested subdirectories (skipping unstructured mesh `spinup/` folders), masking non-finite values, $H_s < 0$, and dry cells ($\text{DEP} \le 0$). Sort grids finest-first by minimum grid spacing (or median triangle edge length on unstructured meshes).
2. **Observation fetch:** Select missions active during `[start, end]` from `MISSION_YEARS`, download 1° × 1° IMOS tiles covering the combined domain bounding box [@ribal2019altimetry], and read calibrated Ku-band $H_s$ (`SWH_KU_CAL`), quality flag (`SWH_KU_quality_control`), distance to coast (`DIST2COAST`), and depth (`BOT_DEPTH`).
3. **Colocation (`colocate`):** For each altimeter point, sample the finest grid covering `(lon, lat, time)` after `spinup_h` using bilinear interpolation in space on regular grids (`Grid`) or linear barycentric interpolation on unstructured triangle meshes (`UnstructuredGrid`, reading full-precision vertex coordinates from `.node` when present to avoid 4-decimal `COMPGRID` rounding collapses) and linear interpolation in time between map outputs; any point adjacent to a dry/NaN cell yields `NaN`. If `--era5` is supplied, `ERA5Hs.sample` interpolates ERA5 $H_s$ bilinearly where all four cells are valid, falling back to the nearest wet cell within $0.3^\circ$.
4. **Filtering and pass grouping:** A point is scored (`use = True`) when $0 < H_s \le H_{s,\max}$ (`20.0` m), `qc` is in `qc_ok`, `model_hs` is finite (post spin-up and wet), and `dist_coast_km >= min_coast_km`. Points failing only the coast-distance filter are reported separately as `swan_near_coast` ("not trusted"). Consecutive points of the same mission separated by more than `PASS_GAP_S` (600 s) start a new pass (`assign_passes`).
5. **Statistics (`stats`):** Over $n$ scored pairs of model $m_i$ and altimeter $o_i$:
   $$\text{bias} = \overline{m - o}, \qquad \text{RMSE} = \sqrt{\overline{(m - o)^2}}, \qquad \text{SI} = \frac{\text{RMSE}}{\bar{o}}, \qquad \text{slope}_{\text{sym}} = \sqrt{\frac{\sum m_i^2}{\sum o_i^2}}$$
   plus Pearson correlation $r$ (computed when $n > 2$ and both standard deviations are positive). Statistics are computed overall, per mission, and per pass.
   *Departure from some literature:* $\text{SI}$ uses the non-centred form ($\text{RMSE}/\bar{o}$) rather than the bias-removed centred form recommended by [@mentaschi2013problems]; the two diverge when bias is large.

### SWAN test bench and spectral integration (`src/swanagent/bench.py`, `src/swancheck/`)

1. **Pipeline (`run_benchmarks`):** For each of the 12 runs across 6 cases registered in `swancheck.cases.CASES`, generate `.swn` from `swangen` spec (or use the tarball's `.swn` when no spec exists), stage input files while excluding declared outputs and `norm_end`, execute SWAN, and run `swancheck`.
2. **Spectral moments (`src/swancheck/spectra.py`):** Measured 1D buoy variance-density spectra $E(f)$ are integrated by trapezoidal rule over $[f_{\min}, f_{\max}]$ (without a high-frequency tail). For a SWAN `.spc` compared with SWAN's own table, `hs_tm01(..., pwtail=p)` (no `fmax`) also adds SWAN's diagnostic tail, $E(f_h) f_h^{n+1}/(p-n-1)$ to $m_n$ (technical manual eq. 3.77), as SWAN does for its integral outputs:
   $$m_n = \int_{f_{\min}}^{f_{\max}} f^n E(f)\,df, \qquad H_{m0} = 4\sqrt{m_0}, \qquad T_{m01} = \frac{m_0}{m_1}$$
3. **Comparison rules:**
   - *Analytical cases* (`a11refr`, `a21sho01`, `a21sho02`, `a33curs`): transect `HS` vs `.ana` file where depth $\ge$ `min_depth` and coordinate $\le$ `max_coord`, checked against `AnalyticSpec.hs_rtol`.
   - *Field cases* (`f31har01`, `f32har01`, Haringvliet 14 Oct 1982, 21:00 UTC): point `HS` and `TM01` vs buoy spectra integrated over $0.0521\text{–}1.0\text{ Hz}$ (`MeasuredSpec.hs_rtol`, `tm01_rtol`).
   - *Reference runs:* compared against shipped SWAN 41.10/41.41 outputs (`Options.hs_rtol`, `tm01_rtol`, ignoring differences $\le$ `abs_floor`). Because `Options.strict_reference` defaults to `False`, reference differences on cases with measured buoy data produce `WARN` rather than `FAIL` (see Decisions).
4. **Standalone A11 check (`scripts/verify_refrac.py`):** Unpacks `refrac.tar.gz`, removes old outputs, runs SWAN on `a11refr.swn`, and checks $\max|\Delta H_s|$ vs reference ($\le 0.02\text{ m}$) and max relative $|\Delta H_s|$ vs `.ana` for $y \le 3800\text{ m}$ ($\le 5\%$).

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Altimeter pass-split gap (s) | 600 | `swanagent.validate.PASS_GAP_S` | this project | heuristic |
| Minimum coast distance (km) | 15.0 | - | this project | heuristic |
| Altimeter spin-up exclusion (h) | 12.0 | - | this project | heuristic |
| Allowed altimeter QC flags | 1 | - | `ribal2019altimetry` | heuristic |
| Maximum valid altimeter $H_s$ (m) | 20.0 | - | this project | heuristic |
| ERA5 nearest-cell fallback radius (deg) | 0.3 | - | this project | heuristic |
| Max panels in `altimetry_passes.png` | 12 | - | this project | heuristic |
| Analytical check $H_s$ relative tolerance | 0.02 | `swancheck.cases.AnalyticSpec.hs_rtol` | this project | heuristic |
| Analytical check minimum depth (m) | 0.5 | `swancheck.cases.AnalyticSpec.min_depth` | this project | heuristic |
| Measured buoy $H_s$ relative tolerance | 0.25 | `swancheck.cases.MeasuredSpec.hs_rtol` | this project | heuristic |
| Measured buoy $T_{m01}$ relative tolerance | 0.25 | `swancheck.cases.MeasuredSpec.tm01_rtol` | this project | heuristic |
| Reference comparison $H_s$ relative tolerance | 0.05 | `swancheck.checks.Options.hs_rtol` | this project | heuristic |
| Reference comparison $T_{m01}$ relative tolerance | 0.05 | `swancheck.checks.Options.tm01_rtol` | this project | heuristic |
| Reference comparison absolute floor (m or s) | 0.02 | `swancheck.checks.Options.abs_floor` | this project | heuristic |
| Table vs `.spc` $H_s$ relative tolerance | 0.05 | `swancheck.checks.Options.spc_hs_rtol` | this project | heuristic |

## Data sources and access

- **IMOS Multi-Mission Satellite Altimetry (`Wave-Wind-Altimetry-DM00`):** Public, anonymous HTTPS on AWS S3 (`https://imos-data.s3-ap-southeast-2.amazonaws.com/IMOS/SRS/Surface-Waves/Wave-Wind-Altimetry-DM00/<MISSION>/<20deg block>/IMOS_SRS-Surface-Waves_MW_<MISSION>_FV02_<tile>-DM00.nc`) [@ribal2019altimetry]. Tile naming uses the south-west corner with longitude in $0\text{–}360^\circ\text{E}$ (e.g. `020S_100E/..._008S-106E-DM00.nc`). Covers 18 missions from 1985 onwards (GEOSAT through Sentinel-6A and SWOT), 1 Hz (~6–7 km along-track). Each 1° × 1° tile is ~0.3 MB (full mission history), cached in `~/.cache/swanagent/altimetry` (`SWANAGENT_CACHE`). Delayed-mode: recent months may be absent (data ran to ~mid-2026 as of Dec 2026). Licence CC BY 4.0: acknowledge *"Data was sourced from Australia's Integrated Marine Observing System (IMOS)"*. S3 returns HTTP 403 for missing tiles; `_download` treats 403/404 as absent.
- **ERA5 baseline (`--era5 auto`):** Fetches hourly ERA5 $H_s$ via `swanagent.fetch.era5` [@hersbach2020era5]; see [forcing.md](forcing.md#data-sources-and-access) for ARCO-ERA5 access and speeds.
- **SWAN test-bench tarballs:** Supplied locally via `SWAN_REPO` (not committed to this repository); unpacked to `~/.cache/swanagent/reference`.

## SWAN quirks and workarounds

- **SWAN 41.51 physics changes vs 41.10/41.41 references:** Plain `GEN3` in SWAN 41.51 activates Van der Westhuysen whitecapping [@vanderwesthuysen2007nonlinear] and Yan wind input [@yan1987improved] (`IWCAP 7, IWIND 5`), whereas SWAN 41.41 references used Komen whitecapping and Snyder/Komen wind input [@komen1984existence] (`IWCAP 1, IWIND 3`). Plain `TRIAD` in SWAN 41.51 activates DCTA (`trfac 4.4`, `ITRIAD 5`) [@booij2009distributed], whereas 41.41 used LTA (`trfac 0.05`, `ITRIAD 11`) [@eldeberky1996nonlinear; @swanteam2024manual]. On Haringvliet (`f31har01`/`f32har01`), this produces ~12% $H_s$ and up to 28.6% $T_{m01}$ differences from the shipped reference (rerunning with explicit `GEN3 KOMEN DRAG WU` and `TRIAD LTA` cuts the reference diff to 9.8% $H_s$ / 8.7% $T_{m01}$ and the buoy errors to 14.5% / 13.4%, close to the reference run's own buoy errors of 12.7% / 11.9%; the rest comes from other code changes between versions). Workaround: `Options.strict_reference = False` downgrades reference diffs on buoy-checked field cases to `WARN` (guarded by `tests/test_swancheck.py`).
- **Missing `norm_end` in `refrac` and `shoal` tarballs:** Shipped reference archives omit `norm_end`; `swancheck selftest` sets `require_norm_end=False` (warning instead of failure), while live `run_benchmarks` requires `norm_end`.
- **`f32harin` boundary timestamp mismatch:** The `.swn` comment says 23:00, but it uses `f31har01.bnd` (21:00 UTC) and matches the 21:00 buoy data; `CASES["f32harin"]` points `data_case="haringvliet"` to the 21:00 buoy spectra (`wav`, `wr1`, `wr2`, `e75` mapped to buoy indices 0, 1, 2, 7).
- **`ring.spc` is a boundary input (`RFREQ`), not an output:** Excluded from output comparison.

## Checks and validation

- **Unit tests:** `pytest tests/test_validate.py tests/test_swancheck.py` (offline, synthetic lon/lat runs and CSVs, tile URLs, active missions, bilinear/linear interpolation, colocation filters, pass grouping, `swancheck` parsers and rules).
- **SWAN 41.51AB test-bench run (2026-12-08, serial gfortran, `python3 -m swanagent bench`):** 10 PASS, 2 WARN, 0 FAIL; all 12 runs converged ($\ge 99.5\%$ of wet points) and ended normally:
  - `refrac` (`a11refr`): PASS — reference 0.00%; analytical $H_s$ 0.19%, Dir 0.10°.
  - `shoal` (`a21sho01`–`04`): PASS — reference 0.00%; analytical $H_s$ 0.13% (`01`), 0.30% (`02`); stepped/unstructured (`03`/`04`) reference 0.00%.
  - `slancur` (`a33curs`): PASS — reference 0.00%; analytical $H_s$ 0.18%.
  - `ring`: PASS — reference 0.00% (210 s).
  - `haringvliet` (`f31har01`): WARN (buoys PASS) — reference $H_s$ 12.2%, $T_{m01}$ 28.6%; buoys $H_s$ 19.2%, $T_{m01}$ 14.1% (tol 25%). `f31har02`–`04`: PASS (run checks only).
  - `f32harin` (`f32har01`): WARN (buoys PASS) — reference $H_s$ 11.8%, $T_{m01}$ 10.1%; buoys $H_s$ 18.2%, $T_{m01}$ 12.4%.

## Limitations and open issues

- **Heuristic thresholds:** `PASS_GAP_S = 600` s, `min_coast_km = 15.0` km, `spinup_h = 12.0` h, `qc_ok = (1,)`, `max_hs = 20.0` m, ERA5 nearest-cell radius `0.3` deg, `max_panels = 12`, and all `swancheck` tolerances (`hs_rtol`, `tm01_rtol`, `abs_floor`, `spc_hs_rtol`, `AnalyticSpec` and `MeasuredSpec` defaults) are project heuristics rather than standard-mandated constants.
- **Along-track correlation and sample size:** 1 Hz altimeter points (~6–7 km apart) on one pass are strongly correlated; 15 points from 2 passes behave closer to 2 samples than 15. A 1° domain sees roughly 1 usable pass every 2–4 days, so 1-week runs are indicative only and a month or more is needed for stable scores. No confidence intervals are computed on validation metrics.
- **Altimetry does not measure nearshore or harbour skill:** Altimeter waveforms are land-contaminated within 10–20 km of the coast. For wave heights at a nearshore output point, supply a colocated series with `--insitu`; this does not validate tide-gauge water levels.
- **Non-centred SI:** `validate.stats` computes $\text{SI} = \text{RMSE}/\bar{o}$; bias-removed centred SI [@mentaschi2013problems] is not reported.
- **Spherical runs only:** `validate_run` raises `ValueError` for Cartesian runs; stationary runs require `--obs` explicitly.
- **Delayed-mode latency:** IMOS DM00 lags real time by several months, so very recent runs may return zero passes.

## Lessons from sites

- **Sample size matters:** A 1-week run yields too few altimeter passes to judge model bias; a full quarter (~30+ passes) gives stable skill scores (SI ~0.14, $|$bias$|$ < 0.05 m), while peak swell events can still be underestimated by both ERA5 and SWAN ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- **QC flag 1 only:** Including QC flag 2 ("probably good") roughly doubled scatter index (0.26 vs 0.14) in regional checks ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).

## Decisions

- **2026-12-08 (Faris):** Field test-bench cases with buoy data are judged on the buoys. Differences from old-version (SWAN 41.10/41.41) reference runs are warnings (`Options.strict_reference=False`; `--strict-reference` restores failing). Idealised cases still fail on >5% reference diff.
- **2026-12 (Project):** Satellite altimetry validation defaults to QC flag 1 only, $\ge 15\text{ km}$ from the coast, and 12 h spin-up exclusion (QC flags 1–2 degraded SI from 0.14 to 0.26).
- `2026-12-15 (Antigravity, PR 77)`: `validate_run` also draws `qq_hs.png` (`plot_qq`, P1-P99.9 quantiles); `plot_validation_timeseries` draws observations, model and error with bias, RMSE, SI, r and HH. Gallery in `docs/kb/figures.md`.
- `2026-12-17 (Antigravity, RUN-05)`: Added `src/swanagent/tolerances.py` with `CANDIDATE_POLICY` (`review_status: "candidate"`, grounded in 1 warm-up + 5 measured + 2 holdout repeat SWAN 41.51AB trials on `flat`, `beach`, and `a21` at `omp_threads=1, mpi=1` where observed spread was `0.0` and `.tab` SHA-256 hashes were identical), symmetric scalar checks, circular direction checks with negligible-$H_s$ guard, structural-first guards (nonempty declared point-table inventory, individual solver profile validation before equality, coordinate convention & X/Y coordinate unit validation against Cartesian `[m]` / Spherical `[deg]`, numeric coordinate alignment within `COORD_ATOL = 1e-4`, and `.tab` header unit parsing via public `read_run_tables` without assuming metres), read-only baseline comparison, and profile-compatibility enforcement (pending RUN-08 solver identity schema and peer review).
- `2026-12-18 (Antigravity, Issue #111)`: Wired RUN-08 solver identity (`outcome.json -> run.solver`) into `src/swanagent/refstudy.py`: `build_reference_study` now records a path-free `baseline_profile` per case in `study_manifest.json`, and `rehearse_reference_study` extracts both `expected_profile` and `observed_profile`, passes them to `tolerances.compare_records`, records both identities in `rehearsal_report.json`/`.md`, and exposes `--strict-profile` (`allow_cross_profile=False`) alongside default cross-platform residual reporting (`allow_cross_profile=True`).
- `2026-12-17 (Antigravity, RUN-10)`: Added `src/swanagent/refstudy.py` to package portable offline synthetic reference studies (`.zip` + external `.sha256`, `README.md` runbook, `REPLICATION_REPORT_TEMPLATE.md`, bundle + read-only `expected/`) and execute clean-room internal rehearsals (`rehearsal_mode: "INTERNAL_REHEARSAL"`, `independent_replication: False`, explicitly separating synthetic reproducibility from field validation and engineering qualification). Hardened with explicit launch-result normalization (R10-01), exclusive per-attempt directories that preserve prior evidence (R10-02), cross-checked complete baseline table inventory & SHA-256 verification against the bundled `.swn` deck, `expected_records.json`, and ZIP members (R10-03/R10-03B), real `.tab` header & coordinate unit parsing via `tolerances.read_run_tables` without fabricating metres (R10-04), and pre-launch semantic consistency validation of saved `expected_records.json` against verified raw `expected/*.tab` headers and bundled `.swn` decks so recoverable legacy omissions remain usable while contradictory units or conventions fail with `baseline_unit_conflict` and zero solver calls (R10-04B).
- `2026-12-30 (Claude, Issue #164)`: with several output points and no `--point`, `--insitu` stops and lists the names instead of taking the first table. Earlier in-situ scores of runs with several points mixed the points and must be redone.

## References

- [@booij2009distributed]
- [@bs6349_1_1_2013]
- [@eldeberky1996nonlinear]
- [@hersbach2020era5]
- [@iects62600_101_2015]
- [@iso19901_1_2015]
- [@komen1984existence]
- [@mentaschi2013problems]
- [@ribal2019altimetry]
- [@swanteam2024manual]
- [@vanderwesthuysen2007nonlinear]
- [@yan1987improved]
