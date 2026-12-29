"""Verified, solver-neutral point spectra for swanagent convert."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from swan_runner import parse_spec

from . import convert as cv
from .energy import iec_parameters
from .summary import _point_coords, _point_names

TAU = 2 * np.pi
_trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
UNITS = {"dep": "m", "watlev": "m", "hm0": "m", "tmm10": "s", "epsilon0": "1",
         "J_kw_m": "kW m-1", "mean_from_deg": "degree", "mean_going_to_deg": "degree"}


@dataclass
class Spectrum:
    grid: str
    meta: dict
    names: list
    xy: np.ndarray
    times: list
    freq: np.ndarray
    dirs: np.ndarray
    density: np.ndarray
    sf: np.ndarray
    fields: dict


def _height(freq, sf):
    return 4 * np.sqrt(_trapz(sf, freq, axis=-1))


def _nautical(angle, convention, nor):
    return ((180 + nor - angle) if convention == "CDIR" else angle) % 360


def _read(d, grid, folder, deck, spec):
    raw = parse_spec(folder / spec.fname)
    f = np.asarray(raw["freq"], float)
    loc = spec.sname
    xy = np.asarray(raw["locations"], float)
    times = [datetime.strptime(t, "%Y%m%d.%H%M%S").replace(second=0) for t in raw["times"]] or [None]
    if len(set(times)) != len(times):
        d.notices.append(f"{grid}: skipped {spec.fname} (several spectra in one minute)")
        return None
    nt, ns = len(times), len(xy)
    if (not ns or xy.shape != (ns, 2) or not np.isfinite(xy).all()
            or len(f) < 2 or not np.isfinite(f).all() or min(f) <= 0 or min(np.diff(f)) <= 0
            or len(raw["spectra"]) != nt or any(len(row) != ns for row in raw["spectra"])
            or any(b <= a for a, b in zip(times, times[1:]))):
        raise cv.ConvertError(f"{spec.fname}: invalid locations, frequencies or time blocks")
    info = deck.points.get(loc, {})
    points = None
    if info.get("type") == "POIN":
        points = _point_coords(folder, info)
    elif info.get("type") == "CURV":
        points = cv._deck_line(info.get("args"))
    exact = [cv._exact(axis, nodes, d.spherical) for axis, nodes in
             zip(xy.T, np.asarray(points).T)] if points is not None and np.size(points) else []
    if len(exact) == 2 and all(axis is not None for axis in exact):
        xy = np.column_stack(exact)
    elif points is not None:
        d.notices.append(f"{spec.fname}: using spectral coordinates, cannot match {loc} in deck")
    names = _point_names(folder, loc, ns)
    tab = next((p for p in [*d.points, *d.transects] if p.grid == grid and p.location == loc), None)
    table = {}
    if tab is not None and any(cv._exact(axis, values, d.spherical) is None
                               for axis, values in zip(xy.T, (tab.x, tab.y))):
        d.notices.append(f"{spec.fname}: ignoring table with different coordinates")
        tab = None
    if tab is not None:
        indices = {t: i for i, t in enumerate(tab.times)}
        for key in ("dep", "watlev", "hs", "dir"):
            if key in tab.var:
                table[key] = np.full((nt, ns), np.nan)
                for k, t in enumerate(times):
                    if t in indices:
                        table[key][k] = tab.var[key][indices[t]]

    quantities = {q["name"].upper(): q["exception"] for q in raw["quantities"]}
    if raw["kind"] != spec.kind:
        raise cv.ConvertError(f"{spec.fname}: expected {spec.kind}, found {raw['kind']}")
    if "VADENS" not in quantities:
        raise cv.ConvertError(f"{spec.fname}: expected variance density (VaDens)")
    frame = raw.get("dir_type") or next((k for k in quantities if k in ("NDIR", "CDIR")), None)
    angles = _nautical(np.asarray(raw["dirs"], float), frame, deck.nor)
    order = np.argsort(angles)
    dirs = angles[order]
    nd = len(dirs)
    if nd and not np.allclose(np.diff(np.r_[dirs, dirs[0] + 360]), 360 / nd, atol=0.011):
        raise cv.ConvertError(f"{spec.fname}: expected uniform full-circle direction bins")
    sf = np.full((nt, ns, len(f)), np.nan)
    density = np.full((*sf.shape, nd), np.nan) if nd else sf
    fields = {key: table.get(key, np.full((nt, ns), np.nan)) for key in UNITS}
    for k, j in np.ndindex(nt, ns):
        block = raw["spectra"][k][j]
        if block is None:
            continue
        if nd:
            values = np.asarray(block["density"], float)
            if values.shape != (len(f), nd):
                raise cv.ConvertError(f"{spec.fname}: wrong density shape")
            density[k, j] = values[:, order]
            sf[k, j] = values.sum(axis=1) * (360 / nd)
            moment = values @ np.exp(1j * np.deg2rad(angles)) * (360 / nd)
        else:
            cols = {key.upper(): np.asarray(v, float) for key, v in block.items()}
            values = cols["VADENS"]
            empty = values == quantities["VADENS"]
            if empty.all():
                continue
            values[empty] = 0  # SWAN prints the exception for empty low-frequency bins
            sf[k, j] = values
            moment = None
            if frame:
                a = cols[frame]
                theta = _nautical(a, frame, deck.nor)
                moment = np.where(a == quantities[frame], 0, values * np.exp(1j * np.deg2rad(theta)))
        if not np.isfinite(values).all() or (values < 0).any():
            raise cv.ConvertError(f"{spec.fname}: negative or non-finite variance density")
        depth = fields["dep"][k, j]
        params = iec_parameters(f, sf[k, j], depth=depth if depth > 0 else None)
        fields["J_kw_m"][k, j] = params["J_kw_m"]
        if not values.any():
            continue
        fields["tmm10"][k, j] = params["te_s"]
        fields["epsilon0"][k, j] = params["eps0"]
        if moment is not None:
            vector = _trapz(moment, f)
            if abs(vector) > 1e-12 * _trapz(sf[k, j], f):
                fields["mean_from_deg"][k, j] = np.angle(vector, deg=True) % 360
        elif "dir" in table:
            fields["mean_from_deg"][k, j] = table["dir"][k, j]
    fields["mean_going_to_deg"] = (270 - fields["mean_from_deg"]) % 360
    fields["hm0"] = _height(f, sf)
    if np.isinf(fields["hm0"]).any():
        raise cv.ConvertError(f"{spec.fname}: spectral variance overflow")
    if "hs" in table:
        hs = table["hs"]
        for k, j in zip(*np.where(abs(fields["hm0"] - hs) > 0.02 * hs)):
            d.notices.append(f"{grid} {names[j]} {times[k] or 'stationary'}: spectral Hm0 "
                             f"{fields['hm0'][k, j]:.6g} m differs from table Hsig {hs[k, j]:.6g} m "
                             "by >2% (SWAN may include a high-frequency tail)")
    meta = {**d.meta, "grid": grid, "source_file": spec.fname, "frequency_type": raw["freq_type"],
            "source_direction": frame or "not given", "NOR_degrees": float(deck.nor),
            "direction_convention": "from clockwise from North; going to counterclockwise from East",
            "power_depth": "deep water where positive dep unavailable",
            "spectral_missing": "NODATA missing; ZERO calm; isolated VaDens exceptions treated as empty bins"}
    return Spectrum(grid, meta, names, xy, times, f, dirs, density, sf, fields)


def _verify(s, heights, xy, freq, sf, omega, sw):
    """Compare unrounded wave heights, including the source missing mask."""
    from_f = _height(freq, sf)
    from_w = _height(omega, sw)
    for value in (from_f, from_w):
        cv._same("Hm0", value, heights, 1e-6)
    errors = np.abs(np.stack([from_f - heights, from_w - heights, from_f - from_w]))
    error = float(np.max(errors, initial=0, where=np.isfinite(errors)))
    if error >= 1e-6:
        raise cv.ConvertError(f"{s.grid}: Parseval Hm0 error {error:g} m")
    return {"parseval_max_abs_hm0_m": error, "time_count": len(heights),
            "file": cv._stats(from_f, *np.tile(xy, (len(heights), 1)).T)}


def _variables(s, d):
    spherical = d.spherical
    if s.times[0] is None:
        yield "time", ("time",), [0], "1", {"long_name": "stationary sample index"}
    else:
        seconds = [(t - cv._EPOCH).total_seconds() for t in s.times]
        yield "time", ("time",), seconds, "seconds since 1970-01-01 00:00:00 UTC", {"standard_name": "time", "calendar": "standard"}
    yield "site", ("site",), np.arange(1, len(s.names) + 1), "1", {}
    yield "freq", ("freq",), s.freq, "Hz", {"standard_name": "wave_frequency"}
    coords = "lon lat" if spherical else "x y"
    for i, name in enumerate(coords.split()):
        unit = ("degrees_east", "degrees_north")[i] if spherical else "m"
        attrs = {"standard_name": ("longitude", "latitude")[i]} if spherical else {}
        if d.epsg and not spherical:
            attrs["standard_name"] = f"projection_{name}_coordinate"
        yield name, ("site",), s.xy[:, i], unit, attrs
    mapping = {"grid_mapping": "crs"} if d.epsg else {}
    for key, arr in s.fields.items():
        yield key, ("time", "site"), arr, UNITS[key], {"coordinates": coords, **mapping}
    dims = ("time", "site", "freq")
    if len(s.dirs):
        yield "dir", ("dir",), s.dirs, "degree", {"standard_name": "sea_surface_wave_from_direction"}
        beta = "dir_going_to_cartesian_deg"
        yield beta, ("dir",), (270 - s.dirs) % 360, "degree", {"long_name": "going to, CCW from East"}
        yield "efth", (*dims, "dir"), s.density, "m2 Hz-1 degree-1", {"coordinates": f"{coords} {beta}", **mapping}
    yield "ef", dims, s.sf, "m2 Hz-1", {"coordinates": coords, **mapping}


def _netcdf(path, d, s):
    with cv._nc_open(path, "w") as ds:
        ds.setncatts(dict(s.meta, Conventions="CF-1.11"))
        if d.epsg:
            crs = ds.createVariable("crs", "i4")
            if d.spherical:
                crs.setncatts(dict(grid_mapping_name="latitude_longitude", semi_major_axis=6378137.,
                                   inverse_flattening=298.257223563))
            else:
                crs.setncatts(d.crs.to_cf())
            crs.epsg_code = f"EPSG:{d.epsg}"
        for key, dims, values, unit, attrs in _variables(s, d):
            if dims == (key,):
                ds.createDimension(key, len(values))
            options = {} if dims == (key,) else {"fill_value": np.nan}
            var = ds.createVariable(key, "f8", dims, **options)
            var.setncatts(dict(attrs, units=unit))
            var[:] = values
        ds.createVariable("point_name", str, ("site",))[:] = np.asarray(s.names, object)
    with cv._nc_open(path) as ds:
        if d.epsg and ds["crs"].epsg_code != f"EPSG:{d.epsg}":
            raise cv.ConvertError("spectral CRS mismatch")
        if list(ds["point_name"][:]) != s.names:
            raise cv.ConvertError("point names changed in NetCDF")
        for key, dims, values, unit, attrs in _variables(s, d):
            var = ds[key]
            got = np.ma.filled(var[:], np.nan)
            if (var.dimensions != dims or var.units != unit or np.isinf(got).any()
                    or any(var.getncattr(k) != v for k, v in attrs.items())):
                raise cv.ConvertError(f"invalid spectral variable {key}")
            cv._same(key, got, values, 0)
            if key == "efth":
                integrated = got.sum(axis=-1) * (360 / len(ds["dir"]))
                cv._same("direction integral", integrated, s.sf, 1e-12)
            elif key == "ef":
                sf = got
        f = ds["freq"][:].data
        return _verify(s, s.fields["hm0"], s.xy, f, sf, TAU * f, sf / TAU)


def _csv(path, d, s, j, all_times):
    hs = s.fields["hm0"][:, j]
    idx = np.arange(len(hs)) if all_times else [np.argmax(np.where(np.isnan(hs), -1, hs))]
    x, y = s.xy[j]
    meta = dict(s.meta, point_name=s.names[j], x=x, y=y, coordinate_units="degrees" if d.spherical else "m",
                field_units=UNITS)
    for key, arr in s.fields.items():
        meta[key] = [float(v) if np.isfinite(v) else None for v in arr[idx, j]]
    meta["dir_going_to_cartesian_deg"] = meta["mean_going_to_deg"]
    meta["time_utc"] = [s.times[k].isoformat() + "Z" if s.times[k] else "stationary" for k in idx]
    header = "".join(f"% {key}: {json.dumps(v, ensure_ascii=False)}\n" for key, v in meta.items())
    multiple = len(idx) > 1
    header += ("time_utc," if multiple else "") + "freq_hz,Sf_m2_per_hz,omega_rad_per_s,S_omega_m2_s_per_rad\n"
    with path.open("w", encoding="utf-8") as stream:
        stream.write(header)
        for k, time in zip(idx, meta["time_utc"]):
            sf = s.sf[k, j]
            prefix = time + "," if multiple else ""
            np.savetxt(stream, np.column_stack((s.freq, sf, TAU * s.freq, sf / TAU)),
                       fmt=prefix + "%.17g,%.17g,%.17g,%.17g")
    with path.open(encoding="utf-8") as stream:
        if stream.read(len(header)) != header:
            raise cv.ConvertError("spectral CSV metadata mismatch")
        rows = np.loadtxt(stream, delimiter=",", dtype=str, ndmin=2)
    if rows.shape != (len(idx) * len(s.freq), 4 + int(multiple)):
        raise cv.ConvertError("wrong spectral CSV shape")
    if multiple and not np.array_equal(rows[:, 0], np.repeat(meta["time_utc"], len(s.freq))):
        raise cv.ConvertError("spectral CSV time mismatch")
    f, sf, omega, sw = rows[:, -4:].astype(float).reshape(len(idx), -1, 4).transpose(2, 0, 1)
    if np.isinf(sf).any() or np.isinf(sw).any():
        raise cv.ConvertError("infinite CSV density")
    cv._same("frequency", f, np.tile(s.freq, (len(idx), 1)), 0)
    cv._same("Sf", sf, s.sf[idx, j], 0)
    cv._same("omega", omega, TAU * f, 0)
    cv._same("S_omega", sw, sf / TAU, 0)
    return _verify(s, hs[idx], s.xy[j:j+1], f, sf, omega, sw)


def _publish(stage, out, entries):
    """Roll back earlier replacements if a later destination is locked."""
    installed = []
    try:
        for i, entry in enumerate(entries):
            name = entry["file"]
            target = out / name
            target.parent.mkdir(exist_ok=True)
            backup = stage / f"{i}.bak" if target.exists() else None
            if backup:
                os.replace(target, backup)
            installed.append((target, backup))
            os.replace(stage / name, target)
    except OSError:
        for target, backup in reversed(installed):
            if backup:
                os.replace(backup, target)
            else:
                target.unlink(missing_ok=True)
        raise


def plan(d, csv_only):
    """Resolve every destination before any format writes to the output folder."""
    jobs = []
    for grid, folder, deck in d.spectral_sources:
        specs = (sp for sp in deck.specs if not sp.fname.lower().endswith(".nst"))
        for i, spec in enumerate(specs):
            s = _read(d, grid, folder, deck, spec)
            if s is None:
                continue
            stem = grid if i == 0 else f"{grid}_{i + 1}"
            if not csv_only:
                jobs.append((cv._file_name(stem, "_spectra.nc"), s, None))
            for j, point in enumerate(s.names):
                filename = cv._file_name(f"{stem}_{point}", ".csv")
                jobs.append((f"spectra_1d/{filename}", s, j))
    if not jobs:
        raise cv.ConvertError("no usable point spectra (request SPEC1D or SPEC2D)")
    return jobs


def export(d, out, source, settings, jobs, all_times, csv_only):
    if not csv_only:
        try:
            cv._need("netCDF4", "spectra")
        except cv.ConvertError as exc:
            raise cv.ConvertError(f"{exc} (or use --spectra-csv-only)") from exc
    settings = dict(settings, spectra_all_times=all_times, spectra_csv_only=csv_only)
    entries = []
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        (stage / "spectra_1d").mkdir()
        for name, s, j in jobs:
            path = stage / name
            check = _netcdf(path, d, s) if j is None else _csv(path, d, s, j, all_times)
            entries.append(cv._file_entry(path, name, "spectra", s.grid, source, settings, check))
        _publish(stage, out, entries)
    return entries
