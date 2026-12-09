"""Tide and storm surge water levels from the GTSM reanalysis (Copernicus CDS).

The Global Tide and Surge Model (GTSM v3, Deltares) forced with ERA5 winds and pressure
is published on the Copernicus Climate Data Store as ``sis-water-level-change-timeseries-
cmip6``, experiment ``reanalysis``, version ``v3``: 1950 to 2024, at about 43 000 output
points (0.1 deg along coasts, coarser offshore). Variables:

  total_water_level      tide + surge + mean sea level (incl. sea-level rise), m
  storm_surge_residual   surge: total minus tide-only run, m
  tidal_elevation        astronomical tide, m
  mean_sea_level         annual mean sea level, m

relative to mean sea level of 1986-2005. ``temporal_aggregation`` is ``hourly``,
``10_min`` or ``daily_maximum``. A request is one variable list for months of one year;
the CDS delivers a zip of monthly netCDF files of the whole globe (hourly: ~130 MB per
variable and month), with no area cut. This module keeps only the stations inside a box
and writes one small ``.npz`` per request into a folder; the downloads are deleted.

The download is resumable like the ERA5 spectra (era5spec.cds_jobs): finished parts are
skipped, CDS jobs of the same account with the same request are picked up again, and
StillQueued is raised after ``max_wait_min`` so a rerun continues.

  python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg hourly \\
      --months 2024-03 2017-11 -o data/gtsm
  python -m swanagent.fetch gtsm --bbox 105.8 -7.7 106.9 -6.8 --agg daily_maximum \\
      --start 1979 --end 2024 --vars total_water_level,storm_surge_residual -o data/gtsm
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np

DATASET = "sis-water-level-change-timeseries-cmip6"
AGGS = ("hourly", "10_min", "daily_maximum")
VARIABLES = ("total_water_level", "storm_surge_residual", "tidal_elevation", "mean_sea_level")
# short names used in the .npz parts and in the netCDF files of the CDS
SHORT = {"total_water_level": "total", "storm_surge_residual": "surge", "tidal_elevation": "tide",
         "mean_sea_level": "msl"}
NC_NAMES = {"waterlevel": "total", "surge": "surge", "tide": "tide", "sea_level": "msl",
            "mean_sea_level": "msl", "msl": "msl"}
FIRST_YEAR, LAST_YEAR = 1950, 2024


def cds_request(variables, agg: str, year: int, months) -> dict:
    return {"variable": list(variables), "experiment": "reanalysis", "temporal_aggregation": [agg],
            "year": [str(int(year))], "month": [f"{int(m):02d}" for m in months], "version": ["v3"]}


def _canon(req: dict) -> tuple:
    out = []
    for k in ("variable", "experiment", "temporal_aggregation", "year", "month", "version"):
        v = req.get(k, "")
        v = v if isinstance(v, (list, tuple)) else [v]
        v = sorted(f"{int(x):02d}" if k == "month" else str(x) for x in v)
        out.append((k, tuple(v)))
    return tuple(out)


def plan(agg: str, start=None, end=None, months=None, variables=("total_water_level", "storm_surge_residual")):
    """Requests and part names: one request per month for 10_min/hourly, one per year for
    daily maxima. ``months`` = ["YYYY-MM", ...] (any order, repeats ignored), else every
    month of the years ``start``..``end``."""
    if agg not in AGGS:
        raise ValueError(f"agg must be one of {AGGS}")
    if months:
        ym = sorted({(int(s[:4]), int(s[5:7])) for s in months})
    else:
        ym = [(y, m) for y in range(int(start), int(end) + 1) for m in range(1, 13)]
    bad = [y for y, _ in ym if not FIRST_YEAR <= y <= LAST_YEAR]
    if bad:
        raise ValueError(f"GTSM reanalysis v3 covers {FIRST_YEAR}-{LAST_YEAR}, not {sorted(set(bad))}")
    tag = "dmax" if agg == "daily_maximum" else agg
    reqs, names = [], []
    if agg == "daily_maximum":
        for y in sorted({y for y, _ in ym}):
            ms = [m for yy, m in ym if yy == y]
            reqs.append(cds_request(variables, agg, y, ms))
            names.append(f"{tag}_{y}" + ("" if len(ms) == 12 else "_" + "-".join(f"{m:02d}" for m in ms)))
    else:
        for y, m in ym:
            reqs.append(cds_request(variables, agg, y, [m]))
            names.append(f"{tag}_{y}{m:02d}")
    return reqs, names


def _open_files(download: Path, tmpdir: Path):
    """netCDF files of a CDS download (a zip of netCDF files, or one netCDF file)."""
    if zipfile.is_zipfile(download):
        with zipfile.ZipFile(download) as z:
            names = [n for n in z.namelist() if n.endswith(".nc")]
            z.extractall(tmpdir, names)
        return sorted(tmpdir / n for n in names)
    return [download]


def extract(download, bbox, part, log=print):
    """Keep the stations inside ``bbox`` (lon0, lat0, lon1, lat1) of a CDS download and
    write them to ``part`` (.npz: time, lon, lat, station, one array (time, station) per
    variable). Variables from separate files are joined on time."""
    import shutil
    import tempfile
    import xarray as xr
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    tmp = Path(tempfile.mkdtemp(prefix="gtsm_"))
    try:
        files = _open_files(Path(download), tmp)
        if not files:
            raise RuntimeError(f"no netCDF file in the CDS download {download}")
        series: dict[str, list] = {}
        times: dict[str, list] = {}
        sel = lon = lat = None
        for f in files:
            with xr.open_dataset(f) as ds:
                xs = ds["station_x_coordinate"].values
                ys = ds["station_y_coordinate"].values
                if sel is None:
                    xw = np.where(xs > 180, xs - 360, xs)
                    sel = np.flatnonzero((xw >= lon0) & (xw <= lon1) & (ys >= lat0) & (ys <= lat1))
                    if not len(sel):
                        raise RuntimeError(f"no GTSM station inside {bbox}")
                    lon, lat = xw[sel].astype(float), ys[sel].astype(float)
                sdim = ds["station_x_coordinate"].dims[0]
                for name, da in ds.data_vars.items():
                    if name.startswith("station_") or sdim not in da.dims or "time" not in da.dims:
                        continue
                    key = NC_NAMES.get(name, name)
                    v = da.isel({sdim: sel}).transpose("time", sdim).values.astype(np.float32)
                    series.setdefault(key, []).append(v)
                    times.setdefault(key, []).append(ds["time"].values.astype("datetime64[m]"))
        if not series:
            raise RuntimeError(f"no water level variable in {[f.name for f in files]}")
        out = {}
        tref = None
        for key in series:
            t = np.concatenate(times[key]); v = np.concatenate(series[key])
            o = np.argsort(t, kind="stable")
            t, v = t[o], v[o]
            if tref is None:
                tref = t
            elif len(t) != len(tref) or np.any(t != tref):        # join on the first variable's times
                ix = np.searchsorted(t, tref).clip(0, len(t) - 1)
                v = np.where((t[ix] == tref)[:, None], v[ix], np.nan)
            out[key] = v
        part = Path(part)
        part.parent.mkdir(parents=True, exist_ok=True)
        tmpf = part.with_name(part.stem + ".tmp.npz")
        np.savez_compressed(tmpf, time=tref, lon=lon, lat=lat, station=sel, **out)
        tmpf.rename(part)
        log(f"  {part.name}: {len(tref)} times, {len(sel)} stations, {', '.join(out)}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return part


def fetch_gtsm(bbox, out, agg: str = "hourly", start=None, end=None, months=None,
               variables=("total_water_level", "storm_surge_residual"), log=print,
               max_wait_min: float = 320, max_queued: int = 2, poll_s: int = 60, client=None):
    """Download GTSM reanalysis water levels for the stations inside ``bbox`` into the
    folder ``out`` (one ``<agg>_<year>[<month>].npz`` per request). Resumable."""
    from .era5spec import cds_jobs
    bad = [v for v in variables if v not in VARIABLES]
    if bad:
        raise ValueError(f"unknown GTSM variables {bad}; use {VARIABLES}")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    reqs, names = plan(agg, start, end, months, variables)
    parts = [out / f"{n}.npz" for n in names]
    log(f"CDS {DATASET} (GTSM reanalysis v3): {len(reqs)} request(s), {agg}, {', '.join(variables)}; "
        f"{sum(p.exists() for p in parts)} already here")

    def finish(tmp, part):
        try:
            extract(tmp, bbox, part, log=log)
        finally:
            Path(tmp).unlink(missing_ok=True)

    cds_jobs(DATASET, reqs, parts, names, canon=_canon, client=client, log=log, max_wait_min=max_wait_min,
             max_queued=max_queued, poll_s=poll_s, finish=finish)
    return out


# --------------------------------------------------------------------------- reading

def load(folder, lon: float, lat: float, agg: str = "hourly", max_km: float = 30.0):
    """Time series at the GTSM station nearest to (lon, lat) from the parts in ``folder``.
    Returns (time datetime64[m], {short var: array}, station info dict)."""
    tag = "dmax" if agg == "daily_maximum" else agg
    files = sorted(Path(folder).glob(f"{tag}_*.npz"))
    files = [f for f in files if not f.name.endswith(".tmp.npz")]
    if not files:
        raise FileNotFoundError(f"no GTSM {agg} parts ({tag}_*.npz) in {folder}")
    t, vals, info = [], {}, None
    for f in files:
        d = np.load(f)
        if info is None:
            dist = _km(lon, lat, d["lon"], d["lat"])
            j = int(np.argmin(dist))
            if dist[j] > max_km:
                raise ValueError(f"nearest GTSM station is {dist[j]:.0f} km from {lon}, {lat}")
            sid = int(d["station"][j])
            info = {"station": sid, "lon": float(d["lon"][j]), "lat": float(d["lat"][j]), "km": float(dist[j])}
        j = int(np.flatnonzero(d["station"] == info["station"])[0])
        t.append(d["time"])
        for k in d.files:
            if k not in ("time", "lon", "lat", "station"):
                vals.setdefault(k, []).append(d[k][:, j].astype(float))
    t = np.concatenate(t)
    o = np.argsort(t, kind="stable")
    t = t[o]
    vals = {k: np.concatenate(v)[o] for k, v in vals.items()}
    keep = np.r_[True, np.diff(t.astype("int64")) > 0]
    return t[keep], {k: v[keep] for k, v in vals.items()}, info


def stations(folder, agg: str = "hourly"):
    """lon, lat, station id of the stations kept in the first part of ``folder``."""
    tag = "dmax" if agg == "daily_maximum" else agg
    f = sorted(Path(folder).glob(f"{tag}_*.npz"))[0]
    d = np.load(f)
    return d["lon"], d["lat"], d["station"]


def _km(lon0, lat0, lon, lat):
    r = 6371.0
    p0, p = np.radians(lat0), np.radians(lat)
    a = np.sin((p - p0) / 2) ** 2 + np.cos(p0) * np.cos(p) * np.sin(np.radians(np.asarray(lon) - lon0) / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))
