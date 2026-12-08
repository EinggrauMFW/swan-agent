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

from dataclasses import dataclass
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
    """Placeholder for step 2: ERA5 u10/v10 on a regular grid -> INPGRID WIND + READINP (nonstationary)."""
    def spec(self, folder, stem):
        raise NotImplementedError("ERA5 wind is planned for step 2")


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
    import pandas as pd
    return pd.Timestamp(t).strftime("%Y%m%d.%H%M%S")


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

    def conditions(self, sides, folder, stem):
        import xarray as xr
        ds = xr.open_dataset(self.path).sel(time=slice(self.start, self.end))
        g = self.grid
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
