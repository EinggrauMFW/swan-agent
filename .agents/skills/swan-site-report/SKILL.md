---
name: swan-site-report
description: >-
  Write a short, traceable site report (Markdown plus PDF) from finished swan-agent
  results: an event hindcast, satellite validation, design waves and water levels. Every
  number is tagged with the file it came from. Use when the user asks for a site report,
  a summary of a site's wave climate, design conditions, wave energy resource or coastal impact
  (sediment transport, run-up, overtopping), or a write-up of SWAN results
  for an engineer or client.
---

# SWAN Site Report

Turns the outputs of the other swan-agent workflows into a two-page report with figures,
on the user's own computer. It writes no new model results: if a section's workflow has
not been run, either run it first (skills `swan-wave-model`, `swan-validate`,
`swan-design-waves`, `swan-wave-energy`, `swan-coastal-impact`) or leave the section out and say so under Limitations.

- **Template:** [report-template.md](./references/report-template.md)
- **Worked example** (paths relative to the `swan-agent` clone):
  `docs/examples/pelabuhanratu/report.md` and its PDF, `docs/examples/pelabuhanratu/report.pdf`.
- **Renderer:** `python scripts/render_report.py REPORT.md -o OUTDIR` writes a self-contained
  HTML file and, where Chrome, Chromium or Edge is installed, a PDF. Needs `pandoc`.

## Tool notes

- **Claude:** look at every figure with the Read tool before citing it; check the PDF
  pages as images after rendering.
- **Antigravity:** open images with `read_file`.

## 1. Collect the sources

List the result files before writing a word. Typical inputs, per workflow:

| Section | Files (in the run or results folder) |
|---|---|
| Event hindcast | `summary.md` or `swanagent summary RUNDIR`, `report.txt`, `figures/hs_map_peak.png` |
| Satellite check | `validation/altimetry.md`, `stats.json`, `altimetry_scatter.png` |
| Offshore extremes | `offshore/offshore.txt`, `offshore.json` (ERA5 cell, record years) |
| Nearshore design Hs | `results/design_hs.md`, `design.json` (`storm_peaks_swan`, fit parameters), `return_levels_<point>.png` |
| Water levels | `water_levels.md`, `water_levels.json`, `still_water_level_return_levels.png` |
| Structures | the coastal run's point table and `obstacles_zoom.png`; `docs/coastal.md` |
| Wave energy | `energy/offshore/energy.txt`, `energy.md`, `energy.json`, `occurrence_hs_te.png`, `monthly_power.png`; `energy/results/energy_points.md`, `energy_maps.json`, `power_map_seasons_*.png` (skill `swan-wave-energy`) |
| Coastal impact | `coast/stations.json`, `stations.png`; `coast/longshore/longshore.md`, `longshore.json`, `longshore_map.png`, `longshore_profile.png`; `coast/overtopping/overtopping.md`, `overtopping.json`, `overtopping_<structure>.png`, `runup_<beach>.png` (skill `swan-coastal-impact`). Copy the "Guessed" lists into the text. |

Give each file an ID (S1, S2, ...) in the section 7 table. Read the numbers from these files
(open JSON with Python when a value is not printed in a Markdown table). Do not take numbers
from memory, chat history or earlier reports: they go stale when a point moves or a run is
redone.

## 2. Write

Copy the template to a new folder (for example `reports/<site>/report.md`), copy the four
figures into `figures/` next to it, and fill it in:

- Every number carries a source tag `[Sn]`. A number you derived (a ratio, a percentage)
  cites the files it came from.
- Keep the text to about two pages. Section 1 is a table of the numbers a reader needs
  first; Table 2 holds design Hs at the main points.
- Say which output point is which. If a figure shows an old point position, say so in the
  caption.
- Limitations are concrete and numbered: missing measurements, unknown structure data,
  disagreeing sources (with the size of the disagreement), extrapolation, what was not
  modelled. Never drop a caveat that `docs/notes.md` lists for the site.
- Include the reproduce commands actually run (from `docs/cheatsheet.md`) and the
  swan-agent commit (`git rev-parse --short HEAD`).

## 3. Style pass

Plain technical English. Before rendering, check the draft for:

- vague claims without a number, place or date behind them;
- inflated words (crucial, robust, significant without a test, comprehensive);
- "not X but Y" constructions and filler transitions (Furthermore, Moreover, Additionally);
- em dashes (use commas, colons or brackets);
- a closing paragraph that only repeats the summary.

## 4. Render and check

```
python scripts/render_report.py reports/<site>/report.md -o reports/<site>/
```

Then open the PDF pages as images: tables must not overflow, figures must be legible, and
every `[Sn]` must exist in section 7. Give the user the Markdown and the PDF, and state the
report's status (draft, not reviewed by an engineer) in the reply.
