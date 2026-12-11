# Standards & `standards_meta` Checklist (`swan-site-report`)

Portable quick reference bundled with `swan-site-report` (full clause table and `swanagent`
output mapping live in `docs/report_template.md`; methods and references in `docs/methods.md`). Clauses marked `[unverified]` come from
public table-of-contents summaries rather than full-text inspection of paywalled standards
or full Indonesian regulatory PDFs.

## 1. Machine-Readable `standards_meta` in Workflow JSONs

Before drafting a report, inspect the `"standards_meta"` object inside each finished workflow
JSON (`stats.json`, `offshore.json`, `water_levels.json`, `design.json`, `energy.json`,
`energy_maps.json`, `longshore.json`, `overtopping.json`):

| Key | How to use it in the report |
|---|---|
| `workflow` | Maps the JSON to its report section (§5, §7, §8, §9, §10). |
| `standards` | Cite in the section narrative and include in §12 (References). |
| `datum` | Copy verbatim into the Document Control table, §3 QA table, and §8. |
| `iec_class` | Declare in Document Control and §9 (e.g. `Class 1 (Reconnaissance)`). |
| `guessed_inputs` | Flag every listed item as `GUESSED` in §1, §3, §10, and §11. |
| `not_assessed` | Ensure every listed gap is stated as `Not assessed` in its section and §11. |
| `caveats` | Include in §3 QA notes and §11 (Limitations). |

## 2. Seven-Standard Reporting Checklist

- **IEC TS 62600-101** (Ed. 1 2015 / Ed. 2 2024) — Wave energy resource:
  - Cl. 5: declare assessment class (Class 1/2/3) `[unverified — paywalled]`.
  - Cl. 6: study area, bathymetry, existing and measured wave data, wind, tide/current, water level.
  - Cl. 7: numerical modelling (7.3 boundary conditions, 7.4 nearshore resource, 7.6 validation, 7.7 tuning and calibration).
  - Cl. 8: Measure-Correlate-Predict, only when site measurements are correlated with a long-term dataset.
  - Cl. 9: data analysis: omnidirectional power $J$ (9.2.2), $T_e$ (9.2.4), spectral width (9.2.5), directionally resolved power (9.2.6, mark `Not assessed` if omitted), statistics and monthly variability (9.4), uncertainty (9.5).
  - Cl. 10: technical report (10.3), digital database (10.4), $H_{m0}$–$T_e$ scatter tables at study points (10.6; bin size `[unverified — paywalled]`).
  - Annex A (normative, Ed. 2 2024): WEC AEP (`Not assessed` if no power matrix). Annex B: measurement uncertainty.
  - Clause titles checked against both editions' published tables of contents; normative wording `[unverified — paywalled]`.
- **ISO 19901-1** (2015; replaced by ISO 19901-1:2026, re-check clause numbers before citing it) — Metocean design & operations:
  - Cl. 5 (5.1–5.10): database QA, regional storm populations, directionality, extreme extrapolation, fatigue scatter, operational thresholds `[unverified — paywalled]`.
  - Cl. 6–10: water depth/tides/surges/SLR, wind, waves, currents, other hazards `[unverified]`.
  - Cl. 11 (11.1–11.5, 11.5 data quality control) & Annex A / Annex G (Southern East Asian Sea): field data collection and QC. Clause titles checked; text `[unverified — paywalled]`.
- **DNV-RP-C205** (2021) — Environmental conditions & loads:
  - Sec. 3: 3.2 regular wave theories, 3.3 kinematics, 3.4 wave transformation, 3.5 short term wave conditions (spectra, spreading), 3.6 long term wave statistics, 3.7 extreme value distribution; environmental contours `Not assessed` if univariate only. Titles from the 2010 edition; confirm against 2021 `[unverified]`.
  - Sec. 4 (4.1–4.2): currents, HAT/LAT/MSL, storm surges, HSWL/LSWL, sea-level rise allowances `[unverified]`.
- **BS 6349-1-1** (2013; replaced by BS 6349-1-1:2025, which renumbers: Cl. 8 water levels, Cl. 10–13 waves, Cl. 22 extremes, Annex I moored vessels) — Maritime works planning & design:
  - 2013 Cl. 4, 6, 8, 9, 10 & Annexes B, E (numbers not checked): environmental considerations, data acquisition & calibration, MHWS/MLWS/MHWN/MLWN, surges/seiches/SLR, currents, wave transformation & extremes, operational downtime / moored vessel limits `[unverified — paywalled]`.
- **USACE EM 1110-2-1100** (Coastal Engineering Manual, CEM):
  - Part II (Ch. II-1 to II-8): wave mechanics, climate, nearshore transformation, setup/run-up, tides/surges/seiches, harbour hydrodynamics, design conditions `[unverified]`.
  - Part III (Ch. III-1 to III-3): sediment properties, longshore transport (CERC eq. III-2-7 verified in `docs/coastal-impact.md`), cross-shore erosion (`Not assessed` if omitted) `[unverified]`.
  - Part VI (Ch. VI-2, VI-3, VI-5, VI-6): structure types, site design conditions, stability/overtopping, reliability/uncertainty `[unverified]`.
- **EurOtop** (2nd Ed., 2018) — Wave run-up & overtopping:
  - Ch. 2 (water levels and wave conditions: SWL, toe $H_{m0}$ & $T_{m-1,0}$), Ch. 3 (tolerable wave overtopping, Tables 3.1–3.4 verified), Ch. 4 (overtopping tools in perspective); mean value vs design-or-assessment approach as coded in `docs/methods.md` §8.4.
  - Ch. 5–7: dikes/slopes (eq. 5.1–5.2, 5.10–5.13, 5.29 verified), rubble mounds (Table 6.2, eq. 6.5, 6.8, 6.9 verified), vertical walls (eq. 7.1 verified); other sub-clauses `[unverified]`.
- **Indonesian PU(PR) / SNI** coastal guidelines:
  - Permen PU No. 09/PRT/M/2010 (*Pedoman Pengamanan Pantai*), SE Menteri PU No. 07/SE/M/2010 & 01/SE/M/2011, SE Dirjen SDA No. 11/SE/D/2021 (*Kriteria Perencanaan Pengaman Pantai*, title confirmed: SID/DED hydro-oceanography, wave transformation, extreme water level, overtopping, stability) `[unverified — full Indonesian texts not directly inspected]`.
  - SNI 7646:2010 (Survei hidrografi menggunakan singlebeam echosounder), SNI 7988:2014 (Survei batimetri menggunakan multibeam echosounder), SNI 7963:2014 (Pengamatan pasang surut); numbers and titles checked in the BIG SNI catalogue, clauses `[unverified]`. Pd T-26-2004-A not found online `[unverified]`.
