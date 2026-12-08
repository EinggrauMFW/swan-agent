# Checking a run against satellite altimetry

`swanagent validate` measures a site run's wave-height accuracy where there is no buoy.

```bash
pip install "swan-agent[validate,plot]"            # xarray + netCDF4; add [era5] for --era5 auto
swanagent validate runs/pratu --era5 auto          # -> runs/pratu/validation/
swanagent validate runs/jan runs/feb runs/mar -o runs/q1_check --title "Q1"   # several runs together
python -m swanagent.fetch altimetry --bbox 105.8 -7.7 106.9 -6.8 --start 2024-03-01 --end 2024-04-01 -o alt.csv
swanagent validate runs/pratu --obs alt.csv        # offline, from a saved CSV
```

## Data

IMOS Surface Waves "Wave-Wind-Altimetry-DM00" (Ribal & Young 2019, updated): every radar
altimeter since 1985 (Jason-1/2/3, Sentinel-3A/3B, Sentinel-6A, SARAL, CryoSat-2, CFOSAT,
HY-2/2B, SWOT, ENVISAT, ERS, TOPEX, GFO, GEOSAT). One record per second (about 6-7 km along
the track) with Ku-band Hs calibrated against buoys (`SWH_KU_CAL`), a quality flag, the
distance to the coast and the depth. Public, anonymous on AWS S3
(`s3://imos-data/IMOS/SRS/Surface-Waves/Wave-Wind-Altimetry-DM00/<MISSION>/<20° block>/`),
one netCDF per mission and 1x1 degree tile (a few hundred kB, whole mission history), so a
small domain costs a few MB. Files are cached in `~/.cache/swanagent/altimetry`
(`SWANAGENT_CACHE`). It is delayed-mode: the newest months can be missing. Licence CC BY 4.0;
acknowledge "Data was sourced from Australia's Integrated Marine Observing System (IMOS)".

## Method

1. Points inside the run's map box and period, from the missions flying then.
2. Each point gets model Hs bilinearly in space and linearly in time between map outputs.
   With nests, the finest grid that holds the point wins. A point next to a dry cell gets none.
3. A point is scored when its quality flag is 1 (good; `--qc 1,2` adds "probably good"),
   it is at least 15 km from the coast (`--min-coast-km`), and it falls after the first
   12 h of the run (`--spinup`). Near-coast points are kept, drawn grey and scored apart as
   "not trusted": altimeter echoes are contaminated by land within roughly 10-20 km, and
   the model's coast is coarse there too.
4. Statistics: bias = mean(model - altimeter), RMSE, scatter index SI = RMSE / mean
   altimeter Hs, Pearson r, symmetric slope sqrt(sum m² / sum o²); overall, per mission and
   per pass. With `--era5` the ERA5 Hs that drives the boundary is scored at the same points.

Points on one pass are one second apart and strongly correlated: 15 points from 2 passes
are closer to 2 samples than to 15. A small domain (1°) sees roughly one usable pass every
2-4 days, so a one-week run gives an indication and a month or more gives a number.
Typical skill of a good regional wave model against altimetry is SI 0.10-0.20 and
|bias| under 0.2 m.

## Outputs (`validation/`)

| file | content |
|---|---|
| `altimetry.md` | summary table (SWAN, ERA5, near-coast), per-pass table, excluded counts |
| `stats.json` | the same numbers, plus per mission |
| `colocated.csv` | every altimeter point: time, mission, pass, lon/lat, Hs, flag, distance to coast, model Hs, ERA5 Hs, used or why not |
| `altimetry_obs.csv` | the raw altimeter points in the box (reuse with `--obs`) |
| `altimetry_scatter.png` | model vs altimeter (and ERA5 vs altimeter), coloured by mission |
| `altimetry_tracks.png` | tracks on the domain, scored points coloured by model - altimeter |
| `altimetry_passes.png` | Hs along each scored pass: altimeter dots, SWAN line, ERA5 dashed |
