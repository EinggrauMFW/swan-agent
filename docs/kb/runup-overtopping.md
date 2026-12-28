---
workflow: runup-overtopping
title: Run-up, overtopping and coastal flooding
skills: [swan-coastal-impact]
modules: [src/swanagent/overtopping.py, src/swanagent/onshore.py]
scripts: []
tests: [tests/test_coastal_impact.py, tests/test_onshore.py]
related: [coastal-impact, design-waves, water-levels, coastal-structures]
verified: 2026-12-26 structure names in figure files
---

# Run-up, overtopping and coastal flooding

Estimates structure run-up and discharge (EurOtop 2018), beach run-up (Stockdon 2006 / Sallenger 2000), total water levels and sea-level-rise scenarios. For the sediment budget and shoreline-change workflow, see [Coastal impact](coastal-impact.md).

## Scope

Answers:

- What are the 2% wave run-up and mean overtopping discharges (mean and design/assessment approaches) on a rubble-mound breakwater, sloping dike/revetment, or vertical wall, and do they meet EurOtop tolerable limits (`coastal_impact.py overtopping`)?
- How sensitive is overtopping to the assumed structure crest elevation?
- What is the 2% beach run-up, total water level, and Sallenger storm-impact regime (swash, collision, overwash)?
- What are the combined return-period structure-toe design conditions ($H_{m0}$, $T_{m-1,0}$, direction, SWL), concurrent $H_s\text{–SWL}$ joint probability pairs, time-series TWL coastal flooding exceedance rates, and user-selected sea-level rise (SLR) impacts (`coastal_impact.py toe`, `twl`, `slr`)?

Does not answer:

- Return-period extreme wave heights — use [`design-waves`](design-waves.md) (feeds `coastal_impact.py overtopping`).
- Tidal planes and extreme still-water levels — use [`water-levels`](water-levels.md).
- Wave transmission, reflection, and diffraction around breakwaters inside SWAN — use [`coastal-structures`](coastal-structures.md).
- **Out of scope (not in SWAN):** process-based cross-shore storm / dune erosion and infragravity surf beat (**XBeach**, **SWASH**), mud-coast morphology and mangrove accretion (**Delft3D-FM**, **MIKE 21 MT**), harbour siltation and channel infill (**Delft3D-FM**, **TELEMAC/SISYPHE**, **MIKE 21 MT**), and detailed 3D overtopping or physical model scoping (**OpenFOAM** / **DualSPHysics** CFD or lab wave-flume/basin tests).
- [Longshore transport and shoreline change](coastal-impact.md) are covered separately.

## Inputs and outputs

CLI entry point: `scripts/coastal_impact.py` (see [cheatsheet.md](../cheatsheet.md) section 17):

1. `overtopping structures.yaml -o OUT`: structures YAML with `water_levels`, `datum`, and `structures` (`type`: `rubble_mound`, `slope`, `vertical`, or `beach`; geometry; `estimated` list; `limits`; `waves` pointing to `design.json` or explicit `hs`/`tp`/`dir`). Writes `overtopping.json` (with `standards_meta` citing EurOtop 2018, USACE EM 1110-2-1100, and Indonesian PUPR guidelines), `overtopping.md`, and `overtopping_<name>.png` / `runup_<name>.png`.
2. `toe DESIGN.json --point NAME [--water-levels WL.json] [--toe-depth D] -o OUT`: return-period $H_{m0}$, $T_{m-1,0}$, direction, SWL, and toe breaking check (`toe_design.json`/`.md`). Reads the files `design_waves.py nearshore` and `water-levels` write: $H_{m0}$ from `points`, $T_p$ (median) and direction (mean) from the SWAN storms at that point, SWL from the GEV of `still_water_level`. A tide-only water-level file has no return levels: give `--swl`. Values assumed rather than given are listed under the table.
3. `twl SERIES.csv --beach-slope B [--hs-depth H] [--dune-toe DT] [--crest C] [--slr ...] [--joint] -o OUT`: Stockdon TWL flooding hours/yr, events/yr, Sallenger regimes, optional Gaussian-copula $H_s\text{–SWL}$ (`--joint`), and SLR screening (`twl_screening.json`, `twl_timeseries.png`).
4. `slr --slr ... --hs H --tp T --swl Z [--structure-type ... --crest C] [--beach-slope B] [--hs-depth H] [--toe-depth D] [--wl-k K] -o OUT`: user-selected SLR offsets on toe $H_s$, EurOtop $q$, crest raise, and TWL (`slr_scenarios.json`/`.md`).

## Method

### 1. Structure run-up and overtopping (`src/swanagent/overtopping.py`)

Follows EurOtop (2018) [@eurotop2018] with $L_{m-1,0} = g T_{m-1,0}^2 / (2\pi)$, $\xi_{m-1,0} = \tan\alpha / \sqrt{H_{m0}/L_{m-1,0}}$, and $T_{m-1,0} = T_p / 1.1$ (`TP_OVER_TM10`). Waves from the nearest design point (`design_waves` takes median $T_p$ and direction of the top 5 SWAN storm peaks) are carried to the toe depth $h_{\text{toe}} = \text{SWL} - z_{\text{toe}}$ by `_toe_hm0`:

- `toe_method: swan` or `at_toe: true`: the $H_s$ given is SWAN output at the toe and is used as is (SWAN's breaking already limits it).
- Otherwise (default, `toe_method: goda`): Goda (2000, ch. 3, eqs. 3.30–3.34) [@goda2000random] in `goda_hm0_toe`. $H_s$ is de-shoaled from the design-point depth to $H'_0$, shoaled linearly to the toe ($K_s H'_0$), and for $h/L_0 < 0.2$ limited by the surf-zone formula $H_{1/3} = \min(\beta_0 H'_0 + \beta_1 h,\ \beta_{\max} H'_0,\ K_s H'_0)$ with $\beta_0 = 0.028 (H'_0/L_0)^{-0.38} e^{20 m^{1.5}}$, $\beta_1 = 0.52 e^{4.2 m}$, $\beta_{\max} = \max(0.92,\ 0.32 (H'_0/L_0)^{-0.29} e^{2.4 m})$, foreshore slope $m$ = `foreshore_slope` (default 0.02, listed in `estimated`). When the design point has no depth, or is not deeper than the toe, $H_s$ is taken as given at the toe and only the surf-zone limit is applied (`waves.depth` is then listed in `estimated`).
- `--legacy` / `legacy=True`: the old linear shoaling with a $0.55\,h_{\text{toe}}$ cap, $1.8 H_{m0}$ vertical run-up and eq. 7.1-only vertical discharge, kept for side-by-side comparison.

| Type | Run-up $R_{u2\%}/H_{m0}$ | Mean overtopping $q/\sqrt{g H_{m0}^3}$ (mean / design) | EurOtop eq. |
|---|---|---|---|
| `slope` | $1.65\,\gamma_b\gamma_f\gamma_\beta\xi$ (design $1.75$), max $1.0\,\gamma_{f,\text{surg}}\gamma_\beta(4 - 1.5/\sqrt{\gamma_b\xi})$ (design $1.07$) | $\frac{0.023}{\sqrt{\tan\alpha}}\gamma_b\xi\exp\!\left[-\left(\frac{2.7 R_c}{\xi H_{m0}\gamma_b\gamma_f\gamma_\beta\gamma_v}\right)^{1.3}\right]$, max $0.09\exp\!\left[-\left(\frac{1.5 R_c}{H_{m0}\gamma_f\gamma_\beta\gamma^*}\right)^{1.3}\right]$ (design 0.026/2.5 and 0.1035/1.35) | 5.1–5.2, 5.4–5.5, 5.10–5.13 |
| `rubble_mound` | same as `slope` | $0.09\exp\!\left[-\left(\frac{1.5 R_c}{H_{m0}\gamma_f\gamma_\beta}\right)^{1.3}\right] C_r$ (design 0.1035/1.35), $C_r = \min(1,\,3.06\,e^{-1.5 G_c/H_{m0}})$ | 6.5, 6.8 |
| `vertical` | none (EurOtop ch. 7 gives no $R_{u2\%}$ for vertical walls; shown as `-`) | Ch. 7 decision chart (fig. 7.2), `q_vertical_eurotop`: no influencing foreshore $0.047\exp[-(2.35 R_c/H_{m0})^{1.3}]$ (design $0.054$ / $2.12$), battered walls eq. 5.18–5.19; influencing foreshore, impulsiveness $h^2/(H_{m0} L_{m-1,0}) \le 0.23$ (composite: $(d/H_{m0})(h/L_{m-1,0}) \le 0.65$ when mound depth $d < 0.6\,h$); non-impulsive $0.05\exp(-2.78 R_c/H_{m0})$ (design $0.062$ / $2.61$); impulsive $0.011\sqrt{H_{m0}/(h s_{m-1,0})}\exp(-2.2 R_c/H_{m0})$ for $R_c/H_{m0} < 1.35$ and $0.0014\sqrt{H_{m0}/(h s_{m-1,0})}(R_c/H_{m0})^{-3}$ above (design $0.0155$ / $0.0020$); composite impulsive $\times 1.3\sqrt{d/h}$; battered impulsive $\times 1.3$ (10:1) to $\times 1.9$ (5:1), held at 1.9 for flatter batters; oblique waves $\gamma_\beta = \max(0.72,\ 1 - 0.0062|\beta|)$ (non-impulsive) and $k_\beta$ (impulsive) | 7.1–7.20 |

Obliquity: $\gamma_\beta = 1 - 0.0063|\beta|$ for rubble mounds (eq. 6.9), $1 - 0.0033|\beta|$ for overtopping of slopes (eq. 5.29) and $1 - 0.0022|\beta|$ for run-up on slopes (eq. 5.28; `gamma_beta(beta, "slope_runup")`, row key `gamma_beta_runup`), $|\beta|$ capped at 80° (0 if $|\beta| \ge 90°$). Surging roughness: $\gamma_{f,\text{surg}} = \min(1, \gamma_f + (\xi - 1.8)(1 - \gamma_f)/8.2)$ for $\xi > 1.8$. **Departures:** the rubble-mound run-up uses the eq. 6.9 obliquity factor, which the manual gives for overtopping, and not the extra limits of eqs. 6.1–6.2 (3.0 $H_{m0}$ impermeable, 2.0 $H_{m0}$ permeable core); vertical walls report no run-up. `required_crest` solves by bisection for the lowest crest level at which the design discharge meets each tolerable limit (`required_crest_m` in `checks`). `crest_sensitivity` evaluates design $q$ across $\pm 1.5$ m (13 points) at the largest return period and highest water level. Tolerable limits (`LIMITS`, `people_limit`, `cars_limit`) follow EurOtop Tables 3.1–3.3.

### 2. Beach run-up (Stockdon 2006 / Sallenger 2000)

For `type: beach`, `stockdon` de-shoals $H_s$ normally to deep water ($H_0$) and computes [@stockdon2006empirical]:
$$R_2 = 1.1\left(0.35\,\beta_f\sqrt{H_0 L_0} + \frac{\sqrt{H_0 L_0\,(0.563\,\beta_f^2 + 0.004)}}{2}\right), \qquad R_2 = 0.043\sqrt{H_0 L_0}\ \text{ if }\xi_0 < 0.3$$
Total water level $\text{TWL} = \text{SWL} + R_2$ is classified into `swash`, `collision` ($\text{TWL} > z_{\text{toe}}$), or `overwash` ($\text{TWL} > z_{\text{crest}}$) [@sallenger2000storm] (inundation is not separated). `twl` and `slr` do the same with `--hs-depth` (for `slr`, the depth at the baseline level plus each SLR offset); without it Hs is taken as deep-water and listed in `defaulted_inputs`.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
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

The structure and beach calculations use [design waves](design-waves.md), [still-water levels](water-levels.md), and local geometry.

## SWAN quirks and workarounds

Check whether the design wave is already at the structure toe before selecting the toe transformation in the Method section.

## Checks and validation

Checked offline in `tests/test_coastal_impact.py` and `tests/test_onshore.py` (toe design, joint Hs–SWL, TWL screening, SLR scenarios and the corresponding CLI commands):

- Hand-checked EurOtop 2018 rubble-mound, smooth-slope, vertical-wall, run-up, obliquity, and `people_limit` formulas, Stockdon 2006 (reflective and dissipative branches), and end-to-end `coastal_impact.py overtopping` CLI on `examples/pelabuhanratu_structures.yaml`.
- EurOtop ch. 7 vertical walls in every regime (no foreshore, non-impulsive, impulsive low/high freeboard, composite, battered, oblique, design ≥ mean), Goda (2000) breaker height and surf-zone toe waves, depth limiting without a deeper design point, the batter factor held at 5:1, `required_crest` meeting the limit, and the `--legacy` path.

No verification against physical-model overtopping tests has been run yet.

## Limitations and open issues

- **Guessed inputs:** structure crest/toe/slope/armour geometry and beach foreshore/dune levels are guesses unless surveyed. Outputs list them under `guessed` / `estimated`.
- **EurOtop and Goda gaps:** Goda toe waves assume straight parallel contours, normal incidence, linear shoaling, and $H_{1/3} \approx H_{m0}$ (foreshore slope guessed unless surveyed). Ch. 7 (eqs. 7.1–7.20) and eqs. 5.18–5.19 match the 2018 text; code-own choices are linear $k_\beta$ interpolation between 15°/30°/60°, flagging `k_beta extrapolated` outside $1.35 \le R_c/H_{m0} \le 4$, and eq. 7.6 for design at $\beta \ge 60°$. No real site has a vertical wall yet; EurOtop $q$ scatters by a factor 2–3.
- **Not implemented:** armour-unit stability (Hudson / Van der Meer) and Sallenger inundation separation.

## Lessons from sites

- **Report crest sensitivity whenever breakwater crest height is guessed:** small crest changes shift EurOtop overtopping across tolerable-limit thresholds; see [sites/pelabuhanratu.md](sites/pelabuhanratu.md#coastal-impact).

## Decisions

- `2026-12-22 (Claude)`: `twl` and `slr` convert Hs to deep water like `overtopping` (`--hs-depth`); `slr` beach run-up no longer uses the breaking-limited height at the structure toe (too low); the `twl` figure uses the dissipative formula of the table on flat beaches.
- `2026-12-22 (Claude)`: design run-up maximum 1.07 (eq. 5.5; the code kept the mean 1.0, up to 6.5% low when the maximum governs) and run-up obliquity 0.0022 on smooth slopes (eq. 5.28; the code used the overtopping factor 0.0033, 5.5% low at 45°), both read in the 2018 full text. Overtopping discharges and crest levels do not change; recompute `ru2_design`, and `ru2` of oblique smooth slopes.
- `2026-12-22 (Claude)`: `toe` reads the real `design.json` / `water_levels.json` layout (it only read a layout no command writes, and stopped with `KeyError: 'periods'`); water levels without return levels stop it instead of giving SWL +0.00 m.
- `2026-12-15 (Claude, PR 80)`: `onshore` toe caps use `goda_hm0_toe` (Hs at the toe, slope default disclosed), not a silent 0.55 h; `joint_hs_swl` reads its time step from the time stamps.
- `2026-12-12 (Claude)`: checked `overtopping.py` against the EurOtop 2018 full text supplied by Faris: eqs. 7.1–7.20 and 5.18–5.19 match (composite $1.3\sqrt{d/h}$ with 0.0014/0.011, design +1σ 0.0020/0.0155; $k_\beta$ 0.375/−0.46/−0.267 and 0.0454/−0.96/−0.495, capped at 1; eq. 7.20 design uses $k_{15}$ at 30°). The `eq` field now flags $k_\beta$ outside $1.35 \le R_c/H_{m0} \le 4$.
- `2026-12-12 (Antigravity, PR 48)`: replaced the $0.55\,h_{\text{toe}}$ toe cap with Goda (2000) eqs. 3.30–3.34 (`goda_hm0_toe` default unless `toe_method="swan"` / `at_toe=True`), replaced the $1.8 H_{m0}$ vertical run-up proxy (`ru2 = None`) and eq. 7.1-only vertical overtopping with EurOtop (2018) Ch. 7 (`q_vertical_eurotop`, eqs. 7.1–7.20 + eqs. 5.18–5.19), and added `required_crest` bisection; legacy heuristics kept behind `legacy=True` / `--legacy`.
- `2026-12-12 (Claude, review of PR 48)`: Goda's surf-zone limit now also applies when the design point has no depth or is shallower than the toe (it used to pass the wave through unlimited); the eq. 7.11 batter factor is held at 1.9 beyond 5:1 instead of extrapolated.
- 2026-12-12 (Claude): `standards_meta` now also lists `defaulted_inputs` (overtopping: `foreshore_slope = 0.02 (code default)`, `waves.depth` missing so Hs is taken at the toe, code-default `gamma_f`; longshore: sediment and profile inputs left to `SD.GUESS`) and `extrapolated` (EurOtop equations flagged as extrapolated or held at a range limit); `overtopping.md` prints both. EurOtop (2018) has no table numbered 3.4: tolerable limits cite Tables 3.1–3.3 (checked against the full text).
- `2026-12-15 (Antigravity, PR 77)`: figure functions `plot_crest_design` (required crest level vs return period per tolerable limit) and `plot_twl_timeseries` (Stockdon 2006 total water level vs dune toe and crest, hours of exceedance, guessed inputs flagged). Gallery: `figures.md`.

## References

- [@eurotop2018]
- [@goda2000random]
- [@sallenger2000storm]
- [@stockdon2006empirical]
