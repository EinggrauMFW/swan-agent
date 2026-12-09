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
[scripts/design_waves.py](../../../scripts/design_waves.py). Read
[docs/design-waves.md](../../../docs/design-waves.md) for method details and
caveats before modifying parameters.

Requires: `python -m pip install -e ".[plot,era5,extremes]"` and a passing
`python -m swanagent doctor`.

## Workflow

### 1. Fetch a Multi-Decade Offshore ERA5 Record
Fetch hourly ERA5 Hs (1979 onward is the satellite era; resumable by year):
```bash
python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 -o rec/
```
Inform the user of the time estimate (~45 min for 47 years with 6 processes).
Finished years are skipped on rerun.

### 2. Offshore Extreme Analysis and Storm Selection
Generate offshore GEV + GPD return levels, a storm catalogue, and per-storm
SWAN requests from a site template (e.g.
[examples/pelabuhanratu_design.yaml](../../../examples/pelabuhanratu_design.yaml)):
```bash
python scripts/design_waves.py offshore rec/ --lon LON --lat LAT --template TEMPLATE.yaml -o runs/
```
This writes:
- Offshore return-level figures and statistics (GEV annual maxima + GPD peaks
  over threshold with 90% bootstrap intervals).
- One SWAN request per selected storm (30 largest + directional coverage +
  moderate storms), plus `runs/fetch.sh`, `runs/requests.txt`, and
  `runs/report.sh`.

### 3. Fetch Storm Forcing and Run the Storm Batch
1. Execute the ERA5 fetch commands in `runs/fetch.sh`.
2. Tell the user the runtime estimate (`number of storms x minutes per storm`,
   e.g. ~2.5 min/storm on 12 threads for a fine port grid) and remind them to
   keep the machine awake.
3. Run the storm batch via `swanagent batch` (resumable; skips finished
   folders):
   ```bash
   python -m swanagent batch runs/requests.txt -o runs/out
   ```
   For multi-hour batches, detach with `Start-Process` (Windows) or `nohup`
   (Linux/macOS) and monitor `runs/out/batch.log`. Check for any stationary
   spin-up convergence warnings in individual storm reports.

### 4. Nearshore Transfer Fit and Design Values
Run the transfer fit and nearshore GEV/GPD analysis (also recorded in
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
  per point.
- Key **assumptions and caveats**:
  - ERA5 is treated as offshore truth.
  - Mean sea level unless tide/surge is explicitly included.
  - Stationary climate (no long-term trend).
  - Return periods beyond ~2-3x the record length are extrapolation.
