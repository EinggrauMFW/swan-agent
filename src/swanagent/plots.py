"""Figures for a finished SWAN run.

    from swanagent.plots import plot_run
    files = plot_run("runs/pratu")            # -> list of PNG/GIF paths in runs/pratu/figures

What gets drawn depends on what the run wrote (all read from the run folder):

  map table (FRAME / grid)   hs_map_peak.png   Hs at the peak time + mean direction arrows,
                                               coastline, depth contours, output points,
                                               nested-grid outlines
                             hs_map_max.png    highest Hs at every cell over the run (time-varying)
                             hs_map_nested.png the nested grids' own Hs drawn over the coarse map
                             hs_animation.gif  Hs map at every map output time (time-varying)
                             hs_3d.png         3D view: seabed relief with the peak Hs field at sea level
  point table (POINTS)       timeseries.png    Hs, peak period and direction at every point
  point spectra (.spc)       spectra_polar.png 2D spectra (frequency x direction) at the peak time
                             spectra_1d.png    1D spectra E(f) at the peak time
                             spectrogram.png   E(f, t) at every point (time-varying)
                             setup_map.png     wave setup (SETUP runs)
                             obstacles_zoom.png  close-up of Hs and direction around the obstacles
  transect table (CURVE)     transect_<n>.png  Hs, setup (SETUP runs) and depth along the line (peak time + run maximum)
                             transect_<n>_time.png  Hs along the line against time (time-varying)
  benchmark run              bench_analytic.png / bench_measured.png  model vs analytic solution / buoys

Obstacles (OBSTACLE lines: breakwaters, quays) are drawn on every map as thick dark lines
(dashed when the request marked their position as estimated).

Needs matplotlib (``pip install "swan-agent[plot]"``). Directions follow the run's
convention (SET NAUTICAL: coming from, clockwise from north). "Peak time" is the map (or
point) output time with the highest mean Hs.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from swancheck import parsers as P
from . import style

# Legacy module-level aliases (populated from the default theme in style.py)
_DEFAULT_THEME = style.load_theme()
SERIES = list(_DEFAULT_THEME["series"])
REF_GREY = style.color("reference", _DEFAULT_THEME)
LAND = style.color("land", _DEFAULT_THEME)
COAST = style.color("coast", _DEFAULT_THEME)
NEST = style.color("nest", _DEFAULT_THEME)
OBST = style.color("structure", _DEFAULT_THEME)
DEPTH_LEVELS = [5, 10, 20, 50, 100, 200, 500, 1000, 2000, 4000]


def __getattr__(name):
    """HS_CMAP on first use: building it needs matplotlib, reading a run folder does not."""
    if name == "HS_CMAP":
        return style.cmap("hs", _DEFAULT_THEME)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _mpl(theme=None):
    return style.use(theme)


# ---------------------------------------------------------------------------
# reading a run folder
# ---------------------------------------------------------------------------
def swan_datetime(v) -> datetime:
    t = f"{float(v):.6f}"
    return datetime(int(t[0:4]), int(t[4:6]), int(t[6:8]), int(t[9:11]), int(t[11:13]), int(t[13:15]))


@dataclass
class MapData:
    name: str
    x: np.ndarray                 # (nx,) regular; (ny, nx) rotated/curvilinear; (npts,) unstructured
    y: np.ndarray                 # (ny,) regular; (ny, nx) rotated/curvilinear; (npts,) unstructured
    times: list                   # datetimes; [] for stationary
    var: dict                     # quantity -> (nt, ny, nx) or (nt, npts)
    kind: str = "regular"         # "regular" | "rotated" | "curvilinear" | "unstructured"
    angle: float = 0.0
    triangles: np.ndarray | None = None    # (ntri, 3) vertex indices when kind == "unstructured"
    mesh_depth: np.ndarray | None = None   # (npts,) vertex depth from mesh file when DEP absent

    def __getitem__(self, k):
        return self.var[k.upper()]

    def has(self, k):
        return k.upper() in self.var

    @property
    def is_unstructured(self) -> bool:
        return self.kind == "unstructured"

    def bounds(self) -> tuple[float, float, float, float]:
        return (float(np.nanmin(self.x)), float(np.nanmin(self.y)),
                float(np.nanmax(self.x)), float(np.nanmax(self.y)))


@dataclass
class PointData:
    name: str
    names: list[str]
    xy: np.ndarray                # (npt, 2)
    times: list
    var: dict                     # quantity -> (nt, npt)

    def has(self, k):
        return k.upper() in self.var


@dataclass
class CurveData:
    name: str
    dist: np.ndarray
    times: list
    var: dict                     # quantity -> (nt, n)

    def has(self, k):
        return k.upper() in self.var


@dataclass
class Bottom:
    x: np.ndarray
    y: np.ndarray
    depth: np.ndarray             # (ny, nx), positive below datum, land negative


@dataclass
class Run:
    folder: Path
    name: str
    swn: P.SwnInput
    swn_text: str
    nautical: bool
    spherical: bool
    maps: list[MapData] = field(default_factory=list)
    points: list[PointData] = field(default_factory=list)
    curves: list[CurveData] = field(default_factory=list)
    spectra: list[tuple[str, P.Spectra, list[str]]] = field(default_factory=list)
    bottom: Bottom | None = None
    nest_boxes: list[tuple[str, tuple]] = field(default_factory=list)   # name, (x0, y0, angle, lx, ly)
    nest_outlines: list[tuple[str, np.ndarray]] = field(default_factory=list)  # name, (N, 2) polyline
    obstacles: list[dict] = field(default_factory=list)   # {"line", "trans", "refl", "name", "estimated"}

    @property
    def nonstationary(self):
        return any(len(m.times) > 1 for m in self.maps) or any(len(p.times) > 1 for p in self.points)


def _nums(args):
    out = []
    for a in args:
        try:
            out.append(float(a))
        except ValueError:
            pass
    return out


def _split_times(tab: P.Table):
    """Distinct output times and the time level of each row. A last time level with fewer
    rows than the first (a run still writing, or cut short) is dropped from ``tab``. The times
    are cut to the minute, so two outputs in one minute are two levels with the same time."""
    if not tab.has("TIME"):
        return [], np.zeros(tab.data.shape[0], int)
    from .summary import minutes
    tv = tab["TIME"]
    n0 = int(np.sum(tv == tv[0]))
    if tab.data.shape[0] % n0:
        tab.data = tab.data[:tab.data.shape[0] // n0 * n0]
        tv = tv[:tab.data.shape[0]]
    uniq = list(dict.fromkeys(tv.tolist()))
    pos = {t: i for i, t in enumerate(uniq)}
    return [swan_datetime(t) for t in minutes(uniq)], np.array([pos[t] for t in tv])


def read_adcirc_fort14(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Read ADCIRC ``fort.14`` triangular mesh -> ``(x, y, depth, triangles)`` (0-based)."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 3:
        raise ValueError(f"{path}: truncated fort.14")
    hdr = lines[1].split()
    ne, np_ = int(hdr[0]), int(hdr[1])
    xs, ys, deps = np.empty(np_, float), np.empty(np_, float), np.empty(np_, float)
    id_map: dict[int, int] = {}
    idx = 2
    for k in range(np_):
        t = lines[idx].split()
        idx += 1
        nid = int(float(t[0]))
        id_map[nid] = k
        xs[k], ys[k], deps[k] = float(t[1]), float(t[2]), float(t[3])
    tris = np.empty((ne, 3), dtype=int)
    for k in range(ne):
        t = lines[idx].split()
        idx += 1
        tris[k] = [id_map[int(float(t[2]))], id_map[int(float(t[3]))], id_map[int(float(t[4]))]]
    return xs, ys, deps, tris


def _noncomment_lines(path: Path) -> list[str]:
    out = []
    for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        s = ln.split("#", 1)[0].strip()
        if s:
            out.append(s)
    return out


def read_triangle_mesh(stem_or_path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Read Triangle ``.node`` + ``.ele`` mesh -> ``(x, y, triangles)`` (0-based)."""
    p = Path(stem_or_path)
    node_p = p if p.suffix.lower() == ".node" and p.exists() else p.with_suffix(".node")
    ele_p = p.with_suffix(".ele")
    if not node_p.exists() or not ele_p.exists():
        raise FileNotFoundError(f"Triangle mesh needs {node_p.name} and {ele_p.name}")
    nlines = _noncomment_lines(node_p)
    np_ = int(nlines[0].split()[0])
    xs, ys = np.empty(np_, float), np.empty(np_, float)
    id_map: dict[int, int] = {}
    for k in range(np_):
        t = nlines[k + 1].split()
        id_map[int(t[0])] = k
        xs[k], ys[k] = float(t[1]), float(t[2])
    elines = _noncomment_lines(ele_p)
    ne = int(elines[0].split()[0])
    tris = np.empty((ne, 3), dtype=int)
    for k in range(ne):
        t = elines[k + 1].split()
        tris[k] = [id_map[int(t[1])], id_map[int(t[2])], id_map[int(t[3])]]
    return xs, ys, tris


def read_easymesh(stem_or_path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Read Easymesh ``.n`` + ``.e`` mesh -> ``(x, y, triangles)`` (0-based)."""
    p = Path(stem_or_path)
    n_p = p if p.suffix.lower() == ".n" and p.exists() else p.with_suffix(".n")
    e_p = p.with_suffix(".e")
    if not n_p.exists() or not e_p.exists():
        raise FileNotFoundError(f"Easymesh needs {n_p.name} and {e_p.name}")
    nlines = _noncomment_lines(n_p)
    np_ = int(nlines[0].split()[0])
    xs, ys = np.empty(np_, float), np.empty(np_, float)
    id_map: dict[int, int] = {}
    for k in range(np_):
        t = nlines[k + 1].replace(":", " ").split()
        id_map[int(t[0])] = k
        xs[k], ys[k] = float(t[1]), float(t[2])
    elines = _noncomment_lines(e_p)
    ne = int(elines[0].split()[0])
    tris = np.empty((ne, 3), dtype=int)
    for k in range(ne):
        t = elines[k + 1].replace(":", " ").split()
        tris[k] = [id_map[int(t[1])], id_map[int(t[2])], id_map[int(t[3])]]
    return xs, ys, tris


def _load_unstructured_mesh(folder: Path, swn: P.SwnInput | None) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray] | None:
    rg = getattr(swn, "readgrid", None) if swn is not None else None
    try:
        if rg and rg.get("type") == "unstructured":
            fmt = rg.get("format", "adcirc")
            fname = rg.get("file") or ("fort.14" if fmt == "adcirc" else "")
            target = folder / fname if fname else folder / "fort.14"
            if fmt == "adcirc" and target.exists():
                return read_adcirc_fort14(target)
            if fmt == "triangle":
                xs, ys, tris = read_triangle_mesh(folder / fname)
                return xs, ys, None, tris
            if fmt == "easymesh":
                xs, ys, tris = read_easymesh(folder / fname)
                return xs, ys, None, tris
        # Auto-discover mesh in run folder if .swn didn't expose READGRID UNST
        if (folder / "fort.14").exists():
            return read_adcirc_fort14(folder / "fort.14")
        eles = sorted(folder.glob("*.ele"))
        if len(eles) == 1 and eles[0].with_suffix(".node").exists():
            xs, ys, tris = read_triangle_mesh(eles[0])
            return xs, ys, None, tris
        es = sorted(folder.glob("*.e"))
        if len(es) == 1 and es[0].with_suffix(".n").exists():
            xs, ys, tris = read_easymesh(es[0])
            return xs, ys, None, tris
    except Exception:  # noqa: BLE001
        return None
    return None


def _read_map(tab: P.Table, frame_args, name, swn: P.SwnInput | None = None,
              folder: Path | None = None, info: dict | None = None) -> MapData | None:
    if not (tab.has("XP") and tab.has("YP") and tab.has("HS")):
        return None
    times, lev = _split_times(tab)
    nt = max(len(times), 1)
    n = tab.data.shape[0] // nt
    first = tab.data[lev == 0] if times else tab.data
    xp = first[:, tab.columns.index("XP")]
    yp = first[:, tab.columns.index("YP")]
    v = _nums(frame_args or [])
    cg = getattr(swn, "cgrid", None) or {}
    if name == "COMPGRID" and cg.get("type") == "regular":
        # the command has the exact nodes; the table prints few digits, and -9 like a missing value
        v = [*cg["origin"], cg["angle"], *cg["length"], *cg["cells"]]

    # 1. FRAME, or regular computational grid, with known origin, angle, length, cells
    if len(v) >= 7 and (int(v[5]) + 1) * (int(v[6]) + 1) == n:
        mx, my = int(v[5]), int(v[6])
        ang = float(v[2])
        if abs(ang) < 1e-9:
            x = v[0] + np.arange(mx + 1) * v[3] / mx
            y = v[1] + np.arange(my + 1) * v[4] / my
            var = {c: tab[c].reshape(nt, y.size, x.size) for c in tab.columns if c not in ("TIME", "XP", "YP")}
            return MapData(name, x, y, times, var, kind="regular", angle=0.0)
        from swancheck.checks import _to_local_coords
        U, V = _to_local_coords(xp, yp, float(v[0]), float(v[1]), ang)
        scale = max(float(v[3]), float(v[4]), 1.0) * 1e-4
        order = np.lexsort((np.round(U / scale), np.round(V / scale)))
        X2 = xp[order].reshape(my + 1, mx + 1)
        Y2 = yp[order].reshape(my + 1, mx + 1)
        var = {}
        for c in tab.columns:
            if c in ("TIME", "XP", "YP"):
                continue
            arr = tab[c].reshape(nt, n)
            var[c] = arr[:, order].reshape(nt, my + 1, mx + 1)
        return MapData(name, X2, Y2, times, var, kind="rotated", angle=ang)

    # 2. Check unstructured BEFORE regular lattice (an unstructured mesh can lie on an nx x ny grid!)
    is_frame = bool(info and info.get("type") == "FRAM")
    mesh = _load_unstructured_mesh(folder, swn) if (folder is not None and not is_frame) else None
    cg = getattr(swn, "cgrid", None) if swn is not None else None
    if (cg and cg.get("type") == "unstructured" and not is_frame) or (
            mesh is not None and not (cg and cg.get("type") in ("regular", "curvilinear"))):
        tris = mesh[3] if (mesh is not None and mesh[0].size == n) else None
        mdep = mesh[2] if (mesh is not None and mesh[2] is not None and mesh[0].size == n) else None
        var = {c: tab[c].reshape(nt, n) for c in tab.columns if c not in ("TIME", "XP", "YP")}
        return MapData(name, xp, yp, times, var, kind="unstructured", triangles=tris, mesh_depth=mdep)

    # 3. Structured COMPGRID / unknown map table via swancheck grid classifier
    from swancheck.checks import _structured_grid_info, _to_local_coords
    kind, shape_yx, params = _structured_grid_info(xp, yp, Path(f"{name}.tab"), swn if not is_frame else None)
    if kind == "regular" and params is not None:
        x0, y0, ang, lx, ly, mx, my = params
        if abs(ang) < 1e-9:
            x = np.unique(np.round(xp, 6))
            y = np.unique(np.round(yp, 6))
            if x.size * y.size == n:
                var = {c: tab[c].reshape(nt, y.size, x.size) for c in tab.columns if c not in ("TIME", "XP", "YP")}
                return MapData(name, x, y, times, var, kind="regular", angle=0.0)
        U, V = _to_local_coords(xp, yp, x0, y0, ang)
        scale = max(lx, ly, 1.0) * 1e-4
        order = np.lexsort((np.round(U / scale), np.round(V / scale)))
        X2, Y2 = xp[order].reshape(my + 1, mx + 1), yp[order].reshape(my + 1, mx + 1)
        var = {c: tab[c].reshape(nt, n)[:, order].reshape(nt, my + 1, mx + 1)
               for c in tab.columns if c not in ("TIME", "XP", "YP")}
        return MapData(name, X2, Y2, times, var, kind="rotated", angle=ang)
    if kind == "curvilinear" and shape_yx is not None:
        ny, nx = shape_yx
        X2, Y2 = xp.reshape(ny, nx), yp.reshape(ny, nx)
        var = {c: tab[c].reshape(nt, ny, nx) for c in tab.columns if c not in ("TIME", "XP", "YP")}
        return MapData(name, X2, Y2, times, var, kind="curvilinear")

    # 4. Fallback: scattered / unstructured nodes (Delaunay triangulation on plot)
    var = {c: tab[c].reshape(nt, n) for c in tab.columns if c not in ("TIME", "XP", "YP")}
    return MapData(name, xp, yp, times, var, kind="unstructured")


def _read_mat_map(folder: Path, bcmd: P.TableCmd, swn: P.SwnInput) -> MapData | None:
    """Fallback loader for SWAN BLOCK ... '.mat' outputs (e.g. unstructured COMPGRID)."""
    if not bcmd.fname or not bcmd.fname.lower().endswith(".mat"):
        return None
    fpath = folder / bcmd.fname
    if not fpath.exists():
        return None
    try:
        from scipy.io import loadmat
    except ImportError:
        return None
    mat = loadmat(fpath)
    xp = np.asarray(mat["Xp"], float).ravel() if "Xp" in mat else None
    yp = np.asarray(mat["Yp"], float).ravel() if "Yp" in mat else None
    if xp is None or yp is None or "Hsig" not in mat:
        return None
    hs_keys = [k for k in mat if k == "Hsig" or k.startswith("Hsig_")]
    if not hs_keys:
        return None
    n = xp.size
    if len(hs_keys) == 1 and hs_keys[0] == "Hsig":
        times = []
        var = {"HS": np.asarray(mat["Hsig"], float).reshape(1, n)}
        if "Dir" in mat:
            var["DIR"] = np.asarray(mat["Dir"], float).reshape(1, n)
        if "Depth" in mat:
            var["DEP"] = np.asarray(mat["Depth"], float).reshape(1, n)
    else:
        stamps = sorted(k[5:] for k in hs_keys if k.startswith("Hsig_"))
        times = [datetime.strptime(s, "%Y%m%d_%H%M%S") for s in stamps]
        var = {"HS": np.vstack([np.asarray(mat[f"Hsig_{s}"], float).ravel() for s in stamps])}
        if all(f"Dir_{s}" in mat for s in stamps):
            var["DIR"] = np.vstack([np.asarray(mat[f"Dir_{s}"], float).ravel() for s in stamps])
        if "Depth" in mat:
            d0 = np.asarray(mat["Depth"], float).ravel()
            var["DEP"] = np.repeat(d0[None, :], len(stamps), axis=0)
        elif all(f"Depth_{s}" in mat for s in stamps):
            var["DEP"] = np.vstack([np.asarray(mat[f"Depth_{s}"], float).ravel() for s in stamps])
    mesh = _load_unstructured_mesh(folder, swn)
    tris = mesh[3] if (mesh is not None and mesh[0].size == n) else None
    mdep = mesh[2] if (mesh is not None and mesh[2] is not None and mesh[0].size == n) else None
    return MapData(bcmd.sname, xp, yp, times, var, kind="unstructured", triangles=tris, mesh_depth=mdep)


def _read_bottom(folder: Path, swn: P.SwnInput | None = None) -> Bottom | None:
    sp = folder / "spec.yaml"
    if not sp.exists():
        return None
    import yaml
    spec = yaml.safe_load(sp.read_text(encoding="utf-8")) or {}
    for inp in spec.get("inputs") or []:
        if str(inp.get("quantity", "")).lower() != "bottom":
            continue
        g, r = inp.get("grid") or {}, inp.get("read") or {}
        f = folder / str(r.get("file", ""))
        if not f.is_file() or not g.get("cells"):
            return None
        mx, my = (int(c) for c in g["cells"])
        txt = f.read_text(errors="replace", encoding="utf-8").splitlines()[int(r.get("nhedf", 0) or 0):]
        vals = np.array([P.ffloat(t) for l in txt for t in l.split()], float)
        if vals.size < (mx + 1) * (my + 1):
            return None
        d = vals[:(mx + 1) * (my + 1)].reshape(my + 1, mx + 1) * float(r.get("fac", 1) or 1)
        if int(r.get("idla", 1) or 1) in (1, 2, 5):     # these start at the upper-left corner
            d = d[::-1]
        exc = g.get("exception")
        if exc is not None:
            d[np.isclose(d, float(exc) * float(r.get("fac", 1) or 1))] = -1.0
        if g.get("type") == "curvilinear":
            sg = (spec.get("grid") or {}) if spec else {}
            srd = sg.get("read") or (swn.readgrid if swn else None) or {}
            cf = srd.get("file")
            if not cf or not (folder / str(cf)).exists():
                return None
            from . import providers as PV
            cg = PV.read_curvilinear_coords(
                folder / str(cf), (mx, my),
                fac=float(srd.get("fac", 1) or 1),
                idla=int(srd.get("idla", 1) or 1),
                nhedf=int(srd.get("nhedf", 0) or 0),
                nhedvec=int(srd.get("nhedvec", 0) or 0),
                exception=sg.get("exception"),
            )
            return Bottom(cg.X, cg.Y, d)
        if not g.get("spacing"):
            return None
        dx, dy = (float(s) for s in g["spacing"])
        x0, y0 = (float(o) for o in g.get("origin", [0, 0]))
        ang = float(g.get("angle", 0) or 0)
        if abs(ang) > 1e-9:
            from . import providers as PV
            X, Y = PV.Grid(x0, y0, dx * mx, dy * my, mx, my, ang).coords_2d()
            return Bottom(X, Y, d)
        return Bottom(x0 + dx * np.arange(mx + 1), y0 + dy * np.arange(my + 1), d)
    return None


def load_run(folder) -> Run:
    folder = Path(folder)
    swns = sorted(folder.glob("*.swn"))
    if not swns:
        raise FileNotFoundError(f"no .swn command file in {folder}")
    swn_path = swns[0]
    text = swn_path.read_text(errors="replace", encoding="utf-8")
    swn = P.parse_swn(swn_path)
    run = Run(folder, swn_path.stem, swn, text,
              nautical=swn.nautical,
              spherical=bool(re.search(r"^\s*COORD\w*\s+SPHE", text, re.I | re.M)))
    from .summary import _point_coords, _point_names
    for t in swn.tables:
        if not t.fname or not (folder / t.fname).exists():
            continue
        try:
            tab = P.parse_table(folder / t.fname, None if t.header else P.expand_quantities(t.quantities))
        except Exception:  # noqa: BLE001
            continue
        if not tab.has("HS") or tab.data.shape[0] == 0:
            continue
        info = swn.points.get(t.sname, {})
        typ = info.get("type", "")
        if typ == "POIN":
            times, lev = _split_times(tab)
            nt = max(len(times), 1)
            npt = tab.data.shape[0] // nt
            xy = np.array(_point_coords(folder, info) or [[np.nan, np.nan]] * npt, float)[:npt]
            if tab.has("XP"):
                xy = np.c_[tab["XP"][:npt], tab["YP"][:npt]]
            var = {c: tab[c].reshape(nt, npt) for c in tab.columns if c not in ("TIME",)}
            run.points.append(PointData(t.sname, _point_names(folder, t.sname, npt), xy, times, var))
        elif typ == "CURV" or tab.has("DIST"):
            if not tab.has("DIST"):
                continue
            times, lev = _split_times(tab)
            nt = max(len(times), 1)
            n = tab.data.shape[0] // nt
            var = {c: tab[c].reshape(nt, n) for c in tab.columns if c not in ("TIME",)}
            run.curves.append(CurveData(t.sname, var["DIST"][0], times, var))
        else:
            m = _read_map(tab, info.get("args") if typ == "FRAM" else None, t.sname, swn=swn, folder=folder, info=info)
            if m is not None:
                run.maps.append(m)
    if not run.maps:
        for bcmd in getattr(swn, "blocks", []):
            m = _read_mat_map(folder, bcmd, swn)
            if m is not None:
                run.maps.append(m)
    for s in swn.specs:
        f = folder / s.fname
        if f.exists():
            try:
                spc = P.parse_spc(f)
            except Exception:  # noqa: BLE001
                continue
            names = _point_names(folder, s.sname, len(spc.locations))
            run.spectra.append((s.sname, spc, names))
    for nm, info in swn.points.items():
        if info.get("type") == "NGRI":
            v = _nums(info.get("args", []))
            if len(v) >= 5:
                run.nest_boxes.append((nm, tuple(v[:5])))
        elif info.get("type") == "POIN" and any(sp.sname == nm for sp in swn.specs) \
                and not any(tb.sname == nm for tb in swn.tables):
            xy = _point_coords(folder, info)
            if xy and len(xy) >= 3:
                run.nest_outlines.append((nm, np.asarray(xy, float)))
    run.bottom = _read_bottom(folder, swn)
    run.obstacles = _read_obstacles(folder, swn)
    return run


def _read_obstacles(folder: Path, swn: P.SwnInput) -> list[dict]:
    """Obstacle lines from the .swn (names and the 'estimated' flag come from the
    generator's comment above each OBSTACLE command)."""
    return [dict(o) for o in swn.obstacles]


def _going_to(direction, nautical):
    """Unit vector of propagation from the table direction."""
    th = np.radians(direction)
    if nautical:                       # coming from, clockwise from north
        return -np.sin(th), -np.cos(th)
    return np.cos(th), np.sin(th)       # cartesian: going to, counter-clockwise from x


def _tlabel(t) -> str:
    return t.strftime("%Y-%m-%d %H:%M UTC") if isinstance(t, datetime) else ""


def _peak_index(run: Run) -> int:
    if run.maps and len(run.maps[0].times) > 1:
        hs = run.maps[0]["HS"]
        return int(np.nanargmax(np.nanmean(hs.reshape(hs.shape[0], -1), axis=1)))
    if run.points and len(run.points[0].times) > 1:
        return int(np.nanargmax(np.nanmean(run.points[0].var["HS"], axis=1)))
    return 0


def _time_index(times, t) -> int:
    if not times or t is None:
        return -1 if times else 0
    d = [abs((x - t).total_seconds()) for x in times]
    return int(np.argmin(d))


def _setup_xy_axes(ax, run: Run, x, y):
    xmin, xmax = float(np.nanmin(x)), float(np.nanmax(x))
    ymin, ymax = float(np.nanmin(y)), float(np.nanmax(y))
    if run.spherical:
        ax.set_aspect(1.0 / math.cos(math.radians(float(np.nanmean(y)))))
        ax.set_xlabel("Longitude (°E)")
        ax.set_ylabel("Latitude (°)")
    else:
        ax.set_aspect("equal")
        span = max(xmax - xmin, ymax - ymin)
        if span > 5000:
            from matplotlib.ticker import FuncFormatter
            f = FuncFormatter(lambda v, _: f"{v / 1000:g}")
            ax.xaxis.set_major_formatter(f)
            ax.yaxis.set_major_formatter(f)
            ax.set_xlabel("x (km)")
            ax.set_ylabel("y (km)")
        else:
            ax.set_xlabel("x (m)")
            ax.set_ylabel("y (m)")
    from matplotlib.ticker import MaxNLocator
    ax.xaxis.set_major_locator(MaxNLocator(5))
    ax.yaxis.set_major_locator(MaxNLocator(6))
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    for s in ("top", "right"):
        ax.spines[s].set_visible(True)


def _halo(lw=2.5):
    import matplotlib.patheffects as pe
    return [pe.withStroke(linewidth=lw, foreground="white")]


def _depth_field(run: Run, m: MapData):
    """(x, y, depth) for coastline/contours."""
    if m.is_unstructured:
        if m.has("DEP"):
            d = m["DEP"][0].copy()
            d[np.isnan(d)] = -1.0
            return m.x, m.y, d
        if m.mesh_depth is not None:
            d = m.mesh_depth.copy()
            d[np.isnan(d)] = -1.0
            return m.x, m.y, d
        return None
    if run.bottom is not None:
        b = run.bottom
        return b.x, b.y, b.depth
    if m.has("DEP"):
        d = m["DEP"][0].copy()
        d[np.isnan(d)] = -1.0
        return m.x, m.y, d
    return None


def _triangulation(m: MapData, vals: np.ndarray | None = None):
    """Build matplotlib Triangulation for an unstructured MapData, masking invalid vertices."""
    from matplotlib.tri import Triangulation
    fin = np.isfinite(m.x) & np.isfinite(m.y)
    if vals is not None:
        fin = fin & np.isfinite(vals)
    if m.triangles is not None:
        tri = Triangulation(np.nan_to_num(m.x), np.nan_to_num(m.y), m.triangles)
        mask = np.any(~fin[tri.triangles], axis=1)
        if np.any(mask):
            tri.set_mask(mask)
        return tri
    # Node-only unstructured table: fall back to Delaunay on finite vertices
    tri = Triangulation(np.nan_to_num(m.x), np.nan_to_num(m.y))
    mask = np.any(~fin[tri.triangles], axis=1)
    if np.any(mask):
        tri.set_mask(mask)
    return tri


def _safe_2d_coords(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ensure 2D grid coords are finite for pcolormesh and return valid node mask."""
    if x.ndim == 1:
        return x, y, np.ones((y.size, x.size), bool)
    ok = np.isfinite(x) & np.isfinite(y)
    if np.all(ok):
        return x, y, ok
    xm, ym = float(np.nanmean(x)), float(np.nanmean(y))
    return np.where(ok, x, xm), np.where(ok, y, ym), ok


def _draw_scalar_map(ax, m: MapData, vals: np.ndarray, cmap, norm, zorder=1):
    """Draw a scalar field on regular, rotated, curvilinear, or unstructured maps."""
    if m.is_unstructured:
        tri = _triangulation(m, vals)
        z = np.nan_to_num(vals)
        return ax.tripcolor(tri, z, shading="gouraud", cmap=cmap, norm=norm, zorder=zorder)
    X, Y, ok = _safe_2d_coords(m.x, m.y)
    z = np.ma.masked_where(~np.isfinite(vals) | ~ok, vals)
    return ax.pcolormesh(X, Y, z, shading="gouraud" if X.ndim == 2 else "nearest",
                         cmap=cmap, norm=norm, zorder=zorder)


def _draw_land_and_depth(ax, run: Run, m: MapData, contours=True):
    df = _depth_field(run, m)
    if df is None:
        return
    x, y, d = df
    if m.is_unstructured:
        tri = _triangulation(m, d)
        if (d <= 0).any() and (d > -1e9).any():
            ax.tricontourf(tri, d, levels=[-1e9, 0], colors=[LAND], zorder=2)
            if (d > 0).any():
                ax.tricontour(tri, d, levels=[0], colors=[COAST], linewidths=0.8, zorder=3)
        if contours:
            dmax = float(np.nanmax(d))
            lv = [l for l in DEPTH_LEVELS if l < dmax][-6:]
            if lv and float(np.nanmin(d)) < lv[-1]:
                cs = ax.tricontour(tri, d, levels=lv, colors="white", linewidths=0.5, alpha=0.7, zorder=2.5)
                if cs.levels.size:
                    ax.clabel(cs, fmt="%g m", fontsize=6, inline=True)
        return
    X, Y, ok = _safe_2d_coords(x, y)
    dm = np.ma.masked_where(~ok | ~np.isfinite(d), d) if (not np.all(ok)) else d
    if (d <= 0).any():
        ax.contourf(X, Y, dm, levels=[-1e9, 0], colors=[LAND], zorder=2)
        if (d > 0).any():
            ax.contour(X, Y, dm, levels=[0], colors=[COAST], linewidths=0.8, zorder=3)
    if contours:
        dmax = np.nanmax(d)
        lv = [l for l in DEPTH_LEVELS if l < dmax][-6:]
        if lv and np.nanmin(d) < lv[-1]:
            cs = ax.contour(X, Y, dm, levels=lv, colors="white", linewidths=0.5, alpha=0.7, zorder=2.5)
            ax.clabel(cs, fmt="%g m", fontsize=6, inline=True)


def _arrow_samples(m: MapData, ref_hs: np.ndarray, n_across: int = 22):
    """Select well-spaced sample indices/coords for quiver arrows on any grid type."""
    if m.is_unstructured:
        px, py = np.asarray(m.x, float), np.asarray(m.y, float)
        h = np.asarray(ref_hs, float).ravel()
        ok = np.isfinite(px) & np.isfinite(py) & np.isfinite(h) & (h > 0.05)
        if not np.any(ok):
            ok = np.isfinite(px) & np.isfinite(py)
        if not np.any(ok):
            return None
        xmin, ymin, xmax, ymax = m.bounds()
        step = max(xmax - xmin, ymax - ymin, 1e-12) / max(1, n_across)
        ix = np.floor((px[ok] - xmin) / step).astype(int)
        iy = np.floor((py[ok] - ymin) / step).astype(int)
        cx = xmin + (ix + 0.5) * step
        cy = ymin + (iy + 0.5) * step
        d2 = (px[ok] - cx) ** 2 + (py[ok] - cy) ** 2
        best: dict[tuple[int, int], tuple[float, int]] = {}
        for k, cell, dist2 in zip(np.nonzero(ok)[0].tolist(), zip(ix.tolist(), iy.tolist()), d2.tolist()):
            if cell not in best or dist2 < best[cell][0]:
                best[cell] = (dist2, k)
        sel = np.array([v[1] for v in best.values()], dtype=int)
        return ("unst", px[sel], py[sel], sel)
    if m.x.ndim == 2:
        ny, nx = m.x.shape
        sx = max(1, int(round(nx / n_across)))
        sy = max(1, int(round(ny / max(1.0, n_across * ny / max(nx, 1)))))
        s = max(sx, sy)
        return ("grid2d", m.x[::s, ::s], m.y[::s, ::s], s)
    sx = max(1, int(round(m.x.size / n_across)))
    sy = max(1, int(round(m.y.size / (n_across * m.y.size / max(m.x.size, 1)))) if m.x.size else 1)
    s = max(sx, sy)
    X, Y = np.meshgrid(m.x[::s], m.y[::s])
    return ("grid2d", X, Y, s)


def _draw_arrows(ax, run: Run, m: MapData, hs2d, dir2d, n_across=22):
    if dir2d is None:
        return None
    samp = _arrow_samples(m, hs2d, n_across=n_across)
    if samp is None:
        return None
    mode, X, Y, sel = samp
    if mode == "unst":
        hs_s = hs2d.ravel()[sel]
        dr_s = dir2d.ravel()[sel]
    else:
        hs_s = hs2d[::sel, ::sel]
        dr_s = dir2d[::sel, ::sel]
    u, v = _going_to(dr_s, run.nautical)
    ok = np.isfinite(X) & np.isfinite(Y) & np.isfinite(hs_s) & (hs_s > 0.05) & np.isfinite(dr_s)
    u = np.where(ok, u, np.nan)
    v = np.where(ok, v, np.nan)
    return ax.quiver(X, Y, u, v, angles="uv", pivot="middle", scale=n_across * 1.6, width=0.0035,
                     headwidth=4, headlength=4.5, headaxislength=4, color="white",
                     edgecolor=style.color("coast"), linewidth=0.35, zorder=4)


def _draw_points(ax, run: Run, m: MapData):
    xmin, ymin, xmax, ymax = m.bounds()
    for pdat in run.points:
        for (x, y), nm in zip(pdat.xy, pdat.names):
            if not (np.isfinite(x) and np.isfinite(y)):
                continue
            if not (xmin <= x <= xmax and ymin <= y <= ymax):
                continue
            ax.plot(x, y, "o", ms=5, mfc="white", mec=style.color("structure"), mew=1.0, zorder=6)
            ax.annotate(nm, (x, y), xytext=(4, 4), textcoords="offset points", fontsize=7,
                        color=style.color("structure"), path_effects=_halo(), zorder=7)


def _draw_nests(ax, run: Run, label=True):
    from matplotlib.patches import Polygon, Rectangle
    for nm, (x0, y0, ang, lx, ly) in run.nest_boxes:
        ax.add_patch(Rectangle((x0, y0), lx, ly, angle=ang, fill=False, ec=NEST, lw=1.4, ls="--", zorder=5))
        if label:
            a = math.radians(ang)
            ax.annotate(f"nest {nm}", (x0 + lx * math.cos(a), y0 + lx * math.sin(a)),
                        xytext=(-2, 3), textcoords="offset points", ha="right",
                        fontsize=7, color=NEST, path_effects=_halo(), zorder=7)
    for nm, poly in getattr(run, "nest_outlines", []):
        ax.add_patch(Polygon(poly, closed=True, fill=False, ec=NEST, lw=1.4, ls="--", zorder=5))
        if label and len(poly):
            k = int(np.argmax(poly[:, 0] - poly[:, 1]))
            ax.annotate(f"nest {nm}", (float(poly[k, 0]), float(poly[k, 1])),
                        xytext=(-2, 3), textcoords="offset points", ha="right",
                        fontsize=7, color=NEST, path_effects=_halo(), zorder=7)


def _draw_obstacles(ax, obstacles, label=True):
    """Obstacles as thick dark lines with a white halo; estimated ones dashed."""
    for o in obstacles:
        xy = np.asarray(o["line"], float)
        if xy.shape[0] < 2:
            continue
        ls = (0, (3, 1.5)) if o.get("estimated") else "-"
        ax.plot(xy[:, 0], xy[:, 1], color=OBST, lw=3.0, ls=ls, solid_capstyle="butt", path_effects=_halo(5.5),
                zorder=5.5)
        if label:
            txt = o.get("name", "obstacle") + (" (estimated)" if o.get("estimated") else "")
            seg = np.hypot(*np.diff(xy, axis=0).T)
            cum = np.r_[0, np.cumsum(seg)]
            j = min(int(np.searchsorted(cum, cum[-1] / 2)), len(seg)) - 1
            t = (cum[-1] / 2 - cum[max(j, 0)]) / max(seg[max(j, 0)], 1e-12)
            mid = xy[max(j, 0)] + t * (xy[max(j, 0) + 1] - xy[max(j, 0)])
            ax.annotate(txt, mid, xytext=(0, 6), textcoords="offset points", ha="center", fontsize=7,
                        color=OBST, path_effects=_halo(), zorder=7, annotation_clip=True)


def _hs_norm(*maps):
    from matplotlib.colors import Normalize
    vmax = max(float(np.nanmax(m["HS"])) for m in maps)
    return Normalize(0, max(0.1, math.ceil(vmax * 4) / 4))


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def plot_map(run: Run, m: MapData, k="peak", out=None, nests=(), norm=None):
    """Hs map with direction arrows. k: time index, 'peak' or 'max' (cell-wise maximum over the run)."""
    plt = _mpl()
    hs_all = m["HS"]
    dr_all = m["DIR"] if m.has("DIR") else None
    if k == "max" and hs_all.shape[0] > 1:
        filled = np.where(np.isfinite(hs_all), hs_all, -np.inf)
        idx = np.argmax(filled, axis=0)
        hs = np.take_along_axis(hs_all, idx[None], 0)[0]
        dr = np.take_along_axis(dr_all, idx[None], 0)[0] if dr_all is not None else None
        title = "Highest Hs over the run, and mean direction at that time"
        if m.times:
            title += f"\n{_tlabel(m.times[0])[:10]} to {_tlabel(m.times[-1])[:10]}"
    else:
        if k in ("peak", "max"):
            k = _peak_index(run)
        hs, dr = hs_all[k], (dr_all[k] if dr_all is not None else None)
        title = "Significant wave height and mean wave direction"
        if m.times:
            title += f"\n{_tlabel(m.times[k])}"
    norm = norm or _hs_norm(m, *[n[1] for n in nests])
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    hs_cmap = style.cmap("hs")
    pc = _draw_scalar_map(ax, m, hs, hs_cmap, norm, zorder=1)
    for nrun, nm in nests:               # finer grids drawn over the coarse field
        nk = _time_index(nm.times, m.times[k] if (m.times and isinstance(k, int)) else None) if k != "max" else None
        nhs = np.nanmax(nm["HS"], axis=0) if k == "max" else nm["HS"][nk]
        _draw_scalar_map(ax, nm, nhs, hs_cmap, norm, zorder=1.5)
    _draw_land_and_depth(ax, run, m)
    for nrun, nm in nests:
        if nrun.bottom is not None:
            b = nrun.bottom
            BX, BY, bok = _safe_2d_coords(b.x, b.y)
            bd = np.ma.masked_where(~bok | ~np.isfinite(b.depth), b.depth) if not np.all(bok) else b.depth
            if (b.depth <= 0).any() and (b.depth > 0).any():
                ax.contour(BX, BY, bd, levels=[0], colors=[COAST], linewidths=0.6, zorder=3)
    _draw_arrows(ax, run, m, hs, dr)
    _draw_nests(ax, run)
    _draw_obstacles(ax, run.obstacles)
    for nrun, nm in nests:
        _draw_obstacles(ax, [o for o in nrun.obstacles if o["line"] not in [p["line"] for p in run.obstacles]],
                        label=False)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    cb = fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02)
    cb.set_label("Hs (m)")
    dirnote = "arrows: direction waves travel" if dr is not None else ""
    if nests:
        dirnote += ("; " if dirnote else "") + "inside the dashed box: nested fine grid"
    if run.obstacles or any(r.obstacles for r, _ in nests):
        dirnote += ("; " if dirnote else "") + "black lines: obstacles (breakwaters)"
    ax.set_title(title, loc="left")
    if dirnote:
        ax.text(0.0, -0.1, dirnote, transform=ax.transAxes, fontsize=7, color=style.color("muted"), va="top")
    style.add_north_arrow(ax)
    style.add_scale_bar(ax, spherical=run.spherical)
    return _save(fig, out, meta={
        "figure_id": "B2",
        "caption": title.replace("\n", " — "),
        "units": {"Hs": "m"},
        "direction_convention": "arrows: going-to" if dr is not None else None,
        "source_footer": "Source: SWAN 41.51",
    })


def plot_setup_map(run: Run, m: MapData, out, k="peak"):
    """Wave setup (m above the still-water level; negative: setdown) at the peak time."""
    if not m.has("SETUP"):
        return None
    plt = _mpl()
    from matplotlib.colors import TwoSlopeNorm
    if k == "peak":
        k = _peak_index(run) if len(m.times) > 1 else 0
    su = m["SETUP"][k]
    if not np.isfinite(su).any():
        return None
    lo, hi = float(np.nanmin(su)), float(np.nanmax(su))
    norm = style.norm("difference", min(lo, -0.01), max(hi, 0.01))
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    pc = _draw_scalar_map(ax, m, su, style.cmap("difference"), norm, zorder=1)
    _draw_land_and_depth(ax, run, m)
    _draw_obstacles(ax, run.obstacles)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label("Setup (m)")
    ttl = f"Wave setup: mean water level raised by the waves (max {hi:.2f} m)"
    if m.times:
        ttl += f"\n{_tlabel(m.times[k])}"
    ax.set_title(ttl, loc="left")
    ax.text(0.0, -0.1, "red: setup, blue: setdown; zero at the deepest grid point", transform=ax.transAxes,
            fontsize=7, color=style.color("muted"), va="top")
    return _save(fig, out, meta={
        "figure_id": "B6",
        "caption": ttl.replace("\n", " — "),
        "units": {"setup": "m"},
        "source_footer": "Source: SWAN 41.51",
    })


def plot_obstacles_zoom(run: Run, m: MapData, out, k="peak", nests=()):
    """Close-up of the obstacles (breakwaters): Hs with dense direction arrows around them, at
    the peak time (or a nested grid's finer field where one covers them)."""
    if not run.obstacles:
        return None
    plt = _mpl()
    xy = np.vstack([np.asarray(o["line"], float) for o in run.obstacles])
    (x0, y0), (x1, y1) = xy.min(axis=0), xy.max(axis=0)
    if k == "peak":
        k = _peak_index(run) if len(m.times) > 1 else 0
    if m.kind != "regular":
        xmin, ymin, xmax, ymax = m.bounds()
        pad = max(0.6 * max(x1 - x0, y1 - y0), 0.1 * max(xmax - xmin, ymax - ymin))
        zx0, zx1, zy0, zy1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
        if zx1 < xmin or zx0 > xmax or zy1 < ymin or zy0 > ymax:
            return None
        hs = m["HS"][k]
        dr = m["DIR"][k] if m.has("DIR") else None
        fig, ax = plt.subplots(figsize=(7.2, 6.0))
        pc = _draw_scalar_map(ax, m, hs, style.cmap("hs"), _hs_norm(m), zorder=1)
        _draw_land_and_depth(ax, run, m)
        _draw_arrows(ax, run, m, hs, dr, n_across=26)
        _draw_obstacles(ax, run.obstacles)
        _draw_points(ax, run, m)
        _setup_xy_axes(ax, run, m.x, m.y)
        ax.set_xlim(zx0, zx1)
        ax.set_ylim(zy0, zy1)
    else:
        dx, dy = m.x[1] - m.x[0], m.y[1] - m.y[0]
        pad = max(0.6 * max(x1 - x0, y1 - y0), 12 * max(dx, dy))
        x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
        ix = (m.x >= x0) & (m.x <= x1)
        iy = (m.y >= y0) & (m.y <= y1)
        if ix.sum() < 4 or iy.sum() < 4:
            return None
        hs = m["HS"][k][np.ix_(iy, ix)]
        dr = m["DIR"][k][np.ix_(iy, ix)] if m.has("DIR") else None
        sub = MapData(m.name, m.x[ix], m.y[iy], m.times[k:k + 1] if m.times else [],
                      {kk: v[k:k + 1][:, iy][:, :, ix] for kk, v in m.var.items()})
        fig, ax = plt.subplots(figsize=(7.2, 6.0))
        pc = ax.pcolormesh(sub.x, sub.y, np.ma.masked_invalid(hs), shading="nearest", cmap=style.cmap("hs"),
                           norm=_hs_norm(sub), zorder=1)
        _draw_land_and_depth(ax, run, sub)
        _draw_arrows(ax, run, sub, hs, dr, n_across=26)
        _draw_obstacles(ax, run.obstacles)
        _draw_points(ax, run, sub)
        _setup_xy_axes(ax, run, sub.x, sub.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label("Hs (m)")
    est = any(o.get("estimated") for o in run.obstacles)
    has_td = any(o.get("trans_mode") in ("trans1d", "trans2d") for o in run.obstacles)
    ax.set_title("Waves around the obstacles" + (f"\n{_tlabel(m.times[k])}" if m.times else ""), loc="left")
    ax.text(0.0, -0.1, "black lines: obstacles" + ("; dashed: position estimated, not surveyed" if est else "")
            + "; arrows: direction waves travel"
            + ("; see obstacles_transmission.png for Kt(f, dir)" if has_td else ""),
            transform=ax.transAxes, fontsize=7, color=style.color("muted"), va="top")
    return _save(fig, out, meta={
        "figure_id": "B2",
        "caption": "Close-up of Hs and wave direction around obstacles.",
        "units": {"Hs": "m"},
        "guessed_inputs": ["obstacle position (estimated)"] if est else [],
        "source_footer": "Source: SWAN 41.51",
    })


def plot_obstacle_transmission(run: Run, out) -> Path:
    """Plot frequency-dependent (TRANS1D) and 2D (TRANS2D) obstacle transmission Kt."""
    obs_1d = [o for o in run.obstacles if o.get("trans_mode") == "trans1d" and o.get("trans_values")]
    obs_2d = [o for o in run.obstacles if o.get("trans_mode") == "trans2d" and o.get("trans_values")]
    if not (obs_1d or obs_2d):
        raise ValueError("no TRANS1D/TRANS2D obstacles to plot")

    freqs = dirs = None
    cgrid = getattr(run.swn, "cgrid", None)
    if cgrid and "spectrum" in cgrid:
        try:
            from swangen.generator import SpecError, spectral_grid_bins
            spec = {"grid": cgrid, "set": {"convention": "nautical" if run.swn.nautical else "cartesian",
                                           "nor": getattr(run.swn, "nor", 90.0)}}
            freqs, dirs, _ = spectral_grid_bins(spec)
        except SpecError:
            freqs = dirs = None

    plt = _mpl()
    n_panels = (1 if obs_1d else 0) + len(obs_2d)
    fig, axes = plt.subplots(n_panels, 1, figsize=(7.6, max(4.0, 3.6 * n_panels)), squeeze=False)
    ax_idx = 0

    if obs_1d:
        ax = axes[ax_idx, 0]
        ax_idx += 1
        all_match = freqs is not None and all(len(o["trans_values"]) == len(freqs) for o in obs_1d)
        for o in obs_1d:
            vals = np.asarray(o["trans_values"], float)
            x = freqs if all_match else np.arange(1, len(vals) + 1)
            ax.plot(x, vals, "o-", markersize=3, linewidth=1.6,
                    label=f"{o.get('name', 'obstacle')} (Kt {vals.min():g}-{vals.max():g})")
        if all_match and freqs.max() / max(freqs.min(), 1e-9) > 3:
            ax.set_xscale("log")
        ax.set_ylim(-0.04, 1.06)
        ax.set_xlabel("Frequency [Hz]" if all_match else "Frequency bin")
        ax.set_ylabel("Transmission Kt")
        ax.set_title("Frequency-dependent obstacle transmission (TRANS1D)", loc="left")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)

    for o in obs_2d:
        ax = axes[ax_idx, 0]
        ax_idx += 1
        vals = np.asarray(o["trans_values"], float)
        if freqs is not None and dirs is not None and len(vals) == len(dirs) * len(freqs):
            n_dir, n_freq, f_ax, d_ax = len(dirs), len(freqs), freqs, dirs
        elif dirs is not None and len(vals) % len(dirs) == 0:
            n_dir = len(dirs)
            n_freq = len(vals) // n_dir
            f_ax = freqs if (freqs is not None and len(freqs) == n_freq) else None
            d_ax = dirs
        elif freqs is not None and len(vals) % len(freqs) == 0:
            n_freq = len(freqs)
            n_dir = len(vals) // n_freq
            f_ax, d_ax = freqs, None
        else:
            n_dir, n_freq, f_ax, d_ax = 1, len(vals), None, None

        mat = vals.reshape(n_dir, n_freq)
        im = ax.imshow(mat, aspect="auto", origin="lower", vmin=0.0, vmax=1.0, cmap=style.cmap("probability"))
        xt = np.linspace(0, n_freq - 1, min(6, n_freq), dtype=int)
        yt = np.linspace(0, n_dir - 1, min(7, n_dir), dtype=int)
        ax.set_xticks(xt)
        ax.set_xticklabels([f"{f_ax[j]:.3g}" if f_ax is not None else str(int(j) + 1) for j in xt], fontsize=8)
        ax.set_yticks(yt)
        ax.set_yticklabels([f"{d_ax[j]:.0f}\N{DEGREE SIGN}" if d_ax is not None else str(int(j) + 1) for j in yt], fontsize=8)
        ax.set_xlabel("Frequency [Hz]" if f_ax is not None else "Frequency bin")
        d_kind = "coming-from" if getattr(run.swn, "nautical", False) else "cartesian"
        ax.set_ylabel(f"Direction [{d_kind} deg]" if d_ax is not None else "Direction bin")
        ax.set_title(f"{o.get('name', 'obstacle')} — TRANS2D Kt(f, dir) [{mat.min():g}-{mat.max():g}]", loc="left")
        fig.colorbar(im, ax=ax, label="Transmission Kt")

    fig.tight_layout()
    return _save(fig, out)


def plot_animation(run: Run, m: MapData, out, fps=4):
    """GIF of the Hs map at every map output time, on one colour scale."""
    plt = _mpl()
    from matplotlib.animation import FuncAnimation, PillowWriter
    hs_all = m["HS"]
    dr_all = m["DIR"] if m.has("DIR") else None
    norm = _hs_norm(m)
    fig, ax = plt.subplots(figsize=(6.4, 5.2))
    hs_cmap = style.cmap("hs")
    if m.is_unstructured:
        tri = _triangulation(m)
        pc = ax.tripcolor(tri, np.ma.masked_invalid(hs_all[0]), shading="gouraud", cmap=hs_cmap, norm=norm)
    else:
        pc = _draw_scalar_map(ax, m, hs_all[0], hs_cmap, norm, zorder=1)
    _draw_land_and_depth(ax, run, m, contours=False)
    ref_hs = np.nanmax(np.where(np.isfinite(hs_all), hs_all, -np.inf), axis=0)
    samp = _arrow_samples(m, ref_hs, n_across=18)
    q = None
    if dr_all is not None and samp is not None:
        mode, X, Y, sel = samp
        hs0 = hs_all[0].ravel()[sel] if mode == "unst" else hs_all[0][::sel, ::sel]
        dr0 = dr_all[0].ravel()[sel] if mode == "unst" else dr_all[0][::sel, ::sel]
        u, v = _going_to(dr0, run.nautical)
        ok = np.isfinite(X) & np.isfinite(Y) & np.isfinite(hs0) & (hs0 > 0.05) & np.isfinite(dr0)
        q = ax.quiver(X, Y, np.where(ok, u, np.nan), np.where(ok, v, np.nan),
                      angles="uv", pivot="middle", scale=18 * 1.6, width=0.0035,
                      headwidth=4, headlength=4.5, headaxislength=4, color="white",
                      edgecolor=style.color("coast"), linewidth=0.35, zorder=4)
    _draw_nests(ax, run, label=False)
    _draw_obstacles(ax, run.obstacles, label=False)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label("Hs (m)")
    ttl = ax.set_title("", loc="left")

    def frame(i):
        if m.is_unstructured:
            pc.set_array(np.ma.masked_invalid(hs_all[i]))
        else:
            pc.set_array(np.ma.masked_invalid(hs_all[i]).ravel())
        if q is not None and samp is not None:
            mode, _, _, sel = samp
            h_f = hs_all[i].ravel()[sel] if mode == "unst" else hs_all[i][::sel, ::sel]
            d_f = dr_all[i].ravel()[sel] if mode == "unst" else dr_all[i][::sel, ::sel]
            u, v = _going_to(d_f, run.nautical)
            ok = np.isfinite(h_f) & (h_f > 0.05) & np.isfinite(d_f)
            q.set_UVC(np.where(ok, u, np.nan), np.where(ok, v, np.nan))
        ttl.set_text(f"Hs and wave direction  {_tlabel(m.times[i]) if m.times else ''}")
        return pc, ttl

    anim = FuncAnimation(fig, frame, frames=hs_all.shape[0], blit=False)
    out = Path(out)
    anim.save(out, writer=PillowWriter(fps=fps))
    plt.close(fig)
    return out


def plot_3d(run: Run, m: MapData, out, k="peak", max_cells=170, clip_depth=200.0):
    """3D seabed relief seen from the open sea, painted with Hs at the peak time.
    The seabed is drawn down to ``clip_depth`` m only (deeper water is flat): waves feel the
    bottom only in the shallower part, which is where the relief matters for them."""
    plt = _mpl()
    from matplotlib.colors import LightSource
    if k == "peak":
        k = _peak_index(run)
    hs = m["HS"][k]
    norm = _hs_norm(m)
    yfac = 111_320.0 if run.spherical else 1.0
    xfac = math.cos(math.radians(float(np.nanmean(m.y)))) * yfac if run.spherical else 1.0
    xmin, ymin, xmax, ymax = m.bounds()
    xspan, yspan = (xmax - xmin) * xfac, (ymax - ymin) * yfac

    if m.is_unstructured:
        df = _depth_field(run, m)
        d = df[2] if df is not None else np.where(np.isfinite(hs), 50.0, -1.0)
        d = np.where(np.isfinite(d), d, -1.0)
        z = -np.clip(d, 0, clip_depth)
        tri = _triangulation(m)
        ti = tri.triangles
        h_tri = np.mean(hs[ti], axis=1)
        d_tri = np.mean(d[ti], axis=1)
        rgba = style.cmap("hs")(norm(np.nan_to_num(h_tri)))
        rgba[(d_tri <= 0) | ~np.isfinite(h_tri)] = [0.89, 0.87, 0.82, 1.0]
        xm_c, ym_c = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
        fin = np.isfinite(hs)
        side = "S"
        if fin.any():
            edges = {
                "S": float(np.nanmean(hs[fin & (m.y < ymin + 0.2 * (ymax - ymin))])) if np.any(fin & (m.y < ymin + 0.2 * (ymax - ymin))) else -1.0,
                "N": float(np.nanmean(hs[fin & (m.y > ymax - 0.2 * (ymax - ymin))])) if np.any(fin & (m.y > ymax - 0.2 * (ymax - ymin))) else -1.0,
                "W": float(np.nanmean(hs[fin & (m.x < xmin + 0.2 * (xmax - xmin))])) if np.any(fin & (m.x < xmin + 0.2 * (xmax - xmin))) else -1.0,
                "E": float(np.nanmean(hs[fin & (m.x > xmax - 0.2 * (xmax - xmin))])) if np.any(fin & (m.x > xmax - 0.2 * (xmax - xmin))) else -1.0,
            }
            side = max(edges, key=edges.get)
        azim = {"S": -100, "N": 80, "W": -170, "E": 10}[side]
        fig = plt.figure(figsize=(8.5, 6.0))
        ax = fig.add_subplot(projection="3d")
        pc = ax.plot_trisurf(tri, z, linewidth=0, antialiased=False, shade=True)
        pc.set_facecolor(rgba)
    elif m.x.ndim == 2:
        df = _depth_field(run, m)
        if df is not None and df[2].shape == hs.shape:
            BX, BY, d = df[0], df[1], df[2]
        else:
            BX, BY = m.x, m.y
            d = m["DEP"][0].copy() if m.has("DEP") else np.where(np.isfinite(hs), 50.0, -1.0)
        sy = max(1, int(math.ceil(BX.shape[0] / max_cells)))
        sx = max(1, int(math.ceil(BX.shape[1] / max_cells)))
        BX, BY, d, H = BX[::sy, ::sx], BY[::sy, ::sx], d[::sy, ::sx], hs[::sy, ::sx]
        BX, BY, _ = _safe_2d_coords(BX, BY)
        d = np.where(np.isfinite(d), d, -1.0)
        land = d <= 0
        z = -np.clip(d, 0, clip_depth)
        rgb = style.cmap("hs")(norm(np.nan_to_num(H)))
        shade = LightSource(azdeg=315, altdeg=35).hillshade(z, vert_exag=1.0, fraction=1.0)
        rgb[..., :3] *= (0.55 + 0.45 * shade)[..., None]
        rgb[land | ~np.isfinite(H)] = [0.89, 0.87, 0.82, 1.0]
        fin = np.isfinite(hs)
        edges = {e: float(np.nanmean(v)) if np.isfinite(v).any() else -1.0
                 for e, v in (("S", hs[0]), ("N", hs[-1]), ("W", hs[:, 0]), ("E", hs[:, -1]))}
        side = max(edges, key=edges.get) if fin.any() else "S"
        azim = {"S": -100, "N": 80, "W": -170, "E": 10}[side]
        fig = plt.figure(figsize=(8.5, 6.0))
        ax = fig.add_subplot(projection="3d")
        ax.plot_surface(BX, BY, z, facecolors=rgb, rstride=1, cstride=1, linewidth=0, antialiased=False, shade=False)
    else:
        df = _depth_field(run, m)
        if df is None:
            bx, by, d = m.x, m.y, np.where(np.isfinite(hs), 50.0, -1.0)
        else:
            bx, by, d = df
        sx = max(1, int(math.ceil(bx.size / max_cells)))
        sy = max(1, int(math.ceil(by.size / max_cells)))
        bx, by, d = bx[::sx], by[::sy], d[::sy, ::sx]
        BX, BY = np.meshgrid(bx, by)
        d = np.where(np.isfinite(d), d, -1.0)
        land = d <= 0
        z = -np.clip(d, 0, clip_depth)
        ix = np.clip(np.searchsorted(m.x, bx) - 1, 0, m.x.size - 1)
        iy = np.clip(np.searchsorted(m.y, by) - 1, 0, m.y.size - 1)
        ix = np.where((ix + 1 < m.x.size) & (np.abs(m.x[np.minimum(ix + 1, m.x.size - 1)] - bx) < np.abs(m.x[ix] - bx)), ix + 1, ix)
        iy = np.where((iy + 1 < m.y.size) & (np.abs(m.y[np.minimum(iy + 1, m.y.size - 1)] - by) < np.abs(m.y[iy] - by)), iy + 1, iy)
        H = hs[np.ix_(iy, ix)]
        rgb = style.cmap("hs")(norm(np.nan_to_num(H)))
        shade = LightSource(azdeg=315, altdeg=35).hillshade(z, vert_exag=1.0, fraction=1.0)
        rgb[..., :3] *= (0.55 + 0.45 * shade)[..., None]
        rgb[land | ~np.isfinite(H)] = [0.89, 0.87, 0.82, 1.0]
        fin = np.isfinite(hs)
        edges = {e: float(np.nanmean(v)) if np.isfinite(v).any() else -1.0
                 for e, v in (("S", hs[0]), ("N", hs[-1]), ("W", hs[:, 0]), ("E", hs[:, -1]))}
        side = max(edges, key=edges.get) if fin.any() else "S"
        azim = {"S": -100, "N": 80, "W": -170, "E": 10}[side]
        fig = plt.figure(figsize=(8.5, 6.0))
        ax = fig.add_subplot(projection="3d")
        ax.plot_surface(BX, BY, z, facecolors=rgb, rstride=1, cstride=1, linewidth=0, antialiased=False, shade=False)
    ax.set_box_aspect((xspan, yspan, max(xspan, yspan) * 0.22))
    ax.view_init(elev=35, azim=azim)
    ax.set_xlabel("Longitude (°E)" if run.spherical else "x (m)", labelpad=4)
    ax.set_ylabel("Latitude (°)" if run.spherical else "y (m)", labelpad=4)
    ax.set_zlabel("Seabed (m)")
    ax.set_zlim(-clip_depth, 0)
    ax.set_zticks(np.linspace(-clip_depth, 0, 5))
    ax.tick_params(labelsize=7, pad=0)
    sm = plt.cm.ScalarMappable(norm=norm, cmap=style.cmap("hs"))
    fig.colorbar(sm, ax=ax, shrink=0.5, pad=0.08).set_label("Hs (m)")
    ax.set_title(f"Seabed relief coloured by wave height"
                 + (f", {_tlabel(m.times[k])}" if m.times else "")
                 + f"\nseen from the {dict(S='south', N='north', W='west', E='east')[side]}; "
                 f"depths beyond {clip_depth:g} m drawn flat; vertical scale exaggerated; grey = land",
                 loc="left", fontsize=9)
    return _save(fig, out)


def plot_timeseries(run: Run, pdat: PointData, out):
    """Hs, peak period and direction at every point; the deepest point (offshore) in grey as reference."""
    plt = _mpl()
    t = pdat.times
    per = next((q for q in ("TPS", "RTP", "TM01") if pdat.has(q)), None)
    drn = next((q for q in ("DIR", "PDIR") if pdat.has(q)), None)
    rows = [("HS", "Hs (m)")] + ([(per, f"{per} (s)")] if per else []) + \
           ([(drn, "Coming from (°)" if run.nautical else "Going to (°, cartesian)")] if drn else [])
    fig, axs = plt.subplots(len(rows), 1, figsize=(8.5, 2.1 * len(rows) + 0.6), sharex=True)
    axs = np.atleast_1d(axs)
    ref = None
    if pdat.has("DEP") and len(pdat.names) > 1:
        dep = np.nanmean(pdat.var["DEP"], axis=0)
        if np.isfinite(dep).any():
            ref = int(np.nanargmax(dep))
    ci = 0
    colors = {}
    for i in range(len(pdat.names)):
        if i == ref:
            colors[i] = REF_GREY
        else:
            colors[i] = SERIES[ci % len(SERIES)] if ci < len(SERIES) else None
            ci += 1
    for ax, (q, lab) in zip(axs, rows):
        v = pdat.var[q]
        for i, nm in enumerate(pdat.names):
            if colors[i] is None or not np.isfinite(v[:, i]).any():
                continue
            kw = dict(color=colors[i], lw=1.0 if i == ref else 1.6, ls="--" if i == ref else "-",
                      label=nm + (" (offshore ref.)" if i == ref else ""), zorder=2 if i == ref else 3)
            if q == drn:
                ax.plot(t, v[:, i], ".", ms=3, color=colors[i], zorder=kw["zorder"])
            else:
                ax.plot(t, v[:, i], **kw)
        ax.set_ylabel(lab)
        ax.grid(True, axis="y")
        if q == drn:
            ax.set_ylim(0, 360)
            ax.set_yticks([0, 90, 180, 270, 360])
            if run.nautical:
                ax.set_yticklabels(["N 0", "E 90", "S 180", "W 270", "N 360"])
        else:
            ax.set_ylim(bottom=0)
    if len(pdat.names) > len(SERIES) + (ref is not None):
        axs[0].text(1, 1.02, f"first {len(SERIES)} points shown", transform=axs[0].transAxes, ha="right", fontsize=7)
    axs[0].legend(ncol=min(4, len(pdat.names)), loc="lower left", bbox_to_anchor=(0, 1.02), fontsize=8)
    fig.suptitle("Waves at the output points (times in UTC; dashed grey = deepest point, the offshore reference)",
                 x=0.02, ha="left", fontsize=10)
    fig.tight_layout()
    import matplotlib.dates as mdates
    loc = mdates.AutoDateLocator()
    axs[-1].xaxis.set_major_locator(loc)
    axs[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    fig.align_ylabels(axs)
    return _save(fig, out)


def _spec_time_index(spc: P.Spectra, when) -> int:
    if when is None or not spc.times or spc.times[0] is None:
        return len(spc.data) - 1 if spc.times and spc.times[0] is not None else 0
    ts = [swan_datetime(x) for x in spc.times]
    return _time_index(ts, when)


def plot_spectra_polar(run: Run, spc: P.Spectra, names, out, when=None, max_points=6):
    """Directional spectra E(f, theta) as polar plots: angle = direction, radius = frequency."""
    plt = _mpl()
    from matplotlib.colors import LogNorm
    k = _spec_time_index(spc, when)
    dirs = np.asarray(spc.dirs, float)
    order = np.argsort(dirs)
    th = np.radians(dirs[order])
    f = spc.freqs
    sel = [i for i in range(len(names)) if spc.data[k][i] is not None and np.nanmax(spc.data[k][i]) > 0][:max_points]
    if not sel:
        return None
    emax = max(float(np.nanmax(spc.data[k][i])) for i in sel)
    norm = LogNorm(vmin=emax * 1e-3, vmax=emax)
    n = len(sel)
    nc = min(3, n)
    nr = int(math.ceil(n / nc))
    fig, axs = plt.subplots(nr, nc, figsize=(3.7 * nc, 3.6 * nr + 0.8), subplot_kw={"projection": "polar"},
                            gridspec_kw={"wspace": 0.45, "hspace": 0.35})
    axs = np.atleast_1d(axs).ravel()
    fmax = min(float(f.max()), 0.25)
    nautical = spc.dir_key == "NDIR"
    for ax, i in zip(axs, sel):
        e = np.asarray(spc.data[k][i], float)[:, order]
        e = np.where(e > norm.vmin, e, np.nan)
        # close the circle
        thc = np.r_[th, th[0] + 2 * np.pi]
        ec = np.c_[e, e[:, :1]]
        T, R = np.meshgrid(thc, f)
        pc = ax.pcolormesh(T, R, ec, norm=norm, cmap=style.cmap("spectrum"), shading="nearest")
        if nautical:
            ax.set_theta_zero_location("N")
            ax.set_theta_direction(-1)
            ax.set_xticks(np.radians([0, 90, 180, 270]))
            ax.set_xticklabels(["N", "E", "S", "W"])
        ax.set_ylim(0, fmax)
        rt = [1 / p for p in (20, 10, 6, 4) if 1 / p < fmax]
        ax.set_yticks(rt)
        ax.set_yticklabels([f"{1 / r:.0f} s" for r in rt], fontsize=6, color=style.color("muted"))
        ax.set_rlabel_position(135)
        ax.grid(color=style.color("border"), lw=0.5)
        hs = 4 * math.sqrt(max(np.nansum(spc.energy_1d(k, i) * np.gradient(f)), 0))
        ax.set_title(f"{names[i]}  (Hs {hs:.2f} m)", fontsize=8, pad=10)
    for ax in axs[n:]:
        ax.set_visible(False)
    cb = fig.colorbar(pc, ax=axs[:n].tolist(), shrink=0.6, pad=0.06)
    cb.set_label("Energy density (m²/Hz/°)")
    when_t = spc.times[k] if spc.times and spc.times[k] else None
    hdr = "Directional wave spectra" + (f", {_tlabel(swan_datetime(when_t))}" if when_t else "")
    hdr += "\nangle: direction waves come from" if nautical else "\nangle: direction waves travel to (cartesian)"
    hdr += "; rings: wave period (outer = shorter waves)"
    fig.suptitle(hdr, x=0.02, ha="left", fontsize=9)
    return _save(fig, out)


def plot_spectra_1d(run: Run, spc: P.Spectra, names, out, when=None):
    plt = _mpl()
    k = _spec_time_index(spc, when)
    fig, ax = plt.subplots(figsize=(7, 4))
    for j, i in enumerate(range(len(names))[:len(SERIES)]):
        e = spc.energy_1d(k, i)
        if e is None:
            continue
        ax.plot(spc.freqs, e, color=SERIES[j], lw=1.6, label=names[i])
    ax.set_xlabel("Frequency (Hz)")
    ax.set_ylabel("Energy density (m²/Hz)")
    ax.set_xlim(spc.freqs.min(), min(spc.freqs.max(), 0.5))
    ax.set_ylim(bottom=0)
    ax.grid(True, axis="y")
    sec = ax.secondary_xaxis("top", functions=(lambda x: 1 / np.maximum(x, 1e-3), lambda p: 1 / np.maximum(p, 1e-3)))
    sec.set_xticks([20, 10, 6, 4, 3, 2])
    sec.set_xlabel("Period (s)")
    ax.legend(fontsize=8)
    when_t = spc.times[k] if spc.times and spc.times[k] else None
    ax.set_title("Wave spectra" + (f", {_tlabel(swan_datetime(when_t))}" if when_t else ""), loc="left")
    return _save(fig, out)


def plot_spectrogram(run: Run, spc: P.Spectra, names, out, max_points=6):
    """E(f, t) at each point: swell arrivals show as bands drifting to higher frequency."""
    plt = _mpl()
    from matplotlib.colors import LogNorm
    if not spc.times or spc.times[0] is None or len(spc.times) < 3:
        return None
    t = [swan_datetime(x) for x in spc.times]
    sel = list(range(min(len(names), max_points)))
    E = np.full((len(sel), len(t), len(spc.freqs)), np.nan)
    for a, i in enumerate(sel):
        for k in range(len(t)):
            e = spc.energy_1d(k, i)
            if e is not None:
                E[a, k] = e
    emax = np.nanmax(E)
    if not np.isfinite(emax) or emax <= 0:
        return None
    norm = LogNorm(emax * 1e-3, emax)
    fig, axs = plt.subplots(len(sel), 1, figsize=(8.5, 1.35 * len(sel) + 1), sharex=True, sharey=True)
    axs = np.atleast_1d(axs)
    for ax, a, i in zip(axs, range(len(sel)), sel):
        pc = ax.pcolormesh(t, spc.freqs, np.where(E[a] > norm.vmin, E[a], np.nan).T, norm=norm,
                           cmap=style.cmap("spectrum"), shading="nearest")
        ax.set_ylim(spc.freqs.min(), min(0.3, spc.freqs.max()))
        ax.text(0.01, 0.9, names[i], transform=ax.transAxes, fontsize=8, va="top", path_effects=_halo())
        ax.set_ylabel("f (Hz)")
    import matplotlib.dates as mdates
    loc = mdates.AutoDateLocator()
    axs[-1].xaxis.set_major_locator(loc)
    axs[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    fig.colorbar(pc, ax=axs.tolist(), shrink=0.8, pad=0.02).set_label("E(f) (m²/Hz)")
    axs[0].set_title("Wave energy by frequency over time (UTC)", loc="left")
    return _save(fig, out)


def plot_transect(run: Run, c: CurveData, out, when=None):
    plt = _mpl()
    nt = c.var["HS"].shape[0]
    k = _time_index(c.times, when) if c.times else 0
    has_dep = c.has("DEP")
    has_su = c.has("SETUP") and np.isfinite(c.var["SETUP"]).any()
    ratios = [1.4] + ([0.8] if has_su else []) + ([1] if has_dep else [])
    fig, axs = plt.subplots(len(ratios), 1, figsize=(7.5, 2.0 + 2.2 * (len(ratios) - 1) + 1.2), sharex=True,
                            gridspec_kw={"height_ratios": ratios} if len(ratios) > 1 else None)
    axs = np.atleast_1d(axs)
    d = c.dist
    km = np.nanmax(d) > 5000
    xd = d / 1000 if km else d
    ax = axs[0]
    if nt > 1:
        ax.plot(xd, c.var["HS"][k], color=SERIES[0], lw=1.8, label=f"at {_tlabel(c.times[k])}", zorder=2)
        ax.plot(xd, np.nanmax(c.var["HS"], axis=0), color=SERIES[1], lw=1.4, ls=(0, (4, 3)),
                label="highest over the run", zorder=3)
        ax.legend(fontsize=8, loc="best")
    else:
        ax.plot(xd, c.var["HS"][0], color=SERIES[0], lw=1.8)
    ax.set_ylabel("Hs (m)")
    ax.set_ylim(bottom=0)
    ax.grid(True, axis="y")
    ax.set_title(f"Transect {c.name}: wave height{', setup' if has_su else ''} and depth along the line", loc="left")
    if has_su:
        axs_ = axs[1]
        su = c.var["SETUP"][k if nt > 1 else 0]
        axs_.axhline(0, color=REF_GREY, lw=0.8)
        axs_.plot(xd, su, color=SERIES[2], lw=1.6)
        axs_.set_ylabel("Setup (m)")
        axs_.grid(True, axis="y")
    if has_dep:
        dep = c.var["DEP"][k if nt > 1 else 0]
        ax2 = axs[-1]
        ax2.fill_between(xd, np.nan_to_num(dep, nan=0), np.nanmax(dep) * 1.05 if np.isfinite(dep).any() else 1,
                         color=LAND, lw=0)
        ax2.plot(xd, dep, color=COAST, lw=1.0)
        ax2.invert_yaxis()
        ax2.set_ylabel("Depth (m)")
        ax2.set_ylim(np.nanmax(dep) * 1.05 if np.isfinite(dep).any() else 1, 0)
        ax2.grid(True, axis="y")
    axs[-1].set_xlabel("Distance along transect (km)" if km else "Distance along transect (m)")
    return _save(fig, out)


def plot_transect_time(run: Run, c: CurveData, out):
    plt = _mpl()
    if len(c.times) < 3:
        return None
    d = c.dist
    km = np.nanmax(d) > 5000
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    pc = ax.pcolormesh(d / 1000 if km else d, c.times, np.ma.masked_invalid(c.var["HS"]), shading="nearest",
                       cmap=style.cmap("hs"), vmin=0)
    ax.set_xlabel("Distance along transect (km)" if km else "Distance along transect (m)")
    import matplotlib.dates as mdates
    loc = mdates.AutoDateLocator()
    ax.yaxis.set_major_locator(loc)
    ax.yaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    fig.colorbar(pc, ax=ax, pad=0.02).set_label("Hs (m)")
    ax.set_title(f"Transect {c.name}: Hs along the line over time (UTC)", loc="left")
    return _save(fig, out)


# ---------------------------------------------------------------------------
# benchmarks
# ---------------------------------------------------------------------------
def _bench_spec(run: Run):
    from swancheck.cases import CASES
    for cname, case in CASES.items():
        for r in case.runs:
            if r.swn.lower() == f"{run.name}.swn".lower():
                return cname, r
    return None, None


def plot_benchmark(run: Run, outdir: Path, data_dirs: dict | None = None) -> list[Path]:
    """Model vs analytical solution (transect) or vs buoys (scatter with 1:1 line, bias, RMSE)."""
    plt = _mpl()
    cname, rs = _bench_spec(run)
    files = []
    if rs is None:
        return files
    if rs.analytic:
        a = rs.analytic
        anap, tabp = run.folder / a.ana_file, run.folder / a.table_file
        if anap.exists() and tabp.exists():
            ana = P.parse_ana(anap)
            tc = run.swn.table_for_file(a.table_file)
            tab = P.parse_table(tabp, None if (tc is None or tc.header) else P.expand_quantities(tc.quantities))
            if tab.has(a.coord) and tab.has("HS"):
                x, hs = tab[a.coord], tab["HS"]
                m = np.isfinite(hs)
                has_dir = "DIR" in ana.columns and tab.has("DIR")
                fig, axs = plt.subplots(2 if has_dir else 1, 1, figsize=(7.5, 5.4 if has_dir else 3.4), sharex=True)
                axs = np.atleast_1d(axs)
                axs[0].plot(ana["YP"], ana["HS"], color=COAST, lw=1.2, ls="--", label="analytical")
                axs[0].plot(x[m], hs[m], color=SERIES[0], lw=1.8, label="SWAN")
                mm = m & (x >= ana["YP"].min()) & (x <= ana["YP"].max())
                if a.max_coord is not None:
                    mm &= x <= a.max_coord
                if tab.has("DEP"):
                    mm &= tab["DEP"] >= a.min_depth
                if mm.any():
                    ref = np.interp(x[mm], ana["YP"], ana["HS"])
                    rel = (hs[mm] - ref) / ref
                    axs[0].text(0.02, 0.05, f"max |error| {np.max(np.abs(rel)):.1%}, bias {np.mean(rel):+.1%} "
                                f"({int(mm.sum())} points)", transform=axs[0].transAxes, fontsize=8)
                axs[0].set_ylabel("Hs (m)")
                axs[0].set_ylim(0, float(np.nanmax(hs[m])) * 1.25)
                axs[0].legend(fontsize=8)
                axs[0].grid(True, axis="y")
                if has_dir:
                    axs[1].plot(ana["YP"], ana["DIR"], color=COAST, lw=1.2, ls="--", label="analytical")
                    axs[1].plot(x[m], tab["DIR"][m], color=SERIES[0], lw=1.8, label="SWAN")
                    dm = tab["DIR"][m]
                    axs[1].set_ylim(float(np.nanmin(dm)) - 3, float(np.nanmax(dm)) + 3)
                    axs[1].set_ylabel("Direction (°)")
                    axs[1].grid(True, axis="y")
                axs[-1].set_xlabel("Distance along transect (m)" if a.coord == "DIST" else f"{a.coord} (m)")
                axs[0].set_title(f"Benchmark {cname} / {run.name}: SWAN vs analytical solution", loc="left")
                files.append(_save(fig, outdir / "bench_analytic.png"))
    oc = run.folder / "outcome.json"
    if rs.measured and oc.exists():
        import json
        rows = next((c.get("metrics", {}).get("buoys") for c in json.loads(oc.read_text(encoding="utf-8")).get("checks", [])
                     if c["name"] == "measured:HS_TM01"), None)
        if rows:
            fig, axs = plt.subplots(1, 2, figsize=(8.5, 4.2))
            for ax, (q, lab, u) in zip(axs, (("hs", "Hs (m)", "m"), ("tm01", "Tm01 (s)", "s"))):
                o = np.array([r[f"{q}_obs"] for r in rows])
                mdl = np.array([r[f"{q}_model"] for r in rows])
                lim = (0, max(o.max(), mdl.max()) * 1.15)
                ax.plot(lim, lim, color=REF_GREY, lw=1, ls="--", zorder=1)
                ax.scatter(o, mdl, s=46, color=SERIES[0], edgecolor="white", lw=1.2, zorder=3)
                for r, xo, ym in zip(rows, o, mdl):
                    ax.annotate(f"buoy {r['buoy']}", (xo, ym), xytext=(5, -3), textcoords="offset points", fontsize=7)
                bias = float(np.mean(mdl - o))
                rmse = float(np.sqrt(np.mean((mdl - o) ** 2)))
                si = rmse / float(np.mean(o))
                ax.text(0.04, 0.96, f"bias {bias:+.2f} {u}\nRMSE {rmse:.2f} {u}\nscatter index {si:.2f}\nn = {len(o)}",
                        transform=ax.transAxes, va="top", fontsize=8)
                ax.set_xlim(lim)
                ax.set_ylim(lim)
                ax.set_aspect("equal")
                ax.set_xlabel(f"Measured {lab}")
                ax.set_ylabel(f"SWAN {lab}")
                ax.grid(True)
            fig.suptitle(f"Benchmark {cname} / {run.name}: SWAN vs buoys (dashed: 1:1)", x=0.02, ha="left", fontsize=10)
            files.append(_save(fig, outdir / "bench_measured.png"))
    return files


# ---------------------------------------------------------------------------
# Phase 2 P1 maps: setup_domain (B1), tp_map/dir_map (B3), hs_ratio_map (B4), agitation_map (D1)
# ---------------------------------------------------------------------------
def plot_setup_domain(run: Run, out, *, m: MapData | None = None, boundary_sides: dict[str, str] | None = None,
                      title: str = "", theme=None):
    """Model setup domain map (B1): bathymetry, land, nests, boundary sides, obstacles, output points."""
    plt = _mpl(theme)
    m = m or (run.maps[0] if run.maps else None)
    fig, ax = plt.subplots(figsize=(7.4, 6.2))

    if run.bottom is not None:
        b = run.bottom
        BX, BY, bok = _safe_2d_coords(b.x, b.y)
        wet_d = np.ma.masked_where(~bok | ~np.isfinite(b.depth) | (b.depth <= 0), b.depth)
        vmax = float(np.nanpercentile(wet_d.compressed(), 98)) if wet_d.count() else 100.0
        pc = ax.pcolormesh(BX, BY, wet_d, cmap=style.cmap("depth", theme), vmin=0, vmax=max(vmax, 1.0),
                           shading="nearest", zorder=1)
        fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label("Water depth (m MSL)")
        _draw_land_and_depth(ax, run, m or MapData("B", b.x, b.y, [], {"DEP": b.depth[None]}), contours=True)
        xmin, xmax = float(np.nanmin(BX)), float(np.nanmax(BX))
        ymin, ymax = float(np.nanmin(BY)), float(np.nanmax(BY))
    elif m is not None and m.has("DEP"):
        dep = m["DEP"][0]
        wet_d = np.ma.masked_where(~np.isfinite(dep) | (dep <= 0), dep)
        vmax = float(np.nanpercentile(wet_d.compressed(), 98)) if wet_d.count() else 100.0
        pc = _draw_scalar_map(ax, m, wet_d, style.cmap("depth", theme), style.norm("depth", 0.0, max(vmax, 1.0)), zorder=1)
        fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label("Water depth (m MSL)")
        _draw_land_and_depth(ax, run, m, contours=True)
        xmin, ymin, xmax, ymax = m.bounds()
    else:
        raise ValueError("plot_setup_domain needs run.bottom or a map with DEP")

    # Domain outer frame & forced boundary sides
    sides = boundary_sides or {}
    xm, ym = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
    side_geom = {
        "S": ([xmin, xmax], [ymin, ymin], (xm, ymin), (0, -8)),
        "N": ([xmin, xmax], [ymax, ymax], (xm, ymax), (0, 6)),
        "W": ([xmin, xmin], [ymin, ymax], (xmin, ym), (-8, 0)),
        "E": ([xmax, xmax], [ymin, ymax], (xmax, ym), (8, 0)),
    }
    for sname, (xs, ys, pt, off) in side_geom.items():
        if sname in sides or sname.lower() in sides:
            lbl = sides.get(sname) or sides.get(sname.lower())
            ax.plot(xs, ys, color=style.series(1, theme), lw=2.6, zorder=6)
            ax.annotate(f"{sname}: {lbl}", pt, xytext=off, textcoords="offset points",
                        ha="center", va="center", fontsize=7, color=style.series(1, theme),
                        path_effects=_halo(), zorder=8)

    _draw_nests(ax, run)
    _draw_obstacles(ax, run.obstacles)
    if m is not None:
        _draw_points(ax, run, m)
        _setup_xy_axes(ax, run, m.x, m.y)
    else:
        _setup_xy_axes(ax, run, run.bottom.x, run.bottom.y)
    style.add_north_arrow(ax, theme=theme)
    style.add_scale_bar(ax, spherical=run.spherical, theme=theme)
    ax.set_title(title or f"Model setup domain: {run.name}", loc="left")
    return _save(fig, out, theme=theme, meta={
        "figure_id": "B1",
        "caption": f"Model setup domain for {run.name}: bathymetry, nests, boundary forcing, obstacles, and output points.",
        "units": {"depth": "m MSL"},
        "vertical_datum": "MSL",
        "source_footer": "Source: SWAN 41.51 model setup",
    })


def plot_tp_map(run: Run, m: MapData, k="peak", out=None, theme=None):
    """Peak wave period Tp/TPS map (B3)."""
    plt = _mpl(theme)
    var_key = "TPS" if m.has("TPS") else ("TP" if m.has("TP") else ("TM01" if m.has("TM01") else None))
    if var_key is None:
        raise ValueError("map has no TPS, TP, or TM01 variable")
    if k in ("peak", "max"):
        k = _peak_index(run)
    tp = m[var_key][k]
    fin = tp[np.isfinite(tp) & (tp > 0)]
    vmin, vmax = (float(np.percentile(fin, 2)), float(np.percentile(fin, 98))) if fin.size else (2.0, 18.0)
    if vmax <= vmin:
        vmax = vmin + 1.0
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    pc = _draw_scalar_map(ax, m, tp, style.cmap("period", theme), style.norm("period", vmin, vmax), zorder=1)
    _draw_land_and_depth(ax, run, m)
    _draw_nests(ax, run)
    _draw_obstacles(ax, run.obstacles)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label(f"{var_key} (s)")
    ttl = f"Wave period ({var_key})" + (f"\n{_tlabel(m.times[k])}" if m.times else "")
    ax.set_title(ttl, loc="left")
    style.add_north_arrow(ax, theme=theme)
    style.add_scale_bar(ax, spherical=run.spherical, theme=theme)
    return _save(fig, out, theme=theme, meta={
        "figure_id": "B3",
        "caption": ttl.replace("\n", " — "),
        "units": {var_key: "s"},
        "source_footer": "Source: SWAN 41.51",
    })


def plot_dir_map(run: Run, m: MapData, k="peak", out=None, theme=None):
    """Mean wave direction map using cyclic colormap + going-to arrows (B3)."""
    plt = _mpl(theme)
    if not m.has("DIR"):
        raise ValueError("map has no DIR variable")
    if k in ("peak", "max"):
        k = _peak_index(run)
    dr = m["DIR"][k]
    hs = m["HS"][k] if m.has("HS") else np.ones_like(dr)
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    pc = _draw_scalar_map(ax, m, dr, style.cmap("direction", theme), style.norm("direction", 0.0, 360.0), zorder=1)
    _draw_land_and_depth(ax, run, m)
    _draw_arrows(ax, run, m, hs, dr)
    _draw_obstacles(ax, run.obstacles)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    cb = fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02, ticks=[0, 90, 180, 270, 360])
    cb.set_label("Mean direction (deg, coming from)" if run.nautical else "Mean direction (deg)")
    ttl = "Mean wave direction and refraction pattern" + (f"\n{_tlabel(m.times[k])}" if m.times else "")
    ax.set_title(ttl, loc="left")
    ax.text(0.0, -0.1, "colour: coming-from (nautical deg); arrows: going-to", transform=ax.transAxes,
            fontsize=7, color=style.color("muted", theme), va="top")
    style.add_north_arrow(ax, theme=theme)
    style.add_scale_bar(ax, spherical=run.spherical, theme=theme)
    return _save(fig, out, theme=theme, meta={
        "figure_id": "B3",
        "caption": ttl.replace("\n", " — "),
        "units": {"dir": "deg"},
        "direction_convention": "colour: nautical coming-from; arrows: going-to",
        "source_footer": "Source: SWAN 41.51",
    })


def plot_hs_ratio_map(run: Run, m: MapData, hs_ref: float | None = None, k="peak", out=None, theme=None):
    """Wave transformation coefficient map Kt = Hs / Hs_offshore (B4), diverging around 1.0."""
    plt = _mpl(theme)
    if k in ("peak", "max"):
        k = _peak_index(run)
    hs = m["HS"][k]
    fin = hs[np.isfinite(hs) & (hs > 0)]
    if hs_ref is None:
        hs_ref = float(np.nanpercentile(fin, 95)) if fin.size else 1.0
    ratio = hs / max(float(hs_ref), 1e-6)
    hi = max(1.3, float(np.nanpercentile(ratio[np.isfinite(ratio)], 99)) if np.isfinite(ratio).any() else 1.5)
    norm = style.norm("difference", 0.0, min(hi, 2.0), vcenter=1.0)
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    pc = _draw_scalar_map(ax, m, ratio, style.cmap("difference", theme), norm, zorder=1)
    _draw_land_and_depth(ax, run, m)
    _draw_nests(ax, run)
    _draw_obstacles(ax, run.obstacles)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label(f"Hs / Hs,ref (Hs,ref = {hs_ref:.2f} m)")
    ttl = f"Wave transformation coefficient Kr·Ks·Kd (ref Hs = {hs_ref:.2f} m)"
    if m.times:
        ttl += f"\n{_tlabel(m.times[k])}"
    ax.set_title(ttl, loc="left")
    ax.text(0.0, -0.1, "< 1: sheltering / breaking; > 1: shoaling / focusing", transform=ax.transAxes,
            fontsize=7, color=style.color("muted", theme), va="top")
    style.add_north_arrow(ax, theme=theme)
    style.add_scale_bar(ax, spherical=run.spherical, theme=theme)
    return _save(fig, out, theme=theme, meta={
        "figure_id": "B4",
        "caption": f"Wave transformation ratio Hs / Hs,ref (Hs,ref = {hs_ref:.2f} m).",
        "units": {"ratio": "-"},
        "source_footer": "Source: SWAN 41.51",
    })


def plot_agitation_map(run: Run, m: MapData, hs_entrance: float | None = None,
                       limits: tuple[float, ...] = (0.3, 0.5), k="peak", out=None, theme=None):
    """Harbour agitation map (D1): Hs / Hs_entrance with operational Hs limit contours."""
    plt = _mpl(theme)
    if k in ("peak", "max"):
        k = _peak_index(run)
    hs = m["HS"][k]
    fin = hs[np.isfinite(hs) & (hs > 0)]
    if hs_entrance is None:
        hs_entrance = float(np.nanpercentile(fin, 95)) if fin.size else 1.0
    agit = hs / max(float(hs_entrance), 1e-6)
    fig, ax = plt.subplots(figsize=(7.2, 6.0))
    pc = _draw_scalar_map(ax, m, agit, style.cmap("hs", theme), style.norm("hs", 0.0, 1.2), zorder=1)
    if limits and m.kind == "regular":
        X, Y = np.meshgrid(m.x, m.y)
        cs = ax.contour(X, Y, np.ma.masked_invalid(hs), levels=sorted(limits),
                        colors=[style.color("white", theme)], linewidths=1.2, linestyles="--", zorder=4)
        ax.clabel(cs, fmt="%.1f m", fontsize=7)
    _draw_land_and_depth(ax, run, m, contours=False)
    _draw_obstacles(ax, run.obstacles)
    _draw_points(ax, run, m)
    _setup_xy_axes(ax, run, m.x, m.y)
    fig.colorbar(pc, ax=ax, shrink=0.85, pad=0.02).set_label(f"Agitation Hs / Hs,ent (Hs,ent = {hs_entrance:.2f} m)")
    ttl = f"Harbour agitation (dashed contours: Hs = {', '.join(f'{v:g}' for v in limits)} m)"
    if m.times:
        ttl += f"\n{_tlabel(m.times[k])}"
    ax.set_title(ttl, loc="left")
    style.add_north_arrow(ax, theme=theme)
    style.add_scale_bar(ax, spherical=run.spherical, theme=theme)
    return _save(fig, out, theme=theme, meta={
        "figure_id": "D1",
        "caption": f"Harbour agitation coefficient Hs / Hs,entrance (Hs,entrance = {hs_entrance:.2f} m).",
        "units": {"agitation": "-", "Hs": "m"},
        "source_footer": "Source: SWAN 41.51 harbour agitation",
    })


# ---------------------------------------------------------------------------
def _save(fig, out, meta=None, theme=None):
    if out is None:
        return fig
    return style.save(fig, out, meta=meta, theme=theme, close=True)


def plot_run(folder, outdir=None, *, animate=True, three_d=True, nested=True, theme=None, log=None) -> list[Path]:
    """Every figure that fits the run's outputs, written to ``outdir`` (default RUN/figures).
    Nested runs (sub-folders with their own .swn) get their own figures folder, and the
    coarse run gets a map with the nested fields drawn over it."""
    style.use(theme)
    folder = Path(folder)
    outdir = Path(outdir) if outdir else folder / "figures"
    run = load_run(folder)
    files: list[Path] = []

    def add(f):
        if f is not None:
            files.append(Path(f))

    def safe(fn, *a, **kw):
        try:
            add(fn(*a, **kw))
        except Exception as e:  # noqa: BLE001 - a bad figure must not sink the others
            if log:
                log(f"plot {getattr(fn, '__name__', fn)} failed: {type(e).__name__}: {e}")

    kpk = _peak_index(run)
    when = None
    if run.maps and run.maps[0].times:
        when = run.maps[0].times[kpk]
    elif run.points and run.points[0].times:
        when = run.points[0].times[kpk]
    subruns = []
    if nested:
        for sub in sorted(p for p in folder.iterdir() if p.is_dir() and any(p.glob("*.swn"))):
            try:
                subruns.append(load_run(sub))
            except Exception:  # noqa: BLE001
                pass
    for m in run.maps[:1]:
        safe(plot_map, run, m, "peak", outdir / "hs_map_peak.png")
        if m.has("SETUP"):
            safe(plot_setup_map, run, m, outdir / "setup_map.png")
        if run.obstacles:
            safe(plot_obstacles_zoom, run, m, outdir / "obstacles_zoom.png")
            if any(o.get("trans_mode") in ("trans1d", "trans2d") and o.get("trans_values") for o in run.obstacles):
                safe(plot_obstacle_transmission, run, outdir / "obstacles_transmission.png")
        if len(m.times) > 1:
            safe(plot_map, run, m, "max", outdir / "hs_map_max.png")
            if animate:
                safe(plot_animation, run, m, outdir / "hs_animation.gif")
        nests = [(r, r.maps[0]) for r in subruns if r.maps]
        if nests:
            safe(plot_map, run, m, "peak", outdir / "hs_map_nested.png", nests=nests)
        if three_d:
            safe(plot_3d, run, m, outdir / "hs_3d.png")
    for i, pdat in enumerate(run.points):
        if len(pdat.times) > 1:
            sfx = "" if i == 0 else f"_{pdat.name.lower()}"
            safe(plot_timeseries, run, pdat, outdir / f"timeseries{sfx}.png")
    for i, (sname, spc, names) in enumerate(run.spectra):
        sfx = "" if i == 0 else f"_{sname.lower()}"
        if spc.is_2d:
            safe(plot_spectra_polar, run, spc, names, outdir / f"spectra_polar{sfx}.png", when=when)
        safe(plot_spectra_1d, run, spc, names, outdir / f"spectra_1d{sfx}.png", when=when)
        safe(plot_spectrogram, run, spc, names, outdir / f"spectrogram{sfx}.png")
    for c in run.curves:
        safe(plot_transect, run, c, outdir / f"transect_{c.name.lower()}.png", when=when)
        if len(c.times) > 2:
            safe(plot_transect_time, run, c, outdir / f"transect_{c.name.lower()}_time.png")
    try:
        files += plot_benchmark(run, outdir)
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"benchmark plot failed: {type(e).__name__}: {e}")
    if nested:
        for r in subruns:
            files += plot_run(r.folder, animate=animate, three_d=three_d, nested=True, theme=theme, log=log)
    return files
