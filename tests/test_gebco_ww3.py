"""Tests for GEBCO NetCDF bathymetry and WW3Spectra (NetCDF + ASCII) boundary providers."""
from __future__ import annotations

import math
import os
import re

import numpy as np
import pytest

from swanagent import era5spec as E5
from swanagent import providers as PV
from swanagent import request as RQ
from swanagent.paths import swan_exe
from swancheck.parsers import parse_spc
from swangen import generate

xr = pytest.importorskip("xarray")
pd = pytest.importorskip("pandas")


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()


# ------------------------------------------------------------------ GEBCO fixtures & tests
def _make_gebco_nc(
    path,
    lons,
    lats,
    elev,
    *,
    lon_name="lon",
    lat_name="lat",
    var="elevation",
    transpose=False,
    tid=None,
    tid_var="tid",
):
    dims = (lon_name, lat_name) if transpose else (lat_name, lon_name)
    data = elev.T if transpose else elev
    dvars = {var: (dims, data)}
    if tid is not None:
        dvars[tid_var] = (dims, tid.T if transpose else tid)
    ds = xr.Dataset(dvars, coords={lon_name: lons, lat_name: lats})
    ds.to_netcdf(path)
    return path


def test_gebco_crops_converts_depth_and_handles_orientation(tmp_path):
    # Global-style grid covering 104..109 E, -9..-5 S, stored north->south and transposed (lon, lat)
    lons = np.linspace(104.0, 109.0, 51)          # 0.1 deg spacing
    lats = np.linspace(-5.0, -9.0, 41)           # descending (north -> south)
    LON, LAT = np.meshgrid(lons, lats)
    # West half (lon < 107.0) is ocean (elev -50..-200 m), east half (>= 107.0) is dry land (+30 m)
    elev = np.where(LON < 107.0, -50.0 - 30.0 * (107.0 - LON), 30.0)
    nc = _make_gebco_nc(
        tmp_path / "gebco_desc.nc",
        lons,
        lats,
        elev,
        lon_name="longitude",
        lat_name="latitude",
        var="elevation",
        transpose=True,
    )
    req = {
        "name": "gebco1",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [1.0, 0.8], "resolution": 0.1},
        "bathymetry": {"gebco": str(nc)},
        "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0},
        "points": [{"name": "P1", "lon": 106.2, "lat": -7.3}],
    }
    spec, notes = RQ.build(req, tmp_path / "run")
    assert spec["set"]["depmin"] == 0.05
    inp = spec["inputs"][0]
    assert inp["quantity"] == "bottom"
    assert inp["grid"]["exception"] == -99
    # Cropped smaller than full 51x41 file
    assert inp["grid"]["cells"][0] < 50 and inp["grid"]["cells"][1] < 40
    # Origin must cover domain [105.8..106.8, -7.7..-6.9]
    assert inp["grid"]["origin"][0] <= 105.8 and inp["grid"]["origin"][1] <= -7.7
    bot = np.loadtxt(tmp_path / "run" / inp["read"]["file"])
    # idla 3 -> south->north; ocean cells should be positive depth (+50..+86 m), land negative
    assert bot.shape == (inp["grid"]["cells"][1] + 1, inp["grid"]["cells"][0] + 1)
    assert np.all(bot[:, 0] > 50.0)
    assert any("GEBCO bathymetry" in n for n in notes)
    swn, _ = generate(spec)
    assert "INPGRID BOTTOM" in swn and "SET DEPMIN 0.05 NAUTICAL" in swn
    assert "BOUN SIDE W" in swn


def test_gebco_depth_at_and_pick_sides_skips_dry_land(tmp_path):
    lons = np.linspace(105.0, 108.0, 31)
    lats = np.linspace(-8.0, -6.0, 21)
    LON, _ = np.meshgrid(lons, lats)
    # East side (lon >= 106.7) is dry land (+10 m), west side is 40 m water
    elev = np.where(LON >= 106.7, 10.0, -40.0)
    nc = _make_gebco_nc(tmp_path / "coast.nc", lons, lats, elev)
    req = {
        "name": "gcoast",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.5], "length": [1.0, 1.0], "resolution": 0.1},
        "bathymetry": {"gebco": str(nc)},
        "waves": {"hs": 1.5, "tp": 9.0, "dir": 135.0},   # SE -> faces E (dry) and S (mostly wet)
        "map": True,
    }
    spec, notes = RQ.build(req, tmp_path / "run")
    assert any("side E faces the waves but is" in n and "dry" in n for n in notes)
    swn, _ = generate(spec)
    assert "BOUN SIDE S" in swn and "BOUN SIDE E" not in swn


def test_gebco_0_360_and_antimeridian_wrapping(tmp_path):
    # Global-style 0..360 lon grid tested with negative west-hemisphere domain (-170..-169)
    lons_360 = np.linspace(185.0, 195.0, 21)   # 0.5 deg: -175..-165 in [-180, 180)
    lats = np.linspace(-22.0, -16.0, 13)
    elev = np.full((len(lats), len(lons_360)), -120.0)
    nc_360 = _make_gebco_nc(tmp_path / "g360.nc", lons_360, lats, elev)
    g = PV.Grid(-171.0, -20.0, 2.0, 2.0, 4, 4)
    b = PV.GEBCO(nc_360, grid=g).load()
    assert b.lon[0] <= -171.0 and b.lon[-1] >= -169.0
    assert np.allclose(b.depth_at([-170.0], [-19.0]), 120.0)

    # -180..180 grid tested across antimeridian using 178..182 domain
    lons_180 = np.arange(-179.5, 180.0, 1.0)
    elev_180 = np.full((len(lats), len(lons_180)), -80.0)
    nc_180 = _make_gebco_nc(tmp_path / "g180.nc", lons_180, lats, elev_180)
    g2 = PV.Grid(178.0, -20.0, 4.0, 2.0, 4, 2)
    b2 = PV.GEBCO(nc_180, grid=g2).load()
    assert b2.lon[0] <= 178.0 and b2.lon[-1] >= 182.0
    assert np.all(np.diff(b2.lon) > 0)
    assert np.allclose(b2.depth_at([179.0, 181.0], [-19.0, -19.0]), 80.0)


def test_gebco_tid_separate_file_and_same_file_and_stride(tmp_path):
    lons = np.linspace(105.5, 107.0, 31)          # 0.05 deg
    lats = np.linspace(-8.0, -6.5, 31)
    LON, LAT = np.meshgrid(lons, lats)
    elev = np.where(LON > 106.5, 5.0, -60.0)
    # 0=land, 11=multibeam, 40=predicted satellite gravity
    tid = np.where(LON > 106.5, 0, np.where(LAT > -7.2, 11, 40)).astype(np.int8)

    nc_elev = _make_gebco_nc(tmp_path / "elev.nc", lons, lats, elev)
    nc_tid = _make_gebco_nc(tmp_path / "tid.nc", lons, lats, tid, var="tid")
    req_sep = {
        "name": "gtid1",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.6], "length": [0.9, 0.8], "resolution": 0.05},
        "bathymetry": {"gebco": {"path": str(nc_elev), "stride": 2, "tid": str(nc_tid)}},
        "waves": {"hs": 1.5, "tp": 9.0, "dir": 270.0},
        "map": True,
    }
    spec, notes = RQ.build(req_sep, tmp_path / "r1")
    assert spec["inputs"][0]["grid"]["spacing"] == [pytest.approx(0.1), pytest.approx(0.1)]
    assert any("GEBCO TID (tid.nc" in n and "direct soundings" in n and "multibeam" in n for n in notes)

    # TID inside same NetCDF with custom var name + resample/edits
    nc_both = _make_gebco_nc(tmp_path / "both.nc", lons, lats, elev, var="z", tid=tid, tid_var="source_id")
    req_edit = {
        "name": "gtid2",
        "coordinates": "spherical",
        "domain": {"origin": [105.9, -7.4], "length": [0.4, 0.4], "resolution": 0.02},
        "bathymetry": {
            "gebco": {"path": str(nc_both), "var": "z", "tid_var": "source_id"},
            "resample": 0.02,
            "edits": [{"name": "basin", "polygon": [[106.0, -7.3], [106.2, -7.3], [106.2, -7.1]], "depth": 12.0}],
        },
        "waves": {"hs": 1.5, "tp": 9.0, "dir": 270.0},
        "map": True,
    }
    spec2, notes2 = RQ.build(req_edit, tmp_path / "r2")
    assert spec2["inputs"][0]["grid"]["spacing"] == [0.02, 0.02]
    assert any("GEBCO TID (both.nc" in n for n in notes2)
    assert any("bathymetry basin: depth set to 12 m" in n for n in notes2)


def test_gebco_errors_and_resolve_paths(tmp_path):
    lons = np.linspace(105.0, 106.0, 11)
    lats = np.linspace(-8.0, -7.0, 11)
    nc = _make_gebco_nc(tmp_path / "small.nc", lons, lats, np.full((11, 11), -20.0))

    # Outside domain
    req = {
        "name": "out",
        "coordinates": "spherical",
        "domain": {"origin": [110.0, -7.8], "length": [0.5, 0.5], "resolution": 0.1},
        "bathymetry": {"gebco": str(nc)},
        "waves": {"hs": 1.0, "tp": 8.0, "dir": 270.0},
    }
    with pytest.raises(RQ.RequestError, match="does not cover"):
        RQ.build(req, tmp_path / "o1")

    # GEBCO is lon/lat: a Cartesian (metres) request is refused with a clear message
    cart = dict(req, coordinates="cartesian",
                domain={"origin": [0, 0], "length": [20000, 20000], "resolution": 1000})
    with pytest.raises(RQ.RequestError, match="set coordinates: spherical"):
        RQ.build(cart, tmp_path / "o1c")

    # Unknown nested key
    with pytest.raises(RQ.RequestError, match="unknown keys"):
        RQ.build(dict(req, bathymetry={"gebco": {"path": str(nc), "foo": 1}}), tmp_path / "o2")

    # Bad stride & missing elevation variable
    with pytest.raises(RQ.RequestError, match="stride"):
        RQ.build(dict(req, domain={"origin": [105.1, -7.9], "length": [0.8, 0.8], "resolution": 0.1},
                      bathymetry={"gebco": {"path": str(nc), "stride": 0}}), tmp_path / "o3")
    nc_badvar = _make_gebco_nc(tmp_path / "badvar.nc", lons, lats, np.full((11, 11), -20.0), var="weird")
    with pytest.raises(RQ.RequestError, match="no elevation variable"):
        RQ.build(dict(req, domain={"origin": [105.1, -7.9], "length": [0.8, 0.8], "resolution": 0.1},
                      bathymetry={"gebco": str(nc_badvar)}), tmp_path / "o4")

    # Nest inherits cropped GEBCO bathymetry
    req_nest = {
        "name": "gnest",
        "coordinates": "spherical",
        "domain": {"origin": [105.1, -7.9], "length": [0.8, 0.8], "resolution": 0.1},
        "bathymetry": {"gebco": str(nc)},
        "waves": {"hs": 1.5, "tp": 9.0, "dir": 270.0},
        "points": [{"name": "P0", "lon": 105.5, "lat": -7.5}],
        "nests": [{
            "name": "harb",
            "domain": {"origin": [105.3, -7.7], "length": [0.4, 0.4], "resolution": 0.05},
            "points": [{"name": "P1", "lon": 105.5, "lat": -7.5}],
        }],
    }
    runs = RQ.build_runs(req_nest, tmp_path / "nested")
    assert len(runs) == 2 and (tmp_path / "nested" / "harb" / "harb.bot").exists()

    # resolve_paths converts relative gebco and tid paths
    r = RQ.resolve_paths(
        {"bathymetry": {"gebco": "data/g.nc", "tid": "data/t.nc"},
         "nests": [{"bathymetry": {"gebco": {"path": "data/g2.nc", "tid": "data/t2.nc"}}}]},
        tmp_path,
    )
    assert r["bathymetry"]["gebco"]["path"] == str(tmp_path / "data/g.nc")
    assert r["bathymetry"]["tid"] == str(tmp_path / "data/t.nc")
    assert r["nests"][0]["bathymetry"]["gebco"]["tid"] == str(tmp_path / "data/t2.nc")


# ------------------------------------------------------------------ WW3Spectra fixtures & tests
def _jonswap_2d(freqs, dirs_deg, hs, tp, dir_from, spread=25.0, gamma=3.3, convention="going_to"):
    """Synthetic (freq, dir) spectrum in m2/Hz/rad on arbitrary freq & dir bins."""
    f = np.asarray(freqs, float)
    fp = 1.0 / tp
    sig = np.where(f <= fp, 0.07, 0.09)
    s = f ** -5 * np.exp(-1.25 * (fp / f) ** 4) * gamma ** np.exp(-((f - fp) ** 2) / (2 * sig ** 2 * fp ** 2))
    s *= (hs / 4.0) ** 2 / np.trapezoid(s, f)
    sp = math.radians(spread)
    s2 = 2.0 / sp ** 2 - 1.0
    d = np.asarray(dirs_deg, float)
    if convention == "going_to":
        from_deg = (d + 180.0) % 360.0
    elif convention == "coming_from":
        from_deg = d % 360.0
    elif convention == "cartesian":
        from_deg = (270.0 - d) % 360.0
    else:
        raise ValueError(convention)
    th = np.radians(from_deg - dir_from)
    dist = np.abs(np.cos(th / 2.0)) ** (2 * s2)
    d_rad = 2.0 * math.pi / len(d)
    dist /= dist.sum() * d_rad
    return s[:, None] * dist[None, :]


def _ww3_freqs():
    return 0.04118 * 1.1 ** np.arange(28)


def _ww3_dirs():
    return np.arange(0.0, 360.0, 15.0)    # 24 bins, 15 deg step


def _write_ww3_station_nc(
    path,
    times,
    lons,
    lats,
    seastate,
    *,
    convention="going_to",
    packed=False,
    rad_dirs=False,
    rad_freqs=False,
    lonlat_with_time=True,
    land=(),
):
    freqs = _ww3_freqs()
    dirs = _ww3_dirs()
    nt, ns, nf, nd = len(times), len(lons), len(freqs), len(dirs)
    efth = np.zeros((nt, ns, nf, nd), float)
    for k in range(nt):
        hs, tp, dr = seastate(k)
        spec = _jonswap_2d(freqs, dirs, hs, tp, dr, convention=convention)
        for s in range(ns):
            efth[k, s] = spec
    for s in land:
        efth[:, s] = np.nan

    f_vals = freqs * (2 * math.pi) if rad_freqs else freqs
    d_vals = np.radians(dirs) if rad_dirs else dirs
    if rad_freqs:
        f_vals = f_vals[::-1]
        efth = efth[:, :, ::-1, :]

    dir_attrs = {"units": "rad" if rad_dirs else "degree"}
    if convention == "going_to":
        dir_attrs["standard_name"] = "sea_surface_wave_to_direction"
        dir_attrs["long_name"] = "sea surface wave to direction"
    elif convention == "coming_from":
        dir_attrs["standard_name"] = "sea_surface_wave_from_direction"
    elif convention == "cartesian":
        dir_attrs["long_name"] = "trigonometric direction going to"

    if lonlat_with_time:
        lon_da = (("time", "station"), np.broadcast_to(lons, (nt, ns)).copy())
        lat_da = (("time", "station"), np.broadcast_to(lats, (nt, ns)).copy())
    else:
        lon_da = (("station",), np.asarray(lons, float))
        lat_da = (("station",), np.asarray(lats, float))

    if packed:
        units = "log10(m2 s rad-1 +1E-12)"
        ef_store = np.where(np.isfinite(efth), np.log10(np.maximum(efth, 0.0) + 1e-12), np.nan)
    else:
        units = "m2 s rad-1"
        ef_store = efth

    ds = xr.Dataset(
        {
            "efth": (("time", "station", "frequency", "direction"), ef_store, {"units": units}),
            "longitude": lon_da,
            "latitude": lat_da,
        },
        coords={
            "time": pd.to_datetime(times),
            "station": np.arange(1, ns + 1),
            "frequency": ("frequency", f_vals, {"units": "rad s-1" if rad_freqs else "s-1"}),
            "direction": ("direction", d_vals, dir_attrs),
        },
    )
    if packed:
        ds["efth"].encoding.update({"dtype": "int16", "scale_factor": 0.0004, "add_offset": 0.0, "_FillValue": -32768})
    ds.to_netcdf(path)
    return path


def _write_ww3_ascii(path, times, lons, lats, seastate, depths=None):
    freqs = _ww3_freqs()
    dirs_deg = _ww3_dirs()                    # nautical going-to degrees
    dirs_rad = np.radians(dirs_deg)           # ww3_outp writes nautical going-to radians
    nf, nd, npts = len(freqs), len(dirs_deg), len(lons)
    if depths is None:
        depths = [100.0] * npts

    def fmt_arr(vals, per_line, fmt):
        out = []
        for i in range(0, len(vals), per_line):
            out.append("".join(fmt.format(v) for v in vals[i:i + per_line]))
        return out

    lines = [f"'WAVEWATCH III SPECTRA' {nf:6d}{nd:6d}{npts:6d} 'testgrid'"]
    lines += fmt_arr(freqs, 8, "{:10.3E}")
    lines += fmt_arr(dirs_rad, 7, "{:11.3E}")
    for k, t in enumerate(pd.to_datetime(times)):
        lines.append(f"{t:%Y%m%d} {t:%H%M%S}")
        hs, tp, dr = seastate(k)
        spec = _jonswap_2d(freqs, dirs_deg, hs, tp, dr, convention="going_to")
        for p in range(npts):
            # Test Fortran 2F7.2 packed without space when negative!
            lines.append(f"'STN{p + 1:<7}'{lats[p]:7.2f}{lons[p]:7.2f}{depths[p]:10.1f}   5.00 250.0   0.00   0.0")
            # Fortran order: ((E(ik, ith), ik=1, nk), ith=1, nth)
            flat = [spec[ik, ith] for ith in range(nd) for ik in range(nf)]
            lines += fmt_arr(flat, 7, "{:11.3E}")
    path.write_text("\n".join(lines) + "\n")
    return path


def test_ww3_netcdf_station_going_to_and_sp2_roundtrip(tmp_path):
    times = pd.date_range("2024-03-08T00:00", periods=4, freq="1h")
    lons = [105.7, 106.2, 106.8, 106.9]       # station 3 (index 3) will be land
    lats = [-7.8, -7.8, -7.8, -7.2]
    nc = _write_ww3_station_nc(
        tmp_path / "ww3_ounp.nc",
        times,
        lons,
        lats,
        lambda k: (2.0 + 0.4 * k, 12.0, 200.0),
        convention="going_to",
        lonlat_with_time=True,
        land=[3],
    )
    req = {
        "name": "ww3nc",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [0.8, 0.5], "resolution": 0.05},
        "bathymetry": {"depth": 200.0},
        "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T03:00", "step": "20 min", "output": "1 hr"},
        "waves": {"ww3": str(nc), "spacing": 0.4},
        "points": [{"name": "C", "lon": 106.2, "lat": -7.45}],
    }
    spec, notes = RQ.build(req, tmp_path / "run")
    swn, _ = generate(spec)
    assert "BOUN SIDE S CCW VAR FILE" in swn and ".sp2'" in swn
    assert any("going-to -> nautical coming-from" in n for n in notes)
    assert any("facing waves from 2" in n for n in notes)

    sp2_files = sorted((tmp_path / "run").glob("*.sp2"))
    assert len(sp2_files) >= 3
    t_sp, f_sp, d_sp, e_sp = E5.read_sp2(sp2_files[0])
    assert len(t_sp) == 4 and t_sp[0] == "20240308.000000"
    assert np.all(np.diff(d_sp) > 0) and np.all(np.diff(f_sp) > 0)
    p = E5.integrate(e_sp[:, 0], f_sp, d_sp)
    np.testing.assert_allclose(p["hs"], [2.0, 2.4, 2.8, 3.2], rtol=0.02)
    assert abs((p["dir"][0] - 200.0 + 180) % 360 - 180) < 2.0
    assert 11.0 < p["tp"][0] < 13.5

    # Also verify swancheck.parsers.parse_spc reads it cleanly
    spc = parse_spc(sp2_files[0])
    assert spc.is_2d and spc.dir_key == "NDIR" and spc.lonlat


def test_ww3_packed_radian_and_descending_freq(tmp_path):
    times = pd.date_range("2024-03-08T00:00", periods=3, freq="1h")
    nc = _write_ww3_station_nc(
        tmp_path / "ww3_packed.nc",
        times,
        [106.0, 106.5],
        [-7.7, -7.7],
        lambda k: (2.5, 10.0, 240.0),
        convention="going_to",
        packed=True,
        rad_dirs=True,
        rad_freqs=True,
        lonlat_with_time=False,
    )
    g = PV.Grid(105.8, -7.7, 0.8, 0.5, 16, 10)
    bp = PV.WW3Spectra(str(nc), g, spacing=0.4, start="2024-03-08T00:00", end="2024-03-08T02:00")
    cond = bp.conditions(["S"], tmp_path / "out", "pk")
    assert cond["conditions"][0]["side"] == "S"
    _, f_sp, d_sp, e_sp = E5.read_sp2(tmp_path / "out" / "pk_S00.sp2")
    assert np.all(np.diff(f_sp) > 0) and f_sp[0] < 0.05
    p = E5.integrate(e_sp[:, 0], f_sp, d_sp)
    np.testing.assert_allclose(p["hs"], [2.5, 2.5, 2.5], rtol=0.03)
    assert abs((p["dir"][0] - 240.0 + 180) % 360 - 180) < 2.0


def test_ww3_gridded_coming_from_and_cartesian_conventions(tmp_path):
    times = pd.date_range("2024-03-08T00:00", periods=3, freq="1h")
    freqs = _ww3_freqs()
    dirs = _ww3_dirs()
    lons = np.array([105.5, 106.5])
    lats = np.array([-8.0, -7.0])

    # 1) Gridded 5D with sea_surface_wave_from_direction (already coming-from)
    spec_cf = _jonswap_2d(freqs, dirs, 2.2, 11.0, 215.0, convention="coming_from")
    arr = np.broadcast_to(spec_cf, (len(times), len(lats), len(lons), len(freqs), len(dirs))).copy()
    ds = xr.Dataset(
        {"efth": (("time", "latitude", "longitude", "frequency", "direction"), arr, {"units": "m2 s rad-1"})},
        coords={
            "time": times,
            "latitude": lats,
            "longitude": lons,
            "frequency": freqs,
            "direction": ("direction", dirs, {"units": "degree", "standard_name": "sea_surface_wave_from_direction"}),
        },
    )
    nc_cf = tmp_path / "ww3_grid_cf.nc"
    ds.to_netcdf(nc_cf)

    g = PV.Grid(105.8, -7.7, 0.6, 0.5, 12, 10)
    bp = PV.WW3Spectra(str(nc_cf), g, spacing=0.3, start="2024-03-08T00:00", end="2024-03-08T02:00")
    assert abs((bp.mean_dir() - 215.0 + 180) % 360 - 180) < 2.0
    assert any("; nautical coming-from;" in n for n in bp.notes)

    # 2) Trigonometric/cartesian going-to convention (0 deg = going East => coming from 270 deg West)
    spec_trig = _jonswap_2d(freqs, dirs, 1.8, 9.0, 270.0, convention="cartesian")
    ds_trig = xr.Dataset(
        {"efth": (("time", "station", "frequency", "direction"),
                  np.broadcast_to(spec_trig, (len(times), 1, len(freqs), len(dirs))).copy(),
                  {"units": "m2 s rad-1"}),
         "longitude": (("station",), [105.8]),
         "latitude": (("station",), [-7.5])},
        coords={
            "time": times,
            "station": [1],
            "frequency": freqs,
            "direction": ("direction", dirs, {"units": "degree"}),
        },
    )
    nc_trig = tmp_path / "ww3_trig.nc"
    ds_trig.to_netcdf(nc_trig)
    bp_trig = PV.WW3Spectra(str(nc_trig), g, spacing=0.3, start="2024-03-08T00:00",
                            end="2024-03-08T02:00", convention="cartesian")
    assert abs((bp_trig.mean_dir() - 270.0 + 180) % 360 - 180) < 2.0


def test_ww3_stationary_netcdf_on_stationary_request(tmp_path):
    freqs = _ww3_freqs()
    dirs = _ww3_dirs()
    spec = _jonswap_2d(freqs, dirs, 1.6, 10.0, 190.0, convention="going_to")
    ds = xr.Dataset(
        {"efth": (("station", "frequency", "direction"), spec[None, :, :], {"units": "m2 s rad-1"}),
         "longitude": (("station",), [106.2]),
         "latitude": (("station",), [-7.7])},
        coords={"station": [1], "frequency": freqs, "direction": ("direction", dirs, {"units": "degree"})},
    )
    nc = tmp_path / "ww3_stat.nc"
    ds.to_netcdf(nc)
    req = {
        "name": "ww3st",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [0.8, 0.5], "resolution": 0.1},
        "bathymetry": {"depth": 100.0},
        "waves": {"ww3": str(nc), "spacing": 0.4},
        "points": [{"name": "P", "lon": 106.2, "lat": -7.45}],
    }
    spec_out, _ = RQ.build(req, tmp_path / "run")
    swn, _ = generate(spec_out)
    assert "MODE STATIONARY" in swn and "BOUN SIDE S" in swn
    sp2_txt = (tmp_path / "run" / "ww3st_S00.sp2").read_text()
    assert "TIME" not in sp2_txt and "FACTOR" in sp2_txt
    spc = parse_spc(tmp_path / "run" / "ww3st_S00.sp2")
    assert spc.times == [None]


def test_ww3_ascii_transfer_file_and_request(tmp_path):
    times = pd.date_range("2024-03-08T00:00", periods=4, freq="1h")
    # Put 2 points: second is dry land (depth 0), first is wet ocean (-7.8, 106.2)
    # Note negative longitude test too: shift test domain to (-7.8, -106.2) to exercise packed 2F7.2!
    spc_path = _write_ww3_ascii(
        tmp_path / "ww3.240308.spc",
        times,
        lons=[-106.2, -106.0],
        lats=[-7.8, -7.2],
        seastate=lambda k: (1.5 + 0.5 * k, 11.0, 210.0),
        depths=[120.0, 0.0],
    )
    req = {
        "name": "ww3asc",
        "coordinates": "spherical",
        "domain": {"origin": [-106.6, -7.7], "length": [0.8, 0.5], "resolution": 0.1},
        "bathymetry": {"depth": 200.0},
        "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T03:00", "step": "20 min", "output": "1 hr"},
        "waves": {"ww3_spectra": str(spc_path), "spacing": 0.4},
        "points": [{"name": "P", "lon": -106.2, "lat": -7.45}],
    }
    spec_out, notes = RQ.build(req, tmp_path / "run")
    swn, _ = generate(spec_out)
    assert "BOUN SIDE S CCW VAR FILE" in swn
    assert any("1 wet point(s)" in n for n in notes)
    _, f_sp, d_sp, e_sp = E5.read_sp2(tmp_path / "run" / "ww3asc_S00.sp2")
    p = E5.integrate(e_sp[:, 0], f_sp, d_sp)
    np.testing.assert_allclose(p["hs"], [1.5, 2.0, 2.5, 3.0], rtol=0.02)
    assert abs((p["dir"][0] - 210.0 + 180) % 360 - 180) < 2.0


def test_ww3_errors_and_resolve_paths(tmp_path):
    times = pd.date_range("2024-03-08T00:00", periods=4, freq="1h")
    nc = _write_ww3_station_nc(
        tmp_path / "ww3.nc", times, [106.0], [-7.7], lambda k: (2.0, 10.0, 200.0)
    )
    base_req = {
        "name": "bad",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [0.8, 0.5], "resolution": 0.1},
        "bathymetry": {"depth": 200.0},
        "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T06:00", "step": "20 min", "output": "1 hr"},
        "waves": {"ww3": str(nc)},
        "points": [{"name": "P", "lon": 106.2, "lat": -7.45}],
    }
    with pytest.raises(RQ.RequestError, match="do not cover"):
        RQ.build(base_req, tmp_path / "b1")

    # Time-varying WW3 without time block
    no_time = dict(base_req)
    del no_time["time"]
    with pytest.raises(RQ.RequestError, match="time block"):
        RQ.build(no_time, tmp_path / "b2")

    # Cartesian request with lon/lat WW3 file
    cart = dict(base_req, coordinates="cartesian", time={"start": "2024-03-08T00:00", "end": "2024-03-08T03:00"})
    with pytest.raises(RQ.RequestError, match="spherical"):
        RQ.build(cart, tmp_path / "b3")

    # resolve_paths for both string and dict ww3 / ww3_spectra
    r1 = RQ.resolve_paths({"waves": {"ww3": "data/w.nc"}}, tmp_path)
    assert r1["waves"]["ww3"] == str(tmp_path / "data/w.nc")
    r2 = RQ.resolve_paths({"waves": {"ww3": {"path": "data/w.nc", "convention": "going_to"}}}, tmp_path)
    assert r2["waves"]["ww3"]["path"] == str(tmp_path / "data/w.nc")

    # Cartesian WW3 NetCDF (x/y in km -> metres, LOCATIONS header in .sp2)
    freqs = _ww3_freqs()
    dirs = _ww3_dirs()
    spec_c = _jonswap_2d(freqs, dirs, 1.5, 9.0, 270.0, convention="going_to")
    ds_c = xr.Dataset(
        {"efth": (("station", "frequency", "direction"), spec_c[None, :, :], {"units": "m2 s rad-1"}),
         "x": (("station",), [0.0], {"units": "km"}),
         "y": (("station",), [1.0], {"units": "km"})},
        coords={"station": [1], "frequency": freqs, "direction": ("direction", dirs, {"units": "degree"})},
    )
    nc_cart = tmp_path / "ww3_cart.nc"
    ds_c.to_netcdf(nc_cart)
    req_c = {
        "name": "ww3cart",
        "domain": {"origin": [0, 0], "length": [2000, 2000], "resolution": 200},
        "bathymetry": {"depth": 20.0},
        "waves": {"ww3": str(nc_cart)},
        "points": [{"name": "P", "x": 1000, "y": 1000}],
    }
    spec_out, _ = RQ.build(req_c, tmp_path / "rcart")
    assert "LOCATIONS" in (tmp_path / "rcart" / "ww3cart_W00.sp2").read_text()
    assert "BOUN SIDE W" in generate(spec_out)[0]


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_gebco_and_ww3_spectra_match_parametric(tmp_path):
    """End-to-end SWAN 41.51 check: GEBCO NetCDF bathymetry + WW3 going-to 2D spectra vs TPAR."""
    from swanagent.pipeline import run_request

    times = pd.date_range("2024-03-08T00:00", periods=4, freq="1h")
    lons_b = np.linspace(105.5, 107.0, 16)
    lats_b = np.linspace(-6.8, -8.0, 13)     # descending lat
    elev = np.full((len(lats_b), len(lons_b)), -500.0)
    tid = np.full((len(lats_b), len(lons_b)), 11, dtype=np.int8)
    gebco_nc = _make_gebco_nc(tmp_path / "gebco.nc", lons_b, lats_b, elev, tid=tid)

    def state(k):
        return 2.0 + 0.4 * k, 12.0, 200.0

    ww3_nc = _write_ww3_station_nc(
        tmp_path / "ww3.nc", times, [105.8, 106.2, 106.6], [-7.7, -7.7, -7.7], state, convention="going_to"
    )
    series = [{"time": str(t), "hs": state(k)[0], "tp": state(k)[1], "dir": state(k)[2], "spread": 25}
              for k, t in enumerate(times)]

    common = {
        "name": "gw3",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [0.8, 0.5], "resolution": 0.05},
        "bathymetry": {"gebco": {"path": str(gebco_nc), "tid_var": "tid"}},
        "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T03:00", "step": "20 min", "output": "1 hr"},
        "points": [{"name": "C", "lon": 106.2, "lat": -7.45}],
        "map": False,
    }
    a = run_request(dict(common, waves={"ww3": str(ww3_nc), "spacing": 0.4, "sides": ["S", "W", "E"]}), tmp_path / "ww3")
    b = run_request(dict(common, waves={"series": series, "sides": ["S", "W", "E"]}), tmp_path / "tpar")
    assert a.status in ("PASS", "WARN"), a.report_text()
    assert b.status in ("PASS", "WARN"), b.report_text()
    assert any("GEBCO TID" in n for n in a.notes)
    ra, rb = a.summary[0].rows[0], b.summary[0].rows[0]
    assert ra.peak["hs"] == pytest.approx(rb.peak["hs"], rel=0.04)
    assert abs((ra.direction - rb.direction + 180) % 360 - 180) < 3.0
