# Coastal impact: longshore transport, shoreline change, run-up and overtopping

Code: `src/swanagent/sediment.py`, `src/swanagent/overtopping.py`, `scripts/coastal_impact.py`.
Skill: `.agents/skills/swan-coastal-impact/`. Cheatsheet section 17. Tests:
`tests/test_coastal_impact.py`.

Two questions a coastal or port project asks after the wave climate is known:

1. **Where does the sand go?** Potential longshore transport along the coast, net and gross,
   from a 47-year wave record, and where its gradient erodes or builds the shoreline.
2. **Does the water come over?** Run-up and mean overtopping of breakwaters, revetments and
   seawalls for the design waves and water levels, and run-up on beaches.

## 1. Longshore transport

### Waves at the coast

The wave climate comes from the wave energy workflow (`docs/wave-energy.md`): a long ERA5
record (Hs, Te, direction; 3-hourly is enough) is reduced to the sea states (Hs x Te x
direction bins) that hold 99 % of the energy, at most 80; each runs once through SWAN,
stationary and without local wind; every record sample is assigned to its nearest state.

The coast is described by **shore stations** (`coastal_impact.py stations`): the 0 m
contour of the bathymetry in a box (or a polyline you give) is resampled every 50 m and
smoothed over 1.5 km, so the normals follow the coast rather than every pixel. A station is
placed every `--spacing` metres, on the seaward normal where the depth first reaches
`--depth` (10 m), and at least two grid cells from the shoreline (closer points touch dry
cell corners and SWAN writes exception values there). Each station keeps the bearing the
coast faces. The stations are added as output points to the grid that resolves them (at
Pelabuhan Ratu the 165 m harbour nest), and the sea states run with them.

For each record sample and station, Hs and the periods are the state's station values
scaled by the sample's offshore Hs and Te (`Hs = Hs_station(state) / Hs_state * Hs_sample`),
and the direction is the state's direction at the station.

### Breaking

From the station depth the waves are carried to the breaker line with linear shoaling and
Snell refraction over straight, parallel contours (`sediment.breaking_waves`), until
`Hs = gamma_b h` with `gamma_b = 0.78` (bisection in depth). Waves turning away from the
coast (|angle| >= 90 deg to the normal) move no sand. Checked against Komar and Gaughan
(1972) within 15 % (test).

### Formulas (volume of sediment, m3/s)

- **CERC** (Shore Protection Manual 1984; Coastal Engineering Manual EM 1110-2-1100, eq.
  III-2-7): `Q = K rho sqrt(g) / (16 sqrt(gamma_b) (rho_s - rho)(1 - n)) Hsb^2.5 sin(2 theta_b)`,
  `K = 0.39` with the significant breaker height, `rho_s` 2650 kg/m3, porosity 0.4. No grain
  size, no beach slope: it is the upper estimate on most natural beaches.
- **Kamphuis (1991)**, simplified form as volume transport:
  `Q = 2.27 / ((rho_s - rho)(1 - n)) Hsb^2 Tp^1.5 m_b^0.75 D50^-0.25 sin^0.6(2 theta_b)`
  (2.27 gives the immersed mass in kg/s; before 2026-12-11 the code used 2.33, so the
  Pelabuhan Ratu Kamphuis rates in `docs/examples/pelabuhanratu/` are about 2.6 % high),
  with the beach slope `m_b` from the breaker line to the shoreline and `D50` in metres.

Sign: + is towards higher station numbers. The stations file records, per station, whether
the numbering runs to the right or the left of an observer on the beach looking at the sea;
waves from the right of the normal push sand to the left.

### Annual rates and shoreline change

`sediment.annual_rates` sums the transport over the record (each sample stands for the
sampling interval): net, gross, each side, per calendar year (and the standard deviation of
the yearly net), and the mean of each calendar month.

Shoreline change uses one-line theory: `dy/dt = -(1 / (D_c + B)) dQ/dx` between stations,
with the Hallermeier (1981) closure depth `D_c = 2.28 He - 68.5 He^2 / (g Te^2)` from the
station series (`He` exceeded 12 hours a year) and the berm height `B`. A drift that grows
downdrift (dQ/dx > 0) takes sand out: erosion. Segments above `--threshold` (1 m/yr) are the
hotspots.

### What these numbers are and are not

- **Potential** transport: sand is assumed everywhere. Rock platforms, cobble, mangrove
  mud, seawalls, river mouths and harbour moles break that. Use `--only` to keep the sandy
  stations, and say in a report which stretches are affected.
- Bulk formulas differ by a factor 2-5 and are uncalibrated without measured volumes
  (dredging records, bypassing, shoreline surveys).
- No local wind in the sea states, no tide, no wave-driven currents from SWAN (setup is
  not run on lon/lat grids), straight-contour refraction inshore of the station.
- One-line rates ignore cross-shore storm erosion, river supply, subsidence and sea-level
  rise. They show where the drift gradient acts, not a shoreline forecast.

## 2. Run-up and overtopping (EurOtop 2018)

Reference: Van der Meer, Allsop, Bruce, De Rouck, Kortenhaus, Pullen, Schüttrumpf, Troch,
Zanuttigh (2018), *EurOtop, Manual on wave overtopping of sea defences and related
structures*, 2nd ed., www.overtopping-manual.com.

Waves at the toe: the return-period Hs at the nearest design point (from
`scripts/design_waves.py`, with tide and surge). When SWAN output is taken directly at
the toe (`toe_method: swan` or `at_toe: true`), `Hm0` is used as-is without a synthetic
cap. When shoaling from a deeper design point (`depth > h_toe`, default `toe_method: goda`),
`goda_hm0_toe` applies Goda (2000, Ch. 3, eqs. 3.30-3.34) over `foreshore_slope` (default
`0.02`, marked in `estimated` if defaulted). Pass `--legacy` to restore the old `0.55 h_toe`
cap, `1.8 Hm0` vertical run-up proxy, and Eq. 7.1-only vertical overtopping. `Tm-1,0 = Tp / 1.1`.
Tp and direction default to the medians of the five largest SWAN storm peaks at that point.

| Structure | Run-up | Mean overtopping q / sqrt(g Hm0^3) |
|---|---|---|
| `slope` (dike, revetment, smooth or rough) | `1.65 gb gf gbeta xi`, max `gf,surging gbeta (4 - 1.5/sqrt(gb xi))` (eq. 5.1-5.2; design 1.75) | `0.023/sqrt(tan a) gb xi exp(-(2.7 Rc/(xi Hm0 gb gf gbeta gv))^1.3)`, max `0.09 exp(-(1.5 Rc/(Hm0 gf gbeta g*))^1.3)` (eq. 5.10-5.13); design 0.026 / 2.5 and 0.1035 / 1.35 |
| `rubble_mound` (armoured breakwater, 1:1.33-1:2) | as slopes, with `gf` of the armour | `0.09 exp(-(1.5 Rc/(Hm0 gf gbeta))^1.3)` x `Cr = min(1, 3.06 exp(-1.5 Gc/Hm0))` (eq. 6.5, 6.8); design 0.1035 / 1.35 |
| `vertical` (plain, battered, or composite wall) | none (`-`, Ch. 7 defines no `Ru2%` for vertical walls) | Ch. 7 decision chart (Fig. 7.2): no foreshore eqs. 7.1/7.2 (battered eq. 5.18); influencing foreshore non-impulsive eqs. 7.5/7.6 (`h^2/(Hm0 Lm-1,0) > 0.23`, eq. 7.4); impulsive low freeboard eqs. 7.7/7.9, high freeboard eqs. 7.8/7.10; composite mound (`d/h < 0.6`, eqs. 7.3/7.12-7.13) eqs. 7.14-7.15 (+1-sigma design); battered 10:1 (x1.3) / 5:1 (x1.9) eq. 7.11 |

`gbeta = 1 - 0.0063 |beta|` for rubble mounds (eq. 6.9) and `1 - 0.0033 |beta|` for slopes
(eq. 5.29), with `beta` the angle between the wave direction and the structure's seaward
normal (`faces`), capped at 80 deg. For vertical walls (Ch. 7.3.5), non-impulsive obliquity
uses `gamma_beta = max(0.72, 1 - 0.0062 |beta|)` (eqs. 7.16-7.17) and impulsive obliquity
uses `k_beta` from eqs. 7.18-7.19 (mean) and eq. 7.20 (design). Roughness `gamma_f` from
EurOtop table 6.2 (`overtopping.GAMMA_F`; rock 2 layers permeable core 0.40, Accropode 0.46,
Xbloc 0.45, tetrapods 0.38, smooth 1.0). Vertical walls also accept `foreshore: true|false`,
`mound_crest` / `mound_depth`, and `batter` (`"10:1"`, `"5:1"`, or `cot(alpha)`).

The **design/assessment approach** (mean plus about one standard deviation) is compared
with the tolerable limits (EurOtop 2018 tables 3.1-3.4, `overtopping.LIMITS`): rubble mound
breakwater without damage 1 l/s/m; small boats 5-10 m behind 1 l/s/m; people on the crest
10-20 l/s/m at Hm0 1 m, 1 at 2 m, 0.3 at 3 m (interpolated); cars 75 / 10-20 / 5. EurOtop q
scatters by a factor 2-3 around the mean value. For each limit, `required_crest` solves by
bisection for the minimum crest level `required_crest_m` where the design discharge meets
the limit.

Every structure also gets a **crest sensitivity**: q (design approach) for the largest return
period at the highest water level, for crest levels +-1.5 m around the one given, since the
crest level is often the least known input.

**Beaches**: Stockdon et al. (2006) 2 % run-up `R2 = 1.1 (0.35 bf sqrt(H0 L0) +
sqrt(H0 L0 (0.563 bf^2 + 0.004)) / 2)` (`R2 = 0.043 sqrt(H0 L0)` when `xi0 < 0.3`), with the
deep-water H0 (station Hs de-shoaled) and `L0` from Tp. Total water level = still water
level + R2, classed with Sallenger (2000): swash (below the berm / dune toe), collision
(above the toe), overwash (above the crest). Fitted on sandy beaches up to about 1:10.

## 3. Pelabuhan Ratu demonstration (Dec 2026)

Results in project files `swan-coastal-impact/pelabuhanratu/`; summarised in
`docs/notes.md` section 4 and in the example report's coastal impact section.
