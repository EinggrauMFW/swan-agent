"""Request-builder and live SWAN 41.51 tests for vegetation, mud, and sea ice."""
import copy
import re

import numpy as np
import pytest

from swanagent import request as RQ
from swangen import generate

from test_nonstat_nesting import STORM, SKIP_SWAN

STATIONARY = {
    "name": "coastal",
    "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
    "bathymetry": {"depth": 4.0},
    "waves": {"hs": 1.0, "tp": 7.0, "dir": 270.0, "spread": 20.0},
    "physics": "propagation",
    "points": [
        {"name": "OFF", "x": 200, "y": 500},
        {"name": "MID", "x": 1000, "y": 500},
        {"name": "END", "x": 1800, "y": 500},
    ],
    "map": False,
}


def _req(base=STATIONARY, **over):
    r = copy.deepcopy(base)
    r.update(over)
    return r


def _inputs(spec, q):
    return [i for i in spec["inputs"] if i["quantity"] == q]


def _table_quantities(spec):
    return [r["table"]["quantities"] for o in spec["outputs"] for r in o["requests"] if "table" in r]


# ------------------------------------------------------------------ vegetation requests

def test_vegetation_constant_and_zones(tmp_path):
    spec, notes = RQ.build(
        _req(vegetation={"height": 1.0, "diameter": 0.02, "nstems": 150, "drag": 1.0}),
        tmp_path / "const",
    )
    assert spec["physics"]["vegetation"] == {
        "iveg": 1, "height": 1.0, "diamtr": 0.02, "nstems": 150, "drag": 1.0,
    }
    assert not _inputs(spec, "nplants")
    assert all("DISVEG" in qs and "NPLANTS" not in qs for qs in _table_quantities(spec))
    swn, _ = generate(spec)
    assert "\nVEGE 1 1. 0.02 150 1.\n" in swn
    assert any("vegetation" in n and "DISVEG" in n for n in notes)

    # Spatial zones (box + polygon)
    spec_z, notes_z = RQ.build(
        _req(vegetation={
            "height": 1.0, "diameter": 0.02, "drag": 1.0,
            "zones": [
                {"box": [600, 0, 1400, 1000], "nstems": 200},
                {"polygon": [[1400, 200], [1900, 200], [1900, 800], [1400, 800]], "nstems": 80},
            ],
        }),
        tmp_path / "zones",
    )
    (inp,) = _inputs(spec_z, "nplants")
    assert spec_z["physics"]["vegetation"]["nstems"] == 1
    assert all("DISVEG" in qs and "NPLANTS" in qs for qs in _table_quantities(spec_z))
    arr = np.loadtxt(tmp_path / "zones" / inp["read"]["file"])
    assert arr.shape == (11, 21)
    assert arr.min() == 0.0 and arr.max() == 200.0 and 80.0 in arr
    swn_z, _ = generate(spec_z)
    assert "INPGRID NPLANTS" in swn_z and "READINP NPLANTS" in swn_z and "VEGE 1 1. 0.02 1 1." in swn_z
    assert any("NPLANTS" in n for n in notes_z)


def test_vegetation_netcdf_and_layers(tmp_path):
    xr = pytest.importorskip("xarray")
    x = np.linspace(-200, 2200, 7)
    y = np.linspace(-200, 1200, 5)
    np_grid = np.full((len(y), len(x)), 120.0)
    nc = tmp_path / "veg.nc"
    xr.Dataset({"nplants": (("y", "x"), np_grid)}, coords={"x": x, "y": y}).to_netcdf(nc)

    spec, _ = RQ.build(
        _req(vegetation={
            "grid": str(nc),
            "layers": [
                {"height": 0.5, "diameter": 0.03, "drag": 1.1},
                {"height": 0.5, "diameter": 0.01, "drag": 1.0},
            ],
        }),
        tmp_path / "nc",
    )
    (inp,) = _inputs(spec, "nplants")
    assert "nonstat" not in inp
    assert len(spec["physics"]["vegetation"]["layers"]) == 2
    swn, _ = generate(spec)
    assert "INPGRID NPLANTS" in swn and "VEGE 1 0.5 0.03 1 1.1 0.5 0.01 1 1." in swn


# ------------------------------------------------------------------ mud requests

def test_mud_constant_zones_and_netcdf(tmp_path):
    spec, notes = RQ.build(
        _req(mud={"thickness": 0.5, "rhom": 1350, "viscm": 0.008}),
        tmp_path / "const",
    )
    assert spec["physics"]["mud"] == {"layer": 0.5, "rhom": 1350.0, "viscm": 0.008}
    assert all("DISMUD" in qs for qs in _table_quantities(spec))
    swn, _ = generate(spec)
    assert "\nMUD 0.5 1350. 0.008\n" in swn
    assert any("mud dissipation" in n and "DISMUD" in n for n in notes)

    # Zones
    spec_z, _ = RQ.build(
        _req(mud={"rhom": 1400, "zones": [{"box": [500, 0, 1500, 1000], "layer": 0.4}]}),
        tmp_path / "zones",
    )
    (inp,) = _inputs(spec_z, "mudlayer")
    arr = np.loadtxt(tmp_path / "zones" / inp["read"]["file"])
    assert arr.min() == 0.0 and arr.max() == 0.4
    swn_z, _ = generate(spec_z)
    assert "INPGRID MUDLAYER" in swn_z and "MUD RHOM 1400." in swn_z

    # 3D time-varying netCDF mud thickness
    xr = pytest.importorskip("xarray")
    t = np.datetime64("2024-01-01T00:00") + np.arange(4) * np.timedelta64(1, "h")
    x = np.linspace(-1000, 11000, 7)
    y = np.linspace(-1000, 7000, 5)
    ml = np.array([np.full((len(y), len(x)), 0.2 + 0.1 * k) for k in range(4)])
    nc = tmp_path / "mud3d.nc"
    xr.Dataset({"mudlayer": (("time", "y", "x"), ml)}, coords={"time": t, "x": x, "y": y}).to_netcdf(nc)
    spec_nc, _ = RQ.build(_req(STORM, mud={"grid": str(nc)}), tmp_path / "nc")
    (inp_nc,) = _inputs(spec_nc, "mudlayer")
    assert inp_nc["nonstat"]["end"] == "20240101.030000"
    swn_nc, _ = generate(spec_nc)
    assert re.search(r"INPGRID MUDLAYER .* NONSTAT 20240101\.000000 1\. HR 20240101\.030000", swn_nc)


# ------------------------------------------------------------------ ice requests

def test_ice_constant_mixed_and_zones(tmp_path):
    spec, notes = RQ.build(
        _req(ice={"aice": 0.8, "hice": 0.5, "method": "d15", "chf": 0.12, "icewind": 1}),
        tmp_path / "d15",
    )
    assert spec["set"]["icewind"] == 1
    assert spec["ice"] == {"aice": 0.8, "hice": 0.5}
    assert spec["physics"]["sice"] == {"method": "d15", "chf": 0.12}
    assert all({"AICE", "HICE", "DISICE"}.issubset(qs) for qs in _table_quantities(spec))
    swn, _ = generate(spec)
    assert "SET NAUTICAL ICEWIND 1" in swn
    assert "\nICE 0.8 0.5\n" in swn
    assert "\nSICE D15 0.12\n" in swn
    assert any("sea ice" in n and "DISICE" in n for n in notes)

    # Mixed gridded aice + constant hice via zones
    spec_z, _ = RQ.build(
        _req(ice={"zones": [{"box": [600, 0, 1600, 1000], "aice": 0.75}], "hice": 0.4, "method": "m18"}),
        tmp_path / "zones",
    )
    (ai_inp,) = _inputs(spec_z, "aice")
    assert spec_z["ice"] == {"hice": 0.4}
    assert not _inputs(spec_z, "hice")
    arr = np.loadtxt(tmp_path / "zones" / ai_inp["read"]["file"])
    assert arr.min() == 0.0 and arr.max() == 0.75
    swn_z, _ = generate(spec_z)
    assert "INPGRID AICE" in swn_z and "ICE 0. 0.4" in swn_z and "SICE M18" in swn_z


def test_ice_netcdf_2d_and_3d(tmp_path):
    xr = pytest.importorskip("xarray")
    x = np.linspace(-1000, 11000, 7)
    y = np.linspace(-1000, 7000, 5)
    t = np.datetime64("2024-01-01T00:00") + np.arange(4) * np.timedelta64(1, "h")
    siconc = np.array([np.full((len(y), len(x)), 0.2 * (k + 1)) for k in range(4)])
    sithick = np.array([np.full((len(y), len(x)), 0.3 + 0.1 * k) for k in range(4)])
    nc = tmp_path / "ice3d.nc"
    xr.Dataset(
        {"siconc": (("time", "y", "x"), siconc), "sithick": (("time", "y", "x"), sithick)},
        coords={"time": t, "x": x, "y": y},
    ).to_netcdf(nc)

    spec, _ = RQ.build(_req(STORM, ice={"grid": str(nc), "method": "r21b", "npf": 4.0}), tmp_path / "nc3")
    assert _inputs(spec, "aice") and _inputs(spec, "hice")
    assert "ice" not in spec
    swn, _ = generate(spec)
    assert "INPGRID AICE" in swn and "INPGRID HICE" in swn and "SICE R21B 2.9 4." in swn


# ------------------------------------------------------------------ nests & resolve_paths & errors

def test_nest_propagation_and_override(tmp_path):
    req = _req(
        STORM,
        vegetation={"height": 0.6, "diameter": 0.02, "drag": 1.0,
                    "zones": [{"box": [0, 0, 10000, 6000], "nstems": 100}]},
        mud={"layer": 0.4},
        ice={"aice": 0.5, "method": "r19"},
        nests=[
            {
                "name": "keep_all",
                "domain": {"origin": [6000, 2000], "length": [2000, 2000], "resolution": 250},
                "points": [{"name": "N1", "x": 7000, "y": 3000}],
            },
            {
                "name": "no_ice",
                "domain": {"origin": [2000, 2000], "length": [2000, 2000], "resolution": 250},
                "ice": False,
                "mud": {"layer": 0.8},
                "points": [{"name": "N2", "x": 3000, "y": 3000}],
            },
        ],
    )
    runs = RQ.build_runs(req, tmp_path)
    assert len(runs) == 3
    parent, keep_all, no_ice = runs

    for r in (parent, keep_all):
        (vi,) = _inputs(r.spec, "nplants")
        assert (r.folder / vi["read"]["file"]).exists()
        # constant layer, or (where the grid reaches the shore) a MUDLAYER grid capped by depth
        assert r.spec["physics"]["mud"] == {"layer": 0.4} or (
            r.spec["physics"]["mud"] is True and _inputs(r.spec, "mudlayer"))
        assert r.spec["ice"] == {"aice": 0.5}
        assert r.spec["physics"]["sice"] == {"method": "r19"}
        assert all({"DISVEG", "NPLANTS", "DISMUD", "AICE", "DISICE"}.issubset(qs) for qs in _table_quantities(r.spec))

    # Overridden nest kept vegetation, changed mud layer, and opted out of ice
    assert _inputs(no_ice.spec, "nplants")
    assert no_ice.spec["physics"]["mud"] == {"layer": 0.8}
    assert "ice" not in no_ice.spec and "sice" not in no_ice.spec["physics"]
    assert all("AICE" not in qs and "DISMUD" in qs for qs in _table_quantities(no_ice.spec))


def test_resolve_paths_for_veg_mud_ice(tmp_path):
    r = RQ.resolve_paths(
        {
            "vegetation": {"grid": "data/veg.nc", "zones": [{"polygon": "data/marsh.geojson", "nstems": 50}]},
            "mud": {"file": {"path": "data/mud.dat", "origin": [0, 0], "cells": [2, 2], "spacing": [10, 10]}},
            "ice": {"aice": {"grid": "data/aice.nc"}, "hice": {"file": {"path": "data/hice.dat", "origin": [0, 0], "cells": [2, 2], "spacing": [10, 10]}}},
            "nests": [{"name": "inner", "domain": {"origin": [0, 0], "length": [10, 10], "resolution": 5},
                       "ice": {"grid": "data/nest_ice.nc"}}],
        },
        tmp_path,
    )
    assert r["vegetation"]["grid"] == str(tmp_path / "data/veg.nc")
    assert r["vegetation"]["zones"][0]["polygon"] == str(tmp_path / "data/marsh.geojson")
    assert r["mud"]["file"]["path"] == str(tmp_path / "data/mud.dat")
    assert r["ice"]["aice"]["grid"] == str(tmp_path / "data/aice.nc")
    assert r["ice"]["hice"]["file"]["path"] == str(tmp_path / "data/hice.dat")
    assert r["nests"][0]["ice"]["grid"] == str(tmp_path / "data/nest_ice.nc")


def test_invalid_veg_mud_ice_raise_request_error(tmp_path):
    bad_cases = [
        ("veg_no_nstems", _req(vegetation={"height": 0.5, "diameter": 0.01, "drag": 1.0}), "nstems"),
        ("veg_jac_layers", _req(vegetation={"method": "jacobsen", "layers": [
            {"height": 0.5, "diameter": 0.01, "nstems": 50, "drag": 1.0},
            {"height": 0.5, "diameter": 0.02, "nstems": 50, "drag": 1.0},
        ]}), "multiple vertical layers"),
        ("veg_conflict", _req(physics={"vegetation": {"height": 0.5, "diamtr": 0.01, "nstems": 10, "drag": 1}},
                              vegetation={"height": 0.5, "diameter": 0.01, "nstems": 10, "drag": 1}), "not both"),
        ("mud_no_layer", _req(mud={"rhom": 1300}), "give layer"),
        ("mud_both_layer_grid", _req(mud={"layer": 0.5, "zones": [{"box": [0, 0, 100, 100], "layer": 0.5}]}), "not both"),
        ("ice_bad_aice", _req(ice={"aice": 1.5}), "<= 1"),
        ("ice_d15_no_hice", _req(ice={"aice": 0.8, "method": "d15"}), "requires ice thickness"),
        ("ice_bad_icewind", _req(ice={"aice": 0.5, "icewind": 2}), "must be 0"),
        ("ice_r19_chf", _req(ice={"aice": 0.5, "method": "r19", "chf": 0.1}), "d15, m18, or r21b"),
    ]
    for label, req, match in bad_cases:
        with pytest.raises(RQ.RequestError, match=match):
            RQ.build_runs(req, tmp_path / label)


# ------------------------------------------------------------------ live SWAN 41.51 smoke tests

@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_smoke_vegetation_mud_ice(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table

    base = run_request(_req(), tmp_path / "base")
    assert base.status == "PASS", base.report_text(True)
    hs_base = float(parse_table(tmp_path / "base" / "coastal_pts.tab")["HS"][-1])

    veg = run_request(
        _req(vegetation={
            "height": 0.8, "diameter": 0.01, "drag": 1.0,
            "zones": [{"box": [400, 0, 1600, 1000], "nstems": 30}],
        }),
        tmp_path / "veg",
    )
    assert veg.status != "FAIL", veg.report_text(True)
    tveg = parse_table(tmp_path / "veg" / "coastal_pts.tab")
    assert tveg["HS"][-1] < hs_base * 0.9
    assert float(tveg["DISVEG"][1]) > 0.0
    assert abs(float(tveg["NPLANTS"][1]) - 30.0) < 1e-3

    mud = run_request(_req(mud={"layer": 0.5, "rhom": 1300, "viscm": 0.0076}), tmp_path / "mud")
    assert mud.status != "FAIL", mud.report_text(True)
    tmud = parse_table(tmp_path / "mud" / "coastal_pts.tab")
    assert tmud["HS"][-1] < hs_base * 0.95
    assert float(tmud["DISMUD"][1]) > 0.0

    ice = run_request(_req(ice={"aice": 0.8, "hice": 0.5, "method": "d15", "chf": 0.1}), tmp_path / "ice")
    assert ice.status != "FAIL", ice.report_text(True)
    tice = parse_table(tmp_path / "ice" / "coastal_pts.tab")
    assert tice["HS"][-1] < hs_base * 0.9
    assert abs(float(tice["AICE"][1]) - 0.8) < 1e-4
    assert abs(float(tice["HICE"][1]) - 0.5) < 1e-4
    assert float(tice["DISICE"][1]) > 0.0

    # Stationary nested run propagating vegetation zone to child nest
    nested = run_request(
        _req(
            vegetation={"height": 0.8, "diameter": 0.01, "drag": 1.0,
                        "zones": [{"box": [400, 0, 1600, 1000], "nstems": 30}]},
            map=True,
            nests=[{
                "name": "marsh",
                "domain": {"origin": [600, 200], "length": [800, 600], "resolution": 50},
                "points": [{"name": "IN", "x": 1000, "y": 500}],
                "map": True,
            }],
        ),
        tmp_path / "nested",
    )
    assert nested.status != "FAIL", nested.report_text(True)
    assert len(nested.nests) == 1 and nested.nests[0].status != "FAIL", nested.report_text(True)
    tnest = parse_table(tmp_path / "nested" / "marsh" / "marsh_pts.tab")
    assert abs(float(tnest["NPLANTS"][0]) - 30.0) < 1e-3
    assert float(tnest["DISVEG"][0]) > 0.0
