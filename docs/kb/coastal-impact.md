---
workflow: coastal-impact
title: Coastal impact (longshore transport and shoreline change)
skills: [swan-coastal-impact]
modules: [src/swanagent/sediment.py]
scripts: [scripts/coastal_impact.py]
tests: [tests/test_coastal_impact.py]
related: [wave-energy, design-waves, water-levels, coastal-structures, runup-overtopping]
verified: 2026-12-22 real balance points only
---

# Coastal impact (longshore transport and shoreline change)

Estimates potential bulk longshore sediment transport (CERC and Kamphuis), one-line shoreline change and erosion/accretion hotspots from a multi-decade SWAN wave climate. For structure and beach screening, see [Run-up and overtopping](runup-overtopping.md).

## Scope

Answers:

- What is the potential net and gross annual longshore sediment transport along a coast, and its monthly and year-to-year variability (`coastal_impact.py stations` + `longshore`)?
- Where does the longshore drift gradient indicate potential erosion or accretion hotspots?

Does not answer:

- Representative SWAN sea-state selection and offshore wave-climate binning — use [`wave-energy`](wave-energy.md) (feeds `coastal_impact.py longshore`).
- Return-period extreme wave heights — use [`design-waves`](design-waves.md) (feeds `coastal_impact.py overtopping`).
- Tidal planes and extreme still-water levels — use [`water-levels`](water-levels.md).
- Wave transmission, reflection, and diffraction around breakwaters inside SWAN — use [`coastal-structures`](coastal-structures.md).
- **Out of scope (not in SWAN):** process-based cross-shore storm / dune erosion and infragravity surf beat (**XBeach**, **SWASH**), mud-coast morphology and mangrove accretion (**Delft3D-FM**, **MIKE 21 MT**), harbour siltation and channel infill (**Delft3D-FM**, **TELEMAC/SISYPHE**, **MIKE 21 MT**), and detailed 3D overtopping or physical model scoping (**OpenFOAM** / **DualSPHysics** CFD or lab wave-flume/basin tests).
- Structure and beach screening are covered in [Run-up and overtopping](runup-overtopping.md).

## Inputs and outputs

CLI entry point: `scripts/coastal_impact.py` (see [cheatsheet.md](../cheatsheet.md) section 17):

1. `stations`: `--template YAML [--nest NAME]` (or `--bathy ASC`), `--box LON0 LAT0 LON1 LAT1` (or `--coast FILE`), `--spacing` (CLI default 1000 m), `--depth` (10 m), `--smooth` (CLI default 1500 m), `--max-distance` (4000 m), `--min-distance` (default $2 \times$ grid cell size of `--nest` or main grid). Writes `stations.json`, `stations.png`, and `template.yaml` (stations appended as output points with `energy: true`).
2. Sea states: run `scripts/wave_energy.py offshore ... --template coast/template.yaml` and `swanagent batch` (see [`wave-energy`](wave-energy.md)).
3. `longshore RUNS --stations stations.json -o OUT`: optional `--d50`, `--slope`, `--berm`, `--formula kamphuis|cerc`, `--threshold` (1.0 m/yr), `--smooth-q` (3 stations), `--max-turn` (30°), `--top` (10), `--only`. Writes `longshore.json` (with `standards_meta` citing USACE EM 1110-2-1100 Part III and SE Dirjen SDA 11/SE/D/2021 [@pupr_se11_2021], plus `K_kamphuis` and `guessed` list), `longshore.md` (printing the active `K_kamphuis` value), `longshore_profile.png`, `longshore_monthly.png`, and `longshore_map.png`.
4. `morphology --d50 D --he HE --te TE [--storm-hs H --surge S --duration-h TD] -o OUT`: Hallermeier and Birkemeier closure depth, Dean profile $h = Ax^{2/3}$, Kriebel–Dean storm erosion (`morphology.json`/`.md`); `equilibrium_orientation`: zero net drift (bearings no wave reaches are not listed).

## Method

### 1. Shore stations and breaking transformation (`src/swanagent/sediment.py`)

`shore_stations` extracts the longest 0 m contour inside `--box` (or reads `--coast`), resamples every 50 m, smooths with a running mean (`smooth`), places stations every `spacing` m, and walks seaward along the deeper normal (25 m steps) to the first point reaching `ref_depth` (at least `min_distance` from shore). Each station stores its seaward normal bearing (nautical) and `station_sign` (+1 if higher station numbers lie to the right of an observer looking seaward, -1 if to the left).

In `coastal_impact.py longshore`, each multi-decade record sample inherits its assigned SWAN sea state's station direction and scaled height/periods: $H_s = (H_{s,\text{stn}}/H_{s,\text{state}})\,H_{s,\text{off}}$, $T_p = (T_{p,\text{stn}}/T_{e,\text{state}})\,T_{e,\text{off}}$, $T_e = (T_{e,\text{stn}}/T_{e,\text{state}})\,T_{e,\text{off}}$.

`breaking_waves` carries each sample from station depth $h_0$ to breaking over straight, parallel contours using linear shoaling and Snell refraction ($\sin\alpha / c = \text{const}$), solving $H_s(h_b) = \gamma_b h_b$ ($\gamma_b = 0.78$) by 40-step bisection. Already-broken waves keep station values; offshore-going waves ($|\alpha| \ge 90°$) produce zero transport.

### 2. Longshore transport formulas (volume rate $Q$ in $\text{m}^3/\text{s}$)

- **CERC** [@usace1984spm; @usace2002cem, eq. III-2-7a]:
  $$Q = \frac{K\,\rho\,\sqrt{g}}{16\sqrt{\gamma_b}\,(\rho_s - \rho)(1 - n)}\,H_{sb}^{5/2}\sin(2\theta_b)$$
  with $K = 0.39$ (for significant breaker height $H_{sb}$; $K = 0.92$ is the equivalent with $H_{rms}$), $\gamma_b = 0.78$, $\rho = 1025\ \text{kg/m}^3$, $\rho_s = 2650\ \text{kg/m}^3$, $n = 0.4$.
- **Kamphuis (1991)**, simplified immersed-mass form converted to sediment volume [@kamphuis1991alongshore; @milhomens2016longshore, eq. 2.8; @bosboom_stive, sec. 8.2.3]:
  $$Q = \frac{C}{(\rho_s - \rho)(1 - n)}\,H_{sb}^{2}\,T_p^{1.5}\,m_b^{0.75}\,D_{50}^{-0.25}\,\sin^{0.6}(2\theta_b)$$
  with $C = 2.27$, breaker-zone beach slope $m_b$, and $D_{50}$ in metres. The code uses station $T_p$ (identical to breaking $T_p$ under linear theory; `TE_OVER_TP = 0.90` [@iects62600_101_2015] is defined as a JONSWAP $\gamma = 3.3$ fallback when $T_p$ is missing). It does **not** implement the Mil-Homens et al. (2013) recalibration [@milhomens2013reevaluation], which changes the exponents: $0.149\,H_{sb}^{2.75}T_p^{0.89}m_b^{0.86}D_{50}^{-0.69}\sin^{0.5}2\theta_b$.

Sign convention: `transport` multiplies by $-\text{sign}$ so $+Q$ always points towards higher station numbers. `annual_rates` sums $Q\,\Delta t$ over the record to compute net, gross, positive/negative, per-year net (and interannual SD over years with >90% coverage), and mean monthly net rates.

### 3. Closure depth and one-line shoreline change

One-line theory [@pelnardconsidere1956essai], evaluated as an instantaneous rate between stations (`shoreline_change`):
$$\frac{\partial y}{\partial t} = -\frac{1}{D_c + B}\frac{\partial Q}{\partial x}$$
with berm height $B$ and Hallermeier (1981) closure depth [@hallermeier1981profile]:
$$D_c = 2.28\,H_e - 68.5\,\frac{H_e^2}{g\,T_e^2}$$
where $H_e$ is the $H_s$ exceeded 12 hours/year and $T_e$ is the median period of those exceedances. **Departure:** $H_e$ is taken from the pooled multi-year record (`1 - 12/8766` quantile) rather than the mean of annual values, and `coastal_impact.py` passes energy period $T_e$ (`TMM10`). Segments where the shore normal turns by more than `max_turn` (30°) are flagged and excluded from `hotspots`.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Sea-water density $\rho$ ($\text{kg/m}^3$) | 1025.0 | `swanagent.sediment.RHO` | standard | published |
| Quartz sand density $\rho_s$ ($\text{kg/m}^3$) | 2650.0 | `swanagent.sediment.RHO_S` | `usace2002cem` | published |
| Sediment porosity $n$ | 0.4 | `swanagent.sediment.POROSITY` | `usace2002cem` | published |
| Breaker index $\gamma_b = H_{sb}/h_b$ | 0.78 | `swanagent.sediment.GAMMA_B` | `usace2002cem` | published |
| CERC coefficient $K$ (for $H_{sb}$) | 0.39 | `swanagent.sediment.K_CERC` | `usace2002cem` | published |
| Kamphuis (1991) coefficient $C$ (kg/s) | 2.27 | `swanagent.sediment.K_KAMPHUIS` | `kamphuis1991alongshore` | published |
| $T_e / T_p$ fallback ratio (JONSWAP $\gamma=3.3$) | 0.90 | `swanagent.sediment.TE_OVER_TP` | `iects62600_101_2015` | published |
| Default median grain size $D_{50}$ (mm) | 0.3 | `swanagent.sediment.GUESS['d50_mm']` | this project | guess |
| Default beach slope $m_b$ (breaker to shore) | 0.05 | `swanagent.sediment.GUESS['beach_slope']` | this project | guess |
| Default berm height $B$ (m above MSL) | 2.0 | `swanagent.sediment.GUESS['berm_height']` | this project | guess |
| Station spacing / smooth (API vs CLI, m) | 500 / 1000 (CLI: 1000 / 1500) | - | this project | heuristic |
| Station reference depth / min distance | 10 m / 2 grid cells (CLI) | - | this project | heuristic |
| Shoreline-change turn-angle cutoff (deg) | 30.0 | - | this project | heuristic |

## Data sources and access

Longshore transport uses the [wave-energy](wave-energy.md) run outputs and local bathymetry.

## SWAN quirks and workarounds

- **Shore stations closer than two grid cells to the shoreline return SWAN exception values:** output points touching a dry cell corner yield `-99` / `NaN` in SWAN tables. `coastal_impact.py stations` defaults `--min-distance` to $2 \times$ the station grid cell size, and `longshore` skips stations missing from any state run.

## Checks and validation

Checked offline in `tests/test_coastal_impact.py`:

- Breaking transformation checked against Komar and Gaughan (1972) within 15%, Snell invariant $\sin\alpha/c$ conservation, and zero transport for offshore-going waves.
- Hand-checked CERC and Kamphuis ($C = 2.27$) formulas, sign convention (`station_sign`), annual/monthly aggregation, Hallermeier closure depth, and one-line shoreline change / hotspot ranking.

No field calibration against dredging volumes or shoreline surveys has been run yet.

## Limitations and open issues

- **Potential transport only:** assumes unlimited sand everywhere; rocky headlands, seawalls, river mouths, and harbour moles violate this (use `--only` for sandy stretches). Bulk formulas differ by a factor of 2–5 and are uncalibrated without local dredging or survey data.
- **Sea-state and nearshore simplifications:** inherits stationary, windless, unimodal sea states from [`wave-energy`](wave-energy.md) with no tide or SWAN wave-driven currents; inshore of the 10 m station, refraction assumes straight parallel contours.
- **Instantaneous one-line rate only:** no time-stepped shoreline evolution, cross-shore storm erosion, river sediment supply, subsidence, or sea-level rise. Pooled multi-year quantile for $H_e$ differs slightly from Hallermeier's annual-record mean.
- **Guessed inputs:** `d50_mm = 0.3`, `beach_slope = 0.05`, and `berm_height = 2.0` are guesses unless surveyed. Outputs list them under `guessed` / `estimated`.

## Lessons from sites

- **Keep shore stations at least two cells off the GMRT shoreline:** closer stations hit dry corners and return SWAN exception values; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).
- **Read one-line shoreline rates for the spatial pattern, not exact metres/year:** potential drift convergence can correctly identify port siltation zones while raw uncalibrated rates remain order-of-magnitude; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).

## Decisions

- `2026-12-22 (Claude)`: `stations.json` is no longer overwritten by the caption sidecar of `stations.png` (now `stations.figure.json`); rerun `stations` for folders made with v0.2.0 to v0.3.0 if `longshore` reports a missing `stations` key.
- `2026-12-17 (Claude)`: CLI is cp1252-safe (`setup.md`).
- `2026-12-10 (Claude)`: drive longshore transport with the `wave-energy` sea states (shore stations appended), not a separate multi-decade SWAN batch.
- `2026-12-10 (Claude)`: report both CERC and Kamphuis rates, and explicitly tag every guessed sediment/beach/structure input in all JSON and Markdown outputs.
- `2026-12-11 (Claude)`: fixed `K_KAMPHUIS` from `2.33` to `2.27` (Kamphuis 1991 simplified immersed-mass coefficient, as in Bosboom & Stive sec. 8.2.3 and Mil-Homens 2016 eq. 2.8) and fixed the docstring's misattribution to Mil-Homens et al. (2013). Pre-fix Kamphuis rates were 2.6% high.
- `2026-12-12 (Antigravity, PR 51)`: re-ran all 77 Pelabuhan Ratu longshore sea states with `K = 2.27` (46 GMRT v4.5.1 stations `S001..S046`), regenerated Figure 7 and Table 10.1 in `docs/examples/pelabuhanratu/`, and added `K_kamphuis` to `longshore.json` / `longshore.md`.

## References

- [@bosboom_stive]
- [@hallermeier1981profile]
- [@iects62600_101_2015]
- [@kamphuis1991alongshore]
- [@milhomens2013reevaluation]
- [@milhomens2016longshore]
- [@pelnardconsidere1956essai]
- [@pupr_se11_2021]
- [@usace1984spm]
- [@usace2002cem]
