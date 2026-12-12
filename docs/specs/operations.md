# Spec: operational weather windows and downtime (`operations`)

Status: **implemented** (2026-12-12; see `docs/kb/operations.md`). Proposed 2026-12-12. Written against `main` at `a2fa85d` (after PR 53).
Owner: Faris. Intended builder: any coding agent (Antigravity orchestrator, Claude Code).
This file is a self-contained brief: an agent should not need the project chat or Claude's
project memory to build it.

---

## 1. Why

Every port, dredging, construction or installation study asks how many days per month the
work can go ahead and how long a crew waits for a window. `swan-agent` cannot answer that
today:

- `docs/report_template.md` Section 6 says to mark "operational downtime / persistence
  windows" `Not assessed`, and `docs/examples/pelabuhanratu/report.md` does.
- `docs/kb/swan-runs.md`, `docs/kb/wave-energy.md` and `docs/kb/site-report.md` all list
  weather windows as not implemented.
- BS 6349-1-1:2013 Cl. 21 (operability and weather downtime) and Annex E (acceptable wave
  conditions for moored vessels), already checked against the full text and in
  `docs/kb/references.bib` as `bs6349_1_1_2013`, expect it.

Most of what it needs already exists: the hourly 47-year ERA5 record (`fetch era5-record`,
`energy.load_record`) and the hourly nearshore series that the wave-energy workflow builds
at output points from SWAN sea-state runs (`scripts/wave_energy.py maps`).

Goals:

1. Workable time, downtime and window persistence **per site, per month and per operation**,
   offshore (ERA5) and at nearshore points (SWAN sea states).
2. Operation limits are **inputs**. The code ships no default limits, no vessel table and no
   alpha-factor table.
3. Seasonality and year-to-year spread are always reported, because the answer changes a lot
   between regions and seasons (section 2).
4. General: one method for any site. Regional behaviour is guidance on the KB page; the two
   project sites (Pelabuhan Ratu, a swell coast, and Demak, a sheltered monsoon sea) are
   worked examples and test cases only.

Non-goals: no ship-motion or mooring analysis (SWAN does not resolve harbour resonance, see
`docs/kb/coastal-structures.md`), no weather-forecast skill model, no water-level or
under-keel limits in version 1 (section 9), no change to any existing numerical result.

---

## 2. Regional and seasonal behaviour (generic guidance)

The method in sections 4 to 6 is the same for every site. Nothing in the code or on the KB
page is tied to one site: no site names, cells, months or limits are built in. What changes
from site to site is the record and the limits that go into it. The KB page must explain the
typical regimes below so a user knows what to expect and what to check, and must keep
site numbers on the site pages (`docs/kb/sites/*.md`) as worked examples only.

The full global version of this guidance, per ocean basin and regime with checked sources,
is [`../kb/guides/weather-windows-global.md`](../kb/guides/weather-windows-global.md); the
`operations` KB page links to it. A short summary:

Typical regimes (guidance for the KB page, not code):

- **Open-ocean swell coasts** (for example south-facing coasts on the Indian Ocean, Pacific
  islands). Long-period swell from distant storms arrives all year and peaks in the
  hemisphere's winter. Downtime is high and seasonal, and is set by swell height **and**
  period: long swell moves moored and floating plant more than local sea of the same height,
  so a `tp_min` or `tp_max` limit often matters as much as `hs_max`.
- **Sheltered or enclosed seas with monsoon wind sea** (for example inner seas of island
  archipelagos, large bays, lakes). Waves are short-period and fetch-limited and follow the
  local wind. Downtime comes in monsoon seasons or wind events and low small-craft Hs limits
  often decide it. Hs and wind are coupled, so a wind limit adds downtime only when it is
  stricter than the Hs limit implies (Demak check, 2026-12-12).
- **Tropical-cyclone coasts.** Long calm spells broken by short severe events. Mean
  workable share looks high, but stoppages are long and the year-to-year spread is wide, so
  the P90 waiting time and interannual P10 matter more than the mean. ERA5 may not resolve
  cyclone cores (see `docs/kb/design-waves.md`).
- **Trade-wind and mid-latitude coasts.** Steady seasonal wind sea, often with swell from
  another direction on top; direction sectors (`dir_from`) help where a headland or
  breakwater shelters one sector.

What this means for the method, for every site:

1. Always report by month with interannual spread, never one annual number alone.
2. Allow Hs, period, wind and direction limits together (AND).
3. Take limits from the user for each operation and vessel, with their source.
4. Never reuse one site's record, limits or results for another site.

Worked examples, used only as test cases (section 11), on the two project sites:

- **Pelabuhan Ratu** (swell coast): share of hours with Hs above 2.0 m at the offshore ERA5
  cell 7.75°S, 106.25°E, hourly 1979–2025, computed 2026-12-12 from the project's
  `era5_record`:

  | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | 21% | 23% | 18% | 22% | 50% | 72% | 86% | 85% | 74% | 45% | 17% | 15% |

- **Demak** (sheltered Java Sea, monsoon wind sea): the largest ERA5 Hs in 2023–2025 was
  about 2.0 m (Tp 6.5 s, 29 Jan 2025, `docs/kb/sites/demak.md`), so a 2 m limit almost never
  stops work. Downtime is expected in the NW monsoon (December to February) and to be set
  partly by wind and small-craft limits. Result (2026-12-12): confirmed for the season and the
  small-craft Hs limits; the wind limit mattered only when strict (see `docs/kb/sites/demak.md`).

---

## 3. Questions answered and not answered

Answers:

- For each operation and each month, what share of hours are workable (all limits met)?
- How often does a workable window of at least D hours occur, and how long are the windows
  and the stoppages (persistence)?
- For an operation needing a reference period TR (operation time plus contingency), what
  share of start hours lets it finish, and what are the median and P90 waits before it can
  start?
- How much do these vary from year to year (P10, P50, P90 across years)?
- How do they change between the offshore cell and nearshore points (port entrance,
  anchorage, construction site)?

Does not answer: ship motions at berth, mooring line loads, tidal access windows, forecast
uncertainty, or future climate (see `docs/kb/water-levels.md` and section 9).

---

## 4. Inputs

### 4.1 Operations file (YAML, required)

```yaml
site: pelabuhanratu
operations:
  - name: pilot_boarding          # free text, used in file names
    limits:                       # every key optional, at least one required
      hs_max: 1.5                 # m
      tp_max: 14.0                # s (or te_max)
      tp_min: null                # s, e.g. for swell-sensitive moored vessels
      wind_max: 12.0              # m/s at 10 m (needs u10, v10 in the record)
      dir_from: [150, 250]        # optional sector (nautical, coming-from) the limits apply to;
                                  # outside it the operation is always workable for that limit
    duration_h: 6                 # planned operation time
    contingency_h: 6              # unforeseen time; TR = duration_h + contingency_h
    alpha: null                   # optional factor on hs_max for planned operations (section 5.4)
    source: "GUESSED example"     # where the limits came from; printed in every output
points: [OFFSHORE, PPN_ENTRANCE]  # OFFSHORE = the ERA5 cell; others from the nearshore run
months: all                       # or a list, e.g. [Dec, Jan, Feb]
```

Rules:

- No default limits. A missing `limits` block, or one with no keys, is an error.
- `source` is required and goes into `operations.json`, `operations.md` and the report, so
  guessed limits are always visible as guessed (same rule as the `guessed` lists in
  `coastal-impact`).
- `contingency_h` missing: TR = 2 × `duration_h`, and the output says so. (This is the
  usual convention for marine operations when no unforeseen time is identified; its wording
  in DNV-ST-N001 is **unverified**, see section 10.)

### 4.2 Records

- **Offshore:** one or more `era5-record` folders, read with `energy.load_record` (it joins
  variables on shared hours and picks the nearest cell with more than 90% finite data, which
  also avoids shallow-sea cells with missing `pp1d`, seen at Demak). Needed variables: `hs` always; `tp` or `te`
  when there is a period limit; `dir` when `dir_from` is set; `u10`, `v10` when there is a
  wind limit. Fetch with `python -m swanagent.fetch era5-record --vars hs,tp,dir,u10,v10`.
- **Nearshore:** the hourly series that `scripts/wave_energy.py maps` already builds at each
  point (`hh = kh[assign] * rec["hs"]`, the same for Te). Change needed: `maps` writes them to
  `points/<name>/series.npz` (`time`, `hs`, `te`, `dir`, `dry`). That is a small, separate
  change to the wave-energy workflow and its KB page.

Do **not** use the design-waves storm transfer (`transfer.py`) for operations. It is fitted
on the 30 largest storms and has no skill in the calm and moderate seas that decide
workability.

### 4.3 Sampling interval

Persistence statistics depend on the sampling interval: shorter intervals split windows into
more, shorter pieces [@jenkins2002wave]. Persistence is computed from **hourly** data only.
If a record is coarser (for example a 3-hourly Te/Tp/dir record), the workflow refuses, unless
`--allow-coarse` is given, in which case it resamples by holding values (no interpolation)
and writes `"sampling_h": 3` and a caveat in every output. Workable share (section 5.1) is
not sensitive to this and is always reported.

---

## 5. Method

All times are UTC on the record's hours. Gaps longer than 1 hour break windows: a window
never runs across missing data.

### 5.1 Workable flag and monthly workable share

For each hour t: `w(t) = all(limits met)`. A period limit uses Tp, or Te with
`energy.TE_OVER_TP`. A wind limit uses `hypot(u10, v10)`. A direction sector limits only the
hours whose mean direction is inside it. For each calendar month, report the share of hours
workable over the whole record, plus P10, P50 and P90 of that share across years.

### 5.2 Persistence (windows and stoppages)

From `w(t)`, extract runs of workable hours (windows) and of non-workable hours (stoppages).
For each month, using the month in which a run starts:

- the number of windows of at least D hours per month (D = `duration_h`, TR and the fixed
  set 6, 12, 24, 48, 72 h), with interannual P10, P50 and P90;
- the exceedance curve of window lengths and of stoppage lengths;
- the mean and P90 stoppage length.

### 5.3 Operability for a reference period and waiting time

For an operation needing TR hours: a start hour t is **feasible** if `w` is true from t to
t + TR − 1 with no gap. Report:

- **operability**: the share of feasible start hours, per month (P10, P50, P90 across years);
- **downtime**: 1 − operability;
- **waiting time**: for every start hour, the hours until the next feasible start (0 if t is
  feasible), as median and P90 per month. This is the expected delay a planner sees.

These are computed by direct scanning of the record (empirical, no Markov or fitted
duration model), so they are exact for the record and simple to test.

### 5.4 Alpha factor (optional)

If `alpha` is given, the Hs limit used for feasibility in 5.3 is `alpha × hs_max`. This
lowers the limit to allow for forecast uncertainty on planned operations. The workflow ships
**no** alpha table: the user supplies the value, and its source goes in `source`. Adding a
built-in table needs the DNV-ST-N001 text checked first (section 10).

### 5.5 Nearshore points

Same as 5.1 to 5.4 on the nearshore series of 4.2. Hours flagged `dry` are left out and
counted in the output. Caveats, written into `operations.json`: the sea states are
stationary, single-peak and windless unless `--wind` was used in `wave_energy.py offshore`;
wind limits at nearshore points use the offshore ERA5 wind unchanged.

---

## 6. Code layout

- `src/swanagent/operations.py`: `load_operations(path)`, `workable(series, limits)`,
  `runs(time, w)`, `window_stats(...)`, `operability(time, w, tr_h)`,
  `waiting_time(time, w, tr_h)`, `monthly(...)`, `analyse(time, series, op)`,
  `to_markdown(res)`, `plot_all(res, out)`. Pure NumPy; no SWAN calls.
- `scripts/operations.py` with two subcommands:
  - `offshore RECORD... --lon --lat --ops ops.yaml -o OUT [--allow-coarse]`
  - `nearshore ENERGY_MAPS_OUT --ops ops.yaml -o OUT` (reads `points/<name>/series.npz`)
- Outputs in `OUT/<operation>/<point>/`: `operations.json` (with `standards_meta`:
  workflow `operations`, standards `["BS 6349-1-1:2013 Cl. 21, Annex E"]`, `not_assessed`
  listing ship motions, mooring and water-level limits), `operations.md` (monthly tables),
  and figures: monthly workable share with P10–P90 bars, window-length exceedance per
  season, monthly median and P90 waiting time.
- `scripts/wave_energy.py maps`: also write `points/<name>/series.npz` (4.2).
- `scripts/render_report.py` needs no change; Section 6 of the report gets an
  "Operational downtime" subsection that cites `operations.json` with `[Sn]` tags.

---

## 7. Tests (`tests/test_operations.py`)

Synthetic series with exact answers, no data downloads:

1. A square wave (12 h workable, 12 h not) gives 50% workable share, windows of exactly
   12 h, operability 0 for TR = 13 h and 1/12 for TR = 12 h, waiting times as hand-computed.
2. A gap in the time axis splits a window in two.
3. Limits combine with AND; a direction sector exempts hours outside it.
4. `alpha` scales only the Hs limit used in 5.3.
5. TR defaults to 2 × `duration_h` when `contingency_h` is missing, and the output says so.
6. A 3-hourly record is refused without `--allow-coarse` and carries the caveat with it.
7. An operations file with no limits or no `source` is refused.
8. Monthly assignment by run start; a run across a month boundary is counted once.

`tests/test_kb.py` keeps passing once the KB page (section 8) exists.

---

## 8. Docs and skills (same PR as the code, per `AGENTS.md`)

- New KB page `docs/kb/operations.md` from `docs/kb/_template.md`, written for any site:
  method, parameters and the regime guidance of section 2. Site numbers go only in
  `docs/kb/sites/pelabuhanratu.md` and `docs/kb/sites/demak.md` (new "Operations" sections),
  linked from the page's "Lessons from sites". The page owns
  `src/swanagent/operations.py` and `scripts/operations.py`; added to `docs/kb/README.md`.
- `docs/kb/wave-energy.md`: the new `series.npz` output.
- Remove "weather windows not implemented" from `swan-runs.md`, `wave-energy.md` and
  `site-report.md`; keep the rest of those lines.
- New skill `.agents/skills/swan-operations/SKILL.md` (plain-language ask such as "how many
  days can the dredger work in August at the port entrance?" to the commands above). It
  must ask for the operation limits and their source, and never invent them.
- `docs/cheatsheet.md`, `README.md`, and a dated line in `docs/notes.md` (handoff log).
- `docs/report_template.md` Section 6: how to fill the downtime subsection.
- `docs/kb/references.bib`: add `jenkins2002wave` and `dnvstn001` (section 10).

---

## 9. Later (not in this spec)

- Water-level limits (tidal access, under-keel clearance) from the GTSM/STOFS hourly series
  in `docs/kb/water-levels.md`.
- Basin downtime inside harbours from port-grid SWAN runs (see `docs/kb/coastal-structures.md`
  on what SWAN can and cannot show there).
- A built-in alpha table once DNV-ST-N001 is checked.
- Combining with future climate (sea-level rise, wave climate change).

---

## 10. References

| Key | Reference | Status |
|---|---|---|
| `bs6349_1_1_2013` | BS 6349-1-1:2013 Maritime works, Cl. 21 operability and weather downtime, Annex E acceptable wave conditions for moored vessels (2025 edition: Cl. 31, Annex I) | verified (already in bib, checked against full text 2026-12-11) |
| `hersbach2020era5` | Hersbach et al. (2020), ERA5 global reanalysis | verified (already in bib) |
| `jenkins2002wave` | Jenkins, A. D. (2002), Wave duration/persistence statistics, recording interval, and fractal dimension. International Journal of Offshore and Polar Engineering 12(2), 109–113. Preprint arXiv:physics/0107045 | title, journal, volume and pages verified on the arXiv record 2026-12-12; no DOI confirmed, so none is given |
| `dnvstn001` | DNV-ST-N001 Marine operations and marine warranty (DNV standard) | document exists (dnv.com); the operation reference period and alpha-factor clauses are **unverified**. Do not quote clause numbers or table values until checked against the full text |

---

## 11. Acceptance criteria

Criteria 2 to 5 are worked examples that test the general method on two different regimes;
they do not make the method site-specific.

1. `pytest -q` passes, including `tests/test_operations.py` and `tests/test_kb.py`.
2. **Worked example, swell coast (Pelabuhan Ratu), offshore:** with a single limit `hs_max: 2.0` on the hourly
   1979–2025 record at 7.75°S, 106.25°E, the monthly non-workable share matches the table in
   section 2 within 1 percentage point.
3. **Worked example, swell coast, nearshore:** run on the existing wave-energy state runs
   (`swan-energy/pelabuhanratu`) at the port-entrance and bay points that are wet on that
   grid. Workable share is higher than offshore in every month, and `operations.md` lists
   any dry hours.
4. **Worked example, sheltered monsoon sea (Demak):** fetch the hourly ERA5 record (`hs,tp,dir,u10,v10`, 1979–2025) around
   110.30°E, 6.50°S and run an example small-craft operation (limits marked GUESSED). The
   monthly downtime peaks in December to February, and the output shows that wind or period
   limits, not Hs alone, set part of the downtime.
5. Example operations files `examples/operations_pelabuhanratu.yaml` and
   `examples/operations_demak.yaml`, with every limit marked GUESSED in `source`.
6. The Pelabuhan Ratu report Section 6 can replace its "Operational downtime: Not assessed"
   line with values from `operations.json` (report refresh itself is a separate PR).
7. No default limits, vessel tables, alpha tables, site names or site coordinates anywhere in
   `src/swanagent/operations.py` or `scripts/operations.py`.
