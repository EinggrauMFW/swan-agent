"""Reference solutions for the coastal features (obstacles, diffraction, wave setup).

Used by ``scripts/validate_coastal.py`` and the tests. numpy only (scipy for the Fresnel
integrals when it is installed, otherwise a series/asymptotic fallback).

- ``fresnel_kd``: diffraction coefficient behind the tip of a long absorbing breakwater
  (Fresnel half-plane solution, the far-field form of Sommerfeld's solution), averaged
  over a JONSWAP spectrum and a narrow directional spread like Goda's random-wave
  diffraction diagrams.
- ``bj_setup_1d``: wave height and setup across a straight beach from the Battjes-Janssen
  (1978) energy balance and the cross-shore momentum balance (Longuet-Higgins and
  Stewart 1964), with SWAN's breaking defaults (alpha 1, gamma 0.73).
- ``transmitted_hs`` / ``reflected_hs``: what a constant transmission or reflection
  coefficient does to Hs right behind or in front of a long obstacle.
"""
from __future__ import annotations

import math

import numpy as np

G = 9.81


def wavenumber(f, h):
    """Linear dispersion: k for frequency f (Hz) at depth h (m), arrays allowed."""
    w = 2 * np.pi * np.asarray(f, float)
    h = np.asarray(h, float)
    k = w * w / G / np.sqrt(np.tanh(w * w * np.maximum(h, 1e-6) / G))     # Eckart start
    for _ in range(30):
        th = np.tanh(k * h)
        fk = G * k * th - w * w
        dk = G * th + G * k * h * (1 - th * th)
        k = k - fk / dk
    return k


def group_velocity(f, h):
    k = wavenumber(f, h)
    kh = k * np.asarray(h, float)
    n = 0.5 * (1 + 2 * kh / np.sinh(2 * kh))
    return n * 2 * np.pi * np.asarray(f, float) / k, n


def _fresnel(x):
    try:
        from scipy.special import fresnel
        S, C = fresnel(x)
        return C, S
    except ImportError:              # trapezoid on a fine grid: fine for |x| < 10
        x = np.asarray(x, float)
        t = np.linspace(0, 1, 2001)
        tt = t[None, :] * x.reshape(-1, 1)
        C = np.trapezoid(np.cos(np.pi * tt ** 2 / 2), tt, axis=1).reshape(x.shape)
        S = np.trapezoid(np.sin(np.pi * tt ** 2 / 2), tt, axis=1).reshape(x.shape)
        return C, S


def fresnel_amp(w):
    """|F| of the Fresnel half-plane: 0 deep in the shadow, 0.5 on the shadow line, -> 1
    in the open (with the familiar ripples)."""
    C, S = _fresnel(w)
    return np.sqrt(((C + 0.5) ** 2 + (S + 0.5) ** 2) / 2)


def jonswap(f, tp, gamma=3.3):
    fp = 1.0 / tp
    sig = np.where(f <= fp, 0.07, 0.09)
    return f ** -5 * np.exp(-1.25 * (fp / f) ** 4) * gamma ** np.exp(-((f - fp) ** 2) / (2 * sig ** 2 * fp ** 2))


def fresnel_kd(x, y, tip, going_to, depth, tp, spread=10.0, gamma=3.3, open_side=+1,
               nf=40, nd=31):
    """Random-wave diffraction coefficient Kd = Hs/Hs_incident behind a semi-infinite
    absorbing breakwater.

    x, y        points (m), arrays
    tip         (x, y) of the breakwater tip
    going_to    mean propagation direction, degrees counter-clockwise from +x
    depth       constant depth (m)
    tp          peak period (s); JONSWAP spectrum with ``gamma``
    spread      directional spread (deg, one standard deviation, Gaussian)
    open_side   +1 when the gap (no breakwater) lies to the left of the propagation
                direction, -1 when to the right
    Points in front of the breakwater line (behind the tip in the propagation sense) get 1.
    """
    x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
    fp = 1 / tp
    f = np.linspace(0.6 * fp, 2.5 * fp, nf)
    Ef = jonswap(f, tp, gamma)
    th = np.linspace(-2.5 * spread, 2.5 * spread, nd)
    Dth = np.exp(-0.5 * (th / spread) ** 2)
    W = Ef[:, None] * Dth[None, :]
    W /= W.sum()
    rx, ry = x - tip[0], y - tip[1]
    acc = np.zeros(x.shape)
    k = wavenumber(f, depth)
    for j, dth in enumerate(th):
        a = math.radians(going_to + dth)
        px, py = math.cos(a), math.sin(a)
        d = rx * px + ry * py                    # distance behind the tip along the rays
        u = open_side * (-rx * py + ry * px)     # sideways, positive towards the open side
        for i, kk in enumerate(k):
            lam = 2 * np.pi / kk
            with np.errstate(divide="ignore", invalid="ignore"):
                wv = u * np.sqrt(2 / (lam * np.maximum(d, 1e-9)))
            amp = np.where(d > 0, fresnel_amp(wv), 1.0)
            acc += W[i, j] * amp ** 2
    return np.sqrt(acc)


def bj_setup_1d(x, h, hs0, tp, alpha=1.0, gamma=0.73, tm01=None, with_setup=True):
    """Hs and setup across a beach for normally incident random waves.

    x, h   cross-shore positions (increasing towards the shore) and still-water depth
    hs0    Hs at x[0]; tp the peak period (the dissipation uses Tm01 ~ tp/1.2 unless given)
    Returns (hs, setup); both NaN where the total depth is below 5 cm.
    Battjes-Janssen 1978 with Hmax = gamma * depth (SWAN's BREAKING CONSTANT defaults);
    setup from dSxx/dx = -rho g (h + eta) deta/dx, setup 0 at x[0]."""
    x, h = np.asarray(x, float), np.asarray(h, float)
    tm = tm01 or tp / 1.2
    fm = 1 / tm
    hrms = np.full(x.size, np.nan)
    eta = np.zeros(x.size)
    for _ in range(8 if with_setup else 1):
        hrms[:] = np.nan
        d = h + eta
        cg, n = group_velocity(fm, np.maximum(d, 0.05))
        e = (hs0 / math.sqrt(2)) ** 2 / 8                     # E / (rho g), Hrms = Hs / sqrt 2
        flux = e * cg[0]
        hrms[0] = hs0 / math.sqrt(2)
        for i in range(1, x.size):
            if d[i] < 0.05:
                break
            dx = x[i] - x[i - 1]
            # two half steps (Heun) for the dissipation
            def diss(ee, dd):
                hr = math.sqrt(8 * ee)
                hm = gamma * dd
                b = (hr / hm) ** 2 if hm > 0 else 1e9
                if b >= 1:
                    qb = 1.0
                else:
                    qb = 0.5
                    for _ in range(60):                       # (1 - Qb) / ln Qb = -b
                        qb = max(1e-12, min(1 - 1e-12, math.exp((qb - 1) / b)))
                return alpha / 4 * fm * qb * hm * hm
            e0 = flux / cg[i - 1]
            f1 = flux - dx * diss(e0, d[i - 1])
            e1 = max(f1, 0) / cg[i]
            flux = flux - dx * 0.5 * (diss(e0, d[i - 1]) + diss(e1, d[i]))
            flux = max(flux, 0.0)
            hrms[i] = math.sqrt(8 * flux / cg[i])
        if not with_setup:
            break
        E = hrms ** 2 / 8
        sxx = E * (2 * n - 0.5)
        new = np.zeros(x.size)
        for i in range(1, x.size):
            if not np.isfinite(sxx[i]):
                new[i:] = np.nan
                break
            dd = h[i] + new[i - 1]
            new[i] = new[i - 1] - (sxx[i] - sxx[i - 1]) / max(dd, 0.05)
        eta = np.where(np.isfinite(new), new, eta)
    hs = hrms * math.sqrt(2)
    eta = np.where(np.isfinite(hs), eta, np.nan)
    return hs, eta


def transmitted_hs(hs_in: float, trans: float) -> float:
    return hs_in * trans


def transmitted_hs_1d(freqs, e_1d, kt) -> float:
    """Transmitted Hs from a 1D variance density spectrum E(f) [m^2/Hz] and Kt(f)."""
    f = np.asarray(freqs, float)
    e = np.nan_to_num(np.asarray(e_1d, float))
    k = np.asarray(kt, float)
    if f.ndim != 1 or e.shape != f.shape or k.shape != f.shape:
        raise ValueError("freqs, e_1d and kt must be 1D arrays with matching length")
    order = np.argsort(f)
    m0 = float(np.trapezoid((k[order] ** 2) * e[order], f[order]))
    return 4.0 * math.sqrt(max(0.0, m0))


def transmitted_hs_2d(freqs, dirs, e_2d, kt_2d) -> float:
    """Transmitted Hs from a 2D variance density spectrum E(dir, f) [m^2/Hz/deg] and Kt(dir, f)."""
    f = np.asarray(freqs, float)
    d = np.asarray(dirs, float)
    e = np.nan_to_num(np.asarray(e_2d, float))
    k = np.asarray(kt_2d, float)
    if f.ndim != 1 or d.ndim != 1 or e.shape != (len(d), len(f)) or k.shape != (len(d), len(f)):
        raise ValueError("e_2d and kt_2d must have shape (len(dirs), len(freqs))")
    weighted = (k ** 2) * e
    if len(d) >= 2:
        d_mod = np.sort(np.mod(d, 360.0))
        gaps = np.r_[np.diff(d_mod), 360.0 - d_mod[-1] + d_mod[0]]
        if np.allclose(gaps, 360.0 / len(d), atol=1e-2):
            e_1d = np.sum(weighted, axis=0) * (360.0 / len(d))
        else:
            d_unw = np.rad2deg(np.unwrap(np.deg2rad(d)))
            d_ord = np.argsort(d_unw)
            e_1d = np.trapezoid(weighted[d_ord], d_unw[d_ord], axis=0)
    else:
        e_1d = weighted[0]
    f_ord = np.argsort(f)
    m0 = float(np.trapezoid(e_1d[f_ord], f[f_ord]))
    return 4.0 * math.sqrt(max(0.0, m0))


def reflected_hs(hs_in: float, refl: float) -> float:
    """Hs in front of a long reflecting obstacle: incident and reflected energy add."""
    return hs_in * math.sqrt(1 + refl ** 2)


# ---------------------------------------------------------------------------
# checks on a finished run
# ---------------------------------------------------------------------------
def map_fields(tab, quantity="HS", frame_args=None):
    """(x, y, field) of a map table on a regular unrotated grid, the cell-wise maximum over
    time for time-varying runs; None if the table is not such a map. ``frame_args`` (the
    FRAME command's numbers: x0 y0 angle lx ly mx my) rebuild the coordinates when the
    table's XP/YP are rounded too coarsely (SWAN writes lon/lat with 3 decimals)."""
    if not (tab.has("XP") and tab.has("YP") and tab.has(quantity)):
        return None
    try:
        v = [float(a) for a in (frame_args or [])][:7]
    except ValueError:
        v = []
    if len(v) == 7 and abs(v[2]) < 1e-9:
        mx, my = int(v[5]), int(v[6])
        n = (mx + 1) * (my + 1)
        rows = tab.data.shape[0]
        if rows % n == 0:
            q = tab[quantity].reshape(rows // n, my + 1, mx + 1)
            with np.errstate(all="ignore"):
                f = np.where(np.isfinite(q).any(axis=0), np.nanmax(np.where(np.isfinite(q), q, -np.inf), axis=0), np.nan)
            return v[0] + np.arange(mx + 1) * v[3] / mx, v[1] + np.arange(my + 1) * v[4] / my, f
    xs = np.round(tab["XP"], 6)
    ys = np.round(tab["YP"], 6)
    if tab.has("TIME"):
        t = tab["TIME"]
        n0 = int(np.sum(t == t[0]))
        xs, ys = xs[:n0], ys[:n0]
        nt = tab.data.shape[0] // n0
        v = tab[quantity][:nt * n0].reshape(nt, n0)
        with np.errstate(all="ignore"):
            v = np.where(np.isfinite(v).any(axis=0), np.nanmax(np.where(np.isfinite(v), v, -np.inf), axis=0), np.nan)
    else:
        v = tab[quantity]
    ux, uy = np.unique(xs), np.unique(ys)
    if ux.size * uy.size != xs.size:
        return None
    ix, iy = np.searchsorted(ux, xs), np.searchsorted(uy, ys)
    f = np.full((uy.size, ux.size), np.nan)
    f[iy, ix] = v
    return ux, uy, f


def obstacle_sides(x, y, hs, line, offset_cells=1.5, samples=12):
    """Median Hs a little to the left and to the right of an obstacle line (looking from
    its first to its last corner), from the map grid (x, y, hs). Returns (left, right, n)."""
    dx = float(np.median(np.diff(x))) if x.size > 1 else 1.0
    dy = float(np.median(np.diff(y))) if y.size > 1 else 1.0
    off = offset_cells * max(dx, dy)
    left, right = [], []
    pts = np.asarray(line, float)
    for a, b in zip(pts[:-1], pts[1:]):
        seg = b - a
        L = float(np.hypot(*seg))
        if L == 0:
            continue
        nrm = np.array([-seg[1], seg[0]]) / L              # left normal
        for t in (np.arange(samples) + 0.5) / samples:
            p = a + t * seg
            for sgn, acc in ((1, left), (-1, right)):
                q = p + sgn * off * nrm
                if not (x[0] <= q[0] <= x[-1] and y[0] <= q[1] <= y[-1]):
                    continue
                i = int(np.clip(np.rint((q[0] - x[0]) / dx), 0, x.size - 1))
                j = int(np.clip(np.rint((q[1] - y[0]) / dy), 0, y.size - 1))
                acc.append(hs[j, i])
    lv, rv = np.array(left, float), np.array(right, float)
    lm = float(np.nanmedian(lv)) if np.isfinite(lv).any() else math.nan
    rm = float(np.nanmedian(rv)) if np.isfinite(rv).any() else math.nan
    return lm, rm, int(min(np.isfinite(lv).sum(), np.isfinite(rv).sum()))


def map_points(tab, quantity="HS"):
    """(x, y, field) of any map table as scattered points (mesh vertices, rotated or
    curvilinear grid), the maximum over time for time-varying runs; None without XP/YP."""
    if not (tab.has("XP") and tab.has("YP") and tab.has(quantity)):
        return None
    n = int(np.sum(tab["TIME"] == tab["TIME"][0])) if tab.has("TIME") else tab.data.shape[0]
    nt = tab.data.shape[0] // n
    q = tab[quantity][:nt * n].reshape(nt, n)
    f = np.where(np.isfinite(q), q, -np.inf).max(axis=0)
    return tab["XP"][:n], tab["YP"][:n], np.where(np.isfinite(f), f, np.nan)


def triangle_nodes(path):
    """(x, y) of a Triangle ``.node`` file (full precision; a table rounds lon/lat to 3 decimals)."""
    rows = [ln.split() for ln in open(path, encoding="utf-8") if ln.strip() and not ln.lstrip().startswith("#")]
    n = int(rows[0][0])
    xy = np.array([[float(r[1]), float(r[2])] for r in rows[1:n + 1]])
    return xy[:, 0], xy[:, 1]


def obstacle_sides_scattered(x, y, hs, line, offset_cells=1.5, samples=12, xscale=1.0):
    """``obstacle_sides`` for scattered map points: next to each sample of the line, the point
    nearest to ``offset_cells`` local spacings to the left and to the right. ``xscale``:
    length of an x unit in y units (cos(lat) for lon/lat)."""
    x, y, hs = np.asarray(x, float) * xscale, np.asarray(y, float), np.asarray(hs, float)
    left, right = [], []
    pts = np.asarray(line, float) * [xscale, 1.0]
    for a, b in zip(pts[:-1], pts[1:]):
        seg = b - a
        L = float(np.hypot(*seg))
        if L == 0:
            continue
        nrm = np.array([-seg[1], seg[0]]) / L              # left normal
        side = (x - a[0]) * nrm[0] + (y - a[1]) * nrm[1]
        for t in (np.arange(samples) + 0.5) / samples:
            p = a + t * seg
            near = np.argsort(np.hypot(x - p[0], y - p[1]))[:6]
            gaps = []
            for i in near:                                   # spacing of the points around p
                d = np.hypot(x - x[i], y - y[i])
                gaps.append(np.min(d[d > 0], initial=np.inf))
            h = float(np.median(gaps))
            for sgn, acc in ((1, left), (-1, right)):
                q = p + sgn * offset_cells * h * nrm
                d = np.where(sgn * side > 0.25 * h, np.hypot(x - q[0], y - q[1]), np.inf)
                i = int(np.argmin(d))
                if d[i] <= 1.5 * h:
                    acc.append(hs[i])
    lv, rv = np.array(left, float), np.array(right, float)
    lm = float(np.nanmedian(lv)) if np.isfinite(lv).any() else math.nan
    rm = float(np.nanmedian(rv)) if np.isfinite(rv).any() else math.nan
    return lm, rm, int(min(np.isfinite(lv).sum(), np.isfinite(rv).sum()))


def wavelength(T: float, h: float) -> float:
    return float(2 * np.pi / wavenumber(1.0 / T, h))
