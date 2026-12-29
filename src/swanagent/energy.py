"""Wave energy resource assessment: wave power, occurrence tables, monthly and exceedance statistics.

Wave power (energy flux per metre of wave crest, kW/m) from a sea-state record, following
the resource-assessment conventions of IEC TS 62600-101:

* **Power from Hs and Te.** ``P = rho g Hs^2 / 16 * cg(Te, h)``; in deep water this is
  ``rho g^2 Hs^2 Te / (64 pi)``, about ``0.49 Hs^2 Te`` kW/m. ``Te`` is the energy period
  Tm-1,0. ERA5's ``mean_wave_period`` (mwp) *is* Tm-1,0, and SWAN gives it as ``TMM10``. When
  only Tp is known, ``Te = alpha * Tp`` (``alpha`` 0.9 for a JONSWAP spectrum with gamma
  3.3, 0.86 for Pierson-Moskowitz); the result says which was used.
* **Power from SWAN.** A request with ``energy: true`` adds TMM10 (Te) and TRANSP (the
  energy transport vector) to the point, transect and map tables. ``power_from_table`` gives
  the omnidirectional power from Hs, Te and depth (default) or the net flux from TRANSP;
  ``spectrum_power`` integrates a point spectrum exactly (``rho g * integral cg E``). On a
  test beach (Hs 2.1 m, Te 8.8 s, 9 m depth) the three give 21.3 (Hs/Te), 20.1 (spectrum)
  and 18.9 (net) kW/m.
* **Occurrence (scatter) table.** Hours per year in Hs x Te bins (default 0.5 m x 1 s, the
  IEC bin sizes) and the energy each bin carries (MWh/m per year). A wave energy converter's
  power matrix on the same bins gives its yield: ``device_yield(table, matrix)``.
* **Monthly, seasonal and annual statistics**, the interannual variability (coefficient of
  variation of the annual means), **exceedance curves** of P and Hs, and the **directional
  distribution** of the power.

    from swanagent.energy import analyse, to_text
    res = analyse(time, hs, te=te, direction=mwd)        # deep water
    print(to_text(res))

Only numpy is needed; the figures (``plot_*``) need matplotlib.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

RHO = 1025.0                      # sea water density, kg/m3
G = 9.81
DEEP_COEF = RHO * G ** 2 / (64 * math.pi) / 1000.0     # kW/m per (m2 s), ~0.4906
TE_OVER_TP = {"jonswap": 0.90, "pm": 0.86}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SEASONS = {"DJF": (12, 1, 2), "MAM": (3, 4, 5), "JJA": (6, 7, 8), "SON": (9, 10, 11)}
HOURS_PER_YEAR = 8766.0


# --------------------------------------------------------------------------- physics

def wavenumber(period, depth):
    """Linear-theory wavenumber k (rad/m) for wave period(s) and water depth(s) (m).

    ``depth`` None, inf or <= 0 (land/dry) gives the deep-water value for that sample
    (dry cells are masked by the callers). Newton iteration from Guo's (2002) estimate.
    """
    T = np.asarray(period, float)
    w = 2 * np.pi / T
    k0 = w ** 2 / G
    if depth is None:
        return k0
    h = np.broadcast_to(np.asarray(depth, float), np.broadcast(T, np.asarray(depth, float)).shape)
    k0 = np.broadcast_to(k0, h.shape)
    deep = ~np.isfinite(h) | (h <= 0) | (k0 * np.where(np.isfinite(h), h, 0) > 10)
    hh = np.where(deep, 1.0, h)
    x = k0 * hh
    k = np.where(deep, k0, (x * (1 - np.exp(-x ** 1.25)) ** -0.4) / hh)        # Guo 2002 start
    ww = np.broadcast_to(w, h.shape)
    for _ in range(20):
        th = np.tanh(k * hh)
        f = G * k * th - ww ** 2
        df = G * th + G * k * hh * (1 - th ** 2)
        k = np.where(deep, k0, k - f / df)
    return k


def group_velocity(period, depth=None):
    """Group velocity (m/s) at the given period(s) and depth(s); deep water when depth is None."""
    T = np.asarray(period, float)
    if depth is None:
        return G * T / (4 * np.pi)
    k = wavenumber(T, depth)
    h = np.asarray(depth, float)
    kh = k * np.where(np.isfinite(h) & (h > 0), h, np.inf)
    c = 2 * np.pi / T / k
    n = np.where(kh > 10, 0.5, 0.5 * (1 + 2 * np.minimum(kh, 10) / np.sinh(2 * np.minimum(kh, 10))))
    return n * c


def power(hs, te, depth=None):
    """Wave power (kW/m) from Hs (m) and energy period Te (s), at depth (m) or in deep water."""
    hs = np.asarray(hs, float)
    te = np.asarray(te, float)
    if depth is None:
        return DEEP_COEF * hs ** 2 * te
    return RHO * G * hs ** 2 / 16.0 * group_velocity(te, depth) / 1000.0


def te_from_tp(tp, spectrum: str = "jonswap"):
    """Energy period from peak period for a standard spectral shape (IEC TS 62600-101)."""
    return TE_OVER_TP[spectrum] * np.asarray(tp, float)


def power_from_table(data: dict, kind: str = "omni") -> np.ndarray:
    """Wave power (kW/m) from SWAN output columns: a parsed table (``swan_runner.parse_table()
    ['data']``, names such as Hsig, Tm_10, X-Transp) or a ``swanagent.plots`` map/point ``var``
    dict (HS, TMM10, DEP, TRANSP_X); arrays of any shape.

    ``kind="omni"`` (default): the omnidirectional power from Hsig, Tm_10 (TMM10) and Depth
    (``power(hs, te, depth)``), the quantity resource maps and IEC tables use. ``kind="net"``:
    the magnitude of SWAN's TRANSP vector times rho g (SWAN writes it in m3/s, a variance
    transport), the net flux through a crest-parallel line; it is smaller than the
    omnidirectional power by the directional spreading (about 5 % for a 20 degree spread).
    Dry and exception cells come back as NaN.
    """
    alias = {"hs": "hsig", "dep": "depth", "tmm10": "tm_10", "transp_x": "x_transp", "transp_y": "y_transp"}
    keys = {}
    for k in data:
        n = k.lower().replace("-", "_")
        keys[alias.get(n, n)] = k
    hs = np.asarray(data[keys["hsig"]], float) if "hsig" in keys else None
    if kind == "net":
        tx, ty = keys.get("x_transp"), keys.get("y_transp")
        if not (tx and ty):
            raise KeyError("table has no X-Transp/Y-Transp: run the request with energy: true")
        px, py = np.asarray(data[tx], float), np.asarray(data[ty], float)
        bad = (px <= -9) & (py <= -9)
        if hs is not None:
            bad |= hs <= 0
        return np.where(bad, np.nan, RHO * G * np.hypot(px, py) / 1000.0)
    te_k = keys.get("tm_10")
    dep_k = keys.get("depth")
    if hs is None or te_k is None:
        raise KeyError("table has no Hsig and Tm_10 (TMM10): run the request with energy: true")
    te = np.asarray(data[te_k], float)
    dep = np.asarray(data[dep_k], float) if dep_k else None
    bad = (hs <= 0) | (te <= 0)
    if dep is not None:
        bad |= dep <= 0
    return np.where(bad, np.nan, power(np.where(bad, 1, hs), np.where(bad, 1, te),
                                       None if dep is None else np.where(bad, np.inf, dep)))


def spectrum_power(freq, density, depth=None, dirs=None) -> dict:
    """Power (kW/m) from a SWAN/ERA5 variance density spectrum: the exact form of ``power``.

    ``density``: 1D (m2/Hz, per frequency) or 2D (m2/Hz/deg, frequency x direction, with
    ``dirs`` in degrees, nautical coming-from as SWAN writes them). Returns ``omni``
    (rho g integral of cg E), ``hs``, ``te`` (Tm-1,0) and, for 2D, ``net`` (magnitude of the
    flux vector) and ``dir`` (direction the net flux comes from).
    """
    f = np.asarray(freq, float)
    e = np.asarray(density, float)
    e = np.where(e < 0, 0.0, e)
    cg = group_velocity(1.0 / f, depth)
    out = {}
    if e.ndim == 2:
        d = np.asarray(dirs, float)
        dd = np.deg2rad(np.abs(np.median(np.diff(np.sort(d))))) if len(d) > 1 else 2 * np.pi
        e2 = e * np.rad2deg(1.0)                             # per degree -> per radian
        e1 = e2.sum(1) * dd
        th = np.deg2rad(d)
        fx = (RHO * G * np.trapezoid((e2 * cg[:, None]) * np.sin(th)[None, :], f, axis=0).sum() * dd)
        fy = (RHO * G * np.trapezoid((e2 * cg[:, None]) * np.cos(th)[None, :], f, axis=0).sum() * dd)
        out["net"] = float(np.hypot(fx, fy)) / 1000.0
        out["dir"] = float(np.rad2deg(np.arctan2(fx, fy)) % 360)   # coming-from, as the input directions
    else:
        e1 = e
    m0 = np.trapezoid(e1, f)
    mm1 = np.trapezoid(e1 / f, f)
    out["omni"] = float(RHO * G * np.trapezoid(e1 * cg, f)) / 1000.0
    out["hs"] = float(4 * np.sqrt(m0))
    out["te"] = float(mm1 / m0) if m0 > 0 else math.nan
    return out


# --------------------------------------------------------------------------- statistics

def _clean(time, *arrays):
    t = np.asarray(time, "datetime64[h]")
    ok = np.ones(len(t), bool)
    for a in arrays:
        if a is not None:
            ok &= np.isfinite(np.asarray(a, float))
    return t[ok], [None if a is None else np.asarray(a, float)[ok] for a in arrays], ok


def _finite_mean(x) -> float:
    x = x[np.isfinite(x)]
    return float(np.mean(x)) if len(x) else math.nan


def _months(t):
    return (t.astype("datetime64[M]").astype(int) % 12) + 1


def _years(t):
    return t.astype("datetime64[Y]").astype(int) + 1970


def default_edges(hs, te, dhs: float = 0.5, dte: float = 1.0):
    """IEC-style bin edges covering the record: Hs from 0 in ``dhs`` steps, Te in ``dte`` steps."""
    te = np.asarray(te, float); te = te[np.isfinite(te)]
    hmax = float(np.nanmax(hs)) if len(hs) else 1.0
    tmin = float(np.nanmin(te)) if len(te) else 0.0
    tmax = float(np.nanmax(te)) if len(te) else 1.0
    he = np.arange(0.0, math.floor(hmax / dhs) * dhs + 2 * dhs - 1e-9, dhs)
    t0 = math.floor(tmin / dte) * dte
    tt = np.arange(t0, math.floor(tmax / dte) * dte + 2 * dte - 1e-9, dte)
    return he, tt


def occurrence_table(hs, te, p=None, hs_edges=None, te_edges=None, years: float | None = None):
    """Hs x Te occurrence (hours per year, % of time) and energy (MWh/m per year) per bin.

    ``hs_edges``/``te_edges`` default to 0.5 m x 1 s bins over the record. ``years`` is the
    record length used to turn counts into per-year values (default: samples / 8766 for an
    hourly record; pass it explicitly for other sampling intervals).
    """
    hs = np.asarray(hs, float); te = np.asarray(te, float)
    p = power(hs, te) if p is None else np.asarray(p, float)
    if hs_edges is None or te_edges is None:
        he, tt = default_edges(hs, te)
        hs_edges = he if hs_edges is None else hs_edges
        te_edges = tt if te_edges is None else te_edges
    hs_edges = np.asarray(hs_edges, float); te_edges = np.asarray(te_edges, float)
    n = len(hs)
    years = n / HOURS_PER_YEAR if years is None else float(years)
    count, _, _ = np.histogram2d(hs, te, bins=[hs_edges, te_edges])
    psum, _, _ = np.histogram2d(hs, te, bins=[hs_edges, te_edges], weights=p)
    dt_h = years * HOURS_PER_YEAR / n if n else 1.0           # hours each sample stands for
    hours = count * dt_h / years
    energy = psum * dt_h / years / 1000.0                      # kW h / m / yr -> MWh/m/yr
    with np.errstate(invalid="ignore", divide="ignore"):
        mean_p = np.where(count > 0, psum / count, np.nan)
    return {"hs_edges": hs_edges.tolist(), "te_edges": te_edges.tolist(),
            "hours_per_year": hours.tolist(), "percent": (100 * count / max(n, 1)).tolist(),
            "energy_mwh_per_m_year": energy.tolist(), "mean_power_kw_per_m": mean_p.tolist(),
            "outside_percent": float(100 * (n - count.sum()) / max(n, 1)), "years": years}


def device_yield(table: dict, matrix, matrix_hs=None, matrix_te=None) -> dict:
    """Mean electrical power and annual energy of a wave energy converter (WEC) at the site.

    ``matrix`` is the device's power matrix (kW) on the same Hs x Te bins as ``table``
    (rows Hs, columns Te). Pass ``matrix_hs``/``matrix_te`` (bin centres of the matrix) to
    look each occurrence bin up in a matrix on other bins (nearest centre; outside the
    matrix gives 0, i.e. the device is shut down). NaN cells count as 0.
    """
    hours = np.asarray(table["hours_per_year"], float)
    m = _matrix_on_bins(table, matrix, matrix_hs, matrix_te)
    e = float((m * hours).sum()) / 1000.0           # MWh/yr
    return {"annual_energy_mwh": e, "mean_power_kw": e * 1000.0 / HOURS_PER_YEAR,
            "operating_hours": float(hours[m > 0].sum())}


def _matrix_on_bins(table, matrix, matrix_hs, matrix_te):
    """Use identical centres and outside-bin treatment for bulk and per-year yields."""
    hours = np.asarray(table["hours_per_year"], float)
    he, te = np.asarray(table["hs_edges"]), np.asarray(table["te_edges"])
    m = np.nan_to_num(np.asarray(matrix, float))
    if matrix_hs is not None and matrix_te is not None:
        mh, mt = np.asarray(matrix_hs, float), np.asarray(matrix_te, float)
        hc, tc = 0.5 * (he[1:] + he[:-1]), 0.5 * (te[1:] + te[:-1])
        out = np.zeros(hours.shape)
        dh = np.median(np.diff(mh)) if len(mh) > 1 else 1.0
        dtt = np.median(np.diff(mt)) if len(mt) > 1 else 1.0
        for i, h in enumerate(hc):
            for j, t in enumerate(tc):
                a, b = int(np.argmin(abs(mh - h))), int(np.argmin(abs(mt - t)))
                if abs(mh[a] - h) <= dh / 2 + 1e-9 and abs(mt[b] - t) <= dtt / 2 + 1e-9:
                    out[i, j] = m[a, b]
        m = out
    if m.shape != hours.shape:
        raise ValueError(f"power matrix shape {m.shape} != occurrence table {hours.shape}; "
                         "pass matrix_hs/matrix_te bin centres")
    return m


def exceedance(x, levels=None):
    """Percentage of time ``x`` exceeds each level (default: 50 levels up to the max)."""
    x = np.asarray(x, float); x = x[np.isfinite(x)]
    if levels is None:
        levels = np.linspace(0, np.max(x) if len(x) else 1, 51)
    levels = np.asarray(levels, float)
    xs = np.sort(x)
    pct = 100.0 * (len(xs) - np.searchsorted(xs, levels, side="right")) / max(len(xs), 1)
    return {"levels": levels.tolist(), "percent": pct.tolist()}


def directional(p, direction, sectors: int = 16):
    """Share of the wave energy (and mean power when present) per direction sector (coming from)."""
    p = np.asarray(p, float); d = np.asarray(direction, float) % 360
    w = 360.0 / sectors
    k = np.floor(((d + w / 2) % 360) / w).astype(int)
    tot = np.nansum(p)
    share = [float(np.nansum(p[k == i]) / tot * 100) if tot > 0 else 0.0 for i in range(sectors)]
    time_pct = [float(np.mean(k == i) * 100) for i in range(sectors)]
    # power-weighted mean direction (vector mean)
    ang = np.deg2rad(d)
    mdir = float(np.rad2deg(np.arctan2(np.nansum(p * np.sin(ang)), np.nansum(p * np.cos(ang)))) % 360)
    return {"centres": [i * w for i in range(sectors)], "energy_percent": share,
            "time_percent": time_pct, "power_weighted_dir": mdir}


def analyse(time, hs, te=None, tp=None, direction=None, depth=None, spectrum: str = "jonswap",
            hs_edges=None, te_edges=None, site: str = "", p=None,
            iec_class: str | None = "Class 1 (Reconnaissance)", datum_args: dict | None = None) -> dict:
    """Full resource statistics for one location's record.

    ``te`` (energy period) is used when given; else ``te = alpha * tp``. ``depth`` (m) for
    a finite-depth group velocity (None = deep water). ``p`` (kW/m) overrides the power
    computed from Hs and Te (e.g. a SWAN-transferred nearshore series). Returns a JSON-ready dict.
    With ``te`` given, a sample without ``tp`` stays in every result except the Hs-Tp table and
    mean Tp; ``n_without_tp`` (present only then) says how many samples those two leave out.
    With ``p`` given, a sample with ``hs`` 0 and no ``te`` is one without waves: it counts as zero
    power and Hs in everything, but has no Te, so mean Te and the Hs-Te table leave it out
    (``n_without_waves``, present only then).
    ``iec_class`` labels ``standards_meta`` (IEC TS 62600-101 class); pass a higher class only
    when the record is validated against site measurements. With ``depth``, ``datum_args``
    (``standards.request_datum(request)``) names the datum it refers to; without it the datum is
    unspecified.
    """
    if te is None and tp is None:
        raise ValueError("need te (energy period) or tp (peak period)")
    if te is None:
        te = te_from_tp(tp, spectrum)
        te_src = f"Te = {TE_OVER_TP[spectrum]:.2f} x Tp ({spectrum})"
        t, (hs, te, tp, direction, p), _ = _clean(time, hs, te, tp, direction, p)
    else:
        te_src = "Te given (Tm-1,0)"
        te = np.asarray(te, float)
        calm = (p is not None) & (np.asarray(hs, float) == 0) & ~np.isfinite(te)
        t, (hs, _, direction, p), ok = _clean(time, hs, np.where(calm, 0.0, te), direction, p)
        te = te[ok]                                              # NaN where there are no waves
        tp = None if tp is None else np.asarray(tp, float)[ok]   # gaps handled with the Tp results
    if p is None:
        p = power(hs, te, depth)
    step_h = float(np.median(np.diff(t).astype(float))) if len(t) > 1 else 1.0
    yrs = _years(t); mon = _months(t)
    full_years = [int(y) for y in np.unique(yrs) if np.sum(yrs == y) * step_h >= 0.9 * HOURS_PER_YEAR]
    years_span = len(t) * step_h / HOURS_PER_YEAR

    annual = {y: float(np.mean(p[yrs == y])) for y in full_years}
    a = np.array(list(annual.values()))
    monthly = []
    for m in range(1, 13):
        sel = mon == m
        per_year = [float(np.mean(p[sel & (yrs == y)])) for y in np.unique(yrs[sel])
                    if np.sum(sel & (yrs == y)) * step_h > 24 * 20]
        monthly.append({"month": MONTHS[m - 1], "mean_kw": float(np.mean(p[sel])) if sel.any() else math.nan,
                        "p10_kw": float(np.percentile(p[sel], 10)) if sel.any() else math.nan,
                        "p50_kw": float(np.percentile(p[sel], 50)) if sel.any() else math.nan,
                        "p90_kw": float(np.percentile(p[sel], 90)) if sel.any() else math.nan,
                        "min_year_mean_kw": min(per_year) if per_year else math.nan,
                        "max_year_mean_kw": max(per_year) if per_year else math.nan,
                        "mean_hs": float(np.mean(hs[sel])) if sel.any() else math.nan,
                        "mean_te": _finite_mean(te[sel])})
    seasonal = {s: float(np.mean(p[np.isin(mon, ms)])) for s, ms in SEASONS.items()}
    mm = [x["mean_kw"] for x in monthly]
    sv = list(seasonal.values())
    res = {
        "site": site, "n": int(len(t)), "start": str(t[0]) if len(t) else None,
        "end": str(t[-1]) if len(t) else None, "years": years_span, "step_h": step_h,
        "te_source": te_src, "depth_m": None if depth is None else float(np.mean(depth)),
        "mean_power_kw": float(np.mean(p)), "median_power_kw": float(np.median(p)),
        "p10_kw": float(np.percentile(p, 10)), "p90_kw": float(np.percentile(p, 90)),
        "p99_kw": float(np.percentile(p, 99)), "max_power_kw": float(np.max(p)),
        "annual_energy_mwh_per_m": float(np.mean(p)) * HOURS_PER_YEAR / 1000.0,
        "mean_hs": float(np.mean(hs)), "mean_te": _finite_mean(te),
        "cov_time": float(np.std(p) / np.mean(p)) if np.mean(p) > 0 else math.nan,
        "cov_annual": float(np.std(a) / np.mean(a)) if len(a) > 1 and np.mean(a) > 0 else math.nan,
        "seasonal_index": float(max(mm) / min(mm)) if min(mm) > 0 else math.nan,  # most / least energetic month
        "monthly_variability_index": float((max(mm) - min(mm)) / np.mean(p)) if np.mean(p) > 0 else math.nan,
        "seasonal_variability_index": float((max(sv) - min(sv)) / np.mean(p)) if (sv and np.mean(p) > 0) else math.nan,
        "annual_mean_kw": {str(k): v for k, v in annual.items()},
        "monthly": monthly, "seasonal_mean_kw": seasonal,
        "exceedance_power": exceedance(p), "exceedance_hs": exceedance(hs),
        "occurrence": occurrence_table(hs, te, p, hs_edges, te_edges, years=years_span),
    }
    if np.isnan(te).any():
        res["n_without_waves"] = int(np.isnan(te).sum())
    if tp is not None:
        have = np.isfinite(tp)
        if have.any():
            res["occurrence_hs_tp"] = occurrence_table(hs[have], tp[have], p[have],
                                                       years=have.sum() * step_h / HOURS_PER_YEAR)
            res["mean_tp"] = float(np.mean(tp[have]))
        if not have.all():
            res["n_without_tp"] = int((~have).sum())
    na_list = ["spectral_width_eps0", "wec_aep"]
    if direction is not None:
        res["directional"] = directional(p, direction)
        res["iec_directionality"] = directionality_from_series(p, direction)
    else:
        na_list.append("directionally_resolved_power_J_theta_max")
    if len(a) > 1:
        yy = np.array(full_years, float)
        slope = np.polyfit(yy, a, 1)[0]
        res["trend_kw_per_decade"] = float(slope * 10)
    from .standards import standards_meta
    res["standards_meta"] = standards_meta(
        workflow="wave_energy_offshore",
        defaulted_inputs=[te_src] if "x Tp" in te_src else [],
        standards=["IEC TS 62600-101 Cl. 5, 9, 10"],
        **({"datum": "deep water"} if depth is None else datum_args or {}),
        iec_class=iec_class,
        not_assessed=na_list,
        caveats=["Omnidirectional wave power evaluated; linear trend is descriptive only"],
    )
    return res


# --------------------------------------------------------------------------- IEC TS 62600-101 & WEC yield

def _cg_freq(f: np.ndarray, depth: float | None = None) -> np.ndarray:
    """Group velocity c_g(f, h) in m/s (deep water when depth is None)."""
    f = np.maximum(np.asarray(f, dtype=float), 1e-4)
    if depth is None:
        return G / (4.0 * math.pi * f)
    h = max(float(depth), 0.1)
    omega = 2.0 * math.pi * f
    # Fenton & McKee (1990) dispersion approximation, refined by 3 Newton steps
    k0 = omega ** 2 / G
    k = k0 / (np.tanh((k0 * h) ** 0.75) ** (2.0 / 3.0))
    for _ in range(3):
        th = np.tanh(k * h)
        fk = G * k * th - omega ** 2
        dfk = G * (th + k * h * (1.0 - th ** 2))
        k = np.maximum(k - fk / np.maximum(dfk, 1e-12), 1e-6)
    kh = k * h
    c = omega / k
    n_fac = 0.5 * (1.0 + np.where(kh > 30.0, 0.0, 2.0 * kh / np.sinh(np.minimum(2.0 * kh, 60.0))))
    return c * n_fac


def iec_parameters(f, spectrum, *, dirs_deg=None, depth: float | None = None, n_angles: int = 72) -> dict:
    """Full IEC TS 62600-101 parameter set from a 1D S(f) or 2D E(f, theta) spectrum.

    Computes ``Hm0`` (m), ``Te`` (s), spectral width ``eps0``, omnidirectional
    wave power ``J`` (kW/m), and — when a 2D spectrum + ``dirs_deg`` (nautical
    coming-from degrees) are supplied — directionally resolved maximum power ``J_theta_max``
    (kW/m), its direction ``theta_j_max_deg``, and directionality coefficient ``d = J_theta_max / J``
   .
    """
    f_arr = np.asarray(f, dtype=float)
    S = np.asarray(spectrum, dtype=float)
    _trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz

    if S.ndim == 2:
        if dirs_deg is None:
            raise ValueError("dirs_deg is required for a 2D directional spectrum E(f, theta)")
        d_deg = np.asarray(dirs_deg, dtype=float) % 360.0
        # Assume E(f, theta) in m^2/Hz/deg; integrate over theta
        dtheta = 360.0 / max(len(d_deg), 1)
        S1d = np.sum(S, axis=1) * dtheta
    elif S.ndim == 1:
        S1d = S
        d_deg = None
        dtheta = None
    else:
        raise ValueError("spectrum must be 1D S(f) or 2D E(f, theta)")

    ok = np.isfinite(f_arr) & (f_arr > 0) & np.isfinite(S1d)
    f_ok = f_arr[ok]
    S_ok = np.maximum(S1d[ok], 0.0)
    m0 = float(_trapz(S_ok, f_ok))
    m_1 = float(_trapz(S_ok / f_ok, f_ok))
    m_2 = float(_trapz(S_ok / (f_ok ** 2), f_ok))
    hm0 = 4.0 * math.sqrt(max(m0, 0.0))
    te = m_1 / max(m0, 1e-12)
    eps0 = math.sqrt(max(0.0, (m0 * m_2) / max(m_1 ** 2, 1e-18) - 1.0))
    cg = _cg_freq(f_ok, depth)
    J = float(RHO * G * _trapz(cg * S_ok, f_ok) / 1000.0)

    out = {
        "hm0_m": round(hm0, 4),
        "te_s": round(te, 3),
        "eps0": round(eps0, 4),
        "J_kw_m": round(J, 3),
        "m0": round(m0, 6),
        "m_1": round(m_1, 6),
        "m_2": round(m_2, 6),
    }

    if S.ndim == 2 and d_deg is not None:
        S2_ok = np.maximum(S[ok, :], 0.0)
        # Power per direction bin (kW/m)
        J_dir = RHO * G * np.array([float(_trapz(cg * S2_ok[:, j], f_ok)) for j in range(len(d_deg))]) * dtheta / 1000.0
        probe = np.linspace(0.0, 360.0, int(n_angles), endpoint=False)
        J_res = np.array([
            float(np.sum(J_dir * np.maximum(0.0, np.cos(np.deg2rad(d_deg - th0)))))
            for th0 in probe
        ])
        kmax = int(np.argmax(J_res))
        J_max = float(J_res[kmax])
        out["J_theta_max_kw_m"] = round(J_max, 3)
        out["theta_j_max_deg"] = round(float(probe[kmax]), 1)
        out["directionality_coeff"] = round(J_max / max(J, 1e-9), 4)
    return out


def directionality_from_series(p, direction, *, n_angles: int = 72) -> dict:
    """IEC TS 62600-101 directionally resolved mean wave power from (P, dir) series."""
    p_a = np.asarray(p, dtype=float)
    d_a = np.asarray(direction, dtype=float) % 360.0
    ok = np.isfinite(p_a) & np.isfinite(d_a) & (p_a >= 0)
    p_a, d_a = p_a[ok], d_a[ok]
    if p_a.size == 0:
        return {"J_kw_m": 0.0, "J_theta_max_kw_m": 0.0, "theta_j_max_deg": None, "directionality_coeff": None}
    J = float(np.mean(p_a))
    probe = np.linspace(0.0, 360.0, int(n_angles), endpoint=False)
    J_res = np.array([
        float(np.mean(p_a * np.maximum(0.0, np.cos(np.deg2rad(d_a - th0)))))
        for th0 in probe
    ])
    kmax = int(np.argmax(J_res))
    J_max = float(J_res[kmax])
    return {
        "J_kw_m": round(J, 3),
        "J_theta_max_kw_m": round(J_max, 3),
        "theta_j_max_deg": round(float(probe[kmax]), 1),
        "directionality_coeff": round(J_max / max(J, 1e-9), 4),
    }


def power_persistence(time, p, *, cut_in_kw_m: float) -> dict:
    """Persistence of wave power above a device cut-in threshold (kW/m)."""
    t = np.asarray(time, dtype="datetime64[h]")
    p_a = np.asarray(p, dtype=float)
    ok = np.isfinite(p_a)
    t, p_a = t[ok], p_a[ok]
    if p_a.size == 0:
        raise ValueError("power_persistence received no finite samples")
    dt_h = float(np.median(np.diff(t).astype(float))) if t.size > 1 else 1.0
    years = max(t.size * dt_h / HOURS_PER_YEAR, 1e-6)
    above = p_a >= float(cut_in_kw_m)

    def _run_lengths(mask: np.ndarray) -> np.ndarray:
        if not np.any(mask):
            return np.array([], dtype=float)
        padded = np.concatenate(([False], mask, [False]))
        starts = np.flatnonzero(padded[1:] & ~padded[:-1])
        ends = np.flatnonzero(~padded[1:] & padded[:-1])
        return (ends - starts).astype(float) * dt_h

    up_runs = _run_lengths(above)
    down_runs = _run_lengths(~above)
    return {
        "cut_in_kw_m": float(cut_in_kw_m),
        "pct_above_cut_in": round(100.0 * float(np.mean(above)), 2),
        "hours_per_yr_above": round(float(np.sum(above)) * dt_h / years, 1),
        "runs_per_yr": round(float(up_runs.size) / years, 2),
        "mean_run_h": round(float(np.mean(up_runs)), 1) if up_runs.size else 0.0,
        "median_run_h": round(float(np.median(up_runs)), 1) if up_runs.size else 0.0,
        "max_run_h": round(float(np.max(up_runs)), 1) if up_runs.size else 0.0,
        "mean_lull_h": round(float(np.mean(down_runs)), 1) if down_runs.size else 0.0,
        "max_lull_h": round(float(np.max(down_runs)), 1) if down_runs.size else 0.0,
    }


def load_power_matrix(path: str | Path) -> dict:
    """Load a WEC power matrix from YAML or CSV.

    YAML format: ``{name?, source?, rated_power_kw?, capture_width_m?, hs_centres: [...],
    te_centres: [...], power_kw: [[...], ...]}``.
    CSV format: first row = ``Hs, <te1>, <te2>, ...``; subsequent rows = ``<hs_i>, <kw>, ...``.
    """
    import csv
    import yaml

    p = Path(path)
    if p.suffix.lower() in (".yaml", ".yml"):
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        return {
            "name": str(d.get("name", p.stem)),
            "source": str(d.get("source", str(p.name))),
            "rated_power_kw": float(d["rated_power_kw"]) if d.get("rated_power_kw") is not None else None,
            "capture_width_m": float(d["capture_width_m"]) if d.get("capture_width_m") is not None else None,
            "hs_centres": [float(v) for v in d["hs_centres"]],
            "te_centres": [float(v) for v in d["te_centres"]],
            "power_kw": [[float(x) for x in row] for row in d["power_kw"]],
        }
    with p.open(encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    te_c = [float(v) for v in rows[0][1:]]
    hs_c, mat = [], []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        hs_c.append(float(r[0]))
        mat.append([float(x) for x in r[1:]])
    return {
        "name": p.stem,
        "source": str(p.name),
        "rated_power_kw": float(np.nanmax(mat)) if mat else None,
        "capture_width_m": None,
        "hs_centres": hs_c,
        "te_centres": te_c,
        "power_kw": mat,
    }


def spectral_yield_assessment(point, capture_curve, *, states_dir=None, record=None, **options):
    """Assess a SWAN point. Return the spectral result and a reusable JONSWAP power matrix."""
    from . import wec
    path = Path(point)
    if path.is_dir():
        path = path / "energy.json"
    root = Path(states_dir) if states_dir else next(
        (p for p in path.parents if (p / "states.json").exists()), None)
    if root is None:
        raise ValueError("provide --states-dir pointing to the folder containing states.json")
    return wec.spectral_yield(json.loads(path.read_text(encoding="utf-8")),
                              wec.read_record(record or path.parent / "transfer.npz", path.parent / "transfer.npz"),
                              root, wec.load_capture_curve(capture_curve), **options)


def interannual_yield(net_mwh):
    """Keep legacy percentiles separate from exceedance probabilities."""
    a = np.asarray(net_mwh, float)
    if a.size < 2:
        return None
    mean, std = float(a.mean()), float(a.std(ddof=1))
    low, mid, high = map(float, np.percentile(a, [10, 50, 90]))
    return dict(n_years=int(a.size), mean_mwh=mean, std_mwh=std,
                cov=std / mean if mean else None, p10_mwh=low, p50_mwh=mid, p90_mwh=high,
                p10_exceedance_mwh=high, p50_exceedance_mwh=mid, p90_exceedance_mwh=low,
                caveat="Fewer than 10 years. Empirical tail estimates are uncertain." if a.size < 10 else None)


def wec_yield_assessment(
    energy_or_table: dict | str | Path,
    power_matrix: dict | str | Path,
    *,
    rated_power_kw: float | None = None,
    availability: float = 1.0,
    capture_width_m: float | None = None,
    annual_aep_mwh: list[float] | None = None,
    record: str | Path | None = None,
    device_name: str | None = None,
) -> dict:
    """Bulk AEP from occurrence. An adjacent transfer or explicit record adds annual statistics.

    Explicit annual_aep_mwh values are gross. P90 denotes the lower exceedance estimate.
    """

    if not 0 <= availability <= 1:
        raise ValueError("availability must be in [0, 1]")
    folder = None
    if isinstance(energy_or_table, (str, Path)):
        path = Path(energy_or_table)
        if path.is_dir():
            path = path / "energy.json"
        folder = path.parent
        e_obj = json.loads(path.read_text(encoding="utf-8"))
    else:
        e_obj = dict(energy_or_table)
    table = e_obj["occurrence"] if "occurrence" in e_obj else e_obj
    pm = load_power_matrix(power_matrix) if isinstance(power_matrix, (str, Path)) else dict(power_matrix)

    mat = np.asarray(pm["power_kw"], dtype=float)
    raw = device_yield(table, mat, matrix_hs=pm.get("hs_centres"), matrix_te=pm.get("te_centres"))
    avail = float(availability)
    stats = {"interannual": None}
    if annual_aep_mwh is not None:
        stats["interannual"] = interannual_yield(np.asarray(annual_aep_mwh, float) * avail)
    else:
        if record is None and folder and (folder / "transfer.npz").exists():
            record = folder / "transfer.npz"
        if record is not None:
            from .wec import matrix_record_yield, read_record
            stats = matrix_record_yield(read_record(record), table, pm, avail)
            raw["annual_energy_mwh"] = stats.pop("gross_aep_mwh")
            raw["mean_power_kw"] = raw["annual_energy_mwh"] * 1000 / HOURS_PER_YEAR
            raw["operating_hours"] = stats.pop("operating_hours_per_yr")

    aep_net = raw["annual_energy_mwh"] * avail
    mean_kw = raw["mean_power_kw"] * avail

    rated = float(rated_power_kw) if rated_power_kw is not None else (
        float(pm["rated_power_kw"]) if pm.get("rated_power_kw") is not None else float(np.nanmax(mat))
    )
    cf_pct = 100.0 * mean_kw / max(rated, 1e-9)

    cw = capture_width_m if capture_width_m is not None else pm.get("capture_width_m")
    cwr = None
    mean_j = e_obj.get("mean_power_kw")
    if cw is not None and mean_j and mean_j > 0:
        cwr = round(mean_kw / (float(mean_j) * float(cw)), 4)

    from .standards import standards_meta
    defaulted = []
    if availability == 1.0:
        defaulted.append("availability=1.0 (100% gross; no maintenance/electrical losses)")
    if rated_power_kw is None and pm.get("rated_power_kw") is None:
        defaulted.append(f"rated_power_kw={rated:g} (max cell in power matrix)")

    return {
        "device": device_name or pm.get("name") or "WEC",
        "matrix_source": pm.get("source") or "user-supplied",
        "rated_power_kw": round(rated, 2),
        "availability": avail,
        "gross_aep_mwh": round(raw["annual_energy_mwh"], 2),
        "net_aep_mwh": round(aep_net, 2),
        "mean_power_kw": round(mean_kw, 2),
        "capacity_factor_pct": round(cf_pct, 2),
        "operating_hours_per_yr": round(raw["operating_hours"], 1),
        "capture_width_ratio": cwr,
        **stats,
        "standards_meta": standards_meta(
            workflow="wec_device_yield",
            standards=["IEC TS 62600-101 Cl. 9 & Annex A (Ed. 2)"],
            defaulted_inputs=defaulted,
            caveats=[
                "Power-matrix lookup neglects wave directionality, spectral shape effects, "
                "and array/farm wake losses unless embedded in the supplied matrix."
            ],
        ),
    }


# --------------------------------------------------------------------------- SWAN sea states

STATE_HS_EDGES = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 8.0, 12.0)


def select_states(hs, te, direction, p=None, hs_edges=STATE_HS_EDGES, dte: float = 2.0,
                  ddir: float = 22.5, coverage: float = 0.99, max_states: int = 80) -> dict:
    """Representative sea states for SWAN runs that turn an offshore record into power maps.

    The record is binned in Hs x Te x direction (default 0.5-1 m x 2 s x 22.5 deg). Bins are
    taken in order of the energy they carry until ``coverage`` of the total energy (or
    ``max_states``) is reached; each kept bin becomes one stationary SWAN state (mean Hs,
    energy-weighted Te, power-weighted mean direction). Every sample of the record, also
    those in dropped bins, is then assigned to the nearest kept state, so the weights add
    up to the whole record. Returns ``{"states": [...], "assign": int array, "coverage": x}``.
    """
    hs = np.asarray(hs, float); te = np.asarray(te, float); d = np.asarray(direction, float) % 360
    p = power(hs, te) if p is None else np.asarray(p, float)
    he = np.asarray(hs_edges, float)
    ih = np.clip(np.searchsorted(he, hs, side="right") - 1, 0, len(he) - 2)
    it = np.floor(te / dte).astype(int)
    idr = np.floor(((d + ddir / 2) % 360) / ddir).astype(int)
    key = ih * 1_000_000 + it * 1000 + idr
    uk, inv = np.unique(key, return_inverse=True)
    e = np.bincount(inv, weights=p)
    order = np.argsort(e)[::-1]
    total = e.sum()
    keep, cum = [], 0.0
    for b in order:
        if cum >= coverage * total or len(keep) >= max_states:
            break
        keep.append(b); cum += e[b]
    states = []
    for b in keep:
        sel = inv == b
        w = p[sel]
        ang = np.deg2rad(d[sel])
        md = float(np.rad2deg(np.arctan2(np.sum(w * np.sin(ang)), np.sum(w * np.cos(ang)))) % 360)
        states.append({"hs": float(np.sqrt(np.mean(hs[sel] ** 2))),          # rms: keeps mean Hs^2
                       "te": float(np.sum(w * te[sel]) / np.sum(w)), "dir": md,
                       "n": int(sel.sum()), "energy_share": float(e[b] / total)})
    assign = assign_states(hs, te, d, states, dte=dte, ddir=ddir)
    return {"states": states, "assign": assign, "coverage": float(cum / total) if total else 0.0}


def assign_states(hs, te, direction, states, dte: float = 2.0, ddir: float = 22.5) -> np.ndarray:
    """Index of the nearest state for every sample: distance in (Hs / 0.5 m, Te / dte, dir / ddir).

    Used by ``select_states`` and to map another record (e.g. an hourly one) onto the same
    SWAN states (``scripts/operations.py nearshore --record``).
    """
    hs = np.asarray(hs, float); te = np.asarray(te, float); d = np.asarray(direction, float) % 360
    sh = np.array([s["hs"] for s in states]); st = np.array([s["te"] for s in states])
    sd = np.array([s["dir"] for s in states])
    assign = np.empty(len(hs), int)
    for a0 in range(0, len(hs), 20000):
        sl = slice(a0, a0 + 20000)
        dd = np.abs(((d[sl, None] - sd[None, :]) + 180) % 360 - 180)
        dist = ((hs[sl, None] - sh[None, :]) / 0.5) ** 2 + ((te[sl, None] - st[None, :]) / dte) ** 2 + (dd / ddir) ** 2
        assign[sl] = np.argmin(dist, axis=1)
    return assign


def weighted_maps(state_power, p_off, assign, state_p_off, time, groups=("year", "season", "month")) -> dict:
    """Mean power maps over the record from per-state SWAN power fields.

    ``state_power`` (n_states, ...) is the SWAN power field of each state; ``state_p_off`` the
    offshore power each state was run with (kW/m). Each record sample t contributes
    ``state_power[assign[t]] * p_off[t] / state_p_off[assign[t]]``, i.e. the SWAN transfer of
    its state scaled to its own offshore power. Returns {"year": map, "DJF": map, ...,
    "Jan": map, ...} as numpy arrays.
    """
    sp = np.asarray(state_power, float)
    p_off = np.asarray(p_off, float); assign = np.asarray(assign, int)
    ratio = p_off / np.asarray(state_p_off, float)[assign]
    t = np.asarray(time, "datetime64[h]")
    mon = _months(t)
    K = np.nan_to_num(sp)
    dry = np.all(~np.isfinite(sp), axis=0)

    def mean_over(sel):
        w = np.bincount(assign[sel], weights=ratio[sel], minlength=len(sp)) / max(sel.sum(), 1)
        m = np.tensordot(w, K, axes=1)
        return np.where(dry, np.nan, m)

    out = {}
    if "year" in groups:
        out["year"] = mean_over(np.ones(len(t), bool))
    if "season" in groups:
        for sname, ms in SEASONS.items():
            out[sname] = mean_over(np.isin(mon, ms))
    if "month" in groups:
        for m in range(1, 13):
            out[MONTHS[m - 1]] = mean_over(mon == m)
    return out


# --------------------------------------------------------------------------- output

def to_text(res: dict) -> str:
    lines = [f"Wave energy resource{(' at ' + res['site']) if res.get('site') else ''}",
             f"record {res['start']} .. {res['end']} ({res['years']:.1f} years, {res['n']} samples, "
             f"every {res['step_h']:g} h); {res['te_source']}; "
             + ("deep water" if res.get("depth_m") is None else f"depth {res['depth_m']:.1f} m"),
             "",
             f"mean wave power       {res['mean_power_kw']:7.1f} kW/m",
             f"median                {res['median_power_kw']:7.1f} kW/m",
             f"10% / 90% / 99%       {res['p10_kw']:.1f} / {res['p90_kw']:.1f} / {res['p99_kw']:.1f} kW/m",
             f"annual energy         {res['annual_energy_mwh_per_m']:7.0f} MWh/m per year",
             f"mean Hs / Te          {res['mean_hs']:.2f} m / {res['mean_te']:.2f} s",
             f"CoV hourly / annual   {res['cov_time']:.2f} / {res['cov_annual']:.2f}",
             f"seasonal index        {res['seasonal_index']:.2f} (most / least energetic month mean)"]
    if "n_without_waves" in res:
        lines.append(f"no waves              {res['n_without_waves']} of {res['n']} samples have no waves: counted "
                     f"as zero power and Hs; mean Te uses the other {res['n'] - res['n_without_waves']}")
    if "n_without_tp" in res:
        lines.append(f"peak period           {res['n_without_tp']} of {res['n']} samples have no Tp: "
                     "left out of the Hs-Tp table and mean Tp only")
    if "trend_kw_per_decade" in res:
        lines.append(f"linear trend          {res['trend_kw_per_decade']:+.2f} kW/m per decade (annual means)")
    if "directional" in res:
        d = res["directional"]
        top = sorted(zip(d["energy_percent"], d["centres"]), reverse=True)[:3]
        lines.append(f"power-weighted dir    {d['power_weighted_dir']:.0f} deg (from); top sectors "
                     + ", ".join(f"{c:.0f} deg {s:.0f}%" for s, c in top))
    lines += ["", "month  mean   P10   P50   P90  (kW/m)  year-mean range   Hs    Te"]
    for m in res["monthly"]:
        lines.append(f"{m['month']:<5} {m['mean_kw']:5.1f} {m['p10_kw']:5.1f} {m['p50_kw']:5.1f} {m['p90_kw']:5.1f}"
                     f"          {m['min_year_mean_kw']:5.1f}-{m['max_year_mean_kw']:5.1f}   {m['mean_hs']:4.2f} {m['mean_te']:5.2f}")
    lines.append("seasons: " + ", ".join(f"{k} {v:.1f}" for k, v in res["seasonal_mean_kw"].items()) + " kW/m")
    return "\n".join(lines)


def occurrence_markdown(tab: dict, what: str = "hours_per_year", tlabel: str = "Te (s)",
                        fmt: str = "{:.0f}", min_total: float = 0.0) -> str:
    """Markdown table of an occurrence table (rows Hs bins, columns Te bins); empty cells blank."""
    he, te = tab["hs_edges"], tab["te_edges"]
    v = np.asarray(tab[what], float)
    rows_keep = [i for i in range(v.shape[0]) if np.nansum(v[i]) > min_total]
    cols_keep = [j for j in range(v.shape[1]) if np.nansum(v[:, j]) > min_total]
    if not rows_keep or not cols_keep:
        return "(empty)"
    hdr = "| Hs (m) \\ " + tlabel + " | " + " | ".join(f"{te[j]:g}-{te[j + 1]:g}" for j in cols_keep) + " | total |"
    out = [hdr, "|" + "---|" * (len(cols_keep) + 2)]
    for i in reversed(rows_keep):
        cells = [fmt.format(v[i, j]) if v[i, j] > 0 else "" for j in cols_keep]
        out.append(f"| {he[i]:g}-{he[i + 1]:g} | " + " | ".join(cells) + f" | {fmt.format(np.nansum(v[i]))} |")
    out.append("| total | " + " | ".join(fmt.format(np.nansum(v[:, j])) for j in cols_keep)
               + f" | {fmt.format(np.nansum(v))} |")
    return "\n".join(out)


def write_sam_jpd(res, path):
    """SAM wave resource file: metadata then Hs rows and Te columns in percent."""
    import csv
    import warnings
    table = res["occurrence"]
    h, t = (np.asarray(table[k], float) for k in ("hs_edges", "te_edges"))
    hours = np.asarray(table["hours_per_year"], float)
    if not np.all(np.isfinite(hours) & (hours >= 0)):
        raise ValueError("invalid occurrence hours")
    if hours.shape != (len(h) - 1, len(t) - 1):
        raise ValueError("occurrence hours and bin edges disagree")
    notes = "UTC."
    calm = res.get("n_without_waves", 0) * HOURS_PER_YEAR / max(res.get("n", 0), 1)
    hc, tc = (h[:-1] + h[1:]) / 2, (t[:-1] + t[1:]) / 2
    i0 = int(round(t[0]))
    if (np.allclose(np.diff(h), .5) and np.allclose(np.diff(t), 1) and np.isclose(h[0], 0)
            and np.isclose(t[0], i0) and i0 >= 0):
        nh, nt = max(20, hours.shape[0]), max(21, i0 + hours.shape[1])
        hc, tc = .25 + .5 * np.arange(nh), .5 + np.arange(nt)
        grid = np.zeros((nh, nt))
        grid[:hours.shape[0], i0:i0 + hours.shape[1]] = hours
        grid[0, 0] += calm
        hours = grid
        if calm:
            notes += " Calm hours included. Set first cell of device matrix to zero kW."
    if hours.shape != (20, 21):
        msg = f"SAM JPD needs a matching {len(hc)} x {len(tc)} device matrix instead of 20 x 21."
        warnings.warn(msg, stacklevel=2)
        notes += " " + msg
    if hours.sum() < .99 * HOURS_PER_YEAR:
        msg = "SAM JPD covers under 99% of wet hours. Normalising covered bins can inflate AEP."
        warnings.warn(msg, stacklevel=2)
        notes += " " + msg
    if hours.sum() <= 0:
        raise ValueError("no occupied Hs-Te bins")
    pct = 100 * hours / hours.sum()
    loc = res.get("era5_cell") or res.get("location") or {}
    site = " ".join(str(res.get("site") or "SWAN").replace(",", " ").split())
    if not loc:
        notes += " Coordinates unavailable."
    keys = ["Name", "City", "State", "Country", "Latitude", "Longitude", "Nearby Buoy Number",
            "Average Power Flux (kW/m)", "Bathymetry", "Sea Bed", "Time Zone", "Data Source", "Notes"]
    values = [site, "NA", "NA", "NA", loc.get("lat", "nan"), loc.get("lon", "nan"), "NA",
              res["mean_power_kw"], "NA", "NA", 0, "swan-agent", notes]
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerows([keys, values, ["Hs/Te", *tc]])
        for height, row in zip(hc, pct):
            writer.writerow([height, *(f"{x:.12f}" for x in row)])
    with Path(path).open(encoding="utf-8") as fh:
        cells = np.array([r[1:] for r in list(csv.reader(fh))[3:]], float)
    if cells.shape != pct.shape or not abs(cells.sum() - 100) < 1e-6:
        raise ValueError("SAM JPD readback failed")


def write_outputs(res: dict, out, plots: bool = True) -> list[Path]:
    """energy.json, energy.txt, occurrence tables (Markdown + CSV) and, with matplotlib, figures."""
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    files = []
    txt = to_text(res)
    sam = out / "sam_jpd_hs_te.csv"
    if np.sum(res["occurrence"]["hours_per_year"]) > 0 or res.get("n_without_waves"):
        write_sam_jpd(res, sam)
        files.append(sam)
    else:
        if sam.exists():
            raise ValueError(f"{sam}: no occupied Hs-Te bins. Move the previous JPD before rerunning.")
        txt += "\nNo occupied Hs-Te bins. SAM JPD unavailable.\n"
    (out / "energy.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8"); files.append(out / "energy.json")
    md = ["# " + txt.splitlines()[0], "", "```", *txt.splitlines()[1:], "```", "",
          "## Occurrence, hours per year (Hs x Te)", "", occurrence_markdown(res["occurrence"]), "",
          "## Energy, MWh/m per year (Hs x Te)", "",
          occurrence_markdown(res["occurrence"], "energy_mwh_per_m_year", fmt="{:.1f}", min_total=0.05)]
    if "occurrence_hs_tp" in res:
        md += ["", "## Occurrence, hours per year (Hs x Tp)", "",
               occurrence_markdown(res["occurrence_hs_tp"], tlabel="Tp (s)")]
    (out / "energy.md").write_text("\n".join(md) + "\n", encoding="utf-8"); files.append(out / "energy.md")
    (out / "energy.txt").write_text(txt + "\n", encoding="utf-8"); files.append(out / "energy.txt")
    for key, name in (("occurrence", "occurrence_hs_te.csv"), ("occurrence_hs_tp", "occurrence_hs_tp.csv")):
        if key in res:
            tab = res[key]; he, te = tab["hs_edges"], tab["te_edges"]
            rows = ["hs_lo,hs_hi," + ",".join(f"{te[j]:g}-{te[j + 1]:g}" for j in range(len(te) - 1))]
            for i, r in enumerate(tab["hours_per_year"]):
                rows.append(f"{he[i]:g},{he[i + 1]:g}," + ",".join(f"{x:.2f}" for x in r))
            (out / name).write_text("\n".join(rows) + "\n", encoding="utf-8"); files.append(out / name)
    if plots:
        try:
            files += plot_all(res, out)
        except ImportError:
            pass
    return files


# --------------------------------------------------------------------------- figures

def plot_all(res: dict, out, theme=None) -> list[Path]:
    from . import style
    style.use(theme)
    out = Path(out)
    scatter = np.any(res["occurrence"]["hours_per_year"])          # none when no sample has waves
    return ([plot_occurrence(res, out / "occurrence_hs_te.png", theme=theme)] if scatter else []) + \
           [plot_monthly(res, out / "monthly_power.png", theme=theme),
            plot_exceedance(res, out / "exceedance.png", theme=theme)] + \
           ([plot_rose(res, out / "power_rose.png", theme=theme)] if "directional" in res else [])


def plot_occurrence(res, path, theme=None):
    from . import style
    plt = style.use(theme)
    tab = res["occurrence"]
    he, te = np.array(tab["hs_edges"]), np.array(tab["te_edges"])
    h = np.array(tab["hours_per_year"]); e = np.array(tab["energy_mwh_per_m_year"])
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.6), constrained_layout=True)
    for a, v, lab, role in ((ax[0], h, "hours per year", "occurrence"), (ax[1], e, "MWh/m per year", "power")):
        vm = np.where(v > 0, v, np.nan)
        pc = a.pcolormesh(te, he, vm, cmap=style.cmap(role, theme),
                          norm=style.norm("occurrence", max(float(np.nanmin(vm)), 1e-2), float(np.nanmax(vm))))
        fig.colorbar(pc, ax=a, label=lab)
        a.set_xlabel("Te (s)"); a.set_ylabel("Hs (m)")
        # iso-power lines (deep water)
        T, H = np.meshgrid(np.linspace(te[0], te[-1], 60), np.linspace(he[0] + 1e-3, he[-1], 60))
        cs = a.contour(T, H, power(H, T), levels=[5, 10, 20, 40, 80], colors=style.color("reference", theme), linewidths=0.6)
        a.clabel(cs, fmt="%g kW/m", fontsize=7)
        rows = np.flatnonzero(h.sum(1) > 0)
        cols = np.flatnonzero(h.sum(0) > 0)
        a.set_ylim(he[rows[0]], he[rows[-1] + 1]); a.set_xlim(te[cols[0]], te[cols[-1] + 1])
    ax[0].set_title("Occurrence"); ax[1].set_title("Wave energy")
    fig.suptitle(f"Hs-Te scatter, {res.get('site') or ''} ({res['years']:.0f} years)")
    sm = res.get("standards_meta") or {}
    return style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "F3",
        "caption": f"Hs-Te occurrence and wave energy scatter ({res['years']:.0f} yr).",
        "units": {"Hs": "m", "Te": "s", "energy": "MWh/m/yr"},
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "extrapolated": sm.get("extrapolated", []),
        "source_footer": "Source: swan-agent wave energy analysis",
    })


def plot_monthly(res, path, theme=None):
    from . import style
    plt = style.use(theme)
    m = res["monthly"]; x = np.arange(12)
    c0 = style.series(0, theme)
    fig, ax = plt.subplots(figsize=(8, 4), constrained_layout=True)
    ax.fill_between(x, [r["p10_kw"] for r in m], [r["p90_kw"] for r in m], color=c0, alpha=0.2,
                    label="10-90% of hours")
    ax.vlines(x, [r["min_year_mean_kw"] for r in m], [r["max_year_mean_kw"] for r in m], color=c0,
              lw=3, alpha=0.45, label="range of yearly monthly means")
    ax.plot(x, [r["mean_kw"] for r in m], marker="o", color=c0, ls=style.line_style(0, theme), label="mean")
    ax.plot(x, [r["p50_kw"] for r in m], "--", color=c0, lw=1, label="median")
    ax.set_xticks(x, MONTHS); ax.set_ylabel("wave power (kW/m)"); ax.set_ylim(bottom=0)
    ax.grid(alpha=0.3); ax.legend(fontsize=8, loc="upper left")
    ax.set_title(f"Monthly wave power, {res.get('site') or ''} (annual mean {res['mean_power_kw']:.1f} kW/m)")
    sm = res.get("standards_meta") or {}
    return style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "F4",
        "caption": f"Monthly mean wave power and P10-P90 variability (annual mean {res['mean_power_kw']:.1f} kW/m).",
        "units": {"P": "kW/m"},
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "source_footer": "Source: swan-agent wave energy analysis",
    })


def plot_exceedance(res, path, theme=None):
    from . import style
    plt = style.use(theme)
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8), constrained_layout=True)
    c0 = style.series(0, theme)
    for a, key, lab in ((ax[0], "exceedance_power", "wave power (kW/m)"), (ax[1], "exceedance_hs", "Hs (m)")):
        e = res[key]
        a.plot(e["percent"], e["levels"], color=c0, ls=style.line_style(0, theme))
        a.set_xlabel("% of time exceeded"); a.set_ylabel(lab); a.grid(alpha=0.3); a.set_xlim(0, 100)
    ax[0].axhline(res["mean_power_kw"], color=style.color("reference", theme), ls="--", lw=1)
    ax[0].text(60, res["mean_power_kw"], f" mean {res['mean_power_kw']:.1f}", va="bottom", fontsize=8)
    fig.suptitle(f"Exceedance, {res.get('site') or ''}")
    sm = res.get("standards_meta") or {}
    return style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "F5",
        "caption": f"Wave power and Hs exceedance curves ({res['years']:.0f} yr).",
        "units": {"P": "kW/m", "Hs": "m"},
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "source_footer": "Source: swan-agent wave energy analysis",
    })


def plot_rose(res, path, theme=None):
    from . import style
    plt = style.use(theme)
    d = res["directional"]
    th = np.deg2rad(d["centres"]); w = 2 * np.pi / len(th)
    fig = plt.figure(figsize=(4.6, 4.6), constrained_layout=True)
    ax = fig.add_subplot(projection="polar")
    ax.set_theta_zero_location("N"); ax.set_theta_direction(-1)
    ax.bar(th, d["energy_percent"], width=w * 0.9, color=style.series(1, theme), alpha=0.8,
           edgecolor=style.color("coast", theme), lw=0.4)
    ax.set_title("Share of wave energy by direction (coming from), %", fontsize=9)
    sm = res.get("standards_meta") or {}
    return style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "F6",
        "caption": "Directional distribution of wave energy (nautical coming-from).",
        "units": {"energy_share": "%"},
        "direction_convention": "nautical coming-from (clockwise from N)",
        "guessed_inputs": sm.get("guessed_inputs", []),
        "defaulted_inputs": sm.get("defaulted_inputs", []),
        "source_footer": "Source: swan-agent wave energy analysis",
    })


# --------------------------------------------------------------------------- ERA5 record

def load_record(folders, lon: float, lat: float, variables=("hs", "te", "tp", "dir")):
    """Time series at the ERA5 cell nearest (lon, lat) that has data, from era5-record folders.

    ``folders``: one or more folders of ``era5_<year>.npz`` (from ``swanagent.fetch
    era5-record``); a variable may come from any of them, at any sampling interval (e.g.
    hourly Hs fetched for design waves, 3-hourly Te/Tp/direction added later): the series
    are joined on the hours all variables share. Years missing a variable are left out.
    Returns ``(time, {var: array}, (lat, lon))``.
    """
    if isinstance(folders, (str, Path)):
        folders = [folders]
    per_year: dict[int, dict] = {}
    for fo in folders:
        for f in sorted(Path(fo).glob("era5_*.npz")):
            try:
                y = int(f.stem.split("_")[1])
            except (IndexError, ValueError):
                continue
            d = np.load(f)
            per_year.setdefault(y, {})
            for v in variables:
                if v in d.files and v not in per_year[y]:
                    per_year[y][v] = (d["time"].astype("datetime64[h]"), d["lat"], d["lon"], d[v])
    years = sorted(y for y, dv in per_year.items() if all(v in dv for v in variables))
    if not years:
        raise SystemExit(f"no year in {[str(f) for f in folders]} has all of {list(variables)}")
    cell = None
    t_out, x_out = [], {v: [] for v in variables}
    for y in years:
        dv = per_year[y]
        common = None
        for v in variables:
            common = dv[v][0] if common is None else np.intersect1d(common, dv[v][0])
        series = {}
        for v in variables:
            tv, la, lo, arr = dv[v]
            if cell is None:
                cell = (la, lo)
            idx = np.searchsorted(tv, common)
            series[v] = (la, lo, arr[idx])
        if len(cell) == 2:
            la, lo = cell
            cand = sorted(((abs(a - lat) + abs(b - lon), i, j) for i, a in enumerate(la) for j, b in enumerate(lo)))
            cell = None
            for _, i, j in cand:
                if all(np.isfinite(series[v][2][:, i, j]).mean() > 0.9 for v in variables):
                    cell = (i, j, float(la[i]), float(lo[j]))
                    break
            if cell is None:
                raise SystemExit("no ERA5 cell in the record has all variables")
        t_out.append(common)
        for v in variables:
            la, lo, arr = series[v]
            i = int(np.argmin(abs(la - cell[2]))); j = int(np.argmin(abs(lo - cell[3])))
            x_out[v].append(arr[:, i, j])
    return (np.concatenate(t_out).astype("datetime64[h]"),
            {v: np.concatenate(x_out[v]).astype(float) for v in variables}, (cell[2], cell[3]))
