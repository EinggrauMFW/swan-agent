# swan-agent 🌊

[![tests](https://github.com/EinggrauMFW/swan-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/EinggrauMFW/swan-agent/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/EinggrauMFW/swan-agent)](https://github.com/EinggrauMFW/swan-agent/releases)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25283360.svg)](https://doi.org/10.5281/zenodo.25283360)
[![project page](https://img.shields.io/badge/project_page-einggraumfw.github.io-0f766e)](https://einggraumfw.github.io/projects/swan-agent/)
[![licence: GPL-3.0-or-later](https://img.shields.io/badge/licence-GPL--3.0--or--later-blue)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

## Purpose 🎯

swan-agent runs the [SWAN](https://swanmodel.sourceforge.io/) spectral wave model from a short
YAML request or a plain-language ask to an AI assistant, checks the run, and reports wave
height, period and direction at the points you care about. On top of single runs it covers
the usual coastal and metocean studies: design waves, water levels, wave energy, sediment
transport, overtopping, weather windows and a traceable site report. Everything runs on your
own computer (Windows, Linux or macOS).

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

## Roadmap 🗺️

```mermaid
flowchart LR
    A["v0.2.0<br/>workflows, skills,<br/>flexible mesh, MPI"]:::done
    B["v0.2.1<br/>safe batch resume"]:::done
    C["v0.3.0<br/>reproducible scientific<br/>execution"]:::now
    D["v0.4<br/>field validation"]:::later
    E["v0.5 to v0.9<br/>review modes, datums,<br/>refactor, pilot"]:::later
    F["v1.0"]:::later
    A --> B --> C --> D --> E --> F
    classDef done fill:#2e7d32,stroke:#1b5e20,color:#fff
    classDef now fill:#ef6c00,stroke:#e65100,color:#fff
    classDef later fill:#eceff1,stroke:#90a4ae,color:#37474f
```

Green is released, orange is in progress, gray is planned. Work on v0.3.0 so far:

| Item | What it adds | State |
|---|---|---|
| RUN-02 | Required solver CI job (real SWAN runs) | Merged |
| RUN-03 | Quality record split from the legacy status | Merged |
| RUN-04 | Bundle restore with SHA-256 pre-flight check | Merged |
| RUN-05 | Same-profile tolerances and comparator | Merged |
| RUN-06 | Bounded provider retries with attempt history | Merged |
| RUN-09 | Structured provenance in `standards_meta` | Merged |
| RUN-10 | Offline synthetic reference study | Merged |
| RUN-08 | Record the solver that actually ran, reuse policy | In review |
| RUN-01 | Run manifest | To do |
| RUN-07 | Output integrity checks | To do |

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
[SWAN Team, 2024](https://swanmodel.sourceforge.io/)) and this repository:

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
```

Full bibliography for all workflows and datasets: [docs/kb/references.bib](docs/kb/references.bib).

## Licence 📄

This repository is licensed under the GNU GPL v3 or later (see `LICENSE`). SWAN is developed
by Delft University of Technology and distributed under its own GPL terms; it is not
included here and runs as a separate program. The swangen specs in `src/swangen/specs/`
describe the SWAN test-bench cases; cite SWAN as its developers ask when you publish results.
