"""Coastline loading and cleaning for unstructured meshes (workflow ``meshing``).

Land polygons (GeoJSON from ``fetch coast``/``fetch osm-land``, a user file, GSHHG, or the
0 m contour of a bathymetry grid) are turned into one clean water polygon that Triangle can
mesh: repaired, cut to the domain, with lakes, tiny islands, moles narrower than about one
element and channels narrower than about two elements removed. Every removal is logged, so
nothing disappears silently. See ``docs/specs/meshing.md`` section 4 and
``docs/kb/meshing.md``.

All geometry work is done in metres in a local equirectangular projection (:class:`LocalProj`).
Needs ``shapely>=2`` (extra ``mesh``), imported inside the functions.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

R_EARTH = 6371008.8          # mean Earth radius, m
SIDES = ("S", "E", "N", "W")  # box sides in counter-clockwise order from the south-west corner


@dataclass
class LocalProj:
    """Local equirectangular projection about (lon0, lat0): x = R cos(lat0) dlon, y = R dlat.

    Spherical requests are meshed in metres with this and written back in degrees; across 1
    degree of latitude near the equator its scale error is under 2%.
    """
    lon0: float
    lat0: float
    spherical: bool = True

    @property
    def kx(self) -> float:
        return R_EARTH * math.cos(math.radians(self.lat0)) * math.pi / 180 if self.spherical else 1.0

    @property
    def ky(self) -> float:
        return R_EARTH * math.pi / 180 if self.spherical else 1.0

    def fwd(self, lon, lat):
        lon, lat = np.asarray(lon, float), np.asarray(lat, float)
        if not self.spherical:
            return lon.copy(), lat.copy()
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky

    def inv(self, x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        if not self.spherical:
            return x.copy(), y.copy()
        return x / self.kx + self.lon0, y / self.ky + self.lat0

    def geom_fwd(self, g):
        import shapely
        return shapely.transform(g, lambda c: np.column_stack(self.fwd(c[:, 0], c[:, 1])))

    def geom_inv(self, g):
        import shapely
        return shapely.transform(g, lambda c: np.column_stack(self.inv(c[:, 0], c[:, 1])))


# ----------------------------------------------------------------------------- loading
# Overture base/land classes with subtype "land" that are not land: OpenStreetMap
# place=archipelago polygons outline whole island groups, sea included.
NOT_LAND_CLASSES = frozenset({"archipelago"})

def load_land(path, kind: str = "auto"):
    """Land polygons from a GeoJSON file -> list of shapely (Multi)Polygons in lon/lat.

    Overture ``base/land`` files (``fetch coast``) carry natural features (forest, wetland,
    peaks) as well as the coastline-derived land; only ``subtype == "land"`` is kept there,
    and ``class == "archipelago"`` is dropped: those are OpenStreetMap place=archipelago
    outlines that cover the sea between islands (e.g. 114-128 E over Nusa Tenggara), not land.
    Other files are taken whole (every Polygon/MultiPolygon feature).
    """
    import shapely.geometry
    feats = json.loads(Path(path).read_text(encoding="utf-8"))["features"]
    has_sub = any("subtype" in (f.get("properties") or {}) for f in feats)
    out = []
    for f in feats:
        p = f.get("properties") or {}
        if has_sub and kind in ("auto", "overture") and p.get("subtype") not in (None, "land"):
            continue
        if has_sub and kind in ("auto", "overture") and p.get("class") in NOT_LAND_CLASSES:
            continue
        g = shapely.geometry.shape(f["geometry"])
        if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_empty:
            out.append(g)
    return out


def load_shapefile(path, bbox=None):
    """Land polygons from a shapefile (e.g. GSHHG ``GSHHS_f_L1.shp``) -> list of shapely
    geometries in the file's coordinates, only shapes whose bbox overlaps ``bbox``.
    Needs ``pyshp`` (extra ``mesh``)."""
    try:
        import shapefile
    except ImportError as e:  # pragma: no cover - depends on the extra
        raise RuntimeError("reading shapefiles needs pyshp: pip install -e .[mesh]") from e
    import shapely.geometry
    out = []
    with shapefile.Reader(str(path)) as r:
        for sh in r.iterShapes():
            if bbox is not None:
                x0, y0, x1, y1 = sh.bbox
                if x0 > bbox[2] or x1 < bbox[0] or y0 > bbox[3] or y1 < bbox[1]:
                    continue
            g = shapely.geometry.shape(sh.__geo_interface__)
            if g.geom_type in ("Polygon", "MultiPolygon") and not g.is_empty:
                out.append(g)
    return out


def land_from_contour(x, y, depth, level: float = 0.0):
    """Land polygons (cells with depth <= level, depth positive down) from a regular grid.

    ``x`` (nx,), ``y`` (ny,), ``depth`` (ny, nx); NaN counts as land. Cells are merged into
    polygons in the grid's own coordinates. The coastline is only as fine as the grid.
    """
    import shapely
    dry = ~(np.asarray(depth, float) > level)
    dx = np.diff(x).mean() if len(x) > 1 else 1.0
    dy = np.diff(y).mean() if len(y) > 1 else 1.0
    jj, ii = np.nonzero(dry)
    if not len(ii):
        return []
    boxes = shapely.box(x[ii] - dx / 2, y[jj] - dy / 2, x[ii] + dx / 2, y[jj] + dy / 2)
    u = shapely.union_all(boxes)
    return [u.simplify(0.0)]


# ----------------------------------------------------------------------------- cleaning
@dataclass
class CleanResult:
    water: object                       # shapely Polygon in metres (one connected body)
    land: object                        # cleaned land inside the domain, metres
    open_lines: dict                    # side name -> LineString of open boundary, metres
    log: list = field(default_factory=list)   # dicts: step, what, area_m2, x, y

    def summary(self) -> dict:
        out: dict = {}
        for e in self.log:
            k = f"{e['step']}:{e['what']}"
            out[k] = out.get(k, 0) + 1
        return out


def domain_polygon(domain: dict, proj: LocalProj):
    """Domain (request ``domain``: origin+length, or polygon) -> shapely Polygon in metres."""
    import shapely.geometry
    if "polygon" in domain:
        pts = np.asarray(domain["polygon"], float)
    else:
        (x0, y0), (lx, ly) = domain["origin"], domain["length"]
        pts = np.array([[x0, y0], [x0 + lx, y0], [x0 + lx, y0 + ly], [x0, y0 + ly]], float)
    x, y = proj.fwd(pts[:, 0], pts[:, 1])
    poly = shapely.geometry.Polygon(np.column_stack([x, y]))
    if not poly.is_valid:
        raise ValueError("domain polygon is not valid (self-intersecting?)")
    return shapely.geometry.polygon.orient(poly, 1.0)


def domain_sides(dpoly, domain: dict) -> dict:
    """Name -> LineString for each side of the domain polygon (box: S, E, N, W; polygon: 0..n-1,
    edge k runs from vertex k to k+1 in counter-clockwise order)."""
    import shapely.geometry
    c = np.asarray(dpoly.exterior.coords)[:-1]
    n = len(c)
    if "polygon" not in domain and n == 4:
        # orient() made it CCW starting from the first vertex given (the south-west corner)
        k0 = int(np.argmin(c[:, 0] + c[:, 1]))
        c = np.roll(c, -k0, axis=0)
        names = list(SIDES)
    else:
        names = [str(k) for k in range(n)]
    return {names[k]: shapely.geometry.LineString([c[k], c[(k + 1) % n]]) for k in range(n)}


def _parts(g):
    if g.is_empty:
        return []
    return list(g.geoms) if hasattr(g, "geoms") else [g]


def _polys(g):
    return [p for p in _parts(g) if p.geom_type == "Polygon" and not p.is_empty] + \
           [q for p in _parts(g) if p.geom_type in ("MultiPolygon", "GeometryCollection") for q in _polys(p)]


def _log(res_log, step, what, g, **extra):
    c = g.representative_point()
    e = {"step": step, "what": what, "area_m2": round(float(g.area), 1),
         "x": round(float(c.x), 1), "y": round(float(c.y), 1)}
    e.update(extra)
    res_log.append(e)


def clean(land, dpoly, sides: dict, open_sides, h_coast: float, *, h_min: float | None = None,
          min_island_area: float | None = None, mole_width: float | None = None,
          channel_width: float | None = None, keep=(), simplify: float | None = None,
          log=None) -> CleanResult:
    """Cleaned water body (metres) from land polygons (metres) and the domain polygon.

    ``open_sides``: names in ``sides`` that are open sea ("auto": sides that are at least 50%
    water). ``keep``: polygons (metres) inside which nothing is removed (``clean.resolve``).
    Thresholds default to the spec's auto values: islands below ``(2 h)^2`` or narrower than
    ``h``, land features narrower than ``h`` (moles), water channels narrower than ``2 h``.
    """
    import shapely
    import shapely.geometry
    h = float(h_coast)
    h_min = float(h_min or h / 3)
    a_isl = (2 * h) ** 2 if min_island_area is None else float(min_island_area)
    w_mole = h if mole_width is None else float(mole_width)
    w_chan = 2 * h if channel_width is None else float(channel_width)
    tol = h / 4 if simplify is None else float(simplify)
    keep_u = shapely.union_all(list(keep)) if keep else shapely.geometry.Polygon()
    L: list = []
    say = log or (lambda *_: None)

    # 1. repair + dissolve + clip (margin so coast segments along the edge stay whole)
    margin = dpoly.buffer(2 * h, join_style="mitre")
    geoms = [shapely.make_valid(g) for g in land]
    land_u = shapely.union_all([g for g in geoms if not g.is_empty]) if geoms else shapely.geometry.Polygon()
    land_u = shapely.make_valid(land_u.intersection(margin))
    land_u = shapely.union_all(_polys(land_u)) if _polys(land_u) else shapely.geometry.Polygon()
    say(f"  land: {len(geoms)} polygon(s) dissolved, {land_u.area / 1e6:.1f} km2 in the domain")

    # 2. thin land features (moles, jetties, spits) narrower than w_mole: opening of land
    if not land_u.is_empty and w_mole > 0:
        opened = land_u.buffer(-w_mole / 2, join_style="mitre").buffer(w_mole / 2, join_style="mitre")
        thin = land_u.difference(opened)
        removed = []
        for p in _polys(thin):
            if p.area < 0.25 * w_mole ** 2 or p.within(keep_u):
                continue                      # corner slivers of the opening, or kept
            if p.buffer(-w_mole / 4).is_empty:  # really thin (not a corner of a wide shape)
                removed.append(p)
                _log(L, "narrow", "land feature removed", p,
                     length_m=round(float(p.length / 2), 1))
        if removed:
            land_u = land_u.difference(shapely.union_all(removed).buffer(1e-6))

    # 3. water body, narrow channels closed, then keep what touches an open side
    water = shapely.make_valid(dpoly.difference(land_u))
    if w_chan > 0:
        closed = water.buffer(-w_chan / 2, join_style="mitre").buffer(w_chan / 2, join_style="mitre")
        narrow = water.difference(closed)
        cut = []
        for p in _polys(narrow):
            if p.area < 0.25 * w_chan ** 2 or p.within(keep_u):
                continue
            if p.buffer(-w_chan / 4).is_empty:
                cut.append(p)
        if cut:
            cu = shapely.union_all(cut)
            water = shapely.make_valid(water.difference(cu.buffer(1e-6)))
            for p in _polys(cu):
                _log(L, "narrow", "channel closed", p)

    if open_sides == "auto":
        open_sides = [k for k, ln in sides.items()
                      if ln.intersection(water.buffer(1.0)).length >= 0.5 * ln.length]
    open_sides = [str(s).upper() if str(s).upper() in SIDES else str(s) for s in open_sides]
    bad = [s for s in open_sides if s not in sides]
    if bad:
        raise ValueError(f"open side(s) {bad} not in domain sides {list(sides)}")
    if not open_sides:
        raise ValueError("no open side: the domain has no water along any side")
    open_u = shapely.union_all([sides[s] for s in open_sides])
    parts = _polys(water)
    kept = [p for p in parts if p.buffer(1.0).intersects(open_u)]
    for p in parts:
        if p not in kept:
            _log(L, "connect", "enclosed water dropped", p)
    if not kept:
        raise ValueError("no water body touches the open side(s)")
    main = max(kept, key=lambda p: p.area)
    for p in kept:
        if p is not main:
            _log(L, "connect", "separate water body dropped", p)
    water = main

    # 4. islands (holes): drop small or narrow ones
    holes = []
    for ring in water.interiors:
        isl = shapely.geometry.Polygon(ring)
        if isl.within(keep_u):
            holes.append(ring)
        elif isl.area < a_isl or isl.buffer(-h / 2).is_empty:
            _log(L, "islands", "island dropped", isl)
        else:
            holes.append(ring)
    water = shapely.geometry.Polygon(water.exterior, holes)

    # 5. simplify (topology preserving), then resample rings at about h
    if tol > 0:
        water = water.simplify(tol, preserve_topology=True)
        water = shapely.make_valid(water)
        if water.geom_type != "Polygon":
            water = max(_polys(water), key=lambda p: p.area)
    water = shapely.geometry.polygon.orient(water, 1.0)
    water = _resample(water, h, h_min)

    # 6. checks
    if not water.is_valid:
        raise ValueError(f"cleaned water polygon is invalid: {shapely.is_valid_reason(water)}")
    land_out = shapely.make_valid(dpoly.difference(water))
    for s in open_sides:
        if sides[s].intersection(water.buffer(1.0)).length < 1.0:
            raise ValueError(f"open side {s} has no water after cleaning")
    say(f"  water: {water.area / 1e6:.1f} km2, {len(water.interiors)} island(s); "
        + ", ".join(f"{k} {v}" for k, v in CleanResult(water, land_out, {}, L).summary().items()))
    return CleanResult(water, land_out, {s: sides[s] for s in open_sides}, L)


def _resample(poly, h, h_min, min_angle: float = 30.0):
    """Drop ring vertices closer than h_min/2 to the previous one and cut back spikes: vertices
    whose angle on either side (water or land) is below ``min_angle``: the wedge is cut where it
    is h/2 wide, or the tip dropped if that is past a neighbour (Triangle cannot keep its angle
    bound next to small input angles). Densifying to the local size is done later
    by ``mesh.triangulate`` with the size function."""
    import shapely
    import shapely.geometry

    def ring(coords):
        c = np.asarray(coords)[:-1]
        keep = [0]
        for k in range(1, len(c)):
            if np.hypot(*(c[k] - c[keep[-1]])) >= h_min / 2:
                keep.append(k)
        if len(keep) > 3 and np.hypot(*(c[keep[-1]] - c[keep[0]])) < h_min / 2:
            keep.pop()
        c = c[keep]
        for _ in range(len(c)):
            if len(c) <= 4:
                break
            a = np.roll(c, 1, axis=0) - c
            b = np.roll(c, -1, axis=0) - c
            cosang = (a * b).sum(1) / np.maximum(np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-12)
            ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))   # 0..180, either side
            bad = np.nonzero(ang < min_angle)[0]
            if not len(bad):
                break
            k = bad[np.argmin(ang[bad])]
            la, lb = np.linalg.norm(a[k]), np.linalg.norm(b[k])
            # truncate the wedge where it is h/2 wide; if that is past a neighbour, drop the tip
            ell = (h / 2) / (2 * math.sin(math.radians(max(ang[k], 0.5)) / 2))
            if ell < 0.9 * min(la, lb):
                p1 = c[k] + a[k] / la * ell
                p2 = c[k] + b[k] / lb * ell
                c = np.vstack([c[:k], p1, p2, c[k + 1:]])
            else:
                c = np.delete(c, k, axis=0)
        return c

    ext = ring(poly.exterior.coords)
    holes = [ring(r.coords) for r in poly.interiors]
    p = shapely.geometry.Polygon(ext, [hh for hh in holes if len(hh) >= 3])
    if not p.is_valid:
        p = shapely.make_valid(p)
        p = max(_polys(p), key=lambda q: q.area)
    return shapely.geometry.polygon.orient(p, 1.0)
