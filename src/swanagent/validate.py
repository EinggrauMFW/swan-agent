"""Check a finished run against satellite altimetry: significant wave height measured along
the ground tracks of radar altimeters, colocated with the model in space and time.

    swanagent validate RUNDIR                      # fetch altimetry, colocate, report
    swanagent validate RUNDIR --era5 FILE|auto     # also score the ERA5 forcing as a baseline
    python -m swanagent.fetch altimetry --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o alt.csv

Data: IMOS / Ribal & Young multi-mission altimeter database (``Wave-Wind-Altimetry-DM00``):
every altimeter since 1985 (Jason-3, Sentinel-3A/3B, Sentinel-6A, SARAL, CryoSat-2, CFOSAT,
HY-2B, SWOT, ...), one point per second (~6-7 km along track), Ku-band Hs calibrated
against buoys, quality flags, distance to coast. Public on AWS S3 (bucket ``imos-data``,
Sydney region, anonymous), one netCDF file per mission and 1x1 degree tile, CC BY 4.0
("Data was sourced from Australia's Integrated Marine Observing System (IMOS)").
It is delayed-mode: the latest months may be missing.

Colocation: each altimeter point is matched to the run's Hs map (bilinear in space,
linear in time between map outputs; the finest nested grid that holds the point wins).
A point is used when its quality flag is good, it lies at least ``min_coast_km`` from
the coast (altimeter waveforms are contaminated by land within ~10-20 km, and coarse model
grids resolve the coast poorly), all four surrounding model cells are wet and it falls
after the spin-up. Points closer to the coast are kept in the CSV and drawn, but scored
separately.

Outputs (RUNDIR/validation/): altimetry_obs.csv (raw points in the box), colocated.csv,
stats.json, altimetry.md, and figures altimetry_scatter.png, altimetry_tracks.png,
altimetry_passes.png.

Statistics (model m, altimeter o, over the n used points):
  bias = mean(m - o); RMSE = sqrt(mean((m - o)^2)); scatter index SI = RMSE / mean(o);
  r = Pearson correlation; symmetric slope = sqrt(sum m^2 / sum o^2).
Points 1 s apart on the same pass are not independent: the number of passes is reported
next to n, and a week usually gives only a handful of passes.
"""
from __future__ import annotations

import csv
import json
import math
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

IMOS_BASE = "https://imos-data.s3-ap-southeast-2.amazonaws.com/IMOS/SRS/Surface-Waves/Wave-Wind-Altimetry-DM00"
MISSIONS = ["JASON-3", "SENTINEL-3A", "SENTINEL-3B", "SENTINEL-6A", "SARAL", "CRYOSAT-2", "CFOSAT",
            "HY-2B", "SWOT", "JASON-2", "HY-2", "JASON-1", "ENVISAT", "ERS-2", "GFO", "TOPEX", "ERS-1", "GEOSAT"]
# years each mission flew (end None = still flying); used to skip tiles that cannot hold data
MISSION_YEARS = {"GEOSAT": (1985, 1990), "ERS-1": (1991, 1996), "TOPEX": (1992, 2006), "ERS-2": (1995, 2011),
                 "GFO": (1998, 2008), "JASON-1": (2001, 2013), "ENVISAT": (2002, 2012), "JASON-2": (2008, 2019),
                 "CRYOSAT-2": (2010, None), "HY-2": (2011, 2020), "SARAL": (2013, None), "JASON-3": (2016, None),
                 "SENTINEL-3A": (2016, None), "SENTINEL-3B": (2018, None), "CFOSAT": (2018, None),
                 "HY-2B": (2018, None), "SENTINEL-6A": (2020, None), "SWOT": (2022, None)}
OBS_FIELDS = ["time", "mission", "lon", "lat", "hs", "hs_raw", "qc", "hs_std", "n_obs", "dist_coast_km", "depth"]
PASS_GAP_S = 600          # points further apart in time belong to different passes


def active_missions(start, end) -> list[str]:
    y0, y1 = _dt(start).year, _dt(end).year
    return [m for m in MISSIONS if MISSION_YEARS.get(m, (0, None))[0] <= y1
            and (MISSION_YEARS.get(m, (0, None))[1] or 9999) >= y0]


def _cache_dir() -> Path:
    import os
    d = Path(os.environ.get("SWANAGENT_CACHE", Path.home() / ".cache" / "swanagent")) / "altimetry"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tile_url(mission: str, lat_south: int, lon_west: int) -> str:
    """URL of the 1x1 degree tile whose south-west corner is (lon_west, lat_south).
    Folders hold 20x20 degree blocks; longitudes run 0..360 east."""
    lon_west %= 360
    blat = math.floor(lat_south / 20) * 20
    blon = math.floor(lon_west / 20) * 20
    folder = f"{abs(blat):03d}{'S' if blat < 0 else 'N'}_{blon:03d}E"
    tile = f"{abs(lat_south):03d}{'S' if lat_south < 0 else 'N'}-{lon_west:03d}E"
    return f"{IMOS_BASE}/{mission}/{folder}/IMOS_SRS-Surface-Waves_MW_{mission}_FV02_{tile}-DM00.nc"


def _tiles(bbox):
    lon0, lat0, lon1, lat1 = bbox
    for la in range(math.floor(lat0), math.ceil(lat1)):
        for lo in range(math.floor(lon0), math.ceil(lon1)):
            yield la, lo


def _download(url: str, dest: Path, log=None, max_attempts: int = 3,
              history: list[dict] | None = None) -> Path | None:
    from .retry import RetryError, record_provider_call, urlopen_with_retry
    if dest.exists() and dest.stat().st_size > 0:
        record_provider_call("imos_altimetry", url, [], cache_hit=True)
        return dest
    try:
        data = urlopen_with_retry(
            url, timeout=120, max_attempts=max_attempts, history=history, provider="imos_altimetry"
        )
    except RetryError as e:
        if isinstance(e.cause, urllib.error.HTTPError) and e.cause.code in (403, 404):
            return None        # S3 answers 403 for a missing key without list rights
        raise
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    if log:
        log(f"altimetry: {dest.name} ({len(data) / 1e3:.0f} kB)")
    return dest


def fetch_altimetry(bbox, start, end, missions=None, cache=None, log=None) -> list[dict]:
    """Every altimeter point in ``bbox`` (lon0, lat0, lon1, lat1; degrees east/north) between
    ``start`` and ``end``, all quality flags, as dicts with OBS_FIELDS."""
    import xarray as xr
    cache = Path(cache) if cache else _cache_dir()
    t0, t1 = np.datetime64(_dt(start)), np.datetime64(_dt(end))
    lon0, lat0, lon1, lat1 = (float(v) for v in bbox)
    rows: list[dict] = []
    for mission in missions or MISSIONS:
        for la, lo in _tiles((lon0, lat0, lon1, lat1)):
            url = tile_url(mission, la, lo)
            f = _download(url, cache / url.rsplit("/", 1)[1], log)
            if f is None:
                continue
            with xr.open_dataset(f) as ds:
                s = ds.sel(TIME=slice(t0, t1))
                if s.TIME.size == 0:
                    continue
                lon = ((s.LONGITUDE.values + 180) % 360) - 180
                lat = s.LATITUDE.values
                lon_b = lon if lon0 >= -180 and lon1 <= 180 else s.LONGITUDE.values
                inside = (lon_b >= lon0) & (lon_b <= lon1) & (lat >= lat0) & (lat <= lat1)
                if not inside.any():
                    continue
                g = lambda v: s[v].values[inside].astype(float) if v in s else np.full(int(inside.sum()), np.nan)  # noqa: E731
                tt = s.TIME.values[inside]
                cols = dict(hs=g("SWH_KU_CAL"), hs_raw=g("SWH_KU"), qc=g("SWH_KU_quality_control"),
                            hs_std=g("SWH_KU_std_dev"), n_obs=g("SWH_KU_num_obs"),
                            dist_coast_km=g("DIST2COAST"), depth=g("BOT_DEPTH"))
                for i in range(tt.size):
                    r = dict(time=_from64(tt[i]), mission=mission, lon=float(lon_b[inside][i]),
                             lat=float(lat[inside][i]))
                    r.update({k: float(v[i]) for k, v in cols.items()})
                    rows.append(r)
    rows.sort(key=lambda r: (r["time"], r["mission"]))
    return rows


def write_obs_csv(rows, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=OBS_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "time": r["time"].strftime("%Y-%m-%dT%H:%M:%S")})
    return path


def read_obs_csv(path) -> list[dict]:
    out = []
    with Path(path).open(encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d = {k: (float(v) if v not in ("", "nan") else float("nan")) for k, v in r.items()
                 if k not in ("time", "mission")}
            d["time"] = _dt(r["time"])
            d["mission"] = r["mission"]
            out.append(d)
    return out


def _dt(v) -> datetime:
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    return datetime.fromisoformat(str(v).replace("Z", "").replace(" ", "T"))


def _from64(t) -> datetime:
    return datetime(1970, 1, 1) + timedelta(seconds=round(float(t.astype("datetime64[ms]").astype("int64")) / 1000))


def assign_passes(rows) -> None:
    """Number the passes: same mission, consecutive points closer than PASS_GAP_S."""
    last: dict[str, tuple[datetime, int]] = {}
    n = 0
    for r in sorted(rows, key=lambda r: r["time"]):
        prev = last.get(r["mission"])
        if prev is None or (r["time"] - prev[0]).total_seconds() > PASS_GAP_S:
            n += 1
            pid = n
        else:
            pid = prev[1]
        r["pass"] = pid
        last[r["mission"]] = (r["time"], pid)


# ---------------------------------------------------------------------------
# model side
# ---------------------------------------------------------------------------
@dataclass
class Grid:
    name: str
    x: np.ndarray
    y: np.ndarray
    times: list
    hs: np.ndarray                  # (nt, ny, nx), NaN where dry / exception
    res: float = field(init=False)

    def __post_init__(self):
        self.res = float(min(np.min(np.diff(self.x)), np.min(np.diff(self.y)))) if self.x.size > 1 else 1e9

    def sample(self, x, y, t: datetime, spinup_h: float = 0.0):
        """Bilinear in space, linear in time; NaN outside the grid/time span (less the first
        ``spinup_h`` hours) or next to a dry cell."""
        if not (self.x[0] <= x <= self.x[-1] and self.y[0] <= y <= self.y[-1]):
            return float("nan")
        if self.times and (t - self.times[0]).total_seconds() < spinup_h * 3600:
            return float("nan")
        i = min(int(np.searchsorted(self.x, x, "right")) - 1, self.x.size - 2)
        j = min(int(np.searchsorted(self.y, y, "right")) - 1, self.y.size - 2)
        fx = (x - self.x[i]) / (self.x[i + 1] - self.x[i])
        fy = (y - self.y[j]) / (self.y[j + 1] - self.y[j])
        if len(self.times) <= 1:
            ks, ws = [0], [1.0]
        else:
            ts = np.array([(tt - self.times[0]).total_seconds() for tt in self.times])
            s = (t - self.times[0]).total_seconds()
            if s < ts[0] or s > ts[-1]:
                return float("nan")
            k = min(int(np.searchsorted(ts, s, "right")) - 1, ts.size - 2)
            w = (s - ts[k]) / (ts[k + 1] - ts[k])
            ks, ws = [k, k + 1], [1 - w, w]
        val = 0.0
        for k, wk in zip(ks, ws):
            c = self.hs[k, j:j + 2, i:i + 2]
            if not np.all(np.isfinite(c)):
                return float("nan")
            val += wk * ((1 - fx) * (1 - fy) * c[0, 0] + fx * (1 - fy) * c[0, 1]
                         + (1 - fx) * fy * c[1, 0] + fx * fy * c[1, 1])
        return float(val)


def _mesh_node_coords(rundir: Path, run_name: str, m) -> tuple[np.ndarray, np.ndarray]:
    """Full-precision (x, y) from Triangle .node when present (COMPGRID tables round XP/YP
    to 4 decimals, which can collapse small coastal triangles in TriFinder)."""
    mx, my = np.asarray(m.x, float), np.asarray(m.y, float)
    d = Path(rundir)
    candidates = [d / f"{run_name}.node", *sorted(d.glob("*.node"))]
    for node_path in candidates:
        if not node_path.is_file():
            continue
        lines = [ln.strip() for ln in node_path.read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        if lines:
            n_nodes = int(lines[0].split()[0])
            if n_nodes == mx.size and len(lines) >= 1 + n_nodes:
                coords = np.array([[float(p[1]), float(p[2])]
                                   for p in (ln.split() for ln in lines[1:1 + n_nodes])])
                return coords[:, 0], coords[:, 1]
    return mx, my


class UnstructuredGrid:
    """Linear barycentric interpolation in space + linear in time on a SWAN triangle mesh."""

    def __init__(self, name: str, x: np.ndarray, y: np.ndarray, triangles: np.ndarray,
                 times: list, hs: np.ndarray):
        import matplotlib.tri as mtri
        self.name = name
        self.x = np.asarray(x, float)
        self.y = np.asarray(y, float)
        self.triangles = np.asarray(triangles, int)
        self.times = list(times)
        self.hs = np.asarray(hs, float)               # (nt, n_nodes), NaN where dry
        self.ts = (np.array([(t - self.times[0]).total_seconds() for t in self.times])
                   if len(self.times) > 1 else np.array([0.0]))
        ok_nodes = np.isfinite(self.x) & np.isfinite(self.y)
        old_to_new = np.full(self.x.size, -1, dtype=int)
        old_to_new[ok_nodes] = np.arange(int(ok_nodes.sum()))
        tri_ok = ok_nodes[self.triangles].all(axis=1)
        self._ok_nodes = ok_nodes
        self._tri = mtri.Triangulation(self.x[ok_nodes], self.y[ok_nodes],
                                       old_to_new[self.triangles[tri_ok]])
        self._finder = self._tri.get_trifinder()
        self._interps: dict[int, object] = {}
        e = self._tri.edges
        if e.size:
            dx = self._tri.x[e[:, 0]] - self._tri.x[e[:, 1]]
            dy = self._tri.y[e[:, 0]] - self._tri.y[e[:, 1]]
            self.res = float(np.median(np.hypot(dx, dy)))
        else:
            self.res = 1e9

    def _interp(self, k: int):
        if k not in self._interps:
            import matplotlib.tri as mtri
            self._interps[k] = mtri.LinearTriInterpolator(self._tri, self.hs[k][self._ok_nodes])
        return self._interps[k]

    def sample(self, x, y, t: datetime, spinup_h: float = 0.0):
        if self.times and (t - self.times[0]).total_seconds() < spinup_h * 3600:
            return float("nan")
        if int(self._finder(x, y)) < 0:
            return float("nan")
        if len(self.times) <= 1:
            ks, ws = [0], [1.0]
        else:
            s = (t - self.times[0]).total_seconds()
            if s < self.ts[0] or s > self.ts[-1]:
                return float("nan")
            k = min(int(np.searchsorted(self.ts, s, "right")) - 1, self.ts.size - 2)
            w = (s - self.ts[k]) / (self.ts[k + 1] - self.ts[k])
            ks, ws = [k, k + 1], [1 - w, w]
        val = 0.0
        for k, wk in zip(ks, ws):
            v = float(self._interp(k)(x, y))
            if not np.isfinite(v):
                return float("nan")
            val += wk * v
        return float(val)


def model_grids(rundir, nested=True) -> list:
    """Hs map grids of the run and (if ``nested``) its nested runs, finest first."""
    from .plots import load_run
    rundir = Path(rundir)
    folders = [rundir]
    if nested:
        folders += sorted(p for p in rundir.iterdir()
                          if p.is_dir() and p.name != "spinup" and any(p.glob("*.swn")))
    grids = []
    for f in folders:
        try:
            run = load_run(f)
        except FileNotFoundError:
            continue
        for m in run.maps[:1]:
            hs = m["HS"].astype(float).copy()
            bad = ~np.isfinite(hs) | (hs < 0)
            if m.has("DEP"):
                bad |= ~(m["DEP"] > 0)
            hs[bad] = np.nan
            if getattr(m, "triangles", None) is not None and hs.ndim == 2:
                nx, ny = _mesh_node_coords(f, run.name, m)
                grids.append(UnstructuredGrid(f"{run.name}", nx, ny, m.triangles, list(m.times), hs))
            else:
                grids.append(Grid(f"{run.name}", np.asarray(m.x, float), np.asarray(m.y, float), list(m.times), hs))
    grids.sort(key=lambda g: g.res)
    return grids


def run_info(rundir):
    """(bbox, start, end, spherical) of the outermost grid of a run."""
    from .plots import load_run
    run = load_run(rundir)
    if not run.maps:
        raise ValueError(f"{rundir}: the run wrote no Hs map table (FRAME/grid TABLE with XP YP HS)")
    m = run.maps[0]
    if getattr(m, "triangles", None) is not None:
        mx, my = _mesh_node_coords(Path(rundir), run.name, m)
    else:
        mx, my = np.asarray(m.x, float), np.asarray(m.y, float)
    bbox = (float(np.nanmin(mx)), float(np.nanmin(my)), float(np.nanmax(mx)), float(np.nanmax(my)))
    t0, t1 = (m.times[0], m.times[-1]) if m.times else (None, None)
    return bbox, t0, t1, run.spherical


class ERA5Hs:
    """ERA5 Hs (netCDF from ``swanagent.fetch era5``) sampled like the model: bilinear in
    space where all four cells hold wave data, else the nearest wave cell within 0.3 degree."""
    VAR = "significant_height_of_combined_wind_waves_and_swell"

    def __init__(self, path):
        import xarray as xr
        ds = xr.open_dataset(path)
        v = ds[self.VAR] if self.VAR in ds else ds["swh"]
        tname = "time" if "time" in v.dims else "valid_time"
        v = v.sortby("latitude").sortby("longitude").load()
        self.lat = v.latitude.values.astype(float)
        self.lon = ((v.longitude.values + 180) % 360) - 180
        self.t = np.array([_from64(t) for t in v[tname].values])
        self.ts = np.array([(t - self.t[0]).total_seconds() for t in self.t])
        self.h = v.values.astype(float)               # (nt, nlat, nlon)

    def sample(self, lon, lat, t):
        s = (t - self.t[0]).total_seconds()
        if s < self.ts[0] or s > self.ts[-1]:
            return float("nan")
        k = min(int(np.searchsorted(self.ts, s, "right")) - 1, self.ts.size - 2)
        w = (s - self.ts[k]) / (self.ts[k + 1] - self.ts[k])
        h = (1 - w) * self.h[k] + w * self.h[k + 1]
        i = int(np.searchsorted(self.lon, lon, "right")) - 1
        j = int(np.searchsorted(self.lat, lat, "right")) - 1
        if 0 <= i < self.lon.size - 1 and 0 <= j < self.lat.size - 1:
            c = h[j:j + 2, i:i + 2]
            if np.all(np.isfinite(c)):
                fx = (lon - self.lon[i]) / (self.lon[i + 1] - self.lon[i])
                fy = (lat - self.lat[j]) / (self.lat[j + 1] - self.lat[j])
                return float((1 - fx) * (1 - fy) * c[0, 0] + fx * (1 - fy) * c[0, 1]
                             + (1 - fx) * fy * c[1, 0] + fx * fy * c[1, 1])
        LO, LA = np.meshgrid(self.lon, self.lat)
        d = np.hypot((LO - lon) * math.cos(math.radians(lat)), LA - lat)
        d[~np.isfinite(h)] = np.inf
        jj, ii = np.unravel_index(np.argmin(d), d.shape)
        return float(h[jj, ii]) if d[jj, ii] <= 0.3 else float("nan")


# ---------------------------------------------------------------------------
# colocation and statistics
# ---------------------------------------------------------------------------
def colocate(rows, grids, *, min_coast_km=15.0, qc_ok=(1,), spinup_h=12.0, era5=None,
             max_hs=20.0) -> list[dict]:
    """Add model Hs (and ERA5 Hs) to each altimeter point and a ``use`` / ``why`` verdict.
    ``grids`` may hold several runs (e.g. consecutive months): finest grid first, and the
    first grid that covers the point in space and time (after its spin-up) wins."""
    out = []
    for r in rows:
        r = dict(r)
        r["model_hs"], r["grid"] = float("nan"), ""
        for g in grids:
            v = g.sample(r["lon"], r["lat"], r["time"], spinup_h)
            if np.isfinite(v):
                r["model_hs"], r["grid"] = v, g.name
                break
        r["era5_hs"] = era5.sample(r["lon"], r["lat"], r["time"]) if era5 is not None else float("nan")
        why = ""
        if not np.isfinite(r["hs"]) or r["hs"] <= 0 or r["hs"] > max_hs:
            why = "no valid altimeter Hs"
        elif not (np.isfinite(r["qc"]) and int(r["qc"]) in qc_ok):
            why = f"quality flag {r['qc']:g}"
        elif not np.isfinite(r["model_hs"]):
            spun = any(np.isfinite(g.sample(r["lon"], r["lat"], r["time"])) for g in grids)
            why = "spin-up" if spun else "outside wet model grid"
        elif np.isfinite(r["dist_coast_km"]) and r["dist_coast_km"] < min_coast_km:
            why = f"within {min_coast_km:g} km of coast"
        r["use"] = why == ""
        r["why"] = why or "used"
        out.append(r)
    assign_passes(out)
    return out


def stats(m, o) -> dict:
    m, o = np.asarray(m, float), np.asarray(o, float)
    ok = np.isfinite(m) & np.isfinite(o)
    m, o = m[ok], o[ok]
    n = int(m.size)
    if n == 0:
        return dict(n=0)
    d = m - o
    rmse = float(np.sqrt(np.mean(d ** 2)))
    mae = float(np.mean(np.abs(d)))
    obs_mean = float(o.mean())
    mod_mean = float(m.mean())
    # Hanna-Heinold (Mentaschi et al. 2013): sqrt(sum((m-o)^2) / sum(m*o))
    mo_sum = float(np.sum(m * o))
    hh = float(np.sqrt(np.sum(d ** 2) / mo_sum)) if mo_sum > 0 else float("nan")
    # Willmott (1981) index of agreement d in [0, 1]
    denom_w = float(np.sum((np.abs(m - obs_mean) + np.abs(o - obs_mean)) ** 2))
    willmott_d = float(1.0 - np.sum(d ** 2) / denom_w) if denom_w > 0 else float("nan")
    # Q-Q tail diagnostics (P90, P95, P99)
    qq_tails = {}
    if n >= 10:
        for q in (90, 95, 99):
            qm = float(np.percentile(m, q))
            qo = float(np.percentile(o, q))
            qq_tails[f"p{q}_bias"] = round(qm - qo, 4)
            qq_tails[f"p{q}_ratio"] = round(qm / max(qo, 1e-9), 4)
    return dict(n=n, obs_mean=obs_mean, model_mean=mod_mean, bias=float(d.mean()),
                mae=mae, rmse=rmse, si=rmse / max(obs_mean, 1e-9), hh=hh, willmott_d=willmott_d,
                r=float(np.corrcoef(m, o)[0, 1]) if n > 2 and o.std() > 0 and m.std() > 0 else float("nan"),
                slope=float(np.sqrt(np.sum(m ** 2) / max(float(np.sum(o ** 2)), 1e-12))),
                qq_tails=qq_tails)


def dir_stats(m_dir, o_dir) -> dict:
    """Circular directional skill metrics (nautical coming-from degrees, wrapped to [-180, 180))."""
    m = np.asarray(m_dir, dtype=float)
    o = np.asarray(o_dir, dtype=float)
    ok = np.isfinite(m) & np.isfinite(o)
    m, o = m[ok], o[ok]
    n = int(m.size)
    if n == 0:
        return dict(n=0)
    diff = ((m - o + 180.0) % 360.0) - 180.0
    return dict(
        n=n,
        bias_deg=round(float(np.mean(diff)), 2),
        mae_deg=round(float(np.mean(np.abs(diff))), 2),
        rmse_deg=round(float(np.sqrt(np.mean(diff ** 2))), 2),
    )


def peak_timing_stats(time, m, o, *, threshold_q: float = 0.90, min_gap_h: float = 24.0,
                      search_window_h: float = 12.0) -> dict:
    """Storm peak magnitude and timing errors (positive timing error = model peak late)."""
    from . import extremes as EV
    t = np.asarray(time, dtype="datetime64[m]")
    m_a = np.asarray(m, dtype=float)
    o_a = np.asarray(o, dtype=float)
    ok = np.isfinite(m_a) & np.isfinite(o_a)
    t, m_a, o_a = t[ok], m_a[ok], o_a[ok]
    if o_a.size < 10:
        return dict(n_peaks=0)
    u = float(np.percentile(o_a, 100.0 * threshold_q))
    pk = EV.storm_peaks(t.astype("datetime64[h]"), o_a, u, min_gap_h=min_gap_h)
    if pk.size == 0:
        return dict(n_peaks=0)
    t_min = t.astype("int64")
    win_min = float(search_window_h) * 60.0
    p_err, p_rel, dt_err = [], [], []
    for k in pk:
        t0 = t_min[k]
        sel = np.flatnonzero(np.abs(t_min - t0) <= win_min)
        if sel.size == 0:
            continue
        km = sel[int(np.argmax(m_a[sel]))]
        p_err.append(float(m_a[km] - o_a[k]))
        p_rel.append(100.0 * float(m_a[km] - o_a[k]) / max(float(o_a[k]), 1e-9))
        dt_err.append(float(t_min[km] - t0) / 60.0)
    if not p_err:
        return dict(n_peaks=0)
    pe = np.asarray(p_err, dtype=float)
    de = np.asarray(dt_err, dtype=float)
    return dict(
        n_peaks=int(pe.size),
        peak_bias=round(float(np.mean(pe)), 3),
        peak_rmse=round(float(np.sqrt(np.mean(pe ** 2))), 3),
        peak_rel_bias_pct=round(float(np.mean(p_rel)), 2),
        timing_mean_h=round(float(np.mean(de)), 2),
        timing_mae_h=round(float(np.mean(np.abs(de))), 2),
    )


def _pick_col(headers: list[str], candidates: tuple[str, ...]) -> str | None:
    low = {h.strip().lower(): h for h in headers}
    for c in candidates:
        if c in low:
            return low[c]
    return None


_OBS_TIME = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2})(?::(\d{2})(?::\d{2}(?:[.,]\d+)?)?)?"
                       r"\s*(?:(Z|UTC|GMT)|([+-])(\d{2}):?(\d{2})?)?)?", re.I)


def _obs_time(text: str) -> np.datetime64:
    """Observation time as UTC, cut to the minute. A UTC offset is converted; without one the
    time is taken as UTC. Anything else after the time (``WIB``, ``PM``) is an error, because
    ignoring it would shift the series by hours."""
    m = _OBS_TIME.fullmatch(text.strip())
    if m is None:
        raise ValueError(f"observation time {text!r} not understood: write YYYY-MM-DDTHH:MM in UTC, "
                         "or add the offset from UTC, e.g. 2024-03-08T07:00+07:00")
    day, hh, mi, _, sign, oh, om = m.groups()
    t = np.datetime64(f"{day}T{hh or '00'}:{mi or '00'}", "m")
    if sign:
        off = np.timedelta64(int(oh) * 60 + int(om or 0), "m")
        t = t - off if sign == "+" else t + off
    return t


def insitu_series(run, point: str | None = None) -> dict:
    """Model series at one output point of a run loaded with ``plots.load_run``.

    One SWAN point table can hold many points (the request builder writes them all to ``PTS``), so
    ``point`` is a point's own name; the name of a table works when that table has one point.
    Without ``point`` the run must have exactly one. Returns ``name``, ``time``, ``hs``, ``tp``,
    ``tp_quantity`` (``TPS``, else ``RTP``) and ``dir``; raises ``ValueError`` with the names to
    choose from.
    """
    found, names = [], []
    for p in run.points:
        for i, name in enumerate(p.names):
            label = p.name if len(p.names) == 1 and name == f"{p.name}#1" else name
            if any(n == label and np.array_equal(q.xy[j], p.xy[i]) for q, j, n in found):
                continue                      # the same point in a second table
            found.append((p, i, label))
            names.append(label)
    if not found:
        raise ValueError("the run has no point output table with HS")
    choose = "points in this run: " + ", ".join(names)
    if point is None:
        hits = found
        if len(hits) > 1:
            raise ValueError(f"the run has {len(hits)} output points; name the one at the instrument "
                             f"with --point ({choose})")
    else:
        hits = [f for f in found if point in (f[2], f"{f[0].name}#{f[1] + 1}")] or \
               [f for f in found if point == f[0].name]
        if not hits:
            raise ValueError(f"point {point!r} not found ({choose})")
        if len(hits) > 1:
            raise ValueError(f"{point!r} stands for {len(hits)} output points ({choose})")
    p, i, label = hits[0]
    tp = next((q for q in ("TPS", "RTP") if p.has(q)), None)
    return dict(name=label, time=p.times, hs=p.var["HS"][:, i], tp=p.var[tp][:, i] if tp else None,
                tp_quantity=tp, dir=p.var["DIR"][:, i] if p.has("DIR") else None)


def read_insitu(path: str | Path, *, fmt: str = "auto", qc_ok=(1,)) -> dict:
    """Read user buoy / ADCP / AWAC observations (CSV, NDBC stdmet .txt, or CMEMS NetCDF).

    Times are UTC; a CSV time with an offset (``+07:00``) is converted to UTC.
    Returns ``{"time": datetime64[m], "hs": float[], "tp": float[]|None, "dir": float[]|None,
    "source": str, "format": str}``.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Observation file not found: {p}")
    ext = p.suffix.lower()
    if fmt == "auto":
        if ext in (".nc", ".nc4", ".cdf"):
            fmt = "cmems"
        elif ext in (".txt", ".stdmet"):
            first = p.read_text(encoding="utf-8", errors="replace").splitlines()[:2]
            fmt = "ndbc" if any("WVHT" in ln or "#YY" in ln for ln in first) else "csv"
        else:
            fmt = "csv"

    if fmt == "ndbc":
        times, hs, tp, dr = [], [], [], []
        header = None
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                toks = line.lstrip("#").split()
                if "WVHT" in toks:
                    header = toks
                continue
            if header is None:
                continue
            parts = line.split()
            if len(parts) < len(header):
                continue
            row = dict(zip(header, parts))
            yy = row.get("YY") or row.get("YYYY")
            mm, dd, hh = row.get("MM"), row.get("DD"), row.get("hh")
            mi = row.get("mm", "00")
            if not (yy and mm and dd and hh):
                continue
            if len(yy) == 2:
                yy = ("19" if int(yy) >= 70 else "20") + yy
            def _ndbc_f(val, sentinel=99.0):
                if val is None or val in ("MM", "99.00", "99.0", "999", "999.0"):
                    return float("nan")
                v = float(val)
                return float("nan") if v >= sentinel else v
            times.append(np.datetime64(f"{yy}-{mm}-{dd}T{hh}:{mi}", "m"))
            hs.append(_ndbc_f(row.get("WVHT"), 99.0))
            tp.append(_ndbc_f(row.get("DPD"), 99.0))
            dr.append(_ndbc_f(row.get("MWD"), 999.0))
        return {
            "time": np.array(times, dtype="datetime64[m]"),
            "hs": np.array(hs, dtype=float),
            "tp": np.array(tp, dtype=float) if np.isfinite(tp).any() else None,
            "dir": np.array(dr, dtype=float) if np.isfinite(dr).any() else None,
            "source": str(p.name),
            "format": "ndbc",
        }

    if fmt == "cmems":
        import netCDF4 as nc
        with nc.Dataset(p, "r") as ds:
            def _f(name):                    # missing samples are masked: NaN, not the fill value
                return np.ma.filled(np.ma.asarray(ds.variables[name][:], dtype=float), np.nan).reshape(-1)
            tvar = ds.variables["TIME"]
            dt_list = nc.num2date(tvar[:], units=tvar.units, calendar=getattr(tvar, "calendar", "standard"))
            times = np.array([np.datetime64(d.strftime("%Y-%m-%dT%H:%M"), "m") for d in dt_list], dtype="datetime64[m]")
            hs = _f("VHM0")
            if "VHM0_QC" in ds.variables:
                qc = np.asarray(ds.variables["VHM0_QC"][:], dtype=int).reshape(-1)
                hs = np.where(np.isin(qc, list(qc_ok)), hs, np.nan)
            tp = _f("VTPK") if "VTPK" in ds.variables else None
            dr = _f("VMDR") if "VMDR" in ds.variables else None
        return {"time": times, "hs": hs, "tp": tp, "dir": dr, "source": str(p.name), "format": "cmems"}

    # Generic CSV
    with p.open(encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        headers = reader.fieldnames or []
        c_time = _pick_col(headers, ("time", "datetime", "timestamp", "date", "utc"))
        c_hs = _pick_col(headers, ("hs", "hm0", "swh", "wvht", "hs_m", "vhm0"))
        c_tp = _pick_col(headers, ("tp", "dpd", "vtpk", "tp_s"))
        c_dir = _pick_col(headers, ("dir", "mwd", "vmdr", "direction", "dir_deg"))
        if not c_time or not c_hs:
            raise ValueError(f"CSV must contain time and Hs columns (found: {headers})")
        times, hs, tp, dr = [], [], [], []
        for row in reader:
            ts = (row.get(c_time) or "").strip()
            if not ts:
                continue
            times.append(_obs_time(ts))
            hs.append(float(row[c_hs]) if row.get(c_hs) not in (None, "", "NaN", "nan") else float("nan"))
            if c_tp:
                tp.append(float(row[c_tp]) if row.get(c_tp) not in (None, "", "NaN", "nan") else float("nan"))
            if c_dir:
                dr.append(float(row[c_dir]) if row.get(c_dir) not in (None, "", "NaN", "nan") else float("nan"))
    return {
        "time": np.array(times, dtype="datetime64[m]"),
        "hs": np.array(hs, dtype=float),
        "tp": np.array(tp, dtype=float) if c_tp else None,
        "dir": np.array(dr, dtype=float) if c_dir else None,
        "source": str(p.name),
        "format": "csv",
    }


def validate_insitu(
    model_time,
    model_hs,
    obs: str | Path | dict,
    *,
    model_tp=None,
    model_dir=None,
    outdir: str | Path | None = None,
    max_dt_min: float = 30.0,
    spinup_h: float = 12.0,
    title: str = "",
    plots: bool = True,
    theme=None,
) -> dict:
    """Validate a model point time series against in-situ buoy / ADCP / AWAC observations."""
    obs_d = read_insitu(obs) if isinstance(obs, (str, Path)) else dict(obs)
    mt = np.asarray(model_time, dtype="datetime64[m]")
    mh = np.asarray(model_hs, dtype=float)
    mtp = np.asarray(model_tp, dtype=float) if model_tp is not None else None
    mdr = np.asarray(model_dir, dtype=float) if model_dir is not None else None

    ot = np.asarray(obs_d["time"], dtype="datetime64[m]")
    oh = np.asarray(obs_d["hs"], dtype=float)
    otp = np.asarray(obs_d["tp"], dtype=float) if obs_d.get("tp") is not None else None
    odr = np.asarray(obs_d["dir"], dtype=float) if obs_d.get("dir") is not None else None

    # Exclude spin-up at start of model series
    t_start = mt[0] + np.timedelta64(int(round(spinup_h * 60)), "m") if mt.size else np.datetime64("NaT", "m")
    mt_i = mt.astype("int64")
    ot_i = ot.astype("int64")
    tol = float(max_dt_min)

    col_t, col_mh, col_oh, col_mtp, col_otp, col_mdr, col_odr = [], [], [], [], [], [], []
    for k in range(ot.size):
        if ot[k] < t_start or not np.isfinite(oh[k]):
            continue
        j = int(np.argmin(np.abs(mt_i - ot_i[k])))
        if abs(mt_i[j] - ot_i[k]) <= tol and np.isfinite(mh[j]):
            col_t.append(ot[k])
            col_mh.append(mh[j])
            col_oh.append(oh[k])
            if mtp is not None and otp is not None:
                col_mtp.append(mtp[j]); col_otp.append(otp[k])
            if mdr is not None and odr is not None:
                col_mdr.append(mdr[j]); col_odr.append(odr[k])

    t_c = np.array(col_t, dtype="datetime64[m]")
    mh_c = np.array(col_mh, dtype=float)
    oh_c = np.array(col_oh, dtype=float)

    hs_st = stats(mh_c, oh_c)
    pk_st = peak_timing_stats(t_c, mh_c, oh_c) if t_c.size >= 10 else dict(n_peaks=0)
    tp_st = stats(col_mtp, col_otp) if col_mtp else None
    dr_st = dir_stats(col_mdr, col_odr) if col_mdr else None

    from .standards import standards_meta
    res = {
        "source": obs_d.get("source", "in-situ"),
        "format": obs_d.get("format", "dict"),
        "spinup_h": float(spinup_h),
        "max_dt_min": float(max_dt_min),
        "hs": hs_st,
        "peaks_and_timing": pk_st,
        "tp": tp_st,
        "dir": dr_st,
        "figures": [],
        "standards_meta": standards_meta(
            workflow="insitu_validation",
            standards=["IEC TS 62600-101 Cl. 7.6", "BS 6349-1-1:2013 Cl. 6.2 & 10"],
            defaulted_inputs=[f"spinup_h={spinup_h:g}h", f"max_dt_min={max_dt_min:g}min"],
        ),
    }

    if outdir is not None:
        out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
        (out / "insitu_stats.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
        with (out / "insitu_colocated.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            cols = {"obs_hs": oh_c, "model_hs": mh_c}
            if col_mtp:
                cols.update(obs_tp=col_otp, model_tp=col_mtp)
            if col_mdr:
                cols.update(obs_dir=col_odr, model_dir=col_mdr)
            w.writerow(["time", *cols])
            for ti, *vals in zip(t_c, *cols.values()):
                w.writerow([str(ti), *(f"{v:.4f}" if np.isfinite(v) else "" for v in vals)])
        if plots and t_c.size >= 3:
            try:
                f_ts = plot_validation_timeseries(
                    t_c, oh_c, mh_c, out / "insitu_timeseries.png",
                    title=title or f"In-situ validation ({res['source']})", theme=theme,
                )
                res["figures"] = [str(f_ts)]
                if t_c.size >= 5:
                    f_qq = plot_qq(
                        oh_c, mh_c, out / "insitu_qq.png",
                        title=title or f"In-situ Q-Q ({res['source']})", theme=theme,
                    )
                    res["figures"].insert(0, str(f_qq))
            except ImportError:
                pass
        md_lines = [
            f"# In-situ Validation: {title or res['source']}",
            "",
            f"- Matched points: **{hs_st.get('n', 0)}** (spin-up {spinup_h:g} h excluded, tolerance ±{max_dt_min:g} min).",
        ]
        if hs_st.get("n"):
            md_lines.extend([
                "",
                "| Metric | Hs |",
                "|---|---|",
                f"| Bias (m) | {hs_st['bias']:+.3f} |",
                f"| MAE (m) | {hs_st['mae']:.3f} |",
                f"| RMSE (m) | {hs_st['rmse']:.3f} |",
                f"| SI | {hs_st['si']:.3f} |",
                f"| HH (Hanna–Heinold) | {hs_st['hh']:.3f} |",
                f"| Willmott d | {hs_st['willmott_d']:.3f} |",
                f"| r | {hs_st['r']:.3f} |",
                f"| Symmetric slope | {hs_st['slope']:.3f} |",
            ])
        if tp_st and tp_st["n"]:
            md_lines.append(f"\n- Peak period Tp (n={tp_st['n']}): bias {tp_st['bias']:+.2f} s, "
                            f"MAE {tp_st['mae']:.2f} s, RMSE {tp_st['rmse']:.2f} s.")
        if dr_st and dr_st["n"]:
            md_lines.append(f"\n- Direction (n={dr_st['n']}): bias {dr_st['bias_deg']:+.1f}°, "
                            f"MAE {dr_st['mae_deg']:.1f}°, RMSE {dr_st['rmse_deg']:.1f}°.")
        if pk_st.get("n_peaks"):
            md_lines.append(
                f"\n- Storm peaks (n={pk_st['n_peaks']}): peak bias {pk_st['peak_bias']:+.2f} m "
                f"({pk_st['peak_rel_bias_pct']:+.1f}%), timing mean {pk_st['timing_mean_h']:+.2f} h "
                f"(MAE {pk_st['timing_mae_h']:.2f} h)."
            )
        (out / "insitu.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return res


def summarise(col: list[dict], min_coast_km: float) -> dict:
    used = [r for r in col if r["use"]]
    near = [r for r in col if r["why"].startswith("within") and np.isfinite(r["model_hs"])]
    res = dict(min_coast_km=min_coast_km, n_points_in_box=len(col),
               n_passes=len({r["pass"] for r in used}),
               missions=sorted({r["mission"] for r in used}),
               excluded={}, swan=stats([r["model_hs"] for r in used], [r["hs"] for r in used]),
               swan_near_coast=stats([r["model_hs"] for r in near], [r["hs"] for r in near]))
    for r in col:
        if not r["use"]:
            res["excluded"][r["why"]] = res["excluded"].get(r["why"], 0) + 1
    if any(np.isfinite(r.get("era5_hs", np.nan)) for r in used):
        both = [r for r in used if np.isfinite(r["era5_hs"])]
        res["era5"] = stats([r["era5_hs"] for r in both], [r["hs"] for r in both])
        res["swan_same_points"] = stats([r["model_hs"] for r in both], [r["hs"] for r in both])
    passes = []
    for pid in sorted({r["pass"] for r in used}):
        p = [r for r in used if r["pass"] == pid]
        s = stats([r["model_hs"] for r in p], [r["hs"] for r in p])
        s.update(pass_id=pid, mission=p[0]["mission"], time=p[len(p) // 2]["time"].strftime("%Y-%m-%d %H:%M"),
                 grids=sorted({r["grid"] for r in p}))
        if "era5" in res:
            s["era5_bias"] = stats([r["era5_hs"] for r in p], [r["hs"] for r in p]).get("bias")
        passes.append(s)
    res["passes"] = passes
    res["by_mission"] = {ms: stats([r["model_hs"] for r in used if r["mission"] == ms],
                                   [r["hs"] for r in used if r["mission"] == ms]) for ms in res["missions"]}
    return res


def _fmt(s, key, f="{:+.2f}"):
    v = s.get(key)
    return "–" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f.format(v)


def report_md(res: dict, title: str) -> str:
    L = [f"# Altimetry check: {title}", ""]
    s = res["swan"]
    if not s.get("n"):
        L += ["No usable altimeter points: " + ", ".join(f"{k} {v}" for k, v in res["excluded"].items()), ""]
        return "\n".join(L)
    L += [f"{s['n']} altimeter points from {res['n_passes']} passes ({', '.join(res['missions'])}), "
          f"at least {res['min_coast_km']:g} km from the coast.", "",
          "| Source | n | mean obs (m) | mean model (m) | bias (m) | RMSE (m) | SI | r | slope |",
          "|---|---|---|---|---|---|---|---|---|"]

    def row(name, st):
        return (f"| {name} | {st.get('n', 0)} | {_fmt(st, 'obs_mean', '{:.2f}')} | {_fmt(st, 'model_mean', '{:.2f}')} | "
                f"{_fmt(st, 'bias')} | {_fmt(st, 'rmse', '{:.2f}')} | {_fmt(st, 'si', '{:.2f}')} | "
                f"{_fmt(st, 'r', '{:.2f}')} | {_fmt(st, 'slope', '{:.2f}')} |")
    L.append(row("SWAN", s))
    if "era5" in res:
        if res["swan_same_points"].get("n") != s["n"]:
            L.append(row("SWAN (points with ERA5)", res["swan_same_points"]))
        L.append(row("ERA5 (forcing)", res["era5"]))
    if res["swan_near_coast"].get("n"):
        L.append(row(f"SWAN, < {res['min_coast_km']:g} km from coast (not trusted)", res["swan_near_coast"]))
    L += ["", "## Passes", "", "| pass | mission | time (UTC) | n | mean obs | bias SWAN | bias ERA5 | grid |",
          "|---|---|---|---|---|---|---|---|"]
    for p in res["passes"]:
        L.append(f"| {p['pass_id']} | {p['mission']} | {p['time']} | {p['n']} | {_fmt(p, 'obs_mean', '{:.2f}')} | "
                 f"{_fmt(p, 'bias')} | {_fmt(p, 'era5_bias')} | {', '.join(p['grids'])} |")
    L += ["", "Excluded points: " + (", ".join(f"{k}: {v}" for k, v in sorted(res["excluded"].items())) or "none"), "",
          "Bias = mean(model - altimeter); SI = RMSE / mean altimeter Hs; slope = sqrt(sum m² / sum o²). "
          "Points one second apart on a pass are not independent, so judge by the number of passes too.", "",
          "Altimetry: IMOS / Ribal & Young multi-mission altimeter database, calibrated Ku-band Hs "
          "(CC BY 4.0, sourced from Australia's Integrated Marine Observing System).", ""]
    return "\n".join(L)


def write_colocated(col, path):
    keys = OBS_FIELDS + ["pass", "grid", "model_hs", "era5_hs", "use", "why"]
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in col:
            w.writerow({**{k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in r.items()},
                        "time": r["time"].strftime("%Y-%m-%dT%H:%M:%S")})


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def plot_scatter(col, res, out, title="", theme=None):
    from . import style
    plt = style.use(theme)
    used = [r for r in col if r["use"]]
    near = [r for r in col if r["why"].startswith("within") and np.isfinite(r["model_hs"])]
    panels = [("model_hs", "SWAN", res["swan"])]
    if "era5" in res:
        panels.append(("era5_hs", "ERA5 (forcing)", res["era5"]))
    fig, axs = plt.subplots(1, len(panels), figsize=(4.3 * len(panels) + 0.6, 4.4), squeeze=False)
    vals = [r["hs"] for r in used + near] + [r[k] for k, _, _ in panels for r in used if np.isfinite(r[k])]
    lim = (0, max(vals) * 1.12 if vals else 1)
    missions = res["missions"]
    for ax, (k, lab, st) in zip(axs[0], panels):
        ax.plot(lim, lim, color=style.color("reference", theme), lw=1, ls="--", zorder=1)
        if k == "model_hs" and near:
            ax.scatter([r["hs"] for r in near], [r[k] for r in near], s=16, facecolor="none",
                       edgecolor=style.color("border", theme),
                       lw=0.8, zorder=2, label=f"< {res['min_coast_km']:g} km from coast (not scored)")
        for i, ms in enumerate(missions):
            p = [r for r in used if r["mission"] == ms and np.isfinite(r[k])]
            ax.scatter([r["hs"] for r in p], [r[k] for r in p], s=20, color=style.series(i, theme),
                       edgecolor=style.color("white", theme), lw=0.5, zorder=3, label=ms)
        if st.get("n"):
            ax.text(0.04, 0.96, f"bias {st['bias']:+.2f} m\nRMSE {st['rmse']:.2f} m\nSI {st['si']:.2f}\n"
                    f"r {st['r']:.2f}\nn {st['n']} ({res['n_passes']} passes)",
                    transform=ax.transAxes, va="top", fontsize=8)
        ax.set_xlim(lim)
        ax.set_ylim(lim)
        ax.set_aspect("equal")
        ax.set_xlabel("Altimeter Hs (m)")
        ax.set_ylabel(f"{lab} Hs (m)")
        ax.grid(True)
    axs[0][0].legend(fontsize=7, loc="lower right")
    fig.suptitle(f"{title}: model vs satellite altimetry (dashed: 1:1)", x=0.02, y=0.98, ha="left", fontsize=10)
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "G1",
        "caption": f"{title}: SWAN vs satellite altimetry Hs scatter (n={res['swan'].get('n', 0)}, {res['n_passes']} passes).",
        "units": {"Hs": "m"},
        "source_footer": "Source: SWAN 41.51 + IMOS satellite altimetry",
    })


def plot_tracks(col, res, rundir, out, title="", theme=None):
    """Altimeter points on the run's domain, coloured by SWAN minus altimeter."""
    from . import style
    from .plots import _draw_land_and_depth, _setup_xy_axes, _draw_nests, _halo, load_run
    plt = style.use(theme)
    run = load_run(rundir)
    m = run.maps[0]
    fig, ax = plt.subplots(figsize=(7.4, 6.2))
    ax.set_facecolor(style.color("light_fill", theme))
    _draw_land_and_depth(ax, run, m, contours=True)
    _draw_nests(ax, run, label=False)
    other = [r for r in col if not r["use"]]
    ax.scatter([r["lon"] for r in other], [r["lat"] for r in other], s=10, facecolor="none",
               edgecolor=style.color("reference", theme), lw=0.7, zorder=5, label="not scored (coast, flag, spin-up)")
    used = [r for r in col if r["use"]]
    sc = None
    if used:
        d = np.array([r["model_hs"] - r["hs"] for r in used])
        lim = max(0.25, float(np.nanmax(np.abs(d))))
        sc = ax.scatter([r["lon"] for r in used], [r["lat"] for r in used], c=d, cmap=style.cmap("difference", theme),
                        norm=style.norm("difference", -lim, lim), s=26, edgecolor=style.color("coast", theme),
                        lw=0.4, zorder=6)
        cb = fig.colorbar(sc, ax=ax, shrink=0.8, pad=0.02)
        cb.set_label("SWAN − altimeter Hs (m)")
    for p in (res["passes"] if len(res["passes"]) <= 8 else []):     # labels only while they stay legible
        pts = [r for r in used if r["pass"] == p["pass_id"]]
        r0 = max(pts, key=lambda r: r["lat"])
        ax.annotate(f"{p['mission']}\n{p['time'][5:]}", (r0["lon"], r0["lat"]), xytext=(4, 2),
                    textcoords="offset points", fontsize=6.5, path_effects=_halo(), zorder=7)
    _setup_xy_axes(ax, run, m.x, m.y)
    ax.legend(fontsize=7, loc="lower left")
    ax.set_title(f"{title}: altimeter tracks, {len(res['passes'])} scored passes "
                 f"(filled: scored, colour = SWAN − altimeter)", loc="left")
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "G5",
        "caption": f"{title}: spatial bias map along {len(res['passes'])} scored satellite altimeter tracks.",
        "units": {"dHs": "m"},
        "source_footer": "Source: SWAN 41.51 + IMOS satellite altimetry",
    })


def plot_passes(col, res, out, title="", max_panels=12, theme=None):
    """Hs along each scored pass: altimeter dots, SWAN line, ERA5 dashed. With more than
    ``max_panels`` passes, the passes with the most scored points are drawn (in time order)."""
    from . import style
    plt = style.use(theme)
    passes = res["passes"]
    if not passes:
        return None
    shown = sorted(sorted(passes, key=lambda p: -p["n"])[:max_panels], key=lambda p: p["pass_id"])
    pids = [p["pass_id"] for p in shown]
    n = len(pids)
    nc = min(3, n)
    nr = math.ceil(n / nc)
    fig, axs = plt.subplots(nr, nc, figsize=(3.6 * nc, 2.7 * nr), squeeze=False, sharey=True)
    for ax in axs.flat[n:]:
        ax.set_visible(False)
    for ax, pid, p in zip(axs.flat, pids, shown):
        pts = sorted([r for r in col if r["pass"] == pid], key=lambda r: r["lat"])
        lat = np.array([r["lat"] for r in pts])
        near = np.array([r["why"].startswith("within") for r in pts])
        for i in np.where(near)[0]:
            ax.axvspan(lat[i] - 0.03, lat[i] + 0.03, color=style.color("light_fill", theme), lw=0, zorder=0)
        use = np.array([r["use"] for r in pts])
        ax.plot(lat, [r["model_hs"] for r in pts], color=style.color("model", theme), lw=2, label="SWAN", zorder=3)
        if "era5" in res:
            ax.plot(lat, [r["era5_hs"] for r in pts], color=style.color("observed", theme), lw=1.6, ls="--",
                    label="ERA5", zorder=2)
        hs = np.array([r["hs"] for r in pts])
        ax.scatter(lat[use], hs[use], s=14, color=style.color("coast", theme), zorder=4, label="altimeter")
        ax.scatter(lat[~use], hs[~use], s=14, facecolor="none", edgecolor=style.color("reference", theme),
                   lw=0.8, zorder=4, label="altimeter, not scored")
        ax.set_title(f"{p['mission']} {p['time']}  bias {p['bias']:+.2f} m", loc="left", fontsize=8)
        ax.set_xlabel("Latitude (°)")
        ax.grid(True, axis="y")
    for row in axs:
        row[0].set_ylabel("Hs (m)")
    ymax = max([r["hs"] for r in col if r["use"]] + [r["model_hs"] for r in col if np.isfinite(r["model_hs"])])
    axs[0][0].set_ylim(0, min(ymax * 1.25, 15))
    axs.flat[0].legend(fontsize=6.5, loc="lower left")
    what = "each altimeter pass" if n == len(passes) else f"the {n} longest of {len(passes)} altimeter passes"
    fig.suptitle(f"{title}: Hs along {what} (grey band: within {res['min_coast_km']:g} km of the coast)",
                 x=0.02, ha="left", fontsize=10)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.35 / (2.7 * nr)))
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "G3",
        "caption": f"{title}: Hs along {what}.",
        "units": {"Hs": "m"},
        "source_footer": "Source: SWAN 41.51 + IMOS satellite altimetry",
    })


def plot_qq(obs, model, out, *, label: str = "SWAN", title: str = "", theme=None):
    """Quantile-quantile plot (G2) from P1 to P99.9 against the 1:1 line."""
    from . import style
    plt = style.use(theme)
    o = np.asarray(obs, dtype=float)
    m = np.asarray(model, dtype=float)
    ok = np.isfinite(o) & np.isfinite(m)
    o, m = o[ok], m[ok]
    if o.size < 5:
        raise ValueError("plot_qq requires at least 5 finite pairs")
    probs = np.concatenate([np.linspace(1, 95, 48), [97, 98, 99, 99.5, 99.9]])
    qo = np.percentile(o, probs)
    qm = np.percentile(m, probs)
    lim = (0.0, float(max(qo.max(), qm.max())) * 1.08)

    fig, ax = plt.subplots(figsize=(5.4, 5.2))
    ax.plot(lim, lim, color=style.color("reference", theme), ls="--", lw=1.0, label="1:1")
    ax.plot(qo, qm, "-o", color=style.color("model", theme), ms=3.5, lw=1.4, label=f"{label} vs obs (n={o.size})")
    for p in (50, 90, 99):
        idx = int(np.argmin(np.abs(probs - p)))
        ax.scatter([qo[idx]], [qm[idx]], color=style.color("observed", theme), s=32, zorder=5)
        ax.annotate(f"P{p}", (qo[idx], qm[idx]), xytext=(5, -8), textcoords="offset points",
                    fontsize=7.5, color=style.color("observed", theme))
    ax.set_xlim(lim); ax.set_ylim(lim); ax.set_aspect("equal")
    ax.set_xlabel("Observed Hs quantiles (m)")
    ax.set_ylabel(f"{label} Hs quantiles (m)")
    ax.set_title(title or f"Q-Q plot: {label} vs observations (P1–P99.9, n={o.size})")
    ax.grid(True)
    ax.legend(loc="upper left")
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "G2",
        "caption": f"Quantile-quantile plot (P1–P99.9) of {label} vs observed Hs (n={o.size}).",
        "units": {"Hs": "m"},
        "source_footer": "Source: SWAN 41.51 validation",
    })


def plot_validation_timeseries(times, obs, model, out, *, label: str = "SWAN", title: str = "", theme=None):
    """Validation time series (G3): observed dots, model line, and lower error panel with skill box."""
    import matplotlib.dates as mdates
    from . import style
    plt = style.use(theme)
    t = np.asarray(times)
    o = np.asarray(obs, dtype=float)
    m = np.asarray(model, dtype=float)
    ok = np.isfinite(o) & np.isfinite(m)
    err = m - o
    bias = float(np.mean(err[ok])) if ok.any() else float("nan")
    rmse = float(np.sqrt(np.mean(err[ok] ** 2))) if ok.any() else float("nan")
    si = rmse / float(np.mean(o[ok])) if ok.any() and np.mean(o[ok]) > 0 else float("nan")
    r = float(np.corrcoef(o[ok], m[ok])[0, 1]) if ok.sum() > 1 else float("nan")
    denom = float(np.sqrt(np.sum(o[ok] * m[ok]))) if ok.any() else float("nan")
    hh = float(np.sqrt(np.sum(err[ok] ** 2)) / denom) if denom and np.isfinite(denom) and denom > 0 else float("nan")

    fig, axs = plt.subplots(2, 1, figsize=(8.2, 5.2), sharex=True, gridspec_kw={"height_ratios": [2.2, 1.0]})
    axs[0].plot(t, m, color=style.color("model", theme), lw=1.6, label=label)
    axs[0].scatter(t[ok], o[ok], color=style.color("observed", theme), s=16, zorder=4, label="Observed")
    axs[0].set_ylabel("Hs (m)")
    axs[0].set_ylim(bottom=0)
    axs[0].grid(True)
    axs[0].legend(loc="upper left")
    axs[0].text(0.99, 0.96, f"n = {int(ok.sum())}\nbias = {bias:+.2f} m\nRMSE = {rmse:.2f} m\nSI = {si:.2f}\nr = {r:.2f}\nHH = {hh:.2f}",
                transform=axs[0].transAxes, ha="right", va="top", fontsize=7.5,
                bbox=dict(facecolor=style.color("background", theme), edgecolor=style.color("border", theme), alpha=0.85))
    axs[0].set_title(title or f"Validation time series: {label} vs observations (UTC)", loc="left")

    axs[1].axhline(0, color=style.color("reference", theme), ls="--", lw=0.9)
    axs[1].vlines(t[ok], 0, err[ok], color=style.color("model", theme), lw=1.0, alpha=0.7)
    axs[1].scatter(t[ok], err[ok], color=style.color("model", theme), s=12, zorder=3)
    axs[1].set_ylabel(f"{label} − obs (m)")
    axs[1].set_xlabel("Time (UTC)")
    axs[1].grid(True)
    if np.issubdtype(t.dtype, np.datetime64) or (len(t) and hasattr(t[0], "year")):
        loc = mdates.AutoDateLocator()
        axs[1].xaxis.set_major_locator(loc)
        axs[1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))
    fig.tight_layout()
    return style.save(fig, out, theme=theme, close=True, meta={
        "figure_id": "G3",
        "caption": f"Validation time series and residuals for {label} vs observations (n={int(ok.sum())}, RMSE={rmse:.2f} m, HH={hh:.2f}).",
        "units": {"Hs": "m", "error": "m"},
        "source_footer": "Source: SWAN 41.51 validation",
    })


# ---------------------------------------------------------------------------
def validate_run(rundirs, *, obs=None, outdir=None, min_coast_km=15.0, qc_ok=(1,), spinup_h=12.0,
                 missions=None, era5=None, plots=True, nested=True, title=None, theme=None, log=None) -> dict:
    """Fetch (or read the ``obs`` CSV), colocate, score and draw. ``rundirs`` is one run
    folder or several (e.g. consecutive months of the same site), scored together.
    Writes into ``outdir`` (default RUNDIR/validation of the first run); returns the stats."""
    if isinstance(rundirs, (str, Path)):
        rundirs = [rundirs]
    rundirs = [Path(r) for r in rundirs]
    outdir = Path(outdir) if outdir else rundirs[0] / "validation"
    outdir.mkdir(parents=True, exist_ok=True)
    infos = [run_info(r) for r in rundirs]
    if not all(i[3] for i in infos):
        raise ValueError("altimetry needs runs in lon/lat (coordinates: spherical)")
    bbox = (min(i[0][0] for i in infos), min(i[0][1] for i in infos),
            max(i[0][2] for i in infos), max(i[0][3] for i in infos))
    starts = [i[1] for i in infos if i[1] is not None]
    ends = [i[2] for i in infos if i[2] is not None]
    t0, t1 = (min(starts), max(ends)) if starts else (None, None)
    if obs:
        rows = read_obs_csv(obs)
    else:
        if t0 is None:
            raise ValueError("stationary run: give the altimetry CSV (--obs) for the period it stands for")
        rows = fetch_altimetry(bbox, t0, t1, missions=missions or active_missions(t0, t1), log=log)
        write_obs_csv(rows, outdir / "altimetry_obs.csv")
    e5 = None
    if era5 == "auto":
        from .fetch import era5 as fetch_era5
        p = outdir / "era5_baseline.nc"
        if not p.exists():
            fetch_era5(bbox, t0, t1, p, log=log or (lambda *_: None))
        e5 = ERA5Hs(p)
    elif era5:
        e5 = ERA5Hs(era5)
    grids = []
    for r in rundirs:
        grids += model_grids(r, nested=nested)
    grids.sort(key=lambda g: g.res)
    col = colocate(rows, grids, min_coast_km=min_coast_km, qc_ok=tuple(qc_ok), spinup_h=spinup_h, era5=e5)
    res = summarise(col, min_coast_km)
    from .standards import standards_meta
    res.update(runs=[str(r) for r in rundirs], bbox=bbox, start=str(t0), end=str(t1),
               grids=sorted({g.name for g in grids}), qc_ok=list(qc_ok), spinup_h=spinup_h,
               standards_meta=standards_meta(
                   workflow="validation",
                   standards=["IEC TS 62600-101 Cl. 6-7", "ISO 19901-1 Cl. 5.4 & 11", "BS 6349-1-1:2013 Cl. 6.2, Cl. 10 & Annex B"],
                   datum="unspecified (altimetry Hs independent of datum)",
                   not_assessed=["in_situ_wave_buoy", "in_situ_tide_gauge"],
                   caveats=[
                       f"Altimetry scored only >= {min_coast_km:g} km from coast, QC in {list(qc_ok)}, after {spinup_h:g} h spin-up",
                       "Does not validate nearshore/harbour wave heights inside the coast buffer",
                   ],
               ))
    write_colocated(col, outdir / "colocated.csv")
    (outdir / "stats.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    title = title or (grids[-1].name if grids else rundirs[0].name)
    (outdir / "altimetry.md").write_text(report_md(res, title), encoding="utf-8")
    res["figures"] = []
    if plots and res["swan"].get("n"):
        used_rows = [r for r in col if r["use"] and np.isfinite(r["model_hs"])]
        jobs = [
            (plot_scatter, (col, res, outdir / "altimetry_scatter.png", title)),
            (plot_tracks, (col, res, rundirs[0], outdir / "altimetry_tracks.png", title)),
            (plot_passes, (col, res, outdir / "altimetry_passes.png", title)),
        ]
        if len(used_rows) >= 5:
            jobs.append((plot_qq, ([r["hs"] for r in used_rows], [r["model_hs"] for r in used_rows], outdir / "qq_hs.png")))
        for fn, args in jobs:
            try:
                f = fn(*args, theme=theme)
                if f:
                    res["figures"].append(str(f))
            except ImportError:
                break
            except Exception as e:  # noqa: BLE001 - figures must not sink the numbers
                if log:
                    log(f"figure {fn.__name__} failed: {type(e).__name__}: {e}")
    return res
