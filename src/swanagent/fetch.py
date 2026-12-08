"""Download the open data a site request uses (no keys needed, except era5-spectra).

  python -m swanagent.fetch era5 --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o era5.nc
  python -m swanagent.fetch gmrt --bbox LON0 LAT0 LON1 LAT1 -o gmrt.asc
  python -m swanagent.fetch tide --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 [--kind htp] -o tide.nc
  python -m swanagent.fetch era5-spectra --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o spec.grib
  python -m swanagent.fetch altimetry --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o alt.csv

era5  hourly ERA5 wind and wave parameters from ARCO-ERA5 on Google Cloud (public zarr,
      anonymous), the variables ``wind: {era5}`` and ``waves: {era5}`` read. The box is
      padded by 0.6 degree so the boundary points always find a wet ERA5 cell.
gmrt  GMRT topography/bathymetry (Lamont-Doherty, CC BY 4.0) as an ESRI ASCII grid, the
      format ``bathymetry: {esri}`` reads, at the highest resolution GMRT serves.
tide  NOAA STOFS-2D-Global water level on a lon/lat grid (see swanagent.tide).
era5-spectra  ERA5 2D wave spectra (30 freq x 24 dir, hourly) from the Copernicus Climate
      Data Store, for ``waves: {era5_spectra}``. This one needs a free CDS key, in
      ~/.cdsapirc or the CDSAPI_KEY environment variable (see swanagent.era5spec).
altimetry  satellite altimeter Hs along tracks, all missions (IMOS on AWS S3; see
      swanagent.validate), as a CSV that `swanagent validate --obs` reads.

Some networks block these servers; then download them by hand and point the request at
the files.
"""
from __future__ import annotations

import argparse
from pathlib import Path

ARCO_ERA5 = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"
ERA5_VARS = ["10m_u_component_of_wind", "10m_v_component_of_wind",
             "significant_height_of_combined_wind_waves_and_swell", "peak_wave_period",
             "mean_wave_direction", "wave_spectral_directional_width", "mean_wave_period"]
GMRT_URL = "https://www.gmrt.org/services/GridServer"


def era5(bbox, start, end, out, pad: float = 0.6, log=print):
    import xarray as xr
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    ds = xr.open_zarr(ARCO_ERA5, chunks=None, storage_options={"token": "anon"})
    lo = lambda v: v % 360           # ARCO longitudes are 0..360
    sub = ds[ERA5_VARS].sel(time=slice(str(start), str(end)),
                            latitude=slice(lat1 + pad, lat0 - pad),        # stored north -> south
                            longitude=slice(lo(lon0 - pad), lo(lon1 + pad)))
    sub = sub.load()
    sub = sub.assign_coords(longitude=((sub.longitude + 180) % 360) - 180)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sub.to_netcdf(out)
    log(f"wrote {out}: {sub.sizes['time']} hours, {sub.sizes['latitude']}x{sub.sizes['longitude']} cells")
    return out


def gmrt(bbox, out, resolution: str = "max", log=print):
    import urllib.parse
    import urllib.request
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    q = urllib.parse.urlencode({"minlongitude": lon0, "maxlongitude": lon1, "minlatitude": lat0,
                                "maxlatitude": lat1, "format": "esriascii", "resolution": resolution,
                                "layer": "topo"})
    req = urllib.request.Request(f"{GMRT_URL}?{q}", headers={"User-Agent": "swan-agent"})
    with urllib.request.urlopen(req, timeout=600) as r:
        data = r.read()
    if not data.lstrip().lower().startswith(b"ncols"):
        raise RuntimeError(f"GMRT did not return an ESRI ASCII grid: {data[:200]!r}")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(data)
    log(f"wrote {out}: {len(data) / 1e6:.1f} MB")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m swanagent.fetch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["era5", "gmrt", "tide", "era5-spectra", "altimetry"])
    ap.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--kind", default="htp", help="tide: htp (tide), cwl (tide + surge), swl (surge)")
    ap.add_argument("--step", type=int, default=1, help="era5-spectra: hours between spectra")
    ap.add_argument("--grid", type=float, default=0.25, help="era5-spectra: lon/lat grid step, degrees")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if a.what in ("era5", "tide", "era5-spectra", "altimetry") and not (a.start and a.end):
        ap.error(f"{a.what} needs --start and --end")
    if a.what == "era5":
        era5(a.bbox, a.start, a.end, a.out)
    elif a.what == "era5-spectra":
        from .era5spec import fetch_cds
        fetch_cds(a.bbox, a.start, a.end, a.out, step_h=a.step, grid=a.grid)
    elif a.what == "gmrt":
        gmrt(a.bbox, a.out)
    elif a.what == "altimetry":
        from .validate import active_missions, fetch_altimetry, write_obs_csv
        rows = fetch_altimetry(a.bbox, a.start, a.end, missions=active_missions(a.start, a.end), log=print)
        write_obs_csv(rows, a.out)
        print(f"wrote {a.out}: {len(rows)} altimeter points")
    else:
        from .tide import fetch_stofs
        fetch_stofs(a.bbox, a.start, a.end, a.kind, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
