"""Local corrections to a gridded elevation (GMRT, GEBCO ...) for harbour-scale grids.

Global grids do not know a dredged basin, an entrance channel or where a 20 m wide mole
ends. ``bathymetry: {esri: ..., resample: ..., edits: [...]}`` resamples the elevation onto a
finer lon/lat grid covering the computational grid and then applies, in order:

  {land: POLYGONS, min_depth: 0.5, slope: 0.02}
        cells inside become dry (+3 m); wet cells outside that the source grid has dry or
        shallower than min_depth get min_depth + slope * distance to the nearest land cell
        (the source grid's shoreline is often 100 m off at this scale);
  {polygon: POLYGONS, depth: D}                set the depth to D (m below datum) inside;
  {polygon: POLYGONS, depth: D, mode: min}     deepen to at least D (a dredged channel);
  {polygon: POLYGONS, mode: fill}              replace by the depths around the polygon
                                               (remove a spike in the source grid).

POLYGONS is a list of [lon, lat] corners, a list of such lists, or a GeoJSON file of
Polygon / MultiPolygon features (``python -m swanagent.fetch osm-land`` writes one from the
OpenStreetMap coastline). Every edit takes an optional name and note, which go to the report.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

LAND_ELEV = 3.0      # m above datum, for cells an edit makes dry


def polygons(spec) -> list[np.ndarray]:
    """A polygon spec (corner list, list of corner lists, or GeoJSON path) -> list of (n, 2) arrays."""
    if isinstance(spec, (str, Path)):
        js = json.loads(Path(spec).read_text(encoding="utf-8"))
        feats = js.get("features", [js]) if js.get("type") == "FeatureCollection" or "features" in js else [js]
        out = []
        for f in feats:
            g = f.get("geometry", f)
            if g["type"] == "Polygon":
                out.append(np.asarray(g["coordinates"][0], float))
            elif g["type"] == "MultiPolygon":
                out += [np.asarray(p[0], float) for p in g["coordinates"]]
            else:
                raise ValueError(f"{spec}: {g['type']} geometry; edits need Polygon or MultiPolygon")
        return out
    a = spec
    if not a:
        return []
    if isinstance(a[0][0], (int, float)):
        a = [a]
    out = [np.asarray(p, float) for p in a]
    for p in out:
        if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3:
            raise ValueError("a polygon needs at least three [lon, lat] corners")
    return out


def inside(lon2d: np.ndarray, lat2d: np.ndarray, polys: list[np.ndarray]) -> np.ndarray:
    """Even-odd point-in-polygon test for every grid point (union over the polygons)."""
    m = np.zeros(lon2d.shape, bool)
    for p in polys:
        x, y = p[:, 0], p[:, 1]
        xj, yj = np.roll(x, 1), np.roll(y, 1)
        c = np.zeros(lon2d.shape, bool)
        for k in range(len(x)):
            if y[k] == yj[k]:
                continue
            cross = (y[k] > lat2d) != (yj[k] > lat2d)
            xint = (xj[k] - x[k]) * (lat2d - y[k]) / (yj[k] - y[k]) + x[k]
            c ^= cross & (lon2d < xint)
        m |= c
    return m


def resample(lon, lat, z, box, step):
    """Bilinear interpolation of z (ny, nx; lat ascending) onto a regular grid of ``step``
    degrees covering box = (lon0, lat0, lon1, lat1)."""
    lon0, lat0, lon1, lat1 = box
    nx = int(math.ceil((lon1 - lon0) / step)) + 1
    ny = int(math.ceil((lat1 - lat0) / step)) + 1
    lo = lon0 + step * np.arange(nx)
    la = lat0 + step * np.arange(ny)
    if lo[0] < lon[0] or lo[-1] > lon[-1] or la[0] < lat[0] or la[-1] > lat[-1]:
        raise ValueError("resample: the grid reaches past the elevation file")
    fx = np.interp(lo, lon, np.arange(len(lon)))
    fy = np.interp(la, lat, np.arange(len(lat)))
    i0 = np.clip(np.floor(fy).astype(int), 0, len(lat) - 2)
    j0 = np.clip(np.floor(fx).astype(int), 0, len(lon) - 2)
    wy = (fy - i0)[:, None]
    wx = (fx - j0)[None, :]
    a = z[np.ix_(i0, j0)]
    b = z[np.ix_(i0, j0 + 1)]
    c = z[np.ix_(i0 + 1, j0)]
    d = z[np.ix_(i0 + 1, j0 + 1)]
    out = (1 - wy) * ((1 - wx) * a + wx * b) + wy * ((1 - wx) * c + wx * d)
    return lo, la, out


def _distance_to(mask: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """Distance (m) from every cell to the nearest True cell of mask (chamfer, 8 neighbours)."""
    INF = 1e12
    d = np.where(mask, 0.0, INF)
    diag = math.hypot(dx, dy)
    steps = [((0, 1), dx), ((0, -1), dx), ((1, 0), dy), ((-1, 0), dy),
             ((1, 1), diag), ((1, -1), diag), ((-1, 1), diag), ((-1, -1), diag)]
    for _ in range(max(d.shape) * 2):
        old = d
        for (di, dj), w in steps:
            s = np.full_like(d, INF)
            si = slice(max(di, 0), d.shape[0] + min(di, 0))
            ti = slice(max(-di, 0), d.shape[0] + min(-di, 0))
            sj = slice(max(dj, 0), d.shape[1] + min(dj, 0))
            tj = slice(max(-dj, 0), d.shape[1] + min(-dj, 0))
            s[ti, tj] = d[si, sj] + w
            d = np.minimum(d, s)
        if np.array_equal(d, old):
            break
    return d


# ---------------------------------------------------------------- coastline -> land polygon
def _chains(ways: list[list[tuple]]) -> list[list[tuple]]:
    """Join coastline ways that share end nodes (OSM keeps the land on the left)."""
    ways = [list(w) for w in ways if len(w) >= 2]
    out = []
    while ways:
        c = ways.pop(0)
        grown = True
        while grown and c[0] != c[-1]:
            grown = False
            for k, w in enumerate(ways):
                if w[0] == c[-1]:
                    c += w[1:]
                elif w[-1] == c[0]:
                    c = w[:-1] + c
                else:
                    continue
                ways.pop(k)
                grown = True
                break
        out.append(c)
    return out


def _box_pos(p, box) -> float:
    """Position of a boundary point along the box perimeter, counter-clockwise from the SW corner."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    x, y = p
    if abs(y - y0) < 1e-12:
        return x - x0
    if abs(x - x1) < 1e-12:
        return w + (y - y0)
    if abs(y - y1) < 1e-12:
        return w + h + (x1 - x)
    return 2 * w + h + (y1 - y)


def _crossing(a, b, box):
    """Point where segment a->b (a inside, b outside, or the reverse) meets the box edge."""
    x0, y0, x1, y1 = box
    best = None
    for t_edge in ((0, x0), (0, x1), (1, y0), (1, y1)):
        ax, v = t_edge
        den = b[ax] - a[ax]
        if den == 0:
            continue
        t = (v - a[ax]) / den
        if 0 <= t <= 1:
            q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            if x0 - 1e-12 <= q[0] <= x1 + 1e-12 and y0 - 1e-12 <= q[1] <= y1 + 1e-12:
                if best is None or t < best[0]:
                    best = (t, q)
    return best[1]


def land_polygons(ways: list[list[tuple]], box) -> list[list[tuple]]:
    """Land polygons inside box from OSM coastline ways (land on the left of each way).

    Closed ways (islands, or the whole coast) are kept as they are. An open chain is cut to
    the box; each piece inside is closed along the box edge counter-clockwise, which keeps
    the land on the left, so the polygon is the land side."""
    x0, y0, x1, y1 = box
    ins = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1   # noqa: E731
    corners = [(x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    cpos = [_box_pos(c, box) for c in corners]
    P = 2 * (x1 - x0) + 2 * (y1 - y0)
    polys = []
    pieces = []
    for c in _chains(ways):
        if c[0] == c[-1] and all(ins(p) for p in c):
            polys.append(c[:-1])
            continue
        cur = None
        for k, p in enumerate(c):
            if ins(p):
                if cur is None:
                    cur = [_crossing(p, c[k - 1], box)] if k > 0 else None
                    if cur is None:
                        raise ValueError("coastline starts inside the box; use a box that the coast crosses")
                cur.append(p)
            elif cur is not None:
                cur.append(_crossing(c[k - 1], p, box))
                pieces.append(cur)
                cur = None
        if cur is not None:
            raise ValueError("coastline ends inside the box; use a box that the coast crosses")
    # close every piece along the box edge: from its exit go counter-clockwise to the next
    # entry of any piece (several pieces can share one land polygon)
    left = list(range(len(pieces)))
    while left:
        k = left.pop(0)
        poly = list(pieces[k])
        while True:
            t_exit = _box_pos(poly[-1], box)
            nxt = sorted(left + [k], key=lambda j: (_box_pos(pieces[j][0], box) - t_exit) % P)
            j = nxt[0]
            t_in = _box_pos(pieces[j][0], box)
            span = (t_in - t_exit) % P
            for cp, c in sorted(zip(cpos, corners), key=lambda u: (u[0] - t_exit) % P):
                if 0 < (cp - t_exit) % P < span:
                    poly.append(c)
            if j == k:
                break
            poly += pieces[j]
            left.remove(j)
        polys.append(poly)
    return polys


def osm_land(bbox, out, log=print, max_attempts: int = 3, history: list[dict] | None = None):
    """Fetch the OpenStreetMap coastline in bbox (OSM editing API, small boxes only) and
    write the land polygons as GeoJSON for ``edits: [{land: FILE}]``. Data (c)
    OpenStreetMap contributors, ODbL."""
    import urllib.request
    import xml.etree.ElementTree as ET
    from .retry import urlopen_with_retry
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    u = f"https://api.openstreetmap.org/api/0.6/map?bbox={lon0},{lat0},{lon1},{lat1}"
    req = urllib.request.Request(u, headers={"User-Agent": "swan-agent"})
    root = ET.fromstring(
        urlopen_with_retry(req, timeout=300, max_attempts=max_attempts, history=history, provider="osm_coastline")
    )
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.iter("node")}
    ways = []
    for w in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in w.findall("tag")}
        if tags.get("natural") == "coastline":
            ways.append([nodes[nd.get("ref")] for nd in w.findall("nd") if nd.get("ref") in nodes])
    if not ways:
        raise RuntimeError("no natural=coastline ways in the box")
    polys = land_polygons(ways, (lon0, lat0, lon1, lat1))
    feats = [{"type": "Feature", "properties": {"source": "OpenStreetMap natural=coastline, ODbL"},
              "geometry": {"type": "Polygon", "coordinates": [[list(map(lambda v: round(v, 7), p))
                                                               for p in poly + [poly[0]]]]}}
             for poly in polys]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    log(f"wrote {out}: {len(polys)} land polygon(s) from {len(ways)} coastline way(s)")
    return out


def apply(lon, lat, elev, edits: list[dict]) -> tuple[np.ndarray, list[str]]:
    """Apply the edits in order to elev (ny, nx, positive up); returns (elev, report lines)."""
    elev = np.array(elev, float)
    LON, LAT = np.meshgrid(lon, lat)
    dx = float(np.mean(np.diff(lon))) * 111_320.0 * math.cos(math.radians(float(np.mean(lat))))
    dy = float(np.mean(np.diff(lat))) * 111_320.0
    notes = []
    for i, e in enumerate(edits or []):
        if not isinstance(e, dict):
            raise ValueError(f"bathymetry edit {i + 1} must be a mapping")
        name = str(e.get("name", f"edit{i + 1}"))
        tail = f" ({e['note']})" if e.get("note") else ""
        if "land" in e:
            land = inside(LON, LAT, polygons(e["land"]))
            elev[land] = np.maximum(np.nan_to_num(elev[land], nan=LAND_ELEV), LAND_ELEV)
            dmin = float(e.get("min_depth", 0.5))
            slope = float(e.get("slope", 0.02))
            dist = _distance_to(land, dx, dy)
            ramp = -(dmin + slope * dist)
            fix = ~land & ~(elev <= -dmin)            # wet per the polygons, dry or too shallow here
            elev[fix] = ramp[fix]
            notes.append(f"bathymetry {name}: {land.sum()} cells made land, {fix.sum()} sea cells that the "
                         f"source had dry or under {dmin:g} m set to {dmin:g} m + {slope:g} x distance to land{tail}")
            continue
        mode = e.get("mode", "set")
        if "polygon" not in e or ("depth" not in e and mode != "fill"):
            raise ValueError(f"bathymetry edit {name}: give land, or polygon and depth (or mode: fill)")
        m = inside(LON, LAT, polygons(e["polygon"]))
        if not m.any():
            notes.append(f"bathymetry {name}: polygon covers no grid point, nothing changed")
            continue
        before = -elev[m]
        if mode == "fill":
            # replace by inverse-distance weighting from the wet cells just outside the polygon
            near = _distance_to(m, dx, dy)
            ring = ~m & (near <= 2.5 * max(dx, dy)) & (elev < 0)
            if not ring.any():
                raise ValueError(f"bathymetry edit {name}: no wet cells around the polygon to fill from")
            rx, ry, rz = LON[ring] * dx / np.mean(np.diff(lon)), LAT[ring] * dy / np.mean(np.diff(lat)), elev[ring]
            ix, iy = LON[m] * dx / np.mean(np.diff(lon)), LAT[m] * dy / np.mean(np.diff(lat))
            w = 1.0 / ((ix[:, None] - rx[None, :]) ** 2 + (iy[:, None] - ry[None, :]) ** 2 + 1e-6)
            elev[m] = (w @ rz) / w.sum(axis=1)
            notes.append(f"bathymetry {name}: {m.sum()} cells ({np.nanmin(before):.1f} to {np.nanmax(before):.1f} m) "
                         f"filled from the surrounding depths ({-elev[m].min():.1f} to {-elev[m].max():.1f} m){tail}")
            continue
        d = float(e["depth"])
        if mode == "set":
            elev[m] = -d
            how = f"depth set to {d:g} m"
        elif mode == "min":
            elev[m] = np.minimum(np.nan_to_num(elev[m], nan=-d), -d)
            how = f"deepened to at least {d:g} m"
        else:
            raise ValueError(f"bathymetry edit {name}: mode is set, min or fill, not {mode!r}")
        notes.append(f"bathymetry {name}: {how} over {m.sum()} cells (was {np.nanmin(before):.1f} to "
                     f"{np.nanmax(before):.1f} m){tail}")
    return elev, notes
