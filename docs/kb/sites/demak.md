---
site: demak
region: Central Java, Indonesia
bbox: [110.1, -7.0, 110.8, -6.4]
examples:
  - examples/demak_mangrove.yaml
  - examples/operations_demak.yaml
periods:
  - "2025-01-26 to 2025-02-01 (NW-monsoon storm)"
workflows: [swan-runs, forcing, vegetation-mud-ice, operations, meshing]
---

# Demak (Central Java, Indonesia)

Second real site modelled with `swan-agent` (Dec 2026): the Sayung–Wedung coast on the north coast of Central Java — a muddy, subsiding, mangrove-fringed shore exposed to Java Sea NW-monsoon wind sea. Site, event, mangrove parameters, and mud parameters were Claude's choice and are **all marked as guesses** (no local survey or buoy data).

## Domain, grids, and event

- **Event:** 26 Jan – 1 Feb 2025 (`examples/demak_mangrove.yaml`), chosen as the largest ERA5 $H_s$ off Demak in 2023–2025: **2.03 m** on 29 Jan 2025 21 UTC, wind ~**11.6 m/s** from WNW.
- **Forcing:** GMRT bathymetry (`gmrt_demak.asc`), ARCO-ERA5 wind and boundary waves (N and W sides, 0.25° spacing), NOAA STOFS `htp` tide (micro-tidal, about ±0.5 m), 20-min time step, 1-hr point output, 3-hr map output.
- **Coarse Java Sea grid (`demak`):** origin `[110.1, -7.0]`, extent `[0.7, 0.6]` (110.1–110.8°E, 7.0–6.4°S), resolution `0.005` deg (~550 m). Points: `OFFSHORE` (110.30°E, 6.50°S), `SEMARANG_BAY` (110.40°E, 6.85°S), `DEMAK_OFF` (110.45°E, 6.80°S).
- **Nested Demak coast grid (`demak_coast`):** origin `[110.42, -6.96]`, extent `[0.20, 0.24]`, resolution `0.001` deg (~110 m). Points: `DEMAK_OFF` (110.45°E, 6.80°S), `SAYUNG` (110.465°E, 6.915°S), `TIMBULSLOKO` (110.49°E, 6.885°S), `MORODEMAK` (110.53°E, 6.83°S), `WEDUNG` (110.551°E, 6.78°S — moved from 110.56°E which is land on GMRT; ~1.9 m deep here); transect `SAYUNGX`.

## Guessed inputs

- **Mangroves:** polygons fetched from Overture Maps / ESA WorldCover (`fetch landcover --kind mangrove`), with `nstems: 20`, `height: 1.0` m, `diameter: 0.05` m, `drag: 1.0` — all **GUESSED**.
- **Fluid mud (Ng 2000):** uniform layer over the whole nest with `layer: 0.3` m, `rhom: 1300` $\text{kg/m}^3$, `viscm: 0.0076` $\text{m}^2/\text{s}$ — all **GUESSED**.

## Results (Dec 2026)

Peak occurred on **29 Jan 2025 20–21 UTC**. Nest edge vs coarse grid median difference: **0.1%**.

| Point | Coarse 6-day | Nest without mud | Nest with mud (after PR 37 fix) |
|---|---|---|---|
| `OFFSHORE` | 2.09 m, 6.5 s, 295° (29 Jan 20 UTC; ERA5 2.0 m) | — | — |
| `DEMAK_OFF` | — | 1.40 m (6.5 s) | 1.00 m (6.4 s) |
| `SAYUNG` | — | 0.67 m | 0.20 m ($T_p < 2$ s) |
| `TIMBULSLOKO` | — | 0.77 m | 0.24 m ($T_p < 2$ s) |
| `MORODEMAK` | — | 0.58 m | 0.21 m ($T_p < 2$ s) |
| `WEDUNG` | — | 0.56 m | 0.22 m ($T_p < 2$ s) |

- **Mud attenuation:** with the 0.3 m fluid-mud layer (6,403 s nest run, no NaN after the PR 37 fix), nearshore $H_s$ is **60–70% lower** than without mud, and nearshore $T_p$ drops below 2 s (a stationary test hour showed 70–75% reduction at 2 m points), showing high sensitivity to guessed mud thickness and viscosity.
- **Mangrove effect on GMRT:** only **142 of 1,961** mangrove nest cells (7%) are wet on GMRT (93% dry), so vegetation had almost no effect.

## Weather windows

Worked example of [`../operations.md`](../operations.md) on a sheltered monsoon sea (run 2026-12-12; outputs kept outside the repo). Record: hourly ARCO-ERA5 2016–2025 (`hs`, `tp`, `u10`, `v10`, no gaps) at the cell 6.50°S, 110.25°E. Limits are **GUESSED** small-craft examples (`examples/operations_demak.yaml`), not vessel criteria.

- **Climate:** monthly mean $H_s$ 0.70 m in January down to 0.25 m in November; maximum 2.50 m; median $T_p$ 2.8–5.4 s. A 2 m limit almost never stops work.
- **Downtime for the reference period (%), Jan to Dec:**

  | Operation | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec | Workable |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
  | `hs_only_0p8` ($H_s \le 0.8$ m, 6+6 h) | 43 | 42 | 15 | 2 | 0 | 1 | 1 | 3 | 1 | 0 | 2 | 27 | 91% |
  | `small_craft` (+ wind ≤ 6 m/s) | 56 | 59 | 25 | 6 | 9 | 16 | 29 | 34 | 22 | 7 | 6 | 38 | 86% |
  | `coastal_barge` ($H_s \le 0.5$ m, wind ≤ 8 m/s, 12+12 h) | 69 | 70 | 35 | 10 | 16 | 21 | 41 | 42 | 25 | 8 | 11 | 53 | 78% |

- **Two monsoon peaks:** the NW monsoon (Dec–Feb) dominates; a smaller SE-monsoon peak comes in Jul–Aug, and it shows mainly once a wind limit or a lower Hs limit is set. P90 waiting time for `small_craft` is 426 h in January and 203 h in February, 0–35 h from March to November. `coastal_barge`: longest stoppage per year median 444 h, max 954 h.
- **Wind limits matter only when strict:** adding wind ≤ 10 m/s to $H_s \le 0.8$ m changed nothing (Hs and wind rise together in this fetch-limited sea); wind ≤ 6 m/s cut workable hours from 91% to 86% and raised Jul–Aug downtime from 1–3% to 29–34%. Run with and without the wind limit to see whether it binds.

## Unstructured mesh

Early mesh test R1 (2026-12-12, [`meshing.md`](../meshing.md)): the Overture `base/land` coastline of
the box (fishponds, river mouths, eroded mangrove fringes) meshed with no hand edits at coast
size 110 m and largest element 550 m: 20,498 nodes, every SWAN rule passed. The cleaning removed
8–10 land features thinner than one element and closed 3–4 channels narrower than two; the open
sides were chosen automatically (N and W, the sides that are mostly water). No Demak bathymetry
was at hand, so the mesh was not run in SWAN. Lesson: on a fragmented muddy coast, read the
cleaning log in `mesh/mesh_report.md` before trusting nearshore points; fishpond bunds narrower
than an element disappear.

## What went wrong and lessons learned

### Mud NaN in time-varying runs (PR 37)

The 6-day nest initially blew up to `NaN` at 26 Jan 10:40 UTC on the rising tide. An instrumented gfortran debug SWAN build (per-grid-point NaN check after `WINDP3` in `SWOMPU`) pinpointed node `(59, 46)`: a one-pixel GMRT island (+4.6 m) between 2 m pixels that was dry at low water and flooded to 5 cm under an uncapped 0.3 m mud layer, turning Ng's wavenumber $k_{\text{mud}} < 0$ for every frequency and spreading `NaN` across all wet cells within one time step. The old mud cap sampled GMRT at the next pixel up (`searchsorted`) and missed 7 such nodes. Fixes added: `Bathymetry.min_depth_around` (minimum of the 4 bilinear source pixels SWAN interpolates from), the `nan_output` FAIL check, and increasing `swanagent swn --timeout` default from 1 h (which killed the nest rerun) to 6 h.

### Mangroves on global bathymetry

Because 93% of ESA WorldCover mangrove cells are land on GMRT, `vegetation.zones` from `fetch landcover` mostly sit on dry cells. Modelling mangrove attenuation realistically requires a local intertidal DEM or a `bathymetry.edits` override lowering mangrove polygons to intertidal depth.

### Data and Windows lessons

- **ERA5 `nan` peak period:** some shallow Java Sea cells off Demak have $H_s$ but never `peak_wave_period`. SWAN silently read `nan` in a TPAR file and finished with $H_s = 0$ everywhere. Fixed in the ERA5 TPAR writer (nearest valid cell, else `mwp` ratio) plus the `no_waves` FAIL check.
- **STOFS download speed:** the earlier 8 MB read-ahead pulled ~385 MB/day (>1 h for 7 days on a home link). Exact byte ranges (`cache_type="none"`) and 16-way concurrent chunk fetching cut this 5× (still ~9 min for the mesh and ~5 min/day from Indonesia to S3 `us-east-1`).
- **Windows YAML BOM:** PowerShell 5.1 / Notepad UTF-8 BOM broke the first YAML key; the request loader now reads `utf-8-sig`.
- **Dry point on GMRT:** `WEDUNG` had to be moved seaward from 110.56°E to 110.551°E.
