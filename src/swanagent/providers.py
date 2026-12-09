"""Data sources for a site run: bathymetry, wind and offshore boundary waves.

Each provider writes what SWAN needs into the run's input folder and returns the
spec fragment that reads it. Step 1 ships synthetic and file-based providers;
real-site providers (GEBCO, ERA5, WAVEWATCH III) are declared here with the same
interface and fail with a clear message until step 2 fills them in.

Conventions
  depth          positive below the still-water datum, negative on land (SWAN BOTTOM)
  directions     nautical, waves/wind *coming from*, clockwise from north (SET NAUTICAL)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
from pathlib import Path

import numpy as np


@dataclass
class Grid:
    """Regular grid in the run's coordinate system (metres or degrees)."""
    x0: float
    y0: float
    lx: float
    ly: float
    mx: int          # cells in x
    my: int          # cells in y
    angle: float = 0.0
    is_curvilinear: bool = field(default=False, init=False, repr=False)

    @property
    def dx(self) -> float:
        return self.lx / self.mx

    @property
    def dy(self) -> float:
        return self.ly / self.my

    def axes(self):
        return (self.x0 + self.dx * np.arange(self.mx + 1),
                self.y0 + self.dy * np.arange(self.my + 1))

    def coords_2d(self) -> tuple[np.ndarray, np.ndarray]:
        """2D vertex coordinates (X, Y) of shape (my+1, mx+1), rows south->north."""
        u = self.dx * np.arange(self.mx + 1)
        v = self.dy * np.arange(self.my + 1)
        U, V = np.meshgrid(u, v)
        if not self.angle:
            return self.x0 + U, self.y0 + V
        a = math.radians(self.angle)
        ca, sa = math.cos(a), math.sin(a)
        return self.x0 + U * ca - V * sa, self.y0 + U * sa + V * ca

    def corners(self) -> tuple[tuple[float, float], ...]:
        """Counter-clockwise 4 corner vertices: SW, SE, NE, NW."""
        a = math.radians(self.angle)
        ca, sa = math.cos(a), math.sin(a)
        return tuple(
            (self.x0 + u * ca - v * sa, self.y0 + u * sa + v * ca)
            for u, v in ((0.0, 0.0), (self.lx, 0.0), (self.lx, self.ly), (0.0, self.ly))
        )

    def bbox(self) -> tuple[float, float, float, float]:
        """Axis-aligned (xmin, ymin, xmax, ymax) bounding box."""
        cs = self.corners()
        xs = [c[0] for c in cs]
        ys = [c[1] for c in cs]
        return min(xs), min(ys), max(xs), max(ys)

    def center(self) -> tuple[float, float]:
        a = math.radians(self.angle)
        hx, hy = self.lx / 2.0, self.ly / 2.0
        return (self.x0 + hx * math.cos(a) - hy * math.sin(a),
                self.y0 + hx * math.sin(a) + hy * math.cos(a))

    def to_local(self, x, y):
        """Transform world (x, y) into local (u, v) along the grid's rotated axes."""
        a = math.radians(self.angle)
        ca, sa = math.cos(a), math.sin(a)
        is_scalar = np.ndim(x) == 0 and np.ndim(y) == 0
        dx = float(x) - self.x0 if is_scalar else np.asarray(x, float) - self.x0
        dy = float(y) - self.y0 if is_scalar else np.asarray(y, float) - self.y0
        return dx * ca + dy * sa, -dx * sa + dy * ca

    def side_polyline(self, side: str) -> list[tuple[float, float]]:
        """Counter-clockwise polyline along a grid side ('S', 'E', 'N', 'W')."""
        c = self.corners()   # SW, SE, NE, NW
        edges = {"S": [c[0], c[1]], "E": [c[1], c[2]], "N": [c[2], c[3]], "W": [c[3], c[0]]}
        return edges[side.upper()]

    def min_cell_size(self) -> tuple[float, float]:
        return self.dx, self.dy


@dataclass
class CurvilinearGrid:
    """Curvilinear structured grid in the run's coordinate system (mx x my cells).

    ``X`` and ``Y`` have shape (my + 1, mx + 1) indexed ``[j, i]`` from SW (0, 0)
    to NE (my, mx).
    """
    X: np.ndarray
    Y: np.ndarray
    file: str | None = None
    fac: float = 1.0
    idla: int = 3
    nhedf: int = 0
    nhedvec: int = 0
    exception: tuple[float, float] | float | None = None
    is_curvilinear: bool = field(default=True, init=False, repr=False)

    def __post_init__(self):
        self.X = np.asarray(self.X, float)
        self.Y = np.asarray(self.Y, float)
        if self.X.ndim != 2 or self.X.shape != self.Y.shape or self.X.shape[0] < 2 or self.X.shape[1] < 2:
            raise ValueError(f"curvilinear coordinates must be 2D arrays of matching shape (>=2x2), "
                             f"got {self.X.shape} and {self.Y.shape}")
        if self.exception is not None:
            if isinstance(self.exception, (list, tuple)):
                ex, ey = float(self.exception[0]), float(self.exception[1])
                mask = ((np.abs(self.X - ex) < 1e-6 * max(1.0, abs(ex)))
                        & (np.abs(self.Y - ey) < 1e-6 * max(1.0, abs(ey))))
            else:
                ev = float(self.exception)
                mask = ((np.abs(self.X - ev) < 1e-6 * max(1.0, abs(ev)))
                        | (np.abs(self.Y - ev) < 1e-6 * max(1.0, abs(ev))))
            if np.any(mask):
                self.X = np.where(mask, np.nan, self.X)
                self.Y = np.where(mask, np.nan, self.Y)

    @property
    def mx(self) -> int:
        return self.X.shape[1] - 1

    @property
    def my(self) -> int:
        return self.X.shape[0] - 1

    @property
    def x0(self) -> float:
        return float(np.nanmin(self.X))

    @property
    def y0(self) -> float:
        return float(np.nanmin(self.Y))

    @property
    def lx(self) -> float:
        return float(np.nanmax(self.X) - np.nanmin(self.X))

    @property
    def ly(self) -> float:
        return float(np.nanmax(self.Y) - np.nanmin(self.Y))

    @property
    def angle(self) -> float:
        return 0.0

    @property
    def dx(self) -> float:
        dx_i = np.hypot(np.diff(self.X, axis=1), np.diff(self.Y, axis=1))
        return float(np.nanmedian(dx_i))

    @property
    def dy(self) -> float:
        dy_j = np.hypot(np.diff(self.X, axis=0), np.diff(self.Y, axis=0))
        return float(np.nanmedian(dy_j))

    def min_cell_size(self) -> tuple[float, float]:
        dx_i = np.hypot(np.diff(self.X, axis=1), np.diff(self.Y, axis=1))
        dy_j = np.hypot(np.diff(self.X, axis=0), np.diff(self.Y, axis=0))
        return float(np.nanmin(dx_i)), float(np.nanmin(dy_j))

    def coords_2d(self) -> tuple[np.ndarray, np.ndarray]:
        return self.X, self.Y

    def corners(self) -> tuple[tuple[float, float], ...]:
        """SW (0,0), SE (0,mx), NE (my,mx), NW (my,0) vertices."""
        return (
            (float(self.X[0, 0]), float(self.Y[0, 0])),
            (float(self.X[0, -1]), float(self.Y[0, -1])),
            (float(self.X[-1, -1]), float(self.Y[-1, -1])),
            (float(self.X[-1, 0]), float(self.Y[-1, 0])),
        )

    def bbox(self) -> tuple[float, float, float, float]:
        return (float(np.nanmin(self.X)), float(np.nanmin(self.Y)),
                float(np.nanmax(self.X)), float(np.nanmax(self.Y)))

    def center(self) -> tuple[float, float]:
        return float(np.nanmean(self.X)), float(np.nanmean(self.Y))

    def boundary_points(self) -> list[tuple[float, float]]:
        """Ordered counter-clockwise perimeter vertices (without closing repeat)."""
        pts: list[tuple[float, float]] = []
        for i in range(self.mx + 1):
            pts.append((float(self.X[0, i]), float(self.Y[0, i])))
        for j in range(1, self.my + 1):
            pts.append((float(self.X[j, -1]), float(self.Y[j, -1])))
        for i in range(self.mx - 1, -1, -1):
            pts.append((float(self.X[-1, i]), float(self.Y[-1, i])))
        for j in range(self.my - 1, 0, -1):
            pts.append((float(self.X[j, 0]), float(self.Y[j, 0])))
        return [(x, y) for x, y in pts if math.isfinite(x) and math.isfinite(y)]

    def side_polyline(self, side: str, n_seg: int | None = None) -> list[tuple[float, float]]:
        """Counter-clockwise polyline along one outer boundary side ('S', 'E', 'N', 'W')."""
        s = side.upper()
        if s == "S":
            xs, ys = self.X[0, :], self.Y[0, :]
        elif s == "E":
            xs, ys = self.X[:, -1], self.Y[:, -1]
        elif s == "N":
            xs, ys = self.X[-1, ::-1], self.Y[-1, ::-1]
        elif s == "W":
            xs, ys = self.X[::-1, 0], self.Y[::-1, 0]
        else:
            raise ValueError(f"curvilinear boundary supports S/E/N/W, not {side!r}")
        pts = [(float(x), float(y)) for x, y in zip(xs, ys) if math.isfinite(x) and math.isfinite(y)]
        if n_seg is not None and len(pts) > n_seg + 1 and n_seg >= 1:
            idx = np.unique(np.round(np.linspace(0, len(pts) - 1, n_seg + 1)).astype(int))
            pts = [pts[int(k)] for k in idx]
        return pts

    def rectangular_bounds(self, tol: float = 1e-6) -> tuple[float, float, float, float, float] | None:
        """Return ``(x0, y0, angle_deg, lx, ly)`` if the perimeter forms an exact
        (possibly rotated) rectangle with CCW axes; otherwise ``None``."""
        if not (np.all(np.isfinite(self.X)) and np.all(np.isfinite(self.Y))):
            return None
        p00 = np.array([self.X[0, 0], self.Y[0, 0]], float)
        p10 = np.array([self.X[0, -1], self.Y[0, -1]], float)
        p01 = np.array([self.X[-1, 0], self.Y[-1, 0]], float)
        vx, vy = p10 - p00, p01 - p00
        lx = float(np.hypot(vx[0], vx[1]))
        ly = float(np.hypot(vy[0], vy[1]))
        if lx <= 0 or ly <= 0:
            return None
        ex, ey = vx / lx, vy / ly
        if abs(float(np.dot(ex, ey))) > 1e-4 or float(ex[0] * ey[1] - ex[1] * ey[0]) <= 0:
            return None
        ang = math.degrees(math.atan2(ex[1], ex[0]))
        eps = tol * max(lx, ly)
        for xs, ys, u_target, v_target in (
            (self.X[0, :], self.Y[0, :], None, 0.0),
            (self.X[-1, :], self.Y[-1, :], None, ly),
            (self.X[:, 0], self.Y[:, 0], 0.0, None),
            (self.X[:, -1], self.Y[:, -1], lx, None),
        ):
            dx, dy = xs - p00[0], ys - p00[1]
            u = dx * ex[0] + dy * ex[1]
            v = dx * ey[0] + dy * ey[1]
            if u_target is not None and np.max(np.abs(u - u_target)) > eps:
                return None
            if v_target is not None and np.max(np.abs(v - v_target)) > eps:
                return None
            if float(np.min(u)) < -eps or float(np.max(u)) > lx + eps:
                return None
            if float(np.min(v)) < -eps or float(np.max(v)) > ly + eps:
                return None
        return (round(float(p00[0]), 9), round(float(p00[1]), 9),
                round(float(ang), 9), round(float(lx), 9), round(float(ly), 9))

    def write_coords(self, folder: Path, stem: str) -> dict:
        """Write curvilinear coordinates (idla 3, free format) into ``folder`` and return ``grid.read``."""
        if self.file is not None:
            src = Path(self.file)
            if src.exists() and len(src.name) <= 36:
                dst = Path(folder) / src.name
                if src.resolve() != dst.resolve():
                    dst.write_bytes(src.read_bytes())
                rd = {"fac": self.fac, "file": src.name, "idla": self.idla,
                      "nhedf": self.nhedf, "format": "free"}
                if self.nhedvec:
                    rd["nhedvec"] = self.nhedvec
                return rd
        fname = f"{stem}.grd"
        exc = (self.exception[0] if isinstance(self.exception, (list, tuple))
               else (self.exception if self.exception is not None else -999.0))
        ey = self.exception[1] if isinstance(self.exception, (list, tuple)) else exc
        X = np.where(np.isfinite(self.X), self.X, exc)
        Y = np.where(np.isfinite(self.Y), self.Y, ey)
        with open(Path(folder) / fname, "w") as f:
            for row in X:
                f.write(" ".join(f"{v:.6f}" for v in row) + "\n")
            for row in Y:
                f.write(" ".join(f"{v:.6f}" for v in row) + "\n")
        return {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "format": "free"}


def read_curvilinear_coords(
    path: str | Path,
    cells: tuple[int, int],
    fac: float = 1.0,
    idla: int = 1,
    nhedf: int = 0,
    nhedvec: int = 0,
    exception: float | tuple[float, float] | list[float] | None = None,
) -> CurvilinearGrid:
    """Read SWAN curvilinear coordinates file (all X then all Y values)."""
    mx, my = int(cells[0]), int(cells[1])
    if mx < 1 or my < 1:
        raise ValueError(f"curvilinear cells must be >= 1 in both directions, got {(mx, my)}")
    npts = (mx + 1) * (my + 1)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"curvilinear grid file not found: {p}")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    idx = int(nhedf)

    def _read_comp() -> np.ndarray:
        nonlocal idx
        idx += int(nhedvec)
        vals: list[float] = []
        while idx < len(lines) and len(vals) < npts:
            toks = lines[idx].replace(",", " ").split()
            idx += 1
            for tok in toks:
                if tok == "/":
                    break
                vals.append(float(tok.replace("D", "E").replace("d", "e")))
                if len(vals) == npts:
                    break
        if len(vals) < npts:
            raise ValueError(f"{p}: expected {npts} coordinates per component (cells=({mx}, {my})), got {len(vals)}")
        arr = np.array(vals[:npts], float) * float(fac)
        if idla in (1, 2):
            return arr.reshape(my + 1, mx + 1)[::-1, :]
        if idla in (3, 4):
            return arr.reshape(my + 1, mx + 1)
        if idla in (5, 6):
            return arr.reshape(mx + 1, my + 1).T
        raise ValueError(f"unsupported idla={idla}; expected 1..6")

    X = _read_comp()
    Y = _read_comp()
    return CurvilinearGrid(X=X, Y=Y, file=str(p), fac=float(fac), idla=int(idla),
                           nhedf=int(nhedf), nhedvec=int(nhedvec), exception=exception)


# ---------------------------------------------------------------- bathymetry
class Bathymetry:
    def write(self, grid: Grid, folder: Path, stem: str) -> dict:
        """Write a bottom file, return a swangen ``inputs`` item."""
        raise NotImplementedError

    def depth_at(self, x, y):  # for boundary-side selection and sanity checks
        raise NotImplementedError


class _GriddedBathy(Bathymetry):
    def field(self, grid: Grid) -> np.ndarray:            # shape (my+1, mx+1), rows south->north
        X, Y = grid.coords_2d()
        return self.depth_at(X, Y)

    def write(self, grid, folder, stem):
        d = self.field(grid)
        d = np.where(np.isfinite(d), d, -99.0)
        fname = f"{stem}.bot"
        with open(Path(folder) / fname, "w") as f:
            for row in d:                                    # idla 3: start lower-left, row by row
                f.write(" ".join(f"{v:.3f}" for v in row) + "\n")
        if getattr(grid, "is_curvilinear", False):
            g_spec: dict = {"type": "curvilinear", "cells": [grid.mx, grid.my]}
            if np.any(~np.isfinite(grid.coords_2d()[0])):
                g_spec["exception"] = -99.0
        else:
            g_spec = {"origin": [grid.x0, grid.y0], "angle": grid.angle,
                      "cells": [grid.mx, grid.my], "spacing": [grid.dx, grid.dy]}
        return {"quantity": "bottom", "grid": g_spec,
                "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "format": "free"}}


@dataclass
class ConstantDepth(_GriddedBathy):
    depth: float

    def depth_at(self, x, y):
        return np.full(np.shape(x), float(self.depth))


@dataclass
class LinearSlope(_GriddedBathy):
    """Depth changes linearly from ``start`` (at the origin side) to ``end`` along ``axis``."""
    start: float
    end: float
    axis: str = "x"
    x0: float = 0.0
    length: float = 1.0

    def depth_at(self, x, y):
        s = np.asarray(x if self.axis == "x" else y, float)
        return self.start + (self.end - self.start) * (s - self.x0) / self.length


@dataclass
class BottomFile(Bathymetry):
    """An existing SWAN bottom file on its own regular grid (passed through as is)."""
    file: str
    origin: tuple
    cells: tuple
    spacing: tuple
    idla: int = 1
    nhedf: int = 0
    exception: float | None = None
    fac: float = 1.0

    def write(self, grid, folder, stem):
        src = Path(self.file)
        dst = Path(folder) / src.name
        if src.resolve() != dst.resolve():
            dst.write_bytes(src.read_bytes())
        g = {"origin": list(self.origin), "angle": 0, "cells": list(self.cells), "spacing": list(self.spacing)}
        if self.exception is not None:
            g["exception"] = self.exception
        return {"quantity": "bottom", "grid": g,
                "read": {"fac": self.fac, "file": src.name, "idla": self.idla, "nhedf": self.nhedf, "format": "free"}}

    def depth_at(self, x, y):
        vals = np.loadtxt(self.file, skiprows=self.nhedf).ravel() * self.fac
        mx, my = self.cells
        a = vals.reshape(my + 1, mx + 1)
        if self.idla == 1:                                  # upper-left first
            a = a[::-1]
        dx, dy = self.spacing
        i = np.clip(np.rint((np.asarray(y) - self.origin[1]) / dy).astype(int), 0, my)
        j = np.clip(np.rint((np.asarray(x) - self.origin[0]) / dx).astype(int), 0, mx)
        return a[i, j]


class GEBCO(Bathymetry):
    """Placeholder for step 2: cut a GEBCO grid (netCDF) to the domain, convert
    elevation to depth (depth = -elevation), and write it like _GriddedBathy."""
    def __init__(self, path: str | None = None):
        self.path = path

    def write(self, grid, folder, stem):
        raise NotImplementedError("GEBCO bathymetry is planned for step 2 (needs a site and the GEBCO netCDF)")

    def depth_at(self, x, y):
        raise NotImplementedError("GEBCO bathymetry is planned for step 2")


# ---------------------------------------------------------------- wind
class Wind:
    def spec(self, folder: Path, stem: str) -> dict:
        """Return {'wind': {...}} or {'inputs': [...]} fragment."""
        raise NotImplementedError


@dataclass
class ConstantWind(Wind):
    speed: float          # m/s at 10 m
    dir: float            # nautical, coming from

    def spec(self, folder, stem):
        return {"wind": {"speed": self.speed, "dir": self.dir}}


class ERA5Wind(Wind):
    """Placeholder kept for old requests: use ``wind: {era5: file.nc}`` (ERA5WindFile)."""
    def spec(self, folder, stem):
        raise NotImplementedError("give the ERA5 netCDF file: wind: {era5: path.nc}")


# ---------------------------------------------------------------- time series helpers
def parse_time(t) -> datetime:
    """ISO text ('2024-03-08T06:00', '2024-03-08 06:00'), SWAN text ('20240308.060000'),
    a datetime/date (YAML reads bare ISO timestamps as datetime) or numpy datetime64."""
    if isinstance(t, datetime):
        return t.replace(tzinfo=None)
    if isinstance(t, date):
        return datetime(t.year, t.month, t.day)
    if isinstance(t, np.datetime64):
        return datetime(1970, 1, 1) + timedelta(seconds=float((t - np.datetime64(0, "s")) / np.timedelta64(1, "s")))
    s = str(t).strip()
    if len(s) == 15 and s[8] == ".":
        return datetime.strptime(s, "%Y%m%d.%H%M%S")
    try:
        return datetime.fromisoformat(s.replace("Z", "")).replace(tzinfo=None)
    except ValueError:
        raise ValueError(f"cannot read time {t!r}; use ISO like 2024-03-08T06:00") from None


def swan_time(t) -> str:
    return parse_time(t).strftime("%Y%m%d.%H%M%S")


_UNITS = {"s": 1, "sec": 1, "second": 1, "min": 60, "minute": 60, "m": 60, "h": 3600, "hr": 3600,
          "hour": 3600, "d": 86400, "day": 86400}


def parse_duration(v, default_unit: str = "min") -> float:
    """'20 min', '1 hr', '3h', '30s', '1 day' or a bare number in ``default_unit``; returns seconds."""
    if isinstance(v, (int, float)):
        return float(v) * _UNITS[default_unit]
    s = str(v).strip().lower()
    num = s.rstrip("abcdefghijklmnopqrstuvwxyz ")
    unit = s[len(num):].strip() or default_unit
    if unit not in _UNITS and unit.endswith("s") and unit[:-1] in _UNITS:     # plurals: mins, hours
        unit = unit[:-1]
    unit = {"hrs": "hr", "secs": "sec"}.get(unit, unit)
    if unit not in _UNITS or not num:
        raise ValueError(f"cannot read duration {v!r}; use e.g. '20 min' or '1 hr'")
    return float(num) * _UNITS[unit]


def swan_step(seconds: float) -> tuple[float, str]:
    """(value, unit) for a SWAN time step: HR, MIN or SEC, whichever is a whole number."""
    for unit, f in (("HR", 3600), ("MIN", 60)):
        if seconds % f == 0:
            return seconds / f, unit
    return seconds, "SEC"


def _read_series(series, cols: tuple[str, ...]) -> list[dict]:
    """A series given inline (list of dicts) or as a CSV file with a header row."""
    if isinstance(series, (str, Path)):
        import csv
        with open(series, newline="") as f:
            rows = [{k.strip().lower(): v for k, v in r.items()} for r in csv.DictReader(f)]
    else:
        rows = [dict(r) for r in series]
    if len(rows) < 2:
        raise ValueError("a time series needs at least two entries")
    out = []
    for r in rows:
        miss = [c for c in ("time",) + cols if c not in r]
        if miss:
            raise ValueError(f"time series entry {r} lacks {miss}")
        out.append({"time": parse_time(r["time"]), **{c: float(r[c]) for c in cols}})
    out.sort(key=lambda r: r["time"])
    return out


def _resample(rows, step_s: float, cols):
    """Linear interpolation onto a regular time axis (SWAN NONSTAT input needs equal steps).
    Directions are interpolated as unit vectors."""
    t0, t1 = rows[0]["time"], rows[-1]["time"]
    ts = np.array([(r["time"] - t0).total_seconds() for r in rows])
    n = int(np.floor((t1 - t0).total_seconds() / step_s + 1e-9)) + 1
    tg = np.arange(n) * step_s
    res = {"time": [t0 + timedelta(seconds=float(x)) for x in tg]}
    for c in cols:
        v = np.array([r[c] for r in rows])
        if c == "dir":
            a = np.radians(v)
            res[c] = np.degrees(np.arctan2(np.interp(tg, ts, np.sin(a)), np.interp(tg, ts, np.cos(a)))) % 360
        else:
            res[c] = np.interp(tg, ts, v)
    return res


def circular_mean(deg, weights=None) -> float:
    a = np.radians(np.asarray(deg, float))
    w = np.ones_like(a) if weights is None else np.asarray(weights, float)
    return float(np.degrees(np.arctan2(np.sum(w * np.sin(a)), np.sum(w * np.cos(a)))) % 360)


@dataclass
class UniformWindSeries(Wind):
    """Wind that changes in time but not in space (a station or model series at one point).

    Written as a 1x1-cell INPGRID WIND covering the computational grid with NONSTAT times;
    the series is interpolated to a regular step (the smallest step in the input)."""
    series: list                 # [{time, speed, dir}] (nautical, coming from) or a CSV path
    grid: Grid
    start: str | None = None
    end: str | None = None

    def spec(self, folder, stem):
        rows = _read_series(self.series, ("speed", "dir"))
        steps = np.diff([r["time"].timestamp() for r in rows])
        if np.any(steps <= 0):
            raise ValueError("wind series has repeated times")
        step = float(np.min(steps))
        rs = _resample(rows, step, ("speed", "dir"))
        if self.start is not None and parse_time(self.start) < rs["time"][0] or \
                self.end is not None and parse_time(self.end) > rs["time"][-1]:
            raise ValueError(f"wind series {rs['time'][0]} .. {rs['time'][-1]} does not cover the run "
                             f"{self.start} .. {self.end}")
        # nautical "coming from" -> u, v (blowing towards)
        a = np.radians(rs["dir"])
        u, v = -rs["speed"] * np.sin(a), -rs["speed"] * np.cos(a)
        fname = f"{stem}.wnd"
        with open(Path(folder) / fname, "w") as f:
            for k, t in enumerate(rs["time"]):
                f.write(f"{swan_time(t)}\n")
                for comp in (u[k], v[k]):
                    for _ in range(2):
                        f.write(f"{comp:.3f} {comp:.3f}\n")
        # one input cell over the bounding box of the (possibly rotated/curvilinear) grid, 5% margin
        ox, oy, sx, sy = _cover_box(self.grid, 0.05)
        val, unit = swan_step(step)
        return {"inputs_extra": [{
            "quantity": "wind",
            "grid": {"origin": [round(ox, 6), round(oy, 6)], "angle": 0, "cells": [1, 1],
                     "spacing": [round(sx, 6), round(sy, 6)]},
            "nonstat": {"start": swan_time(rs["time"][0]), "step": float(val), "unit": unit, "end": swan_time(rs["time"][-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "nhedvec": 0, "format": "free"}}]}


# ---------------------------------------------------------------- water level
def _cover_box(g: Grid, pad: float = 0.05):
    """(origin x, origin y, size x, size y) of an unrotated box around a (possibly rotated
    or curvilinear) grid, with a margin of ``pad`` times its size."""
    x0, y0, x1, y1 = g.bbox()
    px_, py_ = pad * (x1 - x0), pad * (y1 - y0)
    return x0 - px_, y0 - py_, (x1 - x0) + 2 * px_, (y1 - y0) + 2 * py_


class WaterLevel:
    """Still-water level above the bathymetry datum (positive up, metres).
    ``spec`` returns {'inputs_extra': [...]} (INPGRID/READINP WLEVEL ... NONSTAT)."""
    def spec(self, folder: Path, stem: str) -> dict:
        raise NotImplementedError

    def range(self) -> tuple[float, float]:
        raise NotImplementedError


@dataclass
class UniformLevelSeries(WaterLevel):
    """Water level that changes in time but not in space (a tide gauge or a tide prediction
    at one point): a 1x1-cell INPGRID WLEVEL over the grid with NONSTAT times, linearly
    interpolated to the smallest step of the series."""
    series: list                 # [{time, level}] or a CSV path with columns time, level
    grid: Grid
    start: str | None = None
    end: str | None = None

    def _rows(self):
        rows = _read_series(self.series, ("level",))
        steps = np.diff([r["time"].timestamp() for r in rows])
        if np.any(steps <= 0):
            raise ValueError("water level series has repeated times")
        step = float(np.min(steps))
        rs = _resample(rows, step, ("level",))
        if self.start is not None and parse_time(self.start) < rs["time"][0] or \
                self.end is not None and parse_time(self.end) > rs["time"][-1]:
            raise ValueError(f"water level series {rs['time'][0]} .. {rs['time'][-1]} does not cover "
                             f"the run {self.start} .. {self.end}")
        return rs, step

    def range(self):
        rs, _ = self._rows()
        return float(np.min(rs["level"])), float(np.max(rs["level"]))

    def spec(self, folder, stem):
        rs, step = self._rows()
        fname = f"{stem}.wlv"
        with open(Path(folder) / fname, "w") as f:
            for t, z in zip(rs["time"], rs["level"]):
                f.write(f"{swan_time(t)}\n{z:.4f} {z:.4f}\n{z:.4f} {z:.4f}\n")
        ox, oy, sx, sy = _cover_box(self.grid)
        val, unit = swan_step(step)
        return {"inputs_extra": [{
            "quantity": "wlevel",
            "grid": {"origin": [round(ox, 6), round(oy, 6)], "angle": 0, "cells": [1, 1],
                     "spacing": [round(sx, 6), round(sy, 6)]},
            "nonstat": {"start": swan_time(rs["time"][0]), "step": float(val), "unit": unit,
                        "end": swan_time(rs["time"][-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "format": "free"}}]}


LEVEL_NAMES = ("wlevel", "zeta", "water_level", "sea_surface_height", "ssh", "elev", "tide", "z")


@dataclass
class GriddedLevelFile(WaterLevel):
    """Water level on a regular grid from a netCDF file (dims time and lat/lon or y/x), e.g.
    from ``python -m swanagent.tide``. Cropped to the run grid plus one cell, written as
    INPGRID WLEVEL REG ... NONSTAT; SWAN interpolates in space, the file's step sets the time
    step (it must be regular)."""
    path: str
    grid: Grid
    start: str | None = None
    end: str | None = None
    var: str | None = None

    def _data(self):
        import xarray as xr
        ds = xr.open_dataset(self.path)
        name = self.var or next((v for v in LEVEL_NAMES if v in ds.data_vars), None)
        if name is None:
            raise ValueError(f"{self.path}: no water level variable (looked for {LEVEL_NAMES}); "
                             "set water_level.var")
        da = ds[name]
        xn = next((d for d in ("lon", "longitude", "x") if d in da.dims), None)
        yn = next((d for d in ("lat", "latitude", "y") if d in da.dims), None)
        if xn is None or yn is None or "time" not in da.dims:
            raise ValueError(f"{self.path}:{name} needs dims time and lon/lat (or x/y), has {da.dims}")
        da = da.transpose("time", yn, xn).sortby(yn).sortby(xn)
        if self.start or self.end:
            t0 = np.datetime64(parse_time(self.start)) if self.start else None
            t1 = np.datetime64(parse_time(self.end)) if self.end else None
            tv = da.time.values
            if (t0 is not None and tv[0] > t0) or (t1 is not None and tv[-1] < t1):
                raise ValueError(f"{self.path} covers {tv[0]} .. {tv[-1]}, not the run "
                                 f"{self.start} .. {self.end}")
            # keep one step either side so SWAN can interpolate up to the run's ends
            i0 = 0 if t0 is None else max(0, int(np.searchsorted(tv, t0, "right")) - 1)
            i1 = len(tv) if t1 is None else min(len(tv), int(np.searchsorted(tv, t1, "left")) + 1)
            da = da.isel(time=slice(i0, i1))
        ox, oy, sx, sy = _cover_box(self.grid, 0.0)
        xs, ys = da[xn].values, da[yn].values
        dx, dy = float(xs[1] - xs[0]), float(ys[1] - ys[0])
        ix = np.nonzero((xs >= ox - dx) & (xs <= ox + sx + dx))[0]
        iy = np.nonzero((ys >= oy - dy) & (ys <= oy + sy + dy))[0]
        if xs[0] > ox or xs[-1] < ox + sx or ys[0] > oy or ys[-1] < oy + sy:
            raise ValueError(f"{self.path} ({xs[0]:g}..{xs[-1]:g}, {ys[0]:g}..{ys[-1]:g}) does not "
                             f"cover the grid ({ox:g}..{ox + sx:g}, {oy:g}..{oy + sy:g})")
        da = da.isel({xn: slice(ix[0], ix[-1] + 1), yn: slice(iy[0], iy[-1] + 1)})
        return da, xn, yn

    def range(self):
        da, _, _ = self._data()
        return float(da.min()), float(da.max())

    def spec(self, folder, stem):
        da, xn, yn = self._data()
        tv = da.time.values
        steps = np.diff(tv) / np.timedelta64(1, "s")
        if len(tv) < 2 or np.any(steps != steps[0]):
            raise ValueError(f"{self.path}: times must be regular (at least two steps)")
        z = np.nan_to_num(da.values.astype(float), nan=0.0)
        fname = f"{stem}.wlv"
        with open(Path(folder) / fname, "w") as f:
            for k in range(len(tv)):
                f.write(f"{swan_time(tv[k])}\n")
                for row in z[k]:                              # south -> north (idla 3)
                    f.write(" ".join(f"{v:.3f}" for v in row) + "\n")
        xs, ys = da[xn].values, da[yn].values
        val, unit = swan_step(float(steps[0]))
        return {"inputs_extra": [{
            "quantity": "wlevel",
            "grid": {"origin": [round(float(xs[0]), 6), round(float(ys[0]), 6)], "angle": 0,
                     "cells": [len(xs) - 1, len(ys) - 1],
                     "spacing": [float(xs[1] - xs[0]), float(ys[1] - ys[0])]},
            "nonstat": {"start": swan_time(tv[0]), "step": float(val), "unit": unit, "end": swan_time(tv[-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "format": "free"}}]}


# ---------------------------------------------------------------- currents
CURRENT_U_NAMES = ("u", "uo", "u_curr", "ucur", "vx", "water_u", "eastward_sea_water_velocity")
CURRENT_V_NAMES = ("v", "vo", "v_curr", "vcur", "vy", "water_v", "northward_sea_water_velocity")


def uv_from_speed_dir(speed, dir_deg):
    """Oceanographic current (speed in m/s, direction clockwise from north, going towards)
    -> Cartesian eastward (u) and northward (v) velocity components in m/s."""
    a = np.radians(dir_deg)
    return np.asarray(speed, float) * np.sin(a), np.asarray(speed, float) * np.cos(a)


class Current:
    """Ambient current field (Cartesian eastward u, northward v in m/s).
    ``spec`` returns {'inputs_extra': [...]} (INPGRID/READINP CURRENT)."""
    def spec(self, folder: Path, stem: str) -> dict:
        raise NotImplementedError

    def speed_range(self) -> tuple[float, float]:
        raise NotImplementedError


@dataclass
class ConstantCurrent(Current):
    """Uniform, steady current (u eastward, v northward, m/s): a 1x1-cell stationary
    INPGRID CURRENT covering the computational grid."""
    u: float
    v: float
    grid: Grid

    def speed_range(self) -> tuple[float, float]:
        s = math.hypot(self.u, self.v)
        return s, s

    def spec(self, folder, stem):
        fname = f"{stem}.cur"
        with open(Path(folder) / fname, "w") as f:
            for comp in (self.u, self.v):
                f.write(f"{comp:.4f} {comp:.4f}\n{comp:.4f} {comp:.4f}\n")
        ox, oy, sx, sy = _cover_box(self.grid)
        return {"inputs_extra": [{
            "quantity": "current",
            "grid": {"origin": [round(ox, 6), round(oy, 6)], "angle": 0, "cells": [1, 1],
                     "spacing": [round(sx, 6), round(sy, 6)]},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedvec": 0, "format": "free"}}]}


@dataclass
class UniformCurrentSeries(Current):
    """Current that changes in time but not in space: a 1x1-cell INPGRID CURRENT over the
    grid with NONSTAT times, linearly interpolated to the smallest step of the series.

    Accepts inline rows or a CSV file with either ``(time, u, v)`` (m/s, east/north) or
    ``(time, speed, dir)`` (m/s and degrees clockwise from north, going towards)."""
    series: list | str | Path
    grid: Grid
    start: str | None = None
    end: str | None = None
    convention_note: str = field(default="", init=False)

    def _detect_cols(self) -> tuple[str, str]:
        if isinstance(self.series, (str, Path)):
            import csv
            with open(self.series, newline="") as f:
                hdr = {k.strip().lower() for k in (csv.DictReader(f).fieldnames or [])}
        else:
            if not self.series:
                raise ValueError("a time series needs at least two entries")
            hdr = {str(k).strip().lower() for k in self.series[0]}
        has_uv = "u" in hdr and "v" in hdr
        has_sd = "speed" in hdr and "dir" in hdr
        if has_uv and has_sd:
            raise ValueError("current series has both (u, v) and (speed, dir); provide only one pair")
        if has_uv:
            return ("u", "v")
        if has_sd:
            return ("speed", "dir")
        raise ValueError("current series needs columns (time, u, v) or (time, speed, dir)")

    def _rows(self):
        cols = self._detect_cols()
        rows = _read_series(self.series, cols)
        steps = np.diff([r["time"].timestamp() for r in rows])
        if np.any(steps <= 0):
            raise ValueError("current series has repeated times")
        step = float(np.min(steps))
        rs = _resample(rows, step, cols)
        if self.start is not None and parse_time(self.start) < rs["time"][0] or \
                self.end is not None and parse_time(self.end) > rs["time"][-1]:
            raise ValueError(f"current series {rs['time'][0]} .. {rs['time'][-1]} does not cover "
                             f"the run {self.start} .. {self.end}")
        if cols == ("speed", "dir"):
            if np.any(rs["speed"] < 0):
                raise ValueError("current speed must be non-negative")
            u, v = uv_from_speed_dir(rs["speed"], rs["dir"])
            self.convention_note = " (speed/dir going-towards, oceanographic convention)"
        else:
            u, v = rs["u"], rs["v"]
            self.convention_note = " (u/v east/north, m/s)"
        return rs["time"], u, v, step

    def speed_range(self) -> tuple[float, float]:
        _, u, v, _ = self._rows()
        spd = np.hypot(u, v)
        return float(np.min(spd)), float(np.max(spd))

    def spec(self, folder, stem):
        times, u, v, step = self._rows()
        fname = f"{stem}.cur"
        with open(Path(folder) / fname, "w") as f:
            for k, t in enumerate(times):
                f.write(f"{swan_time(t)}\n")
                for comp in (u[k], v[k]):
                    f.write(f"{comp:.4f} {comp:.4f}\n{comp:.4f} {comp:.4f}\n")
        ox, oy, sx, sy = _cover_box(self.grid)
        val, unit = swan_step(step)
        return {"inputs_extra": [{
            "quantity": "current",
            "grid": {"origin": [round(ox, 6), round(oy, 6)], "angle": 0, "cells": [1, 1],
                     "spacing": [round(sx, 6), round(sy, 6)]},
            "nonstat": {"start": swan_time(times[0]), "step": float(val), "unit": unit,
                        "end": swan_time(times[-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "nhedvec": 0, "format": "free"}}]}


@dataclass
class GriddedCurrentFile(Current):
    """Current velocity (u eastward, v northward, m/s) on a regular 2D (y, x) or 3D (time, y, x)
    netCDF grid. Cropped to the run grid plus one cell and written as INPGRID CURRENT REG
    (stationary for 2D, NONSTAT for 3D)."""
    path: str
    grid: Grid
    start: str | None = None
    end: str | None = None
    u_var: str | None = None
    v_var: str | None = None
    convention_note: str = field(default=" (east/north u/v, m/s)", init=False)

    def _data(self):
        import xarray as xr
        with xr.open_dataset(self.path) as ds:
            uname = self.u_var or next((v for v in CURRENT_U_NAMES if v in ds.data_vars), None)
            vname = self.v_var or next((v for v in CURRENT_V_NAMES if v in ds.data_vars), None)
            if uname is None or uname not in ds.data_vars:
                raise ValueError(f"{self.path}: no u-current variable (looked for "
                                 f"{self.u_var or CURRENT_U_NAMES}); set currents.u_var")
            if vname is None or vname not in ds.data_vars:
                raise ValueError(f"{self.path}: no v-current variable (looked for "
                                 f"{self.v_var or CURRENT_V_NAMES}); set currents.v_var")
            uda, vda = ds[uname], ds[vname]
            xn = next((d for d in ("lon", "longitude", "x") if d in uda.dims), None)
            yn = next((d for d in ("lat", "latitude", "y") if d in uda.dims), None)
            if xn is None or yn is None or xn not in vda.dims or yn not in vda.dims:
                raise ValueError(f"{self.path}:{uname},{vname} need dims lon/lat (or x/y), "
                                 f"have {uda.dims} and {vda.dims}")
            has_time = "time" in uda.dims or "time" in vda.dims
            if has_time and ("time" not in uda.dims or "time" not in vda.dims):
                raise ValueError(f"{self.path}: {uname} and {vname} must both have or omit time dim")
            if has_time:
                uda = uda.transpose("time", yn, xn).sortby(yn).sortby(xn)
                vda = vda.transpose("time", yn, xn).sortby(yn).sortby(xn)
                if uda.sizes["time"] == 1 and self.start is None and self.end is None:
                    uda = uda.isel(time=0)
                    vda = vda.isel(time=0)
                    has_time = False
                elif self.start is None and self.end is None:
                    raise ValueError(f"{self.path}: time-varying current grid needs a time block (time-varying run)")
                else:
                    t0 = np.datetime64(parse_time(self.start)) if self.start else None
                    t1 = np.datetime64(parse_time(self.end)) if self.end else None
                    tv = uda.time.values
                    if (t0 is not None and tv[0] > t0) or (t1 is not None and tv[-1] < t1):
                        raise ValueError(f"{self.path} covers {tv[0]} .. {tv[-1]}, not the run "
                                         f"{self.start} .. {self.end}")
                    i0 = 0 if t0 is None else max(0, int(np.searchsorted(tv, t0, "right")) - 1)
                    i1 = len(tv) if t1 is None else min(len(tv), int(np.searchsorted(tv, t1, "left")) + 1)
                    uda = uda.isel(time=slice(i0, i1))
                    vda = vda.isel(time=slice(i0, i1))
            else:
                uda = uda.transpose(yn, xn).sortby(yn).sortby(xn)
                vda = vda.transpose(yn, xn).sortby(yn).sortby(xn)
            ox, oy, sx, sy = _cover_box(self.grid, 0.0)
            xs, ys = uda[xn].values, uda[yn].values
            if len(xs) < 2 or len(ys) < 2:
                raise ValueError(f"{self.path}: current grid needs at least 2x2 points")
            dx, dy = float(xs[1] - xs[0]), float(ys[1] - ys[0])
            if xs[0] > ox or xs[-1] < ox + sx or ys[0] > oy or ys[-1] < oy + sy:
                raise ValueError(f"{self.path} ({xs[0]:g}..{xs[-1]:g}, {ys[0]:g}..{ys[-1]:g}) does not "
                                 f"cover the grid ({ox:g}..{ox + sx:g}, {oy:g}..{oy + sy:g})")
            ix = np.nonzero((xs >= ox - dx) & (xs <= ox + sx + dx))[0]
            iy = np.nonzero((ys >= oy - dy) & (ys <= oy + sy + dy))[0]
            uda = uda.isel({xn: slice(ix[0], ix[-1] + 1), yn: slice(iy[0], iy[-1] + 1)}).load()
            vda = vda.isel({xn: slice(ix[0], ix[-1] + 1), yn: slice(iy[0], iy[-1] + 1)}).load()
        return uda, vda, xn, yn, has_time

    def speed_range(self) -> tuple[float, float]:
        uda, vda, _, _, _ = self._data()
        u = np.nan_to_num(uda.values.astype(float), nan=0.0)
        v = np.nan_to_num(vda.values.astype(float), nan=0.0)
        spd = np.hypot(u, v)
        return float(np.min(spd)), float(np.max(spd))

    def spec(self, folder, stem):
        uda, vda, xn, yn, has_time = self._data()
        u = np.nan_to_num(uda.values.astype(float), nan=0.0)
        v = np.nan_to_num(vda.values.astype(float), nan=0.0)
        xs, ys = uda[xn].values, uda[yn].values
        fname = f"{stem}.cur"
        grid_spec = {"origin": [round(float(xs[0]), 6), round(float(ys[0]), 6)], "angle": 0,
                     "cells": [len(xs) - 1, len(ys) - 1],
                     "spacing": [float(xs[1] - xs[0]), float(ys[1] - ys[0])]}
        if has_time:
            tv = uda.time.values
            steps = np.diff(tv) / np.timedelta64(1, "s")
            if len(tv) < 2 or np.any(steps != steps[0]):
                raise ValueError(f"{self.path}: times must be regular (at least two steps)")
            with open(Path(folder) / fname, "w") as f:
                for k in range(len(tv)):
                    f.write(f"{swan_time(tv[k])}\n")
                    for comp in (u[k], v[k]):
                        for row in comp:                          # south -> north (idla 3)
                            f.write(" ".join(f"{val:.4f}" for val in row) + "\n")
            val, unit = swan_step(float(steps[0]))
            return {"inputs_extra": [{
                "quantity": "current",
                "grid": grid_spec,
                "nonstat": {"start": swan_time(tv[0]), "step": float(val), "unit": unit, "end": swan_time(tv[-1])},
                "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "nhedvec": 0, "format": "free"}}]}
        with open(Path(folder) / fname, "w") as f:
            for comp in (u, v):
                for row in comp:                                  # south -> north (idla 3)
                    f.write(" ".join(f"{val:.4f}" for val in row) + "\n")
        return {"inputs_extra": [{
            "quantity": "current",
            "grid": grid_spec,
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedvec": 0, "format": "free"}}]}


# ---------------------------------------------------------------- boundary waves
def side_boundary_samples(g, side: str, spacing: float | None = None) -> tuple[list[tuple[float, float, float]], bool]:
    """Return ``([(arc_len, x, y), ...], use_segment)`` counter-clockwise along ``side``."""
    s = side.upper()
    if getattr(g, "is_curvilinear", False):
        pts = g.side_polyline(s)
        d = [0.0]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            d.append(d[-1] + math.hypot(x1 - x0, y1 - y0))
        L = d[-1]
        if spacing is None or L <= 0 or spacing >= L:
            return [(ln, x, y) for ln, (x, y) in zip(d, pts)], True
        n = max(1, int(round(L / spacing)))
        targets = [L * k / n for k in range(n + 1)]
        xs = np.interp(targets, d, [p[0] for p in pts])
        ys = np.interp(targets, d, [p[1] for p in pts])
        ds = [0.0]
        for k in range(1, len(xs)):
            ds.append(ds[-1] + math.hypot(float(xs[k] - xs[k - 1]), float(ys[k] - ys[k - 1])))
        return [(ds[k], float(xs[k]), float(ys[k])) for k in range(len(xs))], True
    pts = g.side_polyline(s)
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    L = math.hypot(x1 - x0, y1 - y0)
    n = 1 if (spacing is None or spacing <= 0) else max(1, int(round(L / spacing)))
    ex, ey = (x1 - x0) / L, (y1 - y0) / L
    return [(L * k / n, x0 + ex * (L * k / n), y0 + ey * (L * k / n)) for k in range(n + 1)], False


class Boundary:
    def conditions(self, sides: list[str], folder: Path, stem: str) -> dict:
        """Return a swangen ``boundary`` section for the given grid sides."""
        raise NotImplementedError


@dataclass
class ParametricWaves(Boundary):
    hs: float
    tp: float
    dir: float              # nautical, coming from
    spread: float = 25.0    # directional spreading, degrees
    gamma: float = 3.3      # JONSWAP peak enhancement

    def conditions(self, sides, folder, stem):
        return {"shape": {"spectrum": "jonswap", "gamma": self.gamma, "period": "peak", "dspr": "degrees"},
                "conditions": [{"side": s, "direction": "ccw",
                                "constant": {"hs": self.hs, "per": self.tp, "dir": self.dir, "dd": self.spread}}
                               for s in sides]}


@dataclass
class SpectrumFile(Boundary):
    """Boundary spectra from a SWAN spectral file or TPAR file, same on every side."""
    file: str
    seq: int = 1

    def conditions(self, sides, folder, stem):
        src = Path(self.file)
        (Path(folder) / src.name).write_bytes(src.read_bytes())
        return {"conditions": [{"side": s, "direction": "ccw", "constant": {"file": src.name, "seq": self.seq}}
                               for s in sides]}


@dataclass
class TPARSeries(Boundary):
    """Boundary waves that change in time, the same along every open side: one TPAR file
    (time Hs Tp dir spread) read with BOUNDSPEC SIDE .. CONSTANT FILE."""
    series: list                 # [{time, hs, tp, dir[, spread]}] or a CSV path
    spread: float = 25.0
    gamma: float = 3.3
    start: str | None = None
    end: str | None = None

    def rows(self):
        rows = _read_series(self.series, ("hs", "tp", "dir"))
        for r, raw in zip(rows, self._raw_spreads()):
            r["spread"] = raw
        return rows

    def _raw_spreads(self):
        if isinstance(self.series, (str, Path)):
            import csv
            with open(self.series, newline="") as f:
                rows = [{k.strip().lower(): v for k, v in r.items()} for r in csv.DictReader(f)]
        else:
            rows = list(self.series)
        rows = sorted(rows, key=lambda r: parse_time(r["time"]))
        return [float(r.get("spread", self.spread)) for r in rows]

    def mean_dir(self) -> float:
        rows = self.rows()
        return circular_mean([r["dir"] for r in rows], [r["hs"] ** 2 for r in rows])

    def conditions(self, sides, folder, stem):
        rows = self.rows()
        if self.start is not None and parse_time(self.start) < rows[0]["time"] or \
                self.end is not None and parse_time(self.end) > rows[-1]["time"]:
            raise ValueError(f"wave series {rows[0]['time']} .. {rows[-1]['time']} does not cover the run "
                             f"{self.start} .. {self.end}")
        text = "TPAR\n" + "".join(
            f"{swan_time(r['time'])} {r['hs']:.3f} {r['tp']:.2f} {r['dir']:.1f} {r['spread']:.1f}\n" for r in rows)
        names = []
        for k, s in enumerate(sides):      # SWAN refuses to open one boundary file twice: a copy per side
            fname = f"{stem}_bnd.tpar" if k == 0 else f"{stem}_bnd_{s}.tpar"
            (Path(folder) / fname).write_text(text)
            names.append(fname)
        return {"shape": {"spectrum": "jonswap", "gamma": self.gamma, "period": "peak", "dspr": "degrees"},
                "conditions": [{"side": s, "direction": "ccw", "constant": {"file": n, "seq": 1}}
                               for s, n in zip(sides, names)]}


class WW3Spectra(Boundary):
    """Placeholder for step 2: WAVEWATCH III / ERA5 2D spectra at boundary points -> SWAN spectral file,
    BOUNDSPEC SEGMENT ... VARIABLE FILE per point."""
    def conditions(self, sides, folder, stem):
        raise NotImplementedError("WAVEWATCH III / ERA5 boundary spectra are planned for step 2")


# ======================================================================
# Real-site providers (step 2). All work on lon/lat grids (SWAN COORD SPHERICAL).
# The data files are fetched outside this module (see swan-site/*/fetch_*.py):
#   bathymetry : ESRI ASCII grid (GMRT GridServer, GEBCO export, ...) in metres elevation
#   wind/waves : ERA5 netCDF subset (ARCO-ERA5 on Google Cloud, no key needed)
# ======================================================================

def read_esri_ascii(path):
    """Return lon (nx), lat (ny, south->north), z (ny, nx) from an ESRI ASCII grid (cell centres)."""
    hdr = {}
    with open(path) as fh:
        for _ in range(6):
            k, v = fh.readline().split()
            hdr[k.lower()] = float(v)
    z = np.loadtxt(path, skiprows=6)[::-1].astype(float)
    nd = hdr.get("nodata_value")
    if nd is not None:
        z[z == nd] = np.nan
    c = hdr["cellsize"]
    lon = hdr["xllcorner"] + c * (np.arange(int(hdr["ncols"])) + 0.5)
    lat = hdr["yllcorner"] + c * (np.arange(int(hdr["nrows"])) + 0.5)
    return lon, lat, z


@dataclass
class ElevationGrid(Bathymetry):
    """Elevation grid (positive up, metres) on a regular lon/lat grid -> SWAN depth file.

    Written on its own grid (INPGRID BOTTOM with the file's spacing); SWAN interpolates
    to the computational grid. Depth = -elevation; land stays negative depth (dry)."""
    lon: np.ndarray
    lat: np.ndarray
    elev: np.ndarray
    stride: int = 1          # take every n-th point to thin a very fine grid
    source: str = ""
    notes: list = field(default_factory=list)   # what was done to the source grid (for the report)

    @classmethod
    def from_esri_ascii(cls, path, stride=1):
        lon, lat, z = read_esri_ascii(path)
        return cls(lon, lat, z, stride, str(path))

    def write(self, grid, folder, stem):
        s = self.stride
        lon, lat, d = self.lon[::s], self.lat[::s], -self.elev[::s, ::s]
        d = np.where(np.isnan(d), -99.0, d)
        fname = f"{stem}.bot"
        with open(Path(folder) / fname, "w") as f:
            for row in d:                                   # idla 3: lower-left first, row by row
                f.write(" ".join(f"{v:.2f}" for v in row) + "\n")
        dx = float(np.mean(np.diff(lon)))
        dy = float(np.mean(np.diff(lat)))
        return {"quantity": "bottom",
                "grid": {"origin": [round(float(lon[0]), 6), round(float(lat[0]), 6)], "angle": 0,
                         "cells": [len(lon) - 1, len(lat) - 1], "spacing": [round(dx, 8), round(dy, 8)],
                         "exception": -99},
                "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "format": "free"}}

    def depth_at(self, x, y):
        i = np.clip(np.searchsorted(self.lat, np.asarray(y)), 0, len(self.lat) - 1)
        j = np.clip(np.searchsorted(self.lon, np.asarray(x)), 0, len(self.lon) - 1)
        return -self.elev[i, j]


def _swan_time(t) -> str:
    return swan_time(t)


@dataclass
class ERA5WindFile(Wind):
    """Hourly ERA5 10 m wind (u, v) from a netCDF subset -> INPGRID WIND ... NONSTAT."""
    path: str
    start: str | None = None     # ISO times; default: whole file
    end: str | None = None

    def spec(self, folder, stem):
        import xarray as xr
        ds = xr.open_dataset(self.path).sel(time=slice(self.start, self.end))
        ds = ds.sortby("latitude")
        u = ds["10m_u_component_of_wind"].values
        v = ds["10m_v_component_of_wind"].values
        lon, lat, t = ds.longitude.values, ds.latitude.values, ds.time.values
        fname = f"{stem}.wnd"
        with open(Path(folder) / fname, "w") as f:
            for k in range(len(t)):
                f.write(f"{_swan_time(t[k])}\n")              # one header line per time (nhedt=1)
                for comp in (u[k], v[k]):
                    for row in comp:                          # south -> north (idla 3)
                        f.write(" ".join(f"{x:.2f}" for x in row) + "\n")
        dt_h = float((t[1] - t[0]) / np.timedelta64(1, "h"))
        return {"inputs_extra": [{
            "quantity": "wind",
            "grid": {"origin": [float(lon[0]), float(lat[0])], "angle": 0,
                     "cells": [len(lon) - 1, len(lat) - 1],
                     "spacing": [float(lon[1] - lon[0]), float(lat[1] - lat[0])]},
            "nonstat": {"start": _swan_time(t[0]), "step": dt_h, "unit": "HR", "end": _swan_time(t[-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "nhedvec": 0, "format": "free"}}]}


@dataclass
class ERA5BoundaryTPAR(Boundary):
    """ERA5 integrated wave parameters along the open sides -> one TPAR file per boundary point
    (BOUNDSPEC SIDE .. VARIABLE FILE). Uses Hs, peak period, mean direction and directional
    width (radians -> degrees). Each point takes the nearest ERA5 cell with wave data."""
    path: str
    grid: Grid
    spacing: float = 0.25        # boundary point spacing along a side, degrees
    start: str | None = None
    end: str | None = None
    min_dspr: float = 10.0

    def _series(self, ds, x, y):
        hs = ds["significant_height_of_combined_wind_waves_and_swell"]
        ok = np.isfinite(hs.isel(time=0).values)
        LON, LAT = np.meshgrid(ds.longitude.values, ds.latitude.values)
        d2 = np.where(ok, (LON - x) ** 2 + (LAT - y) ** 2, np.inf)
        i, j = np.unravel_index(np.argmin(d2), d2.shape)
        sel = dict(latitude=ds.latitude.values[i], longitude=ds.longitude.values[j])
        p = ds.sel(**sel)
        return (p.time.values, p["significant_height_of_combined_wind_waves_and_swell"].values,
                p["peak_wave_period"].values, p["mean_wave_direction"].values,
                np.maximum(np.degrees(p["wave_spectral_directional_width"].values), self.min_dspr), sel)

    def mean_dir(self) -> float:
        """Hs^2-weighted mean wave direction at the ERA5 wave cell nearest the domain centre."""
        import xarray as xr
        ds = xr.open_dataset(self.path).sel(time=slice(self.start, self.end))
        cx, cy = self.grid.center()
        _, hs, _, mwd, _, _ = self._series(ds, cx, cy)
        return circular_mean(mwd, hs ** 2)

    def conditions(self, sides, folder, stem):
        import xarray as xr
        ds = xr.open_dataset(self.path).sel(time=slice(self.start, self.end))
        g = self.grid
        conds, self.points = [], []
        for s in sides:
            samples, use_seg = side_boundary_samples(g, s, self.spacing)
            items = []
            for k, (ln, x, y) in enumerate(samples):
                t, hs, tp, mwd, dspr, sel = self._series(ds, x, y)
                fname = f"{stem}_{s}{k:02d}.tpar"
                with open(Path(folder) / fname, "w") as f:
                    f.write("TPAR\n")
                    for row in zip(t, hs, tp, mwd, dspr):
                        f.write(f"{_swan_time(row[0])} {row[1]:.3f} {row[2]:.2f} {row[3]:.1f} {row[4]:.1f}\n")
                items.append({"len": round(ln, 6), "file": fname, "seq": 1})
                self.points.append({"side": s, "len": ln, "x": x, "y": y, "era5": {k_: float(v) for k_, v in sel.items()}})
            if use_seg:
                conds.append({"segment": [[round(x, 6), round(y, 6)] for _, x, y in samples], "variable": items})
            else:
                conds.append({"side": s, "direction": "ccw", "variable": items})
        return {"shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
                "conditions": conds}
