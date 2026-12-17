# Project context (template)

Copy this file, fill in what you know, and give it to the agent with your first request
(paste it, or save it as `project-context.md` in your working folder and tell the agent where
it is). Write "unknown" where you do not know: the agent then marks that input as guessed
instead of assuming it silently. Keep the filled copy out of public repositories if it holds
client or survey information.

Why each item matters, and what the agent uses when it is missing:
[project-context.md](project-context.md). A filled example is in
`docs/examples/project-context-pelabuhanratu.md` in the repository.

## 1. Decision framing & purpose

- Engineering question (one sentence):
- Decision that depends on this study (for example go / no-go, option A vs B, crest sizing, berth feasibility):
- Decision criterion / pass-fail limit (with source, for example `q <= 1 l/s/m`, `downtime <= 20%`, `Hs <= 0.5 m` at berth):
- Study stage / purpose (feasibility / concept design / design check / research / teaching / other):
- Who will use the result, and consequence if wrong:
- Required accuracy or acceptance criteria (for example Hs within 10% of a buoy):

## 2. Site

- Site name, country:
- Area of interest (lon/lat box or description):
- Key points (name, lon, lat, depth, what it is: structure toe, berth, beach, device site):
- Coordinate system and vertical datum you work in (for example WGS84, MSL / chart datum / LAT), and how the bathymetry, tide gauge and structure levels are tied to it:

## 3. Project stage and structures

- Existing structures (type, plan position, crest level, slope, armour, width, source: survey / drawings / estimated):
- Planned structures or options to compare:
- Dredged areas (basins, channels, design and last surveyed depths, survey date):

## 4. Standards and criteria

- Standard or guideline (for example EurOtop 2018, BS 6349-1-1, ISO 19901-1, IEC TS 62600-101, national rules):
- Return periods needed:
- Limits (overtopping l/s/m, operational Hs, Tp, wind, with their source):
- Project life and sea-level rise scenario:

## 5. Data you have

For each: source, date, resolution or sampling, datum, file format, can it be shared with the agent.

- Seabed type near the site (sand / mud / rock / coral reef / volcanic; where it changes):
- Bathymetry survey (multibeam / single-beam / chart / none):
- Wider-area bathymetry (national grid, GEBCO, GMRT, other):
- Coastline (survey, imagery, OSM, other):
- Structure geometry (as-built drawings, survey):
- Sediment (D50 samples, locations):
- Beach profiles (cross-shore surveys, dates):
- Measured waves (buoy / ADCP / wave staff; location, depth, period, spectra or parameters only):
- Tide gauge (location, period, datum):
- Local wind (station, height, period):
- Currents (ADCP, model):
- Vegetation or mud (stem height, diameter, density; mud layer thickness, density):
- Other models or studies of the site:

## 6. Periods and conditions

- Events to model (dates, why):
- Seasons or climate period:
- Record length for statistics:

## 7. Known unknowns and constraints

- Inputs you know are missing or uncertain:
- Computer and time limits (cores, how long a run may take):
- Anything else the agent should know:

## 8. Figure style

- Figure style: (theme name e.g. `swan`, `journal`, `report`, `slides`, `mono`, `forthewave`, or path to a custom `.yaml`)
- Target output (thesis / journal / report / slides):
- Target journal or template (e.g. Elsevier Coastal Engineering 90/190 mm):
- Preferred font and formats (e.g. sans-serif, `pdf` + `png`):
