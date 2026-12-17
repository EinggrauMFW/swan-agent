"""Tidal water levels for a site run, from NOAA STOFS-2D-Global on AWS Open Data.

STOFS-2D-Global (Surge and Tide Operational Forecast System) is a global ADCIRC model
run four times a day by NOAA. Its output on the public S3 bucket ``noaa-gestofs-pds``
(anonymous access, no key) includes, on the model's unstructured mesh, hourly:

  htp  harmonic tide prediction: astronomical tide only
  cwl  combined water level: tide plus storm surge (GFS winds and pressure)
  swl  surge only (cwl minus htp)

This module reads the mesh nodes inside a lon/lat box from the t00z ``fields.<kind>.nc``
file of each day (HTTP range requests: only the chunks that hold the box), interpolates
them onto a regular lon/lat grid and writes a small netCDF file (time, lat, lon, wlevel)
that ``water_level: {grid: file.nc}`` reads. Land cells take the nearest wet node.

Levels are metres relative to the model's mean sea level, which is close to the mean sea
level of the GMRT/GEBCO bathymetry the agent uses. Data on the bucket start in 2023;
older periods need another source (e.g. pyTMD with a downloaded TPXO/FES/GOT model).

  python -m swanagent.tide --bbox 105.8 -7.7 106.9 -6.8 --start 2024-03-08 \\
      --end 2024-03-14 --kind htp -o data/stofs_htp.nc
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

BUCKET = "noaa-gestofs-pds"
KINDS = {"htp": "astronomical tide (harmonic prediction)",
         "cwl": "tide plus storm surge (combined water level)",
         "swl": "storm surge only"}
EPOCH_UNITS = "seconds since"


def _key(day: datetime, kind: str) -> str:
    d = day.strftime("%Y%m%d")
    return f"{BUCKET}/stofs_2d_glo.{d}/stofs_2d_glo.t00z.fields.{kind}.nc"


def _times(var) -> np.ndarray:
    """Model times as numpy datetime64[s] (units 'seconds since YYYY-MM-DD hh:mm:ss  ! ...')."""
    units = var.attrs["units"]
    if isinstance(units, bytes):
        units = units.decode()
    base = units.split("since", 1)[1].split("!")[0].strip()
    t0 = np.datetime64(datetime.fromisoformat(base), "s")
    return t0 + var[:].astype("int64").astype("timedelta64[s]")


def _parallel_read(fs, key, ds, sl0: int, sl1: int, rows=(None,)) -> list[np.ndarray] | None:
    """ds[row, sl0:sl1] (or ds[sl0:sl1] for 1-D) for each row, fetching every needed chunk in
    one concurrent batch (s3fs cat_ranges) and decoding gzip + shuffle here. h5py alone reads
    chunk by chunk, one request at a time: on a long, slow link (Indonesia to us-east-1) that
    was ~5 min per STOFS day. Returns None when the layout is not the expected one, and the
    caller falls back to h5py."""
    import zlib
    if ds.compression != "gzip" or ds.scaleoffset or ds.fletcher32 or ds.chunks is None:
        return None
    one_d = ds.ndim == 1
    ch = ds.chunks[-1]
    if (not one_d and ds.chunks[0] != 1) or ds.ndim > 2:
        return None
    cidx = range(sl0 // ch, (sl1 - 1) // ch + 1)
    coords = [((c * ch,) if one_d else (int(r), c * ch)) for r in rows for c in cidx]
    infos = [ds.id.get_chunk_info_by_coord(c) for c in coords]
    if any(i.byte_offset is None or i.filter_mask for i in infos):
        return None
    raw = fs.cat_ranges([key] * len(infos), [i.byte_offset for i in infos],
                        [i.byte_offset + i.size for i in infos], batch_size=16)
    item = ds.dtype.itemsize
    out, j = [], 0
    for _ in rows:
        parts = []
        for c in cidx:
            b = zlib.decompress(raw[j])
            j += 1
            if ds.shuffle:
                b = np.frombuffer(b, np.uint8).reshape(item, -1).T.tobytes()
            parts.append(np.frombuffer(b, ds.dtype))
        full = np.concatenate(parts)
        base = cidx[0] * ch
        out.append(full[sl0 - base:sl1 - base])
    return out


def _mesh_cache_path(out, n_nodes: int, box) -> Path | None:
    """Sidecar file next to ``out`` with the box's mesh nodes, so a rerun skips the mesh."""
    if out is None:
        return None
    tag = "_".join(f"{v:.2f}" for v in box)
    return Path(out).parent / f".stofs_nodes_{n_nodes}_{tag}.npz"


def fetch_stofs(bbox, start, end, kind: str = "htp", out: str | Path | None = None,
                spacing: float | None = None, pad: float = 0.1, log=print):
    """Water level on a regular lon/lat grid covering ``bbox`` = (lon0, lat0, lon1, lat1),
    hourly from ``start`` to ``end`` (inclusive). Returns an xarray Dataset; writes it to
    ``out`` when given."""
    import fsspec
    import h5py
    import xarray as xr
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
    from .providers import parse_time

    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    t0, t1 = parse_time(start), parse_time(end)
    lon0, lat0, lon1, lat1 = [float(v) for v in bbox]
    lo0, la0, lo1, la1 = lon0 - pad, lat0 - pad, lon1 + pad, lat1 + pad
    if spacing is None:      # tide varies over tens of km: about 20 cells across, 0.01..0.05 deg
        spacing = float(np.clip(round(min(lon1 - lon0, lat1 - lat0) / 20, 3), 0.01, 0.05))
    glon = np.arange(lo0, lo1 + spacing / 2, spacing)
    glat = np.arange(la0, la1 + spacing / 2, spacing)
    GX, GY = np.meshgrid(glon, glat)

    fs = fsspec.filesystem("s3", anon=True)
    want = np.arange(np.datetime64(t0, "h"), np.datetime64(t1, "h") + np.timedelta64(1, "h"),
                     np.timedelta64(1, "h"))
    got: dict[np.datetime64, np.ndarray] = {}
    sel = None
    day = datetime(t0.year, t0.month, t0.day)
    last = datetime(t1.year, t1.month, t1.day)
    while day <= last:
        key = _key(day, kind)
        cand = day
        while not fs.exists(key) and (day - cand).days < 7:     # missing cycle: earlier forecast
            cand -= timedelta(days=1)
            key = _key(cand, kind)
        if not fs.exists(key):
            raise FileNotFoundError(f"no STOFS-2D-Global {kind} file for {day:%Y-%m-%d} "
                                    f"(s3://{BUCKET}, data start in 2023)")
        log(f"  reading s3://{key}")
        # cache_type "none": fetch exactly the byte ranges h5py asks for. The former 8 MB
        # read-ahead blocks pulled ~385 MB per day for ~76 MB of zeta chunks (probe, Demak,
        # Dec 2026): an hour-long download on a home connection.
        with fs.open(key, cache_type="none") as fh, h5py.File(fh, "r") as h:
            if sel is None:          # same mesh in every file: find the box's nodes once
                n_nodes = int(h["x"].shape[0])
                mesh_cache = _mesh_cache_path(out, n_nodes, (lo0, la0, lo1, la1))
                if mesh_cache is not None and mesh_cache.exists():
                    m = np.load(mesh_cache)
                    sel = (int(m["i0"]), int(m["i1"]), m["rel"], m["x"], m["y"])
                    log(f"  mesh nodes from {mesh_cache.name} (skips the 146 MB mesh download)")
                else:
                    log(f"  reading the mesh coordinates ({n_nodes} nodes, ~150 MB, once per box)")
                    xy = [_parallel_read(fs, key, h[v], 0, n_nodes) for v in ("x", "y")]
                    x, y = (r[0] if r else h[v][:] for r, v in zip(xy, ("x", "y")))
                    x = np.where(x > 180, x - 360, x)
                    inbox = np.nonzero((x >= lo0 - 0.2) & (x <= lo1 + 0.2) & (y >= la0 - 0.2) & (y <= la1 + 0.2))[0]
                    if inbox.size < 3:
                        raise ValueError("no STOFS mesh nodes in the box")
                    i0, i1 = int(inbox.min()), int(inbox.max()) + 1
                    sel = (i0, i1, inbox - i0, x[inbox], y[inbox])
                    if mesh_cache is not None:
                        mesh_cache.parent.mkdir(parents=True, exist_ok=True)
                        np.savez(mesh_cache, i0=i0, i1=i1, rel=sel[2], x=sel[3], y=sel[4])
                log(f"  {sel[2].size} mesh nodes in the box (node range {sel[0]}..{sel[1]})")
            i0, i1, rel, nx, ny = sel
            tt = _times(h["time"])
            fill = h["zeta"].attrs.get("_FillValue", -99999.0)
            day_end = np.datetime64(day + timedelta(days=1), "s")
            ks = np.nonzero((tt >= np.datetime64(day, "s")) & (tt < day_end) &
                            (tt >= want[0]) & (tt <= want[-1]))[0]
            rows = _parallel_read(fs, key, h["zeta"], i0, i1, [int(k) for k in ks])
            for n, k in enumerate(ks):
                z = rows[n] if rows is not None else h["zeta"][int(k), i0:i1]
                got[tt[k].astype("datetime64[h]")] = z[rel]
        day += timedelta(days=1)

    missing = [t for t in want if t not in got]
    if missing:
        raise ValueError(f"STOFS files lack {len(missing)} hours, first {missing[0]}")
    _, _, _, nx, ny = sel
    pts = np.column_stack([nx, ny])
    fields = np.empty((len(want), len(glat), len(glon)), "float32")
    for n, t in enumerate(want):
        z = np.asarray(got[t], float)
        ok = np.isfinite(z) & (z > -999) & (np.abs(z - fill) > 1)       # dry nodes carry the fill value
        f = LinearNDInterpolator(pts[ok], z[ok])(GX, GY)
        gap = ~np.isfinite(f)
        if gap.any():
            f[gap] = NearestNDInterpolator(pts[ok], z[ok])(GX[gap], GY[gap])
        fields[n] = f
    ds = xr.Dataset({"wlevel": (("time", "lat", "lon"), fields,
                                {"units": "m", "long_name": f"STOFS-2D-Global {KINDS[kind]}"})},
                    coords={"time": want.astype("datetime64[ns]"), "lat": glat, "lon": glon},
                    attrs={"source": f"NOAA STOFS-2D-Global {kind} (s3://{BUCKET}, t00z cycles)",
                           "datum": "model mean sea level"})
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        ds.to_netcdf(out)
        log(f"  wrote {out}: {len(want)} hours, {len(glat)}x{len(glon)} grid, "
            f"range {float(np.nanmin(fields)):.2f} .. {float(np.nanmax(fields)):.2f} m")
    return ds


def main(argv=None) -> int:
    from .console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(prog="python -m swanagent.tide", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bbox", nargs=4, type=float, required=True, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--kind", default="htp", choices=sorted(KINDS))
    ap.add_argument("--spacing", type=float)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args(argv)
    fetch_stofs(a.bbox, a.start, a.end, a.kind, a.out, a.spacing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
