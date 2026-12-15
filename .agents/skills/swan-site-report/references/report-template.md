---
title: "<Site>, <Region>: Metocean, Wave Climate, Design Conditions and Coastal Impact Report"
subtitle: "Formal site report prepared with swan-agent (<checked / not yet checked> against local measurements)"
site: "<Site name, coordinates>"
date: "<DD Month YYYY>"
status: "Draft model study — pending independent engineering review"
revision: "0.1"
prepared_by: "swan-agent"
reviewed_by: "Not reviewed"
---

<!--
Formal 13-section swan-agent site report skeleton.
Specification & standards mapping: docs/report_template.md
Worked example: docs/examples/pelabuhanratu/report.md

Rules:
1. Keep ALL 13 level-2 headings (## 1. Executive Summary through ## 13. Appendices) in order.
2. Never delete a section whose workflow was not run. Replace its body with:
   > **Status: Not assessed.** <Workflow not run / data unavailable; see Section 11.>
3. Tag every number and derived ratio with [Sn] pointing to Section 13 (Appendices).
4. Never fill missing values with guesses; mark any estimated geometry or sediment input GUESSED.
-->

| Field | Value |
|---|---|
| Site / Asset | `<Site name, asset, coordinates>` |
| Vertical Datum | `<e.g. MSL (1986-2005) / Chart Datum>` |
| Local Measurements | `<e.g. None — satellite altimetry only / Buoy ID, period>` |
| IEC 62600-101 Class | `<Class 1 Reconnaissance / Not assessed>` |
| Status / Revision | `<Draft model study, Rev 0.1 — Not reviewed by engineer>` |

## 1. Executive Summary

| Decision framing | Detail |
|---|---|
| Engineering question | `<One-sentence question from project-context.md>` |
| Decision supported | `<e.g. Go / no-go, option A vs B, crest elevation check, berth operability>` |
| Decision criterion | `<e.g. q <= 1 l/s/m (EurOtop Table 3.1) / Not specified>` |
| Answer & readiness | `<Direct answer citing [Sn]; state explicitly if GUESSED inputs or unassessed processes prevent a final decision.>` |

<3-5 sentences summarizing site exposure, methods, headline results, and critical gaps. Every value carries [Sn].>

| Quantity | Value | Source |
|---|---|---|
| Offshore Hs, 100-yr (ERA5 cell `<lat lon>`, `<years>`) | `<GEV> m GEV (90%: <lo-hi>) / <GPD> m GPD` (or `Not assessed`) | `[S]` |
| `<Main point>` Hs, 10-yr | `<GEV> / <GPD> m` (or `Not assessed`) | `[S]` |
| `<Main point>` Hs, 100-yr | `<GEV> (<lo-hi>) / <GPD> (<lo-hi>) m` (or `Not assessed`) | `[S]` |
| Largest `<main point>` Hs in SWAN storm runs | `<m> (<date>)` (or `Not assessed`) | `[S]` |
| Tide & surge effect on 100-yr Hs | `<%>` (or `Not assessed`) | `[S]` |
| Extreme still water level, 100-yr | `<+m> (90%: <lo-hi>) above <datum>` (or `Not assessed`) | `[S]` |
| Tidal planes (same datum) | `HAT, MHWS, MSL, LAT` (or `Not assessed`) | `[S]` |
| Validation skill (`<dataset>`, `<n>` pts) | `bias, RMSE, SI, r` (or `Not assessed`) | `[S]` |
| Mean wave power offshore (`<years>`) | `<kW/m>; <MWh/m/yr>; <min>-<max> kW/m` (or `Not assessed`) | `[S]` |
| Mean wave power nearshore (`<point>`) | `<kW/m> (<ratio> of offshore)` (or `Not assessed`) | `[S]` |
| Potential net longshore drift (`<reach>`) | `<Kamphuis> (<CERC>) 1000 m3/yr` (or `Not assessed`) | `[S]` |
| Shoreline change hotspots (one-line) | `<segment>: <m/yr>` (or `Not assessed`) | `[S]` |
| Overtopping (`<structure>`, 100-yr Hs at `<SWL>`) | `<q> l/s/m vs limit <..>` (or `Not assessed`) | `[S]` |
| Beach run-up (`<beach>`, 100-yr) | `R2 <m>; TWL <+m> vs <berm>` (or `Not assessed`) | `[S]` |

*Table 1.1. Headline summary across all workflows. Any workflow not executed is marked `Not assessed`.*

## 2. Site Description

<Geographic coordinates, coastal orientation, bathymetric setting, storm populations (directions, periods), key output points/assets and their depths, and the engineering questions addressed [S].>

| Point / Asset | Longitude / X | Latitude / Y | Depth (m) | Role | Source |
|---|---|---|---|---|---|
| `<NAME>` | | | | | `[S]` |

*Table 2.1. Key output points and coastal assets.*

## 3. Data Sources and QA

<Overview of bathymetry, wind/wave forcing, water-level models, satellite or in-situ observations, and structure/sediment data. List known offsets, QC rules, dropped records, and which parameters are GUESSED [S].>

| Category | Dataset / Source | Resolution / Period | Datum / Convention | QA Notes & Known Errors | Source |
|---|---|---|---|---|---|
| Bathymetry | `<GMRT / GEBCO / survey>` | | | | `[S]` |
| Wind & waves | `<ERA5 / WW3>` | | | | `[S]` |
| Tide & surge | `<STOFS / GTSM / gauge>` | | | | `[S]` |
| Observations | `<IMOS altimetry / buoy / None>` | | | | `[S]` |
| Structures / sediment | `<KKP / OSM / GUESSED>` | | | | `[S]` |

*Table 3.1. Data inventory and quality-assurance summary.*

## 4. Model Setup

<SWAN version, coordinate system, grid hierarchy, spectral grid (`mdc`, `msc`, frequency range), boundary types (parametric vs 2D spectra), physics (`GEN3`, breaking, friction, triads, diffraction, obstacles), water levels, currents, and nesting consistency checks [S].>

| Grid / Workflow | Coordinates | Extent | Resolution | Time Step / Mode | Physics & Forcing | Source |
|---|---|---|---|---|---|---|
| `<main / nest>` | | | | | | `[S]` |

*Table 4.1. Numerical model grid and physics configuration.*

- **Unmodelled processes / Not assessed:** `<e.g., Ambient currents, vegetation/mud/ice, wave setup on spherical grids, harbour resonance: Not assessed.>`

## 5. Calibration and Validation

> **Status: Not assessed.** `<Delete this banner when validation results are filled below; keep explicit sub-status for in-situ buoys if only altimetry was run.>`

- **In-situ buoy and tide-gauge calibration:** `<Not assessed — no local wave buoy or tide gauge record available, OR bias/RMSE/SI/r summary [S].>`
- **Satellite altimetry validation:** `<Missions, period, min coast distance, spin-up, QC flag, pass/point counts, SWAN vs ERA5 skill scores, excluded near-coast points, and large-swell behaviour [S].>`
- **Synthetic & benchmark checks:** `<Reference to swanagent bench / validate_coastal.py if applicable [S].>`

| Dataset | N points (passes) | Bias (m) | RMSE (m) | Scatter Index | Pearson r | Source |
|---|---|---|---|---|---|---|
| SWAN vs altimetry (offshore) | | | | | | `[S]` |
| ERA5 vs altimetry (offshore) | | | | | | `[S]` |
| In-situ wave buoy / tide gauge | `Not assessed` | `-` | `-` | `-` | `-` | `-` |

*Table 5.1. Model validation statistics.*

## 6. Wave Climate

> **Status: Not assessed.** `<Delete this banner when event hindcast or long-term wave climate results are filled below.>`

- **Long-term / seasonal climate:** `<Dominant swell and wind-sea populations, seasonal means, joint Hs-Tp/dir behaviour, operational thresholds [S].>`
- **Representative storm / event hindcast:** `<Peak offshore Hs and UTC time, attenuation to bay/coast/harbour points, Figure reference [S].>`
- **Harbour calmness (if applicable):** `<Basin Hs with and without breakwaters across plausible crest levels [S].>`

## 7. Extremes and Design Conditions

> **Status: Not assessed.** `<Delete this banner when extreme value analysis and design-storm results are filled below.>`

- **Offshore EVA:** `<Record length, completeness rule, POT threshold/declustering, GEV and GPD tail shape, 1–100 yr return levels with 90% bootstrap CIs [S].>`
- **Storm transfer & nearshore design waves:** `<Catalogue size, SWAN storms simulated, regression terms, leave-one-out scatter, largest simulated peak vs 100-yr level, water-level inclusion [S].>`

| Point | 1-yr (GEV) | 10-yr (GEV) | 50-yr (GEV) | 100-yr GEV (90% CI) | 100-yr GPD (90% CI) | Source |
|---|---|---|---|---|---|---|
| `<POINT>` | | | | | | `[S]` |

*Table 7.1. Design significant wave heights Hs (m) with 90% bootstrap confidence intervals.*

## 8. Water Levels

> **Status: Not assessed.** `<Delete this banner when tide, surge, and extreme still water level results are filled below.>`

- **Tidal regime & planes:** `<Form factor, main constituents, HAT, MHWS, MSL, MLWS, LAT relative to datum [S].>`
- **Storm surge & extreme SWL:** `<Median/max surge at storm peaks, 10/50/100-yr SWL with 90% CIs, model-to-model differences [S].>`
- **Wave–water level coupling & unassessed terms:** `<Paired-run effect on design Hs; state explicitly whether wave setup, ambient currents, seiches, and sea-level rise allowances are Not assessed [S].>`

## 9. Wave Energy Resource

> **Status: Not assessed.** `<Delete this banner when IEC TS 62600-101 wave energy resource results are filled below.>`

- **Assessment class & offshore resource (IEC TS 62600-101):** `<Class 1 reconnaissance; mean/median/P90 power, annual MWh/m/yr, seasonal & monthly range, CoV, dominant Hs-Te bins (0.5 m x 1 s), dominant direction, and whether J_theta_max / WEC AEP are Not assessed [S].>`
- **Nearshore resource & spatial maps:** `<Number of stationary SWAN states and energy coverage, nearshore point table, seasonal patterns [S].>`

| Point | Depth (m) | Mean P (kW/m) | Ratio vs Offshore | DJF | MAM | JJA | SON | MWh/m/yr | Source |
|---|---|---|---|---|---|---|---|---|---|
| `<POINT>` | | | | | | | | | `[S]` |

*Table 9.1. Mean omnidirectional wave power and seasonal distribution.*

## 10. Coastal Impact

> **Status: Not assessed.** `<Delete this banner when longshore transport and/or run-up & overtopping results are filled below.>`

### 10.1 Longshore Sediment Transport and Shoreline Change

- `<Coast reach, station spacing and contour depth; GUESSED vs measured D50, slope, berm; Kamphuis & CERC net/gross rates, seasonal peaks, convergence/divergence nodes, one-line shoreline hotspots, and non-sandy stretches [S].>`

| Station | Location | Coast faces (deg) | Net Kamphuis (1000 m3/yr) | Net CERC (1000 m3/yr) | Gross Kamphuis | Source |
|---|---|---|---|---|---|---|
| `<S0nn>` | | | | | | `[S]` |

*Table 10.1. Potential longshore sediment transport rates.*

### 10.2 Wave Run-up and Overtopping

- `<Structure type, orientation, GUESSED vs surveyed geometry, toe Hs & Tm-1,0, mean vs design-approach discharge q against EurOtop Tables 3.1-3.3 tolerable limits, crest sensitivity; Stockdon beach run-up R2 and Sallenger regime [S].>`

| Structure / Beach | Return Period | SWL (m) | Hm0 toe (m) | Freeboard (m) | Ru2% / R2 (m) | q design (l/s/m) & Limit | Source |
|---|---|---|---|---|---|---|---|
| `<NAME>` | | | | | | | `[S]` |

*Table 10.2. EurOtop (2018) overtopping and Stockdon (2006) run-up assessment.*

### 10.3 Cross-Shore Storm Erosion and Armour Stability

> **Status: Not assessed.** `<Cross-shore profile storm erosion and structural armour stability (Hudson / Van der Meer) were not computed in this study.>`

## 11. Assumptions, Limitations and Uncertainty

1. **Local measurements:** `<Presence/absence of buoy or tide-gauge records.>`
2. **Unsurveyed structure & sediment inputs:** `<List every GUESSED parameter and sensitivity range.>`
3. **Bathymetry & datum:** `<Source resolution, shoreline offset, datum assumptions.>`
4. **Inter-source disagreements:** `<Tide model spread, ERA5 vs altimetry in large swells.>`
5. **Forcing & unmodelled physics:** `<Parametric vs 2D spectra, no local wind/tide in stationary states, unassessed setup/currents/resonance.>`
6. **Extrapolation & empirical scatter:** `<Return period vs record length, no climate trend/SLR, transfer scatter, CERC/Kamphuis factor 2-5, EurOtop factor 2-3.>`
7. **Sections marked Not assessed:** `<Summary of any unassessed sections/sub-topics and what data/runs would close them.>`

## 12. References

1. `<Cite applicable standards (IEC TS 62600-101, ISO 19901-1, DNV-RP-C205, BS 6349-1-1, USACE EM 1110-2-1100, EurOtop 2018, Indonesian PUPR/SNI guidelines), software (SWAN 41.51), datasets (ERA5, GMRT/GEBCO, IMOS, STOFS, GTSM), and empirical methods used.>`

## 13. Appendices

### Appendix A — Source Register

| Tag | File | What it gives |
|---|---|---|
| S1 | `<path>` | `<description>` |

*Table 13.1. Source file traceability register.*

### Appendix B — Figures

<Place numbered figures here (or inline in Sections 4-10 and list them in an index here).>

### Appendix C — Reproduction Commands and Provenance

```bash
<exact commands run, from docs/cheatsheet.md>
```

*Prepared with `swan-agent` (commit `<hash>`); numbers were extracted from the source files in Appendix A and require review by a qualified coastal/metocean engineer before design use.*
