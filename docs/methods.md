# swan-agent methods (index)

Workflow methods, equations, parameter defaults, SWAN 41.51 quirks, limitations, and verified
references have moved to the per-workflow knowledge base in [`docs/kb/`](kb/README.md) with
a single bibliography in [`docs/kb/references.bib`](kb/references.bib). This stub stays so
existing reports (such as [`docs/examples/pelabuhanratu/report.md`](examples/pelabuhanratu/report.md))
that cite `docs/methods.md` still resolve.

## Conventions

- **Directions:** nautical, "coming from", clockwise from north (SWAN `SET NAUTICAL`), except
  ambient currents which are oceanographic "going towards".
- **Vertical datum:** water levels are positive up from the bathymetry datum (mean sea level
  for GMRT/GEBCO).
- **Constants:** $g = 9.81\ \text{m/s}^2$ and sea water density $\rho = 1025\ \text{kg/m}^3$
  unless stated otherwise on the workflow page.

## Section map

| Old `docs/methods.md` section | Knowledge base page |
|---|---|
| §1 SWAN runs: physics and numerics (1.1–1.4) | [`docs/kb/swan-runs.md`](kb/swan-runs.md#method) and [`docs/kb/vegetation-mud-ice.md`](kb/vegetation-mud-ice.md#method) |
| §2 Boundary and wind forcing (2.1–2.5) | [`docs/kb/forcing.md`](kb/forcing.md#method) |
| §3 Water levels: tide and surge (3.1–3.3) | [`docs/kb/water-levels.md`](kb/water-levels.md#method) |
| §4 Validation against satellite altimetry | [`docs/kb/validation.md`](kb/validation.md#method) |
| §5 Design waves (extreme values, 5.1–5.2) | [`docs/kb/design-waves.md`](kb/design-waves.md#method) |
| §6 Coastal structures (obstacles, diffraction, setup, bathy edits) | [`docs/kb/coastal-structures.md`](kb/coastal-structures.md#method) |
| §7 Wave energy resource (7.1–7.3) | [`docs/kb/wave-energy.md`](kb/wave-energy.md#method) |
| §8 Coastal impact (longshore, shoreline, overtopping, run-up) | [`docs/kb/coastal-impact.md`](kb/coastal-impact.md#method) |
| §9 Model checks (test bench and coastal reference solutions) | [`docs/kb/validation.md`](kb/validation.md#checks-and-validation) and [`docs/kb/coastal-structures.md`](kb/coastal-structures.md#checks-and-validation) |
| §10 Corrections to earlier overview | `## Decisions` in [`swan-runs.md`](kb/swan-runs.md#decisions), [`vegetation-mud-ice.md`](kb/vegetation-mud-ice.md#decisions), [`coastal-impact.md`](kb/coastal-impact.md#decisions) |
| §11 Not implemented | `## Limitations and open issues` on each workflow page |
| §12 References | [`docs/kb/references.bib`](kb/references.bib) |
