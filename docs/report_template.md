# Formal Site Report Specification (`swan-site-report`)

This document is the standards-annotated specification for formal `swan-agent` site reports.
It defines the mandatory 13-section structure, the regulatory/technical content required under
seven coastal, maritime, and marine-energy standards, the exact `swan-agent` output files
that populate each section, and the mandatory `"Not assessed"` reporting rule.

- **Fill-in-the-blanks skeleton:** `.agents/skills/swan-site-report/references/report-template.md`
  (identical 13 level-2 headings in identical order, kept lean and self-contained for AI assistants).
- **Worked example:** `docs/examples/pelabuhanratu/report.md` and `docs/examples/pelabuhanratu/report.pdf`.
- **Renderer & validator:** `python scripts/render_report.py REPORT.md -o OUTDIR`
  (supports `--check`, `--strict`, `--fill-missing`, `--scaffold`).

## General Rules

1. **All 13 sections are mandatory.** Every section (`## 1. Executive Summary` through
   `## 13. Appendices`) must appear in the exact order below. Never delete a section because
   a workflow was not run.
2. **Mandatory `"Not assessed"` policy.** Any section (or required sub-topic inside a section)
   lacking model runs, measurements, or data must remain in place and state `Not assessed` with
   a concrete one-line reason (e.g., `> **Status: Not assessed.** Workflow not run in this study.`
   or `No in-situ wave buoy record was available; local calibration is **Not assessed**.`).
3. **Traceability (`[Sn]` tags).** Every quantitative claim, table value, and derived ratio
   carries a source tag `[S1]`, `[S2]`, ... pointing to Section 13 (Appendices), which lists the
   exact `swan-agent` output file or reference document and the reproduction commands.
4. **Verification honesty.** Clauses marked `[unverified]` in the standards matrix below were
   identified from public table-of-contents summaries or secondary citations rather than full-text
   inspection of paywalled standards or full Indonesian ministry PDFs; confirm exact sub-clause
   wording against the authoritative standard before formal regulatory sign-off.

---

## Standards Coverage & Verification Matrix

| Standard | Edition / Year | Scope Covered in Report | Clauses / Chapters Cited | Verification Status |
|---|---|---|---|---|
| **IEC TS 62600-101** | Ed. 1 (2015) / Ed. 2 (2024) | Wave energy resource assessment & characterization | Cl. 5 (Assessment classes 1–3), Cl. 6 (Study planning & data collection), Cl. 7 (Numerical modelling & validation), Cl. 8 (Resource characterization: $H_{m0}$–$T_e$ scatter $\le 0.5\text{ m} \times 1.0\text{ s}$, $J$, $J_{\theta,\max}$, monthly/annual stats), Cl. 9 (AEP estimation, 2024 ed.), Cl. 10 (Reporting & archiving), Annexes (uncertainty) | Core clause structure verified via standards abstracts; exact internal sub-clause numbers and normative wording `[unverified — paywalled]` |
| **ISO 19901-1** | 2015 | Metocean design & operating considerations (offshore/nearshore) | Cl. 5 (5.1–5.10: parameters, 5.4 database, 5.5 storm types, 5.6 directionality, 5.7 extremes, 5.8 fatigue/normal ops, 5.9–5.10 short/medium-term ops), Cl. 6 (Water depth, tides & storm surges), Cl. 7 (Wind), Cl. 8 (Waves), Cl. 9 (Currents), Cl. 10 (Other environmental factors), Cl. 11 (11.1–11.4 Data collection), Annex A (A.5–A.11 guidance), Annex G (Southern East Asian Sea) | Top-level TOC and Cl. 5 / Cl. 11 titles verified; exact reporting checklist text inside Cl. 5–11 and Annex A `[unverified — paywalled]` |
| **DNV-RP-C205** | 2021 (rev.) | Environmental conditions and environmental loads | Sec. 3 (Waves: 3.1 regular, 3.2 irregular spectra & spreading, 3.3 kinematics, 3.4 shallow-water transformation & breaking, 3.5 short-/long-term statistics & extremes, 3.6 joint environmental models & contours, 3.7 design sea states), Sec. 4 (4.1 currents, 4.2 tides HAT/LAT/MSL, storm surges, HSWL/LSWL, sea-level rise) | Section 3 & 4 structure verified from public summaries; sub-clause numbers below `x.y` `[unverified — confirm against full PDF]` |
| **BS 6349-1-1** | 2013 | Maritime works: planning and design for operations | Sec. 2 (The maritime environment): Cl. 4 (Environmental considerations), Cl. 6 (Metocean data acquisition), Cl. 8 (Water levels: tides, surges, seiches, SLR), Cl. 9 (Currents), Cl. 10 (Waves: transformation & extremes), Annex B (Metocean data acquisition), Annex E (Acceptable wave conditions for moored vessels) | Section 2 clause titles & Annexes B, E verified from TOC summaries; internal sub-clause numbering `[unverified — paywalled]` |
| **USACE EM 1110-2-1100** | 2002–2011 (CEM) | Coastal Engineering Manual (hydrodynamics, sediment, structures) | Part II (Ch. II-1 Wave Mechanics, II-2 Meteorology & Wave Climate, II-3 Nearshore Waves, II-4 Surf Zone Hydrodynamics, II-5 Water Levels & Long Waves, II-7 Harbor Hydrodynamics, II-8 Hydrodynamic Analysis & Design Conditions), Part III (Ch. III-1 Sediment Properties, III-2 Longshore Sediment Transport / eq. III-2-7 CERC, III-3 Cross-Shore), Part VI (Ch. VI-2 Structure Types, VI-3 Site-Specific Design Conditions, VI-5 Fundamentals of Design, VI-6 Reliability-Based Design) | Part/Chapter structure verified; eq. III-2-7 verified in `docs/coastal-impact.md`; fine subsection/DAR checklist clauses `[unverified]` |
| **EurOtop** | 2nd Ed. (2018) | Wave run-up and overtopping of sea defences and structures | Ch. 1 (Introduction & principles), Ch. 2 (Water levels, $H_{m0}$, $T_{m-1,0}$, foreshores), Ch. 3 (Hazards & tolerable overtopping, Tables 3.1–3.4), Ch. 4 (Assessment methods: mean/deterministic design & uncertainty), Ch. 5 (Dikes/slopes: eq. 5.1–5.2, 5.10–5.13, 5.29), Ch. 6 (Rubble mounds: Table 6.2, eq. 6.5, 6.8, 6.9), Ch. 7 (Vertical walls: eq. 7.1), Ch. 8 (Case studies) | Chapter titles verified; eq. 5.1–5.2, 5.10–5.13, 5.29, 6.5, 6.8, 6.9, 7.1 and Tables 3.1–3.4, 6.2 verified in `src/swanagent/overtopping.py`; other sub-sections `[unverified]` |
| **Indonesian PUPR / SNI** | 2010–2021 | Indonesian coastal protection, port planning & hydro-oceanographic surveys | Permen PUPR No. 09/PRT/M/2010 (Pedoman Pengamanan Pantai), SE Menteri PU No. 07/SE/M/2010 (Pelaksanaan Konstruksi Bangunan Pengaman Pantai), SE Menteri PU No. 01/SE/M/2011 (Operasi & Pemeliharaan), SE Dirjen SDA No. 11/SE/D/2021 (Pedoman Kriteria Perencanaan Pengaman Pantai: SID/DED), Pd T-26-2004-A (pengamatan pasang surut papan duga), SNI 7646:2010 (Survei Hidrografi Singlebeam), SNI 7988:2014 (Survei Batimetri Multibeam), SNI 7963:2013 (Pengamatan Pasang Surut) | Regulation/circular numbers and titles cross-checked via public summaries; exact internal *bab/pasal* clauses and SNI 7963:2013 edition/clauses `[unverified — full Indonesian texts not directly inspected]` |

---

## 1. Executive Summary

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.2–5.3 (metocean criteria summary) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 5 & Cl. 10 (assessment class declaration and headline resource summary) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 4 & Cl. 6 (project decision summary) `[unverified — paywalled]`.
  - SE Dirjen SDA No. 11/SE/D/2021 (SID/DED design criteria summary) `[unverified — full text not inspected]`.
- **Required content:**
  - Document-control metadata block: site name, coordinates, study status (`Draft model study` vs `Reviewed`), assessment class/purpose, local measurement availability, vertical datum, and review/approval sign-off status.
  - Headline **Key Numbers** table summarizing: offshore & nearshore 10-yr and 100-yr $H_s$ (with 90% intervals), largest simulated storm peak, tide/surge sensitivity, extreme still water level (100-yr) and tidal planes (HAT, MHWS, MSL, LAT), validation skill (bias, RMSE, SI, $r$), offshore/nearshore mean wave power ($P$) and annual energy, net/gross longshore drift and hotspots, and structure overtopping ($q$) / beach run-up ($R_{2\%}$) vs tolerable limits.
  - Concise 3–5 sentence synthesis of site exposure, key findings, and critical data gaps.
- **Filled by `swanagent` outputs:**
  - `offshore/offshore.txt`, `offshore/offshore.json`
  - `results/design_hs.md`, `results/design.json` (`points`, `storm_peaks_swan`)
  - `water_levels.md`, `water_levels.json` (`tide_levels`, `return_levels`)
  - `validation/altimetry.md`, `validation/stats.json`
  - `energy/offshore/energy.txt`, `energy/offshore/energy.json`, `energy/results/energy_points.md`, `energy/results/energy_maps.json`
  - `coast/longshore/longshore.md`, `coast/longshore/longshore.json`, `coast/overtopping/overtopping.md`, `coast/overtopping/overtopping.json`
- **If not assessed:** Any row in the Key Numbers table whose workflow was not run must remain in the table with `Not assessed` and the reason (rather than deleting the row or guessing a value).

---

## 2. Site Description

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.1, Cl. 5.5 (storm types in a region), Cl. 6.1, Annex G (Southern East Asian Sea, where applicable) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 6 & Cl. 10 (study area coordinates, boundary map, depth, seabed/coastal features, assessment class) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 4 (environmental context and project operations) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part II Ch. II-2 & Ch. II-3; Part VI Ch. VI-3 (site-specific conditions) `[unverified]`.
  - Permen PUPR No. 09/PRT/M/2010 & SE Dirjen SDA No. 11/SE/D/2021 (coastal boundary and asset context) `[unverified]`.
- **Required content:**
  - Geographic location (country/region, bounding coordinates, coastal orientation, fetch/exposure to ocean basins).
  - Bathymetric setting (shelf slope, deep bays, reefs, shoals, dredged channels/basins) and key coastal or harbour assets (`POINTS` coordinates and water depths).
  - Regional meteorological/storm regimes (e.g., swell vs monsoon/cyclone wind-sea populations, dominant seasons, peak periods, directions).
  - Engineering questions the study answers (operational calmness, 10/50/100-yr design loads, wave energy potential, sediment budget, overtopping/flooding).
- **Filled by `swanagent` outputs:**
  - Site request YAML (`examples/*.yaml` or user request: `coordinates`, `domain`, `points`, `nests`, `obstacles`)
  - `summary.md` / `swanagent summary RUNDIR` / `outcome.json` (point coordinates and depths `DEP`)
  - `offshore/storm_catalogue.csv` and `offshore/offshore.json` (storm populations: directions, peak periods, wind speeds)
  - `docs/notes.md` and `docs/coastal.md` (site history, asset coordinates, point corrections)
- **If not assessed:** Mandatory section; provide geographic coordinates and study scope from the site request even if downstream workflows were not run, and mark unassessed sub-topics (e.g., geotechnical seabed characterisation) `Not assessed`.

---

## 3. Data Sources and QA

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.4 (metocean database), Cl. 11 (11.1–11.4 data collection, instrumentation, quality control, gap handling) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 6 & Cl. 10 (bathymetry, wave databases, measurement campaign metadata, recovery rates, QA/QC) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 6 & Annex B (metocean data acquisition, duration, spatial/temporal variability) `[unverified — paywalled]`.
  - DNV-RP-C205 Sec. 3.5 & Sec. 4.2 (data quality, datum consistency) `[unverified]`.
  - SNI 7646:2010 (Singlebeam hydrographic survey), SNI 7988:2014 (Multibeam bathymetry / IHO S-44), Pd T-26-2004-A & SNI 7963:2013 (tide gauge observation) `[unverified — confirm Indonesian texts]`.
- **Required content:**
  - Inventory table of every dataset used: variable, source, spatial/temporal resolution, record period, coordinate/vertical datum, license/citation, and known errors or offsets.
  - Bathymetry QA: source (GMRT, GEBCO + TID codes, or local sounding), shoreline offset against OpenStreetMap/imagery, spike fills, dredged basin/channel edits, and datum assumptions (e.g. MSL vs LWS/Chart Datum).
  - Forcing & water-level QA: ERA5 (ARCO vs CDS 2D spectra) or WW3 spectral conversions; NOAA STOFS `htp`/`cwl` offsets and dropped bad days; GTSM reanalysis coverage and station agreement.
  - In-situ and remote-sensing observations QA: buoy/tide-gauge records (or explicit statement of absence), IMOS satellite altimetry QC flags (`flag=1`), minimum coast distance (`15 km`), and spin-up exclusion (`12 h`).
  - Structure & sediment input QA: explicitly list which geometry/sediment parameters are surveyed/published vs `GUESSED`.
- **Filled by `swanagent` outputs:**
  - `report.txt` and `outcome.json` (request inputs, bathymetry edits, `assumption:` lines)
  - `validation/altimetry.md`, `validation/stats.json`, `validation/colocated.csv` (excluded/near-coast counts, QC flags)
  - `water_levels.md`, `water_levels.json` (`tide_source`, `station`, `check` comparing STOFS vs GTSM)
  - `coast/overtopping/overtopping.md`, `coast/longshore/longshore.md` (explicit `GUESSED` input lists)
  - `docs/notes.md` (known source limits, GMRT shoreline offsets, STOFS May 2024 broken-tide days)
- **If not assessed:** Mark any unacquired category (e.g., in-situ wave buoy, ADCP current meter, grab-sample $D_{50}$, or bathymetric multibeam survey) explicitly as `Not assessed` with its impact on uncertainty.

---

## 4. Model Setup

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 7 (numerical modelling: grids, boundary conditions, wind forcing, physics, spectral discretization) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 10 (shallow-water wave transformation: refraction, shoaling, bed friction, diffraction, breaking) `[unverified — paywalled]`.
  - DNV-RP-C205 Sec. 3.2 (wave spectra & directional spreading) & Sec. 3.4 (shallow water transformation & breaking) `[unverified]`.
  - USACE EM 1110-2-1100 Part II Ch. II-3 & Ch. II-7 (nearshore waves & harbour diffraction) `[unverified]`.
  - SE Dirjen SDA No. 11/SE/D/2021 (numerical wave transformation setup for SID/DED) `[unverified]`.
- **Required content:**
  - Model software & exact version (e.g., SWAN 41.51 via `swan-agent` + `swangen`).
  - Domain & grid hierarchy table: grid name, coordinate system (spherical/Cartesian/curvilinear/unstructured), extent/origin, cell spacing ($\Delta x, \Delta y$ in deg and m), and wavelength-to-cell ratio ($L/\Delta x$ near structures).
  - Spectral grid (`mdc` directional bins, `msc` frequency bins, $f_{\min}$–$f_{\max}$) and numerical scheme (`PROP BSBT` vs higher-order, stationary under-relaxation, Courant check, spin-up duration).
  - Boundary forcing & wind: parametric JONSWAP/TPAR vs 2D spectra (`era5_spectra` / `ww3`), open sides, directional spreading, wind input.
  - Physical parameterizations: generation (`GEN3` Westhuysen vs Komen), quadruplets, triads, depth-induced breaking ($\gamma$), bottom friction (JONSWAP/Madsen/Collins), diffraction (`DIFFRAC` + smoothing), obstacles (`OBSTACLE` transmission/reflection), water levels, ambient currents, vegetation/mud/ice, and wave setup (if enabled).
  - Nesting configuration (`NGRID`/`NESTOUT` or `SPECOUT`) and `nest_boundary` consistency checks.
- **Filled by `swanagent` outputs:**
  - Generated `.swn` file(s) (`<name>.swn`) and `report.txt` / `outcome.json` (`spec`, `assumptions`, `checks` including `nest_boundary`, `dry_points`, `obstacle:*`)
  - Request YAML (`examples/*.yaml`)
  - `scripts/design_waves.py` / `scripts/wave_energy.py` / `scripts/coastal_impact.py` batch configurations (`states.json`, `stations.json`, `template.yaml`)
- **If not assessed:** If no SWAN run was executed (e.g., offshore ERA5 statistical screening only), mark SWAN model setup `Not assessed` and document the offshore dataset cell and analysis parameters instead; mark unactivated physics (e.g., currents, vegetation, mud, wave setup) explicitly `Not assessed`.

---

## 5. Calibration and Validation

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 7 & Cl. 10 (model calibration and validation metrics against measurements; benchmark skill) `[unverified — paywalled]`.
  - ISO 19901-1:2015 Cl. 5.4 & Cl. 11 (validation of hindcast databases against measured data) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 6 (calibration against site measurements or regional hindcast checks) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part II Ch. II-8 & Part VI Ch. VI-3 `[unverified]`.
- **Required content:**
  - **In-situ wave & water-level calibration:** comparison against site wave buoys, ADCPs, or tide gauges (bias, RMSE, SI, $r$, symmetric slope) — or explicit `Not assessed` statement if none exist.
  - **Satellite altimetry validation:** mission list, time window, QC filter (`flag=1`), coast buffer (`min_coast_km`), spin-up skipped, number of passes & colocated points, and summary table comparing SWAN vs forcing (ERA5) for `bias`, `RMSE`, `SI`, Pearson `r`, and symmetric slope; separate reporting of excluded near-coast points (`< 15 km`) and peak-swell under/over-estimation.
  - **Synthetic coastal & test-bench verification:** `swanagent bench` (PASS/WARN/FAIL counts vs buoys/references) and `validate_coastal.py` (transmission, reflection, diffraction, setup tolerances) supporting model physics reliability.
  - **Model sensitivity checks:** tide A/B comparison (`compare_tide.py`), 2D spectra vs parametric boundary check (`compare_spectra.py`), and nest-boundary consistency (`nest_boundary`).
- **Filled by `swanagent` outputs:**
  - `validation/altimetry.md`, `validation/stats.json` (overall, per-mission, near-coast metrics), `validation/colocated.csv`, `validation/altimetry_scatter.png`, `validation/altimetry_tracks.png`, `validation/altimetry_passes.png`
  - `docs/benchmarks.md` and `swanagent bench` `outcome.json` / `report.txt`
  - `docs/coastal.md` and `scripts/validate_coastal.py` output (`coastal_validation.png`)
  - `scripts/compare_tide.py`, `scripts/compare_spectra.py`, `scripts/compare_obstacles.py` outputs
- **If not assessed:** If neither altimetry nor buoy validation was run, mark the entire section `Not assessed`; if only altimetry was run without local buoys, state `In-situ buoy/gauge calibration: Not assessed (no local instruments available)` while reporting the offshore altimetry statistics.

---

## 6. Wave Climate

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.6 (directionality), Cl. 5.8 (normal/operational conditions & fatigue scatter), Cl. 5.9–5.10 (short/medium-term activities), Cl. 8 (waves) `[unverified — paywalled]`.
  - DNV-RP-C205 Sec. 3.2 (spectra), Sec. 3.5 (short-/long-term wave statistics, scatter diagrams, marginal distributions) `[unverified]`.
  - BS 6349-1-1:2013 Cl. 10 & Annex E (operational wave climate, downtime/operability, moored vessel thresholds) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part II Ch. II-2 & Ch. II-3 (wave climate and nearshore transformation) `[unverified]`.
- **Required content:**
  - **Normal/operational wave climate:** long-term mean, median, and percentile $H_s$, $T_p$/$T_e$, directional roses/sectors, and seasonal/monthly variability (e.g., monsoon regimes) offshore and at coastal points.
  - **Joint wave height–period & directional characteristics:** summary of dominant sea-state populations (e.g., swell vs wind sea), $H_s$–$T_e$ / $H_s$–$T_p$ occurrence distribution, and exceedance probabilities (weather windows / operational thresholds).
  - **Representative event / storm hindcast:** spatial transformation from offshore to bay/coast/harbour points ($H_s$ attenuation ratios, peak periods, directions, peak UTC timestamps) and map/time-series/spectra figures.
  - **Harbour / lee calmness (where applicable):** operational/design wave height inside basins with and without breakwaters across plausible crest/geometry bounds.
- **Filled by `swanagent` outputs:**
  - `summary.md` / `swanagent summary RUNDIR`, `report.txt`, `outcome.json`
  - `figures/hs_map_peak.png`, `figures/hs_map_max.png`, `figures/hs_map_nested.png`, `figures/timeseries.png`, `figures/spectra_polar.png`, `figures/spectrogram.png`, `figures/obstacles_zoom.png`
  - `energy/offshore/energy.txt`, `energy/offshore/energy.json` (monthly/seasonal stats, exceedance, directional distribution, $H_s$–$T_p$ / $H_s$–$T_e$ occurrence)
  - `docs/coastal.md` (harbour basin calmness tables)
- **If not assessed:** Mark `Not assessed` if neither an event hindcast nor a long-term climate record was processed; mark operational downtime / persistence windows `Not assessed` if threshold downtime durations were not computed.

---

## 7. Extremes and Design Conditions

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.5 (storm types), Cl. 5.6 (directionality), Cl. 5.7 (extrapolation to extreme and abnormal conditions), Cl. 8 (extreme waves & crest elevations) `[unverified — paywalled]`.
  - DNV-RP-C205 Sec. 3.5 (extreme individual waves $H_{\max}$, crest height), Sec. 3.6 (joint environmental models & environmental contours), Sec. 3.7 (design sea states for ULS/FLS/ALS) `[unverified]`.
  - BS 6349-1-1:2013 Cl. 10 (extreme wave analysis for 50-yr/100-yr return periods) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part II Ch. II-8 & Part VI Ch. VI-3 / VI-5 / VI-6 `[unverified]`.
  - SE Dirjen SDA No. 11/SE/D/2021 (design wave height $H_s$ for coastal protection return periods) `[unverified]`.
- **Required content:**
  - **Offshore extreme value analysis (EVA):** record duration, completeness rule ($\ge 80\%$ hours/year), declustering rules (POT min gap, threshold rate & threshold stability check), fitted distributions (GEV on annual maxima and GPD on POT), shape parameter behavior (bounded vs unbounded), and offshore return levels (1-, 10-, 50-, 100-yr) with **confidence intervals** (90% bootstrap).
  - **Offshore-to-nearshore storm transfer:** catalogue size, number/selection of SWAN storms run, transfer regression formulation, $R^2$ and leave-one-out scatter, noisy-replicate pooling rationale, and comparison between largest simulated SWAN storm peak and extrapolated 100-yr value.
  - **Nearshore design wave table:** return-period $H_s$ (1-, 10-, 50-, 100-yr) with **confidence intervals** (90% bootstrap) for both GEV and GPD at every key output point, associated $T_p$ and direction, and explicit statement of whether tide and surge were included (and paired-run water-level effect).
- **Filled by `swanagent` outputs:**
  - `offshore/offshore.txt`, `offshore/offshore.json` (`record_years`, `storms`, `selected`, `offshore.gev`, `offshore.gpd`, `stability`), `offshore/storm_catalogue.csv`, `offshore/offshore_return_levels.png`
  - `results/design_hs.md`, `results/design_hs.csv`, `results/design.json` (`points.<POINT>.gev/gpd.return_levels` with `level`/`lower`/`upper`, `storm_peaks_swan`, `transfer`, `water_level`)
  - `results/return_levels_<point>.png`, `results/transfer_fit.png`, `results/water_level_response.png`
- **If not assessed:** Mark `Not assessed` if extreme value analysis (`swanagent.extremes` / `scripts/design_waves.py`) was not run; mark environmental contours (`DNV-RP-C205 Sec. 3.6`) or directional-sector extremes `Not assessed` if only omnidirectional univariate $H_s$ EVA was run.

---

## 8. Water Levels

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 6 (water depth, astronomical tides, storm surges, seiches, subsidence/sea-level rise) `[unverified — paywalled]`.
  - DNV-RP-C205 Sec. 4.2 (tides HAT/LAT/MSL, positive/negative storm surges, HSWL/LSWL, combined water levels, climate change SLR allowances) `[unverified]`.
  - BS 6349-1-1:2013 Cl. 8 (astronomical tides MHWS/MLWS/MHWN/MLWN, storm surges, seiches/resonance, long-term SLR) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part II Ch. II-4 (wave setup), Ch. II-5 (tides, storm surges, seiches), Ch. II-7 (harbour resonance) `[unverified]`.
  - Permen PUPR No. 09/PRT/M/2010, SE Dirjen SDA No. 11/SE/D/2021, Pd T-26-2004-A, SNI 7963:2013 (HWS/LWS tidal datums and extreme coastal water levels) `[unverified]`.
- **Required content:**
  - **Vertical datum & tidal characterization:** reference datum (e.g. MSL 1986–2005 vs local Chart Datum), tide form factor, major harmonic constituents (e.g. $M_2, S_2, K_1, O_1$), and tidal levels (HAT, MHWS, MSL, MLWS, LAT).
  - **Storm surge & extreme still water level (SWL):** surge source, median and maximum storm-peak surge, extreme SWL return levels (e.g., 10-, 50-, 100-yr with 90% confidence intervals), and spatial/model differences (e.g. STOFS vs GTSM).
  - **Wave–water level interaction:** paired-run effect of tide + surge on nearshore design $H_s$, depth-limited sensitivity by depth band.
  - **Wave setup, currents, seiches, and sea-level rise:** explicitly state whether wave setup (`SETUP`), ambient currents (`VEL`), harbour resonance/seiches, and projected sea-level rise allowances were included or are **Not assessed**.
- **Filled by `swanagent` outputs:**
  - `water_levels.md`, `water_levels.json` (`tide_levels`, `return_levels`, `storm_wl_summary`, `check`), `still_water_level_return_levels.png`
  - `results/design_hs.md`, `results/water_level_response.png` (paired-run water-level sensitivity)
  - `scripts/compare_tide.py` outputs (`tide_compare/`)
  - SWAN `SETUP` / `VEL` table columns and `figures/setup_map.png` (when run on Cartesian grids)
- **If not assessed:** Mark the section `Not assessed` if constant MSL (`0 m`) was used without tide/surge analysis; explicitly mark unmodelled components (e.g. wave setup on spherical grids, ambient currents, sea-level rise allowances) as `Not assessed`.

---

## 9. Wave Energy Resource

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 5 (Resource assessment class: Class 1 reconnaissance, Class 2 feasibility, Class 3 design) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 8 (Resource characterization: sea states, $H_{m0}$–$T_e$ scatter tables with bin sizes $\le 0.5\text{ m} \times 1.0\text{ s}$, omnidirectional wave power $J$, maximum directionally resolved wave power $J_{\theta,\max}$, directional distributions, monthly/annual CDFs and means) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 9 (Annual Energy Production / AEP estimation in 2024 ed.) & Cl. 10 (Reporting deliverables & archiving) `[unverified — paywalled]`.
- **Required content:**
  - **Assessment class & methodology:** declare IEC 62600-101 class (typically Class 1 reconnaissance for ERA5 + stationary SWAN sea-state transfer without site buoy calibration), seawater density ($\rho = 1025\text{ kg/m}^3$), energy period definition ($T_e = T_{m-1,0}$), and number/coverage of SWAN transfer states.
  - **Offshore resource statistics:** mean, median, P10, P90, P99 omnidirectional wave power ($\text{kW/m}$), annual gross energy ($\text{MWh/m/yr}$), monthly/seasonal means (DJF, MAM, JJA, SON), seasonal index, inter-annual variability (CoV of annual means, min–max year), and historical linear trend (descriptive).
  - **IEC 62600-101 scatter & directional deliverables:** $H_s$–$T_e$ occurrence ($\text{h/yr}$) and energy ($\text{MWh/m/yr}$) scatter summary ($0.5\text{ m} \times 1.0\text{ s}$ bins), dominant sea-state bins, directional energy rose (16 sectors), power-weighted mean direction, and whether $J_{\theta,\max}$ / spectral width $\epsilon_0$ / device AEP (`energy.device_yield`) were evaluated.
  - **Nearshore resource transfer & spatial maps:** per-point table (depth, mean $P$, transmission ratio vs offshore, seasonal means, annual $\text{MWh/m/yr}$) and seasonal/annual power maps (`power_map_seasons_*.png`).
- **Filled by `swanagent` outputs:**
  - `energy/offshore/energy.txt`, `energy/offshore/energy.md`, `energy/offshore/energy.json`
  - `energy/offshore/occurrence_hs_te.png`, `occurrence_hs_tp.png`, `monthly_power.png`, `exceedance.png`, `directional_rose.png`
  - `energy/states.json`, `energy/results/energy_points.md`, `energy/results/energy_maps.json`, `energy/results/power_map_seasons_*.png`
- **If not assessed:** Mark the entire section `Not assessed` if `scripts/wave_energy.py` / `swanagent.energy` was not run; if run without a WEC power matrix or directional $J_{\theta,\max}$, mark `AEP / device yield` and `J_theta_max` explicitly `Not assessed`.

---

## 10. Coastal Impact

- **Standards & clauses:**
  - USACE EM 1110-2-1100 Part III Ch. III-1 (sediment properties), Ch. III-2 (longshore sediment transport, CERC eq. III-2-7 verified in `docs/coastal-impact.md`), Ch. III-3 (cross-shore transport) `[ch. titles & eq. III-2-7 verified; other sub-clauses unverified]`.
  - USACE EM 1110-2-1100 Part II Ch. II-4 (run-up) & Part VI Ch. VI-2, VI-5 (coastal structure design & overtopping) `[unverified]`.
  - EurOtop (2018, 2nd Ed.) Ch. 2 ($H_{m0}$, $T_{m-1,0}$ at toe), Ch. 3 (tolerable overtopping, Tables 3.1–3.4 verified in `src/swanagent/overtopping.py`), Ch. 4 (mean vs design/assessment approach), Ch. 5 (dikes/slopes eq. 5.1–5.2, 5.10–5.13, 5.29 verified), Ch. 6 (rubble mounds Table 6.2, eq. 6.5, 6.8, 6.9 verified), Ch. 7 (vertical walls eq. 7.1 verified).
  - SE Menteri PU No. 07/SE/M/2010 & SE Dirjen SDA No. 11/SE/D/2021 (coastal protection structures, sediment drift, crest elevation & overtopping criteria) `[unverified]`.
- **Required content:**
  - **10.1 Longshore sediment transport & shoreline change:** coastal reach definition, station spacing and depth (`10 m` contour, $\ge 2$ cells offshore), explicit measured vs `GUESSED` inputs ($D_{50}$, beach slope $m_b$, berm height $B$), Hallermeier closure depth $D_c$, net and gross annual transport (Kamphuis 1991 & CERC upper bound), dominant drift directions, seasonal peaks, inter-annual spread, convergence/divergence nodes, one-line shoreline change hotspots, and non-sandy stretches (rocky headlands, seawalls, river mouths, harbour moles) where potential rates do not apply.
  - **10.2 Wave run-up & overtopping (structures and beaches):** for each structure, type (`rubble_mound`, `slope`, `vertical`), orientation, explicit measured vs `GUESSED` geometry (crest, toe depth, slope, crest width, armour $\gamma_f$), shoaled/depth-limited toe $H_{m0}$ and $T_{m-1,0}$, freeboard $R_c$, $R_{u2\%}$, mean and design-approach discharge $q$ ($\text{l/s/m}$) vs EurOtop Tables 3.1–3.4 tolerable limits, and crest-level sensitivity ($\pm 1.5\text{ m}$). For beaches, Stockdon (2006) $R_2$, total water level ($\text{SWL} + R_2$), and Sallenger (2000) impact regime (`swash`, `collision`, `overwash`).
  - **10.3 Cross-shore storm erosion & armour stability:** explicitly evaluate or mark `Not assessed` (neither cross-shore profile evolution nor Hudson/Van der Meer armour sizing is computed by `swanagent`).
- **Filled by `swanagent` outputs:**
  - `coast/stations.json`, `coast/stations.png`, `coast/template.yaml`
  - `coast/longshore/longshore.md`, `coast/longshore/longshore.json`, `coast/longshore/longshore_map.png`, `coast/longshore/longshore_monthly.png`, `coast/longshore/longshore_profile.png`
  - `coast/overtopping/overtopping.md`, `coast/overtopping/overtopping.json`, `coast/overtopping/overtopping_<structure>.png`, `coast/overtopping/runup_<beach>.png`
- **If not assessed:** Mark the entire section `Not assessed` if `scripts/coastal_impact.py` was not run, or mark whichever sub-section (`10.1` longshore, `10.2` overtopping/run-up, `10.3` cross-shore/armour stability) was omitted as `Not assessed`.

---

## 11. Assumptions, Limitations and Uncertainty

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 10 & Annexes (measurement and numerical uncertainty quantification and propagation) `[unverified — paywalled]`.
  - EurOtop (2018) Ch. 4 (model uncertainty $\sigma'$, mean vs design approach, input sensitivity) `[chapter verified; sub-clauses unverified]`.
  - ISO 19901-1:2015 Cl. 5.2–5.4 & Cl. 5.7 (expert interpretation, database limits, extrapolation uncertainty) `[unverified — paywalled]`.
  - USACE EM 1110-2-1100 Part VI Ch. VI-6 (reliability and parameter uncertainty) `[unverified]`.
- **Required content:**
  - Numbered, concrete list covering:
    1. Local in-situ wave/tide measurements (presence or absence) and spatial coverage of satellite checks.
    2. Unsurveyed / `GUESSED` structure geometry (crest elevation, toe depth, as-built basin depths, armour roughness) and sediment parameters ($D_{50}$, beach slope, berm/dune height).
    3. Bathymetry source resolution and coastline offset (e.g., GMRT vs OpenStreetMap).
    4. Inter-source disagreements with quantified magnitude (e.g., STOFS vs GTSM tide amplitude/phase, ERA5 vs altimetry in large swell).
    5. Spectral/boundary simplification (parametric JONSWAP vs 2D spectra; missing local wind/tide in stationary sea-state libraries).
    6. Statistical extrapolation horizon ($T / \text{record years}$), stationarity assumption (no climate trend/SLR), and empirical formula scatter (transfer scatter, CERC vs Kamphuis factor 2–5, EurOtop factor 2–3).
    7. Unmodelled physical processes (e.g., wave setup on spherical grids, ambient currents, harbour resonance/infragravity waves, cross-shore erosion, river sediment supply).
    8. Explicit summary of every workflow/parameter marked `Not assessed` in Sections 1–10.
- **Filled by `swanagent` outputs:**
  - `report.txt` (`assumption:` lines and `WARN`/`FAIL` check notes)
  - `docs/notes.md` (site caveats & open gaps), `docs/wave-energy.md` (Limits), `docs/coastal-impact.md`, `docs/design-waves.md`
  - `coast/overtopping/overtopping.md` & `coast/longshore/longshore.md` (`GUESSED` lists)
- **If not assessed:** Mandatory section; never omit. Even for a screening study, list all model assumptions, data gaps, and unassessed workflows.

---

## 12. References

- **Standards & clauses:**
  - ISO 19901-1:2015, IEC TS 62600-101, BS 6349-1-1:2013, and SE Dirjen SDA No. 11/SE/D/2021 bibliographic traceability practices `[unverified]`.
- **Required content:**
  - Normative standards and technical guidelines cited in the report (IEC TS 62600-101, ISO 19901-1, DNV-RP-C205, BS 6349-1-1, USACE EM 1110-2-1100, EurOtop 2018, Indonesian PUPR circulars & SNI standards, marking any uninspected edition/clause notes clearly).
  - Model, dataset, and empirical literature citations (SWAN 41.51 TU Delft, ERA5 Hersbach et al., IMOS Ribal & Young 2019, GMRT/GEBCO, NOAA STOFS-2D-Global, GTSM, Kamphuis 1991 / Mil-Homens et al. 2013, Stockdon et al. 2006, Sallenger 2000, Hallermeier 1981, Goda/Zanuttigh & Van der Meer).
- **Filled by `swanagent` outputs:**
  - Standard literature cited in `docs/validation.md`, `docs/coastal.md`, `docs/wave-energy.md`, `docs/coastal-impact.md`, `docs/design-waves.md`, and `docs/notes.md`.
- **If not assessed:** Mandatory section; cite at minimum the software, datasets, and standards governing the workflows actually run.

---

## 13. Appendices

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 10 (archiving of digital databases, time series, and model files for independent due diligence) `[unverified — paywalled]`.
  - ISO 19901-1:2015 Cl. 5.4 & Cl. 11 (database metadata, software tools, record periods, sign-off) `[unverified — paywalled]`.
- **Required content:**
  - **Appendix A — Source Register (`[S1]`–`[Sn]`):** complete mapping of every `[Sn]` tag used in the report to exact run/result file paths and descriptions.
  - **Appendix B — Figures:** all numbered figures with captions citing `[Sn]` tags (or inline within Sections 4–10 plus an index here).
  - **Appendix C — Reproduction Commands & Software Provenance:** exact CLI commands in execution order (`docs/cheatsheet.md`), `swan-agent` commit hash (`git rev-parse --short HEAD`), SWAN executable version, and any auxiliary calculation scripts.
- **Filled by `swanagent` outputs:**
  - Run folder file paths (`outcome.json`, `report.txt`, `summary.md`, `validation/`, `offshore/`, `results/`, `energy/`, `coast/`)
  - `docs/cheatsheet.md` command sequence and `git rev-parse --short HEAD`
- **If not assessed:** Mandatory section; include all source files and commands for whatever subset of workflows was executed, and note archived vs ungenerated outputs.
