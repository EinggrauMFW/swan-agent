# swan-agent 🌊

[![tests](https://github.com/EinggrauMFW/swan-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/EinggrauMFW/swan-agent/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/EinggrauMFW/swan-agent)](https://github.com/EinggrauMFW/swan-agent/releases)
[![downloads](https://img.shields.io/github/downloads/EinggrauMFW/swan-agent/total?label=release%20downloads)](https://github.com/EinggrauMFW/swan-agent/releases)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25283360.svg)](https://doi.org/10.5281/zenodo.25283360)
[![preprint](https://img.shields.io/badge/preprint-EarthArXiv_10.31223%2FX5JG06-b31b1b)](https://doi.org/10.31223/X5JG06)
[![project page](https://img.shields.io/badge/project_page-einggraumfw.github.io-0f766e)](https://einggraumfw.github.io/projects/swan-agent/)
[![licence: GPL-3.0-or-later](https://img.shields.io/badge/licence-GPL--3.0--or--later-blue)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

🇮🇩 **Bahasa Indonesia:** [Panduan mulai cepat (quick-start guide)](docs/mulai-cepat.md) — ditulis untuk v0.3.1; mencakup pemasangan, demo pantai miring, dan cara membaca PASS / WARN / FAIL.

## Purpose 🎯

swan-agent runs the [SWAN](https://swanmodel.sourceforge.io/) spectral wave model from a short
YAML request or a plain-language ask to an AI assistant, checks the run, and reports wave
height, period and direction at the points you care about. On top of single runs it covers
the usual coastal and metocean studies: design waves, water levels, wave energy, sediment
transport, overtopping, weather windows and a traceable site report. Everything runs on your
own computer (Windows, Linux or macOS).

📄 **Preprint:** the design, checks and limits of swan-agent are described in a paper on EarthArXiv,
[doi.org/10.31223/X5JG06](https://doi.org/10.31223/X5JG06) (30 December 2026, not peer reviewed).

![swan-agent example outputs for Pelabuhan Ratu, West Java](docs/figures/readme_overview.png)

*Example outputs for Pelabuhan Ratu, West Java: storm wave map, 100-year design waves at the
port, seasonal wave power and longshore drift. From the [example site report](docs/examples/pelabuhanratu/report.pdf).*

> ⚠️ **Research and demonstration tool, not for engineering design.** swan-agent sets up and
> checks SWAN runs; it does not replace a coastal engineer's judgement. It is checked against
> the SWAN test bench (analytical cases and the Haringvliet buoys) and offshore satellite
> altimetry at one site, and has not been calibrated against a buoy, tide gauge or survey at
> any real site. Inputs you do not give are guessed and marked as such in every output.
> The software comes with no warranty (see [Licence](#licence-)).

## Quick installation 💻

Needs Python 3.10+ and git.

```bash
git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
python scripts/setup.py                             # installs the package, gets SWAN 41.51, runs a test
```

Then try the demo, a 4 km sloping beach with a 2 m swell (about 10 seconds):

```bash
python -m swanagent request examples/sloping_beach.yaml -o runs/beach
```

It prints `PASS`, Hs, period and direction at three points and along a transect, the
assumptions it made, and draws five figures in `runs/beach/figures/`.
Full options (offline install, conda, building SWAN, the Copernicus CDS key):
[docs/install.md](docs/install.md).

## What it can do 🧰

| Workflow | What you get | Read more |
|---|---|---|
| Wave runs | Stationary or time-varying SWAN runs on regular, nested, lon/lat or unstructured grids (including flexible meshes), from ERA5, WW3 or your own waves and wind, with figures and a PASS / WARN / FAIL check | [usage](docs/usage.md), [swan-runs](docs/kb/swan-runs.md), [forcing](docs/kb/forcing.md), [meshing](docs/kb/meshing.md) |
| Harbours and structures | Breakwaters, transmission and reflection, diffraction, wave setup, harbour bathymetry edits | [coastal-structures](docs/kb/coastal-structures.md) |
| Water levels | Tide and storm surge (STOFS, GTSM) in runs and design storms | [water-levels](docs/kb/water-levels.md) |
| Validation | Hs against satellite altimetry and buoys, the SWAN test bench, A/B comparisons | [validation](docs/kb/validation.md) |
| Design waves | 1- to 100-year Hs offshore and nearshore from a 40+ year ERA5 record (GEV/GPD) | [design-waves](docs/kb/design-waves.md) |
| Wave energy | Wave power (kW/m), occurrence tables, seasonal means, power maps | [wave-energy](docs/kb/wave-energy.md) |
| Coastal impact | Longshore transport, shoreline change hotspots, run-up and overtopping (EurOtop 2018) | [coastal-impact](docs/kb/coastal-impact.md) |
| Operations | Weather windows, downtime and waiting time for limits you give | [operations](docs/kb/operations.md) |
| Files for GIS and Excel | A finished run as NetCDF, GeoTIFF, GeoPackage and Excel, each checked against the run after writing | [convert](docs/kb/convert.md) |
| Site report | A 13-section report where every number is traced to the run behind it | [site-report](docs/kb/site-report.md) |

## Use it from an AI assistant 🤖

Seven skills in `.agents/skills/` let Claude, Antigravity and other assistants turn an ask
like "what are the waves at the harbour mouth for a 3 m swell from the south-west?" into a
run, and report the result with its assumptions. Install them with
`python scripts/install_skills.py claude` (or `antigravity`, `zip`, `claude-science`).
Details for each tool: [docs/ai-assistants.md](docs/ai-assistants.md).

Before a real study, tell the agent what you are working on with the
[project context template](docs/kb/guides/project-context-template.md). Without it the agent
fills every gap with open global data and code defaults, so the numbers answer a generic
question rather than yours. See a [filled example](docs/examples/project-context-pelabuhanratu.md).

## Docs 📚

| Start with | For |
|---|---|
| [Cheatsheet](docs/cheatsheet.md) | Every workflow: an example ask, the command, inputs, outputs and where it runs |
| [Install](docs/install.md) | Setup, SWAN itself, the CDS key, offline and conda installs |
| [Usage](docs/usage.md) | Every command, the full request format, figures, batch runs and sweeps |
| [AI assistants](docs/ai-assistants.md) | Skills for Claude, Antigravity, Claude Science and other tools |
| [Knowledge base](docs/kb/README.md) | One page per workflow: method, defaults, data, SWAN quirks, limits, references |
| [Methods](docs/methods.md) | Equations and primary references behind each workflow |
| [Example site report](docs/examples/pelabuhanratu/report.md) | Pelabuhan Ratu, West Java ([PDF](docs/examples/pelabuhanratu/report.pdf)) |
| [Troubleshooting](docs/kb/guides/troubleshooting.md) | Common failures by symptom |
| [Project overview](https://einggraumfw.github.io/projects/swan-agent/) | Verification summary, open items, and portfolio context |
| [llms.txt](llms.txt) | Machine-readable index for AI assistants and search engines |

## How it works ⚙️

```
site request (YAML) --swanagent.request--> swangen spec --swangen--> .swn --swan_runner--> SWAN 41.51
      --swancheck--> PASS / WARN / FAIL --swanagent.summary--> Hs, period, direction at your points
```

| Package | What it does |
|---|---|
| `swanagent` | The pipeline and CLI: request -> spec -> run -> check -> summary; data providers (depth, wind, boundary waves); the study workflows |
| `swangen` | Writes a SWAN command file (`.swn`) from a YAML spec, in SWAN's command order, and validates it against the user manual |
| `swan_runner` | Runs `swan.exe` the way `swanrun` does and parses `.prt`, TABLE and SPEC output |
| `swancheck` | Checks a run: normal end, errors, convergence, outputs present, and Hs/Tm01 vs reference, analytical or buoy data |

Tests: `pytest -q` (see [tests and benchmarks](docs/usage.md#tests-and-benchmarks)).

## Development Status & Help Wanted 🛠️

> **Stability note (research & demonstration stage):** `swan-agent` is under active development
> beyond `v0.3.3` and is **not** production-qualified for engineering design. Core workflows run
> real SWAN 41.51 simulations and pass 1,600+ automated tests plus required real-solver CI checks,
> but known limitations remain: no real-site nearshore buoy or tide-gauge calibration has been
> completed yet (only the SWAN test bench, Haringvliet 1982, and offshore satellite altimetry),
> candidate cross-run tolerances and the offline synthetic reference study await independent
> replication on other machines, vertical datum conversions are not automated, and the SWAN manual
> does not support wave set-up (`SETUP`) on several OpenMP threads (four cases gave results
> identical to `--threads 1`; the report carries a note). Any unspecified input falls
> back to open global data or code defaults and is disclosed in `standards_meta`.

### Working today vs. planned

| Area | Working today (on `main`) | Planned (`v0.4+`) |
|---|---|---|
| **SWAN execution** | Stationary & nonstationary runs; regular, rotated, curvilinear, nested, spherical, and flexible unstructured meshes (`domain.type: flexible`); OpenMP & MPI (`--mpi N`, `setup --mpi`, `batch --shard`); batch reuse decided by a resolved-input run record, with required output files checked by SHA-256 against what the run produced | MPI land-mask (`EXCEPTION`) load balancing & OpenMP `SETUP` guard *(planned, `v0.5+`)* |
| **Forcing & bathymetry** | GMRT, GEBCO, ESRI ASCII; ARCO-ERA5 parametric/wind; Open-Meteo ERA5 wave and wind records (free API for non-commercial use); ERA5 2D spectra (CDS); WW3 2D spectra; STOFS-2D-Global & GTSM water levels; OSM/Overture coastlines & land cover; bounded provider retries with attempt history | Regional forcing/bathymetry providers and local tide-gauge connectors *(planned, `v0.4`)*; CMIP6 wave-climate projections *(planned, `v0.5+`)* |
| **Studies & checks** | Design waves (GEV/GPD, IFORM/ISORM, transfer guards), IEC 62600-101 wave energy & WEC yield, port agitation/armour/crest/downtime, CERC/Kamphuis sediment, EurOtop 2018 overtopping, Stockdon run-up, TWL/SLR screening, weather windows, 13-section site reports, split quality record, structured provenance, portable SHA-256 restore bundles, NetCDF / GeoTIFF / GeoPackage / Excel files and point spectra (`convert`) | Uncertainty propagation beyond extreme-value bootstrap *(planned, `v0.4+`)*; automated vertical datum transforms *(planned, `v0.5+`)*; formal engineering review modes *(planned, `v0.5+`)* |
| **Validation & reproducibility** | SWAN test bench (12 runs), IMOS satellite altimetry (regular & unstructured grids), in-situ buoy/ADCP/AWAC parser & skill metrics (CSV/NDBC/CMEMS), solver identity capture, required real-SWAN CI, candidate cross-run tolerances & offline synthetic reference study | Independent cross-machine replication of the synthetic reference study to promote candidate tolerances *(open, [#111](https://github.com/EinggrauMFW/swan-agent/issues/111))*; nearshore in-situ buoy & tide-gauge field validation benchmarks and calibration workflows *(planned, `v0.4`)* |
| **AI assistants** | Seven skills for Claude, Antigravity and other coding agents, with the knowledge base and a troubleshooting guide; `swanagent spec` previews a request without running SWAN | Stricter request checks ([#167](https://github.com/EinggrauMFW/swan-agent/issues/167)) and an assistant benchmark ([#168](https://github.com/EinggrauMFW/swan-agent/issues/168)) *(planned, `v0.4`)*; input check in SWAN and manual lookup *(under consideration, `v0.5+`)* |

### Recent release momentum

- **v0.2.0** — Full coastal & metocean workflow suite (design waves, wave energy, coastal impact, port design, operations, 13-section traceable site reports), flexible unstructured meshes, MPI support, and 7 cross-assistant AI skills.
- **v0.2.1** — Safe resumable batch runs with atomic markers and case ledgers, near-dry / surf-zone `swancheck` diagnostics, nonstationary accuracy checks, and design-wave transfer extrapolation guards.
- **v0.3.0 (Reproducible Scientific Execution)** — required real-SWAN solver CI, split quality record, SHA-256 restore bundles, candidate cross-run tolerances, bounded provider retries, solver identity & reuse policy, structured provenance, offline synthetic reference study, resolved-input run record with batch integration, and output-file integrity checks before batch reuse.
- **v0.3.1** — Fixes from a full review and a run of every workflow: a run its runner does not trust is FAIL and never reused, storm-consistent environmental contours, working longshore and structure-toe commands, Courant guard as SWAN applies it, EurOtop run-up factors, and UTF-8 names on Windows. Some results need redoing: see the [release notes](https://github.com/EinggrauMFW/swan-agent/releases/tag/v0.3.1).
- **v0.3.2** — Wave set-up runs with triads no longer fail when set-up floods dry ground, hours without waves count as zero in wave energy, a request never deletes your own files, one-command setup works on Intel Macs, names like "Đà Nẵng" run on Windows, and finished runs convert to NetCDF, GeoTIFF, GeoPackage and Excel. Some results change: see the [release notes](https://github.com/EinggrauMFW/swan-agent/releases/tag/v0.3.2).
- **v0.3.3** — Same model code as v0.3.2 with the right version number: v0.3.2 was tagged before its version change and reports itself as 0.3.1.
- **On `main`, not yet released** — point spectra export to NetCDF and CSV with a Parseval check ([PR #162](https://github.com/EinggrauMFW/swan-agent/pull/162)), and WEC yield from full spectra, year-to-year energy estimates and a wave resource file for NREL SAM ([PR #161](https://github.com/EinggrauMFW/swan-agent/pull/161)).
- **Preprint** — a paper describing swan-agent is on EarthArXiv since 30 December 2026: [doi.org/10.31223/X5JG06](https://doi.org/10.31223/X5JG06) (not peer reviewed).

### Roadmap & Help Wanted 🤝

Open items have **no promised deadlines**—contributions of data,
review, benchmarks, or documentation are just as welcome as code (see
[CONTRIBUTING.md](CONTRIBUTING.md) for setup, PR checks, and Zenodo/citation credit). Browse the
[GitHub Issue Tracker](https://github.com/EinggrauMFW/swan-agent/issues), jump straight to
[`help wanted`](https://github.com/EinggrauMFW/swan-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)
or [`good first issue`](https://github.com/EinggrauMFW/swan-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22),
or file against the [`development`](https://github.com/EinggrauMFW/swan-agent/milestone/3) milestone if you are testing `main`.

```mermaid
flowchart LR
    A["v0.2.0<br/>workflows, skills,<br/>flexible mesh, MPI"]:::done
    B["v0.2.1<br/>safe batch resume"]:::done
    C["v0.3.0<br/>reproducible scientific<br/>execution"]:::done
    D["v0.3.1<br/>review and<br/>workflow fixes"]:::done
    E["v0.3.2, v0.3.3<br/>set-up and energy fixes,<br/>GIS and Excel files"]:::done
    F["v0.4<br/>field validation,<br/>request checks,<br/>assistant benchmark"]:::now
    G["v0.5 to v0.9<br/>review modes, datums,<br/>refactor, pilot"]:::later
    H["v1.0"]:::later
    A --> B --> C --> D --> E --> F --> G --> H
    classDef done fill:#2e7d32,stroke:#1b5e20,color:#fff
    classDef now fill:#ef6c00,stroke:#e65100,color:#fff
    classDef later fill:#eceff1,stroke:#90a4ae,color:#37474f
```

| Milestone | Focus | State | Help Wanted (expertise needed) | Issue |
|---|---|---|---|---|
| **v0.3.0** | Independent cross-machine replication of the offline synthetic reference study (`RUN-05` / `RUN-10`) | Merged (rehearsal); independent replication open | **Independent testers (Linux/macOS/Windows):** run the offline reference study on your own SWAN 41.51 build to help evaluate candidate tolerances. | [#111](https://github.com/EinggrauMFW/swan-agent/issues/111) |
| **v0.3.0** | Resolved-input run record & batch integration (`RUN-01`) | Merged (PRs 108, 109, 119) | Review of edge cases in nested, MPI, and provider-backed batch workflows. | — |
| **v0.3.0** | Output-file SHA-256 verification before batch reuse (`RUN-07`) | Merged (PR 123) | **SWAN power users:** review of required vs. optional output roles across SWAN deck types. | [#112](https://github.com/EinggrauMFW/swan-agent/issues/112) |
| **v0.4** | Export SWAN point spectra to NetCDF and CSV with Parseval checks | Merged after v0.3.3 ([PR #162](https://github.com/EinggrauMFW/swan-agent/pull/162)) | — | [#159](https://github.com/EinggrauMFW/swan-agent/issues/159) |
| **v0.4** | Spectral WEC yield, interannual energy estimates and NREL SAM wave resource export | Merged after v0.3.3 ([PR #161](https://github.com/EinggrauMFW/swan-agent/pull/161)) | — | [#160](https://github.com/EinggrauMFW/swan-agent/issues/160) |
| **v0.4** | In-situ validation scores one chosen output point, compares Tp and reads UTC offsets | Fix in review ([PR #165](https://github.com/EinggrauMFW/swan-agent/pull/165)); until it merges, in-situ scores of runs with several output points mix the points | — | [#164](https://github.com/EinggrauMFW/swan-agent/issues/164) |
| **v0.4** | Refuse misspelt settings and impossible values in requests, with errors that name the fix | Planned; until it is fixed, misspelt settings inside `domain`, `waves`, `wind` and `physics` are ignored without a warning, and a negative wave height still runs | — | [#167](https://github.com/EinggrauMFW/swan-agent/issues/167) |
| **v0.4** | Benchmark for AI assistants that use swan-agent, scored on the wave results as well as on whether SWAN finishes | Planned | — | [#168](https://github.com/EinggrauMFW/swan-agent/issues/168) |
| **v0.4** | Nearshore buoy & ADCP/AWAC field validation | Planned | **Coastal engineers & oceanographers:** openly shareable nearshore wave buoy / ADCP / AWAC datasets paired with local bathymetry. | [#113](https://github.com/EinggrauMFW/swan-agent/issues/113) |
| **v0.4** | Tide-gauge benchmarks & vertical datum workflows | Planned | **Hydrographers & metocean engineers:** local tide-gauge validation cases and regional vertical datum offset conventions (MSL, LAT, Chart Datum, NAVD88). | [#114](https://github.com/EinggrauMFW/swan-agent/issues/114) |
| **v0.4** | Regional forcing & bathymetry providers | Planned | **Regional modelers & Python devs:** loaders/fetchers for regional wave/wind hindcasts (e.g., CMEMS regional waves, NOAA NDBC/CO-OPS, national bathymetry portals). | [#115](https://github.com/EinggrauMFW/swan-agent/issues/115) |
| **v0.4** | SWAN_GPU as an opt-in solver for stationary runs, with a record of GPU or CPU use, batches and a Windows guide | Planned | — | [#127](https://github.com/EinggrauMFW/swan-agent/issues/127), [#138](https://github.com/EinggrauMFW/swan-agent/issues/138), [#139](https://github.com/EinggrauMFW/swan-agent/issues/139), [#140](https://github.com/EinggrauMFW/swan-agent/issues/140) |
| **v0.4** | Worked example site outside Indonesia | Planned | — | [#141](https://github.com/EinggrauMFW/swan-agent/issues/141) |
| **v0.4** | Documentation & worked tutorials | Done (PR 121) | **Technical writers & first-time contributors:** split `docs/kb/coastal-impact.md` (at its 24 KB limit) and add a worked buoy-validation tutorial. | [#116](https://github.com/EinggrauMFW/swan-agent/issues/116) |
| **v0.5+** | AI assistant reliability: a quick input check in SWAN before a long run, a manual lookup command, and a reviewed record of past failures and fixes | Under consideration | — | — |

## Frequently asked questions ❓

**What is swan-agent?**
`swan-agent` is an open-source Python CLI and AI-assistant skill suite that automates setting up, running, checking, and summarising [SWAN 41.51](https://swanmodel.sourceforge.io/) spectral wave simulations on your local machine (Windows, Linux, or macOS).

**Which wave, bathymetry, and water-level datasets are supported?**
Built-in providers fetch GMRT and GEBCO bathymetry, ERA5 parametric and 2D wave spectra, WAVEWATCH III (WW3) spectra, STOFS-2D-Global and GTSM water levels, and OSM/Overture coastlines — or use your own local survey, buoy, and forcing files.

**Which coastal and metocean workflows does it cover?**
Single and nested/unstructured SWAN runs, harbour agitation and breakwater transmission/reflection/diffraction, extreme design waves (1- to 100-year GEV/GPD), IEC 62600-101 wave energy resource assessment, longshore sediment transport (CERC/Kamphuis), EurOtop 2018 overtopping and Stockdon run-up, marine weather windows, satellite/buoy validation, and traceable 13-section site reports.

**Can I use swan-agent with Claude Code, Antigravity, or other AI coding agents?**
Yes. Seven tool-neutral skills live in `.agents/skills/` and can be installed for Claude Code, Antigravity, Claude Science, or exported as a zip with `python scripts/install_skills.py`.

## Citing 📖

When publishing results generated with swan-agent, please cite both the upstream SWAN model
([Booij et al., 1999](https://agupubs.onlinelibrary.wiley.com/doi/10.1029/98JC02622);
[Ris et al., 1999](https://agupubs.onlinelibrary.wiley.com/doi/10.1029/1998JC900123);
[SWAN Team, 2024](https://swanmodel.sourceforge.io/)) and this repository. If you describe
how swan-agent works, cite the preprint too:

- Booij, N., Ris, R. C., & Holthuijsen, L. H. (1999). A third-generation wave model for coastal
  regions: 1. Model description and validation. *Journal of Geophysical Research: Oceans*,
  104(C4), 7649–7666. <https://agupubs.onlinelibrary.wiley.com/doi/10.1029/98JC02622>
- Ris, R. C., Holthuijsen, L. H., & Booij, N. (1999). A third-generation wave model for coastal
  regions: 2. Verification. *Journal of Geophysical Research: Oceans*, 104(C4), 7667–7681.
  <https://agupubs.onlinelibrary.wiley.com/doi/10.1029/1998JC900123>
- SWAN Team. (2024). *SWAN User Manual and SWAN Scientific and Technical Documentation, version
  41.51*. Delft University of Technology. <https://swanmodel.sourceforge.io/>
- Winawan, M. F. (2026). *swan-agent: Run the SWAN spectral wave model from plain requests*.
  Zenodo. <https://doi.org/10.5281/zenodo.25283360>
- Winawan, M. F. (2026). *swan-agent: an open toolkit for setting up, checking and reporting SWAN wave model runs through AI assistants, with traceable numbers and disclosed guesses*.
  EarthArXiv (preprint, not peer reviewed). <https://doi.org/10.31223/X5JG06>

```bibtex
@article{booij1999swan,
  title   = {A third-generation wave model for coastal regions: 1. Model description and validation},
  author  = {Booij, N. and Ris, R. C. and Holthuijsen, L. H.},
  journal = {Journal of Geophysical Research: Oceans},
  volume  = {104},
  number  = {C4},
  pages   = {7649--7666},
  year    = {1999},
  doi     = {10.1029/98JC02622},
  url     = {https://agupubs.onlinelibrary.wiley.com/doi/10.1029/98JC02622}
}

@article{ris1999swan,
  title   = {A third-generation wave model for coastal regions: 2. Verification},
  author  = {Ris, R. C. and Holthuijsen, L. H. and Booij, N.},
  journal = {Journal of Geophysical Research: Oceans},
  volume  = {104},
  number  = {C4},
  pages   = {7667--7681},
  year    = {1999},
  doi     = {10.1029/1998JC900123},
  url     = {https://agupubs.onlinelibrary.wiley.com/doi/10.1029/1998JC900123}
}

@manual{swanteam2024manual,
  title        = {SWAN User Manual and SWAN Scientific and Technical Documentation, version 41.51},
  author       = {{SWAN Team}},
  organization = {Delft University of Technology},
  year         = {2024},
  url          = {https://swanmodel.sourceforge.io/}
}

@software{swanagent,
  title     = {swan-agent: Run the SWAN spectral wave model from plain requests},
  author    = {Winawan, Muhammad Faris},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25283360},
  url       = {https://github.com/EinggrauMFW/swan-agent}
}

@misc{winawan2026swanagent,
  title        = {swan-agent: an open toolkit for setting up, checking and reporting SWAN wave model runs through AI assistants, with traceable numbers and disclosed guesses},
  author       = {Winawan, Muhammad Faris},
  year         = {2026},
  howpublished = {EarthArXiv},
  note         = {Preprint, not peer reviewed},
  doi          = {10.31223/X5JG06},
  url          = {https://doi.org/10.31223/X5JG06}
}
```

Full bibliography for all workflows and datasets: [docs/kb/references.bib](docs/kb/references.bib).

## Licence 📄

This repository is licensed under the GNU GPL v3 or later (see `LICENSE`). SWAN is developed
by Delft University of Technology and distributed under its own GPL terms; it is not
included here and runs as a separate program. The swangen specs in `src/swangen/specs/`
describe the SWAN test-bench cases; cite SWAN as its developers ask when you publish results.
