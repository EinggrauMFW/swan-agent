---
title: "Pelabuhan Ratu, West Java: Metocean, Wave Climate, Design Conditions and Coastal Impact Report"
subtitle: "Formal site report example prepared with swan-agent (model results, not yet checked against local measurements)"
site: "Pelabuhan Ratu Bay & PPN Palabuhanratu Fishing Port (105.8-106.9E, 7.7-6.8S)"
date: "12 December 2026"
status: "Draft model study — pending independent engineering review"
revision: "2.1"
prepared_by: "swan-agent"
reviewed_by: "Not reviewed"
---

| Field | Value |
|---|---|
| Site / Asset | Pelabuhan Ratu Bay, PPN Palabuhanratu Fishing Port (`106.5400E, 6.9885S`), Cimaja, Cisolok [S10] |
| Vertical Datum | Mean Sea Level (GTSM MSL 1986–2005 for water levels; GMRT/KKP MSL for depths) |
| Local Measurements | None — no in-situ wave buoy or tide gauge record used; offshore IMOS satellite altimetry only |
| IEC 62600-101 Class | Class 1 (Reconnaissance) for wave energy screening |
| Status / Revision | Draft model study, Rev 2.1 — pending review by a qualified coastal/metocean engineer |

> **Demonstration only, not for design.** This is a worked example of what `swan-agent` produces
> from open global data. It has not been calibrated against local measurements or reviewed by an
> engineer, and several inputs (grain size, beach slopes, breakwater geometry) are guesses marked
> **GUESSED**. Do not use these numbers for design, construction, navigation or safety decisions.

## 1. Executive Summary

This report synthesizes SWAN 41.51 wave transformation, extreme value analysis, water-level
modelling, wave energy resource characterization, and coastal impact screening for Pelabuhan
Ratu Bay and the PPN Palabuhanratu fishing port on the south coast of West Java [S1, S10].
Offshore 100-year significant wave height reaches 4.79 m (GEV; 90% CI 4.16–5.44 m) from
47 years of ERA5 data [S3], attenuating to 1.99 m (GEV; 90% CI 1.84–2.20 m) at the
corrected fishing-port entrance (`PRATU_PORT`, ~11 m depth) with tide and surge included [S4].
Offshore wave power averages 19.0 kW/m (167 MWh/m/yr), driven 77% by south swell [S12],
while potential longshore sediment drift converges directly at the PPN fishing port corner
[S14]. Because no local wave buoy, tide gauge, sediment samples, or as-built breakwater
drawings were available, local calibration, currents, wave setup, harbour resonance, device
AEP, and cross-shore storm erosion are **Not assessed**, and breakwater/beach geometry inputs
are **GUESSED** [S8, S10, S14, S15].

| Quantity | Value | Source |
|---|---|---|
| Offshore Hs, 100-yr (ERA5 cell 7.75S 106.25E, 1979–2025) | 4.79 m GEV (90%: 4.16–5.44) / 4.69 m GPD | [S3] |
| Port entrance Hs (`PRATU_PORT`, 200 m off PPN Palabuhanratu, ~11 m), 10-yr | 1.75 m GEV / 1.83 m GPD | [S4, S10] |
| Port entrance Hs (`PRATU_PORT`), 100-yr | 1.99 m GEV (1.84–2.20) / 2.13 m GPD (1.98–2.31) | [S4] |
| Largest port Hs among 37 SWAN storm runs | 1.92 m (storm of 30 Nov 2017; offshore 5.30 m) | [S5] |
| Tide & surge effect on 100-yr Hs (all 9 points) | Below 1% (rounds to 0% in summary table) | [S4] |
| Extreme still water level at port, 100-yr | +1.07 m (GEV 90%: +1.05 to +1.09) above MSL 1986–2005 | [S6] |
| Tidal planes (same datum) | HAT +0.99, MHWS +0.62, MSL 2024 +0.14, LAT -0.56 m | [S6] |
| Largest daily surge, GTSM 1979–2024 | 0.16 m (15.5 cm, 2007) | [S7] |
| Model skill, offshore altimetry (274 pts, Jan–Mar 2024) | Bias +0.03 m, RMSE 0.24 m, SI 0.14, r 0.91 | [S2] |
| Real 2D-spectra forcing check (Nov–Dec 2017 storm) | Boundary Hs −2.74% (−0.13% to −0.47% open ocean); SWAN peak Hs within 6% of TPAR (0.4–3.0% at `OFFSHORE`, `PRATU_PORT`, `CIMAJA`); 4-day `harb` mean Hs 12.3–20.0% lower | [S17] <!-- numcheck: ok 0.4 3.0 (from 5.33/5.31, 1.92/1.91 and 1.93/1.99 m in S17) --> |
| In-situ wave buoy / tide-gauge calibration | `Not assessed` (no local gauges available) | [S10] |
| Mean wave power offshore (ERA5 7.50S 106.25E, 1979–2025) | 19.0 kW/m; 167 MWh/m/yr; months 12.7 (Dec)–27.9 (Jul) kW/m | [S12] |
| Mean wave power nearshore (Ujung Genteng 29 m / Cimaja 26 m) | 16.4 kW/m (0.86 of offshore) / 3.7 kW/m (0.20) | [S13] |
| Potential net longshore drift, north shore (Cisolok to town) | 0.9–1.5 million m3/yr eastwards (Kamphuis; up to 3.0 west of Cisolok; CERC mostly 0.7–1.4) | [S14] |
| Potential net longshore drift, east shore (Cimandiri to town) | 0.6–1.0 million m3/yr northwards; converges at PPN port (`S022` +0.43 / `S023` -0.77) | [S14] |
| Overtopping, PPN west breakwater (100-yr Hs at +1.07 m SWL) | 1.62 l/s/m design (mean 0.62) vs 1.00 l/s/m boat / 0.77 l/s/m people limit; Goda 2000 toe Hm0 = 2.21 m; req. crest +3.13 m / +3.19 m (+3.0 m GUESSED) | [S15] |
| Beach run-up, 100-yr at +1.07 m SWL (Town / Cimaja) | R2 1.21 m (TWL +2.28 m) / R2 2.58 m (TWL +3.65 m); slopes/berms GUESSED | [S15] |
| Cross-shore storm erosion & armour stability | `Not assessed` (not computed in workflow) | — |

*Table 1.1. Headline summary across all 13 report domains. Hs is significant wave height; return periods are mean times between exceedances.*

## 2. Site Description

Pelabuhan Ratu Bay opens south-westward to the Indian Ocean on the south coast of West Java
(domain 105.8–106.9E, 7.7–6.8S) [S1, S10]. Offshore storms belong to two distinct
populations: long-period Indian Ocean south swell (160–200 deg, Tp 16–19 s) and west
monsoon wind sea (270–280 deg, Tp 9–11 s) [S10]. The central bay reaches deep water (961 m
at `BAYCENTRE`), where March 2024 peak waves retained 80% of offshore Hs (3.36 m of
4.20 m) [S1]. <!-- numcheck: ok 80 (3.36 / 4.20 in S1) --> Stronger wave attenuation occurs between the central bay and the head-of-bay
assets: the PPN Palabuhanratu fishing port (~106.542E, 6.989S), the surf beaches at Cimaja
and Cisolok along the north shore, the Cimandiri river mouth, and the PLTU coal power plant
harbour (~106.54E, 7.02S, 3.5 km south of the fishing port) [S1, S8, S10].

In December 2026 (`PR 12`), the primary port evaluation point `PRATU_PORT` was corrected from
its earlier open-water position (106.535E, 6.9997S, ~20 m, now retained as `PRATU_OLD`) to
200 m outside the PPN fishing port entrance (`106.5400E, 6.9885S`, ~11 m depth) [S10].
This study addresses operational wave exposure, 10- and 100-year design wave heights and
still water levels, wave energy potential, longshore sediment transport patterns, and
breakwater overtopping / beach run-up [S1, S4, S6, S12, S14, S15].

| Point / Asset | Longitude (E) | Latitude (S) | Depth (m) | Role | Source |
|---|---|---|---|---|---|
| `OFFSHORE` (SWAN point) | 106.2504 | 7.5501 | ~1026 | Offshore boundary/reference point | [S11, S13] |
| `UJUNGGENT` | — | — | 29 | Open-coast reference (wave energy) | [S13] |
| `BAYCENTRE` | — | — | 960–961 | Central deep bay reference | [S1, S13] |
| `PRATU_OLD` | 106.5350 | 6.9997 | ~20 | Pre-Dec 2026 port point (1.3 km SW of port) | [S10] |
| `PRATU_PORT` | 106.5400 | 6.9885 | ~11–11.5 | Corrected PPN fishing port entrance (200 m off mouth) | [S8, S10] |
| `CIMAJA` | — | — | ~26 | North-shore surf beach (energy/design) | [S4, S13] |
| `CISOLOK` | — | — | ~10 | West-north shore point | [S4, S13] |
| `S022` / `S023` (shore stations) | 106.540 | 6.988 | 10–11 | PPN port entrance alongshore convergence nodes | [S14, S16] |

*Table 2.1. Key output points and coastal assets (nautical coordinates; dashes indicate coordinates archived only in run JSON/YAML files).*

## 3. Data Sources and QA

No local wave buoy, ADCP, tide gauge, hydrographic survey, sediment grab sample, or as-built
structural drawing was available for this study [S8, S10, S14, S15]. All analyses rely on
open global datasets, published port registry figures, and explicitly flagged parameter
estimates (`GUESSED`) [S8, S10, S14, S15].

| Category | Dataset / Source | Resolution / Period | Datum / Convention | QA Notes & Known Errors | Source |
|---|---|---|---|---|---|
| Bathymetry | GMRT v4.5.1 (global grid) | ~0.00055 deg (~61 m max) <!-- numcheck: ok 0.00055 (61 m / 111 km per deg) --> | Positive down (assumed MSL) | Places coast 100–200 m east of OpenStreetMap; two single-cell spikes near PPN filled | [S1, S8, S10] |
| Port bathymetry & outlines | OpenStreetMap coastline & KKP port registry / UPT PPN 2023 | Basin 2.5–3.0 m, channel >= 5 m | Assumed MSL | IPB 2017 sounding 0–3.7 / 0–4.5 m; fishermen report ~0.5 m at low tide (siltation) | [S8] |
| Wind & offshore waves | ARCO-ERA5 hourly / 3-hourly | 0.25 deg, 1979–2025 (47 yr) | Nautical coming-from; Te = `mwp` | Underestimates the 8–9 Mar 2024 swell by 0.68–0.69 m vs altimetry (pass means 3.08 and 2.98 m) | [S2, S3, S12] |
| Offshore 2D wave spectra | CDS `reanalysis-era5-complete` (`251.140`) | 0.25 deg (from 0.36 deg WAM), 3-hourly, 28 Nov – 2 Dec 2017 | Packed `log10`; rotated going-to to coming-from | Open-ocean boundary Hs within 0.5% of ARCO-ERA5; coastal corner `105.80E 6.95S` biased −19.9% by WAM grid padding | [S17] |
| Astronomical tide | NOAA STOFS-2D-Global (`htp`) | ~1–5 km coastal, 2024 harmonic fit (utide) | STOFS MSL | 17 broken-tide days in May 2024 excluded; `cwl` avoided due to steady sea-level offset | [S6, S9, S10] |
| Storm surge & MSL | Copernicus CDS GTSM reanalysis | Station 13029, daily max 1979–2024 | MSL 1986–2005 | GTSM tide is ~17% larger and ~40 min later than STOFS; daily peaks agree within 6 cm RMS | [S6, S7, S9] |
| Satellite waves | IMOS Wave-Wind-Altimetry DM00 | Multi-mission along-track, Jan–Mar 2024 | Calibrated Ku-band Hs | QC flag 1 only; points < 15 km from coast and first 12 h spin-up excluded | [S2] |
| In-situ wave / tide / current | `Not assessed` | None | — | No site buoy, tide gauge, or ADCP record available | [S10] |
| Sediment & structure geometry | User / literature estimates | Point values | MSL 1986–2005 (overtopping) | **GUESSED:** D50 (0.3 mm), beach slopes (longshore 1:20; run-up 1:17 Town, 1:10 Cimaja), berms (+2, +2.5, +3 m), BW crest (+3.0 m), toe (-5 m), slope (1:1.5), width (3 m), foreshore slope (0.02, code default), A-Jack gf (0.45) | [S8, S14, S15] |

*Table 3.1. Data inventory and quality-assurance summary.*

## 4. Model Setup

All wave simulations were executed with SWAN 41.51 via `swan-agent` on spherical (lon/lat)
regular grids covering 105.8–106.9E, 7.7–6.8S, driven by hourly ERA5 10 m winds and
parametric JONSWAP boundary spectra (Hs, Tp, mean direction, directional spreading) on the
south, east, and west open boundaries [S1, S10, S11].

| Workflow | Grid / Nest Resolution | Extent / Mode | Physics & Numerical Settings | Source |
|---|---|---|---|---|
| March 2024 event hindcast | 0.005 deg (~550 m) single grid | 8–14 Mar 2024 (24 h spin-up), 20 min step <!-- numcheck: ok 24 (S1: 8 Mar is spin-up) -->, non-stationary | `GEN3` Van der Westhuysen, depth-induced breaking, JONSWAP friction, triads; no tide | [S1] |
| Nov–Dec 2017 boundary-forcing check | Bay 0.01 deg (~1.1 km) + harbour nest 0.0015 deg (~165 m) <!-- numcheck: ok 165 (0.0015 deg x 111 km/deg) --> | 28 Nov – 2 Dec 2017 (day 1 spin-up skipped), 3-hourly spectral vs hourly TPAR, non-stationary | Paired `ERA5SpectraBoundary` vs parametric `ERA5BoundaryTPAR` with same SWAN physics | [S17] |
| Design storms (37 storms) | Bay 0.01 deg (~1.1 km) + harbour nest 0.0015 deg (~165 m) | 48 h per storm (36 h pre-peak to 12 h post-peak), non-stationary | Same wave physics; paired runs at MSL and with storm-specific STOFS tide + GTSM surge/MSL series | [S4, S9, S11] |
| PPN fishing port calmness | Bay (~1.1 km) -> harbour (~165 m) -> port (~7 m, 200 x 200) | Stationary peak (11 Mar 2024 23 UTC) | Diffraction with smoothing (`DIFFRAC`), `OBSTACLE` Goda transmission (crests +2, +3, +4 m), reflection 0.45 | [S8] |
| Wave energy resource | Bay grid 0.01 deg (~1.1 km) | 77 stationary sea states (99% offshore energy) | Stationary without local wind, tide, or currents; `energy: true` (`TMM10`, `TRANSP`) | [S13] |
| Longshore shore stations | Harbour nest 0.0015 deg (~165 m) | 77 stationary sea states; 46 stations on 10 m contour | Stations spaced 1 km, >= 350 m off GMRT shoreline; no local wind or tide | [S14, S16] |

*Table 4.1. Numerical model setup across workflows.*

- **Unmodelled processes / Not assessed:** Ambient currents (`VEL`), vegetation/mud/ice
  dissipation, and wave-induced setup (`SETUP`, disallowed on spherical grids in SWAN 41.51)
  are **Not assessed** in the SWAN simulations [S10].

## 5. Calibration and Validation

- **In-situ wave buoy and tide-gauge calibration:** **Not assessed.** No local wave buoy or
  tide-gauge time series was available at Pelabuhan Ratu during this study [S10].
- **Offshore satellite altimetry validation:** Across January–March 2024 (33 satellite
  passes, 274 colocated points >= 15 km from the coast, QC flag 1, after 12 h spin-up), SWAN
  achieved bias +0.03 m, RMSE 0.24 m, scatter index (SI) 0.14, and Pearson correlation
  r = 0.91 [S2]. Over the same points, the ERA5 boundary forcing scored bias -0.05 m, RMSE 0.27 m,
  SI 0.16 and r = 0.89 [S2]. Both SWAN and ERA5 underestimated the large swell of 8–9 March 2024 (two passes, mean
  altimeter Hs 3.08 and 2.98 m): SWAN by 0.45–0.60 m and ERA5 by 0.68–0.69 m (Figure 1, [S2]). A 1-week check alone (15 points, 2 passes)
  was too small for reliable statistics (bias -0.49 m, SI 0.21) [S2, S10].
- **Real ERA5 2D-spectra forcing verification (28 Nov – 2 Dec 2017 storm):** Real CDS
  `reanalysis-era5-complete` (`param 251.140`, 3-hourly) 2D spectra were decoded and checked
  against ARCO-ERA5 integrated parameters across 11 boundary cells (451 cell-hours) on the
  S, E, and W boundaries [S17]. Integrated $H_s$ differed from `swh` by −2.74% overall
  (−0.13% to −0.47% at open-ocean S/W cells; −19.9% at coastal corner cell `105.80E, 6.95S`
  from 0.36 deg WAM-to-0.25 deg nearest-neighbour padding), $T_{m-1,0}$ vs `mwp` averaged
  −0.44%, $T_p$ vs `pp1d` had median diff +0.04 s, and mean direction differed from `mwd`
  by −0.5 deg (95% within 7.0 deg), confirming the going-to $\to$ coming-from rotation; 50%
  of boundary cell-hours held two distinct wave systems [S17]. In paired bay/harbour SWAN
  runs after skipping 24 h spin-up, 2D spectra matched parametric TPAR storm-peak $H_s$ at
  `OFFSHORE` (5.33 vs 5.31 m, +0.4%), `PRATU_PORT` (1.92 vs 1.91 m, +0.5%), and `CIMAJA`
  (1.93 vs 1.99 m, −3.0%; within 6% across all 9 points), whereas 4-day mean $H_s$ inside
  `harb` was 12.3–20.0% lower and $T_{m01}$ 0.17–0.92 s shorter than with one JONSWAP peak [S17].
  <!-- numcheck: ok 0.4 0.5 -3.0 (differences relative to the TPAR run, from the Hs pairs in S17) -->
- **Benchmark & synthetic coastal checks:** Generic SWAN 41.51 verification in `swan-agent`
  (12 test-bench runs: 10 PASS, 2 WARN on Haringvliet field cases within 25% of buoys; and
  4 synthetic coastal physics cases passing transmission, reflection, diffraction, and setup
  tolerances) supports solver setup validity, though site-specific nearshore calibration
  remains **Not assessed** [S8, S10].

| Dataset | N points (passes) | Bias (m) | RMSE (m) | Scatter Index | Pearson r | Source |
|---|---|---|---|---|---|---|
| SWAN vs IMOS altimetry (Q1 2024, >= 15 km offshore) | 274 (33) | +0.03 | 0.24 | 0.14 | 0.91 | [S2] |
| ERA5 vs IMOS altimetry (Q1 2024, >= 15 km offshore) | 274 (33) | -0.05 | 0.27 | 0.16 | 0.89 | [S2] |
| In-situ wave buoy / tide gauge | `Not assessed` | `Not assessed` | `Not assessed` | `Not assessed` | `Not assessed` | [S10] |

*Table 5.1. Validation metrics against IMOS satellite altimetry (Jan–Mar 2024).*

![Figure 1. Hs from SWAN (left) and ERA5 (right) against IMOS satellite altimetry, Jan–Mar 2024, points >= 15 km from coast [S2].](figures/fig2_altimetry_scatter.png)

## 6. Wave Climate

- **Offshore wave populations and seasonality:** Over 47 years of ERA5 (1979–2025), waves
  come predominantly from the south swell window (169–214 deg carrying 77% of annual energy,
  Tp 16–19 s) with secondary west monsoon wind seas (270–280 deg, Tp 9–11 s) during
  December–February [S10, S12]. Mean offshore wave power peaks in July during the south-east
  monsoon and reaches its annual minimum in December [S12].
- **March 2024 event hindcast (8–14 Mar):** Offshore Hs peaked at 4.20 m at 23:00 UTC on
  11 March 2024 (ERA5 3.8 m) [S1]. One hour later, Hs reached 1.79 m at the old port point
  (`PRATU_OLD`), 1.65 m at Cimaja, and 1.13 m at Cisolok (~40%, 40%, and 27% of the
  offshore peak, respectively) [S1]. Figure 2 shows the peak wave field; note that the
  `PRATU_PORT` marker in Figure 2 plots the pre-December 2026 `PRATU_OLD` location 1.3 km
  south-west of the fishing port [S1, S10].
- **Harbour basin calmness (PPN Palabuhanratu):** Under the 11 March 2024 peak (1.88 m off
  the entrance), the 3 m deep west basin (`KOLAM2`) experienced 0.34 m at +2 m crest, 0.17 m
  at +3 m crest, and 0.10 m at +4 m crest, compared with 1.60 m without the west breakwater
  [S8]. The sheltered east basin (`KOLAM1`) remained near 0.09 m across all crest heights
  [S8].
- **Operational downtime / weather-window durations:** **Not assessed** in this report.
  `swan-agent` now has a weather-window workflow (`docs/kb/operations.md`) that can add this.

![Figure 2. Hs and mean direction at the March 2024 peak, 12 Mar 00:00 UTC, ~550 m grid [S1]. The `PRATU_PORT` marker shows the pre-Dec 2026 (`PRATU_OLD`) location.](figures/fig1_march2024_peak.png)

## 7. Extremes and Design Conditions

- **Offshore extreme value analysis:** From 47 years of hourly ERA5 at `7.75S, 106.25E`
  (1979–2025), the 100-year offshore Hs is 4.79 m under GEV on annual maxima (90% bootstrap
  CI: 4.16–5.44 m) and 4.69 m under GPD on peaks-over-threshold [S3]. The largest ERA5 storm
  in the record occurred on 30 November 2017 (5.19 m in the ERA5 series; 5.30 m in the
  offshore storm run) [S5, S10].
- **Offshore-to-nearshore storm transfer:** Thirty-seven storms were selected from an
  800-storm ERA5 catalogue and simulated on the nested bay/harbour grids (both at MSL and
  with storm-specific tide + surge) [S4, S11]. Per-point regression of $\log H_s$ on
  offshore $H_s$, $T_p$, and direction had 14% leave-one-out scatter at `PRATU_PORT` (3–14%
  across all output points) [S4]. Noisy-replicate pooling (50 replicates) prevents the
  regression smoothness from biasing extremes low [S10]. At `PRATU_PORT`, the fitted GEV
  tail is bounded (shape parameter -0.27), so the 100-year Hs (1.99 m) lies only 4% above
  the largest simulated SWAN storm peak (1.92 m on 30 Nov 2017; Figure 3) [S5].

| Point | 1-yr GEV (m) | 10-yr GEV (m) | 100-yr GEV (90% CI) (m) | 100-yr GPD (90% CI) | Source |
|---|---|---|---|---|---|
| `OFFSHORE` (SWAN, 106.25E 7.55S) | 3.71 | 4.34 | 4.88 (4.37–5.40) | 4.88 m (4.41–5.33) | [S4, S11] |
| `BAYCENTRE` | 2.55 | 3.08 | 3.56 (3.20–4.04) | 3.56 m (3.25–3.96) | [S4] |
| `PRATU_PORT` (corrected, ~11 m) | 1.30 | 1.75 | 1.99 (1.84–2.20) | 2.13 m (1.98–2.31) | [S4] |
| `CIMAJA` | 1.62 | 1.94 | 2.14 (2.02–2.29) | 2.15 m (2.02–2.30) | [S4] |
| `CISOLOK` | 1.20 | 1.43 | 1.59 (1.48–1.73) | 1.59 m (1.49–1.73) | [S4] |

*Table 7.1. Nearshore design significant wave heights (m), GEV on annual maxima with tide and surge included. GPD values lie within 0.05 m of GEV at `OFFSHORE`, `BAYCENTRE`, `CIMAJA` and `CISOLOK` for every return period, and up to 0.14 m above GEV at `PRATU_PORT` [S4]. <!-- numcheck: ok 0.05 0.14 (largest GPD - GEV difference over the rows of S4) --> Note: pre-Dec 2026 results (`PRATU_OLD`, 2.27 m GEV / 2.43 m GPD at 100 yr with tide and surge) are superseded by `PRATU_PORT` [S4, S10].*

- **Joint environmental contours & directional-sector extremes:** **Not assessed**
  (omnidirectional univariate extremes with empirical peak-storm $T_p$/direction were used).

![Figure 3. Return levels of Hs at the corrected port entrance (`PRATU_PORT`), tide and surge included, with 90% bootstrap intervals [S4].](figures/fig3_port_return_levels.png)

## 8. Water Levels

- **Tidal regime and planes:** The tide at Pelabuhan Ratu is mixed, predominantly
  semidiurnal (form factor 0.56; major constituents M2 = 34 cm, K1 = 17 cm) [S6]. Relative to
  GTSM MSL (1986–2005), tidal planes from the STOFS 2024 harmonic fit are HAT +0.99 m, MHWS
  +0.62 m, MSL (2024) +0.14 m, and LAT -0.56 m [S6].
- **Storm surge and extreme still water levels:** Across the 800 storm peaks, still water
  level had a median of +0.38 m and a maximum of +1.06 m, with a median surge contribution
  of 6 cm [S6]. The largest daily GTSM surge between 1979 and 2024 was 0.16 m (15.5 cm in
  2007, station 13029) [S7]. Extreme value analysis of GTSM daily maxima yields a 100-year
  still water level of +1.07 m above MSL 1986–2005 (GEV 90% CI: +1.05 to +1.09 m; Figure 4)
  [S6].
- **Wave–water level interaction:** Paired storm runs (with tide+surge vs MSL) changed peak
  Hs at `PRATU_PORT` (~11 m deep) by -1% to +1.5%, meaning 100-year Hs rounds to 0% change
  across all nine output points because waves there are not depth-limited [S4, S9].
- **Wave setup, currents, seiches, and sea-level rise:** Wave setup (`SETUP`), ambient
  currents (`VEL`), harbour seiching/resonance, and future sea-level rise projections are
  **Not assessed** in the SWAN and water-level runs [S8, S10].

![Figure 4. Extreme still water level at the port from GTSM daily maxima (1979–2024), datum MSL 1986–2005 [S6].](figures/fig4_still_water_level.png)

## 9. Wave Energy Resource

- **Assessment class & offshore resource (IEC TS 62600-101 Class 1 Reconnaissance):** From
  47 years (1979–2025) of 3-hourly ERA5 at `7.50S, 106.25E` ($T_e = \text{mwp}$), offshore
  omnidirectional wave power averages 19.0 kW/m (median 16.4 kW/m, P90 33.0 kW/m), yielding
  167 MWh/m per year [S12]. Monthly mean power peaks in July at 27.9 kW/m (inter-annual July
  range 19–43 kW/m) and drops to 12.7 kW/m in December [S12]. Year-to-year variability is
  modest (annual mean CoV = 0.09, spanning 15.8 kW/m in 1986 to 22.2 kW/m in 2000) [S12].
  Sea states of $H_s$ 1.5–3.0 m and $T_e$ 8–12 s contribute 70% of total energy, and 77%
  arrives from 169–214 deg (south swell; Figure 5) [S12].
  <!-- numcheck: ok 169 214 (edges of the 180 and 202.5 deg sectors, 22.5 deg wide, in S12) -->
- **Nearshore resource & spatial maps:** Propagating 77 stationary SWAN sea states (covering
  99% of offshore energy, without local wind or tide) across the ~1.1 km bay grid shows high
  open-coast power at Ujung Genteng (16.4 kW/m, 86% of offshore) and strong shelter inside
  the bay (Figure 6, Table 9.1) [S13]. Even at 960 m depth, `BAYCENTRE` retains half the
  offshore power (9.8 kW/m) with nearly flat seasonal averages because west monsoon seas
  (DJF) enter the bay directly while south swell is blocked [S13].
- **Directionally resolved power ($J_{\theta,\max}$) and WEC AEP:** **Not assessed**
  (omnidirectional energy flux evaluated; no specific converter power matrix or device AEP
  computed) [S13].

| Point | Depth (m) | Mean P (kW/m) | Ratio vs Offshore | DJF (kW/m) | MAM (kW/m) | JJA (kW/m) | SON (kW/m) | Annual (MWh/m/yr) | Source |
|---|---|---|---|---|---|---|---|---|---|
| `OFFSHORE` | 1026 | 19.1 | 1.00 | 13.2 | 16.8 | 26.8 | 19.3 | 167 | [S13] |
| `UJUNGGENT` | 29 | 16.4 | 0.86 | 12.4 | 15.0 | 21.8 | 16.2 | 144 | [S13] |
| `BAYCENTRE` | 960 | 9.8 | 0.51 | 10.0 | 9.4 | 10.8 | 8.9 | 86 | [S13] |
| `CIMAJA` | 26 | 3.7 | 0.20 | 4.3 | 3.8 | 3.7 | 3.2 | 33 | [S13] |
| `CISOLOK` | 10 | 2.8 | 0.15 | 2.9 | 2.7 | 2.9 | 2.6 | 24 | [S13] |

*Table 9.1. Mean omnidirectional wave power from ERA5 (1979–2025) transferred via 77 stationary SWAN states (~1.1 km bay grid, no local wind) [S13].*

![Figure 5. Hs-Te occurrence (hours/yr) and wave energy (MWh/m/yr) at the offshore ERA5 cell (1979–2025) with contours of constant deep-water power [S12].](figures/fig5_energy_scatter.png)

![Figure 6. Seasonal mean wave power from 77 SWAN sea states weighted by the 1979–2025 ERA5 record [S13].](figures/fig6_power_seasons.png)

## 10. Coastal Impact

### 10.1 Longshore Sediment Transport and Shoreline Change

> **Unverified numbers.** The run files behind this section (`K = 2.27`, current station set) were not
> archived, so the numbers below could not be checked against their source (Appendix A, S14).

Forty-six shore stations spaced 1 km apart along the 10 m contour of the 165 m harbour nest
cover ~45.5 km of coastline from west of Cisolok around the bay head to the south-east shore
(Figure 7) [S14, S16]. Re-running the 77 sea states with these stations transfers the
47-year record to the nearshore contour, followed by Snell/shoaling refraction to breaking
[S14]. Inputs $D_{50} = 0.3\text{ mm}$, beach slope $1:20$, and berm height $+2.0\text{ m}$
are **GUESSED** [S14].

Along the north shore (Cisolok past Cimaja to town), oblique south swell drives potential
eastward drift of mostly 0.9–1.5 million m3/yr (Kamphuis, rising to 3.0 million m3/yr at
`S002` west of Cisolok; CERC mostly 0.7–1.4 million m3/yr) [S14]. Along the east shore (past the
Cimandiri mouth and PLTU harbour), potential drift runs northwards at mostly 0.6–1.0 million
m3/yr [S14]. Both streams converge directly at the PPN fishing port entrance between
`S022` (+0.43 million m3/yr) and `S023` (-0.77 million m3/yr), consistent with observed
harbour siltation [S8, S14]. Drift is unidirectional along most reaches (gross within 15% of
net), peaking in June on the north shore and January on the east shore, with ~15%
year-to-year variability [S14]. One-line shoreline gradients give potential rates of tens of
m/yr (Figure 7); actual beaches move far less because rocky headlands, river mouths, and
armouring limit sand supply [S14].

| Station | Location | Coast faces (deg) | Net Kamphuis (10^6 m3/yr) | Net CERC (10^6 m3/yr) | Source |
|---|---|---|---|---|---|
| `S001` | West of Cisolok | 148 | +2.39 | +2.72 | [S14] |
| `S011` | Cisolok | 184 | +1.20 | +0.98 | [S14] |
| `S014` | Cimaja | 188 | +1.52 | +1.43 | [S14] |
| `S021` | Town beach, west of port | 211 | +0.94 | +0.80 | [S14] |
| `S022` | PPN port entrance (north) | 224 | +0.43 | +0.26 | [S14] |
| `S023` | PPN port entrance (south) | 289 | -0.77 | -0.75 | [S14] |
| `S024` | South of the port | 285 | -0.98 | -0.92 | [S14] |
| `S030` | Cimandiri mouth | 275 | -0.87 | -0.76 | [S14] |
| `S034` | South-east shore | 310 | -0.91 | -1.01 | [S14] |

*Table 10.1. Potential net longshore transport (+ = eastwards along north shore; - = northwards along east shore) computed with Kamphuis (1991) $K = 2.27$ and CERC $K = 0.39$. All sediment/profile inputs (`D50`, slope, berm) are GUESSED [S14].*

![Figure 7. Potential net longshore transport (Kamphuis, $K = 2.27$) and one-line shoreline change across 46 shore stations; grey segments denote sharp coastline turns excluded from one-line theory [S14].](figures/fig7_longshore.png)

### 10.2 Wave Run-up and Overtopping

The PPN west breakwater faces 287 deg against 100-year waves arriving from 239 deg (48 deg
obliquity) [S15]. Breakwater crest (+3.0 m), toe (−5.0 m), front slope (1:1.5), crest width
(3.0 m), foreshore slope (0.02, the code default) and A-Jack armour roughness ($\gamma_f = 0.45$) are all
**GUESSED** [S15]. Waves are carried from the design point (`PRATU_PORT`, taken as 12 m deep in
`examples/pelabuhanratu_structures.yaml`; $T_p = 9.8$ s) to the toe with Goda's (2000) linear shoaling and surf-zone breaking model
(eqs. 3.31–3.34) over the guessed 0.02 foreshore slope; at the 6.07 m toe depth the waves
are not depth-limited, and the 100-year $H_{m0,\text{toe}}$ reaches 2.21 m at SWL +1.07 m
(2.25 m at MHWS +0.62 m) [S15]. For this rubble-mound breakwater under EurOtop (2018) Ch. 6 (eqs. 6.5, 6.8,
6.9), design overtopping discharge is 0.34 l/s/m at MHWS (+0.62 m, within limits)
and rises to 1.62 l/s/m (mean 0.62 l/s/m) at the 100-year SWL (+1.07 m), exceeding the
1.00 l/s/m limit for breakwater no-damage / small boats moored behind and the 0.77 l/s/m
limit for people on the crest [S15]. Overtopping is highly sensitive to the unknown crest
height: 49 l/s/m at +2.0 m versus 0.029 l/s/m at +4.0 m, so the crest would need to be at
least +3.13 m for the 1.00 l/s/m no-damage / small-boats limit and +3.19 m for the
0.77 l/s/m people limit (Figure 8) [S15]. On beaches, Stockdon (2006) 100-year run-up reaches TWL +2.28 m
on Town beach (below guessed +2.5 m berm, swash regime) and TWL +3.65 m at Cimaja (17.1 s swell
on guessed 1:10 slope, exceeding guessed +3.0 m berm toe from 10-yr MHWS upward,
collision regime) [S15].

| Structure / Beach | Return Period | SWL (m) | Hm0 toe (m) | Freeboard (m) | Ru2% / R2 (m) | q design (l/s/m) / TWL | Source |
|---|---|---|---|---|---|---|---|
| PPN west breakwater | 10-yr | +0.62 | 1.97 | 2.38 | 3.15 | q = 0.058 (within 1.00 limit; req. +2.36 m) | [S15] |
| PPN west breakwater | 100-yr | +0.62 | 2.25 | 2.38 | 3.45 | q = 0.34 (within 1.00 limit; req. +2.72 m) | [S15] |
| PPN west breakwater | 100-yr | +1.07 | 2.21 | 1.93 | 3.41 | q = 1.62 (mean 0.62; EXCEEDS 1.00 boat / 0.77 people; req. +3.13 / +3.19 m) | [S15] |
| Town beach | 100-yr | +1.07 | (2.17 at 11.5 m) | — | R2 = 1.21 | TWL +2.28 m (vs guessed +2.5 m berm, swash) | [S15] |
| Cimaja beach | 100-yr | +1.07 | (2.18 at 7.5 m) | — | R2 = 2.58 | TWL +3.65 m (vs guessed +3.0 m berm, collision) | [S15] |

*Table 10.2. EurOtop (2018) structure run-up/overtopping (Goda 2000 eqs. 3.31–3.34 toe transformation; design approach, mean in parentheses where exceeding) and Stockdon (2006) beach run-up. Structure geometry, foreshore slope, roughness, beach slopes, and berms are GUESSED [S15].*

![Figure 8. EurOtop 2018 overtopping of the PPN west breakwater vs return period (left) and vs unknown crest level under 100-yr Hs at 100-yr SWL +1.07 m (right) [S15].](figures/fig8_overtopping.png)

### 10.3 Cross-Shore Storm Erosion and Armour Stability

> **Status: Not assessed.** Cross-shore storm beach profile erosion and structural armour unit stability (Hudson / Van der Meer) were not computed in this study.

## 11. Assumptions, Limitations and Uncertainty

1. **No in-situ wave or tide measurements:** Satellite altimetry covers open waters >= 15 km
   offshore and provides no validation inside the bay or harbour [S2, S10]. Local calibration
   is **Not assessed**.
2. **Unsurveyed breakwater geometry:** PPN west breakwater crest (+3.0 m), toe (-5 m), slope
   (1:1.5), crest width (3 m), and roughness ($\gamma_f = 0.45$) are guesses; west-basin Hs
   varies from 0.34 to 0.10 m and 100-yr overtopping varies from 49 to 0.03 l/s/m between
   +2 m and +4 m crests [S8, S15].
3. **Bathymetry & siltation uncertainty:** KKP basin depths (2.5–3.0 m) reflect design specs,
   whereas a 2017 survey showed 0–3.7 m and 0–4.5 m and fishermen report ~0.5 m at low tide
   [S8]. GMRT places the coastline 100–200 m east of OpenStreetMap [S10].
4. **Tide model disagreement:** GTSM tide amplitude at the port is ~17% larger and ~40 min
   later than STOFS, though daily maxima agree within 6 cm RMS [S9].
5. **Offshore bias and extrapolation:** ERA5 (and SWAN driven by it) underestimated the 8–9 Mar
   2024 swell by 0.68–0.69 m (SWAN by 0.45–0.60 m) against altimetry [S2]. The 100-year return period is ~2.1x the
   47-year ERA5 record, with climate stationarity assumed [S3, S10].
6. **Parametric boundaries:** Production design storms and wave-energy states use parametric
   JONSWAP boundaries rather than full 2D spectra, merging bimodal swell and wind-sea
   systems [S1, S10]. A real-data check using CDS ERA5 2D spectra for 28 Nov – 2 Dec 2017
   showed that storm-peak $H_s$ agrees within 6%, whereas 4-day post-spinup mean $H_s$
   inside the harbour nest is 12.3–20.0% lower with 2D spectra when two wave systems are
   present [S17].
7. **Unmodelled hydrodynamics & wave setup:** Wave setup (`SETUP`), ambient currents (`VEL`),
   harbour resonance/infragravity oscillation, and phase-resolved diffraction through the
   30 m port mouth are **Not assessed** (Stockdon includes setup implicitly; EurOtop is
   referenced to SWL) [S8, S10].
8. **Wave energy limits:** Nearshore maps use 77 stationary states without local wind, tide,
   or currents on a ~1.1 km grid (lower bound inside the bay); $J_{\theta,\max}$ and WEC AEP
   are **Not assessed** [S13].
9. **Sediment transport, overtopping & empirical scatter:** Longshore rates assume unlimited
   sand with guessed $D_{50}$ and slope, ignoring rocky headlands, river supply, and harbour
   moles; bulk formulas differ by a factor 2–5, and EurOtop discharges scatter by a factor
   2–3 [S14, S15]. Toe wave transformation via Goda (2000) assumes straight parallel
   foreshore contours (guessed 0.02 slope) and no refraction between the 12 m design point
   and the toe [S15].
10. **Cross-shore storm erosion & armour stability:** **Not assessed**; site surveys and
    detailed structural engineering calculations are required before final design.

## 12. References

Verification status follows `docs/kb/references.bib`: ✓ = the bibliographic record was checked
and the check is recorded there (DOI metadata, reference list, title page or full text), ○ = not
yet checked or no record kept. Cited clauses of BS 6349-1-1, DNVGL-RP-C205 and EurOtop were found
in their full texts; IEC and ISO clause titles come from public tables of contents only and are
listed as unchecked in `docs/kb/unchecked_clauses.txt`.

1. ○ **IEC TS 62600-101** (2015 / 2024): *Marine energy — Wave, tidal and other water current converters — Part 101: Wave energy resource assessment and characterization*.
2. ○ **ISO 19901-1** (2015; replaced by ISO 19901-1:2026): *Petroleum and natural gas industries — Specific requirements for offshore structures — Part 1: Metocean design and operating considerations*.
3. ✓ **DNVGL-RP-C205** (August 2017): *Environmental conditions and environmental loads*.
4. ✓ **BS 6349-1-1** (2013; replaced by BS 6349-1-1:2025): *Maritime works — Part 1-1: General — Code of practice for planning and design for operations*.
5. ○ **USACE EM 1110-2-1100** (2002–2011): *Coastal Engineering Manual (CEM)*, Parts II, III (including eq. III-2-7 CERC formula), and VI.
6. ✓ **EurOtop** (Van der Meer et al., 2018): *Manual on wave overtopping of sea defences and related structures*, 2nd ed., www.overtopping-manual.com (Tables 3.1–3.3, 6.2; eq. 5.1–5.2, 5.10–5.13, 5.18–5.19, 5.29, 6.5, 6.8–6.9, 7.1–7.20).
7. ○ **Indonesian PUPR / SNI Coastal Guidelines**: Permen PU No. 09/PRT/M/2010 (*Pedoman Pengamanan Pantai*); SE Menteri PU No. 07/SE/M/2010; SE Dirjen SDA No. 11/SE/D/2021 (*Pedoman Kriteria Perencanaan Pengaman Pantai*); Pd T-26-2004-A; SNI 7646:2010; SNI 7988:2014; SNI 7963:2014.
8. ✓ **SWAN 41.51**: Delft University of Technology, *SWAN Scientific and Technical Documentation*.
9. **Datasets & Empirical Models**: ✓ Ribal & Young (2019, IMOS Wave-Wind-Altimetry DM00); ✓ NOAA STOFS-2D-Global; ✓ Deltares GTSM reanalysis (Muis et al. 2020); ✓ Kamphuis (1991); ✓ Stockdon et al. (2006); ✓ Hallermeier (1981); ✓ Hersbach et al. (2020, ERA5 / ARCO-ERA5); ○ Ryan et al. (GMRT v4.5.1); ○ Goda (2000, *Random Seas and Design of Maritime Structures*, 2nd ed., Ch. 3 eqs. 3.30–3.34); ○ Sallenger (2000); ○ Zanuttigh & Van der Meer (2008).

## 13. Appendices

### Appendix A — Source Register

Paths under `swan-design/`, `swan-site/`, `swan-validation/`, `swan-energy/`, and
`swan-coastal-impact/` are run outputs archived outside the repository; `docs/` and
`examples/` paths live inside `swan-agent`.

| Tag | File | What it gives |
|---|---|---|
| S1 | `swan-site/pelabuhanratu/README.md`, `results/summary.md`, `results/map_bay_peak.png` | March 2024 single-grid setup and point maxima |
| S2 | `swan-validation/pelabuhanratu_2024q1/altimetry.md`, `stats.json`, `swan-validation/pelabuhanratu_week/altimetry.md` | Altimetry validation scores, per-pass bias |
| S3 | `swan-design/pelabuhanratu/offshore/offshore.txt`, `offshore.json` | Offshore GEV and GPD return levels |
| S4 | `swan-design/pelabuhanratu/water_levels/design_hs.md` | Nearshore design Hs with tide and surge, transfer fits |
| S5 | `swan-design/pelabuhanratu/water_levels/design.json` (`storm_peaks_swan`) | Hs at each point across 37 SWAN storm runs |
| S6 | `swan-design/pelabuhanratu/water_levels/water_levels.md` | Tide planes, storm-peak levels, extreme still water level |
| S7 | `swan-design/pelabuhanratu/water_levels/gtsm/dmax_*.npz`, station 13029 | Daily surge maxima (1979–2024) |
| S8 | `docs/kb/sites/pelabuhanratu.md` (PPN Palabuhanratu section; formerly docs/coastal.md) | Port inputs, basin Hs across breakwater crest heights |
| S9 | `docs/kb/design-waves.md`, `docs/kb/sites/pelabuhanratu.md` (formerly docs/design-waves.md) | Paired-run effect of tide/surge, tide-model disagreement |
| S10 | `docs/kb/sites/pelabuhanratu.md`, `docs/notes.md` | Port point correction (`PR 12`), bathymetry & storm caveats |
| S11 | `examples/pelabuhanratu_design.yaml` | Design-storm grids and output points |
| S12 | `swan-energy/pelabuhanratu/offshore/energy.txt`, `energy.md`, `energy.json` | Offshore wave power statistics and occurrence tables |
| S13 | `swan-energy/pelabuhanratu/results/energy_points.md`, `energy_maps.json`, `power_map_seasons_main_map.png` | Nearshore wave power and maps (`examples/pelabuhanratu_energy.yaml`) |
| S14 | `swan-coastal-impact/pelabuhanratu/longshore/longshore.md`, `longshore.json`, `longshore_map.png` | Longshore transport per station (`K = 2.27`), monthly/yearly rates, shoreline change. **Not archived:** the files at this path are an older run (`K = 2.33`, earlier station set); the `K = 2.27` run behind Section 10.1 is not archived, so `numcheck` cannot verify its numbers <!-- numcheck: stale S14 (K = 2.27 run not archived; archive holds the K = 2.33 run) --> |
| S15 | `swan-coastal-impact/pelabuhanratu/overtopping/overtopping.md`, `overtopping.json`, `examples/pelabuhanratu_structures.yaml` | Breakwater overtopping (Goda 2000 + EurOtop 2018), required crest bisection, crest sensitivity, beach run-up |
| S16 | `swan-coastal-impact/pelabuhanratu/stations/stations.json`, `stations.png`, `template.yaml` | Shore stations and harbour nest (`examples/pelabuhanratu_coast.yaml`). The archived stations file is the older station set (see S14) |
| S17 | `docs/kb/forcing.md`, `tests/fixtures/era5_spec_pratu_ref.json`, `scripts/compare_spectra.py` | Real CDS ERA5 2D-spectra check & paired SWAN comparison (28 Nov – 2 Dec 2017) |

*Table 13.1. Traceability register linking `[Sn]` tags to source artifacts.*

### Appendix B — Figures Index

- **Figure 1** (Section 5): `figures/fig2_altimetry_scatter.png` — SWAN & ERA5 vs IMOS altimetry [S2].
- **Figure 2** (Section 6): `figures/fig1_march2024_peak.png` — March 2024 event peak Hs & direction [S1].
- **Figure 3** (Section 7): `figures/fig3_port_return_levels.png` — Return levels at `PRATU_PORT` [S4].
- **Figure 4** (Section 8): `figures/fig4_still_water_level.png` — Extreme still water level at port [S6].
- **Figure 5** (Section 9): `figures/fig5_energy_scatter.png` — Offshore $H_s$–$T_e$ occurrence & energy [S12].
- **Figure 6** (Section 9): `figures/fig6_power_seasons.png` — Seasonal mean wave power maps [S13].
- **Figure 7** (Section 10): `figures/fig7_longshore.png` — Net longshore transport & shoreline change [S14].
- **Figure 8** (Section 10): `figures/fig8_overtopping.png` — Breakwater overtopping & crest sensitivity [S15].

### Appendix C — Reproduction Commands and Provenance

Commands executed in sequence (see `docs/cheatsheet.md`, sections 2, 9, 10, 16, and 17):

```bash
swanagent request examples/pelabuhanratu_nested.yaml -o runs/march2024
swanagent validate RUNDIR --era5 auto
python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 -o rec/
python scripts/design_waves.py offshore rec/ --lon 106.25 --lat -7.5 --template examples/pelabuhanratu_design.yaml -o runs/
python -m swanagent.tide --bbox 106.45 -7.05 106.6 -6.95 --start 2024-01-01 --end 2024-12-31T23 --kind htp -o tide/htp_2024.nc
python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg daily_maximum --start 1979 --end 2024 -o gtsm/
python scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon 106.54 --lat -6.9885
python -m swanagent batch runs/requests.txt -o runs/out
python scripts/design_waves.py nearshore runs/ -o runs/results --msl-runs old_runs/ --baseline old_runs/results/design.json
python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 --every 3 --vars te,tp,dir -o rec_energy/
python scripts/wave_energy.py offshore rec_energy/ rec/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template examples/pelabuhanratu_energy.yaml -o energy/
python -m swanagent batch energy/requests.txt -o energy/out
python scripts/wave_energy.py maps energy/ -o energy/results
python scripts/coastal_impact.py stations --template examples/pelabuhanratu_coast.yaml --nest pratu_harb --box 106.385 -7.125 106.595 -6.945 --spacing 1000 -o coast/
python scripts/wave_energy.py offshore rec/ rec_energy/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template coast/template.yaml -o coast/states
python -m swanagent batch coast/states/requests.txt -o coast/states/out --jobs 2 --threads 2
python scripts/coastal_impact.py longshore coast/states --stations coast/stations.json -o coast/longshore
python scripts/coastal_impact.py overtopping examples/pelabuhanratu_structures.yaml -o coast/overtopping
python scripts/compare_spectra.py --spec ERA5_SPEC.grib --era5 ERA5.nc --spec-run run_spec/ --param-run run_param/ -o compare_2017
```

*Prepared with `swan-agent` (model outputs and post-processing from `main` at commit `dee7873`, 12 December 2026; formatted with `docs/report_template.md`) and drafted with an AI assistant; all numbers were extracted from the source files in Appendix A and require review by a qualified engineer before use. Demonstration only, not for design.*
