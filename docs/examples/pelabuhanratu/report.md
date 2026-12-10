---
title: "Pelabuhan Ratu, West Java: waves, design storms, water levels, wave energy and coastal impact"
subtitle: "Example site report from swan-agent (model results, not yet checked against local measurements)"
date: "10 December 2026"
---

**Status.** Draft model study. No wave buoy or tide gauge record at the site was used, and
no engineer has reviewed the numbers. Every value below carries a source tag such as [S4];
the list in section 7 gives the file each tag points to.

## 1. Key numbers

| Quantity | Value | Source |
|---|---|---|
| Offshore Hs, 100-yr (ERA5 cell 7.75S 106.25E, 1979-2025) | 4.79 m GEV (90%: 4.16-5.44) / 4.69 m GPD | [S3] |
| Port entrance Hs (`PRATU_PORT`, 200 m off PPN Palabuhanratu, ~11 m deep), 10-yr | 1.75 m GEV / 1.83 m GPD | [S4] |
| Port entrance Hs, 100-yr | 1.99 m GEV (1.84-2.20) / 2.13 m GPD (1.98-2.31) | [S4] |
| Largest port Hs among the 37 SWAN storm runs | 1.92 m (storm of 30 Nov 2017, offshore 5.30 m) | [S5] |
| Effect of tide and surge on 100-yr Hs at all nine output points | below 1% (rounds to 0% in the table) | [S4] |
| Extreme still water level at the port, 100-yr | +1.07 m (GEV 90%: +1.05 to +1.09) above MSL 1986-2005 | [S6] |
| Tide levels (same datum) | HAT +0.99, MHWS +0.62, MSL 2024 +0.14, LAT -0.56 m | [S6] |
| Largest daily surge, GTSM 1979-2024 | 0.16 m (15.5 cm, 2007) | [S7] |
| Model skill offshore, Jan-Mar 2024 altimetry (274 points) | bias +0.03 m, RMSE 0.24 m, SI 0.14, r 0.91 | [S2] |
| Mean wave power offshore (ERA5 cell 7.50S 106.25E, 1979-2025) | 19.0 kW/m; 167 MWh/m per year; monthly means 12.7 (Dec) to 27.9 (Jul) kW/m | [S12] |
| Mean wave power off Ujung Genteng (29 m deep) / at Cimaja (26 m) | 16.4 kW/m (0.86 of offshore) / 3.7 kW/m (0.20) | [S13] |
| Potential longshore drift, north shore (Cisolok to the town) | mostly 0.9-1.5 million m3/yr eastwards (Kamphuis; CERC 0.3-1.4), up to 3 million west of Cisolok | [S14] |
| Potential longshore drift, east shore (Cimandiri to the town) | 0.5-1.1 million m3/yr northwards | [S14] |
| Where the drift meets | the PPN fishing port corner (station S022, 106.541E 6.990S): net drift near zero, both sides feed it | [S14] |
| Overtopping of the PPN west breakwater, 100-yr Hs at +1.07 m | 1.6 l/s per m (design approach; mean 0.6) vs 1 l/s per m for boats behind; met with a crest of about +3.1 m. Crest +3.0 m is a guess | [S15] |

*Table 1. Key numbers. Hs is significant wave height; return periods are mean times between exceedances.*

## 2. Site and question

Pelabuhan Ratu bay faces the Indian Ocean on the south coast of West Java. Its storms come from two directions: south swell (160-200 deg, Tp 16-19 s) and west
monsoon wind sea (270-280 deg, Tp 9-11 s) [S10]. The bay is deep (961 m at BAYCENTRE), and in
the March 2024 swell that point kept 80% of the offshore Hs (3.36 of 4.20 m) [S1]. Most of
the loss comes between there and the fishing port of PPN Palabuhanratu (about 106.542E,
6.989S) and the surf beaches of Cimaja and Cisolok. This report answers three questions for the port:
how high the waves are in a large swell, how high they get once in 10 or 100 years, and how
high the sea stands during those storms.

## 3. Model set-up

SWAN 41.51, run through swan-agent on spherical grids covering 105.8-106.9E, 7.7-6.8S
[S1, S10]. Depths come from GMRT v4.5.1. Wind and offshore wave boundaries come from ERA5:
hourly 10 m wind and parametric spectra (Hs, peak period, direction, spreading; JONSWAP
shape) on the south, east and west sides [S1].

- **March 2024 hindcast.** One grid at 0.005 deg (~550 m), 20 min steps, 8-14 Mar 2024 with
  the first day as spin-up; GEN3 Van der Westhuysen, depth-induced breaking, JONSWAP
  friction, triads; no tide [S1].
- **Design storms.** A bay grid at 0.01 deg (~1.1 km) with a harbour nest at 0.0015 deg
  (~165 m). 37 storms from an 800-storm ERA5 catalogue, each run for 48 h, then a per-point
  transfer (log Hs nearshore against offshore Hs, Tp and direction) and GEV and GPD fits
  with 90% bootstrap intervals that include the transfer scatter [S4, S9, S11].
- **Water levels.** Each storm was run again with its own still water level: STOFS
  harmonic tide (2024 fit), GTSM surge and GTSM mean sea level [S6, S9].

## 4. Results

**March 2024 swell.** Offshore Hs peaked at 4.20 m at 23:00 UTC on 11 Mar (ERA5: 3.8 m).
The swell reached the old port point at 1.79 m an hour later, Cimaja at 1.65 m and Cisolok
at 1.13 m, about 40%, 40% and 27% of the offshore value [S1]. Figure 1 shows the field at
the peak; the port marker there is the old `PRATU_PORT`, 1.3 km south-west of the fishing
port (moved in December 2026, [S10]).

**Check against satellites.** Over January to March 2024, 274 altimeter points from 33
passes lie at least 15 km from the coast. SWAN scored bias +0.03 m, RMSE 0.24 m and scatter
index 0.14; the ERA5 forcing scored bias -0.05 m and SI 0.16 [S2]. Both underestimated the
large swell of 8-9 Mar, when the altimeters read 3.0-3.9 m, by about 0.5 m (Figure 2, [S2]).

**Design wave heights.** Table 2 gives the return levels with tide and surge included.
At the port entrance the transfer from offshore has 14% leave-one-out scatter,
against 3-14% at the other points [S4]. The fitted tail is bounded (GEV shape -0.27 [S5]), so the 100-yr value is
only 4% above the largest SWAN storm peak of 1.92 m (Figure 3, [S5]).

| Point | 1-yr | 10-yr | 100-yr (90% interval) |
|---|---|---|---|
| OFFSHORE | 3.71 | 4.34 | 4.88 (4.37-5.40) |
| BAYCENTRE | 2.55 | 3.08 | 3.56 (3.20-4.04) |
| PRATU_PORT | 1.30 | 1.75 | 1.99 (1.84-2.20) |
| CIMAJA | 1.62 | 1.94 | 2.14 (2.02-2.29) |
| CISOLOK | 1.20 | 1.43 | 1.59 (1.48-1.73) |

*Table 2. Hs (m), GEV on annual maxima, tide and surge included. GPD values are within
0.15 m of these at every point and return period [S4]. OFFSHORE is the SWAN output point at
106.25E 7.55S; at 100 years it sits 0.09 m above the ERA5-cell value in Table 1 [S3, S4].*

**Water levels.** The tide is mixed and mainly semidiurnal (form factor 0.56; M2 34 cm,
K1 17 cm). At the 800 storm peaks the still water level had a median of +0.38 m and a
maximum of +1.06 m, of which surge was 6 cm at the median [S6]. The 100-yr level is
+1.07 m (Figure 4, [S6]). Run storm by storm, tide and surge changed peak Hs by -1% to +1.5%, so the design Hs in Table 2 does not depend on the water level [S9].
The port entrance is about 11 m deep, and the waves there are not depth-limited.

**Inside the fishing port.** In the 11 Mar 2024 swell, with 1.88 m outside, the west
basin (3 m deep) received 0.34, 0.17 and 0.10 m for breakwater crests at +2, +3 and +4 m;
without the breakwater it would receive 1.60 m. The east basin stayed near 0.09 m [S8].

**Wave energy resource.** Offshore, the mean wave power over 47 years of 3-hourly ERA5 is
19.0 kW/m (median 16.4, P90 33.0 kW/m), 167 MWh/m per year [S12]. It peaks in the
south-east monsoon: July averages 27.9 kW/m and December 12.7 kW/m, and single years range
from 19 to 43 kW/m in July [S12]. Annual means vary little (coefficient of variation 0.09,
15.8 kW/m in 1986 to 22.2 kW/m in 2000) [S12]. Sea states of Hs 1.5-3 m and Te 8-12 s
carry 70% of the energy, and 77% comes from 169-214 deg, the south swell [S12] (Figure 5).
Run through 77 stationary SWAN sea states that hold 99% of the offshore energy, the power
stays high on the open coast and falls inside the bay (Table 3, Figure 6) [S13]. The bay
is sheltered from the south swell: even at 960 m depth BAYCENTRE gets half the offshore
power, and its seasons are flat because the west monsoon waves of December to February
enter the bay directly [S13].

| Point | Depth (m) | Mean P (kW/m) | DJF | MAM | JJA | SON | MWh/m/yr |
|---|---|---|---|---|---|---|---|
| OFFSHORE | 1026 | 19.1 | 13.2 | 16.8 | 26.8 | 19.3 | 167 |
| UJUNGGENT | 29 | 16.4 | 12.4 | 15.0 | 21.8 | 16.2 | 144 |
| BAYCENTRE | 960 | 9.8 | 10.0 | 9.4 | 10.8 | 8.9 | 86 |
| CIMAJA | 26 | 3.7 | 4.3 | 3.8 | 3.7 | 3.2 | 33 |
| CISOLOK | 10 | 2.8 | 2.9 | 2.7 | 2.9 | 2.6 | 24 |

*Table 3. Mean omnidirectional wave power, ERA5 1979-2025 transferred with 77 stationary
SWAN sea states on the ~1.1 km bay grid, no local wind [S13].*

**Coastal impact.** *Longshore transport.* Forty-five stations, 1 km apart on the 10 m
contour of the 165 m harbour grid, follow 45 km of coast from west of Cisolok round the bay
head to the south-east shore (Figure 7) [S14, S16]. The same 77 sea states, rerun with
these stations, carry the 47-year record to each one. Grain size (0.3 mm), beach slope
(1:20) and berm height (+2 m) are GUESSED: no sediment samples or beach profiles were used
[S14]. The south swell reaches the north shore at an angle and drives sand east, from
Cisolok past Cimaja towards the town, at a potential of mostly 0.9-1.5 million m3 per year
(Kamphuis; CERC up to a quarter lower, and lower still where the coast turns). On the east shore, from the Cimandiri mouth and the PLTU harbour, the
drift runs north towards the town at 0.5-1.1 million m3 per year (Table 4) [S14]. The two
meet at the corner where the PPN fishing port sits (S022, net 0.05 million m3/yr): the
model puts the bay's drift convergence at the port, which fits the siltation of its basins
[S8, S14]. The drift is one-way along most of each shore (gross within 15% of net), it is
strongest in June on the north shore and in January on the east shore, and it varies by
about 15% from year to year [S14]. One-line theory turns these gradients into shoreline
change rates of tens of metres per year (Figure 7). Those are potential rates for a beach
of unlimited sand; the bay's beaches are not moving that fast, which says the real
transport is limited by sand supply and by rocky stretches. Read the figure for the
pattern (where sand would collect, at the port corner and east of Cisolok), not the rate.

| Station | Where | Coast faces (deg) | Net Kamphuis | Net CERC |
|---|---|---|---|---|
| S001 | west of Cisolok | 148 | +2.51 | +2.79 |
| S011 | Cisolok | 183 | +1.35 | +1.11 |
| S014 | Cimaja | 189 | +1.55 | +1.39 |
| S021 | town beach, west of the port | 208 | +1.06 | +0.93 |
| S022 | PPN fishing port | 239 | +0.05 | +0.04 |
| S024 | south of the port | 281 | -1.03 | -0.90 |
| S028 | Cimandiri mouth | 275 | -1.09 | -0.95 |
| S033 | south-east shore | 308 | -1.01 | -1.11 |

*Table 4. Potential net longshore transport (million m3/yr; + = eastwards along the north
shore, - = northwards along the east shore), ERA5 1979-2025 through 77 SWAN sea states.
D50, beach slope and berm height are guessed [S14].*

*Run-up and overtopping.* The west breakwater of the fishing port faces 287 deg; the
100-yr waves come from 239 deg, 48 deg off its normal [S15]. Its crest (+3.0 m), toe
(-5 m), slope (1:1.5), crest width (3 m) and A-Jack roughness (0.45) are GUESSED. Carried
from the port entrance to the toe, the 100-yr Hs becomes 2.2 m. At MHWS (+0.62 m) the
EurOtop design-approach overtopping is 0.34 l/s per m; at the 100-yr still water level
(+1.07 m) it is 1.6 l/s per m, above the 1 l/s per m that small boats moored behind can
take and close to the limit for people on the crest (0.8 at this wave height) [S15]. The
answer swings with the unknown crest: 49 l/s per m at +2.0 m, 0.03 at +4.0 m; about
+3.1 m meets 1 l/s per m (Figure 8) [S15]. On the town beach, Stockdon run-up of the 100-yr
waves reaches +2.3 m at the 100-yr water level, below the guessed +2.5 m berm. At Cimaja the
long south swell (Tp 17 s) on a steep (guessed 1:10) beach runs up to +3.2-3.7 m, above a
guessed +3.0 m berm toe from the 10-yr storm at MHWS (Table 5) [S15].

| Structure / beach | Return period | SWL (m) | Hm0 toe (m) | Freeboard (m) | Ru2% / R2 (m) | q design (l/s/m) |
|---|---|---|---|---|---|---|
| PPN west breakwater | 10-yr | +0.62 | 1.97 | 2.38 | 3.15 | 0.06 |
| PPN west breakwater | 100-yr | +0.62 | 2.25 | 2.38 | 3.45 | 0.34 |
| PPN west breakwater | 100-yr | +1.07 | 2.21 | 1.93 | 3.41 | 1.6 |
| Town beach | 100-yr | +1.07 | (2.17 at 11.5 m) | | 1.21 | total level +2.28 |
| Cimaja beach | 100-yr | +1.07 | (2.18 at 7.5 m) | | 2.58 | total level +3.65 |

*Table 5. EurOtop (2018) run-up and mean overtopping (design approach) and Stockdon (2006)
beach run-up. The 100-yr Hs at the 100-yr water level is a conservative pairing. GUESSED:
breakwater crest, toe, slope, crest width and armour roughness; beach slopes and berm levels
[S15].*

## 5. Limitations

1. No local measurements. The satellite check covers open water at least 15 km offshore
   and says nothing about the port.
2. The breakwater crest height is unknown. The +3 m case is an estimate; the west basin Hs
   falls from 0.34 to 0.10 m between +2 and +4 m [S8].
3. The basin depths (2.5-3 m) are design values from the KKP registry; a 2017 sounding
   found 0-3.7 and 0-4.5 m, and fishermen report about 0.5 m at low tide in places [S8]. GMRT places the coast 100-200 m east of OpenStreetMap [S10].
4. The two tide models disagree: at the port the GTSM tide is ~17% larger than STOFS and
   ~40 min later [S9]. Daily highest levels agree within 6 cm RMS [S9].
5. Return levels assume ERA5 is unbiased offshore and the climate does not change. The
   100-yr value is about twice the 47-yr record length.
6. Offshore boundaries are parametric (ERA5 Hs, Tp, direction), not 2D spectra, so two
   swell trains arriving together are merged into one.
7. Wave setup is not in the still water levels. The Stockdon beach run-up includes it, and
   the EurOtop formulas are fitted on still water level, so neither needs it added.
8. SWAN is phase-averaged and does not resolve harbour resonance or diffraction through the
   30 m port mouth in detail [S8].
9. The wave energy maps come from stationary sea states without local wind, tide or
   currents, on a ~1.1 km grid; they miss wind sea grown inside the bay, so bay values are
   a lower bound, and cells next to the coast are coarse [S13]. Wave power is the resource,
   not a device yield.
10. The longshore rates are potential transport for unlimited sand, from bulk formulas
    with guessed grain size and beach slope and no calibration (bulk formulas differ by a
    factor 2-5). Rocky headlands, river mouths and the PLTU and PPN moles are not
    modelled as barriers. GMRT (~120 m) sets the coast angle that drives each station.
11. The breakwater and beach geometry in the run-up and overtopping are guesses, and
    EurOtop overtopping scatters by a factor 2-3 around its mean [S15].

## 6. Figures

![Figure 1. Hs and mean direction at the March 2024 peak, 12 Mar 00:00 UTC, ~550 m grid [S1]. The PRATU_PORT marker is the old point.](figures/fig1_march2024_peak.png)

![Figure 2. Hs from SWAN (left) and ERA5 (right) against satellite altimetry, Jan-Mar 2024, points at least 15 km from the coast [S2].](figures/fig2_altimetry_scatter.png)

![Figure 3. Return levels of Hs at the port entrance, tide and surge included, with 90% intervals [S4].](figures/fig3_port_return_levels.png)

![Figure 4. Extreme still water level at the port, GTSM daily maxima 1979-2024, datum MSL 1986-2005 [S6].](figures/fig4_still_water_level.png)

![Figure 5. Hs-Te occurrence (hours per year) and wave energy (MWh/m per year) at the offshore ERA5 cell, 1979-2025, with lines of equal deep-water power [S12].](figures/fig5_energy_scatter.png)

![Figure 6. Seasonal mean wave power from 77 SWAN sea states weighted by the ERA5 record, 1979-2025 [S13].](figures/fig6_power_seasons.png)

![Figure 7. Potential net longshore transport (Kamphuis) and one-line shoreline change between the 45 shore stations; grey segments are where the coast turns too sharply for one-line theory [S14].](figures/fig7_longshore.png)

![Figure 8. EurOtop overtopping of the PPN west breakwater against return period (left) and, for the 100-yr storm at the 100-yr water level, against the unknown crest level (right) [S15].](figures/fig8_overtopping.png)

## 7. Sources and how to reproduce

Paths in `swan-design/`, `swan-site/` and `swan-validation/` are run outputs kept outside the
repository (the repository holds no data); `docs/` and `examples/` paths are in swan-agent.

| Tag | File | What it gives |
|---|---|---|
| S1 | `swan-site/pelabuhanratu/README.md`, `results/summary.md`, `results/map_bay_peak.png` | March 2024 single-grid set-up (built by `build_case.py`) and point maxima |
| S2 | `swan-validation/pelabuhanratu_2024q1/altimetry.md`, `stats.json` | altimetry scores, per-pass bias |
| S3 | `swan-design/pelabuhanratu/offshore/offshore.txt`, `offshore.json` | offshore GEV and GPD return levels |
| S4 | `swan-design/pelabuhanratu/water_levels/design_hs.md` | nearshore design Hs with tide and surge, transfer fits |
| S5 | `swan-design/pelabuhanratu/water_levels/design.json` (`storm_peaks_swan`) | Hs at each point in each SWAN storm |
| S6 | `swan-design/pelabuhanratu/water_levels/water_levels.md` | tide levels, storm-peak levels, extreme still water level |
| S7 | `swan-design/pelabuhanratu/water_levels/gtsm/dmax_*.npz`, station 13029 | daily surge maxima |
| S8 | `docs/coastal.md`, section on PPN Palabuhanratu | port inputs, basin Hs against crest height |
| S9 | `docs/design-waves.md`, "Pelabuhan Ratu result" | paired-run effect of tide, tide-model caveat |
| S10 | `docs/notes.md`, section 4 | port point correction, bathymetry offset |
| S11 | `examples/pelabuhanratu_design.yaml` | design-storm grids and output points |
| S12 | `swan-energy/pelabuhanratu/offshore/energy.txt`, `energy.md`, `energy.json` | offshore wave power statistics, occurrence tables |
| S13 | `swan-energy/pelabuhanratu/results/energy_points.md`, `energy_maps.json`, `power_map_seasons_main_map.png` | nearshore wave power and maps; grid in `examples/pelabuhanratu_energy.yaml` |
| S14 | `swan-coastal-impact/pelabuhanratu/longshore/longshore.md`, `longshore.json`, `longshore_map.png` | longshore transport per station, monthly and yearly, shoreline change |
| S15 | `swan-coastal-impact/pelabuhanratu/overtopping/overtopping.md`, `overtopping.json`; inputs `examples/pelabuhanratu_structures.yaml` | breakwater overtopping, crest sensitivity, beach run-up |
| S16 | `swan-coastal-impact/pelabuhanratu/stations/stations.json`, `stations.png`, `template.yaml` | shore stations and the grid they sit on (`examples/pelabuhanratu_coast.yaml`) |

Commands, in the order used (see `docs/cheatsheet.md`, sections 2, 9, 10, 16 and 17):

```
swanagent request examples/pelabuhanratu_nested.yaml -o runs/march2024   # March 2024 event, nested
swanagent validate RUNDIR --era5 auto                                # altimetry check
python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 -o rec/
python scripts/design_waves.py offshore rec/ --lon 106.25 --lat -7.5 --template examples/pelabuhanratu_design.yaml -o runs/
python -m swanagent.tide --bbox 106.45 -7.05 106.6 -6.95 --start 2024-01-01 --end 2024-12-31T23 --kind htp -o tide/htp_2024.nc
python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg daily_maximum --start 1979 --end 2024 -o gtsm/
python scripts/design_waves.py water-levels runs/ --gtsm gtsm/ --tide-nc tide/htp_2024.nc --lon 106.54 --lat -6.9885
python -m swanagent batch runs/requests.txt -o runs/out
python scripts/design_waves.py nearshore runs/ -o runs/results --msl-runs old_runs/ --baseline old_runs/results/design.json
python -m swanagent.fetch era5-record --bbox 105.5 -8.5 107 -7 --start 1979 --end 2025 --every 3 --vars te,tp,dir -o rec_energy/
python scripts/wave_energy.py offshore rec_energy/ rec/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template examples/pelabuhanratu_energy.yaml -o energy/
python -m swanagent batch energy/requests.txt -o energy/out
python scripts/wave_energy.py maps energy/ -o energy/results
python scripts/coastal_impact.py stations --template examples/pelabuhanratu_coast.yaml --nest pratu_harb --box 106.385 -7.125 106.595 -6.945 --spacing 1000 -o coast/
python scripts/wave_energy.py offshore rec/ rec_energy/ --lon 106.25 --lat -7.5 --site "Pelabuhan Ratu" --template coast/template.yaml -o coast/states
python -m swanagent batch coast/states/requests.txt -o coast/states/out --jobs 2 --threads 2
python scripts/coastal_impact.py longshore coast/states --stations coast/stations.json -o coast/longshore
python scripts/coastal_impact.py overtopping examples/pelabuhanratu_structures.yaml -o coast/overtopping
```

*Prepared with swan-agent (commit 865cf97; wave energy section from the feature/wave-energy branch, coastal impact from feature/coastal-impact) and drafted with an AI assistant (Claude); the
numbers were copied from the source files listed above and need checking by the
responsible engineer before use.*
