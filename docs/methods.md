# swan-agent methods

This document describes each workflow in swan-agent as the code implements it: the equations,
the parameter values, the defaults the code picks when the request leaves them out, and the
primary reference for each method. It also says where the code departs from the paper, so a
reviewer can check each step against the literature.

Written 2026-12-11 against `main` at commit `ca3a919` (after PR 40). When the code changes,
the module named in each section is the source of truth.

**How to read the references.** Each reference in the list at the end carries a check mark:

- **✓** the bibliographic details (authors, year, journal, volume, pages and DOI where given)
  were confirmed on 2026-12-11 against a publisher page, a library index, or the SWAN 41.51
  Scientific/Technical manual's reference list;
- **○** the citation is standard but its DOI could not be resolved from this environment.
  Check it before you quote it.

Conventions used throughout the code and this document: directions are nautical and
"coming from", clockwise from north (SWAN `SET NAUTICAL`). Water levels are positive up from
the bathymetry datum, which is mean sea level for GMRT/GEBCO. $g = 9.81$ m/s², and sea water
density $\rho = 1025$ kg/m³ unless stated.

---

## Contents

1. [SWAN runs: physics and numerics](#1-swan-runs-physics-and-numerics)
2. [Boundary and wind forcing](#2-boundary-and-wind-forcing)
3. [Water levels: tide and surge](#3-water-levels-tide-and-surge)
4. [Validation against satellite altimetry](#4-validation-against-satellite-altimetry)
5. [Design waves (extreme values)](#5-design-waves-extreme-values)
6. [Coastal structures: obstacles, diffraction, setup](#6-coastal-structures-obstacles-diffraction-setup)
7. [Wave energy resource](#7-wave-energy-resource)
8. [Coastal impact: longshore transport, shoreline change, overtopping, run-up](#8-coastal-impact)
9. [Model checks (benchmark and reference solutions)](#9-model-checks)
10. [Corrections to the earlier workflow overview](#10-corrections-to-the-earlier-workflow-overview)
11. [Not implemented](#11-not-implemented)
12. [References](#12-references)

---

## 1. SWAN runs: physics and numerics

Code: `src/swanagent/request.py` (request to spec), `src/swangen/generator.py` (spec to
`.swn`), `src/swan_runner` (runs SWAN). Model: SWAN 41.51 (Booij et al., 1999; Ris et al.,
1999), the third-generation spectral action balance model.

### 1.1 Physics presets

A request names a preset or gives a physics dict. The presets (`request.py`, `PRESETS`):

| preset | commands written | intent |
|---|---|---|
| `coastal` (default for site runs) | `GEN3`, `BREAKING`, `FRICTION`, `TRIAD` | nearshore runs |
| `swell` | same as `coastal` | swell-dominated coasts |
| `ocean` | `GEN3` | deep water |
| `propagation` | `OFF WINDG`, `OFF QUAD`, `OFF WCAP` | linear propagation only |

The code writes the bare keywords, so SWAN 41.51 applies its own defaults. Those defaults,
read from the SWAN 41.51 User Manual (section 4.5) and confirmed in the `.prt` files of the
benchmark runs (`docs/benchmarks.md`), are:

| process | SWAN 41.51 default | formulation | coefficients | reference |
|---|---|---|---|---|
| Wind input | `GEN3 WESTH` | Yan (1987), modified | (built in) | Yan (1987) |
| Whitecapping | `GEN3 WESTH` | saturation-based, Alves and Banner (2003) adapted by Van der Westhuysen et al. (2007) | $C_{ds} = 5.0\times10^{-5}$, $B_r = 1.75\times10^{-3}$ | Van der Westhuysen et al. (2007) |
| Wind drag | `DRAG WU` | Wu (1982) | | Wu (1982) |
| Quadruplets | `QUAD` iquad 2 | Discrete Interaction Approximation (DIA) | $\lambda = 0.25$, $C_{nl4} = 3\times10^7$ | Hasselmann et al. (1985) |
| Depth-induced breaking | `BREAKING CONSTANT` | bore model, constant breaker index | $\alpha = 1.0$, $\gamma = 0.73$ | Battjes and Janssen (1978) |
| Bottom friction | `FRICTION JONSWAP CONSTANT` | JONSWAP empirical | $C_{f} = 0.038$ m²/s³ | Hasselmann et al. (1973); value from Zijlema et al. (2012) |
| Triads | `TRIAD DCTA` | Distributed Collinear Triad Approximation, collinear only | $trfac = 4.4$, $p = 4/3$ | Booij et al. (2009) |

Whitecapping in this formulation (SWAN technical manual eq. 2.49):

$$S_{ds,break}(\sigma,\theta) = -C'_{ds}\left(\frac{B(k)}{B_r}\right)^{p/2}\left(\tanh kh\right)^{(2-p_0)/4}\sqrt{gk}\,E(\sigma,\theta),\qquad B(k)=\int_0^{2\pi} c_g k^3 E(\sigma,\theta)\,d\theta$$

Depth-induced breaking (Battjes and Janssen, 1978, as in SWAN):

$$D_{tot} = -\tfrac14\,\alpha_{BJ}\,Q_b\,\frac{\bar\sigma}{2\pi}\,H_{max}^2,\qquad H_{max} = \gamma d,\qquad \frac{1-Q_b}{\ln Q_b} = -\left(\frac{H_{rms}}{H_{max}}\right)^2$$

Bottom friction:

$$S_{ds,b}(\sigma,\theta) = -C_{f}\,\frac{\sigma^2}{g^2\sinh^2 kd}\,E(\sigma,\theta),\qquad C_f = 0.038\ \text{m}^2\text{s}^{-3}$$

**Choices the code makes on top of the SWAN defaults** (each is written to the run report):

- **No wind, no quadruplets.** When a run has no wind the builder adds `OFF QUAD`, because
  SWAN 41.51 stops with quadruplets and zero wind (`request.py`, around line 1734).
- **`ocean` still breaks waves.** The `ocean` preset writes no `BREAKING` command, but SWAN
  41.51 applies depth-induced breaking unless `OFF BREAKING` is given (User Manual, BREAKING).
  Only the `coastal`/`swell` presets add friction and triads.
- **Mud.** `mud:` writes `MUD` with the Ng (2000) two-layer viscous model. Defaults are
  $\rho_m = 1300$ kg/m³ and $\nu_m = 0.0076$ m²/s (SWAN defaults). The builder caps the mud layer
  thickness at **0.5 × the water depth at the lowest water level** (`MUD_MAX_FRACTION`). The
  reason: Ng's model assumes a mud layer thin compared with the water depth, and in SWAN 41.51
  a layer several times thicker than the water gave a negative wave number, NaN, and Hs = 0 on
  the whole grid while SWAN still reported a normal end (found at Demak). The cap is a
  numerical guard. Ng (2000) gives no value for it.
- **Vegetation.** `vegetation:` writes `VEGETATION` with method 1, Suzuki et al. (2011), the
  layered extension of Mendez and Losada (2004). Method 2 (Jacobsen et al., 2019) can be
  chosen. Drag, stem diameter, height and density come from the request. There are no defaults.

### 1.2 Spectral and computational grid

- Spectral grid: full circle, 36 directions (10°), $f_{low} = \min(0.03,\ 0.5/T_{p,max})$ Hz to
  $f_{high} = 1.0$ Hz, $msc = \mathrm{round}(\ln(f_{high}/f_{low})/\ln 1.1)$ so steps are about 10 %
  (`request.py`, line ~369). The 10 % step matches what the DIA needs (User Manual, QUADRUPL).
- Computational grid: regular, from the request's `resolution` or `resolution_m`. Curvilinear
  grids are supported.
- Bathymetry: GMRT or GEBCO elevation resampled to the grid, with optional local edits (land
  polygons, dredged areas; `bathyedit.py`, see section 6.4).

### 1.3 Boundaries and nesting

- Open sides: every grid side whose outward normal lies within **75°** of the incoming mean
  wave direction and that is at least 50 % wet (depth > 0.5 m) gets a boundary
  (`pick_sides`).
- Nesting: the parent run writes 2D spectra along the nest outline (`NGRID` + `NESTOUT`,
  hourly in time-varying runs). The nest reads them on all four sides (`BOUN NEST`) and uses
  the same wind, physics and times. The nest must lie inside the parent grid, with cells no
  larger than the parent's.

### 1.4 Numerics

- Stationary runs: SWAN defaults (`SORDUP` scheme, `STOPC` stopping criterion).
- Time-varying runs: a stationary run at the start time first (`time.spinup`, default on).
  Outputs every hour, maps every 3 h. Default scheme is Stelling–Leendertse (S&L). The
  builder switches to first-order `PROP BSBT` when the Courant number
  $C = c_{g,deep}\,\Delta t / \Delta x_{min}$, with $c_{g,deep} = gT_p/4\pi$, exceeds about 10,
  because SWAN 41.51 stops on S&L above that.
- Diffraction runs: see section 6.2.

---

## 2. Boundary and wind forcing

Code: `src/swanagent/providers.py`, `src/swanagent/era5spec.py`.

### 2.1 Parametric spectra (constant or time series)

`waves: {hs, tp, dir}` or a series writes `BOUND SHAPE JONSWAP 3.3 PEAK DSPR DEGREES` and
`BOUNDSPEC SIDE ... CONSTANT PAR` (or a TPAR file per point).

- Spectral shape: JONSWAP (Hasselmann et al., 1973), $\gamma = 3.3$, period = peak period.
- Directional spreading given in degrees, which SWAN reads as the directional standard
  deviation. **Default 25°.**

### 2.2 ERA5 integrated parameters (TPAR)

`ERA5BoundaryTPAR`: at each boundary point (default every 0.25° along a side) the nearest ERA5
cell with wave data gives an hourly series of $H_s$ (`swh`), $T_p$ (`pp1d`), mean direction
(`mwd`) and directional width (`wdw`, radians, converted to degrees). Reference for ERA5:
Hersbach et al. (2020).

Departures and guards:

- Directional width is floored at **10°**.
- Where ERA5 has $H_s$ but no $T_p$ (found in the Java Sea), $T_p$ is filled from the mean
  period: $T_p = r\,T_{m-1,0}$, where $r$ is the median $T_p/T_{m-1,0}$ at that cell (1.15 if
  none).
- Gaps are filled by holding the last good value, because SWAN reads `nan` in a TPAR file
  and then computes $H_s = 0$ everywhere.
- The ERA5 wave fields are integrated parameters, so a bimodal sea (swell plus wind sea) is
  forced as one JONSWAP peak. Section 2.3 avoids this.

### 2.3 ERA5 2D spectra

`era5spec.py` reads ERA5 parameter 251 (`d2fd`, 2D wave spectra) from the CDS
`reanalysis-era5-complete` dataset and writes one SWAN `.sp2` file per boundary point.

Encoding and conversion as coded:

- Values are $\log_{10}$ of variance density in m² s rad⁻¹. Missing values are 0.
  ECMWF's wave-parameter documentation confirms the unit m² s/rad.
- 30 frequencies, $f_n = 0.03453 \times 1.1^{\,n-1}$ Hz.
- 24 directions, bin centres $7.5° + 15°k$, in the "going to" convention.
- Conversion: $E_{deg} = 10^{v}\cdot\pi/180$ (per radian to per degree), and direction
  $\theta_{from} = (\theta_{to} + 180°) \bmod 360°$.

**Status:** this path was verified only with synthetic spectra (same sea state through TPAR
and through `.sp2`: $H_s$ within 0.2 %, direction within 0.1°). A real ERA5 2D-spectra
download for Pelabuhan Ratu never came back from the CDS queue (December 2026), so no
real-data comparison exists yet. The "going to" convention of the ECMWF directions was taken
from ECMWF's 2D-spectra page. The parameter document I checked does not state it, so it
should be confirmed on the first real file (for example, swell from the southwest should give
a mean direction near 225° after conversion).

### 2.4 WAVEWATCH III spectra

`WW3Spectra` reads WW3 point or gridded spectra (NetCDF or ASCII), converts them to
ascending Hz, nautical "coming from" degrees and m²/Hz/deg, and writes `.sp2` files like 2.3.
Reference model: WAVEWATCH III (WW3DG). It has no site validation in the project yet.

### 2.5 Wind

`wind: {era5: file.nc}` reads hourly ERA5 10 m $u$, $v$ (Hersbach et al., 2020) as a
non-stationary `INPGRID WIND`. Constant and uniform-series winds are also supported. SWAN
converts $U_{10}$ to $u_*$ with its default drag law, Wu (1982).

---

## 3. Water levels: tide and surge

### 3.1 STOFS-2D-Global (recent periods, 2023 onwards)

Code: `src/swanagent/tide.py`. NOAA's STOFS-2D-Global is an operational global ADCIRC model
forced by GFS (NOAA Technical Report NOS CS 42; Funakoshi et al., 2025). The global ADCIRC
mesh design is described in Pringle et al. (2021). The code reads the hourly `fields.<kind>.nc`
of each day's t00z cycle from the public S3 bucket `noaa-gestofs-pds`:

- `htp`: astronomical tide only (harmonic prediction);
- `cwl`: combined water level, tide plus GFS-forced surge;
- `swl`: surge only.

The mesh nodes inside the box are interpolated to a regular lon/lat grid. Land cells take the
nearest wet node. Levels are relative to the model's mean sea level, which the code treats as
equal to the bathymetry's mean sea level. That is an assumption, and it has not been checked
against a tide gauge.

### 3.2 GTSM reanalysis (1950 to 2024)

Code: `src/swanagent/gtsm.py`. Dataset: *Global sea level change time series from 1950 to 2050
derived from reanalysis and high resolution CMIP6 climate projections*, Copernicus CDS, DOI
10.24381/cds.a6d42d60, experiment `reanalysis`, GTSM v3 forced by ERA5 (Muis et al., 2016;
Muis et al., 2020). Variables used: total water level, storm surge residual, tidal elevation,
annual mean sea level. Levels are relative to mean sea level 1986–2005.

### 3.3 Harmonic tide and storm water levels

Code: `src/swanagent/waterlevel.py`.

- **Harmonic fit.** UTide (Codiga, 2011; Python port) with ordinary least squares, nodal
  corrections, no trend, and 22 constituents: M2, S2, N2, K2, K1, O1, P1, Q1, 2N2, MU2, NU2,
  L2, T2, J1, OO1, M4, MS4, MN4, M3, MK3, MM, MF. It is fitted to the hourly GTSM tide.
- **Robust refit.** After a first fit, days whose residual RMS exceeds
  $\max(4\times\text{median daily RMS},\ 0.05\ \text{m})$ are dropped and the fit is repeated
  once.
- **Tide levels.** HAT and LAT are the max and min of a 19-year hourly prediction
  (2006–2024, one nodal cycle). MHWS $= a_{M2} + a_{S2}$, MHWN $= a_{M2} - a_{S2}$ (and
  symmetric lows). These are the semidiurnal definitions. On a mixed tide such as the south
  coast of Java they are only indicative, and the code says so in its docstring. A mixed-tide
  convention, for example MHHW and MLLW from the prediction, is not implemented.
- **Storm water level.** The level a storm "meets" is the highest still-water level within
  **±3 h** of the offshore $H_s$ peak (`half_window = 3`). Inside the hourly GTSM months it
  is the GTSM total. Elsewhere it is harmonic tide + that year's mean sea level + the
  day's maximum GTSM surge (a mild overestimate). After 2024 it is tide + last mean sea level,
  with no surge.
- **Extreme still-water levels.** GEV on annual maxima of GTSM daily maxima (section 5.1).

---

## 4. Validation against satellite altimetry

Code: `src/swanagent/validate.py`.

**Data.** IMOS multi-mission altimeter database, `Wave-Wind-Altimetry-DM00` (Ribal and Young,
2019). The code uses calibrated Ku-band $H_s$ (`SWH_KU_CAL`) at 1 Hz (about 6–7 km along
track), all missions active in the run period.

**Colocation.**

- Each altimeter point is matched to the model $H_s$ map: bilinear in space, linear in time
  between map outputs. The finest nested grid holding the point wins.
- A point is scored when: quality flag = 1; distance to coast ≥ **15 km** (`min_coast_km`);
  all four surrounding model cells are wet; and it is after **12 h** of spin-up. Points within
  15 km of the coast are reported separately as "not trusted".
- Passes are split where consecutive points are more than 600 s apart.

**Statistics** over the $n$ scored points (model $m$, observation $o$):

$$\text{bias} = \overline{m-o},\quad \text{RMSE} = \sqrt{\overline{(m-o)^2}},\quad SI = \frac{\text{RMSE}}{\bar o},\quad r = \text{Pearson},\quad \text{slope}_{sym} = \sqrt{\frac{\sum m^2}{\sum o^2}}$$

Notes for a reviewer:

- $SI$ is the non-centred form (RMSE over the observed mean). Some wave-model studies use a
  centred form that removes the bias first (Mentaschi et al., 2013). The two differ when the
  bias is large.
- 1 Hz points along one pass are strongly correlated. The report gives the number of passes
  next to $n$. A week usually gives only a few passes, so the scores are indicative and carry
  no confidence interval.
- The optional ERA5 baseline (`--era5`) scores ERA5 $H_s$ on the same points, so you can see
  whether SWAN improves on its own forcing.

---

## 5. Design waves (extreme values)

Code: `src/swanagent/extremes.py`, `src/swanagent/transfer.py`, `scripts/design_waves.py`.

### 5.1 Offshore extremes

Record: hourly ERA5 $H_s$ at the nearest ERA5 cell with more than 90 % data, 1979 onwards
(47 years at Pelabuhan Ratu).

**Annual maxima + GEV** (Coles, 2001, ch. 3):

- Annual maximum of each year with at least 80 % data coverage. The "year" can start in
  another month (`season_start_month`) so that one monsoon season is not split.
- Fit: maximum likelihood (Nelder–Mead on $\xi$, $\mu$, $\ln\sigma$), started from the
  L-moment / probability-weighted-moment estimate (Hosking et al., 1985):
  $c = 2/(3+t_3) - \ln 2/\ln 3$, $k = 7.8590c + 2.9554c^2$, $\xi = -k$. The L-moment estimate
  is the fallback if the likelihood fit fails.
- **Shape bound:** $\xi$ is clipped to $[-0.5,\ 0.5]$ (`XI_MAX`). This is a guard against
  unphysical tails on short samples. It is not in Coles (2001).
- Return level:
  $$x_T = \mu + \frac{\sigma}{\xi}\left[(-\ln F)^{-\xi} - 1\right],\qquad F = e^{-1/T}$$

**Peaks over threshold + GPD** (Coles, 2001, ch. 4; Davison and Smith, 1990):

- Declustering: exceedances separated by less than **48 h** below the threshold belong to one
  storm, and each storm gives its peak.
- Threshold: peaks are first found above the 90th percentile of $H_s$. The threshold is then
  set halfway between the $n$-th and $(n+1)$-th largest peak, with $n$ = **3 storms per year**
  × record years. `threshold_stability` reports $\xi$ and the 100-year level for 1.5 to 8
  storms per year, so the choice can be checked.
- Fit: maximum likelihood from an L-moment start, $\xi$ clipped to $[-0.5, 0.5]$.
- Return level with Poisson rate $\lambda$ (storms per year):
  $$x_T = u + \frac{\sigma}{\xi}\left[(\lambda T)^{\xi} - 1\right]$$

**Return period convention.** $T$ is the mean time between exceedances in both methods. For
the GEV that means $F = e^{-1/T}$ instead of the usual $F = 1 - 1/T$. The two differ by less
than 1 % for $T \ge 10$ years. The 1-year level only exists in the first form.

**Uncertainty.** Nonparametric bootstrap, 1000 resamples, 90 % intervals. For POT the storm
count is resampled too (Poisson). Plotting positions on the return-level plot: Gringorten
(1963), $p_i = (i - 0.44)/(n + 0.12)$.

### 5.2 Offshore-to-nearshore transfer (storm-event method)

Running SWAN for every hour of 47 years is too expensive, so the code runs SWAN for a sample of
storms and fits a regression per output point.

1. **Storm catalogue:** every independent storm (48 h separation) above the 90th percentile
   offshore, with $T_p$ and direction at the peak.
2. **Selection** (`select_storms`): the 30 largest by $H_s$; then up to 8 more, so that each
   direction bin has at least two storms; then 4 moderate storms near the median, spread over
   direction. The direction bins are 5 bins with about equal storm counts from the site's own
   storm directions (`direction_bins`, unwrapped at the largest empty arc), or fixed edges
   given with `--dir-bins`. Before 2026-12-11 the Pelabuhan Ratu edges
   `(150, 195, 215, 235, 255, 300)°` were used for every site.
3. **SWAN runs** for each selected storm, 36 h before to 12 h after the peak, with real ERA5
   wind and boundary waves. The optional GTSM water level runs hour by hour (section 3.3).
4. **Transfer fit** at each nearshore point, by least squares:
   $$\ln H_{s,near} = a + b\ln H_{s,off} + c\ln T_p + d\cos\theta + e\sin\theta\ [+\,f\,\eta]$$
   where $\eta$ is the storm water level, used when the storms carry one. The residual
   scatter $\sigma$ is from leave-one-out cross-validation.
5. **Every catalogue storm** goes through the fit, and section 5.1 runs on the nearshore
   series. The bootstrap adds a random $N(0,\sigma)$ in log space to each value, so the
   intervals include the transfer scatter.

**Literature context and departures.** Selecting a subset of sea states, running SWAN on them
and reconstructing the nearshore climate is the hybrid downscaling idea of Camus et al.
(2011). Their method selects cases with a maximum-dissimilarity algorithm and interpolates with
radial basis functions. swan-agent selects by storm size and direction bins and uses a
log-linear regression. The regression is simple and stable with about 40 storms, but it
cannot represent a depth-limited cap (a nearshore $H_s$ that stops growing with offshore
$H_s$) except through the water-level term. It also extrapolates beyond the offshore $H_s$
range of the training storms, and that range is reported (`hs_range`). Design values above
the largest simulated storm should be read with that in mind. Goda (2010) is the general
reference for design-wave practice.

---

## 6. Coastal structures: obstacles, diffraction, setup

Code: `request.py` (`_obstacle`, `_coastal_physics`), `swangen/generator.py` (OBSTACLE),
`src/swancheck/coastal.py` (reference solutions), `scripts/validate_coastal.py`.

### 6.1 Obstacles (breakwaters as sub-grid lines)

A breakwater is a polyline written as SWAN `OBSTACLE`. Transmission options:

| request | SWAN command | formula | reference |
|---|---|---|---|
| `transmission: 0.3` | `TRANSM 0.3` | constant $K_t$ | |
| `crest:` only (default when a crest is given) | `DAM GODA hgt [alpha beta]` | $K_t = 0.5\left[1-\sin\left(\frac{\pi}{2\alpha}\left(\frac{F}{H_i}+\beta\right)\right)\right]$ for $-\beta-\alpha \le F/H_i \le \alpha-\beta$ ($K_t = 1$ below, 0 above); default $\alpha = 2.6$, $\beta = 0.15$ (dam with 1:1.5 slope) | Goda et al. (1967), coefficients from Seelig; SWAN tech. manual eq. 2.131 and table 2.1 |
| `transmission: dangremond` + crest, slope, width | `DAM DANGREMOND hgt slope Bk` | $K_t = -0.4\frac{F}{H_i} + 0.64\left(\frac{B}{H_i}\right)^{-0.31}\left(1-e^{-0.5\xi_p}\right)$, bounded 0.075–0.9; SWAN switches to the wide-crest form when $B > 10H_i$ | d'Angremond et al. (1996); SWAN tech. manual eq. 2.132–2.133 |
| `trans1d` / `trans2d` | `TRANS1D` / `TRANS2D` | frequency (and direction) dependent $K_t$ table | SWAN 41.51 |

$F$ is the freeboard (crest minus water level), $H_i$ the incident $H_s$, $B$ the crest width
and $\xi_p = \tan\alpha/\sqrt{H_i/L_{0p}}$. SWAN treats the transmission as independent of
direction and leaves the spectral shape unchanged. The SWAN technical manual says the Goda formula is
valid only for slopes gentler than about 1:0.7.

Reflection: `REFL coef`, specular by default, which needs a full-circle spectrum.

Code guards found by testing (`docs/coastal.md`): an obstacle corner lying exactly on a grid
line got its transmission applied twice in SWAN 41.51 (0.2 became 0.04), so the builder moves
such corners a quarter cell off the line. An obstacle shorter than one cell is flagged, because
SWAN may not see it.

### 6.2 Diffraction

`diffraction: true` writes `DIFFRACTION 1 0.2 n 1`, the phase-decoupled refraction–diffraction
approximation of Holthuijsen et al. (2003). The diffraction parameter comes from a smoothed
wave field (SWAN manual, DIFFRACTION):

- smoothing coefficient $a = 0.2$;
- number of passes $n = \mathrm{round}\left(L^2 / (12\,\Delta x^2)\right)$, clamped to 1–20,
  where $L$ is the wavelength at $T_{p,max}$ and the median wet depth. The filter width is
  $\varepsilon_x = \tfrac12\sqrt{3n}\,\Delta x$, about $L/4$;
- in stationary runs, under-relaxation `NUM STOPC STAT 50 0.01` (the manual's advice).

The manual asks for cells of $L/10$ to $L/5$ near the tip. When the cells are coarser, the
code warns that the shadow edges will be smeared.

Departure from the manual: the manual recommends under-relaxation first and smoothing as an
alternative. The code always uses smoothing, because in testing the breakwater-tip case with
under-relaxation alone did not converge (55–72 % of wet points after 50 iterations) and grew
spikes at the grid edges. With smoothing it converged in 8 iterations and matched the Fresnel
reference (section 9).

Holthuijsen et al. (2003) and the SWAN manual both state that the approximation does not
handle diffraction in harbours or in front of reflecting structures well. It is reasonable
behind breakwaters with a beach downwave.

### 6.3 Wave setup

`setup: true` writes `SETUP`. SWAN adds the wave-induced setup from the radiation-stress
divergence (Longuet-Higgins and Stewart, 1964) to the depth during the computation. Setup is
zero at the deepest grid point unless `supcor` is given.

- Refused on lon/lat grids, because SWAN 41.51 does not compute setup correctly in spherical
  coordinates (manual). Setup runs must be Cartesian.
- Valid for open coasts only, not closed basins (manual).

### 6.4 Bathymetry edits for harbour grids

`bathyedit.py`: land polygons (OpenStreetMap coastline) become dry cells at +3 m. Wet cells
that the source grid had too shallow get $d = d_{min} + s\cdot\text{distance to land}$ (defaults
$d_{min} = 0.5$ m, $s = 0.02$). Polygons can also set a fixed depth or a minimum depth (dredged
channel). These are engineering edits with no literature reference, and the report lists
every edit.

---

## 7. Wave energy resource

Code: `src/swanagent/energy.py`, `scripts/wave_energy.py`. Standard followed:
IEC TS 62600-101 (edition 1.0, 2015; edition 2.0 was published in 2024). Comparable global
studies: Cornett (2008), Gunn and Stock-Williams (2012).

### 7.1 Wave power

Omnidirectional power per metre of crest, from $H_s$ and energy period $T_e$:

$$P = \frac{\rho g H_s^2}{16}\,c_g(T_e, h)\qquad\xrightarrow{\text{deep water}}\qquad P = \frac{\rho g^2}{64\pi}H_s^2 T_e \approx 0.491\,H_s^2T_e\ \text{kW/m}$$

with $\rho = 1025$ kg/m³. $c_g$ from linear dispersion, solved by Newton iteration from the
explicit start of Guo (2002):
$k_0h\,(1 - e^{-(k_0h)^{1.25}})^{-0.4}$ with $k_0 = \omega^2/g$.

$T_e = T_{m-1,0} = m_{-1}/m_0$:

- ERA5 `mwp` is $T_{m-1,0}$. The ECMWF wave-parameter documentation defines the mean wave
  period from the $-1$ moment.
- SWAN output `TMM10` is $T_{m-1,0}$.
- When only $T_p$ is known: $T_e = \alpha T_p$, with $\alpha = 0.90$ (JONSWAP, $\gamma = 3.3$)
  or 0.86 (Pierson–Moskowitz), the values the code attributes to IEC TS 62600-101. The
  standard is paywalled, so check the exact table there.

From a SWAN point spectrum, the code also computes the exact flux
$P = \rho g\int c_g(f)E(f)\,df$ and the net flux from `TRANSP`. On a test beach ($H_s$ 2.1 m,
$T_e$ 8.8 s, 9 m depth) the three give 21.3, 20.1 and 18.9 kW/m.

### 7.2 Statistics

- Occurrence and energy tables in $H_s \times T_e$ bins of 0.5 m × 1 s (IEC bin sizes), in
  hours/year and MWh/m/year.
- Monthly, seasonal and annual means; interannual coefficient of variation of the annual
  means; linear trend of annual means (kW/m per decade); exceedance curves; directional
  distribution in 16 sectors.
- `device_yield` multiplies an occurrence table by a device power matrix. No device matrix
  ships with the code (see section 11).

### 7.3 Power maps from SWAN (representative sea states)

1. The offshore record is binned in $H_s$ (edges 0, 0.5, …, 4, 5, 6, 8, 12 m) × $T_e$ (2 s) ×
   direction (22.5°). Bins are kept in order of the energy they carry until **99 %** of the
   total energy (or 80 states).
2. Each kept bin becomes one stationary SWAN state: $H_s = \sqrt{\overline{H_s^2}}$,
   power-weighted $T_e$ and direction, JONSWAP $\gamma = 3.3$, $T_p = T_e/0.90$, spreading
   **25°**, **no local wind** (`--wind` keeps the template's wind).
3. Every record hour is assigned to the nearest kept state, with the distance in units of
   (0.5 m, 2 s, 22.5°).
4. Mean maps: each hour contributes $P_{SWAN,state}(x,y)\times P_{off}(t)/P_{off,state}$.

Departures and limits a reviewer should weigh:

- **Linear scaling within a state.** Step 4 assumes nearshore power is proportional to offshore
  power within a bin. That holds for linear propagation (refraction, shoaling) but not where
  breaking or friction dominate, where the ratio falls as $H_s$ rises. The bins are narrow in
  $H_s$, which limits the error, but there is no estimate of it.
- **No local wind.** Without wind, the maps leave out local generation inside the domain, so
  the nearshore power is a lower bound, mostly for sheltered areas and short-period sea.
- **Unimodal spectra.** Every state is a single JONSWAP peak with fixed spreading. Bimodal
  seas (swell plus wind sea) are merged into one peak.
- **Te/Tp ratio.** $T_p = T_e/0.9$ assumes $\gamma = 3.3$. For broad swell spectra the ratio
  differs, which shifts the period SWAN propagates.

---

## 8. Coastal impact

### 8.1 Shore stations and waves at breaking

Code: `src/swanagent/sediment.py`, `scripts/coastal_impact.py`.

- **Stations.** The shoreline (0 m contour or a given polyline) is smoothed over 1000 m.
  Stations sit every 500 m, each moved out along the seaward normal to the **10 m** contour
  (at most 4000 m). Each keeps the shore-normal bearing.
- **Breaking transformation** (`breaking_waves`): from the station depth, $H_s$ and angle are
  carried shoreward with linear shoaling and Snell refraction over straight, parallel contours.
  The breaker depth is where $H_s = \gamma_b h$ with $\gamma_b = 0.78$, found by bisection.
  Waves already breaking at the station keep their values, and waves leaving the coast give
  zero transport.

Departure: SWAN already computes refraction and breaking over the real bathymetry. Using
straight parallel contours from 10 m depth inshore is the standard bulk-formula approach, but
it ignores the real nearshore bathymetry between the station and the shoreline.

### 8.2 Longshore transport

**CERC** (Shore Protection Manual, 1984; Coastal Engineering Manual, EM 1110-2-1100, Part III,
eq. III-2-7a, USACE 2002):

$$Q = \frac{K\rho\sqrt{g}}{16\sqrt{\gamma_b}\,(\rho_s - \rho)(1-n)}\,H_{sb}^{5/2}\sin 2\theta_b$$

$K = 0.39$ with significant breaker height ($K = 0.92$ with $H_{rms}$), $\gamma_b = 0.78$,
$\rho_s = 2650$ kg/m³, $n = 0.4$. $Q$ in m³/s.

**Kamphuis (1991)**, volume form:

$$Q = \frac{C}{(\rho_s-\rho)(1-n)}\,H_{sb}^{2}\,T_p^{1.5}\,m_b^{0.75}\,D_{50}^{-0.25}\,\sin^{0.6}(2\theta_b)$$

with $m_b$ the beach slope from breaker line to shoreline and $D_{50}$ in metres.

- **Coefficient $C = 2.27$**, Kamphuis's simplified expression for the immersed mass
  transport (kg/s), as reproduced by Mil-Homens (2016, eq. 2.8) and by Bosboom and Stive
  (*Coastal Dynamics*, section 8.2.3). Until 2026-12-11 the code used 2.33 and labelled the
  formula as the Mil-Homens et al. (2013) form, so Kamphuis rates made before then (the
  Pelabuhan Ratu example report) are about 2.6 % high. Mil-Homens et al. (2013) give a
  *recalibrated* Kamphuis formula with other exponents
  ($0.149\,H_{sb}^{2.75}T_p^{0.89}m_b^{0.86}D_{50}^{-0.69}\sin^{0.5}2\theta_b$), which the code
  does not offer.
- Kamphuis uses $T_p$ at breaking. The code uses the station $T_p$, which is the same under
  linear theory.

**Defaults that stand in for site data** (always marked as guesses in reports):
$D_{50} = 0.3$ mm, $m_b = 0.05$ (1:20), berm height 2 m. CERC has no grain size or slope, so
the two formulas can differ by a factor of 2–5. Both are reported.

The rates are potential transport: they assume sand is available everywhere. Rock, river
mouths, groynes and harbour moles break that assumption.

### 8.3 Shoreline change

One-line theory (Pelnard-Considère, 1956), evaluated as a rate from the net annual transport:

$$\frac{\partial y}{\partial t} = -\frac{1}{D_c + B}\frac{\partial Q}{\partial x}$$

- Closure depth, Hallermeier (1981): $D_c = 2.28H_e - 68.5\,H_e^2/(gT_e^2)$, where $H_e$ is
  the $H_s$ exceeded 12 hours per year and $T_e$ the median period of those states.
- $Q$ can be smoothed over several stations before differencing. Segments where the coast
  turns by more than 30° between stations are flagged, because one-line theory does not hold
  across headlands or moles.

Departures:

- This is an instantaneous rate (the present-day gradient). It is not a time-stepped shoreline
  evolution, so it does not include the feedback as the coast angle changes.
- $H_e$ is taken from the pooled record (the 12 h/yr quantile of all years), not as the mean
  of annual values. Hallermeier defined it from an annual record. Over many years the pooled
  quantile is close to, but not the same as, the average annual value.

### 8.4 Overtopping and run-up at structures (EurOtop 2018)

Code: `src/swanagent/overtopping.py`. Reference: EurOtop (2018), *Manual on wave overtopping of
sea defences and related structures*, 2nd ed. (Van der Meer et al.), verified against the
final 2018 PDF. Inputs at the toe: $H_{m0}$, $T_{m-1,0}$, water depth $h$, freeboard $R_c$,
slope $\tan\alpha$, with $\xi_{m-1,0} = \tan\alpha/\sqrt{H_{m0}/L_{m-1,0}}$,
$L_{m-1,0} = gT_{m-1,0}^2/2\pi$, and $s_{m-1,0} = H_{m0}/L_{m-1,0}$.

**Waves at the toe.** When SWAN output is available directly at the structure toe
(`toe_method="swan"` / `at_toe=True`), $H_{m0}$ from SWAN is used directly without a synthetic
cap. When shoaling from a deeper SWAN point (`depth_from > h_toe`, default `toe_method="goda"`),
`goda_hm0_toe` applies Goda (2000, Ch. 3, eqs. 3.30–3.34) over `foreshore_slope`
($\tan\theta$, default `0.02`, marked as guessed if defaulted): de-shoal to equivalent
deep-water $H'_0$ (`deshoal`), compute linear shoaling $K_s H'_0$, and for $h/L_0 < 0.2$
($L_0 = gT_p^2/2\pi$):

$$H_{1/3} = \min\!\left(\beta_0 H'_0 + \beta_1 h,\ \beta_{\max} H'_0,\ K_s H'_0\right)\qquad\text{(eq. 3.31)}$$

$$\beta_0 = 0.028\left(\frac{H'_0}{L_0}\right)^{-0.38}\exp(20\tan^{1.5}\theta),\quad \beta_1 = 0.52\exp(4.2\tan\theta),\quad \beta_{\max} = \max\!\left(0.92,\ 0.32\left(\frac{H'_0}{L_0}\right)^{-0.29}\exp(2.4\tan\theta)\right)\qquad\text{(eqs. 3.32–3.34)}$$

`goda_hb` also provides Goda's breaker height $H_b = 0.17 L_0\{1 - \exp[-1.5\pi(h/L_0)(1 + 15\tan^{4/3}\theta)]\}$ (eq. 3.30).

| quantity | formula (mean value approach) | design/assessment | EurOtop eq. |
|---|---|---|---|
| Run-up 2 % (slopes) | $R_{u2\%}/H_{m0} = 1.65\gamma_b\gamma_f\gamma_\beta\xi$, max $1.0\gamma_{f,surging}\gamma_\beta(4 - 1.5/\sqrt{\gamma_b\xi})$ | 1.75 | 5.1–5.2 |
| Sloping dike | $\frac{q}{\sqrt{gH_{m0}^3}} = \frac{0.023}{\sqrt{\tan\alpha}}\gamma_b\xi\exp\left[-\left(\frac{2.7R_c}{\xi H_{m0}\gamma_b\gamma_f\gamma_\beta\gamma_v}\right)^{1.3}\right]$, max $0.09\exp\left[-\left(\frac{1.5R_c}{H_{m0}\gamma_f\gamma_\beta\gamma^*}\right)^{1.3}\right]$ | 0.026 / 2.5 and 0.1035 / 1.35 | 5.10–5.13 |
| Rubble mound | $\frac{q}{\sqrt{gH_{m0}^3}} = 0.09\exp\left[-\left(\frac{1.5R_c}{H_{m0}\gamma_f\gamma_\beta}\right)^{1.3}\right]\cdot C_r$, $C_r = \min(1,\ 3.06e^{-1.5G_c/H_{m0}})$ | 0.1035 / 1.35 | 6.5, 6.8 |
| Vertical wall, no foreshore | $\frac{q}{\sqrt{gH_{m0}^3}} = 0.047\exp\left[-\left(\frac{2.35R_c}{\gamma_\beta H_{m0}}\right)^{1.3}\right]$ (battered: eq. 5.18) | $0.054$ / $2.12$ (battered: $1.15a$, $0.90b$) | 7.1, 7.2 (5.18) |
| Vertical wall, foreshore, non-impulsive ($h^2/(H_{m0}L_{m-1,0}) > 0.23$, eq. 7.4) | $\frac{q}{\sqrt{gH_{m0}^3}} = 0.05\exp\left(-2.78\frac{R_c}{\gamma_\beta H_{m0}}\right)$ | $0.062$ / $2.61$ | 7.5, 7.6, 7.16 |
| Vertical wall, foreshore, impulsive, $R_c/H_{m0} < 1.35$ | $\frac{q}{\sqrt{gH_{m0}^3}} = 0.011\left(\frac{H_{m0}}{h\,s_{m-1,0}}\right)^{0.5}\exp\left(-2.2\frac{R_c}{H_{m0}}\right)$ | $0.0155$ / $2.2$ | 7.7, 7.9 |
| Vertical wall, foreshore, impulsive, $R_c/H_{m0} \ge 1.35$ | $\frac{q}{\sqrt{gH_{m0}^3}} = 0.0014\left(\frac{H_{m0}}{h\,s_{m-1,0}}\right)^{0.5}\left(\frac{R_c}{H_{m0}}\right)^{-3}$ | $0.0020$ / $-3$ | 7.8, 7.10 |
| Composite wall ($d/h < 0.6$, eq. 7.3/7.12), impulsive ($\frac{d}{H_{m0}}\frac{h}{L_{m-1,0}} \le 0.65$, eq. 7.13) | $1.3(d/h)^{0.5}\times$ plain impulsive (eq. 7.15 for $R_c/H_{m0} < 1.35$, eq. 7.14 for $\ge 1.35$); non-impulsive uses eqs. 7.5–7.6 | $0.0155$ (low) / $0.0020$ (high), same 1-$\sigma$ | 7.14, 7.15 |

- $\gamma_{f,surging} = \gamma_f + (\xi - 1.8)(1-\gamma_f)/8.2$ for $\xi > 1.8$.
- **Vertical wall batter (impulsive, eq. 7.11):** $\times 1.3$ for 10:1 ($\cot\alpha = 0.1$) and
  $\times 1.9$ for 5:1 ($\cot\alpha = 0.2$).
- **Obliquity:** $\gamma_\beta = 1 - 0.0063|\beta|$ for rubble mounds (eq. 6.9) and
  $1 - 0.0033|\beta|$ for slopes (eq. 5.29), $|\beta|$ capped at 80°. For vertical walls
  (Ch. 7.3.5): non-impulsive $\gamma_\beta = \max(0.72,\ 1 - 0.0062|\beta|)$ (eq. 7.17; eq. 5.19
  interpolates for battered walls without foreshore); impulsive oblique uses $k_\beta$ from
  eqs. 7.18 ($\beta = 15°$) and 7.19 ($\beta = 30°$), transitioning to non-impulsive eqs. 7.16–7.17
  at $\beta \ge 60°$, and the design approach follows eq. 7.20 ($\beta = 15°$ as $0°$, $\beta = 30°$
  as $15°$, $\beta \ge 60°$ as non-impulsive $0°$).
- **No vertical-wall $R_{u2\%}$:** EurOtop Ch. 7 explicitly omits a run-up formula for vertical
  walls (jets on breaking/impulsive walls are not well-defined as a slope run-up); `ru2` is
  `None` (`"-"` in markdown).
- **Required crest level (`required_crest`):** bisection on crest elevation $c$ until the design
  discharge (or mean in legacy mode) equals each tolerable limit.
- Roughness $\gamma_f$ from EurOtop table 6.2 (rock 2 layers permeable 0.40, Accropode 0.46,
  Xbloc 0.45, tetrapod 0.38, and others in `GAMMA_F`).
- $T_p = 1.1\,T_{m-1,0}$ when only one is known (EurOtop's single-peaked spectrum relation).
- Tolerable discharges from EurOtop tables 3.1–3.4 (`LIMITS`, `people_limit`, `cars_limit`).

Departures and legacy mode:

- **Foreshore wave transformation.** When waves are not taken directly from SWAN at the toe
  (`toe_method="swan"`), `goda_hm0_toe` assumes straight, parallel foreshore contours of
  slope `foreshore_slope` (default `0.02` if unsurveyed) and normal incidence. A nested SWAN
  run reaching the structure toe is preferable on complex bathymetries.
- **Legacy mode (`legacy=True` / `--legacy`).** The earlier heuristics—linear shoaling capped at
  $H_{m0} = 0.55\,h_{toe}$ (`to_toe`), vertical-wall run-up reported as $1.8\,H_{m0}$, and
  Eq. 7.1-only (mean) vertical overtopping—are retained behind `legacy=True` / `--legacy` for
  reproducing earlier runs.
- Crest freeboard, slope, armour type and crest width are inputs. At Pelabuhan Ratu they were
  estimated from imagery and are marked "estimated" in the output.

### 8.5 Beach run-up (Stockdon et al., 2006)

$$R_2 = 1.1\left(0.35\,\beta_f\sqrt{H_0L_0} + \frac{\sqrt{H_0L_0\,(0.563\beta_f^2 + 0.004)}}{2}\right),\qquad R_2 = 0.043\sqrt{H_0L_0}\ \text{ if } \xi_0 < 0.3$$

- $H_0$: deep-water equivalent $H_s$, de-shoaled from the SWAN point by linear theory at normal
  incidence. $L_0 = gT_p^2/2\pi$. $\beta_f$: foreshore slope (input, default a guess).
- Total water level $= \eta_{SWL} + R_2$, compared with dune toe and crest to give the
  Sallenger (2000) impact regime: swash, collision, overwash (inundation is not separated).

This matches Stockdon et al. (2006), including their de-shoaling of $H_0$ to deep water.

---

## 9. Model checks

Code: `src/swancheck`. These are checks of the code and SWAN set-up, not of site skill.

- **SWAN test bench** (12 runs, `docs/benchmarks.md`): idealised cases (refraction, shoaling,
  slanting current, ring) agree with their analytical solutions within 0.13–0.30 % in $H_s$
  (tolerance 2 %) and with the reference runs exactly. The Haringvliet field cases are judged
  against buoys ($H_s$ within 18–19 %, $T_{m01}$ within 12–14 %, tolerance 25 %).
- **Coastal reference solutions** (`docs/coastal.md`): constant transmission and reflection
  against $K_t$ and $\sqrt{1+K_r^2}$; diffraction behind a breakwater tip against the Fresnel
  half-plane solution averaged over a JONSWAP spectrum and 10° spreading (the basis of Goda's
  random-wave diffraction diagrams), with RMSE in $H_s/H_{s0}$ of 0.011–0.026; setup on a 1:50
  beach against a 1D Battjes–Janssen energy balance plus cross-shore momentum balance
  (Longuet-Higgins and Stewart, 1964), with $H_s$ within 3.3 % and setup 0.111 m against 0.110 m.

---

## 10. Corrections to the earlier workflow overview

The short overview given in the project chat before this document had a few points that the
code does not match:

| overview said | code and SWAN 41.51 actually do |
|---|---|
| Komen / WAM cycle 3 whitecapping | SWAN 41.51's default `GEN3` is `WESTH`: Van der Westhuysen et al. (2007) whitecapping with Yan (1987) wind input. Komen is only used if written explicitly. |
| LTA triads (Booij et al., 1999; Ris et al., 1999) | Default triads are DCTA (Booij et al., 2009), $trfac = 4.4$. LTA is Eldeberky (1996). Booij et al. (1999) and Ris et al. (1999) are the SWAN model papers, not the triad source. |
| Mud by Ng (2000) or Dalrymple and Liu (1978) | Only Ng (2000) is available. SWAN 41.51's `MUD` command implements Ng (2000), and the code offers nothing else. |
| Kamphuis (1991) | The code used coefficient 2.33 instead of 2.27 and labelled it as Mil-Homens et al. (2013), a different recalibrated formula. Fixed 2026-12-11 (section 8.2). |

The other references in the overview (Battjes and Janssen 1978, Hersbach et al. 2020, Muis
et al. 2016/2020, Ribal and Young 2019, Coles 2001, Goda 2010, Holthuijsen et al. 2003, IEC TS
62600-101, Cornett 2008, Gunn and Stock-Williams 2012, CEM 2002, EurOtop 2018, Stockdon et al.
2006) match what the code does.

---

## 11. Not implemented

- Wave energy converter yield for a named device (only the generic `device_yield` with a
  user-supplied matrix).
- Operational weather windows and downtime statistics.
- Climate scenarios: sea-level rise and CMIP6 wave climate.
- Uncertainty ranges outside the extreme-value bootstrap (for example, on SWAN physics
  settings, bathymetry or forcing).
- Time-stepped shoreline evolution.
- Mixed-tide datums (MHHW, MLLW).

---

## 12. References

**SWAN and wave physics**

- ✓ Alves, J.H.G.M., Banner, M.L. (2003). Performance of a saturation-based dissipation-rate source term in modeling the fetch-limited evolution of wind waves. *J. Phys. Oceanogr.*, 33, 1274–1298. (DOI not resolved here.)
- ✓ Battjes, J.A., Janssen, J.P.F.M. (1978). Energy loss and set-up due to breaking of random waves. *Proc. 16th Int. Conf. Coastal Engineering*, ASCE, 569–587. https://doi.org/10.9753/icce.v16.32
- ○ Booij, N., Ris, R.C., Holthuijsen, L.H. (1999). A third-generation wave model for coastal regions: 1. Model description and validation. *J. Geophys. Res.*, 104(C4), 7649–7666. https://doi.org/10.1029/98JC02622
- ✓ Booij, N., Holthuijsen, L.H., Bénit, M.P. (2009). A distributed collinear triad approximation in SWAN. *Proc. Coastal Dynamics 2009*, World Scientific. https://doi.org/10.1142/9789814282475_0006
- ✓ Eldeberky, Y. (1996). *Nonlinear transformation of wave spectra in the nearshore zone*. PhD thesis, Delft University of Technology.
- ✓ Hasselmann, K., et al. (1973). Measurements of wind-wave growth and swell decay during the Joint North Sea Wave Project (JONSWAP). *Dtsch. Hydrogr. Z.*, Suppl. 12, A8.
- ✓ Hasselmann, S., Hasselmann, K., Allender, J.H., Barnett, T.P. (1985). Computations and parameterizations of the nonlinear energy transfer in a gravity wave spectrum. Part II. *J. Phys. Oceanogr.*, 15(11), 1378–1391. (DOI not resolved here.)
- ✓ Holthuijsen, L.H., Herman, A., Booij, N. (2003). Phase-decoupled refraction–diffraction for spectral wave models. *Coastal Engineering*, 49, 291–305. https://doi.org/10.1016/S0378-3839(03)00065-6
- ✓ Jacobsen, N.G., McFall, B.C., van der A, D.A. (2019). A frequency distributed dissipation model for canopies. *Coastal Engineering*, 150, 135–146.
- ✓ Komen, G.J., Hasselmann, S., Hasselmann, K. (1984). On the existence of a fully developed wind-sea spectrum. *J. Phys. Oceanogr.*, 14, 1271–1285. (Context only: not the 41.51 default.)
- ○ Longuet-Higgins, M.S., Stewart, R.W. (1964). Radiation stresses in water waves; a physical discussion, with applications. *Deep-Sea Research*, 11, 529–562. https://doi.org/10.1016/0011-7471(64)90001-4
- ○ Mendez, F.J., Losada, I.J. (2004). An empirical model to estimate the propagation of random breaking and nonbreaking waves over vegetation fields. *Coastal Engineering*, 51, 103–118.
- ✓ Ng, C.-O. (2000). Water waves over a muddy bed: a two-layer Stokes' boundary layer model. *Coastal Engineering*, 40(3), 221–242. https://doi.org/10.1016/S0378-3839(00)00012-0
- ○ Ris, R.C., Holthuijsen, L.H., Booij, N. (1999). A third-generation wave model for coastal regions: 2. Verification. *J. Geophys. Res.*, 104(C4), 7667–7681. https://doi.org/10.1029/1998JC900123
- ✓ SWAN Team (2024). *SWAN User Manual* and *SWAN Scientific and Technical Documentation*, version 41.51. Delft University of Technology. (Copies in the project's SWAN-Repo folder.)
- ○ Suzuki, T., Zijlema, M., Burger, B., Meijer, M.C., Narayan, S. (2012, online 2011). Wave dissipation by vegetation with layer schematization in SWAN. *Coastal Engineering*, 59, 64–71. https://doi.org/10.1016/j.coastaleng.2011.07.006
- ✓ Van der Westhuysen, A.J., Zijlema, M., Battjes, J.A. (2007). Nonlinear saturation-based whitecapping dissipation in SWAN for deep and shallow water. *Coastal Engineering*, 54, 151–170. https://doi.org/10.1016/j.coastaleng.2006.08.006
- ✓ Wu, J. (1982). Wind-stress coefficients over sea surface from breeze to hurricane. *J. Geophys. Res.*, 87(C12), 9704–9706. (DOI not resolved here.)
- ✓ Yan, L. (1987). *An improved wind input source term for third generation ocean wave modelling*. Scientific Report WR-87-8, KNMI, De Bilt.
- ✓ Zijlema, M., van Vledder, G.Ph., Holthuijsen, L.H. (2012). Bottom friction and wind drag for wave models. *Coastal Engineering*, 65, 19–26. https://doi.org/10.1016/j.coastaleng.2012.03.002 (DOI resolves to a 2012 *Coastal Engineering* article; title not displayed by the resolver.)

**Forcing data**

- ○ Hersbach, H., et al. (2020). The ERA5 global reanalysis. *Q. J. R. Meteorol. Soc.*, 146, 1999–2049. https://doi.org/10.1002/qj.3803
- ✓ ECMWF. Wave parameters documentation (definition of mean wave period from the −1 moment; 2D spectrum parameter 251 in m² s rad⁻¹).
- ✓ Funakoshi, Y., Seroka, G., Moghimi, S., Myers, E., et al. (2025). *NOAA's Surge and Tide Operational Forecast System 2D Global (STOFS-2D-Global) Version 2*. NOAA Technical Report NOS CS 42. https://doi.org/10.25923/y34r-z463
- ✓ Pringle, W.J., Wirasaet, D., Roberts, K.J., Westerink, J.J. (2021). Global storm tide modeling with ADCIRC v55: unstructured mesh design and performance. *Geosci. Model Dev.*, 14(2), 1125–1145. https://doi.org/10.5194/gmd-14-1125-2021
- ○ Muis, S., Verlaan, M., Winsemius, H.C., Aerts, J.C.J.H., Ward, P.J. (2016). A global reanalysis of storm surges and extreme sea levels. *Nature Communications*, 7, 11969. https://doi.org/10.1038/ncomms11969
- ✓ Muis, S., et al. (2020). A high-resolution global dataset of extreme sea levels, tides, and storm surges, including future projections. *Frontiers in Marine Science*, 7, 263. https://doi.org/10.3389/fmars.2020.00263
- ✓ Copernicus Climate Change Service. Global sea level change time series from 1950 to 2050 derived from reanalysis and high resolution CMIP6 climate projections (GTSM v3). https://doi.org/10.24381/cds.a6d42d60
- ○ Codiga, D.L. (2011). *Unified tidal analysis and prediction using the UTide Matlab functions*. Technical Report 2011-01, Graduate School of Oceanography, University of Rhode Island.

**Validation**

- ✓ Ribal, A., Young, I.R. (2019). 33 years of globally calibrated wave height and wind speed data based on altimeter observations. *Scientific Data*, 6, 77. https://doi.org/10.1038/s41597-019-0083-9
- ○ Mentaschi, L., Besio, G., Cassola, F., Mazzino, A. (2013). Problems in RMSE-based wave model validations. *Ocean Modelling*, 72, 53–58.

**Extremes**

- ○ Camus, P., Mendez, F.J., Medina, R. (2011). A hybrid efficient method to downscale wave climate to coastal areas. *Coastal Engineering*, 58.
- ○ Coles, S. (2001). *An Introduction to Statistical Modeling of Extreme Values*. Springer. https://doi.org/10.1007/978-1-4471-3675-0
- ○ Davison, A.C., Smith, R.L. (1990). Models for exceedances over high thresholds. *J. R. Stat. Soc. B*, 52(3), 393–442.
- ○ Goda, Y. (2010). *Random Seas and Design of Maritime Structures*, 3rd ed. World Scientific.
- ○ Gringorten, I.I. (1963). A plotting rule for extreme probability paper. *J. Geophys. Res.*, 68(3), 813–814.
- ✓ Hosking, J.R.M., Wallis, J.R., Wood, E.F. (1985). Estimation of the generalized extreme-value distribution by the method of probability-weighted moments. *Technometrics*, 27(3), 251–261.

**Wave energy**

- ○ Cornett, A.M. (2008). A global wave energy resource assessment. *Proc. 18th Int. Offshore and Polar Engineering Conf. (ISOPE)*, Vancouver. (Title confirmed, venue details not.)
- ✓ Gunn, K., Stock-Williams, C. (2012). Quantifying the global wave power resource. *Renewable Energy*, 44, 296–304. https://doi.org/10.1016/j.renene.2012.01.101
- ○ Guo, J. (2002). Simple and explicit solution of wave dispersion equation. *Coastal Engineering*, 45, 71–74. https://doi.org/10.1016/S0378-3839(02)00039-X (DOI resolves to a 2002 *Coastal Engineering* article; title not displayed by the resolver.)
- ✓ IEC TS 62600-101:2015. *Marine energy – Wave, tidal and other water current converters – Part 101: Wave energy resource assessment and characterization*. (Edition 2.0, 2024, also exists.)

**Coastal impact**

- ✓ EurOtop (2018). *Manual on wave overtopping of sea defences and related structures*, 2nd ed. Van der Meer, J.W., Allsop, N.W.H., Bruce, T., De Rouck, J., Kortenhaus, A., Pullen, T., Schüttrumpf, H., Troch, P., Zanuttigh, B. www.overtopping-manual.com (Ch. 7 verified against `EurOtop_II_2018_Final_version.pdf`)
- ○ Goda, Y. (2000). *Random Seas and Design of Maritime Structures*, 2nd ed. World Scientific (Ch. 3, eqs. 3.30–3.34; 3rd ed. 2010).
- ✓ Hallermeier, R.J. (1981). A profile zonation for seasonal sand beaches from wave climate. *Coastal Engineering*, 4, 253–277. https://doi.org/10.1016/0378-3839(80)90022-8 (volume dated 1980–81)
- ✓ Kamphuis, J.W. (1991). Alongshore sediment transport rate. *J. Waterway, Port, Coastal, Ocean Eng.*, 117(6), 624–640. https://doi.org/10.1061/(ASCE)0733-950X(1991)117:6(624)
- ✓ Mil-Homens, J., Ranasinghe, R., van Thiel de Vries, J.S.M., Stive, M.J.F. (2013). Re-evaluation and improvement of three commonly used bulk longshore sediment transport formulas. *Coastal Engineering*, 75, 29–39. (DOI not confirmed.)
- ✓ Mil-Homens, J. (2016). *Longshore sediment transport: bulk formulas and process based models*. PhD thesis, Delft University of Technology.
- ○ Pelnard-Considère, R. (1956). Essai de théorie de l'évolution des formes de rivage en plages de sable et de galets. *4e Journées de l'Hydraulique*, Question III, rapport 1.
- ○ Sallenger, A.H. (2000). Storm impact scale for barrier islands. *J. Coastal Research*, 16(3), 890–895.
- ○ Seelig, W.N. (1979/1980). Laboratory tests of wave transmission and reflection at breakwaters, US Army CERC. (SWAN cites the coefficients as "Seelig, 1979"; the CERC technical report 80-1 is the usual full reference. Check which one you need.)
- ✓ Goda, Y., Takeda, H., Moriya, Y. (1967). Laboratory investigation of wave transmission over breakwaters. *Rep. Port and Harbour Res. Inst.*, 13.
- ✓ d'Angremond, K., van der Meer, J.W., de Jong, R.J. (1996). Wave transmission at low-crested structures. *Proc. 25th Int. Conf. Coastal Engineering*, ASCE, 2418–2427.
- ✓ Stockdon, H.F., Holman, R.A., Howd, P.A., Sallenger, A.H. (2006). Empirical parameterization of setup, swash, and runup. *Coastal Engineering*, 53(7), 573–588. https://doi.org/10.1016/j.coastaleng.2005.12.005
- ○ U.S. Army Corps of Engineers (1984). *Shore Protection Manual*. CERC, Vicksburg.
- ○ U.S. Army Corps of Engineers (2002). *Coastal Engineering Manual*, EM 1110-2-1100, Part III, Chapter 2.
