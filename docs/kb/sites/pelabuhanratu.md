---
site: pelabuhanratu
region: West Java, Indonesia
bbox: [105.8, -7.7, 106.9, -6.8]
examples:
  - examples/pelabuhanratu_nested.yaml
  - examples/pelabuhanratu_mesh.yaml
  - examples/pelabuhanratu_tide.yaml
  - examples/pelabuhanratu_design.yaml
  - examples/pelabuhanratu_port.yaml
  - examples/pelabuhanratu_pltu.yaml
  - examples/pelabuhanratu_energy.yaml
  - examples/pelabuhanratu_coast.yaml
  - examples/pelabuhanratu_structures.yaml
  - examples/operations_pelabuhanratu.yaml
periods:
  - "2024-03-08 to 2024-03-14 (March 2024 swell event)"
  - "2024-01-01 to 2024-03-31 (Q1 2024 altimetry validation)"
  - "1979 to 2025 (47-year ERA5 design waves, wave energy, and longshore transport)"
  - "1979 to 2024 (GTSM v3 water levels and surge)"
workflows: [swan-runs, forcing, water-levels, coastal-structures, validation, design-waves, wave-energy, coastal-impact, operations, site-report, meshing]
---

# Pelabuhan Ratu (West Java, Indonesia)

First real site modelled with `swan-agent` (Dec 2026): an Indian Ocean bay on the south coast of West Java exposed to long-period southern swell and west-monsoon wind sea. **No local wave buoy or tide gauge was available**; all results below are indicative.

## Domain and grids

| Grid | Origin (lon, lat) | Extent (deg) | Resolution | Notes |
|---|---|---|---|---|
| Bay (`pratu_bay`) | 105.8°E, 7.7°S | 1.1° × 0.9° | 0.01° (~1.1 km) | Spherical; open boundaries S, E, W; `stride: 2` on GMRT |
| Harbour nest (`pratu_harb`) | 106.38°E, 7.13°S | 0.22° × 0.19° | 0.0015° (~165 m) | `stride: 1` on GMRT; used for design storms and shore stations |
| PPN fishing port (`pratu_port`) | 106.534°E, 6.996°S | 0.012° × 0.012° | 0.00006° (~6.6–7 m) | 200 × 200 cells, `diffraction: true`, resampled to 0.00003° + OSM/KKP edits |
| PLTU coal plant harbour | ~106.54°E, 7.02°S | — | ~22 m | 3.5 km south of PPN near Cimandiri river mouth (`examples/pelabuhanratu_pltu.yaml`) |

Run costs: ~9 s per 20-min step on a 220 × 180 grid (serial); 6-day March 2024 bay nest took 21 min + harbour nest 40 min serial (14–21 min OpenMP on GitHub runners); 38 design storms on the 7 m port grid took ~5 h on a 12-thread desktop OpenMP build.

## Data choices and points

- **Bathymetry:** GMRT (~61 m max resolution). Near Pelabuhan Ratu, the GMRT coastline sits 100–200 m east of OpenStreetMap. Two single-cell GMRT spikes off PPN (`gmrt_spike_s` at 0.8 m among 11–14 m; `gmrt_spike_n` at +2.5 m dry among 4–8 m) were filled from their surroundings.
- **ERA5 offshore cells (differ on purpose — do not mix in a report):**
  - Extremes / design waves: **7.75°S, 106.25°E** (1979–2025, hourly).
  - Wave energy resource: **7.50°S, 106.25°E** (1979–2025, 3-hourly).
- **Output points:**
  - `OFFSHORE` (106.2504°E, 7.5501°S, ~1000 m), `BAYCENTRE` (106.3295°E, 7.1502°S), `UJUNGGENT` (106.3878°E, 7.3765°S, ~29 m), `CIMAJA` (106.4800°E, 6.9777°S, ~21 m), `CISOLOK` (106.4504°E, 6.9613°S, ~13 m), `CIBANGBAN` (106.4669°E, 7.1151°S — dry even at 122 m cells).
  - PPN port points (`examples/pelabuhanratu_port.yaml`): `PRATU_PORT` (106.5400°E, 6.9885°S, ~11–11.5 m), `BW_TOE` (106.5405°E, 6.9900°S, 12.1 m), `ENTRANCE` (106.54185°E, 6.98895°S, 9.0 m), `KOLAM2` (106.5416°E, 6.9900°S, 3.0 m), `KOLAM1_MOUTH` (106.5429°E, 6.98760°S, 4.0 m), `KOLAM1` (106.5430°E, 6.9885°S, 2.5 m).

### Port point correction

The earlier `PRATU_PORT` (106.535°E, 6.9997°S, ~20 m) sat ~1.3 km south-west of the PPN Palabuhanratu fishing port, in open water, and the breakwaters first modelled in PR 9 belonged to the PLTU coal power plant harbour (~106.54°E, 7.02°S), not the fishing port. In PR 12, `PRATU_PORT` was moved to 200 m off the real fishing-port entrance (**106.5400°E, 6.9885°S**, ~11 m) and the old position was kept as `PRATU_OLD`.

- **Output-file trap:** for the corrected `PRATU_PORT`, use `water_levels/design_hs.md`; `nearshore/design_hs.md` `PRATU_PORT` is the old point. Design values quoted before PR 12 refer to the old point.

## March 2024 swell event

Event 8–14 Mar 2024 (`examples/pelabuhanratu_nested.yaml`), chosen as the largest ERA5 $H_s$ of 2024 off the bay (4.1 m on 11–12 Mar; ERA5 at 106.25°E, 7.5°S on 11 Mar 23 UTC: $H_s = 3.8$ m, $T_p = 11.6$ s from 266°, spread ~28°, wind 13 m/s from 319°).

- **SWAN peaks (11 Mar 23 UTC):** `OFFSHORE` 4.2 m, `UJUNGGENT` 3.5 m, `PRATU_OLD` ~1.8 m, `CIMAJA` ~1.65–1.68 m, `CISOLOK` ~1.05–1.1 m. Nest edge vs coarse grid: **0.05%** median difference.
- **Tide sensitivity (`examples/pelabuhanratu_tide.yaml`):** spring tide range ~1.2 m. Tide changes $H_s$ by $< 1\%$ in 6–23 m depth, ~10% in 2–5 m, and 30–50% in 0–2 m; the largest patch is the east-bay flat (106.54°E, 7.04°S, ±0.2 m). NOAA STOFS `cwl` carried a steady ~+0.35 m offset here, which led to making `htp` (astronomical tide) the default.

## Unstructured mesh run

One mesh (`examples/pelabuhanratu_mesh.yaml`, [`meshing.md`](../meshing.md)) instead of the bay
(0.01°) + harbour (0.0015°) nests: Overture coastline, 1.1 km elements offshore, 165 m along the
coast inside the harbour box and at every output point. The cleaning removed one thin land strip
(2.8 km long, 0.56 km², near 106.40°E 7.37°S) and 6 islets under 0.002 km²; Overture land has no
port moles here (breakwaters are in `base/infrastructure`). 696 coastal nodes that GMRT shows dry
were set to the 0.5 m + 2% ramp. Mesh: 9,926 nodes, angles 30–120°, every SWAN rule passed.

Stationary peak test (Hs 4 m, Tp 14 s from 225°, coastal physics, no wind; 2026-12-12), Hs in m:

| Point | Mesh | Nested (grid used) | Difference |
|---|---|---|---|
| `OFFSHORE` | 4.01 | 4.00 (bay) | +0.3% |
| `BAYCENTRE` | 3.82 | 3.72 (harbour) | +2.7% |
| `UJUNGGENT` | 3.75 | 3.75 (bay) | 0% |
| `PRATU_PORT` | 2.14 | 2.16 (harbour) | −0.9% |
| `CIMAJA` | 2.66 | 2.59 (harbour) | +2.7% |
| `CISOLOK` | 1.88 | 1.84 (harbour) | +2.2% |

SWAN time 41 s for the mesh against 14 + 33.5 = 47.5 s for the two nests (serial).

Event run 8–14 Mar 2024 (ERA5 wind and TPAR boundary, 20 min steps, same mesh; 2026-12-12), hourly
Hs against the nested run (bay grid offshore, harbour grid at the coastal stations):

| Point | Peak Hs mesh / nested (m) | Peak diff. | Bias (m) | RMS (m) | Tp bias (s) | Dir bias (deg) |
|---|---|---|---|---|---|---|
| `OFFSHORE` (bay) | 4.01 / 4.19 | −4.1% | −0.04 | 0.13 | +0.3 | +1.4 |
| `BAYCENTRE` (bay) | 3.52 / 3.32 | +6.1% | +0.17 | 0.18 | +0.0 | +2.5 |
| `UJUNGGENT` (bay) | 3.43 / 3.46 | −1.1% | +0.04 | 0.08 | +0.2 | +2.5 |
| `PRATU_PORT` (harbour) | 1.83 / 1.82 | +0.4% | +0.02 | 0.03 | +0.1 | +1.6 |
| `CIMAJA` (harbour) | 1.66 / 1.68 | −1.3% | +0.02 | 0.05 | +0.8 | −1.0 |
| `CISOLOK` (harbour) | 1.04 / 1.05 | −1.1% | +0.01 | 0.03 | +1.2 | −0.9 |

The three coastal stations, which the harbour nest was built for, agree within 1.3% at the peak.
The offshore points differ more (−4% and +6%); there the mesh has 165 m elements at the points,
while the bay grid has 1.1 km cells, so these differences are not mesh errors.
Run time: 64 min serial (8.9 s per step, measured over the first 97 steps; the serial run was
stopped there), and 51 min in total on 4 OpenMP threads. The nested run took 61 min serial. So
the mesh matched the nests at the coast with a third of the points (9,926 against 28,569) but was
not faster: on a mesh each point costs about 3.5 times as much.

Faster setting (now `examples/pelabuhanratu_mesh.yaml`): largest element 3 km instead of 1.1 km
(5,529 nodes) and 40 min steps instead of 20 (the mesh scheme is implicit, so there is no CFL
limit). Whole event in **16 min serial** (15 min time loop + 1 min stationary start), against
61 min for the nests, with the same coastal answer (2-hourly values, 73 times):

| Point | Peak Hs fast mesh / nested (m) | Peak diff. | Bias (m) | RMS (m) | Tp bias (s) | Dir bias (deg) |
|---|---|---|---|---|---|---|
| `OFFSHORE` (bay) | 3.99 / 4.17 | −4.2% | −0.05 | 0.13 | +0.4 | +1.1 |
| `BAYCENTRE` (bay) | 3.47 / 3.32 | +4.7% | +0.14 | 0.15 | +0.1 | +3.4 |
| `UJUNGGENT` (bay) | 3.38 / 3.45 | −2.0% | +0.02 | 0.09 | +0.4 | +1.9 |
| `PRATU_PORT` (harbour) | 1.81 / 1.82 | −0.9% | +0.00 | 0.03 | +0.2 | +1.9 |
| `CIMAJA` (harbour) | 1.63 / 1.67 | −2.4% | +0.00 | 0.04 | +0.9 | −1.1 |
| `CISOLOK` (harbour) | 1.05 / 1.05 | −0.1% | +0.02 | 0.03 | +1.1 | +0.5 |

A 60 min step on 10–12 Mar changed the coastal peaks by less than 0.3% more but moved the offshore
series further from the 20 min mesh run (RMS 0.06 against 0.04 m), so 40 min was kept. Files:
project folder `swan-site/pelabuhanratu/mesh/` (`fast/` for this setting). Lesson: without
refinement at the output points, `CISOLOK` (12 m deep, 640 m from the coast) sat in 280 m elements
and read 2.00 m (+8.7%); the bay and harbour grids themselves differ by 15% there, so sheltered
nearshore points need their own fine elements (`size.points`).

## Satellite validation

IMOS delayed-mode altimetry (QC flag 1, $\ge 15$ km from coast, 12 h spin-up):
- **1-week run** (2 passes, 15 points): SWAN bias −0.49 m, SI 0.21 — too few passes to judge.
- **Q1 2024** (33 passes, 274 points): SWAN bias **+0.03 m**, RMSE **0.24 m**, SI **0.14**, $r = 0.91$ (ERA5 bias −0.05 m, SI 0.16). Using QC flags 1–2 degraded SI to 0.26.
- **Large-swell bias:** during the 8–9 Mar swell (two passes, mean altimeter $H_s$ 3.08 and 2.98 m), SWAN underestimated $H_s$ by 0.45–0.60 m and ERA5 by 0.68–0.69 m (`swan-validation/pelabuhanratu_2024q1/altimetry.md`, passes 54–55).
- **Real ERA5 2D-spectra check (28 Nov – 2 Dec 2017 storm):** CDS `reanalysis-era5-complete` (`param 251.140`, 11 boundary cells / 451 cell-hours) matched ARCO-ERA5 open-ocean $H_s$ within −0.13% to −0.47% (−2.74% overall with −19.9% WAM-padded coastal corner `105.80°E, 6.95°S`), $T_{m-1,0}$ −0.44%, mean direction −0.5°; 50% of hours were bimodal. Paired SWAN runs (`bay` + `harb`) matched TPAR storm-peak $H_s$ within 6% (`OFFSHORE` 5.33 vs 5.31 m, `PRATU_PORT` 1.92 vs 1.91 m, `CIMAJA` 1.93 vs 1.99 m), while 4-day mean $H_s$ inside `harb` was 12.3–20.0% lower (see [`forcing`](../forcing.md)).

## Design waves and water levels

### Offshore and nearshore design waves

47 years of hourly ERA5 (1979–2025) at **7.75°S, 106.25°E**: 800 independent storms, 38 run through SWAN (`run/pratu-design-ppn` and `run/pratu-design-wl`). Two offshore storm populations: south swell (160–200°, $T_p$ 16–19 s) and west-monsoon wind sea (270–280°, $T_p$ 9–11 s).

- **Largest storm:** 30 Nov 2017 (during tropical cyclones Cempaka and Dahlia) — ERA5 offshore **5.19 m**; largest SWAN storm peak at corrected `PRATU_PORT`: **1.92 m**.
- **Bounded port tail:** the GEV shape parameter at `PRATU_PORT` is bounded ($\xi \approx -0.25$).
- **Stationary spin-up warning:** storm `s2014082402` only reached 52% convergence in its stationary start, so its nest was not run.
- **Scatter-free transfer pitfall:** without noisy replicates in the transfer, the largest simulated storm at the old port point (2.2 m) sat above the scatter-free 100-yr estimate (1.8 m); 50 pooled noisy replicates with leave-one-out scatter fixed the low bias.

| Point | Return period (yr) | GEV (90% CI) | GPD (90% CI) |
|---|---|---|---|
| Offshore (7.75°S, 106.25°E) | 1 / 10 / 100 | ~3.59 / ~4.13 / 4.79 (4.16–5.44) m | — / — / 4.69 m |
| `PRATU_OLD` (old position) | 100 | 2.26 (2.09–2.49) m | 2.42 (2.27–2.63) m |
| `PRATU_PORT` (corrected) | 10 | 1.75 (1.66–1.84) m | 1.83 (1.74–1.92) m |
| `PRATU_PORT` (corrected) | 50 | 1.93 (1.80–2.10) m | 2.05 (1.93–2.21) m |
| `PRATU_PORT` (corrected) | 100 | 1.99 (1.84–2.20) m | 2.13 (1.98–2.31) m |
| `CIMAJA` / `CISOLOK` | 100 | 2.15 m / 1.6 m | — |

### Water levels (STOFS + GTSM v3)

- **GTSM stations:** 8 stations in the Pelabuhan Ratu box; port station is **13029** at **106.538°E, 7.017°S** (other stations differ by $\le 9$ cm, median 1 cm at storm peaks).
- **STOFS vs GTSM:** at the port, GTSM tide is **~17% larger and ~40 min later** than STOFS `htp` (daily highest levels agree within 6 cm RMS). One year of STOFS `htp` (2024) fitted with `utide` gave a **0.7 cm** residual after dropping 17 broken days in May 2024.
- **Tide and surge summary** (GTSM datum = MSL 1986–2005; 2024 MSL +0.14 m, +0.10 m rise since 1980s):
  - Mixed, mainly semidiurnal (form factor 0.56): $M_2$ 34 cm, $K_1$ 17 cm, $S_2$ 14 cm, $O_1$ 10 cm; spring range ~1 m.
  - Tidal planes: HAT +0.99 m, MHWS +0.62 m, MSL +0.14 m, MLWS −0.34 m, LAT −0.56 m.
  - GTSM surge (1979–2024): median 6 cm at storm peaks; largest daily maximum **15.5 cm** (2007; rounded to 16 cm in summary tables).
  - Storm-peak SWL (800 storms): median +0.38 m, 10–90% +0.14 to +0.70 m, max +1.06 m.
  - Extreme SWL at port: 10-yr +1.03 to +1.05 m; 100-yr **+1.07 m** (GEV/GPD, 90% CI +1.05 to +1.09 m).
- **Paired water-level runs (`run/pratu-design-wl` vs `run/pratu-design-ppn`):** tide + surge changed storm-peak $H_s$ by −1% to +1.5% per storm (+0.1% per +0.5 m at `PRATU_PORT`, $\le +0.2\%$ anywhere), leaving 100-yr `PRATU_PORT` $H_s$ unchanged (1.99 / 2.13 m). A regression water-level term without pairs gave a spurious **+9% per 0.5 m** (±4%).

## Harbour studies

### PPN Palabuhanratu fishing port

`examples/pelabuhanratu_port.yaml` (11 Mar 2024 23 UTC swell, stationary, 3 grids down to ~6.6 m with diffraction). Coastline from OSM way 281343260; basin depths from KKP registry / UPT PPN 2023 (Kolam 1 east, 1993, 3 ha: 2.5 m; Kolam 2 west, 2005, 2 ha: 3.0 m; entrance channel: $\ge 5$ m, 294 m long, 35 m width **assumed**; datum assumed MSL). Note: basins silt up (IPB 2017 soundings 0–3.7 m and 0–4.5 m; Sep 2026 fishermen reports ~0.5 m at low tide in places). West breakwater: concrete A-Jack (2005), crest **+3.0 m GUESSED** (+2 and +4 m sensitivity), reflection 0.45 (Zanuttigh & Van der Meer 2008).

| Point | Depth (m) | $H_s$, crest +2 m | +3 m | +4 m | No breakwater |
|---|---|---|---|---|---|
| `PRATU_PORT` (200 m off entrance) | 11.5 | 1.88 | 1.88 | 1.88 | 1.84 |
| `BW_TOE` | 12.1 | 1.91 | 1.91 | 1.91 | 1.86 |
| `ENTRANCE` | 9.0 | 1.28 | 1.28 | 1.28 | 1.29 |
| `KOLAM2` (west basin) | 3.0 | 0.34 | 0.17 | 0.10 | 1.60 |
| `KOLAM1_MOUTH` | 4.0 | 0.22 | 0.22 | 0.22 | 0.22 |
| `KOLAM1` (east basin) | 2.5 | 0.09 | 0.09 | 0.09 | 0.09 |

Scaled to the 100-yr entrance $H_s$, `KOLAM2` is roughly **0.2 m** (0.1–0.4 m across the +2 to +4 m crest range) — a lower-end estimate until port-grid design storm runs and as-built breakwater drawings are obtained.

### PLTU Palabuhan Ratu harbour

`examples/pelabuhanratu_pltu.yaml` (same 11 Mar 2024 swell, ~22 m port grid). Breakwater arms from OSM ways 701043508 and 705330571 (Overture Maps 2026-11-18.0); crest **+2.5 m GUESSED** (Goda transmission) and reflection **0.3 GUESSED**; depths from GMRT (dredged basin unknown). Results (without $\to$ with breakwaters): `OUTSIDE` (15.0 m) 2.48 $\to$ 2.48 m, `ENTRANCE` (11.2 m) 2.80 $\to$ 2.77 m (−1%), `BASIN_W` (8.8 m) 2.02 $\to$ 0.82 m (−60%), `BASIN_E` (4.8 m) 1.65 $\to$ 0.50 m (−70%).

## Wave energy

ERA5 1979–2025, 3-hourly, cell **7.50°S, 106.25°E** ($T_e =$ `mwp`; 47-yr `te,tp,dir` fetch took ~65 min with 8 processes):
- Offshore: mean **19.0 kW/m**, median 16.4, P90 33.0, annual energy **167 MWh/m/yr**; July 27.9 kW/m, December 12.7 kW/m; CoV of annual means 0.09; 77% of energy from 169–214°.
- Nearshore (77 stationary SWAN states holding 99% of energy, no wind, bay grid `examples/pelabuhanratu_energy.yaml`, 15–20 s each; `PRATU_PORT` dry on the 1.1 km grid and omitted): `UJUNGGENT` (29 m) **16.4 kW/m**, `BAYCENTRE` **9.8 kW/m** (sheltered from S swell, flat seasons), `CIMAJA` **3.7 kW/m**, `CISOLOK` **2.8 kW/m**. Results stored outside repo in `swan-energy/pelabuhanratu/`.

## Weather windows

Worked example of [`../operations.md`](../operations.md) on a swell coast facing the Southern Ocean (run 2026-12-12; outputs kept outside the repo). Limits are acceptance checks or **GUESSED** examples (`examples/operations_pelabuhanratu.yaml`), not vessel criteria.

- **Offshore, single limit $H_s \le 2.0$ m**, hourly ERA5 1979–2025 at 7.75°S, 106.25°E: share of hours **not** workable, Jan to Dec: 21, 23, 18, 22, 50, 72, 86, 85, 74, 45, 17, 15%. Operability for a 12 h reference period 73–82% in Nov–Mar and 10% in Jul–Aug; P90 wait 32–70 h in Nov–Apr but 494–818 h in Jun–Aug; longest stoppage per year median 576 h, max 1394 h.
- **Nearshore** (the 77 wave-energy SWAN states, 3-hourly energy record with `--allow-coarse`, so window lengths are approximate): workable share for $H_s \le 2.0$ m is higher than offshore in every month at every point (e.g. `UJUNGGENT` 67–97%, `BAYCENTRE` 87–99%, `CIMAJA` and `CISOLOK` 100%). For $H_s \le 1.0$ m:

  | Point | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|
  | `OFFSHORE` (SWAN, 7.55°S) | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
  | `BAYCENTRE` | 10 | 11 | 13 | 11 | 9 | 3 | 4 | 4 | 4 | 6 | 10 | 13 |
  | `CIMAJA` (26 m) | 64 | 62 | 76 | 86 | 86 | 82 | 83 | 87 | 87 | 88 | 89 | 78 |
  | `CISOLOK` (10 m) | 91 | 89 | 92 | 96 | 91 | 87 | 87 | 89 | 90 | 93 | 97 | 94 |

  (% of hours workable.) **The season flips inside the bay:** offshore the worst months are Jun–Aug (southern swell), but at `CIMAJA` the worst are Jan–Feb, when west-monsoon seas enter the bay while the southern swell is refracted and sheltered.
- **GUESSED crane barge** ($H_s \le 1.0$ m, $T_p \le 14$ s, 12 h + 12 h): never workable offshore; at `CIMAJA` 81% of hours workable, downtime for TR 29% for the year, 48–51% in Jan–Feb with P90 wait 293 h.

## Coastal impact

- **Longshore transport (`examples/pelabuhanratu_coast.yaml`):** 46 shore stations (`S001`–`S046`, GMRT v4.5.1), 1 km apart on the 10 m contour of the 165 m harbour nest, kept $\ge 2$ cells (330 m) off the GMRT shoreline (closer stations returned SWAN exception values); 77 energy states rerun (~0.45 min each, ~35 min with 2 jobs × 4 threads). Potential Kamphuis drift ($C = 2.27$, $D_{50} = 0.3$ mm, slope 1:20, grain size and slope **GUESSED**): eastwards along the north shore, mostly 0.9–1.5 million $\text{m}^3/\text{yr}$ (up to +2.96 at `S002` west of Cisolok); northwards along the east shore, 0.4–1.0 million $\text{m}^3/\text{yr}$; the two converge at the PPN fishing port corner (`S022` +0.43 / `S023` −0.77 million $\text{m}^3/\text{yr}$), consistent with basin siltation. One-line rates are tens of m/yr (potential only; read for pattern).
- **Run-up and overtopping (`examples/pelabuhanratu_structures.yaml`):**
  - PPN west breakwater (crest +3.0 m, toe −5.0 m, 1:1.5, crest width 3.0 m, A-Jack $\gamma_f = 0.45$, foreshore slope 0.02, all **GUESSED**): under Goda (2000) eqs. 3.31–3.34, 100-yr $H_s$ at +1.07 m SWL is not depth-limited ($H_{m0,\text{toe}} = 2.21$ m) and gives **1.62 l/s/m** design (`q_mean` = 0.62 l/s/m), at MHWS (+0.62 m) **0.34 l/s/m**; exact required crest is **+3.13 m** (`1.0 l/s/m` damage/small-boats limit) and **+3.19 m** (`people` limit).
  - Cimaja beach run-up ($T_p = 17.1$ s, slope 1:10 **GUESSED**) reaches **+3.2–3.7 m** at 100 yr. Results stored outside repo in `swan-coastal-impact/pelabuhanratu/`.

## Worked example report and caveats

`docs/examples/pelabuhanratu/report.md` and `report.pdf` (13-section format, Rev 2.1) cite archived run outputs (`S1`–`S17`, kept outside the repo):
- **Figure 2** still shows the old `PRATU_PORT` position (from the March 2024 run).
- **Guessed inputs across studies:** PPN and PLTU breakwater crest heights, toe depths, slopes, crest widths, and A-Jack $\gamma_f$; entrance channel alignment/width; sediment $D_{50}$, beach slopes, berm and dune levels; harbour depths assumed MSL without recent multibeam sounding.
