"""Convert a finished run to files other programs open directly.

  swanagent convert RUNDIR --to netcdf,geotiff,gpkg,xlsx [--epsg CODE] [-o OUTDIR]

  netcdf    <grid>.nc    every map time step on the native grid (CF; UGRID for triangles)
  geotiff   <grid>.tif   peak-time Hs, maximum Hs, peak period, direction, depth (north-up)
  gpkg      <run>.gpkg   points, transects, zones, obstacles, grid outlines
  xlsx      <run>.xlsx   summary, points, time series, transects, warnings and assumptions

``read`` turns the run folder into one ``Data`` object: directions nautical (coming from),
times UTC, dry and undefined values NaN, exact coordinates. The writers only lay it out in
their format. Every file is written under a temporary name, reopened, compared with the run,
and only then renamed; ``convert_manifest.json`` records the files, hashes and checks.

Maps come from ``plots.load_run``, points and transects from ``results.collect``. SWAN prints
few digits for coordinates (106.543 for 106.54328, whole metres in a metre grid), so where the
command file or mesh file gives the same location to within that rounding, its value is used.

The libraries are the optional extra ``convert`` (``pip install "swan-agent[convert]"``).
"""
from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import warnings as _pywarn
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import __version__
from . import plots as PL
from . import results as RS

MANIFEST = "convert_manifest.json"
FORMAT = "swanagent-convert/1"
NOT_GIVEN = "not given"
DIRECTIONS = ("dir", "pdir", "tdir")
PERIODS = ("tps", "rtp")                 # peak period: smoothed first, as in the run's figures
# long name and official CF standard name (table version 96, checked 2026-12-25). A quantity with
# no fitting name in the table has None: names are never invented.
CF_NAMES = {
    "hs": ("significant wave height", "sea_surface_wave_significant_height"),
    "hswell": ("significant height of low-frequency (swell) waves", "sea_surface_swell_wave_significant_height"),
    "tps": ("smoothed peak wave period", "sea_surface_wave_period_at_variance_spectral_density_maximum"),
    "rtp": ("peak wave period", "sea_surface_wave_period_at_variance_spectral_density_maximum"),
    "tm01": ("mean wave period Tm01",
             "sea_surface_wave_mean_period_from_variance_spectral_density_first_frequency_moment"),
    "tm02": ("mean wave period Tm02",
             "sea_surface_wave_mean_period_from_variance_spectral_density_second_frequency_moment"),
    "tmm10": ("mean wave period Tm-1,0",
              "sea_surface_wave_mean_period_from_variance_spectral_density_inverse_frequency_moment"),
    "dir": ("mean wave direction, coming from", "sea_surface_wave_from_direction"),
    "pdir": ("peak wave direction, coming from",
             "sea_surface_wave_from_direction_at_variance_spectral_density_maximum"),
    "tdir": ("direction of energy transport, coming from", None),
    "dspr": ("directional spreading of the waves", "sea_surface_wave_directional_spread"),
    "dep": ("water depth, including the water level", "sea_floor_depth_below_sea_surface"),
    "botlev": ("bottom level, positive down from the model datum", None),
    "watlev": ("water level above the model datum", None),
    "setup": ("wave set-up", None),
    "wlen": ("mean wave length", None),
    "ubot": ("near-bottom orbital velocity", None),
    "wind_x": ("wind speed, x component", "x_wind"),
    "wind_y": ("wind speed, y component", "y_wind"),
    "vel_x": ("current speed, x component", "sea_water_x_velocity"),
    "vel_y": ("current speed, y component", "sea_water_y_velocity"),
    "qb": ("fraction of breaking waves", None),
    "dissurf": ("energy dissipation by depth-induced breaking", None),
}
CF_UNITS = {"deg": "degree", "m/s": "m s-1", "m3/s": "m3 s-1", "m2/s": "m2 s-1", "-": "1"}


class ConvertError(Exception):
    """A reason, in one line, why something is not converted."""


@dataclass
class Grid:
    """One output map: values (nt, ny, nx) or (nt, n), exact node coordinates."""
    name: str
    kind: str                       # regular (x, y 1-D) | rotated, curvilinear (2-D) | mesh (n,)
    x: np.ndarray
    y: np.ndarray
    times: list                     # datetimes (UTC); [] for a stationary run
    var: dict
    peak: int                       # time index of this map's peak (plots._peak_index)
    triangles: np.ndarray | None = None

    def nodes(self) -> tuple[np.ndarray, np.ndarray]:
        return tuple(np.meshgrid(self.x, self.y)) if self.kind == "regular" else (self.x, self.y)


@dataclass
class Series:
    """A point set or transect: values (nt, n) at n fixed locations."""
    grid: str
    location: str
    names: list
    x: np.ndarray
    y: np.ndarray
    times: list                     # datetimes (UTC), or [None] for a stationary run
    var: dict


@dataclass
class Data:
    run: str
    status: str
    spherical: bool
    epsg: int | None                # None: a run in metres whose projection was not given
    crs: object = None              # pyproj CRS of --epsg
    maps: list = field(default_factory=list)
    spectral_sources: list = field(default_factory=list)
    points: list = field(default_factory=list)
    transects: list = field(default_factory=list)
    zones: list = field(default_factory=list)         # (grid, name, [ring, ...])
    obstacles: list = field(default_factory=list)     # dicts: grid, name, line, trans, trans_type, refl, estimated, note
    outlines: list = field(default_factory=list)      # (grid, parent, status, x, y, triangles or None)
    skipped: list = field(default_factory=list)       # maps that could not be used, with the reason
    notices: list = field(default_factory=list)       # warnings of the conversion itself
    meta: dict = field(default_factory=dict)          # str -> str, carried by every file
    lists: dict = field(default_factory=dict)         # the same disclosures, one item per entry


def _need(module: str, fmt: str):
    name = module.split(".")[0]
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError:
        raise ConvertError(f'{fmt} needs {name}, which is not installed: pip install "swan-agent[convert]"') from None
    except ImportError as e:
        raise ConvertError(f"{fmt} needs {name}, which is installed but does not load: {e}") from None


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
def _nums(args) -> list[float]:
    out = []
    for a in args or []:
        try:
            out.append(float(a))
        except (TypeError, ValueError):
            pass
    return out


def _print_error(v: np.ndarray, spherical: bool) -> float:
    """Largest rounding error SWAN's table output can leave in coordinates of this size: half a
    unit of the 6th digit, whole metres in a metre grid, plus single precision."""
    big = float(np.nanmax(np.abs(v))) if np.isfinite(v).any() else 0.0
    unit = 10.0 ** (math.floor(math.log10(big)) - 5) if big > 0 else 0.0
    return 0.51 * max(unit, 1e-3 if spherical else 1.0) + 2e-7 * big


def _exact(tab: np.ndarray, deck, spherical: bool) -> np.ndarray | None:
    """``deck`` (from the command or mesh file) when it is the same set of locations as the
    table's to within SWAN's rounding, else None. A coordinate SWAN printed as -9 or -99 reads
    as missing, so missing table values take the deck's."""
    deck = None if deck is None else np.asarray(deck, float)
    if deck is None or deck.shape != tab.shape or not deck.size:
        return None
    d = np.abs(deck - tab)
    return deck if not (d[np.isfinite(d)] > _print_error(tab, spherical)).any() else None


def _lattice(origin, angle, length, cells) -> tuple[np.ndarray, np.ndarray]:
    mx, my = cells
    J, I = np.mgrid[0:my + 1, 0:mx + 1]
    a = math.radians(angle)
    U, V = I * (length[0] / max(mx, 1)), J * (length[1] / max(my, 1))
    return origin[0] + U * math.cos(a) - V * math.sin(a), origin[1] + U * math.sin(a) + V * math.cos(a)


def _comp_grid(run: PL.Run):
    """Nodes of the computational grid from the command, coordinate or mesh file:
    (kind, X, Y, triangles), or None."""
    cg = run.swn.cgrid or {}
    if cg.get("type") == "regular":
        X, Y = _lattice(cg["origin"], cg["angle"], cg["length"], cg["cells"])
        return "regular", X, Y, None
    if cg.get("type") == "unstructured":
        mesh = PL._load_unstructured_mesh(run.folder, run.swn)
        return ("mesh", mesh[0], mesh[1], mesh[3]) if mesh else None
    rg = run.swn.readgrid or {}
    if cg.get("type") == "curvilinear" and cg.get("cells") and rg.get("file") and (run.folder / rg["file"]).exists():
        from .providers import read_curvilinear_coords
        try:
            g = read_curvilinear_coords(run.folder / rg["file"], tuple(cg["cells"]), fac=rg["fac"],
                                        idla=rg["idla"], nhedf=rg["nhedf"], nhedvec=rg["nhedvec"],
                                        exception=cg.get("exception"))
        except (OSError, ValueError):
            return None
        return "curvilinear", g.X, g.Y, None
    return None


def _nautical(var: dict, run: PL.Run) -> None:
    """Directions as nautical coming-from (SWAN's own DEGCNV); in place."""
    if not run.nautical:
        for q in DIRECTIONS:
            if q in var:
                var[q] = (180.0 + run.swn.nor - var[q]) % 360.0


def _mask_dry(var: dict) -> None:
    """A dry point (no Hs) has no value of any quantity; in place."""
    if "hs" in var:
        dry = ~np.isfinite(var["hs"])
        for q in set(var) - {"dist"}:                # dist: where the location is along its line
            var[q] = np.where(dry, np.nan, var[q])


def _map(run: PL.Run, m: PL.MapData, name: str) -> Grid:
    var = {q.lower(): np.array(v, float) for q, v in m.var.items()}
    n = var["hs"][0].size
    info = run.swn.points.get(m.name) or {}
    is_frame = info.get("type") == "FRAM"
    v = _nums(info.get("args")) if is_frame else []
    if is_frame and len(v) >= 7:
        X, Y = _lattice(v[:2], v[2], v[3:5], (int(v[5]), int(v[6])))
        comp = ("regular", X, Y, None)
    else:
        comp = _comp_grid(run)
    if comp and comp[1].size != n:
        raise ConvertError(f"map {m.name}: the table has {n} nodes per output time, the grid {comp[1].size} "
                           "(no TIME column, or not on the computational grid)")
    if len(set(m.times)) != len(m.times):
        raise ConvertError(f"map {m.name} has the same output time twice (several outputs in one minute)")
    kind = {"unstructured": "mesh"}.get(m.kind, m.kind)
    x, y, tri = np.asarray(m.x, float), np.asarray(m.y, float), m.triangles
    if kind == "regular":
        if comp:
            ex, ey = _exact(x, comp[1][0], run.spherical), _exact(y, comp[2][:, 0], run.spherical)
            x, y = (x if ex is None else ex), (y if ey is None else ey)
        for c in (x, y):
            if c.size < 2 or not np.ptp(np.diff(c)) <= 0.02 * abs(np.diff(c).mean()):      # also NaN
                raise ConvertError(f"map {m.name}: needs at least two evenly spaced nodes in both directions")
    elif kind == "rotated":
        # Place every node on the lattice by its own position: SWAN's rounded coordinates can put
        # the rows of a rotated table in the wrong order (plots._read_map sorts by them).
        X, Y = comp[1], comp[2]
        ux, uy = X[0, 1] - X[0, 0], Y[0, 1] - Y[0, 0]
        vx, vy = X[1, 0] - X[0, 0], Y[1, 0] - Y[0, 0]
        px, py = x.ravel() - X[0, 0], y.ravel() - Y[0, 0]
        with np.errstate(invalid="ignore"):
            i = np.rint((px * ux + py * uy) / (ux * ux + uy * uy))
            j = np.rint((px * vx + py * vy) / (vx * vx + vy * vy))
        k = j * X.shape[1] + i
        if not np.array_equal(np.sort(k), np.arange(n)):
            raise ConvertError(f"map {m.name}: SWAN printed the coordinates of this rotated grid too coarsely "
                               "to tell its nodes apart")
        order = np.argsort(k)
        var = {q: a.reshape(a.shape[0], n)[:, order].reshape(a.shape[0], *X.shape) for q, a in var.items()}
        x, y = X, Y
    else:
        if comp:
            if kind == "mesh" and comp[0] == "mesh":
                tri = comp[3]
            ex = _exact(x, comp[1].reshape(x.shape), run.spherical)
            ey = _exact(y, comp[2].reshape(y.shape), run.spherical)
            if ex is not None and ey is not None:
                x, y = ex, ey
        if kind == "mesh" and tri is None:
            raise ConvertError(f"map {m.name}: the triangles of its mesh were not found in the run folder")
    _nautical(var, run)
    _mask_dry(var)
    if not np.isfinite(var["hs"]).any():
        raise ConvertError(f"map {m.name}: no wet node with a wave height")
    with _pywarn.catch_warnings():
        _pywarn.simplefilter("ignore", RuntimeWarning)                # time levels with no wet node
        peak = PL._peak_index(replace(run, maps=[m], points=[]))
    return Grid(name, kind, x, y, list(m.times), var, peak, tri)


def _deck_line(args) -> np.ndarray | None:
    """Nodes of ``CURVE sname x0 y0 < n x y >``."""
    v = _nums(args)
    if len(v) < 5 or (len(v) - 2) % 3:
        return None
    out = [np.array([v[:2]])]
    for k in range(2, len(v), 3):
        n, end = int(v[k]), np.array(v[k + 1:k + 3])
        f = np.arange(1, n + 1)[:, None] / max(n, 1)
        out.append(out[-1][-1] + f * (end - out[-1][-1]))
    return np.vstack(out)


def _series(rows: list[dict], run: PL.Run, skipped: list) -> Series | None:
    from .summary import _point_coords
    grid, loc, kind = rows[0]["grid"], rows[0]["location"], rows[0]["kind"]
    info = run.swn.points.get(loc) or {}
    deck = (np.array(_point_coords(run.folder, info), float).reshape(-1, 2) if kind == "point"
            else _deck_line(info.get("args")))
    n = next((i for i, r in enumerate(rows) if r["time"] != rows[0]["time"]), len(rows))
    if deck is not None and len(deck) and n != len(deck):
        skipped.append(f"{grid}: {loc} has {n} rows per output time for {len(deck)} locations "
                       "(several outputs in one minute, or no TIME column)")
        return None
    rows = rows[:len(rows) // n * n]              # a last time level cut short is dropped, as in plots
    nt = len(rows) // n
    cols = list(dict.fromkeys(c for r in rows for c in r if c not in RS.FIXED))
    var = {c: np.array([np.nan if r.get(c) is None else r[c] for r in rows], float).reshape(nt, n) for c in cols}
    xy = [var.pop(c, np.full((nt, n), np.nan))[0] for c in ("xp", "yp")]
    if deck is not None and deck.shape == (n, 2):
        ex = [_exact(t, d, run.spherical) for t, d in zip(xy, deck.T)]
        if all(e is not None for e in ex):
            xy = ex
    times = [datetime.strptime(r["time"], "%Y-%m-%d %H:%M") if r["time"] else None for r in rows[::n]]
    if len(set(times)) != nt:
        skipped.append(f"{grid}: {loc} has the same output time twice (several outputs in one minute)")
        return None
    _nautical(var, run)
    _mask_dry(var)
    names = [r["name"] for r in rows[:n]] if kind == "point" else [loc]
    return Series(grid, loc, names, xy[0], xy[1], times, var)


def _check_epsg(epsg: int, spherical: bool, boxes: list, notices: list):
    """The pyproj CRS of --epsg, or a ConvertError; notes coordinates outside its area of use."""
    if spherical:
        if epsg != 4326:
            raise ConvertError(f"--epsg {epsg}: this run is in lon/lat and always uses EPSG:4326")
        return None
    pyproj = _need("pyproj", "--epsg")
    try:
        crs = pyproj.CRS.from_epsg(epsg)
    except pyproj.exceptions.CRSError:
        raise ConvertError(f"--epsg {epsg}: no such code in the EPSG database") from None
    if not crs.is_projected:
        raise ConvertError(f"--epsg {epsg} ({crs.name}) is not a projection in metres; this run is in metres")
    if any(abs(a.unit_conversion_factor - 1.0) > 1e-12 for a in crs.axis_info[:2]):
        raise ConvertError(f"--epsg {epsg} ({crs.name}) is not in metres; this run is in metres")
    if crs.area_of_use and boxes:
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        lon, lat = pyproj.Transformer.from_crs(crs, 4326, always_xy=True).transform([x0, x1, x0, x1], [y0, y0, y1, y1])
        w, s, e, n = crs.area_of_use.bounds
        inside = [math.isfinite(a) and s <= b <= n and (w <= a <= e if w <= e else (a >= w or a <= e))
                  for a, b in zip(lon, lat)]
        if not all(inside):
            notices.append(f"coordinates fall outside the area of use of EPSG:{epsg} ({crs.name}: "
                           f"{crs.area_of_use.name}); check that this is the run's projection")
    return crs


def _tidy(text, rundir: Path) -> str:
    """One line, without the folders of the computer the run was made on."""
    s = " ".join(str(text).split())
    for p, r in ((str(rundir.resolve()), "RUNDIR"), (str(Path.home()), "~")):
        if len(p) > 3:
            for form in (p, p.replace("\\", "/")):
                s = s.replace(form, r)
    return s


def _disclosures(grids: list, rundir: Path) -> dict:
    """What the run says about itself, one list per subject; nested grids carry their name."""
    out = {k: [] for k in ("warnings", "guessed_inputs", "defaulted_inputs", "extrapolated", "assumptions", "caveats")}

    def add(key, text, who):
        s = _tidy(text, rundir)
        s = f"{who}: {s}" if len(grids) > 1 else s
        if s not in out[key]:
            out[key].append(s)
    for folder, oc in grids:
        who, run = oc.get("name") or folder.name, oc.get("run") or {}
        if oc.get("error"):
            add("warnings", f"error: {oc['error']}", who)
        for w in [*(oc.get("gen_warnings") or []), *(run.get("errors") or []), *dict.fromkeys(run.get("warnings") or [])]:
            add("warnings", w, who)
        for c in oc.get("checks") or []:
            if c.get("status") != "PASS":
                add("warnings", f"check {c.get('name')} {c.get('status')}: {c.get('detail')}", who)
        for n in oc.get("notes") or []:
            add("assumptions", str(n).removeprefix("assumption: "), who)
        sm = oc.get("standards_meta")
        for k in ("guessed_inputs", "defaulted_inputs", "extrapolated"):
            for t in (sm or {}).get(k) or ([] if sm else ["not recorded by this run"]):
                add(k, t, who)
        for t in (sm or {}).get("caveats") or []:
            add("caveats", t, who)
    return out


def _outline(run: PL.Run, grid: str, parent, status):
    comp = _comp_grid(run)
    if comp is None:
        return None
    kind, X, Y, tri = comp
    if kind == "regular":
        c = ([0, 0, -1, -1], [0, -1, -1, 0])
        return grid, parent, status, X[c], Y[c], None
    return grid, parent, status, X.ravel(), Y.ravel(), tri if kind == "mesh" else _cell_triangles(X, Y)


def _cell_triangles(X: np.ndarray, Y: np.ndarray) -> np.ndarray:
    """Two triangles per grid cell; cells with a node outside the grid (NaN) are left out."""
    k = np.arange(X.size).reshape(X.shape)
    a, b, c, d = (k[:-1, :-1].ravel(), k[:-1, 1:].ravel(), k[1:, 1:].ravel(), k[1:, :-1].ravel())
    tri = np.vstack([np.c_[a, b, c], np.c_[a, c, d]])
    ok = np.isfinite(X.ravel()) & np.isfinite(Y.ravel())
    return tri[ok[tri].all(axis=1)]


def read(rundir, epsg: int | None = None, allow_fail: bool = False) -> Data:
    """Everything the writers need from a finished run folder. Changes nothing in it."""
    rundir = Path(rundir)
    if not (rundir / "outcome.json").is_file():
        raise ConvertError(f"{rundir}: no outcome.json (not a finished swanagent run)")
    grids = RS._grids(rundir)
    if not grids or grids[0][0] != rundir:
        raise ConvertError(f"{rundir}: outcome.json cannot be read")
    top = grids[0][1]
    order = {"PASS": 0, "WARN": 1}
    status = max((str(oc.get("status") or "FAIL") for _, oc in grids), key=lambda s: order.get(s, 2))
    if status not in order:
        status = "FAIL"
        if not allow_fail:
            raise ConvertError(f"{top.get('name')}: the run status is FAIL, so its results are not converted; "
                               "--allow-fail converts them, marked FAIL")
    names = [oc.get("name") or f.name for f, oc in grids]
    if len({n.casefold() for n in names}) != len(names):
        raise ConvertError(f"two grids of this run have the same name ({', '.join(names)})")
    parents = RS._parent_map(top)
    runs, skipped = {}, []
    for (folder, oc), name in zip(grids, names):
        try:
            runs[name] = PL.load_run(folder)
        except FileNotFoundError:
            skipped.append(f"{name}: no SWAN command file (the grid did not run)")
    if not runs:
        raise ConvertError(f"{rundir}: no SWAN command file")
    spherical = next(iter(runs.values())).spherical
    d = Data(str(top.get("name") or rundir.name), status, spherical, epsg, skipped=skipped)
    rows, _ = RS.collect(rundir, kinds=("point", "transect"))
    tables: dict = {}
    for r in rows:
        tables.setdefault((r["grid"], r["kind"], r["location"]), []).append(r)
    for (folder, oc), name in zip(grids, names):
        run = runs.get(name)
        if run is None:
            continue
        d.spectral_sources.append((name, run.folder, run.swn))
        for m in run.maps:
            label = name if m is run.maps[0] else f"{name}_{m.name}"
            try:
                d.maps.append(_map(run, m, label))
            except ConvertError as e:
                skipped.append(f"{name}: {e}")
        for (g, kind, _), rs in tables.items():
            if g == name:
                s = _series(rs, run, skipped)
                if s is not None:
                    (d.points if kind == "point" else d.transects).append(s)
        notes = [_tidy(n, rundir).removeprefix("assumption: ") for n in oc.get("notes") or []]
        for o in run.obstacles:
            # the command file keeps only the first word of the name
            head = re.compile(rf"obstacle {re.escape(o['name'])}(?: [^:]*)?: ")
            told = [n[m.end():] for n in notes if (m := head.match(n)) and ("ESTIMATED" in n or "user note" in n)]
            d.obstacles.append({"grid": name, "name": o["name"], "line": np.array(o["line"], float),
                                "trans": o["trans"], "refl": o["refl"],
                                "trans_type": {"trans": "constant"}.get(o["trans_mode"], o["trans_mode"]), "estimated": bool(o["estimated"]),
                                "note": "; ".join(told) or ("position estimated" if o["estimated"] else "")})
        out = _outline(run, name, parents.get(name), str(oc.get("status")))
        if out:
            d.outlines.append(out)
    zones = {n: json.loads((f / "zones.json").read_text(encoding="utf-8"))
             for (f, _), n in zip(grids, names) if (f / "zones.json").exists()}
    d.zones = [(g, str(z.get("name")), z.get("polygons") or []) for g, zs in zones.items() for z in zs]
    boxes = [(np.nanmin(o[3]), np.nanmin(o[4]), np.nanmax(o[3]), np.nanmax(o[4])) for o in d.outlines] or \
            [(np.nanmin(m.x), np.nanmin(m.y), np.nanmax(m.x), np.nanmax(m.y)) for m in d.maps]
    if epsg is not None:
        d.crs = _check_epsg(epsg, spherical, boxes, d.notices)
    if spherical:
        d.epsg = 4326
        if any(b[2] > 180 for b in boxes):
            d.notices.append("longitudes above 180 degrees are kept as in the run; some GIS programs expect -180 to 180")
    d.lists = _disclosures(grids, rundir)
    for o in d.obstacles:
        if o["estimated"]:
            t = f"obstacle {o['name']} ({o['grid']}): position estimated, not surveyed"
            if t not in d.lists["guessed_inputs"]:
                d.lists["guessed_inputs"].append(t)
    d.lists["warnings"] += [f"conversion: {t}" for t in [*d.notices, *skipped]]
    datum = str((top.get("standards_meta") or {}).get("datum") or "").strip()
    d.meta = {
        "run": d.run, "run_status": d.status,
        "swan_agent_version": f"{__version__} (converted the run)",
        "swan_version": str((top.get("run") or {}).get("version") or NOT_GIVEN),
        "projection": ("EPSG:4326 (WGS 84 longitude, latitude)" if spherical else
                       f"EPSG:{epsg} ({d.crs.name}), given with --epsg" if d.crs is not None else
                       "projection not given (model coordinates in metres)"),
        "vertical_datum": NOT_GIVEN if datum.lower() in ("", "unspecified", "unknown", "none") else datum,
        "time_zone": "UTC",
        "units": "SI: heights and depths in m, periods in s, speeds in m/s, directions in degrees",
        "direction_convention": "nautical: coming from, clockwise from " + (
            "north" if spherical else "grid north (the y axis)") + (
            "" if next(iter(runs.values())).nautical else "; converted from the run's cartesian convention"),
        "missing_values": "dry points and SWAN exception values are missing (NaN, _FillValue, NULL or an empty cell)",
        **{k: "\n".join(v) if v else "none recorded" for k, v in d.lists.items()},
    }
    return d


# ---------------------------------------------------------------------------
# checking a written file against the run
# ---------------------------------------------------------------------------
def _stats(v, x, y) -> dict:
    """Count, missing, and Hs minimum, maximum and where the maximum is."""
    v, x, y = (np.asarray(a, float).ravel() for a in (v, x, y))
    ok = np.isfinite(v)
    out = {"count": int(v.size), "missing": int(v.size - ok.sum())}
    if ok.any():
        k = int(np.nanargmax(v))
        out |= {"hs_min": float(np.nanmin(v)), "hs_max": float(v[k]), "hs_max_x": float(x[k]), "hs_max_y": float(y[k])}
    return out


def _same(what: str, got, want, tol=1e-6) -> None:
    """Raise unless the values read back are the run's (relative to single precision)."""
    got, want = np.asarray(got, float), np.asarray(want, float)
    if got.shape != want.shape:
        raise ConvertError(f"the written file does not match the run: {what} has shape {got.shape}, not {want.shape}")
    if not np.array_equal(np.isfinite(got), np.isfinite(want)):
        raise ConvertError(f"the written file does not match the run: {what} has other missing values")
    bad = np.abs(got - want) > tol * np.maximum(1.0, np.abs(want))
    if bad.any():
        k = np.unravel_index(int(np.argmax(bad)), bad.shape) if bad.ndim else ()
        raise ConvertError(f"the written file does not match the run: {what} is {got[k]:g} where the run has {want[k]:g}")


def _every_time(g: Grid):
    X, Y = g.nodes()
    nt = g.var["hs"].shape[0]
    return np.broadcast_to(X, (nt, *X.shape)), np.broadcast_to(Y, (nt, *Y.shape))


# ---------------------------------------------------------------------------
# NetCDF
# ---------------------------------------------------------------------------
_EPOCH = datetime(1970, 1, 1)


def _nc_values(a: np.ndarray) -> np.ndarray:
    return np.ma.masked_invalid(np.asarray(a, "f4"))


@contextmanager
def _nc_open(path: Path, mode: str = "r"):
    """netCDF4.Dataset, through memory for a path with non-English letters: on Windows the
    NetCDF library cannot open those."""
    nc = _need("netCDF4", "netcdf")
    if str(path).isascii():
        with nc.Dataset(str(path), mode, format="NETCDF4") as ds:
            yield ds
    elif mode == "w":
        ds = nc.Dataset("memory.nc", "w", format="NETCDF4", memory=1 << 20)
        try:
            yield ds
        finally:
            buf = ds.close()
        path.write_bytes(buf)
    else:
        with nc.Dataset("memory.nc", memory=path.read_bytes()) as ds:
            yield ds


def _write_netcdf(path: Path, d: Data, g: Grid) -> None:
    _need("netCDF4", "netcdf")
    pyproj = _need("pyproj", "netcdf") if d.epsg else None
    mesh, flat = g.kind == "mesh", g.kind == "regular"
    xn, yn = ("lon", "lat") if d.spherical else ("x", "y")
    if mesh:
        xn, yn = f"node_{xn}", f"node_{yn}"
    with _nc_open(path, "w") as ds:
        ds.Conventions = "CF-1.11 UGRID-1.0" if mesh else "CF-1.11"
        ds.title = f"SWAN wave model results, run {d.run}, grid {g.name}" + (" (RUN STATUS FAIL)" if d.status == "FAIL" else "")
        ds.source = f"SWAN {d.meta['swan_version']}"
        ds.history = f"{_now()} written by swanagent convert {__version__}"
        ds.setncatts(d.meta)
        dims = ("node",) if mesh else (yn, xn) if flat else ("j", "i")
        for n, size in zip(dims, g.var["hs"].shape[1:]):
            ds.createDimension(n, size)
        for n, v, axis in ((xn, g.x, "X"), (yn, g.y, "Y")):
            c = ds.createVariable(n, "f8", (n,) if flat else dims, fill_value=None if flat else np.nan)
            c[:] = v
            if d.spherical:
                c.standard_name, c.units = ("longitude", "degrees_east") if axis == "X" else ("latitude", "degrees_north")
            else:
                c.units = "m"
                if d.epsg:
                    c.standard_name = f"projection_{axis.lower()}_coordinate"
                else:
                    c.long_name = f"{axis.lower()} in model coordinates, projection not given"
            if flat:
                c.axis = axis
        if g.times:
            ds.createDimension("time", len(g.times))
            t = ds.createVariable("time", "i8", ("time",))
            t.standard_name, t.long_name, t.axis = "time", "time (UTC)", "T"
            t.units, t.calendar = "seconds since 1970-01-01 00:00:00", "standard"
            t.units_metadata = "leap_seconds: none"
            t[:] = [round((x - _EPOCH).total_seconds()) for x in g.times]
        if d.epsg:
            crs = ds.createVariable("crs", "i4")
            crs.setncatts(pyproj.CRS.from_epsg(d.epsg).to_cf())
            crs.epsg_code = f"EPSG:{d.epsg}"
        if mesh:
            top = ds.createVariable("mesh", "i4")
            top.cf_role, top.topology_dimension = "mesh_topology", np.int32(2)
            top.node_coordinates, top.face_node_connectivity = f"{xn} {yn}", "mesh_face_nodes"
            ds.createDimension("face", len(g.triangles))
            ds.createDimension("three", 3)
            f = ds.createVariable("mesh_face_nodes", "i4", ("face", "three"), zlib=True)
            f.cf_role, f.start_index = "face_node_connectivity", np.int32(0)
            f[:] = g.triangles
        for q, a in g.var.items():
            v = ds.createVariable(q, "f4", (("time",) if g.times else ()) + dims, zlib=True, complevel=4,
                                  fill_value=np.float32(9.96921e36))
            long, std = CF_NAMES.get(q, (f"SWAN output quantity {q.upper()}", None))
            v.long_name = long
            if std:
                v.standard_name = std
            unit = RS.UNITS.get(q, "m" if q == "hswell" else None)
            if unit:
                v.units = CF_UNITS.get(unit, unit)
            if d.epsg:
                v.grid_mapping = "crs"
            if mesh:
                v.mesh, v.location = "mesh", "node"
            if not flat:
                v.coordinates = f"{yn} {xn}"
            v[:] = _nc_values(a if g.times else a[0])


def _check_netcdf(path: Path, d: Data, g: Grid) -> dict:
    with _nc_open(path) as ds:
        xn, yn = ("lon", "lat") if d.spherical else ("x", "y")
        if g.kind == "mesh":
            xn, yn = f"node_{xn}", f"node_{yn}"
        x, y = (np.ma.filled(ds[n][:].astype(float), np.nan) for n in (xn, yn))
        _same("x", x, g.x, 1e-12)
        _same("y", y, g.y, 1e-12)
        if g.times:
            _same("time", ds["time"][:], [(t - _EPOCH).total_seconds() for t in g.times], 0)
        if g.kind == "mesh":
            _same("triangles", ds["mesh_face_nodes"][:], g.triangles, 0)
        for q, a in g.var.items():
            v = np.ma.filled(ds[q][:].astype(float), np.nan)
            _same(q, v if g.times else v[None], a)
        hs = np.ma.filled(ds["hs"][:].astype(float), np.nan)
    X, Y = _every_time(Grid(g.name, g.kind, x, y, g.times, g.var, g.peak))
    return {"file": _stats(hs, X, Y), "run": _stats(g.var["hs"], X, Y), "interpolated": False}


# ---------------------------------------------------------------------------
# GeoTIFF
# ---------------------------------------------------------------------------
MAX_PIXELS = 16_000_000                  # an interpolated map larger than this gets larger pixels
EDGE_PERCENTILE = 10                     # pixel of a curvilinear or triangular map: this percentile of its edges


def _placed(d: Data) -> None:
    if not d.epsg:
        raise ConvertError("the file has to say where on Earth the run is. This run is in metres and does not "
                           "record its projection, and it is never guessed: give the one its coordinates are in "
                           "with --epsg CODE")


class _Resample:
    """Linear interpolation from the nodes of triangles to north-up square pixels. Pixels outside
    every triangle, or using a node without a value, are NaN."""

    def __init__(self, x, y, tri, size: float):
        self.x0, y0 = float(np.nanmin(x)), float(np.nanmin(y))
        w, h = float(np.nanmax(x)) - self.x0, float(np.nanmax(y)) - y0
        self.size = max(size, math.sqrt(w * h / MAX_PIXELS))
        self.nx, self.ny = (math.ceil(v / self.size - 1e-6) + 1 for v in (w, h))
        self.y1 = y0 + (self.ny - 1) * self.size                 # centre of the top row
        # node positions in pixels (column, row) and each triangle's pixel box
        c, r = ((x - self.x0) / self.size)[tri], ((self.y1 - y) / self.size)[tri]
        c0, r0 = np.ceil(c.min(1) - 1e-6).astype(int), np.ceil(r.min(1) - 1e-6).astype(int)
        nc = np.minimum(np.floor(c.max(1) + 1e-6).astype(int), self.nx - 1) - c0 + 1
        nr = np.minimum(np.floor(r.max(1) + 1e-6).astype(int), self.ny - 1) - r0 + 1
        area = (c[:, 1] - c[:, 0]) * (r[:, 2] - r[:, 0]) - (c[:, 2] - c[:, 0]) * (r[:, 1] - r[:, 0])
        count = np.where(np.abs(area) > 1e-12, np.maximum(nc, 0) * np.maximum(nr, 0), 0)
        self.nodes = np.full((self.ny * self.nx, 3), -1, np.int32)
        self.weights = np.zeros((self.ny * self.nx, 3), np.float32)
        block = np.cumsum(count) // 2_000_000
        for b in np.unique(block[count > 0]):
            t = np.flatnonzero((block == b) & (count > 0))
            k = np.repeat(t, count[t])
            n = np.arange(len(k)) - np.repeat(np.cumsum(count[t]) - count[t], count[t])
            pc, pr = c0[k] + n % nc[k], r0[k] + n // nc[k]
            w1 = ((pc - c[k, 0]) * (r[k, 2] - r[k, 0]) - (c[k, 2] - c[k, 0]) * (pr - r[k, 0])) / area[k]
            w2 = ((c[k, 1] - c[k, 0]) * (pr - r[k, 0]) - (pc - c[k, 0]) * (r[k, 1] - r[k, 0])) / area[k]
            w = np.c_[1 - w1 - w2, w1, w2]
            ok = (w > -1e-6).all(axis=1)
            at = pr[ok] * self.nx + pc[ok]
            self.nodes[at], self.weights[at] = tri[k[ok]], np.clip(w[ok], 0, None)

    def __call__(self, v: np.ndarray) -> np.ndarray:
        out = np.full(self.ny * self.nx, np.nan)
        at = np.flatnonzero(self.nodes[:, 0] >= 0)
        w, z = self.weights[at].astype(float), np.asarray(v, float).ravel()[self.nodes[at]]
        w[w < 1e-5] = 0.0
        out[at] = np.where(w > 0, w * z, 0.0).sum(1) / w.sum(1)       # NaN where a used node has no value
        return out.reshape(self.ny, self.nx)


def _bands(d: Data, g: Grid) -> list:
    """(name, description, unit, node values, is a direction) of the GeoTIFF bands."""
    k = g.peak
    when = f"at this grid's peak time {g.times[k]:%Y-%m-%d %H:%M} UTC" if g.times else "of the stationary run"
    with _pywarn.catch_warnings():
        _pywarn.simplefilter("ignore", RuntimeWarning)               # nodes that are always dry
        top = np.nanmax(g.var["hs"], axis=0)
    out = [("hs_peak_time", f"significant wave height {when}", "m", g.var["hs"][k], False),
           ("hs_max", "highest significant wave height of each node over all output times, not one moment" if g.times
            else f"highest significant wave height, {when}", "m", top, False)]
    per = next((q for q in PERIODS if q in g.var), None)
    if per:
        out.append(("tp_peak_time", f"{CF_NAMES[per][0]} {when}", "s", g.var[per][k], False))
    if "dir" in g.var:
        out.append(("dir_peak_time", f"mean wave direction, nautical, coming from, {when}", "degree", g.var["dir"][k], True))
    if "dep" in g.var:
        out.append(("depth_peak_time", f"water depth including the water level {when}", "m", g.var["dep"][k], False))
    return out


def _pixel_size(g: Grid, tri: np.ndarray) -> float:
    if g.kind == "rotated":
        return min(math.hypot(g.x[0, 1] - g.x[0, 0], g.y[0, 1] - g.y[0, 0]),
                   math.hypot(g.x[1, 0] - g.x[0, 0], g.y[1, 0] - g.y[0, 0]))
    x, y = g.x.ravel(), g.y.ravel()
    e = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    return float(np.percentile(np.hypot(x[e[:, 0]] - x[e[:, 1]], y[e[:, 0]] - y[e[:, 1]]), EDGE_PERCENTILE))


def _raster(d: Data, g: Grid):
    """(bands north-up, west edge, north edge, pixel width, pixel height, how)."""
    bands = _bands(d, g)
    if g.kind == "regular":
        dx, dy = (g.x[-1] - g.x[0]) / (len(g.x) - 1), (g.y[-1] - g.y[0]) / (len(g.y) - 1)
        return ([(n, t, u, a[::-1]) for n, t, u, a, _ in bands], g.x[0] - dx / 2, g.y[-1] + dy / 2, dx, dy, "no")
    tri = g.triangles if g.kind == "mesh" else _cell_triangles(g.x, g.y)
    at = _Resample(g.x.ravel(), g.y.ravel(), tri, _pixel_size(g, tri))
    out = []
    for n, t, u, a, turns in bands:
        if turns:
            rad = np.radians(a)
            v = np.degrees(np.arctan2(at(np.sin(rad)), at(np.cos(rad)))) % 360.0
            v[v.astype("f4") >= 360] = 0.0
        else:
            v = at(a)
        out.append((n, f"interpolated, {t}", u, v))
    unit = "degrees" if d.spherical else "m"
    return (out, at.x0 - at.size / 2, at.y1 + at.size / 2, at.size, at.size,
            f"yes: linear, from the {g.kind} grid's nodes to square pixels of {at.size:.6g} {unit}")


def _write_geotiff(path: Path, d: Data, g: Grid) -> None:
    rasterio = _need("rasterio", "geotiff")
    _placed(d)
    bands, west, north, dx, dy, how = _raster(d, g)
    ny, nx = bands[0][3].shape
    with rasterio.open(path, "w", driver="GTiff", width=nx, height=ny, count=len(bands), dtype="float32",
                       nodata=float("nan"), crs=f"EPSG:{d.epsg}", compress="deflate", BIGTIFF="IF_SAFER",
                       transform=rasterio.transform.Affine(dx, 0, west, 0, -dy, north)) as ds:
        for i, (n, text, unit, a) in enumerate(bands, 1):
            ds.write(np.asarray(a, "f4"), i)
            ds.set_band_description(i, f"{n}: {text}")
            ds.set_band_unit(i, unit)
        ds.update_tags(grid=g.name, interpolated=how, **d.meta)


def _check_geotiff(path: Path, d: Data, g: Grid) -> dict:
    rasterio = _need("rasterio", "geotiff")
    bands, _, _, dx, dy, how = _raster(d, g)
    X, Y = g.nodes()
    inside = np.isfinite(X) & np.isfinite(Y)
    node = g.var["hs"][g.peak]
    with rasterio.open(path) as ds:
        if ds.crs is None or ds.crs.to_epsg() != d.epsg:
            raise ConvertError(f"the written file does not match the run: its projection reads back as {ds.crs}")
        got = ds.read().astype(float)
        for (n, _, _, a), b in zip(bands, got):
            _same(n, b, a)
        # look every node up by its coordinates, as a GIS does
        row, col = (np.asarray(v).reshape(-1) for v in rasterio.transform.rowcol(ds.transform, X[inside], Y[inside]))
        cx, cy = rasterio.transform.xy(ds.transform, *np.indices(got[0].shape).reshape(2, -1))
    if how == "no":
        for (n, _, _, a, _), b in zip(_bands(d, g), got):
            _same(f"{n} at the nodes", b[row, col], a.ravel())
    res = {"file": _stats(got[0], cx, cy), "run": _stats(node, X, Y), "interpolated": how != "no"}
    if how != "no":
        # a node on the outer edge can sit on a pixel line, and rounding put it just outside
        ok = (row >= 0) & (row < got.shape[1]) & (col >= 0) & (col < got.shape[2])
        diff = np.abs(got[0][row[ok], col[ok]] - node[inside][ok])
        diff = diff[np.isfinite(diff)]
        if not diff.size:
            raise ConvertError("the interpolated map has no value at any node of the run")
        f, r = res["file"], res["run"]
        if f["hs_max"] > r["hs_max"] + 1e-5 or f["hs_min"] < r["hs_min"] - 1e-5:
            raise ConvertError("the interpolated map goes outside the range of the run's values")
        res["method"] = how
        res["node_difference"] = {"nodes": int(diff.size), "mean_abs": float(diff.mean()), "max_abs": float(diff.max())}
    return res


# ---------------------------------------------------------------------------
# points and transects, for GeoPackage and Excel
# ---------------------------------------------------------------------------
def _unit(q: str) -> str:
    u = RS.UNITS.get(q, "m" if q == "hswell" else "")
    return "" if u == "-" else u


def _columns(series: list) -> list:
    return list(dict.fromkeys(q for s in series for q in s.var))


def _highest(s: Series) -> list:
    """Time index of the highest Hs of every location; None where it is always dry."""
    hs = s.var.get("hs")
    if hs is None:
        return [0 if len(s.times) == 1 else None] * len(s.x)
    return [int(np.nanargmax(c)) if np.isfinite(c).any() else None for c in hs.T]


def _at_highest(series: list) -> list[dict]:
    """One row per location: its values at the time of its own highest Hs."""
    out = []
    for s in series:
        for i, k in enumerate(_highest(s)):
            out.append({"grid": s.grid, "point_set": s.location, "name": s.names[i], "x": s.x[i], "y": s.y[i],
                        "time": s.times[k] if k is not None else None,
                        **{q: a[k, i] if k is not None else np.nan for q, a in s.var.items()}})
    return out


# ---------------------------------------------------------------------------
# GeoPackage
# ---------------------------------------------------------------------------
def _outline_polygon(x, y, tri):
    """Area covered by a mesh or a curvilinear grid: the edges used by one triangle only."""
    shapely = _need("shapely", "gpkg")
    e = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    e, n = np.unique(e, axis=0, return_counts=True)
    e = e[n == 1]
    return shapely.build_area(shapely.multilinestrings(shapely.linestrings(np.stack([x[e], y[e]], axis=-1))))


def _layers(d: Data) -> dict:
    """layer -> (geometry type or None, geometries, {field: values})."""
    shapely = _need("shapely", "gpkg")

    def text(v):
        return np.array([None if t is None else str(t) for t in v], object)

    def number(v):
        return np.array([np.nan if t is None else t for t in v], float)

    def when(v):
        return np.array(["NaT" if t is None else t.isoformat() for t in v], "datetime64[ms]")
    out, timed = {}, any(m.times for m in d.maps) or any(s.times != [None] for s in [*d.points, *d.transects])
    rows = _at_highest(d.points)
    if rows:
        f = {k: text([r[k] for r in rows]) for k in ("grid", "point_set", "name")}
        f |= {k: number([r[k] for r in rows]) for k in ("x", "y")}
        if timed:
            f["time_of_highest_hs_utc"] = when([r["time"] for r in rows])
        for q in _columns(d.points):
            u = _unit(q).replace("/", "_per_")
            f[f"{q}_{u}" if u else q] = number([r.get(q) for r in rows])
        out["points"] = ("Point", [shapely.Point(r["x"], r["y"]) for r in rows], f)
    if d.transects:
        top = [max(((s.var["hs"][k, i], s.times[k]) for i, k in enumerate(_highest(s)) if k is not None),
                   default=(np.nan, None), key=lambda v: v[0]) if "hs" in s.var else (np.nan, None) for s in d.transects]
        f = {"grid": text([s.grid for s in d.transects]), "name": text([s.location for s in d.transects]),
             "locations": np.array([len(s.x) for s in d.transects], np.int32), "highest_hs_m": number([h for h, _ in top])}
        if timed:
            f["time_of_highest_hs_utc"] = when([t for _, t in top])
        out["transects"] = ("LineString", [shapely.LineString(np.c_[s.x, s.y]) for s in d.transects], f)
    if d.zones:
        out["zones"] = ("MultiPolygon", [shapely.MultiPolygon([shapely.Polygon(r) for r in rings]) for _, _, rings in d.zones],
                        {"grid": text([g for g, _, _ in d.zones]), "name": text([n for _, n, _ in d.zones])})
    if d.obstacles:
        o = d.obstacles
        out["obstacles"] = ("LineString", [shapely.LineString(x["line"]) for x in o], {
            "grid": text([x["grid"] for x in o]), "name": text([x["name"] for x in o]),
            "estimated": np.array([x["estimated"] for x in o], bool), "note": text([x["note"] for x in o]),
            "transmission": number([x["trans"] for x in o]), "transmission_type": text([x["trans_type"] for x in o]),
            "reflection": number([x["refl"] for x in o])})
    if d.outlines:
        geo = [shapely.Polygon(np.c_[x, y]) if tri is None else _outline_polygon(x, y, tri)
               for _, _, _, x, y, tri in d.outlines]
        out["grid_outlines"] = ("MultiPolygon", [g if g.geom_type == "MultiPolygon" else shapely.MultiPolygon([g]) for g in geo],
                                {"grid": text([o[0] for o in d.outlines]), "parent": text([o[1] for o in d.outlines]),
                                 "run_status": text([o[2] for o in d.outlines])})
    info = d.meta | {"points": "each point has its values at the time of its own highest wave height"}
    out["run_info"] = (None, None, {"key": text(info), "value": text(info.values())})
    return out


def _write_gpkg(path: Path, d: Data) -> None:
    raw = _need("pyogrio.raw", "gpkg")
    shapely = _need("shapely", "gpkg")
    _placed(d)
    for i, (name, (kind, geo, f)) in enumerate(_layers(d).items()):
        raw.write(path, None if geo is None else shapely.to_wkb(np.array(geo, object)), list(f.values()), list(f),
                  layer=name, driver="GPKG", geometry_type=kind, crs=f"EPSG:{d.epsg}" if kind else None,
                  append=i > 0)


def _check_gpkg(path: Path, d: Data) -> dict:
    raw = _need("pyogrio.raw", "gpkg")
    shapely = _need("shapely", "gpkg")
    counts, want = {}, _layers(d)
    if {str(n) for n in _need("pyogrio", "gpkg").list_layers(path)[:, 0]} != set(want):
        raise ConvertError("the written file does not match the run: other layers")
    for name, (kind, geo, f) in want.items():
        meta, _, wkb, cols = raw.read(path, layer=name)
        got = dict(zip(meta["fields"], cols))
        if list(got) != list(f):
            raise ConvertError(f"the written file does not match the run: other fields in {name}")
        counts[name] = len(cols[0])
        if kind:
            if meta["crs"] != f"EPSG:{d.epsg}":
                raise ConvertError(f"the written file does not match the run: {name} has projection {meta['crs']}")
            _same(f"{name} coordinates", shapely.get_coordinates(shapely.from_wkb(wkb)),
                  shapely.get_coordinates(np.array(geo, object)), 1e-12)
        for k, v in f.items():
            if v.dtype == object:
                if list(got[k]) != list(v):
                    raise ConvertError(f"the written file does not match the run: {name}.{k}")
            elif v.dtype.kind == "M":
                _same(f"{name}.{k}", *(np.where(np.isnat(t), np.nan, t.astype("datetime64[s]").astype(float))
                                       for t in (got[k], v)), 0)
            else:
                _same(f"{name}.{k}", got[k], v, 1e-12)
        if name == "points" and "hs_m" in f:
            pts = shapely.from_wkb(wkb)
            stats = {"file": _stats(got["hs_m"], shapely.get_x(pts), shapely.get_y(pts)),
                     "run": _stats(f["hs_m"], f["x"], f["y"])}
    return (stats if "points" in want and "hs_m" in want["points"][2] else {"file": {}, "run": {}}) | {
        "layers": counts, "interpolated": False}


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
MAX_ROWS = 1_048_576                     # of an .xlsx sheet, header included
SUBJECTS = {"warnings": "warning", "guessed_inputs": "guessed input", "defaulted_inputs": "defaulted input",
            "extrapolated": "extrapolated", "assumptions": "assumption", "caveats": "caveat"}


def _sheets(d: Data) -> dict:
    """sheet -> rows (the first is the header); numbers as float, times as datetime, NaN as None."""
    illegal = _need("openpyxl", "xlsx").cell.cell.ILLEGAL_CHARACTERS_RE

    def cell(v):
        if isinstance(v, str):
            return illegal.sub("", v) or None
        if isinstance(v, (float, np.floating)):
            return float(v) if math.isfinite(v) else None
        return v

    def head(q):
        long, unit = CF_NAMES.get(q, (q.upper(), None))[0], _unit(q)
        long = "distance along the line" if q == "dist" else long
        return long[:1].upper() + long[1:] + (f" ({unit})" if unit else "")
    xy = ["Longitude (deg)", "Latitude (deg)"] if d.spherical else ["x (m)", "y (m)"]
    cols = _columns(d.points)
    out = {"Summary": [["Item", "Value"], *([k, v] for k, v in d.meta.items() if k not in SUBJECTS)]}
    for g in d.maps:
        X, Y = _every_time(g)
        s = _stats(g.var["hs"], X, Y)
        k = np.unravel_index(int(np.nanargmax(g.var["hs"])), g.var["hs"].shape)[0]
        out["Summary"] += [[f"map {g.name}: highest Hs (m)", s["hs_max"]], [f"map {g.name}: at {xy[0]}", s["hs_max_x"]],
                           [f"map {g.name}: at {xy[1]}", s["hs_max_y"]]]
        if g.times:
            out["Summary"].append([f"map {g.name}: time (UTC)", g.times[k]])
    out["Points"] = [["Grid", "Point set", "Name", *xy, "Time of highest Hs (UTC)", *map(head, cols)]] + [
        [r["grid"], r["point_set"], r["name"], r["x"], r["y"], r["time"], *(r.get(q) for q in cols)]
        for r in _at_highest(d.points)]
    for sheet, series, first in (("Time series", d.points, ["Grid", "Point set", "Name"]),
                                 ("Transects", d.transects, ["Grid", "Transect"])):
        if sheet == "Transects" and not series:
            continue
        n = 1 + sum(len(s.times) * len(s.x) for s in series)
        if n > MAX_ROWS:
            raise ConvertError(f"xlsx: the sheet {sheet} would need {n:,} rows and an Excel sheet holds {MAX_ROWS:,}; "
                               "the full series are in the run's results.csv or results.parquet")
        cols = _columns(series)
        out[sheet] = [[*first, "Time (UTC)", *xy, *map(head, cols)]] + [
            [s.grid, s.location, *([s.names[i]] if series is d.points else []), t, s.x[i], s.y[i],
             *(s.var[q][k, i] if q in s.var else None for q in cols)]
            for s in series for k, t in enumerate(s.times) for i in range(len(s.x))]
    out["Warnings and assumptions"] = [["Subject", "Text"], *(
        [SUBJECTS[k], t] for k, v in d.lists.items() for t in (v or ["none recorded"]))]
    return {k: [[cell(v) for v in r] for r in rows] for k, rows in out.items()}


def _write_xlsx(path: Path, d: Data) -> None:
    xl = _need("openpyxl", "xlsx")
    bold, wrap = xl.styles.Font(bold=True), xl.styles.Alignment(wrap_text=True, vertical="top")
    wb = xl.Workbook(write_only=True)
    for name, rows in _sheets(d).items():
        ws = wb.create_sheet(name)
        ws.freeze_panes = "A2"
        text = name in ("Summary", "Warnings and assumptions")
        for i in range(len(rows[0])):
            ws.column_dimensions[xl.utils.get_column_letter(i + 1)].width = (30 if i == 0 else 110) if text else 20
        for n, row in enumerate(rows):
            cells = []
            for v in row:
                c = xl.cell.WriteOnlyCell(ws, value=v)
                if isinstance(v, str):
                    c.data_type = "s"                    # a name such as =1+1 is text, not a formula
                    if text or n == 0:
                        c.alignment = wrap
                elif isinstance(v, datetime):
                    c.number_format = "yyyy-mm-dd hh:mm"
                if n == 0:
                    c.font = bold
                cells.append(c)
            ws.append(cells)
    wb.save(path)


def _check_xlsx(path: Path, d: Data) -> dict:
    want = _sheets(d)
    wb = _need("openpyxl", "xlsx").load_workbook(path, read_only=True)
    try:
        if wb.sheetnames != list(want):
            raise ConvertError("the written file does not match the run: other sheets")
        for name, rows in want.items():
            wide = len(rows[0])                          # empty cells at the end of a row are not stored
            got = [[*r, *[None] * (wide - len(r))] for r in wb[name].iter_rows(values_only=True)]
            if len(got) != len(rows) or any(len(r) != wide for r in got):
                raise ConvertError(f"the written file does not match the run: {name} has {len(got)} rows, not {len(rows)}")
            for i, (a, b) in enumerate(zip(got, rows), 1):
                if not all(u == v or (isinstance(v, float) and isinstance(u, (int, float)) and math.isclose(u, v, rel_tol=1e-14))
                           for u, v in zip(a, b)):
                    raise ConvertError(f"the written file does not match the run: sheet {name}, row {i}")
            if name == "Points":
                points = got[1:]
    finally:
        wb.close()
    at, hs = _at_highest(d.points), next((i for i, c in enumerate(want["Points"][0]) if c.startswith("Significant wave")), None)
    stats = {"file": {}, "run": {}}
    if at and hs is not None:
        stats = {"file": _stats(*([np.nan if r[i] is None else r[i] for r in points] for i in (hs, 3, 4))),
                 "run": _stats(*([r[k] for r in at] for k in ("hs", "x", "y")))}
    return stats | {"rows": {k: len(v) - 1 for k, v in want.items()}, "interpolated": False}


# ---------------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------------
# format -> suffix, one file per grid (else one per run), writer, check
FORMATS = {
    "netcdf": (".nc", True, _write_netcdf, _check_netcdf),
    "geotiff": (".tif", True, _write_geotiff, _check_geotiff),
    "gpkg": (".gpkg", False, _write_gpkg, _check_gpkg),
    "xlsx": (".xlsx", False, _write_xlsx, _check_xlsx),
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _file_name(name: str, suffix: str) -> str:
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ") or "run") + suffix


def _file_entry(tmp, name, fmt, grid, source, settings, check):
    return {"file": name, "format": fmt, "grid": grid, "bytes": tmp.stat().st_size,
            "sha256": _sha256(tmp), "created_utc": _now(), "source_outcome_sha256": source,
            "settings": settings, "check": {"ok": True, **check}}


def convert(rundir, formats, epsg: int | None = None, outdir=None, overwrite: bool = False,
            allow_fail: bool = False, *, spectra_all_times=False, spectra_csv_only=False) -> dict:
    """Write the formats; returns the manifest (``failed`` names the formats that were not)."""
    rundir = Path(rundir)
    formats = list(dict.fromkeys(formats))
    unknown = [f for f in formats if f not in FORMATS and f != "spectra"]
    if unknown or not formats:
        raise ConvertError(f"unknown format {', '.join(unknown) or '(none)'}: use {', '.join(FORMATS)}, spectra")
    out = Path(outdir) if outdir else rundir / "converted"
    if (out / "outcome.json").exists() or any(out.glob("*.swn")):
        raise ConvertError(f"{out} is a run folder: choose another output folder, so no run file is replaced")
    d = read(rundir, epsg, allow_fail)
    jobs = []                                       # (format, file name, grid or None)
    for f in formats:
        if f == "spectra":
            continue
        suffix, per_grid = FORMATS[f][:2]
        jobs += [(f, _file_name(g.name, suffix), g) for g in d.maps] if per_grid else [(f, _file_name(d.run, suffix), None)]
    failed, spectral_jobs = [], []
    if "spectra" in formats:
        from . import spectral_export
        sub = out / "spectra_1d"
        if sub.resolve() != out.resolve() / sub.name or (sub / "outcome.json").exists():
            raise ConvertError("unsafe spectra_1d output folder")
        try:
            spectral_jobs = spectral_export.plan(d, spectra_csv_only)
        except Exception as e:  # a malformed spectrum must not block other formats
            failed.append({"format": "spectra", "error": str(e)})
        for name, _, _ in spectral_jobs:
            if (out / name).is_symlink() or (out / name).is_dir():
                raise ConvertError(f"cannot replace {out / name}")
    targets = [n for _, n, _ in jobs] + [n for n, _, _ in spectral_jobs]
    names = [n.casefold() for n in targets]
    if len(set(names)) != len(names):
        raise ConvertError("two grids of this run would get the same file name")
    there = [n for n in targets if (out / n).exists()]
    if there and not overwrite:
        raise ConvertError(f"{out} already holds {', '.join(there)}: use --overwrite to replace")
    out.mkdir(parents=True, exist_ok=True)
    settings = {"epsg": d.epsg, "epsg_given": epsg is not None, "allow_fail": allow_fail}
    source = _sha256(rundir / "outcome.json")
    files = []
    for f in formats:
        if f == "spectra":
            if not spectral_jobs:
                continue
            try:
                files.extend(spectral_export.export(d, out, source, settings, spectral_jobs,
                                                    spectra_all_times, spectra_csv_only))
            except Exception as e:  # keep independent formats available
                failed.append({"format": f, "error": str(e)})
        elif FORMATS[f][1] and not d.maps:
            failed.append({"format": f, "error": "the run has no usable map output" + (
                f" ({'; '.join(d.skipped)})" if d.skipped else " (request key map: true)")})
    for f, name, g in jobs:
        write, check = FORMATS[f][2:]
        tmp = out / f".{os.getpid()}.tmp.{name}"
        try:
            args = (d,) if g is None else (d, g)
            write(tmp, *args)
            res = check(tmp, *args)
            entry = _file_entry(tmp, name, f, g.name if g else None, source, settings, res)
            os.replace(tmp, out / name)
            files.append(entry)
        except Exception as e:  # noqa: BLE001 - one format must not stop the others
            failed.append({"format": f, "file": name,
                           "error": str(e) if isinstance(e, ConvertError) else f"{type(e).__name__}: {e}"})
        finally:
            tmp.unlink(missing_ok=True)
    # one line per reason: a missing library fails every grid of a format in the same way
    failed = list({(x["format"], x["error"]): x for x in reversed(failed)}.values())[::-1]
    earlier, other = _earlier(out, {x["file"] for x in files}, source)
    if other:
        d.notices.append(f"{out.name} also holds {', '.join(other)}, made from another run or an earlier version of "
                         f"this one: no longer listed in {MANIFEST}")
    man = {"format": FORMAT, "run": d.run, "run_status": d.status, "created_utc": _now(),
           "swan_agent_version": __version__, "metadata": d.meta,
           "files": sorted([*files, *earlier], key=lambda x: x["file"]),
           "failed": failed, "notices": [*d.notices, *d.skipped]}
    tmp = out / f".{os.getpid()}.tmp.{MANIFEST}"
    tmp.write_text(json.dumps(man, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out / MANIFEST)
    return man | {"written": files, "folder": out}


def _earlier(out: Path, new: set, source: str) -> tuple[list[dict], list[str]]:
    """Entries of the manifest already there whose file is still the one it lists: those made from
    the same ``outcome.json``, and the names of the others."""
    try:
        old = json.loads((out / MANIFEST).read_text(encoding="utf-8"))["files"]
        old = [e for e in old if e["file"] not in new and (out / e["file"]).is_file()
               and _sha256(out / e["file"]) == e["sha256"]]
        return ([e for e in old if e["source_outcome_sha256"] == source],
                [e["file"] for e in old if e["source_outcome_sha256"] != source])
    except (OSError, ValueError, KeyError, TypeError):
        return [], []


def command(a) -> int:
    """``swanagent convert`` (arguments from ``cli``)."""
    import sys
    try:
        res = convert(a.rundir, [f.strip().lower() for f in a.to.split(",") if f.strip()], a.epsg, a.out,
                      a.overwrite, a.allow_fail, spectra_all_times=a.spectra_all_times,
                      spectra_csv_only=a.spectra_csv_only)
    except (ConvertError, FileNotFoundError) as e:
        print(f"convert: {e}", file=sys.stderr)
        return 1
    print(f"run {res['run']}: {res['run_status']}; {res['metadata']['projection']}")
    for f in res["written"]:
        c = f["check"]["file"]
        hs = (f"Hs {c['hs_min']:.3g} to {c['hs_max']:.3g} m, highest at {c['hs_max_x']:.10g}, {c['hs_max_y']:.10g}"
              if "hs_max" in c else "no Hs")
        nd = f["check"].get("node_difference")
        how = f"interpolated, at the run's nodes {nd['mean_abs']:.2g} m off on average, {nd['max_abs']:.2g} m at most; " if nd else ""
        print(f"wrote {res['folder'] / f['file']} ({hs}; {how}checked against the run)")
    for n in res["notices"]:
        print(f"note: {n}", file=sys.stderr)
    for f in res["failed"]:
        print(f"NOT written: {f['format']}: {f['error']}", file=sys.stderr)
    return 1 if res["failed"] else 0
