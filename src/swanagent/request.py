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

Choices the builder makes (all written to ``assumptions`` so the user can see them):
  - SET NAUTICAL, so every direction in and out is "coming from", clockwise from north;
  - boundary sides: every grid side whose outward normal is within 75 deg of the
    incoming wave direction and that is wet along most of its length;
  - spectral grid: full circle, 36 directions (10 deg), 0.03 Hz (or lower for long
    periods) to 1 Hz, about 10% frequency steps;
  - physics preset 'coastal': GEN3 (41.51 default: Van der Westhuysen whitecapping,
    Yan wind input), depth-induced breaking, bottom friction (JONSWAP 0.038), triads
    (41.51 default DCTA); without wind, quadruplets are switched off.
"""
from __future__ import annotations

import math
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
REQUEST_KEYS = {"name", "title", "coordinates", "domain", "bathymetry", "water_level", "waves",
                "wind", "physics", "points", "transects", "map", "spectrum", "numerics"}


class RequestError(ValueError):
    pass


def _grid(dom: dict) -> PV.Grid:
    x0, y0 = dom.get("origin", [0, 0])
    lx, ly = dom["length"]
    if "cells" in dom:
        mx, my = dom["cells"]
    elif "resolution" in dom:
        r = dom["resolution"]
        rx, ry = (r, r) if not isinstance(r, (list, tuple)) else r
        mx, my = max(1, round(lx / rx)), max(1, round(ly / ry))
    else:
        raise RequestError("domain needs resolution or cells")
    return PV.Grid(float(x0), float(y0), float(lx), float(ly), int(mx), int(my), float(dom.get("angle", 0)))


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
    if "gebco" in b:
        return PV.GEBCO(b["gebco"])
    raise RequestError(f"bathymetry: use depth, slope, file or gebco, not {sorted(b)}")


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


def build(request: dict, folder: str | Path) -> tuple[dict, list[str]]:
    """Return (swangen spec, assumptions) and write input files into ``folder``."""
    bad = set(request) - REQUEST_KEYS
    if bad:
        raise RequestError(f"unknown request keys {sorted(bad)}; allowed {sorted(REQUEST_KEYS)}")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = str(request.get("name", "site"))[:16]
    stem = name.lower()[:12]
    notes: list[str] = []
    if request.get("coordinates", "cartesian") != "cartesian":
        raise RequestError("only cartesian (metre) coordinates for now; spherical comes with real sites (step 2)")
    g = _grid(request["domain"])
    bathy = _bathy(request.get("bathymetry"), g)

    spec: dict = {"project": {"name": name, "nr": "A1", "titles": [request.get("title", "")][:1] if request.get("title") else []}}
    st = {"convention": "nautical"}
    if request.get("water_level"):
        st["level"] = request["water_level"]
    spec["set"] = st
    spec["mode"] = {"nonstationary": False, "dim": 2}
    spec["coordinates"] = "cartesian"
    spec["grid"] = {"type": "regular", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                    "cells": [g.mx, g.my], "spectrum": _spectrum(request.get("waves"), request.get("spectrum"))}
    notes.append(f"grid {g.mx}x{g.my} cells of {g.dx:g} x {g.dy:g} m; spectrum {spec['grid']['spectrum']}")
    spec["inputs"] = [bathy.write(g, folder, stem)]

    w = request.get("wind")
    if w:
        wp = PV.ConstantWind(w["speed"], w["dir"]) if "speed" in w else PV.ERA5Wind()
        spec.update(wp.spec(folder, stem))

    wv = request.get("waves")
    if wv:
        if "file" in wv:
            bp = PV.SpectrumFile(wv["file"], wv.get("seq", 1))
            wdir = wv.get("dir")
        else:
            bp = PV.ParametricWaves(wv["hs"], wv["tp"], wv["dir"], wv.get("spread", 25.0), wv.get("gamma", 3.3))
            wdir = wv["dir"]
        if wv.get("sides", "auto") == "auto":
            if wdir is None:
                raise RequestError("waves.sides 'auto' needs waves.dir")
            sides, why = pick_sides(wdir, g, bathy)
            notes += why
            notes.append(f"boundary waves on side(s) {', '.join(sides)} (facing waves from {wdir} deg)")
        else:
            sides = [s.upper() for s in wv["sides"]]
        spec["boundary"] = bp.conditions(sides, folder, stem)
    elif not w:
        raise RequestError("need boundary waves, wind or both")

    ph = request.get("physics", "coastal")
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
    spec["physics"] = ph
    if request.get("numerics"):
        spec["numerics"] = request["numerics"]

    outs = []
    pts = request.get("points") or []
    if pts:
        names = [str(p.get("name", f"P{i + 1}")) for i, p in enumerate(pts)]
        (folder / "PTS.names").write_text("\n".join(names) + "\n")
        q = ["XP", "YP", "DEP", "HS", "TPS", "RTP", "TM01", "DIR", "PDIR", "DSPR"] + (["WIND"] if w else [])
        outs.append({"points": {"name": "PTS", "xy": [[p["x"], p["y"]] for p in pts]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_pts.tab", "quantities": q}},
                                  {"specout": {"dim": "1d", "file": f"{stem}_pts.spc"}}]})
    for i, t in enumerate(request.get("transects") or []):
        nm = str(t.get("name", f"T{i + 1}"))[:8]
        outs.append({"curve": {"name": nm, "start": list(t["start"]), "segments": [[int(t.get("n", 50)), *t["end"]]]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_{nm.lower()}.tab",
                                             "quantities": ["XP", "YP", "DIST", "DEP", "HS", "TPS", "TM01", "DIR"]}}]})
    if request.get("map", True):
        outs.append({"frame": {"name": "MAP", "origin": [g.x0, g.y0], "angle": g.angle, "length": [g.lx, g.ly],
                               "cells": [g.mx, g.my]},
                     "requests": [{"table": {"header": True, "file": f"{stem}_map.tab",
                                             "quantities": ["XP", "YP", "DEP", "HS", "TPS", "TM01", "DIR"]}}]})
    if not outs:
        raise RequestError("ask for at least one of points, transects or map")
    spec["outputs"] = outs
    spec["compute"] = {}
    return spec, notes
