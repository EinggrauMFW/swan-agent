"""Data sources for a site run: bathymetry, wind and offshore boundary waves.

Each provider writes what SWAN needs into the run's input folder and returns the
spec fragment that reads it. Ships synthetic, file-based, and real-site providers
(GMRT/ESRI ASCII, GEBCO NetCDF, ERA5 wind/waves/spectra, WAVEWATCH III 2D spectra,
STOFS/gridded water levels, and gridded/series currents).

Conventions
  depth          positive below the still-water datum, negative on land (SWAN BOTTOM)
  directions     nautical, waves/wind *coming from*, clockwise from north (SET NAUTICAL)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
from pathlib import Path
import re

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


# GEBCO is implemented below after ElevationGrid.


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
    if hasattr(t, "year") and hasattr(t, "month") and hasattr(t, "day") and hasattr(t, "hour"):
        return datetime(int(t.year), int(t.month), int(t.day), int(t.hour), int(t.minute), int(t.second))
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
            # INPGRID CURRENT REGULAR takes one spacing per axis: an uneven axis would put
            # every value but the first ones at the wrong place
            for ax, step, nm in ((xs, dx, xn), (ys, dy, yn)):
                if not np.allclose(np.diff(ax), step, rtol=1e-4, atol=0):
                    raise ValueError(f"{self.path}: {nm} spacing is not uniform; "
                                     f"regrid the currents onto a regular grid first")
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


def write_sp2(path, times, x: float, y: float, freqs, dirs, efth,
              spherical: bool = True, source: str = "WAVEWATCH III 2D wave spectra"):
    """Write one location's 2D spectra to a SWAN standard spectral file (.sp2).

    ``efth`` has shape (ntime, nfreq, ndir) when ``times`` is given, or (nfreq, ndir)
    for a stationary file, in m2/Hz/deg with ``dirs`` nautical coming-from degrees."""
    efth = np.asarray(efth, float)
    freqs = np.asarray(freqs, float)
    dirs = np.asarray(dirs, float)
    timed = times is not None
    if timed:
        if efth.ndim != 3:
            raise ValueError(f"time-varying sp2 expects (time, freq, dir), got {efth.shape}")
    else:
        if efth.ndim == 3 and efth.shape[0] == 1:
            efth = efth[0]
        if efth.ndim != 2:
            raise ValueError(f"stationary sp2 expects (freq, dir), got {efth.shape}")
    loc_kw = "LONLAT" if spherical else "LOCATIONS"
    loc_desc = "locations in spherical coordinates" if spherical else "locations in Cartesian coordinates"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        f.write("SWAN   1                                Swan standard spectral file, version\n")
        f.write(f"$   {source}, converted by swanagent.providers\n")
        if timed:
            f.write("TIME                                    time-dependent data\n")
            f.write("     1                                  time coding option\n")
        f.write(f"{loc_kw:<40}{loc_desc}\n")
        f.write("     1                                  number of locations\n")
        f.write(f"{x:12.5f} {y:12.5f}\n" if spherical else f"{x:14.3f} {y:14.3f}\n")
        f.write("AFREQ                                   absolute frequencies in Hz\n")
        f.write(f"{len(freqs):6d}                                  number of frequencies\n")
        for v in freqs:
            f.write(f"{v:12.6f}\n")
        f.write("NDIR                                    spectral nautical directions in degr\n")
        f.write(f"{len(dirs):6d}                                  number of directions\n")
        for v in dirs:
            f.write(f"{v:10.4f}\n")
        f.write("QUANT\n     1                                  number of quantities in table\n")
        f.write("VaDens                                  variance densities in m2/Hz/degr\n")
        f.write("m2/Hz/degr                              unit\n")
        f.write("   -0.9900E+02                          exception value\n")

        def write_block(e):
            e = np.where(np.isfinite(e) & (e > 0.0), e, 0.0)
            mx = float(np.max(e))
            if not mx > 0.0:
                f.write("ZERO\n")
                return
            fac = mx / 99999.0
            f.write(f"FACTOR\n{fac:14.6E}\n")
            ints = np.rint(e / fac).astype(int)
            for row in ints:
                f.write(" ".join(f"{v:5d}" for v in row) + "\n")

        if timed:
            for k, t in enumerate(times):
                f.write(f"{swan_time(t)}                         date and time\n")
                write_block(efth[k])
        else:
            write_block(efth)
    return path


WW3_SPEC_NAMES = ("efth", "Efth", "spec", "spectrum", "wave_spectrum", "variance_density")
_WW3_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][-+]?\d+)?")


def _first_valid_along(da, dim: str):
    """First non-NaN value along ``dim`` (station positions repeated per time in ww3_ounp
    files). Plain numpy, so it needs no bottleneck (xarray's ffill does)."""
    vals = np.moveaxis(np.asarray(da.values, float), da.get_axis_num(dim), 0)
    ok = np.isfinite(vals)
    first = np.where(ok.any(axis=0), ok.argmax(axis=0), 0)
    out = np.take_along_axis(vals, first[None, ...], axis=0)[0]
    return da.isel({dim: 0}).copy(data=out)


def _dir_widths(dirs: np.ndarray) -> np.ndarray:
    d = np.asarray(dirs, float) % 360.0
    if len(d) < 2:
        return np.array([360.0])
    order = np.argsort(d)
    ds = d[order]
    gaps = np.diff(np.append(ds, ds[0] + 360.0))
    if np.allclose(gaps, gaps[0], rtol=1e-2):
        return np.full_like(d, 360.0 / len(d), dtype=float)
    w_sorted = 0.5 * (gaps + np.roll(gaps, 1))
    w = np.empty_like(d, dtype=float)
    w[order] = w_sorted
    return w


def _integrate_ww3(efth, freqs, dirs) -> dict:
    """Integrate (..., freq, dir) variance density [m2/Hz/deg] -> hs, tp, dir (nautical coming-from)."""
    efth = np.asarray(efth, float)
    f = np.asarray(freqs, float)
    d = np.asarray(dirs, float)
    df = np.gradient(f) if len(f) >= 2 else np.array([1.0])
    dd = _dir_widths(d)
    ef = (efth * dd).sum(axis=-1)
    m0 = (ef * df).sum(axis=-1)
    hs = 4.0 * np.sqrt(np.maximum(m0, 0.0))
    tp = 1.0 / f[np.argmax(ef, axis=-1)]
    rad = np.radians(d)
    ed = (efth * df[:, None]).sum(axis=-2)
    s = (ed * dd * np.sin(rad)).sum(axis=-1)
    c = (ed * dd * np.cos(rad)).sum(axis=-1)
    mdir = np.degrees(np.arctan2(s, c)) % 360.0
    return {"hs": hs, "tp": tp, "dir": mdir}


def _normalize_ww3_spectra(freqs, dirs, efth, freq_units: str = "", dir_attrs: dict | None = None,
                           efth_units: str = "", convention: str = "auto",
                           default_convention: str = "going_to"):
    """Standardize WW3 2D spectra to ascending Hz, ascending nautical coming-from deg, m2/Hz/deg."""
    freqs = np.asarray(freqs, float)
    dirs = np.asarray(dirs, float)
    raw = np.asarray(efth, float)
    freq_was_rad = "rad" in (freq_units or "").lower()
    if freq_was_rad:
        freqs = freqs / (2.0 * math.pi)
    if freqs.size < 1 or np.any(freqs <= 0):
        raise ValueError("WW3 frequency axis must be positive")
    if not np.all(np.diff(freqs) > 0):
        f_order = np.argsort(freqs)
        freqs = freqs[f_order]
        raw = np.take(raw, f_order, axis=-2)
    if len(freqs) > 1 and np.any(np.diff(freqs) <= 0):
        raise ValueError("WW3 frequency axis has duplicate values")

    dir_attrs = dir_attrs or {}
    dir_units = str(dir_attrs.get("units", "")).lower()
    if "rad" in dir_units:
        dirs = np.degrees(dirs)
    elif "deg" not in dir_units:
        if len(dirs) >= 4 and np.max(np.abs(dirs)) <= 2.0 * math.pi + 1e-3 and np.ptp(dirs) > 0.1:
            dirs = np.degrees(dirs)

    conv = (convention or "auto").strip().lower()
    if conv == "auto":
        meta = " ".join(str(dir_attrs.get(k, "")) for k in
                        ("standard_name", "long_name", "convention", "description")).lower()
        if ("from_direction" in meta or "coming_from" in meta or "coming from" in meta
                or "from direction" in meta) and "to_direction" not in meta:
            conv = "coming_from"
        elif any(tok in meta for tok in ("trigonometric", "cartesian", "counter-clockwise", "ccw", "math")):
            conv = "cartesian"
        else:
            conv = default_convention

    if conv in ("going_to", "going-to", "to", "nautical_to"):
        from_dirs = (dirs + 180.0) % 360.0
        conv_note = "going-to -> nautical coming-from"
    elif conv in ("coming_from", "coming-from", "from", "nautical", "nautical_from"):
        from_dirs = dirs % 360.0
        conv_note = "nautical coming-from"
    elif conv in ("cartesian", "trigonometric", "math"):
        from_dirs = (270.0 - dirs) % 360.0
        conv_note = "trigonometric going-to -> nautical coming-from"
    else:
        raise ValueError(f"unknown WW3 direction convention {convention!r}; use auto, going_to, coming_from or cartesian")

    d_order = np.argsort(from_dirs)
    from_dirs = from_dirs[d_order]
    raw = raw[..., d_order]

    finite_mask = np.isfinite(raw)
    u = (efth_units or "").lower()
    if "log10" in u:
        if "1e-12" in u or "1e-012" in u:
            val = np.where(finite_mask, np.maximum(10.0 ** raw - 1e-12, 0.0), 0.0)
        else:
            val = np.where(finite_mask, np.maximum(10.0 ** raw, 0.0), 0.0)
    else:
        val = np.where(finite_mask, np.maximum(raw, 0.0), 0.0)

    if "deg" in u:
        unit_note = "m2/Hz/deg"
    else:
        val = val * (math.pi / 180.0)
        unit_note = "m2/Hz/rad -> m2/Hz/deg"
    if freq_was_rad and any(tok in u for tok in ("s2", "s^2", "rad/s", "rad s-1")):
        val = val * (2.0 * math.pi)
    return freqs, from_dirs, val, finite_mask, conv_note, unit_note


@dataclass
class WW3Spectra(Boundary):
    """WAVEWATCH III 2D wave spectra (NetCDF or ASCII transfer file) along the open sides ->
    one SWAN spectral file (.sp2) per boundary point (BOUNDSPEC SIDE .. VARIABLE FILE).

    Reads native WW3 NetCDF (station ``ww3_ounp`` or gridded 5D) and WW3 ASCII point spectra
    (``'WAVEWATCH III SPECTRA'`` from ``ww3_outp``), converts frequencies to ascending Hz,
    directions to nautical coming-from degrees, and density to m2/Hz/deg."""
    path: str
    grid: Grid
    spacing: float | None = None
    start: str | None = None
    end: str | None = None
    var: str | None = None
    convention: str = "auto"
    points: list = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @staticmethod
    def _is_ascii(path: Path) -> bool:
        suf = path.suffix.lower()
        if suf in (".nc", ".nc4", ".cdf"):
            return False
        with open(path, "rb") as f:
            head = f.read(256)
        if head.startswith((b"CDF", b"\x89HDF")):
            return False
        txt = head.decode("ascii", errors="ignore").upper()
        if "WAVEWATCH" in txt:
            return True
        if suf in (".spc", ".spec", ".txt", ".dat", ".ww3"):
            return True
        return False

    @staticmethod
    def _parse_nums(text: str) -> list[float]:
        return [float(tok.replace("D", "E").replace("d", "e")) for tok in _WW3_NUM_RE.findall(text)]

    def _read_ascii(self, path: Path):
        lines = iter(path.read_text(errors="replace").splitlines())
        hdr = None
        for line in lines:
            st = line.strip()
            if st and "WAVEWATCH" in st.upper():
                hdr = st
                break
        if hdr is None:
            raise ValueError(f"{path}: missing 'WAVEWATCH III SPECTRA' header")
        # strip leading quoted file type ('WAVEWATCH III SPECTRA') and optional trailing grid name
        tail = re.sub(r"^\s*(['\"]).*?\1", "", hdr)
        tail = re.sub(r"(['\"]).*?\1\s*$", "", tail)
        counts = [int(float(x)) for x in self._parse_nums(tail)]
        if len(counts) < 3:
            raise ValueError(f"{path}: expected nfreq ndir npts in WW3 header {hdr!r}")
        nf, nd, npts = counts[0], counts[1], counts[2]

        def read_floats(n: int) -> list[float]:
            vals: list[float] = []
            while len(vals) < n:
                try:
                    ln = next(lines)
                except StopIteration:
                    raise ValueError(f"{path}: unexpected end of file (needed {n} values, got {len(vals)})") from None
                vals.extend(self._parse_nums(ln))
            if len(vals) > n:
                raise ValueError(f"{path}: expected {n} values on block, got {len(vals)}")
            return vals

        freqs = np.array(read_floats(nf), float)
        dirs = np.array(read_floats(nd), float)

        times: list[datetime] = []
        blocks: list[np.ndarray] = []
        lons = np.zeros(npts, float)
        lats = np.zeros(npts, float)
        dpts = np.full(npts, np.nan, float)

        for line in lines:
            st = line.strip()
            if not st:
                continue
            toks = st.split()
            if len(toks) == 1 and "." in toks[0]:
                t = parse_time(toks[0])
            elif len(toks) >= 2 and toks[0].isdigit() and toks[1].isdigit():
                t = datetime.strptime(f"{toks[0]}{toks[1].zfill(6)}", "%Y%m%d%H%M%S")
            else:
                raise ValueError(f"{path}: expected WW3 timestamp line, got {st!r}")
            times.append(t)
            step_pts = np.empty((npts, nf, nd), float)
            for p in range(npts):
                meta = ""
                while not meta:
                    try:
                        meta = next(lines).strip()
                    except StopIteration:
                        raise ValueError(f"{path}: unexpected EOF reading station metadata") from None
                # Remove quoted station name before parsing numbers
                rest = re.sub(r"^\s*(['\"]).*?\1", "", meta)
                nums = self._parse_nums(rest)
                if len(nums) < 2:
                    raise ValueError(f"{path}: expected lat/lon in station line {meta!r}")
                # ww3_outp writes PTLOC(2,J)=lat first, PTLOC(1,J)=lon second
                lats[p], lons[p] = nums[0], nums[1]
                if len(nums) >= 3:
                    dpts[p] = nums[2]
                vals = np.array(read_floats(nf * nd), float)
                # Fortran write order: ((E(ik, ith), ik=1, nk), ith=1, nth)
                step_pts[p] = vals.reshape(nd, nf).T
            blocks.append(step_pts)

        if not times:
            raise ValueError(f"{path}: no time records found in WW3 ASCII file")
        raw = np.stack(blocks, axis=0)
        return np.array(times, dtype=object), lons, lats, freqs, dirs, raw, "", {}, "m2 s rad-1", True, dpts

    def _read_netcdf(self, path: Path):
        try:
            import xarray as xr
        except ImportError as e:
            raise ImportError('reading WW3 NetCDF spectra needs xarray and netCDF4: pip install "swan-agent[era5]"') from e

        with xr.open_dataset(path) as ds:
            vname = self.var or next((v for v in WW3_SPEC_NAMES if v in ds.data_vars), None)
            if vname is None or vname not in ds.data_vars:
                raise ValueError(f"{path}: no 2D wave spectrum variable (looked for {self.var or WW3_SPEC_NAMES}) "
                                 f"in {list(ds.data_vars)}")
            da = ds[vname]
            fn = next((d for d in ("frequency", "freq", "f") if d in da.dims), None)
            dn = next((d for d in ("direction", "dir", "theta") if d in da.dims), None)
            if fn is None or dn is None:
                raise ValueError(f"{path}:{vname} needs frequency and direction dims, has {da.dims}")
            tn = next((d for d in ("time", "valid_time") if d in da.dims), None)
            rem = [d for d in da.dims if d not in (tn, fn, dn)]

            if tn is not None:
                da = da.sortby(tn)
                times_all = [parse_time(v) for v in da[tn].values]
                if len(times_all) == 1 and self.start is None and self.end is None:
                    da = da.isel({tn: 0})
                    times = None
                    tn_active = None
                elif self.start is None and self.end is None:
                    raise ValueError(f"{path}: time-varying WW3 spectra need a time block (time-varying run)")
                else:
                    if len(times_all) < 2:
                        raise ValueError(f"{path}: time-varying run needs at least 2 time steps in WW3 file")
                    t0 = parse_time(self.start) if self.start else times_all[0]
                    t1 = parse_time(self.end) if self.end else times_all[-1]
                    if times_all[0] > t0 or times_all[-1] < t1:
                        raise ValueError(f"WW3 spectra {times_all[0]} .. {times_all[-1]} do not cover the run "
                                         f"{self.start} .. {self.end}")
                    tv = np.array([t.timestamp() for t in times_all])
                    i0 = max(0, int(np.searchsorted(tv, t0.timestamp(), "right")) - 1)
                    i1 = min(len(tv), int(np.searchsorted(tv, t1.timestamp(), "left")) + 1)
                    da = da.isel({tn: slice(i0, i1)})
                    times = np.array(times_all[i0:i1], dtype=object)
                    tn_active = tn
            else:
                if self.start is not None or self.end is not None:
                    raise ValueError(f"{path}: WW3 spectra file has no time axis for a time-varying run")
                times = None
                tn_active = None

            def _coord(names):
                for nm in names:
                    if nm in ds.coords:
                        return nm, ds.coords[nm]
                    if nm in ds.data_vars:
                        return nm, ds.data_vars[nm]
                return None, None

            def _is_deg(c_name, c_da):
                u = str((c_da.attrs if c_da is not None else {}).get("units", "")).lower()
                if "deg" in u or c_name in ("lon", "longitude", "lat", "latitude"):
                    return True
                return False

            if len(rem) == 1:
                sn = rem[0]
                order = (tn_active, sn, fn, dn) if tn_active else (sn, fn, dn)
                da = da.transpose(*order).load()
                raw = da.values
                xname, xda = _coord(("longitude", "lon", "x"))
                yname, yda = _coord(("latitude", "lat", "y"))
                if xda is None or yda is None:
                    raise ValueError(f"{path}: station WW3 file needs longitude/latitude (or x/y) coordinates")
                if tn and tn in xda.dims:
                    xda = _first_valid_along(xda, tn)
                if tn and tn in yda.dims:
                    yda = _first_valid_along(yda, tn)
                lons = np.asarray(xda.values, float).reshape(-1)
                lats = np.asarray(yda.values, float).reshape(-1)
                is_sph = _is_deg(xname, xda) or _is_deg(yname, yda)
                if not is_sph:
                    if "km" in str(xda.attrs.get("units", "")).lower():
                        lons = lons * 1000.0
                    if "km" in str(yda.attrs.get("units", "")).lower():
                        lats = lats * 1000.0
            elif len(rem) == 2:
                xn = next((d for d in ("lon", "longitude", "x") if d in rem), None)
                yn = next((d for d in ("lat", "latitude", "y") if d in rem), None)
                if xn is None or yn is None:
                    raise ValueError(f"{path}:{vname} spatial dims must be lon/lat or x/y, got {rem}")
                order = (tn_active, yn, xn, fn, dn) if tn_active else (yn, xn, fn, dn)
                da = da.transpose(*order).load()
                xs = np.asarray(da[xn].values, float)
                ys = np.asarray(da[yn].values, float)
                LON, LAT = np.meshgrid(xs, ys)
                lons = LON.ravel()
                lats = LAT.ravel()
                raw = da.values.reshape((*((da.sizes[tn_active],) if tn_active else ()), len(lons), da.sizes[fn], da.sizes[dn]))
                is_sph = _is_deg(xn, da[xn]) or _is_deg(yn, da[yn])
            elif len(rem) == 0:
                order = (tn_active, fn, dn) if tn_active else (fn, dn)
                da = da.transpose(*order).load()
                raw = da.values[:, None, :, :] if tn_active else da.values[None, :, :]
                xname, xda = _coord(("longitude", "lon", "x"))
                yname, yda = _coord(("latitude", "lat", "y"))
                if xda is not None and yda is not None:
                    if tn and tn in xda.dims:
                        xda = xda.isel({tn: 0})
                    if tn and tn in yda.dims:
                        yda = yda.isel({tn: 0})
                    lons = np.array([float(np.asarray(xda.values).ravel()[0])])
                    lats = np.array([float(np.asarray(yda.values).ravel()[0])])
                    is_sph = _is_deg(xname, xda) or _is_deg(yname, yda)
                else:
                    lons = np.array([self.grid.x0 + self.grid.lx / 2.0])
                    lats = np.array([self.grid.y0 + self.grid.ly / 2.0])
                    is_sph = True
            else:
                raise ValueError(f"{path}:{vname} has unsupported dims {da.dims}")

            freqs = np.asarray(da[fn].values, float)
            dirs = np.asarray(da[dn].values, float)
            freq_units = str(da[fn].attrs.get("units", ""))
            dir_attrs = dict(da[dn].attrs)
            efth_units = str(da.attrs.get("units", ""))
        return times, lons, lats, freqs, dirs, raw, freq_units, dir_attrs, efth_units, is_sph, None

    def load(self):
        if getattr(self, "_loaded", False):
            return self
        path = Path(self.path)
        if not path.exists():
            raise FileNotFoundError(f"WW3 spectra file not found: {path}")
        if self._is_ascii(path):
            times, lons, lats, freqs, dirs, raw, freq_units, dir_attrs, efth_units, is_sph, dpts = self._read_ascii(path)
            if self.start is None and self.end is None:
                if len(times) == 1:
                    times = None
                    raw = raw[0]
                else:
                    raise ValueError(f"{path}: time-varying WW3 spectra need a time block (time-varying run)")
            else:
                if len(times) < 2:
                    raise ValueError(f"{path}: time-varying run needs at least 2 time steps in WW3 file")
                t0 = parse_time(self.start) if self.start else times[0]
                t1 = parse_time(self.end) if self.end else times[-1]
                if times[0] > t0 or times[-1] < t1:
                    raise ValueError(f"WW3 spectra {times[0]} .. {times[-1]} do not cover the run "
                                     f"{self.start} .. {self.end}")
                tv = np.array([t.timestamp() for t in times])
                i0 = max(0, int(np.searchsorted(tv, t0.timestamp(), "right")) - 1)
                i1 = min(len(tv), int(np.searchsorted(tv, t1.timestamp(), "left")) + 1)
                times = times[i0:i1]
                raw = raw[i0:i1]
        else:
            times, lons, lats, freqs, dirs, raw, freq_units, dir_attrs, efth_units, is_sph, dpts = self._read_netcdf(path)

        freqs, from_dirs, efth, finite_mask, conv_note, unit_note = _normalize_ww3_spectra(
            freqs, dirs, raw, freq_units=freq_units, dir_attrs=dir_attrs,
            efth_units=efth_units, convention=self.convention, default_convention="going_to"
        )
        timed = times is not None
        axes = (0, 2, 3) if timed else (1, 2)
        nonzero = (efth > 0).any(axis=axes)
        finite_pts = finite_mask.any(axis=axes) & np.isfinite(lons) & np.isfinite(lats)
        if dpts is not None and np.isfinite(dpts).any():
            finite_pts = finite_pts & np.where(np.isfinite(dpts), dpts > 0, True)
        wet = (nonzero & finite_pts) if (nonzero & finite_pts).any() else finite_pts
        if not wet.any():
            raise ValueError(f"{path}: no wet WW3 spectra points found")

        if is_sph:
            g = self.grid
            if g.x0 >= 180.0 or g.x0 + g.lx > 180.0:
                lons = lons % 360.0
            else:
                lons = ((lons + 180.0) % 360.0) - 180.0

        self._times = times
        self._lon = lons
        self._lat = lats
        self._freqs = freqs
        self._dirs = from_dirs
        self._efth = efth
        self._wet = wet
        self.is_spherical = is_sph
        t_desc = f"{len(times)} times" if timed else "stationary"
        self.notes = [
            f"boundary waves: WW3 2D spectra from {path.name} ({int(wet.sum())} wet point(s), "
            f"{t_desc}, {len(freqs)}x{len(from_dirs)} bins; {conv_note}; {unit_note})"
        ]
        self._loaded = True
        return self

    def _nearest(self, x: float, y: float) -> int:
        self.load()
        if self.is_spherical:
            dlon = ((self._lon - x + 180.0) % 360.0) - 180.0
        else:
            dlon = self._lon - x
        dlat = self._lat - y
        d2 = np.where(self._wet, dlon ** 2 + dlat ** 2, np.inf)
        return int(np.argmin(d2))

    def mean_dir(self) -> float:
        """Hs^2-weighted mean wave direction (nautical, coming-from) at the WW3 point nearest domain centre."""
        self.load()
        g = self.grid
        idx = self._nearest(g.x0 + g.lx / 2.0, g.y0 + g.ly / 2.0)
        if self._times is not None:
            p = _integrate_ww3(self._efth[:, idx], self._freqs, self._dirs)
            return circular_mean(p["dir"], p["hs"] ** 2)
        p = _integrate_ww3(self._efth[idx], self._freqs, self._dirs)
        return float(p["dir"])

    def conditions(self, sides, folder, stem):
        self.load()
        g = self.grid
        if getattr(g, "angle", 0):
            raise ValueError("WW3 boundary spectra need an unrotated grid (angle 0)")
        spacing = self.spacing if self.spacing is not None else (0.25 if self.is_spherical else max(g.lx, g.ly))
        if spacing <= 0:
            raise ValueError("waves.spacing must be positive")
        corners = {
            "S": ((g.x0, g.y0), (1, 0), g.lx), "E": ((g.x0 + g.lx, g.y0), (0, 1), g.ly),
            "N": ((g.x0 + g.lx, g.y0 + g.ly), (-1, 0), g.lx), "W": ((g.x0, g.y0 + g.ly), (0, -1), g.ly)}
        conds, self.points = [], []
        for s in sides:
            (x0, y0), (ex, ey), L = corners[s]
            n = max(1, int(round(L / spacing)))
            items = []
            for k in range(n + 1):
                ln = L * k / n
                x, y = x0 + ex * ln, y0 + ey * ln
                idx = self._nearest(x, y)
                px, py = float(self._lon[idx]), float(self._lat[idx])
                fname = f"{stem}_{s}{k:02d}.sp2"
                e_pt = self._efth[:, idx] if self._times is not None else self._efth[idx]
                write_sp2(Path(folder) / fname, self._times, px, py, self._freqs, self._dirs, e_pt,
                          spherical=self.is_spherical, source="WAVEWATCH III 2D wave spectra")
                items.append({"len": round(ln, 6), "file": fname, "seq": 1})
                self.points.append({"side": s, "len": ln, "x": x, "y": y,
                                    "ww3": {"lon": px, "lat": py}})
            conds.append({"side": s, "direction": "ccw", "variable": items})
        return {"shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
                "conditions": conds}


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


GEBCO_ELEV_NAMES = ("elevation", "z", "elev", "topo", "Band1", "bathymetry")
GEBCO_TID_NAMES = ("tid", "TID", "source_type", "type_identifier")
GEBCO_TID_LABELS = {
    0: "land",
    10: "singlebeam",
    11: "multibeam",
    12: "seismic",
    13: "isolated sounding",
    14: "ENC sounding",
    15: "lidar",
    16: "optical",
    17: "direct (mixed)",
    40: "predicted (satellite gravity)",
    41: "interpolated",
    42: "chart contours",
    43: "ENC contours",
    44: "multi-source constrained",
    45: "flight gravity",
    46: "iceberg draft",
    47: "Argo float",
    48: "animal logger",
    70: "pre-generated grid",
    71: "unknown",
    72: "steering points",
}
GEBCO_DIRECT_TIDS = {10, 11, 12, 13, 14, 15, 16, 17}
GEBCO_INDIRECT_TIDS = {40, 41, 42, 43, 44, 45, 46, 47, 48, 70, 72}


def _nearest_index(axis: np.ndarray, vals) -> np.ndarray:
    v = np.asarray(vals, float)
    idx = np.searchsorted(axis, v)
    i0 = np.clip(idx - 1, 0, len(axis) - 1)
    i1 = np.clip(idx, 0, len(axis) - 1)
    return np.where(np.abs(axis[i0] - v) <= np.abs(axis[i1] - v), i0, i1)


def _crop_lonlat_da(da, path: str | Path, bbox: tuple[float, float, float, float] | None,
                    pad_cells: int = 3, stride: int = 1):
    """Crop a 2D lon/lat DataArray to bbox (if given) without loading the global grid,
    handling descending coordinates and 0..360 vs -180..180 longitude wrapping."""
    xn = next((d for d in ("lon", "longitude", "x") if d in da.dims), None)
    yn = next((d for d in ("lat", "latitude", "y") if d in da.dims), None)
    if xn is None or yn is None:
        raise ValueError(f"{path}:{da.name} needs dims lon/lat (or longitude/latitude or x/y), has {da.dims}")
    for d in list(da.dims):
        if d not in (xn, yn) and da.sizes[d] == 1:
            da = da.isel({d: 0}, drop=True)
    if da.ndim != 2:
        raise ValueError(f"{path}:{da.name} must be 2D, has dims {da.dims}")
    da = da.transpose(yn, xn)
    xs = np.asarray(da[xn].values, float)
    ys = np.asarray(da[yn].values, float)
    if len(xs) < 2 or len(ys) < 2:
        raise ValueError(f"{path}: grid needs at least 2x2 points")

    if bbox is not None:
        lon0, lat0, lon1, lat1 = bbox
        if lon0 < 0 and xs.min() >= 0 and xs.max() > 180:
            xs_use = ((xs + 180.0) % 360.0) - 180.0
        elif lon1 > 180 and xs.max() <= 180:
            xs_use = xs % 360.0
        else:
            xs_use = xs
        dx = abs(float(np.median(np.diff(np.sort(xs_use)))))
        dy = abs(float(np.median(np.diff(np.sort(ys)))))
        xmin, xmax = float(np.min(xs_use)), float(np.max(xs_use))
        ymin, ymax = float(np.min(ys)), float(np.max(ys))
        if xmin > lon0 + 0.51 * dx or xmax < lon1 - 0.51 * dx or ymin > lat0 + 0.51 * dy or ymax < lat1 - 0.51 * dy:
            raise ValueError(f"{path} ({xmin:g}..{xmax:g}, {ymin:g}..{ymax:g}) does not cover the domain "
                             f"({lon0:g}..{lon1:g}, {lat0:g}..{lat1:g})")
        pad_x = max(pad_cells * stride * dx, 0.0)
        pad_y = max(pad_cells * stride * dy, 0.0)
        ix = np.nonzero((xs_use >= lon0 - pad_x) & (xs_use <= lon1 + pad_x))[0]
        iy = np.nonzero((ys >= lat0 - pad_y) & (ys <= lat1 + pad_y))[0]
        if len(ix) < 2 or len(iy) < 2:
            raise ValueError(f"{path}: cropped subset around domain is smaller than 2x2 cells")
        x_sel = slice(int(ix[0]), int(ix[-1]) + 1) if np.all(np.diff(ix) == 1) else ix
        y_sel = slice(int(iy[0]), int(iy[-1]) + 1) if np.all(np.diff(iy) == 1) else iy
        da = da.isel({xn: x_sel, yn: y_sel}).assign_coords({xn: xs_use[ix]}).load()
    else:
        da = da.load()
    da = da.sortby(yn).sortby(xn)
    return np.asarray(da[xn].values, float), np.asarray(da[yn].values, float), np.asarray(da.values, float)


class GEBCO(ElevationGrid):
    """GEBCO NetCDF elevation grid -> SWAN positive-down bottom file.

    Lazily crops to the domain bounding box, handles descending/wrapped coordinates,
    converts elevation (positive up) to SWAN depth (positive down, ``depth = -elevation``),
    and optionally summarizes GEBCO Type Identifier (TID) source codes when a TID file or
    variable is provided."""

    def __init__(self, path: str | Path | None = None, grid: Grid | None = None, stride: int = 1,
                 var: str | None = None, tid: str | Path | bool | None = None, tid_var: str | None = None,
                 bbox: tuple[float, float, float, float] | None = None):
        if path is None:
            raise ValueError("GEBCO bathymetry requires a path to a GEBCO netCDF file")
        if int(stride) < 1:
            raise ValueError(f"GEBCO stride must be >= 1, got {stride}")
        self.path = str(path)
        self.grid = grid
        self.stride = int(stride)
        self.var = var
        self.tid = tid
        self.tid_var = tid_var
        self.bbox = bbox
        self.source = str(path)
        self.notes: list[str] = []
        self.tid_summary: dict | None = None
        self._loaded = False
        self.lon = np.array([], float)
        self.lat = np.array([], float)
        self.elev = np.empty((0, 0), float)

    def _target_bbox(self, grid: Grid | None) -> tuple[float, float, float, float] | None:
        if self.bbox is not None:
            return tuple(float(v) for v in self.bbox)
        g = grid or self.grid
        if g is not None:
            ox, oy, sx, sy = _cover_box(g, pad=0.0)
            return ox, oy, ox + sx, oy + sy
        return None

    def load(self, grid: Grid | None = None):
        if self._loaded:
            return self
        try:
            import xarray as xr
        except ImportError as e:
            raise ImportError('GEBCO NetCDF bathymetry needs xarray and netCDF4: pip install "swan-agent[era5]"') from e

        path = Path(self.path)
        if not path.exists():
            raise FileNotFoundError(f"GEBCO file not found: {path}")

        bbox = self._target_bbox(grid)
        g = grid or self.grid
        pad_cells = 3
        with xr.open_dataset(path) as ds:
            vname = self.var or next((v for v in GEBCO_ELEV_NAMES if v in ds.data_vars), None)
            if vname is None or vname not in ds.data_vars:
                raise ValueError(f"{path}: no elevation variable (looked for {self.var or GEBCO_ELEV_NAMES}) "
                                 f"in {list(ds.data_vars)}")
            da = ds[vname]
            if g is not None:
                xn = next((d for d in ("lon", "longitude", "x") if d in da.dims), None)
                yn = next((d for d in ("lat", "latitude", "y") if d in da.dims), None)
                if xn and yn and len(da[xn]) >= 2 and len(da[yn]) >= 2:
                    dx_s = abs(float(np.median(np.diff(np.sort(da[xn].values.astype(float))))))
                    dy_s = abs(float(np.median(np.diff(np.sort(da[yn].values.astype(float))))))
                    if dx_s > 0 and dy_s > 0:
                        pad_cells = max(3, int(math.ceil(2.0 * max(g.dx / dx_s, g.dy / dy_s))) + 1)
            lon, lat, elev = _crop_lonlat_da(da, path, bbox, pad_cells=pad_cells, stride=self.stride)

            tid_arr = None
            tid_src = None
            if self.tid or self.tid_var:
                if isinstance(self.tid, (str, Path)):
                    tpath = Path(self.tid)
                    if not tpath.exists():
                        raise FileNotFoundError(f"GEBCO TID file not found: {tpath}")
                    with xr.open_dataset(tpath) as tds:
                        tvar = self.tid_var or next((v for v in GEBCO_TID_NAMES if v in tds.data_vars), None)
                        if tvar is None and len(tds.data_vars) == 1:
                            tvar = next(iter(tds.data_vars))
                        if tvar is None or tvar not in tds.data_vars:
                            raise ValueError(f"{tpath}: no TID variable (looked for {self.tid_var or GEBCO_TID_NAMES}) "
                                             f"in {list(tds.data_vars)}")
                        _, _, tid_arr = _crop_lonlat_da(tds[tvar], tpath, bbox, pad_cells=pad_cells, stride=self.stride)
                    tid_src = tpath.name
                else:
                    tvar = self.tid_var or next((v for v in GEBCO_TID_NAMES if v in ds.data_vars), None)
                    if tvar is None or tvar not in ds.data_vars:
                        raise ValueError(f"{path}: no TID variable (looked for {self.tid_var or GEBCO_TID_NAMES}) "
                                         f"in {list(ds.data_vars)}")
                    _, _, tid_arr = _crop_lonlat_da(ds[tvar], path, bbox, pad_cells=pad_cells, stride=self.stride)
                    tid_src = path.name

        if len(lon[::self.stride]) < 2 or len(lat[::self.stride]) < 2:
            raise ValueError(f"{path}: stride {self.stride} leaves fewer than 2x2 points")

        self.lon = lon
        self.lat = lat
        self.elev = elev
        dx_m = abs(float(np.mean(np.diff(lon[::self.stride])))) * 111_320.0 * math.cos(math.radians(float(np.mean(lat))))
        self.notes = [
            f"GEBCO bathymetry from {path.name} ({len(lon[::self.stride])}x{len(lat[::self.stride])} cells, "
            f"~{dx_m:.0f} m, elevation -> positive-down depth)"
        ]
        self.tid_summary = None
        if tid_arr is not None:
            t_sub = tid_arr[::self.stride, ::self.stride]
            valid = t_sub[np.isfinite(t_sub)]
            if valid.size:
                codes, cnts = np.unique(np.rint(valid).astype(int), return_counts=True)
                total = int(cnts.sum())
                counts = {int(k): int(c) for k, c in zip(codes, cnts)}
                land = counts.get(0, 0)
                sea = total - land
                direct = sum(c for k, c in counts.items() if k in GEBCO_DIRECT_TIDS)
                indirect = sum(c for k, c in counts.items() if k in GEBCO_INDIRECT_TIDS)
                unknown = sum(c for k, c in counts.items() if k not in GEBCO_DIRECT_TIDS
                              and k not in GEBCO_INDIRECT_TIDS and k != 0)
                by_code = {
                    int(k): {
                        "label": GEBCO_TID_LABELS.get(int(k), f"TID {int(k)}"),
                        "count": int(c),
                        "pct": 100.0 * c / total,
                    }
                    for k, c in sorted(counts.items(), key=lambda kv: -kv[1])
                }
                direct_sea_pct = (100.0 * direct / sea) if sea else 0.0
                indirect_sea_pct = (100.0 * indirect / sea) if sea else 0.0
                self.tid_summary = {
                    "total": total,
                    "sea_cells": sea,
                    "land_cells": land,
                    "direct_cells": direct,
                    "indirect_cells": indirect,
                    "unknown_cells": unknown,
                    "direct_sea_pct": direct_sea_pct,
                    "indirect_sea_pct": indirect_sea_pct,
                    "counts": counts,
                    "by_code": by_code,
                }
                top = ", ".join(f"{k} ({info['label']}) {info['pct']:.1f}%" for k, info in list(by_code.items())[:4])
                if sea:
                    msg = (f"GEBCO TID ({tid_src}, {total} cells, {sea} sea): "
                           f"{direct_sea_pct:.1f}% of sea cells from direct soundings, "
                           f"{indirect_sea_pct:.1f}% indirect/interpolated ({top})")
                else:
                    msg = f"GEBCO TID ({tid_src}, {total} cells, all land): {top}"
                self.notes.append(msg)
        self._loaded = True
        return self

    def write(self, grid, folder, stem):
        self.load(grid)
        return super().write(grid, folder, stem)

    def depth_at(self, x, y):
        self.load(self.grid)
        i = _nearest_index(self.lat, y)
        j = _nearest_index(self.lon, x)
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
