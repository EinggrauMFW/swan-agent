"""Flexible mesh preset (``domain.type: flexible``, docs/kb/meshing.md#flexible-mesh).

Translation and point checks are pure numpy; the request path needs the mesh extra. The
synthetic bay example runs through SWAN (~20 s) when an executable is available.
"""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from swanagent import mesh as MS

ROOT = Path(__file__).resolve().parents[1]


def _flex(**over):
    dom = {"type": "flexible", "origin": [0, 0], "length": [6000, 4000]}
    dom.update(over)
    return {"name": "ftest", "domain": dom}


# ------------------------------------------------------------------ translation
def test_expand_flexible_maps_resolution_and_zones():
    req = _flex(resolution={"offshore_m": 800, "nearshore_m": 120, "poi_m": 40, "growth_rate": 1.3},
                refinement_zones=[{"name": "harbour", "bbox": [100, 200, 300, 400], "resolution_m": 25},
                                  {"name": "cape", "center": [10, 20], "radius": 50, "coast_m": 60}])
    out, notes = MS.expand_flexible(req)
    dom = out["domain"]
    assert dom["type"] == "unstructured" and dom["origin"] == [0, 0]
    sz = dom["mesh"]["size"]
    assert (sz["max"], sz["coast"], sz["points"], sz["obstacles"]) == (800, 120, 40, 40)
    assert sz["grade"] == pytest.approx(0.3) and sz["growth"] == pytest.approx(0.3)
    assert sz["min"] == 25
    assert sz["zones"][0] == {"name": "harbour", "polygon": [[100, 200], [300, 200], [300, 400], [100, 400]],
                              "size": 25.0}
    assert sz["zones"][1] == {"name": "cape", "center": [10, 20], "radius": 50, "coast": 60.0}
    assert dom["mesh"]["growth_rate"] == 1.3
    assert dom["mesh"]["flexible"]["defaulted"] == []
    assert not any(n.startswith("default") for n in notes)
    MS.SizeSpec.from_request(sz)                   # the translated sizes are a valid SizeSpec


def test_expand_flexible_defaults_are_disclosed():
    out, notes = MS.expand_flexible(_flex())
    f = out["domain"]["mesh"]["flexible"]
    assert (f["offshore_m"], f["nearshore_m"], f["poi_m"], f["growth_rate"]) == (160, 32, 16, 1.2)
    assert len(f["defaulted"]) == 4
    assert sum(n.startswith("default (not from data)") for n in notes) == 4
    # spherical: lengths in degrees -> metres (0.9 deg ~ 100 km short side -> 4 km offshore)
    sph = dict(_flex(origin=[105.8, -7.7], length=[1.1, 0.9]), coordinates="spherical")
    f = MS.expand_flexible(sph)[0]["domain"]["mesh"]["flexible"]
    assert f["offshore_m"] == 4000 and f["nearshore_m"] == 800


def test_expand_flexible_user_mesh_keys_win():
    req = _flex(resolution={"offshore_m": 500, "nearshore_m": 100},
                mesh={"open_sides": ["W"], "size": {"coast": 70, "zones": [{"name": "z", "center": [0, 0],
                                                                             "radius": 9, "size": 30}]}})
    sz = MS.expand_flexible(req)[0]["domain"]["mesh"]["size"]
    assert sz["coast"] == 70 and sz["max"] == 500
    assert [z["name"] for z in sz["zones"]] == ["z"]
    assert MS.expand_flexible(req)[0]["domain"]["mesh"]["open_sides"] == ["W"]


def test_expand_flexible_passes_other_types_through():
    req = {"domain": {"type": "unstructured", "origin": [0, 0], "length": [1, 1]}}
    assert MS.expand_flexible(req) == (req, [])


@pytest.mark.parametrize("over,msg", [
    ({"resolution": {"offshore": 5}}, "unknown keys"),
    ({"cells": 5}, "unknown keys"),
    ({"resolution": {"growth_rate": 2.5}}, "growth_rate"),
    ({"resolution": {"offshore_m": 100, "nearshore_m": 200}}, "nearshore_m <= offshore_m"),
    ({"refinement_zones": [{"name": "h", "bbox": [0, 0, 10, 10]}]}, "resolution_m"),
    ({"refinement_zones": [{"name": "h", "resolution_m": 5}]}, "bbox, polygon"),
    ({"refinement_zones": [{"name": "h", "bbox": [10, 0, 0, 10], "resolution_m": 5}]}, "x1 > x0"),
])
def test_expand_flexible_errors(over, msg):
    with pytest.raises(MS.MeshError, match=msg):
        MS.expand_flexible(_flex(**over))


# ------------------------------------------------------------------ QA
def _grid_mesh(n=6, h=100.0):
    xs = np.arange(n) * h
    X, Y = np.meshgrid(xs, xs)
    P = np.column_stack([X.ravel(), Y.ravel()])
    T = []
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            T += [[a, a + 1, a + n + 1], [a, a + n + 1, a + n]]
    return P, np.array(T)


def test_check_points_inside_outside_and_shallow():
    P, T = _grid_mesh()
    depth = np.full(len(P), 10.0)
    depth[0] = 0.5                                    # corner node on the coastal ramp
    hard, warn = MS.check_points(P, T, [(250, 250), (900, 100), (20, 20)], ["IN", "OUT", "RAMP"], depth)
    assert [h["check"].split()[1] for h in hard] == ["OUT"]
    assert len(warn) == 1 and "RAMP" in warn[0]["check"]
    assert MS.check_points(P, T, [], [], depth) == ([], [])


def test_quality_reports_node_ratio_and_growth_warning():
    P, T = _grid_mesh()
    q = MS.quality(P, T, growth_rate=1.2)
    assert q["node_size_ratio"]["max"] < 1.5 and not any("grows" in w["check"] for w in q["warn"])
    # stretch the outer columns: element sizes jump by about 2x across one edge
    P2 = P.copy()
    P2[:, 0] = np.where(P[:, 0] > 250, 250 + (P[:, 0] - 250) * 2.2, P[:, 0])
    q2 = MS.quality(P2, T, growth_rate=1.1)
    assert q2["node_size_ratio"]["max"] > q["node_size_ratio"]["max"]


def test_quality_fails_abrupt_size_jump():
    P, T = _grid_mesh(4)
    P2 = P.copy()
    P2[:, 0] = np.where(P[:, 0] > 150, 150 + (P[:, 0] - 150) * 12.0, P[:, 0])
    q = MS.quality(P2, T)
    assert any("size ratio" in h["check"] for h in q["hard"])


# ------------------------------------------------------------------ request path (mesh extra)
def _need_mesh():
    pytest.importorskip("triangle")
    pytest.importorskip("shapely")
    pytest.importorskip("scipy")


def _land(tmp_path):
    p = tmp_path / "land.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
                 "geometry": {"type": "Polygon", "coordinates": [[[-100, 3000], [6100, 3000], [6100, 4100],
                                                                  [-100, 4100], [-100, 3000]]]}}]}))
    return p


def _flex_request(tmp_path, **over):
    req = {
        "name": "ftest",
        "domain": {"type": "flexible", "origin": [0, 0], "length": [6000, 4000],
                   "resolution": {"offshore_m": 600, "nearshore_m": 150, "poi_m": 60, "growth_rate": 1.2},
                   "refinement_zones": [{"name": "box", "bbox": [2500, 2400, 3500, 3000], "resolution_m": 60}],
                   "mesh": {"coastline": {"source": "file", "path": str(_land(tmp_path))}}},
        "bathymetry": {"slope": {"start": 30, "end": 2, "axis": "y"}},
        "waves": {"hs": 1.5, "tp": 8, "dir": 180, "spread": 20, "sides": ["S"]},
        "physics": "propagation",
        "points": [{"name": "P1", "x": 1500, "y": 2000}],
        "obstacles": [{"name": "bw", "line": [[4000, 2500], [4400, 2700]], "transmission": 0.0}],
        "map": True,
    }
    req.update(over)
    return req


def test_request_flexible_writes_unstructured_swn(tmp_path):
    _need_mesh()
    from swanagent import request as RQ
    from swangen import generate
    run = tmp_path / "run"
    spec, notes = RQ.build(_flex_request(tmp_path), run)
    swn = generate(spec)[0]
    assert "CGRID UNSTRUCTURED" in swn
    assert "OBST TRANSM 0. LINE 4000. 2500. 4400. 2700." in swn   # corners not shifted on a mesh
    rep = json.loads((run / "mesh" / "mesh_report.json").read_text())
    assert rep["quality"]["ok"] and rep["flexible"]["poi_m"] == 60
    assert rep["size"]["lines"] == 1 and rep["size"]["obstacles"] == 60
    assert any(n.startswith("flexible mesh:") for n in notes)
    assert any("estimated serial run time" in n for n in notes)
    assert any("mesh refined to 60 m along it" in n for n in notes)
    assert not any("quarter cell" in n or "shorter than one cell" in n for n in notes)


def test_request_flexible_refines_along_obstacle(tmp_path):
    _need_mesh()
    from swanagent import request as RQ
    import shapely
    ln = shapely.geometry.LineString([[4000, 2500], [4400, 2700]])
    sizes = {}
    for k, obs in (("with", None), ("without", [])):
        run = tmp_path / k
        req = _flex_request(tmp_path) if obs is None else _flex_request(tmp_path, obstacles=obs)
        RQ.build(req, run)
        nodes, tris, _ = MS.read_triangle(run / "ftest")
        d = shapely.distance(shapely.points(nodes), ln)
        sizes[k] = int((d < 120).sum())
    assert sizes["with"] > 2 * sizes["without"], sizes


def test_request_flexible_point_on_land_fails(tmp_path):
    _need_mesh()
    from swanagent import request as RQ
    req = _flex_request(tmp_path, points=[{"name": "ONLAND", "x": 1500, "y": 3500}])
    with pytest.raises(RQ.RequestError, match="ONLAND lies outside the mesh"):
        RQ.build(req, tmp_path / "run")


def test_mesh_build_cli_accepts_flexible(tmp_path):
    _need_mesh()
    from swanagent import request as RQ
    g = RQ.build_mesh_only(_flex_request(tmp_path), tmp_path / "m")
    assert g.report["nodes"] > 100
    assert (tmp_path / "m" / "ftest.node").exists()


# ------------------------------------------------------------------ live example
def _have_swan():
    try:
        from swanagent.paths import swan_exe
        swan_exe()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="needs SWAN")
def test_live_flexible_bay_example(tmp_path, monkeypatch):
    """examples/flexible_bay.yaml: synthetic bay, no downloads, about 20 s."""
    _need_mesh()
    import yaml
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    monkeypatch.chdir(ROOT / "examples")
    req = yaml.safe_load((ROOT / "examples" / "flexible_bay.yaml").read_text())
    o = run_request(req, tmp_path / "run")
    assert o.status in ("PASS", "WARN"), o.report_text()
    t = parse_table(tmp_path / "run" / "flexible_bay_pts.tab")
    hs = dict(zip(["OFFSHORE", "BAY_CENTRE", "HEADLAND", "HARBOUR"], np.ravel(t["HS"]).astype(float)))
    assert 1.9 < hs["OFFSHORE"] < 2.1                         # boundary Hs 2.0 m
    assert hs["HARBOUR"] < 0.75 * hs["BAY_CENTRE"]            # sheltered by the breakwater
    assert (tmp_path / "run" / "figures" / "flexible_bay_mesh_diag.png").exists()
