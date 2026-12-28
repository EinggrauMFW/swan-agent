"""Obstacles (breakwaters), diffraction and wave setup.

Generator, request-builder, parser and reference-solution tests need no SWAN. Small
SWAN runs (a breakwater gap and setup on a beach) run when a SWAN
executable is available. The full comparison with reference solutions is
scripts/validate_coastal.py (docs/kb/coastal-structures.md).
"""
import copy
import json
import math
import os

import numpy as np
import pytest

from swanagent import request as RQ
from swanagent.paths import swan_exe
from swancheck import coastal as CO
from swancheck.parsers import parse_swn
from swangen import generate
from swangen.generator import SpecError


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()

GAP = {
    "name": "gap",
    "domain": {"length": [1000, 800], "resolution": 20},
    "bathymetry": {"depth": 10},
    "waves": {"hs": 1.0, "tp": 6, "dir": 180, "spread": 15, "sides": ["S"]},
    "physics": "propagation",
    "obstacles": [{"name": "west", "line": [[20, 300], [450, 300]]},
                  {"name": "east", "line": [[550, 300], [980, 300]], "transmission": 0.2, "reflection": 0.4}],
    "diffraction": True,
    "map": True,
}


def _spec(tmp_path, req):
    spec, notes = RQ.build(req, tmp_path)
    return spec, notes, generate(spec)[0]


# ---------------------------------------------------------------- generator
def _gen_spec(physics, numerics=None):
    s = {"project": {"name": "t", "nr": "1"},
         "grid": {"type": "regular", "origin": [0, 0], "angle": 0, "length": [1000, 1000], "cells": [10, 10],
                  "spectrum": {"circle": True, "mdc": 36, "flow": 0.05, "fhigh": 1, "msc": 30}},
         "inputs": [{"quantity": "bottom", "grid": {"origin": [0, 0], "angle": 0, "cells": [1, 1],
                                                    "spacing": [1000, 1000]}, "read": {"file": "b.bot"}}],
         "physics": physics, "outputs": [], "compute": {}}
    if numerics:
        s["numerics"] = numerics
    return s


def test_generator_obstacle_commands_in_manual_order():
    txt, _ = generate(_gen_spec({
        "breaking": True,
        "obstacles": [{"transmission": 0.2, "reflection": {"coef": 0.5, "diffuse": True}, "line": [[1, 2], [3, 4]]},
                      {"transmission": {"goda": {"hgt": 2.5}}, "reflection": 0.3,
                       "line": [[1, 2], [3, 4], [5, 6], [7, 8]]},
                      {"transmission": {"dangremond": {"hgt": 2, "slope": 30, "bk": 5}},
                       "freeboard": {"hgt": 2, "quay": True}, "line": [[1, 2], [3, 4]]}],
        "setup": {"supcor": 0.1},
        "diffraction": {"idiffr": 1, "smpar": 0.2, "smnum": 4, "cgmod": 1},
        "switch_off": ["quadrupl"]}))
    lines = [l for l in txt.splitlines() if l and not l.startswith("$")]
    assert "OBST TRANSM 0.2 REFL 0.5 RDIFF 1. LINE 1. 2. 3. 4." in lines
    assert "OBST DAM GODA 2.5 REFL 0.3 LINE 1. 2. &" in lines and "     7. 8." in lines
    assert "OBST DAM DANGREMOND 2. 30. 5. FREEBOARD 2. 1. 1. QUAY LINE 1. 2. 3. 4." in lines
    # manual order: ... OBSTACLE, SETUP, DIFFRACTION, OFF
    i = {k: next(n for n, l in enumerate(lines) if l.startswith(k)) for k in ("BREA", "OBST", "SETUP", "DIFFRAC", "OFF")}
    assert i["BREA"] < i["OBST"] < i["SETUP"] < i["DIFFRAC"] < i["OFF"]
    assert "SETUP 0.1" in lines and "DIFFRAC 1 0.2 4 1" in lines


def test_generator_rejects_bad_obstacles():
    with pytest.raises(SpecError, match="two"):
        generate(_gen_spec({"obstacles": [{"line": [[0, 0]]}]}))
    with pytest.raises(SpecError, match=r"reflection\^2"):
        generate(_gen_spec({"obstacles": [{"transmission": 0.8, "reflection": 0.8, "line": [[0, 0], [1, 1]]}]}))
    s = _gen_spec({"obstacles": [{"reflection": 0.5, "line": [[0, 0], [1, 1]]}]})
    s["grid"]["spectrum"] = {"sector": [0, 90], "mdc": 9, "flow": 0.05, "fhigh": 1, "msc": 30}
    with pytest.raises(SpecError, match="CIRCLE"):
        generate(s)


def test_generator_stat_needs_stopc():
    txt, _ = generate(_gen_spec({}, {"stat": {"mxitst": 50, "alfa": 0.01}}))
    assert "NUM STOPC STAT 50 0.01" in txt


# ---------------------------------------------------------------- request builder
def test_request_obstacles_and_diffraction(tmp_path):
    spec, notes, txt = _spec(tmp_path, GAP)
    ph = spec["physics"]
    assert len(ph["obstacles"]) == 2 and ph["obstacles"][1]["transmission"] == 0.2
    d = ph["diffraction"]
    assert d["smpar"] == 0.2 and 1 <= d["smnum"] <= 20
    assert spec["numerics"]["stat"] == {"mxitst": 50, "alfa": 0.01}
    # corners on grid lines move a quarter cell (20 m cells): SWAN would apply the transmission twice
    assert "$ obstacle west" in txt and "OBST TRANSM 0.2 REFL 0.4 LINE 550. 305. 985. 305." in txt
    assert any("quarter cell" in n for n in notes)
    assert any("rubble mounds reflect" in n for n in notes)
    sw = tmp_path / "x.swn"
    sw.write_text(txt)
    obs = parse_swn(sw).obstacles
    assert [o["name"] for o in obs] == ["west", "east"]
    assert obs[1]["trans"] == 0.2 and obs[1]["refl"] == 0.4 and obs[0]["trans"] == 0.0


def test_request_obstacle_options(tmp_path):
    req = dict(GAP, obstacles=[{"name": "bw", "line": [[20, 300], [450, 300]], "crest": 1.5, "estimated": True,
                                "note": "from a sketch"}])
    spec, notes, txt = _spec(tmp_path, req)
    assert spec["physics"]["obstacles"][0]["transmission"] == {"goda": {"hgt": 1.5}}
    assert "OBST DAM GODA 1.5 LINE" in txt and "position estimated" in txt
    assert any("position and shape are ESTIMATED" in n for n in notes)
    assert any("user note: from a sketch" in n and "OUT OF DATE" not in n for n in notes)
    for bad, msg in (({"transmission": 1.2}, "0..1"), ({"transmission": "dangremond", "crest": 2}, "slope"),
                     ({"transmission": 0.9, "reflection": 0.9}, "must not exceed"), ({"colour": 1}, "unknown keys"),
                     ({"transmission": "goda", "crest": 0.0, "reflection": 0.3}, "at or below water level")):
        r = dict(GAP, obstacles=[{"line": [[20, 300], [450, 300]], **bad}])
        with pytest.raises(RQ.RequestError, match=msg):
            RQ.build(r, tmp_path)
    # Submerged Goda crest with water_level > crest fails if reflection > 0, but passes with reflection: 0
    r_sub_bad = dict(GAP, water_level=1.0,
                     obstacles=[{"line": [[20, 300], [450, 300]], "transmission": "goda", "crest": 0.5, "reflection": 0.2}])
    with pytest.raises(RQ.RequestError, match="Kt\\^2 \\+ Kr\\^2 > 1"):
        RQ.build(r_sub_bad, tmp_path)
    r_sub_ok = dict(GAP, water_level=1.0,
                    obstacles=[{"line": [[20, 300], [450, 300]], "transmission": "goda", "crest": 0.5, "reflection": 0.0}])
    RQ.build(r_sub_ok, tmp_path)


def test_obstacles_go_to_the_grids_they_cross(tmp_path):
    req = dict(GAP, diffraction=False, obstacles=[{"name": "far", "line": [[20, 100], [200, 100]]}],
               nests=[{"name": "fine", "domain": {"origin": [400, 400], "length": [400, 300], "resolution": 10},
                       "diffraction": True,
                       "obstacles": [{"name": "inner", "line": [[500, 500], [700, 500]]}]}])
    runs = RQ.build_runs(req, tmp_path)
    main, nest = runs[0].spec["physics"], runs[1].spec["physics"]
    assert len(main["obstacles"]) == 1 and "diffraction" not in main
    assert len(nest["obstacles"]) == 1 and nest["obstacles"][0]["line"][0] == [502.5, 502.5]   # 'far' misses the nest
    assert "diffraction" in nest


def test_nest_in_nest(tmp_path):
    req = dict(GAP, obstacles=[], diffraction=False,
               nests=[{"name": "mid", "domain": {"origin": [200, 200], "length": [600, 400], "resolution": 10},
                       "nests": [{"name": "fine", "domain": {"origin": [300, 300], "length": [200, 200],
                                                             "resolution": 5}}]}])
    runs = RQ.build_runs(req, tmp_path)
    assert [(r.name, r.parent) for r in runs] == [("gap", None), ("mid", "gap"), ("fine", "mid")]
    ng = [o for o in runs[1].spec["outputs"] if "ngrid" in o]
    assert ng and ng[0]["requests"][0]["nestout"]["file"] == runs[2].nest_file
    assert runs[2].spec["boundary"]["nest"]["file"] == "mid_fine.nst"


SETUP_BEACH = {
    "name": "beach", "domain": {"length": [700, 1000], "resolution": [5, 50]},
    "bathymetry": {"slope": {"start": 10, "end": -4}},
    "waves": {"hs": 1.5, "tp": 8, "dir": 270, "spread": 20, "sides": ["W"]},
    "wind": {"speed": 10, "dir": 270}, "setup": True, "map": False,
    "transects": [{"name": "T", "start": [0, 500], "end": [700, 500], "n": 140}],
}


@pytest.mark.parametrize("preset", ["coastal", "swell"])
def test_setup_triad_presets(tmp_path, preset):
    before = copy.deepcopy(RQ.PRESETS)
    req = dict(SETUP_BEACH, physics=preset)
    _, notes, deck = _spec(tmp_path, req)
    assert "TRIAD LTA" in deck.splitlines()
    assert any("TRIAD LTA" in n and "DCTA" in n for n in notes)
    assert RQ.PRESETS == before
    del req["setup"]
    spec, notes, deck = _spec(tmp_path, req)
    assert "TRIAD" in deck.splitlines()
    assert not any("TRIAD LTA" in n for n in notes)
    assert deck == generate(dict(spec, physics=before[preset]))[0]


@pytest.mark.parametrize("triad, expected", [(True, "LTA"), ({"method": "LtA"}, "LTA"),
                                              ({"method": "DcTa"}, "DCTA"), (False, None), (None, None)])
def test_setup_triad_mapping(tmp_path, triad, expected):
    ph = {"setup": True, "breaking": True}
    if triad is not None:
        ph["triad"] = triad
    req = dict(SETUP_BEACH, physics=ph)
    del req["setup"]
    _, notes, deck = _spec(tmp_path, req)
    assert [ln for ln in deck.splitlines() if ln.startswith("TRIAD")] == (
        [f"TRIAD {expected}"] if expected else [])
    assert ph.get("triad") == triad
    if expected:
        assert any(f"TRIAD {expected}" in n for n in notes)
    if expected == "DCTA":
        assert any("NaN" in n and "DCTA" in n for n in notes)


@pytest.mark.parametrize("setup", [False, True])
def test_setup_triad_per_grid(tmp_path, setup):
    nest = {"name": "fine", "setup": not setup,
            "domain": {"origin": [200, 200], "length": [200, 400], "resolution": 5}}
    runs = RQ.build_runs(dict(SETUP_BEACH, setup=setup, nests=[nest]), tmp_path)
    assert len(runs) == 2
    for run, enabled in zip(runs, (setup, not setup)):
        assert ("TRIAD LTA" if enabled else "TRIAD") in generate(run.spec)[0].splitlines()


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_setup_triad_flooded_beach(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    folder = tmp_path / "beach"
    result = run_request(SETUP_BEACH, folder)
    assert result.status == "PASS", result.report_text()
    assert "TRIAD LTA" in (folder / "report.txt").read_text(encoding="utf-8")
    highest = np.nanmax(parse_table(folder / "beach_t.tab")["SETUP"])
    assert np.isfinite(highest) and highest > 0


def test_setup_request(tmp_path):
    req = {"name": "beach", "domain": {"length": [600, 400], "resolution": [10, 50]},
           "bathymetry": {"slope": {"start": 8, "end": -2}}, "waves": {"hs": 1, "tp": 8, "dir": 270},
           "setup": True, "transects": [{"name": "T", "start": [0, 200], "end": [600, 200], "n": 60}]}
    spec, notes, txt = _spec(tmp_path, req)
    assert spec["physics"]["setup"] is True and "\nSETUP\n" in txt
    assert "SETUP" in spec["outputs"][0]["requests"][0]["table"]["quantities"]
    with pytest.raises(RQ.RequestError, match="lon/lat"):
        RQ.build(dict(req, coordinates="spherical", domain={"origin": [106, -7], "length": [0.1, 0.1],
                                                             "resolution": 0.01},
                      transects=[{"name": "T", "start": [106, -6.95], "end": [106.1, -6.95]}]), tmp_path)


# ---------------------------------------------------------------- references
def test_fresnel_reference():
    a = CO.fresnel_amp(np.array([-4.0, 0.0, 4.0]))
    assert a[0] < 0.1 and abs(a[1] - 0.5) < 1e-9 and abs(a[2] - 1) < 0.1
    # deep shadow small, open sea ~1, shadow line between
    kd = CO.fresnel_kd(np.array([0.0, 500, 1000]), np.full(3, 700.0), (500, 300), 90, 10, 8, spread=10, open_side=-1)
    assert kd[0] < 0.2 and 0.5 < kd[1] < 0.75 and abs(kd[2] - 1) < 0.05


def test_bj_setup_reference():
    x = np.linspace(0, 600, 121)
    hs, eta = CO.bj_setup_1d(x, 10 - x / 50, 1.5, 8)
    assert np.nanmax(hs) > 1.5                    # shoaling before breaking
    assert -0.03 < np.nanmin(eta) < 0             # setdown before the break point
    assert 0.1 < np.nanmax(eta) < 0.25            # setup near the shoreline
    assert math.isclose(CO.wavelength(8, 10), 70.9, rel_tol=0.01)


# ---------------------------------------------------------------- SWAN runs
@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_breakwater_gap_run(tmp_path):
    from swanagent.pipeline import run_request
    o = run_request(GAP, tmp_path / "gap")
    assert o.status in ("PASS", "WARN"), o.report_text()
    obs = {c["name"]: c for c in o.checks if c["name"].startswith("obstacle")}
    assert set(obs) == {"obstacle:west", "obstacle:east"}
    assert obs["obstacle:west"]["metrics"]["ratio"] < 0.2
    # transmission 0.2: sheltered side about 0.2 of the exposed side (plus diffraction from the gap)
    assert 0.1 < obs["obstacle:east"]["metrics"]["ratio"] < 0.35


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_setup_run_matches_reference(tmp_path):
    from swanagent.pipeline import run_request
    from swancheck.parsers import parse_table
    req = {"name": "beach", "domain": {"length": [600, 1000], "resolution": [5, 100]},
           "bathymetry": {"slope": {"start": 8, "end": -4}}, "waves": {"hs": 1.2, "tp": 8, "dir": 270, "spread": 10,
                                                                       "sides": ["W"]},
           "physics": {"breaking": True, "switch_off": ["windgrowth", "quadrupl", "wcapping"]},
           "setup": True, "map": False, "transects": [{"name": "T", "start": [0, 500], "end": [600, 500], "n": 120}]}
    o = run_request(req, tmp_path / "beach")
    assert o.status == "PASS", o.report_text()
    t = parse_table(tmp_path / "beach" / "beach_t.tab")
    x, h = t["XP"], 8 - 12 * t["XP"] / 600
    hs_r, su_r = CO.bj_setup_1d(x, h, float(t["HS"][0]), 8, tm01=float(t["TM01"][0]))
    ok = np.isfinite(t["SETUP"]) & np.isfinite(su_r) & (h > 0.5)
    assert abs(np.nanmax(t["SETUP"][ok]) - np.nanmax(su_r[ok])) < 0.2 * np.nanmax(su_r[ok])


BEACH = {"name": "beach", "domain": {"length": [600, 400], "resolution": [10, 50]},
         "bathymetry": {"slope": {"start": 8, "end": -4}},
         "waves": {"hs": 1.2, "tp": 8, "dir": 255, "spread": 20, "sides": ["W"]},
         "physics": {"breaking": True, "switch_off": ["windgrowth", "quadrupl", "wcapping"]},
         "setup": True, "points": [{"name": "P", "x": 300, "y": 200}]}


def test_setup_threads_note():
    import swan_runner as SR
    assert "4 OpenMP threads" in SR.setup_threads_note("BREA\nSETUP\n", "4")
    assert "all cores" in SR.setup_threads_note("SETUP 0.1\n", None)
    assert SR.setup_threads_note("SETUP\n", "1") is None
    assert SR.setup_threads_note("$ SETUP\nBREA\n", "4") is None


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_setup_same_on_one_and_several_threads(tmp_path):
    # scripts/check_setup_openmp.py is the full check; a serial SWAN passes trivially
    from swanagent.pipeline import run_request
    one = run_request(BEACH, tmp_path / "t1", omp_threads=1)
    four = run_request(BEACH, tmp_path / "t4", omp_threads=4)
    assert one.status == four.status != "FAIL", one.report_text() + four.report_text()
    for tab in ("beach_map.tab", "beach_pts.tab"):
        a, b = ((tmp_path / d / tab).read_text() for d in ("t1", "t4"))
        assert "Setup" in a and a == b
    assert not any("OpenMP" in n for n in one.notes)
    assert any("4 OpenMP threads" in n for n in four.notes)


def test_obstacle_note_built_from_inputs_not_copied_text(tmp_path):
    # a note copied from a +3 m variant must not pass for the +2 m run's crest
    req = dict(GAP, obstacles=[{"name": "bw", "line": [[20, 300], [450, 300]], "crest": 2, "reflection": 0.45,
                                "estimated": True,
                                "note": "A-Jack; crest +3.0 m estimated, reflection 0.45 from a 2008 paper"}])
    spec, notes, txt = _spec(tmp_path, req)
    assert "OBST DAM GODA 2. REFL 0.45" in txt
    assert any("crest 2 m above datum" in n for n in notes)
    bad = [n for n in notes if "OUT OF DATE" in n]
    assert len(bad) == 1 and "crest +3 m, the run uses +2 m" in bad[0] and "reflection" not in bad[0].split("[")[1]
    assert RQ._note_clashes("crest +2 m, reflection 0.3", {"crest": 2, "reflection": 0.45}) == [
        "it says reflection 0.3, the run uses 0.45"]


def _mesh_nodes(seed=1):
    """Scattered nodes, about 50 m apart, over 2 x 1.2 km."""
    rng = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(0, 2001, 50.0), np.arange(0, 1201, 50.0))
    return (x + rng.uniform(-12, 12, x.shape)).ravel(), (y + rng.uniform(-12, 12, y.shape)).ravel()


def test_obstacle_sides_on_scattered_nodes():
    x, y = _mesh_nodes()
    hs = np.where(x < 1000, 2.0, 0.5)
    left, right, n = CO.obstacle_sides_scattered(x, y, hs, [[1000, 300], [1000, 900]])
    assert (left, right) == (2.0, 0.5) and n >= 10          # looking north: west is left
    hs[x < 1000] = np.nan                                    # dry on one side
    assert CO.obstacle_sides_scattered(x, y, hs, [[1000, 300], [1000, 900]])[2] == 0


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_obstacle_check_runs_on_a_mesh_and_a_rotated_grid(tmp_path):
    pytest.importorskip("triangle"); pytest.importorskip("shapely"); pytest.importorskip("scipy")
    from swanagent.pipeline import run_request
    base = {"bathymetry": {"depth": 10}, "waves": {"hs": 1.5, "tp": 8, "dir": 270, "spread": 15, "sides": ["W"]},
            "physics": "propagation", "points": [{"name": "P", "x": 1500, "y": 1000}], "map": True,
            "obstacles": [{"name": "bw", "line": [[2000, 600], [2000, 1400]], "transmission": 0.2}]}
    land = tmp_path / "land.geojson"                         # a file, so no coastline is downloaded
    ring = [[-100, 1900], [4100, 1900], [4100, 2100], [-100, 2100], [-100, 1900]]
    land.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [ring]}}]}), encoding="utf-8")
    size = {"max": 150, "coast": 150, "obstacles": 60}
    doms = {"mesh": {"type": "unstructured", "origin": [0, 0], "length": [4000, 2000], 
                     "mesh": {"size": size, "coastline": {"source": "file", "path": str(land)}}},
            "rot": {"origin": [0, 0], "length": [4000, 2000], "resolution": 100, "angle": 5}}
    for name, dom in doms.items():
        o = run_request(dict(base, name=name, domain=dom), tmp_path / name)
        c = next(c for c in o.checks if c["name"] == "obstacle:bw")
        assert c["status"] == "PASS", (name, c)
        assert 0.15 < c["metrics"]["ratio"] < 0.4, (name, c)
