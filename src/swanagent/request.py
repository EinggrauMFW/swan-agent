"""Turn a site request (short YAML or dict) into a full swangen spec plus input files.

A request is what Claude writes from a plain-language ask. Minimal example:

    name: beach1
    domain: {origin: [0, 0], length: [4000, 2000], resolution: 50}
    bathymetry: {slope: {start: 20, end: -2, axis: x}}       # 20 m offshore to 2 m above datum
    waves: {hs: 2.0, tp: 10, dir: 270, spread: 25}           # nautical, coming from
    wind: {speed: 12, dir: 260}
    points: [{name: P1, x: 3000, y: 1000}, {name: P2, x: 3500, y: 1000}]
    transects: [{name: T1, start: [0, 1000], end: [4000, 1000], n: 80}]
    map: true

Time-varying run with a nested grid, in lon/lat (see the README for every key):

    coordinates: spherical                                   # domain, points in degrees
    domain: {origin: [105.8, -7.7], length: [1.1, 0.9], resolution_m: 1000}
    bathymetry: {esri: data/gmrt.asc}                        # elevation grid, positive up
    time: {start: 2024-03-08T00:00, end: 2024-03-14T00:00, step: 20 min, output: 1 hr}
    wind: {era5: data/era5.nc}                               # or {series: [{time, speed, dir}, ...]}
    waves: {era5: data/era5.nc, sides: [S, E, W]}            # or {series: [{time, hs, tp, dir}, ...]}
    nests:
      - name: harbour
        domain: {origin: [106.38, -7.13], length: [0.22, 0.19], resolution_m: 150}
        points: [{name: PORT, lon: 106.535, lat: -6.9997}]

Choices the builder makes (all written to ``assumptions`` so the user can see them):
  - SET NAUTICAL, so every direction in and out is "coming from", clockwise from north;
  - boundary sides: every grid side whose outward normal is within 75 deg of the
    incoming wave direction and that is wet along most of its length;
  - spectral grid: full circle, 36 directions (10 deg), 0.03 Hz (or lower for long
    periods) to 1 Hz, about 10% frequency steps;
  - physics preset 'coastal': GEN3 (41.51 default: Van der Westhuysen whitecapping,
    Yan wind input), depth-induced breaking, bottom friction (JONSWAP 0.038), triads
    (41.51 default DCTA); without wind, quadruplets are switched off.
  - time-varying runs: a stationary run at the start time first (time.spinup), outputs
    every hour with a TIME column, the map every 3 h; first-order PROP BSBT when the
    Courant number (deep-water group speed x step / cell) is above ~10, which SWAN 41.51
    needs for its default higher-order scheme;
  - nests: the coarse run writes 2D spectra along the nest outline (NGRID + NESTOUT, hourly
    in time-varying runs); the nested run reads them on all four sides (BOUN NEST) and uses
    the same wind, physics and times. The nest must lie inside the main grid and have cells
    no larger than its cells.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import providers as PV

SIDES = {"N": 0.0, "E": 90.0, "S": 180.0, "W": 270.0}
PRESETS = {
    "coastal": {"gen": {"generation": 3}, "breaking": True, "friction": True, "triad": True},
    "ocean": {"gen": {"generation": 3}},
    "swell": {"gen": {"generation": 3}, "breaking": True, "friction": True, "triad": True},
    "propagation": {"switch_off": ["windgrowth", "quadrupl", "wcapping"]},   # linear propagation only
}
REQUEST_KEYS = {"name", "title", "coordinates", "domain", "bathymetry", "water_level", "currents", "waves",
                "wind", "physics", "points", "transects", "map", "spectrum", "spectra", "numerics", "time", "nests",
                "obstacles", "setup", "diffraction"}
NEST_KEYS = {"name", "domain", "bathymetry", "physics", "points", "transects", "map", "numerics", "spectrum", "spectra",
             "obstacles", "setup", "diffraction", "nests"}
OBSTACLE_KEYS = {"name", "line", "transmission", "crest", "slope", "width", "alpha", "beta", "reflection",
                 "diffuse", "note", "estimated"}
TIME_KEYS = {"start", "end", "step", "output", "map_output", "nest_output", "spinup"}
G = 9.81
M_PER_DEG = 111_320.0


class RequestError(ValueError):
    pass


def _build_curvilinear_grid(dom: dict, spherical: bool = False) -> PV.CurvilinearGrid:
    """Build a CurvilinearGrid from ``domain``: external file, inline X/Y, 4 corners, or stretched box."""
    bad = set(dom) - {"type", "cells", "resolution", "resolution_m", "origin", "length", "angle",
                      "corners", "x", "y", "stretch", "file", "read", "fac", "idla", "nhedf", "nhedvec", "exception"}
    if bad:
        raise RequestError(f"curvilinear domain: unknown keys {sorted(bad)}")
    exc = dom.get("exception")
    rd = dom.get("read")
    fpath = dom.get("file") or (rd.get("file") if isinstance(rd, dict) else None)
    if fpath is not None:
        if "cells" not in dom:
            raise RequestError("curvilinear domain with file/read needs cells: [mx, my]")
        mx, my = [int(v) for v in dom["cells"]]
        ropts = rd if isinstance(rd, dict) else dom
        try:
            g = PV.read_curvilinear_coords(
                fpath, (mx, my),
                fac=float(ropts.get("fac", dom.get("fac", 1.0))),
                idla=int(ropts.get("idla", dom.get("idla", 1))),
                nhedf=int(ropts.get("nhedf", dom.get("nhedf", 0))),
                nhedvec=int(ropts.get("nhedvec", dom.get("nhedvec", 0))),
                exception=exc,
            )
        except (ValueError, FileNotFoundError) as e:
            raise RequestError(f"domain: {e}") from None
    elif "x" in dom and "y" in dom:
        X = np.asarray(dom["x"], float)
        Y = np.asarray(dom["y"], float)
        if X.ndim != 2 or X.shape != Y.shape or X.shape[0] < 2 or X.shape[1] < 2:
            raise RequestError("curvilinear domain.x and domain.y must be 2D arrays of matching shape (>=2x2)")
        if "cells" in dom:
            mx, my = [int(v) for v in dom["cells"]]
            if (my + 1, mx + 1) != X.shape:
                raise RequestError(f"curvilinear domain.cells={[mx, my]} expects shape {(my + 1, mx + 1)}, got {X.shape}")
        g = PV.CurvilinearGrid(X=X, Y=Y, exception=exc)
    elif "corners" in dom:
        pts = dom["corners"]
        if len(pts) != 4:
            raise RequestError("curvilinear domain.corners needs 4 [x, y] vertices [SW, SE, NE, NW]")
        p00, p10, p11, p01 = [np.asarray(p, float) for p in pts]
        ls = float(np.hypot(*(p10 - p00)))
        ln = float(np.hypot(*(p11 - p01)))
        lw = float(np.hypot(*(p01 - p00)))
        le = float(np.hypot(*(p11 - p10)))
        lx_nom, ly_nom = max(ls, ln), max(lw, le)
        if "cells" in dom:
            mx, my = [int(v) for v in dom["cells"]]
        elif "resolution" in dom or "resolution_m" in dom:
            lat = float(np.mean([p[1] for p in (p00, p10, p11, p01)]))
            rx, ry = _res_steps(dom, spherical, lat)
            mx, my = max(1, round(lx_nom / rx)), max(1, round(ly_nom / ry))
        else:
            raise RequestError("curvilinear domain needs cells, resolution, or resolution_m")
        s = dom.get("stretch", [1.0, 1.0])
        sx, sy = (float(s), float(s)) if not isinstance(s, (list, tuple)) else (float(s[0]), float(s[1]))
        xi = _stretch_1d(mx, sx)[None, :]
        eta = _stretch_1d(my, sy)[:, None]
        W00 = (1.0 - xi) * (1.0 - eta)
        W10 = xi * (1.0 - eta)
        W11 = xi * eta
        W01 = (1.0 - xi) * eta
        X = W00 * p00[0] + W10 * p10[0] + W11 * p11[0] + W01 * p01[0]
        Y = W00 * p00[1] + W10 * p10[1] + W11 * p11[1] + W01 * p01[1]
        g = PV.CurvilinearGrid(X=X, Y=Y, exception=exc)
    elif "length" in dom:
        x0, y0 = dom.get("origin", [0, 0])
        lx, ly = dom["length"]
        ang = float(dom.get("angle", 0.0))
        if "cells" in dom:
            mx, my = [int(v) for v in dom["cells"]]
        elif "resolution" in dom or "resolution_m" in dom:
            rx, ry = _res_steps(dom, spherical, y0 + ly / 2)
            mx, my = max(1, round(lx / rx)), max(1, round(ly / ry))
        else:
            raise RequestError("curvilinear domain needs cells, resolution, or resolution_m")
        s = dom.get("stretch", [1.0, 1.0])
        sx, sy = (float(s), float(s)) if not isinstance(s, (list, tuple)) else (float(s[0]), float(s[1]))
        U = _stretch_1d(mx, sx)[None, :] * float(lx)
        V = _stretch_1d(my, sy)[:, None] * float(ly)
        a = math.radians(ang)
        ca, sa = math.cos(a), math.sin(a)
        X = float(x0) + U * ca - V * sa
        Y = float(y0) + U * sa + V * ca
        g = PV.CurvilinearGrid(X=X, Y=Y, exception=exc)
    else:
        raise RequestError("curvilinear domain needs file/read, x+y, corners, or length")

    # Verify CCW positive cell orientation across valid finite cells (SWAN READGRID COOR rule)
    dxi_x, dxi_y = np.diff(g.X[:, :-1], axis=0), np.diff(g.Y[:, :-1], axis=0)
    dxj_x, dxj_y = np.diff(g.X[:-1, :], axis=1), np.diff(g.Y[:-1, :], axis=1)
    det = dxj_x * dxi_y - dxj_y * dxi_x
    fin = np.isfinite(det)
    if not np.any(fin) or float(np.nanmin(det)) <= 0:
        raise RequestError("curvilinear grid has degenerate or inverted (non-CCW) cells")
    return g


def _stretch_1d(n: int, ratio: float) -> np.ndarray:
    """Normalized [0..1] positions with cell-size ratio ``r`` per step (r=1 uniform)."""
    if n < 1 or ratio <= 0:
        raise RequestError(f"invalid curvilinear cells={n} or stretch={ratio}")
    if abs(ratio - 1.0) < 1e-6 or n == 1:
        return np.linspace(0.0, 1.0, n + 1)
    w = ratio ** np.arange(n, dtype=float)
    pos = np.concatenate([[0.0], np.cumsum(w)])
    return pos / pos[-1]


def _res_steps(dom: dict, spherical: bool, lat: float) -> tuple[float, float]:
    if "resolution_m" in dom:
        r = dom["resolution_m"]
        rx, ry = (r, r) if not isinstance(r, (list, tuple)) else r
        if spherical:
            rx, ry = rx / (M_PER_DEG * math.cos(math.radians(lat))), ry / M_PER_DEG
    else:
        r = dom["resolution"]
        rx, ry = (r, r) if not isinstance(r, (list, tuple)) else r
    return float(rx), float(ry)


def _grid(dom: dict, spherical: bool = False):
    typ = str(dom.get("type", "regular")).lower()
    if typ == "curvilinear":
        return _build_curvilinear_grid(dom, spherical)
    if typ != "regular":
        raise RequestError(f"domain.type {dom.get('type')!r} unknown; use regular or curvilinear")
    if "length" not in dom:
        raise RequestError("domain needs length [x, y] (metres; degrees lon/lat when spherical)")
    x0, y0 = dom.get("origin", [0, 0])
    lx, ly = dom["length"]
    if spherical and dom.get("angle", 0):
        raise RequestError("spherical grids must be unrotated (angle 0)")
    if "cells" in dom:
        mx, my = dom["cells"]
    elif "resolution" in dom or "resolution_m" in dom:
        rx, ry = _res_steps(dom, spherical, y0 + ly / 2)
        mx, my = max(1, round(lx / rx)), max(1, round(ly / ry))
    else:
        raise RequestError("domain needs resolution, resolution_m or cells")
    return PV.Grid(float(x0), float(y0), float(lx), float(ly), int(mx), int(my), float(dom.get("angle", 0)))


def _metres(g, spherical: bool) -> tuple[float, float]:
    """Nominal cell size in metres."""
    if not spherical:
        return g.dx, g.dy
    lat = g.center()[1]
    return g.dx * M_PER_DEG * math.cos(math.radians(lat)), g.dy * M_PER_DEG


def _min_metres(g, spherical: bool) -> tuple[float, float]:
    """Smallest cell size in metres (for CFL estimate on stretched grids)."""
    dx, dy = g.min_cell_size() if hasattr(g, "min_cell_size") else (g.dx, g.dy)
    if not spherical:
        return dx, dy
    lat = g.center()[1]
    return dx * M_PER_DEG * math.cos(math.radians(lat)), dy * M_PER_DEG


def _bathy(b: dict, g: PV.Grid) -> PV.Bathymetry:
    if b is None:
        raise RequestError("bathymetry is required")
    if "depth" in b:
        return PV.ConstantDepth(b["depth"])
    if "slope" in b:
        s = b["slope"]
        axis = s.get("axis", "x")
        bx0, by0, bx1, by1 = g.bbox()
        return PV.LinearSlope(s["start"], s["end"], axis, bx0 if axis == "x" else by0,
                              (bx1 - bx0) if axis == "x" else (by1 - by0))
    if "file" in b:
        f = b["file"]
        return PV.BottomFile(f["path"], tuple(f["origin"]), tuple(f["cells"]), tuple(f["spacing"]),
                             f.get("idla", 1), f.get("nhedf", 0), f.get("exception"), f.get("fac", 1.0))
    if "esri" in b:            # ESRI ASCII elevation grid (GMRT GridServer, GEBCO export), lon/lat
        e = b["esri"] if isinstance(b["esri"], dict) else {"path": b["esri"]}
        bad = set(b) - {"esri", "resample", "edits"}
        if bad:
            raise RequestError(f"bathymetry: unknown keys {sorted(bad)} next to esri; allowed resample, edits")
        eg = PV.ElevationGrid.from_esri_ascii(e["path"], int(e.get("stride", 1)))
        if "resample" in b or b.get("edits"):
            return _edited_elevation(eg, b, g)
        return eg
    if "gebco" in b:
        return PV.GEBCO(b["gebco"])
    raise RequestError(f"bathymetry: use depth, slope, file, esri or gebco, not {sorted(b)}")


def _edited_elevation(eg: PV.ElevationGrid, b: dict, g: PV.Grid) -> PV.ElevationGrid:
    """Resample an elevation grid onto a finer lon/lat grid over the computational grid
    (two cells of margin) and apply bathymetry edits (swanagent.bathyedit)."""
    from . import bathyedit as BE
    lon, lat, z = eg.lon, eg.lat, eg.elev
    src = float(np.mean(np.diff(lon)))
    step = float(b.get("resample", min(src, g.dx, g.dy)))
    if not 0 < step <= src * 1.0001:
        raise RequestError(f"bathymetry.resample {step:g}: give a spacing in degrees no coarser than the file's ({src:g})")
    m = 2 * step
    bx0, by0, bx1, by1 = g.bbox()
    box = (bx0 - m, by0 - m, bx1 + m, by1 + m)
    try:
        lo, la, el = BE.resample(lon, lat, z, box, step)
        el, notes = BE.apply(lo, la, el, b.get("edits") or [])
    except (ValueError, KeyError, OSError) as e:
        raise RequestError(f"bathymetry: {e}") from None
    notes.insert(0, f"bathymetry from {Path(eg.source).name} ({src * M_PER_DEG:.0f} m cells) "
                    f"interpolated to {step:g} deg (about {step * M_PER_DEG:.0f} m)")
    return PV.ElevationGrid(lo, la, el, 1, eg.source, notes)


def _side_mid(side: str, g, n: int = 21):
    if getattr(g, "is_curvilinear", False):
        pts = g.side_polyline(side, n_seg=max(1, n - 1))
        return np.array([p[0] for p in pts], float), np.array([p[1] for p in pts], float)
    t = np.linspace(0, 1, n)
    if side == "W":
        x, y = np.full(n, 0.0), t * g.ly
    elif side == "E":
        x, y = np.full(n, g.lx), t * g.ly
    elif side == "S":
        x, y = t * g.lx, np.full(n, 0.0)
    else:
        x, y = t * g.lx, np.full(n, g.ly)
    a = math.radians(g.angle)
    return g.x0 + x * math.cos(a) - y * math.sin(a), g.y0 + x * math.sin(a) + y * math.cos(a)


def _side_azimuth(side: str, g) -> float:
    """Outward normal azimuth (nautical deg, clockwise from north) for a grid side."""
    if getattr(g, "is_curvilinear", False):
        pts = g.side_polyline(side)
        x0, y0 = pts[0]
        x1, y1 = pts[-1]
        dx, dy = x1 - x0, y1 - y0
        return math.degrees(math.atan2(dy, -dx)) % 360.0
    return (SIDES[side] - g.angle) % 360.0


def pick_sides(wave_dir: float, g, bathy: PV.Bathymetry, max_angle=75.0, min_depth=0.5):
    """Sides facing the incoming waves (nautical dir) that are mostly wet."""
    chosen, why = [], []
    for s in SIDES:
        az = _side_azimuth(s, g)
        diff = abs((wave_dir - az + 180) % 360 - 180)
        if diff > max_angle:
            continue
        try:
            d = bathy.depth_at(*_side_mid(s, g))
            wet = float(np.mean(np.asarray(d) > min_depth))
        except NotImplementedError:
            wet = 1.0
        if wet < 0.5:
            why.append(f"side {s} faces the waves but is {100 * (1 - wet):.0f}% dry: no boundary there")
            continue
        chosen.append(s)
    if not chosen:
        raise RequestError(f"no wet grid side faces waves from {wave_dir} deg")
    return chosen, why


def _spectrum(waves: dict | None, over: dict | None):
    tp = (waves or {}).get("tp", 10.0)
    flow = min(0.03, round(0.5 / tp, 4))
    fhigh = 1.0
    msc = int(round(math.log(fhigh / flow) / math.log(1.1)))
    sp = {"circle": True, "mdc": 36, "flow": flow, "fhigh": fhigh, "msc": msc}
    sp.update(over or {})
    return sp


# ---------------------------------------------------------------- time
def _timing(t: dict | None, notes: list[str]) -> dict | None:
    """Normalise the request's ``time`` block (None = stationary run)."""
    if not t:
        return None
    bad = set(t) - TIME_KEYS
    if bad:
        raise RequestError(f"unknown time keys {sorted(bad)}; allowed {sorted(TIME_KEYS)}")
    if "start" not in t or "end" not in t:
        raise RequestError("time needs start and end (ISO, e.g. 2024-03-08T00:00)")
    try:
        t0, t1 = PV.parse_time(t["start"]), PV.parse_time(t["end"])
        step = PV.parse_duration(t.get("step", "10 min"))
        out = PV.parse_duration(t.get("output", "1 hr"))
        mout = PV.parse_duration(t.get("map_output", f"{max(out, 3 * 3600):g} s"))
        nout = PV.parse_duration(t.get("nest_output", f"{out:g} s"))
    except ValueError as e:
        raise RequestError(f"time: {e}") from None
    if t1 <= t0:
        raise RequestError("time.end must be after time.start")
    if step <= 0 or (t1 - t0).total_seconds() < step:
        raise RequestError("time.step must be positive and shorter than the run")
    if "step" not in t:
        notes.append("time step 10 min (time.step not given)")
    if "map_output" not in t:
        notes.append(f"map written every {mout / 3600:g} h (time.map_output) to keep the file small")
    return {"start": t0, "end": t1, "step": step, "output": out, "map_output": mout, "nest_output": nout,
            "spinup": bool(t.get("spinup", True))}


def _out_times(tm: dict | None, key: str) -> dict:
    if not tm:
        return {}
    v, u = PV.swan_step(tm[key])
    return {"output": {"start": PV.swan_time(tm["start"]), "step": v, "unit": u}}


# ---------------------------------------------------------------- providers from the request
def _wind(w: dict, g: PV.Grid, tm: dict | None) -> PV.Wind:
    if "speed" in w:
        return PV.ConstantWind(w["speed"], w["dir"])
    if "series" in w:
        if not tm:
            raise RequestError("wind.series needs a time block (time-varying run)")
        return PV.UniformWindSeries(w["series"], g, tm["start"], tm["end"])
    if "era5" in w:
        if not tm:
            raise RequestError("wind.era5 needs a time block (time-varying run)")
        return PV.ERA5WindFile(str(w["era5"]), tm["start"].isoformat(), tm["end"].isoformat())
    raise RequestError(f"wind: use speed+dir, series or era5, not {sorted(w)}")


def _wind_spec(w: dict, g: PV.Grid, tm, folder, stem, spec):
    try:
        frag = _wind(w, g, tm).spec(folder, stem)
    except ValueError as e:
        raise RequestError(f"wind: {e}") from None
    spec["inputs"] += frag.pop("inputs_extra", [])
    spec.update(frag)


def _waves(wv: dict, g: PV.Grid, tm: dict | None, coords: str):
    """Return (boundary provider, direction for side choice or None)."""
    if "file" in wv:
        return PV.SpectrumFile(wv["file"], wv.get("seq", 1)), wv.get("dir")
    if "series" in wv:
        if not tm:
            raise RequestError("waves.series needs a time block (time-varying run)")
        bp = PV.TPARSeries(wv["series"], wv.get("spread", 25.0), wv.get("gamma", 3.3), tm["start"], tm["end"])
        try:
            return bp, wv.get("dir", bp.mean_dir())
        except ValueError as e:
            raise RequestError(f"waves.series: {e}") from None
    if "era5" in wv:
        if not tm:
            raise RequestError("waves.era5 needs a time block (time-varying run)")
        if coords != "spherical":
            raise RequestError("waves.era5 needs coordinates: spherical")
        bp = PV.ERA5BoundaryTPAR(str(wv["era5"]), g, float(wv.get("spacing", 0.25)),
                                 tm["start"].isoformat(), tm["end"].isoformat())
        return bp, wv.get("dir") if "dir" in wv else (bp.mean_dir() if wv.get("sides", "auto") == "auto" else None)
    if "era5_spectra" in wv:
        if not tm:
            raise RequestError("waves.era5_spectra needs a time block (time-varying run)")
        if coords != "spherical":
            raise RequestError("waves.era5_spectra needs coordinates: spherical")
        from .era5spec import ERA5SpectraBoundary
        bp = ERA5SpectraBoundary(str(wv["era5_spectra"]), g, float(wv.get("spacing", 0.25)),
                                 tm["start"].isoformat(), tm["end"].isoformat())
        try:
            return bp, wv.get("dir") if "dir" in wv else (bp.mean_dir() if wv.get("sides", "auto") == "auto" else None)
        except (ValueError, FileNotFoundError) as e:
            raise RequestError(f"waves.era5_spectra: {e}") from None
    if "hs" in wv:
        return PV.ParametricWaves(wv["hs"], wv["tp"], wv["dir"], wv.get("spread", 25.0), wv.get("gamma", 3.3)), wv["dir"]
    raise RequestError(f"waves: use hs/tp/dir, file, series, era5 or era5_spectra, not {sorted(wv)}")


def _tp_max(wv: dict | None) -> float:
    if not wv:
        return 8.0
    if "tp" in wv:
        return float(wv["tp"])
    if isinstance(wv.get("series"), list):
        return max(float(r["tp"]) for r in wv["series"])
    return 15.0           # files / ERA5: assume long swell


def _spectrum(waves: dict | None, over: dict | None):
    tp = _tp_max(waves)
    flow = min(0.03, round(0.5 / tp, 4))
    fhigh = 1.0
    msc = int(round(math.log(fhigh / flow) / math.log(1.1)))
    sp = {"circle": True, "mdc": 36, "flow": flow, "fhigh": fhigh, "msc": msc}
    sp.update(over or {})
    return sp


def _point_in(g, x, y) -> bool:
    if not getattr(g, "is_curvilinear", False):
        u, v = g.to_local(float(x), float(y))
        eps = 1e-6 * max(g.lx, g.ly, 1.0)
        return -eps <= u <= g.lx + eps and -eps <= v <= g.ly + eps
    bx0, by0, bx1, by1 = g.bbox()
    eps = 1e-6 * max(bx1 - bx0, by1 - by0, 1.0)
    fx, fy = float(x), float(y)
    if not (bx0 - eps <= fx <= bx1 + eps and by0 - eps <= fy <= by1 + eps):
        return False
    X, Y = g.coords_2d()
    ny, nx = X.shape
    a_j, a_i = np.meshgrid(np.arange(ny - 1), np.arange(nx - 1), indexing="ij")
    j0, i0 = a_j.ravel(), a_i.ravel()
    t1 = np.column_stack([j0 * nx + i0, j0 * nx + i0 + 1, (j0 + 1) * nx + i0 + 1])
    t2 = np.column_stack([j0 * nx + i0, (j0 + 1) * nx + i0 + 1, (j0 + 1) * nx + i0])
    tris = np.vstack([t1, t2])
    xf, yf = X.ravel(), Y.ravel()
    fin = np.isfinite(xf) & np.isfinite(yf)
    tris = tris[np.all(fin[tris], axis=1)]
    if tris.size == 0:
        return False
    tx, ty = xf[tris], yf[tris]
    den = (ty[:, 1] - ty[:, 2]) * (tx[:, 0] - tx[:, 2]) + (tx[:, 2] - tx[:, 1]) * (ty[:, 0] - ty[:, 2])
    ok = np.abs(den) > 1e-18
    tx, ty, den = tx[ok], ty[ok], den[ok]
    if den.size == 0:
        return False
    w0 = ((ty[:, 1] - ty[:, 2]) * (fx - tx[:, 2]) + (tx[:, 2] - tx[:, 1]) * (fy - ty[:, 2])) / den
    w1 = ((ty[:, 2] - ty[:, 0]) * (fx - tx[:, 2]) + (tx[:, 0] - tx[:, 2]) * (fy - ty[:, 2])) / den
    w2 = 1.0 - w0 - w1
    return bool(np.any((w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)))


def _inside(child, parent) -> bool:
    pts = child.boundary_points() if getattr(child, "is_curvilinear", False) else child.corners()
    return bool(pts) and all(_point_in(parent, x, y) for x, y in pts)


def _too_coarse(child, parent, tol: float = 1.01) -> bool:
    if not getattr(child, "is_curvilinear", False) and not getattr(parent, "is_curvilinear", False):
        if abs(child.angle - parent.angle) < 1e-6:
            return child.dx > parent.dx * tol or child.dy > parent.dy * tol
        d = math.radians(child.angle - parent.angle)
        px = math.hypot(math.cos(d) * parent.dx, math.sin(d) * parent.dy)
        py = math.hypot(math.sin(d) * parent.dx, math.cos(d) * parent.dy)
        return child.dx > px * tol or child.dy > py * tol
    p_ref = max(parent.dx, parent.dy) * tol
    return child.dx > p_ref or child.dy > p_ref


WL_KEYS = {"level", "offset", "series", "grid", "var", "stofs", "file", "spacing"}


def _water_level(wl, g: PV.Grid, tm: dict | None, coords: str):
    """(constant rise for SET LEVEL, time-varying provider or None) from the request's
    ``water_level``: a number, or {level|offset, series, grid (+var)}. ``stofs`` is turned
    into ``grid`` by build_runs (it downloads once for all grids)."""
    if isinstance(wl, (int, float)) and not isinstance(wl, bool):
        return float(wl), None
    if not isinstance(wl, dict):
        raise RequestError("water_level: give a number (m) or a dict with level, series, grid or stofs")
    bad = set(wl) - WL_KEYS
    if bad:
        raise RequestError(f"water_level: unknown keys {sorted(bad)}; allowed {sorted(WL_KEYS)}")
    lvl = float(wl.get("offset", wl.get("level", 0.0)))
    kinds = [k for k in ("series", "grid") if k in wl]
    if len(kinds) > 1:
        raise RequestError("water_level: give series or grid, not both")
    if not kinds:
        if "level" not in wl and "offset" not in wl:
            raise RequestError("water_level: give level, series, grid or stofs")
        return lvl, None
    if not tm:
        raise RequestError(f"water_level.{kinds[0]} needs a time block (time-varying run); "
                           "for a stationary run give one level")
    t0, t1 = tm["start"].isoformat(), tm["end"].isoformat()
    if "series" in wl:
        return lvl, PV.UniformLevelSeries(wl["series"], g, t0, t1)
    return lvl, PV.GriddedLevelFile(str(wl["grid"]), g, t0, t1, wl.get("var"))


def _resolve_stofs(request: dict, g: PV.Grid, tm: dict | None, folder: Path, notes: list[str]) -> dict:
    """``water_level: {stofs: htp|cwl|swl, file: cache.nc}`` -> {grid: cache.nc}, downloading
    the STOFS-2D-Global levels over the main domain when the cache is missing or too short."""
    wl = request.get("water_level")
    if not (isinstance(wl, dict) and "stofs" in wl):
        return request
    from . import tide
    kind = str(wl["stofs"]).lower()
    if kind not in tide.KINDS:
        raise RequestError(f"water_level.stofs must be one of {sorted(tide.KINDS)}")
    if request.get("coordinates", "cartesian") != "spherical":
        raise RequestError("water_level.stofs needs coordinates: spherical (lon/lat)")
    if not tm:
        raise RequestError("water_level.stofs needs a time block (time-varying run)")
    cache = Path(wl.get("file") or folder / f"stofs_{kind}.nc")
    ok = False
    bx0, by0, bx1, by1 = g.bbox()
    if cache.exists():
        import xarray as xr
        with xr.open_dataset(cache) as ds:
            tv = ds.time.values
            ok = (tv[0] <= np.datetime64(tm["start"]) and tv[-1] >= np.datetime64(tm["end"])
                  and float(ds.lon.min()) <= bx0 and float(ds.lon.max()) >= bx1
                  and float(ds.lat.min()) <= by0 and float(ds.lat.max()) >= by1)
    if not ok:
        try:
            tide.fetch_stofs((bx0, by0, bx1, by1), tm["start"], tm["end"], kind, cache,
                             wl.get("spacing"), log=lambda m: None)
        except Exception as e:      # network, missing days
            raise RequestError(f"water_level.stofs: could not get STOFS-2D-Global {kind}: {e}") from None
        notes.append(f"water level: STOFS-2D-Global {kind} ({tide.KINDS[kind]}) downloaded to {cache}")
    else:
        notes.append(f"water level: STOFS-2D-Global {kind} ({tide.KINDS[kind]}) from {cache}")
    new = dict(request)
    new["water_level"] = {k: v for k, v in wl.items() if k not in ("stofs", "file", "spacing")} | {"grid": str(cache)}
    return new


CURRENT_KEYS = {"u", "v", "speed", "dir", "series", "grid", "u_var", "v_var"}


def _currents(cur, g: PV.Grid, tm: dict | None) -> tuple[PV.Current, str]:
    """(Current provider, human description) from the request's ``currents`` block:
    {u, v}, {speed, dir} (going towards), {series} or {grid[, u_var, v_var]}."""
    if not isinstance(cur, dict):
        raise RequestError("currents: give a dict with u+v, speed+dir, series or grid")
    bad = set(cur) - CURRENT_KEYS
    if bad:
        raise RequestError(f"currents: unknown keys {sorted(bad)}; allowed {sorted(CURRENT_KEYS)}")
    has_uv = "u" in cur or "v" in cur
    has_sd = "speed" in cur or "dir" in cur
    has_ser = "series" in cur
    has_grd = "grid" in cur
    modes = sum((has_uv, has_sd, has_ser, has_grd))
    if modes == 0:
        raise RequestError("currents: give u+v, speed+dir, series or grid")
    if modes > 1:
        raise RequestError("currents: give only one of u+v, speed+dir, series or grid")
    if ("u_var" in cur or "v_var" in cur) and not has_grd:
        raise RequestError("currents: u_var and v_var are only for currents.grid")
    if has_uv:
        if "u" not in cur or "v" not in cur:
            raise RequestError("currents: give both u and v (m/s, east/north)")
        if isinstance(cur["u"], bool) or isinstance(cur["v"], bool):
            raise RequestError("currents: u and v must be numbers (m/s)")
        try:
            u, v = float(cur["u"]), float(cur["v"])
        except (TypeError, ValueError):
            raise RequestError("currents: u and v must be numbers (m/s)") from None
        return (PV.ConstantCurrent(u, v, g),
                f"constant uniform current u={u:g}, v={v:g} m/s (east/north, speed {math.hypot(u, v):.2f} m/s)")
    if has_sd:
        if "speed" not in cur or "dir" not in cur:
            raise RequestError("currents: give both speed (m/s) and dir (deg, going towards)")
        if isinstance(cur["speed"], bool) or isinstance(cur["dir"], bool):
            raise RequestError("currents: speed and dir must be numbers")
        try:
            spd, deg = float(cur["speed"]), float(cur["dir"])
        except (TypeError, ValueError):
            raise RequestError("currents: speed and dir must be numbers") from None
        if spd < 0:
            raise RequestError("currents: speed must be non-negative")
        u, v = PV.uv_from_speed_dir(spd, deg)
        u, v = float(u), float(v)
        return (PV.ConstantCurrent(u, v, g),
                f"constant uniform current {spd:g} m/s going towards {deg:g} deg "
                f"(oceanographic convention; u={u:+.3f}, v={v:+.3f} m/s)")
    if has_ser:
        if not tm:
            raise RequestError("currents.series needs a time block (time-varying run); "
                               "for a stationary run give u+v or speed+dir")
        t0, t1 = tm["start"].isoformat(), tm["end"].isoformat()
        return PV.UniformCurrentSeries(cur["series"], g, t0, t1), "time-varying uniform current (UniformCurrentSeries)"
    t0, t1 = (tm["start"].isoformat(), tm["end"].isoformat()) if tm else (None, None)
    return (PV.GriddedCurrentFile(str(cur["grid"]), g, t0, t1, cur.get("u_var"), cur.get("v_var")),
            f"gridded current from {Path(cur['grid']).name}")



# ---------------------------------------------------------------- coastal features
def _crosses(line, g: PV.Grid) -> tuple[bool, bool]:
    """(any part inside the grid, whole line inside) for a polyline in problem coordinates."""
    pts = np.asarray(line, float)
    inside = []
    for a, b in zip(pts[:-1], pts[1:]):
        for t in np.linspace(0, 1, 41):
            p = a + t * (b - a)
            inside.append(_point_in(g, p[0], p[1]))
    return any(inside), all(inside)


def _off_grid_lines(line, g: PV.Grid) -> tuple[list, int]:
    """Move obstacle corners that sit on a computational grid line a quarter cell off it.
    SWAN 41.51 tests every link between neighbouring grid points for a crossing; an obstacle
    lying along a grid line crosses two links per cell and gets its transmission applied
    twice (0.2 becomes 0.04, found with the synthetic tests)."""
    if getattr(g, "is_curvilinear", False):
        return line, 0
    a = math.radians(g.angle)
    ca, sa = math.cos(a), math.sin(a)
    out, moved = [], 0
    for x, y in line:
        u = (x - g.x0) * ca + (y - g.y0) * sa
        v = -(x - g.x0) * sa + (y - g.y0) * ca
        du = dv = 0.0
        if abs(u / g.dx - round(u / g.dx)) < 0.05:
            du = 0.25 * g.dx
        if abs(v / g.dy - round(v / g.dy)) < 0.05:
            dv = 0.25 * g.dy
        if du or dv:
            moved += 1
        out.append([x + du * ca - dv * sa, y + du * sa + dv * ca])
    return out, moved


def _line_length_m(line, spherical: bool) -> float:
    pts = np.asarray(line, float)
    d = np.diff(pts, axis=0)
    if spherical:
        lat = np.radians(pts[:, 1].mean())
        d = d * [M_PER_DEG * math.cos(lat), M_PER_DEG]
    return float(np.hypot(d[:, 0], d[:, 1]).sum())


def _obstacle(ob: dict, i: int, coords: str) -> tuple[str, dict, list[str]]:
    """Request obstacle -> (name, swangen obstacle, notes)."""
    if not isinstance(ob, dict):
        raise RequestError(f"obstacles[{i}] must be a mapping with at least a line")
    bad = set(ob) - OBSTACLE_KEYS
    if bad:
        raise RequestError(f"obstacle {ob.get('name', i + 1)}: unknown keys {sorted(bad)}; "
                           f"allowed {sorted(OBSTACLE_KEYS)}")
    name = str(ob.get("name", f"obstacle{i + 1}"))
    line = ob.get("line") or []
    try:
        line = [[float(p[0]), float(p[1])] for p in line]
    except (TypeError, ValueError, IndexError):
        raise RequestError(f"obstacle {name}: line must be a list of [x, y] "
                           f"({'lon, lat' if coords == 'spherical' else 'metres'}) corner points") from None
    if len(line) < 2:
        raise RequestError(f"obstacle {name}: line needs at least two corner points")
    out: dict = {"line": line, "comment": f"obstacle {name}" + (" (position estimated)" if ob.get("estimated") else "")}
    notes = []
    tr = ob.get("transmission", "goda" if "crest" in ob else 0.0)
    if isinstance(tr, str):
        kind = tr.lower()
        if "crest" not in ob:
            raise RequestError(f"obstacle {name}: transmission {tr!r} needs crest (crest elevation above datum, m)")
        if kind == "goda":
            g = {"hgt": float(ob["crest"])}
            if "alpha" in ob or "beta" in ob:
                g |= {"alpha": float(ob.get("alpha", 2.6)), "beta": float(ob.get("beta", 0.15))}
            out["transmission"] = {"goda": g}
            how = f"Goda/Seelig transmission over a crest {ob['crest']:g} m above datum"
        elif kind in ("dangremond", "d'angremond", "vandermeer"):
            if "slope" not in ob or "width" not in ob:
                raise RequestError(f"obstacle {name}: transmission dangremond needs crest, slope (deg) and width (m)")
            out["transmission"] = {"dangremond": {"hgt": float(ob["crest"]), "slope": float(ob["slope"]),
                                                  "bk": float(ob["width"])}}
            how = (f"d'Angremond/Van der Meer transmission (crest {ob['crest']:g} m above datum, "
                   f"slope {ob['slope']:g} deg, crest width {ob['width']:g} m)")
        else:
            raise RequestError(f"obstacle {name}: transmission is a number (0..1), goda or dangremond")
    else:
        t = float(tr)
        if not 0 <= t <= 1:
            raise RequestError(f"obstacle {name}: transmission must be within 0..1")
        out["transmission"] = t
        how = "blocks all waves (transmission 0)" if t == 0 else f"lets through {t:g} of the wave height"
        if "transmission" not in ob:
            how += ", the default; give transmission or crest for a low or porous structure"
    r = float(ob.get("reflection", 0.0))
    if not 0 <= r <= 1:
        raise RequestError(f"obstacle {name}: reflection must be within 0..1")
    if isinstance(out["transmission"], float) and r ** 2 + out["transmission"] ** 2 > 1 + 1e-9:
        raise RequestError(f"obstacle {name}: reflection^2 + transmission^2 must not exceed 1")
    if r:
        out["reflection"] = {"coef": r} | ({"diffuse": ob["diffuse"]} if ob.get("diffuse") else {})
        how += f", reflects {r:g} of the wave height" + (" (diffuse)" if ob.get("diffuse") else " (specular)")
    else:
        how += ", no reflection" + ("" if "reflection" in ob else
                                    " (default; rubble mounds reflect about 0.3-0.5, vertical walls up to 0.9)")
    notes.append(f"obstacle {name}: {len(line)}-point line, {_line_length_m(line, coords == 'spherical'):.0f} m; {how}")
    if ob.get("estimated"):
        notes.append(f"obstacle {name}: position and shape are ESTIMATED"
                     + (f" ({ob['note']})" if ob.get("note") else "") + ", not surveyed")
    elif ob.get("note"):
        notes.append(f"obstacle {name}: {ob['note']}")
    return name, out, notes


def _coastal(req: dict, base: dict, g: PV.Grid, bathy, wv, tm, coords: str, dxm: float, dym: float,
             notes: list[str], is_nest: bool) -> dict:
    """Physics additions for obstacles, wave setup and diffraction on one grid."""
    add: dict = {}
    sph = coords == "spherical"
    obs = list(base.get("obstacles") or []) + (list(req.get("obstacles") or []) if is_nest else [])
    for i, ob in enumerate(obs):
        name, o, onotes = _obstacle(ob, i, coords)
        some, whole = _crosses(o["line"], g)
        if not some:
            continue
        if not whole:
            notes.append(f"obstacle {name} runs past the grid edge: SWAN ignores reflection at the edge, "
                         "keep obstacles inside the grid")
        length = _line_length_m(o["line"], sph)
        if length < max(dxm, dym):
            notes.append(f"obstacle {name} ({length:.0f} m) is shorter than one cell ({max(dxm, dym):.0f} m): "
                         "SWAN may not see it; use a finer grid or nest")
        o["line"], moved = _off_grid_lines(o["line"], g)
        if moved:
            notes.append(f"obstacle {name}: {moved} corner(s) moved a quarter cell off the grid lines "
                         "(on a grid line SWAN applies the transmission twice)")
        add.setdefault("obstacles", []).append(o)
        notes += onotes
    su = req.get("setup", base.get("setup", False)) if is_nest else base.get("setup", False)
    if su:
        if sph:
            raise RequestError("setup: SWAN 41.51 does not compute wave setup correctly on lon/lat grids "
                               "(manual, SETUP); use a cartesian (metres) request for setup")
        add["setup"] = su if isinstance(su, dict) else True
        notes.append("wave setup computed (SETUP) and added to the depth; zero at the deepest grid point"
                     + (f" plus {su['supcor']:g} m" if isinstance(su, dict) and "supcor" in su else "")
                     + "; open coasts only, not lakes or closed basins; not with MPI builds")
    df = req.get("diffraction", base.get("diffraction", False)) if is_nest else base.get("diffraction", False)
    if df:
        tp = _tp_max(wv)
        L = _wavelength(tp, _typical_depth(bathy, g))
        cell = max(dxm, dym)
        if isinstance(df, dict):
            add["diffraction"] = df
            how = f"DIFFRAC {df}"
        else:
            # without smoothing SWAN's diffraction often does not converge or grows spikes at
            # sharp Hs gradients (grid edges, obstacle ends); a filter about L/4 wide fixes that
            # (manual, DIFFRACTION: smpar 0.2, smnum ~ 4 eps^2 / (3 dx^2))
            smnum = int(min(20, max(1, round(L * L / (12 * cell * cell)))))
            add["diffraction"] = {"idiffr": 1, "smpar": 0.2, "smnum": smnum, "cgmod": 1}
            how = f"DIFFRAC 1 0.2 {smnum} 1: smoothing over about {math.sqrt(3 * smnum) / 2 * cell:.0f} m"
        notes.append(f"diffraction on ({how}); a {tp:g} s wave is about {L:.0f} m long here, cells {cell:.0f} m"
                     + ("" if cell <= L / 5 + 1e-9 else
                        f": SWAN wants cells of L/10-L/5 ({L / 10:.0f}-{L / 5:.0f} m) near the tips, so the shadow "
                        "edges come out smeared; use a finer nest"))
    return add


def _typical_depth(bathy, g) -> float:
    """Median wet depth over a 21 x 21 sample of the grid (10 m if the bathymetry can't tell)."""
    try:
        X, Y = g.coords_2d()
        si = max(1, X.shape[1] // 21)
        sj = max(1, X.shape[0] // 21)
        xs = X[::sj, ::si].ravel()
        ys = Y[::sj, ::si].ravel()
        fin = np.isfinite(xs) & np.isfinite(ys)
        d = np.asarray(bathy.depth_at(xs[fin], ys[fin]), float)
        d = d[np.isfinite(d) & (d > 0.5)]
        return float(np.median(d)) if d.size else 10.0
    except Exception:      # noqa: BLE001
        return 10.0


def _wavelength(T: float, h: float) -> float:
    L0 = G * T * T / (2 * math.pi)
    L = L0
    for _ in range(60):
        L = L0 * math.tanh(2 * math.pi * h / L)
    return L


# ---------------------------------------------------------------- one grid
def _spec_dim(req: dict) -> str:
    """Point spectra: 2d (frequency x direction, default; needed for the polar plots) or 1d."""
    d = str(req.get("spectra", "2d")).lower()
    if d not in ("1d", "2d"):
        raise RequestError(f"spectra: {d!r}; use 1d or 2d")
    return d


def _outputs(req: dict, g: PV.Grid, stem: str, folder: Path, tm: dict | None, has_wind: bool,
             has_wlev: bool = False, has_setup: bool = False, has_cur: bool = False) -> list:
    outs = []
    tq = ["TIME"] if tm else []
    wq = (["WATLEV"] if has_wlev else []) + (["SETUP"] if has_setup else [])
    cq = ["VEL"] if has_cur else []
    pts = req.get("points") or []
    if pts:
        names = [p.get("name", f"P{i + 1}") for i, p in enumerate(pts)]
        for n in names:
            if isinstance(n, bool) or n is None:
                raise RequestError(f"point name {n!r}: YAML read a bare word (OFF/ON/YES/NO) as a "
                                   "boolean; put the name in quotes")
        names = [str(n) for n in names]
        (folder / "PTS.names").write_text("\n".join(names) + "\n")
        xy = []
        for p in pts:
            x, y = p.get("x", p.get("lon")), p.get("y", p.get("lat"))
            if x is None or y is None:
                raise RequestError(f"point {p} needs x,y (or lon,lat)")
            xy.append([x, y])
            if not _point_in(g, x, y):
                bx0, by0, bx1, by1 = g.bbox()
                raise RequestError(f"point {p.get('name')} ({x}, {y}) lies outside its grid "
                                   f"({bx0}..{bx1}, {by0}..{by1})")
        q = tq + ["XP", "YP", "DEP"] + wq + ["HS", "TPS", "RTP", "TM01", "DIR", "PDIR", "DSPR"] + (["WIND"] if has_wind else []) + cq
        outs.append({"points": {"name": "PTS", "xy": xy},
                     "requests": [{"table": {"header": True, "file": f"{stem}_pts.tab", "quantities": q,
                                             **_out_times(tm, "output")}},
                                  {"specout": {"dim": _spec_dim(req), "file": f"{stem}_pts.spc",
                                               **_out_times(tm, "output")}}]})
    for i, t in enumerate(req.get("transects") or []):
        nm = str(t.get("name", f"T{i + 1}"))[:8]
        outs.append({"curve": {"name": nm, "start": list(t["start"]), "segments": [[int(t.get("n", 50)), *t["end"]]]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_{nm.lower()}.tab",
                                             "quantities": tq + ["XP", "YP", "DIST", "DEP"] + wq + ["HS", "TPS", "TM01", "DIR"] + cq,
                                             **_out_times(tm, "output")}}]})
    if req.get("map", True):
        mq = tq + ["XP", "YP", "DEP"] + wq + ["HS", "TPS", "TM01", "DIR"] + cq
        mreq = [{"table": {"header": True, "file": f"{stem}_map.tab", "quantities": mq,
                           **_out_times(tm, "map_output")}}]
        if getattr(g, "is_curvilinear", False):
            outs.append({"predefined": "COMPGRID", "requests": mreq})
        else:
            outs.append({"frame": {"name": "MAP", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                                   "cells": [g.mx, g.my]},
                         "requests": mreq})
    if not outs:
        raise RequestError("ask for at least one of points, transects or map")
    return outs


def _one_grid(req: dict, base: dict, g: PV.Grid, bathy, folder: Path, stem: str, name: str,
              tm: dict | None, notes: list[str], nest_file: str | None = None) -> dict:
    """Spec for one computational grid. ``base`` is the top-level request (wind, waves, time,
    physics defaults); ``req`` is the grid's own part (the request itself, or one nest)."""
    coords = base.get("coordinates", "cartesian")
    spec: dict = {"project": {"name": name, "nr": "A1",
                              "titles": [str(base["title"])[:72]] if base.get("title") else []}}
    st = {"convention": "nautical"}
    wl = base.get("water_level")
    wlp = None
    if wl not in (None, 0, {}):
        lvl, wlp = _water_level(wl, g, tm, coords)
        if lvl:
            st["level"] = lvl
            notes.append(f"water level raised {lvl:g} m everywhere (SET LEVEL)")
    if coords == "spherical" and bathy.__class__.__name__ == "ElevationGrid":
        st["depmin"] = 0.05
    spec["set"] = st
    spec["mode"] = {"nonstationary": bool(tm), "dim": 2}
    spec["coordinates"] = coords
    wv = base.get("waves")
    sp = _spectrum(wv, req.get("spectrum", base.get("spectrum")))
    if getattr(g, "is_curvilinear", False):
        spec["grid"] = {"type": "curvilinear", "cells": [g.mx, g.my],
                        "read": g.write_coords(folder, stem), "spectrum": sp}
        if g.exception is not None:
            spec["grid"]["exception"] = g.exception
        gkind = "curvilinear grid"
    else:
        spec["grid"] = {"type": "regular", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                        "cells": [g.mx, g.my], "spectrum": sp}
        gkind = f"grid (angle {g.angle:g} deg)" if g.angle else "grid"
    dxm, dym = _metres(g, coords == "spherical")
    unit = "deg" if coords == "spherical" else "m"
    notes.append(f"{gkind} {g.mx}x{g.my} cells of {g.dx:g} x {g.dy:g} {unit}"
                 + (f" (about {dxm:.0f} x {dym:.0f} m)" if coords == "spherical" else "")
                 + f"; spectrum {spec['grid']['spectrum']}")
    spec["inputs"] = [bathy.write(g, folder, stem)]
    notes += getattr(bathy, "notes", None) or []

    if wlp is not None:
        try:
            frag = wlp.spec(folder, stem)
            lo, hi = wlp.range()
        except (ValueError, FileNotFoundError) as e:
            raise RequestError(f"water_level: {e}") from None
        spec["inputs"] += frag["inputs_extra"]
        notes.append(f"time-varying water level ({wlp.__class__.__name__}, {lo:+.2f} to {hi:+.2f} m"
                     + (f", from {Path(wl['grid']).name}" if isinstance(wl, dict) and "grid" in wl else "")
                     + "); WATLEV added to the outputs")

    cur = base.get("currents")
    has_cur = False
    if cur not in (None, {}):
        curp, cur_desc = _currents(cur, g, tm)
        try:
            frag = curp.spec(folder, stem)
            lo, hi = curp.speed_range()
        except (ValueError, FileNotFoundError) as e:
            raise RequestError(f"currents: {e}") from None
        spec["inputs"] += frag["inputs_extra"]
        has_cur = True
        conv = getattr(curp, "convention_note", "")
        rng = f", speed {lo:.2f} to {hi:.2f} m/s" if not isinstance(curp, PV.ConstantCurrent) else ""
        notes.append(f"currents: {cur_desc}{rng}{conv}; VEL added to the outputs")

    w = base.get("wind")
    if w:
        _wind_spec(w, g, tm, folder, stem, spec)

    if nest_file:
        spec["boundary"] = {"nest": {"file": nest_file, "closed": True}}
        notes.append(f"boundary spectra on all four sides from the coarse run ({nest_file})")
    elif wv:
        bp, wdir = _waves(wv, g, tm, coords)
        if wv.get("sides", "auto") == "auto":
            if wdir is None:
                raise RequestError("waves.sides 'auto' needs waves.dir")
            sides, why = pick_sides(wdir, g, bathy)
            notes += why
            notes.append(f"boundary waves on side(s) {', '.join(sides)} (facing waves from {wdir:.0f} deg)")
        else:
            sides = [s.upper() for s in wv["sides"]]
        try:
            b_spec = bp.conditions(sides, folder, stem)
        except ValueError as e:
            raise RequestError(f"waves: {e}") from None
        if getattr(g, "is_curvilinear", False) and isinstance(b_spec, dict) and b_spec.get("conditions"):
            conv = []
            for c in b_spec["conditions"]:
                if "side" in c:
                    c2 = {k: v for k, v in c.items() if k not in ("side", "direction")}
                    c2["segment"] = [[round(x, 6), round(y, 6)] for x, y in g.side_polyline(c["side"])]
                    conv.append(c2)
                else:
                    conv.append(c)
            b_spec["conditions"] = conv
        spec["boundary"] = b_spec
    elif not w:
        raise RequestError("need boundary waves, wind or both")

    ph = req.get("physics", base.get("physics", "coastal"))
    if isinstance(ph, str):
        if ph not in PRESETS:
            raise RequestError(f"physics preset {ph!r} unknown; use {sorted(PRESETS)} or a swangen physics dict")
        notes.append(f"physics preset '{ph}': {PRESETS[ph]}")
        ph = dict(PRESETS[ph])
    if not w and isinstance(ph, dict) and ph.get("gen", {}).get("generation", 3) == 3 \
            and "quadrupl" not in ph.get("switch_off", []):
        # SWAN 41.51 stops with "not recommended to use quadruplets in combination with zero wind"
        ph = dict(ph, switch_off=list(ph.get("switch_off", [])) + ["quadrupl"])
        notes.append("no wind: quadruplets switched off (SWAN 41.51 refuses them with zero wind)")
    coastal = _coastal(req, base, g, bathy, wv, tm, coords, dxm, dym, notes, nest_file is not None)
    if coastal:
        if not isinstance(ph, dict):
            raise RequestError("obstacles, setup and diffraction need a physics preset or dict")
        ph = dict(ph) | coastal
    spec["physics"] = ph
    num = dict(req.get("numerics", base.get("numerics")) or {})
    if ph.get("diffraction") and not tm and "stat" not in num:
        # manual, DIFFRACTION: without under-relaxation the iterations often do not converge
        num["stat"] = {"mxitst": 50, "alfa": 0.01}
        notes.append("diffraction: under-relaxation NUM STAT 50 0.01 (manual's advice for convergence)")
    if tm and "prop" not in num:
        # SWAN 41.51 stops on the default higher-order scheme (S&L) at Courant numbers above ~10
        cg = G * _tp_max(wv) / (4 * math.pi)
        min_cell = min(_min_metres(g, coords == "spherical"))
        cfl = cg * tm["step"] / min_cell
        if cfl > 10:
            num["prop"] = "bsbt"
            notes.append(f"Courant number ~{cfl:.0f} (deep-water group speed {cg:.1f} m/s, step "
                         f"{tm['step'] / 60:g} min, cell {min_cell:.0f} m): first-order PROP BSBT, "
                         f"which SWAN needs above ~10; use a shorter time.step for the S&L scheme")
    if num:
        spec["numerics"] = num

    spec["outputs"] = _outputs(req, g, stem, folder, tm, bool(w), wlp is not None, bool(ph.get("setup")), has_cur)
    if tm:
        v, u = PV.swan_step(tm["step"])
        spec["compute"] = {"nonstationary": True, "start": PV.swan_time(tm["start"]), "step": v, "unit": u,
                           "end": PV.swan_time(tm["end"]), "stationary_start": tm["spinup"]}
        notes.append(f"time-varying run {tm['start']:%Y-%m-%d %H:%M} to {tm['end']:%Y-%m-%d %H:%M}, step "
                     f"{v:g} {u}" + (", starting from a stationary run at the start time" if tm["spinup"]
                                     else ", starting from calm sea"))
    else:
        spec["compute"] = {}
    return spec


# ---------------------------------------------------------------- public
@dataclass
class PlannedRun:
    """One SWAN run of a request: the main grid, or a nested grid fed by ``parent``."""
    name: str
    spec: dict
    notes: list[str]
    folder: Path                    # input files written by the builder
    parent: str | None = None       # run whose NESTOUT file this run reads
    nest_file: str | None = None


def resolve_paths(request: dict, base: str | Path) -> dict:
    """Copy of the request with relative data-file paths made relative to ``base``
    (the request file's folder)."""
    import copy
    base = Path(base)
    req = copy.deepcopy(request)

    def fix(d, key):
        if isinstance(d, dict) and isinstance(d.get(key), str) and not Path(d[key]).is_absolute():
            d[key] = str(base / d[key])

    def parts(d):
        yield d
        for n in d.get("nests") or []:
            yield from parts(n)

    for part in parts(req):
        dom = part.get("domain")
        if isinstance(dom, dict):
            fix(dom, "file")
            fix(dom.get("read"), "file")
        b = part.get("bathymetry")
        if isinstance(b, dict):
            if isinstance(b.get("esri"), str):
                b["esri"] = {"path": b["esri"]}
            fix(b.get("esri"), "path")
            fix(b.get("file"), "path")
            fix(b, "gebco")
            for e in b.get("edits") or []:
                fix(e, "land")
                fix(e, "polygon")
    for k in ("wind", "waves", "water_level", "currents"):
        for key in ("era5", "era5_spectra", "series", "file", "grid"):
            fix(req.get(k), key)
    return req


def build_runs(request: dict, folder: str | Path) -> list[PlannedRun]:
    """All runs of a request in order: the main grid, then one run per nest.
    Inputs of run i go to ``folder/<run name>`` (the main run uses ``folder`` itself when
    there are no nests). Relative file paths are taken from the current folder; use
    resolve_paths first for paths relative to a request file."""
    bad = set(request) - REQUEST_KEYS
    if bad:
        raise RequestError(f"unknown request keys {sorted(bad)}; allowed {sorted(REQUEST_KEYS)}")
    folder = Path(folder)
    coords = request.get("coordinates", "cartesian")
    if coords not in ("cartesian", "spherical"):
        raise RequestError("coordinates must be cartesian (metres) or spherical (lon/lat degrees)")
    sph = coords == "spherical"
    name = str(request.get("name", "site"))[:16]
    stem = name.lower()[:12]
    nests = request.get("nests") or []
    notes: list[str] = []
    tm = _timing(request.get("time"), notes)
    if "domain" not in request:
        raise RequestError("domain is required")
    g = _grid(request["domain"], sph)
    bathy = _bathy(request.get("bathymetry"), g)
    request = _resolve_stofs(request, g, tm, folder, notes)
    main_dir = folder / stem if nests else folder
    main_dir.mkdir(parents=True, exist_ok=True)
    spec = _one_grid(request, request, g, bathy, main_dir, stem, name, tm, notes)

    runs = [PlannedRun(name, spec, notes, main_dir)]
    seen = {stem}

    def _perimeter_samples(ng, pg) -> list[tuple[float, float]]:
        if getattr(ng, "is_curvilinear", False):
            return ng.boundary_points()
        c = ng.corners()
        step = max(min(pg.dx, pg.dy), min(ng.dx, ng.dy), 1e-9)
        pts: list[tuple[float, float]] = []
        for p0, p1 in ((c[0], c[1]), (c[1], c[2]), (c[2], c[3]), (c[3], c[0])):
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            k = max(1, int(math.ceil(L / step)))
            for j in range(k):
                t = j / k
                pts.append((p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])))
        return pts

    def add_nests(nests, pspec, pg, pbathy, pname, pstem, pdir: Path):
        for i, n in enumerate(nests):
            bad = set(n) - NEST_KEYS
            if bad:
                raise RequestError(f"nest {i + 1} of {pname}: unknown keys {sorted(bad)}; allowed {sorted(NEST_KEYS)}")
            nname = str(n.get("name", f"{pname[:12]}_n{i + 1}"))[:16]
            nstem = nname.lower()[:12]
            if nstem in seen:
                raise RequestError(f"nest name {nname!r} repeats another run's name")
            seen.add(nstem)
            if "domain" not in n:
                raise RequestError(f"nest {nname}: domain is required")
            ng = _grid(n["domain"], sph)
            if not _inside(ng, pg):
                raise RequestError(f"nest {nname}: domain must lie inside the {pname} domain")
            if _too_coarse(ng, pg):
                raise RequestError(f"nest {nname}: cells must be no larger than {pname}'s")
            nb = _bathy(n["bathymetry"], ng) if n.get("bathymetry") else pbathy
            sname = f"NEST{len(runs)}"
            nfile = f"{pstem}_{nstem}.nst"[:36]
            rect = ng.rectangular_bounds() if getattr(ng, "is_curvilinear", False) else (
                ng.x0, ng.y0, ng.angle, ng.lx, ng.ly)
            use_ngrid = (not getattr(pg, "is_curvilinear", False)) and (rect is not None)
            if use_ngrid:
                nx0, ny0, nang, nlx, nly = rect
                pspec["outputs"].append({"ngrid": {"name": sname, "origin": [nx0, ny0], "angle": nang,
                                                   "length": [nlx, nly]},
                                         "requests": [{"nestout": {"file": nfile, **_out_times(tm, "nest_output")}}]})
            else:
                pts_file = f"{pstem}_{nstem}.loc"[:36]
                ppts = _perimeter_samples(ng, pg)
                (pdir / pts_file).write_text("".join(f"{x:.6f} {y:.6f}\n" for x, y in ppts))
                pspec["outputs"].append({"points": {"name": sname, "file": pts_file},
                                         "requests": [{"specout": {"dim": "2d", "file": nfile,
                                                                   **_out_times(tm, "nest_output")}}]})
            how_out = "NGRID + NESTOUT" if use_ngrid else "POINTS + SPECOUT"
            runs[[r.name for r in runs].index(pname)].notes.append(
                f"nest '{nname}': boundary spectra written to {nfile} ({how_out})"
                + (f" every {tm['nest_output'] / 3600:g} h" if tm else ""))
            nd = folder / nstem
            nd.mkdir(parents=True, exist_ok=True)
            nnotes: list[str] = [f"nested in '{pname}' (cells {pg.dx / ng.dx:.1f}x finer)"]
            if not use_ngrid:
                nnotes.append(f"curved/curvilinear nest boundary written via POINTS + SPECOUT ({nfile})")
            if tm:
                nnotes.append(f"time-varying run, same times as '{name}'")
            nspec = _one_grid(n, request, ng, nb, nd, nstem, nname, tm, nnotes, nest_file=nfile)
            runs.append(PlannedRun(nname, nspec, nnotes, nd, parent=pname, nest_file=nfile))
            if n.get("nests"):
                add_nests(n["nests"], nspec, ng, nb, nname, nstem, nd)

    add_nests(nests, spec, g, bathy, name, stem, main_dir)
    return runs


def build(request: dict, folder: str | Path) -> tuple[dict, list[str]]:
    """Return (swangen spec, assumptions) of the main run and write its input files into
    ``folder``. Nested runs: use build_runs."""
    if request.get("nests"):
        raise RequestError("this request has nests: use build_runs (or swanagent request)")
    r = build_runs(request, folder)[0]
    return r.spec, r.notes
