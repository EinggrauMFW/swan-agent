"""Time-varying (non-stationary) runs, nesting and lon/lat requests.

The builder tests need no SWAN. The last test runs a small 3-hour storm with a nested grid
through SWAN (about 20 s) when a SWAN executable is available.
"""
import os
from pathlib import Path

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


@pytest.mark.parametrize("depth, step, bsbt", [
    (50, "5 min", True),       # cg(0.03 Hz, 50 m) = 20.4 m/s: C = 12.2, but only 4.7 from cg at Tp
    (20, "5 min", False),      # shallow: the lowest frequency is slowed to 13.6 m/s, C = 8.2
])
def test_courant_guard_uses_the_lowest_frequency_at_the_local_depth(tmp_path, depth, step, bsbt):
    """SWAN 41.51 (swancom5.ftn) tests the first frequency bin at each point, not the peak period."""
    spec, notes = RQ.build(_storm(bathymetry={"depth": depth}, time=dict(STORM["time"], step=step)), tmp_path)
    assert (spec.get("numerics", {}).get("prop") == "bsbt") is bsbt
    assert any("Courant" in n and "0.03 Hz" in n for n in notes) is bsbt


def test_courant_guard_follows_a_user_lowest_frequency(tmp_path):
    t = dict(STORM["time"], step="5 min")
    spec, _ = RQ.build(_storm(bathymetry={"depth": 50}, time=t, spectrum={"flow": 0.06}), tmp_path)
    assert "prop" not in spec.get("numerics", {})              # cg(0.06 Hz, 50 m) = 15.5 m/s, C = 9.3


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_swan_runs_what_the_courant_guard_lets_through(tmp_path):
    """A step SWAN refuses with its default scheme (C = 12) must run as the builder writes it."""
    from swanagent.pipeline import run_request
    out = run_request(_storm(bathymetry={"depth": 50}, time=dict(STORM["time"], step="5 min")), tmp_path)
    prt = next(tmp_path.glob("*.prt")).read_text(encoding="utf-8", errors="replace")
    assert "CFL greater than 10" not in prt and out.status != "FAIL"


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


# ------------------------------------------------------------------ rotated & curvilinear nesting
def test_rotated_nests_spec_and_world_bathy(tmp_path):
    req = {
        "name": "rotp",
        "domain": {"origin": [0, 0], "length": [8000, 6000], "resolution": 400, "angle": 15},
        "bathymetry": {"slope": {"start": 30, "end": 5, "axis": "x"}},
        "waves": {"hs": 2.0, "tp": 9.0, "dir": 255},
        "nests": [{
            "name": "rotc",
            "domain": {"origin": [3500, 2200], "length": [2000, 1500], "resolution": 100, "angle": 30},
            "points": [{"name": "H", "x": 4200, "y": 3200}],
            "map": True,
        }],
        "map": True,
    }
    runs = RQ.build_runs(req, tmp_path)
    parent, child = (generate(r.spec)[0] for r in runs)
    assert "CGRID 0. 0. 15. 8000. 6000. 20 15" in parent
    assert "NGRID 'NEST1' 3500. 2200. 30. 2000. 1500." in parent
    assert "NESTOUT 'NEST1' 'rotp_rotc.nst'" in parent
    assert "CGRID 3500. 2200. 30. 2000. 1500. 20 15" in child
    assert "BOUN NEST 'rotp_rotc.nst' CLOSED" in child
    # Bottom field on rotated grid must evaluate slope at true world (X, Y)
    pg = RQ._grid(req["domain"])
    pb = RQ._bathy(req["bathymetry"], pg)
    X, Y = pg.coords_2d()
    np.testing.assert_allclose(pb.field(pg), pb.depth_at(X, Y))


def test_rotated_and_curvilinear_refusals(tmp_path):
    with pytest.raises(RQ.RequestError, match="unrotated"):
        RQ.build({"name": "sp", "coordinates": "spherical",
                  "domain": {"origin": [106, -7], "length": [1, 1], "cells": [10, 10], "angle": 10},
                  "bathymetry": {"depth": 20}, "waves": {"hs": 1, "tp": 8, "dir": 270}, "map": True}, tmp_path)
    # Corner protrudes outside parent after rotation
    with pytest.raises(RQ.RequestError, match="inside"):
        RQ.build_runs({
            "name": "p", "domain": {"origin": [0, 0], "length": [2000, 2000], "resolution": 200, "angle": 0},
            "bathymetry": {"depth": 20}, "waves": {"hs": 1, "tp": 8, "dir": 270},
            "nests": [{"name": "c", "domain": {"origin": [1200, 1200], "length": [1000, 1000], "resolution": 100, "angle": 45},
                       "map": True}],
        }, tmp_path / "out")
    # Coarser cell rotated inside fine parent
    with pytest.raises(RQ.RequestError, match="no larger"):
        RQ.build_runs({
            "name": "p", "domain": {"origin": [0, 0], "length": [2000, 2000], "resolution": 100, "angle": 10},
            "bathymetry": {"depth": 20}, "waves": {"hs": 1, "tp": 8, "dir": 270},
            "nests": [{"name": "c", "domain": {"origin": [500, 500], "length": [800, 800], "resolution": 200, "angle": 25},
                       "map": True}],
        }, tmp_path / "coarse")
    # Inverted (clockwise / non-CCW) curvilinear quad rejected cleanly
    with pytest.raises(RQ.RequestError, match="non-CCW"):
        RQ.build({"name": "badcurv",
                  "domain": {"type": "curvilinear", "cells": [4, 4],
                             "corners": [[0, 0], [0, 1000], [1000, 1000], [1000, 0]]},
                  "bathymetry": {"depth": 20}, "waves": {"hs": 1, "tp": 8, "dir": 270}, "map": True},
                 tmp_path / "badc")


def test_curvilinear_grid_and_nesting_modes(tmp_path):
    from swanagent.pipeline import _map_file
    # 1. Stretched rectangular curvilinear child -> uses NGRID + NESTOUT, COMPGRID map
    req_rect = {
        "name": "main",
        "domain": {"origin": [0, 0], "length": [4000, 3000], "resolution": 250},
        "bathymetry": {"slope": {"start": 25, "end": 5}},
        "waves": {"hs": 2.0, "tp": 9.0, "dir": 270},
        "nests": [{
            "name": "crect",
            "domain": {"type": "curvilinear", "origin": [1000, 600], "length": [1800, 1400],
                       "angle": 12, "cells": [12, 10], "stretch": [1.1, 1.05]},
            "points": [{"name": "P", "x": 1800, "y": 1400}],
            "map": True,
        }],
    }
    runs = RQ.build_runs(req_rect, tmp_path / "rect")
    parent_swn, child_swn = (generate(r.spec)[0] for r in runs)
    assert "NGRID 'NEST1' 1000. 600. 12. 1800. 1400." in parent_swn
    assert "CGRID CURVILINEAR 12 10" in child_swn
    assert ("READGRID COOR" in child_swn or "READ COOR" in child_swn)
    assert "INPGRID BOTTOM CURVILINEAR 0. 0. 12 10" in child_swn
    assert "TABLE 'COMPGRID' HEAD 'crect_map.tab'" in child_swn
    assert _map_file(runs[1].spec) == "crect_map.tab"

    # 2. Warped/trapezoidal curvilinear child (corners) -> POINTS + SPECOUT + BOUN NEST
    req_warp = {
        "name": "main",
        "domain": {"origin": [0, 0], "length": [4000, 3000], "resolution": 250},
        "bathymetry": {"depth": 20},
        "waves": {"hs": 1.8, "tp": 8.0, "dir": 270},
        "nests": [{
            "name": "cwarp",
            "domain": {"type": "curvilinear", "cells": [8, 6],
                       "corners": [[1000, 700], [2600, 800], [2500, 2300], [1100, 2100]]},
            "map": True,
        }],
    }
    wruns = RQ.build_runs(req_warp, tmp_path / "warp")
    wp_swn, wc_swn = (generate(r.spec)[0] for r in wruns)
    assert "POINTS 'NEST1' FILE 'main_cwarp.loc'" in wp_swn
    assert ("SPECOUT 'NEST1' SPEC2D 'main_cwarp.nst'" in wp_swn
            or "SPEC 'NEST1' SPEC2D 'main_cwarp.nst'" in wp_swn)
    assert (tmp_path / "warp" / "main" / "main_cwarp.loc").exists()
    assert "CGRID CURVILINEAR 8 6" in wc_swn and "BOUN NEST 'main_cwarp.nst' CLOSED" in wc_swn

    # 3. Top-level curvilinear domain via external grid file (idla=1) -> BOUN SEGMENT XY
    nx, ny = 5, 4
    X = np.tile(np.linspace(0, 2000, nx), (ny, 1))
    Y = np.tile(np.linspace(0, 1500, ny)[:, None], (1, nx)) + 0.05 * X
    gfile = tmp_path / "ext.grd"
    with gfile.open("w") as f:
        for row in X[::-1]:
            f.write(" ".join(f"{v:.2f}" for v in row) + "\n")
        for row in Y[::-1]:
            f.write(" ".join(f"{v:.2f}" for v in row) + "\n")
    req_ext = RQ.resolve_paths({
        "name": "topc",
        "domain": {"type": "curvilinear", "cells": [nx - 1, ny - 1], "file": "ext.grd", "idla": 1},
        "bathymetry": {"depth": 18},
        "waves": {"hs": 1.5, "tp": 8, "dir": 270},
        "nests": [{"name": "sub", "domain": {"origin": [500, 400], "length": [800, 600], "resolution": 100}, "map": True}],
        "map": True,
    }, tmp_path)
    truns = RQ.build_runs(req_ext, tmp_path / "ext_run")
    tp_swn, tc_swn = (generate(r.spec)[0] for r in truns)
    assert "BOUN SEGMENT XY" in tp_swn and "BOUN SIDE" not in tp_swn
    assert "POINTS 'NEST1' FILE 'topc_sub.loc'" in tp_swn and (
        "SPECOUT 'NEST1' SPEC2D 'topc_sub.nst'" in tp_swn or "SPEC 'NEST1' SPEC2D 'topc_sub.nst'" in tp_swn)


def _write_tab(path: Path, cols: list[str], rows: list[list[float]]):
    hdr = ["%", "% Run:A1  Table:MAP  SWAN version:41.51AB", "%",
           "%       " + "  ".join(cols), "%       " + "  ".join("[ ]" for _ in cols), "%"]
    lines = ["  ".join(f"{v:.6f}" for v in r) for r in rows]
    path.write_text("\n".join(hdr + lines) + "\n")


def test_nest_consistency_rotated_and_curvilinear(tmp_path):
    from swanagent.pipeline import nest_consistency
    from swancheck.checks import check_run

    def field_hs(x, y, scale=1.0):
        return scale * (1.8 + 0.00015 * x - 0.00008 * y)

    # 1. Rotated parent (20 deg) + rotated child (35 deg), NO .swn metadata needed
    pg = PV.Grid(0.0, 0.0, 5000.0, 4000.0, 10, 8, angle=20.0)
    cg = PV.Grid(1400.0, 1200.0, 1600.0, 1200.0, 8, 6, angle=35.0)
    pX, pY = pg.coords_2d()
    cX, cY = cg.coords_2d()
    ptab, ctab = tmp_path / "p_rot.tab", tmp_path / "c_rot.tab"
    _write_tab(ptab, ["XP", "YP", "HS"], np.column_stack([pX.ravel(), pY.ravel(), field_hs(pX, pY).ravel()]))
    _write_tab(ctab, ["XP", "YP", "HS"], np.column_stack([cX.ravel(), cY.ravel(), field_hs(cX, cY).ravel()]))
    res = nest_consistency(ptab, ctab)
    assert res["status"] == "PASS" and res["metrics"]["median_rel_diff"] < 0.01

    bad_tab = tmp_path / "c_bad.tab"
    _write_tab(bad_tab, ["XP", "YP", "HS"], np.column_stack([cX.ravel(), cY.ravel(), field_hs(cX, cY, 1.35).ravel()]))
    assert nest_consistency(ptab, bad_tab)["status"] == "WARN"

    # 2. Curvilinear parent + warped curvilinear child with TIME, verified through swancheck.check_run
    cg_p = RQ._grid({"type": "curvilinear", "cells": [10, 8], "corners": [[0, 0], [5000, 300], [4800, 4200], [100, 3900]]})
    cg_c = RQ._grid({"type": "curvilinear", "cells": [6, 5], "corners": [[1200, 1000], [3200, 1200], [3000, 2900], [1300, 2700]]})
    pdir, cdir = tmp_path / "cp", tmp_path / "cc"
    pdir.mkdir(); cdir.mkdir()
    (pdir / "p.swn").write_text(
        "PROJECT 'p' 'A1'\nMODE NONST TWOD\nCGRID CURV 10 8 CIRCLE 36 0.03 1. 37\n"
        "READGRID COOR 1. 'p.grd' 3 0 FREE\nTABLE 'COMPGRID' HEAD 'p_map.tab' TIME XP YP HS\n"
        "COMPUTE NONSTAT 20240101.000000 1. HR 20240101.010000\nSTOP\n")
    (cdir / "c.swn").write_text(
        "PROJECT 'c' 'A1'\nMODE NONST TWOD\nCGRID CURV 6 5 CIRCLE 36 0.03 1. 37\n"
        "READGRID COOR 1. 'c.grd' 3 0 FREE\nTABLE 'COMPGRID' HEAD 'c_map.tab' TIME XP YP HS\n"
        "COMPUTE NONSTAT 20240101.000000 1. HR 20240101.010000\nSTOP\n")
    (cdir / "norm_end").write_text("normal end of run\n")
    (cdir / "c.prt").write_text("SWAN VERSION NUMBER 41.51AB\n accuracy OK in 100.0 % of wet grid points ( 99.5 % required)\n")
    px2, py2 = cg_p.coords_2d()
    cx2, cy2 = cg_c.coords_2d()
    prows = [[t, x, y, field_hs(x, y, 1.0 + 0.2 * k)] for k, t in enumerate((20240101.00, 20240101.01))
             for x, y in zip(px2.ravel(), py2.ravel())]
    crows = [[t, x, y, field_hs(x, y, 1.0 + 0.2 * k)] for k, t in enumerate((20240101.00, 20240101.01))
             for x, y in zip(cx2.ravel(), cy2.ravel())]
    _write_tab(pdir / "p_map.tab", ["TIME", "XP", "YP", "HS"], prows)
    _write_tab(cdir / "c_map.tab", ["TIME", "XP", "YP", "HS"], crows)
    rep = check_run(cdir, "c.swn", parent_dir=pdir)
    nb = next(c for c in rep.checks if c.name == "nest_boundary")
    assert nb.status == "PASS" and nb.metrics["times"] == 2 and nb.metrics["median_rel_diff"] < 0.01


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_live_rotated_and_curvilinear_nests(tmp_path):
    from swanagent.pipeline import run_request

    rot_req = {
        "name": "rotrun",
        "domain": {"origin": [0, 0], "length": [4000, 3000], "resolution": 400, "angle": 15},
        "bathymetry": {"slope": {"start": 25, "end": 8, "axis": "x"}},
        "waves": {"hs": 1.8, "tp": 8.0, "dir": 255},
        "nests": [{
            "name": "subrot",
            "domain": {"origin": [1200, 1000], "length": [1400, 1000], "resolution": 140, "angle": 30},
            "points": [{"name": "P", "x": 1800, "y": 1600}],
            "map": True,
        }],
        "map": True,
    }
    out = run_request(rot_req, tmp_path / "rot_live")
    assert out.status == "PASS", out.report_text()
    assert out.nests[0].status == "PASS", out.report_text()
    nb = next(c for c in out.nests[0].checks if c["name"] == "nest_boundary")
    assert nb["metrics"]["median_rel_diff"] < 0.10

    curv_req = {
        "name": "curvrun",
        "domain": {"origin": [0, 0], "length": [4000, 3000], "resolution": 400},
        "bathymetry": {"slope": {"start": 25, "end": 8, "axis": "x"}},
        "waves": {"hs": 1.8, "tp": 8.0, "dir": 270},
        "nests": [{
            "name": "warp",
            "domain": {"type": "curvilinear", "cells": [8, 6],
                       "corners": [[1000, 600], [2800, 700], [2700, 2300], [1100, 2200]]},
            "points": [{"name": "P", "x": 1800, "y": 1400}],
            "map": True,
        }],
        "map": True,
    }
    out2 = run_request(curv_req, tmp_path / "curv_live")
    assert out2.status == "PASS", out2.report_text()
    assert out2.nests[0].status == "PASS", out2.report_text()
    nb2 = next(c for c in out2.nests[0].checks if c["name"] == "nest_boundary")
    assert nb2["metrics"]["median_rel_diff"] < 0.10

    from swanagent import plots as PL
    r_figs = {p.name for p in PL.plot_run(tmp_path / "rot_live", animate=False, three_d=False)}
    c_figs = {p.name for p in PL.plot_run(tmp_path / "curv_live", animate=False, three_d=False)}
    assert {"hs_map_peak.png", "hs_map_nested.png"} <= r_figs
    assert {"hs_map_peak.png", "hs_map_nested.png"} <= c_figs
