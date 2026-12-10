# Wave energy resource

How swan-agent estimates the wave energy resource at a site: wave power statistics
offshore from a long ERA5 record, and nearshore power from SWAN. Code: `swanagent.energy`
(formulas and statistics) and `scripts/wave_energy.py` (the workflow). Assistant skill:
`.agents/skills/swan-wave-energy/`.

## Wave power

Wave power is the energy flux per metre of wave crest, in kW/m.

| Form | Formula | Where it is used |
|---|---|---|
| Hs and Te, deep water | `P = rho g^2 Hs^2 Te / (64 pi)`, about `0.49 Hs^2 Te` | ERA5 offshore statistics |
| Hs and Te, depth h | `P = rho g Hs^2 / 16 * cg(Te, h)` (linear theory) | SWAN maps and points (default) |
| Spectrum | `P = rho g * integral of cg(f, h) E(f) df` | `energy.spectrum_power` on a SWAN or ERA5 spectrum |
| Net flux | `rho g * |TRANSP|` | SWAN, `power_from_table(..., "net")` |

`rho` = 1025 kg/m3, `g` = 9.81 m/s2. Te is the energy period Tm-1,0 = m-1 / m0. ERA5's
`mean_wave_period` (mwp) is Tm-1,0, so the record gives Te directly (`--vars te`); SWAN gives
it as TMM10. When only Tp is known, Te = 0.90 Tp (JONSWAP, gamma 3.3) or 0.86 Tp
(Pierson-Moskowitz), as IEC TS 62600-101 suggests; the result names the choice.

In deep water the Hs-Te formula and the spectral integral are the same quantity (tested in
`tests/test_energy.py`). In shallow water the Hs-Te form uses one group velocity for the
whole spectrum; on a test beach (Hs 2.1 m, Te 8.8 s, 9 m depth) it gave 21.3 kW/m
against 20.1 kW/m from SWAN's own spectrum. The net flux, the length of the energy
transport vector, is smaller than the omnidirectional power by the directional spreading
(18.9 kW/m there); it is the flux through a line parallel to the mean crest. Resource maps
use the omnidirectional power, as IEC TS 62600-101 does.

SWAN writes TRANSP as a variance transport (m3/s); swan-agent multiplies it by `rho g`.
A request with `energy: true` adds TMM10 and TRANSP to every point, transect and map table.

## Offshore statistics (`wave_energy.py offshore`)

From the record at the ERA5 cell nearest the given point (the nearest one with data):

- mean, median, 10/90/99 % power, annual energy (MWh/m per year), mean Hs and Te;
- monthly mean, P10, P50 and P90, and the lowest and highest monthly mean of any year;
  seasonal means (DJF, MAM, JJA, SON);
- variability: coefficient of variation of the samples and of the annual means, seasonal
  index (most / least energetic month), linear trend of the annual means;
- Hs x Te occurrence (hours per year) and energy (MWh/m per year) tables on 0.5 m x 1 s
  bins (the IEC bin sizes), and an Hs x Tp occurrence table;
- exceedance curves of power and Hs;
- the share of the energy from each of 16 directions, and the power-weighted direction.

3-hourly samples are enough for these statistics (`--every 3`); hourly records work too.

## Nearshore power maps (`offshore --template`, batch, `maps`)

Running SWAN through 47 years hour by hour is not practical, so the record is reduced to
representative sea states:

1. Every sample goes into a bin of Hs (0.5 m steps to 4 m, then 1 to 2 m), Te (2 s) and
   direction (22.5 deg). Bins are kept in order of the energy they carry until 99 % of the
   total (at most 80 bins). Each kept bin is one SWAN state: rms Hs, power-weighted Te and
   power-weighted mean direction, JONSWAP with Tp = Te / 0.9, spread 25 deg.
2. Every sample, including those in dropped bins, is assigned to its nearest state.
3. Each state runs stationary, without local wind, on the site grid.
4. The mean power at a grid cell over any set of samples (the whole record, a season, a
   month) is the average over those samples of `P_state(cell) * P_offshore(t) / P_state_offshore`:
   the state's SWAN transfer, scaled to the sample's own offshore power. With a unit
   transfer this gives back the ERA5 mean exactly.

At output points the same scaling gives a full nearshore time series (power, and Hs and Te
scaled by the state's transfer), which goes through the same statistics as offshore.

## Limits

- ERA5 is taken as the truth offshore; check it against altimetry (`swan-validate`) or a
  buoy. ERA5 underestimates the largest swells in some regions.
- The state runs have no local wind, no tide and no currents: nearshore power is the
  transformed offshore swell. In a wind-sea dominated or strongly tidal area, add
  `--wind` (the template's wind) or treat the maps as a lower bound.
- Power scales with Hs^2 Te within a state; the SWAN transfer (refraction, shoaling,
  breaking) is taken from the state's centre. Coarser bins or fewer states smooth the
  nearshore maps; `energy_points.md` says how many states ran and what share of the
  energy they hold.
- No climate trend is projected; the trend line of the annual means is descriptive only.
- The resource is not the yield: a converter's output needs its power matrix
  (`energy.device_yield`), availability and losses.
