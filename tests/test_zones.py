"""Basin / zone Hs statistics: request zones -> zones.json -> summary."""
import json

import numpy as np
import pytest

from swanagent import request as RQ
from swanagent import summary as S

BEACH = {"name": "z", "domain": {"origin": [0, 0], "length": [1000, 1000], "resolution": 100},
         "bathymetry": {"depth": 10}, "waves": {"hs": 1, "tp": 8, "dir": 270}, "map": False,
         "points": [{"name": "P", "x": 500, "y": 500}]}


def test_request_zones_written_and_map_switched_on(tmp_path):
    req = dict(BEACH, zones=[{"name": "basin", "polygon": [[100, 100], [400, 100], [400, 400], [100, 400]]}])
    spec, notes = RQ.build(req, tmp_path)
    z = json.loads((tmp_path / "zones.json").read_text())
    assert z[0]["name"] == "basin" and len(z[0]["polygons"][0]) == 4
    assert any("map output switched on" in n for n in notes)
    assert any(o.get("frame", {}).get("name") == "MAP" for o in spec["outputs"])
    for bad, msg in (([{"name": "a"}], "needs a polygon"),
                     ([{"name": "a", "polygon": [[0, 0], [1, 0], [1, 1]], "colour": 1}], "unknown keys"),
                     ([{"name": "a", "polygon": [[5000, 5000], [6000, 5000], [6000, 6000]]}], "outside"),
                     ([{"name": "a", "polygon": [[0, 0], [1, 0], [1, 1]]}] * 2, "used twice"),
                     ({"name": "a"}, "list")):
        with pytest.raises(RQ.RequestError, match=msg):
            RQ.build(dict(BEACH, zones=bad), tmp_path / "x")


def test_zone_stats_static_and_time_varying():
    x, y = np.meshgrid(np.arange(5.0), np.arange(5.0))
    x, y = x.ravel(), y.ravel()
    hs = x * 0.1                                   # Hs grows eastwards
    hs[(x == 1) & (y == 1)] = np.nan               # one dry cell inside
    zones = [{"name": "west", "polygons": [[[0.5, 0.5], [2.5, 0.5], [2.5, 2.5], [0.5, 2.5]]]},
             {"name": "tiny", "polygons": [[[3.2, 3.2], [3.4, 3.2], [3.4, 3.4]]]}]
    w, t = S.zone_stats(zones, x, y, hs)
    assert w["n_cells"] == 4 and w["n_wet"] == 3
    assert w["hs_max"] == pytest.approx(0.2) and w["hs_mean"] == pytest.approx((0.2 + 0.1 + 0.2) / 3)
    assert (w["at_max_xp"], w["at_max_yp"]) == (2.0, 1.0)
    assert t["n_cells"] == 0 and "smaller than a cell" in t["note"]
    # two time levels: the second is twice as high
    X, Y, H = np.r_[x, x], np.r_[y, y], np.r_[hs, 2 * hs]
    lev = np.r_[np.zeros(25, int), np.ones(25, int)]
    w2 = S.zone_stats(zones[:1], X, Y, H, lev, [20240101.0, 20240101.06])[0]
    assert w2["hs_max"] == pytest.approx(0.4) and w2["run_hs_max"] == pytest.approx(0.4)
    assert w2["run_hs_mean_max_time"] == "2024-01-01 06:00"


def test_summary_text_has_zones(tmp_path):
    swn = tmp_path / "z.swn"
    swn.write_text("PROJ 'z' 'A1'\nFRAME 'MAP' 0. 0. 0. 4. 4. 4 4\n"
                   "TABLE 'MAP' HEAD 'z_map.tab' XP YP HS\nCOMPUTE\nSTOP\n")
    x, y = np.meshgrid(np.arange(5.0), np.arange(5.0))
    rows = "\n".join(f"{a:.1f} {b:.1f} {0.1 * a:.3f}" for a, b in zip(x.ravel(), y.ravel()))
    (tmp_path / "z_map.tab").write_text("%\n%\n% Run:A1 Table:MAP SWAN version:41.51\n%\n"
                                        "%  Xp Yp Hsig\n%  [m] [m] [m]\n%\n" + rows + "\n")
    (tmp_path / "zones.json").write_text(json.dumps(
        [{"name": "east", "polygons": [[[2.5, -1], [5, -1], [5, 5], [2.5, 5]]]}]))
    sm = S.summarize(tmp_path, "z.swn")
    assert sm[0].zones[0]["hs_max"] == pytest.approx(0.4)
    assert "zone east: Hs mean/p90/max 0.35/0.40/0.40 m over 10 wet cells" in S.to_text(sm)
    assert S.to_dict(sm)[0]["zones"][0]["name"] == "east"
