---
workflow: forcing
title: Boundary, wind, current, and bathymetry forcing
skills: [swan-wave-model]
modules: [src/swanagent/providers.py, src/swanagent/fetch.py, src/swanagent/era5spec.py, src/swanagent/openmeteo.py, src/swanagent/retry.py]
scripts: [scripts/compare_spectra.py]
tests: [tests/test_era5spec.py, tests/test_gebco_ww3.py, tests/test_openmeteo.py, tests/test_retry.py]
related: [swan-runs, water-levels, vegetation-mud-ice, coastal-structures]
verified: 2026-12-26 ASCII copies of user files with accented names; Open-Meteo record source, one year checked against ARCO-ERA5
---

# Boundary, wind, current, and bathymetry forcing

Prepares the external forcing and seabed inputs that SWAN reads: bathymetry grids (synthetic, GMRT, GEBCO, ESRI ASCII, or raw SWAN bottom files), boundary waves (parametric JONSWAP, uniform TPAR series, ERA5 TPAR, ERA5 2D spectra, WAVEWATCH III 2D spectra, or existing spectral files), wind fields, ambient currents, and auxiliary land/infrastructure polygons. Does not cover tidal or storm-surge water levels (see [water-levels.md](water-levels.md)) or vegetation/mud/ice physics beyond generic scalar-grid providers (see [vegetation-mud-ice.md](vegetation-mud-ice.md)).

## Scope

Questions this workflow answers:

- How to fetch open bathymetry (GMRT), hourly ERA5 wave/wind fields (ARCO-ERA5), long multi-decade ERA5 records, ERA5 2D spectra (CDS), OpenStreetMap land polygons, and Overture Maps land-cover/breakwater polygons.
- How `bathymetry:`, `waves:`, `wind:`, and `currents:` request keys are converted into SWAN `INPGRID`/`READINP` and `BOUNDSPEC` files.
- How ERA5 integrated wave parameters (`TPAR`) compare against ERA5 2D spectra (`scripts/compare_spectra.py`).

Questions it does not answer:

- SWAN physics presets, grid setup, nesting, and solver checks -> [swan-runs.md](swan-runs.md).
- Water levels (STOFS-2D-Global, GTSM reanalysis, harmonic tide) -> [water-levels.md](water-levels.md).
- Local harbour bathymetry edits (dredging, land masks, polygons) -> [coastal-structures.md](coastal-structures.md).
- Vegetation, mud, and sea-ice zone configuration -> [vegetation-mud-ice.md](vegetation-mud-ice.md).
- **Out of scope (not in SWAN):** computing tidal or wind-driven circulation currents (SWAN reads ambient currents as input only; generate currents with **Delft3D-FM**, **ADCIRC**, **TELEMAC-2D**, or **SCHISM**, or supply ADCP measurements).

## Inputs and outputs

Request keys (full schema in [request-schema.md](../../.agents/skills/swan-wave-model/references/request-schema.md) and commands in [cheatsheet.md](../cheatsheet.md)):

- `bathymetry`: `{constant}`, `{slope}`, `{file}` (`BottomFile`), `{esri}` (ESRI ASCII / GMRT via `ElevationGrid.from_esri_ascii`), or `{gebco}` (`GEBCO` NetCDF with optional `stride`, `var`, `tid`, `tid_var`).
- `waves`: `{hs, tp, dir[, spread, gamma]}` (`ParametricWaves`), `{series}` (`TPARSeries`), `{era5}` (`ERA5BoundaryTPAR`), `{era5_spectra}` (`ERA5SpectraBoundary`), `{ww3}` / `{ww3_spectra}` (`WW3Spectra`), or `{file}` (`SpectrumFile`).
- `wind`: `{speed, dir}` (`ConstantWind`), `{series}` (`UniformWindSeries`), or `{era5}` (`ERA5WindFile`).
- `currents`: `{u, v}` or `{speed, dir}` (`ConstantCurrent`), `{series}` (`UniformCurrentSeries`), or `{grid}` (`GriddedCurrentFile`, 2D stationary or 3D non-stationary NetCDF).

CLI fetchers (`python -m swanagent.fetch <what> --bbox LON0 LAT0 LON1 LAT1 ... -o OUT`):

- `era5`: hourly ARCO-ERA5 NetCDF (`u10`, `v10`, `swh`, `pp1d`, `mwd`, `wdw`, `mwp`).
- `era5-record`: yearly `.npz` files (`era5_<year>.npz`) or single `.npz` for explicit hours (`hs`, `tp`, `te`, `dir`, `spread`, `u10`, `v10`).
- `openmeteo-record`: yearly `.npz` files (`era5_<year>.npz`; `hs`, `te`, `tp`, `dir`, `u10`, `v10`) at the box centre from Open-Meteo, plus `source.json` (source, licence, attribution, requested point, wave and wind cell). Finished years only; a folder holding another point is refused.
- `era5-spectra`: resumable CDS GRIB download of parameter `251.140` (`d2fd`).
- `gmrt`: ESRI ASCII elevation grid from GMRT GridServer.
- `osm-land`: OpenStreetMap coastline land polygons GeoJSON (delegates to `swanagent.bathyedit.osm_land`).
- `landcover`: Overture Maps `base/land_cover` (ESA WorldCover) polygons GeoJSON (`--kind mangrove` default).
- `coast`: Overture Maps `base/land` polygons (subtype `land`: OSM-derived land, islands and islets; class `archipelago` is skipped because those OSM outlines cover the sea between islands) for mesh coastlines ([`meshing.md`](meshing.md)); shares the row-group pruning of `landcover` (`fetch._overture_read`), about 30 s for a site box.
- `tide`, `gtsm`, `altimetry`: delegated to [water-levels.md](water-levels.md) and [validation.md](validation.md).

Comparison script (`scripts/compare_spectra.py --era5 ERA5.nc --spectra SPEC.grib --bbox LON0 LAT0 LON1 LAT1 -o OUTDIR [--param-run A --spectra-run B]`): writes `boundary_check.md`, `boundary_spectrum.png`, `spectra_summary.json`, and (when runs are supplied) `points_compare.md` and `spectra_compare_<grid>.png`.

## Method

Conventions: depths are positive below datum (negative on land); wave and wind directions are nautical coming-from (`SET NAUTICAL`); ambient current directions (`speed`, `dir`) are oceanographic going-towards, converted to eastward/northward components via $u = U \sin\theta$, $v = U \cos\theta$ (`uv_from_speed_dir`).

### Bathymetry

- `ElevationGrid` (ESRI ASCII / GMRT) and `GEBCO` (NetCDF) store elevation positive-up and write SWAN depth $d = -z$ (`idla = 3`, south-to-north rows, exception value `-99`). `GEBCO` lazily crops the NetCDF to the domain bbox plus padding (`pad_cells >= 3`), handles descending axes and $0\text{--}360^\circ$ longitude wrapping, and summarizes GEBCO Type Identifier (TID) direct vs indirect sounding coverage when `tid` or `tid_var` is given.
- `Bathymetry.min_depth_around(x, y)` returns the minimum of the four surrounding source pixels (`_corner_min`) because SWAN interpolates gridded bathymetry bilinearly (used by the mud thickness cap in [vegetation-mud-ice.md](vegetation-mud-ice.md)).

### Parametric and TPAR wave boundaries

- `ParametricWaves` and `TPARSeries` write `BOUND SHAPE JONSWAP 3.3 PEAK DSPR DEGREES` [@hasselmann1973jonswap; @swanteam2024manual]. Default directional standard deviation is $25^\circ$.
- `ERA5BoundaryTPAR` samples each open side every `spacing` degrees (default $0.25^\circ$, via `side_boundary_samples`, supporting regular, rotated, and curvilinear grids) and assigns the nearest wet ERA5 cell [@hersbach2020era5]. It prefers cells where both `swh` and `pp1d` are present for at least 50% of hours. Where `pp1d` has gaps, $T_p$ is filled from the ERA5 mean wave period $T_{m-1,0}$ (`mwp`) [@ecmwf_wave_params]:
  $$T_p = r\,T_{m-1,0}$$
  where $r$ is the cell's median $T_p / T_{m-1,0}$ (fallback $1.15$ if none). Remaining `NaN`s are forward-filled (`_ffill`), directional width `wdw` (radians) is converted to degrees and floored at $10^\circ$, and one `.tpar` file is written per boundary point.

### ERA5 2D spectra

`era5spec.py` reads ERA5 parameter 251 (`d2fd`) from `reanalysis-era5-complete` [@hersbach2020era5; @ecmwf_wave_params]. Encoding and conversion:

- Stored values $v$ are $\log_{10}$ of variance density in $\text{m}^2\,\text{s}\,\text{rad}^{-1}$; missing values (below threshold or land) map to $0$.
- $N_f = 30$ frequencies $f_n = 0.03453 \times 1.1^{n-1}\ \text{Hz}$ ($n = 1,\dots,30$); $N_\theta = 24$ directions $\theta_{\text{to},k} = 7.5^\circ + 15^\circ k$ ($k = 0,\dots,23$) in going-to convention.
- Converted to SWAN `VaDens` ($\text{m}^2/\text{Hz}/\text{deg}$) and nautical coming-from directions:
  $$E_{\text{deg}} = 10^{v}\,\frac{\pi}{180}, \qquad \theta_{\text{from}} = (\theta_{\text{to}} + 180^\circ) \bmod 360^\circ$$
- Written as one SWAN standard `.sp2` file (`TIME`, `LONLAT`, `AFREQ`, `NDIR`, `QUANT VaDens`, `FACTOR` blocks) per boundary point.
- Reader details for real CDS GRIB/NetCDF (`open_spectra`): scalar `number`, `step`, `surface`, `meanSea` and `valid_time` coordinates are dropped; `frequency` and `direction` are sorted explicitly; a `start`/`end` window keeps the records that bracket it (last record at or before `start`, first at or after `end`), so 3-hourly spectra cover an hourly run ending between records.
- `integrate()` returns $H_s = 4\sqrt{m_0}$, $T_p$ (frequency bin with most energy), $T_{m01} = m_0/m_1$, $T_{m-1,0} = m_{-1}/m_0$ (`tm10`, compared with ERA5 `mwp`) and the energy-weighted mean direction.

### WAVEWATCH III 2D spectra

`WW3Spectra` reads native WW3 NetCDF (`ww3_ounp` station or 5D gridded, including packed `log10` with or without `1e-12` offset) and WW3 ASCII transfer files (`'WAVEWATCH III SPECTRA'` from `ww3_outp`) [@ww3dg2019]. `_normalize_ww3_spectra` converts angular frequencies ($\text{rad/s} \to \text{Hz}$, ascending), directions (`going_to`, `coming_from`, or `cartesian` $\to$ ascending nautical coming-from degrees), and density ($\text{m}^2/\text{Hz}/\text{rad} \to \text{m}^2/\text{Hz}/\text{deg}$), then writes one `.sp2` file per boundary point.

### Wind and currents

- `ERA5WindFile` writes hourly ERA5 10 m $(u, v)$ [@hersbach2020era5] as non-stationary `INPGRID WIND` (`idla = 3`). `UniformWindSeries` converts nautical coming-from speed/direction to $(u, v) = (-U\sin\theta, -U\cos\theta)$ on a $1\times 1$-cell grid covering the domain plus 5% margin. SWAN converts $U_{10}$ to $u_*$ using its default Wu drag law [@wu1982wind; @swanteam2024manual].
- `ConstantCurrent`, `UniformCurrentSeries`, and `GriddedCurrentFile` write `INPGRID CURRENT`/`READINP CURRENT` (all eastward $u$ then all northward $v$, `idla = 3`). `GriddedCurrentFile` requires uniform axis spacing (`rtol = 1e-4`) because `INPGRID CURRENT REGULAR` takes one spacing per axis.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| JONSWAP peak enhancement $\gamma$ | 3.3 | `swanagent.providers.ParametricWaves.gamma` | `hasselmann1973jonswap` | published |
| Default directional spreading (deg) | 25.0 | `swanagent.providers.ParametricWaves.spread` | this project | heuristic |
| TPAR series default spreading (deg) | 25.0 | `swanagent.providers.TPARSeries.spread` | this project | heuristic |
| ERA5 TPAR boundary spacing (deg) | 0.25 | `swanagent.providers.ERA5BoundaryTPAR.spacing` | this project | heuristic |
| ERA5 TPAR minimum directional width (deg) | 10.0 | `swanagent.providers.ERA5BoundaryTPAR.min_dspr` | this project | heuristic |
| ERA5 missing $T_p$ fallback ratio $T_p / T_{m-1,0}$ | 1.15 | - | this project | heuristic |
| ERA5 2D spectra first frequency $f_1$ (Hz) | 0.03453 | `swanagent.era5spec.ERA5_F1` | `ecmwf_wave_params` | published |
| ERA5 2D spectra frequency bins | 30 | `swanagent.era5spec.ERA5_NFREQ` | `ecmwf_wave_params` | published |
| ERA5 2D spectra direction bins | 24 | `swanagent.era5spec.ERA5_NDIR` | `ecmwf_wave_params` | published |
| ERA5 2D spectra boundary spacing (deg) | 0.25 | `swanagent.era5spec.ERA5SpectraBoundary.spacing` | this project | heuristic |
| CDS `era5-complete` max fields per chunk | 17280 | - | this project | heuristic |
| ARCO-ERA5 fetch bbox padding (deg) | 0.6 | - | this project | heuristic |
| GEBCO NetCDF crop minimum padding (cells) | 3 | - | this project | heuristic |

## Data sources and access

- **ARCO-ERA5 (wind and integrated waves):** Google Cloud public zarr `gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3`, anonymous. One chunk = one global hour (~1.7 MB); `era5-record` reads ~90–130 hours/s per process (47 years for a 7x7 box took ~45 min with 6 processes; 3-hourly `te,tp,dir` for 47 years took ~65 min with 8 processes, Dec 2026). Data ran to 2026-08 when checked. On Windows, `fetch.era5` unregisters `zarr.core.sync.cleanup_resources` at exit to avoid an fsspec proactor hang.
- **Open-Meteo (`openmeteo-record`):** `marine-api.open-meteo.com/v1/marine` (`models=era5_ocean`, waves, 0.5 deg) and `archive-api.open-meteo.com/v1/archive` (`models=era5`, wind, 0.25 deg), no key, one request per year and variable group. Data CC BY 4.0, attribution "Weather data by Open-Meteo.com". **The free API is for non-commercial use only**, with limits of 10,000 calls a day, 5,000 an hour and 600 a minute ([terms](https://open-meteo.com/en/terms), checked 2026-12-26). A request longer than 2 weeks counts as several calls ([pricing](https://open-meteo.com/en/pricing), checked 2026-12-26): one year is about 26, so 47 years of waves and wind is about 2,450 calls, not 94. Wind is taken from the nearest sea cell (`cell_selection=sea`), not a land cell at a coast. A year can be fetched from 11 January of the next year (ERA5 lag). Waves start in 1950: 1 July of 1940-1949 gave no values and of 1950 gave all 24, at 7.5S 106.25E (wave cell 7.5S 106.5E) and 30S 140W, and 1 January 1950 was complete at both (checked 2026-12-26). A year with no wave height (earlier years, land points) is refused. After a rate limit or network drop, finished years stay and a rerun continues. `te` is Open-Meteo `wave_period`.
- **ERA5 2D spectra:** Copernicus CDS `reanalysis-era5-complete`, parameter `251.140`, free CDS key (`~/.cdsapirc` or `CDSAPI_KEY`). CDS limits (Dec 2026): **one queued `era5-complete` request per account** (a second is rejected); 17,280 fields per request (1 day hourly) is accepted, while 6 days hourly (103,680 fields) fails with "cost limits exceeded". `fetch_cds` chunks requests, keeps `max_queued = 1`, re-attaches to existing jobs via `cds_jobs`, and raises `StillQueued` after `max_wait_min` (default 320 min). **Measured reality (2026-12-08/09):** after ~18 h of attempts no `era5-complete` spectra request ever completed on the CDS; Faris stopped the download. A later 3-hourly request for 28 Nov - 2 Dec 2017 did complete (2026-12-11).
- **Bathymetry (GMRT / GEBCO):** GMRT GridServer (`https://www.gmrt.org/services/GridServer`, `format=esriascii`, `resolution=max`, anonymous, CC BY 4.0) serves ~0.00055 deg (~61 m) max resolution. GEBCO NetCDF (`bathymetry: {gebco}`) and ESRI ASCII exports are user-supplied local files.
- **WAVEWATCH III 2D spectra:** User-supplied local WW3 NetCDF or ASCII files (`waves: {ww3}`).
- **Coastline and land cover:** OpenStreetMap coastline (`fetch osm-land`). Overture Maps on AWS S3 `overturemaps-us-west-2` (anonymous, `pyarrow`): `base/infrastructure` (breakwaters/piers, ~2 s with bbox filter), `base/land` (coastline land polygons, release `2026-11-18.0`, 0.4–0.65 GB files, ~30 s per site box on 2026-12-12) and `base/land_cover` (ESA WorldCover 10 m generalised, 128 parquet files, ~100 GB total). `fetch.landcover` prunes row groups manually from parquet footer bbox statistics because pyarrow's nested-struct filter failed to prune on Windows; a coastal box reads ~3 row groups in 1–2 min. Overture `base/bathymetry` has only coarse depth bands and is not used.

## SWAN quirks and workarounds

- **Duplicate boundary file open fails:** SWAN refuses to open the same `.tpar` or `.sp2` file twice ("File is already opened"). `TPARSeries`, `ERA5BoundaryTPAR`, `ERA5SpectraBoundary`, and `WW3Spectra` write one file per boundary side or point (guarded by `tests/test_era5spec.py`, `tests/test_gebco_ww3.py`).
- **Silent zero-wave run on `NaN` in TPAR:** SWAN reads `nan` in a TPAR file without error and computes $H_s = 0$ everywhere (discovered at Demak). `ERA5BoundaryTPAR` prefers cells with valid `pp1d`, fills remaining gaps from `mwp`, and forward-fills all columns (`_ffill`) so `nan` is never written.
- **Uneven current grid axes:** `INPGRID CURRENT REGULAR` accepts one spacing per axis, so uneven NetCDF coordinates silently misplace values. `GriddedCurrentFile` raises `ValueError` if `np.diff` varies beyond `rtol = 1e-4` (guarded by `tests/test_request_currents.py`).
- **Unused `SHAPE` keyword with `.sp2`:** `ERA5SpectraBoundary` and `WW3Spectra` include a nominal JONSWAP `shape` dict only to keep `swangen` from warning; SWAN ignores `BOUND SHAPE` for spectral files.

## Checks and validation

- `tests/test_era5spec.py` (offline + live SWAN): verifies ECMWF `log10` / going-to decoding, GRIB/NetCDF reading, CDS chunking/re-attachment, and a live SWAN comparison of synthetic ERA5 2D spectra vs TPAR for the same sea state ($H_s$ within 0.2%, direction within 0.1 deg). Two regression tests use a real CDS fixture (`tests/fixtures/era5_spec_pratu_sample.nc`, 2 x 2 cells, four 3-hourly records at the 30 Nov 2017 storm peak, with ERA5 `swh`/`mwp`/`mwd` in `era5_spec_pratu_ref.json`): integrated $H_s$, $T_{m-1,0}$ within 5% and direction within 5 deg of ERA5, a lossless `.sp2` round-trip, and (with SWAN) a propagation run.
- **Real-data check, Pelabuhan Ratu, 28 Nov - 2 Dec 2017 (Dec 2026):** CDS `reanalysis-era5-complete` spectra (`param 251.140`, 3-hourly, 0.25 deg) at 11 boundary cells on the S, E and W sides (451 cell-hours) against ARCO-ERA5: $H_s$ vs `swh` mean $-2.74\%$ (open-ocean S/W cells $-0.13\%$ to $-0.47\%$; the coastal corner cell 105.80E 6.95S is $-19.9\%$, a nearest-neighbour artefact of the 0.36 deg WAM grid padded to 0.25 deg); $T_{m-1,0}$ vs `mwp` mean $-0.44\%$ (5-95% $-8.3\%$ to $+3.0\%$); $T_p$ vs `pp1d` median $+0.04$ s; direction vs `mwd` mean $-0.5$ deg, 95% within 7.0 deg, which confirms the going-to $\to$ coming-from rotation. Half of the cell-hours hold two wave systems.
- **Open-Meteo against ARCO-ERA5 (Dec 2026):** Sumba, 40 hours: $H_s$ within 0.01 m, $T_e$ and $T_p$ within 0.03 s, direction within 0.5 deg, wind within 0.53 m/s (measured with Open-Meteo's default wind cell, before the code used `cell_selection=sea`). Pelabuhan Ratu (wave cell 7.5S 106.5E), 20 hours of 2020: $H_s$ within 0.01 m, $T_e$ and $T_p$ within 0.03 s, direction within 0.5 deg, $u_{10}$, $v_{10}$ within 0.13 m/s. Offline: `tests/test_openmeteo.py`.
- **SWAN side-by-side on the same storm** (bay 0.01 deg + `harb` nest 0.0015 deg, day 1 skipped as spin-up): peak $H_s$ from 2D spectra matches the TPAR run (`OFFSHORE` 5.33 vs 5.31 m, `PRATU_PORT` 1.92 vs 1.91 m, `CIMAJA` 1.93 vs 1.99 m), but the 4-day mean $H_s$ at `harb` points is 12.3-20.0% lower and mean $T_{m01}$ 0.17-0.92 s shorter than with one JONSWAP peak.
- `tests/test_gebco_ww3.py` (offline + live SWAN): verifies GEBCO lazy cropping, descending/wrapped coordinates, TID summaries, WW3 NetCDF/ASCII normalization (rad/s, going-to/cartesian/coming-from, packed `log10`), and live SWAN runs.
- `tests/test_request_currents.py` (live SWAN): SWAN test A33 (slanting current) with `GriddedCurrentFile` reproduces the analytic solution ($H_s$ within 0.9%, direction within 0.4 deg; reversed current is 8% / 8 deg off).

## Limitations and open issues

- **ERA5 2D spectra checked at one site and storm only:** the real-data check above covers Pelabuhan Ratu, 28 Nov - 2 Dec 2017. Coastal corner cells can be biased by the WAM-to-0.25 deg grid padding; prefer open-ocean cells for boundaries.
- **Single-peak parametric forcing:** `ERA5BoundaryTPAR` forces bimodal seas (swell + wind sea) as one JONSWAP peak; at Pelabuhan Ratu (Nov-Dec 2017) this gave storm-peak $H_s$ within 6% of the 2D-spectra run but a 4-day mean $H_s$ in the harbour 14-25% higher than the 2D-spectra run (which is 12.3-20.0% lower).
- **Open-Meteo peak period:** `tp` (`wave_peak_period`) is missing (NaN) after 18 November 2024, so analyses that need $T_p$ lose those hours (`energy.analyse` with $T_e$ given leaves them out of the $H_s \times T_p$ table and mean $T_p$ only). The default `load_record` needs `tp`, so it refuses a folder starting in 2024 or later.
- **WW3 site validation and rotated grids:** `WW3Spectra` has no site validation yet and currently refuses rotated grids (`angle != 0`) and curvilinear grids (unlike `ERA5BoundaryTPAR` and `ERA5SpectraBoundary`).
- **Heuristic defaults:** Default spreading ($25^\circ$), ERA5 boundary spacing ($0.25^\circ$), `min_dspr` ($10^\circ$), missing-$T_p$ ratio ($1.15$), CDS chunk size (`17280` fields), ARCO bbox padding ($0.6^\circ$), and GEBCO crop padding (3 cells) are project heuristics.
- **`compare_spectra.py` open sides:** `boundary_check` checks only the S, E, and W sides of `--bbox` (inherited from Pelabuhan Ratu) rather than detecting open sides automatically.
- **Global bathymetry shoreline offset and intertidal gap:** GMRT coastlines can be offset by 100–200 m from OSM, and mangrove fringes appear as dry land on GMRT/GEBCO.

## Lessons from sites

- In shallow enclosed seas, ARCO-ERA5 cells can carry `swh` with permanently missing `pp1d`, causing silent $H_s = 0$ runs unless `pp1d` cells are preferred and gaps filled from `mwp` ([sites/demak.md](sites/demak.md)).
- Global GMRT/GEBCO bathymetry maps intertidal mangrove fringes as dry land, so WorldCover `landcover` polygons mostly fall on dry cells unless local DEM or bathymetry edits lower them ([sites/demak.md](sites/demak.md)).
- GMRT coastlines can sit 100–200 m off OpenStreetMap coastlines; harbour-scale runs need OSM land masks or local surveys ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).

## Decisions

- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- **2026-12-09 (Faris):** Stopped the ~18 h ERA5 2D spectra CDS download attempts after no `era5-complete` request completed; side-by-side comparison of ERA5 2D spectra vs parametric TPAR at the Pelabuhan Ratu nest is skipped for now.
- **2026-12-11 (Faris, via Antigravity, PR 49):** Ran the real-data check on a 3-hourly request for the 28 Nov - 2 Dec 2017 storm, which the CDS delivered; results under Checks and validation.
- **2026-12-09 (Claude / Antigravity):** `fetch.landcover` prunes parquet row groups manually from footer bbox statistics because pyarrow's nested-struct filter failed to prune on Windows.

## References

- [@ecmwf_wave_params]
- [@hasselmann1973jonswap]
- [@hersbach2020era5]
- [@swanteam2024manual]
- [@wu1982wind]
- [@ww3dg2019]
