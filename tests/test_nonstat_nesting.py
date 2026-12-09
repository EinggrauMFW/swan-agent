"""Time-varying (non-stationary) runs, nesting and lon/lat requests.

The builder tests need no SWAN. The last test runs a small 3-hour storm with a nested grid
through SWAN (about 20 s) when a SWAN executable is available.
"""
import os

import numpy as np
import pytest

from swanagent import request as RQ, providers as PV
from swanagent.paths import swan_exe
from swangen import generate


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()

STORM = {
    "name": "storm",
    "domain": {"length": [10000, 6000], "resolution": 500},
    "bathymetry": {"slope": {"start": 30, "end": 2}},
    "time": {"start": "2024-01-01T00:00", "end": "2024-01-01T03:00", "step": "30 min", "output": "1 hr"},
    "wind": {"series": [{"time": "2024-01-01T00:00", "speed": 5, "dir": 260},
                        {"time": "2024-01-01T02:00", "speed": 15, "dir": 270},
                        {"time": "2024-01-01T03:00", "speed": 10, "dir": 280}]},
    "waves": {"series": [{"time": "2024-01-01T00:00", "hs": 1.0, "tp": 8, "dir": 270},
                         {"time": "2024-01-01T03:00", "hs": 2.0, "tp": 10, "dir": 270}]},
    "points": [{"name": "A", "x": 3000, "y": 3000}],
}


def _storm(**over):
    import copy
    r = copy.deepcopy(STORM)
    r.update(over)
    return r


# ------------------------------------------------------------------ helpers
def test_durations_and_times():
    assert PV.parse_duration("20 min") == 1200 and PV.parse_duration("1 hr") == 3600
    assert PV.parse_duration("3600 s") == 3600 and PV.parse_duration("2 hours") == 7200
    assert PV.parse_duration(15) == 900                      # bare numbers are minutes
    assert PV.swan_time("2024-03-08T06:30") == "20240308.063000"
    assert PV.swan_time("20240308.063000") == "20240308.063000"
    assert PV.swan_step(1200) == (20, "MIN") and PV.swan_step(7200) == (2, "HR") and PV.swan_step(90) == (90, "SEC")
    with pytest.raises(ValueError):
        PV.parse_duration("soon")


# ------------------------------------------------------------------ non-stationary
def test_nonstationary_spec(tmp_path):
    spec, notes = RQ.build(_storm(), tmp_path)
    text, _ = generate(spec)
    assert "MODE NONSTATIONARY" in text
    assert "INPGRID WIND" in text and "NONSTAT 20240101.000000 1. HR 20240101.030000" in text
    assert "BOUN SIDE W CCW CON FILE 'storm_bnd.tpar' 1" in text
    assert "TABLE 'PTS' HEAD 'storm_pts.tab' TIME XP" in text and "OUTPUT 20240101.000000 1. HR" in text
    assert "COMPUTE STAT 20240101.000000" in text
    assert "COMPUTE NONSTAT 20240101.000000 30. MIN 20240101.030000" in text
    wnd = (tmp_path / "storm.wnd").read_text().split("\n")
    assert wnd[0] == "20240101.000000" and len([l for l in wnd if l.startswith("2024")]) == 4   # hourly
    # 5 m/s from 260 deg (nautical) blows towards 80 deg: u > 0, v > 0 (small)
    u = float(wnd[1].split()[0])
    assert abs(u - 5 * np.sin(np.radians(80))) < 0.01
    tpar = (tmp_path / "storm_bnd.tpar").read_text().splitlines()
    assert tpar[0] == "TPAR" and tpar[1].split()[:2] == ["20240101.000000", "1.000"]


def test_series_must_cover_the_run(tmp_path):
    r = _storm(time={"start": "2024-01-01T00:00", "end": "2024-01-01T06:00"})
    with pytest.raises(RQ.RequestError, match="does not cover"):
        RQ.build(r, tmp_path)


def test_series_needs_time_block(tmp_path):
    r = _storm()
    del r["time"]
    with pytest.raises(RQ.RequestError, match="time"):
        RQ.build(r, tmp_path)


def test_courant_switches_to_bsbt(tmp_path):
    spec, notes = RQ.build(_storm(time=dict(STORM["time"], step="1 hr")), tmp_path)
    assert spec["numerics"]["prop"] == "bsbt" and any("Courant" in n for n in notes)
    spec, _ = RQ.build(_storm(time=dict(STORM["time"], step="5 min")), tmp_path / "b")
    assert "prop" not in spec.get("numerics", {})


def test_boolean_point_name_is_refused(tmp_path):
    with pytest.raises(RQ.RequestError, match="quotes"):
        RQ.build(_storm(points=[{"name": False, "x": 1000, "y": 1000}]), tmp_path)


def test_point_outside_grid_is_refused(tmp_path):
    with pytest.raises(RQ.RequestError, match="outside"):
        RQ.build(_storm(points=[{"name": "P", "x": 20000, "y": 1000}]), tmp_path)


# ------------------------------------------------------------------ spherical
def test_spherical_resolution_in_metres(tmp_path):
    req = {"name": "sph", "coordinates": "spherical",
           "domain": {"origin": [106.0, -7.5], "length": [0.5, 0.4], "resolution_m": 1000},
           "bathymetry": {"depth": 50}, "waves": {"hs": 2, "tp": 12, "dir": 200},
           "points": [{"name": "P", "lon": 106.2, "lat": -7.3}]}
    spec, notes = RQ.build(req, tmp_path)
    mx, my = spec["grid"]["cells"]
    assert mx == round(0.5 * 111320 * np.cos(np.radians(-7.3)) / 1000) and my == round(0.4 * 111320 / 1000)
    text, _ = generate(spec)
    assert "COORD SPHERICAL" in text and "POINTS 'PTS' 106.2 -7.3" in text
    assert "BOUN SIDE S" in text


def test_esri_bathymetry(tmp_path):
    asc = tmp_path / "z.asc"
    z = -np.tile(np.linspace(100, 10, 11), (9, 1))          # deeper to the west, 9 rows x 11 cols
    hdr = "ncols 11\nnrows 9\nxllcorner 106.0\nyllcorner -7.5\ncellsize 0.05\nnodata_value -9999\n"
    asc.write_text(hdr + "\n".join(" ".join(f"{v:.1f}" for v in row) for row in z) + "\n")
    req = {"name": "esri", "coordinates": "spherical",
           "domain": {"origin": [106.05, -7.45], "length": [0.4, 0.3], "resolution": 0.025},
           "bathymetry": {"esri": str(asc)}, "waves": {"hs": 2, "tp": 12, "dir": 270}, "map": True}
    spec, notes = RQ.build(req, tmp_path / "run")
    text, _ = generate(spec)
    assert "INPGRID BOTTOM 106.025 -7.475 0. 10 8 0.05 0.05 EXC -99." in text
    assert "BOUN SIDE W" in text and "SET DEPMIN 0.05 NAUTICAL" in text


# ------------------------------------------------------------------ nesting
NEST = {"name": "harb", "domain": {"origin": [6000, 2000], "length": [3000, 2000], "resolution": 100},
        "points": [{"name": "H", "x": 8000, "y": 3000}], "map": True}


def test_nested_runs_spec(tmp_path):
    runs = RQ.build_runs(_storm(nests=[NEST]), tmp_path)
    assert [r.name for r in runs] == ["storm", "harb"] and runs[1].parent == "storm"
    parent, child = (generate(r.spec)[0] for r in runs)
    assert "NGRID 'NEST1' 6000. 2000. 0. 3000. 2000." in parent
    assert "NESTOUT 'NEST1' 'storm_harb.nst' OUTPUT 20240101.000000 1. HR" in parent
    assert "BOUN NEST 'storm_harb.nst' CLOSED" in child and "BOUN SIDE" not in child
    assert "CGRID 6000. 2000. 0. 3000. 2000. 30 20" in child
    assert "INPGRID WIND" in child                       # same wind as the coarse run
    assert (tmp_path / "harb" / "harb.bot").exists() and (tmp_path / "storm" / "storm.bot").exists()


def test_nest_outside_or_coarser_is_refused(tmp_path):
    bad = dict(NEST, domain={"origin": [8000, 2000], "length": [3000, 2000], "resolution": 100})
    with pytest.raises(RQ.RequestError, match="inside"):
        RQ.build_runs(_storm(nests=[bad]), tmp_path)
    bad = dict(NEST, domain={"origin": [6000, 2000], "length": [3000, 2000], "resolution": 1000})
    with pytest.raises(RQ.RequestError, match="no larger"):
        RQ.build_runs(_storm(nests=[bad]), tmp_path / "b")


def test_stationary_nest(tmp_path):
    r = _storm(wind={"speed": 10, "dir": 270}, waves={"hs": 2, "tp": 10, "dir": 270}, nests=[NEST])
    del r["time"]
    runs = RQ.build_runs(r, tmp_path)
    parent, child = (generate(x.spec)[0] for x in runs)
    assert "NESTOUT 'NEST1' 'storm_harb.nst'\n" in parent and "COMPUTE\n" in child


def test_resolve_paths(tmp_path):
    absolute = os.path.join(tmp_path.anchor, "abs", "z.asc")      # /abs/z.asc, or C:\abs\z.asc
    r = RQ.resolve_paths({"bathymetry": {"esri": "d/z.asc"}, "wind": {"era5": "e.nc"},
                          "nests": [{"bathymetry": {"esri": {"path": absolute}}}]}, tmp_path)
    assert r["bathymetry"]["esri"]["path"] == str(tmp_path / "d/z.asc")
    assert r["wind"]["era5"] == str(tmp_path / "e.nc")
    assert r["nests"][0]["bathymetry"]["esri"]["path"] == absolute


# ------------------------------------------------------------------ summary of a time series
def test_time_series_summary(tmp_path):
    from swanagent.summary import summarize, to_text
    (tmp_path / "r.swn").write_text("POINTS 'PTS' 1. 1. 2. 2.\nTABLE 'PTS' HEAD 'r.tab' TIME XP YP HS TPS DIR "
                                    "OUTPUT 20240101.000000 1. HR\n")
    rows = []
    for k, hs in enumerate([(1.0, 0.5), (3.0, 1.0), (2.0, 1.5)]):
        for (x, y), h in zip([(1, 1), (2, 2)], hs):
            rows.append(f"20240101.0{k}0000 {x} {y} {h} 10 270")
    (tmp_path / "r.tab").write_text("%\n% Run:r  Table:PTS  SWAN version:41.51\n%\n"
                                    "%       Time   Xp   Yp   Hsig   TPsmoo   Dir\n"
                                    "%   [ ] [m] [m] [m] [sec] [degr]\n%\n" + "\n".join(rows) + "\n")
    s = summarize(tmp_path, "r.swn")[0]
    assert len(s.times) == 3 and [r.hs for r in s.rows] == [2.0, 1.5]
    assert s.rows[0].peak["hs"] == 3.0 and s.rows[0].peak["time"] == "2024-01-01 01:00"
    assert s.rows[1].peak["time"] == "2024-01-01 02:00"
    assert "highest Hs of the run" in to_text([s])


# ------------------------------------------------------------------ SWAN run
@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_nested_storm_runs(tmp_path):
    from swanagent.pipeline import run_request
    out = run_request(_storm(map=True, nests=[NEST]), tmp_path / "run")
    assert out.status == "PASS", out.report_text()
    assert len(out.nests) == 1 and out.nests[0].status == "PASS", out.report_text()
    nb = next(c for c in out.nests[0].checks if c["name"] == "nest_boundary")
    assert nb["metrics"]["median_rel_diff"] < 0.05
    pts = out.summary[0]
    assert len(pts.times) == 4 and pts.rows[0].peak["hs"] > pts.rows[0].hs * 0.9
    assert (tmp_path / "run" / "harb" / "storm_harb.nst").exists()


def test_series_from_csv(tmp_path):
    (tmp_path / "w.csv").write_text("time,speed,dir\n2024-01-01T00:00,5,270\n2024-01-01T03:00,10,270\n")
    (tmp_path / "b.csv").write_text("time,hs,tp,dir,spread\n2024-01-01T00:00,1,8,270,20\n"
                                    "2024-01-01T03:00,2,9,270,30\n")
    r = _storm(wind={"series": "w.csv"}, waves={"series": "b.csv"})
    r = RQ.resolve_paths(r, tmp_path)
    spec, _ = RQ.build(r, tmp_path / "run")
    wnd = (tmp_path / "run" / "storm.wnd").read_text().split()
    assert wnd[0] == "20240101.000000" and len([w for w in wnd if w.startswith("2024")]) == 2   # 3-hourly
    tpar = (tmp_path / "run" / "storm_bnd.tpar").read_text().splitlines()
    assert tpar[2].split() == ["20240101.030000", "2.000", "9.00", "270.0", "30.0"]
