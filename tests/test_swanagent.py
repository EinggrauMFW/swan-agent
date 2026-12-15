"""swanagent tests. SWAN runs are small (seconds); set SWANAGENT_SKIP_SWAN=1 to skip them.

    pytest -q            (SWAN runs need a SWAN executable, see swanagent.paths)
Tests that read the SWAN test cases need SWAN_REPO (the folder with the tarballs).
"""
import os
import shutil
import tarfile
from pathlib import Path

import pytest

from swanagent import request as RQ, providers as PV
from swanagent.paths import SPEC_DIR, swan_exe


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()
REPO = Path(os.environ.get("SWAN_REPO", "/nonexistent"))
needs_repo = pytest.mark.skipif(not REPO.is_dir(), reason="SWAN_REPO (test-case tarballs) not set")


def _grid():
    return PV.Grid(0, 0, 4000, 2000, 80, 40)


def test_pick_sides_follow_wave_direction():
    g, deep = _grid(), PV.ConstantDepth(20)
    assert RQ.pick_sides(270, g, deep)[0] == ["W"]
    assert RQ.pick_sides(0, g, deep)[0] == ["N"]
    assert sorted(RQ.pick_sides(225, g, deep)[0]) == ["S", "W"]



def test_pick_sides_skip_dry_side_raises():
    g = _grid()
    beach = PV.LinearSlope(-2, 20, "x", 0, 4000)
    with pytest.raises(RQ.RequestError):
        RQ.pick_sides(270, g, beach)


def test_build_writes_bottom_and_valid_spec(tmp_path):
    from swangen import generate
    req = {"name": "t1", "domain": {"length": [4000, 2000], "resolution": 100},
           "bathymetry": {"slope": {"start": 20, "end": 0}},
           "waves": {"hs": 1.5, "tp": 8, "dir": 270}, "points": [{"name": "A", "x": 1000, "y": 1000}]}
    spec, notes = RQ.build(req, tmp_path)
    text, warns = generate(spec)
    assert "SET NAUTICAL" in text and "BOUN SIDE W CCW CON PAR 1.5 8. 270. 25." in text
    assert "DSPR DEGREES" in text
    rows = (tmp_path / "t1.bot").read_text().splitlines()
    assert len(rows) == 21 and len(rows[0].split()) == 41
    assert float(rows[0].split()[0]) == 20 and float(rows[0].split()[-1]) == 0
    assert (tmp_path / "PTS.names").read_text().split() == ["A"]


def test_unknown_request_key(tmp_path):
    with pytest.raises(RQ.RequestError):
        RQ.build({"name": "x", "domian": {}}, tmp_path)


def test_gebco_missing_file_raises_request_error(tmp_path):
    req = {"name": "x", "coordinates": "spherical",
           "domain": {"origin": [106.0, -7.5], "length": [0.1, 0.1], "resolution": 0.01},
           "bathymetry": {"gebco": str(tmp_path / "gebco.nc")}, "waves": {"hs": 1, "tp": 8, "dir": 270}}
    with pytest.raises(RQ.RequestError, match="not found"):
        RQ.build(req, tmp_path)


@needs_repo
def test_ring_spec_matches_reference_commands(tmp_path):
    from swangen import generate
    from swangen.compare import compare
    import yaml
    with tarfile.open(REPO / "ring.tar.gz") as tf:
        tf.extractall(tmp_path, filter="data")
    ref = next(tmp_path.rglob("ring.swn")).read_text()
    text, _ = generate(yaml.safe_load((SPEC_DIR / "ring.yaml").read_text()))
    assert compare(text, ref)["semantic"]


@needs_repo
def test_summary_on_reference_output(tmp_path):
    from swanagent.summary import summarize
    with tarfile.open(REPO / "refrac.tar.gz") as tf:
        tf.extractall(tmp_path, filter="data")
    d = next(tmp_path.rglob("a11refr.swn")).parent
    s = {t.file: t for t in summarize(d, "a11refr.swn")}
    assert s["a11ref01.tab"].kind == "curve" and abs(s["a11ref01.tab"].stats["hs_max"] - 2.40) < 0.05
    pts = s["a11ref01.tbl"].rows
    assert len(pts) == 13 and abs(pts[0].hs - 1.0) < 0.01 and pts[0].period > 9


def test_spec_error_is_reported(tmp_path):
    from swanagent.pipeline import run_spec
    out = run_spec({"project": {"name": "bad", "nr": "1"}}, tmp_path / "run")
    assert out.status == "FAIL" and out.stage == "generate" and "grid" in out.error
    assert (tmp_path / "run" / "outcome.json").exists()


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_constant_depth_keeps_hs(tmp_path):
    """Deep, flat, no wind, propagation only: Hs in the middle equals the boundary Hs."""
    from swanagent.pipeline import run_request
    req = {"name": "flat", "domain": {"length": [4000, 4000], "resolution": 100},
           "bathymetry": {"depth": 50}, "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
           "physics": "propagation", "points": [{"name": "C", "x": 2000, "y": 2000}], "map": False}
    out = run_request(req, tmp_path / "flat")
    assert out.status == "PASS", out.report_text()
    row = out.summary[0].rows[0]
    assert abs(row.hs - 1.0) < 0.02 and abs(row.direction - 270) < 1 and 7.5 < row.period < 8.5


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_sloping_beach_breaks(tmp_path):
    from swanagent.pipeline import run_request
    req = {"name": "beach", "domain": {"length": [3000, 1000], "resolution": 50},
           "bathymetry": {"slope": {"start": 15, "end": -1}},
           "waves": {"hs": 2.0, "tp": 10, "dir": 270}, "map": False,
           "points": [{"name": "off", "x": 500, "y": 500}, {"name": "surf", "x": 2700, "y": 500}]}
    out = run_request(req, tmp_path / "beach")
    assert out.status == "PASS", out.report_text()
    off, surf = out.summary[0].rows
    assert surf.hs < off.hs and surf.hs / surf.extra["DEP"] < 0.9      # depth-limited


def test_swangen_nonstationary_features():
    from swangen import generate
    spec = {"project": {"name": "ns", "nr": "1"}, "mode": {"nonstationary": True}, "coordinates": "spherical",
            "grid": {"origin": [105.8, -7.7], "length": [1.1, 0.9], "cells": [22, 18],
                     "spectrum": {"circle": True, "mdc": 36, "flow": 0.04, "fhigh": 1, "msc": 34}},
            "inputs": [{"quantity": "bottom", "grid": {"cells": [1, 1], "spacing": [1.1, 0.9], "origin": [105.8, -7.7]},
                        "read": {"file": "b.bot"}}],
            "boundary": {"conditions": [{"side": "S", "variable": [{"len": 0, "file": "a.tpar"}, {"len": 1.1, "file": "b.tpar"}]}]},
            "numerics": {"prop": "bsbt"},
            "outputs": [{"points": {"name": "P", "xy": [[106, -7.5]]},
                         "requests": [{"table": {"header": True, "file": "p.tab", "quantities": ["TIME", "HS"],
                                                 "output": {"start": "20240308.000000", "step": 1}}}]}],
            "compute": {"nonstationary": True, "start": "20240308.000000", "step": 20, "unit": "MIN", "end": "20240309.000000"}}
    text, _ = generate(spec)
    assert "VAR FILE 0. 'a.tpar' 1 1.1 'b.tpar' 1" in text
    assert "PROP BSBT" in text
    assert "TABLE 'P' HEAD 'p.tab' TIME HS OUTPUT 20240308.000000 1. HR" in text
    assert "COMPUTE NONSTAT 20240308.000000 20. MIN 20240309.000000" in text


def test_spectrum_fhigh_fine_grids_and_msc():
    from swanagent import request as RQ
    notes = []
    sp = RQ._spectrum({"tp": 10}, None, 100.0, notes)
    assert sp["fhigh"] == 1.0 and sp["msc"] == 37 and not notes
    sp = RQ._spectrum({"tp": 10}, None, 6.6, notes)
    assert sp["fhigh"] == 2.0 and sp["msc"] == 44 and any("top frequency 2 Hz" in n for n in notes)
    # an override of fhigh without msc keeps a 10% frequency step
    assert RQ._spectrum({"tp": 10}, {"fhigh": 3.0}, 6.6)["msc"] == 48
    assert RQ._spectrum({"tp": 10}, {"fhigh": 3.0, "msc": 20}, 6.6)["msc"] == 20
    assert RQ._spectrum({"tp": 10}, None, None)["fhigh"] == 1.0     # unstructured: no cell size
