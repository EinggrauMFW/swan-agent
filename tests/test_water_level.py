"""Water level (tide) in requests: constant, uniform series, gridded netCDF, STOFS.

The builder tests need no SWAN or network. One test runs a 3-hour synthetic tide through
SWAN and checks that the WATLEV output follows the input (skipped without a SWAN build).
The STOFS download test runs only with SWANAGENT_NET=1 (it reads from AWS S3).
"""
import copy
import os
import re

import numpy as np
import pytest

from swanagent import request as RQ, providers as PV
from swangen import generate

from test_nonstat_nesting import STORM, SKIP_SWAN

TIDE = [{"time": f"2024-01-01T{h:02d}:00", "level": round(float(0.8 * np.sin(2 * np.pi * h / 12.42)), 3)}
        for h in range(0, 4)]


def _req(**over):
    r = copy.deepcopy(STORM)
    r.update(over)
    return r


def _wlevel_inputs(spec):
    return [i for i in spec["inputs"] if i["quantity"] == "wlevel"]


def test_constant_level_is_set_level(tmp_path):
    spec, notes = RQ.build(_req(water_level=0.7), tmp_path)
    assert spec["set"]["level"] == 0.7 and not _wlevel_inputs(spec)
    spec, _ = RQ.build(_req(water_level={"level": -0.3}), tmp_path)
    assert spec["set"]["level"] == -0.3


def test_uniform_series(tmp_path):
    spec, notes = RQ.build(_req(water_level={"series": TIDE}), tmp_path)
    (wl,) = _wlevel_inputs(spec)
    assert wl["nonstat"]["start"] == "20240101.000000" and wl["nonstat"]["unit"] == "HR"
    assert wl["grid"]["cells"] == [1, 1]
    lines = (tmp_path / wl["read"]["file"]).read_text().split("\n")
    assert lines[0] == "20240101.000000" and len(lines) == 4 * 3 + 1
    assert any("WATLEV" in r["table"]["quantities"] for o in spec["outputs"] for r in o["requests"] if "table" in r)
    swn, _ = generate(spec)
    assert re.search(r"INPGRID WLEVEL .* NONSTAT 20240101\.000000 1\. HR 20240101\.030000", swn)
    assert "READINP WLEVEL" in swn
    assert any("time-varying water level" in n for n in notes)


def test_series_csv_and_errors(tmp_path):
    csv = tmp_path / "tide.csv"
    csv.write_text("time,level\n" + "".join(f"{r['time']},{r['level']}\n" for r in TIDE))
    spec, _ = RQ.build(_req(water_level={"series": str(csv)}), tmp_path / "a")
    assert _wlevel_inputs(spec)
    with pytest.raises(RQ.RequestError, match="does not cover"):
        RQ.build(_req(water_level={"series": TIDE[:2]}), tmp_path / "b")
    stat = _req(water_level={"series": TIDE})
    del stat["time"]
    stat["waves"] = {"hs": 1, "tp": 8, "dir": 270}
    stat["wind"] = {"speed": 10, "dir": 270}
    with pytest.raises(RQ.RequestError, match="time block"):
        RQ.build(stat, tmp_path / "c")
    with pytest.raises(RQ.RequestError, match="unknown keys"):
        RQ.build(_req(water_level={"tides": 1}), tmp_path / "d")
    with pytest.raises(RQ.RequestError, match="spherical"):
        RQ.build(_req(water_level={"stofs": "htp"}), tmp_path / "e")


def _tide_nc(path, x0=-1000, y0=-1000, nx=8, ny=6, dx=2000, hours=4, var="zeta"):
    xr = pytest.importorskip("xarray")
    t = np.datetime64("2024-01-01T00:00") + np.arange(hours) * np.timedelta64(1, "h")
    x, y = x0 + dx * np.arange(nx), y0 + dx * np.arange(ny)
    z = np.array([0.5 * np.sin(k / 2) + 1e-5 * x[None, :] + 0 * y[:, None] for k in range(hours)])
    xr.Dataset({var: (("time", "y", "x"), z)}, coords={"time": t, "x": x, "y": y}).to_netcdf(path)
    return z


def test_gridded_file(tmp_path):
    _tide_nc(tmp_path / "tide.nc")
    spec, notes = RQ.build(_req(water_level={"grid": str(tmp_path / "tide.nc")}), tmp_path)
    (wl,) = _wlevel_inputs(spec)
    assert wl["grid"]["spacing"] == [2000.0, 2000.0]
    assert wl["grid"]["cells"][0] >= 5 and wl["nonstat"]["end"] == "20240101.030000"
    body = (tmp_path / wl["read"]["file"]).read_text().split("\n")
    assert body[0] == "20240101.000000"
    # file too small for the 10 x 6 km grid
    _tide_nc(tmp_path / "small.nc", nx=3, ny=3)
    with pytest.raises(RQ.RequestError, match="does not cover"):
        RQ.build(_req(water_level={"grid": str(tmp_path / "small.nc")}), tmp_path / "x")


def test_nest_gets_water_level(tmp_path):
    req = _req(water_level={"series": TIDE},
               nests=[{"name": "inner", "domain": {"origin": [6000, 2000], "length": [3000, 2000], "resolution": 250}}])
    runs = RQ.build_runs(req, tmp_path)
    assert all(_wlevel_inputs(r.spec) for r in runs)
    assert (tmp_path / "inner" / "inner.wlv").exists()


def test_relative_paths(tmp_path):
    r = RQ.resolve_paths({"water_level": {"grid": "data/t.nc"}}, tmp_path)
    assert r["water_level"]["grid"] == str(tmp_path / "data/t.nc")


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_swan_follows_tide(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    out = run_request(_req(water_level={"series": TIDE, "offset": 0.1}, map=False), tmp_path / "run")
    assert out.status != "FAIL", out.report_text(True)
    tab = parse_table(tmp_path / "run" / "storm_pts.tab")
    want = np.array([r["level"] for r in TIDE]) + 0.1
    assert np.allclose(tab["WATLEV"].ravel()[-4:], want, atol=2e-3)


@pytest.mark.skipif(os.environ.get("SWANAGENT_NET") != "1", reason="network test (SWANAGENT_NET=1)")
def test_stofs_download(tmp_path):
    from swanagent.tide import fetch_stofs
    ds = fetch_stofs((106.3, -7.2, 106.6, -6.9), "2024-03-10T00:00", "2024-03-10T03:00", "htp",
                     tmp_path / "t.nc", log=lambda m: None)
    assert ds.wlevel.shape[0] == 4 and float(abs(ds.wlevel).max()) < 2
