# Datums, directions, units and time

Conventions the code uses across workflows, in one place. The workflow pages hold the details
and the code wins where they differ. Mixing data sources without checking these is the most
common way to get a plausible but wrong answer.

## Vertical datums

| Quantity | Convention in the code | Where it is set | Page |
|---|---|---|---|
| Bathymetry depth | Positive below datum, negative on land | Providers and `swangen` | [forcing](../forcing.md#method) |
| Bathymetry datum | MSL for GMRT and GEBCO; user files are taken as given | `providers.py` | [forcing](../forcing.md#data-sources-and-access) |
| Water level in a request | Positive up from the bathymetry datum; `SET LEVEL` is added on top of `INPGRID WLEVEL` | `request.py` | [water-levels](../water-levels.md#swan-quirks-and-workarounds) |
| STOFS-2D-Global tide and water level | Relative to model MSL, assumed equal to the bathymetry MSL | `tide.py` | [water-levels](../water-levels.md#method) |
| GTSM reanalysis | Relative to 1986-2005 MSL | `gtsm.py` | [water-levels](../water-levels.md#method) |
| Tidal planes (HAT, MHWS, MHWN, MSL, MLWN, MLWS, LAT) | From a 19-year hourly harmonic prediction shifted by `msl`: HAT and LAT are its maximum and minimum, spring and neap planes use M2 and S2 amplitudes | `waterlevel.tide_levels` | [water-levels](../water-levels.md#method) |
| Structure crest and still-water levels | Metres above the datum named in the structures file (`datum:`); default text is the bathymetry MSL | `overtopping.py` | [run-up and overtopping](../runup-overtopping.md#inputs-and-outputs) |

Check before you mix sources:

- **No tide-gauge datum check is done.** STOFS MSL and GTSM 1986-2005 MSL are assumed to match
  the GMRT or GEBCO MSL without local verification
  ([water-levels](../water-levels.md#limitations-and-open-issues)).
- **Chart datum is not handled.** Survey or chart soundings referred to LAT or a local chart
  datum must be shifted to MSL before they go in as bathymetry, and crest levels from drawings
  must be put on the same datum as the water levels. The code does not convert datums.
- **Name the datum.** Overtopping outputs carry the `datum:` string of the structures file;
  give it explicitly rather than relying on the default text.

## Directions

| Quantity | Convention | Page |
|---|---|---|
| Waves and wind | Nautical, coming-from, clockwise from north (`SET NAUTICAL` in every request) | [swan-runs](../swan-runs.md#method) |
| Ambient currents (`speed`, `dir`) | Oceanographic, going-towards; converted with u = U sin(theta), v = U cos(theta) | [forcing](../forcing.md#method) |
| Uniform wind series | Nautical coming-from, converted to (u, v) = (-U sin(theta), -U cos(theta)) | [forcing](../forcing.md#method) |
| ERA5 2D spectra | Stored going-to in the source; rotated to coming-from (confirmed against ERA5 `mwd`) | [forcing](../forcing.md#checks-and-validation) |
| WAVEWATCH III spectra | `going_to`, `coming_from` or `cartesian` in the source; converted to ascending nautical coming-from | [forcing](../forcing.md#method) |
| Shore stations | Each station stores its seaward normal as a nautical bearing | [coastal-impact](../coastal-impact.md#method) |

## Units and constants

- Lengths in metres, wave periods in seconds, directions in degrees, overtopping discharge in
  m3/s per m in code (l/s per m in reports), wave power in kW/m.
- g = 9.81 m/s2 and rho = 1025 kg/m3 unless a page says otherwise
  ([README](../README.md#how-to-read-and-cite)).
- SWAN `TRANSP` output is variance transport in m3/s; multiply by rho g / 1000 for kW/m
  ([wave-energy](../wave-energy.md#swan-quirks-and-workarounds)).
- Bare numeric durations in requests are minutes (`providers.parse_duration`).
- Spectral density in SWAN files is m2/Hz/deg (`VaDens`); WW3 m2/Hz/rad is converted
  ([forcing](../forcing.md#method)).
- Relative paths in a request resolve from the request file's folder.

## Time

- All data sources the code fetches (ERA5, STOFS, GTSM, IMOS altimetry) are in UTC, and run
  reports and figures label times as UTC.
- Request times are read as naive times and taken as UTC. `providers.parse_time` drops a time
  zone offset without converting it, so `2024-03-08T06:00+07:00` is read as 06:00 UTC. Write
  request times in UTC.
- Observation CSV times (`validate --insitu`) are UTC too, but there an offset is converted.
- Hourly ERA5 is the base step for storms and long records; 3-hourly is used for wave-energy
  and coastal-impact sea-state statistics.

## Guesses, defaults and extrapolation

Every result says where it does not rest on measured or user-given data. This is a rule for
the code, the skills and the reports.

- **Result JSON.** Every workflow JSON carries `standards_meta` built by
  `swanagent.standards.standards_meta`, with three lists that are always present (an empty
  list means the workflow checked and found nothing):
  - `guessed_inputs`: inputs nobody measured (estimated geometry, grain size, example
    limits), whoever supplied them;
  - `defaulted_inputs`: inputs the request left out, so the code used its default (for
    example `foreshore_slope = 0.02 (code default)`, `Tr = 2 x duration`);
  - `extrapolated`: results outside the range the method was fitted or tested on (return
    periods beyond about 3 times the record length, weak extreme-value fits, EurOtop
    factors held at the edge of their tested range). `swanagent.standards.ev_flags` turns
    the extreme-value notes into these items.
- **Assistant replies.** A reply that quotes a number built on a guess, a default or an
  extrapolation says so in the same sentence ("GUESSED", "code default", "extrapolated
  from 47 years"). Never present a default as if the user had given it.
- **Reports.** Text that cites a result file carries its items: `python -m swanagent.numcheck`
  fails a report when a tag's JSON lists guessed, defaulted or extrapolated items and no text
  citing that tag says GUESSED, default, extrapolated or assumed. The same tool checks that
  every tagged number is in the cited files within rounding (see `docs/kb/site-report.md`).
- **References.** A reference is `verified` only with a recorded check (DOI metadata,
  reference list, title page or full text); see `docs/kb/guides/references.md`.
