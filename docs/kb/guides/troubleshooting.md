# Troubleshooting: SWAN quirks, data access errors and common failures

This page collects, by symptom, the failures already recorded on the workflow pages. Each entry
says what you see, why it happens, what the code does about it, and where the full entry lives.
It adds no new findings: when you meet a new failure, record it on the owning workflow page
(`## SWAN quirks and workarounds` or `## Data sources and access`) and add a line here.

First steps for any failed run:

1. Read `report.txt` in the run folder. Every check is listed with `PASS`, `WARN` or `FAIL`;
   the first `FAIL` names the stage.
2. Open the SWAN `PRINT` file next to it and search for `Error` and `Warning`.
3. Run `python -m swanagent doctor` if SWAN itself may be broken (see Installation below).

## Installation and starting SWAN

| Symptom | Cause | What to do | Page |
|---|---|---|---|
| `swan.exe` exits at once with `0xC0000135` (or `0xC0000139`) on Windows | The official 41.51 Windows installer does not ship the MinGW runtime DLLs (`libgfortran-5`, `libgomp-1`, `libwinpthread-1`); `0xC0000139` means an incompatible `libgfortran` on `PATH` | `python -m swanagent doctor --fix-dlls` copies the MSYS2 `ucrt64` DLLs next to `swan.exe` | [setup](../setup.md#swan-quirks-and-workarounds) |
| `Library not loaded` on macOS | The official SWAN build lacks its gfortran runtime | Run `python -m swanagent setup --yes`: `brew install gcc` on Apple Silicon, four libraries copied next to `swan.exe` on Intel Macs (do not use Homebrew there, it compiles gcc for hours) | [setup](../setup.md#swan-quirks-and-workarounds) |
| SWAN download returns 404 | Only `https://swanmodel.sourceforge.io/download/zip/<file>` serves the 41.51 files; other SourceForge paths 404 | Setup tries that URL first; `--swan-from FILE` installs from a file you downloaded | [setup](../setup.md#data-sources-and-access) |
| No conda package on Windows or Apple Silicon | conda-forge `swan` exists for `linux-64`, `linux-aarch64` and `osx-64` only | Use the official binaries on those platforms | [setup](../setup.md#data-sources-and-access) |
| CI checkout fails on this repository | The repository uses SHA-256 git objects, which `actions/checkout` does not support | CI fetches by hand; clone locally with plain `git` | [setup](../setup.md#swan-quirks-and-workarounds) |

## SWAN stops with an error

| Symptom | Cause | What the code does | Page |
|---|---|---|---|
| SWAN stops when there is no wind | SWAN 41.51 stops when quadruplets (`QUAD`) are on and wind is zero | Requests without `wind` get `OFF QUAD` | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| `Illegal keyword: STAT` | `NUM STAT` must follow `STOPC` or `ACCUR` | `swangen` writes `NUM STOPC STAT ...` | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds), [coastal-structures](../coastal-structures.md#swan-quirks-and-workarounds) |
| `File is already opened` | Two boundary segments name the same `.tpar` or `.sp2` file | Providers write one file per side or point | [forcing](../forcing.md#swan-quirks-and-workarounds) |
| Nonstationary run aborts on a fine grid | Higher-order propagation stops above a Courant number of about 10 | Requests switch to `PROP BSBT` above CFL 10 and note it | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| `Wrong type of data` on `VEGETATION` | `iveg` missing before floats, or `nstems` written with a decimal point | `swangen` writes integer `iveg` and `nstems` | [vegetation-mud-ice](../vegetation-mud-ice.md#swan-quirks-and-workarounds) |
| `OBSTACLE` line rejected | Options out of order: SWAN wants `TRANS1D/TRANS2D`, `REFL`, `FREEBOARD`, `LINE` | `Generator.obstacle` enforces the order and wraps long lines | [coastal-structures](../coastal-structures.md#swan-quirks-and-workarounds) |
| Names or lines rejected | SWAN string limits: project name 16, `nr` 4, location name 8, file name 36, line 180 characters | `swangen` enforces the limits and wraps lines with `&` | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |

## The run finishes but the answer is wrong

| Symptom | Cause | What the code does | Page |
|---|---|---|---|
| Hs = 0 everywhere, no SWAN error, `norm_end` written | A `nan` in an input file (often a TPAR boundary) | ERA5 TPAR gaps are filled; `nan_output` and `no_waves` checks FAIL the run | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds), [forcing](../forcing.md#swan-quirks-and-workarounds) |
| `near_dry` WARN: Hs/d of 2-5 in a few shoreline cells although the run converged | Cells a few cm deep at the wet/dry edge (worst when the tide moves the edge) carry numerical spikes; breaking keeps real Hs/d below about 0.8-1.0 | The check names the cells; do not quote values there, smooth the shoreline bathymetry or raise `SET depmin`, keep points and zones off the edge | [run-checks](../run-checks.md#swan-quirks-and-workarounds) |
| `points` WARN: a nearshore point is dry in some time steps, or its Hs rises and falls with the tide | The point is at the wet/dry edge or inside the breaker zone, where Hs is set by local depth (QB > 0.05) | The check lists wet fraction, QB and the Hs-depth correlation; move the point offshore or report it as depth-limited | [run-checks](../run-checks.md#method) |
| Hs = 0 or NaN over all wet cells with `MUD` | Ng (2000) mud thicker than the water depth turns the mud wavenumber negative; a rising tide can flood a cell next to a small island to a few cm | `_cap_mud` limits mud thickness using the 3 x 3 cell minimum depth at the lowest water level | [vegetation-mud-ice](../vegetation-mud-ice.md#swan-quirks-and-workarounds) |
| `MUD` values look swapped | With `INPGRID MUDLAYER`, the first positional number is read as `layer` | `swangen` writes bare `MUD` or keyworded values | [vegetation-mud-ice](../vegetation-mud-ice.md#swan-quirks-and-workarounds) |
| `-99` or `NaN` at some output points | Points within about two cells of the shoreline touch dry cells | `coastal_impact.py stations` keeps stations at least two cells off the shore | [coastal-impact](../coastal-impact.md#swan-quirks-and-workarounds) |
| Breakwater lets through far less than its transmission coefficient (for example 0.04 instead of 0.2) | An obstacle on a grid line is applied twice | Corners close to a grid line are nudged by a quarter cell | [coastal-structures](../coastal-structures.md#swan-quirks-and-workarounds) |
| Spikes and poor convergence with diffraction | `DIFFRAC` without smoothing | Requests write `DIFFRAC 1 0.2 smnum 1` | [coastal-structures](../coastal-structures.md#swan-quirks-and-workarounds) |
| SWAN stops before computing with `SETUP` on a lon/lat grid ("setup will not be compute correctly with spherical coordinates", "No start of computation because of error level: 2") | SWAN 41.51 does not compute `SETUP` correctly on spherical grids and flags it as an error | Requests refuse `setup` with spherical coordinates | [coastal-structures](../coastal-structures.md#swan-quirks-and-workarounds) |
| Ice coefficients have no effect | Partial `R19` coefficients leave SWAN's own default active | `swangen` pads all seven slots | [vegetation-mud-ice](../vegetation-mud-ice.md#swan-quirks-and-workarounds) |
| Currents put in the wrong place | `INPGRID CURRENT REGULAR` takes one spacing per axis; uneven NetCDF axes shift values | `GriddedCurrentFile` refuses uneven axes | [forcing](../forcing.md#swan-quirks-and-workarounds) |
| Wave power numbers 1000 times off | SWAN `TRANSP` is variance transport in m3/s, not W/m | `energy.power_from_table` converts with rho g / 1000 | [wave-energy](../wave-energy.md#swan-quirks-and-workarounds) |
| Results differ from the SWAN test-bench references by about 12% Hs | Plain `GEN3` and `TRIAD` mean different physics in 41.51 than in the 41.41 references | Field cases checked against buoys downgrade reference differences to `WARN` | [validation](../validation.md#swan-quirks-and-workarounds) |

## Convergence and nests

| Symptom | Cause | What to do | Page |
|---|---|---|---|
| `accuracy` FAIL or WARN in `report.txt`; a child nest skipped | A stationary spin-up on a steep or complex domain did not reach the required share of converged points | Raise `numerics.stat.mxitst`; check `accuracy` in batch reports before using a storm | [swan-runs](../swan-runs.md#limitations-and-open-issues), [design-waves](../design-waves.md#swan-quirks-and-workarounds) |
| `nest_boundary` WARN or FAIL | Parent and nest Hs differ by more than 10% where they overlap, or the parent `.swn` or a map table (XP, YP, HS) is missing | Check that both grids write map output and that the nest sits well inside the parent | [swan-runs](../swan-runs.md) |
| Fine harbour grid gives odd swell | Spectral and grid defaults are heuristics tuned for bay grids | Go through [`docs/high-resolution-checklist.md`](../../high-resolution-checklist.md) | [swan-runs](../swan-runs.md#limitations-and-open-issues) |

## Request files

| Symptom | Cause | What the code does | Page |
|---|---|---|---|
| A switch or point name turns into `True`/`False` | YAML reads bare `OFF`, `ON`, `YES`, `NO` as booleans | `swangen` uses `physics.switch_off`; point names that parse as booleans are refused | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| First key not found on Windows | PowerShell 5.1 and Notepad write a UTF-8 byte-order mark | Specs and batch lists are read as `utf-8-sig` | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| `SWAN on Windows cannot open file names with accented or non-Latin letters` from `swanagent swn` or `run` | SWAN opens file names in the Windows ANSI code page, not UTF-8 | Rename the files with plain letters in the deck or spec and on disk. `swanagent request` does this itself: a site "Đà Nẵng" gives `da nang_map.tab`, and reports keep "Đà Nẵng". Folders and point names may have any letters | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| A transect "Đà Nẵng" is called "Da Nang" in the results | SWAN set names hold 8 bytes, and accented letters take 2 or 3 | The report notes the new name; names of 8 bytes or less are kept | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| Names show `?` in piped or redirected output on Windows | Python writes pipes in the ANSI code page; letters outside it are replaced so the command does not stop | Read `report.txt` or `outcome.json` (always UTF-8), or set `PYTHONUTF8=1` | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| Run refuses to start at stage `setup` | `-o` holds the `.swn`, spec, `--inputs` or reference folder, which would be deleted | Choose an empty output folder | [swan-runs](../swan-runs.md#swan-quirks-and-workarounds) |
| Time-varying water level refused | `NONSTAT` input needs regular time steps | Inline and CSV series are resampled; irregular NetCDF time axes are refused | [water-levels](../water-levels.md#swan-quirks-and-workarounds) |

## Data access

| Symptom | Cause | What to do | Page |
|---|---|---|---|
| CDS request rejected, or waits for hours | Copernicus CDS allows one queued `reanalysis-era5-complete` request per account; large requests fail with "cost limits exceeded" | `fetch_cds` chunks to one day hourly, keeps one job queued, re-attaches to existing jobs, and raises `StillQueued` after `max_wait_min`; plan spectra fetches for one storm at a time | [forcing](../forcing.md#data-sources-and-access) |
| CDS calls fail at once | No CDS key, or the Copernicus licence not accepted | Put the key in `~/.cdsapirc` or `CDSAPI_KEY` (setup checks it without showing it) and accept the licence on the CDS site | [setup](../setup.md#data-sources-and-access) |
| GTSM hourly download takes about 50 min per month | CDS queue for the global hourly files | Use `daily_maximum` for long records and hourly only for a few check months | [water-levels](../water-levels.md#data-sources-and-access) |
| GTSM hourly zip has no `tidal_elevation` | The CDS hourly download returned only total water level and surge | Fit tidal harmonics to one year of STOFS `htp` instead | [water-levels](../water-levels.md#data-sources-and-access) |
| No STOFS tide before 2023 | STOFS-2D-Global data start in 2023 | Use the harmonic prediction for earlier dates | [water-levels](../water-levels.md#data-sources-and-access) |
| STOFS fetch very slow on a home link | Large ADCIRC mesh files read from us-east-1 | Mesh nodes are cached after the first read; chunks are fetched in concurrent batches | [water-levels](../water-levels.md#data-sources-and-access) |
| ERA5 record fetch hangs at exit on Windows | An fsspec proactor cleanup hook | `fetch.era5` unregisters the hook at exit | [forcing](../forcing.md#data-sources-and-access) |
| Altimetry tile "missing" (HTTP 403) | IMOS S3 returns 403 for tiles that do not exist; recent months may be absent (delayed mode) | Treated as no data | [validation](../validation.md#data-sources-and-access) |
| OSM land fetch fails for a large box | The OSM editing API serves small boxes only | Fetch smaller boxes | [coastal-structures](../coastal-structures.md#data-sources-and-access) |
| Land-cover fetch slow or reads too much | Overture `base/land_cover` is about 100 GB; pyarrow did not prune row groups on Windows | `fetch.landcover` prunes row groups from footer statistics itself | [forcing](../forcing.md#data-sources-and-access) |
| Coastline 100 to 200 m off, mangroves dry | GMRT shoreline offset and the intertidal gap in global bathymetry | Use local survey data where you have it; see the site pages for how it was handled | [forcing](../forcing.md#limitations-and-open-issues) |

## Debugging a NaN inside SWAN

Build SWAN with `gfortran` in debug mode and add a per-grid-point NaN check after `WINDP3` in
`SWOMPU`. Do not rely on `-ffpe-trap=invalid`: SWAN produces harmless NaNs in `FAC3WW` and
`URSELL` that trip the trap before the real failure
([swan-runs](../swan-runs.md#swan-quirks-and-workarounds)).
