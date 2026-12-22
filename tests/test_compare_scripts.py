"""scripts/compare_obstacles.py and scripts/compare_tide.py on small synthetic run folders."""
import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")
ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2024, 1, 1)


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HEAD = {"TIME": "Time", "XP": "Xp", "YP": "Yp", "DEP": "Depth", "HS": "Hsig", "TM01": "Tm01", "DIR": "Dir",
        "WATLEV": "Watlev"}


def _table(path, cols, rows):
    """A SWAN HEAD table."""
    lines = ["%", "%", "% Run:A1    Table:T    SWAN version:41.51AB", "%",
             "%  " + "  ".join(HEAD[c] for c in cols), "%  " + "  ".join("[ ]" for _ in cols), "%"]
    for r in rows:
        lines.append(" ".join((t.strftime("%Y%m%d.%H%M%S") if isinstance(t, datetime) else f"{t:.5f}") for t in r))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ compare_obstacles
NX, NY = 11, 7                                # 200 m cells


def _obst_run(folder, hs, behind=1.0, map_every=3, times=True):
    """Run folder with Hs ``hs`` (one value per hour); ``behind`` scales it east of x = 1000 m."""
    folder.mkdir(parents=True)
    n = len(hs)
    out = lambda dt: f" OUTPUT 20240101.000000 {dt}. HR" if times else ""
    tcol = "TIME " if times else ""
    (folder / "s.swn").write_text("\n".join([
        "PROJ 's' 'A1'", "SET NAUTICAL", "COORD CARTESIAN",
        "CGRID 0. 0. 0. 2000. 1200. 10 6 CIRCLE 36 0.03 1. 37",
        *(["OBST TRANSM 0.2 LINE 1050. 350. 1050. 850."] if behind != 1.0 else []),
        "POINTS 'PTS' 400. 600. 1600. 600.",
        f"TABLE 'PTS' HEAD 's_pts.tab' {tcol}XP YP DEP HS TM01 DIR" + out(1),
        "FRAME 'MAP' 0. 0. 0. 2000. 1200. 10 6",
        f"TABLE 'MAP' HEAD 's_map.tab' {tcol}XP YP DEP HS TM01 DIR" + out(map_every),
        "COMPUTE", "STOP"]) + "\n", encoding="utf-8")
    (folder / "PTS.names").write_text("OUT\nIN\n", encoding="utf-8")
    cols = (["TIME"] if times else []) + ["XP", "YP", "DEP", "HS", "TM01", "DIR"]

    def row(k, x, y):
        return ([T0 + timedelta(hours=k)] if times else []) + [x, y, 10.0, hs[k] * (behind if x > 1000 else 1), 6.0,
                                                               270.0]
    _table(folder / "s_pts.tab", cols, [row(k, x, 600.0) for k in range(n) for x in (400.0, 1600.0)])
    _table(folder / "s_map.tab", cols, [row(k, i * 200.0, j * 200.0) for k in range(0, n, map_every)
                                        for j in range(NY) for i in range(NX)])
    return folder


def _run_obst(tmp_path, monkeypatch, r0, r1):
    """Run the script; return the summary, the table and the figure's Hs maps and texts."""
    mod = _script("compare_obstacles")
    seen = {}
    save = mod.style.save

    def spy(fig, *a, **k):
        seen["maps"] = [float(np.nanmax(ax.collections[0].get_array())) for ax in fig.axes[:3]]
        seen["title"] = fig.get_suptitle()
        return save(fig, *a, **k)
    monkeypatch.setattr(mod.style, "save", spy)
    out = tmp_path / "cmp"
    assert mod.main([str(r0), str(r1), "-o", str(out)]) == 0
    return (json.loads((out / "obstacles_summary.json").read_text(encoding="utf-8")),
            (out / "obstacles_points.md").read_text(encoding="utf-8"), seen)


STORM = [0.5, 0.8, 1.2, 1.8, 2.2, 2.25, 2.1, 1.5, 1.0, 0.7]          # peak at 05:00, maps at 0, 3, 6, 9 h


def test_obstacle_maps_show_the_storm_peak_and_say_when(tmp_path, monkeypatch):
    r0 = _obst_run(tmp_path / "a", STORM)
    r1 = _obst_run(tmp_path / "b", STORM, behind=0.2)
    summ, md, fig = _run_obst(tmp_path, monkeypatch, r0, r1)
    assert summ["points"]["OUT"]["hs_without"] == 2.25
    assert fig["maps"][:2] == pytest.approx([2.1, 2.1])              # 06:00, the map nearest the peak
    assert summ["time"] == "2024-01-01T05:00:00" and summ["map_time"] == "2024-01-01T06:00:00"
    assert "2024-01-01 05:00" in md
    assert "2024-01-01 06:00" in fig["title"] and "2024-01-01 05:00" in fig["title"]


def test_obstacle_table_uses_one_time_for_both_runs(tmp_path, monkeypatch):
    late = [0.5, 0.8, 1.2, 1.8, 2.0, 2.1, 2.24, 1.5, 1.0, 0.7]       # the run with obstacles peaks an hour later
    r0 = _obst_run(tmp_path / "a", STORM)
    r1 = _obst_run(tmp_path / "b", late, behind=0.2)
    summ, _, _ = _run_obst(tmp_path, monkeypatch, r0, r1)
    assert summ["points"]["OUT"]["hs_with"] == 2.1                   # 05:00 in both, not 2.24 at 06:00


def test_obstacle_runs_with_different_times_are_refused(tmp_path):
    r0 = _obst_run(tmp_path / "a", STORM)
    r1 = _obst_run(tmp_path / "b", STORM[:5], behind=0.2)
    with pytest.raises(SystemExit, match="output times"):
        _script("compare_obstacles").main([str(r0), str(r1), "-o", str(tmp_path / "cmp")])


def test_stationary_obstacle_comparison_has_no_time(tmp_path, monkeypatch):
    r0 = _obst_run(tmp_path / "a", [2.0], times=False)
    r1 = _obst_run(tmp_path / "b", [2.0], behind=0.5, times=False)
    summ, md, fig = _run_obst(tmp_path, monkeypatch, r0, r1)
    assert summ["points"]["IN"]["change"] == -0.5 and "time" not in summ and "UTC" not in md
    assert fig["maps"][:2] == pytest.approx([2.0, 2.0]) and fig["title"] == ""


# ------------------------------------------------------------------ compare_tide
def _tide_run(folder, hours, tide, hs=1.0):
    folder.mkdir(parents=True)
    (folder / "PTS.names").write_text("P1\nP2\n", encoding="utf-8")
    rows = []
    for k in range(hours + 1):
        wl = float(np.sin(2 * np.pi * k / 12.4)) if tide else 0.0
        for i, d in enumerate((5.0, 10.0)):
            rows.append([T0 + timedelta(hours=k), 100.0 * i, 0.0, d + wl, hs * (1 + 0.1 * wl), 6.0, 270.0, wl])
    _table(folder / "s_pts.tab", ["TIME", "XP", "YP", "DEP", "HS", "TM01", "DIR", "WATLEV"], rows)
    return folder


def _run_tide(tmp_path, hours, hs=1.0):
    out = tmp_path / "cmp"
    a, b = _tide_run(tmp_path / "a", hours, False, hs), _tide_run(tmp_path / "b", hours, True, hs)
    assert _script("compare_tide").main([str(a), str(b), "-o", str(out)]) == 0
    return json.loads((out / "tide_summary.json").read_text(encoding="utf-8")), \
        (out / "tide_points.md").read_text(encoding="utf-8"), out


@pytest.mark.parametrize("hours", [12, 24, 26])
def test_tide_comparison_of_a_short_run_uses_all_hours(tmp_path, hours):
    summ, md, out = _run_tide(tmp_path, hours)
    s = summ["points"]["P1"]
    assert s["tide_max"] > 0.95 and s["dhs_high_water_pct"] > 8 and s["dhs_low_water_pct"] < -8
    assert summ["skipped_hours"] == 0 and "dry" not in md
    assert "spin-up" in md and "after the first day" not in md       # says the first day is in
    assert (out / "tide_timeseries.png").is_file()


def test_tide_comparison_of_a_long_run_skips_the_first_day(tmp_path):
    summ, md, _ = _run_tide(tmp_path, 48)
    assert summ["skipped_hours"] == 24 and "after the first day" in md


def test_tide_comparison_with_only_dry_points_does_not_crash(tmp_path):
    summ, md, out = _run_tide(tmp_path, 48, hs=0.0)
    assert summ["points"] == {} and md.count("| dry |") == 2
    assert not (out / "tide_timeseries.png").exists()
