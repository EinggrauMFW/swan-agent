# Standards & `standards_meta` Checklist (`swan-site-report`)

Portable quick reference bundled with `swan-site-report` (full clause table and `swanagent`
output mapping live in `docs/report_template.md`). Clauses marked `[unverified]` come from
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
  - Cl. 6–7: site metadata, bathymetry, measurement campaign/validation, numerical setup `[unverified]`.
  - Cl. 8: $H_{m0}$–$T_e$ scatter ($\le 0.5\text{ m} \times 1.0\text{ s}$ bins), omnidirectional power $J$, directionally resolved power $J_{\theta,\max}$ (mark `Not assessed` if omitted), directional rose, monthly/annual CDFs & means `[unverified]`.
  - Cl. 9–10 & Annexes: WEC AEP (`Not assessed` if no power matrix), uncertainty breakdown, digital archiving register (§13) `[unverified]`.
- **ISO 19901-1** (2015) — Metocean design & operations:
  - Cl. 5 (5.1–5.10): database QA, regional storm populations, directionality, extreme extrapolation, fatigue scatter, operational thresholds `[unverified — paywalled]`.
  - Cl. 6–10: water depth/tides/surges/SLR, wind, waves, currents, other hazards `[unverified]`.
  - Cl. 11 (11.1–11.4) & Annex A / Annex G: field data QA/QC, validation, software & sign-off `[unverified]`.
- **DNV-RP-C205** (2021) — Environmental conditions & loads:
  - Sec. 3 (3.1–3.7): regular/irregular waves, spectra, kinematics, shallow-water breaking, short/long-term statistics, extremes, environmental contours (mark `Not assessed` if univariate only), design sea states `[unverified]`.
  - Sec. 4 (4.1–4.2): currents, HAT/LAT/MSL, storm surges, HSWL/LSWL, sea-level rise allowances `[unverified]`.
- **BS 6349-1-1** (2013) — Maritime works planning & design:
  - Sec. 2 (Cl. 4, 6, 8, 9, 10) & Annexes B, E: environmental considerations, data acquisition & calibration, MHWS/MLWS/MHWN/MLWN, surges/seiches/SLR, currents, wave transformation & extremes, operational downtime / moored vessel limits `[unverified — paywalled]`.
- **USACE EM 1110-2-1100** (Coastal Engineering Manual, CEM):
  - Part II (Ch. II-1 to II-8): wave mechanics, climate, nearshore transformation, setup/run-up, tides/surges/seiches, harbour hydrodynamics, design conditions `[unverified]`.
  - Part III (Ch. III-1 to III-3): sediment properties, longshore transport (CERC eq. III-2-7 verified in `docs/coastal-impact.md`), cross-shore erosion (`Not assessed` if omitted) `[unverified]`.
  - Part VI (Ch. VI-2, VI-3, VI-5, VI-6): structure types, site design conditions, stability/overtopping, reliability/uncertainty `[unverified]`.
- **EurOtop** (2nd Ed., 2018) — Wave run-up & overtopping:
  - Ch. 1–4: SWL, toe $H_{m0}$ & $T_{m-1,0}$, tolerable overtopping limits (Tables 3.1–3.4 verified), mean vs design/assessment approach and model uncertainty $\sigma'$.
  - Ch. 5–7: dikes/slopes (eq. 5.1–5.2, 5.10–5.13, 5.29 verified), rubble mounds (Table 6.2, eq. 6.5, 6.8, 6.9 verified), vertical walls (eq. 7.1 verified); other sub-clauses `[unverified]`.
- **Indonesian PUPR / SNI** coastal guidelines:
  - Permen PUPR No. 09/PRT/M/2010 (*Pedoman Pengamanan Pantai*), SE Menteri PU No. 07/SE/M/2010 & 01/SE/M/2011, SE Dirjen SDA No. 11/SE/D/2021 (*Pedoman Kriteria Perencanaan Pengaman Pantai*: SID/DED hydro-oceanography, wave transformation, extreme water level, overtopping, stability) `[unverified — full Indonesian texts not directly inspected]`.
  - SNI 7646:2010 (Singlebeam hydrography), SNI 7988:2014 (Multibeam bathymetry), Pd T-26-2004-A & SNI 7963:2013 (Tide observation) `[unverified]`.
