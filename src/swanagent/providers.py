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

    @property
    def dx(self) -> float:
        return self.lx / self.mx

    @property
    def dy(self) -> float:
        return self.ly / self.my

    def axes(self):
        return (self.x0 + self.dx * np.arange(self.mx + 1),
                self.y0 + self.dy * np.arange(self.my + 1))


# ---------------------------------------------------------------- bathymetry
class Bathymetry:
    def write(self, grid: Grid, folder: Path, stem: str) -> dict:
        """Write a bottom file, return a swangen ``inputs`` item."""
        raise NotImplementedError

    def depth_at(self, x, y):  # for boundary-side selection and sanity checks
        raise NotImplementedError


class _GriddedBathy(Bathymetry):
    def field(self, grid: Grid) -> np.ndarray:            # shape (my+1, mx+1), rows south->north
        xs, ys = grid.axes()
        X, Y = np.meshgrid(xs, ys)
        return self.depth_at(X, Y)

    def write(self, grid, folder, stem):
        d = self.field(grid)
        fname = f"{stem}.bot"
        with open(Path(folder) / fname, "w") as f:
            for row in d:                                    # idla 3: start lower-left, row by row
                f.write(" ".join(f"{v:.3f}" for v in row) + "\n")
        return {"quantity": "bottom",
                "grid": {"origin": [grid.x0, grid.y0], "angle": grid.angle,
                         "cells": [grid.mx, grid.my], "spacing": [grid.dx, grid.dy]},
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
        # one input cell over the bounding box of the (possibly rotated) grid, 5% margin
        g = self.grid
        a = math.radians(g.angle)
        cx = [g.x0 + px * math.cos(a) - py * math.sin(a) for px, py in ((0, 0), (g.lx, 0), (0, g.ly), (g.lx, g.ly))]
        cy = [g.y0 + px * math.sin(a) + py * math.cos(a) for px, py in ((0, 0), (g.lx, 0), (0, g.ly), (g.lx, g.ly))]
        pad_x, pad_y = 0.05 * (max(cx) - min(cx)), 0.05 * (max(cy) - min(cy))
        ox, oy = min(cx) - pad_x, min(cy) - pad_y
        sx, sy = max(cx) - min(cx) + 2 * pad_x, max(cy) - min(cy) + 2 * pad_y
        val, unit = swan_step(step)
        return {"inputs_extra": [{
            "quantity": "wind",
            "grid": {"origin": [round(ox, 6), round(oy, 6)], "angle": 0, "cells": [1, 1],
                     "spacing": [round(sx, 6), round(sy, 6)]},
            "nonstat": {"start": swan_time(rs["time"][0]), "step": float(val), "unit": unit, "end": swan_time(rs["time"][-1])},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "nhedvec": 0, "format": "free"}}]}


# ---------------------------------------------------------------- water level
def _cover_box(g: Grid, pad: float = 0.05):
    """(origin x, origin y, size x, size y) of an unrotated box around a (possibly rotated)
    grid, with a margin of ``pad`` times its size."""
    a = math.radians(g.angle)
    cs = [(g.x0 + px * math.cos(a) - py * math.sin(a), g.y0 + px * math.sin(a) + py * math.cos(a))
          for px, py in ((0, 0), (g.lx, 0), (0, g.ly), (g.lx, g.ly))]
    cx, cy = [c[0] for c in cs], [c[1] for c in cs]
    px_, py_ = pad * (max(cx) - min(cx)), pad * (max(cy) - min(cy))
    return min(cx) - px_, min(cy) - py_, max(cx) - min(cx) + 2 * px_, max(cy) - min(cy) + 2 * py_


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


# ---------------------------------------------------------------- vegetation, mud & sea-ice scalar fields
NPLANTS_NAMES = ("nplants", "nplant", "nstems", "vegetation_density", "plant_density", "density")
MUD_NAMES = ("mudlayer", "mudlay", "mud_thickness", "mud_layer", "hmud", "thickness", "layer")
AICE_NAMES = ("aice", "sic", "siconc", "ice_concentration", "sea_ice_area_fraction", "ice_fraction", "icec")
HICE_NAMES = ("hice", "sit", "sithick", "ice_thickness", "sea_ice_thickness")


def netcdf_has_var(path: str | Path, candidates: tuple[str, ...], var: str | None = None) -> bool:
    """Return True if ``path`` contains ``var`` or any variable in ``candidates``."""
    import xarray as xr
    with xr.open_dataset(path) as ds:
        if var is not None:
            return var in ds.data_vars
        return any(v in ds.data_vars for v in candidates)


@dataclass
class ScalarGridFile:
    """An existing SWAN scalar input file on its own regular grid (passed through as is)."""
    quantity: str
    file: str
    origin: tuple
    cells: tuple
    spacing: tuple
    idla: int = 1
    nhedf: int = 0
    exception: float | None = None
    fac: float = 1.0
    nonstat: dict | None = None
    nhedt: int | None = None

    def spec(self, folder: Path, stem: str) -> dict:
        src = Path(self.file)
        dst = Path(folder) / src.name
        if src.resolve() != dst.resolve():
            dst.write_bytes(src.read_bytes())
        g = {"origin": list(self.origin), "angle": 0, "cells": list(self.cells), "spacing": list(self.spacing)}
        if self.exception is not None:
            g["exception"] = self.exception
        rd: dict = {"fac": self.fac, "file": src.name, "idla": self.idla, "nhedf": self.nhedf, "format": "free"}
        if self.nhedt is not None:
            rd["nhedt"] = self.nhedt
        item: dict = {"quantity": self.quantity, "grid": g, "read": rd}
        if self.nonstat:
            item["nonstat"] = dict(self.nonstat)
        return {"inputs_extra": [item]}


@dataclass
class GriddedScalarFile:
    """Scalar field on a regular 2D (y, x) or 3D (time, y, x) netCDF grid.
    Cropped to the run grid plus one cell and written as INPGRID <QUANTITY> REG."""
    path: str
    grid: Grid
    quantity: str
    ext: str
    var_candidates: tuple[str, ...]
    start: str | None = None
    end: str | None = None
    var: str | None = None
    label: str = ""
    bounds: tuple[float | None, float | None] = (None, None)

    def _data(self):
        import xarray as xr
        lbl = self.label or self.quantity
        with xr.open_dataset(self.path) as ds:
            name = self.var or next((v for v in self.var_candidates if v in ds.data_vars), None)
            if name is None or name not in ds.data_vars:
                raise ValueError(f"{self.path}: no {lbl} variable (looked for {self.var or self.var_candidates})")
            da = ds[name]
            xn = next((d for d in ("lon", "longitude", "x") if d in da.dims), None)
            yn = next((d for d in ("lat", "latitude", "y") if d in da.dims), None)
            if xn is None or yn is None:
                raise ValueError(f"{self.path}:{name} needs dims lon/lat (or x/y), has {da.dims}")
            has_time = "time" in da.dims
            if has_time:
                da = da.transpose("time", yn, xn).sortby(yn).sortby(xn)
                if da.sizes["time"] == 1 and self.start is None and self.end is None:
                    da = da.isel(time=0)
                    has_time = False
                elif self.start is None and self.end is None:
                    raise ValueError(f"{self.path}: time-varying {lbl} grid needs a time block (time-varying run)")
                else:
                    t0 = np.datetime64(parse_time(self.start)) if self.start else None
                    t1 = np.datetime64(parse_time(self.end)) if self.end else None
                    tv = da.time.values
                    if (t0 is not None and tv[0] > t0) or (t1 is not None and tv[-1] < t1):
                        raise ValueError(f"{self.path} covers {tv[0]} .. {tv[-1]}, not the run {self.start} .. {self.end}")
                    i0 = 0 if t0 is None else max(0, int(np.searchsorted(tv, t0, "right")) - 1)
                    i1 = len(tv) if t1 is None else min(len(tv), int(np.searchsorted(tv, t1, "left")) + 1)
                    da = da.isel(time=slice(i0, i1))
            else:
                da = da.transpose(yn, xn).sortby(yn).sortby(xn)
            ox, oy, sx, sy = _cover_box(self.grid, 0.0)
            xs, ys = da[xn].values, da[yn].values
            if len(xs) < 2 or len(ys) < 2:
                raise ValueError(f"{self.path}: {lbl} grid needs at least 2x2 points")
            dx, dy = float(xs[1] - xs[0]), float(ys[1] - ys[0])
            if xs[0] > ox or xs[-1] < ox + sx or ys[0] > oy or ys[-1] < oy + sy:
                raise ValueError(f"{self.path} ({xs[0]:g}..{xs[-1]:g}, {ys[0]:g}..{ys[-1]:g}) does not "
                                 f"cover the grid ({ox:g}..{ox + sx:g}, {oy:g}..{oy + sy:g})")
            ix = np.nonzero((xs >= ox - dx) & (xs <= ox + sx + dx))[0]
            iy = np.nonzero((ys >= oy - dy) & (ys <= oy + sy + dy))[0]
            da = da.isel({xn: slice(ix[0], ix[-1] + 1), yn: slice(iy[0], iy[-1] + 1)}).load()
        arr = da.values.astype(float)
        finite = arr[np.isfinite(arr)]
        lo_b, hi_b = self.bounds
        if lo_b is not None and finite.size and np.any(finite < lo_b - 1e-9):
            raise ValueError(f"{self.path}:{name} has values below {lo_b} (min {float(finite.min()):g})")
        if hi_b is not None and finite.size and np.any(finite > hi_b + 1e-9):
            raise ValueError(f"{self.path}:{name} has values above {hi_b} (max {float(finite.max()):g})")
        arr = np.nan_to_num(arr, nan=0.0)
        if lo_b is not None:
            arr = np.maximum(arr, lo_b)
        if hi_b is not None:
            arr = np.minimum(arr, hi_b)
        return da, arr, xn, yn, has_time

    def range(self) -> tuple[float, float]:
        _, arr, _, _, _ = self._data()
        return float(arr.min()), float(arr.max())

    def spec(self, folder: Path, stem: str) -> dict:
        da, arr, xn, yn, has_time = self._data()
        xs, ys = da[xn].values, da[yn].values
        fname = f"{stem}.{self.ext}"
        grid_spec = {"origin": [round(float(xs[0]), 6), round(float(ys[0]), 6)], "angle": 0,
                     "cells": [len(xs) - 1, len(ys) - 1],
                     "spacing": [float(xs[1] - xs[0]), float(ys[1] - ys[0])]}
        if has_time:
            tv = da.time.values
            steps = np.diff(tv) / np.timedelta64(1, "s")
            if len(tv) < 2 or np.any(steps != steps[0]):
                raise ValueError(f"{self.path}: times must be regular (at least two steps)")
            with open(Path(folder) / fname, "w") as f:
                for k in range(len(tv)):
                    f.write(f"{swan_time(tv[k])}\n")
                    for row in arr[k]:
                        f.write(" ".join(f"{val:.4f}" for val in row) + "\n")
            val, unit = swan_step(float(steps[0]))
            return {"inputs_extra": [{
                "quantity": self.quantity,
                "grid": grid_spec,
                "nonstat": {"start": swan_time(tv[0]), "step": float(val), "unit": unit, "end": swan_time(tv[-1])},
                "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "nhedt": 1, "format": "free"}}]}
        with open(Path(folder) / fname, "w") as f:
            for row in arr:
                f.write(" ".join(f"{val:.4f}" for val in row) + "\n")
        return {"inputs_extra": [{
            "quantity": self.quantity,
            "grid": grid_spec,
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "format": "free"}}]}


@dataclass
class ZoneScalarField:
    """Spatially varying scalar field defined by box or polygon zones, rasterized onto ``grid``."""
    grid: Grid
    quantity: str
    ext: str
    zones: list[dict]
    value_key: str = "value"
    default: float = 0.0
    bounds: tuple[float | None, float | None] = (None, None)

    def _array(self) -> np.ndarray:
        from . import bathyedit as BE
        g = self.grid
        u = g.dx * np.arange(g.mx + 1)
        v = g.dy * np.arange(g.my + 1)
        U, V = np.meshgrid(u, v)
        a = math.radians(g.angle)
        X = g.x0 + U * math.cos(a) - V * math.sin(a)
        Y = g.y0 + U * math.sin(a) + V * math.cos(a)
        arr = np.full(X.shape, float(self.default), float)
        lo_b, hi_b = self.bounds
        for i, z in enumerate(self.zones):
            if self.value_key not in z or z[self.value_key] is None:
                continue
            val = float(z[self.value_key])
            if lo_b is not None and val < lo_b:
                raise ValueError(f"zone {i + 1}: {self.value_key} must be >= {lo_b}, got {val}")
            if hi_b is not None and val > hi_b:
                raise ValueError(f"zone {i + 1}: {self.value_key} must be <= {hi_b}, got {val}")
            if "box" in z:
                x0, y0, x1, y1 = [float(c) for c in z["box"]]
                mask = (X >= min(x0, x1)) & (X <= max(x0, x1)) & (Y >= min(y0, y1)) & (Y <= max(y0, y1))
            elif "polygon" in z:
                mask = BE.inside(X, Y, BE.polygons(z["polygon"]))
            else:
                raise ValueError(f"zone {i + 1}: give box [x0, y0, x1, y1] or polygon")
            arr[mask] = val
        return arr

    def range(self) -> tuple[float, float]:
        arr = self._array()
        return float(arr.min()), float(arr.max())

    def spec(self, folder: Path, stem: str) -> dict:
        arr = self._array()
        g = self.grid
        fname = f"{stem}.{self.ext}"
        with open(Path(folder) / fname, "w") as f:
            for row in arr:
                f.write(" ".join(f"{val:.4f}" for val in row) + "\n")
        return {"inputs_extra": [{
            "quantity": self.quantity,
            "grid": {"origin": [g.x0, g.y0], "angle": g.angle, "cells": [g.mx, g.my], "spacing": [g.dx, g.dy]},
            "read": {"fac": 1, "file": fname, "idla": 3, "nhedf": 0, "format": "free"}}]}


# ---------------------------------------------------------------- boundary waves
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
        g = self.grid
        _, hs, _, mwd, _, _ = self._series(ds, g.x0 + g.lx / 2, g.y0 + g.ly / 2)
        return circular_mean(mwd, hs ** 2)

    def conditions(self, sides, folder, stem):
        import xarray as xr
        ds = xr.open_dataset(self.path).sel(time=slice(self.start, self.end))
        g = self.grid
        if g.angle:
            raise ValueError("ERA5 boundary needs an unrotated grid (angle 0)")
        corners = {   # counter-clockwise traversal start and direction per side (angle 0 grid)
            "S": ((g.x0, g.y0), (1, 0), g.lx), "E": ((g.x0 + g.lx, g.y0), (0, 1), g.ly),
            "N": ((g.x0 + g.lx, g.y0 + g.ly), (-1, 0), g.lx), "W": ((g.x0, g.y0 + g.ly), (0, -1), g.ly)}
        conds, self.points = [], []
        for s in sides:
            (x0, y0), (ex, ey), L = corners[s]
            n = max(1, int(round(L / self.spacing)))
            items = []
            for k in range(n + 1):
                ln = L * k / n
                x, y = x0 + ex * ln, y0 + ey * ln
                t, hs, tp, mwd, dspr, sel = self._series(ds, x, y)
                fname = f"{stem}_{s}{k:02d}.tpar"
                with open(Path(folder) / fname, "w") as f:
                    f.write("TPAR\n")
                    for row in zip(t, hs, tp, mwd, dspr):
                        f.write(f"{_swan_time(row[0])} {row[1]:.3f} {row[2]:.2f} {row[3]:.1f} {row[4]:.1f}\n")
                items.append({"len": round(ln, 6), "file": fname, "seq": 1})
                self.points.append({"side": s, "len": ln, "x": x, "y": y, "era5": {k_: float(v) for k_, v in sel.items()}})
            conds.append({"side": s, "direction": "ccw", "variable": items})
        return {"shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
                "conditions": conds}
