---
workflow: convert
title: Convert a finished run to NetCDF, GeoTIFF, GeoPackage and Excel
skills: [swan-wave-model]
modules: [src/swanagent/convert.py, src/swanagent/spectral_export.py]
scripts: []
tests: [tests/test_convert.py, tests/test_spectral_export.py]
related: [swan-runs, site-report, meshing]
verified: 2026-12-29 issue 159 review
---

# Convert a finished run to NetCDF, GeoTIFF, GeoPackage and Excel

`python -m swanagent convert RUNDIR --to netcdf,geotiff,gpkg,xlsx,spectra [--epsg CODE] [-o OUTDIR]` turns a finished SWAN 41.51 [@swanteam2024manual] run folder into files that QGIS, ArcGIS, MATLAB, Python and Excel open directly. It does not run SWAN and changes nothing in the run. For a folder that lets someone repeat the run, use `swanagent export` ([`site-report`](site-report.md)).

## Scope

Questions it answers:
- How do I get this Hs map into QGIS? (`geotiff`, `gpkg`)
- Can my colleague have the whole storm for MATLAB or Python? (`netcdf`)
- Can I have the point results in Excel? (`xlsx`)

Questions it does **not** answer: other models' input files (XBeach, SWASH, OpenFOAM, WEC-Sim), DXF, KMZ, Shapefile and `.mat`. MATLAB reads the NetCDF file.

## Inputs and outputs

| Option | Meaning |
|---|---|
| `--to` | any of `netcdf`, `geotiff`, `gpkg`, `xlsx`, `spectra`, separated by commas |
| `--epsg CODE` | projection of a run in metres; a lon/lat run always uses EPSG:4326 and refuses another code |
| `-o OUTDIR` | output folder; default `RUNDIR/converted` |
| `--overwrite` | replace files that are already there |
| `--allow-fail` | convert a FAIL run; every file is then marked FAIL |

| File | Holds |
|---|---|
| `<grid>.nc`, one per map | every map quantity at every output time on the native grid. CF-1.11; triangles as UGRID-1.0 |
| `<grid>.tif`, one per map | bands, those the run has: Hs at the grid's peak time, highest Hs, peak period, direction and depth at the peak time |
| `<run>.gpkg` | layers `points`, `transects`, `zones`, `obstacles`, `grid_outlines` and the table `run_info` |
| `<run>.xlsx` | sheets Summary, Points, Time series, Transects, Warnings and assumptions |
| `<grid>_spectra.nc` | every point spectrum and time on this grid |
| `spectra_1d/<grid>_<point>.csv` | frequency and angular frequency densities for one site |
| `convert_manifest.json` | each file with its SHA-256, the settings, and the check result. Formats added later for the same `outcome.json` join the list; files of another run in the same folder stay on disk but leave the list, with a note |

Every file carries the run name, status, swan-agent and SWAN versions, projection, vertical datum (or "not given"), UTC, units, direction convention, the rule for missing values, and the guessed, defaulted and extrapolated inputs of `standards_meta`. Runs older than `standards_meta` say "not recorded by this run". The libraries are the optional extra `convert`; exit code 1 when any format was not written, and the others are still written.

### Point spectra

Use `--to spectra` for SPEC1D or SPEC2D outputs on the outer grid and nests. Further SPECOUT files on a grid get numbered suffixes. `--spectra-csv-only` skips NetCDF and needs no conversion extra. CSV selects each site's first peak Hm0, or the first record if all are missing. `--spectra-all-times` includes every sample with a UTC column for multiple records. Read the UTF-8 metadata lines starting with % before the column header. Stationary records have no date. All-dry sites retain a CSV with NaN densities. Exclude those rows before passing data to tools that require finite values. ZERO is valid calm water.

Spectra follow the same UTC minute rule as tables. Multiple records within a minute skip that spectrum with a notice. Internal .nst nesting boundaries are excluded. For POINTS and CURVE, keep spectral coordinates if the command does not match, and ignore mismatched tables. Directional NetCDF includes both efth and its integral ef. Existing spectral targets require --overwrite before any format or manifest is written.

`swan_runner.parse_spec` applies FACTOR. POINTS supplies coordinates after a rounding check. The spectral header determines the direction frame. Convert CDIR with NOR as below and sort both nautical angles and density columns together. For uniform full circles sum efth over direction times 360 / bin count in degrees. For SPEC1D use VaDens directly. A wholly missing spectrum stays missing, isolated exception bins count as empty, and ZERO stays zero. Going-to angles are (270 - coming-from) modulo 360, counterclockwise from East. The mean uses the first directional moment where available.

Use `energy.iec_parameters` for energy period, bandwidth and power with matching table depth or deep water. Hm0 uses unrounded trapezoidal variance. Reopen every staged spectrum and check axes, masks and values. With omega = 2 pi f and S_omega = Sf / (2 pi), the maximum Hm0 difference between source, frequency and angular frequency must be below 1e-6 m. See `parseval_max_abs_hm0_m` per file. A failed check blocks the whole spectral set. A difference above 2% of table Hsig produces a notice because SWAN can include a diagnostic tail beyond the exported band.

## Method

1. **Read.** `convert.read` builds one object from `plots.load_run` (maps) and `results.collect` (points, transects). Directions become nautical, coming from: $\theta_n = (180 + \mathrm{NOR} - \theta_c) \bmod 360$ for a cartesian run, where NOR is SWAN's `[nor]`. A node without Hs is dry, and all its values are missing. The writers do no conversion of their own.
2. **Exact coordinates.** SWAN's tables carry few digits. The FRAME, CGRID, POINTS and CURVE commands and the mesh and curvilinear coordinate files hold the exact ones. They are used when they agree with the table to within its rounding; otherwise the table's stay.
3. **Peak time.** The definition of the figures (`plots._peak_index`): the output time with the highest mean Hs over the map. Each map has its own, also when one folder holds several, so a nest can peak at another time than the main grid; the band names the time. For the first map of a folder it is the time of `hs_map_peak.png`. The band "highest Hs" takes each node's own highest value and is not one moment.
4. **GeoTIFF.** On a regular grid each node is the centre of one pixel, so the raster starts half a cell outside the first node, and the first row is the northernmost. A GeoTIFF of another grid is **interpolated**: linear inside each triangle (two per cell for rotated and curvilinear grids) to square pixels. A pixel outside every triangle, or one that uses a dry node, stays empty, so nothing is filled across land. Directions are interpolated as sine and cosine. The file, its bands and the manifest say "interpolated".
5. **GeoPackage and Excel.** Each point has its values at the time of its own highest Hs. An obstacle keeps `estimated` and its note.
6. **Check.** Each file is written under a temporary name, reopened, and compared with the run: coordinates, times, number of values, missing values, and Hs minimum, maximum and position. An interpolated raster is compared at the nodes, and the mean and largest difference go to the manifest and the screen. A mismatch is a failure and the file is not kept. The rename comes last.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Largest interpolated raster (pixels) | 16000000 | `swanagent.convert.MAX_PIXELS` | this project | heuristic |
| Pixel of a curvilinear or triangular map (percentile of edge lengths) | 10 | `swanagent.convert.EDGE_PERCENTILE` | this project | heuristic |
| Rows of an Excel sheet | 1048576 | `swanagent.convert.MAX_ROWS` | the `.xlsx` format | published |

A rotated grid gets pixels of its smaller cell side.

## Data sources and access

None: it reads only the run folder. Projections come from the EPSG database inside `pyproj`.

## SWAN quirks and workarounds

- **Few coordinate digits in tables.** SWAN 41.51 writes 106.543 for 106.54328 and whole metres in a metre grid, so a fine harbour grid has repeated coordinates. The command or mesh file's values are used (`test_netcdf_two_dimensional_coordinates`).
- **Rotated FRAME.** Sorting such rounded coordinates can put nodes in the wrong row. `convert` places each node on the grid by its own position and refuses a grid it cannot tell apart (same test).
- **Distance along a line.** `DIST` is in metres, also for a lon/lat run, where the coordinates are in degrees (table header of a real run).
- **Exception values.** Dry nodes print as -9 (Hs, periods), -99 (depth) and -999 (directions). They become missing. A latitude of -9 looks the same: the parser drops that coordinate, `convert` takes it from the command or mesh file, and a figure of a triangular mesh can show a false gap there. A real wind or current component of exactly -9 or -99 is read as missing too.
- **Times to the minute.** Seconds are cut off, in every format alike. A table with several outputs in one minute is left out, with the reason; the other tables are written.

## Checks and validation

- `tests/test_convert.py` (no SWAN): an uneven field with one highest node on regular, rotated, curvilinear and triangular grids, a nest, stationary and time-varying, dry nodes and points, directions of 359 and 1 degree, lon/lat and UTM, refusals, a missing library, `=1+1` as a point name, a folder with non-English letters, and batch reuse after a conversion.
- Real runs, 2026-12-25: a nested lon/lat storm, a beach in metres, a harbour with an estimated breakwater, and a triangular mesh. On the mesh the interpolated map differed from SWAN's node values by 0.019 m on average and 0.58 m at most, at steep changes next to the shore.

## Limitations and open issues

- An interpolated GeoTIFF smooths the finest cells, so its highest Hs can be lower and, where two places are nearly as high, elsewhere. Use the NetCDF file for exact values. The pixel size and the pixel limit are heuristics.
- `--epsg` is trusted. A code whose area of use does not hold the run gives a warning, but a neighbouring UTM zone may not.
- No reprojection and no datum conversion.
- The horizontal directions of a run in metres refer to grid north, not true north.
- All map tables are held in memory. A 500 MB nested run needs several GB and some minutes, nearly all for reading.
- An Excel sheet above its row limit stops that format with a message.

## Lessons from sites

None known.

## Decisions

- 2026-12-25 (Faris): a run in metres never gets a guessed projection. GeoTIFF and GeoPackage stop without `--epsg`; NetCDF and Excel are written and say "projection not given".
- 2026-12-25 (Faris): a FAIL run is converted only with `--allow-fail`, and an existing file is replaced only with `--overwrite`.
- 2026-12-25 (Claude): `convert` is a command of its own. `export` keeps its meaning, the reproducibility bundle.

## References

- [@swanteam2024manual]
