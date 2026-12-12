# Project context: Pelabuhan Ratu (filled example)

> **Example only.** This is the template in `docs/kb/guides/project-context-template.md`
> filled for the Pelabuhan Ratu demonstration in this repository
> ([report](pelabuhanratu/report.md)). That demonstration used open global data only, so many
> items below say "unknown" or "none". It shows how to fill the form honestly; it is not a
> project brief, and the values are not survey data.

## 1. Purpose

- What is this for? Research and demonstration: show what swan-agent produces for a real
  coast from open data.
- What decision depends on the result? None. Not for design.
- Who will use the result? The developer and readers of the repository.
- Required accuracy or acceptance criteria: none set; offshore Hs compared with satellite
  altimetry only.

## 2. Site

- Site name, country: Pelabuhan Ratu bay, West Java, Indonesia.
- Area of interest: about 105.8 to 106.9 E, 7.7 to 6.8 S; PPN Palabuhanratu fishing port and
  the beaches at Cimaja and Pelabuhan Ratu town.
- Key points: `PRATU_PORT` 106.5400 E, 6.9885 S, about 11 m, 200 m off the port entrance;
  `BW_TOE` 106.5405 E, 6.9900 S, 12 m, west breakwater toe; `CIMAJA` 106.4800 E, 6.9777 S,
  about 21 m, surf beach.
- Coordinate system and vertical datum: WGS84; MSL (as global bathymetry), no chart datum tie.

## 3. Project stage and structures

- Existing structures: PPN port breakwaters, rubble mound. Plan position traced from
  OpenStreetMap; crest level **unknown** (tested at +2, +3 and +4 m MSL); slope, armour and
  width **unknown**.
- Planned structures or options: none.
- Dredged areas: basin depths from the port registry (Kolam 1 2.5 m, Kolam 2 3.0 m, entrance
  at least 5 m); no recent survey, so siltation is **unknown**.

## 4. Standards and criteria

- Standard or guideline: EurOtop 2018 for overtopping, IEC TS 62600-101 for wave energy,
  ISO 19901-1 and BS 6349-1-1 for metocean statistics (as references, not compliance).
- Return periods: 1, 10, 50 and 100 years.
- Limits: EurOtop tolerable discharges as examples; operational limits **unknown**
  (example limits, marked as guesses).
- Project life and sea-level rise: not assessed.

## 5. Data you have

- Bathymetry survey: **none**.
- Wider-area bathymetry: GMRT (about 61 m at best), with two single-cell spikes filled.
- Coastline: OpenStreetMap, checked on satellite imagery; GMRT coast sits 100 to 200 m off.
- Structure geometry: OpenStreetMap and Overture Maps lines; no drawings.
- Sediment: **none** (D50 0.3 mm guessed).
- Beach profiles: **none** (slope 0.05 and berm 2 m guessed).
- Measured waves: **none**. Offshore check against IMOS satellite altimetry, Jan to Mar 2024.
- Tide gauge: **none**. NOAA STOFS-2D-Global tide and GTSM reanalysis surge.
- Local wind: **none**. ERA5.
- Currents: none.
- Vegetation or mud: not relevant (rocky and sandy coast).
- Other models or studies: none used.

## 6. Periods and conditions

- Events: 8 to 14 March 2024 swell (largest ERA5 Hs of 2024 off the bay).
- Seasons or climate period: 1979 to 2025.
- Record length for statistics: 47 years of hourly ERA5.

## 7. Known unknowns and constraints

- Missing: nearshore wave buoy, tide gauge, bathymetric survey, breakwater drawings, sediment
  and profiles. Every result that depends on them is marked guessed in the report.
- Computer: one desktop, 12 threads; long runs overnight.
- Other: the first port point was 1.3 km off and the first breakwaters belonged to the power
  plant harbour, not the fishing port; checking points and structures on imagery early would
  have saved a re-run.
