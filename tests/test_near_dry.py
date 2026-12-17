"""swancheck wet/dry-edge spikes (near_dry, surf_dissipation) and output-point states
(points: wet fraction, QB, surf-zone pumping); sweep point states; SWAN run standards_meta."""
from pathlib import Path

import numpy as np

from swancheck import checks as C
from swancheck import parsers as P
from swanagent import sweep
from swanagent.standards import swan_run_meta

SWN = """PROJ 'T' 'A1'
CGRID 0 0 0 100 100 10 10 CIRCLE 36 0.05 1.0 30
INPGRID BOTTOM 0 0 0 10 10 10 10
READINP BOTTOM 1 'b.bot' 1 0 FREE
FRAME 'MAP' 0 0 0 100 100 10 10
TABLE 'MAP' HEAD 'map.tab' XP YP DEP HS QB DISSURF
POINTS 'PTS' 20 50 80 50 95 50
TABLE 'PTS' HEAD 'pts.tab' TIME XP YP DEP HS QB
COMPUTE STAT
STOP
"""


def _table(path: Path, name: str, labels: list[str], rows) -> None:
    head = ["%", "%", f"% Run:A1    Table:{name:<16}SWAN version:41.51AB", "%",
            "%  " + "  ".join(labels), "%  " + "  ".join("[ ]" for _ in labels), "%"]
    path.write_text("\n".join(head + ["  ".join(f"{v:.6f}" if v > 1e7 else f"{v:g}" for v in r) for r in rows]) + "\n")


def _map_rows(spike: bool, dissurf_spike: bool = False):
    """11 x 11 sloping beach: depth 10 m at x=0 to dry at x=100; Hs/d about 0.8 in the surf zone."""
    rows = []
    for j in range(11):
        for i in range(11):
            x, y = 10.0 * i, 10.0 * j
            d = 10.0 - 0.105 * x
            if d <= 0:
                rows.append([x, y, -99, -9, -1, -9])
                continue
            hs = min(2.0, 0.8 * d)
            qb = 0.3 if hs < 2.0 else 0.0
            ds = 0.01 * (1 + 0.01 * i * j) if qb else 0.0
            if spike and (i, j) == (9, 5):          # 5.5 cm deep edge cell with a 0.4 m wave
                d, hs = 0.055, 0.40
            if dissurf_spike and (i, j) == (9, 3):
                ds = 2.0
            rows.append([x, y, round(d, 3), hs, qb, ds])
    return rows


def _setup(tmp_path, spike=False, dissurf_spike=False, pts=None):
    (tmp_path / "t.swn").write_text(SWN)
    _table(tmp_path / "map.tab", "MAP", ["Xp", "Yp", "Depth", "Hsig", "Qb", "Ssurf"], _map_rows(spike, dissurf_spike))
    pts = pts if pts is not None else [[20240101.0, 20, 50, 8.0, 1.6, 0.0], [20240101.0, 80, 50, 1.6, 1.2, 0.3],
                                       [20240101.0, 95, 50, 0.1, 0.08, 0.9]]
    _table(tmp_path / "pts.tab", "PTS", ["Time", "Xp", "Yp", "Depth", "Hsig", "Qb"], pts)
    (tmp_path / "PTS.names").write_text("OFF\nSURF\nEDGE\n")
    swn = P.parse_swn(tmp_path / "t.swn")
    tables = {t.fname: C._load_table(tmp_path / t.fname, swn) for t in swn.tables}
    return swn, tables


def _checks(rep, prefix):
    return [c for c in rep.checks if c.name.startswith(prefix)]


def test_qb_exception_and_ssurf_header(tmp_path):
    swn, tables = _setup(tmp_path)
    tab = tables["map.tab"]
    assert tab.has("QB") and tab.has("DISSURF")
    dry = np.isnan(tab["DEP"])
    assert dry.any() and np.isnan(tab["QB"][dry]).all()       # SWAN writes QB -1 on dry cells


def test_near_dry_pass_reports_highest_hs_over_depth(tmp_path):
    swn, tables = _setup(tmp_path)
    rep = C.RunReport("t", "t", str(tmp_path))
    C._check_near_dry(rep, swn, tables, C.Options())
    (nd,) = _checks(rep, "near_dry")
    assert nd.status == C.PASS and 0.7 < nd.metrics["hsd_max"] < 1.0
    (sd,) = _checks(rep, "surf_dissipation")
    assert sd.status == C.PASS


def test_near_dry_warns_on_edge_spike_with_location(tmp_path):
    swn, tables = _setup(tmp_path, spike=True)
    rep = C.RunReport("t", "t", str(tmp_path))
    C._check_near_dry(rep, swn, tables, C.Options())
    (nd,) = _checks(rep, "near_dry")
    assert nd.status == C.WARN
    m = nd.metrics
    assert m["cells_above"] == 1 and m["edge_cells_above"] == 1
    assert (m["x"], m["y"]) == (90.0, 50.0) and abs(m["depth"] - 0.055) < 1e-9
    assert abs(m["hsd_max"] - 0.40 / 0.055) < 1e-6
    assert "x=90, y=50" in nd.detail


def test_dissurf_spike_warns(tmp_path):
    swn, tables = _setup(tmp_path, dissurf_spike=True)
    rep = C.RunReport("t", "t", str(tmp_path))
    C._check_near_dry(rep, swn, tables, C.Options())
    (sd,) = _checks(rep, "surf_dissipation")
    assert sd.status == C.WARN and sd.metrics["spike_cells"] == 1
    assert (sd.metrics["x"], sd.metrics["y"]) == (90.0, 30.0)


def test_points_single_state_dry_point_and_surf_zone(tmp_path):
    pts = [[20240101.0, 20, 50, 8.0, 1.6, 0.0], [20240101.0, 80, 50, 1.6, 1.2, 0.3],
           [20240101.0, 95, 50, -99, -9, -1]]
    swn, tables = _setup(tmp_path, pts=pts)
    rep = C.RunReport("t", "t", str(tmp_path))
    C._check_point_states(rep, tmp_path, swn, tables, C.Options())
    (pc,) = _checks(rep, "points")
    assert pc.status == C.WARN and "EDGE" in pc.detail and "SURF QB max 0.30" in pc.detail
    rows = {r["point"]: r for r in pc.metrics["points"]}
    assert rows["EDGE"]["wet_fraction"] == 0 and rows["OFF"]["flags"] == []


def test_points_over_tide_dries_and_pumps(tmp_path):
    pts = []
    levels = [-1.0, -0.5, 0.0, 0.5, 1.0]
    for k, wl in enumerate(levels):
        t = 20240101.0 + k * 0.01
        pts.append([t, 20, 50, 8.0 + wl, 1.6, 0.0])                       # offshore: steady
        d = 1.2 + wl
        pts.append([t, 80, 50, d, round(0.8 * d, 3), 0.4])               # surf zone: Hs ~ 0.8 d
        e = 0.3 + wl
        pts.append([t, 95, 50, e, 0.8 * e, 0.9] if e > 0 else [t, 95, 50, -99, -9, -1])
    swn, tables = _setup(tmp_path, pts=pts)
    rep = C.RunReport("t", "t", str(tmp_path))
    C._check_point_states(rep, tmp_path, swn, tables, C.Options())
    (pc,) = _checks(rep, "points")
    rows = {r["point"]: r for r in pc.metrics["points"]}
    assert pc.status == C.WARN and pc.metrics["states"] == 5
    assert rows["OFF"]["flags"] == [] and rows["OFF"]["wet_fraction"] == 1
    assert rows["SURF"]["flags"] == ["surf_zone", "pumping"] and rows["SURF"]["hs_depth_corr"] > 0.99
    assert "dries" in rows["EDGE"]["flags"] and rows["EDGE"]["wet_states"] == 3
    assert "EDGE wet 3/5" in pc.detail


def test_sweep_point_states():
    recs = []
    for v, (hs, d, qb) in zip(("a", "b", "c", "d"), [(None, None, None), (0.2, 0.25, 1.0), (0.6, 0.75, 0.6), (1.0, 1.25, 0.3)]):
        recs.append({"variant": v, "grid": "g", "point": "P", "hs": hs, "depth": d, "qb": qb})
        recs.append({"variant": v, "grid": "g", "point": "OFF", "hs": 1.5, "depth": 6.0, "qb": 0.0})
    st = {s["point"]: s for s in sweep.point_states(recs, ["a", "b", "c", "d"])}
    assert st["P"]["wet"] == 3 and st["P"]["flags"] == ["dries", "surf_zone", "pumping"]
    assert st["OFF"]["flags"] == [] and st["OFF"]["wet"] == 4


def test_swan_run_meta_defaults_and_datum():
    spec = {"physics": {"gen": {"generation": 3}, "breaking": True, "friction": True}, "inputs": []}
    m = swan_run_meta(spec, {})
    assert len(m["defaulted_inputs"]) == 3 and m["datum"] == "unspecified"
    assert any("rocky" in c for c in m["caveats"])
    spec = {"physics": {"breaking": {"alpha": 1.0, "gamma": 0.6},
                        "friction": {"type": "madsen", "kn": 0.1}}, "inputs": []}
    m = swan_run_meta(spec, {"datum": "MSL (BIG tide model)"})
    assert m["defaulted_inputs"] == [] and m["caveats"] == [] and m["datum"] == "MSL (BIG tide model)"
