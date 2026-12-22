---
workflow: design-waves
title: Design waves (return periods)
skills: [swan-design-waves]
modules: [src/swanagent/extremes.py, src/swanagent/transfer.py, src/swanagent/metocean.py]
scripts: [scripts/design_waves.py]
tests: [tests/test_extremes.py, tests/test_metocean.py, tests/test_design_waves_guards.py]
related: [water-levels, swan-runs, forcing]
verified: 2026-12-22 contours follow the storm return levels
---

# Design waves (return periods)

This workflow estimates extreme significant wave heights ($H_s$) for engineering return periods (1, 2, 5, 10, 25, 50, 100 years) offshore from a multi-decade ERA5 record and carries them to nearshore output points by running SWAN on a selected storm subset and fitting a per-point transfer model (`swanagent.extremes`, `swanagent.transfer`, `swanagent.metocean`, `scripts/design_waves.py`). It also computes joint $H_s\text{–}T_p$ environmental contours (IFORM and ISORM), wind statistics and extremes ($U_{10}$ 1-h / 10-min / 3-s gust), directional-sector and seasonal extremes with omni-directional consistency checks, standard wave-climate summary tables ($H_s\text{–Dir}$, $H_s\text{–}T_p$, monthly percentiles), and EVA goodness-of-fit diagnostics (KS, Anderson–Darling, threshold stability, declustering sensitivity). Do not use this workflow for non-stationary climate-change projections or when a point is strongly depth-limited without paired water-level runs.

## Scope

**Questions this workflow answers:**
- What are the 1-, 10-, 50-, and 100-year offshore $H_s$ values and 90% confidence intervals from a long ERA5 record, and how well do GEV/GPD fit (KS, AD, threshold stability, declustering sensitivity)?
- What are the joint $H_s\text{–}T_p$ environmental contours (IFORM and ISORM) and design sea states per return period?
- What are the directional-sector and seasonal extremes (and are they consistent with the omni-directional fit), wind ($U_{10}$) return levels with gust scaling, and standard wave-climate summary tables?
- What are the nearshore return-period $H_s$ values at coastal or port-entrance points without running SWAN for 40+ years?
- How sensitive are nearshore design $H_s$ values to storm water level (via paired MSL vs tide+surge runs)?

**Questions it does not answer:**
- Tide harmonic fitting, GTSM surge/MSL fetching, and extreme still-water-level methodology: see [water-levels.md](water-levels.md).
- Running individual SWAN storms or configuring nests/physics: see [swan-runs.md](swan-runs.md).
- Structure overtopping, run-up, or littoral drift from design waves: see [coastal-impact.md](coastal-impact.md).
- Wave setup inside design storms, tropical cyclone synthetic tracks, or non-stationary CMIP6 climate trends (not implemented).

## Inputs and outputs

See [docs/cheatsheet.md](../cheatsheet.md) for full CLI commands and [request-schema.md](../../.agents/skills/swan-wave-model/references/request-schema.md) for the storm template YAML.

**Three-stage CLI (`scripts/design_waves.py`):**
1. `offshore RECORD_DIR --lon LON --lat LAT --template TMPL.yaml -o RUNS_DIR` (optional `--bbox`, `--gmrt`, `--rate`, `--gap`, `--n-top`, `--n-dir`, `--n-mid`, `--n-bins`, `--dir-bins`, `--boot`):
   - **Outputs:** `storm_catalogue.csv`, one `<storm>.yaml` per selected storm, `requests.txt`, `fetch.sh` (its GMRT line is commented out when the template's depth grid already exists, so BATNAS or survey depths are never overwritten), `report.sh`, plus `results/offshore_return_levels.png`, `results/offshore.txt`, and `results/offshore.json` (includes `dir_bins`, `stability`, and `standards_meta` citing `[@iso19901_1_2015]`, `[@dnvrpc205_2017]`, `[@bs6349_1_1_2013]`, `[@usace2002cem]`).
2. *(Optional)* `water-levels RUNS_DIR --lon LON --lat LAT [--gtsm DIR] [--tide-nc FILE...] [--keep-swan-level] [--half-window 3]` — attaches storm water levels and writes `wl/<storm>.csv`, `results/water_levels.md`, `results/water_levels.json`, `results/still_water_level_return_levels.png` (method in [water-levels.md](water-levels.md)).
3. `nearshore RUNS_DIR -o OUT_DIR [--rate 3.0] [--boot 1000] [--msl-runs OLD_RUNS] [--baseline OLD_DESIGN.json]`:
   - **Outputs:** `design_hs.md`, `design_hs.csv` (rows for $T \in \{1, 10, 50, 100\}$ yr), `design.json` (all `PERIODS`, transfer fits, `fixed_level` scenarios, `storm_peaks_swan`, `coverage` and `warnings` (see step 6 below), and `standards_meta` citing `[@iso19901_1_2015]`, `[@dnvrpc205_2017]`, `[@bs6349_1_1_2013]`, `[@pupr_se11_2021]`), `return_levels_<point>.png`, `transfer_fit.png`, and (with `--msl-runs`) `water_level_response.png`.
4. `metocean RECORD_DIR --lon LON --lat LAT -o OUT_DIR [--site NAME] [--periods 1,10,50,100] [--contour-method both|iform|isorm] [--dt-hours 3.0] [--sectors 8] [--gust-10min 1.06] [--gust-3s 1.35] [--boot 500] [--no-plot] [--style THEME]`:
   - **Outputs:** `metocean.json` (with `standards_meta`), `metocean.md`, CSV tables (`hs_dir_table.csv`, `hs_tp_table.csv`, `monthly_hs.csv`, `monthly_u10.csv`, `u10_dir_table.csv`), and figures (`wave_rose.png`, `wind_rose.png`, `scatter_hs_tp.png`, `env_contours_iform.png`, `env_contours_isorm.png`, `monthly_hs_box.png`).

**Standalone Python API:** `swanagent.extremes.analyse(time, hs, periods=...)` returns `{"gev", "gpd", "annual_max_years", "annual_max_index", "peak_index", "stability"}`; `swanagent.metocean` provides `fit_joint_hs_tp`, `environmental_contours`, `wind_statistics`, `directional_extremes`, `seasonal_extremes`, `hs_dir_table`, `hs_tp_table`, `monthly_statistics`, `goodness_of_fit`, `declustering_sensitivity`, and `eva_diagnostics`.

## Method

### Offshore extreme-value analysis (`src/swanagent/extremes.py`)

Both GEV and GPD are fitted so results can be cross-checked; agreement within bootstrap intervals indicates the estimate is not an artefact of the distribution choice [@goda2010random]. Return period $T$ is defined in both methods as the **mean time between exceedances**.

1. **Record selection (`load_record`):** Nearest ERA5 grid cell with $> 90\%$ finite hourly $H_s$ coverage from 1979 onwards [@hersbach2020era5]. Record length in years is $N_{\text{valid}} \Delta t / 8766$.
2. **Annual maxima + GEV [@coles2001extreme, ch. 3]:**
   - Extract the maximum of each year with $\ge 80\%$ coverage (`min_coverage=0.8`); `season_start_month` shifts the year boundary to avoid splitting a monsoon/winter season.
   - Start from L-moments / probability-weighted moments [@hosking1985estimation]: $c = 2/(3 + t_3) - \ln 2/\ln 3$, $k = 7.8590 c + 2.9554 c^2$, $\xi = -k$.
   - Fit $(\xi, \mu, \ln\sigma)$ by Nelder–Mead MLE with $\xi$ bounded to $[-\text{XI\_MAX}, +\text{XI\_MAX}] = [-0.5, 0.5]$ (initial $\xi$ clipped to $[-0.45, 0.45]$); fall back to clipped L-moments if MLE fails. *Departure from [@coles2001extreme]:* the $\pm 0.5$ shape bound is a numerical guard against unphysical tails on short records; `method="lmom"` does not clip $\xi$.
   - Return level using $F = e^{-1/T}$ (so $T = 1\text{ yr}$ is defined and matches the POT convention; differs from $F = 1 - 1/T$ by $< 1\%$ for $T \ge 10\text{ yr}$):
     $$x_T = \mu + \frac{\sigma}{\xi}\left[(-\ln F)^{-\xi} - 1\right] \quad (\xi \ne 0), \qquad x_T = \mu - \sigma\ln(-\ln F) \quad (\xi \to 0)$$
3. **Peaks over threshold + GPD [@coles2001extreme, ch. 4; @davison1990models]:**
   - Decluster exceedances above a base threshold (90th percentile): peaks separated by less than `min_gap_h` (48 h) below threshold belong to one storm (`storm_peaks`).
   - Set threshold $u$ halfway between the $n$-th and $(n+1)$-th largest peak, where $n = \mathrm{round}(\text{rate} \times \text{years})$ (default `rate = 3.0` storms/yr). `threshold_stability` evaluates $\xi$ and $x_T$ across rates $1.5\text{–}8$ storms/yr.
   - Fit $(\xi, \ln\sigma)$ of excesses $y = x - u$ by Nelder–Mead MLE from L-moment start, bounded to $[-0.5, 0.5]$.
   - Return level with Poisson rate $\lambda = n/\text{years}$:
     $$x_T = u + \frac{\sigma}{\xi}\left[(\lambda T)^{\xi} - 1\right] \quad (\xi \ne 0), \qquad x_T = u + \sigma\ln(\lambda T) \quad (\xi \to 0)$$
4. **Uncertainty and plotting:** Nonparametric bootstrap (`n_boot = 1000`, `conf = 0.90`); POT resamples storm count from $\max(5, \text{Poisson}(n))$. Plotting positions use [@gringorten1963plotting]: $p_i = (i - 0.44)/(n + 0.12)$ with $T = 1/(p_i n/\text{years})$ (POT) or $T = -1/\ln(1 - p_i)$ (GEV).

### Offshore-to-nearshore storm-event transfer (`src/swanagent/transfer.py`)

This is a simplified hybrid downscaling approach inspired by [@camus2011hybrid], replacing maximum-dissimilarity selection and RBF interpolation with storm-size/direction-bin selection and log-linear regression.

1. **Catalogue and storm selection (`select_storms`):** List all independent storms above the 90th percentile with ERA5 peak $H_s$, $T_p$, direction $\theta$, and wind. Select the `n_top` (30) largest storms, up to `n_dir` (8) additional storms so each of `n_bins` (5) equal-count direction bins (`direction_bins`, unwrapped at the largest empty arc so sectors across north stay contiguous; overridable with `--dir-bins`) has $\ge 2$ storms, plus `n_mid` (4) moderate storms near the median spread over direction.
2. **SWAN storm runs:** Each selected storm runs from 36 h before to 12 h after the offshore peak with hourly ERA5 wind and boundary waves (and optional hourly water level). For points on multiple nests, the finest grid wins (`_peaks_from_outcome`).
3. **Transfer fit (`fit_transfer`):** Ordinary least squares in log space per output point:
   $$\ln H_{s,\text{near}} = a + b\ln H_{s,\text{off}} + c\ln T_p + d\cos\theta + e\sin\theta \;[+\,f\,\eta]$$
   Drops terms if $n < 3 \times (\text{len(terms)} + 2 + \mathbf{1}_{\eta})$ (falling back to `("hs", "dir")` for $n \ge 12$, else `("hs",)`). Leave-one-out residual standard deviation $\sigma$ is computed via the hat matrix $H$: $\text{LOO}_i = r_i / \max(1 - H_{ii}, 10^{-6})$.
4. **Paired water-level response (`level_response`, `--msl-runs`):** Fits the base transfer to MSL runs and measures the water-level sensitivity on paired storms (same storms run at MSL and with water level $\eta$) by regression through the origin:
   $$\frac{H_{s,\text{with}}}{H_{s,\text{msl}}} = \exp(k\,\eta), \qquad k = \frac{\sum \eta_i \ln(H_{s,\text{with},i}/H_{s,\text{msl},i})}{\sum \eta_i^2}$$
   Preferred over an unpaired regression term $f\,\eta$, which can confound water level with storm differences (see [water-levels.md](water-levels.md)).
5. **Nearshore extremes with transfer scatter (`nearshore_extremes`):** Smooth regression predictions bias extremes low. Every catalogue storm therefore receives multiplicative scatter $\exp(\mathcal{N}(0, \sigma))$. Central GEV/GPD values are fitted to `n_rep = 50` pooled noisy replicates; 90% intervals come from `n_boot = 1000` resamples (whole years for GEV, Poisson storm counts for GPD) with fresh noise each time, centred on the pooled central estimate to avoid single-record bounded-tail bias.
6. **Coverage check (`check_transfer`):** per point, the storms with the largest predictions (the larger of 10 and 5% of the catalogue) set the design values. The check warns when 20% or more of them are more than 20 deg from every SWAN storm's direction or have a peak period more than 10% outside the SWAN range, when a prediction exceeds 1.5x the largest SWAN storm peak, or when a storm's nearshore/offshore ratio exceeds 1.5x the largest SWAN ratio. A 100-year value above 1.5x the offshore 100-year Hs or 2x the largest SWAN peak is marked IMPLAUSIBLE. Warnings print, head `design_hs.md`, and go to `design.json` and `standards_meta.extrapolated`.

### Metocean core analytics (`src/swanagent/metocean.py`)

1. **Joint $H_s\text{–}T_p$ model & environmental contours (`fit_joint_hs_tp`, `environmental_contours`):** Follows [@dnvrpc205_2017, sec. 3.6.3 & 3.7.2]. The $H_s$ marginal keeps the observed sea states up to their 90th percentile (`HS_BODY_Q`) and follows the storm GPD above its threshold: $P(H_s > x) = \lambda(x) / n_{\text{yr}}$, with $\lambda(x)$ the storms per year above $x$ and $n_{\text{yr}} = 8766/\Delta t$ sea states per year; a monotone cubic in $\ln p$ joins them. The top of the $T$-year IFORM contour is then the $T$-year GPD level. This join is a project choice, not DNV's. Without `storms` one Weibull is used and disclosed. Adds a conditional lognormal $T_p \mid H_s$ with smooth $\mu(\ln(1+H_s))$ and $\sigma(H_s) \in [0.04, 0.35]$ across quantile bins. **IFORM** uses $\beta = \Phi^{-1}(1 - p)$, **ISORM** $\beta = \sqrt{\chi^2_{2,\text{ppf}}(1 - p)}$, for sea-state duration $\Delta t$ (default 3 h). Extracts design sea states (max $H_s$, steepest, longest $T_p$, and $T_p$ band at $0.9 H_{s,\max}$). `contour_check` tables each contour top against GEV and GPD and warns when it is over 5% below the higher.
2. **Wind statistics & extremes (`wind_statistics`):** Converts $(u_{10}, v_{10})$ to speed and nautical coming-from direction, fits a 2-parameter Weibull marginal, builds a 16-sector wind rose and monthly table, and runs GEV/GPD return levels for 1-h mean (ERA5 native) plus 10-min mean and 3-s gust scaled by configurable defaults (`DEFAULT_GUST_10MIN = 1.06`, `DEFAULT_GUST_3S = 1.35`, disclosed in `standards_meta.defaulted_inputs`).
3. **Directional & seasonal extremes (`directional_extremes`, `seasonal_extremes`):** Fits POT/GPD with bootstrap intervals per direction sector (default 8) and per meteorological season (`DJF`, `MAM`, `JJA`, `SON`, or custom months), marking sparse subsets (`< min_storms = 15`) as `insufficient_data`. Checks omni-directional consistency via both $\max_k x_{k,T}/x_{\text{omni},T}$ and the independent-subset combined annual non-exceedance product $\prod_k F_k(x_{\text{omni},T})$.
4. **Wave climate summary tables (`hs_dir_table`, `hs_tp_table`, `monthly_statistics`):** Produces standard percentage occurrence tables ($H_s\text{–Dir}$, $H_s\text{–}T_p$) summing to 100% with marginals and per-sector/monthly statistics (`mean`, `std`, `P10`, `P50`, `P90`, `P95`, `P99`, `max`), exported to CSV and Markdown.
5. **EVA diagnostics (`goodness_of_fit`, `declustering_sensitivity`, `eva_diagnostics`):** Computes Kolmogorov–Smirnov ($D_n$) and tail-weighted Anderson–Darling ($A^2$) statistics with parametric bootstrap $p$-values for both GEV and GPD fits, alongside threshold stability across `rates` and declustering sensitivity across `min_gap_h` (24–96 h).

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| GEV/GPD MLE shape bound $\lvert\xi\rvert_{\max}$ | 0.5 | `swanagent.extremes.XI_MAX` | this project | heuristic |
| Minimum annual coverage fraction | 0.8 | - | this project | heuristic |
| Storm declustering gap (h) | 48.0 | - | this project | heuristic |
| POT target exceedance rate (storms/yr) | 3.0 | - | this project | heuristic |
| POT base percentile threshold | 90 | - | this project | heuristic |
| Bootstrap resamples (`n_boot`) | 1000 | - | this project | heuristic |
| Confidence interval level (`conf`) | 0.90 | - | this project | heuristic |
| Largest storms selected (`n_top`) | 30 | - | this project | heuristic |
| Extra direction-bin storms (`n_dir`) | 8 | - | this project | heuristic |
| Moderate storms selected (`n_mid`) | 4 | - | this project | heuristic |
| Auto direction-bin count (`n_bins`) | 5 | - | this project | heuristic |
| Storm window before / after peak (h) | 36 / 12 | - | this project | heuristic |
| Noisy replicates for pooled nearshore fit (`n_rep`) | 50 | - | this project | heuristic |
| Storm water-level half-window (h) | 3 | - | this project | heuristic |
| ERA5 cell minimum finite data fraction | 0.9 | - | this project | heuristic |
| Gringorten plotting-position constants | 0.44 / 0.12 | - | `gringorten1963plotting` | published |
| Environmental contour sea-state duration $\Delta t$ (h) | 3.0 | - | `dnvrpc205_2017` | published |
| Wind 1-h to 10-min / 3-s gust factors | 1.06 / 1.35 | `swanagent.metocean.DEFAULT_GUST_10MIN`, `swanagent.metocean.DEFAULT_GUST_3S` | this project | heuristic |

## Data sources and access

- **Offshore long record:** ARCO-ERA5 hourly $H_s$, $T_p$, mean wave direction, and $U_{10}$/$V_{10}$ on Google Cloud (`gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3`, anonymous, 1979 onwards) via `python -m swanagent.fetch era5-record` [@hersbach2020era5]. See [forcing.md](forcing.md#data-sources-and-access) for throughput (~90–130 hours/s per process; 47 years took ~45 min with 6 processes, Dec 2026) and caching.
- **Tide and surge for storm water levels:** STOFS-2D-Global (`htp`) and GTSM reanalysis v3 on CDS; see [water-levels.md](water-levels.md#data-sources-and-access).

## SWAN quirks and workarounds

- **Stationary spin-up non-convergence on individual storms:** One design storm's stationary spin-up (`s2014082402`) reached only 52% converged points and skipped its nest. Always check `accuracy` in batch reports; `_load_sim` skips runs whose status is neither `PASS` nor `WARN`.
- **Batch execution and resumption:** `swanagent batch runs/requests.txt -o runs/out` skips already-finished storms on rerun; `--jobs 2` or `3` often outperforms a single run on all OpenMP threads. Optional GitHub Actions offload is documented in [docs/site-runs.md](../site-runs.md).

## Checks and validation

- **Unit tests:** `pytest tests/test_extremes.py tests/test_metocean.py` (offline, requires `scipy`) checks GEV/GPD parameter recovery and quantiles against `scipy.stats`, annual-maxima coverage, 48 h declustering, interval bracketing, transfer recovery, direction bins, storm selection, water-level response, contours (top equal to the GPD level, continuous marginal, warning), wind and gust scaling, directional/seasonal consistency, climate tables, goodness-of-fit and the `metocean` CLI.
- **Diagnostic outputs:** Every run checks GEV vs GPD agreement, threshold stability across 1.5–8 storms/yr (`offshore.json`), transfer $R^2$ and leave-one-out scatter (`transfer_fit.png`), and flags return periods $> 3\times$ record length as extrapolation.

## Limitations and open issues

- **Heuristic parameters:** All parameters marked `heuristic` in the table above (`XI_MAX = 0.5`, 80% coverage, 48 h gap, 3 storms/yr, 90th-percentile base, `n_top=30`, `n_dir=8`, `n_mid=4`, `n_bins=5`, 36 h / 12 h window, `n_rep=50`, ±3 h water-level window, 90% ERA5 cell coverage) are engineering defaults, not universal physical constants.
- **ERA5 offshore bias:** ERA5 is treated as truth offshore with no bias correction; published altimeter comparisons show ERA5 underestimates the highest sea states by a few to ~10%.
- **Log-linear transfer cannot cap depth-limited breaking:** The regression $\ln H_{s,\text{near}}$ has no saturation ceiling as offshore $H_s$ grows, and extrapolates linearly in log space beyond the largest simulated storm (`hs_range` is reported). Points in $< 10\text{ m}$ depth without paired water-level runs can be biased.
- **Unpaired water-level regression confounding:** Fitting `wl` directly in `fit_transfer` without `--msl-runs` can produce spurious water-level sensitivity (+9% per 0.5 m observed at Pelabuhan Ratu when paired runs showed $< 1.5\%$); always prefer `--msl-runs`.
- **Stationarity and unimplemented features:** Assumes a stationary climate over the record (1979 onwards). Does not compute wave setup inside design storms, ambient currents, synthetic tropical cyclone tracks, or CMIP6 climate scenarios. Joint contours assume a unimodal sea-state population (bimodal swell/wind-sea climates should also be checked per sector or spectral partition).
- **Design values inside harbours:** Transfer fits at entrance points should not be linearly scaled into sheltered basins because overtopping/transmission over breakwater crests grows faster than linearly with $H_s$; port-grid storm runs are needed for basin extremes.
- **Contours:** $T_p | H_s$ is lognormal, fitted to all sea states and extrapolated to the storms, so the long-$T_p$ side can reach periods never observed. ISORM contours are higher than the return levels by design. One Weibull missed the storms at Pelabuhan Ratu: 100-year top 3.74 m against 4.46 m (GPD) and 4.59 m (GEV). `dt_hours` must match the record's sea-state length.

## Lessons from sites

- **Storm sample must cover the directions that load each point:** at Sumba the first 23 of 37 storms had almost no south-easterly storms; sheltered points got 100-year Hs of 38.6 m (WANOKAKA), 18.2 m and 10.6 m with no warning. All 37 storms gave 5.3, 4.3 and 5.3 m. The picker ranks storms by offshore Hs, which come from the west; swells from the south with lower offshore Hs load the sheltered beaches. `check_transfer` now flags this.
- **Scatter-free transfer biases extremes low:** Without noisy pooled replicates, the largest simulated storm exceeded the scatter-free 100-year return level; adding leave-one-out log-normal scatter fixes this ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- **Bounded nearshore tails:** Sheltered or partially depth-limited port entrances can show strongly bounded GEV tails ($\xi \approx -0.25$), where single-record bootstrap fits bias $\xi$ too negative; centring the bootstrap spread on the 50-replicate pooled fit prevents shifted intervals ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- **Paired runs for water-level sensitivity:** Unpaired regression gave a spurious water-level response; paired MSL vs tide runs showed the true effect was negligible at ~11 m depth ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- **Do not mix ERA5 offshore cells across workflows:** The extremes workflow and the wave-energy workflow may intentionally pick different offshore ERA5 cells; keep their cell coordinates separate when assembling a site report ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).
- **Major tropical-cyclone storms dominate the tail:** The largest offshore storm in a multi-decade record can correspond to a named cyclone period (e.g. Cempaka/Dahlia in Nov 2017 at Pelabuhan Ratu); verify whether the ERA5 grid resolves the cyclone core ([sites/pelabuhanratu.md](sites/pelabuhanratu.md)).

## Decisions

- **2026-12-22 (Claude):** contours follow the storm GPD; earlier ones are too low. A GPD on the top 1% of all sea states was dropped: up to 60% too high on synthetic records.
- **2026-12-17 (Claude, Sumba bugs):** `transfer.check_transfer` coverage and plausibility warnings in `nearshore`; `offshore` no longer writes a GMRT download over an existing depth grid; all CLIs call `swanagent.console.safe_console()` so a cp1252 console cannot crash them (`metocean` ended with `UnicodeEncodeError` on an arrow).

- **2026-12-15 (Claude, review of PR 79):** DNV-RP-C205 Sec. 2 (wind) and 3.6 checked against the full text; the unchecked ISO 19901-1 wind clause dropped (paywalled). Contours disclose that the conditional Tp moments use our fitted forms, not DNV's; wind discloses that ERA5 hourly instantaneous winds are taken as 1-h means.
- **2026-12-11 (Claude):** Replaced hard-coded Pelabuhan Ratu direction bins `(150, 195, 215, 235, 255, 300)°` in `transfer.select_storms` with site-adaptive equal-count `direction_bins` (unwrapped at the largest empty arc); `--dir-bins` retains manual override.
- **2026-12-09 (Claude):** Added paired-run water-level response (`transfer.level_response`, `--msl-runs`) after unpaired regression produced a spurious +9% per 0.5 m water-level term at Pelabuhan Ratu.
- **2026-12 (Project):** Unified GEV and POT/GPD on the mean-time-between-exceedances return-period convention ($F = e^{-1/T}$ for GEV) so 1-year levels are defined and both methods are directly comparable.
- 2026-12-12 (Claude): offshore, nearshore and water-level `standards_meta` blocks list `extrapolated` items from the extreme-value notes (`swanagent.standards.ev_flags`).
- `2026-12-15 (Antigravity, PR 77)`: figure functions in `swanagent.extremes`: `plot_wave_rose`, `plot_wind_rose`, `plot_scatter_hs_tp`, `plot_env_contours`, `plot_monthly_box` and `plot_design_spectrum`. Gallery in `docs/kb/figures.md`.

## References

- [@bs6349_1_1_2013]
- [@camus2011hybrid]
- [@coles2001extreme]
- [@davison1990models]
- [@dnvrpc205_2017]
- [@goda2010random]
- [@gringorten1963plotting]
- [@hersbach2020era5]
- [@hosking1985estimation]
- [@iso19901_1_2015]
- [@pupr_se11_2021]
- [@usace2002cem]
