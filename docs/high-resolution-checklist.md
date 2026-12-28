# High-Resolution Wave Modelling Checklist (`swan-agent` / SWAN 41.51)

A practical pre-flight, setup, execution, and QA checklist for fine-scale nearshore, surf-zone,
and harbour/port wave modelling (~5–150 m cells, typically nested inside a ~1 km regional grid)
with `swan-agent` and SWAN 41.51.

See also: [README](../README.md) (request format), [knowledge base](kb/README.md) (workflow methods & quirks), [cheatsheet](cheatsheet.md) (workflows),
[coastal-structures](kb/coastal-structures.md) (breakwater/diffraction/setup validation),
[validation](kb/validation.md) (altimetry checks), [notes](notes.md) (project notes), and
[examples/pelabuhanratu_port.yaml](../examples/pelabuhanratu_port.yaml) (3-level ~7 m port template).

---

## 1. Purpose, Environment & Pre-Flight

- [ ] **Define purpose & acceptance criteria upfront:** state the intended use (hindcast, forecast, harbour agitation, extreme design waves, erosion, navigation) and define acceptable error thresholds *before* calibration—there is no single universal acceptable RMSE.
- [ ] **Verify SWAN 41.51 install:** run `python -m swanagent doctor` and confirm the 2-second test passes.
  - On Windows, if `swan.exe` exits with `0xC0000135`, run `python -m swanagent doctor --fix-dlls`.
- [ ] **Install needed extras:** `python -m pip install -e ".[plot,era5,tide,validate,extremes]"` (add `spectra` if using ERA5 2D spectra from Copernicus CDS).
- [ ] **Choose coordinate system & grid type:**
  - `coordinates: spherical` (lon/lat, unrotated) for real coastal sites using GMRT/GEBCO/ERA5/OSM.
  - Cartesian (metres) if you need **wave setup (`setup: true`)** (SWAN computes setup wrongly on spherical grids, so the builder refuses it there) or rotated grids.
  - If you need **unstructured/curvilinear meshes**, **custom bottom friction** (`collins`/`madsen`/`ripples`), **alternative `GEN3` formulations**, or **vegetation/mud/ice**, step up from `request` YAML to a `swangen` spec (`swanagent run`) or raw `.swn` (`swanagent swn`).
- [ ] **Plan compute & parallelism:**
  - OpenMP runs on all cores by default; use `--threads N` if sharing the machine.
  - Note: `SETUP` does **not** work with MPI. The manual says OpenMP is unsupported too; four cases gave identical results on 1 to 8 threads, so runs keep their threads with a note in the report (`docs/kb/coastal-structures.md`).
  - For multi-day fine nests or storm batches, use `swanagent batch` (resumable, keep PC awake) or optional GitHub Actions (`run/<name>` branch).
- [ ] **Dry-run the spec first:** run `python -m swanagent spec REQUEST.yaml -o tmp/` to inspect generated grids, spectral bins, time step, and `assumption:` lines before starting a long run.

---

## 2. Domain, Multi-Level Nesting & Spectral Resolution

- [ ] **Avoid lateral boundary shadow zones:**
  - Unforced lateral boundaries create an energy-deficient shadow wedge spreading inward at **~30°–45°** from the mean wave direction for wind sea (narrower for swell).
  - Place lateral edges well outside the area of interest, or nest inside a larger coarse grid.
- [ ] **Keep nesting ratios between ~3× and 10× per level:**
  - Example 3-level hierarchy: bay (~1 km) → harbour (~150 m) → port (~7 m).
  - Every nest must lie strictly inside **wet, well-resolved** cells of its parent grid and be unrotated.
  - Do not place a nest boundary right across a steep shoal, breaking zone, or breakwater tip.
- [ ] **Check wavelength resolution (`L/10` to `L/5`) for diffraction / harbour grids:**
  - Near breakwater tips, harbour entrances, and sharp shoals, target cell size `dx <= L/5` (ideally `L/10`) for the peak period `Tp` and local depth `d`.
  - Check `report.txt` for any coarse-cell warnings when `diffraction: true` is active.
- [ ] **Verify spectral grid resolution (`flow`, `fhigh`, `msc`, `mdc`):**
  - Lowest frequency: `flow < 0.7 * f_peak_min` (typically `0.03–0.04 Hz` for ocean swell).
  - Highest frequency: `fhigh >= 2.5–3 * f_peak_max`. The request builder uses 1.0 Hz, and 2.0 Hz on grids with cells <= 20 m (harbour basins with local wind sea). If `swancheck` reports `resolution:<spc>` (over 25% of a point's energy above `fhigh`), raise it further.
  - Frequency spacing: logarithmic with `df / f ~ 0.1` (`msc = ceil(ln(fhigh/flow) / ln(1.1))`, required by DIA quadruplets).
  - Directional bins (`mdc`): `10°–15°` (`mdc = 24–36`) for broad wind sea; refine to `2°–5°` (`mdc = 72–180`) for narrow swell or steep-slope refraction. Refine spatial and directional grids **together** over steep bathymetry to avoid numerical focusing.
- [ ] **Check SWAN naming limits:**
  - Request and nest `name` ≤ 16 chars; never use bare `OFF` (YAML parses it as `false`).
  - SWAN location names (`POINTS`, `CURVE`, `NGRID`) ≤ 8 chars; filenames ≤ 36 chars.

---

## 3. High-Resolution Bathymetry & Shoreline

Global grids (GMRT ~61 m, GEBCO 15 arc-sec ≈ 450 m) miss dredged basins, entrance channels, and moles, and their coastlines are often 100–200 m off at harbour scale. **Interpolating a coarse global grid onto a finer mesh does not create new seabed information**—prioritize recent local multibeam/single-beam hydrographic surveys wherever available.

- [ ] **Record bathymetry provenance & metadata:**
  - Document survey date, horizontal CRS, vertical datum, spatial resolution, sign convention (SWAN depth is positive down; ESRI ASCII elevation is positive up), and—if using GEBCO—check its source-type (TID) layer to see which cells are actual soundings vs interpolated.
- [ ] **Align or over-sample bathymetry on fine nests:**
  - Set `bathymetry.resample` finer than or equal to the computational cell size (e.g., `resample: 0.00003` deg ≈ 3 m for a ~7 m nest) so bilinear interpolation does not clip shoal crests or smear narrow channels.
- [ ] **Inspect raw bathymetry for artifacts before trusting depths:**
  - Look for single-cell dry/shallow spikes in GMRT/GEBCO against satellite imagery and remove them first with `mode: fill` in `bathymetry.edits`.
- [ ] **Apply `bathymetry.edits` in logical order** (each with a `note:` documenting source & date):
  1. `mode: fill` — remove bad spikes/nodata cells in open water.
  2. `land:` — enforce accurate shoreline and moles from `python -m swanagent.fetch osm-land` (cross-checked on satellite imagery), with sensible `min_depth` and nearshore `slope`.
  3. `depth:` — set surveyed/design depths inside dredged basins.
  4. `mode: min` — carve entrance channels to at least their maintained depth.
  5. **Breakwater footprints:** if a breakwater is modelled with an `obstacles:` line, make its underlying bathymetry cells **wet** (e.g., matching adjacent basin/toe depth) so dry land cells do not mask or double-block transmission.
- [ ] **Verify vertical datum consistency:**
  - Confirm bathymetry datum (MSL vs Chart Datum / LWS) matches `water_level` datum (NOAA STOFS is ~MSL) and breakwater `crest` datum.
  - Note whether basin depths are design/registry figures or recent hydrographic soundings (siltation can reduce actual depths substantially).
- [ ] **MPI / raw `.swn` exception masking:**
  - If running via `swangen` or raw `.swn` with MPI, set `INPGRID BOTTOM EXCEPTION` to exclude dry land and isolated 1-cell-wide wet channels for balanced domain decomposition.

---

## 4. Boundary Forcing, Wind, Water Level & Currents

- [ ] **Wave boundary conditions (`waves:`):**
  - Decide between parametric forcing (`era5` TPAR / `series`) and **2D spectra** (`era5_spectra`) when simultaneous swell + local wind sea matter.
  - If using `era5_spectra`, remember Copernicus CDS allows **only one queued `era5-complete` request per account** and queues for hours—run `python -m swanagent.fetch era5-spectra` in the background (resumable).
  - Verify `sides:` covers all open boundaries facing incoming wave energy.
  - Verify directions use **nautical, coming-from** (degrees CW from North). (`swanagent` automatically flips ERA5 2D spectra by 180° from going-to.)
- [ ] **Time coverage of all forcing files:**
  - Ensure wind, wave, water-level, and current series/grids cover the entire `[time.start, time.end]` window. (SWAN sets forcing to 0 before `t_start` and holds the last record constant after `t_end`.)
- [ ] **Water level & tide (`water_level:`):**
  - Include tide/surge whenever output points sit in **< 5 m depth** (tide can change Hs by ~10% in 2–5 m and 30–50% in 0–2 m; typically < 1% in > 6 m).
  - Prefer NOAA STOFS `htp` (astronomical tide) over `cwl` unless you have verified there is no steady sea-level anomaly offset at your site; add `offset:` for storm surge, SLR, or datum conversion (`SET LEVEL` adds on top of `INPGRID WLEVEL`).
  - For dates before 2023 (outside STOFS coverage), supply external tide data via `series` CSV or netCDF `grid`.
- [ ] **Ambient currents (`currents:`):**
  - Include currents near tidal inlets, river mouths, or strong coastal jets (`{u, v}`, `{speed, dir}`, `series`, or 2D/3D netCDF `grid`).
  - Double-check convention: `currents.dir` is **oceanographic going-towards** (opposite to waves and wind).
- [ ] **Wind forcing & local verification (`wind:`):**
  - Check ERA5 winds (`U10`/`V10`) against local weather stations or buoys where available—in sheltered bays, fjords, or complex coastal terrain, 0.25° ERA5 winds can miss orographic sheltering/funneling and require a higher-resolution atmospheric product.
  - `swanagent` automatically disables `QUAD` when wind is zero (SWAN 41.51 stops if quadruplets run with zero wind). Verify in `report.txt` if customizing `physics`.

---

## 5. Coastal Structures, Diffraction, Setup & Physics

- [ ] **Physics preset & SWAN 41.51 defaults:**
  - Use `physics: coastal` for nearshore/harbour domains (enables depth-induced breaking, bottom friction, and triads).
  - Remember SWAN 41.51 defaults: plain `GEN3` is **Westhuysen** and `TRIAD` is **DCTA** (41.41 used Komen, the Zijlema fit drag and LTA; the change came in 41.45).
- [ ] **Breakwaters & obstacles (`obstacles:`):**
  - Trace crest lines from as-built drawings, high-res imagery, or OSM/Overture Maps.
  - Mark any unverified geometry or crest height with `estimated: true` and a `note:`.
  - Pick an appropriate transmission formulation: fixed `0..1`, `goda` (with `crest`), or `dangremond` (with `crest`, `slope`, `width`), plus physically realistic `reflection` (e.g., `0.30–0.45` for rubble-mound/armour slopes; `diffuse: true` where appropriate).
  - Verify obstacle corners are not sitting on computational grid lines (`swanagent` automatically nudges corners a quarter-cell off grid lines; on a grid line a `transmission: 0.2` let through only 0.04).
  - Plan a **crest-height sensitivity test** (e.g., ±1 m) whenever crest elevation is estimated.
- [ ] **Diffraction (`diffraction: true`):**
  - Enable on the fine harbour/port nest (not needed on 1 km regional grids).
  - Confirm smoothing and under-relaxation are active (`swanagent` adds `DIFFRAC 1 0.2 n 1` and stationary `NUM STOPC STAT 50 0.01` automatically to prevent non-convergence and edge spikes).
  - Respect phase-averaged limits: SWAN's phase-decoupled diffraction is **indicative** inside narrow harbour mouths and does **not** resolve harbour resonance or standing-wave patterns in front of reflective walls.
- [ ] **Wave setup (`setup: true`):**
  - Use only on **open coasts** (not closed basins such as lakes; the manual also warns against estuaries in the `SETUP` command), on **Cartesian** grids, on regular or curvilinear grids (not unstructured), with **serial or OpenMP** SWAN.

---

## 6. Numerics, Time Stepping & Performance

- [ ] **Check Courant number (`CFL = c_g * dt / dx`) in non-stationary runs:**
  - Above `CFL ~ 10` (SWAN uses the group speed of the lowest computed frequency), SWAN refuses its default higher-order S&L scheme, so `swanagent` automatically switches to first-order `PROP BSBT` (logged as an `assumption:`).
  - If you want to preserve higher-order accuracy on a fine time-varying nest, shorten `time.step` to keep `CFL <= 10`.
- [ ] **Spin-up & restarts:**
  - Keep `time.spinup: true` for non-stationary runs, and discard the initial ~12 h when validating against observations.
  - For long chunked runs, use `HOTFILE` / `INITIAL HOTSTART` via a `swangen` spec.
- [ ] **Stationary convergence settings:**
  - If a stationary run or stationary spin-up stalls below `99.5%` convergence, increase `numerics: {stat: {mxitst: 50}}` or inspect steep bathymetry/diffraction smoothing.
- [ ] **Control output size & iteration speed:**
  - During iterative tuning, pass `--no-animation --no-3d` to skip slow plots, and set `map: false` on coarse parent grids if only nested maps are needed.
  - On fine time-varying runs, keep `map_output` coarser than `output` (e.g., `3–6 hr` vs `1 hr`).

---

## 7. Automated Checks & Visual QA

After the run finishes, inspect both `report.txt` / `outcome.json` and `figures/` for **every** grid level:

- [ ] **Overall verdict:** `PASS` (or every `WARN` explicitly investigated and justified).
- [ ] **SWAN print log:** `prt_errors` = 0; no `prt_warnings` about exhausted boundary files, out-of-window forcing, or missing inputs.
- [ ] **Convergence (`accuracy`):** `>= 99.5%` of wet points converged on every stationary run and stationary spin-up. (Confirm a poor parent spin-up did not skip a child nest.)
- [ ] **Nest consistency (`nest_boundary`):** median Hs difference along every nest outer ring is `<= 10%` (ideally `< 2–5%`).
- [ ] **Obstacle effectiveness (`obstacle:<name>`):** every breakwater shows a physical Hs drop across it (no `WARN` indicating the line missed wet grid lines or sat in dry cells).
- [ ] **Output points & transects:** no unexpected `NaN` / dry points; reported `DEPTH` at each point matches surveyed/expected depth.
- [ ] **Visual inspection (`figures/`):**
  - `hs_map_peak.png` & `hs_map_nested.png`: seamless Hs and direction transition across nest edges; no boundary-edge spikes or spurious dry islands.
  - `obstacles_zoom.png`: breakwater lines align with shoreline/entrance geometry and wet cells; lee shadow and reflection zones look physical.
  - `transect_<name>.png`: shoaling and depth-limited breaking align cleanly with the seabed profile.
  - `spectra_polar.png`, `spectra_1d.png`, `spectrogram.png`: spectral energy is not clipped at `flow` or `fhigh`; swell and wind-sea components are resolved.
  - `setup_map.png` (if enabled): realistic setdown near the breaker line and setup toward the shoreline.

---

## 8. Calibration, Validation, Sensitivity & Reporting

Remember: **high grid resolution alone does not guarantee an accurate model.**

- [ ] **Calibrate with discipline:**
  - Check wind forcing, offshore wave boundaries, and bathymetry *before* tuning physical coefficients (whitecapping, breaking, bottom friction).
  - Test physically defensible settings (e.g., sediment-appropriate friction via `swangen` spec) rather than tuning many parameters to fit a single storm.
  - Keep a strict split between **calibration** and **independent validation** periods, storms, or stations.
- [ ] **Run a grid-convergence check:**
  - Compare coarse vs fine grid outputs on a representative baseline/storm; retain the finer mesh only if it materially improves results for the intended engineering use.
- [ ] **Offshore satellite validation:** run `swanagent validate RUNDIR --era5 auto` across at least **1 month** of time-varying runs (a single week often has only 1–3 passes; defaults: QC flag 1, `>= 15 km` from coast, 12 h spin-up). Check bias, RMSE, scatter index, correlation, and whether SWAN improves on ERA5.
- [ ] **Nearshore / buoy validation (when observations exist):**
  - Record instrument type, location, water depth, record dates, and QC method.
  - Evaluate **Hs, wave period (`Tp`/`Tm01`), and mean direction** (not Hs alone), plus **peak storm timing and magnitude** and spectral shape where buoy spectra exist.
  - Stratify results across normal vs storm conditions, seasons, and exposed vs sheltered sites.
- [ ] **Coastal physics sanity check (if modifying coastal setup/code):** run `python scripts/validate_coastal.py -o runs/coastal` to confirm transmission, reflection, diffraction, and setup pass against analytical benchmarks.
- [ ] **Key A/B sensitivity runs (where relevant):**
  - Tide vs no-tide: `python scripts/compare_tide.py RUN_NOTIDE RUN_TIDE -o out/`
  - With vs without breakwaters (and crest-height sensitivity): `python scripts/compare_obstacles.py RUN_NOOBST/<grid> RUN_OBST/<grid> -o out/`
  - Parametric vs ERA5 2D spectra: `python scripts/compare_spectra.py --era5 ... --spectra ... --bbox ... --param-run ... --spectra-run ... -o out/`
- [ ] **Document assumptions, provenance & caveats in the final deliverable:**
  - Archive source-data versions, scripts, SWAN version, and datum transformations for reproducibility.
  - Include all `assumption:` lines from `report.txt`.
  - List every `bathymetry.edits` override and every `estimated: true` obstacle parameter.
  - Explicitly state vertical datum assumptions, bathymetry age/siltation caveats, lack of local nearshore wave buoys (if only offshore altimetry was available), and SWAN phase-averaged limits inside harbours (consider a phase-resolving or coupled hydrodynamic model if harbour resonance, wave-by-wave impact, or inundation is critical).

---

## References

- **Bellotti, G., Franco, L., & Cecioni, C. (2021).** *Regional Downscaling of Copernicus ERA5 Wave Data for Coastal Engineering Activities and Operational Coastal Services.* Water, 13(6), 859. https://www.mdpi.com/2073-4441/13/6/859
- **Alday, M., Accensi, M., Ardhuin, F., & Dodet, G. (2022).** *Accuracy of numerical wave model results: application to the Atlantic coasts of Europe.* Ocean Science, 18, 1665–1689 (WAVEWATCH III study; forcing, spectral resolution, currents, and friction lessons apply equally to SWAN). https://os.copernicus.org/articles/18/1665/2022/
- **Christakos, K., Varlas, G., Cheliotis, I., Spyrou, C., Aarnes, O. J., & Furevik, B. R. (2020).** *The importance of wind forcing in fjord wave modelling.* Ocean Dynamics, 70, 57–75. https://link.springer.com/article/10.1007/s10236-019-01323-w
- **Du, J., Bolaños, R., Larsén, X. G., & Kelly, M. (2019).** *Wave boundary layer model in SWAN revisited.* Ocean Science, 15, 361–377. https://os.copernicus.org/articles/15/361/2019/
- **GEBCO Gridded Bathymetry Data** (15 arc-second grid, TID source-type layer, and coastal datum notes): https://www.gebco.net/data-products/gridded-bathymetry-data
