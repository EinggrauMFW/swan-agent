# Breakwaters, diffraction and wave setup: validation

`python scripts/validate_coastal.py -o runs/coastal` runs four synthetic cases through the
full pipeline (request -> .swn -> SWAN 41.51 -> checks) and compares them with reference
solutions (about 1.5 minutes with a serial SWAN). Last run, 2026-12-08, SWAN 41.51AB, gfortran 13:

| case | set-up | reference | result | tolerance | verdict |
|---|---|---|---|---|---|
| transmission | long breakwater, `transmission: 0.5`, Hs 1 m, 15 m depth | Hs behind = 0.5 x incident | 0.497 | 5% | PASS |
| reflection | long breakwater, `reflection: 0.5`, no transmission | Hs in front = sqrt(1 + 0.5^2) = 1.118 x incident | 1.118 | 5% | PASS |
| diffraction | tip of a long absorbing breakwater, Hs 1 m, Tp 8 s, spread 10 deg, 10 m depth, 10 m cells | Fresnel half-plane solution averaged over the JONSWAP spectrum and directions (Goda's random-wave diffraction) | Hs/Hs0 RMSE 0.026, 0.014, 0.011 at 3, 6, 9 wavelengths behind the tip (without DIFFRACTION: 0.068, 0.062, 0.053) | 0.10 | PASS |
| setup | 1:50 plane beach, Hs 1.5 m, Tp 8 s, breaking only | 1D Battjes-Janssen energy balance + cross-shore momentum balance | Hs within 3.3%; setup where the still-water depth is 0.5 m: 0.111 m vs 0.110 m; setdown -0.010 vs -0.014 m | 10% Hs, 20% setup | PASS |

![SWAN vs reference solutions](figures/coastal_validation.png)

What the tests showed, and what the request builder now does about it:

- **Diffraction needs smoothing.** With the manual's first advice alone (under-relaxation,
  `NUM STAT 50 0.01`) the breakwater-tip case did not converge (55-72% of wet points after
  50 iterations) and grew spikes of 20-260 m at the grid edges. With SWAN's smoothing
  (`DIFFRAC 1 0.2 n 1`) it converged in 8 iterations and matched the reference. So
  `diffraction: true` writes the smoothing, with n = L^2 / (12 dx^2) (a filter about a
  quarter wavelength wide, 1 to 20 passes), plus the under-relaxation in stationary runs.
- **Diffraction matters less with directional spreading than you might think.** Without
  DIFFRACTION, spreading alone already carries energy into the shadow (RMSE 0.05-0.07
  here), but the shadow edge is too sharp near the breakwater and the field is ragged.
- **An obstacle lying along a grid line gets its transmission twice.** A breakwater with
  `transmission: 0.2` exactly on a row of grid points let through 0.04 of the wave height;
  moved off the grid line, 0.20. The builder now moves any corner on a grid line a quarter
  cell off it, and says so in the report.
- **NUMERIC needs STOPC before STAT.** `NUM STAT 50 0.01` alone is refused by 41.51
  ("Illegal keyword: STAT"); swangen now writes `NUM STOPC STAT ...`.
- **Setup runs with OpenMP.** The manual says setup is not supported in parallel runs; the
  41.51 source refuses it only under MPI, and an OpenMP build gave the same setup as the
  serial one on this case, so GitHub site runs (OpenMP) can use it.
- **Setup is not computed on lon/lat grids** (manual; SWAN warns but runs), so the builder
  refuses `setup` with `coordinates: spherical`.
- **Frequency- and direction-dependent transmission (`TRANS1D` / `TRANS2D`).** Live SWAN 41.51
  probes (`tests/test_obstacles_trans.py`) confirmed four rules baked into `swangen`, `request.py`,
  and `swancheck`:
  1. `OBSTACLE` options must appear in the exact order `TRANS1D|TRANS2D` -> `REFL` ->
     `FREEBOARD` -> `LINE` (putting `REFL` before `TRANS1D` fails in SWAN 41.51AB).
  2. `TRANS1D` expects `msc + 1` frequency coefficients; `TRANS2D` expects direction as the outer
     loop and frequency as the inner loop (`mdc` rows on `CIRCLE`, `mdc + 1` rows on `SECTOR`),
     matching SWAN's internal spectral bin order (`cdir[j] = alpc + (j + 0.5) * 360 / mdc`,
     converted via `180 + nor - cdir` for `NAUTICAL`).
  3. `Kr^2 + max(Kt)^2 <= 1` and `Kt` in `[0, 1]` apply per bin; `FREEBOARD` combined with
     `TRANS1D`/`TRANS2D` emits a SWAN warning because freeboard modifiers only act on constant
     coefficients.
  4. On a uniform deep-water propagation test (`physics: "propagation"`), live SWAN 41.51 runs
     with `TRANS1D` low-pass attenuation and `TRANS2D` directional filtering matched the
     reference spectral energy integrals (`swancheck.coastal.transmitted_hs_1d` and
     `transmitted_hs_2d`) and increased behind-breakwater `TM01` as short waves were blocked.

## PPN Palabuhanratu fishing port

`examples/pelabuhanratu_port.yaml`: the design swell of 11 Mar 2024 23 UTC (ERA5 at 106.25E
7.5S: Hs 3.8 m, Tp 11.6 s from 266 deg, wind 13 m/s from 319 deg), stationary, on three
grids: bay (~1.1 km) -> harbour (~165 m) -> port (~7 m, 200 x 200, diffraction). The port is
the two-basin fishing harbour in Palabuhanratu town at about 106.542E 6.989S.

| input | value | source |
|---|---|---|
| shoreline, moles, basin outlines | land polygons from the OpenStreetMap coastline (way 281343260), checked on Esri World Imagery | `python -m swanagent.fetch osm-land` |
| kolam 1 (east, 1993, ~3 ha) | 2.5 m | KKP port registry (pipp.kkp.go.id): 2 m, silting; UPT PPN 2023 in Surahmat et al., ALBACORE 8(4) 2024: -2 to -3 m |
| kolam 2 (west, 2005, ~2 ha) | 3.0 m | KKP registry and UPT PPN 2023: 3 m |
| entrance channel | at least 5 m, 294 m long; line and 35 m width assumed | KKP registry |
| west breakwater | concrete A-Jack (2005); obstacle along its crest, Goda transmission | KKP registry; line traced from OpenStreetMap/imagery |
| crest height | +3.0 m, ESTIMATED (runs with +2 and +4 m below) | not published; the KKP elevation field is empty and Copernicus GLO-30 flattens the structure to sea level |
| reflection | 0.45 | Zanuttigh & Van der Meer (2008), permeable slope 1:1.5-1:2 under 10-11 s swell: 0.38-0.53 |
| depth outside | GMRT (~61 m cells), two single-cell spikes next to the port filled from their surroundings | |

The registry does not give the depth datum; depths are taken below mean sea level. The
basins silt up (IPB 2017 sounding: 0-3.7 m and 0-4.5 m; fishermen in Sep 2026 report about
0.5 m at low tide in places), so the basin depths are design values, not today's.

Results (GitHub site run, SWAN 41.51 OpenMP, about 1 minute per case):

| point | depth (m) | Hs, crest +2 m | +3 m | +4 m | no breakwater |
|---|---|---|---|---|---|
| PRATU_PORT, 200 m off the entrance | 11.5 | 1.88 | 1.88 | 1.88 | 1.84 |
| BW_TOE, seaward of the breakwater | 12.1 | 1.91 | 1.91 | 1.91 | 1.86 |
| ENTRANCE | 9.0 | 1.28 | 1.28 | 1.28 | 1.29 |
| KOLAM2 (west basin) | 3.0 | 0.34 | 0.17 | 0.10 | 1.60 |
| KOLAM1 mouth | 4.0 | 0.22 | 0.22 | 0.22 | 0.22 |
| KOLAM1 (east basin) | 2.5 | 0.09 | 0.09 | 0.09 | 0.09 |

The west basin is sheltered mostly by the breakwater itself: what reaches it is the wave
that overtops or passes through the crest, so its Hs scales with the crest height (0.34 m at
+2 m, 0.10 m at +4 m), and without the breakwater it would see 1.6 m. The east basin is
behind the central mole with a narrow north-facing mouth and sees only local wind sea
(~0.1 m). Reflection adds 2-3 % at the breakwater toe. A phase-averaged model does not
resolve harbour resonance or the diffraction through a 30 m wide mouth in detail; treat the
basin values as indicative.

![PPN Palabuhanratu, crest +3 m](figures/ppn_port.png)

## PLTU Palabuhan Ratu harbour

`examples/pelabuhanratu_pltu.yaml` is the same design swell at the harbour of the PLTU
Palabuhan Ratu coal power plant, 3.5 km south of the fishing port by the Cimandiri river
mouth (until Dec 2026 this example was mistaken for the fishing port). Port grid ~22 m. The
two breakwater arms are crest lines from OpenStreetMap (ways 701043508 and 705330571; the
breakwater areas are ways 691976166 and 691976167), read from Overture Maps release
2026-11-18.0 on AWS. Their crest height (+2.5 m, Goda transmission) and reflection (0.3) are
guesses for a rubble mound.

| point | depth (m) | Hs without breakwaters (m) | Hs with (m) | change |
|---|---|---|---|---|
| OUTSIDE | 15.0 | 2.48 | 2.48 | +0% |
| ENTRANCE | 11.2 | 2.80 | 2.77 | -1% |
| BASIN_W | 8.8 | 2.02 | 0.82 | -60% |
| BASIN_E | 4.8 | 1.65 | 0.50 | -70% |

![PLTU Palabuhan Ratu harbour with and without breakwaters](figures/pelabuhanratu_breakwater.png)

Depths there come from GMRT, which does not know the dredged basin, so the basin numbers are
indicative only.