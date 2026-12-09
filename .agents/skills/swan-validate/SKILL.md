---
name: swan-validate
description: >-
  Validate SWAN wave model runs against IMOS satellite altimetry (and ERA5
  forcing), synthetic coastal benchmarks (breakwater transmission/reflection,
  diffraction, wave setup), or the official SWAN test-bench cases. Use when the
  user asks how accurate a run is, wants satellite validation, or wants to run
  SWAN verification benchmarks.
---

# SWAN Model Validation & Benchmarks

Use this skill to score the accuracy of a completed SWAN run or verify the
SWAN installation against analytical and field benchmarks. Always use
`python -m swanagent ...` (`python3` on Linux/macOS).

## 1. Satellite Altimetry Validation (Real Sites)

Applies to lon/lat (`coordinates: spherical`), time-varying runs with `map: true`.
Read [docs/validation.md](../../../docs/validation.md) for full details.
Requires `pip install -e ".[validate,plot,era5]"`.

```bash
python -m swanagent validate RUNDIR --era5 auto
```
- Multiple consecutive runs (e.g. a 3-month hindcast) can be scored together:
  ```bash
  python -m swanagent validate runs/jan runs/feb runs/mar -o runs/q1_check --title "Q1" --era5 auto
  ```
- For offline/repeated scoring, save altimetry first with
  `python -m swanagent.fetch altimetry --bbox ... --start ... --end ... -o alt.csv`
  and pass `--obs alt.csv`.

### What to Inspect and Report
1. Read `RUNDIR/validation/altimetry.md` (and `stats.json` if needed).
2. Inspect `RUNDIR/validation/altimetry_scatter.png`,
   `altimetry_tracks.png`, and `altimetry_passes.png` with `read_file`.
3. Report:
   - Bias, RMSE, scatter index (SI), Pearson r, and symmetric slope for SWAN
     and (with `--era5 auto`) for ERA5 at the same co-located points.
   - **Number of satellite passes and points**: state clearly that points along
     one pass are correlated; a 1-week run on a ~1 deg domain often has only
     1-3 passes (indicative only), whereas a month or more gives a firm skill
     score.
   - **Coastal caveat**: points within 15 km of the coast (`--min-coast-km`)
     and within the first 12 h (`--spinup`) are excluded from scoring, so
     altimetry validates offshore/bay skill, not inside a harbour.
   - Acknowledge IMOS when presenting altimetry results ("Data was sourced from
     Australia's Integrated Marine Observing System (IMOS)").

## 2. Synthetic Coastal Physics Verification

Verify breakwater transmission, reflection, diffraction, and wave setup against
textbook analytical solutions (~5 min):
```bash
python scripts/validate_coastal.py -o runs/coastal
```
Read the summary output and inspect the generated figures in `runs/coastal/`
with `read_file`. Reference: [docs/coastal.md](../../../docs/coastal.md).

## 3. Official SWAN Test-Bench Suite

Requires `SWAN_REPO` pointing to a local directory containing the SWAN
test-case tarballs (`refrac.tar.gz`, `shoal.tar.gz`, `slancur.tar.gz`,
`ring.tar.gz`, `haringvliet.tar.gz`, `f32harin.tar.gz`, not committed to the
repo). Runs 12 cases (~8 min):
```bash
SWAN_REPO=/path/to/tarballs python -m swanagent bench -o runs/bench
```
(PowerShell: `$env:SWAN_REPO="C:\path\to\tarballs"; python -m swanagent bench -o runs/bench`)

- Inspect `runs/bench/report.txt` and `bench_analytic.png` /
  `bench_measured.png` with `read_file`.
- Expected baseline on SWAN 41.51: 10 PASS, 2 WARN, 0 FAIL (the two Haringvliet
  field cases warn against legacy 41.41 reference outputs due to 41.51 default
  `GEN3`/`TRIAD` changes, while remaining within 25% of buoy measurements). See
  [docs/benchmarks.md](../../../docs/benchmarks.md).
