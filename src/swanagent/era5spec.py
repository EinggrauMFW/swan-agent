"""ERA5 2D wave spectra -> SWAN spectral files (.sp2) for the boundary.

ERA5 archives the full wave spectrum as parameter 251 (``d2fd``, "2D wave spectra
(single)") of the ``reanalysis-era5-complete`` dataset: 30 frequencies x 24 directions per
grid cell and hour. How ECMWF stores it (https://www.ecmwf.int/en/forecasts/documentation-and-support/2d-wave-spectra):

* values are log10 of the variance density in m2 s rad-1 (m2/Hz/rad); components below a
  threshold, and all land cells, are "missing", which means 0;
* frequencies f(n) = 0.03453 * 1.1**(n-1) Hz, n = 1..30;
* directions are bin centres 7.5, 22.5, ..., 352.5 degrees, clockwise from north, and give
  the direction the waves travel TO (oceanographic convention), the opposite of the
  "coming from" convention of mean wave direction and of SWAN's NAUTICAL directions.

This module reads the GRIB that the CDS delivers (with cfgrib) or a netCDF conversion of it,
converts to m2/Hz/degree on nautical "coming from" directions, and writes one SWAN
spectral file per boundary point for ``BOUNDSPEC SIDE .. VARIABLE FILE``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ERA5_F1 = 0.03453
ERA5_NFREQ = 30
ERA5_NDIR = 24


def era5_frequencies(n: int = ERA5_NFREQ, f1: float = ERA5_F1) -> np.ndarray:
    return f1 * 1.1 ** np.arange(n)


def era5_directions(n: int = ERA5_NDIR) -> np.ndarray:
    """Bin centres in degrees, clockwise from north, direction waves travel TO."""
    d = 360.0 / n
    return d / 2 + d * np.arange(n)


def open_spectra(path, start=None, end=None):
    """Open an ERA5 2D-spectra file as an xarray Dataset with variable ``efth``
    (time, latitude, longitude, freq, dir) in m2/Hz/deg, ``dir`` nautical coming-from
    degrees, and a boolean ``wet`` (latitude, longitude) for cells that carry spectra."""
    import xarray as xr
    path = str(path)
    if path.endswith((".grib", ".grb", ".grib1", ".grb1")):
        ds = xr.open_dataset(path, engine="cfgrib", indexpath="")
    else:
        ds = xr.open_dataset(path)
    var = next((v for v in ("d2fd", "var251", "param251.140.128") if v in ds), None)
    if var is None:
        raise ValueError(f"{path}: no 2D wave spectrum variable (d2fd) in {list(ds.data_vars)}")
    da = ds[var]
    ren = {}
    for name, new in (("valid_time", "time"), ("directionNumber", "direction"),
                      ("frequencyNumber", "frequency")):
        if name in da.dims:
            ren[name] = new
    if "time" in da.dims and "valid_time" in da.dims:
        raise ValueError("file has both time and valid_time dimensions; give one analysis per hour")
    da = da.rename(ren)
    if "time" not in da.dims:                      # a single time
        t = da.coords.get("valid_time", da.coords.get("time"))
        da = da.expand_dims(time=np.atleast_1d(t.values))
    for c in ("number", "step", "surface", "meanSea", "valid_time"):
        if c in da.coords and c not in da.dims:
            da = da.drop_vars(c)
    da = da.sortby("time")
    if "frequency" in da.coords:
        da = da.sortby("frequency")
    if "direction" in da.coords:
        da = da.sortby("direction")
    if start is not None or end is not None:
        import pandas as pd
        tv = pd.DatetimeIndex(da.time.values)
        t0 = pd.Timestamp(start) if start is not None else None
        t1 = pd.Timestamp(end) if end is not None else None
        i0 = 0 if t0 is None else max(0, int(np.searchsorted(tv, t0, "right")) - 1)
        i1 = len(tv) if t1 is None else min(len(tv), int(np.searchsorted(tv, t1, "left")) + 1)
        da = da.isel(time=slice(i0, i1))
    da = da.transpose("time", "latitude", "longitude", "frequency", "direction")
    nf, nd = da.sizes["frequency"], da.sizes["direction"]
    logv = da.values.astype("float64")
    wet = np.isfinite(logv).any(axis=(0, 3, 4))
    e_rad = np.where(np.isfinite(logv), 10.0 ** logv, 0.0)     # missing = 0
    e_deg = e_rad * math.pi / 180.0                             # per radian -> per degree
    freqs = era5_frequencies(nf)
    to_dir = era5_directions(nd)
    from_dir = (to_dir + 180.0) % 360.0
    order = np.argsort(from_dir)
    e_deg = e_deg[..., order]
    lon = ((da.longitude.values + 180.0) % 360.0) - 180.0
    out = xr.Dataset(
        {"efth": (("time", "latitude", "longitude", "freq", "dir"), e_deg,
                  {"units": "m2/Hz/deg", "long_name": "variance density"}),
         "wet": (("latitude", "longitude"), wet)},
        coords={"time": da.time.values, "latitude": da.latitude.values, "longitude": lon,
                "freq": ("freq", freqs, {"units": "Hz"}),
                "dir": ("dir", from_dir[order], {"units": "deg", "convention": "nautical, coming from"})})
    return out


def integrate(efth, freqs, dirs):
    """Integral parameters of spectra (..., freq, dir) in m2/Hz/deg: Hs, Tp (from the
    frequency bin with most energy), Tm01, Tm-1,0, mean direction (nautical, coming from)."""
    efth = np.asarray(efth, float)
    f = np.asarray(freqs, float)
    df = np.gradient(f)
    dd = 360.0 / len(dirs)
    ef = (efth * dd).sum(-1)                         # m2/Hz
    m0 = (ef * df).sum(-1)
    m1 = (ef * df * f).sum(-1)
    m_1 = (ef * df / f).sum(-1)
    hs = 4 * np.sqrt(m0)
    tp = 1.0 / f[np.argmax(ef, axis=-1)]
    with np.errstate(invalid="ignore", divide="ignore"):
        tm01 = np.where(m1 > 0, m0 / np.where(m1 > 0, m1, 1), np.nan)
        tm10 = np.where(m0 > 0, m_1 / np.where(m0 > 0, m0, 1), np.nan)
    rad = np.radians(np.asarray(dirs, float))
    ed = (efth * df[:, None]).sum(-2)                # energy per direction
    s, c = (ed * np.sin(rad)).sum(-1), (ed * np.cos(rad)).sum(-1)
    mdir = np.degrees(np.arctan2(s, c)) % 360.0
    return {"hs": hs, "tp": tp, "tm01": tm01, "tm10": tm10, "dir": mdir}


def _swan_time(t) -> str:
    import pandas as pd
    return pd.Timestamp(t).strftime("%Y%m%d.%H%M%S")


def write_sp2(path, times, lon: float, lat: float, freqs, dirs, efth, source: str = "ERA5 2D wave spectra"):
    """Write one location's spectra (time, freq, dir) in m2/Hz/deg as a SWAN spectral file,
    nautical directions, spherical coordinates."""
    efth = np.asarray(efth, float)
    with open(path, "w", encoding="utf-8") as f:
        f.write("SWAN   1                                Swan standard spectral file, version\n")
        f.write(f"$   {source}, converted by swanagent.era5spec\n")
        f.write("TIME                                    time-dependent data\n")
        f.write("     1                                  time coding option\n")
        f.write("LONLAT                                  locations in spherical coordinates\n")
        f.write("     1                                  number of locations\n")
        f.write(f"{lon:12.5f} {lat:12.5f}\n")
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
        for k, t in enumerate(times):
            f.write(f"{_swan_time(t)}                         date and time\n")
            e = efth[k]
            mx = e.max()
            if not mx > 0:
                f.write("ZERO\n")
                continue
            fac = mx / 99999.0
            f.write(f"FACTOR\n{fac:14.6E}\n")
            ints = np.rint(e / fac).astype(int)
            for row in ints:
                f.write(" ".join(f"{v:5d}" for v in row) + "\n")
    return path


def read_sp2(path):
    """Read a single- or multi-location SWAN spectral file written by write_sp2 (or by SWAN
    with SPECOUT ... SPEC2D ABS): returns times, freqs, dirs, efth (time, loc, freq, dir)."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    i = 0
    def nxt():
        nonlocal i
        while lines[i].startswith("$"):
            i += 1
        s = lines[i]; i += 1
        return s
    times, freqs, dirs, nloc, data, timed = [], [], [], 1, [], False
    while i < len(lines):
        s = nxt().split()
        if not s:
            continue
        key = s[0]
        if key == "TIME":
            timed = True; nxt()
        elif key in ("LONLAT", "LOCATIONS"):
            nloc = int(nxt().split()[0]); [nxt() for _ in range(nloc)]
        elif key in ("AFREQ", "RFREQ"):
            n = int(nxt().split()[0]); freqs = [float(nxt().split()[0]) for _ in range(n)]
        elif key in ("NDIR", "CDIR"):
            n = int(nxt().split()[0]); dirs = [float(nxt().split()[0]) for _ in range(n)]
        elif key == "QUANT":
            nq = int(nxt().split()[0]); [nxt() for _ in range(3 * nq)]
            break
    while i < len(lines):
        if timed:
            times.append(nxt().split()[0])
        block = []
        for _ in range(nloc):
            s = nxt().strip()
            if s in ("ZERO", "NODATA"):
                block.append(np.zeros((len(freqs), len(dirs))))
                continue
            fac = float(nxt().split()[0])
            rows = [[float(v) for v in nxt().split()] for _ in range(len(freqs))]
            block.append(fac * np.array(rows))
        data.append(block)
        if not timed:
            break
    return times, np.array(freqs), np.array(dirs), np.array(data)


@dataclass
class ERA5SpectraBoundary:
    """ERA5 2D spectra along the open sides -> one SWAN spectral file per boundary point
    (BOUNDSPEC SIDE .. VARIABLE FILE). Each point takes the nearest ERA5 cell that carries
    spectra. Same point layout as the parametric ERA5BoundaryTPAR, so the two compare 1:1."""
    path: str
    grid: object
    spacing: float = 0.25
    start: str | None = None
    end: str | None = None
    points: list = field(default_factory=list)

    def _ds(self):
        if not hasattr(self, "_cache"):
            self._cache = open_spectra(self.path, self.start, self.end)
        return self._cache

    def _nearest(self, x, y):
        ds = self._ds()
        LON, LAT = np.meshgrid(ds.longitude.values, ds.latitude.values)
        d2 = np.where(ds.wet.values, (LON - x) ** 2 + (LAT - y) ** 2, np.inf)
        if not np.isfinite(d2).any():
            raise ValueError(f"{self.path}: no ERA5 cell carries spectra")
        i, j = np.unravel_index(np.argmin(d2), d2.shape)
        return i, j

    def mean_dir(self) -> float:
        """Energy-weighted mean wave direction (nautical, from) at the cell nearest the domain centre."""
        ds = self._ds()
        g = self.grid
        cx, cy = g.center() if hasattr(g, "center") else (g.x0 + g.lx / 2, g.y0 + g.ly / 2)
        i, j = self._nearest(cx, cy)
        p = integrate(ds.efth.values[:, i, j], ds.freq.values, ds.dir.values)
        w = p["hs"] ** 2
        r = np.radians(p["dir"])
        return float(np.degrees(np.arctan2((w * np.sin(r)).sum(), (w * np.cos(r)).sum())) % 360.0)

    def check_cover(self):
        ds = self._ds()
        import pandas as pd
        t0, t1 = pd.Timestamp(ds.time.values[0]), pd.Timestamp(ds.time.values[-1])
        if self.start is not None and pd.Timestamp(self.start) < t0 or \
                self.end is not None and pd.Timestamp(self.end) > t1:
            raise ValueError(f"ERA5 spectra {t0} .. {t1} do not cover the run {self.start} .. {self.end}")

    def conditions(self, sides, folder, stem):
        from .providers import side_boundary_samples
        g = self.grid
        self.check_cover()
        ds = self._ds()
        conds, self.points = [], []
        for s in sides:
            samples, use_seg = side_boundary_samples(g, s, self.spacing)
            items = []
            for k, (ln, x, y) in enumerate(samples):
                i, j = self._nearest(x, y)
                lon, lat = float(ds.longitude.values[j]), float(ds.latitude.values[i])
                # one file per point: SWAN refuses to open the same boundary file twice
                fname = f"{stem}_{s}{k:02d}.sp2"
                write_sp2(Path(folder) / fname, ds.time.values, lon, lat,
                          ds.freq.values, ds.dir.values, ds.efth.values[:, i, j])
                items.append({"len": round(ln, 6), "file": fname, "seq": 1})
                self.points.append({"side": s, "len": ln, "x": x, "y": y,
                                    "era5": {"latitude": lat, "longitude": lon}})
            if use_seg:
                conds.append({"segment": [[round(x, 6), round(y, 6)] for _, x, y in samples], "variable": items})
            else:
                conds.append({"side": s, "direction": "ccw", "variable": items})
        # SHAPE is ignored for spectral files; given only to keep swangen from warning
        return {"shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
                "conditions": conds}


# ---------------------------------------------------------------- CDS download
CDS_DATASET = "reanalysis-era5-complete"


def cds_request(bbox, days, hours, grid: float = 0.25) -> dict:
    """MARS-style request for ERA5 2D wave spectra over a box (lon0, lat0, lon1, lat1),
    padded by two grid steps so every boundary point has a wet cell nearby. ``days`` is one
    day or a (first, last) pair of consecutive days in one month, all with the same hours."""
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    pad = 2 * grid
    d0, d1 = (days, days) if not isinstance(days, (tuple, list)) else days
    return {
        "class": "ea", "expver": "1", "stream": "wave", "type": "an", "levtype": "sfc",
        "param": "251.140",
        "date": f"{d0:%Y-%m-%d}" if d0 == d1 else f"{d0:%Y-%m-%d}/to/{d1:%Y-%m-%d}",
        "time": "/".join(f"{h:02d}:00:00" for h in hours),
        "direction": "/".join(str(i) for i in range(1, ERA5_NDIR + 1)),
        "frequency": "/".join(str(i) for i in range(1, ERA5_NFREQ + 1)),
        "area": "/".join(f"{round(v, 4):g}" for v in (lat1 + pad, lon0 - pad, lat0 - pad, lon1 + pad)),  # N/W/S/E
        "grid": f"{grid}/{grid}",
        "format": "grib",
    }


def cds_days(start, end, step_h: int = 1):
    """[(day, [hours])] covering start..end inclusive."""
    import pandas as pd
    t = pd.date_range(pd.Timestamp(start).floor(f"{step_h}h"), pd.Timestamp(end).ceil(f"{step_h}h"),
                      freq=f"{step_h}h")
    days = {}
    for x in t:
        days.setdefault(x.normalize(), []).append(x.hour)
    return sorted(days.items())


def cds_chunks(start, end, step_h: int = 1, max_fields: int = 17_280):
    """Group the days into as few requests as possible: consecutive days of one month with
    the same hours, at most ``max_fields`` fields each (one day of hourly spectra; the CDS
    refused 6 days, 103,680 fields, as "cost limits exceeded"). The CDS also limits how many
    requests may wait in its queue, so they are sent one after the other."""
    per = ERA5_NDIR * ERA5_NFREQ
    out = []
    for day, hours in cds_days(start, end, step_h):
        if out:
            (d0, d1), h = out[-1]
            if h == hours and day.month == d1.month and (day - d1).days == 1 \
                    and ((day - d0).days + 1) * len(h) * per <= max_fields:
                out[-1] = ((d0, day), h)
                continue
        out.append(((day, day), hours))
    return out


def _canon(req: dict) -> tuple:
    """Comparable form of a CDS request (the CDS stores values as lists or strings)."""
    out = []
    for k in ("param", "stream", "type", "date", "time", "area", "grid", "direction", "frequency"):
        v = req.get(k, "")
        if isinstance(v, (list, tuple)):
            v = "/".join(str(x) for x in v)
        v = str(v).replace(":00:00", "").replace(" ", "")
        parts = v.split("/")
        if k == "time":
            parts = sorted(f"{int(p.split(':')[0]):02d}" for p in parts if p)
        elif k == "date":                    # "a/to/b" or the dates themselves, any spelling
            import pandas as pd
            if len(parts) == 3 and parts[1].lower() == "to":
                parts = [str(d.date()) for d in pd.date_range(parts[0], parts[2])]
            parts = sorted(str(pd.Timestamp(p).date()) for p in parts if p)
        elif k == "area":
            parts = [f"{float(p):g}" for p in parts if p]
        out.append((k, tuple(parts)))
    return tuple(out)


def _cds_client():
    """An ecmwf-datastores client from CDSAPI_URL/CDSAPI_KEY or ~/.cdsapirc."""
    import os
    from ecmwf.datastores import Client
    url, key = os.environ.get("CDSAPI_URL"), os.environ.get("CDSAPI_KEY")
    if not key:
        from cdsapi.api import get_url_key_verify
        url, key, _ = get_url_key_verify(url, None, None)
    return Client(url=url or "https://cds.climate.copernicus.eu/api", key=key, progress=False)


def _still_queued(client, rid) -> bool:
    try:
        return client.get_remote(rid).status in ("accepted", "running")
    except Exception:                                            # noqa: BLE001
        return False


class StillQueued(RuntimeError):
    """The CDS has not finished every request before the deadline; rerun later to resume."""


def cds_jobs(dataset: str, reqs: list, parts: list, labels: list, *, canon, client=None, log=print,
             max_wait_min: float = 320, max_queued: int = 1, poll_s: int = 120, finish=None):
    """Resumable CDS download of ``reqs``, one file per request into ``parts`` (the same
    queue handling as fetch_cds, for any dataset). ``canon`` makes requests comparable,
    ``finish(tmp, part)`` turns a download into its part (default: rename)."""
    import time
    client = client or _cds_client()
    finish = finish or (lambda tmp, part: Path(tmp).rename(part))
    want = {canon(r): k for k, r in enumerate(reqs)}
    t0 = time.time()

    remotes, others = {}, set()
    for st in ("successful", "running", "accepted"):           # attach to earlier jobs
        try:
            ids = client.get_jobs(limit=100, status=st).request_ids
        except Exception as e:                                   # noqa: BLE001
            log(f"  could not list CDS jobs ({e}); submitting afresh")
            ids = []
        for rid in ids:
            try:
                r = client.get_remote(rid)
                if r.collection_id != dataset:
                    continue
                k = want.get(canon(r.request))
            except Exception:                                    # noqa: BLE001
                continue
            if k is not None and k not in remotes:
                remotes[k] = r
                log(f"  {labels[k]}: found CDS job {rid[:8]} ({st})")
            elif st != "successful":
                others.add(rid)              # someone else's request of this dataset holds a queue slot
    if others:
        log(f"  {len(others)} other {dataset} request(s) of this account are queued or running and "
            f"hold queue slots: {', '.join(sorted(r[:8] for r in others))} (delete them on the CDS requests "
            "page if they are not needed)")

    while True:
        pending, rejected = 0, False
        for k, (req, part) in enumerate(zip(reqs, parts)):
            if part.exists() and part.stat().st_size > 0:
                continue
            r = remotes.get(k)
            if r is None:
                continue
            st = r.status
            if st == "successful":
                tmp = part.with_suffix(".tmp")
                r.download(str(tmp))
                finish(tmp, part)
                log(f"  {labels[k]}: {part.stat().st_size / 1e6:.1f} MB after {(time.time() - t0) / 60:.0f} min")
            elif st in ("failed", "rejected", "dismissed", "deleted"):
                # a rejection is usually the per-dataset queue limit: wait a round before submitting again
                log(f"  {labels[k]}: CDS job {r.request_id[:8]} {st}; will submit again when the queue has room")
                rejected = rejected or st == "rejected"
                del remotes[k]
            else:
                pending += 1
        others = {rid for rid in others if _still_queued(client, rid)}
        for k, req in enumerate(reqs):                           # submit while the queue has room
            if rejected or pending + len(others) >= max_queued:
                break
            if k in remotes or (parts[k].exists() and parts[k].stat().st_size > 0):
                continue
            try:
                remotes[k] = client.submit(dataset, req)
            except Exception as e:                               # noqa: BLE001
                resp = getattr(e, "response", None)
                if "queued requests" in str(e) + (getattr(resp, "text", "") or ""):
                    log("  CDS queue full (other requests of this account still waiting)")
                    break
                raise
            pending += 1
            log(f"  {labels[k]}: submitted CDS job {remotes[k].request_id[:8]}")
        if all(p.exists() and p.stat().st_size > 0 for p in parts):
            break
        if (time.time() - t0) / 60 > max_wait_min:
            left = [labels[k] for k, p in enumerate(parts) if not p.exists()]
            held = (f"; {len(others)} other {dataset} request(s) of this account hold the queue "
                    f"({', '.join(sorted(r[:8] for r in others))}): delete them if not needed") if others else ""
            raise StillQueued(f"CDS still working on {', '.join(left)} after {max_wait_min:.0f} min; "
                              f"the jobs stay queued at the CDS: run again later to pick them up{held}")
        time.sleep(poll_s)


def fetch_cds(bbox, start, end, out, step_h: int = 1, grid: float = 0.25, log=print,
              max_wait_min: float = 320, max_queued: int = 1, poll_s: int = 120, client=None):
    """Download ERA5 2D spectra from the Copernicus Climate Data Store into one GRIB file.

    Needs a CDS key in ~/.cdsapirc or the CDSAPI_KEY environment variable; it is never
    printed or written. Spectra come from tape and can wait hours in the CDS queue, longer
    than a GitHub job may run, so this function is resumable: it first looks for CDS jobs of
    the same account with the same request (queued, running or finished, also from an
    earlier, killed run) and attaches to them; it submits the missing ones, at most
    ``max_queued`` waiting at a time, counting the account's other requests of this dataset
    (the CDS rejected a second queued ERA5-complete request); it downloads what is ready. If
    anything is still queued after ``max_wait_min`` it raises StillQueued: run it again
    later and it picks up where it stopped. GRIB parts concatenate byte for byte."""
    import time
    client = client or _cds_client()
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    chunks = cds_chunks(start, end, step_h)
    reqs = [cds_request(bbox, days, hours, grid) for days, hours in chunks]
    parts = [out.with_name(f"{out.stem}.{d0:%Y%m%d}-{d1:%Y%m%d}.part") for (d0, d1), _ in chunks]
    want = {_canon(r): k for k, r in enumerate(reqs)}
    t0 = time.time()
    log(f"CDS {CDS_DATASET}: {len(reqs)} request(s), {start} .. {end} every {step_h} h, grid {grid} deg")

    remotes, others = {}, set()
    for st in ("successful", "running", "accepted"):           # attach to earlier jobs
        try:
            ids = client.get_jobs(limit=100, status=st).request_ids
        except Exception as e:                                   # noqa: BLE001
            log(f"  could not list CDS jobs ({e}); submitting afresh")
            ids = []
        for rid in ids:
            try:
                r = client.get_remote(rid)
                if r.collection_id != CDS_DATASET:
                    continue
                k = want.get(_canon(r.request))
            except Exception:                                    # noqa: BLE001
                continue
            if k is not None and k not in remotes:
                remotes[k] = r
                log(f"  {reqs[k]['date']}: found CDS job {rid[:8]} ({st})")
            elif st != "successful":
                others.add(rid)              # someone else's request of this dataset holds a queue slot
    if others:
        log(f"  {len(others)} other {CDS_DATASET} request(s) of this account are queued or running and "
            f"hold queue slots: {', '.join(sorted(r[:8] for r in others))} (delete them on the CDS requests "
            "page if they are not needed)")

    while True:
        pending, rejected = 0, False
        for k, (req, part) in enumerate(zip(reqs, parts)):
            if part.exists() and part.stat().st_size > 0:
                continue
            r = remotes.get(k)
            if r is None:
                continue
            try:
                st = r.status
            except Exception as e:                               # noqa: BLE001
                if "404" not in str(e) and "not found" not in str(e).lower():
                    raise
                st = "deleted"                                   # deleted on the CDS requests page
            if st == "successful":
                tmp = part.with_suffix(".tmp")
                r.download(str(tmp))
                tmp.rename(part)
                log(f"  {req['date']}: {part.stat().st_size / 1e6:.1f} MB after {(time.time() - t0) / 60:.0f} min")
            elif st in ("failed", "rejected", "dismissed", "deleted"):
                # a rejection is usually the per-dataset queue limit: wait a round before submitting again
                log(f"  {req['date']}: CDS job {r.request_id[:8]} {st}; will submit again when the queue has room")
                rejected = rejected or st == "rejected"
                del remotes[k]
            else:
                pending += 1
        others = {rid for rid in others if _still_queued(client, rid)}
        for k, req in enumerate(reqs):                           # submit while the queue has room
            if rejected or pending + len(others) >= max_queued:
                break
            if k in remotes or (parts[k].exists() and parts[k].stat().st_size > 0):
                continue
            try:
                remotes[k] = client.submit(CDS_DATASET, req)
            except Exception as e:                               # noqa: BLE001
                resp = getattr(e, "response", None)
                if "queued requests" in str(e) + (getattr(resp, "text", "") or ""):
                    log("  CDS queue full (other requests of this account still waiting)")
                    break
                raise
            pending += 1
            log(f"  {req['date']}: submitted CDS job {remotes[k].request_id[:8]}")
        if all(p.exists() and p.stat().st_size > 0 for p in parts):
            break
        if (time.time() - t0) / 60 > max_wait_min:
            left = [reqs[k]["date"] for k, p in enumerate(parts) if not p.exists()]
            held = (f"; {len(others)} other {CDS_DATASET} request(s) of this account hold the queue "
                    f"({', '.join(sorted(r[:8] for r in others))}): delete them if not needed") if others else ""
            raise StillQueued(f"CDS still working on {', '.join(left)} after {max_wait_min:.0f} min; "
                              f"the jobs stay queued at the CDS: run again later to pick them up{held}")
        time.sleep(poll_s)

    with open(out, "wb") as f:
        for p in parts:
            f.write(p.read_bytes())
    for p in parts:
        p.unlink()
    log(f"wrote {out}: {out.stat().st_size / 1e6:.1f} MB")
    return out
