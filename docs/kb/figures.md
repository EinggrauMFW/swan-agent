---
workflow: figures
title: Figure style system and catalogue
skills: [swan-site-report]
modules: [src/swanagent/style.py]
scripts: []
tests: [tests/test_style.py]
related: [swan-runs, validation, design-waves, wave-energy, coastal-impact, operations, meshing, site-report]
verified: 2026-12-15 c3a1ae0
---

# Figure style system and catalogue

Provides a single theme, semantic colour/colormap, palette-validation, metadata, and caption-sidecar layer (`src/swanagent/style.py`) shared by every plotting routine in `swan-agent` and `scripts/`, displaying outputs from SWAN 41.51 [@booij1999third] and its metocean/coastal workflows. Every figure carries SI units, stated direction and datum conventions, embedded PNG/PDF provenance metadata, and a JSON sidecar listing its caption draft, sources, and any guessed or defaulted inputs. Do not hard-code hex colours, raw colormap names, `dpi`, or `rcParams` outside `src/swanagent/style.py` (enforced by `tests/test_style.py`).

## Scope

Questions this workflow answers:
- How do I switch all figures between default screen PNGs, journal vector PDFs, report PNGs, slides, greyscale print (`mono`), or a custom YAML theme?
- How do I validate a user theme for colour-vision deficiency (CVD), contrast, and perceptually monotonic colormaps?
- Which semantic colormap and colour roles correspond to each physical quantity?
- Where do figure captions, `[Sn]` sources, and guessed-input disclosures live for `swan-site-report`?

Questions it does **not** answer:
- Running SWAN simulations or computing statistics (see the workflow-specific KB pages).
- Infragravity/seiching, CFD overtopping hydraulics, vessel motions, morphodynamic seabed evolution, onshore flood inundation maps, or tidal-stream energy (out of scope for SWAN).

## Inputs and outputs

**Theme resolution precedence (highest first):**
1. CLI flag `--style NAME|path/to/theme.yaml` on any plotting command (`swanagent request/run/swn/bench/plot/validate/batch/mesh` and `scripts/*.py`).
2. Environment variable `SWANAGENT_STYLE`.
3. `Figure style:` line in `project-context.md` (searched in the working directory and parent directories; see `docs/kb/guides/project-context-template.md`).
4. Default built-in theme `swan`.

**Built-in themes (`src/swanagent/themes/*.yaml`):**
- `swan` (default): sans-serif 9 pt, matplotlib colormaps (`viridis`, `magma_r`, `RdBu_r`, `twilight`, `cividis`), PNG at 150 dpi.
- `journal`: Elsevier Coastal Engineering / Ocean Engineering target (`90` / `140` / `190` mm widths, 8 pt sans-serif, `cmocean` colormaps, PDF + PNG at 300 dpi).
- `report`: A4 160 mm width, 9 pt sans-serif, `cmocean` colormaps, PNG at 200 dpi, source footer enabled.
- `slides`: 16:9 (`254` mm width), 14 pt sans-serif, thick lines, PNG at 150 dpi, source footer enabled.
- `mono`: greyscale-safe print, monotonic lightness maps (`gray_r`/`Greys`), distinct luminance + line styles + markers.
- `forthewave`: house theme based on `journal` with serif typography (`DejaVu Serif`), clean frame, `cmocean` colormaps, and the `swan-agent` series palette.

**CLI (`swanagent style`):**
- `swanagent style list` — list built-in themes and descriptions.
- `swanagent style show [NAME|PATH]` — print the merged YAML of a theme.
- `swanagent style check [NAME|PATH] [--json] [--allow-unsafe-palette]` — validate schema, CVD separation, WCAG contrast, colormap monotonicity/symmetry/cyclicity, and greyscale printability.
- `swanagent style preview [NAME|PATH] [-o FILE.png]` — render a 6-panel preview sheet covering all figure families (Map, Time series, Spectrogram, Return levels, Validation scatter, Cross-shore profile).

**Outputs (`style.save`):**
- Primary and secondary image files for every format in `theme.formats` (`png`, `pdf`, `svg`), keeping vector text editable (`svg.fonttype = none`, `pdf.fonttype = 42`).
- Embedded PNG `tEXt` / PDF info metadata (`swan-agent` version, git commit, theme, CLI command, sources, UTC time).
- Sidecar `<stem>.json` (when `caption.sidecar` is true) holding `figure`, `figure_id`, `files`, `theme`, `created_utc`, `caption`, `units`, `direction_convention`, `vertical_datum`, `time_range`, `sources`, `guessed_inputs`, `defaulted_inputs`, `extrapolated`, and `unsafe_palette`.

## Method

1. **Semantic roles:** Callers request `style.cmap(role)` (`hs`, `period`, `power`, `depth`, `spectrum`, `occurrence`, `difference`, `direction`, `probability`), `style.color(role)` (`land`, `coast`, `structure`, `nest`, `reference`, `guessed`, `model`, `observed`, `analytic`, `offshore`), `style.series(i)`, `style.line_style(i)`, and `style.norm(role, vmin, vmax)`.
2. **Palette validation (`style.check_theme`):**
   - Simulates deuteranomaly, protanomaly, and tritanomaly at severity 100 (`colorspacious` when installed; Machado 2009 linear-RGB matrices fallback when absent) and computes pairwise CIEDE2000 $\Delta E_{00}$ across the first $N=4$ series colours. Fails below 10.0, warns below 15.0.
   - Computes WCAG 2.1 relative-luminance contrast ratio against `background` (warns below 3.0:1, fails below 2.0:1).
   - Rejects banned rainbow/non-monotonic colormaps (`jet`, `rainbow`, `hsv`, `nipy_spectral`, `gist_ncar`, `gist_rainbow`, `RdYlGn`, `Spectral`).
   - Verifies sequential lightness monotonicity (CAM02-UCS $J'$ or CIE $L^*$), diverging lightness symmetry, cyclic endpoint continuity, and greyscale luminance separation (required for `mono`).
   - Refuses failing user themes with a message naming the failing colour pair or colormap unless `--allow-unsafe-palette` is passed (which logs `unsafe_palette: true` in the sidecar).
3. **Optional dependencies:** `cmocean` and `colorspacious` live in the `plot` extra (`pyproject.toml`). If `cmocean` is absent, `style.cmap` falls back to safe matplotlib colormaps with a single `RuntimeWarning`. Missing system fonts fall back to matplotlib's bundled DejaVu fonts with a warning.

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Default theme | `swan` | `swanagent.style.DEFAULT_THEME` | this project | heuristic |
| Required colormap roles | 9 semantic roles | `swanagent.style.REQUIRED_CMAP_ROLES` | this project | heuristic |
| Required colour roles | 6 map/flag roles | `swanagent.style.REQUIRED_COLOR_ROLES` | this project | heuristic |
| Banned colormaps | jet, rainbow, hsv, RdYlGn, etc. | `swanagent.style.BANNED_CMAPS` | this project | heuristic |
| CVD failure / warning $\Delta E_{00}$ | 10.0 / 15.0 | `swanagent.style.check_theme` | this project | heuristic |
| Figure registry | `FIGURES` dict | `swanagent.style.FIGURES` | this project | heuristic |

## Data sources and access

None known. All themes and the preview fixture are bundled locally with no network access.

## SWAN quirks and workarounds

None known.

## Checks and validation

- `tests/test_style.py`: verifies all built-in themes against schema and palette checks, rejects `jet` and red-green pairs with clear pair-naming error messages, verifies `--allow-unsafe-palette` sidecar logging, verifies `SWANAGENT_STYLE` and `project-context.md` precedence, renders preview sheets + sidecars in every built-in theme (including PDF output for `journal`/`forthewave`/`mono`), and runs the repository-wide lint check banning hard-coded `cmap="..."`, hex colours, `dpi=`, and `rcParams` outside `src/swanagent/style.py`.

### Synthetic example gallery (`docs/kb/figures/`)

All images below are generated from synthetic data (no site measurements).

**Built-in theme preview sheets:**
- `swan` (default): ![swan theme preview](figures/preview_swan.png)
- `journal` (Elsevier 90/190 mm, sans-serif, `cmocean`): ![journal theme preview](figures/preview_journal.png)
- `forthewave` (house theme, serif, `cmocean`): ![forthewave theme preview](figures/preview_forthewave.png)
- `report` (A4 160 mm, source footer): ![report theme preview](figures/preview_report.png)
- `slides` (16:9, 14 pt, thick lines): ![slides theme preview](figures/preview_slides.png)
- `mono` (greyscale-safe print): ![mono theme preview](figures/preview_mono.png)

**Workflow examples (rendered with `forthewave`):**
- SWAN maps, time series, spectra, transect: [Hs map](figures/example_hs_map.png) · [time series](figures/example_timeseries.png) · [2D polar spectra](figures/example_spectra_polar.png) · [1D spectra](figures/example_spectra_1d.png) · [cross-shore transect](figures/example_transect.png)
- Design waves & validation: [return levels](figures/example_return_levels.png) · [altimetry scatter](figures/example_altimetry_scatter.png)
- Wave energy: [Hs-Te occurrence & energy](figures/example_occurrence_hs_te.png) · [monthly power](figures/example_monthly_power.png) · [exceedance](figures/example_exceedance.png) · [power rose](figures/example_power_rose.png)
- Operations: [monthly operability](figures/example_monthly_operability.png) · [waiting time](figures/example_waiting_time.png) · [window lengths](figures/example_window_lengths.png)
- Coastal impact: [EurOtop overtopping](figures/example_overtopping.png) · [Stockdon beach run-up](figures/example_runup.png)

## Limitations and open issues

- Default `swan` series colour 4 (`#e09f00`) has WCAG contrast 2.30:1 against white (above 2.0:1, below 3.0:1); `check_theme` reports this as a warning rather than an error to preserve the 8-colour categorical palette.
- Phase 2–4 new figures (roses, environmental contours, domain setup map, agitation map, Q-Q plot, TWL time series, etc.) are registered in `style.FIGURES` with `status: "N"` and will be implemented incrementally.
- Candidate bibliography entries for plotting/colour theory (Thyng et al. 2016 `cmocean`, Crameri et al. 2020) are not yet added to `references.bib` pending `swanagent.refcheck`.

## Lessons from sites

None known.

## Decisions

- 2026-12-15 (Faris): `journal` targets Elsevier Coastal Engineering / Ocean Engineering (90 / 140 / 190 mm, 8 pt sans-serif, PDF + PNG at 300 dpi, `cmocean` colormaps); `swan` retains matplotlib colormaps for visual continuity; house theme named `forthewave` (serif, clean frame, `cmocean` colormaps, `swan-agent` series palette).

## References

- [@booij1999third]
