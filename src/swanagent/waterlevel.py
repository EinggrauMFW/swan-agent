"""Still water level (tide + surge + mean sea level) for design storms.

The storm runs of scripts/design_waves.py were made at mean sea level. This module gives
each storm the water level it really met, from the GTSM reanalysis (swanagent.gtsm):

* storms inside the months fetched hourly get the GTSM total water level hour by hour
  (tide + surge + mean sea level of that year) - this is what the SWAN runs read;
* every other storm of the catalogue gets a harmonic tide prediction (constituents fitted
  to the hourly GTSM tide) plus that year's mean sea level plus the day's maximum surge
  (GTSM daily maxima) - the surge varies slowly and is small here, so the daily maximum
  is a mild over-estimate;
* storms after the end of GTSM (2024) get the harmonic tide and the last year's mean sea
  level, no surge.

The level a storm "meets" is the highest still water level within ``half_window`` hours
of the offshore peak: the storm's waves last longer than half a tidal cycle, so the
largest nearshore Hs of a depth-limited point comes at the high water nearest the peak.

Tide levels (HAT, MHWS, MSL, MLWS, LAT) come from 19 years of the harmonic prediction;
extreme still water levels from the annual maxima of the GTSM daily maxima (GEV).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

CONSTITUENTS = ["M2", "S2", "N2", "K2", "K1", "O1", "P1", "Q1", "2N2", "MU2", "NU2", "L2", "T2",
                "J1", "OO1", "M4", "MS4", "MN4", "M3", "MK3", "MM", "MF"]


def _utide_time(t):
    """datetime64 -> Python datetimes (utide converts them with its own epoch)."""
    return np.asarray(t, "datetime64[s]").astype(object)


@dataclass
class TideModel:
    coef: object            # utide coefficient Bunch
    lat: float
    rms: float              # fit residual RMS (m)
    std: float              # standard deviation of the fitted tide (m)
    dropped_days: int = 0   # days left out of the robust fit

    def predict(self, t) -> np.ndarray:
        import utide
        t = np.asarray(t, "datetime64[m]")
        r = utide.reconstruct(_utide_time(t), self.coef, verbose=False)
        return np.asarray(r.h, float) - float(self.coef.mean)          # tide about its mean

    def amplitudes(self) -> dict:
        return {str(n): float(a) for n, a in zip(self.coef.name, self.coef.A)}


def fit_tide(t, tide, lat: float, constituents=CONSTITUENTS, nodal: bool = True, robust: bool = True) -> TideModel:
    """Least-squares harmonic fit (utide, nodal corrections included) to an hourly tide
    series that may have gaps (e.g. scattered months over decades). ``robust``: refit once
    without the days whose residual RMS is more than 4 times the median day's (and above
    5 cm), e.g. a forecast file with a broken tide."""
    import utide
    t = np.asarray(t, "datetime64[m]")
    h = np.asarray(tide, float)
    ok = np.isfinite(h)
    dropped = 0
    for it in range(2 if robust else 1):
        coef = utide.solve(_utide_time(t[ok]), h[ok], lat=lat, method="ols", conf_int="none",
                           constit=list(constituents), trend=False, nodal=nodal, verbose=False)
        model = TideModel(coef, lat, 0.0, 0.0)
        if it == 0 and robust:
            e = np.full(len(h), np.nan)
            e[ok] = h[ok] - model.predict(t[ok]) - float(coef.mean)
            days = t.astype("datetime64[D]")
            ud, inv = np.unique(days, return_inverse=True)
            ss = np.bincount(inv, np.where(ok, e ** 2, 0.0)); nn = np.bincount(inv, ok.astype(float))
            drms = np.sqrt(ss / np.maximum(nn, 1))
            bad = (drms > max(4 * np.median(drms[nn > 0]), 0.05)) & (nn > 0)
            if not bad.any():
                break
            dropped = int(bad.sum())
            ok &= ~bad[inv]
    fit = model.predict(t[ok]) + float(model.coef.mean)
    model.rms = float(np.sqrt(np.mean((fit - h[ok]) ** 2)))
    model.std = float(np.std(h[ok]))
    model.dropped_days = dropped
    return model


def tide_levels(model: TideModel, start="2006-01-01", end="2025-01-01", msl: float = 0.0) -> dict:
    """HAT, MHWS, MHWN, MSL, MLWN, MLWS, LAT (m, about mean sea level + ``msl``) from an hourly
    prediction over ``start``..``end`` (19 years covers the nodal cycle). Springs/neaps from
    the M2 and S2 amplitudes (the usual semidiurnal definitions; on a mixed tide they are
    indicative)."""
    t = np.arange(np.datetime64(start, "m"), np.datetime64(end, "m"), np.timedelta64(60, "m"))
    h = model.predict(t)
    a = model.amplitudes()
    m2, s2 = a.get("M2", 0.0), a.get("S2", 0.0)
    return {"HAT": float(h.max()) + msl, "MHWS": m2 + s2 + msl, "MHWN": m2 - s2 + msl, "MSL": msl,
            "MLWN": -(m2 - s2) + msl, "MLWS": -(m2 + s2) + msl, "LAT": float(h.min()) + msl,
            "form_factor": (a.get("K1", 0) + a.get("O1", 0)) / max(m2 + s2, 1e-9)}


class StormLevels:
    """Still water level at a point for any hour, from the GTSM parts (hourly where fetched,
    else harmonic tide + yearly mean sea level + daily-maximum surge).

    The tide constituents are fitted to ``tide_series`` = (time, level) when given (e.g.
    a year of STOFS-2D-Global harmonic tide, ``tide_from_grid``), else to the hourly GTSM
    tide. Mean sea level per year comes from the hourly GTSM parts (total - tide - surge)
    or, without them, from the daily maxima (median of total max - surge max - predicted
    tide max of the day)."""

    def __init__(self, gtsm_folder, lon: float, lat: float, log=print, nodal: bool = True, tide_series=None):
        from . import gtsm as G
        self.t = self.total = self.surge = self.tide = None
        self.td = self.total_dmax = self.surge_dmax = None
        self.station = None
        if gtsm_folder is not None:
            try:
                self.t, v, self.station = G.load(gtsm_folder, lon, lat, "hourly")
                self.total, self.surge, self.tide = v["total"], v.get("surge"), v.get("tide")
            except FileNotFoundError:
                pass
            try:
                self.td, vd, st = G.load(gtsm_folder, lon, lat, "daily_maximum")
                self.td = self.td.astype("datetime64[D]")
                self.total_dmax, self.surge_dmax = vd["total"], vd.get("surge")
                self.station = self.station or st
            except FileNotFoundError:
                pass
            if self.station is None:
                raise FileNotFoundError(f"no GTSM parts in {gtsm_folder}")
        elif tide_series is None:
            raise ValueError("give GTSM parts, tide_series or both")
        if tide_series is not None:
            tt, hh = tide_series
            self.model = fit_tide(tt, hh, lat, nodal=nodal)
            self.tide_source = (f"{np.isfinite(hh).sum()} hourly values given ({str(np.min(tt))[:10]} to {str(np.max(tt))[:10]}"
                                + (f", {self.model.dropped_days} outlier days left out)" if self.model.dropped_days else ")"))
        elif self.tide is not None:
            self.model = fit_tide(self.t, self.tide, lat, nodal=nodal)
            self.tide_source = f"{np.isfinite(self.tide).sum()} hourly GTSM tide values"
        else:
            raise ValueError("no hourly tide to fit: give tide_series or hourly GTSM parts with tidal_elevation")
        log((f"GTSM station {self.station['station']} at {self.station['lon']:.3f}E {self.station['lat']:.3f}N "
             f"({self.station['km']:.1f} km from the point); " if self.station else "tide only (no GTSM: no surge, MSL 0); ")
            + f"harmonic fit to {self.tide_source}: "
            f"residual {self.model.rms * 100:.1f} cm RMS of a {self.model.std * 100:.0f} cm tide")
        self.msl_year = {}
        if self.t is not None and self.tide is None:          # hourly parts without tidal_elevation
            self.tide = self.model.predict(self.t)
        if self.t is not None and self.surge is None:
            self.surge = np.zeros(len(self.t))
        if self.tide is not None and self.surge is not None:
            rest = self.total - self.tide - self.surge
            yr = self.t.astype("datetime64[Y]").astype(int) + 1970
            self.msl_year = {int(y): float(np.nanmean(rest[yr == y])) for y in np.unique(yr)}
        if self.td is not None and self.surge_dmax is not None:
            yrd = self.td.astype("datetime64[Y]").astype(int) + 1970
            hrs = (self.td.astype("datetime64[h]")[:, None] + np.arange(24).astype("timedelta64[h]")).ravel()
            tmax = self.model.predict(hrs).reshape(-1, 24).max(axis=1)
            rest = self.total_dmax - self.surge_dmax - tmax
            for y in np.unique(yrd):
                self.msl_year.setdefault(int(y), float(np.nanmedian(rest[yrd == y])))
        if not self.msl_year:
            self.msl_year = {2000: 0.0}
        self.hourly_set = set() if self.t is None else set(self.t.astype("datetime64[h]").astype("int64").tolist())

    def check(self) -> dict:
        """The reconstruction (harmonic tide + yearly MSL + daily-max surge) against the
        hourly GTSM total water level, where both exist: bias and RMS (m), and the error of
        the highest level of each day."""
        if self.t is None or self.td is None:
            return {}
        hrs = self.t.astype("datetime64[h]")
        days = hrs.astype("datetime64[D]")
        ix = np.searchsorted(self.td, days).clip(0, len(self.td) - 1)
        ok = self.td[ix] == days
        if not ok.any():
            return {}
        yr = hrs.astype("datetime64[Y]").astype(int) + 1970
        rec = self.model.predict(hrs) + np.array([self.msl(int(y)) for y in yr]) + self.surge_dmax[ix]
        e = (rec - self.total)[ok]
        dmax_rec, dmax_true = {}, {}
        for d, r, tv in zip(days[ok], rec[ok], self.total[ok]):
            dmax_rec[d] = max(dmax_rec.get(d, -9), r); dmax_true[d] = max(dmax_true.get(d, -9), tv)
        de = np.array([dmax_rec[d] - dmax_true[d] for d in dmax_rec])
        return {"hours": int(ok.sum()), "bias": float(np.mean(e)), "rms": float(np.sqrt(np.mean(e ** 2))),
                "daily_max_bias": float(np.mean(de)), "daily_max_rms": float(np.sqrt(np.mean(de ** 2)))}

    def msl(self, year: int) -> float:
        ys = np.array(sorted(self.msl_year)); vs = np.array([self.msl_year[y] for y in ys])
        return float(np.interp(year, ys, vs))           # outside: nearest year's value

    def _surge_day(self, day) -> float | None:
        if self.td is None or self.surge_dmax is None:
            return None
        i = np.searchsorted(self.td, np.datetime64(day, "D"))
        if i < len(self.td) and self.td[i] == np.datetime64(day, "D"):
            return float(self.surge_dmax[i])
        return None

    def series(self, t0, t1):
        """Hourly (time, level, source) from t0 to t1 inclusive."""
        hrs = np.arange(np.datetime64(t0, "h"), np.datetime64(t1, "h") + np.timedelta64(1, "h"),
                        np.timedelta64(1, "h"))
        keys = hrs.astype("int64")
        if all(int(k) in self.hourly_set for k in keys):
            ix = np.searchsorted(self.t.astype("datetime64[h]"), hrs)
            return hrs, self.total[ix].astype(float), {"source": "gtsm_hourly",
                                                       "tide": self.tide[ix], "surge": self.surge[ix],
                                                       "msl": self.total[ix] - self.tide[ix] - self.surge[ix]}
        tide = self.model.predict(hrs)
        yr = int(str(hrs[len(hrs) // 2])[:4])
        msl = self.msl(yr)
        surge = np.array([self._surge_day(h) for h in hrs.astype("datetime64[D]")], dtype=object)
        has = np.array([s is not None for s in surge])
        surge = np.where(has, surge, 0.0).astype(float)
        src = "harmonic+surge_dmax" if has.all() else ("harmonic" if not has.any() else "harmonic+part_surge")
        return hrs, tide + msl + surge, {"source": src, "tide": tide, "surge": surge, "msl": np.full(len(hrs), msl)}

    def at_storm(self, peak, half_window: int = 3) -> dict:
        """Highest still water level within +-half_window hours of the offshore peak."""
        p = np.datetime64(peak, "h")
        hrs, lvl, parts = self.series(p - np.timedelta64(half_window, "h"), p + np.timedelta64(half_window, "h"))
        k = int(np.argmax(lvl))
        return {"wl": float(lvl[k]), "wl_tide": float(parts["tide"][k]), "wl_surge": float(parts["surge"][k]),
                "wl_msl": float(parts["msl"][k]), "wl_src": parts["source"], "wl_time": str(hrs[k])}


def tide_from_grid(files, lon: float, lat: float, var: str = "wlevel"):
    """Hourly tide at the cell nearest (lon, lat) of one or more gridded files (time, lat,
    lon), e.g. STOFS-2D-Global htp from ``python -m swanagent.tide``. Returns (time, level)."""
    import xarray as xr
    t, h = [], []
    for f in sorted(files):
        with xr.open_dataset(f) as ds:
            da = ds[var].sel(lon=lon, lat=lat, method="nearest")
            t.append(ds["time"].values.astype("datetime64[m]")); h.append(da.values.astype(float))
    t, h = np.concatenate(t), np.concatenate(h)
    o = np.argsort(t)
    return t[o], h[o]


def write_series(path, hrs, level):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["time", "level"])
        for t, z in zip(hrs, level):
            w.writerow([str(np.datetime64(t, "m")), f"{z:.3f}"])
    return path


def station_spread(gtsm_folder, hours, ref_station: int) -> dict:
    """How uniform the water level is over the box at the given hours: for every station,
    the largest |level - level at the reference station| (m), from the hourly parts."""
    files = sorted(Path(gtsm_folder).glob("hourly_*.npz"))
    want = set(np.asarray(hours, "datetime64[h]").astype("int64").tolist())
    diffs = {}
    lon = lat = None
    for f in files:
        d = np.load(f)
        th = d["time"].astype("datetime64[h]").astype("int64")
        m = np.array([x in want for x in th])
        if not m.any():
            continue
        j = int(np.flatnonzero(d["station"] == ref_station)[0])
        dz = np.abs(d["total"][m] - d["total"][m][:, [j]])
        for s, v in zip(d["station"], np.nanmax(dz, axis=0)):
            diffs[int(s)] = max(diffs.get(int(s), 0.0), float(v))
        lon, lat, st = d["lon"], d["lat"], d["station"]
    if lon is None:
        return {}
    return {int(s): {"lon": float(x), "lat": float(y), "max_diff": diffs.get(int(s), np.nan)}
            for s, x, y in zip(st, lon, lat)}
