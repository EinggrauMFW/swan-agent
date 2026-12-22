"""Longshore sediment transport and shoreline change from SWAN nearshore waves.

Bulk longshore transport along a coast, driven by the wave climate at a line of shore
stations (SWAN output points a little seaward of the surf zone):

* **Shore stations.** ``shore_stations`` traces the shoreline (the 0 m contour of the
  bathymetry, or a polyline you give), smooths it, puts a station every ``spacing`` metres
  and walks out along the seaward normal to the ``ref_depth`` contour (default 10 m). Each
  station keeps the shore-normal bearing (nautical, the direction the coast faces).
* **Waves to breaking.** ``breaking_waves`` carries Hs, Tp and direction from the station
  depth to the breaker line with linear shoaling and Snell refraction over straight,
  parallel depth contours, until ``Hs = gamma_b * h`` (``gamma_b`` 0.78).
* **Transport formulas** (volume of sediment, m3/s, positive = along the station line,
  i.e. towards higher station numbers):

  - CERC (Shore Protection Manual 1984; Coastal Engineering Manual, EM 1110-2-1100,
    eq. III-2-7): ``Q = K rho sqrt(g) / (16 sqrt(gamma_b) (rho_s - rho)(1 - n)) Hsb^2.5
    sin(2 theta_b)``, ``K`` = 0.39 with the significant breaker height.
  - Kamphuis (1991): immersed mass ``I = 2.27 Hsb^2 Tp^1.5 m_b^0.75 D50^-0.25
    sin^0.6(2 theta_b)`` (kg/s), as volume ``Q = I / ((rho_s - rho)(1 - n))``, with
    ``m_b`` the beach slope from the breaker line to the shoreline and ``D50`` in metres.
    (Mil-Homens et al. 2013 recalibrate this formula with other exponents; not used here.)

  CERC ignores grain size and beach slope and usually gives the larger number (often
  2-5x Kamphuis on steep, coarse beaches); quote both.
* **Annual rates.** ``annual_rates`` sums a transport series over the record: net, gross,
  to each side, per year and per month, with the year-to-year spread.
* **Shoreline change.** ``shoreline_change``: one-line theory, ``dy/dt = -(1 / (D_c + B))
  dQ/dx``, with the Hallermeier (1981) closure depth ``D_c = 2.28 He - 68.5 He^2 /
  (g Te^2)`` (``He`` the Hs exceeded 12 hours a year) and a berm height ``B``. A rising
  transport downdrift (dQ/dx > 0) takes sand out: erosion. ``hotspots`` lists the
  segments whose rate passes a threshold.

The rates are *potential* transport: they assume enough sand everywhere. Rocky stretches,
river mouths, groynes and harbour moles break that assumption, and the user must say
where the beach is sandy. Only numpy is needed; the plots need matplotlib.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

RHO = 1025.0           # sea water, kg/m3
RHO_S = 2650.0         # quartz sand, kg/m3
POROSITY = 0.4
GAMMA_B = 0.78         # breaker index Hb / hb (significant height; CEM)
K_CERC = 0.39          # CERC coefficient with Hs at breaking (CEM)
K_KAMPHUIS = 2.27      # Kamphuis (1991), simplified form (immersed mass, kg/s)
G = 9.81
SEC_PER_YEAR = 365.25 * 86400.0
TE_OVER_TP = 0.90      # JONSWAP gamma 3.3 (IEC TS 62600-101), used only when Tp is missing
EARTH_R = 6371000.0

# Defaults that stand in for site data the user has not given (always reported as guesses)
GUESS = {
    "d50_mm": 0.3,          # medium sand
    "beach_slope": 0.05,    # 1:20, breaker line to shoreline (Kamphuis m_b)
    "berm_height": 2.0,     # m above MSL (one-line active height = D_c + B)
}


# --------------------------------------------------------------------------- geometry

def _to_metres(lon, lat, lon0, lat0, spherical=True):
    if not spherical:
        return np.asarray(lon, float) - lon0, np.asarray(lat, float) - lat0
    k = math.pi / 180 * EARTH_R
    return (np.asarray(lon, float) - lon0) * k * math.cos(math.radians(lat0)), (np.asarray(lat, float) - lat0) * k


def _from_metres(x, y, lon0, lat0, spherical=True):
    if not spherical:
        return np.asarray(x) + lon0, np.asarray(y) + lat0
    k = math.pi / 180 * EARTH_R
    return lon0 + np.asarray(x) / (k * math.cos(math.radians(lat0))), lat0 + np.asarray(y) / k


def _bilinear(xa, ya, z, x, y):
    """Bilinear interpolation of z (ny, nx) on axes xa (nx), ya (ny, increasing); NaN outside."""
    x = np.atleast_1d(np.asarray(x, float)); y = np.atleast_1d(np.asarray(y, float))
    fx = np.interp(x, xa, np.arange(len(xa)), left=np.nan, right=np.nan)
    fy = np.interp(y, ya, np.arange(len(ya)), left=np.nan, right=np.nan)
    out = np.full(x.shape, np.nan)
    ok = np.isfinite(fx) & np.isfinite(fy)
    i0 = np.clip(np.floor(fy[ok]).astype(int), 0, len(ya) - 2); j0 = np.clip(np.floor(fx[ok]).astype(int), 0, len(xa) - 2)
    ty = fy[ok] - i0; tx = fx[ok] - j0
    out[ok] = (z[i0, j0] * (1 - tx) * (1 - ty) + z[i0, j0 + 1] * tx * (1 - ty)
               + z[i0 + 1, j0] * (1 - tx) * ty + z[i0 + 1, j0 + 1] * tx * ty)
    return out


def shoreline_from_grid(lon, lat, elev, box=None, level=0.0):
    """Longest ``level`` contour (default the 0 m shoreline) of an elevation grid
    (positive up) inside ``box`` = (lon0, lat0, lon1, lat1); returns an (n, 2) array."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lon = np.asarray(lon, float); lat = np.asarray(lat, float); z = np.asarray(elev, float)
    if box is not None:
        m = (lon >= box[0]) & (lon <= box[2]); n = (lat >= box[1]) & (lat <= box[3])
        lon, lat, z = lon[m], lat[n], z[np.ix_(n, m)]
    fig, ax = plt.subplots()
    cs = ax.contour(lon, lat, np.where(np.isfinite(z), z, 9999.0), levels=[level])
    segs = cs.allsegs[0]
    plt.close(fig)
    if not segs:
        raise ValueError(f"no {level} m contour in the box")
    return np.asarray(max(segs, key=len), float)


@dataclass
class Station:
    name: str
    lon: float            # output point (x in metres on cartesian grids)
    lat: float
    shore_lon: float      # shoreline point the normal starts from
    shore_lat: float
    chainage: float       # m along the smoothed shoreline from its first point
    normal: float         # nautical bearing the coast faces (seaward normal), deg
    depth: float          # bathymetry depth at the output point, m
    distance: float       # m from the shoreline point to the output point
    notes: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def shore_stations(lon, lat, elev, box=None, coast=None, spacing=500.0, ref_depth=10.0,
                   smooth=1000.0, max_distance=4000.0, spherical=True, prefix="S",
                   reverse=False, min_distance=0.0) -> list[Station]:
    """Stations along a coast for longshore transport.

    ``lon``, ``lat``, ``elev``: elevation grid (positive up; NaN = no data) used to find the
    seaward side and the ``ref_depth`` contour. ``coast``: (n, 2) shoreline polyline; if
    None it is the longest 0 m contour in ``box``. The polyline is resampled at 50 m,
    smoothed with a running mean over ``smooth`` metres (so the normals follow the coast,
    not every pixel), cut into ``spacing`` steps; at each step the station is placed on the
    seaward normal where the depth first reaches ``ref_depth`` (stations whose normal finds
    no such depth within ``max_distance`` are dropped). ``min_distance`` keeps every station
    at least that far from the shoreline (about two cells of the SWAN grid, so that no dry
    cell corner touches the output point and SWAN does not return an exception value).
    Stations run in the polyline's direction; ``reverse=True`` flips it.
    """
    lon = np.asarray(lon, float); lat = np.asarray(lat, float); z = np.asarray(elev, float)
    if coast is None:
        coast = shoreline_from_grid(lon, lat, z, box)
    coast = np.asarray(coast, float)
    if reverse:
        coast = coast[::-1]
    lon0, lat0 = float(np.mean(coast[:, 0])), float(np.mean(coast[:, 1]))
    cx, cy = _to_metres(coast[:, 0], coast[:, 1], lon0, lat0, spherical)
    seg = np.hypot(np.diff(cx), np.diff(cy))
    s = np.concatenate([[0], np.cumsum(seg)])
    keep = np.concatenate([[True], seg > 0])
    s, cx, cy = s[keep], cx[keep], cy[keep]
    ds = 50.0
    sr = np.arange(0, s[-1], ds)
    xr, yr = np.interp(sr, s, cx), np.interp(sr, s, cy)
    w = max(1, int(round(smooth / ds)))
    if w > 1 and len(sr) > w:
        ker = np.ones(w) / w
        pad = w // 2
        xs = np.convolve(np.pad(xr, pad, mode="edge"), ker, mode="same")[pad:pad + len(xr)]
        ys = np.convolve(np.pad(yr, pad, mode="edge"), ker, mode="same")[pad:pad + len(yr)]
    else:
        xs, ys = xr, yr
    tx, ty = np.gradient(xs), np.gradient(ys)
    tn = np.hypot(tx, ty); tx, ty = tx / tn, ty / tn
    # elevation sampler in metres
    gx, _ = _to_metres(lon, np.full_like(lon, lat0), lon0, lat0, spherical)
    _, gy = _to_metres(np.full_like(lat, lon0), lat, lon0, lat0, spherical)
    order = np.argsort(gy)
    gy, zz = gy[order], z[order]

    def elev_at(x, y):
        return _bilinear(gx, gy, zz, x, y)

    out = []
    steps = np.arange(spacing / 2, sr[-1], spacing) if sr[-1] > spacing else [sr[-1] / 2]
    walk = np.arange(25.0, max_distance + 1, 25.0)
    for k, sk in enumerate(steps):
        i = int(round(sk / ds))
        i = min(i, len(xs) - 1)
        # the original (unsmoothed) shoreline point nearest the smoothed one
        j = int(np.argmin(np.hypot(xr - xs[i], yr - ys[i])))
        px, py = xr[j], yr[j]
        cand = []
        for sgn in (1, -1):
            nx, ny = -ty[i] * sgn, tx[i] * sgn            # left / right normal
            e = elev_at(px + nx * walk, py + ny * walk)
            cand.append((np.nanmean(e[:8]) if np.isfinite(e[:8]).any() else np.inf, nx, ny, e))
        cand.sort(key=lambda c: c[0])                      # deeper side = sea
        _, nx, ny, e = cand[0]
        notes = []
        hit = np.nonzero(-e >= ref_depth)[0]
        if not len(hit):
            continue
        first = hit[0]
        if np.any(e[:first] > 0.5):
            notes.append("normal crosses land or a shoal above +0.5 m before the reference depth")
        if walk[first] < min_distance:
            first = min(int(np.searchsorted(walk, min_distance)), len(walk) - 1)
            notes.append(f"moved out to {walk[first]:.0f} m from the shoreline (minimum distance)")
            if not np.isfinite(e[first]) or e[first] > -0.5:
                continue
        dist = float(walk[first])
        olon, olat = _from_metres(px + nx * dist, py + ny * dist, lon0, lat0, spherical)
        slon, slat = _from_metres(px, py, lon0, lat0, spherical)
        bearing = (math.degrees(math.atan2(nx, ny)) + 360) % 360    # nautical: 0 = N, 90 = E
        out.append(Station(f"{prefix}{len(out) + 1:03d}", float(olon), float(olat), float(slon), float(slat),
                           float(sk), round(bearing, 1), float(-e[first]), dist, notes))
    return out


# --------------------------------------------------------------------------- waves to breaking

def _wavenumber(T, h):
    from .energy import wavenumber
    return wavenumber(T, h)


def _celerity(T, h):
    T = np.asarray(T, float)
    k = _wavenumber(T, h)
    c = 2 * np.pi / T / k
    kh = np.minimum(k * np.asarray(h, float), 30)
    n = 0.5 * (1 + 2 * kh / np.sinh(2 * kh))
    return c, n * c


def angle_to_normal(direction, normal):
    """Signed angle (deg, -180..180) of a nautical coming-from direction to the coast's
    seaward normal bearing. |angle| < 90: waves reach the coast; 0: head-on."""
    return (np.asarray(direction, float) - np.asarray(normal, float) + 180.0) % 360.0 - 180.0


def breaking_waves(hs, tp, alpha, depth, gamma_b=GAMMA_B, n_iter=40):
    """Hs, depth and angle at breaking from Hs, Tp and wave angle ``alpha`` (deg to the
    shore normal) at water depth ``depth``: linear shoaling + Snell refraction over
    straight parallel contours, breaking where ``Hs = gamma_b h`` (bisection in depth).
    Waves already breaking at the station keep its values. Waves leaving the coast
    (|alpha| >= 90) get Hb 0. Returns (Hb, hb, alpha_b in deg, same sign as alpha)."""
    hs, tp, alpha, depth = np.broadcast_arrays(*(np.asarray(v, float) for v in (hs, tp, alpha, depth)))
    hs, tp, alpha, depth = (a.copy() for a in (hs, tp, alpha, depth))
    good = (hs > 0) & (tp > 0) & (np.abs(alpha) < 90) & np.isfinite(hs) & np.isfinite(tp) & (depth > 0)
    Hb = np.zeros(hs.shape); hb = np.zeros(hs.shape); ab = np.zeros(hs.shape)
    if not good.any():
        return Hb, hb, ab
    H0, T, a0, h0 = hs[good], tp[good], np.radians(alpha[good]), depth[good]
    c0, cg0 = _celerity(T, h0)
    s0 = np.sin(a0) / c0                                  # Snell invariant

    def wave_at(h):
        c, cg = _celerity(T, h)
        sa = np.clip(s0 * c, -0.999999, 0.999999)
        ca = np.sqrt(1 - sa ** 2)
        H = H0 * np.sqrt(cg0 / cg) * np.sqrt(np.cos(a0) / ca)
        return H, np.arcsin(sa)

    broken = H0 >= gamma_b * h0
    lo = np.full(H0.shape, 1e-3); hi = h0.copy()
    for _ in range(n_iter):
        mid = 0.5 * (lo + hi)
        H, _ = wave_at(mid)
        brk = H >= gamma_b * mid                          # deeper than the breaker point -> unbroken
        lo = np.where(brk, mid, lo)
        hi = np.where(brk, hi, mid)
    h_b = 0.5 * (lo + hi)
    H_b, a_b = wave_at(h_b)
    H_b = np.where(broken, H0, H_b); h_b = np.where(broken, h0, h_b); a_b = np.where(broken, a0, a_b)
    Hb[good] = H_b; hb[good] = h_b; ab[good] = np.degrees(a_b)
    return Hb, hb, ab


# --------------------------------------------------------------------------- transport

def cerc(hb, alpha_b, K=K_CERC, gamma_b=GAMMA_B, rho_s=RHO_S, rho=RHO, porosity=POROSITY):
    """CERC longshore transport (m3/s of sediment, positive for alpha_b > 0) from the
    significant breaker height ``hb`` (m) and breaker angle ``alpha_b`` (deg)."""
    hb = np.asarray(hb, float); a = np.radians(np.asarray(alpha_b, float))
    coef = K * rho * math.sqrt(G) / (16 * math.sqrt(gamma_b) * (rho_s - rho) * (1 - porosity))
    return coef * np.maximum(hb, 0) ** 2.5 * np.sin(2 * a)


def kamphuis(hb, tp, alpha_b, slope=GUESS["beach_slope"], d50_mm=GUESS["d50_mm"], rho_s=RHO_S,
             rho=RHO, porosity=POROSITY, coef=K_KAMPHUIS):
    """Kamphuis (1991) longshore transport (m3/s of sediment, sign of alpha_b)."""
    hb = np.asarray(hb, float); a = np.radians(np.asarray(alpha_b, float)); tp = np.asarray(tp, float)
    s2 = np.sin(2 * a)
    q = coef / ((rho_s - rho) * (1 - porosity)) * np.maximum(hb, 0) ** 2 * np.maximum(tp, 0) ** 1.5 \
        * slope ** 0.75 * (d50_mm / 1000.0) ** -0.25 * np.abs(s2) ** 0.6
    return np.sign(s2) * q


def transport(hs, tp, direction, depth, normal, slope=GUESS["beach_slope"], d50_mm=GUESS["d50_mm"],
              gamma_b=GAMMA_B, K=K_CERC, sign=1.0) -> dict:
    """Longshore transport from station waves (Hs, Tp, nautical coming-from direction at
    ``depth``) on a coast facing ``normal``. ``sign`` = +1 when the station line runs to
    the right of an observer on the beach looking out to sea (``shore_stations`` works it
    out per coast: see ``station_sign``). Returns arrays ``cerc``, ``kamphuis`` (m3/s,
    positive towards higher station numbers), ``hb``, ``depth_b``, ``alpha_b``, ``alpha``."""
    alpha = angle_to_normal(direction, normal)
    Hb, hb, ab = breaking_waves(hs, tp, alpha, depth, gamma_b)
    # alpha > 0: waves come from clockwise of the normal -> they push the water anticlockwise
    # (to the observer's left looking seaward). Flip so + = towards higher station numbers.
    qc = -sign * cerc(Hb, ab, K, gamma_b)
    qk = -sign * kamphuis(Hb, tp, ab, slope, d50_mm)
    return {"cerc": qc, "kamphuis": qk, "hb": Hb, "depth_b": hb, "alpha_b": ab, "alpha": alpha}


def station_sign(stations, spherical=True) -> np.ndarray:
    """+1 where higher station numbers lie to the right of an observer on the beach
    looking seaward (normal bearing + 90 deg), -1 where they lie to the left."""
    n = len(stations)
    out = np.ones(n)
    if n < 2:
        return out
    for i, st in enumerate(stations):
        a, b = (stations[i], stations[i + 1]) if i < n - 1 else (stations[i - 1], stations[i])
        lat0 = 0.5 * (a.shore_lat + b.shore_lat)
        dx = (b.shore_lon - a.shore_lon) * (math.cos(math.radians(lat0)) if spherical else 1.0)
        dy = b.shore_lat - a.shore_lat
        along = math.degrees(math.atan2(dx, dy)) % 360
        right = (st.normal + 90) % 360
        out[i] = 1.0 if abs(((along - right) + 180) % 360 - 180) < 90 else -1.0
    return out


def annual_rates(time, q, dt_hours=None) -> dict:
    """Net and gross annual transport (m3/yr) from a transport series q (m3/s) at sample
    times ``time``; each sample stands for ``dt_hours`` (default: the median spacing).
    Returns net, gross, positive, negative, per year (net) with its standard deviation,
    and the mean net per calendar month (m3/month)."""
    t = np.asarray(time, "datetime64[h]")
    q = np.nan_to_num(np.asarray(q, float))
    dt = float(np.median(np.diff(t).astype(float))) if dt_hours is None else float(dt_hours)
    vol = q * dt * 3600.0
    years = t.astype("datetime64[Y]").astype(int) + 1970
    months = t.astype("datetime64[M]").astype(int) % 12
    yrs = np.unique(years)
    n_years = len(t) * dt / 8766.0
    per_year = {int(y): float(vol[years == y].sum()) for y in yrs}
    full = [v for y, v in per_year.items() if (years == y).sum() * dt > 0.9 * 8760]
    monthly = [float(vol[months == m].sum() / n_years) for m in range(12)]
    pos = float(vol[vol > 0].sum() / n_years); neg = float(vol[vol < 0].sum() / n_years)
    return {"net": pos + neg, "gross": pos - neg, "positive": pos, "negative": neg,
            "per_year": per_year, "std_annual_net": float(np.std(full, ddof=1)) if len(full) > 1 else float("nan"),
            "monthly_net": monthly, "years": n_years}


def closure_depth(hs, te=None, tp=None, time=None, hours_per_year=12.0) -> dict:
    """Hallermeier (1981) closure depth from a nearshore Hs series: He = Hs exceeded
    ``hours_per_year`` hours a year, Te its period (energy period if given, else Tp)."""
    hs = np.asarray(hs, float)
    ok = np.isfinite(hs)
    n_years = None
    if time is not None:
        t = np.asarray(time, "datetime64[h]")
        dt = float(np.median(np.diff(t).astype(float)))
        n_years = len(t) * dt / 8766.0
        frac = hours_per_year / 8766.0
    else:
        frac = hours_per_year / 8766.0
    he = float(np.quantile(hs[ok], 1 - frac))
    per = te if te is not None else tp
    per = np.asarray(per, float)
    sel = ok & (hs >= he)
    T = float(np.nanmedian(per[sel])) if sel.any() else float(np.nanmedian(per))
    dc = 2.28 * he - 68.5 * he ** 2 / (G * T ** 2)
    dc_birk = 1.75 * he - 57.9 * he ** 2 / (G * T ** 2)
    dc_birk_simple = 1.57 * he
    return {
        "He": he, "Te": T, "Dc": dc,
        "Dc_hallermeier": dc,
        "Dc_birkemeier": dc_birk,
        "Dc_birkemeier_simple": dc_birk_simple,
        "hours_per_year": hours_per_year, "years": n_years,
    }


def smooth_along(v, window=3):
    """Running mean over ``window`` stations (odd; ends use the stations they have)."""
    v = np.asarray(v, float)
    if window <= 1 or len(v) < 3:
        return v.copy()
    h = window // 2
    return np.array([np.mean(v[max(0, i - h):i + h + 1]) for i in range(len(v))])


def shoreline_change(chainage, q_net, dc, berm=GUESS["berm_height"], smooth=1, normals=None,
                     max_turn=30.0) -> dict:
    """One-line shoreline change from the net annual transport at the stations.

    ``chainage`` (m), ``q_net`` (m3/yr, positive towards higher chainage) and ``dc`` (closure
    depth, m; one value or one per station). ``smooth`` > 1 takes a running mean of Q over
    that many stations first (the drift at one station follows the local coast angle, which
    a coarse bathymetry gets only roughly). Segments where the coast turns by more than
    ``max_turn`` degrees between the two stations (headlands, river mouths, moles; needs
    ``normals``) are flagged: one-line theory does not hold across them. Returns the
    gradient dQ/dx (m3/m/yr), the rate dy/dt (m/yr, + = accretion, seaward) at the midpoints
    and the ``turn`` flags."""
    x = np.asarray(chainage, float); q = smooth_along(q_net, smooth)
    dc = np.broadcast_to(np.asarray(dc, float), x.shape)
    xm = 0.5 * (x[1:] + x[:-1])
    dq = np.diff(q) / np.diff(x)
    d = 0.5 * (dc[1:] + dc[:-1]) + berm
    turn = np.zeros(len(xm), bool)
    if normals is not None:
        nrm = np.asarray(normals, float)
        turn = np.abs((np.diff(nrm) + 180) % 360 - 180) > max_turn
    return {"x_mid": xm, "dqdx": dq, "rate": -dq / d, "active_height": d, "q_smoothed": q, "turn": turn}


def hotspots(names, x_mid, rate, threshold=1.0, turn=None, top=None) -> list[dict]:
    """Segments whose one-line shoreline change rate exceeds ``threshold`` m/yr, largest first,
    leaving out segments flagged in ``turn`` (the coast turns sharply there)."""
    out = []
    for i, r in enumerate(np.asarray(rate, float)):
        if turn is not None and turn[i]:
            continue
        if np.isfinite(r) and abs(r) >= threshold:
            out.append({"segment": f"{names[i]}-{names[i + 1]}", "x_mid": float(x_mid[i]), "rate_m_per_yr": float(r),
                        "kind": "erosion" if r < 0 else "accretion"})
    out.sort(key=lambda d: -abs(d["rate_m_per_yr"]))
    return out[:top] if top else out


# --------------------------------------------------------------------------- active profile, equilibrium & storm erosion

def settling_velocity(d50_mm: float, *, rho_s: float = RHO_S, rho: float = RHO, nu: float = 1.05e-6) -> float:
    """Fall velocity w_s (m/s) of natural quartz sand (Ferguson & Church 2004, C1=18, C2=1.0)."""
    d = max(float(d50_mm) / 1000.0, 1e-6)
    R = (float(rho_s) - float(rho)) / float(rho)
    return float((R * G * d ** 2) / (18.0 * float(nu) + math.sqrt(0.75 * 1.0 * R * G * d ** 3)))


def dean_profile(d50_mm: float, dc: float, *, n_points: int = 50) -> dict:
    """Dean (1977, 1991) equilibrium beach profile h(x) = A * x^(2/3) to closure depth ``dc``.

    Uses ``A = 0.067 * (w_s_cm_s)^0.44`` (m^(1/3), Dean 1987/1991) with settling velocity
    from Ferguson & Church (2004).
    """
    ws = settling_velocity(d50_mm)
    A = 0.067 * ((ws * 100.0) ** 0.44)
    dc_f = max(float(dc), 0.1)
    width = (dc_f / A) ** 1.5
    x = np.linspace(0.0, width, max(int(n_points), 5))
    h = A * (x ** (2.0 / 3.0))
    return {
        "d50_mm": float(d50_mm),
        "ws_m_s": round(ws, 4),
        "dean_A": round(A, 4),
        "closure_depth_m": round(dc_f, 3),
        "active_width_m": round(width, 1),
        "mean_slope": round(dc_f / max(width, 1e-6), 5),
        "x_m": [round(float(v), 2) for v in x],
        "depth_m": [round(float(v), 3) for v in h],
    }


def equilibrium_orientation(
    hs,
    tp,
    direction,
    depth: float,
    *,
    current_normal: float | None = None,
    formula: str = "kamphuis",
    slope: float = GUESS["beach_slope"],
    d50_mm: float = GUESS["d50_mm"],
    step_deg: float = 2.0,
) -> dict:
    """Sweep candidate shore-normal bearings to find the zero-net-drift equilibrium orientation.

    Returns the transport curve ``Q(normal)`` (m3/yr) and all zero-crossing roots classified
    as ``stable`` (waves approach head-on; ``dQ/d(normal) > 0``) or ``unstable``. Bearings
    without any transport (no wave reaches a shore facing that way) are not roots.
    """
    hs_a = np.asarray(hs, dtype=float)
    tp_a = np.asarray(tp, dtype=float)
    dr_a = np.asarray(direction, dtype=float) % 360.0
    ok = np.isfinite(hs_a) & np.isfinite(tp_a) & np.isfinite(dr_a) & (hs_a > 0) & (tp_a > 0)
    hs_a, tp_a, dr_a = hs_a[ok], tp_a[ok], dr_a[ok]
    if hs_a.size == 0:
        raise ValueError("equilibrium_orientation received no finite wave samples")

    bearings = np.arange(0.0, 360.0, float(step_deg))
    q_yr = np.empty(bearings.size, dtype=float)
    for i, bn in enumerate(bearings):
        tr = transport(hs_a, tp_a, dr_a, float(depth), float(bn), slope=slope, d50_mm=d50_mm)
        q_yr[i] = float(np.mean(tr[formula])) * SEC_PER_YEAR

    roots = []
    n = bearings.size
    for i in range(n):
        q0, q1 = float(q_yr[i]), float(q_yr[(i + 1) % n])
        span = 1
        if q1 == 0.0:                       # a single sample exactly on the root
            q1, span = float(q_yr[(i + 2) % n]), 2
        if q0 * q1 < 0.0:
            b_root = (float(bearings[i]) + span * float(step_deg) * -q0 / (q1 - q0)) % 360.0
            dq = (q1 - q0) / (span * float(step_deg))
            roots.append({
                "normal_deg": round(b_root, 1),
                "stability": "stable" if dq > 0 else "unstable",
                "dq_dtheta_m3_yr_deg": round(dq, 1),
            })

    stable_roots = [r for r in roots if r["stability"] == "stable"]
    primary = None
    if stable_roots:
        if current_normal is not None:
            primary = min(stable_roots, key=lambda r: abs(((r["normal_deg"] - current_normal + 180) % 360) - 180))
        else:
            primary = max(stable_roots, key=lambda r: r["dq_dtheta_m3_yr_deg"])

    offset = None
    if primary is not None and current_normal is not None:
        offset = round(((primary["normal_deg"] - float(current_normal) + 180.0) % 360.0) - 180.0, 1)

    return {
        "formula": formula,
        "current_normal_deg": float(current_normal) if current_normal is not None else None,
        "equilibrium_normal_deg": primary["normal_deg"] if primary else None,
        "offset_from_current_deg": offset,
        "roots": roots,
        "curve": {
            "normal_deg": [round(float(v), 1) for v in bearings],
            "q_net_m3_yr": [round(float(v), 1) for v in q_yr],
        },
    }


def storm_erosion_kriebel_dean(
    hs_off: float,
    tp: float,
    surge: float,
    duration_h: float,
    *,
    d50_mm: float = GUESS["d50_mm"],
    berm_height: float = GUESS["berm_height"],
    beach_slope: float = GUESS["beach_slope"],
    gamma_b: float = GAMMA_B,
    guessed: list[str] | tuple[str, ...] = (),
) -> dict:
    """Empirical cross-shore storm erosion screening (Kriebel & Dean 1993 convolution model).

    For a bermed sandy beach exposed to storm surge ``surge`` (m) of duration ``duration_h`` (h)
    with a ``sin^2(pi*t/T_D)`` hydrograph and offshore storm wave ``(hs_off, tp)``.
    Empirical screening only; process-based dune/beach storm erosion requires **XBeach**.
    """
    H0 = float(hs_off)
    T = float(tp)
    S = float(surge)
    TD = float(duration_h)
    B = float(berm_height)
    m = float(beach_slope)
    if H0 <= 0 or T <= 0 or S <= 0 or TD <= 0 or B <= 0 or m <= 0:
        raise ValueError("hs_off, tp, surge, duration_h, berm_height, and beach_slope must be positive")

    # Komar & Gaughan (1972) breaker height from deep-water Hs
    L0 = G * T ** 2 / (2.0 * math.pi)
    Hb = 0.39 * (G ** 0.2) * ((T * H0 ** 2) ** 0.4)
    hb = Hb / float(gamma_b)

    ws = settling_velocity(d50_mm)
    A = 0.067 * ((ws * 100.0) ** 0.44)
    Wb = (hb / A) ** 1.5

    # Potential equilibrium retreat R_inf (Kriebel & Dean 1993)
    denom = max(B + hb - 0.5 * S, 0.2)
    r_inf = max(0.0, S * max(Wb - hb / m, 0.5 * Wb) / denom)

    # Characteristic erosion timescale T_s (hours; Kriebel & Dean 1993 Eq. 20)
    ts_sec = 320.0 * (Hb ** 1.5) / (math.sqrt(G) * (A ** 3)) / (1.0 + hb / B + m * Wb / max(hb, 0.1))
    ts_h = max(ts_sec / 3600.0, 0.5)

    # Exact step integration of dR/dt = (R_inf * sin^2(pi*t/T_D) - R) / T_s over [0, T_D]
    n_steps = 400
    dt = TD / n_steps
    R = 0.0
    r_max = 0.0
    t_peak = 0.0
    decay = math.exp(-dt / ts_h)
    for k in range(n_steps):
        tm = (k + 0.5) * dt
        forcing = r_inf * (math.sin(math.pi * tm / TD) ** 2)
        R = R * decay + forcing * (1.0 - decay)
        if R > r_max:
            r_max = R
            t_peak = (k + 1) * dt

    eroded_vol = r_max * (B + hb)
    from .standards import standards_meta
    return {
        "inputs": {
            "hs_off_m": round(H0, 3), "tp_s": round(T, 2), "surge_m": round(S, 3),
            "duration_h": round(TD, 2), "d50_mm": float(d50_mm),
            "berm_height_m": round(B, 3), "beach_slope": round(m, 4),
        },
        "breaking": {"hb_m": round(Hb, 3), "depth_b_m": round(hb, 3), "surf_width_m": round(Wb, 1)},
        "dean_A": round(A, 4),
        "timescale_ts_h": round(ts_h, 2),
        "r_inf_m": round(r_inf, 2),
        "r_max_m": round(r_max, 2),
        "response_ratio": round(r_max / max(r_inf, 1e-9), 3),
        "time_of_max_h": round(t_peak, 2),
        "eroded_volume_m3_per_m": round(eroded_vol, 1),
        "standards_meta": standards_meta(
            workflow="storm_erosion_screening",
            standards=["USACE EM 1110-2-1100 Part III Ch. III-3"],
            guessed_inputs=list(guessed),
            defaulted_inputs=[f"gamma_b={gamma_b:g}", "hydrograph=sin2"],
            caveats=[
                "Kriebel & Dean (1993) is an empirical equilibrium screening model for sandy "
                "bermed beaches; process-based dune erosion and overwash require XBeach."
            ],
        ),
    }
