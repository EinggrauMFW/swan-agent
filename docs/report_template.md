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
- **Methods and literature:** `docs/kb/README.md` (and `docs/kb/references.bib`) gives the method behind every workflow
  (equations, coefficients, defaults) with checked references. Cite methods from there, and
  list open heuristics in Section 11 when the workflow that uses them was run.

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
| **IEC TS 62600-101** | Ed. 1 (2015) / Ed. 2 (2024) | Wave energy resource assessment & characterization | Cl. 5 (Classes of resource assessment), Cl. 6 (Study planning & data collection: 6.2 study area, 6.3 bathymetry, 6.4 existing wave data, 6.5 wave measurement), Cl. 7 (Numerical modelling: 7.3 boundary conditions, 7.4 nearshore resource, 7.6 validation, 7.7 tuning & calibration), Cl. 8 (Measure-Correlate-Predict), Cl. 9 (Data analysis: 9.2.2 omnidirectional power $J$, 9.2.3–9.2.4 characteristic height & period, 9.2.5 spectral width, 9.2.6 directionally resolved power, 9.4 aggregation & statistics incl. 9.4.5 monthly variability, 9.5 uncertainty), Cl. 10 (Reporting: 10.3 technical report, 10.4 digital database, 10.6 information at study points), Annex A (AEP, normative, Ed. 2 only), Annex B (measurement uncertainty) | Clause and subclause titles checked against the published tables of contents of both editions (2026-12-11). Normative wording, including the $H_{m0}$–$T_e$ scatter bin size, `[unverified — paywalled]` |
| **ISO 19901-1** | 2015 (2nd ed.); replaced by ISO 19901-1:2026 (3rd ed., Aug 2026) | Metocean design & operating considerations (offshore/nearshore) | Cl. 5 (5.1–5.10: 5.2 expert development of criteria, 5.4 metocean database, 5.5 storm types, 5.6 directionality, 5.7 extrapolation to extremes, 5.8 fatigue, 5.9–5.10 short/medium-term activities), Cl. 6 (Water depth, tides & storm surges: 6.2 tides, 6.3 surges, 6.4 extreme water level), Cl. 7 (Wind), Cl. 8 (Waves: 8.3 spectral sea states, 8.5 maximum individual wave height, 8.7 crest elevation), Cl. 9 (Currents), Cl. 10 (Other factors: 10.3 seiches), Cl. 11 (Collection of metocean data, 11.1–11.5, 11.5 data quality control), Annex A (guidance), Annex G (Southern East Asian Sea) | 2015 clause and subclause titles checked against the published table of contents (2026-12-11); normative text `[unverified — paywalled]`. The 2026 edition adds clauses and regional annexes A–L: re-check clause numbers before citing it |
| **DNV-RP-C205** | DNVGL-RP-C205 Aug 2017 (checked); later editions 2019, 2021 | Environmental conditions and environmental loads | Sec. 3 (Wave conditions): 3.4 wave transformation (3.4.2 shoaling, 3.4.3 refraction, 3.4.6 maximum wave height and breaking), 3.5 short term wave conditions (3.5.3 sea state parameters, 3.5.5 Pierson-Moskowitz and JONSWAP, 3.5.6 TMA, 3.5.7 two-peak spectra, 3.5.8 directional distribution, 3.5.9–3.5.11 short-term wave and crest heights, maximum wave and crest in a sea state), 3.6 long term wave statistics (3.6.2 marginal $H_s$, 3.6.3 joint $H_s$–period, 3.6.5 directional effects, 3.6.6 wind sea and swell), 3.7 extreme value distribution (3.7.1 design sea state, 3.7.2 environmental contours, 3.7.3 extreme individual wave and crest height, 3.7.5 temporal evolution of storms); Sec. 4: 4.1 current conditions, 4.2 tide conditions (4.2.1 water depth, 4.2.2 tidal levels HAT/LAT/MHWS/MLWS/MHWN/MLWN, 4.2.3 mean still water level, 4.2.4 storm surge, 4.2.5 maximum/minimum still water level) | Section and subsection numbers checked against the full text of the August 2017 edition (2026-12-11); the 2010 edition has the same Sec. 3–4 titles. Not checked against 2019/2021: cite the 2017 edition, or re-check before citing a later one |
| **BS 6349-1-1** | 2013 (checked); replaced by BS 6349-1-1:2025 (in force 31 Oct 2025) | Maritime works: planning and design for operations | Section 2 (The maritime environment): Cl. 4 (environmental impact assessment and management), Cl. 5 (bathymetric and topographic surveys), Cl. 6 (metocean considerations and data acquisition; 6.2 surveys and data analysis, incl. data to calibrate or verify numerical models), Cl. 8 (water levels: 8.1 water level effects incl. surge and sea level rise, 8.2 seiches, 8.4 long-term sea level trends), Cl. 9 (currents), Cl. 10 (waves: transformation to the site, model validation by inshore observations, joint probability, scatter diagrams for operability), Cl. 12 (sediment transport); Section 3: Cl. 20 (berths and mooring), Cl. 21 (operability and weather downtime), Cl. 22 (design operating conditions); Annex B (metocean data acquisition), Annex C (sediment transport data acquisition), Annex E (acceptable wave conditions for moored vessels) | 2013 clause numbers and content checked against the full text (2026-12-11). Cl. 10 defers extreme-wave extrapolation to BS 6349-1-2. The 2025 edition renumbers (Cl. 8 water levels, Cl. 10–13 waves, Cl. 22 extremes, Annex I moored vessels; from its published table of contents): cite the 2025 edition for new studies |
| **USACE EM 1110-2-1100** | 2002–2011 (CEM) | Coastal Engineering Manual (hydrodynamics, sediment, structures) | Part II (Ch. II-1 Wave Mechanics, II-2 Meteorology & Wave Climate, II-3 Nearshore Waves, II-4 Surf Zone Hydrodynamics, II-5 Water Levels & Long Waves, II-7 Harbor Hydrodynamics, II-8 Hydrodynamic Analysis & Design Conditions), Part III (Ch. III-1 Sediment Properties, III-2 Longshore Sediment Transport / eq. III-2-7 CERC, III-3 Cross-Shore), Part VI (Ch. VI-2 Structure Types, VI-3 Site-Specific Design Conditions, VI-5 Fundamentals of Design, VI-6 Reliability-Based Design) | Part/Chapter structure verified; eq. III-2-7 verified in `docs/kb/coastal-impact.md`; fine subsection/DAR checklist clauses `[unverified]` |
| **EurOtop** | 2nd Ed. (2018) | Wave run-up and overtopping of sea defences and structures | Ch. 1 (Introduction), Ch. 2 (Water levels and wave conditions: $H_{m0}$, $T_{m-1,0}$ at the toe, foreshores), Ch. 3 (Tolerable wave overtopping, Tables 3.1–3.3), Ch. 4 (Overtopping tools in perspective), Ch. 5 (Coastal dikes and embankment seawalls: eq. 5.1–5.2, 5.10–5.13, 5.18–5.19, 5.29), Ch. 6 (Armoured rubble slopes and mounds: Table 6.2, eq. 6.5, 6.8, 6.9), Ch. 7 (Vertical and steep walls: Fig. 7.2, eq. 7.1–7.20), Ch. 8 (Case studies) | Chapter titles checked against the 2018 final edition (`EurOtop_II_2018_Final_version.pdf`); Ch. 5–7 equations and Tables 3.1–3.3, 6.2 verified in `src/swanagent/overtopping.py` and `docs/kb/coastal-impact.md`; other sub-sections `[unverified]` |
| **Indonesian PU(PR) / SNI** | 2010–2021 | Indonesian coastal protection, port planning & hydro-oceanographic surveys | Permen PU No. 09/PRT/M/2010 (Pedoman Pengamanan Pantai; issued by the Ministry of Public Works before it became PUPR in 2014), SE Menteri PU No. 07/SE/M/2010 (Pelaksanaan Konstruksi Bangunan Pengaman Pantai), SE Menteri PU No. 01/SE/M/2011 (Operasi & Pemeliharaan), SE Dirjen SDA No. 11/SE/D/2021 (Kriteria Perencanaan Pengaman Pantai), Pd T-26-2004-A (pengamatan pasang surut papan duga), SNI 7646:2010 (Survei hidrografi menggunakan singlebeam echosounder), SNI 7988:2014 (Survei batimetri menggunakan multibeam echosounder), SNI 7963:2014 (Pengamatan pasang surut) | SNI numbers, years and titles checked in the BIG SNI catalogue; SE Dirjen SDA 11/SE/D/2021 title confirmed (2026-12-11). Permen PU 09/2010, SE 07/SE/M/2010, SE 01/SE/M/2011 and Pd T-26-2004-A not found online; all *bab/pasal* clauses `[unverified — full Indonesian texts not inspected]` |

---

## 1. Executive Summary

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.2–5.3 (metocean criteria summary) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 5 & Cl. 10.3 (assessment class declaration and headline resource summary) `[unverified — paywalled]`.
  - SE Dirjen SDA No. 11/SE/D/2021 (SID/DED design criteria summary) `[unverified — full text not inspected]`.
- **Required content:**
  - Document-control metadata block: site name, coordinates, study status (`Draft model study` vs `Reviewed`), assessment class/purpose, local measurement availability, vertical datum, and review/approval sign-off status.
  - **Decision Summary** block at the top of Section 1: states the engineering question, the decision supported, the pass/fail criterion (with source), and the direct answer/recommendation (tagged with `[Sn]`, explicitly stating whether `GUESSED` inputs or unassessed processes block a final design sign-off).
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
  - IEC TS 62600-101 Cl. 6.2–6.3 & Cl. 10.5 (study area, bathymetry, regional presentation) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 6 (metocean conditions at the site; Cl. 4 covers environmental impact assessment, not site description).
  - USACE EM 1110-2-1100 Part II Ch. II-2 & Ch. II-3; Part VI Ch. VI-3 (site-specific conditions) `[unverified]`.
  - Permen PU No. 09/PRT/M/2010 & SE Dirjen SDA No. 11/SE/D/2021 (coastal boundary and asset context) `[unverified]`.
- **Required content:**
  - Geographic location (country/region, bounding coordinates, coastal orientation, fetch/exposure to ocean basins).
  - Bathymetric setting (shelf slope, deep bays, reefs, shoals, dredged channels/basins) and key coastal or harbour assets (`POINTS` coordinates and water depths).
  - Regional meteorological/storm regimes (e.g., swell vs monsoon/cyclone wind-sea populations, dominant seasons, peak periods, directions).
  - Engineering questions the study answers (operational calmness, 10/50/100-yr design loads, wave energy potential, sediment budget, overtopping/flooding).
- **Filled by `swanagent` outputs:**
  - Site request YAML (`examples/*.yaml` or user request: `coordinates`, `domain`, `points`, `nests`, `obstacles`)
  - `summary.md` / `swanagent summary RUNDIR` / `outcome.json` (point coordinates and depths `DEP`)
  - `offshore/storm_catalogue.csv` and `offshore/offshore.json` (storm populations: directions, peak periods, wind speeds)
  - `docs/kb/sites/<site>.md` and `docs/kb/coastal-structures.md` (site history, asset coordinates, point corrections)
- **If not assessed:** Mandatory section; provide geographic coordinates and study scope from the site request even if downstream workflows were not run, and mark unassessed sub-topics (e.g., geotechnical seabed characterisation) `Not assessed`.

---

## 3. Data Sources and QA

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.4 (metocean database), Cl. 11 (11.1–11.4 data collection and instrumentation, 11.5 data quality control) `[unverified — paywalled]`.
  - IEC TS 62600-101 Cl. 6 & Cl. 10 (bathymetry, wave databases, measurement campaign metadata, recovery rates, QA/QC) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 5 (bathymetric surveys), Cl. 6.2 & Annex B (metocean data acquisition and analysis) (2025 ed.: Cl. 5, Cl. 6, Annex F).
  - DNVGL-RP-C205 (2017) Sec. 3.6.1 (long-term analysis strategies, data) & Sec. 4.2.1 (water depth and tide gauge records).
  - SNI 7646:2010 (Singlebeam hydrographic survey), SNI 7988:2014 (Multibeam bathymetry / IHO S-44), Pd T-26-2004-A & SNI 7963:2014 (tide gauge observation) `[unverified — confirm Indonesian texts]`.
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
  - BS 6349-1-1:2013 Cl. 10 (transform offshore conditions to the site for bed friction, refraction, shoaling, breaking, reflection and diffraction; far-field and near-field models) (2025 ed.: Cl. 10, Cl. 13, Cl. 21.1, Annex C).
  - DNVGL-RP-C205 (2017) Sec. 3.5.5–3.5.8 (JONSWAP/TMA/two-peak spectra, directional distribution) & Sec. 3.4 (shoaling, refraction, breaking).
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
  - IEC TS 62600-101 Cl. 7.6 (validation of numerical models) & Cl. 7.7 (model tuning and calibration) `[unverified — paywalled]`.
  - ISO 19901-1:2015 Cl. 5.4 & Cl. 11 (validation of hindcast databases against measured data) `[unverified — paywalled]`.
  - BS 6349-1-1:2013 Cl. 6.2 (data to calibrate or verify numerical models) & Cl. 10 (inshore wave observations to validate numerical models).
  - USACE EM 1110-2-1100 Part II Ch. II-8 & Part VI Ch. VI-3 `[unverified]`.
- **Required content:**
  - **In-situ wave & water-level calibration:** comparison against site wave buoys, ADCPs, or tide gauges (bias, RMSE, SI, $r$, symmetric slope) — or explicit `Not assessed` statement if none exist.
  - **Satellite altimetry validation:** mission list, time window, QC filter (`flag=1`), coast buffer (`min_coast_km`), spin-up skipped, number of passes & colocated points, and summary table comparing SWAN vs forcing (ERA5) for `bias`, `RMSE`, `SI`, Pearson `r`, and symmetric slope; separate reporting of excluded near-coast points (`< 15 km`) and peak-swell under/over-estimation.
  - **Synthetic coastal & test-bench verification:** `swanagent bench` (PASS/WARN/FAIL counts vs buoys/references) and `validate_coastal.py` (transmission, reflection, diffraction, setup tolerances) supporting model physics reliability.
  - **Model sensitivity checks:** tide A/B comparison (`compare_tide.py`), 2D spectra vs parametric boundary check (`compare_spectra.py`), and nest-boundary consistency (`nest_boundary`).
- **Filled by `swanagent` outputs:**
  - `validation/altimetry.md`, `validation/stats.json` (overall, per-mission, near-coast metrics), `validation/colocated.csv`, `validation/altimetry_scatter.png`, `validation/altimetry_tracks.png`, `validation/altimetry_passes.png`
  - `docs/kb/validation.md` and `swanagent bench` `outcome.json` / `report.txt`
  - `docs/kb/coastal-structures.md` and `scripts/validate_coastal.py` output (`coastal_validation.png`)
  - `scripts/compare_tide.py`, `scripts/compare_spectra.py`, `scripts/compare_obstacles.py` outputs
- **If not assessed:** If neither altimetry nor buoy validation was run, mark the entire section `Not assessed`; if only altimetry was run without local buoys, state `In-situ buoy/gauge calibration: Not assessed (no local instruments available)` while reporting the offshore altimetry statistics.

---

## 6. Wave Climate

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.6 (directionality), Cl. 5.8 (normal/operational conditions & fatigue scatter), Cl. 5.9–5.10 (short/medium-term activities), Cl. 8 (waves) `[unverified — paywalled]`.
  - DNVGL-RP-C205 (2017) Sec. 3.5.3 (sea state parameters), Sec. 3.6.2–3.6.3 (marginal $H_s$, joint $H_s$–period), Sec. 3.6.5 (directional effects), Sec. 3.6.6 (wind sea and swell).
  - BS 6349-1-1:2013 Cl. 10 (annual and seasonal variability as scatter diagrams and roses for operability), Cl. 21 (operability and weather downtime) & Annex E (acceptable wave conditions for moored vessels) (2025 ed.: Cl. 31, Annex I).
  - USACE EM 1110-2-1100 Part II Ch. II-2 & Ch. II-3 (wave climate and nearshore transformation) `[unverified]`.
- **Required content:**
  - **Normal/operational wave climate:** long-term mean, median, and percentile $H_s$, $T_p$/$T_e$, directional roses/sectors, and seasonal/monthly variability (e.g., monsoon regimes) offshore and at coastal points.
  - **Joint wave height–period & directional characteristics:** summary of dominant sea-state populations (e.g., swell vs wind sea), $H_s$–$T_e$ / $H_s$–$T_p$ occurrence distribution, and exceedance probabilities (weather windows / operational thresholds).
  - **Representative event / storm hindcast:** spatial transformation from offshore to bay/coast/harbour points ($H_s$ attenuation ratios, peak periods, directions, peak UTC timestamps) and map/time-series/spectra figures.
  - **Operational downtime (where operations are in scope):** for each operation, its limits and their source, the reference period TR, and by month the workable %, operability for TR %, median and P90 waiting time, with P10–P90 across years, offshore and at the work site (`scripts/operations.py`). Name the regime and what decides downtime there (`docs/kb/guides/weather-windows-global.md`).
  - **Harbour / lee calmness (where applicable):** operational/design wave height inside basins with and without breakwaters across plausible crest/geometry bounds.
- **Filled by `swanagent` outputs:**
  - `summary.md` / `swanagent summary RUNDIR`, `report.txt`, `outcome.json`
  - `figures/hs_map_peak.png`, `figures/hs_map_max.png`, `figures/hs_map_nested.png`, `figures/timeseries.png`, `figures/spectra_polar.png`, `figures/spectrogram.png`, `figures/obstacles_zoom.png`
  - `energy/offshore/energy.txt`, `energy/offshore/energy.json` (monthly/seasonal stats, exceedance, directional distribution, $H_s$–$T_p$ / $H_s$–$T_e$ occurrence)
  - `docs/kb/sites/<site>.md` (harbour basin calmness tables)
  - `ops/<operation>/<point>/operations.md`, `operations.json` (`standards_meta`), `ops/operations_summary.md`, figures `monthly_operability.png`, `waiting_time.png`, `window_lengths.png`
- **If not assessed:** Mark `Not assessed` if neither an event hindcast nor a long-term climate record was processed; mark operational downtime / persistence windows `Not assessed` if `scripts/operations.py` was not run (no operation limits given).

---

## 7. Extremes and Design Conditions

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 5.5 (storm types), Cl. 5.6 (directionality), Cl. 5.7 (extrapolation to extreme and abnormal conditions), Cl. 8 (extreme waves & crest elevations) `[unverified — paywalled]`.
  - DNVGL-RP-C205 (2017) Sec. 3.5.11 (maximum wave and crest height in a sea state), Sec. 3.6.2 (marginal distribution of $H_s$), Sec. 3.7.1 (design sea state), Sec. 3.7.2 (environmental contours), Sec. 3.7.3 (extreme individual wave and crest height).
  - BS 6349-1-1:2013 Cl. 10 (design for the extreme range of wave conditions, joint probability with other metocean parameters; extrapolation methods deferred to BS 6349-1-2) (2025 ed.: Cl. 11.5, Cl. 22, Annex E).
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
- **If not assessed:** Mark `Not assessed` if extreme value analysis (`swanagent.extremes` / `scripts/design_waves.py`) was not run; mark environmental contours (`DNVGL-RP-C205 (2017) Sec. 3.7.2`) or directional-sector extremes `Not assessed` if only omnidirectional univariate $H_s$ EVA was run.

---

## 8. Water Levels

- **Standards & clauses:**
  - ISO 19901-1:2015 Cl. 6 (water depth, astronomical tides, storm surges, seiches, subsidence/sea-level rise) `[unverified — paywalled]`.
  - DNVGL-RP-C205 (2017) Sec. 4.2.2 (tidal levels HAT, LAT, MHWS, MLWS, MHWN, MLWN), 4.2.3 (mean still water level), 4.2.4 (positive and negative storm surge), 4.2.5 (maximum and minimum still water level). Sea level rise is only mentioned in 4.2.1.
  - BS 6349-1-1:2013 Cl. 8.1 (extreme still water range from tide, storm surge and sea level rise; overtopping), 8.2 (seiches), 8.4 (long-term sea level trends); tidal level terms are defined in Cl. 3.1 (2025 ed.: Cl. 8, Cl. 18.1).
  - USACE EM 1110-2-1100 Part II Ch. II-4 (wave setup), Ch. II-5 (tides, storm surges, seiches), Ch. II-7 (harbour resonance) `[unverified]`.
  - Permen PU No. 09/PRT/M/2010, SE Dirjen SDA No. 11/SE/D/2021, Pd T-26-2004-A, SNI 7963:2014 (HWS/LWS tidal datums and extreme coastal water levels) `[unverified]`.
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
  - IEC TS 62600-101 Cl. 9 (Data analysis: 9.2.2 omnidirectional wave power $J$, 9.2.4 characteristic period $T_e$, 9.2.5 spectral width, 9.2.6 directionally resolved wave power, 9.4 aggregation and statistics incl. 9.4.5 monthly variability) and Cl. 10.6 ($H_{m0}$–$T_e$ scatter tables at study points; bin size `[unverified — paywalled]`).
  - IEC TS 62600-101 Annex A (AEP, normative in Ed. 2 2024) & Cl. 10 (Reporting: 10.3 technical report, 10.4 digital database). Cl. 8 (Measure-Correlate-Predict) applies only when site measurements are correlated with a long-term dataset.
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
  - USACE EM 1110-2-1100 Part III Ch. III-1 (sediment properties), Ch. III-2 (longshore sediment transport, CERC eq. III-2-7 verified in `docs/kb/coastal-impact.md`), Ch. III-3 (cross-shore transport) `[ch. titles & eq. III-2-7 verified; other sub-clauses unverified]`.
  - USACE EM 1110-2-1100 Part II Ch. II-4 (run-up) & Part VI Ch. VI-2, VI-5 (coastal structure design & overtopping) `[unverified]`.
  - EurOtop (2018, 2nd Ed.) Ch. 2 ($H_{m0}$, $T_{m-1,0}$ at toe), Ch. 3 (tolerable wave overtopping, Tables 3.1–3.3 verified in `src/swanagent/overtopping.py`), mean value vs design-or-assessment approach (as coded, see `docs/kb/coastal-impact.md`), Ch. 5 (dikes/slopes eq. 5.1–5.2, 5.10–5.13, 5.18–5.19, 5.29 verified), Ch. 6 (rubble mounds Table 6.2, eq. 6.5, 6.8, 6.9 verified), Ch. 7 (vertical, battered and composite walls eq. 7.1–7.20 verified); Goda (2000) Ch. 3 (eqs. 3.30–3.34) for surf-zone shoaling/breaking when waves are transformed from a deeper design point.
  - BS 6349-1-1:2013 Cl. 12 (sediment transport: present regime and impact of works) & Annex C (sediment transport data acquisition); Cl. 8.1 and Cl. 10 (overtopping at joint probability) (2025 ed.: Cl. 15, Annex G).
  - SE Menteri PU No. 07/SE/M/2010 & SE Dirjen SDA No. 11/SE/D/2021 (coastal protection structures, sediment drift, crest elevation & overtopping criteria) `[unverified]`.
- **Required content:**
  - **10.1 Longshore sediment transport & shoreline change:** coastal reach definition, station spacing and depth (`10 m` contour, $\ge 2$ cells offshore), explicit measured vs `GUESSED` inputs ($D_{50}$, beach slope $m_b$, berm height $B$), Hallermeier closure depth $D_c$, net and gross annual transport (Kamphuis 1991 & CERC upper bound), dominant drift directions, seasonal peaks, inter-annual spread, convergence/divergence nodes, one-line shoreline change hotspots, and non-sandy stretches (rocky headlands, seawalls, river mouths, harbour moles) where potential rates do not apply.
  - **10.2 Wave run-up & overtopping (structures and beaches):** for each structure, type (`rubble_mound`, `slope`, `vertical`), orientation, explicit measured vs `GUESSED` geometry (crest, toe depth, slope, crest width, armour $\gamma_f$), shoaled/depth-limited toe $H_{m0}$ and $T_{m-1,0}$, freeboard $R_c$, $R_{u2\%}$, mean and design-approach discharge $q$ ($\text{l/s/m}$) vs EurOtop Tables 3.1–3.3 tolerable limits, and crest-level sensitivity ($\pm 1.5\text{ m}$). For beaches, Stockdon (2006) $R_2$, total water level ($\text{SWL} + R_2$), and Sallenger (2000) impact regime (`swash`, `collision`, `overwash`).
  - **10.3 Cross-shore storm erosion & armour stability:** explicitly evaluate or mark `Not assessed` (neither cross-shore profile evolution nor Hudson/Van der Meer armour sizing is computed by `swanagent`).
- **Filled by `swanagent` outputs:**
  - `coast/stations.json`, `coast/stations.png`, `coast/template.yaml`
  - `coast/longshore/longshore.md`, `coast/longshore/longshore.json`, `coast/longshore/longshore_map.png`, `coast/longshore/longshore_monthly.png`, `coast/longshore/longshore_profile.png`
  - `coast/overtopping/overtopping.md`, `coast/overtopping/overtopping.json`, `coast/overtopping/overtopping_<structure>.png`, `coast/overtopping/runup_<beach>.png`
- **If not assessed:** Mark the entire section `Not assessed` if `scripts/coastal_impact.py` was not run, or mark whichever sub-section (`10.1` longshore, `10.2` overtopping/run-up, `10.3` cross-shore/armour stability) was omitted as `Not assessed`.

---

## 11. Assumptions, Limitations and Uncertainty

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 9.5 (uncertainty of the resource assessment), Annex B (measurement uncertainty), Annex D (long-term uncertainty).
  - EurOtop (2018) model uncertainty of the empirical formulae, mean value vs design-or-assessment approach (as coded, see `docs/kb/coastal-impact.md`; EurOtop section numbers `[unverified]`); Ch. 4 (Overtopping tools in perspective).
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
    8. Heuristics and simplifications in the code (listed under `## Limitations and open issues` in `docs/kb/`), when the workflow that uses them was run: when transforming from a deeper design point instead of taking SWAN directly at the toe (`toe_method="swan"`), Goda (2000) assumes straight parallel foreshore contours (`foreshore_slope`, default `0.02` if unsurveyed) and normal incidence; EurOtop Ch. 7 defines no $R_{u2\%}$ run-up for vertical walls (`ru2` is `-`); if `--legacy` is passed, the older `0.55 × toe depth` cap, `1.8 Hm0` vertical run-up proxy, and Eq. 7.1-only discharge are used.
    9. Explicit summary of every workflow/parameter marked `Not assessed` in Sections 1–10.
- **Filled by `swanagent` outputs:**
  - `report.txt` (`assumption:` lines and `WARN`/`FAIL` check notes)
  - `docs/kb/` workflow pages (`## Limitations and open issues`) and `docs/kb/sites/<site>.md` (site caveats & open gaps)
  - `coast/overtopping/overtopping.md` & `coast/longshore/longshore.md` (`GUESSED` lists)
- **If not assessed:** Mandatory section; never omit. Even for a screening study, list all model assumptions, data gaps, and unassessed workflows.

---

## 12. References

- **Standards & clauses:**
  - ISO 19901-1:2015, IEC TS 62600-101, BS 6349-1-1 (2013, replaced by 2025), and SE Dirjen SDA No. 11/SE/D/2021 bibliographic traceability practices `[unverified]`.
- **Required content:**
  - Normative standards and technical guidelines cited in the report (IEC TS 62600-101, ISO 19901-1, DNV-RP-C205, BS 6349-1-1, USACE EM 1110-2-1100, EurOtop 2018, Indonesian PUPR circulars & SNI standards, marking any uninspected edition/clause notes clearly).
  - Model, dataset, and empirical literature citations (SWAN 41.51 TU Delft, ERA5 Hersbach et al., IMOS Ribal & Young 2019, GMRT/GEBCO, NOAA STOFS-2D-Global, GTSM, Kamphuis 1991 (coefficient 2.27; not the Mil-Homens et al. 2013 recalibration, see `docs/kb/coastal-impact.md`), Stockdon et al. 2006, Sallenger 2000, Hallermeier 1981, Goda/Zanuttigh & Van der Meer).
- **Filled by `swanagent` outputs:**
  - `docs/kb/references.bib` and the `## References` sections of the relevant `docs/kb/` workflow pages.
- **If not assessed:** Mandatory section; cite at minimum the software, datasets, and standards governing the workflows actually run.

---

## 13. Appendices

- **Standards & clauses:**
  - IEC TS 62600-101 Cl. 10.4 (digital database) `[normative wording unverified — paywalled]`.
  - ISO 19901-1:2015 Cl. 5.4 & Cl. 11 (database metadata, software tools, record periods, sign-off) `[unverified — paywalled]`.
- **Required content:**
  - **Appendix A — Source Register (`[S1]`–`[Sn]`):** complete mapping of every `[Sn]` tag used in the report to exact run/result file paths and descriptions.
  - **Appendix B — Figures:** all numbered figures with captions citing `[Sn]` tags (or inline within Sections 4–10 plus an index here).
  - **Appendix C — Reproduction Commands & Software Provenance:** exact CLI commands in execution order (`docs/cheatsheet.md`), `swan-agent` commit hash (`git rev-parse --short HEAD`), SWAN executable version, and any auxiliary calculation scripts.
- **Filled by `swanagent` outputs:**
  - Run folder file paths (`outcome.json`, `report.txt`, `summary.md`, `validation/`, `offshore/`, `results/`, `energy/`, `coast/`)
  - `docs/cheatsheet.md` command sequence and `git rev-parse --short HEAD`
- **If not assessed:** Mandatory section; include all source files and commands for whatever subset of workflows was executed, and note archived vs ungenerated outputs.
