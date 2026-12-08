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

## Pelabuhan Ratu port

`examples/pelabuhanratu_breakwater.yaml`: the design swell of 11 Mar 2024 23 UTC (ERA5 at
106.25E 7.5S: Hs 3.8 m, Tp 11.6 s from 266 deg, wind 13 m/s from 319 deg), stationary, on
three grids: bay (~1.1 km) -> harbour (~165 m) -> port (~22 m, 200 x 200, diffraction). The
two breakwater arms are crest lines from OpenStreetMap (ways 701043508 and 705330571; the
breakwater areas are ways 691976166 and 691976167), read from Overture Maps release
2026-11-18.0 on AWS. Their crest height (+2.5 m, Goda transmission) and reflection (0.3) are
guesses for a rubble mound. About 3 minutes serial for all three grids.

| point | depth (m) | Hs without breakwaters (m) | Hs with (m) | change |
|---|---|---|---|---|
| OUTSIDE | 15.0 | 2.48 | 2.48 | +0% |
| ENTRANCE | 11.2 | 2.80 | 2.77 | -1% |
| BASIN_W | 8.8 | 2.02 | 0.82 | -60% |
| BASIN_E | 4.8 | 1.65 | 0.50 | -70% |

![Pelabuhan Ratu port with and without breakwaters](figures/pelabuhanratu_breakwater.png)

Limits of this example: depths come from GMRT (~120 m cells), which places the shoreline
about 100-200 m east of OpenStreetMap's and does not know the dredged basin or the
entrance channel, so the basin numbers are indicative only. The `PRATU_PORT` point of the
earlier Pelabuhan Ratu runs (106.535E, 6.9997S) lies about 2 km north of the port; this
example adds points in the port itself.
