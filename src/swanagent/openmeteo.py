"""Hourly ERA5 wave (era5_ocean) and wind (era5) series at one point from Open-Meteo, as the
``era5_<year>.npz`` files that the era5-record readers (``swanagent.energy.load_record``) accept.

Data licence CC BY 4.0, attribution "Weather data by Open-Meteo.com". The free API (no key) is
for non-commercial use only.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np

from .retry import urlopen_with_retry

WAVE_URL = "https://marine-api.open-meteo.com/v1/marine"
WIND_URL = "https://archive-api.open-meteo.com/v1/archive"
WAVE_VARS = {"hs": "wave_height", "te": "wave_period", "tp": "wave_peak_period", "dir": "wave_direction"}
MODELS = {"waves": "era5_ocean", "wind": "era5"}


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "swan-agent"})
    # 65 s base delay: the free API's rate limit is per minute
    return json.loads(urlopen_with_retry(req, timeout=180, max_attempts=6, base_delay=65,
                                         max_delay=120, provider="open-meteo"))


def _column(data: dict, name: str) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in data["hourly"][name]], np.float32)


def openmeteo_record(lon: float, lat: float, start: int, end: int, out: str | Path, *,
                     get: Callable[[str], dict] | None = None, log=print) -> Path:
    """Write ``out/era5_<year>.npz`` (hs, te, tp, dir, u10, v10) for whole years start..end.

    Years already in ``out`` are not fetched again; ``out/source.json`` records the source,
    licence and requested point, and a folder holding another point is refused.
    """
    start, end = int(start), int(end)
    if start > end:
        raise ValueError(f"start year {start} is after end year {end}")
    # ERA5 runs about 5-6 days late: a year just ended still has null hours and would never be refetched
    if end >= (datetime.now(timezone.utc) - timedelta(days=10)).year:
        raise ValueError(f"year {end} is not finished or its ERA5 data is not complete yet; "
                         "only finished years can be fetched, from 11 January of the next year")
    get = get or _get
    out = Path(out)
    source = out / "source.json"
    requested = {"lon": float(lon), "lat": float(lat)}
    if source.exists():
        if json.loads(source.read_text(encoding="utf-8")).get("requested") != requested:
            raise ValueError(f"{out} holds another site; use a new folder")
    elif any(out.glob("era5_*.npz")):
        raise ValueError(f"{out} holds years of unknown origin (another site or source); use a new folder")
    out.mkdir(parents=True, exist_ok=True)
    for year in range(start, end + 1):
        f = out / f"era5_{year}.npz"
        if f.exists():
            continue
        query = dict(latitude=lat, longitude=lon, timezone="UTC",
                     start_date=f"{year}-01-01", end_date=f"{year}-12-31")
        waves = get(WAVE_URL + "?" + urllib.parse.urlencode(
            dict(query, hourly=",".join(WAVE_VARS.values()), models=MODELS["waves"])))
        wind = get(WIND_URL + "?" + urllib.parse.urlencode(
            dict(query, hourly="wind_speed_10m,wind_direction_10m", models=MODELS["wind"],
                 wind_speed_unit="ms", cell_selection="sea")))
        if waves["hourly"]["time"] != wind["hourly"]["time"]:
            raise ValueError(f"{year}: wave and wind time axes differ")
        hours = np.arange(f"{year}-01-01T00", f"{year + 1}-01-01T00", dtype="datetime64[h]")
        if not np.array_equal(np.array(waves["hourly"]["time"], "datetime64[h]"), hours):
            raise ValueError(f"{year}: reply does not cover every hour of the year (time axis)")
        data = {k: _column(waves, name) for k, name in WAVE_VARS.items()}
        # hs only: tp is all NaN from 2025. Checked before source.json, so a refused point does not lock the folder
        if np.isnan(data["hs"]).all():
            raise ValueError(f"{year}: no wave data at {lat}, {lon} (a land point, or a year before the wave record starts)")
        speed = _column(wind, "wind_speed_10m")
        coming_from = np.radians(_column(wind, "wind_direction_10m"))
        data["u10"] = -speed * np.sin(coming_from)
        data["v10"] = -speed * np.cos(coming_from)
        tmp = out / "source.tmp.json"
        tmp.write_text(json.dumps({
            "source": "Open-Meteo", "models": MODELS, "licence": "CC BY 4.0",
            "attribution": "Weather data by Open-Meteo.com", "url": "https://open-meteo.com/",
            "requested": requested,
            "wave_cell": {"lon": waves["longitude"], "lat": waves["latitude"]},
            "wind_cell": {"lon": wind["longitude"], "lat": wind["latitude"]},
            "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }, indent=2), encoding="utf-8")
        os.replace(tmp, source)
        tmp = f.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, time=np.array(waves["hourly"]["time"], "datetime64[h]"),
                            lat=np.array([waves["latitude"]]), lon=np.array([waves["longitude"]]),
                            **{k: v[:, None, None] for k, v in data.items()})
        os.replace(tmp, f)
        nans = ", ".join(f"{k} {int(np.isnan(v).sum())}" for k, v in data.items())
        log(f"wrote {f}: {len(speed)} hours; NaN {nans}; wave cell {waves['latitude']}, {waves['longitude']}; "
            f"wind cell {wind['latitude']}, {wind['longitude']}")
    return out
