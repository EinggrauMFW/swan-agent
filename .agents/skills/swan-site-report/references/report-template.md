---
title: "<Site>, <region>: waves, design storms, water levels <, wave energy and coastal impact>"
subtitle: "Site report from swan-agent (model results, <checked / not yet checked> against local measurements)"
date: "<day month year>"
---

<!--
Template for a swan-agent site report. Worked example: docs/examples/pelabuhanratu/report.md
in the swan-agent repository. Delete every section whose workflow was not run (and say in
Limitations that it was not run); never fill a cell with a guess.
Every number gets a source tag [Sn] that points to a row of the table in section 7.
Length: about two pages of text, then the figures.
-->

**Status.** <Draft model study / reviewed by NAME on DATE>. <Which local measurements were
used, or "No wave buoy or tide gauge record at the site was used">. Every value below carries
a source tag such as [S1]; the list in section 7 gives the file each tag points to.

## 1. Key numbers

| Quantity | Value | Source |
|---|---|---|
| Offshore Hs, 100-yr (ERA5 cell <lat lon>, <years>) | <GEV> m GEV (90%: <lo-hi>) / <GPD> m GPD | [S] `offshore/offshore.txt` |
| <Main point> Hs, 10-yr | <GEV> / <GPD> m | [S] `design_hs.md` |
| <Main point> Hs, 100-yr | <GEV> (<lo-hi>) / <GPD> (<lo-hi>) m | [S] `design_hs.md` |
| Largest <main point> Hs among the SWAN storm runs | <m> (storm of <date>) | [S] `design.json` `storm_peaks_swan` |
| Effect of tide and surge on 100-yr Hs | <%> | [S] `water_levels/design_hs.md` |
| Extreme still water level, 100-yr | <+m> above <datum> | [S] `water_levels.md` |
| Tide levels (same datum) | HAT, MHWS, MSL, LAT | [S] `water_levels.md` |
| Model skill, altimetry (<n> points, <period>) | bias, RMSE, SI, r | [S] `validation/altimetry.md` |
| Mean wave power offshore (ERA5 cell, <years>) | <kW/m>; <MWh/m> per year; months <min>-<max> kW/m | [S] `energy/offshore/energy.txt` |
| Mean wave power at <main point> | <kW/m> (<ratio> of offshore) | [S] `energy/results/energy_points.md` |
| Net longshore transport, <stretch> | <Kamphuis> (<CERC>) 1000 m3/yr towards <direction>; gross <..> | [S] `coast/longshore/longshore.md` |
| Shoreline change hotspots (one-line) | <segment>: <m/yr> erosion; <segment>: <m/yr> accretion | [S] `coast/longshore/longshore.md` |
| Overtopping at <structure>, 100-yr Hs at <SWL> | <q> l/s per m (design approach); limit <..> | [S] `coast/overtopping/overtopping.md` |
| Beach run-up, 100-yr, <beach> | R2 <m>; total water level <+m> vs <dune toe / berm> | [S] `coast/overtopping/overtopping.md` |

*Table 1. Key numbers. Hs is significant wave height; return periods are mean times between exceedances.*

## 2. Site and question

<Two to four sentences: where the site is, which storms reach it (directions, periods, from
the storm catalogue), the depth and shelter on the way in, and the questions the report
answers. Name the asset (port, beach, structure) and its coordinates.>

## 3. Model set-up

SWAN <version>, run through swan-agent on <spherical/cartesian> grids covering <box> [S].
Depths from <GMRT/GEBCO/survey>. Wind and boundary waves from <ERA5 parametric / ERA5 2D
spectra / WW3> on the <sides> sides [S].

- **<Event> hindcast.** Grid(s) and resolution, time step, period and spin-up, physics,
  water level [S].
- **Design storms.** Grids, number of storms run out of the catalogue, window length,
  transfer terms, extreme-value fits and interval method [S].
- **Water levels.** Tide source, surge and mean sea level source, datum [S].

## 4. Results

**<Event>.** Peak offshore Hs, time (UTC) and ERA5 value; Hs at each point and as a share of
offshore [S]. Point to Figure 1.

**Check against satellites.** Number of points and passes, distance from coast; bias, RMSE,
SI for SWAN and for ERA5; where they disagree most [S].

**Design wave heights.** Transfer scatter at the main point; tail shape; how far the 100-yr
value lies above the largest storm actually run [S]. Then Table 2.

| Point | 1-yr | 10-yr | 100-yr (90% interval) |
|---|---|---|---|
| <POINT> | | | |

*Table 2. Hs (m), GEV on annual maxima, <with / without> tide and surge. Say how far the GPD
values differ [S].*

**Water levels.** Tide type and main constituents; storm-peak still water level (median,
max) and surge share; 100-yr level; effect of water level on design Hs from paired runs [S].

**Wave energy resource.** Mean, median and P90 power offshore; annual energy; most and
least energetic months and the year-to-year range (CoV of annual means); the Hs-Te bins
that carry most of the energy; the main direction. Nearshore: mean power at the points and
how much of the offshore power reaches them; where the maps show the highest power in
shallow water [S]. Then Table 3.

| Point | Depth (m) | Mean P (kW/m) | DJF | MAM | JJA | SON | MWh/m/yr |
|---|---|---|---|---|---|---|---|
| <POINT> | | | | | | | |

*Table 3. Mean omnidirectional wave power, ERA5 <years> transferred with <n> stationary
SWAN sea states (no local wind) [S].*

**<Structure / harbour>.** Basin or lee Hs with and without the structure, and against the
unknown inputs (crest height, depth) [S].

**Coastal impact.** *Longshore transport:* the stretch of coast and the station spacing and
depth; which inputs were measured and which were GUESSED (grain size, beach slope, berm
height); net and gross annual rates (Kamphuis, with CERC as the upper estimate), the
dominant drift direction and the months that carry it; where the drift converges and
diverges, and the one-line shoreline change hotspots. Say which stretches are rocky,
armoured or interrupted by river mouths or harbour moles, where the potential rates do not
apply [S]. Then Table 4. *Run-up and overtopping:* for each structure its type, geometry and
which parts were GUESSED (crest, toe, slope, armour); the toe waves; mean overtopping for the
design/assessment approach against the EurOtop tolerable limits, and how much it changes
over the crest-level range; beach run-up (Stockdon) and total water level against the berm
or dune toe [S]. Then Table 5.

| Station | Coast faces (deg) | Net Kamphuis | Net CERC | Gross Kamphuis | Shoreline change (m/yr) |
|---|---|---|---|---|---|
| <S0nn> | | | | | |

*Table 4. Potential longshore transport (1000 m3/yr, + = <direction>), ERA5 <years>
transferred with <n> SWAN sea states; one-line shoreline change between stations [S].*

| Structure / beach | Return period | SWL (m) | Hm0 toe (m) | Freeboard (m) | q design (l/s/m) | Limit |
|---|---|---|---|---|---|---|
| <name> | | | | | | |

*Table 5. EurOtop (2018) overtopping and Stockdon run-up. GUESSED geometry: <list> [S].*

## 5. Limitations

<Numbered, concrete, one line each. Always cover: local measurements (or their absence);
unknown structure data (crest, as-built depths); bathymetry source and its coastline error;
disagreement between data sources (tide models, ERA5 vs altimetry in big swell); boundary
type (parametric vs 2D spectra); extrapolation (return period vs record length, no climate
trend); what is not modelled (setup, currents, resonance). Wave energy: stationary states
without local wind or tide, ERA5 bias in the swell band, omnidirectional vs net power.
Coastal impact: potential transport assumes sand everywhere; bulk formulas differ by a factor
2-5; straight-contour refraction from the station depth; one-line theory ignores
cross-shore storm erosion, river supply and sea-level rise; EurOtop formulas are
empirical (about a factor 2-3 scatter on q) and the geometry is guessed unless surveyed.>

## 6. Figures

![Figure 1. Hs and direction at the <event> peak [S].](figures/fig1_event_peak.png)

![Figure 2. SWAN and ERA5 against satellite altimetry [S].](figures/fig2_altimetry_scatter.png)

![Figure 3. Return levels of Hs at <main point> with 90% intervals [S].](figures/fig3_return_levels.png)

![Figure 4. Extreme still water level at <main point> [S].](figures/fig4_still_water_level.png)

![Figure 5. Hs-Te occurrence and energy, offshore ERA5 [S].](figures/fig5_energy_scatter.png)

![Figure 6. Mean wave power by season [S].](figures/fig6_power_seasons.png)

![Figure 7. Net longshore transport and one-line shoreline change along the coast [S].](figures/fig7_longshore.png)

![Figure 8. Overtopping of <structure> against return period and crest level [S].](figures/fig8_overtopping.png)

## 7. Sources and how to reproduce

| Tag | File | What it gives |
|---|---|---|
| S1 | `<path>` | <what> |

Commands, in the order used:

```
<the exact commands run, from docs/cheatsheet.md>
```

*Prepared with swan-agent (commit <hash>) <and drafted with an AI assistant (<name>)>; the
numbers were copied from the source files listed above and need checking by the
responsible engineer before use.*
