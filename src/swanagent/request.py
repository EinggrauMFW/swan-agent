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
    (LTA with wave setup, otherwise SWAN 41.51 DCTA); without wind, quadruplets are switched off.
  - time-varying runs: a stationary run at the start time first (time.spinup), outputs
    every hour with a TIME column, the map every 3 h; first-order PROP BSBT when the
    Courant number (group speed of the lowest frequency x step / cell) is above 10, where
    SWAN 41.51 refuses its default higher-order scheme;
  - nests: the coarse run writes 2D spectra along the nest outline (NGRID + NESTOUT, hourly
    in time-varying runs); the nested run reads them on all four sides (BOUN NEST) and uses
    the same wind, physics and times. The nest must lie inside the main grid and have cells
    no larger than its cells.
"""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from swangen.generator import SpecError, ascii_name, resolve_obstacle_transmission

from . import providers as PV
from .names import unsafe_name

SIDES = {"N": 0.0, "E": 90.0, "S": 180.0, "W": 270.0}
PRESETS = {
    "coastal": {"gen": {"generation": 3}, "breaking": True, "friction": True, "triad": True},
    "ocean": {"gen": {"generation": 3}},
    "swell": {"gen": {"generation": 3}, "breaking": True, "friction": True, "triad": True},
    "propagation": {"switch_off": ["windgrowth", "quadrupl", "wcapping"]},   # linear propagation only
}
REQUEST_KEYS = {"name", "title", "coordinates", "domain", "bathymetry", "water_level", "currents", "waves",
                "wind", "physics", "points", "transects", "map", "spectrum", "spectra", "numerics", "time", "nests",
                "obstacles", "setup", "diffraction", "vegetation", "mud", "ice", "energy", "zones", "datum"}
NEST_KEYS = {"name", "domain", "bathymetry", "physics", "points", "transects", "map", "numerics", "spectrum", "spectra",
             "obstacles", "setup", "diffraction", "vegetation", "mud", "ice", "nests", "energy", "zones"}
OBSTACLE_KEYS = {"name", "line", "transmission", "crest", "slope", "width", "alpha", "beta", "reflection",
                 "diffuse", "note", "estimated"}
TIME_KEYS = {"start", "end", "step", "output", "map_output", "nest_output", "spinup"}
G = 9.81
M_PER_DEG = 111_320.0


class RequestError(ValueError):
    pass


class UnsafeNameError(RequestError):
    """A name in the request cannot be a folder or file in the run folder: nothing may be written or deleted."""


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
    if typ == "unstructured":
        return _bbox_grid(dom, spherical)
    if typ != "regular":
        raise RequestError(f"domain.type {dom.get('type')!r} unknown; use regular, curvilinear, unstructured "
                           "or flexible")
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


def _bbox_grid(dom: dict, spherical: bool) -> PV.Grid:
    """Regular grid over an unstructured domain's bounding box, at about the mesh's largest
    element size: forcing providers (wind, waves, levels, zones) cover this box."""
    if "polygon" in dom:
        pts = np.asarray(dom["polygon"], float)
        (x0, y0), (lx, ly) = pts.min(axis=0), np.ptp(pts, axis=0)
    elif "origin" in dom and "length" in dom:
        (x0, y0), (lx, ly) = dom["origin"], dom["length"]
    else:
        raise RequestError("unstructured domain needs origin + length (box) or polygon")
    hmax = float(((dom.get("mesh") or {}).get("size") or {}).get("max", 2000.0))
    step = hmax / (M_PER_DEG * math.cos(math.radians(y0 + ly / 2))) if spherical else hmax
    return PV.Grid(float(x0), float(y0), float(lx), float(ly), max(1, round(lx / step)), max(1, round(ly / step)))


def _is_unstructured(g) -> bool:
    return bool(getattr(g, "is_unstructured", False))


def _mesh_grid(request: dict, dom: dict, coords: str, bathy, folder: Path, stem: str, notes: list[str]):
    """Build the request's unstructured mesh (swanagent.mesh) and return its grid."""
    from . import mesh as MS
    plist = request.get("points") or []
    pts = [(p.get("x", p.get("lon")), p.get("y", p.get("lat"))) for p in plist]
    pnames = [str(p.get("name", f"P{i + 1}")) for i, p in enumerate(plist)]
    lines = [ob["line"] for ob in (request.get("obstacles") or []) if isinstance(ob, dict) and ob.get("line")]
    msgs: list[str] = []
    try:
        g = MS.build_for_request(dom, coords, bathy, folder, stem, period_auto=_tp_max(request.get("waves")),
                                 points=pts if all(None not in p for p in pts) else None, point_names=pnames,
                                 obstacle_lines=lines, log=msgs.append)
    except (MS.MeshError, ValueError, RuntimeError, FileNotFoundError) as e:
        raise RequestError(f"domain (unstructured): {e}") from None
    except ImportError as e:
        raise RequestError(f"domain (unstructured) needs the mesh extra (pip install -e .[mesh]): {e}") from None
    notes += [m.strip() for m in msgs if m.strip() and not m.strip().startswith("pass ")]
    return g



def _flexible(request: dict, notes: list[str]) -> dict:
    """``domain.type: flexible`` -> the ``unstructured`` form (swanagent.mesh.expand_flexible)."""
    if str((request.get("domain") or {}).get("type", "")).lower() != "flexible":
        return request
    from . import mesh as MS
    try:
        request, fnotes = MS.expand_flexible(request)
    except MS.MeshError as e:
        raise RequestError(str(e)) from None
    notes += fnotes
    return request

def _unstructured_boundary(b_spec: dict, g, folder: Path) -> dict:
    """Box-side boundary conditions (S/E/N/W from the providers) -> numeric mesh sides.

    Each open stretch of the mesh (``sides.json``) takes the conditions of its box side.
    VARIABLE ``len`` values are measured from the box corner; they are shifted to the start of
    the stretch, and points outside the stretch are dropped except the nearest one on each end,
    which is clipped onto it. A boundary file used twice is copied (SWAN opens each file once)."""
    import shutil
    if not isinstance(b_spec, dict) or not b_spec.get("conditions"):
        return b_spec
    by_side: dict = {}
    for c in b_spec["conditions"]:
        if "side" not in c:
            raise RequestError("unstructured mesh: boundary segments are not supported, use sides")
        by_side.setdefault(str(c["side"]).upper(), []).append(c)
    corner = {"S": (g.x0, g.y0), "E": (g.x0 + g.lx, g.y0), "N": (g.x0 + g.lx, g.y0 + g.ly), "W": (g.x0, g.y0 + g.ly)}
    used: dict = {}
    out = []
    for st in g.sides:
        cs = by_side.get(st["box_side"])
        if not cs:
            continue
        cx, cy = corner.get(st["box_side"], st["start"])
        off = math.hypot(st["start"][0] - cx, st["start"][1] - cy)
        Ls = float(st["length"][-1])
        for c in cs:
            c2 = {k: v for k, v in c.items() if k not in ("side", "direction")}
            c2["side"] = int(st["marker"])
            c2["direction"] = "ccw"
            if "variable" in c:
                items = sorted(c["variable"], key=lambda it: it["len"])
                sh = [dict(it, len=float(it["len"]) - off) for it in items]
                inside = [i for i, it in enumerate(sh) if -1e-9 <= it["len"] <= Ls + 1e-9]
                lo = max([i for i, it in enumerate(sh) if it["len"] < 0], default=None)
                hi = min([i for i, it in enumerate(sh) if it["len"] > Ls], default=None)
                keep = ([lo] if lo is not None else []) + inside + ([hi] if hi is not None else [])
                vv = []
                for i in keep:
                    it = dict(sh[i])
                    it["len"] = round(min(max(it["len"], 0.0), Ls), 8)
                    if vv and abs(it["len"] - vv[-1]["len"]) < 1e-9:
                        continue
                    vv.append(it)
                c2["variable"] = vv
                items_with_files = vv
            elif "constant" in c:
                items_with_files = [c2["constant"]] if isinstance(c2["constant"], dict) else []
            else:
                items_with_files = []
            for it in items_with_files:
                f = it.get("file") if isinstance(it, dict) else None
                if not f:
                    continue
                n = used.get(f, 0)
                used[f] = n + 1
                if n:
                    src = Path(folder) / f
                    new = f"{Path(f).stem}_{st['marker']}{Path(f).suffix}"
                    if src.exists():
                        shutil.copyfile(src, Path(folder) / new)
                    it["file"] = new
            out.append(c2)
    missing = sorted(set(by_side) - {s["box_side"] for s in g.sides})
    if missing:
        raise RequestError(f"boundary waves on side(s) {missing}, but the mesh has no open sea there "
                           f"(open: {[s['name'] for s in g.sides]}); set domain.mesh.open_sides or waves.sides")
    if not out:
        raise RequestError("no boundary condition falls on an open side of the mesh")
    return dict(b_spec, conditions=out)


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
        gb = b["gebco"]
        gb = gb if isinstance(gb, dict) else {"path": gb}
        bad_top = set(b) - {"gebco", "resample", "edits", "tid", "tid_var"}
        if bad_top:
            raise RequestError(f"bathymetry: unknown keys {sorted(bad_top)} next to gebco; "
                               "allowed resample, edits, tid, tid_var")
        bad_gb = set(gb) - {"path", "stride", "var", "tid", "tid_var"}
        if bad_gb:
            raise RequestError(f"bathymetry.gebco: unknown keys {sorted(bad_gb)}; "
                               "allowed path, stride, var, tid, tid_var")
        if not gb.get("path"):
            raise RequestError("bathymetry.gebco needs path")
        try:
            eg = PV.GEBCO(
                str(gb["path"]),
                grid=g,
                stride=int(gb.get("stride", 1)),
                var=gb.get("var"),
                tid=gb.get("tid", b.get("tid")),
                tid_var=gb.get("tid_var", b.get("tid_var")),
            )
            eg.load()
        except (ValueError, FileNotFoundError, KeyError, OSError) as e:
            raise RequestError(f"bathymetry.gebco: {e}") from None
        if "resample" in b or b.get("edits"):
            return _edited_elevation(eg, b, g)
        return eg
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
    base_notes = list(getattr(eg, "notes", None) or [])
    notes.insert(0, f"bathymetry from {Path(eg.source).name} ({src * M_PER_DEG:.0f} m cells) "
                    f"interpolated to {step:g} deg (about {step * M_PER_DEG:.0f} m)")
    return PV.ElevationGrid(lo, la, el, 1, eg.source, base_notes + notes)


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
    if "ww3" in wv or "ww3_spectra" in wv:
        if sum(k in wv for k in ("file", "series", "era5", "era5_spectra", "hs")) or ("ww3" in wv and "ww3_spectra" in wv):
            raise RequestError("waves: give only one of hs/tp/dir, file, series, era5, era5_spectra or ww3")
        bad = set(wv) - {"ww3", "ww3_spectra", "spacing", "sides", "dir", "var", "convention"}
        if bad:
            raise RequestError(f"waves.ww3: unknown keys {sorted(bad)}; allowed spacing, sides, dir, var, convention")
        spec_in = wv.get("ww3", wv.get("ww3_spectra"))
        if isinstance(spec_in, dict):
            bad_w = set(spec_in) - {"path", "var", "convention", "spacing"}
            if bad_w:
                raise RequestError(f"waves.ww3: unknown keys {sorted(bad_w)}; allowed path, var, convention, spacing")
            if not spec_in.get("path"):
                raise RequestError("waves.ww3 needs path")
            path = str(spec_in["path"])
            var = spec_in.get("var", wv.get("var"))
            conv = str(spec_in.get("convention", wv.get("convention", "auto")))
            spacing = spec_in.get("spacing", wv.get("spacing"))
        else:
            path = str(spec_in)
            var = wv.get("var")
            conv = str(wv.get("convention", "auto"))
            spacing = wv.get("spacing")
        t0, t1 = (tm["start"].isoformat(), tm["end"].isoformat()) if tm else (None, None)
        bp = PV.WW3Spectra(path, g, float(spacing) if spacing is not None else None, t0, t1, var, conv)
        try:
            bp.load()
            if bp.is_spherical and coords != "spherical":
                raise RequestError("waves.ww3 has lon/lat coordinates; set coordinates: spherical")
            if not bp.is_spherical and coords == "spherical":
                raise RequestError("waves.ww3 has Cartesian (x, y) coordinates; set coordinates: cartesian")
            wdir = wv.get("dir") if "dir" in wv else (bp.mean_dir() if wv.get("sides", "auto") == "auto" else None)
            return bp, wdir
        except RequestError:
            raise
        except (ValueError, FileNotFoundError, KeyError, OSError) as e:
            raise RequestError(f"waves.ww3: {e}") from None
    if "hs" in wv:
        return PV.ParametricWaves(wv["hs"], wv["tp"], wv["dir"], wv.get("spread", 25.0), wv.get("gamma", 3.3)), wv["dir"]
    raise RequestError(f"waves: use hs/tp/dir, file, series, era5, era5_spectra or ww3, not {sorted(wv)}")


def _tp_max(wv: dict | None) -> float:
    if not wv:
        return 8.0
    if "tp" in wv:
        return float(wv["tp"])
    if isinstance(wv.get("series"), list):
        return max(float(r["tp"]) for r in wv["series"])
    return 15.0           # files / ERA5: assume long swell


FINE_GRID_M = 20.0        # cells at or below this size get the higher default top frequency
FHIGH_FINE = 2.0          # Hz, default top frequency on fine (harbour) grids
FHIGH_DEFAULT = 1.0       # Hz, SWAN manual's usual 0.04-1.00 Hz range


def _spectrum(waves: dict | None, over: dict | None, cell_m: float | None = None,
              notes: list[str] | None = None):
    """CGRID spectral settings: flow from the longest wave, fhigh 1 Hz (2 Hz on grids with
    cells <= FINE_GRID_M, where short local wind sea in basins peaks near 1-1.5 Hz), and
    msc for a 10% frequency step. A user override of flow/fhigh without msc gets its msc
    recomputed so the step stays 10%."""
    over = dict(over or {})
    tp = _tp_max(waves)
    flow = min(0.03, round(0.5 / tp, 4))
    fine = cell_m is not None and cell_m <= FINE_GRID_M
    fhigh = FHIGH_FINE if fine else FHIGH_DEFAULT
    sp = {"circle": True, "mdc": 36, "flow": flow, "fhigh": fhigh}
    sp.update(over)
    if "msc" not in over:
        sp["msc"] = int(round(math.log(float(sp["fhigh"]) / float(sp["flow"])) / math.log(1.1)))
    if fine and "fhigh" not in over and notes is not None:
        notes.append(f"top frequency {FHIGH_FINE:g} Hz (not {FHIGH_DEFAULT:g} Hz): cells of about {cell_m:.0f} m "
                     f"(<= {FINE_GRID_M:g} m) resolve harbour basins, where short local wind sea and triad "
                     f"harmonics sit near 1-1.5 Hz; set spectrum: {{fhigh: ...}} to change it")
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
            import sys
            ndays = (tm["end"] - tm["start"]).days + 1
            print(f"water_level.stofs: downloading STOFS-2D-Global {kind} for {ndays} day(s) into {cache} "
                  "(one file per day; ~20 s a day on a fast link, minutes a day on a slow one)",
                  file=sys.stderr, flush=True)
            tide.fetch_stofs((bx0, by0, bx1, by1), tm["start"], tm["end"], kind, cache, wl.get("spacing"),
                             log=lambda m: print(f"water_level.stofs: {m.strip()}", file=sys.stderr, flush=True))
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


VEG_KEYS = {"iveg", "method", "layers", "height", "diamtr", "diameter", "nstems", "drag", "grid", "var", "file", "zones"}
MUD_KEYS = {"layer", "thickness", "rhom", "viscm", "rhow", "viscw", "grid", "var", "file", "zones", "max_fraction"}
# Ng (2000) in SWAN 41.51 (KSCIP2/NG) gives a negative wave number once the mud layer is a few
# times thicker than the water (k_mud ~ k (1 - (rho_w/rho_m) d_m / 2h) for long waves); SWAN then
# carries NaN, ends "normally" and writes Hs = 0 on the whole grid (found at Demak, Dec 2026).
# The builder caps the layer at this fraction of the water depth at the lowest water level.
MUD_MAX_FRACTION = 0.5
ICE_KEYS = {"aice", "hice", "method", "coeffs", "c0", "c1", "c2", "c3", "c4", "c5", "c6",
            "chf", "npf", "icewind", "grid", "aice_var", "hice_var", "zones"}


def _num_val(v, what: str, *, min_val: float | None = None, max_val: float | None = None,
             strict_min: bool = False) -> float:
    if isinstance(v, bool):
        raise RequestError(f"{what} must be a number, not boolean")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise RequestError(f"{what} must be a number, got {v!r}") from None
    if min_val is not None and (x <= min_val if strict_min else x < min_val):
        cmp = ">" if strict_min else ">="
        raise RequestError(f"{what} must be {cmp} {min_val}, got {x:g}")
    if max_val is not None and x > max_val:
        raise RequestError(f"{what} must be <= {max_val}, got {x:g}")
    return x


def _int_num(v, what: str, *, min_val: int = 0) -> int:
    if isinstance(v, bool):
        raise RequestError(f"{what} must be an integer, not boolean")
    if isinstance(v, float) and not v.is_integer():
        raise RequestError(f"{what} must be an integer, got {v}")
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise RequestError(f"{what} must be an integer, got {v!r}") from None
    if n < min_val:
        raise RequestError(f"{what} must be >= {min_val}, got {n}")
    return n


def _scalar_file_provider(quantity: str, fdict, what: str) -> PV.ScalarGridFile:
    if not isinstance(fdict, dict):
        raise RequestError(f"{what} must be a dict with path, origin, cells, spacing")
    missing = [k for k in ("path", "origin", "cells", "spacing") if k not in fdict]
    if missing:
        raise RequestError(f"{what} is missing required keys {missing}")
    return PV.ScalarGridFile(
        quantity, str(fdict["path"]), tuple(fdict["origin"]), tuple(fdict["cells"]),
        tuple(fdict["spacing"]), fdict.get("idla", 1), fdict.get("nhedf", 0),
        fdict.get("exception"), fdict.get("fac", 1.0), fdict.get("nonstat"), fdict.get("nhedt"),
    )


def _apply_scalar_provider(prov, spec: dict, folder: Path, stem: str, what: str) -> str:
    try:
        frag = prov.spec(folder, stem)
        rng = prov.range() if hasattr(prov, "range") else None
    except (ValueError, FileNotFoundError, OSError) as e:
        raise RequestError(f"{what}: {e}") from None
    spec["inputs"] += frag["inputs_extra"]
    if rng is not None:
        return f"{rng[0]:g} to {rng[1]:g}"
    return Path(prov.file).name


def _resolve_vegetation(veg, g: PV.Grid, tm: dict | None, folder: Path, stem: str,
                        spec: dict, ph, notes: list[str]) -> tuple[bool, bool]:
    """Attach vegetation physics (+ optional INPGRID NPLANTS). Returns (has_veg, has_nplants_grid)."""
    if veg in (None, False, {}):
        return False, False
    if not isinstance(veg, dict):
        raise RequestError("vegetation: give a dict with height, diameter (or diamtr), drag, and nstems (or grid/file/zones)")
    bad = set(veg) - VEG_KEYS
    if bad:
        raise RequestError(f"vegetation: unknown keys {sorted(bad)}; allowed {sorted(VEG_KEYS)}")
    if isinstance(ph, dict) and "vegetation" in ph:
        raise RequestError("give vegetation either at top level or inside physics, not both")
    if not isinstance(ph, dict):
        raise RequestError("vegetation needs a physics preset or dict")
    if "iveg" in veg and "method" in veg:
        raise RequestError("vegetation: specify iveg or method, not both")

    spatial_modes = [k for k in ("grid", "file", "zones") if k in veg and veg[k] is not None]
    if len(spatial_modes) > 1:
        raise RequestError(f"vegetation: give at most one of grid, file, zones (got {spatial_modes})")
    if "var" in veg and "grid" not in veg:
        raise RequestError("vegetation: var is only for vegetation.grid")

    t0, t1 = (tm["start"].isoformat(), tm["end"].isoformat()) if tm else (None, None)
    prov = None
    if "grid" in veg and veg["grid"] is not None:
        prov = PV.GriddedScalarFile(
            str(veg["grid"]), g, "nplants", "veg", PV.NPLANTS_NAMES, t0, t1,
            veg.get("var"), label="vegetation density", bounds=(0.0, None),
        )
    elif "file" in veg and veg["file"] is not None:
        prov = _scalar_file_provider("nplants", veg["file"], "vegetation.file")
    elif "zones" in veg and veg["zones"] is not None:
        zones = veg["zones"]
        if not isinstance(zones, list) or not zones:
            raise RequestError("vegetation.zones must be a non-empty list of {box|polygon, nstems} dicts")
        for idx, z in enumerate(zones):
            if not isinstance(z, dict) or "nstems" not in z:
                raise RequestError(f"vegetation.zones[{idx}] needs box/polygon and nstems")
            _num_val(z["nstems"], f"vegetation.zones[{idx}].nstems", min_val=0.0)
        prov = PV.ZoneScalarField(g, "nplants", "veg", zones, value_key="nstems", default=0.0, bounds=(0.0, None))

    raw_m = veg.get("iveg", veg.get("method", 1))
    if isinstance(raw_m, bool):
        raise RequestError("vegetation: iveg must be 1 (suzuki) or 2 (jacobsen)")
    if isinstance(raw_m, str):
        iveg = {"suzuki": 1, "1": 1, "jacobsen": 2, "2": 2}.get(raw_m.strip().lower())
        if iveg is None:
            raise RequestError(f"vegetation: unknown method {raw_m!r}; use 1/suzuki or 2/jacobsen")
    else:
        iveg = _int_num(raw_m, "vegetation.iveg", min_val=1)
        if iveg not in (1, 2):
            raise RequestError("vegetation: iveg must be 1 (suzuki) or 2 (jacobsen)")
    single_keys = ("height", "diamtr", "diameter", "nstems", "drag")
    if "layers" in veg:
        if any(k in veg for k in single_keys):
            raise RequestError("vegetation: give either layers or single-layer height/diameter/drag, not both")
        raw_layers = veg["layers"]
        if not isinstance(raw_layers, list) or not raw_layers:
            raise RequestError("vegetation.layers must be a non-empty list")
        if iveg == 2 and len(raw_layers) > 1:
            raise RequestError("vegetation: method jacobsen (iveg=2) does not support multiple vertical layers")
        layers = []
        for idx, lay in enumerate(raw_layers):
            if not isinstance(lay, dict):
                raise RequestError(f"vegetation.layers[{idx}] must be a dict")
            bad_l = set(lay) - set(single_keys)
            if bad_l:
                raise RequestError(f"vegetation.layers[{idx}]: unknown keys {sorted(bad_l)}")
            if "diamtr" in lay and "diameter" in lay:
                raise RequestError(f"vegetation.layers[{idx}]: specify diamtr or diameter, not both")
            h = lay.get("height")
            d = lay.get("diamtr", lay.get("diameter"))
            cd = lay.get("drag")
            if h is None or d is None or cd is None:
                raise RequestError(f"vegetation.layers[{idx}] needs height, diameter (or diamtr), and drag")
            if prov is None and "nstems" not in lay:
                raise RequestError(f"vegetation.layers[{idx}] needs nstems (or spatial grid/file/zones)")
            layers.append({
                "height": _num_val(h, f"vegetation.layers[{idx}].height", min_val=0.0, strict_min=True),
                "diamtr": _num_val(d, f"vegetation.layers[{idx}].diameter", min_val=0.0, strict_min=True),
                "nstems": _int_num(lay.get("nstems", 1), f"vegetation.layers[{idx}].nstems", min_val=0),
                "drag": _num_val(cd, f"vegetation.layers[{idx}].drag", min_val=0.0),
            })
        veg_phys: dict = {"iveg": iveg, "layers": layers}
        desc = f"{len(layers)} vertical layer(s)"
    else:
        if "diamtr" in veg and "diameter" in veg:
            raise RequestError("vegetation: specify diamtr or diameter, not both")
        h = veg.get("height")
        d = veg.get("diamtr", veg.get("diameter"))
        cd = veg.get("drag")
        if h is None or d is None or cd is None:
            raise RequestError("vegetation: height, diameter (or diamtr), and drag are required")
        if prov is None and veg.get("nstems") is None:
            raise RequestError("vegetation: nstems (stems/m2) is required unless grid, file, or zones is given")
        hv = _num_val(h, "vegetation.height", min_val=0.0, strict_min=True)
        dv = _num_val(d, "vegetation.diameter", min_val=0.0, strict_min=True)
        cdv = _num_val(cd, "vegetation.drag", min_val=0.0)
        nsv = _int_num(veg.get("nstems", 1), "vegetation.nstems", min_val=0)
        veg_phys = {"iveg": iveg, "height": hv, "diamtr": dv, "nstems": nsv, "drag": cdv}
        desc = f"height {hv:g} m, diam {dv:g} m, drag {cdv:g}" + (f", {nsv} stems/m2" if prov is None else f" (multiplier {nsv})")

    ph["vegetation"] = veg_phys
    if prov is not None:
        rng = _apply_scalar_provider(prov, spec, folder, stem, "vegetation")
        notes.append(f"vegetation ({desc}, spatially varying NPLANTS: {rng} stems/m2); DISVEG and NPLANTS added to outputs")
    else:
        notes.append(f"vegetation ({desc}); DISVEG added to outputs")
    return True, prov is not None


class _ArrayField(PV.ZoneScalarField):
    """A ready-made (my+1, mx+1) array written like a zone field (INPGRID on the computational grid)."""

    def __init__(self, grid, quantity, ext, arr):
        super().__init__(grid, quantity, ext, [], "value", 0.0, (0.0, None))
        self.arr = np.asarray(arr, float)

    def _array(self):
        return self.arr


def _cap_mud(arr, g: PV.Grid, bathy, wl_min: float, frac: float):
    """Cap a mud-layer array at frac x water depth at the lowest level; returns (arr, n_capped) or None."""
    # SWAN interpolates the bottom grid bilinearly onto its own nodes, so the depth it uses can be
    # as shallow as the shallowest of the four source nodes around a node (min_depth_around), not
    # the nearest source value. Demak: a one-pixel GMRT island between deeper pixels was missed by
    # sampling, its node flooded on the rising tide under an uncapped 0.3 m layer (5 cm of water),
    # Ng's wave number went negative and NaN spread over the whole nest. The shallowest depth
    # within one cell around each node is kept as an extra margin.
    depth_fn = getattr(bathy, "min_depth_around", None) or bathy.depth_at
    try:
        X, Y = g.coords_2d()
        depth = None
        for fx in (-1.0, 0.0, 1.0):
            for fy in (-1.0, 0.0, 1.0):
                d = np.asarray(depth_fn(X + fx * g.dx, Y + fy * g.dy), float)
                if d.shape != X.shape:
                    return None
                d = np.nan_to_num(d, nan=-99.0)
                depth = d if depth is None else np.minimum(depth, d)
    except Exception:  # noqa: BLE001  (bathymetry without a vectorised depth_at: leave the layer alone)
        return None
    h = np.nan_to_num(depth, nan=-99.0) + float(wl_min)
    cap = frac * np.clip(h, 0.0, None)
    capped = arr > cap + 1e-9
    return np.minimum(arr, cap), int((capped & (arr > 0) & (h > 0)).sum())


def _resolve_mud(mud, g: PV.Grid, tm: dict | None, folder: Path, stem: str,
                 spec: dict, ph, notes: list[str], bathy=None, wl_min: float = 0.0) -> bool:
    """Attach mud physics (+ optional INPGRID MUDLAYER). Returns has_mud."""
    if mud in (None, False, {}):
        return False
    if not isinstance(mud, dict):
        raise RequestError("mud: give a dict with layer (or grid/file/zones) and optional rhom, viscm")
    bad = set(mud) - MUD_KEYS
    if bad:
        raise RequestError(f"mud: unknown keys {sorted(bad)}; allowed {sorted(MUD_KEYS)}")
    if isinstance(ph, dict) and "mud" in ph:
        raise RequestError("give mud either at top level or inside physics, not both")
    if not isinstance(ph, dict):
        raise RequestError("mud needs a physics preset or dict")
    if "layer" in mud and "thickness" in mud:
        raise RequestError("mud: specify layer or thickness, not both")
    if "var" in mud and "grid" not in mud:
        raise RequestError("mud: var is only for mud.grid")

    spatial_modes = [k for k in ("grid", "file", "zones") if k in mud and mud[k] is not None]
    if len(spatial_modes) > 1:
        raise RequestError(f"mud: give at most one of grid, file, zones (got {spatial_modes})")

    layer_val = mud.get("layer", mud.get("thickness"))
    if spatial_modes and layer_val is not None:
        raise RequestError("mud: give either constant layer or spatial grid/file/zones, not both")
    if not spatial_modes and layer_val is None:
        raise RequestError("mud: give layer (thickness in m) or spatial grid/file/zones")

    t0, t1 = (tm["start"].isoformat(), tm["end"].isoformat()) if tm else (None, None)
    prov = None
    if "grid" in mud and mud["grid"] is not None:
        prov = PV.GriddedScalarFile(
            str(mud["grid"]), g, "mudlayer", "mud", PV.MUD_NAMES, t0, t1,
            mud.get("var"), label="mud layer thickness", bounds=(0.0, None),
        )
    elif "file" in mud and mud["file"] is not None:
        prov = _scalar_file_provider("mudlayer", mud["file"], "mud.file")
    elif "zones" in mud and mud["zones"] is not None:
        zones = mud["zones"]
        if not isinstance(zones, list) or not zones:
            raise RequestError("mud.zones must be a non-empty list of {box|polygon, layer|thickness} dicts")
        norm_zones = []
        for idx, z in enumerate(zones):
            if not isinstance(z, dict):
                raise RequestError(f"mud.zones[{idx}] must be a dict")
            if "layer" in z and "thickness" in z:
                raise RequestError(f"mud.zones[{idx}]: specify layer or thickness, not both")
            lv = z.get("layer", z.get("thickness"))
            if lv is None:
                raise RequestError(f"mud.zones[{idx}] needs layer (or thickness) in metres")
            nz = dict(z)
            nz["layer"] = _num_val(lv, f"mud.zones[{idx}].layer", min_val=0.0)
            norm_zones.append(nz)
        prov = PV.ZoneScalarField(g, "mudlayer", "mud", norm_zones, value_key="layer", default=0.0, bounds=(0.0, None))

    frac = mud.get("max_fraction", MUD_MAX_FRACTION)
    if frac is not None and bathy is not None and (prov is None or isinstance(prov, PV.ZoneScalarField)):
        frac = _num_val(frac, "mud.max_fraction", min_val=0.0, strict_min=True)
        if prov is None:
            base_arr = np.full((g.my + 1, g.mx + 1), _num_val(layer_val, "mud.layer", min_val=0.0))
        else:
            try:
                base_arr = prov._array()
            except ValueError as e:
                raise RequestError(f"mud: {e}") from None
        res = _cap_mud(base_arr, g, bathy, wl_min, frac)
        if res is not None and res[1]:
            arr, n = res
            notes.append(f"mud layer capped at {frac:g} x water depth (at the lowest water level, "
                         f"{wl_min:+.2f} m) in {n} wet grid points: Ng (2000) in SWAN gives "
                         "negative wave numbers and Hs = 0 everywhere when the mud is much thicker than "
                         "the water (mud.max_fraction: null switches this off)")
            prov, layer_val = _ArrayField(g, "mudlayer", "mud", arr), None

    mud_phys: dict = {}
    if layer_val is not None:
        mud_phys["layer"] = _num_val(layer_val, "mud.layer", min_val=0.0)
    for k in ("rhom", "viscm", "rhow", "viscw"):
        if mud.get(k) is not None:
            mud_phys[k] = _num_val(mud[k], f"mud.{k}", min_val=0.0, strict_min=True)

    ph["mud"] = mud_phys if mud_phys else True
    parts = [f"rhom={mud_phys.get('rhom', 1300):g} kg/m3", f"viscm={mud_phys.get('viscm', 0.0076):g} m2/s"]
    if prov is not None:
        rng = _apply_scalar_provider(prov, spec, folder, stem, "mud")
        notes.append(f"mud dissipation (Ng 2000, spatial MUDLAYER {rng} m, {', '.join(parts)}); DISMUD added to outputs")
    else:
        notes.append(f"mud dissipation (Ng 2000, layer={mud_phys['layer']:g} m, {', '.join(parts)}); DISMUD added to outputs")
    return True


def _ice_field(val, what: str, quantity: str, ext: str, candidates: tuple[str, ...],
               g: PV.Grid, t0: str | None, t1: str | None, bounds: tuple[float | None, float | None]):
    if isinstance(val, dict):
        bad = set(val) - {"grid", "var", "file"}
        if bad:
            raise RequestError(f"{what}: unknown keys {sorted(bad)}; allowed ['file', 'grid', 'var']")
        if "grid" in val and "file" in val:
            raise RequestError(f"{what}: give grid or file, not both")
        if "var" in val and "grid" not in val:
            raise RequestError(f"{what}: var is only for {what}.grid")
        if "grid" in val:
            return None, PV.GriddedScalarFile(str(val["grid"]), g, quantity, ext, candidates,
                                              t0, t1, val.get("var"), label=what, bounds=bounds)
        if "file" in val:
            return None, _scalar_file_provider(quantity, val["file"], f"{what}.file")
        raise RequestError(f"{what}: give a number, {{grid}}, or {{file}}")
    lo, hi = bounds
    return _num_val(val, what, min_val=lo, max_val=hi), None


def _resolve_ice(ice, g: PV.Grid, tm: dict | None, folder: Path, stem: str,
                 spec: dict, ph, notes: list[str]) -> tuple[bool, bool, bool]:
    """Attach sea-ice fields (ICE or INPGRID AICE/HICE), SET ICEWIND, and physics.sice.
    Returns (has_ice, has_hice, has_sice)."""
    if ice in (None, False, {}):
        return False, False, False
    if not isinstance(ice, dict):
        raise RequestError("ice: give a dict with aice (0..1 or {grid|file}), grid, or zones")
    bad = set(ice) - ICE_KEYS
    if bad:
        raise RequestError(f"ice: unknown keys {sorted(bad)}; allowed {sorted(ICE_KEYS)}")
    if isinstance(ph, dict) and "sice" in ph:
        raise RequestError("give ice either at top level or inside physics.sice, not both")
    if not isinstance(ph, dict):
        raise RequestError("ice needs a physics preset or dict")

    if "icewind" in ice and ice["icewind"] is not None:
        iw = _int_num(ice["icewind"], "ice.icewind", min_val=0)
        if iw not in (0, 1):
            raise RequestError("ice.icewind must be 0 (wind scaled by 1-aice) or 1 (wind unscaled)")
        spec["set"]["icewind"] = iw

    raw_method = ice.get("method", "r19")
    if raw_method in (None, False) or (isinstance(raw_method, str) and raw_method.strip().lower() == "none"):
        method = None
    else:
        method = str(raw_method).strip().lower()
        if method not in ("r19", "d15", "m18", "r21b"):
            raise RequestError(f"ice.method {raw_method!r} unknown; use r19, d15, m18, r21b, or none")

    t0, t1 = (tm["start"].isoformat(), tm["end"].isoformat()) if tm else (None, None)
    aice_const = hice_const = None
    aice_prov = hice_prov = None

    has_top_grid = "grid" in ice and ice["grid"] is not None
    has_zones = "zones" in ice and ice["zones"] is not None
    if has_top_grid and has_zones:
        raise RequestError("ice: give grid or zones, not both")
    if (has_top_grid or has_zones) and "aice" in ice:
        raise RequestError("ice: do not combine aice with top-level grid or zones")
    if ("aice_var" in ice or "hice_var" in ice) and not has_top_grid:
        raise RequestError("ice: aice_var and hice_var are only for ice.grid")

    if has_top_grid:
        path = str(ice["grid"])
        aice_prov = PV.GriddedScalarFile(
            path, g, "aice", "aice", PV.AICE_NAMES, t0, t1,
            ice.get("aice_var"), label="ice concentration", bounds=(0.0, 1.0),
        )
        if "hice" in ice and ice["hice"] is not None:
            if isinstance(ice["hice"], dict):
                raise RequestError("ice: hice must be a scalar when combined with top-level ice.grid")
            hice_const = _num_val(ice["hice"], "ice.hice", min_val=0.0)
        else:
            try:
                has_hvar = "hice_var" in ice or PV.netcdf_has_var(path, PV.HICE_NAMES)
            except (FileNotFoundError, ValueError, OSError) as e:
                raise RequestError(f"ice.grid: {e}") from None
            if has_hvar:
                hice_prov = PV.GriddedScalarFile(
                    path, g, "hice", "hice", PV.HICE_NAMES, t0, t1,
                    ice.get("hice_var"), label="ice thickness", bounds=(0.0, None),
                )
    elif has_zones:
        zones = ice["zones"]
        if not isinstance(zones, list) or not zones:
            raise RequestError("ice.zones must be a non-empty list of {box|polygon, aice[, hice]} dicts")
        for idx, z in enumerate(zones):
            if not isinstance(z, dict) or "aice" not in z:
                raise RequestError(f"ice.zones[{idx}] needs box/polygon and aice")
            _num_val(z["aice"], f"ice.zones[{idx}].aice", min_val=0.0, max_val=1.0)
            if z.get("hice") is not None:
                _num_val(z["hice"], f"ice.zones[{idx}].hice", min_val=0.0)
        aice_prov = PV.ZoneScalarField(g, "aice", "aice", zones, value_key="aice", default=0.0, bounds=(0.0, 1.0))
        bg_h = _num_val(ice["hice"], "ice.hice", min_val=0.0) if ice.get("hice") is not None else None
        if any(z.get("hice") is not None for z in zones):
            dflt_h = 0.0 if bg_h is None else bg_h
            hzones = [dict(z, hice=float(z.get("hice", dflt_h))) for z in zones]
            hice_prov = PV.ZoneScalarField(g, "hice", "hice", hzones, value_key="hice", default=dflt_h, bounds=(0.0, None))
        elif bg_h is not None:
            hice_const = bg_h
    elif "aice" in ice and ice["aice"] is not None:
        aice_const, aice_prov = _ice_field(ice["aice"], "ice.aice", "aice", "aice", PV.AICE_NAMES, g, t0, t1, (0.0, 1.0))
        if ice.get("hice") is not None:
            hice_const, hice_prov = _ice_field(ice["hice"], "ice.hice", "hice", "hice", PV.HICE_NAMES, g, t0, t1, (0.0, None))
    else:
        raise RequestError("ice: give aice (0..1 or {grid|file}), grid, or zones")

    has_hice = hice_const is not None or hice_prov is not None
    if method in ("d15", "m18", "r21b") and not has_hice:
        raise RequestError(f"ice: method {method} requires ice thickness hice (constant or gridded)")

    desc_parts = []
    if aice_prov is not None:
        rng = _apply_scalar_provider(aice_prov, spec, folder, stem, "ice.aice")
        desc_parts.append(f"aice grid ({rng})")
    else:
        desc_parts.append(f"aice={aice_const:g}")

    if hice_prov is not None:
        rng = _apply_scalar_provider(hice_prov, spec, folder, stem, "ice.hice")
        desc_parts.append(f"hice grid ({rng} m)")
    elif hice_const is not None:
        desc_parts.append(f"hice={hice_const:g} m")

    if aice_const is not None or hice_const is not None:
        ice_blk: dict = {}
        if aice_const is not None:
            ice_blk["aice"] = aice_const
        if hice_const is not None:
            ice_blk["hice"] = hice_const
        spec["ice"] = ice_blk

    has_sice = False
    if method is not None:
        ckeys = [f"c{i}" for i in range(7)]
        sice_dict: dict = {"method": method}
        if method == "r19":
            if ice.get("chf") is not None or ice.get("npf") is not None:
                raise RequestError("ice: chf and npf are only for methods d15, m18, or r21b")
            if ice.get("coeffs") is not None and any(ice.get(k) is not None for k in ckeys):
                raise RequestError("ice: specify either coeffs or c0..c6, not both")
            if ice.get("coeffs") is not None:
                arr = ice["coeffs"]
                if not isinstance(arr, (list, tuple)) or not 1 <= len(arr) <= 7:
                    raise RequestError("ice.coeffs must be a list of 1 to 7 numbers")
                sice_dict["coeffs"] = [_num_val(x, f"ice.coeffs[{i}]") for i, x in enumerate(arr)]
            else:
                for k in ckeys:
                    if ice.get(k) is not None:
                        sice_dict[k] = _num_val(ice[k], f"ice.{k}")
        elif method in ("d15", "m18"):
            if ice.get("coeffs") is not None or any(ice.get(k) is not None for k in ckeys) or ice.get("npf") is not None:
                raise RequestError(f"ice: method {method} only accepts chf")
            if ice.get("chf") is not None:
                sice_dict["chf"] = _num_val(ice["chf"], "ice.chf", min_val=0.0)
        else:  # r21b
            if ice.get("coeffs") is not None or any(ice.get(k) is not None for k in ckeys):
                raise RequestError("ice: method r21b only accepts chf and npf")
            if ice.get("chf") is not None:
                sice_dict["chf"] = _num_val(ice["chf"], "ice.chf", min_val=0.0)
            if ice.get("npf") is not None:
                sice_dict["npf"] = _num_val(ice["npf"], "ice.npf")
        ph["sice"] = sice_dict
        has_sice = True
        desc_parts.append(f"SICE {method.upper()}")
    else:
        for k in ("coeffs", "c0", "c1", "c2", "c3", "c4", "c5", "c6", "chf", "npf"):
            if ice.get(k) is not None:
                raise RequestError(f"ice: {k} requires a dissipation method (r19, d15, m18, or r21b)")
        desc_parts.append("no SICE dissipation (wind scaling only)")

    if "icewind" in spec["set"]:
        desc_parts.append(f"ICEWIND={spec['set']['icewind']}")

    out_cols = ["AICE"] + (["HICE"] if has_hice else []) + (["DISICE"] if has_sice else [])
    notes.append(f"sea ice ({', '.join(desc_parts)}); {', '.join(out_cols)} added to outputs")
    return True, has_hice, has_sice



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
    if isinstance(tr, str) and r > 0 and "crest" in ob:
        crest = float(ob["crest"])
        level = float(set_cfg["level"]) if isinstance(set_cfg, dict) and "level" in set_cfg else 0.0
        if crest <= level:
            raise RequestError(
                f"obstacle {name}: crest ({crest:g} m) is at or below water level ({level:g} m) "
                f"with reflection {r:g}; SWAN's {tr.lower()} transmission can approach 1.0 for "
                f"submerged crests and abort with Kt^2 + Kr^2 > 1. Set reflection: 0 for a "
                f"submerged structure or raise crest above water level."
            )
    if r:
        out["reflection"] = {"coef": r} | ({"diffuse": ob["diffuse"]} if ob.get("diffuse") else {})
        how += f", reflects {r:g} of the wave height" + (" (diffuse)" if ob.get("diffuse") else " (specular)")
    else:
        how += ", no reflection" + ("" if "reflection" in ob else
                                    " (default; rubble mounds reflect about 0.3-0.5, vertical walls up to 0.9)")
    notes.append(f"obstacle {name}: {len(line)}-point line, {_line_length_m(line, coords == 'spherical'):.0f} m; {how}")
    if ob.get("estimated"):
        notes.append(f"obstacle {name}: position and shape are ESTIMATED, not surveyed")
    if ob.get("note"):
        # the note is the user's free text (often copied between sensitivity variants);
        # the values the run uses are in the line above, so flag a note that disagrees
        note = str(ob["note"])
        clash = _note_clashes(note, ob)
        notes.append(f"obstacle {name}: user note: {note}"
                     + (f" [NOTE OUT OF DATE: {'; '.join(clash)}]" if clash else ""))
    return name, out, notes


_NOTE_NUM = r"([+-]?\d+(?:\.\d+)?)"


def _note_clashes(note: str, ob: dict) -> list[str]:
    """Values a free-text obstacle note states for crest/reflection/transmission that differ
    from the values the obstacle actually uses ("crest +3.0 m" in the note, crest: 2 given)."""
    out = []
    checks = (("crest", r"crest\D{0,12}?" + _NOTE_NUM + r"\s*m\b", "crest", "{:+g} m"),
              ("reflection", r"reflect\w*\D{0,12}?" + _NOTE_NUM, "reflection", "{:g}"),
              ("transmission", r"transmi\w*\D{0,12}?" + _NOTE_NUM, "transmission", "{:g}"))
    for label, pat, key, fmt in checks:
        if key not in ob or isinstance(ob[key], (str, dict, list, tuple, bool)):
            continue
        used = float(ob[key])
        for m in re.finditer(pat, note, re.I):
            said = float(m.group(1))
            if abs(said - used) > 1e-6 * max(1.0, abs(used)):
                out.append(f"it says {label} {fmt.format(said)}, the run uses {fmt.format(used)}")
                break
    return out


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
        if _is_unstructured(g):          # no cell size or grid lines on a mesh (the bbox grid is not used)
            hs = getattr(g, "report", {}).get("obstacle_size_m")
            if hs:
                notes.append(f"obstacle {name} ({length:.0f} m): mesh refined to {hs:g} m along it")
            moved = 0
        elif length < max(dxm, dym):
            notes.append(f"obstacle {name} ({length:.0f} m) is shorter than one cell ({max(dxm, dym):.0f} m): "
                         "SWAN may not see it; use a finer grid or nest")
        if not _is_unstructured(g):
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


def _group_speed(f: float, h) -> np.ndarray:
    """Linear-theory group speed (m/s) of frequency ``f`` (Hz) at depths ``h`` (m)."""
    h = np.asarray(h, float)
    w = 2 * math.pi * f
    k0h = w * w * h / G
    kh = np.where(k0h < 1, np.sqrt(k0h), k0h)
    for _ in range(30):                                   # Newton on kh tanh(kh) = k0h
        t = np.tanh(kh)
        kh = kh - (kh * t - k0h) / (t + kh * (1 - t * t))
    n = 0.5 * (1 + 2 * kh / np.sinh(np.minimum(2 * kh, 700.0)))
    return n * w * h / kh


def _fastest_group_speed(f: float, bathy, g, level: float = 0.0) -> float:
    """Largest group speed of frequency ``f`` over the wet grid points at water level ``level``
    (deep water if the bathymetry can't tell). It peaks at an intermediate depth, about 1.2
    times the deep-water value."""
    try:
        X, Y = g.coords_2d()
        si, sj = max(1, X.shape[1] // 400), max(1, X.shape[0] // 400)
        xs, ys = X[::sj, ::si].ravel(), Y[::sj, ::si].ravel()
        fin = np.isfinite(xs) & np.isfinite(ys)
        d = np.asarray(bathy.depth_at(xs[fin], ys[fin]), float) + level
        d = d[np.isfinite(d) & (d > 0.05)]
        if d.size:
            return float(np.max(_group_speed(f, d)))
    except Exception:      # noqa: BLE001
        pass
    return G / (4 * math.pi * f)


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


ZONE_KEYS = {"name", "polygon", "note"}


def _zones(req: dict, g: PV.Grid, folder: Path, notes: list[str]) -> bool:
    """Named polygons for basin/zone Hs statistics -> folder/zones.json. Returns True when
    the grid has zones (they need the map output)."""
    from . import bathyedit as BE
    zs = req.get("zones")
    if not zs:
        return False
    if not isinstance(zs, list):
        raise RequestError("zones: give a list of {name, polygon} (polygon: corner list or GeoJSON file)")
    out, seen = [], set()
    bx0, by0, bx1, by1 = g.bbox()
    for i, z in enumerate(zs):
        if not isinstance(z, dict) or "polygon" not in z:
            raise RequestError(f"zones[{i}] needs a polygon (corner list or GeoJSON file) and a name")
        bad = set(z) - ZONE_KEYS
        if bad:
            raise RequestError(f"zones[{i}]: unknown keys {sorted(bad)}; allowed {sorted(ZONE_KEYS)}")
        name = str(z.get("name", f"zone{i + 1}"))
        if name in seen:
            raise RequestError(f"zones: name {name!r} used twice")
        seen.add(name)
        try:
            polys = BE.polygons(z["polygon"])
        except (ValueError, KeyError, OSError) as e:
            raise RequestError(f"zone {name}: {e}") from None
        if not polys:
            raise RequestError(f"zone {name}: empty polygon")
        allp = np.vstack(polys)
        if allp[:, 0].max() < bx0 or allp[:, 0].min() > bx1 or allp[:, 1].max() < by0 or allp[:, 1].min() > by1:
            raise RequestError(f"zone {name} lies outside its grid ({bx0}..{bx1}, {by0}..{by1})")
        out.append({"name": name, "polygons": [p.tolist() for p in polys]})
    (folder / "zones.json").write_text(json.dumps(out), encoding="utf-8")
    notes.append(f"zone statistics (mean and max Hs over the wet map cells inside each polygon) for "
                 f"{', '.join(z['name'] for z in out)}")
    return True


def _outputs(req: dict, g: PV.Grid, stem: str, folder: Path, tm: dict | None, has_wind: bool,
             has_wlev: bool = False, has_setup: bool = False, has_cur: bool = False,
             extra_cols: tuple[str, ...] = (), notes: list[str] | None = None) -> list:
    outs = []
    notes = [] if notes is None else notes
    tq = ["TIME"] if tm else []
    wq = (["WATLEV"] if has_wlev else []) + (["SETUP"] if has_setup else [])
    cq = ["VEL"] if has_cur else []
    eq = list(extra_cols)
    pts = req.get("points") or []
    if pts:
        names = [p.get("name", f"P{i + 1}") for i, p in enumerate(pts)]
        for n in names:
            if isinstance(n, bool) or n is None:
                raise RequestError(f"point name {n!r}: YAML read a bare word (OFF/ON/YES/NO) as a "
                                   "boolean; put the name in quotes")
        names = [str(n) for n in names]
        (folder / "PTS.names").write_text("\n".join(names) + "\n", encoding="utf-8")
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
        q = tq + ["XP", "YP", "DEP"] + wq + ["HS", "TPS", "RTP", "TM01", "DIR", "PDIR", "DSPR"] + (["WIND"] if has_wind else []) + cq + ["QB"] + eq
        outs.append({"points": {"name": "PTS", "xy": xy},
                     "requests": [{"table": {"header": True, "file": f"{stem}_pts.tab", "quantities": q,
                                             **_out_times(tm, "output")}},
                                  {"specout": {"dim": _spec_dim(req), "file": f"{stem}_pts.spc",
                                               **_out_times(tm, "output")}}]})
    # plain names keep their file; an accented one that would share it gets a hash
    tstems = {nm.lower() for t in req.get("transects") or [] if (nm := str(t.get("name", ""))[:8]).isascii()}
    for i, t in enumerate(req.get("transects") or []):
        full = str(t.get("name", f"T{i + 1}"))
        nm = full[:8]
        if len(nm.encode("utf-8")) > 8:      # SWAN's limit is 8 bytes, not 8 letters
            nm = ascii_name(full, 8, tstems)
            notes.append(f"transect '{full}' is called '{nm}' in the results (SWAN set names hold 8 bytes)")
        tstem = ascii_name(nm.lower(), 8, tstems)
        tstems.add(tstem)
        outs.append({"curve": {"name": nm, "start": list(t["start"]), "segments": [[int(t.get("n", 50)), *t["end"]]]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_{tstem}.tab",
                                             "quantities": tq + ["XP", "YP", "DIST", "DEP"] + wq + ["HS", "TPS", "TM01", "DIR"] + cq + eq,
                                             **_out_times(tm, "output")}}]})
    if req.get("map", True):
        mq = tq + ["XP", "YP", "DEP"] + wq + ["HS", "TPS", "TM01", "DIR"] + cq + ["QB", "DISSURF"] + eq
        mreq = [{"table": {"header": True, "file": f"{stem}_map.tab", "quantities": mq,
                           **_out_times(tm, "map_output")}}]
        if getattr(g, "is_curvilinear", False) or getattr(g, "is_unstructured", False):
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
    # R01C-05: the request title is presentation only; it is kept out of the deck so a title edit
    # never changes what SWAN runs (and never forces a rerun)
    pname = name if len(name.encode("utf-8")) <= 16 else ascii_name(name, 16)     # 16 bytes in SWAN
    spec: dict = {"project": {"name": pname, "nr": "A1", "titles": []}}
    st = {"convention": "nautical"}
    wl = base.get("water_level")
    wlp = None
    if wl not in (None, 0, {}):
        lvl, wlp = _water_level(wl, g, tm, coords)
        if lvl:
            st["level"] = lvl
            notes.append(f"water level raised {lvl:g} m everywhere (SET LEVEL)")
    if coords == "spherical" and isinstance(bathy, PV.ElevationGrid):
        st["depmin"] = 0.05
    spec["set"] = st
    spec["mode"] = {"nonstationary": bool(tm), "dim": 2}
    spec["coordinates"] = coords
    wv = base.get("waves")
    try:
        cell_m = max(_metres(g, coords == "spherical"))
    except (AttributeError, TypeError):      # unstructured meshes: no single cell size
        cell_m = None
    sp = _spectrum(wv, req.get("spectrum", base.get("spectrum")), cell_m, notes)
    if _is_unstructured(g):
        spec["grid"] = {"type": "unstructured", "read": {"format": "triangle", "file": g.mesh_file},
                        "spectrum": sp}
        gkind = None
    elif getattr(g, "is_curvilinear", False):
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
    if gkind is None:
        notes.append(f"unstructured mesh {g.mesh_file}.node/.ele: {g.report['nodes']} nodes, "
                     f"{g.report['triangles']} triangles (see mesh/mesh_report.md); spectrum {sp}")
        from .mesh_cost import estimate_runtime
        n_steps = 1 if not tm else max(1, int(round((tm["end"] - tm["start"]).total_seconds()
                                                     / max(float(tm["step"]), 1.0))))
        est = estimate_runtime(int(g.report["nodes"]), int(sp["msc"]) + 1, int(sp["mdc"]), n_steps=n_steps,
                               stationary=not tm)
        notes.append(f"{'warning: ' if est['warn'] else ''}estimated serial run time {est['label']} "
                     "(heuristic, from two measured mesh runs; docs/kb/meshing.md)")
    else:
        notes.append(f"{gkind} {g.mx}x{g.my} cells of {g.dx:g} x {g.dy:g} {unit}"
                 + (f" (about {dxm:.0f} x {dym:.0f} m)" if coords == "spherical" else "")
                 + f"; spectrum {spec['grid']['spectrum']}")
    if _is_unstructured(g):
        if g.depth is None:
            raise RequestError("unstructured mesh: bathymetry is required")
        spec["inputs"] = [{"quantity": "bottom", "grid": {"type": "unstructured", "exception": -99.0},
                           "read": {"fac": 1, "file": f"{g.mesh_file}.bot", "idla": 1, "nhedf": 0,
                                    "format": "free"}}]
    else:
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
        except (ValueError, FileNotFoundError) as e:
            raise RequestError(f"waves: {e}") from None
        notes += getattr(bp, "notes", None) or []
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
        if _is_unstructured(g):
            b_spec = _unstructured_boundary(b_spec, g, folder)
            notes.append("boundary waves on mesh side(s) " + ", ".join(
                f"{s['name']} (marker {s['marker']})" for s in g.sides if s["box_side"] in sides))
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
    if _is_unstructured(g):
        for k in ("setup", "diffraction"):
            if req.get(k) or base.get(k):
                raise RequestError(f"{k}: SWAN 41.51 cannot do this on an unstructured mesh "
                                   "(SETUP not allowed; DIFFRACTION smoothing not available); use a regular grid")
    coastal = _coastal(req, base, g, bathy, wv, tm, coords, dxm, dym, notes, nest_file is not None,
                       grid_spec=spec["grid"], set_cfg=spec["set"])
    if coastal:
        if not isinstance(ph, dict):
            raise RequestError("obstacles, setup and diffraction need a physics preset or dict")
        ph = dict(ph) | coastal
    if isinstance(ph, dict) and ph.get("setup"):
        triad = ph.get("triad")
        if triad is True:
            triad = {"method": "lta"}
            ph = dict(ph, triad=triad)
        method = str(triad.get("method", "")).upper() if isinstance(triad, dict) else None
        if method == "LTA":
            notes.append("wave setup on: triads use TRIAD LTA instead of SWAN 41.51's DCTA, which can give NaN "
                         "when setup floods a dry point. Nearshore Hs and mean periods can differ even without flooding.")
        elif method == "DCTA":
            notes.append("wave setup on: explicit TRIAD DCTA can give NaN when setup floods a dry point")
    is_nest = nest_file is not None
    veg = req["vegetation"] if (is_nest and "vegetation" in req) else base.get("vegetation")
    mud = req["mud"] if (is_nest and "mud" in req) else base.get("mud")
    ice = req["ice"] if (is_nest and "ice" in req) else base.get("ice")
    has_veg, has_nplants = _resolve_vegetation(veg, g, tm, folder, stem, spec, ph, notes)
    wl_min = float(st.get("level", 0.0) or 0.0)
    if wlp is not None and hasattr(wlp, "range"):
        try:
            wl_min += float(min(wlp.range()))
        except Exception:  # noqa: BLE001
            pass
    has_mud = _resolve_mud(mud, g, tm, folder, stem, spec, ph, notes, bathy=bathy, wl_min=wl_min)
    has_ice, has_hice, has_sice = _resolve_ice(ice, g, tm, folder, stem, spec, ph, notes)
    spec["physics"] = ph
    num = dict(req.get("numerics", base.get("numerics")) or {})
    if ph.get("diffraction") and not tm and "stat" not in num:
        # manual, DIFFRACTION: without under-relaxation the iterations often do not converge
        num["stat"] = {"mxitst": 50, "alfa": 0.01}
        notes.append("diffraction: under-relaxation NUM STAT 50 0.01 (manual's advice for convergence)")
    if tm and "prop" not in num and not _is_unstructured(g):
        # SWAN 41.51 stops on the default higher-order scheme (S&L) at Courant numbers above 10,
        # taken with the first (lowest) frequency at the local depth (swancom5.ftn, MYU)
        wl_max = float(st.get("level", 0.0) or 0.0)
        if wlp is not None:
            wl_max += float(max(wlp.range()))
        cg = _fastest_group_speed(float(sp["flow"]), bathy, g, wl_max)
        min_cell = min(_min_metres(g, coords == "spherical"))
        cfl = cg * tm["step"] / min_cell
        if cfl > 10:
            num["prop"] = "bsbt"
            notes.append(f"Courant number ~{cfl:.0f} (group speed {cg:.1f} m/s of the lowest frequency, "
                         f"{float(sp['flow']):g} Hz, step "
                         f"{tm['step'] / 60:g} min, cell {min_cell:.0f} m): first-order PROP BSBT, "
                         f"which SWAN needs above ~10; use a shorter time.step for the S&L scheme")
    if num:
        spec["numerics"] = num

    extra_cols = []
    if has_veg or (isinstance(ph, dict) and ph.get("vegetation")):
        extra_cols.append("DISVEG")
        if has_nplants:
            extra_cols.append("NPLANTS")
    if has_mud or (isinstance(ph, dict) and ph.get("mud")):
        extra_cols.append("DISMUD")
    if has_ice:
        extra_cols.append("AICE")
        if has_hice:
            extra_cols.append("HICE")
        if has_sice:
            extra_cols.append("DISICE")
    elif isinstance(ph, dict) and ph.get("sice"):
        extra_cols.append("DISICE")
    if req.get("energy", base.get("energy", False)):
        # wave power: energy period Tm-1,0 and the energy transport vector (W/m), see swanagent.energy
        extra_cols += ["TMM10", "TRANSP"]
    if _zones(req, g, folder, notes) and not req.get("map", True):
        req = dict(req, map=True)
        notes.append("map output switched on for this grid: zone statistics are computed from it")
    spec["outputs"] = _outputs(req, g, stem, folder, tm, bool(w), wlp is not None,
                               bool(ph.get("setup")), has_cur, tuple(extra_cols), notes)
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
    spinup: dict | None = None      # stationary spin-up spec run first (unstructured meshes)
    hot_file: str | None = None     # hot file the spin-up writes and this run starts from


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
            if isinstance(dom.get("mesh"), dict):
                fix(dom["mesh"], "file")
                fix(dom["mesh"].get("coastline"), "path")
        b = part.get("bathymetry")
        if isinstance(b, dict):
            if isinstance(b.get("esri"), str):
                b["esri"] = {"path": b["esri"]}
            fix(b.get("esri"), "path")
            fix(b.get("file"), "path")
            if isinstance(b.get("gebco"), str):
                b["gebco"] = {"path": b["gebco"]}
            fix(b.get("gebco"), "path")
            fix(b.get("gebco"), "tid")
            fix(b, "tid")
            for e in b.get("edits") or []:
                fix(e, "land")
                fix(e, "polygon")
        for z in part.get("zones") or []:
            fix(z, "polygon")
        for ob in part.get("obstacles") or []:
            if isinstance(ob, dict):
                tr = ob.get("transmission")
                if isinstance(tr, dict):
                    fix(tr, "file")
                    for tk in ("trans1d", "trans2d"):
                        fix(tr.get(tk), "file")
        for k in ("vegetation", "mud", "ice"):
            blk = part.get(k)
            if isinstance(blk, dict):
                fix(blk, "grid")
                fix(blk.get("file"), "path")
                for z in blk.get("zones") or ():
                    fix(z, "polygon")
                for subk in ("aice", "hice"):
                    sub = blk.get(subk)
                    if isinstance(sub, dict):
                        fix(sub, "grid")
                        fix(sub.get("file"), "path")
    for k in ("wind", "waves", "water_level", "currents"):
        for key in ("era5", "era5_spectra", "ww3", "ww3_spectra", "series", "file", "grid"):
            fix(req.get(k), key)
    wv = req.get("waves")
    if isinstance(wv, dict):
        for wk in ("ww3", "ww3_spectra"):
            fix(wv.get(wk), "path")
    return req


def _cut(name, n: int) -> str:
    """The first ``n`` characters; a cut leaves no dot or blank at the end (Windows drops them)."""
    s = str(name)
    return s if len(s) <= n else s[:n].rstrip(". ")


def _nest_name(nest: dict, parent: str, i: int, taken=()) -> tuple[str, str]:
    """(run name, folder and file stem) of nest ``i`` of the run ``parent``. The stem is ASCII
    (``ascii_name``) and differs from the stems in ``taken`` when the name has other letters."""
    name = _cut(nest.get("name", f"{parent[:12]}_n{i + 1}"), 16)
    low = name.lower()
    return name, _cut(low, 12) if low.isascii() else ascii_name(low, 12, taken).rstrip(". ")


def _main_folder(stem: str) -> str:
    return stem.rstrip(". ")


def check_names(request: dict) -> None:
    """Run, nest and transect names become folders and files of the run: raise UnsafeNameError
    unless each one stays inside the run folder and every nest has a folder of its own."""
    def check(what, name):
        why = unsafe_name(name)
        if why:
            raise UnsafeNameError(f"{what} {name!r} {why}; rename it in the request")

    def transects(req):
        for i, t in enumerate(req.get("transects") or []):
            if isinstance(t, dict):         # always inside <run>_<transect>.tab: a dot or blank at the end is fine
                nm = str(t.get("name", f"T{i + 1}"))[:8]
                check("transect name", nm.rstrip(". ") or nm)

    def nests(req, parent):
        for i, n in enumerate(req.get("nests") or []):
            if not isinstance(n, dict):
                continue                    # build_runs says what is wrong
            name, stem = _nest_name(n, parent, i, seen)
            check("nest name", name)
            check("nest name", stem)
            if stem in seen or name.lower() in names:
                raise UnsafeNameError(f"nest name {name!r} repeats another run's name (upper and lower "
                                      "case are the same); rename it in the request")
            seen.add(stem)
            names.add(name.lower())
            transects(n)
            nests(n, name)

    main = str(request.get("name", "site"))[:16]
    check("request name", main.rstrip(". ") or main)        # <name>.swn: a dot or blank at the end is fine
    stem = _main_folder(ascii_name(main.lower(), 12))
    check("request name", stem)
    seen, names = {stem}, {main.lower()}
    transects(request)
    nests(request, main)


def build_runs(request: dict, folder: str | Path) -> list[PlannedRun]:
    """All runs of a request in order: the main grid, then one run per nest.
    Inputs of run i go to ``folder/<run name>`` (the main run uses ``folder`` itself when
    there are no nests). Relative file paths are taken from the current folder; use
    resolve_paths first for paths relative to a request file."""
    bad = set(request) - REQUEST_KEYS
    if bad:
        raise RequestError(f"unknown request keys {sorted(bad)}; allowed {sorted(REQUEST_KEYS)}")
    check_names(request)
    folder = Path(folder)
    coords = request.get("coordinates", "cartesian")
    if coords not in ("cartesian", "spherical"):
        raise RequestError("coordinates must be cartesian (metres) or spherical (lon/lat degrees)")
    sph = coords == "spherical"
    name = str(request.get("name", "site"))[:16]
    stem = ascii_name(name.lower(), 12)
    nests = request.get("nests") or []
    notes: list[str] = []
    request = _flexible(request, notes)
    tm = _timing(request.get("time"), notes)
    if "domain" not in request:
        raise RequestError("domain is required")
    g = _grid(request["domain"], sph)
    if not sph and isinstance(request.get("bathymetry"), dict) and "gebco" in request["bathymetry"]:
        raise RequestError("bathymetry.gebco is a lon/lat grid; set coordinates: spherical")
    bathy = _bathy(request.get("bathymetry"), g)
    request = _resolve_stofs(request, g, tm, folder, notes)
    main_dir = folder / _main_folder(stem) if nests else folder
    main_dir.mkdir(parents=True, exist_ok=True)
    if str(request["domain"].get("type", "regular")).lower() == "unstructured":
        if nests:
            raise RequestError("unstructured domain: nests are not supported yet (docs/specs/meshing.md, "
                               "section 12); refine with domain.mesh.size.zones instead")
        g = _mesh_grid(request, request["domain"], coords, bathy, main_dir, stem, notes)
    spec = _one_grid(request, request, g, bathy, main_dir, stem, name, tm, notes)

    runs = [PlannedRun(name, spec, notes, main_dir)]
    if getattr(g, "is_unstructured", False) and (spec.get("compute") or {}).get("stationary_start"):
        # SWAN 41.51 aborts on a second COMPUTE on an unstructured mesh ("Attempting to allocate
        # already allocated variable 'nfront'"), so the stationary start is its own run that
        # writes a hot file, and the time loop starts from it (INITIAL HOTSTART).
        import copy
        hot = f"{stem}_spin.hot"[:36]
        spin = copy.deepcopy(spec)
        spin["project"] = dict(spin.get("project") or {}, nr="S")
        spin["compute"] = dict(spin["compute"], stationary_only=True, hotfile=hot)
        spec["compute"] = dict(spec["compute"], stationary_start=False)
        spec.setdefault("boundary", {})["initial"] = {"hotstart": hot}
        runs[0].spinup, runs[0].hot_file = spin, hot
        notes.append(f"unstructured mesh: the stationary start runs separately (folder spinup/) and the time "
                     f"loop starts from its hot file {hot} (SWAN 41.51 allows one COMPUTE per mesh run)")

    seen = {_main_folder(stem)}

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
            nname, nstem = _nest_name(n, pname, i, seen)
            if nstem in seen or nname.lower() in [r.name.lower() for r in runs]:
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
                (pdir / pts_file).write_text("".join(f"{x:.6f} {y:.6f}\n" for x, y in ppts), encoding="utf-8")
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


def build_mesh_only(request: dict, folder: str | Path):
    """Build only the unstructured mesh of a request (``swanagent mesh build``)."""
    check_names(request)
    fnotes: list[str] = []
    request = _flexible(request, fnotes)
    dom = request.get("domain") or {}
    if str(dom.get("type", "regular")).lower() != "unstructured":
        raise RequestError("domain.type must be unstructured or flexible to build a mesh")
    coords = request.get("coordinates", "cartesian")
    sph = coords == "spherical"
    g = _grid(dom, sph)
    bathy = _bathy(request.get("bathymetry"), g)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    notes: list[str] = list(fnotes)
    stem = ascii_name(str(request.get("name", "site"))[:16].lower(), 12)
    mg = _mesh_grid(request, dom, coords, bathy, folder, stem, notes)
    for n in notes:
        print(f"  {n}")
    return mg


def build(request: dict, folder: str | Path) -> tuple[dict, list[str]]:
    """Return (swangen spec, assumptions) of the main run and write its input files into
    ``folder``. Nested runs: use build_runs."""
    if request.get("nests"):
        raise RequestError("this request has nests: use build_runs (or swanagent request)")
    r = build_runs(request, folder)[0]
    return r.spec, r.notes
