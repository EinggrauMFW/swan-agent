# Design wave heights (return periods)

`swanagent.extremes` estimates the wave height that is exceeded on average once every T
years (1, 10, 50, 100 ...) from a long record, with confidence intervals and a
return-level plot. `swanagent.transfer` and `scripts/design_waves.py` carry offshore
design values to nearshore points through SWAN without running SWAN for decades.

## Methods

| | annual maxima + GEV | peaks over threshold + GPD |
|---|---|---|
| sample | the largest Hs of each year (years with at least 80 % of hours) | independent storm peaks above a threshold; peaks closer than 48 h below the threshold are one storm |
| threshold | none | set so that on average 3 storms per year exceed it (`--rate`); `threshold_stability()` shows how the 100-year value moves with 1.5 to 8 storms/yr |
| fit | maximum likelihood, started from L-moments, shape limited to +-0.5 | same |
| intervals | 90 % nonparametric bootstrap (1000 resamples) | same, storm count resampled as Poisson |

Return period = mean time between exceedances. For the GEV the annual-maximum
probability is converted with `F = exp(-1/T)`, so both methods answer the same question and
the 1-year value exists (it is the level reached in about 63 % of years). Above 10 years
the two conventions differ by under 1 %.

Use both: when GEV and GPD agree within their intervals the answer is not an artefact of
the method. Values beyond about 2 to 3 times the record length are extrapolation; the
report says so.

```python
from swanagent.extremes import analyse, to_text, return_level_plot
res = analyse(time, hs, periods=(1, 10, 50, 100))
print(to_text(res)); return_level_plot(res, "rl.png")
```

## Offshore to nearshore: storm-event transfer

SWAN for 47 years of hours at the Pelabuhan Ratu nested grid would take about 400 000
CPU-minutes. Instead:

1. **Record.** `python -m swanagent.fetch era5-record --bbox ... --start 1979 --end 2025 -o rec/`
   reads hourly ERA5 Hs in a small box straight from the ARCO-ERA5 chunks on Google Cloud
   (one global field per hour, so about 130 hours/s; several processes can share the work,
   each year is one file and finished years are skipped). 1979 on: before the satellite
   era ERA5 waves are less reliable.
2. **Catalogue and selection.** `scripts/design_waves.py offshore` fits the offshore cell,
   lists every independent storm above the 90th percentile with its ERA5 peak period,
   direction and wind, and selects storms for SWAN: the 30 largest, up to 8 more so every
   direction band has at least two, and 4 moderate ones (`swanagent.transfer.select_storms`).
   The direction bands are 5 bins with about equal storm counts, taken from this record's
   storm directions (`--n-bins`; unwrapped at the largest empty arc, so a sector across north
   works). `--dir-bins 150,195,215,235,255,300` gives fixed edges instead (these were the
   hard-coded Pelabuhan Ratu bins before 2026-12-11). The bins used are printed and saved in
   `results/offshore.json`.
   Each becomes a request from a template (36 h before the offshore peak to 12 h after,
   ERA5 wind and boundary waves, nested harbour grid) plus `requests.txt`, `fetch.sh` and
   `report.sh` (plain command lines that run in PowerShell, cmd or bash).
3. **SWAN, on your machine.** Run the lines of `runs/fetch.sh` (ERA5 for each storm window),
   then `python -m swanagent batch runs/requests.txt -o runs/out`, in the background for a
   long list (README, "Long and many runs"). Rerunning the same command skips the storms
   that finished. Optional: push the folder as `runs/` on a `run/<name>` branch for the
   GitHub site-run workflow instead (docs/site-runs.md).
4. **Transfer and nearshore statistics.** `scripts/design_waves.py nearshore runs/ -o runs/results`
   (the line in `report.sh`) takes the storm-peak Hs at every output point, fits per point
   `log Hs_near = a + b log Hs_off + c log Tp + d cos(dir) + e sin(dir)` (fewer terms with
   few storms), reports R2 and leave-one-out scatter, pushes every catalogue storm through
   the fit and runs GEV and GPD on the nearshore storm peaks
   (`swanagent.transfer.nearshore_extremes`). A regression prediction is smoother than the
   real storm-to-storm response, so the predictions alone bias the extremes low (at the
   Pelabuhan Ratu port the largest simulated storm, 2.2 m, sat above the scatter-free
   100-year value of 1.8 m). Every storm therefore gets a random multiplicative error with
   the leave-one-out scatter: central values are fitted to 50 pooled noisy copies of the
   record, intervals come from a bootstrap over years (GEV) or storms (GPD) with new errors
   each time, centred on the pooled value.

Outputs in `runs/results/`: `offshore_return_levels.png`, `offshore.txt/json`,
`return_levels_<point>.png`, `transfer_fit.png`, `design_hs.md/csv`, `design.json`.

## Assumptions to keep in mind

- ERA5 is the truth offshore. ERA5 tends to underestimate the highest sea states (a few
  to 10 % in published altimeter comparisons); no correction is applied here.
- Water level: optional (next section). Without it the storms run at mean sea level.
  Points in less than ~10 m of water are depth-limited and sensitive to the water level.
- The fit is extrapolated for offshore storms larger than the largest simulated one
  (the report gives the simulated Hs range).
- Storms are independent if separated by 48 h below the threshold; a swell train that
  lasts longer counts once.
- No climate trend: the 1979-2025 climate is assumed stationary.

## Run time

On a desktop with OpenMP (12 threads) a storm on the bay grid with a harbour nest takes a
few minutes; the 38 Pelabuhan Ratu storms on the 7 m port grid take about 5 hours.
`--jobs 2` or `3` often finishes a list sooner than one run at a time on all cores.

Optional, on GitHub Actions: each storm run (2 days, bay grid plus harbour nest) is one job of roughly 5 to 10 minutes
on a 4-core runner, plus a few minutes of shared set-up. 40 storms are about 300 to 400
runner-minutes. Standard runners are free for public repositories; on a private
repository that comes out of the account's monthly quota (2000 minutes on GitHub Free).
At most 20 jobs run at once on a free account.

## Pelabuhan Ratu: corrected port point (Dec 2026)

The `PRATU_PORT` point of the runs before December 2026 (106.535E, 6.9997S, ~20 m) lies
about 1.3 km south-west of the PPN Palabuhanratu fishing port, in open water. The design
storms were run again (branch `run/pratu-design-ppn`) with `PRATU_PORT` 200 m off the real
entrance (106.5400E, 6.9885S, ~11 m) and the old point kept as `PRATU_OLD`:

| point | T (yr) | GEV (90 %) | GPD (90 %) |
|---|---|---|---|
| PRATU_OLD (old position) | 100 | 2.26 (2.09-2.49) | 2.42 (2.27-2.63) |
| PRATU_PORT (corrected) | 10 | 1.75 (1.66-1.84) | 1.83 (1.74-1.92) |
| PRATU_PORT (corrected) | 50 | 1.93 (1.80-2.10) | 2.05 (1.93-2.21) |
| PRATU_PORT (corrected) | 100 | 1.99 (1.84-2.20) | 2.13 (1.98-2.31) |

`PRATU_OLD` reproduces the earlier 2.3-2.4 m; the 100-year Hs off the real entrance is
about 12 % lower, 2.0-2.1 m. Inside the port (docs/coastal.md), the 11 Mar 2024 swell gives
1.88 m off the entrance and 0.17 m in the west basin with a +3 m crest (0.34 m at +2 m,
0.10 m at +4 m). Scaling those ratios to the 100-year entrance value gives roughly 0.2 m in
the west basin (0.1-0.4 m over the crest range); transmission over the crest grows faster
than linearly with Hs, so this is a lower-end estimate until a port-grid storm run is made.
## Tide and storm surge in the design storms

Each storm can be run at the still water level it really met, and the design values then
carry the joint occurrence of waves and water level.

**Data.**
- *Tide*: tidal constituents fitted (utide, with nodal corrections) to a year of hourly
  NOAA STOFS-2D-Global harmonic tide at the site (`python -m swanagent.tide --kind htp`,
  public S3, no key). The fit then predicts the tide for any date from 1979 on.
  `waterlevel.fit_tide` refits without days that do not fit (in 2024, 17 days of STOFS
  files in May carry a broken tide).
- *Surge and mean sea level*: the GTSM reanalysis (Deltares Global Tide and Surge Model
  forced by ERA5, 1950-2024) on the Copernicus CDS, `python -m swanagent.fetch gtsm`
  (CDS key needed; see `swanagent.gtsm`). Daily maxima of total water level and surge for
  the 46 years take about an hour. The hourly global files take about 50 minutes **each**
  in the CDS queue, so use them only for a few check months. The fetch keeps only the
  stations inside the box, one small `.npz` per request, and resumes where it stopped.

**Steps.** These run locally; the GitHub site-run workflow is optional.

```
python -m swanagent.tide --bbox 106.45 -7.05 106.6 -6.95 --start 2024-01-01 --end 2024-12-31T23 --kind htp -o tide/htp_2024.nc
python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg daily_maximum --start 1979 --end 2024 -o gtsm/
scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon 106.54 --lat -6.9885
#   -> runs/wl/<storm>.csv, water_level: {series} in every request, columns wl* in the catalogue,
#      runs/results/water_levels.md/json, still_water_level_return_levels.png
(run the storms)
scripts/design_waves.py nearshore runs/ -o runs/results --msl-runs old_runs/ --baseline old_design.json
```

Each storm's level is the highest still water level within 3 h of the offshore peak. Where
GTSM hourly data were fetched, that level is the GTSM total. Elsewhere it is the harmonic
tide, plus that year's mean sea level, plus the day's maximum surge. Storms after 2024
get the tide and the 2024 mean sea level. The SWAN runs read an hourly series that is the
same over the whole grid: at the storm peaks the 8 GTSM stations in the Pelabuhan Ratu box
differ from the port station by at most 9 cm (median 1 cm).

**Transfer.** With `--msl-runs` (the same storms run at mean sea level), the transfer is
fitted to the mean-sea-level runs. The water level response `Hs_with / Hs_msl = exp(k wl)`
is measured on the pairs, so it cannot be confused with other differences between storms.
Without pairs, `wl` is a term of the regression. On the Pelabuhan Ratu storms that
regression term came out at +9 % per 0.5 m at the port (+-4 %). The pairs showed it was
spurious: storm by storm, the tide changed the port Hs by less than 1.5 %. Use pairs when
you can. `--keep-swan-level` re-assigns the full levels (tide + surge + MSL) to the
catalogue after the runs are done. It keeps what SWAN saw in column `wl_swan` for the fit.

### Pelabuhan Ratu result (Dec 2026)

Run branch `run/pratu-design-wl`: the 38 design storms of `run/pratu-design-ppn` again,
each with its tide (STOFS harmonic tide, 2024 fit). GTSM surge and mean sea level were
fetched on `run/pratu-gtsm`.

| | |
|---|---|
| tide | mixed, mainly semidiurnal (form factor 0.56): M2 34 cm, K1 17 cm, S2 14 cm, O1 10 cm; spring range ~1 m |
| tide levels (m, GTSM datum = MSL 1986-2005, 2024 MSL +0.14) | HAT +0.99, MHWS +0.62, MSL +0.14, MLWS -0.34, LAT -0.56 |
| surge (GTSM, 1979-2024) | small: median 6 cm at storm peaks, largest daily maximum 16 cm |
| storm-peak still water level, 800 storms | median +0.38 m, 10-90 % +0.14 to +0.70 m, max +1.06 m |
| extreme still water level at the port | 10-yr +1.03 to +1.05 m, 100-yr +1.07 m (GEV/GPD; 90 % +1.05 to +1.09) |
| effect on storm-peak Hs (paired runs) | -1 % to +1.5 % per storm; fitted response +0.1 % per +0.5 m at PRATU_PORT, at most +0.2 % at any point |
| **port 100-yr Hs (PRATU_PORT)** | **1.99 m (GEV) / 2.13 m (GPD), unchanged from the MSL runs**; with every storm at MHWS also unchanged |

The design Hs off the port entrance (~11 m deep, Hs about 2 m) does not depend on the
water level. The waves there are not depth-limited, and a 1 m tide changes the depth by
less than 10 %. Water level matters where the water is shallow: inside the port basins
(2-3 m) and for crest freeboard, overtopping and run-up. Use the still-water levels above
for those. Add the wave setup on top of them; these runs do not include it.

Caveats: the two tide models disagree. At the port, the GTSM tide is ~17 % larger than
the STOFS tide and ~40 min later; the daily highest levels agree within 6 cm RMS. No tide
gauge record was used. The GTSM datum includes sea-level rise since 1986-2005 (+0.10 m
from the 1980s to 2024). The still-water statistics of a tide-dominated record are
close to HAT plus the largest surge, and depend little on the fit.

![Storm-peak Hs with the tide against the same storm at mean sea level](figures/pratu_water_level_response.png)

![Extreme still water level at the port, GTSM daily maxima 1979-2024](figures/pratu_still_water_level.png)
