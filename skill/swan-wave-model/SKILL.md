---
name: swan-wave-model
description: Run a SWAN spectral wave model from a plain-language request (site, depth, waves, wind, output points; storms that change in time; a fine grid nested in a coarse one; lon/lat sites; breakwaters, diffraction, wave setup) and report Hs, period and direction. Use for wave modelling, nearshore wave transformation, storm hindcasts or SWAN benchmark runs.
---

# SWAN wave modelling

Uses the `swan-agent` Python package (https://github.com/EinggrauMFW/swan-agent):
swangen writes the SWAN command file, swan_runner runs SWAN 41.51, swancheck checks the run.

## Setup (once per machine)

```bash
swanagent --help >/dev/null 2>&1 || pip install "swan-agent[plot] @ git+https://github.com/EinggrauMFW/swan-agent"
python3 -c "import matplotlib" 2>/dev/null || pip install matplotlib pillow     # figures
python3 -c "from swanagent.paths import swan_exe; print(swan_exe())"
```
If the second line fails there is no SWAN executable. Tell the user, then either:
- they give the path to an existing `swan.exe`: `export SWAN_EXE=/path/to/swan.exe`; or
- build it: they download `swan4151.tar.gz` from https://swanmodel.sourceforge.io/download/download.htm,
  and you run `scripts/build_swan.sh swan4151.tar.gz` from a clone of the repo (needs gfortran, make, perl).

## From a plain request to a run

1. Turn the ask into a site request YAML (format in the repo README, example in
   `examples/sloping_beach.yaml`). Rules:
   - Directions are nautical, coming from, clockwise from north. Convert if the user says "towards".
   - Depth positive below datum; land negative.
   - Pick a resolution giving at least ~10 cells per wavelength in the area of interest and
     at most ~200x200 cells for a first run.
   - If the user gives no output points, add 2 to 4 that answer their question (offshore,
     mid-way, nearshore) and a transect along the main wave direction.
   - Anything you had to guess: say so in your reply.
   - Real site: `coordinates: spherical`, domain and points in lon/lat degrees,
     `resolution_m` for a cell size in metres, `bathymetry: {esri: file.asc}` for a
     GMRT/GEBCO elevation grid.
   - A storm or any period of time (wind or waves change): add a `time` block (start, end,
     step, output) and give wind/waves as `series` (inline list or CSV) or `era5` (netCDF); waves also as
     `era5_spectra` (ERA5 2D spectra GRIB) when swell and wind sea arrive together.
     Pick `step` 10-20 min; the builder switches to PROP BSBT when the Courant number is
     high and says so. Keep maps sparse (`map_output: 3 hr` or more).
   - Detail near a harbour or beach inside a big domain: keep the main grid coarse and add
     a `nests` entry with a finer domain inside it (its own points/transects/map). Cells
     3-10x finer than the main grid are typical; the nest must lie fully inside.
   - Tide or a changing water level (matters in shallow water, a few metres deep): in a
     time-varying lon/lat run from 2023 on, `water_level: {stofs: htp, file: data/stofs_htp.nc}`
     downloads NOAA STOFS-2D-Global tide (cwl = tide + surge). Otherwise `water_level`
     takes a number, a `series` (time, level) or a `grid` netCDF. Tables then get WATLEV.
     To show the tide's effect, run the request with and without it and use
     `scripts/compare_tide.py`.
   - Harbours and breakwaters: `obstacles` (lines, transmission 0..1 or `goda` + `crest`,
     `reflection`), `diffraction: true` in the grid that resolves the harbour (cells L/10-L/5),
     usually a nest inside a nest (bay -> harbour -> port). If you take a breakwater from a
     map or OpenStreetMap, or guess crest height/reflection, set `estimated: true` and a
     `note`, and say so. Show the effect by running with and without the obstacles and
     `scripts/compare_obstacles.py`.
   - Wave setup on a beach: `setup: true` (cartesian grids only).
   - Long runs (over ~10 min): push a `run/<name>` branch with a `runs/` folder so
     GitHub Actions runs them (docs/site-runs.md), if the user chose that.
2. Preview without running: `swanagent spec REQUEST.yaml -o /tmp/spec`
   (prints the spec and the builder's assumptions).
3. Run: `swanagent request REQUEST.yaml -o RUNDIR` (the folder is emptied first).
4. Read `RUNDIR/report.txt` (or use `--json`). Status is PASS, WARN or FAIL:
   - FAIL at `request`/`generate`: fix the YAML (the message names the key).
   - FAIL with `prt_errors`: SWAN refused the setup; quote the error and adjust.
   - `accuracy` below 99.5%: not converged; refine, or add `numerics: {stat: {mxitst: 50}}`.
   - `nest_boundary` WARN: the nested run's edge disagrees with the coarse run (>10%);
     check that the nest lies in wet, resolved water and that times match.
   - `prt_warnings` WARN "boundary file exhausted": a series/ERA5/nest file ends before
     the run does; extend the data or shorten `time`.
5. Figures are drawn into `RUNDIR/figures` (nested runs: `RUNDIR/<nest>/figures`) and
   listed on the report's `figures:` line. Show the user the ones that answer their question:
   - always `hs_map_peak.png` (or `hs_map_nested.png` when there are nests);
   - time-varying runs: `timeseries.png` and `hs_map_max.png`; offer `hs_animation.gif`;
   - a question about swell vs wind sea or sheltering: `spectra_polar.png`;
   - a question about a beach profile or breaking: `transect_<name>.png` (with a setup panel
     when `setup` is on) and `setup_map.png`;
   - breakwaters: `obstacles_zoom.png` and the `obstacle:<name>` lines of the report
     (Hs on the exposed and the sheltered side);
   - benchmarks: `bench_analytic.png` / `bench_measured.png`.
   Look at each image before sending it. Redraw with `swanagent plot RUNDIR`;
   `--no-plot` skips figures, `--no-animation` / `--no-3d` the slow ones.
6. Accuracy at a real site (lon/lat, time-varying, with a map): `swanagent validate RUNDIR
   --era5 auto` scores Hs against satellite altimetry and the ERA5 forcing; read
   `RUNDIR/validation/altimetry.md` and show `altimetry_scatter.png`. Say how many passes
   it rests on: a week often has only 1-3 passes over a small domain, so for a firm number
   run a month or more. Altimetry within 15 km of the coast is not scored, so it says
   nothing about the harbour itself.
7. Report to the user: Hs, period (TPS = smoothed peak, Tm01 = mean) and direction at each
   point, max Hs along transects/map and where, plus the assumption lines. For time-varying
   runs give the highest Hs of the run at each point and when it happened (UTC), and the
   last time step. With nests, report each run (coarse first) and use the nested values for
   points inside the nest. Give the run folder path (nested runs are sub-folders).
   Runs take time: a 6-day run on ~10k cells with 20-min steps is ~20-30 min serial.

## Other entry points

All workflows at a glance (plain-language examples, commands, inputs, outputs, where they
run): docs/cheatsheet.md in the repo.

- Full swangen spec: `swanagent run SPEC.yaml -o RUNDIR --inputs DIR`
- Existing .swn: `swanagent swn FILE.swn -o RUNDIR --inputs DIR`
- Benchmarks: `SWAN_REPO=DIR swanagent bench -o RUNDIR` (12 runs, ~8 min; DIR holds the
  SWAN test-case tarballs)
- Design waves ("1-in-50 year wave", return periods): follow docs/design-waves.md. ERA5
  record with `python -m swanagent.fetch era5-record`, then `scripts/design_waves.py
  offshore` (statistics offshore + storm requests), SWAN for the storms on GitHub (tell the
  user the runner-minutes first), then `scripts/design_waves.py nearshore`. Report GEV and
  GPD values with their 90% intervals, the transfer scatter per point, and the
  assumptions (ERA5 offshore, no tide, extrapolation beyond the record).

## Limits

ERA5 inputs need `pip install "swan-agent[era5]"` and a netCDF subset with u10/v10 and the
wave parameters (Hs, peak period, mean direction, directional width); `python -m
swanagent.fetch` downloads them. ERA5 2D spectra at the boundary (`waves: {era5_spectra:
file.grib}`, `pip install "swan-agent[spectra]"`) need a CDS key: never ask for it in chat;
the user keeps it in `~/.cdsapirc` or the `CDSAPI_KEY` repository secret. Not covered:
vegetation, mud, ice, wave setup on lon/lat grids, currents, WAVEWATCH III boundary
spectra, rotated nests, maps of unstructured meshes. Say so if asked and offer the closest setup (e.g. a constant
water level for high tide).
