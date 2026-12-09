---
name: swan-design-waves
description: >-
  Estimate extreme / return-period design wave heights (1-, 10-, 50-, 100-year
  Hs) offshore and nearshore using ERA5 long records, GEV/GPD extreme value
  analysis, selected SWAN storm simulations, and offshore-to-nearshore transfer
  fits. Use when the user asks for return periods, extreme wave statistics, or
  design wave heights at a coastal site or port.
---

# SWAN Design Waves (Return Periods)

End-to-end workflow for offshore and nearshore design wave heights (1-, 10-,
50-, 100-year Hs) using `swanagent.extremes`, `swanagent.transfer`, and
`scripts/design_waves.py`. Inside the `swan-agent` repo, read
`docs/design-waves.md` for method details and caveats before modifying
parameters.

Requires: `python -m pip install -e ".[plot,era5,extremes]"` and a passing
`python -m swanagent doctor`.

If running from outside the `swan-agent` repository, locate `scripts/` first:
- Bash: `SWAN_ROOT=$(python3 -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])")`
- PowerShell: `$SWAN_ROOT = python -c "import swanagent, pathlib; print(pathlib.Path(swanagent.__file__).resolve().parents[2])"`

## Fast Path: Statistics on an Existing Record

If the user already has an hourly/storm Hs time series and only wants extreme
return levels (no SWAN storm transfer):
```python
from swanagent.extremes import analyse
res = analyse(time, hs, periods=(1, 10, 50, 100))
```

## Full Offshore-to-Nearshore Workflow

Before starting multi-hour fetches or batches, confirm with the user:
- Bounding box, offshore reference point (`--lon`, `--lat`), and output points
  in the site template YAML.
- Estimated total runtime (ERA5 record ~45 min + storm batch ~2-5 hours).

### 1. Fetch a Multi-Decade Offshore ERA5 Record
Fetch hourly ERA5 Hs (1979 onward is the satellite era; resumable by year):
```bash
python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 -o rec/
```
Inform the user of the time estimate (~45 min for 47 years with 6 processes).
Finished years are skipped on rerun.

### 2. Offshore Extreme Analysis and Storm Selection
Generate offshore GEV + GPD return levels, a storm catalogue, and per-storm
SWAN requests from a site template (e.g. `examples/pelabuhanratu_design.yaml`):
```bash
python scripts/design_waves.py offshore rec/ --lon LON --lat LAT --template TEMPLATE.yaml -o runs/
```
This writes:
- Offshore return-level figures and statistics (GEV annual maxima + GPD peaks
  over threshold with 90% bootstrap intervals).
- One SWAN request per selected storm (30 largest + directional coverage +
  moderate storms), plus `runs/fetch.sh`, `runs/requests.txt`, and
  `runs/report.sh`.

### 3. Fetch Storm Forcing, Smoke-Test 1 Storm, and Run the Batch
1. **Fetch storm ERA5 forcing** from `runs/fetch.sh`:
   - **Linux / macOS**: `sh runs/fetch.sh`
   - **Windows (PowerShell)**: do not invoke `bash runs/fetch.sh` directly—read
     the `python -m swanagent.fetch ...` commands from `runs/fetch.sh` and run
     them in PowerShell (e.g. loop over non-comment lines with `Invoke-Expression`
     or run them via a short Python snippet).
2. **Smoke-test 1 storm first** before launching all ~38 storms:
   - Run the first request from `runs/requests.txt` into a scratch folder
     (`python -m swanagent request <first_storm.yaml> -o runs/smoke --no-animation --no-3d`).
   - Verify `report.txt` (`PASS`, stationary spin-up `accuracy >= 99.5%`, no dry
     output points) and inspect `hs_map_peak.png` / `hs_map_nested.png` with
     `read_file`.
3. **Run the full storm batch** via `swanagent batch` (resumable; skips
   finished folders):
   ```bash
   python -m swanagent batch runs/requests.txt -o runs/out
   ```
   - Tell the user the runtime estimate (`storms x minutes per storm`, e.g.
     ~2.5 min/storm on 12 threads for a fine port grid -> ~5 h for 38 storms)
     and remind them to keep the machine awake.
   - For multi-hour batches, detach with `Start-Process` (Windows PowerShell)
     or `nohup` (Linux/macOS) and monitor `runs/out/batch.log`.
   - If the user's PC cannot stay awake, offer the optional GitHub Actions
     offload (`docs/site-runs.md`, pushing `runs/` on a `run/<name>` branch).
4. **Check batch health**: inspect `runs/out/batch.log` and individual
   `outcome.json` / `report.txt` files for unconverged stationary spin-ups
   (`accuracy < 99.5%`, which can cause a storm's nested grid to be skipped).
   Note any skipped or warned storms before fitting the transfer.

### 4. Nearshore Transfer Fit and Design Values
Run the transfer fit and nearshore GEV/GPD analysis (matching the command in
`runs/report.sh`):
```bash
python scripts/design_waves.py nearshore runs/ -o runs/results
```

## Inspect and Report

Inspect the generated plots in `runs/results/` (offshore and per-point
return-level plots, transfer scatter plots) with `read_file` before replying,
and read `runs/results/design_hs.md`.

Always report:
- Both **GEV** and **GPD** design Hs values with their **90% confidence
  intervals** for each requested return period and point (noting whether GEV and
  GPD agree within their intervals).
- The **offshore-to-nearshore transfer quality** (R2 and leave-one-out scatter)
  per point, plus any storms that failed or warned during spin-up.
- Key **assumptions and caveats**:
  - ERA5 is treated as offshore truth.
  - Mean sea level unless tide/surge is explicitly included.
  - Stationary climate (no long-term trend).
  - Return periods beyond ~2-3x the record length are extrapolation.
