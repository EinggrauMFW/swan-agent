"""Download the open data a site request uses (no keys needed, except era5-spectra).

  python -m swanagent.fetch era5 --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o era5.nc
  python -m swanagent.fetch gmrt --bbox LON0 LAT0 LON1 LAT1 -o gmrt.asc
  python -m swanagent.fetch osm-land --bbox LON0 LAT0 LON1 LAT1 -o land.geojson
  python -m swanagent.fetch landcover --bbox LON0 LAT0 LON1 LAT1 [--kind mangrove] -o mangroves.geojson
  python -m swanagent.fetch coast --bbox LON0 LAT0 LON1 LAT1 -o land.geojson
  python -m swanagent.fetch tide --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 [--kind htp] -o tide.nc
  python -m swanagent.fetch era5-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 [--every 1] -o rec/
  python -m swanagent.fetch openmeteo-record --bbox LON0 LAT0 LON1 LAT1 --start 1979 --end 2025 -o rec/
  python -m swanagent.fetch era5-spectra --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o spec.grib
  python -m swanagent.fetch altimetry --bbox LON0 LAT0 LON1 LAT1 --start T0 --end T1 -o alt.csv
  python -m swanagent.fetch gtsm --bbox LON0 LAT0 LON1 LAT1 --agg hourly --months 2024-03 -o gtsm/

era5  hourly ERA5 wind and wave parameters from ARCO-ERA5 on Google Cloud (public zarr,
      anonymous), the variables ``wind: {era5}`` and ``waves: {era5}`` read. The box is
      padded by 0.6 degree so the boundary points always find a wet ERA5 cell.
gmrt  GMRT topography/bathymetry (Lamont-Doherty, CC BY 4.0) as an ESRI ASCII grid, the
      format ``bathymetry: {esri}`` reads, at the highest resolution GMRT serves.
osm-land  land polygons (GeoJSON) from the OpenStreetMap coastline in a small box (harbour
      scale), for ``bathymetry: {edits: [{land: FILE}]}`` (see swanagent.bathyedit).
landcover  land-cover polygons (GeoJSON) from Overture Maps (base theme, land_cover: ESA
      WorldCover 10 m, generalised) on AWS S3, anonymous. ``--kind mangrove`` (default) gives
      the polygons for ``vegetation: {zones: [{polygon: FILE, nstems: N}]}``; other kinds:
      wetland, forest, shrub, grass, crop, barren, urban, moss, snow (comma list). Needs
      pyarrow and shapely (extra ``landcover``).
coast  land polygons (GeoJSON) from Overture Maps base/land (subtype land: the OpenStreetMap
      coastline as polygons, ODbL) on AWS S3, anonymous, for unstructured meshes
      (``domain: {type: unstructured, mesh: {coastline: {source: overture}}}``, which fetches
      it itself). Any box size (osm-land is for small boxes). Needs pyarrow and shapely
      (extra ``mesh``).
era5-record  decades of hourly ERA5 Hs (or any ARCO variable) in a small box, for
      extreme-value statistics. ARCO stores one global field per hour, so this reads the
      chunks directly in parallel (~130 hours/s) and keeps only the box; one .npz per
      year in the output folder, so an interrupted fetch resumes where it stopped.
openmeteo-record  ERA5 hourly Hs/Te/Tp/direction/wind at the box centre from Open-Meteo
      (CC BY 4.0, free for non-commercial use only; see swanagent.openmeteo).
tide  NOAA STOFS-2D-Global water level on a lon/lat grid (see swanagent.tide).
era5-spectra  ERA5 2D wave spectra (30 freq x 24 dir, hourly) from the Copernicus Climate
      Data Store, for ``waves: {era5_spectra}``. This one needs a free CDS key, in
      ~/.cdsapirc or the CDSAPI_KEY environment variable (see swanagent.era5spec).
altimetry  satellite altimeter Hs along tracks, all missions (IMOS on AWS S3; see
      swanagent.validate), as a CSV that `swanagent validate --obs` reads.
gtsm  tide and storm surge from the GTSM reanalysis (ERA5-forced, 1950-2024) on the
      Copernicus CDS: hourly, 10-minute or daily-maximum water levels at the GTSM output
      points in the box, one .npz per month or year (needs the CDS key; see swanagent.gtsm).

Some networks block these servers; then download them by hand and point the request at
the files.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ARCO_ERA5 = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"
ERA5_VARS = ["10m_u_component_of_wind", "10m_v_component_of_wind",
             "significant_height_of_combined_wind_waves_and_swell", "peak_wave_period",
             "mean_wave_direction", "wave_spectral_directional_width", "mean_wave_period"]
GMRT_URL = "https://www.gmrt.org/services/GridServer"
OVERTURE_BUCKET = "overturemaps-us-west-2"


def era5(bbox, start, end, out, pad: float = 0.6, log=print):
    import xarray as xr
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    ds = xr.open_zarr(ARCO_ERA5, chunks=None, storage_options={"token": "anon"})
    lo = lambda v: v % 360           # ARCO longitudes are 0..360
    sub = ds[ERA5_VARS].sel(time=slice(str(start), str(end)),
                            latitude=slice(lat1 + pad, lat0 - pad),        # stored north -> south
                            longitude=slice(lo(lon0 - pad), lo(lon1 + pad)))
    sub = sub.load()
    if sys.platform == "win32":
        # zarr 3's atexit cleanup closes fsspec's still-running proactor loop, which never
        # returns on Windows: the file is written but the process hangs at exit. Skip it.
        import atexit
        import zarr.core.sync
        atexit.unregister(zarr.core.sync.cleanup_resources)
    sub = sub.assign_coords(longitude=((sub.longitude + 180) % 360) - 180)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sub.to_netcdf(out)
    log(f"wrote {out}: {sub.sizes['time']} hours, {sub.sizes['latitude']}x{sub.sizes['longitude']} cells")
    return out


ERA5_REC_VARS = {"hs": "significant_height_of_combined_wind_waves_and_swell",
                 "tp": "peak_wave_period", "dir": "mean_wave_direction",
                 "te": "mean_wave_period",          # ERA5 mwp is Tm-1,0, the energy period
                 "spread": "wave_spectral_directional_width",
                 "u10": "10m_u_component_of_wind", "v10": "10m_v_component_of_wind"}
_ARCO_T0 = "1900-01-01T00"           # ARCO time axis: hours since 1900-01-01, one chunk per hour


def _arco_box(bbox, pad=0.0):
    """Index slices of the ARCO 0.25 degree global grid (lat 90..-90, lon 0..359.75) for a box."""
    import numpy as np
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    i0 = int(np.floor((90 - (lat1 + pad)) / 0.25)); i1 = int(np.ceil((90 - (lat0 - pad)) / 0.25))
    j0 = int(np.floor(((lon0 - pad) % 360) / 0.25)); j1 = int(np.ceil(((lon1 + pad) % 360) / 0.25))
    if j1 < j0:
        raise ValueError("era5-record boxes may not cross the 0 meridian")
    lat = 90 - 0.25 * np.arange(i0, i1 + 1)
    lon = 0.25 * np.arange(j0, j1 + 1); lon = ((lon + 180) % 360) - 180
    return slice(i0, i1 + 1), slice(j0, j1 + 1), lat, lon


def era5_record(bbox, start, end, out, variables=("hs",), every: int = 1, hours=None,
                batch: int = 256, log=print):
    """Hourly (or every N hours) ERA5 fields in a small box, straight from the ARCO chunks.

    ``start``/``end`` are years (whole years, one file per year: ``out/era5_<year>.npz`` with
    ``time`` (datetime64[h]), ``lat``, ``lon`` and one (time, lat, lon) float32 array per
    variable). ``hours`` instead of years: an explicit list of datetime64 hours, written to
    ``out`` as a single .npz (used to read period/direction/wind around storm peaks only).
    """
    import gcsfs
    import numcodecs
    import numpy as np
    fs = gcsfs.GCSFileSystem(token="anon")
    root = ARCO_ERA5.replace("gs://", "")
    codec = numcodecs.Blosc()
    si, sj, lat, lon = _arco_box(bbox)
    t0 = np.datetime64(_ARCO_T0, "h")
    names = [ERA5_REC_VARS.get(v, v) for v in variables]

    def read(times):
        idx = ((times - t0) / np.timedelta64(1, "h")).astype(int)
        res = {}
        for v, name in zip(variables, names):
            arr = np.full((len(idx), len(lat), len(lon)), np.nan, np.float32)
            for b in range(0, len(idx), batch):
                keys = [f"{root}/{name}/{i}.0.0" for i in idx[b:b + batch]]
                raw = fs.cat(keys, batch_size=batch, on_error="omit")
                for k, key in enumerate(keys):
                    if key in raw:
                        f = np.frombuffer(codec.decode(raw[key]), "<f4").reshape(721, 1440)
                        arr[b + k] = f[si, sj]
            res[v] = arr
        return res

    out = Path(out)
    if hours is not None:
        times = np.asarray(hours, "datetime64[h]")
        out.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out, time=times, lat=lat, lon=lon, **read(times))
        log(f"wrote {out}: {len(times)} hours")
        return out
    out.mkdir(parents=True, exist_ok=True)
    for year in range(int(start), int(end) + 1):
        f = out / f"era5_{year}.npz"
        if f.exists():
            continue
        times = np.arange(np.datetime64(f"{year}-01-01T00", "h"), np.datetime64(f"{year + 1}-01-01T00", "h"),
                          np.timedelta64(every, "h"))
        data = read(times)
        tmp = f.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, time=times, lat=lat, lon=lon, **data)
        tmp.rename(f)
        nan = float(np.mean(np.isnan(data[variables[0]])))
        log(f"wrote {f}: {len(times)} hours, {len(lat)}x{len(lon)} cells ({nan:.0%} NaN)")
    return out


def gmrt(bbox, out, resolution: str = "max", log=print, max_attempts: int = 3,
         history: list[dict] | None = None):
    import urllib.parse
    import urllib.request
    from .retry import urlopen_with_retry
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    q = urllib.parse.urlencode({"minlongitude": lon0, "maxlongitude": lon1, "minlatitude": lat0,
                                "maxlatitude": lat1, "format": "esriascii", "resolution": resolution,
                                "layer": "topo"})
    req = urllib.request.Request(f"{GMRT_URL}?{q}", headers={"User-Agent": "swan-agent"})
    data = urlopen_with_retry(req, timeout=600, max_attempts=max_attempts, history=history, provider="gmrt")
    if not data.lstrip().lower().startswith(b"ncols"):
        raise RuntimeError(f"GMRT did not return an ESRI ASCII grid: {data[:200]!r}")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(data)
    log(f"wrote {out}: {len(data) / 1e6:.1f} MB")
    return out


def _overture_read(type_: str, bbox, columns, release: str | None = None, row_filter=None, log=print):
    """Rows of Overture Maps ``theme=base/type=<type_>`` whose bbox overlaps ``bbox`` -> (table, release).

    Reads only the row groups whose bbox statistics overlap the box (pruned by hand from each
    file's footer: pyarrow's dataset filter on a nested struct does not prune on every version
    and would then read the whole theme). ``row_filter(table) -> mask`` narrows further."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.fs as pfs
    import pyarrow.parquet as pq
    s3 = pfs.S3FileSystem(anonymous=True, region="us-west-2")
    if release is None:
        infos = s3.get_file_info(pfs.FileSelector(f"{OVERTURE_BUCKET}/release"))
        release = sorted(i.base_name for i in infos if i.type == pfs.FileType.Directory)[-1]
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    root = f"{OVERTURE_BUCKET}/release/{release}/theme=base/type={type_}"
    files = sorted(i.path for i in s3.get_file_info(pfs.FileSelector(root)) if i.path.endswith(".parquet")
                   or i.type == pfs.FileType.File)
    tables, n_rg = [], 0
    for k, path in enumerate(files):
        pf = pq.ParquetFile(s3.open_input_file(path))
        md = pf.metadata
        names = [md.schema.column(c).path for c in range(md.num_columns)]
        ix = {n: names.index(n) for n in ("bbox.xmin", "bbox.xmax", "bbox.ymin", "bbox.ymax") if n in names}
        keep = []
        for r in range(md.num_row_groups):
            rg = md.row_group(r)
            st = {n: rg.column(c).statistics for n, c in ix.items()}
            if len(st) == 4 and all(v is not None and v.has_min_max for v in st.values()):
                if (st["bbox.xmin"].min > lon1 or st["bbox.xmax"].max < lon0
                        or st["bbox.ymin"].min > lat1 or st["bbox.ymax"].max < lat0):
                    continue
            keep.append(r)
        if keep:
            n_rg += len(keep)
            t = pf.read_row_groups(keep, columns=list(columns) + ["bbox"])
            bb = t.column("bbox").combine_chunks()
            m = pc.and_(pc.and_(pc.less(bb.field("xmin"), lon1), pc.greater(bb.field("xmax"), lon0)),
                        pc.and_(pc.less(bb.field("ymin"), lat1), pc.greater(bb.field("ymax"), lat0)))
            if row_filter is not None:
                m = pc.and_(m, row_filter(t))
            tables.append(t.filter(m).select(list(columns)))
        if (k + 1) % 16 == 0 or k + 1 == len(files):
            log(f"  {k + 1}/{len(files)} files checked, {n_rg} row group(s) in the box read")
    tb = pa.concat_tables(tables) if tables else pa.table({c: [] for c in columns})
    return tb, release


def landcover(bbox, out, kinds=("mangrove",), release: str | None = None, log=print):
    """Overture Maps land_cover polygons of the given subtypes that touch bbox -> GeoJSON.

    Reads only the row groups whose bbox statistics overlap the box (pruned by hand from each
    file's footer), so a coastal box takes a minute or two whatever the pyarrow version. Polygons are written whole (not clipped). Data: Overture Maps
    Foundation, land_cover from ESA WorldCover (CC BY 4.0).
    """
    import json
    import pyarrow as pa
    import pyarrow.compute as pc
    import shapely
    import shapely.geometry
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    kinds = [k.strip() for k in kinds if k.strip()]
    tb, release = _overture_read("land_cover", bbox, ["id", "subtype", "geometry"], release,
                                 lambda t: pc.is_in(t.column("subtype"), value_set=pa.array(kinds)), log=log)
    feats, area = [], 0.0
    for r in tb.to_pylist():
        g = shapely.from_wkb(r["geometry"])
        if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        area += g.area
        geom = json.loads(json.dumps(shapely.geometry.mapping(shapely.set_precision(g, 1e-7))))
        feats.append({"type": "Feature", "geometry": geom,
                      "properties": {"subtype": r["subtype"], "id": r["id"],
                                     "source": f"Overture Maps {release} land_cover (ESA WorldCover, CC BY 4.0)"}})
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    km2 = area * 111.32 ** 2 * __import__("math").cos(__import__("math").radians((lat0 + lat1) / 2))
    log(f"wrote {out}: {len(feats)} {'/'.join(kinds)} polygon(s), {km2:.1f} km2 (Overture {release})")
    if not feats:
        log("  none found: WorldCover may map this coast as another class; try --kind mangrove,wetland")
    return out


def coast(bbox, out, release: str | None = None, log=print):
    """Land polygons (GeoJSON) from Overture Maps ``base/land``, subtype ``land`` (derived from
    the OpenStreetMap coastline: classes land, island, islet), for unstructured meshes.
    Class ``archipelago`` is skipped: it outlines island groups with the sea between them.

    Same row-group pruning as ``landcover``; a 1 x 1 degree coastal box takes about 30 s
    (2026-12-12). Polygons are written whole (not clipped). Data: Overture Maps Foundation,
    from OpenStreetMap (ODbL)."""
    import json
    import pyarrow.compute as pc
    import shapely
    import shapely.geometry
    from .coast import NOT_LAND_CLASSES
    tb, release = _overture_read("land", bbox, ["id", "subtype", "class", "geometry"], release,
                                 lambda t: pc.equal(t.column("subtype"), "land"), log=log)
    feats = []
    for r in tb.to_pylist():
        g = shapely.from_wkb(r["geometry"])
        if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        if r["class"] in NOT_LAND_CLASSES:
            continue
        geom = json.loads(json.dumps(shapely.geometry.mapping(shapely.set_precision(g, 1e-7))))
        feats.append({"type": "Feature", "geometry": geom,
                      "properties": {"subtype": r["subtype"], "class": r["class"], "id": r["id"],
                                     "source": f"Overture Maps {release} base/land (OpenStreetMap, ODbL)"}})
    if not feats:
        raise RuntimeError("no Overture land polygons in the box (open sea only?): use coastline source "
                           "contour or file")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    log(f"wrote {out}: {len(feats)} land polygon(s) (Overture {release} base/land)")
    return out


def main(argv=None) -> int:
    from .console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(prog="python -m swanagent.fetch", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["era5", "era5-record", "openmeteo-record", "gmrt", "osm-land", "landcover", "coast", "tide", "era5-spectra", "altimetry", "gtsm"])
    ap.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--kind", default=None, help="tide: htp (tide), cwl (tide + surge), swl (surge); "
                    "landcover: comma list of classes (default mangrove)")
    ap.add_argument("--every", type=int, default=1, help="era5-record: hours between samples")
    ap.add_argument("--vars", default="hs", help="era5-record: comma list (hs,tp,te,dir,spread,u10,v10)")
    ap.add_argument("--step", type=int, default=1, help="era5-spectra: hours between spectra")
    ap.add_argument("--grid", type=float, default=0.25, help="era5-spectra: lon/lat grid step, degrees")
    ap.add_argument("--max-wait", type=float, default=320,
                    help="era5-spectra: minutes to wait for the CDS before giving up (rerun to resume)")
    ap.add_argument("--agg", default="hourly", help="gtsm: hourly, 10_min or daily_maximum")
    ap.add_argument("--months", nargs="+", metavar="YYYY-MM",
                    help="gtsm: months to fetch (instead of every month of --start..--end years)")
    ap.add_argument("--gtsm-vars", default="total_water_level,storm_surge_residual",
                    help="gtsm: comma list of total_water_level, storm_surge_residual, tidal_elevation, mean_sea_level")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    if a.what == "gtsm":
        if not (a.months or (a.start and a.end)):
            ap.error("gtsm needs --months or --start and --end (years)")
        from .gtsm import fetch_gtsm
        fetch_gtsm(a.bbox, a.out, a.agg, a.start, a.end, a.months, a.gtsm_vars.split(","), max_wait_min=a.max_wait)
        return 0
    if a.what in ("era5", "tide", "era5-spectra", "altimetry", "era5-record", "openmeteo-record") and not (a.start and a.end):
        ap.error(f"{a.what} needs --start and --end")
    if a.what == "era5":
        era5(a.bbox, a.start, a.end, a.out)
    elif a.what == "era5-record":
        era5_record(a.bbox, a.start, a.end, a.out, variables=a.vars.split(","), every=a.every)
    elif a.what == "openmeteo-record":
        from .openmeteo import openmeteo_record
        lon0, lat0, lon1, lat1 = a.bbox
        openmeteo_record((lon0 + lon1) / 2, (lat0 + lat1) / 2, int(a.start), int(a.end), a.out)
    elif a.what == "era5-spectra":
        from .era5spec import fetch_cds
        fetch_cds(a.bbox, a.start, a.end, a.out, step_h=a.step, grid=a.grid, max_wait_min=a.max_wait)
    elif a.what == "gmrt":
        gmrt(a.bbox, a.out)
    elif a.what == "landcover":
        landcover(a.bbox, a.out, kinds=(a.kind or "mangrove").split(","))
    elif a.what == "coast":
        coast(a.bbox, a.out)
    elif a.what == "osm-land":
        from .bathyedit import osm_land
        osm_land(a.bbox, a.out)
    elif a.what == "altimetry":
        from .validate import active_missions, fetch_altimetry, write_obs_csv
        rows = fetch_altimetry(a.bbox, a.start, a.end, missions=active_missions(a.start, a.end), log=print)
        write_obs_csv(rows, a.out)
        print(f"wrote {a.out}: {len(rows)} altimeter points")
    else:
        from .tide import fetch_stofs
        fetch_stofs(a.bbox, a.start, a.end, a.kind or "htp", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
