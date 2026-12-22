"""Unstructured triangular meshes for SWAN (workflow ``meshing``).

Pipeline: cleaned water polygon (``coast.clean``) -> size function on a background grid
(distance to coast, wavelength change, shallow floor, zones, output points, gradient limit)
-> Triangle with per-triangle area limits -> quality checks against SWAN 41.51's hard rules
(max angle 143 deg, 4-10 triangles per interior vertex) -> boundary markers (open sides 1..k,
land 999) -> depths at the nodes -> Triangle ``.node``/``.ele`` + ``.bot`` + ``sides.json``.

See ``docs/specs/meshing.md`` and ``docs/kb/meshing.md``. Optional dependencies (``triangle``,
``shapely``, ``scipy``; extra ``mesh``) are imported inside the functions, so importing this
module never fails.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

G = 9.81
LAND_MARKER = 999            # = SWAN's default [excmark]: left out of boundary conditions
SWAN_MAX_ANGLE = 143.0       # SWAN 41.51 READGRID UNSTRUC: error above this
SWAN_VALENCE = (4, 10)       # SWAN 41.51: triangles per interior vertex
WARN_MIN_ANGLE = 25.0
HARD_MIN_ANGLE = 20.0
WARN_MAX_ANGLE = 120.0
MIN_DEPTH = 0.5              # m, depth given to coastal nodes the bathymetry marks dry
RAMP_SLOPE = 0.02            # depth gain per m from the coast for those nodes (as bathyedit)
HARD_SIZE_RATIO = 3.0        # neighbour element size ratio that fails a mesh (heuristic)
WARN_NODES = 50_000          # mesh node count that gets a size/run-time warning (heuristic)
AREA_FACTOR = 1.7           # Triangle's refinement leaves triangles ~0.6 of the area limit: ask for more


class MeshError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- sizes
@dataclass
class SizeSpec:
    """Target element sizes, m. Defaults are heuristics (KB status ``heuristic``)."""
    coast: float = 150.0
    max: float = 2000.0
    min: float = 50.0
    growth: float = 0.15
    wave_period: float | None = 10.0
    wave_change: float | None = 0.15
    shallow_depth: float | None = 5.0
    shallow_size: float | None = None        # None = coast
    grade: float = 0.2
    zones: list = field(default_factory=list)   # dicts: name, size and/or coast, center+radius or polygon (m)
    points: float | None = None               # size at output points
    point_xy: list = field(default_factory=list)  # (x, y) in m
    obstacles: float | None = None            # size along obstacle lines (breakwaters)
    lines: list = field(default_factory=list)  # [[(x, y), ...], ...] obstacle lines in m

    @classmethod
    def from_request(cls, s: dict | None, period_auto: float | None = None) -> "SizeSpec":
        s = dict(s or {})
        out = cls()
        for k in ("coast", "max", "min", "growth", "grade"):
            if k in s:
                setattr(out, k, float(s.pop(k)))
        wv = s.pop("wave", {}) or {}
        if wv is None or wv is False:
            out.wave_change = None
        else:
            per = wv.get("period", "auto")
            out.wave_period = float(period_auto or 10.0) if per in (None, "auto") else float(per)
            out.wave_change = float(wv.get("change", out.wave_change))
        if "shallow" in s:
            sh = s.pop("shallow")
            if sh is None:
                out.shallow_depth = None
            else:
                out.shallow_depth = float(sh.get("depth", out.shallow_depth))
                out.shallow_size = float(sh["size"]) if sh.get("size") is not None else None
        out.zones = list(s.pop("zones", []) or [])
        if s.get("points") is not None:
            out.points = float(s.pop("points"))
        else:
            s.pop("points", None)
        if s.get("obstacles") is not None:
            out.obstacles = float(s.pop("obstacles"))
        else:
            s.pop("obstacles", None)
        if s:
            raise MeshError(f"domain.mesh.size: unknown keys {sorted(s)}")
        if not (0 < out.min <= out.coast <= out.max):
            raise MeshError("domain.mesh.size: need 0 < min <= coast <= max")
        if out.grade <= 0:
            raise MeshError("domain.mesh.size.grade must be > 0")
        return out


def wavelength(d, T):
    """Linear-theory wavelength (m) for depth d (m, > 0) and period T (s); vectorised Newton."""
    d = np.asarray(d, float)
    w = 2 * np.pi / T
    k0 = w * w / G
    with np.errstate(invalid="ignore", divide="ignore"):
        kh = np.where(d > 0, np.maximum(k0 * d, np.sqrt(k0 * np.maximum(d, 1e-9))), np.nan)
        for _ in range(30):                       # solve kh tanh(kh) = k0 d
            t = np.tanh(kh)
            f = kh * t - k0 * d
            kh = kh - f / (t + kh * (1 - t * t))
        return 2 * np.pi * d / kh


@dataclass
class Background:
    x: np.ndarray        # (nx,) m
    y: np.ndarray        # (ny,) m
    h: np.ndarray        # (ny, nx) target size, m
    wet: np.ndarray      # (ny, nx) bool, inside the water polygon
    dist: np.ndarray     # (ny, nx) distance to coast, m
    depth: np.ndarray    # (ny, nx) depth, m (NaN = unknown/dry)
    parts: dict          # criterion name -> (ny, nx) size before min/limit (for plots)

    def sample(self, xq, yq, what: str = "h"):
        from scipy.interpolate import RegularGridInterpolator
        a = getattr(self, what) if what in ("h", "dist", "depth") else self.parts[what]
        f = RegularGridInterpolator((self.y, self.x), a, bounds_error=False, fill_value=None)
        return f(np.column_stack([np.asarray(yq, float).ravel(), np.asarray(xq, float).ravel()])).reshape(np.shape(xq))


def _coast_lines(water, open_lines: dict):
    """Water boundary minus the open sides (= the coast, metres)."""
    import shapely
    b = water.boundary
    if open_lines:
        b = b.difference(shapely.union_all(list(open_lines.values())).buffer(1e-3))
    return b


def size_function(water, open_lines: dict, spec: SizeSpec, depth_fn=None,
                  max_cells: int = 1_500_000) -> Background:
    """Target size on a background grid over the water polygon (metres).

    ``depth_fn(x_m, y_m)`` returns depth (m, positive down, NaN where unknown) at metric
    coordinates, or None (distance criterion only).
    """
    import shapely
    from scipy import ndimage
    x0, y0, x1, y1 = water.bounds
    pad = 2 * spec.coast
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    ds = max(spec.min / 2, math.sqrt((x1 - x0) * (y1 - y0) / max_cells))
    x = np.arange(x0, x1 + ds, ds)
    y = np.arange(y0, y1 + ds, ds)
    X, Y = np.meshgrid(x, y)
    wet = shapely.contains_xy(water, X, Y)

    # distance to coast: rasterise densely sampled coast, then Euclidean distance transform
    coast = _coast_lines(water, open_lines)
    mask = np.zeros(X.shape, bool)
    if not coast.is_empty:
        pts = shapely.get_coordinates(shapely.segmentize(coast, ds / 2))
        ii = np.clip(np.rint((pts[:, 1] - y0) / ds).astype(int), 0, len(y) - 1)
        jj = np.clip(np.rint((pts[:, 0] - x0) / ds).astype(int), 0, len(x) - 1)
        mask[ii, jj] = True
        dist = ndimage.distance_transform_edt(~mask) * ds
    else:
        dist = np.full(X.shape, np.inf)
    parts = {}
    h = np.full(X.shape, spec.max)
    parts["distance"] = spec.coast + spec.growth * dist
    h = np.minimum(h, parts["distance"])

    depth = np.full(X.shape, np.nan)
    if depth_fn is not None:
        depth = np.asarray(depth_fn(X, Y), float)
        d = np.where(wet & np.isfinite(depth) & (depth > 0), depth, np.nan)
        if spec.wave_change and spec.wave_period:
            T = spec.wave_period
            L = wavelength(d, T)
            dd = np.maximum(0.01 * np.nan_to_num(d, nan=1.0), 0.05)
            dLdd = (wavelength(d + dd, T) - wavelength(np.maximum(d - dd, 1e-3), T)) / (
                d + dd - np.maximum(d - dd, 1e-3))
            # smooth the depth first (sigma = coast size): single noisy cells of a global
            # bathymetry grid would otherwise each start a cone of fine elements
            # (unknown and dry cells take the nearest wet depth, so the domain edge and the
            # coast do not show up as steep slopes)
            if np.isfinite(d).any():
                _, (iy, ix) = ndimage.distance_transform_edt(~np.isfinite(d), return_indices=True)
                dz = d[iy, ix]
            else:
                dz = np.zeros_like(d)
            sm = ndimage.gaussian_filter(dz, max(1.0, spec.coast / ds))
            gy, gx = np.gradient(sm, ds)
            grad = np.hypot(gx, gy)
            with np.errstate(invalid="ignore", divide="ignore"):
                hw = spec.wave_change * L / (np.abs(dLdd) * grad)
            hw = np.where(np.isfinite(hw), hw, spec.max)
            hw = np.maximum(hw, spec.coast)          # bathymetry never forces finer than the coast size
            parts["wave"] = hw
            h = np.minimum(h, hw)
        if spec.shallow_depth:
            hs = spec.shallow_size or spec.coast
            parts["shallow"] = np.where(np.isfinite(d) & (d < spec.shallow_depth), hs, spec.max)
            h = np.minimum(h, parts["shallow"])

    for z in spec.zones:
        if "polygon" in z:
            zin = shapely.contains_xy(shapely.geometry.Polygon(z["polygon"]), X, Y)
        else:
            cx, cy = z["center"]
            zin = np.hypot(X - cx, Y - cy) <= float(z["radius"])
        if z.get("size") is not None:                 # the whole zone
            h = np.where(zin, np.minimum(h, float(z["size"])), h)
        if z.get("coast") is not None:                # only the coast inside the zone, graded out
            h = np.where(zin, np.minimum(h, float(z["coast"]) + spec.growth * dist), h)
    if spec.points:
        for (px, py) in spec.point_xy:
            h = np.where(np.hypot(X - px, Y - py) <= 3 * spec.points, np.minimum(h, spec.points), h)
    if spec.obstacles:
        r = 3 * spec.obstacles
        for ln in spec.lines:
            line = shapely.geometry.LineString(ln)
            lx0, ly0, lx1, ly1 = line.bounds
            box = (X >= lx0 - r) & (X <= lx1 + r) & (Y >= ly0 - r) & (Y <= ly1 + r)
            if not box.any():
                continue
            d = shapely.distance(shapely.points(X[box], Y[box]), line)
            hb = h[box]
            h[box] = np.where(d <= r, np.minimum(hb, spec.obstacles), hb)

    h = np.clip(h, spec.min, spec.max)
    h = limit_gradient(h, ds, spec.grade)
    return Background(x, y, h, wet, dist, depth, parts)


def limit_gradient(h, ds: float, g: float, max_iter: int = 10_000) -> np.ndarray:
    """Enforce |grad h| <= g on a regular grid: h_i <- min(h_i, h_j + g |x_i - x_j|) over the 8
    neighbours, repeated until nothing changes (Persson 2006 style gradient limiting)."""
    h = np.array(h, float)
    steps = [((0, 1), 1.0), ((1, 0), 1.0), ((1, 1), math.sqrt(2)), ((1, -1), math.sqrt(2))]
    for _ in range(max_iter):
        old = h.copy()
        for (di, dj), w in steps:
            inc = g * ds * w
            for s in (1, -1):
                a, b = di * s, dj * s
                src = h[max(0, -a):h.shape[0] - max(0, a), max(0, -b):h.shape[1] - max(0, b)]
                dst = h[max(0, a):h.shape[0] - max(0, -a) or None, max(0, b):h.shape[1] - max(0, -b) or None]
                np.minimum(dst, src + inc, out=dst)
        if np.array_equal(old, h):
            break
    return h


# ----------------------------------------------------------------------------- triangulate
@dataclass
class Mesh:
    nodes: np.ndarray        # (n, 2) metres
    tris: np.ndarray         # (m, 3) 0-based, CCW
    markers: np.ndarray      # (n,) int: 0 interior, 1..k open sides, 999 land
    sides: list = field(default_factory=list)   # [{marker, name, nodes (CCW), length}]

    @property
    def n(self):
        return len(self.nodes)


def _densify(ring, hfun, step: float | None = None):
    """Split each ring segment so that pieces follow the local target size: points are placed
    where the integral of ds / h(s) along the segment passes a whole number."""
    out = []
    n = len(ring)
    for k in range(n):
        a, b = ring[k], ring[(k + 1) % n]
        L = float(np.hypot(*(b - a)))
        ha, hb = float(hfun(np.array([a[0]]), np.array([a[1]]))[0]), float(hfun(np.array([b[0]]), np.array([b[1]]))[0])
        if L <= min(ha, hb):
            out.append(a)
            continue
        ns = int(min(4000, max(8, math.ceil(L / max(1.0, (step or min(ha, hb) / 4))))))
        t = np.linspace(0, 1, ns + 1)
        pts = a + np.outer(t, b - a)
        h = hfun(pts[:, 0], pts[:, 1])
        f = np.concatenate([[0], np.cumsum(L / ns * 0.5 * (1 / h[1:] + 1 / h[:-1]))])
        m = max(1, int(round(f[-1])))
        tt = np.interp(np.linspace(0, f[-1], m + 1)[:-1], f, t)
        out.extend(a + np.outer(tt, b - a))
    return np.asarray(out)


def _pslg(water, open_lines: dict, tol: float, hfun=None):
    """Vertices, segments, markers, holes for Triangle; open stretches numbered 1..k (CCW
    from the south-west corner), everything else LAND_MARKER."""
    import shapely
    import shapely.geometry
    rings = [np.asarray(water.exterior.coords)[:-1]] + [np.asarray(r.coords)[:-1] for r in water.interiors]
    if hfun is not None:
        rings = [_densify(r, hfun) for r in rings]
    V, S = [], []
    n = 0
    for r in rings:
        m = len(r)
        V.append(r)
        S += [[n + i, n + (i + 1) % m] for i in range(m)]
        n += m
    V = np.vstack(V)
    S = np.asarray(S)
    # which side line each vertex lies on
    on = np.full(len(V), "", object)
    names = list(open_lines)
    for name in names:
        d = shapely.distance(shapely.points(V), open_lines[name])
        on[(d < tol) & (on == "")] = name
    seg_side = np.array([on[a] if (on[a] and on[a] == on[b]) else "" for a, b in S], object)
    # contiguous open stretches along the exterior ring, numbered in CCW order from SW
    ext_n = len(rings[0])
    ext_seg = seg_side[:ext_n]
    stretches = []          # (name, [segment indices])
    k = 0
    if any(ext_seg != ""):
        # start the walk at a segment that begins a stretch
        start = next(i for i in range(ext_n) if ext_seg[i] != "" and ext_seg[i - 1] != ext_seg[i])  \
            if not all(ext_seg == ext_seg[0]) else 0
        cur = None
        for t in range(ext_n):
            i = (start + t) % ext_n
            if ext_seg[i] == "":
                cur = None
                continue
            if cur is None or cur[0] != ext_seg[i]:
                cur = (ext_seg[i], [])
                stretches.append(cur)
            cur[1].append(i)
    # order stretches by distance of their first vertex from the SW corner along the boundary
    x0, y0 = V[:, 0].min(), V[:, 1].min()
    ext_line = shapely.geometry.LinearRing(rings[0])
    sw_pos = ext_line.project(shapely.geometry.Point(x0, y0))
    L = ext_line.length

    def pos(st):
        p = ext_line.project(shapely.geometry.Point(V[S[st[1][0], 0]]))
        return (p - sw_pos) % L
    stretches.sort(key=pos)
    seg_mark = np.full(len(S), LAND_MARKER, int)
    v_mark = np.full(len(V), LAND_MARKER, int)
    count: dict = {}
    sides = []
    for k, (name, segs) in enumerate(stretches, start=1):
        count[name] = count.get(name, 0) + 1
        label = name if count[name] == 1 else f"{name}{count[name]}"
        seg_mark[segs] = k
        for s in segs:
            v_mark[S[s, 0]] = k
            v_mark[S[s, 1]] = k
        sides.append({"marker": k, "name": label})
    holes = []
    for r in water.interiors:
        p = shapely.geometry.Polygon(r).representative_point()
        holes.append([p.x, p.y])
    return V, S, v_mark, seg_mark, np.asarray(holes) if holes else None, sides


def triangulate(water, open_lines: dict, bg: Background, *, min_angle: float = 30.0,
                max_passes: int = 12, log=None) -> Mesh:
    """Triangle mesh of the water polygon following the background size field."""
    try:
        import triangle
    except ImportError as e:  # pragma: no cover - depends on the extra
        raise MeshError("meshing needs the 'triangle' package: pip install -e .[mesh]") from e
    say = log or (lambda *_: None)
    tol = max(1e-3, 1e-6 * max(np.ptp(bg.x), np.ptp(bg.y)))
    V, S, vm, sm, holes, sides = _pslg(water, open_lines, tol, hfun=bg.sample)
    A = {"vertices": V, "segments": S, "vertex_markers": vm.reshape(-1, 1),
         "segment_markers": sm.reshape(-1, 1)}
    if holes is not None:
        A["holes"] = holes
    q = f"pq{min_angle:g}"
    B = triangle.triangulate(A, q)
    for p in range(max_passes):
        P, T = B["vertices"], B["triangles"]
        c = P[T].mean(axis=1)
        h = bg.sample(c[:, 0], c[:, 1])
        u = P[T[:, 1]] - P[T[:, 0]]
        w = P[T[:, 2]] - P[T[:, 0]]
        area = 0.5 * np.abs(u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0])
        target = AREA_FACTOR * math.sqrt(3) / 4 * h ** 2
        over = area > target
        say(f"  pass {p}: {len(P)} nodes, {len(T)} triangles, {over.sum()} too large")
        if not over.any():
            break
        B["triangle_max_area"] = np.where(over, target, -1.0).reshape(-1, 1)
        B = triangle.triangulate(B, f"rpq{min_angle:g}a")
    P = np.asarray(B["vertices"], float)
    T = np.asarray(B["triangles"], int)
    M = np.asarray(B["vertex_markers"], int).ravel()
    T = _ccw(P, T)
    mesh = Mesh(P, T, M, sides)
    mesh.sides = side_chains(mesh, open_lines)
    return mesh


def _ccw(P, T):
    u = P[T[:, 1]] - P[T[:, 0]]
    w = P[T[:, 2]] - P[T[:, 0]]
    cw = (u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) < 0
    T = T.copy()
    T[cw] = T[cw][:, [0, 2, 1]]
    return T


def boundary_edges(T):
    e = np.sort(np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    u, c = np.unique(e, axis=0, return_counts=True)
    return u[c == 1]


def side_chains(mesh: Mesh, open_lines: dict | None = None) -> list:
    """For each open marker: its boundary vertices in CCW order and cumulative length (m).

    The order follows the mesh boundary (outer ring walked counter-clockwise)."""
    T = mesh.tris
    # directed boundary edges: an edge of a CCW triangle with no twin
    de = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    keys = {tuple(e) for e in de}
    nxt = {a: b for a, b in de if (b, a) not in keys}
    out = []
    names = {s["marker"]: s["name"] for s in mesh.sides}
    for k in sorted(set(mesh.markers[mesh.markers > 0]) - {LAND_MARKER}):
        vs = set(np.nonzero(mesh.markers == k)[0])
        # start: a marker-k vertex whose predecessor on the boundary is not marker k
        prev = {b: a for a, b in nxt.items()}
        starts = [v for v in vs if v in prev and mesh.markers[prev[v]] != k]
        v = starts[0] if starts else next(iter(vs))
        chain = [v]
        while True:
            w = nxt.get(chain[-1])
            if w is None or w not in vs or w == chain[0]:
                break
            chain.append(w)
        seg = np.hypot(*np.diff(mesh.nodes[chain], axis=0).T) if len(chain) > 1 else np.zeros(0)
        out.append({"marker": int(k), "name": names.get(int(k), str(k)), "nodes": [int(c) for c in chain],
                    "length": [0.0] + np.cumsum(seg).round(3).tolist(),
                    "complete": len(chain) == len(vs)})
    return out


# ----------------------------------------------------------------------------- quality
def angles(P, T):
    a = P[T]
    out = []
    for i in range(3):
        u = a[:, (i + 1) % 3] - a[:, i]
        v = a[:, (i + 2) % 3] - a[:, i]
        c = (u * v).sum(1) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1))
        out.append(np.degrees(np.arccos(np.clip(c, -1, 1))))
    return np.column_stack(out)


def quality(P, T, markers=None, growth_rate: float | None = None) -> dict:
    """SWAN hard rules and heuristic checks. ``ok`` is False if any hard rule fails.

    ``markers`` (optional) only adds marker checks; interior/boundary vertices come from the
    connectivity itself. ``growth_rate`` (optional, e.g. 1.2) warns when the 99th percentile of
    the node-based neighbour size ratio grows faster than it allows; a ratio above
    ``HARD_SIZE_RATIO`` anywhere fails the mesh whether or not it is given."""
    P = np.asarray(P, float)
    T = np.asarray(T, int)
    res: dict = {"nodes": int(len(P)), "triangles": int(len(T)), "hard": [], "warn": []}
    ang = angles(P, T)
    u = P[T[:, 1]] - P[T[:, 0]]
    w = P[T[:, 2]] - P[T[:, 0]]
    cross = u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]
    be = boundary_edges(T)
    bnodes = np.unique(be)
    interior = np.ones(len(P), bool)
    interior[bnodes] = False
    used = np.zeros(len(P), bool)
    used[T.ravel()] = True
    val = np.bincount(T.ravel(), minlength=len(P))
    res["min_angle"] = round(float(ang.min()), 2)
    res["max_angle"] = round(float(ang.max()), 2)
    res["valence_interior"] = [int(val[interior].min()), int(val[interior].max())] if interior.any() else None
    edge_len = np.hypot(*(P[be[:, 0]] - P[be[:, 1]]).T) if len(be) else np.zeros(0)

    def where(mask_tri=None, mask_node=None, n=5):
        if mask_tri is not None:
            c = P[T[mask_tri]].mean(axis=1)
        else:
            c = P[mask_node]
        return [[round(float(a), 6), round(float(b), 6)] for a, b in c[:n]]

    bad = ang.max(axis=1) > SWAN_MAX_ANGLE
    if bad.any():
        res["hard"].append({"check": f"max angle > {SWAN_MAX_ANGLE:g} deg (SWAN manual)", "count": int(bad.sum()),
                            "at": where(bad)})
    lo, hi = SWAN_VALENCE
    badv = interior & ((val < lo) | (val > hi))
    if badv.any():
        res["hard"].append({"check": f"triangles per interior vertex outside {lo}-{hi} (SWAN manual)",
                            "count": int(badv.sum()), "at": where(mask_node=badv)})
    if (cross <= 0).any():
        res["hard"].append({"check": "clockwise or zero-area triangles", "count": int((cross <= 0).sum()),
                            "at": where(cross <= 0)})
    if (~used).any():
        res["hard"].append({"check": "unused nodes", "count": int((~used).sum())})
    _, dup = np.unique(np.round(P, 9), axis=0, return_counts=True)
    if (dup > 1).any():
        res["hard"].append({"check": "duplicate nodes", "count": int((dup > 1).sum())})
    ncomp = _components(len(P), T)
    if ncomp != 1:
        res["hard"].append({"check": "mesh is not one connected piece", "count": int(ncomp)})
    small = ang.min(axis=1) < HARD_MIN_ANGLE
    if small.any():
        res["hard"].append({"check": f"min angle < {HARD_MIN_ANGLE:g} deg", "count": int(small.sum()),
                            "at": where(small)})
    w1 = ang.min(axis=1) < WARN_MIN_ANGLE
    if w1.any():
        res["warn"].append({"check": f"min angle < {WARN_MIN_ANGLE:g} deg", "count": int(w1.sum())})
    w2 = ang.max(axis=1) > WARN_MAX_ANGLE
    if w2.any():
        res["warn"].append({"check": f"max angle > {WARN_MAX_ANGLE:g} deg", "count": int(w2.sum())})
    # neighbour size ratio (sqrt of area ratio across shared edges)
    area = 0.5 * np.abs(cross)
    e = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    tid = np.tile(np.arange(len(T)), 3)
    es = np.sort(e, axis=1)
    order = np.lexsort((es[:, 1], es[:, 0]))
    es, tid = es[order], tid[order]
    same = np.all(es[1:] == es[:-1], axis=1)
    a1, a2 = area[tid[:-1][same]], area[tid[1:][same]]
    ratio = np.sqrt(np.maximum(a1, a2) / np.maximum(np.minimum(a1, a2), 1e-30)) if len(a1) else np.ones(1)
    res["size_ratio_p99"] = round(float(np.percentile(ratio, 99)), 3)
    res["size_ratio_max"] = round(float(ratio.max()), 3)
    # node-based ratio: local size at a node = mean length of its edges; ratio across each edge.
    # Smoother than the triangle-area ratio, which Triangle's shape scatter keeps near 1.4-1.5 even
    # on a uniform mesh. Calibration (tests/test_mesh.py domain): grade 0.1/0.2/0.3/0.6 gave p90
    # 1.25/1.34/1.46/1.59, so the warning threshold is 1 + 2 (growth_rate - 1) + 0.05 (heuristic).
    eu = np.unique(es, axis=0)
    elen = np.hypot(*(P[eu[:, 0]] - P[eu[:, 1]]).T)
    hn = np.bincount(eu.ravel(), np.repeat(elen, 2), len(P)) / np.maximum(np.bincount(eu.ravel(), minlength=len(P)), 1)
    a_, b_ = hn[eu[:, 0]], hn[eu[:, 1]]
    nr = np.maximum(a_, b_) / np.maximum(np.minimum(a_, b_), 1e-30)
    res["node_size_ratio"] = {"p50": round(float(np.median(nr)), 3), "p90": round(float(np.percentile(nr, 90)), 3),
                              "max": round(float(nr.max()), 3)}
    if growth_rate is not None:
        lim = 1 + 2 * (growth_rate - 1) + 0.05
        if res["node_size_ratio"]["p90"] > lim:
            res["warn"].append({"check": f"size grows faster than growth rate {growth_rate:g}: neighbour size "
                                         f"ratio p90 {res['node_size_ratio']['p90']:.2f} > {lim:.2f}",
                                "count": int((nr > lim).sum())})
    if res["node_size_ratio"]["max"] > HARD_SIZE_RATIO:
        res["hard"].append({"check": f"neighbour size ratio > {HARD_SIZE_RATIO:g} (abrupt size jump)",
                            "count": int((nr > HARD_SIZE_RATIO).sum())})
    if len(P) > WARN_NODES:
        res["warn"].append({"check": f"large mesh: {len(P)} nodes > {WARN_NODES} (long run time; consider "
                                     "coarser offshore_m or OpenMP/MPI)", "count": int(len(P))})
    h_eq = np.sqrt(4 * area / math.sqrt(3))
    res["size_m"] = {"min": round(float(h_eq.min()), 1), "p50": round(float(np.median(h_eq)), 1),
                     "max": round(float(h_eq.max()), 1)}
    res["boundary_edge_m"] = {"min": round(float(edge_len.min()), 1) if len(edge_len) else None}
    if markers is not None:
        m = np.asarray(markers).ravel()
        unmarked = np.setdiff1d(bnodes, np.nonzero(m != 0)[0])
        if len(unmarked):
            res["hard"].append({"check": "boundary vertices without a marker", "count": int(len(unmarked)),
                                "at": where(mask_node=np.isin(np.arange(len(P)), unmarked))})
    res["ok"] = not res["hard"]
    return res


def _components(n, T):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    e = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    used = np.zeros(n, bool)
    used[T.ravel()] = True
    nc, lab = connected_components(g, directed=False)
    return len(np.unique(lab[used]))


def smooth(mesh: Mesh, passes: int = 3) -> int:
    """Constrained Laplacian smoothing of interior nodes; a move is kept only if the worst
    angle of the triangles around the node does not get worse. Returns the number of moves."""
    P, T = mesh.nodes, mesh.tris
    interior = np.ones(len(P), bool)
    interior[np.unique(boundary_edges(T))] = False
    vt: list = [[] for _ in range(len(P))]
    for t, tri in enumerate(T):
        for v in tri:
            vt[v].append(t)
    moved = 0

    def worst(ts):
        a = angles(P, T[ts])
        u = P[T[ts, 1]] - P[T[ts, 0]]
        w = P[T[ts, 2]] - P[T[ts, 0]]
        if ((u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) <= 0).any():
            return -1.0
        return min(a.min(), 180 - a.max())
    for _ in range(passes):
        for v in np.nonzero(interior)[0]:
            ts = vt[v]
            nb = np.unique(T[ts].ravel())
            nb = nb[nb != v]
            new = P[nb].mean(axis=0)
            old = P[v].copy()
            q0 = worst(ts)
            P[v] = new
            if worst(ts) < q0 + 1e-9:
                P[v] = old
            else:
                moved += 1
    return moved


# ----------------------------------------------------------------------------- depths
def depth_at_nodes(xy_m, h_nodes, depth_fn, cell_m: float, dist_m=None,
                   min_depth: float = MIN_DEPTH, slope: float = RAMP_SLOPE):
    """Depth at the nodes (m, positive down).

    Bilinear (``depth_fn``) where the local size is at most 2 bathymetry cells, else the mean
    of samples within h/2 (centre + 2 rings of 6). Nodes the source marks dry or shallower than
    ``min_depth`` get ``min_depth + slope * dist`` (``dist_m``: distance to coast), as the
    bathyedit land ramp. Returns (depth, n_ramped)."""
    x, y = np.asarray(xy_m, float).T
    d = np.asarray(depth_fn(x, y), float)
    coarse = np.asarray(h_nodes) > 2 * cell_m
    if coarse.any():
        acc = np.where(np.isfinite(d), d, 0.0)[coarse]
        cnt = np.isfinite(d)[coarse].astype(float)
        r0 = np.asarray(h_nodes)[coarse]
        for frac in (0.25, 0.5):
            for k in range(6):
                th = k * np.pi / 3 + frac * np.pi / 6
                v = np.asarray(depth_fn(x[coarse] + frac * r0 * np.cos(th), y[coarse] + frac * r0 * np.sin(th)), float)
                acc += np.where(np.isfinite(v), v, 0.0)
                cnt += np.isfinite(v)
        d[coarse] = np.where(cnt > 0, acc / np.maximum(cnt, 1), np.nan)
    fix = ~(np.isfinite(d) & (d >= min_depth))
    ramp = min_depth + slope * (np.asarray(dist_m, float) if dist_m is not None else 0.0)
    d = np.where(fix, ramp, d)
    return d, int(fix.sum())


# ----------------------------------------------------------------------------- files
def write_triangle(stem, nodes_xy, tris, markers, depth=None, fmt: str = "%.8f") -> list:
    """Write ``stem.node`` (1-based, x y marker), ``stem.ele`` (1-based, CCW) and, if given,
    ``stem.bot`` (one depth per node, .node order). Returns the written paths."""
    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    P = np.asarray(nodes_xy, float)
    T = np.asarray(tris, int)
    M = np.asarray(markers, int).ravel()
    with open(stem.with_suffix(".node"), "w", encoding="utf-8") as f:
        f.write(f"{len(P)} 2 0 1\n")
        for i, ((x, y), m) in enumerate(zip(P, M), start=1):
            f.write(f"{i} {fmt % x} {fmt % y} {m}\n")
    with open(stem.with_suffix(".ele"), "w", encoding="utf-8") as f:
        f.write(f"{len(T)} 3 0\n")
        for i, (a, b, c) in enumerate(T + 1, start=1):
            f.write(f"{i} {a} {b} {c}\n")
    out = [stem.with_suffix(".node"), stem.with_suffix(".ele")]
    if depth is not None:
        with open(stem.with_suffix(".bot"), "w", encoding="utf-8") as f:
            for v in np.asarray(depth, float):
                f.write(f"{v:.3f}\n")
        out.append(stem.with_suffix(".bot"))
    return out


def read_triangle(stem):
    """Read ``stem.node``/``stem.ele`` -> (nodes (n,2), tris (m,3) 0-based, markers (n,))."""
    stem = Path(stem)
    if stem.suffix.lower() in (".node", ".ele"):
        stem = stem.with_suffix("")

    def rows(p):
        out = []
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(line.split())
        return out
    nr = rows(stem.with_suffix(".node"))
    n, dim, nattr, nb = (int(v) for v in nr[0][:4])
    a = np.array(nr[1:n + 1], float)
    base = int(a[:, 0].min())
    nodes = a[:, 1:3]
    markers = a[:, 3 + nattr].astype(int) if nb else np.zeros(n, int)
    er = rows(stem.with_suffix(".ele"))
    m = int(er[0][0])
    tris = np.array(er[1:m + 1], int)[:, 1:4] - base
    return nodes, tris, markers


def read_mesh_any(path):
    """Triangle (.node/.ele), Easymesh (.n/.e) or ADCIRC fort.14 -> (nodes, tris, markers|None)."""
    p = Path(path)
    if p.suffix.lower() == ".14" or p.name.lower().startswith("fort.14"):
        from .plots import read_adcirc_fort14
        x, y, _d, t = read_adcirc_fort14(p)
        return np.column_stack([x, y]), np.asarray(t, int), None
    if p.with_suffix(".node").exists() or p.suffix.lower() in (".node", ".ele"):
        return read_triangle(p)
    if p.with_suffix(".n").exists():
        from .plots import read_easymesh
        x, y, t = read_easymesh(p)
        return np.column_stack([x, y]), np.asarray(t, int), None
    raise MeshError(f"no Triangle, Easymesh or fort.14 mesh at {p}")


def check_file(path, spherical: bool | None = None) -> dict:
    """``swanagent mesh check``: quality report of a mesh file (angles in metres for degrees)."""
    from .coast import LocalProj
    nodes, tris, markers = read_mesh_any(path)
    if spherical is None:
        spherical = bool(np.all(np.abs(nodes[:, 0]) <= 360) and np.all(np.abs(nodes[:, 1]) <= 90)
                         and np.ptp(nodes[:, 0]) < 20)
    P = nodes
    if spherical:
        pr = LocalProj(float(nodes[:, 0].mean()), float(nodes[:, 1].mean()))
        P = np.column_stack(pr.fwd(nodes[:, 0], nodes[:, 1]))
    res = quality(P, tris, markers)
    res["file"] = str(path)
    res["coordinates"] = "spherical (checked in local metres)" if spherical else "cartesian"
    return res


# ----------------------------------------------------------------------------- request path
MESH_KEYS = {"coastline", "open_sides", "size", "clean", "file", "min_angle", "growth_rate", "flexible"}
COAST_SOURCES = ("overture", "osm", "gshhg", "file", "contour")


def _unstructured_grid_cls():
    from dataclasses import dataclass as _dc, field as _f
    from .providers import Grid

    @_dc
    class UnstructuredGrid(Grid):
        """Bounding regular grid (for forcing providers, which cover the box) plus the mesh.

        ``mesh_file`` is the Triangle basename in the run folder; ``sides`` the open
        boundary stretches (``sides.json``)."""
        mesh_file: str = ""
        sides: list = _f(default_factory=list)
        nodes_xy: object = None
        tris: object = None
        h_nodes: object = None
        depth: object = None
        polygon: object = None            # water polygon in problem coordinates
        report: dict = _f(default_factory=dict)
        is_unstructured: bool = _f(default=True, init=False, repr=False)

        def min_cell_size(self):
            return (float(self.report.get("size_min_problem", self.dx)),) * 2

        def contains(self, x, y) -> bool:
            import shapely
            return bool(self.polygon is None or shapely.contains_xy(self.polygon.buffer(1e-9), x, y))
    return UnstructuredGrid


def _depth_fn(bathy, proj):
    """depth(x_m, y_m) from a request bathymetry provider; bilinear on elevation grids."""
    from .providers import ElevationGrid
    if isinstance(bathy, ElevationGrid):
        from scipy.interpolate import RegularGridInterpolator
        f = RegularGridInterpolator((bathy.lat, bathy.lon), -np.asarray(bathy.elev, float),
                                    bounds_error=False, fill_value=np.nan)
        cell = float(np.mean(np.diff(bathy.lon))) * proj.kx

        def fn(x, y):
            lo, la = proj.inv(x, y)
            return f(np.column_stack([np.ravel(la), np.ravel(lo)])).reshape(np.shape(x))
        return fn, cell

    def fn2(x, y):
        lo, la = proj.inv(x, y)
        return np.asarray(bathy.depth_at(lo, la), float).reshape(np.shape(x))
    return fn2, None


def load_coastline(cfg: dict, bbox, folder: Path, bathy=None, proj=None, h=None, log=print):
    """Land polygons (problem coordinates) from ``domain.mesh.coastline``; returns (land, info)."""
    from . import coast as CO
    cfg = dict(cfg or {"source": "overture"})
    src = str(cfg.get("source", "overture")).lower()
    if src not in COAST_SOURCES:
        raise MeshError(f"coastline.source must be one of {COAST_SOURCES}")
    lon0, lat0, lon1, lat1 = bbox
    pad = 0.02 if proj is None or proj.spherical else 0.0
    box = (lon0 - pad, lat0 - pad, lon1 + pad, lat1 + pad)
    if src == "contour":
        if bathy is None:
            raise MeshError("coastline.source contour needs a bathymetry")
        step = (h or 100.0) / (proj.kx if proj and proj.spherical else 1.0)
        xs = np.arange(lon0, lon1 + step, step)
        ys = np.arange(lat0, lat1 + step, step)
        X, Y = np.meshgrid(xs, ys)
        dfn, _ = _depth_fn(bathy, proj)
        xm, ym = proj.fwd(X, Y)
        land = CO.land_from_contour(xs, ys, dfn(xm, ym), float(cfg.get("level", 0.0)))
        return land, {"source": "0 m contour of the bathymetry", "licence": "as the bathymetry"}
    if src == "file":
        if not cfg.get("path"):
            raise MeshError("coastline.source file needs path (GeoJSON of land polygons)")
        return CO.load_land(cfg["path"], kind="file"), {"source": str(cfg["path"]), "licence": "user's"}
    if src == "gshhg":
        if not cfg.get("path"):
            raise MeshError("coastline.source gshhg needs path (GSHHG shapefile, level 1, e.g. GSHHS_f_L1.shp)")
        return CO.load_shapefile(cfg["path"], box), {"source": f"GSHHG {Path(cfg['path']).name}",
                                                       "licence": "LGPL (GSHHG)"}
    cache = Path(cfg.get("path") or (folder / f"coast_{src}.geojson"))
    if not cache.exists():
        if src == "overture":
            from .fetch import coast as fetch_coast
            fetch_coast(box, cache, log=log)
        else:
            from .bathyedit import osm_land
            osm_land(box, cache, log=log)
    else:
        log(f"  coastline: reusing {cache}")
    lic = "ODbL (OpenStreetMap contributors" + (", via Overture Maps)" if src == "overture" else ")")
    return CO.load_land(cache, kind=src), {"source": f"{src} ({cache.name})", "licence": lic}



# ----------------------------------------------------------------------------- flexible preset
FLEX_KEYS = {"type", "origin", "length", "polygon", "resolution", "refinement_zones", "mesh"}
RES_KEYS = {"offshore_m", "nearshore_m", "poi_m", "growth_rate"}
ZONE_KEYS = {"name", "bbox", "polygon", "center", "radius", "resolution_m", "coast_m"}
M_PER_DEG = 111_320.0


def _two_sig(x: float) -> float:
    """Round to two significant digits (defaults read better: 160 not 163.7)."""
    if x <= 0:
        return x
    k = math.floor(math.log10(x)) - 1
    return float(round(x / 10 ** k) * 10 ** k)


def expand_flexible(request: dict) -> tuple[dict, list[str]]:
    """Translate ``domain: {type: flexible, ...}`` into the ``unstructured`` form.

    ``resolution`` maps onto ``mesh.size``: ``offshore_m`` -> ``max``, ``nearshore_m`` -> ``coast``,
    ``poi_m`` -> ``points`` and ``obstacles``, ``growth_rate`` -> ``grade`` = ``growth`` =
    growth_rate - 1. ``refinement_zones`` (``bbox``, ``polygon`` or ``center`` + ``radius``, with
    ``resolution_m`` for the whole zone and/or ``coast_m`` for its coast) become size zones. Keys
    the user sets in ``domain.mesh`` win. Missing resolution keys get heuristic defaults from the
    domain size; each is listed in the returned notes and in ``mesh.flexible.defaulted``.
    Requests of any other type come back unchanged with no notes."""
    dom = request.get("domain") or {}
    if str(dom.get("type", "")).lower() != "flexible":
        return request, []
    bad = set(dom) - FLEX_KEYS
    if bad:
        raise MeshError(f"domain (flexible): unknown keys {sorted(bad)}; allowed {sorted(FLEX_KEYS)}")
    res = dict(dom.get("resolution") or {})
    bad = set(res) - RES_KEYS
    if bad:
        raise MeshError(f"domain.resolution: unknown keys {sorted(bad)}; allowed {sorted(RES_KEYS)}")
    sph = request.get("coordinates", "cartesian") == "spherical"
    if "polygon" in dom:
        pts = np.asarray(dom["polygon"], float)
        (x0, y0), (lx, ly) = pts.min(axis=0), np.ptp(pts, axis=0)
    elif "origin" in dom and "length" in dom:
        (x0, y0), (lx, ly) = dom["origin"], dom["length"]
    else:
        raise MeshError("flexible domain needs origin + length (box) or polygon")
    if sph:
        lx_m, ly_m = lx * M_PER_DEG * math.cos(math.radians(y0 + ly / 2)), ly * M_PER_DEG
    else:
        lx_m, ly_m = lx, ly
    short = float(min(lx_m, ly_m))
    defaulted: list[str] = []

    def pick(key, val, why):
        if res.get(key) is not None:
            return float(res[key])
        defaulted.append(f"domain.resolution.{key} = {val:g} ({why})")
        return val

    off = pick("offshore_m", _two_sig(float(np.clip(short / 25, 100, 5000))),
               "heuristic: domain short side / 25, kept within 100-5000 m")
    near = pick("nearshore_m", _two_sig(float(np.clip(off / 5, 25, 1500))),
                "heuristic: offshore_m / 5, kept within 25-1500 m")
    poi = pick("poi_m", _two_sig(max(10.0, near / 2)), "heuristic: nearshore_m / 2, at least 10 m")
    gr = pick("growth_rate", 1.2, "heuristic: usual limit for smooth meshes")
    if not (0 < near <= off):
        raise MeshError("domain.resolution: need 0 < nearshore_m <= offshore_m")
    if poi <= 0:
        raise MeshError("domain.resolution.poi_m must be > 0")
    if not (1.0 < gr <= 2.0):
        raise MeshError("domain.resolution.growth_rate must be in (1, 2], e.g. 1.2")
    zones, fine = [], [near, poi]
    for i, z in enumerate(dom.get("refinement_zones") or []):
        z = dict(z)
        bad = set(z) - ZONE_KEYS
        nm = str(z.get("name", f"zone{i + 1}"))
        if bad:
            raise MeshError(f"refinement zone {nm}: unknown keys {sorted(bad)}; allowed {sorted(ZONE_KEYS)}")
        out: dict = {"name": nm}
        if "bbox" in z:
            a, b, c, d = (float(v) for v in z["bbox"])
            if not (c > a and d > b):
                raise MeshError(f"refinement zone {nm}: bbox must be [x0, y0, x1, y1] with x1 > x0, y1 > y0")
            out["polygon"] = [[a, b], [c, b], [c, d], [a, d]]
        elif "polygon" in z:
            out["polygon"] = z["polygon"]
        elif "center" in z and "radius" in z:
            out["center"], out["radius"] = z["center"], z["radius"]
        else:
            raise MeshError(f"refinement zone {nm}: needs bbox, polygon or center + radius")
        if z.get("resolution_m") is None and z.get("coast_m") is None:
            raise MeshError(f"refinement zone {nm}: needs resolution_m (whole zone) or coast_m (its coast)")
        if z.get("resolution_m") is not None:
            out["size"] = float(z["resolution_m"])
            fine.append(out["size"])
        if z.get("coast_m") is not None:
            out["coast"] = float(z["coast_m"])
            fine.append(out["coast"])
        zones.append(out)
    user_mesh = dict(dom.get("mesh") or {})
    user_size = dict(user_mesh.get("size") or {})
    size = {"max": off, "coast": near, "min": min(fine), "grade": round(gr - 1, 6),
            "growth": round(gr - 1, 6), "points": poi, "obstacles": poi}
    size.update({k: v for k, v in user_size.items() if k != "zones"})
    size["zones"] = list(user_size.get("zones") or []) + zones
    if "min" not in user_size:
        size["min"] = min(size["min"], float(size["coast"]))
    mesh_cfg = dict(user_mesh, size=size, growth_rate=gr,
                    flexible={"offshore_m": off, "nearshore_m": near, "poi_m": poi, "growth_rate": gr,
                              "zones": [z["name"] for z in zones], "defaulted": defaulted})
    new_dom = {k: dom[k] for k in ("origin", "length", "polygon") if k in dom}
    new_dom.update(type="unstructured", mesh=mesh_cfg)
    notes = [f"flexible mesh: offshore {off:g} m, nearshore {near:g} m, points/structures {poi:g} m, "
             f"growth rate {gr:g}" + (f", {len(zones)} refinement zone(s)" if zones else "")]
    notes += [f"default (not from data): {d}" for d in defaulted]
    return dict(request, domain=new_dom), notes


def check_points(P, T, xy, names, depth=None) -> tuple[list, list]:
    """Each output point (metres) must fall inside a mesh triangle. Returns (hard, warn) lists:
    hard for points outside the mesh (on land or beyond the open boundary), warn for points whose
    element has a node shallower than ``MIN_DEPTH`` + 0.5 m (likely dry or on the coastal ramp)."""
    P = np.asarray(P, float)
    T = np.asarray(T, int)
    hard, warn = [], []
    if not len(xy):
        return hard, warn
    A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    v0, v1 = C - A, B - A
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    den = d00 * d11 - d01 * d01
    tol = 1e-9
    for (px, py), nm in zip(xy, names):
        v2 = np.array([px, py]) - A
        d02, d12 = (v0 * v2).sum(1), (v1 * v2).sum(1)
        with np.errstate(invalid="ignore", divide="ignore"):
            u = (d11 * d02 - d01 * d12) / den
            v = (d00 * d12 - d01 * d02) / den
        inside = np.nonzero((u >= -tol) & (v >= -tol) & (u + v <= 1 + tol))[0]
        if not len(inside):
            hard.append({"check": f"point {nm} lies outside the mesh (on land, removed by cleaning, or beyond "
                                  "the domain)", "count": 1, "at": [[round(float(px), 3), round(float(py), 3)]]})
            continue
        if depth is not None:
            dmin = float(np.min(np.asarray(depth)[T[inside[0]]]))
            if dmin < MIN_DEPTH + 0.5:
                warn.append({"check": f"point {nm} sits in an element with a node only {dmin:.2f} m deep "
                                      "(dry on the bathymetry or on the coastal depth ramp)", "count": 1})
    return hard, warn

def build_for_request(dom: dict, coords: str, bathy, folder, stem: str, *, period_auto=None,
                      points=None, point_names=None, obstacle_lines=None, figure: bool = True, log=print):
    """Build (or reuse) the mesh of a request's ``domain: {type: unstructured, ...}`` and return
    an UnstructuredGrid. Writes ``<folder>/<stem>.node/.ele/.bot`` (read by SWAN) and
    ``<folder>/mesh/``: ``sides.json``, ``mesh_report.json``, ``mesh_report.md``, and (with
    matplotlib) the I4 diagnostic figure ``<folder>/figures/<stem>_mesh_diag.png``.
    ``points`` (problem coordinates) must lie in the mesh; ``obstacle_lines`` (problem coordinates)
    get ``size.obstacles`` elements along them."""
    import shapely
    from . import coast as CO
    from .providers import Grid
    folder = Path(folder)
    mcfg = dict(dom.get("mesh") or {})
    bad = set(mcfg) - MESH_KEYS
    if bad:
        raise MeshError(f"domain.mesh: unknown keys {sorted(bad)}; allowed {sorted(MESH_KEYS)}")
    sph = coords == "spherical"
    if "polygon" in dom:
        pts = np.asarray(dom["polygon"], float)
        x0, y0 = pts.min(axis=0)
        lx, ly = np.ptp(pts, axis=0)
    else:
        (x0, y0), (lx, ly) = dom["origin"], dom["length"]
    proj = CO.LocalProj(x0 + lx / 2, y0 + ly / 2, spherical=sph)
    mdir = folder / "mesh"
    mdir.mkdir(parents=True, exist_ok=True)
    rep: dict = {"workflow": "meshing", "coordinates": coords}
    if mcfg.get("flexible"):
        rep["flexible"] = mcfg["flexible"]
    growth_rate = float(mcfg["growth_rate"]) if mcfg.get("growth_rate") is not None else None
    fig_zones = []
    for i, z in enumerate(((mcfg.get("size") or {}).get("zones") or [])):
        if "polygon" in z:
            pz = np.asarray(z["polygon"], float)
            fig_zones.append({"name": z.get("name", f"zone{i + 1}"), "bbox": [*pz.min(axis=0), *pz.max(axis=0)]})
        elif "center" in z:
            r = float(z["radius"]) / (proj.kx if sph else 1.0)
            cx, cy = (float(v) for v in z["center"])
            fig_zones.append({"name": z.get("name", f"zone{i + 1}"), "bbox": [cx - r, cy - r, cx + r, cy + r]})
    if "file" in mcfg:                      # reuse a mesh made before
        src = Path(mcfg["file"])
        nodes, tris, markers = read_triangle(src)
        P = np.column_stack(proj.fwd(nodes[:, 0], nodes[:, 1]))
        mesh = Mesh(P, tris, markers, [])
        sj = next((p for p in (src.parent / "mesh" / "sides.json", src.parent / "sides.json") if p.exists()), None)
        if sj is not None:
            mesh.sides = json.loads(sj.read_text(encoding="utf-8"))["sides"]
        else:
            mesh.sides = [{"marker": int(k), "name": str(k)} for k in sorted(set(markers) - {0, LAND_MARKER})]
            mesh.sides = side_chains(mesh)
        water = None
        h_nodes = None
        rep["mesh"] = f"reused {src}"
        dist_nodes = None
        bg = None
    else:
        size = SizeSpec.from_request(mcfg.get("size"), period_auto=period_auto)
        for z in size.zones:
            if "polygon" in z:
                pz = np.asarray(z["polygon"], float)
                z["polygon"] = np.column_stack(proj.fwd(pz[:, 0], pz[:, 1])).tolist()
            elif "center" in z:
                z["center"] = [float(v) for v in proj.fwd(*z["center"])]
            else:
                raise MeshError(f"size zone {z.get('name', '?')}: needs polygon or center + radius")
            if z.get("size") is None and z.get("coast") is None:
                raise MeshError(f"size zone {z.get('name', '?')}: needs size (whole zone) or coast (m)")
        if size.points and points:
            size.point_xy = [tuple(float(v) for v in proj.fwd(*p)) for p in points]
        if size.obstacles and obstacle_lines:
            size.lines = [np.column_stack(proj.fwd(*np.asarray(ln, float).T)).tolist() for ln in obstacle_lines
                          if len(ln) >= 2]
        dpoly = CO.domain_polygon(dom, proj)
        sides = CO.domain_sides(dpoly, dom)
        land, cinfo = load_coastline(mcfg.get("coastline"), (x0, y0, x0 + lx, y0 + ly), mdir, bathy, proj,
                                     size.coast, log=log)
        land_m = [proj.geom_fwd(g) for g in land]
        ccfg = dict(mcfg.get("clean") or {})
        keep = []
        for k in ccfg.pop("resolve", []) or []:
            pk = np.asarray(k["polygon"] if isinstance(k, dict) else k, float)
            keep.append(shapely.geometry.Polygon(np.column_stack(proj.fwd(pk[:, 0], pk[:, 1]))))
        allowed = {"min_island_area", "mole_width", "channel_width", "simplify"}
        if set(ccfg) - allowed:
            raise MeshError(f"domain.mesh.clean: unknown keys {sorted(set(ccfg) - allowed)}")
        log(f"  coastline: {cinfo['source']}")
        cl = CO.clean(land_m, dpoly, sides, mcfg.get("open_sides", "auto"), size.coast, h_min=size.min,
                      keep=keep, log=log, **{k: float(v) for k, v in ccfg.items()})
        water = cl.water
        dfn, cell = _depth_fn(bathy, proj) if bathy is not None else (None, None)
        bg = size_function(water, cl.open_lines, size, dfn)
        mesh = triangulate(water, cl.open_lines, bg, min_angle=float(mcfg.get("min_angle", 30)), log=log)
        q0 = quality(mesh.nodes, mesh.tris, mesh.markers, growth_rate)
        if not q0["ok"]:
            n = smooth(mesh)
            log(f"  smoothing: {n} node moves")
        h_nodes = bg.sample(mesh.nodes[:, 0], mesh.nodes[:, 1])
        dist_nodes = bg.sample(mesh.nodes[:, 0], mesh.nodes[:, 1], "dist")
        rep.update(coastline=cinfo, size=asdict(size) | {"point_xy": len(size.point_xy), "lines": len(size.lines)},
                   cleaning=cl.log, cleaning_summary=cl.summary(),
                   open_sides=list(cl.open_lines))
        rep["size"]["zones"] = [z.get("name", f"zone{i + 1}") for i, z in enumerate(size.zones)]
    q = quality(mesh.nodes, mesh.tris, mesh.markers, growth_rate)
    rep["quality"] = q
    if not q["ok"]:
        (mdir / "mesh_report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
        raise MeshError("mesh fails SWAN/quality rules: " + "; ".join(
            f"{h['check']} ({h['count']})" for h in q["hard"]) + f" (see {mdir / 'mesh_report.json'})")
    # depths
    if bathy is not None:
        dfn, cell = _depth_fn(bathy, proj)
        hn = h_nodes if h_nodes is not None else np.full(mesh.n, 0.0)
        depth, n_ramp = depth_at_nodes(mesh.nodes, hn, dfn, cell or float(np.min(hn) if len(hn) else 1.0),
                                       dist_nodes)
        rep["depth"] = {"min": round(float(depth.min()), 2), "max": round(float(depth.max()), 2),
                        "ramped_nodes": n_ramp}
        if n_ramp:
            log(f"  depth: {n_ramp} coastal node(s) dry or shallower than {MIN_DEPTH} m on the bathymetry "
                f"set to {MIN_DEPTH} m + {RAMP_SLOPE} x distance to coast")
    else:
        depth = None
    if points:
        names = list(point_names or [f"P{i + 1}" for i in range(len(points))])
        pxy = [tuple(float(v) for v in proj.fwd(float(px), float(py))) for px, py in points]
        ph, pw = check_points(mesh.nodes, mesh.tris, pxy, names, depth)
        q["warn"] += pw
        for w in pw:
            log(f"  warning: {w['check']}")
        if ph:
            q["hard"] += ph
            q["ok"] = False
            (mdir / "mesh_report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
            raise MeshError("; ".join(h["check"] for h in ph) + ": move the point(s) into the water, or refine "
                            "the coast there (refinement_zones / clean.resolve)")
    lon, lat = proj.inv(mesh.nodes[:, 0], mesh.nodes[:, 1])
    out_xy = np.column_stack([lon, lat])
    # SWAN reads the mesh from the run folder itself (no sub-folders in SWAN file names)
    write_triangle(folder / stem, out_xy, mesh.tris, mesh.markers, depth,
                   fmt="%.8f" if sph else "%.3f")
    # side lengths in problem units (SWAN [len]: m, or degrees when spherical)
    sides_out = []
    for s in mesh.sides:
        P = out_xy[s["nodes"]]
        L = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))]) if len(P) > 1 else np.zeros(1)
        sides_out.append({"marker": s["marker"], "name": s["name"], "box_side": s["name"].rstrip("0123456789"),
                          "nodes": s["nodes"], "length": L.round(8).tolist(),
                          "start": P[0].round(8).tolist(), "end": P[-1].round(8).tolist()})
    (mdir / "sides.json").write_text(json.dumps({"coordinates": coords, "sides": sides_out}, indent=0), encoding="utf-8")
    rep["sides"] = [{k: v for k, v in s.items() if k not in ("nodes", "length")} | {"n_nodes": len(s["nodes"])}
                    for s in sides_out]
    (mdir / "mesh_report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    (mdir / "mesh_report.md").write_text(report_md(rep), encoding="utf-8")
    if figure:
        try:
            from .mesh_figure import plot_mesh_diagnostic
            (folder / "figures").mkdir(exist_ok=True)
            fp = plot_mesh_diagnostic(folder / stem, folder / "figures" / f"{stem}_mesh_diag.png", zones=fig_zones,
                                      points=[{"name": n, "x": float(x), "y": float(y)} for n, (x, y) in
                                              zip(point_names or [f"P{i + 1}" for i in range(len(points or []))],
                                                  points or [])])
            rep["figure"] = str(Path(fp).name)
        except ImportError:
            log("  mesh figure skipped (matplotlib not installed)")
        except Exception as e:                      # a figure must never stop a run
            log(f"  mesh figure failed: {type(e).__name__}: {e}")
        (mdir / "mesh_report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    for w in q["warn"]:
        if w["check"].startswith(("large mesh", "size grows")):
            log(f"  warning: {w['check']}")
    log(f"  mesh: {q['nodes']} nodes, {q['triangles']} triangles, angles {q['min_angle']:.0f}-"
        f"{q['max_angle']:.0f} deg, size {q['size_m']['min']:.0f}-{q['size_m']['max']:.0f} m "
        f"(median {q['size_m']['p50']:.0f}), open sides "
        + ", ".join(f"{s['name']}={s['marker']}" for s in sides_out))
    UG = _unstructured_grid_cls()
    hmax = (q["size_m"]["max"] / (proj.kx if sph else 1.0))
    mx, my = max(1, int(round(lx / hmax))), max(1, int(round(ly / hmax)))
    poly = proj.geom_inv(water) if water is not None else None
    g = UG(float(x0), float(y0), float(lx), float(ly), mx, my, 0.0, mesh_file=stem,
           sides=sides_out, nodes_xy=out_xy, tris=mesh.tris, h_nodes=h_nodes, depth=depth, polygon=poly,
           report={"nodes": q["nodes"], "triangles": q["triangles"],
                   "obstacle_size_m": (rep.get("size") or {}).get("obstacles") if (rep.get("size") or {}).get("lines") else None,
                   "size_min_problem": q["size_m"]["min"] / (proj.kx if sph else 1.0)})
    return g


def report_md(rep: dict) -> str:
    q = rep["quality"]
    L = ["# Mesh report", ""]
    if rep.get("coastline"):
        L += [f"Coastline: {rep['coastline']['source']} (licence {rep['coastline']['licence']}).", ""]
    L += [f"- Nodes {q['nodes']}, triangles {q['triangles']}",
          f"- Element size (equilateral equivalent) {q['size_m']['min']:.0f} to {q['size_m']['max']:.0f} m, "
          f"median {q['size_m']['p50']:.0f} m",
          f"- Angles {q['min_angle']:.1f} to {q['max_angle']:.1f} deg (SWAN limit 143), triangles per interior "
          f"vertex {q['valence_interior']} (SWAN limit 4-10)",
          f"- Neighbour size ratio: 99th percentile {q['size_ratio_p99']}, max {q['size_ratio_max']} (triangle area); "
          + (f"node-based p50 {q['node_size_ratio']['p50']}, p90 {q['node_size_ratio']['p90']}, "
             f"max {q['node_size_ratio']['max']}" if q.get("node_size_ratio") else "n/a"),
          "- Hard checks: " + ("all pass" if q["ok"] else "; ".join(h["check"] for h in q["hard"])),
          "- Warnings: " + ("none" if not q["warn"] else "; ".join(f"{w['check']} ({w['count']})" for w in q["warn"]))]
    if rep.get("flexible"):
        f = rep["flexible"]
        L += ["", f"Flexible mesh: offshore {f['offshore_m']:g} m, nearshore {f['nearshore_m']:g} m, points and "
              f"structures {f['poi_m']:g} m, growth rate {f['growth_rate']:g}, zones {f['zones'] or 'none'}."]
        L += [f"- default (not from data): {d}" for d in f.get("defaulted") or []]
    if rep.get("size"):
        s = rep["size"]
        L += ["", "Sizes used (m; heuristic defaults unless set in the request): "
              f"coast {s['coast']:g}, max {s['max']:g}, min {s['min']:g}, growth {s['growth']:g}, "
              f"wave change {s['wave_change']} at T {s['wave_period']} s, shallow {s['shallow_depth']} m, "
              f"grade {s['grade']:g}, zones {s['zones'] or 'none'}."]
    if rep.get("cleaning_summary"):
        L += ["", "Coastline cleaning (every item is in mesh_report.json with its location):"]
        L += [f"- {k}: {v}" for k, v in rep["cleaning_summary"].items()]
    if rep.get("depth"):
        d = rep["depth"]
        L += ["", f"Depth at nodes {d['min']:.1f} to {d['max']:.1f} m; {d['ramped_nodes']} coastal node(s) "
              "that the bathymetry marks dry were given the minimum-depth ramp."]
    if rep.get("sides"):
        L += ["", "Open boundary sides (BOUNDSPEC SIDE k): " + ", ".join(
            f"{s['name']} = {s['marker']} ({s['n_nodes']} nodes)" for s in rep["sides"]) +
              f"; land and islands = {LAND_MARKER}."]
    return "\n".join(L) + "\n"


def check_text(res: dict) -> str:
    L = [f"{res['file']}: {'OK' if res['ok'] else 'FAILS'} ({res['coordinates']})",
         f"  {res['nodes']} nodes, {res['triangles']} triangles, angles {res['min_angle']}-{res['max_angle']} deg, "
         f"triangles per interior vertex {res['valence_interior']}, size {res['size_m']['min']}-"
         f"{res['size_m']['max']} m (median {res['size_m']['p50']})"]
    for h in res["hard"]:
        L.append(f"  FAIL {h['check']}: {h['count']}" + (f" at {h['at']}" if h.get("at") else ""))
    for w in res["warn"]:
        L.append(f"  warn {w['check']}: {w['count']}")
    return "\n".join(L)


def plot_mesh(path, out=None, theme=None) -> Path:
    """Mesh coloured by element size, with a zoom on the finest part and angle histograms."""
    from . import style
    plt = style.use(theme)
    from .coast import LocalProj
    nodes, tris, markers = read_mesh_any(path)
    sph = bool(np.all(np.abs(nodes[:, 1]) <= 90) and np.ptp(nodes[:, 0]) < 20)
    pr = LocalProj(float(nodes[:, 0].mean()), float(nodes[:, 1].mean()), spherical=sph)
    P = np.column_stack(pr.fwd(nodes[:, 0], nodes[:, 1]))
    u = P[tris[:, 1]] - P[tris[:, 0]]
    w = P[tris[:, 2]] - P[tris[:, 0]]
    h = np.sqrt(4 * 0.5 * np.abs(u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) / math.sqrt(3))
    fig = plt.figure(figsize=(15, 6.5))
    ax = fig.add_axes([0.04, 0.08, 0.45, 0.85])
    tp = ax.tripcolor(nodes[:, 0], nodes[:, 1], tris, facecolors=h, cmap=style.cmap("hs", theme), edgecolors="none")
    fig.colorbar(tp, ax=ax, shrink=0.8, label="element size (m)")
    if markers is not None:
        for idx, k in enumerate(sorted(set(np.asarray(markers).tolist()) - {0})):
            m = np.asarray(markers) == k
            ax.plot(nodes[m, 0], nodes[m, 1], ".", ms=1.5, color=style.series(idx, theme),
                    label="land" if k == LAND_MARKER else f"side {k}")
        ax.legend(loc="lower left", fontsize=7, markerscale=5)
    ax.set_aspect(1 / math.cos(math.radians(pr.lat0)) if sph else 1)
    ax.set_title(f"{Path(path).name}: {len(nodes)} nodes, {len(tris)} triangles")
    az = fig.add_axes([0.53, 0.08, 0.27, 0.85])
    c = nodes[tris[np.argmin(h)]].mean(axis=0)
    r = 25 * float(np.percentile(h, 5)) / (pr.kx if sph else 1)
    az.triplot(nodes[:, 0], nodes[:, 1], tris, lw=0.3, color=style.color("coast", theme))
    az.set_xlim(c[0] - r, c[0] + r)
    az.set_ylim(c[1] - r, c[1] + r)
    az.set_aspect(1 / math.cos(math.radians(pr.lat0)) if sph else 1)
    az.set_title("zoom on the finest elements", fontsize=9)
    ah = fig.add_axes([0.85, 0.55, 0.13, 0.35])
    a = angles(P, tris)
    ah.hist(a.min(axis=1), bins=30, color=style.series(0, theme), alpha=0.7, label="min")
    ah.hist(a.max(axis=1), bins=30, color=style.series(1, theme), alpha=0.7, label="max")
    ah.axvline(SWAN_MAX_ANGLE, color=style.color("coast", theme), lw=0.8, ls="--")
    ah.set_title("angles (deg); SWAN max 143", fontsize=8)
    ah.legend(fontsize=7)
    av = fig.add_axes([0.85, 0.1, 0.13, 0.3])
    val = np.bincount(tris.ravel(), minlength=len(nodes))
    be = np.unique(boundary_edges(tris))
    inner = np.setdiff1d(np.arange(len(nodes)), be)
    av.hist(val[inner], bins=np.arange(2.5, 13.5), color=style.series(2, theme))
    av.axvspan(SWAN_VALENCE[0] - 0.5, SWAN_VALENCE[1] + 0.5, color=style.color("light_fill", theme), zorder=0)
    av.set_title("triangles per interior vertex", fontsize=8)
    out = Path(out) if out else Path(str(Path(path).with_suffix("")) + "_mesh.png")
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "I2",
        "caption": f"Unstructured mesh {Path(path).name} ({len(nodes)} nodes, {len(tris)} triangles), element size and quality histograms.",
        "units": {"element_size": "m", "angle": "deg"},
        "sources": [str(path)],
        "source_footer": "Source: swan-agent mesh QA",
    })
