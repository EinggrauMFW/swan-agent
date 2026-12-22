---
workflow: water-levels
title: Water levels (tide and storm surge)
skills: [swan-wave-model, swan-design-waves, swan-coastal-impact]
modules: [src/swanagent/tide.py, src/swanagent/waterlevel.py, src/swanagent/gtsm.py]
scripts: [scripts/compare_tide.py]
tests: [tests/test_water_level.py, tests/test_waterlevel.py, tests/test_gtsm.py, tests/test_compare_scripts.py]
related: [swan-runs, forcing, design-waves, coastal-impact]
verified: 2026-12-22 tide comparison of short runs
---

# Water levels (tide and storm surge)

Supplies still-water levels (astronomical tide, storm surge, and annual mean sea level) for SWAN site runs, A/B tide sensitivity checks, design-storm catalogues, and extreme still-water level statistics. Does not include wave setup (computed inside SWAN on Cartesian grids, see [coastal-structures.md](coastal-structures.md)) or future sea-level rise projections.

## Scope

Questions this workflow answers:

- How to fetch recent (2023+) hourly tides or combined water levels from NOAA STOFS-2D-Global (`tide.py`).
- How to fetch historical (1950–2024) tide, surge, and mean sea level from the Copernicus CDS GTSM reanalysis (`gtsm.py`).
- How to fit tidal harmonics (`utide`), reconstruct multi-decade storm still-water levels, compute tidal planes (HAT, MHWS, MSL, MLWS, LAT), and feed water levels into SWAN requests and design-storm runs (`waterlevel.py`).
- How to compare SWAN runs with and without tide (`scripts/compare_tide.py`) and measure water-level sensitivity in design-wave transfer (`--msl-runs`).

Questions it does not answer:

- Wave-induced setup -> [coastal-structures.md](coastal-structures.md).
- Extreme wave height fitting and offshore-to-nearshore storm transfer -> [design-waves.md](design-waves.md).
- Freeboard, run-up, and overtopping using the resulting still-water levels -> [coastal-impact.md](coastal-impact.md).

## Inputs and outputs

Request keys (see [request-schema.md](../../.agents/skills/swan-wave-model/references/request-schema.md) and [cheatsheet.md](../cheatsheet.md)):

- `water_level`: scalar float or `{level}` (writes `SET LEVEL`), `{series}` (`UniformLevelSeries`, inline or CSV `time,level`), `{grid}` (`GriddedLevelFile`, NetCDF from `swanagent.tide`), or `{stofs: htp|cwl|swl}` (auto-fetches STOFS on spherical grids); optional `offset` adds `SET LEVEL` on top of `INPGRID WLEVEL`.
- When time-varying water levels are present, `WATLEV` is added to SWAN table outputs and propagated to nested grids.

CLI commands and outputs:

- `python -m swanagent.tide --bbox ... --start T0 --end T1 [--kind htp] -o tide.nc` (also via `python -m swanagent.fetch tide`): writes NetCDF `(time, lat, lon, wlevel)` and caches mesh nodes in `.stofs_nodes_<n>_<box>.npz`.
- `python -m swanagent.fetch gtsm --bbox ... --agg hourly|10_min|daily_maximum (--months ... | --start Y0 --end Y1) -o gtsm/`: writes one compressed `.npz` per month (`hourly_YYYYMM.npz`) or year (`dmax_YYYY.npz`) containing `time`, `lon`, `lat`, `station`, and requested variables (`total`, `surge`, `tide`, `msl`).
- `scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon ... --lat ...`: writes `runs/wl/<storm>.csv`, updates storm requests with `water_level: {series}`, adds `wl*` columns to the catalogue, and writes `runs/results/water_levels.md`, `water_levels.json` (with `standards_meta`), and `still_water_level_return_levels.png`.
- `scripts/compare_tide.py NOTIDE_RUN TIDE_RUN -o OUTDIR [--grid NAME]`: writes `tide_points.md`, `tide_timeseries.png`, `tide_dhs_maps.png`, and `tide_summary.json`. The first 24 h are left out only when at least 12 h remain; shorter runs use every hour, and the table and `skipped_hours` say so.

## Method

### STOFS-2D-Global gridded tide (`tide.py`)

NOAA STOFS-2D-Global is an operational global ADCIRC v55 model forced by GFS [@funakoshi2025stofs; @pringle2021global]. For each day's `t00z` cycle, `fetch_stofs` reads `fields.<kind>.nc` (`htp` astronomical tide, `cwl` combined water level, or `swl` surge only) inside `bbox` padded by `pad = 0.1` deg (falling back up to 7 days if a cycle is missing). Wet mesh nodes are interpolated to a regular lon/lat grid with `LinearNDInterpolator`, with `NearestNDInterpolator` filling land and hull gaps. Levels are relative to model MSL, assumed equal to the bathymetry MSL datum.

### GTSM reanalysis (`gtsm.py`)

Deltares Global Tide and Surge Model v3 forced by ERA5 [@muis2016global; @muis2020high; @c3s_gtsm_v3] provides `total_water_level`, `storm_surge_residual`, `tidal_elevation`, and `mean_sea_level` at ~43,000 global output points (relative to 1986–2005 MSL). `extract` filters global downloads to stations inside `bbox`, writes `.npz` parts, and deletes the temporary global archives. `load` selects the station nearest `(lon, lat)` within `max_km = 30.0` km.

### Harmonic fit, tidal planes, and storm water levels (`waterlevel.py`)

- **Harmonic fit (`fit_tide`):** Fits 22 constituents (`CONSTITUENTS`: M2, S2, N2, K2, K1, O1, P1, Q1, 2N2, MU2, NU2, L2, T2, J1, OO1, M4, MS4, MN4, M3, MK3, MM, MF) via UTide ordinary least squares with nodal corrections and no trend [@codiga2011utide].
- **Robust refit:** Computes daily residual RMS after the first fit, drops days where
  $$\text{RMS}_{\text{day}} > \max\!\left(4\,\text{median}(\text{RMS}_{\text{day}}),\ 0.05\ \text{m}\right)$$
  and refits once (filters broken forecast days, e.g. 17 broken STOFS days in May 2024).
- **Tidal planes (`tide_levels`):** HAT and LAT are the maximum and minimum of a 19-year hourly prediction (2006–2024, one nodal cycle) shifted by `msl`. Spring/neap planes use semidiurnal definitions:
  $$\text{MHWS} = a_{M2} + a_{S2} + \text{MSL}, \qquad \text{MHWN} = a_{M2} - a_{S2} + \text{MSL}$$
  with symmetric lows (`MLWN`, `MLWS`), and form factor $F = (a_{K1} + a_{O1}) / (a_{M2} + a_{S2})$.
- **Working tide route for long records:** Fit UTide to 1 year of hourly STOFS `htp` at the site (`tide_from_grid`), then predict the astronomical tide across the full multi-decade catalogue. Combine with GTSM `daily_maximum` surge and annual MSL (estimated as the annual median of $\eta_{\text{dmax}} - \text{surge}_{\text{dmax}} - \text{tide}_{\text{dmax}}$ when hourly GTSM is absent, or annual mean of $\eta - \text{tide} - \text{surge}$ where hourly GTSM exists).
- **Storm water level (`StormLevels.at_storm`):** Highest still-water level within $\pm 3\ \text{h}$ (`half_window = 3`) of the offshore $H_s$ peak. Priority: (1) GTSM hourly `total` where fetched; (2) harmonic tide + yearly MSL + daily-maximum GTSM surge (mild overestimate); (3) post-2024: harmonic tide + 2024 MSL, zero surge.
- **Extreme still-water levels:** GEV/GPD fitted to GTSM `daily_maximum` total water levels via `swanagent.extremes` (see [design-waves.md](design-waves.md)).

### Tide and surge in design-wave transfer

For design storms run with `water_level: {series}`, use paired runs (`scripts/design_waves.py nearshore --msl-runs OLD_MSL_RUNS`) so the transfer is fitted to the MSL runs and the water-level response is measured directly on storm pairs (`transfer.level_response`):
$$\frac{H_{s,\text{wl}}}{H_{s,\text{msl}}} = \exp(k\,\eta)$$
Do **not** rely on an unpaired regression term $f\,\eta$ in the transfer fit: on real storms it can absorb storm-to-storm scatter and produce a spurious water-level sensitivity (see Lessons from sites). `--keep-swan-level` allows re-assigning full catalogue levels (tide + surge + MSL) after runs finish while retaining the level SWAN actually saw (`wl_swan`) for the fit.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| GTSM reanalysis first year | 1950 | `swanagent.gtsm.FIRST_YEAR` | `c3s_gtsm_v3` | published |
| GTSM reanalysis last year | 2024 | `swanagent.gtsm.LAST_YEAR` | `c3s_gtsm_v3` | published |
| GTSM nearest-station search radius (km) | 30.0 | - | this project | heuristic |
| STOFS fetch bbox padding (deg) | 0.1 | - | this project | heuristic |
| STOFS missing-cycle fallback lookback (days) | 7 | - | this project | heuristic |
| STOFS parallel range batch size | 16 | - | this project | heuristic |
| UTide harmonic constituent count | 22 | - | `codiga2011utide` | heuristic |
| Robust refit daily RMS floor (m) | 0.05 | - | this project | heuristic |
| Robust refit median multiplier | 4 | - | this project | heuristic |
| Tidal plane nodal prediction span (yr) | 19 | - | `codiga2011utide` | published |
| Storm-peak water-level half-window (h) | 3 | - | this project | heuristic |
| `compare_tide.py` spin-up exclusion (h) | 24 | - | this project | heuristic |
| `compare_tide.py` least time left after the spin-up, else none is excluded (h) | 12 | - | this project | heuristic |

## Data sources and access

- **NOAA STOFS-2D-Global:** Public AWS S3 bucket `noaa-gestofs-pds` (us-east-1, anonymous). Daily `t00z` files `stofs_2d_glo.YYYYMMDD/stofs_2d_glo.t00z.fields.{htp,cwl,swl}.nc` (~12 GB each, 12.8M ADCIRC nodes). A $1^\circ$ box reads 1–2 gzip chunks (~3.2 MB each) per hour = ~76 MB and 37 requests per day, plus ~146 MB for mesh `x`/`y` once (cached in `.stofs_nodes_*.npz`). `tide.py` opens S3 with `cache_type="none"` (the former 8 MB read-ahead pulled ~385 MB/day and took >1 h for 7 days on a home link at Demak, Dec 2026) and fetches chunks in concurrent batches (`batch_size = 16`, zlib + HDF5 shuffle decode, h5py fallback). Measured on a link from Indonesia to us-east-1 (Dec 2026): ~9 min for the mesh and ~5 min/day before concurrent batching. Data start in **2023**; use harmonic prediction or another model for earlier dates.
- **GTSM reanalysis:** Copernicus CDS dataset `sis-water-level-change-timeseries-cmip6`, experiment `reanalysis`, version `v3`, 1950–2024, free CDS key (`~/.cdsapirc` or `CDSAPI_KEY`). Global files with **no area cut** (hourly ~130 MB per variable and month). Subject to the CDS one-queued-request-per-account limit (`era5spec.cds_jobs`, `poll_s = 60`, `max_wait_min = 320`).
  - **Measured speeds (Dec 2026):** hourly global files waited **~50 min per month** in the CDS queue (unusable at multi-decade scale; use only for a few check months). `daily_maximum` for 46 years (1979–2024) took **~1 h** total.
  - **Missing variable in hourly zips:** CDS hourly downloads did not return `tidal_elevation` in the zip (only `total_water_level` and `storm_surge_residual`), which is why the working tide route fits UTide to 1 year of STOFS `htp`.

## SWAN quirks and workarounds

- **`SET LEVEL` stacks on `INPGRID WLEVEL`:** Verified in SWAN 41.51 that `SET LEVEL` is added on top of time-varying `INPGRID WLEVEL` input [@swanteam2024manual]. `request.py` uses this to support `water_level: {series|grid, offset}` (guarded by `tests/test_water_level.py::test_swan_follows_tide`).
- **Regular time steps required for `NONSTAT`:** SWAN requires uniform time steps in `INPGRID WLEVEL ... NONSTAT`. `UniformLevelSeries` resamples inline/CSV series to the minimum step; `GriddedLevelFile` rejects irregular NetCDF time axes (guarded by `tests/test_water_level.py`).

## Checks and validation

- `tests/test_water_level.py`: offline tests for constant, series, CSV, gridded NetCDF, and nested propagation; live SWAN test (`test_swan_follows_tide`) verifies `WATLEV` matches input series + offset within `2e-3` m; optional network test (`SWANAGENT_NET=1`) for STOFS S3.
- `tests/test_waterlevel.py`: verifies UTide harmonic recovery (residual < 1 cm on synthetic M2+K1), `StormLevels` source priority (`gtsm_hourly`, `harmonic+surge_dmax`, `harmonic`), `tide_levels`, `station_spread`, and paired `transfer.level_response`.
- `tests/test_gtsm.py`: verifies `plan`, `_canon`, zip `extract` with bbox filtering, `load`, and resumable `fetch_gtsm`.
- Real-site check (Dec 2026): 1-year STOFS `htp` harmonic fit achieved 0.7 cm residual RMS after dropping 17 broken days in May 2024; GTSM vs STOFS daily highest levels agreed within 6 cm RMS, though individual tide models disagreed in amplitude/phase (see [sites/pelabuhanratu.md](sites/pelabuhanratu.md)).

## Limitations and open issues

- **No tide-gauge datum check:** STOFS model MSL and GTSM 1986–2005 MSL are assumed aligned with GMRT/GEBCO bathymetry MSL without local tide-gauge verification.
- **Mixed-tide planes not implemented:** `MHWS`/`MLWS` use semidiurnal $a_{M2} \pm a_{S2}$, which is only indicative on mixed tides; MHHW/MLLW from the prediction are not implemented.
- **Spatial uniformity in design storms:** `design_waves.py water-levels` writes one spatially uniform hourly water-level series per storm (adequate where station spread across the box is a few cm, not for large estuaries or shelves with strong tidal gradients).
- **Daily-maximum surge overestimate:** Outside hourly GTSM months, adding daily-maximum surge to the hourly harmonic tide mildly overestimates the concurrent surge. Post-2024 storms carry zero surge.
- **No sea-level rise scenarios:** GTSM includes historical sea-level rise through 2024, but future CMIP6 projections are not wired.
- **Heuristics:** `max_km = 30.0`, `pad = 0.1`, `half_window = 3`, robust-refit thresholds (`4x` median, `0.05` m), and the 22-constituent list are project heuristics.

## Lessons from sites

- Default to STOFS `htp` (astronomical tide) rather than `cwl` unless validated: `cwl` carried a steady ~+0.35 m offset at Pelabuhan Ratu ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- Global tide models can disagree substantially in amplitude and phase (GTSM vs STOFS differed by ~17% in amplitude and ~40 min in phase at the Pelabuhan Ratu port station), so verify against a local tide gauge before final engineering design ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- Always use paired runs (`--msl-runs`) rather than an unpaired regression water-level term when estimating water-level effects on design $H_s$: an unpaired regression gave a spurious +9% per 0.5 m response where paired runs showed < 1.5% ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- Water level has little effect on $H_s$ in intermediate water (> 10 m) but changes $H_s$ by 30–50% in shallow flats (0–2 m) and directly governs crest freeboard and overtopping ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).

## Decisions

- `2026-12-22 (Claude)`: `compare_tide.py` handles runs of 24 h or less (it called every point dry, then crashed) and points that are all dry.
- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- **2026-12-09 (Claude / Faris):** Default STOFS kind is `htp` (astronomical tide), not `cwl`, because `cwl` carried a steady ~+0.35 m offset at Pelabuhan Ratu.
- **2026-12-09 (Claude):** Working tide route for multi-decade design storms is 1 year of STOFS `htp` + UTide harmonic fit + GTSM `daily_maximum` surge/MSL, because CDS hourly GTSM waits ~50 min/month and omits `tidal_elevation`.
- **2026-12-09 (Claude):** Use paired MSL/water-level runs (`--msl-runs`) instead of an unpaired regression `wl` term in `design_waves.py nearshore`.

## References

- [@c3s_gtsm_v3]
- [@codiga2011utide]
- [@funakoshi2025stofs]
- [@muis2016global]
- [@muis2020high]
- [@pringle2021global]
- [@swanteam2024manual]
