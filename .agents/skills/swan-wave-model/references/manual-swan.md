# SWAN 41.51 Manual Rules, `swangen` Specs & Raw `.swn` Playbook

Concise operational reference distilled from the SWAN 41.51 User Manual (`swanuse.pdf`), Implementation Manual (`swanimp.pdf`), and `src/swangen/generator.py`. Section numbers are those of the 41.51 user manual, the same text as the official online docs (https://delftwaves.github.io/swan-docs/ links to https://swanmodel.sourceforge.io/online_doc/). Checked against the manuals and the 41.51 source on 2026-12-12. Use this when tuning grids/physics, stepping up from a site request to a full `swangen` spec, or dropping down to raw `.swn`.

---

## 1. SWAN 41.51 Modeling Rules of Thumb (`swanuse.pdf` Ch. 2–3)

- **Lateral boundary shadow zone (§2.6.3, Fig. 2.1)**:
  - Leaving lateral open boundaries unforced creates an energy-deficient shadow wedge spreading inward from the up-wave corners at **~30°–45°** from the mean wave direction for **wind sea** (broad directional spread), and **narrower** for **swell**.
  - Place lateral boundaries well outside the area of interest, or nest inside a larger coarse grid.
- **Spectral resolution (§2.6.3, §4.5.1 `CGRID`)**:
  - Lowest frequency: somewhat below `0.7 * f_peak_min` (typically `0.03–0.04 Hz` for ocean swell).
  - Highest frequency: `fhigh >= 2.5–3 * f_peak_max`, usually `<= 1.0 Hz` (for exact nonlinear interactions `XNL` the manual asks for `6 * f_peak_max`).
  - Frequency spacing: logarithmic with `df / f ~ 0.1` (`msc = round(ln(fhigh/flow) / ln(1.1))`, as `request._spectrum` does), which the DIA quadruplet approximation assumes; SWAN warns when df/f deviates more than 5% from 10%.
  - Directional resolution (`mdc`): **10°–15°** (`mdc = 24–36` for `CIRCLE`) for **wind sea**; **2°–5°** (`mdc = 72–180`, or `SECTOR` if there is no reflection) for **narrow swell**.
- **Spatial/spectral balance & bathymetry alignment (§2.6.2)**:
  - Over steep slopes, strong refraction can cause numerical focusing or instability if spatial and directional grids are mismatched—refine spatial resolution and `mdc` together.
  - Align `INPGRID` and `CGRID` (or make `INPGRID` finer than `CGRID`) over shallow ridges, shoals, and bars so bilinear interpolation does not clip or smear crest depths.
- **Diffraction & 2D wave-setup caveats (§2.3, §4.5.4 `DIFFRACTION`, `SETUP`)**:
  - `DIFFRACTION` uses a **phase-decoupled** approximation: the manual finds results reasonable behind breakwaters with a down-wave beach, with `L/10`–`L/5` resolution near the tip, but it does **not** properly handle diffraction in harbours or in front of reflecting obstacles. Smoothing (`smpar`, `smnum`) is not available on unstructured meshes.
  - 2D `SETUP` is for **open coasts only** (not closed basins such as lakes; the `SETUP` command text also names estuaries), cannot be used on unstructured meshes, and needs **Cartesian** grids (on spherical grids SWAN flags an error and does not start, and the request builder refuses it). The manual says it is not supported in parallel runs (MPI or OpenMP); the 41.51 source only refuses it under MPI and four cases gave results identical to one thread on 2 to 8 threads (`docs/kb/coastal-structures.md`).
- **Out-of-grid & out-of-window fallbacks (§2.6.2)**:
  - Outside an `INPGRID` footprint: bottom, water level, friction, vegetation, mud and ice take the value at the nearest input-grid edge (nearest corner in the corner quadrants); `WIND` and `CURRENT` are **0 m/s**.
  - Outside a `NONSTAT` input time window: before the earliest input begin time forcing is **0**; after each input's end time its last record is **held constant**.
- **`INPGRID BOTTOM EXCEPTION` filtering (§2.6.3)**:
  - Masking dry/land cells with `EXCEPTION <val>` excludes those cells from computation and switches on a filter that removes **one-cell-wide wet features** (results there would be unrealistic); for **MPI** runs the manual asks for it to get good load balancing.
- **File & syntax limits (§4.3)**:
  - **180-character** max line length (use `&` for continuation; `$` for comments).
  - **36-character** max filename length (`'fname'`); **8-character** max location set name (`POINTS`, `CURVE`, `FRAME`, `NGRID`).
  - The default `swaninit` sets the **highest file reference number** to `99999` (`swanimp.pdf` §4), so many open forcing/output files are not normally a problem.
  - **ISO date-time format**: `YYYYMMDD.HHMMSS` (e.g. `20240308.000000`).

---

## 2. Full `swangen` Spec Capabilities

Run a full `swangen` YAML spec directly through `swanagent`, or invoke the standalone CLI tools:

```bash
# Generate + run + check via swanagent
python -m swanagent run SPEC.yaml -o RUNDIR --inputs DIR

# Standalone .swn generator (optional --check against a reference .swn)
python -m swangen SPEC.yaml -o out.swn [--check reference.swn]

# Standalone SWAN test-bench / reference checker
python -m swancheck check RUN_DIR --case NAME [--ref REF_DIR]
```

Features supported by `swangen` beyond the simplified site `request` YAML:

| Spec Section | Keys & SWAN 41.51 Capabilities |
|---|---|
| `mode` | `dim: 1` or `2` (`ONEDIMENSIONAL` / `TWODIMENSIONAL`), `nonstationary: true\|false`. |
| `set` | `level`, `nor`, `depmin`, `maxmes`, `maxerr`, `grav`, `rho`, `cdcap`, `inrhog`, `hsrerr`, `convention: nautical\|cartesian`, `icewind: 0\|1`. |
| `grid` | `type: regular \| curvilinear \| unstructured`. Curvilinear uses `read: {file, fac, idla, nhedf, format}` (`READGRID COORDINATES`). Unstructured uses `read: {format: adcirc\|triangle\|easymesh, file}` (`READGRID UNSTRUCTURED`). `spectrum` supports `circle` or `sector: [d1, d2]`, `mdc`, `flow`, `fhigh`, `msc`. |
| `inputs` | Quantities: `bottom`, `wlevel`, `current`, `vx`, `vy`, `wind`, `wx`, `wy`, `friction`, `nplants`, `mudlayer`, `aice`, `hice`. Each takes `grid` (`regular` or `unstructured`, optional `exception`), optional `nonstat: {start, step, unit, end}`, and `read` (`file`, `fac`, `idla`, `nhedf`, `nhedt`, `nhedvec`, `format`). Top-level `wind: {speed, dir}` and `ice: {aice, hice}` also live in block `(c)`. |
| `boundary` | `nest: {file, closed}` (`BOUNDNEST1`), `shape: {spectrum: jonswap\|pm\|gauss\|bin\|tma, gamma, sigfr, d, period, dspr}`, `conditions` (`side` compass or unstructured integer ID, or `segment: [[x, y], ...]`, with `constant` or `variable` `par`/`file`), and `initial` (`INITIAL` including `HOTSTART` restarts). |
| `physics` | `gen: {generation: 1\|2\|3, formulation: komen\|janssen\|westhuysen\|st6, drag: wu\|fit}`; `breaking: {alpha, gamma}`; `friction: {type: jonswap\|collins\|madsen\|ripples, cfjon\|cfw\|kn}`; `triad: true` (bare `TRIAD` in a spec) or `triad: {method: lta\|dcta}`; `vegetation: {iveg: 1\|2, height, diamtr, nstems, drag}` (or `layers`); `mud: {layer, rhom, viscm, rhow, viscw}` (or `true` with `mudlayer` grid); `sice: {method: r19\|d15\|m18\|r21b, coeffs\|c0..c6\|chf\|npf}`; `scattering: {iqcm, rfac, alpha, qmax}` (`SCAT`); `obstacles` with `transmission` (`0..1`, `trans`, `trans1d`, `trans2d`, `goda`, `dangremond`), `reflection` (`coef`, `diffuse`), and `freeboard: {hgt, gammat, gammar, quay: true\|false}`; `setup: {supcor}`; `diffraction: {idiffr, smpar, smnum, cgmod}`; `switch_off` (`windgrowth`, `quadrupl`, `wcapping`, `breaking`, `refrac`, `fshift`, `bndchk`). |
| `numerics` | `prop: bsbt`, `stopc: {dabs, drel, curvat, npnts}`, legacy `accur: {drel, dhoval, dtoval, npnts}`, `stat: {mxitst, alfa}`, `nonstat: {mxitns}`. |
| `outputs` | Locations: `curve`, `points`, `frame`, `ngrid`, `predefined` (`BOTTGRID`/`COMPGRID`). Requests: `table`, `block` (with optional `idla`), `nestout`, `specout` (`1d`/`2d`, `relative`). |
| `compute` / `test` | `nonstationary`, `stationary_start`, `start`, `step`, `unit`, `end`, `hotfile: 'fname'` (`HOTFILE` after `COMPUTE`); `test: {itest, itrace}`. |

---

## 3. Raw `.swn` Playbook

When a model needs SWAN 41.51 commands not exposed by `swangen`, write or edit a `.swn` file and run it via:

```bash
python -m swanagent swn FILE.swn -o RUNDIR --inputs DIR
```

### Required Command Block Order (`swanuse.pdf` §4.2)
1. **Start-up**: `PROJECT`, `SET`, `MODE`, `COORDINATES`
2. **Computational grid**: `CGRID`, (`READGRID`)
3. **Input grids & forcing**: `INPGRID`, `READINP`, `WIND`
4. **Boundary & initial conditions**: `BOUND SHAPE`, `BOUNDSPEC` / `BOUNDNEST1|2|3`, `INITIAL`
5. **Physics**: `GEN1|2|3`, `WCAPPING`, `QUADRUPL`, `BREAKING`, `FRICTION`, `TRIAD`, `VEGETATION`, `MUD`, `SICE`, `TURBULENCE`, `BRAGG`, `SCAT`, `OBSTACLE`, `SETUP`, `DIFFRACTION`, `SURFBEAT`, `SSWELL`, `NEGATINP`, `LIMITER`, `OFF`
6. **Numerics** (anywhere before `COMPUTE`): `PROP`, `NUMERIC`
7. **Output locations & requests**: `FRAME`, `GROUP`, `CURVE`, `RAY`, `ISOLINE`, `POINTS`, `NGRID`, `QUANTITY`, `OUTPUT OPTIONS`, `BLOCK`, `TABLE`, `SPECOUT`, `NESTOUT`
8. **Diagnostics** (optional, before `COMPUTE`): `TEST`
9. **Lock-up**: `COMPUTE`, (`HOTFILE`), `STOP`

### When to Drop Down to Raw `.swn`
- **External spectral nesting**: `BOUNDNEST2` (WAM), `BOUNDNEST3` (WAVEWATCH III).
- **Specialized dissipation & sources**:
  - `TURBULENCE`, `BRAGG`, `SURFBEAT` (infragravity / IEM), `SSWELL` (swell dissipation), `NEGATINP` (opposing wind).
- **Source-term & limiter tuning**: explicit `WCAPPING`, `QUADRUPL` (including exact nonlinear `XNL`), and `LIMITER`.
- **Advanced obstacles**: `OBSTACLE FIG`.
- **Propagation options beyond `BSBT`**: `PROP GSE [waveage]` (garden-sprinkler alleviation, S&L or unstructured only). SORDUP (stationary) and S&L (nonstationary) are SWAN's defaults on structured grids and have no `PROP` keyword of their own; unstructured meshes always use a lowest-order upwind scheme.
- **Additional output sets & formats**: `GROUP`, `RAY`, `ISOLINE`; `QUANTITY` (custom exception values, units, frequency-band `FMIN`/`FMAX`); `OUTPUT OPTIONS`; `BLOCK` directly to **netCDF (`.nc`)**, **VTK (`.vtk`)**, or **Matlab (`.mat`)** (`.nc` requires a NetCDF-enabled SWAN build).

---

## 4. Implementation Manual Notes (`swanimp.pdf`)

- **MPI parallel execution**:
  - Run with `swanrun -input CASE -mpi N` (or `mpirun -np N swan.exe`), providing a `machinefile` for multi-node runs.
  - Always use `INPGRID BOTTOM EXCEPTION` so dry land cells are excluded from MPI load balancing.
  - `SETUP` does not work under MPI (the manual says OpenMP is unsupported too; see the SETUP note in section 1).
- **Unstructured meshes & Metis**:
  - MPI runs on unstructured grids (`ADCIRC`/`TRIANGLE`/`EASYMESH`) require **Metis** mesh partitioning (`adcprep` / Metis library).
- **`hcat.exe` (MPI hotfile concatenation, built from `swanhcat.ftn` with `hcat.nml`)**:
  - An MPI run writes one hotfile per process (`HOTFILE` itself has no MULTIPLE option; it only takes `FREE`/`UNFORMATTED`). Restart with `INITIAL HOTSTART MULTIPLE` on the same number of processes, or merge the files with `hcat.exe` and restart with `INITIAL HOTSTART SINGLE` on any number (structured grids only).
- **CMake build options**:
  - Build SWAN 41.51 with CMake (`cmake .. -G Ninja`, then `cmake --build .`) and switch options on with `-DNETCDF=ON` (netCDF output), `-DMPI=ON`, `-DOPENMP=ON`, `-DMETIS=ON` (unstructured MPI); all are OFF by default. A netCDF library in a custom folder is found through the environment variable `NetCDF_ROOT`. The `swan4151.tar.gz` used in this project is the Makefile release (`scripts/build_swan.sh`), not CMake.
- **`swaninit`**:
  - Created automatically in the working directory if missing. Controls default `INPUT`/`PRINT` filenames, comment symbol (`$`), date format (`IOPT = 1` -> `YYYYMMDD.HHMMSS`), and the **highest file reference number** (`99999` in the shipped file).
