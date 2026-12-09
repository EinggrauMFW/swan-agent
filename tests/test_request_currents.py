"""Ambient currents in requests: constant (u/v or speed/dir), uniform series, 2D/3D netCDF grid, and nests."""
import copy
import math
import re

import numpy as np
import pytest

from swanagent import request as RQ
from swangen import generate

from test_nonstat_nesting import STORM, SKIP_SWAN

STATIONARY = {
    "name": "curstat",
    "domain": {"origin": [0, 0], "length": [4000, 2000], "resolution": 200},
    "bathymetry": {"depth": 15.0},
    "waves": {"hs": 1.5, "tp": 9.0, "dir": 270.0},
    "points": [{"name": "P1", "x": 2000, "y": 1000}],
    "transects": [{"name": "T1", "start": [0, 1000], "end": [4000, 1000], "n": 20}],
    "map": True,
}

CUR_UV_SERIES = [
    {"time": f"2024-01-01T{h:02d}:00", "u": round(0.4 * math.sin(math.pi * h / 3), 3), "v": -0.25}
    for h in range(0, 4)
]

CUR_SD_SERIES = [
    {"time": f"2024-01-01T{h:02d}:00", "speed": 0.5 + 0.1 * h, "dir": 90.0 * h}
    for h in range(0, 4)
]


def _req(base=STORM, **over):
    r = copy.deepcopy(base)
    r.update(over)
    return r


def _cur_inputs(spec):
    return [i for i in spec["inputs"] if i["quantity"] == "current"]


def _table_quantities(spec):
    return [r["table"]["quantities"] for o in spec["outputs"] for r in o["requests"] if "table" in r]


def test_constant_uv(tmp_path):
    runs = RQ.build_runs(_req(STATIONARY, currents={"u": 0.75, "v": -0.5}), tmp_path)
    assert len(runs) == 1
    spec, notes = runs[0].spec, runs[0].notes
    (cur,) = _cur_inputs(spec)
    assert "nonstat" not in cur
    assert cur["grid"]["cells"] == [1, 1]
    assert cur["read"]["nhedvec"] == 0 and "nhedt" not in cur["read"]
    body = (tmp_path / cur["read"]["file"]).read_text().strip().splitlines()
    assert body == ["0.7500 0.7500", "0.7500 0.7500", "-0.5000 -0.5000", "-0.5000 -0.5000"]
    assert all("VEL" in qs for qs in _table_quantities(spec))
    swn, _ = generate(spec)
    assert "INPGRID CURRENT" in swn
    assert "READINP CURRENT" in swn
    assert re.search(r"TABLE\s+'PTS'.*VEL", swn)
    assert any("currents:" in n and "east/north" in n for n in notes)


def test_constant_speed_dir_going_towards(tmp_path):
    # dir=90 deg (going east) -> u=+1.2, v=0.0
    runs = RQ.build_runs(_req(STATIONARY, currents={"speed": 1.2, "dir": 90}), tmp_path / "east")
    spec, notes = runs[0].spec, runs[0].notes
    (cur,) = _cur_inputs(spec)
    vals = np.loadtxt(tmp_path / "east" / cur["read"]["file"])
    assert vals.shape == (4, 2)
    assert np.allclose(vals[:2], 1.2, atol=1e-4)
    assert np.allclose(vals[2:], 0.0, atol=1e-4)
    assert any("going towards" in n and "oceanographic" in n for n in notes)
    swn, _ = generate(spec)
    assert "INPGRID CURRENT" in swn and "READINP CURRENT" in swn and "VEL" in swn

    # dir=180 deg (going south) -> u=0, v=-0.8
    runs2 = RQ.build_runs(_req(STATIONARY, currents={"speed": 0.8, "dir": 180}), tmp_path / "south")
    (cur2,) = _cur_inputs(runs2[0].spec)
    vals2 = np.loadtxt(tmp_path / "south" / cur2["read"]["file"])
    assert np.allclose(vals2[:2], 0.0, atol=1e-4)
    assert np.allclose(vals2[2:], -0.8, atol=1e-4)


def test_uniform_series_uv_and_speed_dir(tmp_path):
    runs = RQ.build_runs(_req(STORM, currents={"series": CUR_UV_SERIES}), tmp_path / "uv")
    spec, notes = runs[0].spec, runs[0].notes
    (cur,) = _cur_inputs(spec)
    assert cur["nonstat"] == {"start": "20240101.000000", "step": 1.0, "unit": "HR", "end": "20240101.030000"}
    assert cur["read"]["nhedt"] == 1 and cur["read"]["nhedvec"] == 0
    lines = (tmp_path / "uv" / cur["read"]["file"]).read_text().strip().splitlines()
    assert lines[0] == "20240101.000000" and len(lines) == 4 * 5
    assert all("VEL" in qs for qs in _table_quantities(spec))
    swn, _ = generate(spec)
    assert re.search(r"INPGRID CURRENT .* NONSTAT 20240101\.000000 1\. HR 20240101\.030000", swn)
    assert "READINP CURRENT" in swn
    assert any("UniformCurrentSeries" in n for n in notes)

    # speed/dir series via CSV
    csv_path = tmp_path / "cur_sd.csv"
    csv_path.write_text("time,speed,dir\n" + "".join(f"{r['time']},{r['speed']},{r['dir']}\n" for r in CUR_SD_SERIES))
    runs_sd = RQ.build_runs(_req(STORM, currents={"series": str(csv_path)}), tmp_path / "sd")
    (cur_sd,) = _cur_inputs(runs_sd[0].spec)
    sd_lines = (tmp_path / "sd" / cur_sd["read"]["file"]).read_text().strip().splitlines()
    # First step: speed=0.5, dir=0 (north) -> u=0.0, v=0.5
    assert sd_lines[0] == "20240101.000000"
    assert sd_lines[1] == "0.0000 0.0000" and sd_lines[3] == "0.5000 0.5000"
    assert any("going-towards" in n for n in runs_sd[0].notes)


def _cur_nc(path, x0=-1000, y0=-1000, nx=8, ny=6, dx=2000, hours=4, u_var="uo", v_var="vo"):
    xr = pytest.importorskip("xarray")
    x, y = x0 + dx * np.arange(nx, dtype=float), y0 + dx * np.arange(ny, dtype=float)
    if hours is None:
        u = np.full((ny, nx), 0.6)
        v = np.full((ny, nx), -0.3)
        ds = xr.Dataset({u_var: (("y", "x"), u), v_var: (("y", "x"), v)}, coords={"x": x, "y": y})
    else:
        t = np.datetime64("2024-01-01T00:00") + np.arange(hours) * np.timedelta64(1, "h")
        u = np.array([np.full((ny, nx), 0.2 * k) for k in range(hours)])
        v = np.array([np.full((ny, nx), -0.1 * (k + 1)) for k in range(hours)])
        ds = xr.Dataset({u_var: (("time", "y", "x"), u), v_var: (("time", "y", "x"), v)},
                        coords={"time": t, "x": x, "y": y})
    ds.to_netcdf(path)


def test_gridded_2d_and_3d_netcdf(tmp_path):
    # 3D time-varying netCDF with auto-detected uo/vo
    nc3 = tmp_path / "cur3d.nc"
    _cur_nc(nc3, hours=4, u_var="uo", v_var="vo")
    runs = RQ.build_runs(_req(STORM, currents={"grid": str(nc3)}), tmp_path / "r3d")
    spec = runs[0].spec
    (cur,) = _cur_inputs(spec)
    assert cur["grid"]["spacing"] == [2000.0, 2000.0]
    assert cur["nonstat"]["start"] == "20240101.000000" and cur["nonstat"]["end"] == "20240101.030000"
    assert cur["read"]["nhedt"] == 1 and cur["read"]["nhedvec"] == 0
    swn, _ = generate(spec)
    assert re.search(r"INPGRID CURRENT .* NONSTAT 20240101\.000000 1\. HR 20240101\.030000", swn)
    assert "READINP CURRENT" in swn and "VEL" in swn

    # 2D static netCDF with custom variable names on stationary run
    nc2 = tmp_path / "cur2d.nc"
    _cur_nc(nc2, hours=None, u_var="my_u", v_var="my_v")
    runs2 = RQ.build_runs(
        _req(STATIONARY, currents={"grid": str(nc2), "u_var": "my_u", "v_var": "my_v"}),
        tmp_path / "r2d",
    )
    (cur2,) = _cur_inputs(runs2[0].spec)
    assert "nonstat" not in cur2 and "nhedt" not in cur2["read"] and cur2["read"]["nhedvec"] == 0
    swn2, _ = generate(runs2[0].spec)
    assert "INPGRID CURRENT" in swn2 and "NONSTAT" not in swn2
    assert "READINP CURRENT" in swn2 and "VEL" in swn2

    # 3D netCDF on stationary run fails clearly
    with pytest.raises(RQ.RequestError, match="time block"):
        RQ.build_runs(_req(STATIONARY, currents={"grid": str(nc3)}), tmp_path / "r3d_stat")

    # Small grid fails coverage check
    nc_small = tmp_path / "small.nc"
    _cur_nc(nc_small, nx=2, ny=2, dx=1000, hours=4)
    with pytest.raises(RQ.RequestError, match="does not cover"):
        RQ.build_runs(_req(STORM, currents={"grid": str(nc_small)}), tmp_path / "rsmall")


def test_gridded_uneven_spacing_refused(tmp_path):
    xr = pytest.importorskip("xarray")
    nc = tmp_path / "uneven.nc"
    x = np.array([-1000.0, 1000.0, 3000.0, 6000.0, 9000.0, 12000.0, 15000.0])
    y = -1000.0 + 2000.0 * np.arange(6)
    xr.Dataset({"u": (("y", "x"), np.zeros((6, 7))), "v": (("y", "x"), np.zeros((6, 7)))},
               coords={"x": x, "y": y}).to_netcdf(nc)
    with pytest.raises(RQ.RequestError, match="not uniform"):
        RQ.build_runs(_req(STATIONARY, currents={"grid": str(nc)}), tmp_path / "r")


def test_nest_propagation(tmp_path):
    req = _req(
        STORM,
        currents={"series": CUR_UV_SERIES},
        nests=[{"name": "inner", "domain": {"origin": [6000, 2000], "length": [3000, 2000], "resolution": 250}}],
    )
    runs = RQ.build_runs(req, tmp_path)
    assert len(runs) == 2
    for r in runs:
        (cur,) = _cur_inputs(r.spec)
        assert (r.folder / cur["read"]["file"]).exists()
        assert all("VEL" in qs for qs in _table_quantities(r.spec))
        swn, _ = generate(r.spec)
        assert "INPGRID CURRENT" in swn and "READINP CURRENT" in swn and "VEL" in swn


def test_resolve_paths(tmp_path):
    r = RQ.resolve_paths({"currents": {"grid": "data/cur.nc"}}, tmp_path)
    assert r["currents"]["grid"] == str(tmp_path / "data/cur.nc")
    r2 = RQ.resolve_paths({"currents": {"series": "data/cur.csv"}}, tmp_path)
    assert r2["currents"]["series"] == str(tmp_path / "data/cur.csv")


def test_invalid_currents_raise_request_error(tmp_path):
    bad_cases = [
        ("not_a_dict", _req(STATIONARY, currents=0.5), "dict"),
        ("unknown_key", _req(STATIONARY, currents={"u": 0.1, "v": 0.2, "foo": 1}), "unknown keys"),
        ("missing_v", _req(STATIONARY, currents={"u": 0.5}), "both u and v"),
        ("missing_dir", _req(STATIONARY, currents={"speed": 0.5}), "both speed"),
        ("neg_speed", _req(STATIONARY, currents={"speed": -0.5, "dir": 90}), "non-negative"),
        ("bool_u", _req(STATIONARY, currents={"u": True, "v": 0.0}), "numbers"),
        ("both_modes", _req(STATIONARY, currents={"u": 0.1, "v": 0.2, "speed": 0.5, "dir": 90}), "only one"),
        ("u_var_no_grid", _req(STATIONARY, currents={"u": 0.1, "v": 0.2, "u_var": "uo"}), "only for currents.grid"),
        ("series_stationary", _req(STATIONARY, currents={"series": CUR_UV_SERIES}), "time block"),
        ("series_short", _req(STORM, currents={"series": CUR_UV_SERIES[:2]}), "does not cover"),
        ("series_bad_cols", _req(STORM, currents={"series": [{"time": "2024-01-01T00:00", "foo": 1},
                                                             {"time": "2024-01-01T03:00", "foo": 2}]}), "columns"),
    ]
    for label, req, match in bad_cases:
        with pytest.raises(RQ.RequestError, match=match):
            RQ.build_runs(req, tmp_path / label)


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_swan_runs_with_constant_current(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    out = run_request(_req(STATIONARY, currents={"u": 0.5, "v": -0.25}, map=False, transects=[]), tmp_path / "run")
    assert out.status != "FAIL", out.report_text(True)
    tab = parse_table(tmp_path / "run" / "curstat_pts.tab")
    assert np.allclose(tab["VEL_X"], 0.5, atol=1e-2)
    assert np.allclose(tab["VEL_Y"], -0.25, atol=1e-2)


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_swan_slanting_current_matches_analytic(tmp_path):
    """SWAN test case A33 (slancur): a current along x that grows from 0 at y=0 to 2 m/s at
    y=4000 m in deep water, waves from the south. Given here as a request with a gridded
    netCDF current, so it checks the current file, the east/north component order and the
    sign. Analytic Hs and direction from the a33curs.ana reference (Ris 1997); the same run
    with the current reversed is ~8% / 8 deg off, so the check tells the two apart."""
    xr = pytest.importorskip("xarray")
    nc = tmp_path / "slancur.nc"
    xr.Dataset({"u": (("y", "x"), [[0.0, 0.0], [2.0, 2.0]]), "v": (("y", "x"), [[0.0, 0.0], [0.0, 0.0]])},
               coords={"x": [0.0, 16000.0], "y": [0.0, 4000.0]}).to_netcdf(nc)
    req = {
        "name": "slancur",
        "domain": {"origin": [0, 0], "length": [16000, 4000], "resolution": 200},
        "bathymetry": {"depth": 10000},
        # a33curs: Cartesian 120 deg going-to = nautical 150 deg coming-from; narrow spectrum
        "waves": {"hs": 1.0, "tp": 10, "dir": 150, "spread": 2.5, "gamma": 20, "sides": ["S"]},
        "currents": {"grid": str(nc)},
        "physics": "propagation",
        "spectrum": {"mdc": 72, "flow": 0.07, "fhigh": 0.2, "msc": 11},
        "transects": [{"name": "LINE1", "start": [8000, 0], "end": [8000, 4000], "n": 100}],
        "map": False,
    }
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    out = run_request(req, tmp_path / "run")
    assert out.status != "FAIL", out.report_text(True)
    t = parse_table(tmp_path / "run" / "slancur_line1.tab")
    y, hs, dr = np.array(t["YP"]), np.array(t["HS"]), np.array(t["DIR"])
    # analytic (y, Hs, Cartesian dir) at a few points of a33curs.ana
    ana = np.array([[0.0, 1.000000, 120.000000], [1010.1, 1.010977, 118.960739],
                    [2020.2, 1.022310, 117.979568], [3030.3, 1.033957, 117.051704],
                    [3798.0, 1.042994, 116.379555]])
    hs_m = np.interp(ana[:, 0], y, hs)
    dir_m = np.interp(ana[:, 0], y, dr)
    assert np.all(np.abs(hs_m / ana[:, 1] - 1) < 0.02), (hs_m, ana[:, 1])
    assert np.all(np.abs(dir_m - (270 - ana[:, 2])) < 1.5), (dir_m, 270 - ana[:, 2])
    assert np.allclose(np.array(t["VEL_X"])[[0, -1]], [0.0, 2.0], atol=0.02)
