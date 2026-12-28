# SWAN 41.51 Troubleshooting & Operational Notes

## Locating Repo Helper Scripts from Any Workspace
If you are running from outside the `swan-agent` repository (e.g., skills copied to `~/.gemini/config/skills/`), locate the repo root via the installed package:
```bash
# Bash
SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")
```
```powershell
# PowerShell
$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"
```
Then invoke helper scripts as `python "$SWAN_ROOT/scripts/compare_tide.py" ...` (etc.).

## Diagnosing `report.txt` / `outcome.json`

| Symptom | Cause | Fix |
|---|---|---|
| `FAIL` at `request` / `generate` | Invalid or missing YAML key (or bare `name: OFF` parsed as `false`) | Fix the named key in the request YAML; quote strings like `"OFF"` or rename. |
| `FAIL` with `prt_errors` | SWAN rejected the `.swn` setup | Quote the SWAN error from `.prt`, adjust grid/forcing/physics. |
| Windows exit code `3221225781` (`0xC0000135`) or `3221225785` | Missing or incompatible gfortran/OpenMP DLLs next to `swan.exe` | Run `python -m swanagent setup --check`; ask user before `python -m swanagent setup --yes` (or `doctor --fix-dlls`). |
| `accuracy` below `99.5%` | Stationary run or stationary spin-up did not converge | Refine grid or add `numerics: {stat: {mxitst: 50}}`. On design storms, check whether a failed spin-up caused its nest to be skipped. |
| `nest_boundary` `WARN` | Nested edge Hs differs >10% from coarse grid | Ensure nest lies fully inside wet, resolved coarse cells and `time` windows match. |
| `consistency:<spc>` `WARN` | Hs integrated from the `.spc` (plus SWAN's f^-pwtail tail) differs >5% from the table Hs | The tail is already added, so a WARN is real: check the point is wet and the SPEC/TABLE use the same points. |
| `resolution:<spc>` `WARN` | Over 25% of a point's energy is above the top frequency (short local wind sea on fine harbour grids); SWAN only adds it as a tail and does not propagate it | Raise the top frequency for that grid, e.g. `spectrum: {fhigh: 2.0}`, and rerun. |
| Run note `[NOTE OUT OF DATE: ...]` on an obstacle | The obstacle's free-text `note` gives a crest/reflection/transmission that differs from the value used (copied from another variant) | Report the value the run used (the obstacle line above it), and fix the `note` in the request. |
| `prt_warnings` `WARN` ("boundary file exhausted") | Forcing CSV/ERA5/nest file ends before `time.end` | Extend forcing data or shorten `time.end`. |
| `obstacle:<name>` `WARN` | Breakwater had no visible effect on Hs | Line likely missed wet grid lines or sat in dry cells; inspect `obstacles_zoom.png` and bathymetry. |
| Point returns `NaN` / dry | Output point lands on a dry cell at current resolution | Check depth on `hs_map_peak.png` / GMRT coastline; nudge point seaward or refine + apply `bathymetry.edits` (`osm-land`). |

## SWAN 41.51 Quirks (Handled Automatically by `swanagent`)
- **Zero wind + quadruplets**: SWAN stops if `QUAD` is active with zero wind; the builder turns `QUAD` off automatically.
- **Courant > ~10 in non-stationary runs**: SWAN refuses its default higher-order S&L scheme (checked at the lowest computed frequency, 0.03 Hz by default: about 26 m/s in deep water); the builder makes the same check, switches to `PROP BSBT` and logs an `assumption:` line. Use a shorter `time.step` to keep the higher-order scheme.
- **Obstacles on grid lines**: SWAN applies transmission twice along a grid line (`0.2 -> 0.04`); the builder nudges corners a quarter-cell off grid lines.
- **Diffraction instability**: `diffraction: true` automatically adds smoothing (`DIFFRAC 1 0.2 n 1`) and stationary under-relaxation (`NUM STOPC STAT 50 0.01`). Keep cells `L/10` to `L/5` near breakwater tips.
- **`SETUP` restrictions**: Works with serial and OpenMP on Cartesian regular/curvilinear grids only (SWAN stops before computing on spherical grids, switches it off on unstructured meshes, and refuses it under MPI). The manual does not support OpenMP either; four cases gave identical results on 1 to 8 threads, and the report carries a note.
- **`SETUP` run FAILs with NaN**: check the deck for bare `TRIAD` or `TRIAD DCTA`. SWAN 41.51 can spread NaN when setup floods a dry point, even on one thread. Rebuild the request with `triad: true` or use `TRIAD LTA` in a raw deck. Check the report for the method. Nearshore Hs and periods may change. See `docs/kb/coastal-structures.md`.
- **Hs = 0 everywhere but SWAN "normal end"**: a `nan` in an input (e.g. a TPAR boundary file) or
  NaN from the mud model. The report now FAILs this as `no_waves`. Causes fixed in the builder:
  ERA5 cells without a peak period (shallow seas such as the Java Sea; filled from the mean
  period) and a mud layer much thicker than the water (capped by `mud.max_fraction`).
- **Defaults changed in 41.45 (still in 41.51)**: Plain `GEN3` is Westhuysen, wind drag is `WU` and `TRIAD` is DCTA (41.41 used Komen, the Zijlema 2012 drag fit and LTA), which explains expected `WARN` diffs against legacy 41.41 reference outputs in Haringvliet benchmarks.

## Copernicus CDS (`era5-spectra`) Operational Limits
- Requires `pip install -e ".[spectra]"` and the user's own CDS key in `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc`) or `CDSAPI_KEY`. Never ask for the key in chat and never print `~/.cdsapirc`.
- CDS `era5-complete` allows **only one queued request per account** and queues for hours (tape archive).
- Always run `python -m swanagent.fetch era5-spectra ...` in the background; it chunks requests, keeps one job queued, and re-attaches on rerun.
- Compare parametric vs 2D spectral runs with `python scripts/compare_spectra.py --era5 data/era5.nc --spectra data/spec.grib --bbox LON0 LAT0 LON1 LAT1 --param-run RUN_A --spectra-run RUN_B -o out/`.
