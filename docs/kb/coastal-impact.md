---
workflow: coastal-impact
title: Coastal impact (longshore transport, shoreline change, run-up and overtopping)
skills: [swan-coastal-impact]
modules: [src/swanagent/sediment.py, src/swanagent/overtopping.py, src/swanagent/onshore.py]
scripts: [scripts/coastal_impact.py]
tests: [tests/test_coastal_impact.py, tests/test_onshore.py]
related: [wave-energy, design-waves, water-levels, coastal-structures]
verified: 2026-12-15 PR 84
---

# Coastal impact (longshore transport, shoreline change, run-up and overtopping)

Estimates potential bulk longshore sediment transport (CERC and Kamphuis), one-line shoreline change rates and erosion/accretion hotspots from a multi-decade SWAN wave climate, and structure run-up/overtopping (EurOtop 2018) plus beach run-up (Stockdon 2006 / Sallenger 2000) for design waves and water levels. Do not use this workflow for time-stepped shoreline evolution, cross-shore storm erosion, armour-unit stability (Hudson / Van der Meer), or calibrated sediment budgets without local dredging or shoreline-survey data.

## Scope

Answers:

- What is the potential net and gross annual longshore sediment transport along a coast, and its monthly and year-to-year variability (`coastal_impact.py stations` + `longshore`)?
- Where does the longshore drift gradient indicate potential erosion or accretion hotspots?
- What are the 2% wave run-up and mean overtopping discharges (mean and design/assessment approaches) on a rubble-mound breakwater, sloping dike/revetment, or vertical wall, and do they meet EurOtop tolerable limits (`coastal_impact.py overtopping`)?
- How sensitive is overtopping to the assumed structure crest elevation?
- What is the 2% beach run-up, total water level, and Sallenger storm-impact regime (swash, collision, overwash)?
- What are the combined return-period structure-toe design conditions ($H_{m0}$, $T_{m-1,0}$, direction, SWL), concurrent $H_s\text{–SWL}$ joint probability pairs, time-series TWL coastal flooding exceedance rates, and user-selected sea-level rise (SLR) impacts (`coastal_impact.py toe`, `twl`, `slr`)?

Does not answer:

- Representative SWAN sea-state selection and offshore wave-climate binning — use [`wave-energy`](wave-energy.md) (feeds `coastal_impact.py longshore`).
- Return-period extreme wave heights — use [`design-waves`](design-waves.md) (feeds `coastal_impact.py overtopping`).
- Tidal planes and extreme still-water levels — use [`water-levels`](water-levels.md).
- Wave transmission, reflection, and diffraction around breakwaters inside SWAN — use [`coastal-structures`](coastal-structures.md).
- **Out of scope (not in SWAN):** process-based cross-shore storm / dune erosion and infragravity surf beat (**XBeach**, **SWASH**), mud-coast morphology and mangrove accretion (**Delft3D-FM**, **MIKE 21 MT**), harbour siltation and channel infill (**Delft3D-FM**, **TELEMAC/SISYPHE**, **MIKE 21 MT**), and detailed 3D overtopping or physical model scoping (**OpenFOAM** / **DualSPHysics** CFD or lab wave-flume/basin tests).

## Inputs and outputs

CLI entry point: `scripts/coastal_impact.py` (see [cheatsheet.md](../cheatsheet.md) section 17):

1. `stations`: `--template YAML [--nest NAME]` (or `--bathy ASC`), `--box LON0 LAT0 LON1 LAT1` (or `--coast FILE`), `--spacing` (CLI default 1000 m), `--depth` (10 m), `--smooth` (CLI default 1500 m), `--max-distance` (4000 m), `--min-distance` (default $2 \times$ grid cell size of `--nest` or main grid). Writes `stations.json`, `stations.png`, and `template.yaml` (stations appended as output points with `energy: true`).
2. Sea states: run `scripts/wave_energy.py offshore ... --template coast/template.yaml` and `swanagent batch` (see [`wave-energy`](wave-energy.md)).
3. `longshore RUNS --stations stations.json -o OUT`: optional `--d50`, `--slope`, `--berm`, `--formula kamphuis|cerc`, `--threshold` (1.0 m/yr), `--smooth-q` (3 stations), `--max-turn` (30°), `--top` (10), `--only`. Writes `longshore.json` (with `standards_meta` citing USACE EM 1110-2-1100 Part III and SE Dirjen SDA 11/SE/D/2021 [@pupr_se11_2021], plus `K_kamphuis` and `guessed` list), `longshore.md` (printing the active `K_kamphuis` value), `longshore_profile.png`, `longshore_monthly.png`, and `longshore_map.png`.
4. `overtopping structures.yaml -o OUT`: structures YAML with `water_levels`, `datum`, and `structures` (`type`: `rubble_mound`, `slope`, `vertical`, or `beach`; geometry; `estimated` list; `limits`; `waves` pointing to `design.json` or explicit `hs`/`tp`/`dir`). Writes `overtopping.json` (with `standards_meta` citing EurOtop 2018, USACE EM 1110-2-1100, and Indonesian PUPR guidelines), `overtopping.md`, and `overtopping_<name>.png` / `runup_<name>.png`.
5. `toe DESIGN.json --point NAME [--water-levels WL.json] [--toe-depth D] -o OUT`: return-period $H_{m0}$, $T_{m-1,0}$, direction, SWL, and toe breaking check (`toe_design.json`/`.md`).
6. `twl SERIES.csv --beach-slope B [--dune-toe DT] [--crest C] [--slr ...] [--joint] -o OUT`: Stockdon TWL flooding hours/yr, events/yr, Sallenger regimes, optional Gaussian-copula $H_s\text{–SWL}$ (`--joint`), and SLR screening (`twl_screening.json`, `twl_timeseries.png`).
7. `slr --slr ... --hs H --tp T --swl Z [--structure-type ... --crest C] [--beach-slope B] [--toe-depth D] [--wl-k K] -o OUT`: user-selected SLR offsets on toe $H_s$, EurOtop $q$, crest raise, and TWL (`slr_scenarios.json`/`.md`).
8. `morphology --d50 D --he HE --te TE [--storm-hs H --surge S --duration-h TD] -o OUT`: Hallermeier and Birkemeier closure depth, Dean profile $h = Ax^{2/3}$, Kriebel–Dean storm erosion (`morphology.json`/`.md`); `equilibrium_orientation`: zero net drift.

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

### 4. Structure run-up and overtopping (`src/swanagent/overtopping.py`)

Follows EurOtop (2018) [@eurotop2018] with $L_{m-1,0} = g T_{m-1,0}^2 / (2\pi)$, $\xi_{m-1,0} = \tan\alpha / \sqrt{H_{m0}/L_{m-1,0}}$, and $T_{m-1,0} = T_p / 1.1$ (`TP_OVER_TM10`). Waves from the nearest design point (`design_waves` takes median $T_p$ and direction of the top 5 SWAN storm peaks) are carried to the toe depth $h_{\text{toe}} = \text{SWL} - z_{\text{toe}}$ by `_toe_hm0`:

- `toe_method: swan` or `at_toe: true`: the $H_s$ given is SWAN output at the toe and is used as is (SWAN's breaking already limits it).
- Otherwise (default, `toe_method: goda`): Goda (2000, ch. 3, eqs. 3.30–3.34) [@goda2000random] in `goda_hm0_toe`. $H_s$ is de-shoaled from the design-point depth to $H'_0$, shoaled linearly to the toe ($K_s H'_0$), and for $h/L_0 < 0.2$ limited by the surf-zone formula $H_{1/3} = \min(\beta_0 H'_0 + \beta_1 h,\ \beta_{\max} H'_0,\ K_s H'_0)$ with $\beta_0 = 0.028 (H'_0/L_0)^{-0.38} e^{20 m^{1.5}}$, $\beta_1 = 0.52 e^{4.2 m}$, $\beta_{\max} = \max(0.92,\ 0.32 (H'_0/L_0)^{-0.29} e^{2.4 m})$, foreshore slope $m$ = `foreshore_slope` (default 0.02, listed in `estimated`). When the design point has no depth, or is not deeper than the toe, $H_s$ is taken as given at the toe and only the surf-zone limit is applied (`waves.depth` is then listed in `estimated`).
- `--legacy` / `legacy=True`: the old linear shoaling with a $0.55\,h_{\text{toe}}$ cap, $1.8 H_{m0}$ vertical run-up and eq. 7.1-only vertical discharge, kept for side-by-side comparison.

| Type | Run-up $R_{u2\%}/H_{m0}$ | Mean overtopping $q/\sqrt{g H_{m0}^3}$ (mean / design) | EurOtop eq. |
|---|---|---|---|
| `slope` | $1.65\,\gamma_b\gamma_f\gamma_\beta\xi$ (design $1.75$), max $\gamma_{f,\text{surg}}\gamma_\beta(4 - 1.5/\sqrt{\gamma_b\xi})$ | $\frac{0.023}{\sqrt{\tan\alpha}}\gamma_b\xi\exp\!\left[-\left(\frac{2.7 R_c}{\xi H_{m0}\gamma_b\gamma_f\gamma_\beta\gamma_v}\right)^{1.3}\right]$, max $0.09\exp\!\left[-\left(\frac{1.5 R_c}{H_{m0}\gamma_f\gamma_\beta\gamma^*}\right)^{1.3}\right]$ (design 0.026/2.5 and 0.1035/1.35) | 5.1–5.2, 5.10–5.13 |
| `rubble_mound` | same as `slope` | $0.09\exp\!\left[-\left(\frac{1.5 R_c}{H_{m0}\gamma_f\gamma_\beta}\right)^{1.3}\right] C_r$ (design 0.1035/1.35), $C_r = \min(1,\,3.06\,e^{-1.5 G_c/H_{m0}})$ | 6.5, 6.8 |
| `vertical` | none (EurOtop ch. 7 gives no $R_{u2\%}$ for vertical walls; shown as `-`) | Ch. 7 decision chart (fig. 7.2), `q_vertical_eurotop`: no influencing foreshore $0.047\exp[-(2.35 R_c/H_{m0})^{1.3}]$ (design $0.054$ / $2.12$), battered walls eq. 5.18–5.19; influencing foreshore, impulsiveness $h^2/(H_{m0} L_{m-1,0}) \le 0.23$ (composite: $(d/H_{m0})(h/L_{m-1,0}) \le 0.65$ when mound depth $d < 0.6\,h$); non-impulsive $0.05\exp(-2.78 R_c/H_{m0})$ (design $0.062$ / $2.61$); impulsive $0.011\sqrt{H_{m0}/(h s_{m-1,0})}\exp(-2.2 R_c/H_{m0})$ for $R_c/H_{m0} < 1.35$ and $0.0014\sqrt{H_{m0}/(h s_{m-1,0})}(R_c/H_{m0})^{-3}$ above (design $0.0155$ / $0.0020$); composite impulsive $\times 1.3\sqrt{d/h}$; battered impulsive $\times 1.3$ (10:1) to $\times 1.9$ (5:1), held at 1.9 for flatter batters; oblique waves $\gamma_\beta = \max(0.72,\ 1 - 0.0062|\beta|)$ (non-impulsive) and $k_\beta$ (impulsive) | 7.1–7.20 |

Obliquity: $\gamma_\beta = 1 - 0.0063|\beta|$ for rubble mounds (eq. 6.9), $1 - 0.0033|\beta|$ for slopes (eq. 5.29), $|\beta|$ capped at 80° (0 if $|\beta| \ge 90°$). Surging roughness: $\gamma_{f,\text{surg}} = \min(1, \gamma_f + (\xi - 1.8)(1 - \gamma_f)/8.2)$ for $\xi > 1.8$. **Departures:** `runup(..., approach="design")` raises the breaking coefficient from 1.65 to 1.75 but keeps the mean-value surging cap $(4 - 1.5/\sqrt{\gamma_b\xi})$; vertical walls report no run-up. `required_crest` solves by bisection for the lowest crest level at which the design discharge meets each tolerable limit (`required_crest_m` in `checks`). `crest_sensitivity` evaluates design $q$ across $\pm 1.5$ m (13 points) at the largest return period and highest water level. Tolerable limits (`LIMITS`, `people_limit`, `cars_limit`) follow EurOtop Tables 3.1–3.3.

### 5. Beach run-up (Stockdon 2006 / Sallenger 2000)

For `type: beach`, `stockdon` de-shoals $H_s$ normally to deep water ($H_0$) and computes [@stockdon2006empirical]:
$$R_2 = 1.1\left(0.35\,\beta_f\sqrt{H_0 L_0} + \frac{\sqrt{H_0 L_0\,(0.563\,\beta_f^2 + 0.004)}}{2}\right), \qquad R_2 = 0.043\sqrt{H_0 L_0}\ \text{ if }\xi_0 < 0.3$$
Total water level $\text{TWL} = \text{SWL} + R_2$ is classified into `swash`, `collision` ($\text{TWL} > z_{\text{toe}}$), or `overwash` ($\text{TWL} > z_{\text{crest}}$) [@sallenger2000storm] (inundation is not separated).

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
| EurOtop $T_p / T_{m-1,0}$ ratio | 1.1 | `swanagent.overtopping.TP_OVER_TM10` | `eurotop2018` | published |
| Foreshore slope for Goda toe waves (default) | 0.02 | `swanagent.overtopping.DEFAULT_FORESHORE_SLOPE` | this project | guess |
| Legacy toe wave-height cap $H_{m0}/h_{\text{toe}}$ (`--legacy` only) | 0.55 | - | this project | heuristic |
| Flattest batter for the eq. 7.11 factor (cot $\alpha$) | 0.2 (5:1) | `swanagent.overtopping.BATTER_MAX_COT` | `eurotop2018` | published |
| Roughness $\gamma_f$: rock 2-layer permeable | 0.40 | `swanagent.overtopping.GAMMA_F['rock_2_layers_permeable']` | `eurotop2018` | published |
| Roughness $\gamma_f$: Accropode | 0.46 | `swanagent.overtopping.GAMMA_F['accropode']` | `eurotop2018` | published |
| Roughness $\gamma_f$: Xbloc | 0.45 | `swanagent.overtopping.GAMMA_F['xbloc']` | `eurotop2018` | published |
| Roughness $\gamma_f$: tetrapod | 0.38 | `swanagent.overtopping.GAMMA_F['tetrapod']` | `eurotop2018` | published |
| Roughness $\gamma_f$: smooth / concrete / grass | 1.0 | `swanagent.overtopping.GAMMA_F['smooth']` | `eurotop2018` | published |

## Data sources and access

None known. All inputs come from upstream workflows ([`wave-energy`](wave-energy.md), [`design-waves`](design-waves.md), [`water-levels`](water-levels.md)) and local bathymetry or structure-geometry files.

## SWAN quirks and workarounds

- **Shore stations closer than two grid cells to the shoreline return SWAN exception values:** output points touching a dry cell corner yield `-99` / `NaN` in SWAN tables. `coastal_impact.py stations` defaults `--min-distance` to $2 \times$ the station grid cell size, and `longshore` skips stations missing from any state run.

## Checks and validation

Verified offline by `tests/test_coastal_impact.py` (21 tests) and `tests/test_onshore.py` (7 tests: `toe_design_table` (Goda cap), `joint_hs_swl` dependence vs independence, `twl_flooding_screening` with SLR, `slr_scenarios` for structures and beaches, and `coastal_impact.py toe|twl|slr` CLIs):

- Breaking transformation checked against Komar and Gaughan (1972) within 15%, Snell invariant $\sin\alpha/c$ conservation, and zero transport for offshore-going waves.
- Hand-checked CERC and Kamphuis ($C = 2.27$) formulas, sign convention (`station_sign`), annual/monthly aggregation, Hallermeier closure depth, and one-line shoreline change / hotspot ranking.
- Hand-checked EurOtop 2018 rubble-mound, smooth-slope, vertical-wall, run-up, obliquity, and `people_limit` formulas, Stockdon 2006 (reflective and dissipative branches), and end-to-end `coastal_impact.py overtopping` CLI on `examples/pelabuhanratu_structures.yaml`.
- EurOtop ch. 7 vertical walls in every regime (no foreshore, non-impulsive, impulsive low/high freeboard, composite, battered, oblique, design ≥ mean), Goda (2000) breaker height and surf-zone toe waves, depth limiting without a deeper design point, the batter factor held at 5:1, `required_crest` meeting the limit, and the `--legacy` path.

No field calibration against measured dredging volumes, shoreline surveys, or physical-model overtopping tests has been run yet.

## Limitations and open issues

- **Potential transport only:** assumes unlimited sand everywhere; rocky headlands, seawalls, river mouths, and harbour moles violate this (use `--only` for sandy stretches). Bulk formulas differ by a factor of 2–5 and are uncalibrated without local dredging or survey data.
- **Sea-state and nearshore simplifications:** inherits stationary, windless, unimodal sea states from [`wave-energy`](wave-energy.md) with no tide or SWAN wave-driven currents; inshore of the 10 m station, refraction assumes straight parallel contours.
- **Instantaneous one-line rate only:** no time-stepped shoreline evolution, cross-shore storm erosion, river sediment supply, subsidence, or sea-level rise. Pooled multi-year quantile for $H_e$ differs slightly from Hallermeier's annual-record mean.
- **Guessed inputs:** `d50_mm = 0.3`, `beach_slope = 0.05`, `berm_height = 2.0`, and typically structure crest/toe/slope/armour geometry and beach foreshore/dune levels are guesses unless surveyed; every output lists them under `guessed` / `estimated`.
- **EurOtop and Goda gaps:** Goda toe waves assume straight parallel contours, normal incidence, linear shoaling, and $H_{1/3} \approx H_{m0}$ (foreshore slope guessed unless surveyed). Ch. 7 (eqs. 7.1–7.20) and eqs. 5.18–5.19 match the 2018 text; code-own choices are linear $k_\beta$ interpolation between 15°/30°/60°, flagging `k_beta extrapolated` outside $1.35 \le R_c/H_{m0} \le 4$, and eq. 7.6 for design at $\beta \ge 60°$. No real site has a vertical wall yet; `runup(..., approach="design")` keeps the mean surging cap; EurOtop $q$ scatters by a factor 2–3.
- **Not implemented:** armour-unit stability (Hudson / Van der Meer), cross-shore storm erosion, time-stepped shoreline evolution, and Sallenger inundation separation.

## Lessons from sites

- **Keep shore stations at least two cells off the GMRT shoreline:** closer stations hit dry corners and return SWAN exception values; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).
- **Read one-line shoreline rates for the spatial pattern, not exact metres/year:** potential drift convergence can correctly identify port siltation zones while raw uncalibrated rates remain order-of-magnitude; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).
- **Report crest sensitivity whenever breakwater crest height is guessed:** small crest changes shift EurOtop overtopping across tolerable-limit thresholds; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).

## Decisions

- `2026-12-15 (Claude, PR 80)`: `onshore` toe caps use `goda_hm0_toe` (Hs at the toe, slope default disclosed), not a silent 0.55 h; `joint_hs_swl` reads its time step from the time stamps.
- `2026-12-10 (Claude)`: reuse the `wave-energy` representative sea states (with shore stations appended) to drive longshore transport instead of running a separate multi-decade SWAN batch.
- `2026-12-10 (Claude)`: report both CERC and Kamphuis rates, and explicitly tag every guessed sediment/beach/structure input in all JSON and Markdown outputs.
- `2026-12-11 (Claude)`: fixed `K_KAMPHUIS` from `2.33` to `2.27` (Kamphuis 1991 simplified immersed-mass coefficient, as in Bosboom & Stive sec. 8.2.3 and Mil-Homens 2016 eq. 2.8) and corrected the docstring that previously misattributed it to Mil-Homens et al. (2013). Pre-fix Kamphuis rates were 2.6% high.
- `2026-12-12 (Claude)`: checked `overtopping.py` against the EurOtop 2018 full text supplied by Faris: eqs. 7.1–7.20 and 5.18–5.19 match (composite $1.3\sqrt{d/h}$ with 0.0014/0.011, design +1σ 0.0020/0.0155; $k_\beta$ 0.375/−0.46/−0.267 and 0.0454/−0.96/−0.495, capped at 1; eq. 7.20 design uses $k_{15}$ at 30°). The `eq` field now flags $k_\beta$ outside $1.35 \le R_c/H_{m0} \le 4$.
- `2026-12-12 (Antigravity, PR 51)`: re-ran all 77 Pelabuhan Ratu longshore sea states with `K = 2.27` (46 GMRT v4.5.1 stations `S001..S046`), regenerated Figure 7 and Table 10.1 in `docs/examples/pelabuhanratu/`, and added `K_kamphuis` to `longshore.json` / `longshore.md`.
- `2026-12-12 (Antigravity, PR 48)`: replaced the $0.55\,h_{\text{toe}}$ toe cap with Goda (2000) eqs. 3.30–3.34 (`goda_hm0_toe` default unless `toe_method="swan"` / `at_toe=True`), replaced the $1.8 H_{m0}$ vertical run-up proxy (`ru2 = None`) and eq. 7.1-only vertical overtopping with EurOtop (2018) Ch. 7 (`q_vertical_eurotop`, eqs. 7.1–7.20 + eqs. 5.18–5.19), and added `required_crest` bisection; legacy heuristics kept behind `legacy=True` / `--legacy`.
- `2026-12-12 (Claude, review of PR 48)`: Goda's surf-zone limit now also applies when the design point has no depth or is shallower than the toe (it used to pass the wave through unlimited); the eq. 7.11 batter factor is held at 1.9 beyond 5:1 instead of extrapolated.
- 2026-12-12 (Claude): `standards_meta` now also lists `defaulted_inputs` (overtopping: `foreshore_slope = 0.02 (code default)`, `waves.depth` missing so Hs is taken at the toe, code-default `gamma_f`; longshore: sediment and profile inputs left to `SD.GUESS`) and `extrapolated` (EurOtop equations flagged as extrapolated or held at a range limit); `overtopping.md` prints both. EurOtop (2018) has no table numbered 3.4: tolerable limits cite Tables 3.1–3.3 (checked against the full text).
- `2026-12-15 (Antigravity, PR 77)`: figure functions `plot_crest_design` (required crest level vs return period per tolerable limit) and `plot_twl_timeseries` (Stockdon 2006 total water level vs dune toe and crest, hours of exceedance, guessed inputs flagged). Gallery in `docs/kb/figures.md`.

## References

- [@bosboom_stive]
- [@eurotop2018]
- [@goda2000random]
- [@hallermeier1981profile]
- [@iects62600_101_2015]
- [@kamphuis1991alongshore]
- [@milhomens2013reevaluation]
- [@milhomens2016longshore]
- [@pelnardconsidere1956essai]
- [@pupr_se11_2021]
- [@sallenger2000storm]
- [@stockdon2006empirical]
- [@usace1984spm]
- [@usace2002cem]
