# Project context and input quality: what to tell the agent

swan-agent can run with almost nothing: a place, a period and a question. Every input you do
not give is filled from open global data or a code default, and the result is marked as
resting on a guess. That is fine for a first look, but the numbers can be far from what a
project needs. This page says what to tell the agent up front, and for each workflow which
inputs give reliable results and what the agent falls back to without them.

- Fill in [project-context-template.md](project-context-template.md) and give it to the
  agent with your first request (paste it, or save it as `project-context.md` in your working
  folder and say where it is). A filled example is in
  `docs/examples/project-context-pelabuhanratu.md` in the repository.
- How fine a grid and how good a seabed you need for harbour or surf-zone work:
  `docs/high-resolution-checklist.md` in the repository.
- How guesses, defaults and extrapolation are disclosed in outputs:
  [conventions](conventions.md#guesses-defaults-and-extrapolation).

## Why the context matters

The agent cannot tell from a request alone whether you are sketching an idea, checking a
student project, or sizing a breakwater. Without that it will:

- pick the coarsest data that runs (global bathymetry, ERA5, global tide models);
- use code defaults for anything a workflow needs and you did not give (grain size, beach
  slope, structure roughness, foreshore slope, reference period);
- treat unknown structures as estimated geometry, and say so;
- choose output points, grids and periods that look sensible, not the ones your design
  basis or client asked for;
- report against no particular standard or acceptance criterion.

All of this is listed in each result (`standards_meta.guessed_inputs`,
`defaulted_inputs` and `extrapolated` in the JSON, `assumption:` lines in `report.txt`). But a
result built mostly from guesses stays a demonstration, however good it looks. **swan-agent is
a research and demonstration tool, not a design tool**; context makes its results closer to
the real problem, it does not make them fit for design without an engineer's checks.

## What to tell the agent

The template has one section per item. In short:

1. **Decision framing & purpose**: the single engineering question, the decision that depends on
   the result (go/no-go, option comparison, sizing, scheduling), the pass/fail criterion (with its
   source), and the study stage (feasibility, concept, detailed design check, research, teaching).
   The agent echoes this question and states the direct answer — including whether guessed inputs
   or unassessed processes prevent a final decision — at the top of the report or summary.
2. **Site and extent**: the area of interest, key points (structure toes, berths, beaches,
   device sites) with coordinates and depths, and what lies around them.
3. **Project stage and structure**: the existing or planned structures, their type and
   geometry, and whether the geometry is surveyed, from drawings, or estimated.
4. **Standards and criteria**: the standard or guideline the work follows, the return
   periods, limits (overtopping, operational Hs, wind), acceptance errors for validation.
5. **Data you have**: bathymetry surveys, coastline, structure drawings, sediment samples and
   beach profiles, wave buoy or ADCP records, tide gauge, local wind, currents, with dates,
   datums and resolution. Say what the seabed is (sand, mud, rock, coral reef, volcanic) and
   which vertical datum each survey, gauge and structure level uses.
6. **Periods and conditions**: events, seasons or record lengths to model.
7. **What you do not know**: say so; the agent will then mark those items as guessed and
   suggest how sensitive the result is to them.

## Inputs per workflow: reliable versus fallback

Each row gives the inputs that make a workflow trustworthy, what the code uses when you give
nothing, and where to read more. "Guessed" and "default" below match what the outputs say.

### SWAN runs and grids ([swan-runs](../swan-runs.md), [forcing](../forcing.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Bathymetry | Recent multibeam or single-beam survey near the coast, resolution at least as fine as the finest grid, known vertical datum; for the wider area a national grid (for example BATNAS in Indonesia) or GEBCO with its TID layer checked | GMRT (best about 61 m, coarser offshore) or GEBCO 15 arc-second (about 450 m); depth taken as relative to MSL | Global grids miss dredged basins, channels, bars and moles, and coastlines can be 100 to 200 m off at harbour scale. Interpolating them to a finer grid adds no seabed detail |
| Coastline and land | Surveyed shoreline or recent high-resolution imagery traced by you | OpenStreetMap or Overture Maps land, cross-checked by eye | Wrong land edges shift breaking and sheltering |
| Grid resolution | Chosen from wavelength and the features that matter (see `docs/high-resolution-checklist.md`) | Grid and nests the request gives; the agent suggests sizes from the domain | Too coarse a grid smooths shoals, structures and diffraction |
| Spectral grid and physics | Calibrated or site-checked settings | 36 directions (10 deg), 0.03 to 1 Hz, about 10% steps; `coastal` preset with SWAN 41.51 defaults (Van der Westhuysen whitecapping, JONSWAP friction 0.038, depth-induced breaking, DCTA triads) | Defaults are reasonable for sandy coasts but not calibrated for your site; every run lists them in `standards_meta.defaulted_inputs` |
| Bottom friction and breaking on rocky, reef or volcanic coasts | Seabed type mapped; friction set for it (for example `MADSEN` with a roughness length, or a friction grid) and breaking checked against measured waves or a reef study | JONSWAP 0.038 (a sandy-shelf swell value) and Battjes-Janssen gamma 0.73 everywhere, both listed as defaulted | Rough rock and coral dissipate much more than sand, and breaking on steep reef faces differs from a beach: here friction and breaking errors can be as large as bathymetry errors, so run a friction sweep and say how much Hs moves |
| Vertical datum | One datum for bathymetry, water levels and structure crests, named in the request (`datum:`, for example `MSL (BATNAS)`) and tied to a local benchmark or tide gauge | Depths and levels all taken as relative to the same MSL; `standards_meta` lists the datum as not stated | A datum offset of 0.5 m is a 0.5 m depth error everywhere; in water a few metres deep that changes breaking, Hs and run-up as much as a bathymetry error. Check it before trusting nearshore points |
| Boundary sides | Sides you choose from the wave climate | Every side facing within 75 deg of the incoming direction and mostly wet | Unforced sides cast a shadow wedge into the domain |

### Boundaries and forcing ([forcing](../forcing.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Offshore waves | Measured directional spectra (buoy) at the boundary, or a regional hindcast checked against measurements; 2D spectra where swell and wind sea mix | ERA5 parametric Hs, Tp, direction (TPAR), or ERA5 or WW3 2D spectra if requested | ERA5 is coarse near coasts and has been found to underestimate large swell at the one site checked |
| Wind | Local station or a high-resolution atmospheric model, checked against measurements | ERA5 10 m wind (0.25 deg) | Sheltered bays, fjords and steep coasts can get winds that are wrong in speed and direction |
| Currents | Measured or modelled currents at inlets and river mouths | None (no currents) | Wave-current interaction is missed |

### Tide, surge and water level ([water-levels](../water-levels.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Tide | Tide gauge record (a year or more) with its datum tied to the bathymetry datum | NOAA STOFS-2D-Global (2023 onward) astronomical tide, or GTSM reanalysis; both taken as MSL equal to the bathymetry MSL | In water under about 5 m, tide changes Hs by 10% or more; datum errors go straight into depths |
| Surge and extreme levels | Gauge extremes or a local surge model | GTSM reanalysis surge | Global surge models can miss local effects |
| Sea-level rise | Scenario chosen for the project life | Not assessed unless you add an `offset` | Future depths and overtopping are not covered |

### Vegetation, mud and ice ([vegetation-mud-ice](../vegetation-mud-ice.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Vegetation | Field-measured stem height, diameter, density and drag per zone | None: the request must give height, diameter and drag; density is 0 outside the zones | Vegetation damping scales with all four |
| Mud | Measured fluid-mud layer thickness, density and viscosity | Layer thickness must be given; density 1300 kg/m3 and viscosity 0.0076 m2/s by default | Mud damping is very sensitive to layer thickness and viscosity |

### Coastal structures ([coastal-structures](../coastal-structures.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Structure position and plan shape | As-built drawings or survey | Lines traced from OSM or Overture, marked `estimated` | A shifted line moves the shadow zone |
| Crest level, slope, width, armour | As-built drawings or survey, in the same datum as the bathymetry | Must be given for Goda or d'Angremond transmission; otherwise the line blocks all waves (transmission 0, the default) | A low or porous structure is modelled as a solid wall |
| Reflection | Value for the structure type | 0 (no reflection, the default) | Rubble mounds reflect about 0.3 to 0.5 and vertical walls up to 0.9 |
| Basin and channel depths | Recent hydrographic survey | Registry or design depths you give, or global bathymetry | Siltation can make basins much shallower than design depth |

### Validation ([validation](../validation.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Nearshore waves | Wave buoy or ADCP at or near the points that matter, with QC, depth and dates | None: the agent has no buoy comparison command yet, so nearshore results are not validated | You cannot tell how wrong nearshore Hs is |
| Offshore waves | Buoy offshore | Satellite altimetry (IMOS), only 15 km or more from the coast, QC flag 1, after 12 h spin-up | Checks the boundary and offshore wave field, not the harbour |
| Water levels | Tide gauge | None (tide gauge is listed as not assessed) | Tide-model errors go unnoticed |

### Design waves ([design-waves](../design-waves.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Long wave record | Long measured record, or a hindcast bias-corrected against buoys or altimetry | ERA5 at one offshore cell, assumed unbiased | ERA5 bias carries straight into return-period Hs |
| Return periods | Those your standard asks for | 1, 2, 5, 10, 25, 50 and 100 years | Return periods beyond 2 to 3 times the record length are marked extrapolated |
| Nearshore transfer | Calibrated SWAN set-up (good bathymetry, checked against measurements) | SWAN storm runs on whatever bathymetry the request uses | The transfer is only as good as the grid and seabed |
| Water level in storms | Gauge-based joint levels | GTSM tide plus surge per storm, or mean sea level | |

### Wave energy ([wave-energy](../wave-energy.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Energy period Te | Te from measured or modelled spectra | Te = 0.90 x Tp (JONSWAP) when only Tp is given, listed as defaulted | Power scales with Te |
| Resource data | Measured spectra and the record length the IEC class asks for | ERA5 record; results are IEC TS 62600-101 Class 1 (reconnaissance) | Not enough for feasibility or design classes |
| Local wind in maps | Wind series given to the nearshore maps | No local wind unless `--wind` is set | Nearshore power from local wind sea is missed |
| Device | Manufacturer power matrix | No device yield unless you give one | |

### Coastal impact: longshore transport, shoreline, overtopping, run-up ([coastal-impact](../coastal-impact.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Sediment grain size D50 | Samples along the beach and surf zone | 0.3 mm (medium sand), guessed | Kamphuis transport depends on D50 |
| Beach slope and profiles | Surveyed cross-shore profiles | Slope 0.05 (1:20), guessed | Transport, run-up and breaking position depend on slope |
| Berm height | Surveyed profiles | 2.0 m above MSL, guessed | Shoreline change scales with active height |
| Shoreline position | Surveyed or imagery-traced shoreline over several years for checks | OSM coastline | Shoreline change cannot be checked |
| Structure crest and geometry for overtopping | As-built survey in the right datum | Listed as `estimated` when you say so | Overtopping is very sensitive to freeboard |
| Roughness factor gamma_f | Known armour type | 0.40 (rock, two layers, permeable) for rubble mounds, 1.0 for smooth slopes and walls, listed as defaulted | |
| Foreshore slope | Surveyed | 0.02, listed as defaulted | Sets how waves break before the toe |
| Waves at the toe | SWAN output point at the toe with its depth | Hs taken at the toe when no deeper point is given, listed as defaulted | |

EurOtop discharges scatter by a factor of 2 to 3 even with perfect inputs, and results outside
the tested range of a formula are marked extrapolated.

### Operations and weather windows ([operations](../operations.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Operational limits | Limits from the vessel or contractor, with their source | None: limits and a source are required; limits you mark as a guess are listed as guessed | |
| Reference period | Duration plus contingency from the method statement | 2 x the duration, listed as defaulted | Changes operability for a reference period |
| Wave and wind record | Hourly record checked against local measurements | Hourly ERA5; a coarser record only with `--allow-coarse` | Short windows are missed in coarse records |

### Unstructured meshes ([meshing](../meshing.md))

| Input | Gives reliable results | Fallback without it | Effect |
|---|---|---|---|
| Coastline | Surveyed coastline file or imagery-traced shoreline | Overture Maps land (or OSM, GSHHG, a depth contour) | Small features below the coast size are cleaned away and logged; a wrong coast puts mesh refinement in the wrong place |
| Seabed under the mesh | Survey data as for SWAN runs above | The request's bathymetry (often GMRT or GEBCO) | A fine mesh on coarse data adds no seabed detail |
| Size zones | Zones where your key points and structures are | Coast size and any zones the request gives | Points left in coarse elements can be off by several percent |

### Site reports ([site-report](../site-report.md))

A report carries every guessed, defaulted and extrapolated item next to the number it affects,
and `python -m swanagent.numcheck` fails if one is left out. The more of the inputs above you
give, the shorter that list becomes. Give the purpose, standard and criteria from the template
so the report can say what was and was not assessed.
