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


def _months(t):
    return (t.astype("datetime64[M]").astype(int) % 12) + 1


def _years(t):
    return t.astype("datetime64[Y]").astype(int) + 1970


def default_edges(hs, te, dhs: float = 0.5, dte: float = 1.0):
    """IEC-style bin edges covering the record: Hs from 0 in ``dhs`` steps, Te in ``dte`` steps."""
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
    e = float((m * hours).sum()) / 1000.0           # MWh/yr
    return {"annual_energy_mwh": e, "mean_power_kw": e * 1000.0 / HOURS_PER_YEAR,
            "operating_hours": float(hours[m > 0].sum())}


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
            iec_class: str | None = "Class 1 (Reconnaissance)") -> dict:
    """Full resource statistics for one location's record.

    ``te`` (energy period) is used when given; else ``te = alpha * tp``. ``depth`` (m) for
    a finite-depth group velocity (None = deep water). ``p`` (kW/m) overrides the power
    computed from Hs and Te (e.g. a SWAN-transferred nearshore series). Returns a JSON-ready dict.
    ``iec_class`` labels ``standards_meta`` (IEC TS 62600-101 class); pass a higher class only
    when the record is validated against site measurements.
    """
    if te is None and tp is None:
        raise ValueError("need te (energy period) or tp (peak period)")
    te_src = "Te given (Tm-1,0)"
    if te is None:
        te = te_from_tp(tp, spectrum)
        te_src = f"Te = {TE_OVER_TP[spectrum]:.2f} x Tp ({spectrum})"
    t, (hs, te, tp, direction, p), _ = _clean(time, hs, te, tp, direction, p)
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
                        "mean_te": float(np.mean(te[sel])) if sel.any() else math.nan})
    seasonal = {s: float(np.mean(p[np.isin(mon, ms)])) for s, ms in SEASONS.items()}
    mm = [x["mean_kw"] for x in monthly]
    res = {
        "site": site, "n": int(len(t)), "start": str(t[0]) if len(t) else None,
        "end": str(t[-1]) if len(t) else None, "years": years_span, "step_h": step_h,
        "te_source": te_src, "depth_m": None if depth is None else float(np.mean(depth)),
        "mean_power_kw": float(np.mean(p)), "median_power_kw": float(np.median(p)),
        "p10_kw": float(np.percentile(p, 10)), "p90_kw": float(np.percentile(p, 90)),
        "p99_kw": float(np.percentile(p, 99)), "max_power_kw": float(np.max(p)),
        "annual_energy_mwh_per_m": float(np.mean(p)) * HOURS_PER_YEAR / 1000.0,
        "mean_hs": float(np.mean(hs)), "mean_te": float(np.mean(te)),
        "cov_time": float(np.std(p) / np.mean(p)) if np.mean(p) > 0 else math.nan,
        "cov_annual": float(np.std(a) / np.mean(a)) if len(a) > 1 else math.nan,
        "seasonal_index": float(max(mm) / min(mm)) if min(mm) > 0 else math.nan,  # most / least energetic month
        "monthly_variability_index": float((max(mm) - min(mm)) / np.mean(p)) if np.mean(p) > 0 else math.nan,
        "annual_mean_kw": {str(k): v for k, v in annual.items()},
        "monthly": monthly, "seasonal_mean_kw": seasonal,
        "exceedance_power": exceedance(p), "exceedance_hs": exceedance(hs),
        "occurrence": occurrence_table(hs, te, p, hs_edges, te_edges, years=years_span),
    }
    if tp is not None:
        res["occurrence_hs_tp"] = occurrence_table(hs, tp, p, years=years_span)
        res["mean_tp"] = float(np.mean(tp))
    if direction is not None:
        res["directional"] = directional(p, direction)
    if len(a) > 1:
        yy = np.array(full_years, float)
        slope = np.polyfit(yy, a, 1)[0]
        res["trend_kw_per_decade"] = float(slope * 10)
    from .standards import standards_meta
    res["standards_meta"] = standards_meta(
        workflow="wave_energy_offshore",
        defaulted_inputs=[te_src] if "x Tp" in te_src else [],
        standards=["IEC TS 62600-101 Cl. 5, 9, 10"],
        datum="bathymetry MSL" if depth is not None else "deep water",
        iec_class=iec_class,
        # device_yield() is a separate call; analyse() itself never computes a WEC AEP
        not_assessed=["directionally_resolved_power_J_theta_max", "wec_aep"],
        caveats=["Omnidirectional wave power evaluated; linear trend is descriptive only"],
    )
    return res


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


def write_outputs(res: dict, out, plots: bool = True) -> list[Path]:
    """energy.json, energy.txt, occurrence tables (Markdown + CSV) and, with matplotlib, figures."""
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    files = []
    (out / "energy.json").write_text(json.dumps(res, indent=1, default=float)); files.append(out / "energy.json")
    txt = to_text(res)
    md = ["# " + txt.splitlines()[0], "", "```", *txt.splitlines()[1:], "```", "",
          "## Occurrence, hours per year (Hs x Te)", "", occurrence_markdown(res["occurrence"]), "",
          "## Energy, MWh/m per year (Hs x Te)", "",
          occurrence_markdown(res["occurrence"], "energy_mwh_per_m_year", fmt="{:.1f}", min_total=0.05)]
    if "occurrence_hs_tp" in res:
        md += ["", "## Occurrence, hours per year (Hs x Tp)", "",
               occurrence_markdown(res["occurrence_hs_tp"], tlabel="Tp (s)")]
    (out / "energy.md").write_text("\n".join(md) + "\n"); files.append(out / "energy.md")
    (out / "energy.txt").write_text(txt + "\n"); files.append(out / "energy.txt")
    for key, name in (("occurrence", "occurrence_hs_te.csv"), ("occurrence_hs_tp", "occurrence_hs_tp.csv")):
        if key in res:
            tab = res[key]; he, te = tab["hs_edges"], tab["te_edges"]
            rows = ["hs_lo,hs_hi," + ",".join(f"{te[j]:g}-{te[j + 1]:g}" for j in range(len(te) - 1))]
            for i, r in enumerate(tab["hours_per_year"]):
                rows.append(f"{he[i]:g},{he[i + 1]:g}," + ",".join(f"{x:.2f}" for x in r))
            (out / name).write_text("\n".join(rows) + "\n"); files.append(out / name)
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
    return [plot_occurrence(res, out / "occurrence_hs_te.png", theme=theme),
            plot_monthly(res, out / "monthly_power.png", theme=theme),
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
