# Project notes

What was learnt while building swan-agent (December 2026) that the code and the other docs do
not say on their own: decisions and why, SWAN 41.51 quirks, data sources and their limits,
the Pelabuhan Ratu results with their caveats, and what is still open. Read this before
changing the request builder, the checker or the data providers.

Other docs: [README](../README.md) (install, request format), [cheatsheet](cheatsheet.md)
(every workflow), [high-resolution-checklist](high-resolution-checklist.md) (fine-scale
coastal & harbour QA checklist), [benchmarks](benchmarks.md), [coastal](coastal.md),
[validation](validation.md), [design-waves](design-waves.md), [site-runs](site-runs.md),
and the assistant skills in [.agents/skills/](../.agents/skills/).

## 1. Decisions

| Decision | Why / consequence |
|---|---|
| The agent is used through an AI assistant (CLI + skill), not as a standalone API app. | All features are CLI commands plus a skill file; there is no server or web UI. |
| One set of skills for every assistant, in `.agents/skills/` (Dec 2026, when Antigravity was added next to Claude). | `swan-wave-model`, `swan-design-waves`, `swan-validate`. Antigravity reads `.agents/skills/` in the workspace; Claude and others get copies via `scripts/install_skills.py`. The former `skill/swan-wave-model/` (Claude) was merged into `.agents/skills/swan-wave-model/` so the two could not drift apart. |
| Everything runs on the user's own computer (Windows, Linux, macOS) by default. | Supersedes the earlier "long runs on GitHub Actions" choice. Code must stay portable: no user-specific paths, SWAN found via `SWAN_EXE`, `PATH`, `~/.local/share/swanagent/bin` or `%LOCALAPPDATA%\Programs\swan`. Long runs use `swanagent batch` (resumable). GitHub Actions (`site-run.yml`) is optional, only when asked. |
| Field benchmark cases are judged on buoy data, not on the old reference outputs. | Reference outputs come from SWAN 41.10/41.41; 41.51 changed defaults (see 2). `swancheck` uses `strict_reference=False`: a reference difference is a WARN for cases with measured data; `--strict-reference` makes it a FAIL. Bench result: 10 PASS, 2 WARN, 0 FAIL. |
| Repository is public. Licence GPL-3.0-or-later (assumed to match SWAN's GPL; not yet confirmed by the owner). | No SWAN binary, source tarball, test-case tarballs or site data are committed. |
| First real site: Pelabuhan Ratu bay (West Java south coast), event 8-14 Mar 2024. | Picked as the largest ERA5 Hs of 2024 off the bay (4.1 m, 11-12 Mar). |
| Satellite validation uses QC flag 1 only, points at least 15 km from the coast, 12 h spin-up. | Flags 1-2 gave SI 0.26 (noisy) against 0.14 with flag 1. |
| Tide default is STOFS `htp` (astronomical tide), not `cwl`. | `cwl` carried a steady ~+0.35 m offset at Pelabuhan Ratu. |
| Figures: maps, animation and 3D are all wanted. | 3D is the seabed painted with Hs; a flat-plane or Hs-height surface looked bad in matplotlib. |
| The coal power plant (PLTU) harbour stays as its own example. | It was first mistaken for the fishing port (see 4); kept as `examples/pelabuhanratu_pltu.yaml`. |
| CDS keys are never stored in the repo or in notes. | Users keep them in `~/.cdsapirc` or the `CDSAPI_KEY` environment variable (or a GitHub repo secret for Actions). |
| A side-by-side comparison of ERA5 2D spectra against parametric boundaries at the nest was skipped for now. | |

## 2. SWAN 41.51 quirks and gotchas

Model behaviour (all found in tests; the builder works around each one):

- **Plain `GEN3` is now Westhuysen and `TRIAD` is DCTA** (41.41 references used Komen and
  LTA). Haringvliet f31har01 / f32har01 then differ ~12% in Hs and up to 29% in Tm01 from
  their reference outputs; with `GEN3 KOMEN` + `TRIAD LTA` the difference drops to ~10% / 9%.
  Both are within 25% of the buoys.
- **Quadruplets with zero wind stop SWAN.** The request builder switches `QUAD` off when
  there is no wind.
- **Higher-order propagation in nonstationary runs stops SWAN at Courant > ~10.** The
  builder picks `PROP BSBT` there; a shorter time step keeps the default scheme.
- **One boundary file cannot be opened twice** ("File is already opened"): write one
  `.sp2` / `.tpar` per boundary point or side.
- **An obstacle lying on a grid line gets its transmission applied twice** (0.2 becomes
  0.04). The builder moves corners a quarter cell off grid lines.
- **Diffraction without smoothing (`DIFFRAC 1 0.2 n 1` absent) does not converge** and
  grows spikes at grid edges. The builder adds smoothing and, in stationary runs,
  under-relaxation (`NUM STOPC STAT 50 0.01`).
- **`NUM STAT` must follow `STOPC`** in the command.
- **`SETUP` works with OpenMP but not MPI**, and is not valid on spherical grids (the
  builder refuses it there).
- **`SET LEVEL` is added on top of `INPGRID WLEVEL` input** (verified), so a constant offset
  plus a tide series works.
- One stationary start of a design storm (s2014082402) only reached 52% of points converged;
  its nest was not run. Check `accuracy` in the report for stationary spin-ups.
- **`VEGETATION` requires integer `iveg` and integer `nstems`.** SWAN 41.51 raises
  `Wrong type of data` if `iveg` (`1` Suzuki, `2` Jacobsen) is omitted before floats or if
  `nstems` is formatted with a decimal point (`100.`); `iveg=2` is single-layer only.
- **`MUD` reads `[layer]` as its first positional number.** When using `INPGRID MUDLAYER`,
  writing `MUD 1300. 0.0076` silently sets `layer=1300` and `rhom=0.0076`; `swangen` uses
  `MUD` alone or keyworded `MUD RHOM ... VISCM ...` when `layer` comes from an input grid.
- **`ICE` vs `SICE`:** `ICE [aice] [hice]` belongs in input block `(c)` (with `WIND`) and
  requires both numbers even for `SICE R19` (`swangen` fills `0.` for the unused/gridded
  component). `SICE` belongs in physics block `(e)`, and partial `R19` coefficients leave
  SWAN's default `c4=0.023` active unless all 7 coefficients are written (`swangen` pads
  unspecified `R19` slots with `0.`). `SET ... ICEWIND` must come after `NAUTICAL`/`CARTESIAN`.
- **A `nan` in an input file zeroes the run without an error.** SWAN reads `nan` in a TPAR
  file, ends "normally" and writes Hs = 0 on every point (found at Demak). The ERA5 TPAR
  writer never writes one, and the report FAILs any run with Hs = 0 everywhere (`no_waves`).
- **`MUD` (Ng 2000) breaks when the mud is thicker than the water.** For long waves
  k_mud ~ k (1 - (rho_w/rho_m) d_m / 2h): a 0.3 m layer turns k negative below ~0.1 m depth,
  NaN spreads and the grid ends with Hs = 0 (Demak nest). The builder caps a constant or
  zoned layer at `mud.max_fraction` (0.5) x the depth at the lowest water level. That depth
  must be the one SWAN can see: SWAN interpolates the bottom grid bilinearly, so a node can
  be as shallow as the shallowest of the four source pixels around it
  (`Bathymetry.min_depth_around`), not the nearest pixel. The cap takes that minimum within
  one cell of each node. Demak test hour: mud 0.3 m takes 70-75% of Hs at the 2 m points,
  so the layer and viscosity matter a lot.
  **Time-varying runs (solved 2026-12-09):** the 6-day Demak nest went NaN at 26 Jan
  10:40 UTC on the rising tide. A debug SWAN build (NaN check after each grid point) showed
  the first NaN at node (59, 46): a one-pixel GMRT island (+4.6 m) between 2 m pixels, dry
  at low water, that flooded to 5 cm under an uncapped 0.3 m layer. Ng's k went negative
  for every frequency, and the NaN spread over all wet cells within one time step. The old
  cap sampled GMRT at the next pixel up (`depth_at` uses `searchsorted`), one computational
  cell apart, so pixels between the samples were missed (7 such nodes at Demak). The
  stationary test hour probably passed because that node was dry at its water level.

Request / YAML gotchas:

- YAML reads a bare `off` (and `OFF`) as `false`: the swangen key is `physics.switch_off`,
  and the request builder refuses a `name: OFF`.
- Bare numbers in durations are **minutes** (`step: 20` = 20 min).
- Directions are nautical, coming-from. ERA5 2D spectra are stored going-to and are turned
  by 180 deg on conversion.
- Relative paths in a request resolve from the request file's folder.

Test-bench data quirks:

- Reference outputs (`.prt/.tab/.tbl/.spc`) are from SWAN 41.10/41.41; expect small diffs.
- refrac and shoal tarballs have no `norm_end` file; `swancheck selftest` treats that as a
  warning.
- f32harin's comment says 23:00 but it uses `f31har01.bnd` and matches 21:00; compare with
  21:00 buoy data.
- Haringvliet buoy mapping (inferred): wav = buoy0, wr1..wr6 = buoys 1..6, e75 = buoy7. Only
  wav, wr1, wr2 and e75 exist at 21:00.
- `ring.spc` is a boundary input (`RFREQ`), not an output.
- swangen regenerates 11 test-bench `.swn` files byte-exact; ring is command-identical only.
- refrac A11 with a gfortran 13 build matches the 41.10 `.tab/.tbl` exactly; Hs is within
  0.2% of the analytical solution (y <= 3800 m).

Building and running:

- The Windows installer's `swan.exe` lacks its gfortran/OpenMP runtime DLLs (status
  0xC0000135); `swanagent doctor --fix-dlls` copies them from MSYS2 ucrt64.
- `swanagent setup` (`python scripts/setup.py` from a clone) installs SWAN for a new user:
  official prebuilt 41.51 builds from SourceForge (`SWAN-41.51-Windows.exe`,
  `-Linux.tar.gz` x86-64, `-macOS.tar.gz`, `-macOS-Silicon.tar.gz`), then the DLL fix on
  Windows, the doctor test, and an A21 shoaling benchmark vs linear theory (needs no test
  data; 0.07% max error with our build, the A21 `.ana` agrees with the formula to 0.1%).
  conda-forge `swan` 41.51 exists for linux-64, linux-aarch64 and osx-64 only.
  Download URL that works: `https://swanmodel.sourceforge.io/download/zip/<file>`. The
  Windows installer is Inno Setup (silent with `/VERYSILENT /CURRENTUSER`, installs to
  `%LOCALAPPDATA%\Programs\swan`). The macOS builds load libgfortran from Homebrew's gcc
  (`/opt/homebrew/opt/gcc/...` on Apple Silicon), so they need `brew install gcc`.
- Linux: `make config; make ser` (or `omp`) with gfortran works; the official tarball is
  `swan4151.tar.gz` (sha256 starts `325c229f`; the conda-forge recipe's hash differs).
  Only `https://swanmodel.sourceforge.io/download/zip/swan4151.tar.gz` worked as a
  direct download URL; other sourceforge paths returned 404.
- GitHub `actions/checkout` fails on this repository (it uses SHA-256 git objects), so
  workflows fetch by hand. Clone with plain `git`.

## 3. Data sources and access limits

| Data | Source | Notes |
|---|---|---|
| Wind, Hs/Tp/dir (hourly) | ARCO-ERA5 zarr on Google Cloud (`gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3`), anonymous | One chunk = one global hour (1.7 MB): ~90-130 hours/s per process. 47 years for a 7x7 box took ~45 min with 6 processes. Data ran to 2026-08 at the time. |
| ERA5 2D spectra | Copernicus CDS (`era5-complete`, param 251.140), needs a free key | Log10 of m2/Hz/rad, missing = 0, land all missing; 30 freqs from 0.03453 Hz x1.1, 24 dirs 7.5+15k going-to. **CDS limits (Dec 2026): one queued era5-complete request per account** (a second is rejected), ~17,280 fields per request (one day hourly) is accepted, 6 days hourly is "cost limits exceeded". Requests queue for hours. The fetcher chunks, keeps one job queued, and re-attaches to an existing job with the same request. |
| Bathymetry | GMRT GridServer (`format=esriascii`) or GEBCO NetCDF | GMRT "max" resolution 0.00055 deg (~61 m); GMRT's coast near Pelabuhan Ratu is 100-200 m east of OSM. GEBCO NetCDF (`bathymetry: {gebco: ...}`) lazily crops to the domain bbox, converts elevation to positive-down depth, handles descending/wrapped coordinates, and summarizes TID source codes when `tid`/`tid_var` is given. GEBCO ESRI ASCII exports also work. |
| WAVEWATCH III 2D spectra | User-supplied WW3 NetCDF (`ww3_ounp` / gridded) or ASCII (`'WAVEWATCH III SPECTRA'`) | `waves: {ww3: ...}` converts frequencies (rad/s -> Hz, ascending), directions (`going-to` / `cartesian` -> nautical `coming-from`), and variance density (`m2/Hz/rad` / packed `log10` -> `m2/Hz/deg`) into per-point SWAN `.sp2` files (`BOUNDSPEC SIDE ... VARIABLE FILE`). |
| Tide / water level | NOAA STOFS-2D-Global on public S3 `noaa-gestofs-pds` (anonymous) | Daily t00z `fields.{htp,cwl,swl}.nc` (~12 GB each), ADCIRC mesh 12.8M nodes; a 1 deg box reads 1-2 gzip chunks (3.2 MB each) per hour = ~76 MB and 37 requests per day, plus the mesh x/y once (146 MB, then cached next to the output as `.stofs_nodes_*.npz`). Read with exact byte ranges (`cache_type="none"`): the earlier 8 MB read-ahead pulled ~385 MB per day and took over an hour for 7 days on a home link (Demak, Dec 2026). On Faris's link in Indonesia (to S3 us-east-1) it was still 9 min for the mesh and ~5 min per day, one request at a time; chunks are now fetched in one concurrent batch (16 at a time) and decoded here (gzip + shuffle), with h5py as fallback. Data from 2023 only; use another tide model for earlier dates. |
| Satellite Hs | IMOS Wave-Wind-Altimetry DM00 (Ribal & Young) on S3 `imos-data` (ap-southeast-2, anonymous) | One netCDF per mission per 1x1 deg tile, ~0.3 MB. Path `<MISSION>/<20deg block e.g. 020S_100E>/IMOS_SRS-Surface-Waves_MW_<MISSION>_FV02_008S-106E-DM00.nc` (tile = SW corner, lon 0-360 E). Vars `SWH_KU_CAL`, `SWH_KU_quality_control`, `DIST2COAST`. Delayed mode, data to ~mid-2026. |
| Breakwaters, piers | Overture Maps on S3 `overturemaps-us-west-2`, `base/infrastructure`, class breakwater/pier (= OSM) | pyarrow anonymous with a bbox filter, ~2 s. |
| Coastline / land | OpenStreetMap coastline (`fetch osm-land`) | |
| Mangroves (land cover) | Overture Maps `base/land_cover` (ESA WorldCover) on S3 `overturemaps-us-west-2`, anonymous (`fetch landcover --kind mangrove`) | 128 files, ~100 GB: the fetcher prunes row groups by their bbox statistics itself (pyarrow's struct filter did not prune on a Windows install and never finished); a coastal box reads ~3 row groups in 1-2 min. Polygons are generalised 10 m WorldCover; Overture `base/bathymetry` is only coarse depth bands. |
| ERA5 peak period | ARCO-ERA5 `peak_wave_period` | In shallow enclosed seas (Java Sea off Demak) some cells have Hs but never a peak period; the boundary uses the nearest cell that has one, else mwp x the cell's Tp/mwp ratio. |
| Tide + surge reanalysis | GTSM on the CDS (1979-2024) | Being added for design storms (branch `feature/design-water-levels`); same one-queued-request CDS limit. |

## 4. Pelabuhan Ratu results and caveats

Domain 105.8-106.9E, 7.7-6.8S; bay nest 0.01 deg, harbour nest 0.0015 deg, port grid ~7 m.
All results are indicative: no local wave buoy was available.

**March 2024 swell event (8-14 Mar).** Peak offshore Hs 4.2 m on 11 Mar 23 UTC (ERA5 3.8 m).
Old port point ~1.8 m, Cimaja ~1.65-1.68 m, Cisolok ~1.05-1.1 m, Ujung Genteng 3.5 m.
Nest edge vs coarse grid: 0.05% median difference. The CIBANGBAN point is dry even at 122 m
cells. Run cost: ~9 s per 20-min step on a 220x180 grid (serial); bay nest 21 min + harbour
40 min serial, 14-21 min on GitHub runners with OpenMP.

**Tide.** Changes Hs by < 1% at 6-23 m depth, ~10% in 2-5 m and 30-50% in 0-2 m. The biggest
patch is the east-bay flat (106.54E 7.04S), +-0.2 m of Hs. Spring tide range ~1.2 m.

**Satellite validation.** One week (2 passes, 15 points): SWAN bias -0.49 m, SI 0.21: too
few passes to judge. Q1 2024 (274 points, 33 passes): SWAN bias +0.03 m, RMSE 0.24 m, SI
0.14, r 0.91; ERA5 bias -0.05 m, SI 0.16. Big swell (alt 3-3.9 m, 8-9 Mar) is underestimated
by ~0.5 m by both SWAN and ERA5.

**Design waves.** 47 years of ERA5 (1979-2025) at 7.75S 106.25E, 800 storms, 38 run through
SWAN, per-point transfer with noisy pooled replicates (a scatter-free transfer biased the
extremes low). Offshore 100-yr Hs 4.79 m (GEV, 90% 4.16-5.44) / 4.69 m (GPD); 10-yr ~4.13;
1-yr ~3.59. Two storm populations offshore: south swell (160-200 deg, Tp 16-19 s) and west
monsoon wind sea (270-280 deg, Tp 9-11 s). Largest ERA5 storm: 2017-11-30 (5.19 m).

**Port point corrected (PR 12).** The earlier `PRATU_PORT` (106.535E, 6.9997S) sat ~1.3 km
south-west of the PPN Palabuhanratu fishing port, in open water. The breakwaters first
modelled (PR 9) belong to the PLTU coal power plant harbour (~106.54E 7.02S), not the
fishing port. The fishing port is at ~106.542E 6.989S; `PRATU_PORT` now sits 200 m off its
entrance (106.5400E, 6.9885S, ~11 m) and the old point is kept as `PRATU_OLD`.
- Corrected 100-yr Hs at the port entrance: 1.99 m (GEV) / 2.13 m (GPD); 10-yr ~1.75-1.83 m.
  The old point gives 2.26 / 2.42 m. **Design values quoted before PR 12 refer to the old
  point.**
- Other points, 100-yr: Cimaja 2.15 m, Cisolok 1.6 m.
- Inside the fishing port, the 11 Mar swell gives 0.17 m in the west basin with a +3 m
  crest (0.34 m at +2 m, 0.10 m at +4 m). Scaled to the 100-yr entrance value: roughly
  0.2 m (0.1-0.4 m). This is a lower-end estimate until a port-grid storm run is made.
- Port depths (basins 2-3 m, channel 5 m) come from published KKP figures; **breakwater
  crest heights are unknown** (+2.5 to +3 m and reflection 0.3 are guesses). As-built
  drawings would fix this.
- PLTU harbour design swell: basin Hs 0.5-0.8 m with breakwaters vs 1.65-2.0 m without.
- Design runs assume mean sea level, no tide and no surge (see 5).

**Wave energy (Dec 2026).** ERA5 1979-2025, 3-hourly, cell 7.50S 106.25E (Te = mwp):
mean 19.0 kW/m, median 16.4, P90 33.0, 167 MWh/m per year; July 27.9, December 12.7 kW/m;
CoV of annual means 0.09; 77% of the energy from 169-214 deg. 77 stationary SWAN states
(99% of the energy, no wind, bay grid, 15-20 s each): Ujung Genteng (29 m) 16.4 kW/m,
BAYCENTRE 9.8 (sheltered from the S swell, flat seasons), Cimaja 3.7, Cisolok 2.8.
Results kept outside the repo (project files `swan-energy/pelabuhanratu/`).
Fetching te,tp,dir 3-hourly for 47 years took ~65 min with 8 processes from the cloud.

**Coastal impact (Dec 2026).** 45 shore stations, 1 km apart on the 10 m contour of the
165 m harbour nest, kept two cells (330 m) off the GMRT shoreline (closer points get SWAN
exception values); the 77 energy sea states rerun with them (~0.7 min each, 45 min with 2
jobs x 2 threads). Potential drift (Kamphuis, D50 0.3 mm, 1:20, both GUESSED): eastwards
along the north shore, mostly 0.9-1.5 million m3/yr (up to 3 west of Cisolok); northwards
along the east shore, 0.5-1.1; the two meet at the PPN fishing port corner (S022), which
fits the basin siltation. One-line rates are tens of m/yr: potential, read for the pattern.
PPN west breakwater (crest +3.0, toe -5, 1:1.5, A-Jack gf 0.45, all GUESSED): 100-yr Hs at
+1.07 m gives 1.6 l/s/m (design approach), at MHWS 0.34; crest ~+3.1 m meets 1 l/s/m.
Cimaja beach run-up (Tp 17 s, guessed 1:10) reaches +3.2-3.7 m at 100 yr. Results in
project files `swan-coastal-impact/pelabuhanratu/`.

## 5. Open work and known gaps

- Mangrove fringes are land on GMRT/GEBCO (Demak: 93% of WorldCover mangrove cells dry), so
  `vegetation.zones` from `fetch landcover` mostly act on dry cells. Needs a local DEM or an
  edit that lowers mangrove cells to intertidal level (e.g. `bathymetry.edits` depth inside the polygons).

- **Unstructured-mesh creation in request YAML**: `swanagent plot` renders unstructured
  maps directly, while creating unstructured meshes remains a `swangen` / `swanagent swn` workflow.
- **Wave setup on lon/lat grids** (SWAN does not allow it).
- **Port-grid design storm runs** at the fishing port, and real breakwater crest levels.
- **Coastal impact inputs**: grain size, beach slopes, berm and dune levels and the PPN
  breakwater geometry are guesses; measured volumes (port dredging, shoreline surveys)
  would calibrate the transport formulas.
- **Measured validation nearshore**: no buoy at Pelabuhan Ratu; only altimetry offshore.
- Optional: compare ERA5 2D spectra against parametric (TPAR) boundaries at the nests.

When a workflow is added, update [cheatsheet.md](cheatsheet.md) and this file.

## 6. Skill & agent handoff log (Claude <-> Antigravity)

Short dated log so Claude and Antigravity stay in sync across sessions.
`CLAUDE.md` imports `AGENTS.md` and points Claude here automatically.

- **2026-12-11 (Antigravity, EurOtop 2018 Ch. 7 + Goda 2000 overtopping)**:
  - Verified EurOtop (2018) Ch. 7 against `EurOtop_II_2018_Final_version.pdf` and replaced
    the old `0.55*h` toe cap, `1.8*Hm0` vertical run-up proxy, and Eq. 7.1-only vertical
    wall discharge in `src/swanagent/overtopping.py` and `scripts/coastal_impact.py`:
    - Added `goda_hb` (Goda 2000 Eq. 3.30) and `goda_hm0_toe` (Eqs. 3.31–3.34) as the
      default `toe_method="goda"` when shoaling from a deeper point (with `foreshore_slope`,
      default `0.02` marked in `estimated`), plus `toe_method="swan"` / `at_toe=True` for
      direct SWAN output at the toe.
    - Added `q_vertical_eurotop` covering all Ch. 7 regimes (Eqs. 7.1–7.20 + Eq. 5.18/5.19),
      both mean and design/assessment approaches, `mound_crest`/`mound_depth`, `foreshore`,
      and `batter`, with `ru2 = None` (`"-"` in markdown) for vertical walls.
    - Added `required_crest` bisection solver (`required_crest_m` per limit in `checks`,
      `overtopping.md`, and `overtopping.json`).
    - Retained the old heuristics behind `legacy=True` / `--legacy`.
    - Re-ran Pelabuhan Ratu (`examples/pelabuhanratu_structures.yaml`): PPN west breakwater
      at 100-yr SWL (+1.07 m) is non-depth-limited under Goda (2000) (`Hm0,toe = 2.21 m`,
      `q_design = 1.62 l/s/m`), with exact `required_crest` `+3.13 m` (`1.0 l/s/m`) and
      `+3.19 m` (`people`).
  - Updated `docs/methods.md` §8.4/§12, `docs/coastal-impact.md` §2, `docs/report_template.md`,
    `standards-checklist.md`, `swan-coastal-impact/SKILL.md`, and `tests/test_coastal_impact.py`.

- **2026-12-11 (Antigravity, `standards_meta` + portable standards checklist)**:
  - Added `src/swanagent/standards.py` (`standards_meta`) and wired it into `stats.json`
    (`validate.py`), `offshore.json`/`water_levels.json`/`design.json` (`scripts/design_waves.py`),
    `energy.json`/`energy_maps.json` (`energy.py`, `scripts/wave_energy.py`),
    `longshore.json` (`scripts/coastal_impact.py`), and `overtopping.json` (`overtopping.py`).
  - Bundled `.agents/skills/swan-site-report/references/standards-checklist.md` and
    added `standards_meta` pointers in `swan-site-report`, `swan-validate`,
    `swan-design-waves`, `swan-wave-energy`, and `swan-coastal-impact`.

- **2026-12-11 (Antigravity, formal site report template)**:
  - Added standards-annotated `docs/report_template.md` defining a mandatory 13-section
    structure (`## 1. Executive Summary` .. `## 13. Appendices`) mapped to `swanagent`
    outputs and cited against IEC TS 62600-101, ISO 19901-1, DNV-RP-C205, BS 6349-1-1,
    USACE EM 1110-2-1100, EurOtop 2018, and Indonesian PUPR/SNI guidelines (with `[unverified]`
    markers on paywalled/uninspected sub-clauses).
  - Updated `.agents/skills/swan-site-report/references/report-template.md` and `SKILL.md`
    to enforce all 13 sections and mark missing workflows/items `Not assessed` instead of
    omitting sections.
  - Upgraded `scripts/render_report.py` with `--check`, `--strict`, `--fill-missing`,
    `--scaffold`, `--no-toc`, pandoc 2.x/3.x embed-flag detection, and formal multi-page A4
    print CSS; added `tests/test_report.py` verifying spec/template/example parity.
  - Regenerated `docs/examples/pelabuhanratu/report.md` and `report.pdf` in the 13-section
    format.

- **2026-12-11 (Claude, DNV and BS clause check)**: Faris supplied DNVGL-RP-C205 (August 2017)
  and BS 6349-1-1:2013 full texts. Every DNV and BS citation in `docs/report_template.md`,
  `standards-checklist.md` and `standards_meta` now uses subsection numbers checked against them;
  DNV is cited as the 2017 edition (not checked against 2019/2021). BS 2013 Cl. 4 is environmental
  impact assessment (removed from site description), tidal planes MHWS/MLWS are DNV 4.2.2 (not BS
  Cl. 8), BS Cl. 10 defers extreme extrapolation to BS 6349-1-2, sediment is BS Cl. 12 + Annex C.

- **2026-12-11 (Claude, review fixes to standards_meta)**: IEC clauses in `standards_meta`
  corrected (energy: Cl. 5, 9, 10; maps: Cl. 5, 7.4, 9, 10; Cl. 8 is MCP); DNV extremes Sec.
  3.6-3.7; ISO/BS editions named (2015/2013); `energy.analyse(iec_class=...)` so the class is not
  always Class 1; design.json datum points to water_levels.json; `standards-checklist.md` clause
  lists match `docs/report_template.md`. Merged main (per-site storm direction bins) in.

- **2026-12-11 (Claude, review fixes to the formal report template)**: corrected citations in
  `docs/report_template.md` after checking public tables of contents: IEC TS 62600-101 Cl. 8 is
  Measure-Correlate-Predict, Cl. 9 is Data analysis (J, spectral width, J_theta), AEP is Annex A
  (2024); DNV-RP-C205 Sec. 3 titles; EurOtop Ch. 3-4 titles; SNI 7963 is 2014; ISO 19901-1:2015
  and BS 6349-1-1:2013 are replaced (2026 and 2025 editions). Kamphuis cited as Kamphuis (1991)
  with 2.27, not Mil-Homens (see `docs/methods.md`); example Table 10.1 Kamphuis values scaled
  by 2.27/2.33. `render_report.py --check` now separates whole-section from partial
  `Not assessed`. The template points to `docs/methods.md` and lists its heuristics.

- **2026-12-11 (Claude, methods document)**: new `docs/methods.md`, the method of every
  workflow as coded (equations, defaults, guards) with primary references and DOIs, and
  where the code departs from the papers. Keep `docs/methods.md` in step when a method
  changes.

- **2026-12-11 (Claude, Kamphuis + storm direction bins)**: `sediment.K_KAMPHUIS` 2.33 ->
  2.27 (Kamphuis 1991; the old docstring wrongly called it the Mil-Homens 2013 form), so
  Kamphuis rates drop 2.6 %; the Pelabuhan Ratu example report was not re-run.
  `transfer.select_storms` no longer defaults to the Pelabuhan Ratu direction bins: new
  `transfer.direction_bins` takes equal-count bins from the site's own storms (works across
  north); `design_waves.py offshore --n-bins N` or `--dir-bins 150,195,...` to override.

- **2026-12-10 (Claude, coastal impact)**: new `swanagent.sediment` (shore stations from the
  0 m contour with seaward normals and a minimum offshore distance of two grid cells,
  linear shoaling + Snell refraction to breaking, CERC and Kamphuis, annual net/gross,
  Hallermeier closure depth, one-line shoreline change and hotspots) and
  `swanagent.overtopping` (EurOtop 2018 run-up and overtopping for rubble mounds, slopes,
  vertical walls, mean and design approach, tolerable limits, crest sensitivity; Stockdon
  2006 beach run-up with Sallenger regimes). `scripts/coastal_impact.py
  stations|longshore|overtopping`; the longshore step reuses the wave-energy sea states
  (`wave_energy.py offshore --template coast/template.yaml`). New skill
  `swan-coastal-impact`, site-report template section "Coastal impact", cheatsheet 17,
  `docs/coastal-impact.md`, examples `pelabuhanratu_coast.yaml`,
  `pelabuhanratu_structures.yaml`. Guessed inputs are listed in every output.

- **2026-12-10 (Claude, wave energy resource)**: new `swanagent.energy` (power from Hs/Te,
  spectra or TRANSP; occurrence/energy tables on IEC 0.5 m x 1 s bins; monthly, seasonal,
  exceedance, direction, trend; `select_states` + `weighted_maps`; `device_yield` hook for
  WEC power matrices), `scripts/wave_energy.py offshore|maps`, request key `energy: true`
  (adds TMM10 + TRANSP; SWAN writes TRANSP in m3/s, multiply by rho g), `era5-record --vars
  te` (= ERA5 mwp = Tm-1,0) and `spread`. New skill `swan-wave-energy`; site-report
  template has a wave energy section. Method: `docs/wave-energy.md`.

- **2026-12-10 (Claude, run folder safety)**: `run_spec` (so `swanagent run`/`swn`) refuses
  to clear `-o` when it holds the .swn, the spec, `--inputs`, an input file or the reference
  folder (FAIL at stage `setup`, nothing deleted). Before, `-o X --inputs X` deleted the
  inputs. `tests/test_swn_inputs_folder.py`.

- **2026-12-09 (Claude, mud in time-varying runs)**: root cause of the Demak NaN found
  with an instrumented SWAN build: a dry node next to a one-pixel island flooded under an
  uncapped mud layer (k < 0). New `Bathymetry.min_depth_around` (ElevationGrid/GEBCO,
  BottomFile: min of the 4 source pixels SWAN interpolates from); `_cap_mud` uses it.
  Tests in `tests/test_mud_nonstat.py` (one-pixel island, Ng k < 0 vs the 0.5 cap).

- **2026-12-09 (Claude, mud cap from neighbours)**: mud cap uses the shallowest depth within
  one cell; `no_waves` judges maps at the last output time; `nest_boundary` median diff >= 90%
  is a FAIL. `swanagent summary` only reprints the stored report (checks are not rerun).
  New `nan_output` FAIL check: any `nan` in the output tables (a run that blew up mid-way
  still has waves outside the bad cells, so `no_waves` misses it). `swanagent swn`
  `--timeout` default is now 6 h like `batch` (1 h killed the Demak nest rerun).

- **2026-12-09 (Claude, Demak on a Windows PC)**: request YAML read as `utf-8-sig` (a BOM
  from PowerShell 5.1 / Notepad broke the first key); STOFS chunks fetched concurrently;
  Demak WEDUNG point moved to 110.551 E (110.56 is land on GMRT). Finding: 93% of the
  Overture mangrove cells are land on GMRT (142 of 1,961 wet), so vegetation barely acts;
  coarse global bathymetry does not resolve mangrove fringes.

- **2026-12-09 (Claude, STOFS download size)**: `tide.fetch_stofs` reads exact byte ranges
  (5x less data per day) and caches the box's mesh nodes next to the output file.

- **2026-12-09 (Claude, second site: Demak, PRs 32 + follow-up)**:
  - Ran the agent at Demak (Central Java, mangrove/mud coast, NW-monsoon storm 26 Jan - 1 Feb
    2025; `examples/demak_mangrove.yaml`). Two silent Hs = 0 failures fixed (ERA5 `nan` peak
    period in TPAR; mud thicker than water), `no_waves` FAIL check, `fetch landcover`
    (mangroves, extra `landcover`), `design_waves.py offshore` box/GMRT now from the template,
    `compare_spectra.py --bbox` required. Follow-up: landcover prunes row groups by hand,
    STOFS download in `spec`/`request` prints progress (it was silent for an hour on a home
    link). Skill `swan-wave-model`: landcover fetcher, mangroves only act on wet cells.

- **2026-12-09 (Claude, site report example)**:
  - New skill `.agents/skills/swan-site-report/` with a bundled template
    (`references/report-template.md`); worked example `docs/examples/pelabuhanratu/`
    (report.md, report.pdf, four figures); `scripts/render_report.py` (pandoc to
    self-contained HTML, then headless Chrome/Chromium/Edge to PDF). Cheatsheet section 15.
  - The report cites run outputs by file (S1-S11); those outputs are not in the repo.
    Figure 1 of the example still shows the old `PRATU_PORT` position (March 2024 run).

- **2026-12-09 (Claude, one-command setup)**:
  - New `src/swanagent/setup.py` (`python -m swanagent setup [--yes] [--check]
    [--swan-from FILE|conda] [--bench full]`) and `scripts/setup.py` (pip install with
    extras, then setup). Steps: Python extras, CDS key (found / accepted / ERA5 licence;
    the key is never printed), SWAN install if missing, Windows DLLs, doctor test, shoaling
    benchmark. Asks before installing; without a terminal it needs `--yes`.
    `setup --cds-key` reads the user's CDS token with hidden typing (terminal only, never an
    argument), writes `~/.cdsapirc` (mode 600) and tests it; the ecmwf-datastores client is
    built with 2 tries (its default retries 500 times, 2 min apart, on network errors).
  - `.github/workflows/setup.yml` runs the setup on clean Windows, Linux and macOS runners
    when the setup code changes.
  - Skill `swan-wave-model` section 1 now uses `setup`; `swan-design-waves` requirements and
    `references/troubleshooting.md` point to it. Cheatsheet section 14 and README Install
    rewritten.

- **2026-12-09 (Claude, PR 22 tide and surge in design storms)**:
  - New `src/swanagent/gtsm.py` (`fetch gtsm`, GTSM reanalysis from the CDS; hourly months
    wait ~50 min each at the CDS, daily maxima for 46 years take ~1 h) and
    `src/swanagent/waterlevel.py` (utide harmonic fit, storm still water level, tide levels).
  - `scripts/design_waves.py water-levels` (new) and `nearshore --msl-runs/--baseline`;
    `transfer.level_response` (paired runs). `era5spec.cds_jobs` generalises the PR 15
    queue handling for any CDS dataset.
  - Skill `.agents/skills/swan-design-waves/SKILL.md`: new step 3b; cheatsheet section 10
    and `docs/design-waves.md` updated. Fixed `tests/test_swangen_initial.py` hotstart
    test to skip without SWAN (`find_swan_exe` raises).
  - Finding: tide/surge leave Pelabuhan Ratu design Hs unchanged; 100-yr still water level
    at the port +1.07 m. A regression water-level term was spurious; use paired runs.

- **2026-12-09 (Antigravity)**:
  - Added root `CLAUDE.md` (`@AGENTS.md` + handoff instructions) and added the
    cross-agent handoff rule to `AGENTS.md`.
  - Made `.agents/skills/` self-contained and portable (safe to copy to
    `~/.gemini/config/skills/`): removed `../../../` repo-relative links,
    added `$SWAN_ROOT` helper lookup for `scripts/`, and bundled
    `.agents/skills/swan-wave-model/references/request-schema.md`,
    `references/troubleshooting.md`, `examples/sloping_beach.yaml`, and
    `examples/spherical_nested_storm.yaml`.
  - Upgraded `.agents/skills/swan-wave-model/SKILL.md`: added harbour-scale
    `bathymetry.resample` + `edits` (`osm-land`), CDS `era5-spectra` one-queued-job
    caveat, `swanagent swn` / `summary` entry points, pre-flight dry-point &
    `L/10` checks, `--no-animation --no-3d` iteration tip, PowerShell syntax,
    and optional GitHub Actions offload.
  - Upgraded `.agents/skills/swan-design-waves/SKILL.md`: added standalone
    `swanagent.extremes.analyse` fast path, pre-batch confirmation gate +
    1-storm smoke test, Windows PowerShell handling for `runs/fetch.sh` /
    `runs/report.sh`, spin-up convergence check, and optional GitHub Actions
    offload.
  - Upgraded `.agents/skills/swan-validate/SKILL.md`: added Section 2 for A/B
    sensitivity comparisons (`compare_tide.py`, `compare_obstacles.py`,
    `compare_spectra.py`) and offshore skill-score interpretation guidance.
  - Added `tests/test_skills.py` to validate YAML frontmatter, relative links
    (enforcing self-containment for `.agents/skills/`), referenced `scripts/`,
    and bundled example YAMLs.
  - ~~Note for Claude about `skill/swan-wave-model/SKILL.md`~~: resolved by PR 18,
    which merged that skill into `.agents/skills/` and removed the `skill/` folder.
- **2026-12-09 (Antigravity — SWAN 41.51 manual gap pass)**:
  - Audited `.agents/skills/` and `swangen`/`swanagent` against `swanuse.pdf` and `swanimp.pdf` (SWAN 41.51).
  - Added `.agents/skills/swan-wave-model/references/manual-swan.md` (Ch. 2–3 modeling rules of thumb, full `swangen` spec capabilities, raw `.swn` playbook, and `swanimp.pdf` MPI/`swaninit`/`swanhcat`/CMake notes) and linked it from `.agents/skills/swan-wave-model/SKILL.md`.
  - Added `INITIAL` (`DEFAULT`, `ZERO`, `PAR`, `HOTSTART [SINGLE|MULTIPLE] 'fname' [FREE|UNFORMATTED]`) to `src/swangen/keywords.py` and `src/swangen/generator.py` (`boundary.initial`, combinable with `boundary.nest` or `boundary.conditions`), with 38 unit tests in `tests/test_swangen_initial.py`.
  - Added `currents:` support (constant `{u, v}` or `{speed, dir}` going-towards, uniform time series/CSV, and 2D/3D netCDF grid) to `src/swanagent/providers.py` and `src/swanagent/request.py` (emits `INPGRID CURRENT`/`READINP CURRENT`, appends `VEL` to tables, propagates to nests), with 8 tests including a live SWAN 41.51 run in `tests/test_request_currents.py`.
  - Updated `references/request-schema.md`, `README.md`, and `docs/cheatsheet.md`.
  - ~~Note for Claude about `skill/swan-wave-model/SKILL.md`~~: resolved; there is only
    `.agents/skills/` now and it already lists `currents:` and `boundary.initial`.
- **2026-12-09 (Claude — review of the Antigravity commits 5a7b650, c3543ae, 573b47a)**:
  - Checked `currents`, `INITIAL` and `HOTSTART` against the 41.51 user manual (READINP
    CURRENT: x = east, y = north, all x then all y; INITIAL syntax and its stationary-run
    rule; HOTSTART SINGLE/MULTIPLE, FREE/UNFORMATTED). The code matches.
  - Real SWAN check: SWAN test A33 (slanting current) run as a request with a gridded
    netCDF current reproduces the analytic solution (Hs within 0.9%, direction within
    0.4 deg); with the current reversed it is 8% / 8 deg off. Now a live test,
    `tests/test_request_currents.py::test_swan_slanting_current_matches_analytic`.
  - `swangen` now warns when a stationary run gets `INITIAL DEFAULT/ZERO/PAR` (SWAN takes
    it without complaint but ignores it; only HOTSTART is used in stationary mode).
  - `currents.grid` refuses netCDF axes with uneven spacing (INPGRID REGULAR has one
    spacing per axis).
  - HOTSTART live test now checks that leg 2 starts at leg 1's last Hs (it starts near zero
    without the hotfile), not just above 0.5 m.
  - `CLAUDE.md` no longer asks to keep a `skill/swan-wave-model/` copy aligned (that folder
    was removed in PR 18; `.agents/skills/` is the only copy, as AGENTS.md says).
  - `references/manual-swan.md` and `docs/high-resolution-checklist.md`: corrected the CMake
    options (`-DNETCDF=ON`, `-DMPI=ON`, `-DOPENMP=ON`, `-DMETIS=ON`; `NetCDF_ROOT` is an
    environment variable), the hotfile-merge tool (`hcat.exe`, built from `swanhcat.ftn`;
    `HOTFILE` has no MULTIPLE option, MPI runs write one hotfile per process), and the
    SETUP notes (manual: not supported with MPI or OpenMP; this project found OpenMP gives
    the same setup, see `docs/coastal.md`; on lon/lat grids SWAN runs but setup is wrong, so
    the builder refuses it).
- **2026-12-09 (Antigravity — GEBCO & WW3Spectra providers)**:
  - Implemented `GEBCO` NetCDF bathymetry provider in `src/swanagent/providers.py` (subclassing `ElevationGrid`, lazy domain bbox cropping, descending/0..360 coordinate handling, `depth = -elevation`, optional TID source-type summary when `tid`/`tid_var` is given) and wired `bathymetry.gebco` (including `stride`, `var`, `tid`, `tid_var`, `resample`, `edits`, and `resolve_paths`) into `src/swanagent/request.py`.
  - Implemented `WW3Spectra` boundary provider in `src/swanagent/providers.py` (reading `ww3_ounp` / gridded WW3 NetCDF including packed `log10` and `'WAVEWATCH III SPECTRA'` ASCII transfer files, normalizing frequency/direction/density conventions to ascending Hz, nautical coming-from deg, and `m2/Hz/deg`, writing per-point `.sp2` files for stationary or non-stationary runs) and wired `waves.ww3` (`ww3_spectra` alias) into `src/swanagent/request.py`.
  - Added synthetic NetCDF/ASCII + live SWAN tests in `tests/test_gebco_ww3.py`, updated `tests/test_swanagent.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, `.agents/skills/swan-wave-model/references/request-schema.md`, and `.agents/skills/swan-wave-model/SKILL.md`.
- **2026-12-09 (Claude — review of PR 24, GEBCO & WW3Spectra)**:
  - Checked against the 41.51 manual (standard spectral file: TIME/LONLAT/AFREQ/NDIR/QUANT
    VaDens m2/Hz/degr, FACTOR blocks; BOUNDSPEC SIDE .. CCW VARIABLE FILE) and WW3 conventions
    (ww3_ounp directions are nautical going-to, `m2 s rad-1`; ww3_outp transfer file writes
    lat before lon and E(f, theta) with f fastest). The code matches.
  - Station positions per time were filled with xarray `ffill`, which needs the optional
    `bottleneck` package: 3 tests failed on CI and on a clean install. Now plain numpy.
  - GEBCO on a Cartesian (metres) request now says "set coordinates: spherical" instead of
    a confusing "does not cover the domain".
- **2026-12-09 (Antigravity — vegetation, mud & sea ice physics)**:
  - Added `ICE` (block c), `VEGETATION`, `MUD`, `SICE` (block e), `INPGRID`/`READINP MUDLAYER`, `SET ... ICEWIND`, and `TABLE`/`BLOCK` wrapping at 180 chars to `src/swangen/keywords.py` and `src/swangen/generator.py` (verifying SWAN 41.51AB integer `iveg`/`nstems`, keyworded `MUD` with `MUDLAYER`, two-arg `ICE`, and 7-coeff `SICE R19` padding).
  - Added table header aliases (`SVEG`->`DISVEG`, `SMUD`->`DISMUD`, `SICE`->`DISICE`, `NPLANT`->`NPLANTS`) in `src/swancheck/parsers.py`.
  - Added reusable `ScalarGridFile`, `GriddedScalarFile` (2D static & 3D time-varying netCDF), and `ZoneScalarField` (box/polygon) in `src/swanagent/providers.py`, and wired top-level + per-nest `vegetation`, `mud`, and `ice` blocks (with nest propagation/override, `resolve_paths`, and automatic `DISVEG`/`NPLANTS`/`DISMUD`/`AICE`/`HICE`/`DISICE` table outputs) in `src/swanagent/request.py`.
  - Added unit and live SWAN 41.51 smoke tests in `tests/test_swangen_veg_mud_ice.py` and `tests/test_request_veg_mud_ice.py`.
  - Updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, and `.agents/skills/swan-wave-model/` (`SKILL.md`, `references/request-schema.md`, `references/manual-swan.md`).
- **2026-12-09 (Antigravity — OBSTACLE TRANS1D / TRANS2D)**:
  - Verified SWAN 41.51AB `OBSTACLE TRANS1D` and `TRANS2D` grammar (`TRANS1D|TRANS2D` before `REFL` before `FREEBOARD` before `LINE`, `REFL` requires `CIRCLE`, `Kr^2 + max(Kt)^2 <= 1`, `FREEBOARD` emits a warning with non-constant transmission, `SECTOR` uses `mdc + 1` direction rows while `CIRCLE` uses `mdc`, `TRANS2D` row `j` follows SWAN's internal `cdir` order converted via `180 + nor - cdir` for `NAUTICAL`, omitted `msc` uses `NINT(log(fhigh/flow)/log(1.1))`).
  - Added `spectral_grid_bins`, `resolve_obstacle_transmission`, validation, and `<= 160`-char `&` line wrapping in `src/swangen/generator.py`.
  - Wired `TRANS1D`/`TRANS2D` (direct lists/matrices, `{freqs|periods, values|coefs|kt|table}`, `{dirs, freqs|periods, values}`, and 1D/2D CSV files with `resolve_paths` and off-nest grid skip before spectral bin validation) into `obstacles:` in `src/swanagent/request.py`, preserving constant/Goda/d'Angremond modes and quarter-cell nudging.
  - Updated `src/swancheck/parsers.py` (`cgrid`, `nautical`, `nor`, `trans_mode`, `trans_values`), `src/swancheck/checks.py` (obstacle range reporting and `max(Kt)` `no_effect` threshold), `src/swancheck/coastal.py` (`transmitted_hs_1d`, `transmitted_hs_2d`), and `src/swanagent/plots.py` (`plot_obstacle_transmission` writing `obstacles_transmission.png` in `plot_run`).
  - Added 11 unit and live SWAN 41.51 verification tests in `tests/test_obstacles_trans.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/coastal.md`, `docs/notes.md`, and `.agents/skills/swan-wave-model/` (`SKILL.md`, `references/request-schema.md`, `references/manual-swan.md`).
- **2026-12-09 (Antigravity — rotated/curvilinear nests & unstructured map plotting)**:
  - Verified against live SWAN 41.51AB: rotated regular nests work natively via `NGRID`/`NESTOUT`; warped curvilinear nests fail silently on `NGRID` (`Hs = 0` on warped boundary edges) and require perimeter `POINTS` + `SPECOUT` -> `BOUN NEST ... CLOSED`; top-level curvilinear grids reject `BOUN SIDE` and must use `BOUN SEGMENT XY`.
  - Extended `src/swangen/generator.py` (`CGRID CURVILINEAR [EXCEPTION]`, `READGRID COORDINATES [nhedvec]`, `INPGRID ... CURVILINEAR`, `_wrap_cmd` on long `BOUNDSPEC SEGMENT XY`) and `src/swanagent/providers.py` (`Grid` geometry helpers, `CurvilinearGrid`, `read_curvilinear_coords` with `idla` 1..6, `side_boundary_samples`; fixed `_GriddedBathy.field()` to use `coords_2d()`, `_cover_box` using `bbox()`, `ERA5BoundaryTPAR`, `ERA5SpectraBoundary`).
  - Removed the `angle == 0` nesting restriction in `src/swanagent/request.py` for Cartesian grids and added `type: curvilinear` domains/nests (`file`/`read`, inline `x`/`y`, 4 `corners`, `stretch`), rotated/curvilinear `_point_in`, `_inside`, `_too_coarse`, `resolve_paths`, `COMPGRID` map tables, and auto `NGRID`+`NESTOUT` vs `POINTS`+`SPECOUT` routing in `build_runs`.
  - Added `SwnInput.cgrid` / `readgrid` / `blocks` parsing in `src/swancheck/parsers.py`; implemented pure-NumPy `nest_consistency` (rotated regular bilinear + curvilinear quad-split barycentric interpolation + `parent_dir` check in `check_run`) in `src/swancheck/checks.py` and delegated `swanagent.pipeline.nest_consistency` to it.
  - Updated `src/swanagent/plots.py` to load and plot rotated `FRAME`, curvilinear `COMPGRID`, and unstructured triangular meshes (`fort.14`, Triangle `.node`/`.ele`, Easymesh `.n`/`.e`, `.mat`, or nodal tables via Delaunay fallback) with `tripcolor`/`tricontourf`, spatially binned direction arrows (`_arrow_samples`), rotated/polyline nest overlays, animation (`hs_animation.gif`), obstacles zoom, and 3D seabed plots (`plot_trisurf`).
  - Added synthetic + live SWAN tests in `tests/test_nonstat_nesting.py` and `tests/test_plots.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, `.agents/skills/swan-wave-model/references/request-schema.md`, and `SKILL.md`.
- **2026-12-09 (Claude — review of PRs 26, 27, 28)**:
  - All three branched from before PRs 20-25, so they failed CI on the old HOTSTART test
    (fixed on main) and conflicted with main and with each other. Merged in order 26, 27, 28
    on `review/prs-26-28`; conflicts were docs plus `request.py`, `generator.py` and
    `swancheck/parsers.py` (kept both sides: veg/mud/ice + TRANS1D/2D + curvilinear output,
    WW3 `notes` and `FileNotFoundError` handling, `SET NOR/NAUT` parsing).
  - Checked against the 41.51 manual: `VEGETATION [iveg] <height diamtr nstems drag>`, `MUD`,
    `SICE R19|D15|M18|R21B`, `ICE [aice] [hice]`, `SET .. [icewind]`, `OBSTACLE TRANS1D|TRANS2D`
    (msc+1 values; one row per direction). Named data without `=` (e.g. `MUD VISCM 0.05`) is
    accepted by SWAN 41.51: same dissipation as the positional form in a live run.
  - Known gap, not from these PRs: with a rotated domain the automatic side choice opens only
    sides facing within 90 deg of the mean direction, so a wave nearly parallel to a side loses
    directional spread energy (angle 30, dir 250: Hs 1.90 vs 2.00 unrotated). List `sides`
    explicitly for rotated grids until that is fixed.
