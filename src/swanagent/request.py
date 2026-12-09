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

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from swangen.generator import SpecError, resolve_obstacle_transmission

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


def _grid(dom: dict, spherical: bool = False) -> PV.Grid:
    if "length" not in dom:
        raise RequestError("domain needs length [x, y] (metres; degrees lon/lat when spherical)")
    x0, y0 = dom.get("origin", [0, 0])
    lx, ly = dom["length"]
    if spherical and dom.get("angle", 0):
        raise RequestError("spherical grids must be unrotated (angle 0)")
    if "cells" in dom:
        mx, my = dom["cells"]
    elif "resolution" in dom or "resolution_m" in dom:
        if "resolution_m" in dom:
            r = dom["resolution_m"]
            rx, ry = (r, r) if not isinstance(r, (list, tuple)) else r
            if spherical:      # metres -> degrees at the domain's mid latitude
                lat = y0 + ly / 2
                rx, ry = rx / (M_PER_DEG * math.cos(math.radians(lat))), ry / M_PER_DEG
        else:
            r = dom["resolution"]
            rx, ry = (r, r) if not isinstance(r, (list, tuple)) else r
        mx, my = max(1, round(lx / rx)), max(1, round(ly / ry))
    else:
        raise RequestError("domain needs resolution, resolution_m or cells")
    return PV.Grid(float(x0), float(y0), float(lx), float(ly), int(mx), int(my), float(dom.get("angle", 0)))


def _metres(g: PV.Grid, spherical: bool) -> tuple[float, float]:
    """Cell size in metres."""
    if not spherical:
        return g.dx, g.dy
    lat = g.y0 + g.ly / 2
    return g.dx * M_PER_DEG * math.cos(math.radians(lat)), g.dy * M_PER_DEG


def _bathy(b: dict, g: PV.Grid) -> PV.Bathymetry:
    if b is None:
        raise RequestError("bathymetry is required")
    if "depth" in b:
        return PV.ConstantDepth(b["depth"])
    if "slope" in b:
        s = b["slope"]
        axis = s.get("axis", "x")
        return PV.LinearSlope(s["start"], s["end"], axis, g.x0 if axis == "x" else g.y0,
                              g.lx if axis == "x" else g.ly)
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
    if g.angle:
        raise RequestError("bathymetry.resample and edits need an unrotated grid")
    m = 2 * step
    box = (g.x0 - m, g.y0 - m, g.x0 + g.lx + m, g.y0 + g.ly + m)
    try:
        lo, la, el = BE.resample(lon, lat, z, box, step)
        el, notes = BE.apply(lo, la, el, b.get("edits") or [])
    except (ValueError, KeyError, OSError) as e:
        raise RequestError(f"bathymetry: {e}") from None
    notes.insert(0, f"bathymetry from {Path(eg.source).name} ({src * M_PER_DEG:.0f} m cells) "
                    f"interpolated to {step:g} deg (about {step * M_PER_DEG:.0f} m)")
    return PV.ElevationGrid(lo, la, el, 1, eg.source, notes)


def _side_mid(side: str, g: PV.Grid, n: int = 21):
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


def pick_sides(wave_dir: float, g: PV.Grid, bathy: PV.Bathymetry, max_angle=75.0, min_depth=0.5):
    """Sides facing the incoming waves (nautical dir) that are mostly wet."""
    chosen, why = [], []
    for s, az in SIDES.items():
        az = (az - g.angle) % 360          # grid rotated ccw -> normals rotate clockwise in nautical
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


def _point_in(g: PV.Grid, x, y) -> bool:
    a = math.radians(g.angle)
    dx, dy = float(x) - g.x0, float(y) - g.y0
    u, v = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
    eps = 1e-6 * max(g.lx, g.ly)
    return -eps <= u <= g.lx + eps and -eps <= v <= g.ly + eps


def _inside(child: PV.Grid, parent: PV.Grid) -> bool:
    eps = 1e-9 + 1e-6 * max(parent.lx, parent.ly)
    return (child.x0 >= parent.x0 - eps and child.y0 >= parent.y0 - eps
            and child.x0 + child.lx <= parent.x0 + parent.lx + eps
            and child.y0 + child.ly <= parent.y0 + parent.ly + eps)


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
    if cache.exists():
        import xarray as xr
        with xr.open_dataset(cache) as ds:
            tv = ds.time.values
            ok = (tv[0] <= np.datetime64(tm["start"]) and tv[-1] >= np.datetime64(tm["end"])
                  and float(ds.lon.min()) <= g.x0 and float(ds.lon.max()) >= g.x0 + g.lx
                  and float(ds.lat.min()) <= g.y0 and float(ds.lat.max()) >= g.y0 + g.ly)
    if not ok:
        try:
            tide.fetch_stofs((g.x0, g.y0, g.x0 + g.lx, g.y0 + g.ly), tm["start"], tm["end"], kind, cache,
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


def _read_transmission_csv(path: str | Path, what: str) -> dict:
    """Read a 1D (freq/period, kt) or 2D (dir, freq/period, kt) obstacle transmission CSV."""
    p = Path(path)
    if not p.is_file():
        raise RequestError(f"{what}: transmission file not found: {p}")
    rows = []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        for line in f:
            st = line.strip()
            if st and not st.startswith("#"):
                rows.append(next(csv.reader([line])))
    if len(rows) < 2:
        raise RequestError(f"{what}: transmission CSV needs a header row and data rows: {p}")

    hdr = [c.strip().lower() for c in rows[0]]
    freq_cols = {"freq", "freq_hz", "frequency", "f"}
    per_cols = {"period", "period_s", "t", "tp"}
    dir_cols = {"dir", "dir_deg", "direction", "theta"}
    val_cols = {"kt", "trans", "transmission", "value", "coef", "k_t"}

    ci_dir = next((k for k, h in enumerate(hdr) if h in dir_cols), None)
    ci_freq = next((k for k, h in enumerate(hdr) if h in freq_cols), None)
    ci_per = next((k for k, h in enumerate(hdr) if h in per_cols), None)
    ci_val = next((k for k, h in enumerate(hdr) if h in val_cols), None)

    if (ci_freq is not None) == (ci_per is not None):
        raise RequestError(f"{what}: transmission CSV must have either a freq or period column (got {rows[0]})")
    if ci_val is None:
        raise RequestError(f"{what}: transmission CSV needs a kt/trans/value/coef column (got {rows[0]})")
    axis = "freq" if ci_freq is not None else "period"
    ci_x = ci_freq if ci_freq is not None else ci_per

    def _pnum(s: str, col: str, rno: int) -> float:
        try:
            v = float(s.strip())
        except ValueError:
            raise RequestError(f"{what}: {p.name} row {rno} invalid number for {col}: {s!r}") from None
        if not math.isfinite(v):
            raise RequestError(f"{what}: {p.name} row {rno} non-finite value for {col}")
        return v

    need = max(k for k in (ci_x, ci_val, ci_dir) if k is not None) + 1
    if ci_dir is None:
        xs, kts = [], []
        for rno, r in enumerate(rows[1:], start=2):
            if len(r) < need:
                raise RequestError(f"{what}: {p.name} row {rno} has too few columns")
            xs.append(_pnum(r[ci_x], axis, rno))
            kts.append(_pnum(r[ci_val], "kt", rno))
        return {"trans1d": {f"{axis}s": xs, "values": kts}}

    grid: dict[tuple[float, float], float] = {}
    d_set, x_set = set(), set()
    for rno, r in enumerate(rows[1:], start=2):
        if len(r) < need:
            raise RequestError(f"{what}: {p.name} row {rno} has too few columns")
        d = _pnum(r[ci_dir], "dir", rno) % 360.0
        x = _pnum(r[ci_x], axis, rno)
        kt = _pnum(r[ci_val], "kt", rno)
        key = (round(d, 9), round(x, 12))
        if key in grid:
            raise RequestError(f"{what}: {p.name} duplicate entry at dir={d:g}, {axis}={x:g}")
        grid[key] = kt
        d_set.add(key[0])
        x_set.add(key[1])
    dirs = sorted(d_set)
    xs = sorted(x_set)
    mat = []
    for d in dirs:
        row = []
        for x in xs:
            if (d, x) not in grid:
                raise RequestError(f"{what}: {p.name} 2D table missing entry at dir={d:g}, {axis}={x:g}")
            row.append(grid[(d, x)])
        mat.append(row)
    return {"trans2d": {"dirs": dirs, f"{axis}s": xs, "values": mat}}


def _prepare_spectral_transmission(tr, ob: dict, name: str, grid_spec: dict | None, set_cfg: dict | None) -> tuple[dict, str, float | None]:
    """Normalize a non-scalar/non-Goda transmission input and resolve it against the spectral grid."""
    if {"crest", "slope", "width", "alpha", "beta"} & set(ob):
        raise RequestError(f"obstacle {name}: cannot combine frequency-dependent transmission with crest/slope/width/alpha/beta")

    def _from_file(path, forced_kind: str | None = None) -> dict:
        if not isinstance(path, (str, Path)):
            raise RequestError(f"obstacle {name}: transmission.file must be a file path")
        parsed = _read_transmission_csv(path, f"obstacle {name}")
        if forced_kind and forced_kind not in parsed:
            got = next(iter(parsed))
            raise RequestError(f"obstacle {name}: transmission.{forced_kind}.file is a {got} table (expected {forced_kind})")
        return parsed

    if isinstance(tr, (list, tuple)):
        if not tr:
            raise RequestError(f"obstacle {name}: transmission list must not be empty")
        if all(isinstance(el, dict) for el in tr):
            sw_tr: dict = {"trans1d": {"table": list(tr)}}
        elif all(isinstance(el, (list, tuple)) for el in tr):
            sw_tr = {"trans2d": list(tr)}
        else:
            sw_tr = {"trans1d": list(tr)}
    elif isinstance(tr, dict):
        if "trans" in tr or "trans1d" in tr or "trans2d" in tr:
            if len(tr) != 1:
                raise RequestError(f"obstacle {name}: give only one key when using trans, trans1d, or trans2d")
            (tk, tv), = tr.items()
            if isinstance(tv, dict) and "file" in tv:
                if tk == "trans":
                    raise RequestError(f"obstacle {name}: transmission.trans does not accept file")
                if set(tv) != {"file"}:
                    raise RequestError(f"obstacle {name}: transmission.{tk}.file cannot be combined with other keys")
                sw_tr = _from_file(tv["file"], tk)
            else:
                sw_tr = {tk: tv}
        elif "file" in tr:
            if set(tr) != {"file"}:
                raise RequestError(f"obstacle {name}: transmission.file cannot be combined with other keys")
            sw_tr = _from_file(tr["file"])
        elif "dirs" in tr or "matrix" in tr:
            sw_tr = {"trans2d": tr}
        else:
            val_key = next((k for k in ("values", "coefs", "kt") if k in tr), None)
            if val_key and isinstance(tr[val_key], (list, tuple)) and tr[val_key] \
                    and isinstance(tr[val_key][0], (list, tuple)):
                sw_tr = {"trans2d": tr}
            else:
                sw_tr = {"trans1d": tr}
    else:
        raise RequestError(f"obstacle {name}: unsupported transmission {tr!r}")

    if grid_spec is None:
        raise RequestError(f"obstacle {name}: frequency-dependent transmission needs a computational spectral grid")
    spec_for_res = {"grid": grid_spec, "set": set_cfg or {"convention": "nautical"}}
    try:
        kind, payload, max_kt = resolve_obstacle_transmission(sw_tr, spec_for_res, what=f"obstacle {name}")
    except SpecError as e:
        raise RequestError(str(e)) from None

    if kind == "trans":
        t = float(max_kt)
        how = "blocks all waves (transmission 0)" if t == 0 else f"lets through {t:g} of the wave height"
        return t, how, t
    if kind == "trans1d":
        vals = [float(v) for v in payload]
        how = f"frequency-dependent transmission (TRANS1D, Kt {min(vals):g}-{max(vals):g} across {len(vals)} frequencies)"
        return {"trans1d": payload}, how, max_kt
    flat = [float(v) for row in payload for v in row]
    how = (f"frequency- and direction-dependent transmission (TRANS2D, Kt {min(flat):g}-{max(flat):g} "
           f"across {len(payload)}x{len(payload[0])} bins)")
    return {"trans2d": payload}, how, max_kt


def _obstacle(ob: dict, i: int, coords: str, grid_spec: dict | None = None, set_cfg: dict | None = None,
              skip_grid: PV.Grid | None = None) -> tuple[str, dict, list[str]]:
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
    if skip_grid is not None and not _crosses(line, skip_grid)[0]:
        return name, out, notes
    tr = ob.get("transmission", "goda" if "crest" in ob else 0.0)
    if isinstance(tr, bool):
        raise RequestError(f"obstacle {name}: transmission must be a number (0..1), formula, or table, not bool")
    max_tr: float | None = None
    if isinstance(tr, str):
        kind = tr.lower()
        if kind in ("trans1d", "trans2d"):
            raise RequestError(f"obstacle {name}: transmission {tr!r} needs coefficients, table, or CSV file")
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
            raise RequestError(f"obstacle {name}: transmission is a number (0..1), goda, dangremond, or trans1d/trans2d")
    elif isinstance(tr, (dict, list, tuple)):
        t_val, how, max_tr = _prepare_spectral_transmission(tr, ob, name, grid_spec, set_cfg)
        out["transmission"] = t_val
    else:
        t = float(tr)
        if not 0 <= t <= 1:
            raise RequestError(f"obstacle {name}: transmission must be within 0..1")
        out["transmission"] = t
        max_tr = t
        how = "blocks all waves (transmission 0)" if t == 0 else f"lets through {t:g} of the wave height"
        if "transmission" not in ob:
            how += ", the default; give transmission or crest for a low or porous structure"
    r = float(ob.get("reflection", 0.0))
    if not 0 <= r <= 1:
        raise RequestError(f"obstacle {name}: reflection must be within 0..1")
    if max_tr is not None and r ** 2 + max_tr ** 2 > 1 + 1e-9:
        raise RequestError(f"obstacle {name}: reflection^2 + max(transmission)^2 must not exceed 1")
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
             notes: list[str], is_nest: bool, grid_spec: dict | None = None,
             set_cfg: dict | None = None) -> dict:
    """Physics additions for obstacles, wave setup and diffraction on one grid."""
    add: dict = {}
    sph = coords == "spherical"
    obs = list(base.get("obstacles") or []) + (list(req.get("obstacles") or []) if is_nest else [])
    for i, ob in enumerate(obs):
        name, o, onotes = _obstacle(ob, i, coords, grid_spec=grid_spec, set_cfg=set_cfg,
                                    skip_grid=g if is_nest else None)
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


def _typical_depth(bathy, g: PV.Grid) -> float:
    """Median wet depth over a 21 x 21 sample of the grid (10 m if the bathymetry can't tell)."""
    try:
        u, v = np.meshgrid(np.linspace(0, 1, 21), np.linspace(0, 1, 21))
        a = math.radians(g.angle)
        x = g.x0 + u * g.lx * math.cos(a) - v * g.ly * math.sin(a)
        y = g.y0 + u * g.lx * math.sin(a) + v * g.ly * math.cos(a)
        d = np.asarray(bathy.depth_at(x.ravel(), y.ravel()), float)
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
                raise RequestError(f"point {p.get('name')} ({x}, {y}) lies outside its grid "
                                   f"({g.x0}..{g.x0 + g.lx}, {g.y0}..{g.y0 + g.ly})")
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
        outs.append({"frame": {"name": "MAP", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                               "cells": [g.mx, g.my]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_map.tab",
                                             "quantities": tq + ["XP", "YP", "DEP"] + wq + ["HS", "TPS", "TM01", "DIR"] + cq,
                                             **_out_times(tm, "map_output")}}]})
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
    spec["grid"] = {"type": "regular", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                    "cells": [g.mx, g.my], "spectrum": _spectrum(wv, req.get("spectrum", base.get("spectrum")))}
    dxm, dym = _metres(g, coords == "spherical")
    unit = "deg" if coords == "spherical" else "m"
    notes.append(f"grid {g.mx}x{g.my} cells of {g.dx:g} x {g.dy:g} {unit}"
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
            spec["boundary"] = bp.conditions(sides, folder, stem)
        except ValueError as e:
            raise RequestError(f"waves: {e}") from None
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
    coastal = _coastal(req, base, g, bathy, wv, tm, coords, dxm, dym, notes, nest_file is not None,
                       grid_spec=spec["grid"], set_cfg=spec["set"])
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
        cfl = cg * tm["step"] / min(dxm, dym)
        if cfl > 10:
            num["prop"] = "bsbt"
            notes.append(f"Courant number ~{cfl:.0f} (deep-water group speed {cg:.1f} m/s, step "
                         f"{tm['step'] / 60:g} min, cell {min(dxm, dym):.0f} m): first-order PROP BSBT, "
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
        for ob in part.get("obstacles") or []:
            if isinstance(ob, dict):
                tr = ob.get("transmission")
                if isinstance(tr, dict):
                    fix(tr, "file")
                    for tk in ("trans1d", "trans2d"):
                        fix(tr.get(tk), "file")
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

    def add_nests(nests, pspec, pg, pbathy, pname, pstem):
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
            if ng.angle or pg.angle:
                raise RequestError("nesting is supported for unrotated grids only (angle 0)")
            if ng.dx > pg.dx * 1.01 or ng.dy > pg.dy * 1.01:
                raise RequestError(f"nest {nname}: cells must be no larger than {pname}'s")
            nb = _bathy(n["bathymetry"], ng) if n.get("bathymetry") else pbathy
            sname = f"NEST{len(runs)}"
            nfile = f"{pstem}_{nstem}.nst"[:36]
            pspec["outputs"].append({"ngrid": {"name": sname, "origin": [ng.x0, ng.y0], "angle": 0,
                                               "length": [ng.lx, ng.ly]},
                                     "requests": [{"nestout": {"file": nfile, **_out_times(tm, "nest_output")}}]})
            runs[[r.name for r in runs].index(pname)].notes.append(
                f"nest '{nname}': boundary spectra written to {nfile}" + (f" every {tm['nest_output'] / 3600:g} h" if tm else ""))
            nd = folder / nstem
            nd.mkdir(parents=True, exist_ok=True)
            nnotes: list[str] = [f"nested in '{pname}' (cells {pg.dx / ng.dx:.1f}x finer)"]
            if tm:
                nnotes.append(f"time-varying run, same times as '{name}'")
            nspec = _one_grid(n, request, ng, nb, nd, nstem, nname, tm, nnotes, nest_file=nfile)
            runs.append(PlannedRun(nname, nspec, nnotes, nd, parent=pname, nest_file=nfile))
            if n.get("nests"):
                add_nests(n["nests"], nspec, ng, nb, nname, nstem)

    add_nests(nests, spec, g, bathy, name, stem)
    return runs


def build(request: dict, folder: str | Path) -> tuple[dict, list[str]]:
    """Return (swangen spec, assumptions) of the main run and write its input files into
    ``folder``. Nested runs: use build_runs."""
    if request.get("nests"):
        raise RequestError("this request has nests: use build_runs (or swanagent request)")
    r = build_runs(request, folder)[0]
    return r.spec, r.notes
