# SWAN agent cheatsheet

Everything the SWAN agent can do today, one workflow per section. For each one you get:
something you can say to Claude, the command Claude runs for you, what it needs, what you
get back, and where it runs.

You don't have to type the commands. With the skills from `.agents/skills/` loaded
(`swan-wave-model`, `swan-design-waves`, `swan-validate`, `swan-site-report`, `swan-wave-energy`, `swan-coastal-impact`; Claude or Antigravity, see the
README), asking in plain words is enough: the assistant writes the request file, runs it,
checks it and shows you the numbers and figures. The commands are here so you can see what happens and repeat a run.

State of the repository: December 2026, after PR 15, the local-first change and PR 22 (tide
and surge in the design storms).

## Where runs happen

Everything runs on **your own computer** (Windows, Linux or macOS): SWAN with OpenMP on all
cores, the data downloads, the figures and long jobs. Whoever uses the agent runs it on their
own machine; nothing needs a cloud account.

- Short runs (up to a few minutes) run straight away and Claude shows the result.
- Long runs and many runs go through `swanagent batch` in the background: Claude starts it,
  you can close the chat, and the same command resumes after a stop or a reboot (section 11).
  The computer has to stay awake.
- **Optional:** GitHub Actions can run the same `runs/` folder on GitHub's machines (push a
  `run/<name>` branch, section 11) when your computer cannot stay on. Only when you ask.

Rough run times on a 12-thread desktop: a test beach a few seconds; the 12-hour synthetic
storm with a nest about a minute; the breakwater harbour (stationary, 3 grids) 2 to 5 min;
a design storm on the 7 m port grid about 2.5 min; a week at Pelabuhan Ratu with a nested
harbour grid 15 to 60 min.

## Every run gives you

A run folder with `report.txt` (status PASS / WARN / FAIL, Hs, periods, direction at each
point, every assumption the builder made), `outcome.json` (the same, machine readable), the
SWAN command file and tables, one tidy results file (`results.parquet` or `results.csv`, with
`results_meta.json`; load with `swanagent.results.load(RUNDIR)`), and a `figures/` folder. Nested
grids get their own sub-folders. Add `zones: [{name, polygon}]` to a grid to get the mean, 90th
percentile and max Hs inside each basin or area in the report too.

---

## 1. Quick wave run (one moment, simple site)

- **Ask:** "Waves on a beach that slopes from 20 m to dry land over 4 km, 2 m swell, 10 s,
  from 250 degrees, 12 m/s wind. What's Hs near the shore?"
- **Command:** `swanagent request examples/sloping_beach.yaml -o runs/beach`
- **Needs:** a domain in metres, a depth (constant, a slope or a file), waves (Hs, Tp,
  direction, spread), optional wind, output points or transects.
  Nothing to download.
- **Gives:** `report.txt`, Hs map with direction arrows, spectra at the points, a transect
  plot of Hs along the line with the depth profile, a 3D view.
- **Runs:** anywhere; seconds.

Tip: to see what Claude would set up without running it, ask "show me the setup first".
That is `swanagent spec REQUEST.yaml -o tmp/`, which prints the spec and every assumption.

## 2. Real site on a lon/lat grid

- **Ask:** "Model Pelabuhan Ratu bay, 105.8 to 106.9 E, 7.7 to 6.8 S, about 1 km cells, with
  points at the port and offshore."
- **Commands:**
  `python -m swanagent.fetch gmrt --bbox 105.8 -7.7 106.9 -6.8 -o data/gmrt.asc`, then
  `swanagent request my_site.yaml -o runs/site`
- **Needs:** `coordinates: spherical`, a box in degrees, `resolution` (degrees) or
  `resolution_m` (metres), a depth grid (`bathymetry: {esri: file.asc}` from GMRT or
  `bathymetry: {gebco: gebco.nc}` from a GEBCO NetCDF, optionally with `tid: tid.nc` for a
  source-type summary), points as lon/lat.
- **Gives:** the same as a quick run, drawn on a lon/lat map with the coastline.
- **Runs:** your computer; the GMRT download takes seconds.

## 3. Storm or period of time (time-varying run)

- **Ask:** "Run 8 to 14 March 2024 at Pelabuhan Ratu with ERA5 wind and waves. When was the
  biggest wave at the port?"
- **Commands:**
  `python -m swanagent.fetch era5 --bbox 105.8 -7.7 106.9 -6.8 --start 2024-03-08 --end 2024-03-14 -o data/era5.nc`, then
  `swanagent request examples/pelabuhanratu_nested.yaml -o runs/week`
- **Needs:** a `time` block (start, end, step, output), wind and waves that change in time:
  an inline list, a CSV (`time,speed,dir` / `time,hs,tp,dir`) or an ERA5 file
  (`pip install ".[era5]"`, no key needed).
- **Gives:** time series at each point (Hs, peak period, direction), the highest Hs of the
  run at each point and when it happened, a map of the highest Hs anywhere, an Hs
  animation (GIF), a spectrogram showing swell arrivals and wind-sea growth.
- **Runs:** your computer; a week or more goes in the background (section 11).

## 4. Fine grid inside a coarse one (nesting)

- **Ask:** "Keep the bay at 1 km but give me 150 m detail around the harbour."
- **Command:** same `swanagent request ...`, the request has a `nests:` list. Example:
  `swanagent request examples/storm_nested.yaml -o runs/storm` (about 2 min).
- **Needs:** for each nest a name and a smaller domain inside the main one, cells 3 to 10
  times finer. Cartesian grids/nests may set `angle`, and `type: curvilinear` accepts external
  SWAN `.grd` (`file`/`read`), inline `x`/`y`, 4 `corners`, or graded `stretch` (`NGRID`+`NESTOUT`
  when rectangular on a regular parent; `POINTS`+`SPECOUT` for warped/curvilinear bounds).
  Nests can hold nests (bay, harbour, port).
- **Gives:** one section per grid in the report, a `nest_boundary` check (WARN when the nest
  edge differs more than 10% from the coarse run), `hs_map_nested.png` with the fine grid
  drawn over the coarse one.
- **Runs:** your computer; long nested runs in the background (section 11).

## 5. Tide and water level

- **Ask:** "Add the tide to the March 2024 week and show me where it changes Hs."
- **Commands:** `swanagent request examples/pelabuhanratu_tide.yaml -o runs/tide`, the same
  request without `water_level` to `runs/notide`, then
  `python scripts/compare_tide.py runs/notide runs/tide -o runs/tide_compare`
- **Needs:** one of
  - a constant: `water_level: 0.3` (metres above datum, e.g. high tide);
  - a series: list or CSV with `time,level`;
  - a netCDF grid that changes in time and space;
  - NOAA STOFS-2D-Global, downloaded automatically: `water_level: {stofs: htp, file: data/stofs.nc}`
    (`htp` = tide only, `cwl` = tide + surge, `swl` = surge only). From 2023 on only, no key,
    `pip install ".[tide]"`.
- **Gives:** a WATLEV column in every table; from the compare script a table of Hs change
  per point at high and low water, time series and maps of the change.
- **What we found:** tide changes Hs by under 1% in 6 to 23 m of water, about 10% in 2 to
  5 m, 30 to 50% in 0 to 2 m.
- **Runs:** your computer; a week with tide in the background.

### Ambient currents

Add `currents:` to any request for wave-current interaction: constant `{u, v}` (east/north m/s)
or `{speed, dir}` (going-towards, deg CW from N), a `series` (inline or CSV with `time,u,v` or
`time,speed,dir`), or a 2D/3D netCDF `grid` (`u_var`, `v_var`). Tables get `VEL` and nests
inherit the current field.

### Vegetation, mud and sea ice

Add `vegetation:`, `mud:`, or `ice:` to any request (top-level or per nest; nests inherit
top-level settings unless overridden or set to `false`):
- `vegetation:` `{height, diameter, nstems, drag}` (optional `layers` or `method: suzuki|jacobsen`),
  plus optional spatial `zones` (`box`/`polygon`), 2D/3D netCDF `grid`, or SWAN `file` (`INPGRID NPLANTS`).
  Tables gain `DISVEG` (`+ NPLANTS` when gridded).
- `mud:` `{layer, rhom, viscm}` (`Ng 2000`), or spatial `zones`, `grid`, `file` (`INPGRID MUDLAYER`).
  Tables gain `DISMUD`. A constant or zoned layer is capped at `max_fraction` (default 0.5) x the water
  depth at the lowest water level, because SWAN's mud model blows up (Hs = 0 everywhere) when the mud
  is much thicker than the water; the report lists how many points were capped.
- Mangrove zones: `python -m swanagent.fetch landcover --bbox ... --kind mangrove -o mangroves.geojson`
  (Overture Maps land_cover = ESA WorldCover, no key; needs the `landcover` extra), then
  `vegetation: {..., zones: [{polygon: mangroves.geojson, nstems: N}]}`. Example:
  `examples/demak_mangrove.yaml` (Demak, Central Java: Java Sea wind sea, mangroves, mud, tide).
- `ice:` `{aice, hice, method: r19|d15|m18|r21b}` (plus `coeffs`/`chf`/`npf`, `icewind: 0|1`),
  or spatial `grid` (2D/3D netCDF), per-field `{grid}`/`{file}`, or `zones` (`INPGRID AICE`/`HICE`).
  Tables gain `AICE`, `HICE`, `DISICE`.

## 6. 2D spectra at the boundary (ERA5 or WAVEWATCH III)

- **Ask:** "Use the full ERA5 (or WAVEWATCH III) spectra at the boundary instead of Hs/Tp/direction, and show
  what changes."
- **Commands:**
  `python -m swanagent.fetch era5-spectra --bbox ... --start ... --end ... -o data/spec.grib`, then
  a request with `waves: {era5_spectra: data/spec.grib, spacing: 0.25, sides: [S, E, W]}`
  (or `waves: {ww3: data/ww3.nc, spacing: 0.25, sides: [S, E, W]}` for a WAVEWATCH III NetCDF or
  ASCII transfer file), then
  `python scripts/compare_spectra.py --era5 data/era5.nc --spectra data/spec.grib --bbox LON0 LAT0 LON1 LAT1 --param-run RUN_A --spectra-run RUN_B -o out/`
- **Needs:** for ERA5 spectra, your own free Copernicus CDS key, kept in `~/.cdsapirc`
  (`%USERPROFILE%\.cdsapirc` on Windows) or the `CDSAPI_KEY` environment variable; never paste
  it in chat. Set it up at https://cds.climate.copernicus.eu/how-to-api. `pip install ".[spectra]"`.
  Spectra come from tape: the CDS queue can take hours. The fetch is resumable, so a
  rerun picks up the same queued requests. For WAVEWATCH III, point `ww3` at a `ww3_ounp` NetCDF,
  gridded 2D spectral NetCDF, or `'WAVEWATCH III SPECTRA'` ASCII file (going-to directions and
  `m2/Hz/rad` are converted automatically to SWAN `.sp2` files; also works for stationary runs).
- **Gives:** a boundary check (Hs from spectra vs ERA5's own Hs, hours with two wave
  systems), point-by-point comparison of the two runs, spectrum figures.
- **Runs:** your computer, the fetch in the background because of the CDS queue.

## 7. Breakwaters, diffraction and wave setup

- **Ask:** "How calm is the west basin of the fishing port behind the breakwater in the
  March 2024 swell? Try crest +2, +3 and +4 m."
- **Commands:** `swanagent request examples/pelabuhanratu_port.yaml -o runs/port`,
  the same without obstacles, then
  `python scripts/compare_obstacles.py runs/noobst/<grid> runs/port/<grid> -o out/`
- **Needs:**
  - `obstacles:` lines (x,y or lon,lat corners) with `transmission` (0 to 1, `goda` /
    `dangremond` with `crest` height, frequency-dependent `TRANS1D` via
    `{freqs|periods, values}` / `{table}` / CSV `file` or coefficient list, or 2D
    `TRANS2D` via `{dirs, freqs|periods, values}` / CSV / matrix), `reflection`, and
    `estimated: true` + a `note` when the position or crest is a guess;
  - `diffraction: true` on the grid that resolves the harbour (cells L/10 to L/5);
  - `setup: true` for wave setup on a beach (metre grids only, not lon/lat).
- **Gives:** Hs on both sides of every breakwater in the report (`obstacle:<name>`),
  `obstacles_zoom.png`, `obstacles_transmission.png` (for `TRANS1D`/`TRANS2D`), `setup_map.png`;
  from the compare script a with/without table and ratio map.
- **What we found (PPN Palabuhanratu, 11 Mar 2024 peak):** about 1.9 m outside, 0.17 m in
  the west basin with a +3 m crest (0.34 m at +2 m, 0.10 m at +4 m).
- **Runs:** your computer, about 2.5 min per port case on 12 threads.

### Harbour-scale depths

Global depth grids miss dredged basins, channels and where a mole ends. On a fine nest:
`bathymetry: {esri: ..., resample: 0.00003, edits: [...]}` with polygon edits (`fill`,
set a `depth`, deepen to at least with `mode: min`) and a `land:` file from
`python -m swanagent.fetch osm-land --bbox ... -o land.geojson` (OpenStreetMap coastline; or
`fetch landcover --kind ...` for Overture land-cover polygons when the OSM API is blocked).
Each edit is listed in the report.

### Port design: armour, crest level, calm at the berths

- **Ask:** "How heavy must the breakwater rock be?", "How high must the crest be for the
  100-year storm?" or "How much of the swell reaches each berth?"
- **Commands:**
  - `python scripts/port_design.py armour --hm0 3.0 --tm10 11.0 --slope 0.5 --h-toe 6.0 --toe-ht 4.2 -o port/armour`
  - `python scripts/port_design.py crest --periods 1,10,50,100 --hm0 1.8,2.5,3.1,3.5 --tm10 9,10,11,12 --swl 0.8,1.0,1.1,1.15 -o port/crest`
  - `python scripts/port_design.py agitation cases.yaml -o port/agitation`
    (`cases:` lists finished run folders, one per direction and period)
- **Needs:** Hm0 and Tm-1,0 at the structure and water levels per return period (sections 9-10,
  `coastal_impact.py toe`); for agitation, runs with one constant wave each. No key.
- **Gives:** rock and toe stone sizes (Hudson, Van der Meer, Van Gent); a table and figure of
  the crest level that keeps overtopping under each limit; Kd = Hs at the berth / Hs offshore.
- **Assumptions:** preliminary sizing, not a final design: physical model tests decide.
  Details: `docs/kb/coastal-structures.md`.
- **Runs:** your computer, seconds (plus the SWAN runs for agitation).

Setup on one thread against several: `python scripts/check_setup_openmp.py -o runs/setup-omp`.
Check of the method on synthetic cases: `python scripts/validate_coastal.py -o runs/coastal`
(about 5 min, transmission, reflection, diffraction and setup vs textbook solutions).

## 8. Figures

- **Ask:** "Redraw the maps for last week's run" or "show me the spectra at the port".
- **Command:** `swanagent plot RUNDIR` (runs draw them by themselves; `--no-plot`,
  `--no-animation`, `--no-3d` skip them).
- **Needs:** a finished run folder; `pip install ".[plot]"`.
- **Gives:** in `RUNDIR/figures/`

  | figure | when |
  |---|---|
  | `hs_map_peak.png` Hs and direction at the peak time | map on |
  | `hs_map_max.png` highest Hs in each cell | map + time |
  | `hs_map_nested.png` fine grids over the coarse map | nests |
  | `hs_animation.gif` | map + time |
  | `hs_3d.png` seabed painted with Hs | map on |
  | `timeseries.png`, `spectrogram.png` | points + time |
  | `spectra_polar.png`, `spectra_1d.png` | points |
  | `transect_<name>.png` (`_time.png`) | transects |
  | `obstacles_zoom.png`, `obstacles_transmission.png`, `setup_map.png` | breakwaters (`TRANS1D`/`2D`), setup |
  | `bench_analytic.png`, `bench_measured.png` | benchmarks |

- **Runs:** your computer; seconds to a minute. Works on regular, rotated, curvilinear
  (`COMPGRID`), and unstructured triangular (`fort.14`, `.node`/`.ele`, `.n`/`.e`, `.mat`,
  or nodal tables via Delaunay fallback with spatially thinned arrows) map outputs.

## 9. Check a run against satellites

- **Ask:** "How good is the March 2024 run? Compare it with satellite altimetry and with
  ERA5."
- **Command:** `swanagent validate RUNDIR --era5 auto` (several run folders are scored
  together, e.g. three months).
- **Needs:** a lon/lat, time-varying run with map output. Downloads IMOS multi-mission
  altimeter data from AWS (no key). Defaults: quality flag 1, at least 15 km from the
  coast (`--min-coast-km`), first 12 h skipped (`--spinup`).
- **Gives:** `RUNDIR/validation/`: `altimetry.md` (bias, RMSE, scatter index, correlation,
  per satellite pass), `stats.json`, `colocated.csv`, scatter plot, track map, Hs along
  each pass.
- **What we found (Jan to Mar 2024, 274 points, 33 passes):** SWAN bias +0.03 m, RMSE
  0.24 m, scatter index 0.14, r 0.91; ERA5 slightly worse. A single week often has only
  1 to 3 passes: use a month or more for a firm number. Says nothing about the inside of
  the harbour.
- **Runs:** your computer; the months of runs it scores go through `swanagent batch`.

## 10. Design waves (1-, 10-, 50-, 100-year Hs)

- **Ask:** "What is the 100-year wave height at the port entrance?"
- **Commands, in order:**
  1. `python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 -o rec/`
     (47 years of hourly ERA5 Hs, about 45 min with 6 processes; resumes if stopped)
  2. `python scripts/design_waves.py offshore rec/ --lon 106.25 --lat -7.5 --template examples/pelabuhanratu_design.yaml -o runs/`
     (offshore statistics, storm catalogue, one SWAN request per selected storm)
  3. run the lines of `runs/fetch.sh` (ERA5 per storm), then
     `python -m swanagent batch runs/requests.txt -o runs/out` in the background
     (38 storms on the port grid, about 5 h on 12 threads; rerun to resume)
  4. `python scripts/design_waves.py nearshore runs/ -o runs/results` (the line in
     `runs/report.sh`)
- **Needs:** a site template request with the output points; nothing else to download by
  hand, no key.
- **Gives:** offshore and per-point return-level plots, `design_hs.md/csv` with GEV and GPD
  values and 90% intervals, the storm catalogue, the transfer fit and its scatter.
- **What we found (Pelabuhan Ratu):** offshore 100-year Hs about 4.7 to 4.8 m; 200 m off the
  fishing-port entrance 2.0 to 2.1 m (90% range 1.84 to 2.31 m).
- **Assumptions:** ERA5 is the truth offshore, no climate trend; values beyond 2 to 3
  times the record are extrapolation. Mean sea level unless you add tide and surge (below).

Tide and surge at each storm (ask: "add tide and surge to the design storms"):
1. `python -m swanagent.tide --bbox 106.45 -7.05 106.6 -6.95 --start 2024-01-01 --end 2024-12-31T23 --kind htp -o tide/htp_2024.nc`
   (a year of tide for the harmonic fit, no key)
2. `python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg daily_maximum --start 1979 --end 2024 -o gtsm/`
   (GTSM surge and sea level, CDS key, about 1 h)
3. `python scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon 106.54 --lat -6.9885`
   before the batch; then `nearshore ... --msl-runs old_runs/ --baseline old_runs/results/design.json`.
- **What we found (Pelabuhan Ratu):** port design Hs unchanged (storm by storm under 1.5 %);
  100-year still water level at the port +1.07 m (HAT +0.99 m, MSL 1986-2005 datum); surge
  at most 16 cm.
- **Runs:** your computer; the storms are the long part, in the background.

Just the statistics on your own record (Python):
`from swanagent.extremes import analyse; analyse(time, hs, periods=(1, 10, 50, 100))`.

Full metocean core suite (IFORM/ISORM contours, wind stats & extremes, directional/seasonal EVA, climate tables, KS/AD diagnostics):
`python scripts/design_waves.py metocean rec/ --lon 106.25 --lat -7.5 -o runs/metocean --site "Pelabuhan Ratu"`
(give several record folders when Hs, period, direction and wind were fetched separately;
writes `metocean.json`, `metocean.md`, CSV appendix tables, and rose/scatter/contour/monthly figures).

## 11. Long runs and many runs

- **Ask:** "Run the 38 design storms tonight" or "run the tide and no-tide weeks".
- **Command:** a list file with one request per line, then
  `python -m swanagent batch runs/requests.txt -o runs/out`, started in the background:
  - Windows: `Start-Process python -ArgumentList '-m','swanagent','batch','runs/requests.txt','-o','runs/out' -WindowStyle Hidden -RedirectStandardOutput runs/batch.out -RedirectStandardError runs/batch.err`
  - Linux/macOS: `nohup python3 -m swanagent batch runs/requests.txt -o runs/out > runs/batch.out 2>&1 &`
- **Needs:** the computer awake until it ends.
- **Gives:** one folder per request in `runs/out/`, one line per finished run in
  `runs/out/batch.log`, every case in `batch_summary.json`. Unchanged PASS/WARN requests are
  skipped, so the same command resumes after a stop, crash or reboot; FAIL or edited ones rerun
  (old folder kept in `_previous/`). Exit code 1 if any case did not end PASS or WARN. `--jobs 2` runs two at a time; stop it with
  `taskkill /T /F /PID <runs/out/batch.pid>` (Windows) or `pkill -P <pid>; kill <pid>`.
- **Runs:** your computer.

### Parallel runs (MPI, clusters, several servers)

- **Ask:** "Run this on 32 cores with MPI", "use both servers for this run" or "split the
  storms over three servers".
- **Command:** once, `python -m swanagent setup --mpi --yes` (builds SWAN with MPI + Metis);
  then `--mpi 32` on `request`, `run`, `swn`, `bench`, `batch` or `sweep`
  (`--machinefile hosts.txt` to use several machines in one run). Several servers, separate
  runs: `python -m swanagent batch runs/requests.txt -o runs/out --shard K/3` on server K.
- **Needs:** gfortran + Open MPI/MPICH (Linux, macOS) or MSYS2 + Microsoft MPI (Windows);
  Metis for unstructured meshes. Several machines in one run: a fast network, a shared disk
  and the same build on each.
- **Gives:** the same run folder as without MPI (results identical to serial in the checks so
  far), plus `<name>.prt-002`, ... per process; `outcome.json` `run.mpi`. Runs with wave
  set-up run on 1 process (SWAN does not support it in parallel). `doctor --mpi 2` re-checks.
  See `docs/kb/guides/parallel-runs.md`.
- **Runs:** your computer or your servers.

### Sensitivity sweep

- **Ask:** "Rerun the port with the breakwater crest at 2, 3 and 4 m and compare" or "how
  much does the basin Hs change with wind 10 vs 15 m/s?"
- **Command:** `python -m swanagent sweep runs/port.yaml --set obstacles.west_breakwater.crest=2,3,4 -o runs/sweep_crest`
  (several `--set` give every combination, `--zip` pairs them; long sweeps in the background
  like `batch`).
- **Needs:** one working request; the value's path (`waves.hs`, `wind.speed`,
  `obstacles.<name>.crest`, `nests.<name>...`).
- **Gives:** `runs/sweep_crest/variants/*.yaml`, one run folder per variant, and
  `sweep.md` / `sweep.csv` / `sweep.json`: Hs, period, direction at every point of every
  grid, with the change from the first variant.
- **Runs:** your computer.

### Optional: on GitHub Actions

- **Ask:** "My PC can't stay on, run the storms on GitHub."
- **What Claude does:** makes a branch `run/<name>` with a `runs/` folder:

  | file | job |
  |---|---|
  | `requests.txt` | one request per line, each its own parallel job |
  | `*.yaml` | the requests |
  | `fetch.sh` (optional) | downloads data (GMRT, ERA5, STOFS, spectra) |
  | `report.sh` (optional) | runs after all jobs; writes to `runs/results/` |

  then pushes it. GitHub builds SWAN with OpenMP (cached), fetches the data, runs everything
  and commits the results back to the branch. Full run folders stay downloadable for 7 days.
- **Needs:** a copy of the repository on your GitHub account, and the `CDSAPI_KEY`
  repository secret for ERA5 spectra.
- **Runs:** GitHub, up to about 5.5 h per job. Run branches are for results, never merged.

## 12. Benchmarks and checks

- **Ask:** "Run the SWAN test bench and tell me if everything still passes."
- **Commands:** `SWAN_REPO=<folder with the test-case tarballs> swanagent bench -o runs/bench`
  (12 runs, about 8 min); just check one run:
  `swancheck check RUN_DIR --case refrac --ref REF_DIR`; repository tests: `pytest -q`.
- **Needs:** the SWAN test-case tarballs (in the project's `SWAN-Repo` folder, not in the
  repository).
- **Gives:** a pass/fail table; plots of SWAN vs analytic solutions and vs buoys. Last
  result 10 PASS, 2 WARN (the Haringvliet field cases, within 25% of the buoys), 0 FAIL.
- **Runs:** your computer.

## 13. Expert routes: your own spec or .swn

- **Ask:** "Run this .swn file I have" or "use a SWAN feature the request format doesn't
  have".
- **Commands:** `swanagent swn FILE.swn -o runs/x --inputs DIR` (existing command file),
  `swanagent run SPEC.yaml -o runs/x --inputs DIR` (full swangen spec),
  `swangen spec.yaml -o out.swn` (only write the command file),
  `swanagent summary RUNDIR` (re-print a report).
- **Note:** `-o` is cleared before the run, so it must be a new folder, not the one with the
  .swn or the inputs (the run stops with "nothing was deleted" if it is).
- **Gives:** the same check, report and figures as any run.

## 14. Setting up on a new computer

- **Ask:** "Set up the SWAN agent on this computer."
- **Command:** after `git clone https://github.com/EinggrauMFW/swan-agent` and `cd swan-agent`:
  `python scripts/setup.py` (`python3` on Linux/macOS). It pip-installs the package with
  its extras and runs `python -m swanagent setup`.
- **What setup does:** installs SWAN 41.51 when no working one is found (asks first; the
  assistant asks you, then adds `--yes`): the official Windows installer plus the
  gfortran/OpenMP runtime DLLs it lacks (from MSYS2), or the official Linux / macOS build
  unpacked to `~/.local/share/swanagent` (macOS also its gfortran runtime: `brew install gcc` on Apple Silicon, four copied libraries on Intel). Then a 2-second test case, a small benchmark with
  a known answer (shoaling on a slope vs linear theory) and a check of your CDS key (found,
  accepted by the CDS, ERA5 licence accepted; the key itself is never shown).
- **Needs:** Python 3.10+, git, internet (SourceForge and repo.msys2.org). Offline or behind
  a firewall: download SWAN yourself and run `python -m swanagent setup --swan-from FILE`.
  A CDS key is optional (sections 6 and 10).
- **CDS key (optional):** free account at cds.climate.copernicus.eu, copy the Personal
  Access Token from your profile page, accept the ERA5 licence once, then type it into
  `python -m swanagent setup --cds-key` in your own terminal (hidden typing; it writes
  `~/.cdsapirc` and tests it). Never paste the key into a chat.
- **Gives:** one OK / MISSING / FAIL line per step with what to do next; "Ready" when SWAN
  runs and the benchmark passes. A minute or two, most of it the pip install.
- **Runs:** your computer. `--check` only reports; `--bench full` adds the SWAN test bench
  (section 12).
- **Tip:** use `python -m swanagent`; the bare `swanagent` command only works when pip's
  script folder is on PATH.

## 15. Site report

- **Ask:** "Write a formal site report for Pelabuhan Ratu: waves, design storms, water levels, wave energy and coastal impact."
- **Command:** scaffold with `python scripts/render_report.py --scaffold reports/<site>/report.md --site "<Site>"`
  (or fill `.agents/skills/swan-site-report/references/report-template.md` per `docs/report_template.md`),
  validate with `python scripts/render_report.py reports/<site>/report.md --check --strict`,
  then render `python scripts/render_report.py reports/<site>/report.md -o reports/<site>/ --strict`.
  Then check every tagged number against its source files:
  `python -m swanagent.numcheck reports/<site>/report.md --root . --root <run outputs> -v`,
  and the references: `python -m swanagent.refcheck lint` (see `docs/kb/guides/references.md`).
- **Needs:** finished results from any subset of sections 3, 9, 10, 16, and 17 (all 13
  sections remain in place; any unrun workflow is marked `Not assessed`); `pandoc`;
  Chrome, Chromium or Edge for the PDF.
- **Gives:** a formal 13-section `report.md`, self-contained `report.html` (with TOC), and
  multi-page `report.pdf`, every number tagged `[Sn]` to Appendix A; `numcheck` lists any number
  not found in its cited files and any guessed, defaulted or extrapolated input the text leaves out.
- **Example:** `docs/examples/pelabuhanratu/report.md` (and `report.pdf`).
- **Reproducibility bundle:** package requests, `.swn`/specs, commands, software/git/SWAN versions, figure sidecars, aggregated `standards_meta`, and SHA-256 hashes of all inputs and outputs into one folder or `.zip`:
  `python -m swanagent export <run_or_results_dir> [reports/<site>] -o exports/<site>.zip --zip --context project-context.md`
  and verify it with `python -m swanagent export --verify exports/<site>.zip`.
- **Runs:** your computer, seconds.

## 16. Wave energy resource

- **Ask:** "How much wave power is there off Pelabuhan Ratu, and in which months?" or "Map
  the mean wave power in the bay."
- **Commands, in order:**
  1. `python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 --every 3 --vars hs,te,tp,dir -o rec_energy/`
     (3-hourly Hs, energy period, peak period and direction; split the years over several
     processes; resumes if stopped. With an hourly Hs record already there, fetch only
     `te,tp,dir` and pass both folders below.)
  2. `python scripts/wave_energy.py offshore rec_energy/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template examples/pelabuhanratu_energy.yaml -o energy/`
     (offshore statistics, figures, and one stationary SWAN request per sea state)
  3. `python -m swanagent batch energy/requests.txt -o energy/out` in the background
     (about 15 s per state on the Pelabuhan Ratu bay grid)
  4. `python scripts/wave_energy.py maps energy/ -o energy/results`
- **Needs:** a site template request with the grid, bathymetry and output points; no key.
- **Gives:** offshore `energy.txt` / `energy.md` (mean, P10-P90, annual MWh/m, monthly and
  seasonal means, Hs-Te and Hs-Tp tables), occurrence, monthly, exceedance and direction
  figures; nearshore `energy_points.md`, the same statistics per output point, and maps of
  the yearly, seasonal and monthly mean power.
- **Yearly output of a device:** `python scripts/wave_energy.py yield energy/results/points/<NAME>/energy.json --matrix device.yaml --availability 0.95 -o energy/yield`
  (needs the maker's power matrix: `hs_centres`, `te_centres`, `power_kw`).
- **Spectral WEC yield** — `python scripts/wave_energy.py yield energy/results/points/P1 --capture-curve response.csv --states-dir energy -o yield`. Supply a measured or modelled curve. Check the matched JONSWAP matrix bias and P90 year count. Use `sam_jpd_hs_te.csv` for SAM.
- **Just the numbers on your own record (Python):**
  `from swanagent.energy import analyse; analyse(time, hs, te=te, direction=mwd)`.
- **Assumptions:** ERA5 is the truth offshore; nearshore states run without local wind
  or tide. Details and limits: `docs/kb/wave-energy.md`.
- **Runs:** your computer.

---

## 17. Coastal impact: sediment transport, run-up and overtopping

- **Ask:** "Which way does the sand move along the Pelabuhan Ratu coast, and where is the
  beach eroding?" or "Does the 100-year storm overtop the port breakwater?"
- **Commands, longshore transport, in order:**
  1. `python scripts/coastal_impact.py stations --template examples/pelabuhanratu_coast.yaml --nest pratu_harb --box 106.385 -7.125 106.595 -6.945 --spacing 1000 -o coast/`
     (a station every 1 km on the 10 m contour, added as output points to the harbour nest)
  2. `python scripts/wave_energy.py offshore rec/ rec_energy/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template coast/template.yaml -o coast/states`
  3. `python -m swanagent batch coast/states/requests.txt -o coast/states/out --jobs 2 --threads 2`
     in the background (77 states, about 45 min on 4 cores)
  4. `python scripts/coastal_impact.py longshore coast/states --stations coast/stations.json --d50 0.3 --slope 0.05 -o coast/longshore`
- **Command, run-up and overtopping:**
  `python scripts/coastal_impact.py overtopping examples/pelabuhanratu_structures.yaml -o coast/overtopping`
  (edit a copy: water levels, structures with crest, toe, slope, armour, limits, and the
  design waves at the nearest point)
- **Needs:** the ERA5 record of section 16 (hs, te, dir); design waves and water levels of
  sections 9-10 for overtopping; grain size, beach slope and structure geometry from the
  site (otherwise guesses, marked in every output). No key.
- **Gives:** `longshore.md` (per station: net and gross CERC and Kamphuis, each side,
  year-to-year spread, closure depth; shoreline change hotspots), profile, map and monthly
  figures; `overtopping.md` (toe waves, freeboard, Ru2%, q mean and design against the
  EurOtop limits, crest sensitivity; beach run-up and total water level) and figures.
- **Assumptions:** potential transport (sand everywhere); straight-contour refraction from
  the station to breaking; no wind or tide in the sea states; EurOtop and Stockdon are
  empirical. Details and limits: `docs/kb/coastal-impact.md`.
- **Runs:** your computer.

---

## 18. Weather windows and downtime

- **Ask:** "How many days a month can the crane barge work at the port entrance?",
  "Which months are best for dredging?" or "How long do we wait for a 24-hour window in
  August?"
- **Commands, offshore:**
  1. `python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 2006 --end 2025 --vars hs,tp,u10,v10 -o rec_ops/`
     (hourly; only the variables your limits need: `tp` or `te` for a period limit, `dir`
     for a sector, `u10,v10` for wind; about 10 to 20 minutes per year per variable)
  2. `python scripts/operations.py offshore rec_ops/ --lon LON --lat LAT --ops ops.yaml -o ops/`
- **Command, nearshore** (after the wave-energy states of section 16 and `wave_energy.py maps`):
  `python scripts/operations.py nearshore energy/results --record rec_ops/ --ops ops.yaml -o ops_near/`
- **Needs:** an operations file with each operation's limits (Hs, Tp or Te, wind, direction
  sector), its duration and contingency, and where the limits come from. There are no
  default limits. Examples: `examples/operations_pelabuhanratu.yaml`,
  `examples/operations_demak.yaml` (guessed limits).
- **Gives:** per operation and point, `operations.md` (by month: workable %, operability for
  the reference period %, downtime %, windows per month, median and P90 wait, P10-P90 across
  years), `operations.json`, and figures of monthly operability, waiting time and window
  lengths; `operations_summary.md` for all of them.
- **Assumptions:** ERA5 is the truth offshore; nearshore values come from stationary SWAN
  sea states with the offshore wind; persistence needs hourly data. What drives downtime in
  each ocean: `docs/kb/guides/weather-windows-global.md`. Details and limits:
  `docs/kb/operations.md`.
- **Runs:** your computer.

## 19. One mesh instead of nested grids (unstructured)

- **Ask:** "Run the bay on one mesh: about 1 km offshore and 150 m along the harbour coast."
- **Commands:** `swanagent mesh build examples/pelabuhanratu_mesh.yaml -o mesh` (mesh only,
  under a minute), then `swanagent request examples/pelabuhanratu_mesh.yaml -o runs/mesh`;
  `swanagent mesh check FILE` and `swanagent mesh plot FILE -o mesh.png` for any mesh.
- **Needs:** `pip install -e ".[mesh]"` (or `python scripts/setup.py --mesh`); a request with
  `domain.type: unstructured`, the open sea sides, sizes in metres (`coast`, `max`, optional
  `zones`), and a coastline (Overture download by default, or your own GeoJSON).
- **Gives:** `<name>.node/.ele/.bot`, `mesh/mesh_report.md` (what the coastline cleaning removed,
  sizes, angles, triangles per vertex), `mesh/sides.json`, and the usual run outputs and figures.
- **Assumptions:** sizes and cleaning thresholds are heuristics; moles and channels narrower than
  about one element are removed (add a `clean.resolve` zone and a finer `coast` size for a port).
  No setup, diffraction or nests on meshes. Details: `docs/kb/meshing.md`.
- **Runs:** your computer; the 6-day Pelabuhan Ratu event takes 16 min serial with 3 km offshore
  elements and 40 min steps, against 61 min for its bay + harbour nests (coastal Hs within 2.4%).

### 19b. Flexible mesh: the short form

- **Ask:** "Run this bay on a flexible mesh: 350 m offshore, 100 m along the coast, 40 m at the
  output points and breakwaters, and 30 m inside the harbour."
- **Commands:** `swanagent mesh build examples/flexible_bay.yaml -o runs/bay_mesh`, then
  `swanagent request examples/flexible_bay.yaml -o runs/bay` (about 20 s, no downloads).
- **Needs:** the mesh extra; `domain.type: flexible` with optional `resolution` (`offshore_m`,
  `nearshore_m`, `poi_m`, `growth_rate`) and `refinement_zones` (`bbox`, `polygon` or `center` +
  `radius`, with `resolution_m` or `coast_m`); any `domain.mesh` key still works and wins.
- **Gives:** the same files as section 19, plus figure `figures/<name>_mesh_diag.png` (mesh over
  depth, zone and point zooms, QA box), a check that every point is in the water, a growth-rate
  check and an estimated run time.
- **Assumptions:** missing sizes get heuristic defaults from the domain size, each listed as
  "default (not from data)"; the run-time estimate is a rough heuristic. Same SWAN limits as
  section 19. Details: `docs/kb/meshing.md#flexible-mesh-domaintype-flexible`.
- **Runs:** your computer.

## 20. Figure styles, palettes and vector output

- **Ask:** "Redraw the figures for an Elsevier Coastal Engineering paper (PDF, 300 dpi)" or
  "check my custom colour theme for colour-blind safety."
- **Commands:** `swanagent style list`, `swanagent style show journal`,
  `swanagent style check mytheme.yaml`, `swanagent style preview journal -o preview.png`;
  pass `--style journal|report|slides|mono|forthewave|path/to/theme.yaml` to any plotting
  command (`swanagent plot`, `swanagent request`, `swanagent validate`, `scripts/*.py`), or set
  `SWANAGENT_STYLE` / `Figure style:` in `project-context.md`.
- **Gives:** themed PNG/PDF/SVG figures with embedded metadata and `<figure>.json` caption &
  provenance sidecars (read by `swan-site-report`). Details: `docs/kb/figures.md`.
- **Runs:** your computer.

## 21. Files for GIS, MATLAB and Excel

- **Ask:** "Give me the storm map for QGIS and the point results in Excel."
- **Command:** `swanagent convert RUNDIR --to netcdf,geotiff,gpkg,xlsx,spectra` (pick formats); for a
  run in metres add `--epsg CODE`, the projection its coordinates are in.
- **Needs:** a finished run (PASS or WARN; `--allow-fail` for a FAIL one) and
  `pip install "swan-agent[convert]"` once.
- **Gives:** in `RUNDIR/converted/`: `<grid>.nc` (all times), `<grid>.tif` (peak-time and highest Hs,
  period, direction, depth), `<run>.gpkg` (points, transects, zones, obstacles, grid outlines),
  `<run>.xlsx`, `<grid>_spectra.nc`, `spectra_1d/*.csv` (peak Hm0 or `--spectra-all-times`),
  and `convert_manifest.json` with the check of each file. Details: `docs/kb/convert.md`.
- **Runs:** your computer, seconds; minutes for a long run on a large grid.

---

## Not covered yet

Wave setup on lon/lat grids; wave setup, diffraction and nests on unstructured meshes (use a
regular grid for those).

## Words used here

- **Hs**: significant wave height, the average of the highest third of the waves.
- **Tp / TPS / Tm01**: peak period, smoothed peak period, mean period (seconds).
- **Direction**: where waves come from, degrees clockwise from north.
- **Stationary run**: one moment in time. **Time-varying**: a storm or a period.
- **Nest**: a finer grid inside a coarser one that takes its edges from it.
- **Wave power**: energy carried past one metre of wave crest each second, kW/m.
  **Te**: energy period, the period that, with Hs, gives the right wave power.
- **Longshore transport**: sand moved along the beach by breaking waves, m3 per year. **Net**:
  one direction minus the other; **gross**: both added.
- **Overtopping**: water that comes over the crest of a structure, litres per second per metre.
  **Run-up**: how high the waves run up a slope or beach above the still water level.
- **Return period**: average time between two exceedances (100-year Hs is exceeded on
  average once a century).
- **PASS / WARN / FAIL**: the checker's verdict on a run; the report says which check and why.
