---
name: swan-wave-model
description: Run a SWAN spectral wave model from a plain-language request (site, depth, waves, wind, output points) and report Hs, period and direction. Use for wave modelling, nearshore wave transformation or SWAN benchmark runs.
---

# SWAN wave modelling

Uses the `swan-agent` Python package (https://github.com/EinggrauMFW/swan-agent):
swangen writes the SWAN command file, swan_runner runs SWAN 41.51, swancheck checks the run.

## Setup (once per machine)

```bash
swanagent --help >/dev/null 2>&1 || pip install "git+https://github.com/EinggrauMFW/swan-agent"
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
2. Preview without running: `swanagent spec REQUEST.yaml -o /tmp/spec`
   (prints the spec and the builder's assumptions).
3. Run: `swanagent request REQUEST.yaml -o RUNDIR` (the folder is emptied first).
4. Read `RUNDIR/report.txt` (or use `--json`). Status is PASS, WARN or FAIL:
   - FAIL at `request`/`generate`: fix the YAML (the message names the key).
   - FAIL with `prt_errors`: SWAN refused the setup; quote the error and adjust.
   - `accuracy` below 99.5%: not converged; refine, or add `numerics: {stat: {mxitst: 50}}`.
5. Report to the user: Hs, period (TPS = smoothed peak, Tm01 = mean) and direction at each
   point, max Hs along transects/map and where, plus the assumption lines. Give the run folder path.

## Other entry points

- Full swangen spec: `swanagent run SPEC.yaml -o RUNDIR --inputs DIR`
- Existing .swn: `swanagent swn FILE.swn -o RUNDIR --inputs DIR`
- Benchmarks: `SWAN_REPO=DIR swanagent bench -o RUNDIR` (12 runs, ~8 min; DIR holds the
  SWAN test-case tarballs)

## Limits

The simple request format is cartesian and stationary only. Real sites in lon/lat with
time-varying ERA5 wind and boundary waves need a full swangen spec built with the providers
in `swanagent.providers` (`ElevationGrid`, `ERA5WindFile`, `ERA5BoundaryTPAR`; install with
`pip install "swan-agent[era5]"`). Not covered: nesting, obstacles, wave setup, vegetation,
WAVEWATCH III 2D boundary spectra. Say so if asked and offer a synthetic or file-based setup.
