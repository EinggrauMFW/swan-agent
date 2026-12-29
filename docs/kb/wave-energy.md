---
workflow: wave-energy
title: Wave energy resource
skills: [swan-wave-energy]
modules: [src/swanagent/energy.py, src/swanagent/wec.py]
scripts: [scripts/wave_energy.py]
tests: [tests/test_energy.py, tests/test_wec.py]
related: [swan-runs, forcing, coastal-impact, site-report]
verified: 2026-12-29 issue 160 review
---

# Wave energy resource

Estimates the wave energy resource (wave power in $\text{kW/m}$, annual gross energy in $\text{MWh/m/yr}$, scatter tables, seasonal variability, directional distribution, and nearshore spatial power maps) from a long ERA5 record and representative stationary SWAN sea states, following IEC TS 62600-101 [@iects62600_101_2015]. Do not use this workflow for extreme design wave heights (use [`design-waves.md`](design-waves.md)) or for full converter engineering yield without a validated device power matrix, availability, and losses.

## Scope

Questions this workflow answers:
- What is the mean, median, percentile (P10/P90/P99), monthly, seasonal, and annual wave power ($\text{kW/m}$) and gross annual energy ($\text{MWh/m/yr}$) offshore from ERA5?
- What are the $H_s \times T_e$ (and $H_s \times T_p$) occurrence ($\text{h/yr}$) and energy ($\text{MWh/m/yr}$) scatter tables, exceedance curves, interannual variability, and directional energy distribution?
- How does wave power transform nearshore across a coastal grid and at named study points, and where are the most energetic nearshore locations?
- Given a user-supplied wave energy converter (WEC) power matrix or capture curve (YAML/CSV), what is the net AEP, mean electrical power, capacity factor, capture width ratio, and cut-in persistence (`scripts/wave_energy.py yield`, `energy.wec_yield_assessment`, `energy.power_persistence`)?
- What are the IEC TS 62600-101 parameters ($J$, $T_e$, $H_{m0}$, spectral width $\epsilon_0$, directionally resolved power $J_{\theta,\max}$, directionality coefficient $d$) and variability indices (COV, MVI, SVI)?

Questions it does **not** answer:
- Return-period extreme wave heights (use [`design-waves.md`](design-waves.md)).
- Longshore sediment transport or structure overtopping (use [`coastal-impact.md`](coastal-impact.md), which reuses the sea-state library built here).
- Directionally resolved power $J_{\theta,\max}$, spectral width $\epsilon_0$, Measure-Correlate-Predict (MCP) against site buoys, or named WEC power matrices. Operational downtime windows: use [`operations.md`](operations.md), which reads the point series this workflow writes.
- **Out of scope (not in SWAN):** tidal stream energy resource assessment (requires a 2D/3D hydrodynamic current model such as **Delft3D-FM**, **TELEMAC-2D/3D**, **FVCOM**, or **ADCIRC**).

## Inputs and outputs

Full CLI examples are in [`../cheatsheet.md`](../cheatsheet.md); request keys are in [`.agents/skills/swan-wave-model/references/request-schema.md`](../../.agents/skills/swan-wave-model/references/request-schema.md).

**Step 1 — Offshore record and sea-state selection** (`scripts/wave_energy.py offshore`):
- Inputs: one or more `era5-record` folders (`era5_<year>.npz` from `swanagent.fetch era5-record --vars hs,te,tp,dir --every 3`), `--lon`, `--lat`, optional `--site`, and optional `--template SITE.yaml` (adds SWAN state generation; `--coverage`, `--max-states`, `--spread`, `--wind`). Multiple folders at different sampling intervals (e.g. hourly `hs` + 3-hourly `te,tp,dir`) are joined on shared hours by `energy.load_record`.
- Outputs in `<out>/offshore/`: `energy.json` (with `standards_meta` and `era5_cell`), `energy.txt`, `energy.md`, `occurrence_hs_te.csv`, `occurrence_hs_tp.csv` (when `tp` is present), and figures `occurrence_hs_te.png`, `monthly_power.png`, `exceedance.png`, `power_rose.png`.
- With `--template`, also writes `<out>/e000.yaml`..`eNNN.yaml` (each with `energy: true`, `map: true`, `time` removed, `wind` removed unless `--wind`), `states.json`, `states.npz`, `requests.txt`, and `report.sh`.

**Step 2 — Batch SWAN runs:** `python -m swanagent batch <out>/requests.txt -o <out>/out` (resumable). Request key `energy: true` adds `TMM10` ($T_e$) and `TRANSP` to every point, transect, and map table.

**Step 3 — Nearshore power maps and point statistics** (`scripts/wave_energy.py maps <out> -o <out>/results`):
- Outputs in `<out>/results/`: `energy_maps.json` (with `standards_meta`), `energy_points.md`, per-grid `power_maps_<tag>.npz` (`year`, `DJF`/`MAM`/`JJA`/`SON`, `Jan`..`Dec`), `net_power_map_<tag>.npz` (`year`, when `TRANSP` is present), figures `power_map_year_<tag>.png`, `power_map_seasons_<tag>.png`, `power_map_months_<tag>.png`, and per-point folders `points/<NAME>/` with the full `energy.write_outputs` suite plus `transfer.npz` (per-state `kh` = nearshore/state Hs, `kt` = nearshore/state Te, nearshore direction, `ran` mask, state Hs/Te/direction, and the transferred record series `time`, `hs`, `te`, `dir`, `dry`), read by [`operations.md`](operations.md). A point is wet or dry in each sea state by its SWAN depth. A wet point to which a state sends no waves (sheltered, or waves from land) has zero power and zero $H_s$ in those hours, as in the power maps: they count in every mean, percentile, monthly, seasonal and annual value and are given as `points.<NAME>.hours_without_waves` (`n_without_waves` samples in the point `energy.json`). $T_e$ does not exist in them, so `mean_te` uses the other hours and is NaN when there are none. Hours in which a point is dry are left out of its statistics and given as `points.<NAME>.dropped_hours`; if there are any, its mean power, P / offshore and annual energy are too high as whole-year values. The printed table and `energy_points.md` name the point in both cases. A point dry in every sea state gets no folder and no entry in `points`; it is listed under `dry_points` (`xy`, `dropped_hours`), and `maps` still finishes (exit 0); a folder an earlier run left for such a point is removed. Each point name is its folder name under `points/`, so before they write anything `offshore --template` (before any SWAN run) and `maps` stop with a message (non-zero exit) for a name that is empty or blank, is `.` or `..`, has a control character or one of `< > : " / \ | ? *`, ends in a dot or a blank, is a Windows device name (`CON`, `NUL`, ...), or gives the same folder as another point (the same name twice in one list, or names that differ only in upper and lower case); the same name on the main grid and on a nest is one point. `maps` deletes only a real folder directly under `points/`, never a link or junction. Without the state request files `maps` leaves the datum unspecified and says so. `transfer.npz` holds `dry` per record sample and `state_dry` per state; a sample without waves has `hs` 0 and no `te`. `energy.assign_states` maps any other record (e.g. hourly) onto the same states with the distance used by `energy.select_states`.

**Step 4 — WEC device yield (`scripts/wave_energy.py yield`):**
- `python scripts/wave_energy.py yield ENERGY_JSON --matrix POWER_MATRIX.yaml|csv [--rated-kw P] [--availability 0.95] [--capture-width W] -o OUT`: computes gross/net AEP (MWh/yr), mean electrical power (kW), capacity factor (%), optional capture width ratio, and writes `wec_yield.json` (with `standards_meta` citing IEC TS 62600-101 Annex A) and `wec_yield.md`.
- For a measured or modelled response use `python scripts/wave_energy.py yield POINT --capture-curve device.yaml --states-dir ENERGY -o OUT`. Point is a nearshore directory or its `energy.json`. See [usage](../usage.md#wave-energy-resource) for the schema. The CLI writes `wec_yield.json`, `wec_yield.md` and an aligned JONSWAP `power_matrix.yaml`.
- Both modes read adjacent `transfer.npz` or `--record`. Require regular UTC steps. CSV reuses reassigned states from the matching transfer. Each state records its selected grid and point set in `spectrum_sources`. Match SPECOUT by set and name or rounded coordinates. The cosine-squared response is bilateral. Monthly mean power is weighted by calendar days (February 28.25), normalised over represented months. Missing seasons make this estimate provisional. For years covering at least 90% of 8766 h, annualise each valid mean over 8766 h. With two or more years, `p90_exceedance_mwh` is the 10th percentile and `p10_exceedance_mwh` the 90th. Legacy `p10_mwh` and `p90_mwh` remain ordinary percentiles. Below ten years flag uncertain tails. Interannual spread alone cannot establish financial confidence.
- `sam_jpd_hs_te.csv` follows the [SAM wave resource example](https://github.com/NatLabRockies/SAM/blob/develop/deploy/wave_resource/CalWave_California_Wave-Resource.csv). Two metadata rows precede Hs rows and Te columns at bin centres. Default bins are padded to at least 20 by 21. Exclude dry samples. For default bins, place wet calm hours without Te in the first cell (set device power there to zero). Retain storm bins and warn for nonstandard dimensions or coverage under 99%. Unknown coordinates are NaN, time zone UTC.
- Python API additions: `energy.iec_parameters(f, S, dirs_deg=..., depth=...)` (full IEC TS 62600-101 set including $\epsilon_0$, $J_{\theta,\max}$, $d$), `energy.directionality_from_series(p, direction)` (attached automatically to `analyse()` when `direction` is present), `seasonal_variability_index` (SVI), and `energy.power_persistence(time, p, cut_in_kw_m=...)`.

**`standards_meta` fields:**
- `energy.analyse` emits `workflow: "wave_energy_offshore"`, `standards: ["IEC TS 62600-101 Cl. 5, 9, 10"]`, `iec_class` (default `"Class 1 (Reconnaissance)"`, caller-overridable), `not_assessed: ["directionally_resolved_power_J_theta_max", "wec_aep"]`, `datum: "deep water"` (with `depth=`, the datum passed as `datum_args`, else `unspecified`).
- `scripts/wave_energy.py maps` emits `workflow: "wave_energy_nearshore"`, `standards: ["IEC TS 62600-101 Cl. 5, 7.4, 9, 10"]`, `datum` from the template (`datum`, `datum_verified` and the bathymetry and water-level `datum` keys, by `standards.request_datum`; `unspecified` when the template names none; the point `energy.json` files carry the same), `iec_class: "Class 1 (Reconnaissance)"`, `not_assessed` including `"tide_and_currents"`, `"directionally_resolved_power_J_theta_max"`, `"wec_aep"`, and `"local_wind"` (unless `--wind`).

## Method

Follows the omnidirectional wave power conventions of IEC TS 62600-101 [@iects62600_101_2015] and global resource studies [@cornett2008global; @gunn2012quantifying].

### Wave power

Omnidirectional energy flux per metre of wave crest ($\text{kW/m}$) from $H_s$ and energy period $T_e = T_{m-1,0} = m_{-1}/m_0$:

$$P = \frac{\rho g H_s^2}{16}\,c_g(T_e, h) \times 10^{-3} \qquad\xrightarrow{\text{deep water}}\qquad P = \frac{\rho g^2}{64\pi}\,H_s^2 T_e \times 10^{-3} \approx 0.4906\,H_s^2 T_e$$

- Linear dispersion $\omega^2 = g k \tanh(kh)$ is solved by 20 Newton iterations (`energy.wavenumber`) from Guo's explicit approximation $k \approx k_0 \left(1 - e^{-(k_0 h)^{1.25}}\right)^{-0.4}$ with $k_0 = \omega^2 / g$ [@guo2002simple]; $c_g = n c$ with $n = \frac{1}{2}\left(1 + \frac{2kh}{\sinh 2kh}\right)$ and deep-water cutoff $k_0 h > 10$.
- **Energy period $T_e$:** ERA5 `mean_wave_period` (`mwp`) is $T_{m-1,0}$ [@ecmwf_wave_params] and SWAN `TMM10` is $T_{m-1,0}$ [@swanteam2024manual]. When only $T_p$ is supplied, `energy.te_from_tp` sets $T_e = \alpha T_p$ with $\alpha = 0.90$ (JONSWAP $\gamma = 3.3$) or $0.86$ (Pierson-Moskowitz) [@iects62600_101_2015], recording the conversion in `te_source`.
- **Spectral and net flux:** `energy.spectrum_power` integrates $P = \rho g \int c_g(f, h) E(f)\,df$ exactly from 1D or 2D spectra (and returns net flux magnitude and coming-from direction for 2D spectra). `energy.power_from_table(..., kind="net")` computes $\rho g |\text{TRANSP}| / 1000$ from SWAN's variance transport vector; resource maps use omnidirectional power (`kind="omni"`).

### Offshore statistics

`energy.analyse` computes from cleaned samples (`_clean`): mean, median, P10/P90/P99, max power, gross annual energy ($\bar{P} \times 8766 / 1000\ \text{MWh/m/yr}$), mean $H_s$ and $T_e$, sample and annual-mean CoV, seasonal index ($\max \bar{P}_m / \min \bar{P}_m$), monthly variability index ($(\max \bar{P}_m - \min \bar{P}_m)/\bar{P}$), descriptive linear trend of annual means ($\text{kW/m}$ per decade), monthly stats (years with $> 20$ days in that month), seasonal means (`DJF`, `MAM`, `JJA`, `SON`), exceedance curves (51 levels), 16-sector directional energy shares and power-weighted vector mean direction, and $H_s \times T_e$ (plus $H_s \times T_p$ when available) occurrence and energy tables. Only years with $\ge 90\%$ of `HOURS_PER_YEAR` enter `annual_mean_kw`. A sample is dropped when $H_s$, $T_e$ or direction (when given) is missing; with `p` given (a transferred series), a sample with $H_s = 0$ and no $T_e$ is kept as one without waves. Such samples have no $T_e$ and so no bin: the `outside_percent` of an occurrence table includes them. With $T_e$ given, a missing $T_p$ removes a sample only from the $H_s \times T_p$ table and `mean_tp`; `n_without_tp` (present only then) and `energy.txt` say how many. Without $T_e$, $T_e$ comes from $T_p$, so those samples are dropped everywhere.

### Nearshore power maps (representative sea states)

Running SWAN hour-by-hour for decades is impractical, so `energy.select_states` and `energy.weighted_maps` reduce the record:
1. Bin every sample in $H_s$ (`STATE_HS_EDGES`: 0.5 m steps to 4 m, then 5, 6, 8, 12 m) $\times$ $T_e$ (2 s) $\times$ direction (22.5°). Keep bins in descending order of total energy until `coverage` (99%) or `max_states` (80) is reached.
2. Each kept bin becomes one stationary SWAN state: $H_s = \sqrt{\overline{H_s^2}}$ (RMS preserves $\overline{H_s^2}$), power-weighted $T_e$ and vector mean direction, JONSWAP $\gamma = 3.3$ [@hasselmann1973jonswap] with $T_p = T_e / 0.90$, spreading 25°, no local wind unless `--wind`.
3. Every record sample (including dropped bins) is assigned to its nearest kept state in normalized Euclidean distance $(\Delta H_s / 0.5)^2 + (\Delta T_e / \Delta T_e)^2 + (\Delta\theta / \Delta\theta)^2$. Failed/missing state runs are reassigned to the nearest finished state in `maps`.
4. Mean power at each grid cell over any subset of hours is the sample average of $P_{\text{SWAN,state}}(x, y) \cdot P_{\text{off}}(t) / P_{\text{off,state}}$. With unit transfer this recovers the ERA5 mean exactly. At output points, $P$, $H_s$, and $T_e$ are each scaled by their state transfer ratios to build a full nearshore time series for `energy.analyse`.

**Departures from literature:**
- **Linear scaling within a state** holds for shoaling and refraction, not where depth-induced breaking or bottom friction dominate (transfer ratio falls as $H_s$ rises). Narrow $H_s$ bins limit the error, but the error is not quantified.
- **Unimodal JONSWAP states** with fixed 25° spreading and $T_p = T_e / 0.90$ merge bimodal seas (swell + wind sea) into one peak and shift period for broad spectra.

### Spectral device response

`energy.spectral_yield_assessment` matches the point in each stationary SWAN file by name or position. Use AFREQ variance density per Hz and, for directional spectra, per nautical degree. For capture width L in m, the absorbed response per squared amplitude is 0.5 rho g cg L (W/m²) at the point depth. The mechanical kW equal 0.002 times the integral of response times variance density. Integrate trapezoidally in Hz and sum full-circle direction bins in degrees. Linear interpolation uses zero outside the frequency band and wraps relative directions. The heading projection for a 1D curve is cos². Unheaded heave curves warn above kL = 1 at the supplied knots (relative tolerance 1e-6). A declared `kl_limit` overrides that bound.

Scale each state by the offshore power ratio used in `weighted_maps`, gate by local Hs, apply PTO efficiency, clip at rated electrical kW and apply availability. Both efficiencies start at 1. Without a rating there is no clipping and capacity factor is unavailable. A JONSWAP reference [@hasselmann1973jonswap] with gamma 3.3 matches the variance and energy period of each bin centre at zero relative heading. Bias is 100 (matrix AEP minus spectral AEP) / spectral AEP before availability, undefined at zero. It includes binning, spread and heading. SWAN cannot recover crossing systems omitted from offshore forcing.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Seawater density $\rho$ ($\text{kg/m}^3$) | 1025.0 | `swanagent.energy.RHO` | `iects62600_101_2015` | published |
| Gravitational acceleration $g$ ($\text{m/s}^2$) | 9.81 | `swanagent.energy.G` | `iects62600_101_2015` | published |
| Hours per year | 8766.0 | `swanagent.energy.HOURS_PER_YEAR` | `this project` | published |
| $T_e / T_p$ ratio (JONSWAP $\gamma = 3.3$) | 0.90 | `swanagent.energy.TE_OVER_TP['jonswap']` | `iects62600_101_2015` | published |
| $T_e / T_p$ ratio (Pierson-Moskowitz) | 0.86 | `swanagent.energy.TE_OVER_TP['pm']` | `iects62600_101_2015` | published |
| Occurrence bin width $\Delta H_s$ (m) | 0.5 | `-` | `iects62600_101_2015` | published |
| Occurrence bin width $\Delta T_e$ (s) | 1.0 | `-` | `iects62600_101_2015` | published |
| Directional energy rose sectors | 16 | `-` | `this project` | heuristic |
| Annual-mean year completeness fraction | 0.9 | `-` | `this project` | heuristic |
| Sea-state energy coverage target | 0.99 | `-` | `this project` | heuristic |
| Maximum SWAN sea states | 80 | `-` | `this project` | heuristic |
| Sea-state $T_e$ / direction bin widths | 2.0 s / 22.5 deg | `-` | `this project` | heuristic |
| Sea-state directional spreading (deg) | 25.0 | `-` | `this project` | heuristic |
| Sea-state JONSWAP $\gamma$ | 3.3 | `-` | `hasselmann1973jonswap` | published |

## Data sources and access

Offshore wave records come from ARCO-ERA5 [@hersbach2020era5] via `python -m swanagent.fetch era5-record --vars hs,te,tp,dir --every 3` (anonymous Google Cloud Zarr; see [`forcing.md`](forcing.md#data-sources-and-access) for host, chunking, and speeds). 3-hourly samples suffice for resource statistics; hourly records also work. Fetching 47 years of 3-hourly `te,tp,dir` took ~65 min with 8 processes (Dec 2026). `load_record` selects the nearest ERA5 cell to `(lon, lat)` with $> 90\%$ finite values across all requested variables.

## SWAN quirks and workarounds

- SPEC1D can use its negative VaDens exception for empty low-frequency bins. These contribute zero. A missing wet spectrum or an entirely missing density vector stops yield assessment.

- **`TRANSP` units are variance transport ($\text{m}^3/\text{s}$), not $\text{W/m}$.** SWAN writes `X-Transp`/`Y-Transp` in $\text{m}^3/\text{s}$ [@swanteam2024manual]. `energy.power_from_table(..., kind="net")` multiplies $\sqrt{P_x^2 + P_y^2}$ by $\rho g / 1000$ to obtain $\text{kW/m}$ and masks exception cells (`px <= -9` and `py <= -9`) or `hs <= 0` as `NaN`. Guarded by `tests/test_energy.py::test_power_from_table_names` and `test_swan_transp_matches_spectrum_power`.
- **Adding `TMM10` and `TRANSP`:** setting `energy: true` in a request injects `TMM10` and `TRANSP` into all point, transect, and map tables (`tests/test_energy.py::test_request_energy_adds_tmm10_and_transp`).

## Checks and validation

`tests/test_energy.py` (13 unit tests offline + 2 live SWAN tests):
- Deep-water power coefficient (`0.4906`), finite-depth limits, and linear dispersion residual (`rtol=1e-10`).
- Deep-water equality between `spectrum_power` and `power(Hs, Te)` (`rel=1e-6`), and 2D net flux vs omnidirectional flux.
- Live SWAN check (`test_swan_transp_matches_spectrum_power`): SWAN `TRANSP` $\times \rho g$ matches the 2D spectral integral within 1%, and `power(Hs, Te, h)` matches the omnidirectional spectral integral within 8% (on a 9 m test beach with $H_s = 2.1$ m, $T_e = 8.8$ s: 21.3 kW/m from $H_s, T_e$, 20.1 kW/m from spectrum, 18.9 kW/m net flux).
- End-to-end `offshore` $\to$ `batch` $\to$ `maps` pipeline on a synthetic beach (`test_wave_energy_script_end_to_end`).
- Statistics consistency (occurrence hours sum to 8766, energy sum matches annual energy, `weighted_maps` unit transfer recovers ERA5 mean exactly, `load_record` joins hourly + 3-hourly folders, `device_yield` matches known matrices).

## Limitations and open issues

- **ERA5 offshore bias:** ERA5 is treated as truth offshore without bias correction; validate against altimetry ([`validation.md`](validation.md)) or a buoy, as ERA5 can underestimate large swells.
- **No local wind, tide, or currents by default:** stationary state runs represent transformed offshore swell only. In wind-sea dominated or strongly tidal areas, pass `--wind` or treat maps as a lower bound.
- **Linear scaling within sea-state bins:** nearshore breaking and bottom friction are nonlinear in $H_s$; scaling by $P_{\text{off}}(t)/P_{\text{off,state}}$ is an unquantified approximation inside each bin.
- **Unimodal JONSWAP states and heuristic binning:** fixed 25° spreading, $T_p = T_e / 0.90$, 99% coverage / 80-state cap, 2 s / 22.5° bins, 16 rose sectors, and 90% year completeness are project heuristics.
- **Paywalled standard wording:** IEC TS 62600-101 [@iects62600_101_2015] clause titles were checked against public tables of contents (Ed. 1 2015 and Ed. 2 2024), but normative wording (including the 0.5 m $\times$ 1 s scatter bin size and $T_e/T_p$ ratios) is paywalled and unverified.
- **Not implemented:** named WEC power matrices (only the generic `energy.device_yield` hook), directionally resolved power $J_{\theta,\max}$, spectral width $\epsilon_0$, Measure-Correlate-Predict (MCP), and climate-change projections (the linear trend is descriptive only).

## Lessons from sites

- **Choose the ERA5 cell deliberately and document it:** at Pelabuhan Ratu, the wave-energy ERA5 cell (`7.50°S, 106.25°E`) differs from the extremes cell (`7.75°S, 106.25°E`); mixing them in a report creates inconsistent offshore baselines ([`sites/pelabuhanratu.md#wave-energy`](sites/pelabuhanratu.md#wave-energy)).
- **Coarse resource grids can dry out harbour points:** on the 1.1 km bay grid at Pelabuhan Ratu, the port-entrance point is dry and is left out of the resource template (`maps` would list it under `dry_points`) ([`sites/pelabuhanratu.md#wave-energy`](sites/pelabuhanratu.md#wave-energy)).

## Decisions

- **2026-12-29 (#160)**: retain the matrix path and add spectral screening, annual exceedance estimates and verified SAM export. Test against a synthetic two-peak sea with the same Hs and Te as the reference.

- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- 2026-12-10 (Claude): Added `swanagent.energy` and `scripts/wave_energy.py` using IEC TS 62600-101 omnidirectional power, 0.5 m $\times$ 1 s scatter bins, and stationary representative sea states (99% energy, max 80 states) with linear offshore-power scaling.
- 2026-12-11 (Claude): Added caller-overridable `iec_class` to `energy.analyse` (default `"Class 1 (Reconnaissance)"`) and corrected `standards_meta` IEC clauses to Cl. 5, 9, 10 (offshore) and Cl. 5, 7.4, 9, 10 (nearshore; Cl. 8 is MCP).
- 2026-12-12 (Claude): offshore `standards_meta.defaulted_inputs` records the energy period when it is estimated from Tp (`Te = k x Tp`) instead of computed from the spectrum.

## References

- [@cornett2008global]
- [@ecmwf_wave_params]
- [@gunn2012quantifying]
- [@guo2002simple]
- [@hasselmann1973jonswap]
- [@hersbach2020era5]
- [@iects62600_101_2015]
- [@swanteam2024manual]
