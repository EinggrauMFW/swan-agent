"""Unstructured mesh generation (workflow ``meshing``, docs/kb/meshing.md).

Coastline cleaning, size function, SWAN hard rules, Triangle files and the request path need
``triangle`` + ``shapely`` (extra ``mesh``) but no SWAN. One small live run (an A21-like
shoaling flume on a generated mesh, ~5 s) runs when a SWAN executable is available.
"""
import json
import math
import os

import numpy as np
import pytest

shapely = pytest.importorskip("shapely")
pytest.importorskip("triangle")
pytest.importorskip("scipy")

import shapely.geometry as SG  # noqa: E402

from swanagent import coast as CO  # noqa: E402
from swanagent import mesh as MS  # noqa: E402
from swanagent import request as RQ  # noqa: E402
from swanagent.paths import swan_exe  # noqa: E402


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()


# ------------------------------------------------------------------ geometry helpers
def _box_domain(lx=6000.0, ly=4000.0):
    dom = {"origin": [0.0, 0.0], "length": [lx, ly]}
    proj = CO.LocalProj(lx / 2, ly / 2, spherical=False)
    dp = CO.domain_polygon(dom, proj)
    return dom, proj, dp, CO.domain_sides(dp, dom)


def _messy_land():
    """Coast along the north with a thin mole, a narrow inlet, a big and a tiny island."""
    main = SG.box(-100, 3000, 6100, 4100)
    mole = SG.box(2000, 2500, 2030, 3001)                 # 30 m wide: thinner than h
    inlet = SG.box(4000, 2990, 4040, 3600)                # 40 m wide water channel into land
    big = SG.Point(3000, 1500).buffer(400)
    tiny = SG.Point(1000, 1000).buffer(20)
    return [main.union(mole).difference(inlet), big, tiny]


def test_projection_round_trip():
    p = CO.LocalProj(106.3, -7.25)
    x, y = p.fwd([106.0, 106.6], [-7.5, -7.0])
    lo, la = p.inv(x, y)
    assert np.allclose(lo, [106.0, 106.6]) and np.allclose(la, [-7.5, -7.0])
    assert abs(p.ky - 111195) < 5 and abs(p.kx / p.ky - math.cos(math.radians(-7.25))) < 1e-12


def test_domain_sides_box_order():
    _, _, dp, sides = _box_domain()
    assert list(sides) == ["S", "E", "N", "W"]
    assert np.allclose(sides["S"].coords, [(0, 0), (6000, 0)])
    assert np.allclose(sides["W"].coords, [(0, 4000), (0, 0)])


def test_clean_removes_and_logs():
    _, _, dp, sides = _box_domain()
    res = CO.clean(_messy_land(), dp, sides, "auto", 100.0)
    s = res.summary()
    assert res.water.geom_type == "Polygon" and res.water.is_valid
    assert set(res.open_lines) == {"S", "E", "W"}           # N is land
    steps = {k.split(":")[0] for k in s}
    assert steps == {"narrow", "islands"}
    assert s["narrow:land feature removed"] == 1 and s["narrow:channel closed"] == 1
    assert s["islands:island dropped"] == 1
    # the mole is gone, the big island stays as a hole, the tiny one is dropped
    assert res.water.contains(SG.Point(2015, 2700))           # mole removed
    assert len(res.water.interiors) == 1
    assert not SG.Polygon(res.water.interiors[0]).contains(SG.Point(1000, 1000))
    for e in res.log:
        assert {"step", "what", "area_m2", "x", "y"} <= set(e)


def test_clean_keep_zone_protects_mole():
    _, _, dp, sides = _box_domain()
    keep = [SG.box(1900, 2400, 2150, 3100)]
    res = CO.clean(_messy_land(), dp, sides, "auto", 100.0, keep=keep)
    assert not res.water.contains(SG.Point(2015, 2700))     # mole kept as land


def test_resample_cuts_spikes():
    spike = SG.Polygon([(0, 0), (1000, 0), (1000, 500), (520, 520), (500, 900), (480, 520), (0, 500)])
    out = CO._resample(spike, 100.0, 30.0)
    P = np.asarray(out.exterior.coords)[:-1]
    n = len(P)
    ang = []
    for i in range(n):
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        u, v = a - b, c - b
        ang.append(math.degrees(math.acos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1))))
    assert min(ang) >= 29.0


# ------------------------------------------------------------------ size function
def test_sizespec_from_request_and_errors():
    s = MS.SizeSpec.from_request({"coast": 100, "max": 800, "wave": {"period": "auto"}}, period_auto=12)
    assert s.coast == 100 and s.max == 800 and s.wave_period == 12
    with pytest.raises(MS.MeshError, match="unknown keys"):
        MS.SizeSpec.from_request({"coastal": 100})
    with pytest.raises(MS.MeshError, match="min <= coast <= max"):
        MS.SizeSpec.from_request({"coast": 3000, "max": 1000})


def test_wavelength_limits():
    T = 10.0
    L0 = 9.81 * T * T / (2 * math.pi)
    assert abs(MS.wavelength(np.array([2000.0]), T)[0] / L0 - 1) < 1e-3
    assert abs(MS.wavelength(np.array([0.5]), T)[0] / (T * math.sqrt(9.81 * 0.5)) - 1) < 0.02


def test_size_function_grades_and_bounds():
    _, _, dp, sides = _box_domain()
    res = CO.clean(_messy_land(), dp, sides, "auto", 100.0)
    spec = MS.SizeSpec(coast=100, max=800, min=50, wave_change=None, shallow_depth=None)
    bg = MS.size_function(res.water, res.open_lines, spec)
    h = bg.h[bg.wet]
    assert h.min() >= 50 - 1e-6 and h.max() <= 800 + 1e-6
    ds = float(bg.x[1] - bg.x[0])
    dx = np.abs(np.diff(bg.h, axis=1)) / ds
    dy = np.abs(np.diff(bg.h, axis=0)) / ds
    assert max(dx.max(), dy.max()) <= spec.grade * 1.05
    near = bg.sample(np.array([3000.0]), np.array([2950.0]))[0]
    far = bg.sample(np.array([3000.0]), np.array([100.0]))[0]
    assert near < 200 < far


def test_size_zone_refines():
    _, _, dp, sides = _box_domain()
    res = CO.clean(_messy_land(), dp, sides, "auto", 100.0)
    z = {"name": "z", "center": [1000.0, 1000.0], "radius": 400, "size": 60}
    spec = MS.SizeSpec(coast=100, max=800, min=50, wave_change=None, shallow_depth=None, zones=[z])
    bg = MS.size_function(res.water, res.open_lines, spec)
    assert bg.sample(np.array([1000.0]), np.array([1000.0]))[0] <= 61


# ------------------------------------------------------------------ mesh + quality
@pytest.fixture(scope="module")
def made_mesh():
    _, _, dp, sides = _box_domain()
    res = CO.clean(_messy_land(), dp, sides, "auto", 100.0)
    spec = MS.SizeSpec(coast=100, max=600, min=50, wave_change=None, shallow_depth=None)
    bg = MS.size_function(res.water, res.open_lines, spec)
    return MS.triangulate(res.water, res.open_lines, bg), res


def test_triangulate_passes_hard_rules(made_mesh):
    m, _ = made_mesh
    q = MS.quality(m.nodes, m.tris, m.markers)
    assert q["ok"], q["hard"]
    assert q["min_angle"] >= 25 and q["max_angle"] < MS.SWAN_MAX_ANGLE
    lo, hi = q["valence_interior"]
    assert lo >= 4 and hi <= 10


def test_markers_and_side_chains(made_mesh):
    m, res = made_mesh
    used = set(np.unique(m.markers)) - {0}
    assert MS.LAND_MARKER in used
    names = {s["name"]: s for s in m.sides}
    assert set(names) == {"S", "E", "W"}
    for s in m.sides:
        assert set(m.markers[s["nodes"]]) <= {s["marker"], MS.LAND_MARKER}
        L = np.asarray(s["length"])
        assert np.all(np.diff(L) > 0)
        line = res.open_lines[s["name"]]
        assert 0 < L[-1] <= line.length + 1e-6
        for k in (0, -1):
            assert line.distance(SG.Point(m.nodes[s["nodes"][k]])) < 1e-6
        assert abs(L[-1] - SG.LineString(m.nodes[s["nodes"]]).length) < 0.01


def test_quality_catches_bad_meshes():
    # a sliver with a 172 deg angle
    P = np.array([[0, 0], [1, 0], [0.5, 0.035], [0.5, -1]], float)
    T = np.array([[0, 1, 2], [0, 3, 1]])
    q = MS.quality(P, T)
    assert not q["ok"] and any("angle" in h["check"] for h in q["hard"])
    # a fan of 12 triangles round one interior vertex
    th = np.linspace(0, 2 * np.pi, 13)[:-1]
    P = np.vstack([[0, 0], np.column_stack([np.cos(th), np.sin(th)])])
    T = np.array([[0, 1 + k, 1 + (k + 1) % 12] for k in range(12)])
    q = MS.quality(P, T)
    assert not q["ok"] and any("per interior vertex" in h["check"] for h in q["hard"])


def test_write_read_round_trip(tmp_path, made_mesh):
    m, _ = made_mesh
    d = np.linspace(1, 20, m.n)
    files = MS.write_triangle(tmp_path / "t", m.nodes, m.tris, m.markers, d, fmt="%.3f")
    assert [f.suffix for f in files] == [".node", ".ele", ".bot"]
    first = (tmp_path / "t.node").read_text().splitlines()
    assert first[0].split() == [str(m.n), "2", "0", "1"] and first[1].split()[0] == "1"
    nodes, tris, mk = MS.read_triangle(tmp_path / "t")
    assert np.allclose(nodes, m.nodes, atol=1e-3)
    assert np.array_equal(tris, m.tris) and np.array_equal(mk, m.markers)
    assert len((tmp_path / "t.bot").read_text().split()) == m.n
    res = MS.check_file(tmp_path / "t.node", spherical=False)
    assert res["ok"]


def test_depth_at_nodes_bilinear_average_ramp():
    fn = lambda x, y: 10.0 + 0.01 * np.asarray(x) + 0 * np.asarray(y)  # noqa: E731
    xy = np.array([[100.0, 0], [500.0, 0], [0.0, 0]])
    d, n = MS.depth_at_nodes(xy, np.array([10.0, 1000.0, 10.0]), fn, cell_m=50.0)
    assert n == 0 and np.allclose(d, [11.0, 15.0, 10.0])   # linear field: average = centre value
    dry = lambda x, y: np.where(np.asarray(x) > 50, 5.0, -1.0)  # noqa: E731
    d, n = MS.depth_at_nodes(np.array([[0.0, 0], [100.0, 0]]), np.array([10.0, 10.0]), dry, 50.0,
                             dist_m=np.array([20.0, 100.0]))
    assert n == 1 and abs(d[0] - (MS.MIN_DEPTH + MS.RAMP_SLOPE * 20)) < 1e-9 and d[1] == 5.0


# ------------------------------------------------------------------ request path
def _land_file(tmp_path):
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": SG.mapping(g)} for g in _messy_land()]}
    p = tmp_path / "land.geojson"
    p.write_text(json.dumps(fc))
    return p


def _mesh_request(tmp_path, **over):
    req = {
        "name": "mtest",
        "domain": {"type": "unstructured", "origin": [0, 0], "length": [6000, 4000],
                   "mesh": {"coastline": {"source": "file", "path": str(_land_file(tmp_path))},
                            "size": {"coast": 150, "max": 600, "wave": None, "shallow": None}}},
        "bathymetry": {"slope": {"start": 30, "end": 2, "axis": "y"}},
        "waves": {"hs": 1.5, "tp": 8, "dir": 180, "spread": 20, "sides": ["S"]},
        "physics": "propagation",
        "points": [{"name": "P1", "x": 1500, "y": 2000}],
        "map": True,
    }
    req.update(over)
    return req


def test_request_writes_unstructured_swn(tmp_path):
    from swangen import generate
    run = tmp_path / "run"
    spec, notes = RQ.build(_mesh_request(tmp_path), run)
    swn = generate(spec)[0]
    assert "CGRID UNSTRUCTURED" in swn
    assert "READ UNSTRUCTURED triangle 'mtest'" in swn
    assert "INPGRID BOTTOM UNSTRUCTURED" in swn and "'mtest.bot'" in swn
    assert "BOUN SIDE 1 CCW" in swn
    for ext in (".node", ".ele", ".bot"):
        assert (run / f"mtest{ext}").exists()
    sides = json.loads((run / "mesh" / "sides.json").read_text())["sides"]
    assert {s["box_side"] for s in sides} >= {"S"}
    rep = json.loads((run / "mesh" / "mesh_report.json").read_text())
    assert rep["quality"]["ok"] and rep["cleaning"]
    assert any("mesh:" in n for n in notes)
    d = np.loadtxt(run / "mtest.bot")
    assert d.min() >= MS.MIN_DEPTH - 1e-9 and d.max() <= 30.0 + 1e-6


@pytest.mark.parametrize("extra,msg", [({"setup": True}, "setup"), ({"diffraction": True}, "diffraction")])
def test_request_refuses_setup_and_diffraction(tmp_path, extra, msg):
    with pytest.raises(RQ.RequestError, match=msg):
        RQ.build(_mesh_request(tmp_path, **extra), tmp_path / "run")


def test_request_refuses_nests_and_unknown_keys(tmp_path):
    req = _mesh_request(tmp_path, nests=[{"name": "n", "domain": {"origin": [0, 0], "length": [10, 10],
                                                                   "resolution": 1}}])
    with pytest.raises(RQ.RequestError, match="nest"):
        RQ.build_runs(req, tmp_path / "run")
    req = _mesh_request(tmp_path)
    req["domain"]["mesh"]["sizes"] = {}
    with pytest.raises(RQ.RequestError, match="unknown keys"):
        RQ.build(req, tmp_path / "run2")


def test_mesh_reuse_from_file(tmp_path):
    run = tmp_path / "run"
    RQ.build(_mesh_request(tmp_path), run)
    req = _mesh_request(tmp_path)
    req["domain"]["mesh"] = {"file": str(run / "mtest.node")}
    spec, notes = RQ.build(req, tmp_path / "run2")
    assert (tmp_path / "run2" / "mtest.node").exists()
    from swangen import generate
    assert "BOUN SIDE" in generate(spec)[0]


def test_spherical_variable_lengths_in_degrees(tmp_path):
    """Spherical meshes: sides.json lengths and BOUNDSPEC VARIABLE len are in degrees."""
    land = SG.box(106.0, -7.0, 106.3, -6.8)
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
                                                     "geometry": SG.mapping(land)}]}
    lf = tmp_path / "land.geojson"
    lf.write_text(json.dumps(fc))
    req = {"name": "sph", "coordinates": "spherical",
           "domain": {"type": "unstructured", "origin": [106.0, -7.3], "length": [0.3, 0.4],
                      "mesh": {"coastline": {"source": "file", "path": str(lf)}, "open_sides": ["S"],
                               "size": {"coast": 800, "max": 2500, "wave": None, "shallow": None}}},
           "bathymetry": {"depth": 20},
           "waves": {"hs": 2, "tp": 10, "dir": 180, "spread": 20, "sides": ["S"]},
           "physics": "propagation", "points": [{"name": "A", "lon": 106.15, "lat": -7.1}]}
    run = tmp_path / "run"
    RQ.build(req, run)
    s = json.loads((run / "mesh" / "sides.json").read_text())["sides"]
    south = [v for v in s if v["box_side"] == "S"][0]
    assert abs(south["length"][-1] - 0.3) < 1e-3
    node = (run / "sph.node").read_text().splitlines()[1].split()
    assert 105.9 < float(node[1]) < 106.4 and -7.4 < float(node[2]) < -6.7


def test_nonstationary_mesh_spins_up_in_separate_run(tmp_path):
    """SWAN 41.51 aborts on a second COMPUTE on a mesh: the stationary start is its own run."""
    from swangen import generate
    req = _mesh_request(tmp_path, time={"start": "2024-03-08T00:00", "end": "2024-03-08T03:00",
                                        "step": "20 min", "output": "1 hr"})
    runs = RQ.build_runs(req, tmp_path / "run")
    main = runs[0]
    assert main.spinup and main.hot_file == "mtest_spin.hot"
    spin = generate(main.spinup)[0]
    swn = generate(main.spec)[0]
    assert "COMPUTE STAT 20240308.000000" in spin and "NONSTAT" not in spin.split("COMPUTE STAT")[1]
    assert "HOTFILE 'mtest_spin.hot'" in spin
    assert "INIT HOTSTART 'mtest_spin.hot'" in swn
    assert "COMPUTE STAT" not in swn and "COMPUTE NONSTAT" in swn
    req2 = _mesh_request(tmp_path, time=dict(req["time"], spinup=False))
    assert RQ.build_runs(req2, tmp_path / "run2")[0].spinup is None


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_live_nonstationary_mesh_hotstart(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    req = {"name": "fl", "domain": {"type": "unstructured", "origin": [0, 0], "length": [4000, 4000],
                                    "mesh": {"coastline": {"source": "file", "path": str(_empty_land(tmp_path))},
                                             "open_sides": ["W"],
                                             "size": {"coast": 200, "max": 200, "wave": None, "shallow": None}}},
           "bathymetry": {"slope": {"start": 20, "end": 2, "axis": "x"}},
           "waves": {"hs": 1.0, "tp": 10, "dir": 270, "spread": 10, "sides": ["W"]},
           "physics": "propagation",
           "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T01:00", "step": "20 min", "output": "1 hr"},
           "points": [{"name": "D5", "x": 3600, "y": 2000}]}
    o = run_request(req, tmp_path / "run")
    assert o.status in ("PASS", "WARN"), o.report_text()
    assert (tmp_path / "run" / "spinup" / "fl_spin.hot").exists()
    assert not (tmp_path / "run" / "_spinup").exists()
    hs = np.ravel(parse_table(tmp_path / "run" / "fl_pts.tab")["HS"])
    assert hs[0] > 1.0            # spun up at the first output time, not calm sea


def test_import_without_triangle(monkeypatch):
    import builtins
    import importlib
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "triangle":
            raise ImportError("no triangle")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    importlib.reload(MS)
    with pytest.raises(MS.MeshError, match="triangle"):
        MS.triangulate(SG.box(0, 0, 1, 1), {}, None)
    monkeypatch.undo()
    importlib.reload(MS)


def test_cli_mesh_check(tmp_path, made_mesh, capsys):
    from swanagent import cli
    m, _ = made_mesh
    MS.write_triangle(tmp_path / "c", m.nodes, m.tris, m.markers)
    rc = cli.main(["mesh", "check", str(tmp_path / "c.node")])
    assert rc in (0, None)
    assert ": OK" in capsys.readouterr().out


# ------------------------------------------------------------------ live SWAN
@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable")
def test_live_mesh_matches_regular_grid(tmp_path):
    """Shoaling on a 4 x 4 km slope: a generated 100 m mesh and a 100 m regular grid give the
    same Hs (narrow flumes do not: closed mesh sides drain more energy, docs/kb/meshing.md)."""
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    land = _empty_land(tmp_path)
    hs = {}
    for typ in ("unstructured", "regular"):
        dom = {"origin": [0, 0], "length": [4000, 4000]}
        if typ == "unstructured":
            dom.update(type="unstructured", mesh={"coastline": {"source": "file", "path": str(land)},
                                                  "open_sides": ["W"],
                                                  "size": {"coast": 100, "max": 100, "wave": None, "shallow": None}})
        else:
            dom["resolution"] = 100
        req = {"name": "flume", "domain": dom, "bathymetry": {"slope": {"start": 20, "end": 2, "axis": "x"}},
               "waves": {"hs": 1.0, "tp": 10, "dir": 270, "spread": 10, "sides": ["W"]},
               "physics": "propagation", "points": [{"name": "D5", "x": 3600, "y": 2000}]}
        o = run_request(req, tmp_path / typ)
        assert o.status in ("PASS", "WARN"), o.report_text()
        hs[typ] = float(np.ravel(parse_table(tmp_path / typ / "flume_pts.tab")["HS"])[0])

    def cg(d, T=10.0):
        L = MS.wavelength(np.array([d]), T)[0]
        k = 2 * math.pi / L
        return 0.5 * L / T * (1 + 2 * k * d / math.sinh(2 * k * d))
    ks = math.sqrt(cg(20.0) / cg(20 - 18 * 3600 / 4000))
    assert abs(hs["unstructured"] / hs["regular"] - 1) < 0.02, hs
    assert abs(hs["unstructured"] / ks - 1) < 0.06, (hs, ks)


def _empty_land(tmp_path):
    p = tmp_path / "noland.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": []}))
    return p


def test_load_land_drops_overture_archipelago_outline(tmp_path):
    # Overture base/land holds OSM place=archipelago outlines (subtype land) that cover the
    # sea between islands; meshing on them leaves no water (seen at Sumba, 2026-12-16).
    from swanagent.coast import load_land

    def feat(cls, box, subtype="land"):
        x0, y0, x1, y1 = box
        ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
        return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {"subtype": subtype, "class": cls}}
    fc = {"type": "FeatureCollection", "features": [
        feat("archipelago", (114.0, -11.0, 128.0, -8.0)),
        feat("island", (119.0, -10.0, 120.0, -9.5)),
        feat("forest", (119.2, -9.9, 119.3, -9.8), subtype="forest"),
    ]}
    p = tmp_path / "land.geojson"
    p.write_text(json.dumps(fc))
    land = load_land(p)
    assert len(land) == 1 and land[0].bounds == (119.0, -10.0, 120.0, -9.5)
