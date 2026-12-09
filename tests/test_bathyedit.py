"""Harbour-scale bathymetry edits: coastline -> land polygon, resampling, depth patches."""
import json

import numpy as np
import pytest

from swanagent import bathyedit as BE
from swanagent import request as RQ


def test_land_polygon_keeps_land_on_the_left():
    # a straight coast running north at x = 0.6; OSM keeps land on the left -> land is west
    way = [(0.6, -1.0), (0.6, 0.5), (0.6, 2.0)]
    polys = BE.land_polygons([way], (0, 0, 1, 1))
    assert len(polys) == 1
    lon, lat = np.meshgrid([0.3, 0.9], [0.5])
    m = BE.inside(lon, lat, [np.asarray(polys[0])])
    assert m.tolist() == [[True, False]]
    # the same coast walked south puts the land east
    polys = BE.land_polygons([way[::-1]], (0, 0, 1, 1))
    m = BE.inside(lon, lat, [np.asarray(polys[0])])
    assert m.tolist() == [[False, True]]


def test_land_polygon_joins_ways_and_keeps_islands():
    a = [(0.5, -1.0), (0.5, 0.5)]
    b = [(0.5, 0.5), (0.5, 2.0)]
    island = [(0.1, 0.1), (0.2, 0.1), (0.2, 0.2), (0.1, 0.1)]
    polys = BE.land_polygons([b, island, a], (0, 0, 1, 1))
    assert len(polys) == 2


def test_resample_is_bilinear():
    lon = np.array([0.0, 1.0, 2.0])
    lat = np.array([0.0, 1.0])
    z = np.array([[0.0, 10.0, 20.0], [0.0, 10.0, 20.0]])
    lo, la, zz = BE.resample(lon, lat, z, (0.25, 0.0, 1.75, 1.0), 0.5)
    assert np.allclose(zz[0], 10 * lo)
    with pytest.raises(ValueError):
        BE.resample(lon, lat, z, (-0.5, 0.0, 1.0, 1.0), 0.5)


def test_edits_land_ramp_set_min_fill():
    lon = np.linspace(0, 0.01, 51)          # ~22 m cells
    lat = np.linspace(0, 0.01, 51)
    elev = np.full((51, 51), -10.0)
    elev[:, 40:] = 2.0                        # the source has land from x index 40
    elev[25, 10] = 5.0                        # and a spike
    land = [[0.009, -1], [1, -1], [1, 1], [0.009, 1]]       # but the true coast is further east
    basin = [[0.002, 0.002], [0.004, 0.002], [0.004, 0.004], [0.002, 0.004]]
    chan = [[0.005, 0.0], [0.006, 0.0], [0.006, 0.01], [0.005, 0.01]]
    spike = [[0.0015, 0.0045], [0.0025, 0.0045], [0.0025, 0.0055], [0.0015, 0.0055]]
    out, notes = BE.apply(lon, lat, elev, [
        {"name": "spike", "polygon": spike, "mode": "fill"},
        {"name": "land", "land": land, "min_depth": 0.5, "slope": 0.02},
        {"name": "basin", "polygon": basin, "depth": 3.0},
        {"name": "chan", "polygon": chan, "depth": 12.0, "mode": "min"},
    ])
    assert len(notes) == 4
    assert out[25, 10] == pytest.approx(-10.0)                 # spike gone
    assert (out[:, 46:] >= 3.0).all()                           # land per the polygon
    assert out[25, 44] == pytest.approx(-(0.5 + 0.02 * 22.1), abs=0.05)   # wet again: 0.5 m + 1:50
    assert out[25, 40] < out[25, 44]                            # deeper further from land
    assert out[15, 15] == pytest.approx(-3.0)                   # basin
    assert out[5, 27] == pytest.approx(-12.0)                   # channel deepened
    with pytest.raises(ValueError):
        BE.apply(lon, lat, elev, [{"polygon": basin, "depth": 1, "mode": "dig"}])


def test_request_resample_and_edits(tmp_path):
    lon = np.arange(0, 0.0201, 0.001)
    lat = np.arange(0, 0.0201, 0.001)
    asc = tmp_path / "e.asc"
    z = np.full((len(lat), len(lon)), -8.0)
    with open(asc, "w") as f:
        f.write(f"ncols {len(lon)}\nnrows {len(lat)}\nxllcorner -0.0005\nyllcorner -0.0005\n"
                f"cellsize 0.001\nnodata_value -9999\n")
        np.savetxt(f, z, fmt="%.1f")
    land = tmp_path / "land.geojson"
    land.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {
        "type": "Polygon", "coordinates": [[[0.015, -1], [1, -1], [1, 1], [0.015, 1], [0.015, -1]]]}}]}))
    req = {"name": "ed", "coordinates": "spherical",
           "domain": {"origin": [0.002, 0.002], "length": [0.016, 0.016], "resolution": 0.0004},
           "bathymetry": {"esri": {"path": "e.asc"}, "resample": 0.0002,
                          "edits": [{"land": "land.geojson"}, {"name": "b", "polygon": [[0.005, 0.005], [0.008, 0.005], [0.008, 0.008]], "depth": 2}]},
           "waves": {"hs": 1, "tp": 8, "dir": 270, "sides": ["W"]}, "points": [{"name": "P", "lon": 0.01, "lat": 0.01}],
           "map": False}
    req = RQ.resolve_paths(req, tmp_path)
    runs = RQ.build_runs(req, tmp_path / "out")
    notes = "\n".join(runs[0].notes)
    assert "interpolated to 0.0002 deg" in notes and "bathymetry b: depth set to 2 m" in notes
    inp = runs[0].spec["inputs"][0]
    assert inp["grid"]["spacing"] == [0.0002, 0.0002]
    with pytest.raises(RQ.RequestError):
        RQ.build_runs(dict(req, bathymetry={"esri": {"path": str(asc)}, "resample": 0.01}), tmp_path / "o2")
