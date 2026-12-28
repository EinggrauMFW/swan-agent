---
workflow: operations
title: Operational weather windows and downtime
skills: [swan-operations]
modules: [src/swanagent/operations.py]
scripts: [scripts/operations.py]
tests: [tests/test_operations.py]
related: [wave-energy, design-waves, water-levels, site-report]
verified: 2026-12-28 safe operation names, hours without waves at map points
---

# Operational weather windows and downtime

How many hours per month an operation can go ahead, how long the workable windows and the stoppages last, what share of start times lets an operation of a given length finish, and how long a crew waits for a window. One method for any site, offshore from an hourly ERA5 record and at nearshore points through the wave-energy SWAN sea states. Limits always come from the user with their source. Do not use it for ship motions, mooring loads, tidal access or forecast-based go/no-go decisions.

Read [`guides/weather-windows-global.md`](guides/weather-windows-global.md) first: it says, for every ocean basin and regime, which season, which kind of sea and which limits usually decide downtime.

## Scope

Questions this workflow answers:

- For each operation and calendar month, what share of hours is workable (all limits met), with P10, P50 and P90 across years?
- How many windows of at least D hours occur per month, and how long are windows and stoppages (persistence)?
- For an operation needing a reference period TR (operation time plus contingency), what share of start hours lets it finish (operability), and what are the median and P90 waits to the next feasible start?
- How do these change between the offshore cell and nearshore points?

Questions it does not answer:

- **Out of scope (not in SWAN):** moored ship motions, 6-DOF vessel response, and mooring/fender loads (use **AQWA**, **OrcaFlex**, **WAMIT**, or **aNySIM**), and long-wave harbour resonance / seiching (use **SWASH**, **FUNWAVE-TVD**, or **MIKE 21 BW**; see [`coastal-structures.md`](coastal-structures.md)).
- Tidal access or under-keel clearance (water levels: [`water-levels.md`](water-levels.md); not wired in as a limit yet).
- Extreme design conditions (use [`design-waves.md`](design-waves.md)).
- Future climate (sea-level rise and wave-climate change are not implemented).

## Inputs and outputs

**Operations file** (YAML; examples `examples/operations_pelabuhanratu.yaml`, `examples/operations_demak.yaml`):

```yaml
site: NAME
operations:
  - name: crane_barge
    limits: {hs_max: 1.0, tp_max: 14.0, wind_max: 12.0, dir_from: [150, 250]}   # at least one
    duration_h: 12            # planned operation time (required)
    contingency_h: 12         # unforeseen time; TR = duration + contingency (default 2 x duration)
    alpha: null               # optional factor on hs_max for planned operations; no built-in table
    source: "vessel spec sheet rev 2"                                         # required
points: [OFFSHORE, PORT]      # nearshore: which output points (default all)
months: all                   # or e.g. [Dec, Jan, Feb]
```

Limit keys: `hs_max` (m), `tp_max`, `tp_min`, `te_max`, `te_min` (s), `wind_max` (m/s at 10 m), `dir_from` ([from, to] clockwise, nautical coming-from). `operations.parse_operation` refuses an operation without limits, without `source`, with unknown keys, with `dir_from` alone, with `duration_h <= 0`, or with `alpha` outside (0, 1].

Each operation `name` is its folder under `OUT`. A name that cannot be a folder of its own on every system (blank, `.` or `..`, a control character or one of `< > : " / \ | ? *`, a dot or blank at the end, a Windows device name such as `NUL`) stops the script before it writes anything, and so do two names that differ only in upper and lower case.

**Offshore** (`scripts/operations.py offshore REC... --lon LON --lat LAT --ops ops.yaml -o OUT`): hourly `era5-record` folders read with `energy.load_record`. Variables: `hs` always; `tp` or `te` for a period limit; `dir` for `dir_from`; `u10,v10` for `wind_max` (`python -m swanagent.fetch era5-record --vars hs,tp,dir,u10,v10`).

**Nearshore** (`scripts/operations.py nearshore ENERGY/results --ops ops.yaml -o OUT [--record REC... --lon --lat]`): the output points of the wave-energy sea-state runs. `scripts/wave_energy.py maps` writes `points/<name>/transfer.npz` (per-state `kh = Hs_near / Hs_state`, `kt = Te_near / Te_state`, nearshore direction, which states ran, and the transferred energy-record series). With `--record`, an hourly offshore record (`hs`, `dir`, `te` or `tp`, plus `u10,v10` for wind limits) is mapped onto the same states with `energy.assign_states`; without it, the transferred energy-record series is used (usually 3-hourly, so `--allow-coarse` is needed). Wind limits at nearshore points need `--record` and use the offshore ERA5 wind unchanged.

**Outputs** in `OUT/<operation>/<point>/`: `operations.json` (monthly rows, seasons, annual summary, longest stoppage per year, notes, `standards_meta` with workflow `operations`, BS 6349-1-1 Cl. 21 and Annex E, `guessed_inputs` when the source says GUESSED, `not_assessed` for vessel motions, water-level limits and forecast uncertainty), `operations.md` (monthly table), `monthly_operability.png`, `waiting_time.png`, `window_lengths.png`; and `OUT/operations_summary.md` (one row per operation and point).

## Method

All on the record's hours (UTC). A gap (missing value, or a step other than 1 h) ends every run.

1. **Workable flag** (`operations.workable`): hour $t$ is workable when every limit holds: $H_s \le H_{s,\max}$, $T_p$ or $T_e$ within its bounds, $\sqrt{u_{10}^2 + v_{10}^2} \le U_{\max}$. A period limit without that period in the record uses $T_e = 0.90\,T_p$ (JONSWAP, `energy.TE_OVER_TP`) and says so in `notes`. With `dir_from`, the wave limits (Hs, period) apply only to hours whose mean wave direction lies in the sector; wind limits always apply.
2. **Runs** (`operations.runs`): windows (workable runs) and stoppages, each assigned to the calendar month in which it starts.
3. **Feasible starts** (`operations.feasible`): hour $t$ is feasible when hours $t \dots t + T_R - 1$ are all workable and contiguous. With `alpha`, $H_{s,\max}$ is multiplied by $\alpha$ for this step only (workable share keeps the full limit).
4. **Waiting time** (`operations.waiting_time`): clock hours from each valid hour to the next feasible start (0 if feasible now; NaN after the record's last feasible start).
5. **Statistics** (`operations.analyse`): per month, the pooled workable share, operability (feasible start hours / valid hours), downtime (1 − operability), median and P90 waiting time, windows of at least D hours per month (D = duration, TR, 6, 12, 24, 48, 72 h; mean and P10/P50/P90 across years), mean and P90 stoppage; P10/P50/P90 of the monthly shares across years (year-months with at least 80% valid hours); per season, window and stoppage length percentiles and exceedance; per year, the longest stoppage. Tables show waits over a year as "> 1 yr" (no window that season).

These are direct counts over the record, with no Markov or fitted duration model, so they are exact for the record and simple to test. Persistence depends on the sampling interval [@jenkins2002wave], so `to_hourly` refuses a coarser record unless `--allow-coarse`; then each value is held for its interval and every output carries the caveat. The output frame follows BS 6349-1-1:2013 Cl. 21 (operability and weather downtime) and Annex E (acceptable wave conditions for moored vessels) [@bs6349_1_1_2013]. Planned-operation concepts (reference period, alpha factor) follow marine-operations practice [@dnvstn001], whose clauses are not yet checked. The offshore record is ERA5 [@hersbach2020era5].

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Valid-hour share for a year-month to enter the across-year spread | 0.8 | `swanagent.operations.MIN_MONTH_COVERAGE` | `this project` | heuristic |
| Window lengths always reported (h) | 6, 12, 24, 48, 72 | `-` | `this project` | heuristic |
| $T_e / T_p$ when a period limit needs the other period | 0.90 | `swanagent.energy.TE_OVER_TP['jonswap']` | `iects62600_101_2015` | published |
| TR when no contingency is given | 2 x duration | `-` | `dnvstn001` | guess |
| Operation limits, alpha | none (user input) | `-` | `this project` | published |
| "> 1 yr" display threshold for waits (h) | 8766 | `-` | `this project` | heuristic |

## Data sources and access

- **ERA5 hourly record** from ARCO-ERA5 on Google Cloud, anonymous (`fetch era5-record`, see [`forcing.md`](forcing.md)). Each hour of each variable is one global chunk: measured 2026-12-12 in the Claude cloud sandbox about 30 to 100 hourly fields per second per process (batch 256 to 1024), so hourly `hs,tp,u10,v10` costs about 10 to 20 minutes per year per process. Large batches use about 2 to 4 GB of memory per process (two processes at batch 1024 ran out of memory on a 16 GB machine). Dropped chunks are left as NaN by the fetch; the workflow treats them as gaps.
- **Nearshore series** come from the wave-energy SWAN states ([`wave-energy.md`](wave-energy.md)); no extra download.

## SWAN quirks and workarounds

None known (no SWAN run of its own; nearshore values come from the wave-energy states).

## Checks and validation

- `tests/test_operations.py` (2026-12-12): exact answers on synthetic series (square wave windows, operability, waiting times; gaps; AND of limits and direction sectors across north; Te/Tp conversion; alpha; TR default; coarse-record refusal; operations-file checks; month assignment by run start; across-year spread; outputs; a script run on a synthetic ERA5 record).
- Offshore check, swell coast (2026-12-12): Pelabuhan Ratu, single limit $H_s \le 2.0$ m, hourly 1979–2025 at 7.75°S, 106.25°E. Monthly non-workable share 21, 23, 18, 22, 50, 72, 86, 85, 74, 45, 17, 15% (Jan to Dec), identical to the independent count in `docs/specs/operations.md` ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md#weather-windows)).
- Nearshore and sheltered-sea worked examples: see the site pages ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md#weather-windows), [`sites/demak.md`](sites/demak.md#weather-windows)).

## Limitations and open issues

- **Heuristics:** the 0.8 year-month coverage, the fixed window lengths (6 to 72 h) and the "> 1 yr" display threshold are project choices.
- **TR default is a guess:** TR = 2 x duration when no contingency is given is the usual marine-operations convention, but its wording in DNV-ST-N001 is not checked; give `contingency_h` explicitly.
- **No alpha table:** the user supplies alpha; a built-in table needs the DNV-ST-N001 text checked first.
- **ERA5 as truth:** no bias correction offshore; ERA5 can underestimate the largest sea states and may not resolve tropical-cyclone cores.
- **Nearshore simplifications:** stationary, single-peak, windless sea states (unless the energy run used `--wind`), each record sample scaled by its state's Hs and Te ratios; offshore wind unchanged; hours in which the point is dry are left out, hours in which no waves reach it count as $H_s = 0$ (they pass period and direction limits). Only these `maps` hours pass: in an offshore or measured record a missing period or direction is missing data, also when $H_s = 0$, and with `--record` an hour whose record $H_s$ or period is 0 is left out (a 0 may mean "no data"). Not checked against a nonstationary SWAN hindcast yet.
- **Coarse records:** a 3-hourly record (the usual wave-energy fetch) gives approximate window and stoppage lengths; fetch hourly for persistence.
- **Not implemented:** water-level and under-keel limits, gust limits, vessel-motion criteria, forecast-based planning, sea-ice masking, future climate.

## Lessons from sites

- **Swell coasts need period limits:** at Pelabuhan Ratu, offshore Hs is above 2 m in 72–86% of hours from June to August but 15–23% from November to April, and long swell sets the limit for floating plant ([`sites/pelabuhanratu.md`](sites/pelabuhanratu.md#weather-windows)).
- **Sheltered monsoon seas need low Hs limits; wind limits matter only when strict:** at Demak (2016–2025), Hs above 2 m is rare, so small-craft limits of 0.5–0.8 m decide downtime (Dec–Feb peak, smaller Jul–Aug peak). Adding wind 10 m/s to hs_max 0.8 m changed nothing; wind 6 m/s cut workable time from 91% to 86%. Hs and wind are coupled in fetch-limited seas, so do not assume the wind limit governs ([`sites/demak.md`](sites/demak.md#weather-windows)).

## Decisions

- `2026-12-17 (Claude)`: the CLIs call `swanagent.console.safe_console()` first, so a Windows cp1252 console cannot crash them (see `setup.md`). No change to methods or outputs.
- 2026-12-12 (Faris): build the weather-window workflow first among the KB additions; one method for any site, regional behaviour as general guidance ([`guides/weather-windows-global.md`](guides/weather-windows-global.md)), project sites as worked examples only.
- 2026-12-12 (Claude, per spec): no default limits, vessel tables or alpha tables in code; `source` is required; persistence from hourly data only; design-wave storm transfer not used for operations (no skill in calm seas).
- 2026-12-12 (Claude): `standards_meta.defaulted_inputs` records `Tr = 2 x duration` when an operation gives no contingency.
- `2026-12-15 (Antigravity, PR 77)`: figure functions `plot_berth_operability` (month x berth %) and `plot_operability_heatmap` (month x $H_s$ limit %). Gallery in `docs/kb/figures.md`.

## References

- [@jenkins2002wave]
- [@bs6349_1_1_2013]
- [@dnvstn001]
- [@hersbach2020era5]
