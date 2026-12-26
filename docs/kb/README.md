# swan-agent Knowledge Base (`docs/kb/`)

**New here?** Read [Start here](guides/start-here.md) first: it maps common questions to pages and explains how the skills use this folder. When a run fails, read [Troubleshooting](guides/troubleshooting.md).

Each workflow in `swan-agent` has **one page** here holding what an agent or engineer must know before running or changing it: scope, inputs/outputs, method as coded, parameter table checked against the code, data sources, SWAN quirks, validation, limitations, site lessons, decisions, and references.

## Workflow pages

| Page | Covers | Modules | Scripts | Tests | Skills |
|---|---|---|---|---|---|
| [`setup`](setup.md) | install, finding SWAN, Windows DLLs, doctor, CDS key, conda-forge, build from source | `src/swanagent/setup.py`, `src/swanagent/doctor.py`, `src/swanagent/paths.py`, `src/swanagent/console.py` | `scripts/setup.py`, `scripts/build_swan.sh` | `tests/test_setup.py`, `tests/test_local.py` | `swan-wave-model` |
| [`swan-runs`](swan-runs.md) | request → spec → `.swn` → run → check → summary; physics presets, spectral/computational grids, nesting (regular, rotated, curvilinear), spherical, nonstationary, INITIAL/HOTSTART, numerics, batch, plots | `src/swanagent/request.py`, `src/swanagent/pipeline.py`, `src/swanagent/batch.py`, `src/swanagent/sweep.py`, `src/swanagent/summary.py`, `src/swanagent/results.py`, `src/swanagent/plots.py`, `src/swangen/compare.py`, `src/swangen/generator.py`, `src/swangen/keywords.py`, `src/swan_runner/__init__.py` | none | `tests/test_swanagent.py`, `tests/test_swangen.py`, `tests/test_swangen_initial.py`, `tests/test_nonstat_nesting.py`, `tests/test_plots.py`, `tests/test_swn_inputs_folder.py`, `tests/test_request_currents.py`, `tests/test_sweep.py`, `tests/test_zones.py`, `tests/test_results.py` | `swan-wave-model` |
| [`run-checks`](run-checks.md) | what `swancheck` checks after every run: convergence, outputs, spectra vs tables, top frequency, nest boundary, wet/dry-edge $H_s/d$ and `DISSURF` spikes, output points that dry or pump in the surf zone | `src/swancheck/checks.py`, `src/swancheck/parsers.py` | none | `tests/test_near_dry.py`, `tests/test_swancheck.py`, `tests/test_nonstat_nesting.py` | `swan-wave-model`, `swan-validate` |
| [`forcing`](forcing.md) | bathymetry (GMRT, GEBCO, ESRI, files), parametric and ERA5 TPAR boundaries, ERA5 2D spectra, WW3 spectra, wind, currents, OSM/Overture land, breakwater and land-cover fetches | `src/swanagent/providers.py`, `src/swanagent/fetch.py`, `src/swanagent/era5spec.py` | `scripts/compare_spectra.py` | `tests/test_era5spec.py`, `tests/test_gebco_ww3.py` | `swan-wave-model` |
| [`water-levels`](water-levels.md) | STOFS-2D-Global, GTSM reanalysis, harmonic fit, water level in requests, tide and surge in design storms | `src/swanagent/tide.py`, `src/swanagent/waterlevel.py`, `src/swanagent/gtsm.py` | `scripts/compare_tide.py` | `tests/test_water_level.py`, `tests/test_waterlevel.py`, `tests/test_gtsm.py` | `swan-wave-model`, `swan-design-waves`, `swan-coastal-impact` |
| [`vegetation-mud-ice`](vegetation-mud-ice.md) | `VEGETATION`, `MUD` (Ng 2000), `ICE`; zone fields, mud depth cap, land-cover input | (functions in `request.py`, `providers.py`, `swangen/generator.py`) | none | `tests/test_request_veg_mud_ice.py`, `tests/test_swangen_veg_mud_ice.py`, `tests/test_mud_nonstat.py`, `tests/test_second_site.py` | `swan-wave-model` |
| [`coastal-structures`](coastal-structures.md) | obstacles (constant, Goda, d'Angremond, TRANS1D/2D), diffraction, wave setup, harbour bathymetry edits, agitation, rock armour & toe sizing, crest design, berth downtime | `src/swanagent/bathyedit.py`, `src/swancheck/coastal.py`, `src/swanagent/port.py` | `scripts/validate_coastal.py`, `scripts/compare_obstacles.py`, `scripts/port_design.py` | `tests/test_coastal.py`, `tests/test_obstacles_trans.py`, `tests/test_bathyedit.py`, `tests/test_port.py` | `swan-wave-model`, `swan-validate` |
| [`validation`](validation.md) | satellite altimetry, in-situ buoy/ADCP/AWAC (CSV/NDBC/CMEMS), extended skill metrics (HH, Willmott $d$, peak/timing, Q-Q tails), SWAN test bench, A/B comparisons | `src/swanagent/validate.py`, `src/swanagent/bench.py`, `src/swancheck/cases.py`, `src/swancheck/spectra.py`, `src/swancheck/cli.py` | `scripts/verify_refrac.py` | `tests/test_validate.py`, `tests/test_swancheck.py` | `swan-validate` |
| [`design-waves`](design-waves.md) | ERA5 long record, GEV/GPD, bootstrap, storm selection, offshore-to-nearshore transfer, IFORM/ISORM contours, wind extremes, directional/seasonal EVA, climate tables, KS/AD diagnostics | `src/swanagent/extremes.py`, `src/swanagent/transfer.py`, `src/swanagent/metocean.py` | `scripts/design_waves.py` | `tests/test_extremes.py`, `tests/test_metocean.py`, `tests/test_design_waves_guards.py` | `swan-design-waves` |
| [`wave-energy`](wave-energy.md) | wave power, IEC 62600-101 parameters ($J, T_e, H_{m0}, \epsilon_0, J_{\theta,\max}, d$), MVI/SVI/COV, persistence, occurrence tables, power maps, WEC yield CLI | `src/swanagent/energy.py` | `scripts/wave_energy.py` | `tests/test_energy.py` | `swan-wave-energy` |
| [`coastal-impact`](coastal-impact.md) | shore stations, longshore transport (CERC, Kamphuis), shoreline change and sediment morphology | `src/swanagent/sediment.py` | `scripts/coastal_impact.py` | `tests/test_coastal_impact.py` | `swan-coastal-impact` |
| [`runup-overtopping`](runup-overtopping.md) | EurOtop overtopping, Stockdon run-up, structure-toe design table, joint $H_s$–SWL, TWL flooding screening and SLR scenarios | `src/swanagent/overtopping.py`, `src/swanagent/onshore.py` | shared `scripts/coastal_impact.py` | `tests/test_coastal_impact.py`, `tests/test_onshore.py` | `swan-coastal-impact` |
| [`operations`](operations.md) | weather windows, persistence, operability for a reference period, waiting time, offshore and nearshore | `src/swanagent/operations.py` | `scripts/operations.py` | `tests/test_operations.py` | `swan-operations` |
| [`meshing`](meshing.md) | unstructured meshes: coastline (Overture/OSM, GSHHG, file, contour), cleaning, size function, Triangle, SWAN mesh rules, node depths, boundary markers, `mesh build/check/plot` | `src/swanagent/mesh.py`, `src/swanagent/coast.py` | none | `tests/test_mesh.py` | `swan-wave-model` |
| [`site-report`](site-report.md) | 13-section report, decision framing, `standards_meta`, renderer, "Not assessed" rule, reproducibility bundle (`export`) | `src/swanagent/standards.py`, `src/swanagent/numcheck.py`, `src/swanagent/refcheck.py`, `src/swanagent/bundle.py` | `scripts/render_report.py` | `tests/test_report.py`, `tests/test_numcheck.py`, `tests/test_refcheck.py`, `tests/test_disclosure.py`, `tests/test_bundle.py` | `swan-site-report` |
| [`convert`](convert.md) | a finished run as NetCDF, GeoTIFF, GeoPackage and Excel (`convert`): projection, exact coordinates, interpolation, checks after writing | `src/swanagent/convert.py` | none | `tests/test_convert.py` | `swan-wave-model` |
| [`figures`](figures.md) | figure style system, semantic palettes, CVD/contrast checks, built-in themes, metadata & caption sidecars, figure catalogue | `src/swanagent/style.py` | none | `tests/test_style.py` | `swan-site-report` |

Exempt from single-page ownership: `src/swanagent/cli.py`, package `__init__.py` (except `src/swan_runner/__init__.py`) and `__main__.py`, `scripts/install_skills.py`, and `scripts/check_kb_touch.py`.

## Site pages

| Site | Page | Region | Workflows |
|---|---|---|---|
| Pelabuhan Ratu | [`sites/pelabuhanratu.md`](sites/pelabuhanratu.md) | West Java, Indonesia | `swan-runs`, `forcing`, `water-levels`, `coastal-structures`, `validation`, `design-waves`, `wave-energy`, `coastal-impact`, `site-report` |
| Demak | [`sites/demak.md`](sites/demak.md) | Central Java, Indonesia | `swan-runs`, `forcing`, `vegetation-mud-ice` |

## Guides

General guidance that is not tied to one workflow module or one site. Installed skill copies bundle every page in `guides/`:

- [Start here](guides/start-here.md): what is where in the knowledge base, which page answers which question, and how skills and installed copies use it.
- [Troubleshooting](guides/troubleshooting.md): SWAN quirks, data access errors and common failures by symptom, each pointing to the workflow page that records it.
- [Datums, directions, units and time](guides/conventions.md): vertical datums of each data source, direction conventions, units, constants time handling, and the rule for disclosing guesses, defaults and extrapolation.
- [Checking references, DOIs and clauses](guides/references.md): what makes a `references.bib` entry `verified`, the `refcheck` DOI, source and clause checks, and how to check clauses against PDFs Faris supplies.
- [Project context and input quality](guides/project-context.md): what to tell the agent about your project, and per workflow which high-resolution or measured inputs give reliable results and what the code falls back to; fill in the [template](guides/project-context-template.md).
- [Using the skills in Claude Science](guides/claude-science.md): adding the skills to Anthropic's Claude Science desktop app, its own Python environment, folders and network hosts to allow, and the CDS key in its sandbox.
- [Parallel runs: OpenMP, MPI, clusters and many servers](guides/parallel-runs.md): when to use `--threads`, `--mpi N`, a host file or `batch --shard K/N`, building SWAN with MPI (`setup --mpi`, Linux, macOS, Windows + MSYS2), MPI on unstructured meshes (Metis), and SWAN's limits under MPI.
- [Weather windows and downtime: what drives them in each ocean](guides/weather-windows-global.md): seasons, swell versus wind sea, limiting factors and tropical cyclone seasons per ocean basin and regime, for the `operations` workflow ([page](operations.md), [spec](../specs/operations.md)).

## How to read and cite

- **Source of truth:** the code wins. If a page disagrees with the code, report it and fix the page (or open an issue if the code disagrees with the literature).
- **Citations:** pages cite [`references.bib`](references.bib) using pandoc syntax `[@key]` or `[@key, ch. 3]`. Every entry in `references.bib` carries `x-status = {verified}` (checked against a publisher page, library index, SWAN 41.51 manual, or full text) or `x-status = {unverified}` (with `x-note` explaining what is missing). `x-checked` is the date the entry was carried over or last looked at; on an `unverified` entry, `x-checked-against` names where it was looked for, not a confirmation (the `x-note` says what could not be confirmed).
- **Conventions** (full list in [Datums, directions, units and time](guides/conventions.md)): directions are nautical coming-from (clockwise from north, `SET NAUTICAL`), except ambient currents which are oceanographic going-towards. Water levels are positive up from bathymetry datum (MSL for GMRT/GEBCO). $g = 9.81\ \text{m/s}^2$ and $\rho = 1025\ \text{kg/m}^3$ unless stated.
- **Consistency checks:** `pytest tests/test_kb.py` verifies page templates, module ownership, skill links, citations, code constants, stale values, sizes, and internal links. New workflows copy [`_template.md`](_template.md).
