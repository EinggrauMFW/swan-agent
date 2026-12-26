"""Weather windows and downtime (swanagent.operations): exact answers on synthetic series."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from swanagent import operations as OP

ROOT = Path(__file__).resolve().parents[1]


def _hours(n, start="2001-01-01T00"):
    return np.datetime64(start, "h") + np.arange(n) * OP.HOUR


def _op(**kw):
    d = {"name": "t", "limits": {"hs_max": 1.5}, "duration_h": 6, "contingency_h": 6, "source": "test"}
    d.update(kw)
    return OP.parse_operation(d)


def test_square_wave_windows_operability_and_waiting():
    # 12 h calm (Hs 1), 12 h rough (Hs 2), for 10 days
    n = 240
    t = _hours(n)
    hs = np.where((np.arange(n) // 12) % 2 == 0, 1.0, 2.0)
    w, valid, _ = OP.workable({"hs": hs}, {"hs_max": 1.5})
    assert w.mean() == pytest.approx(0.5)
    rr = OP.runs(t, w, valid)
    assert {r[1] for r in rr} == {12} and len(rr) == 20
    assert not OP.feasible(t, w, valid, 13).any()
    f12 = OP.feasible(t, w, valid, 12)
    assert f12.sum() == 10 and f12.mean() == pytest.approx(1 / 24)      # 1 start per calm block
    f6 = OP.feasible(t, w, valid, 6)
    assert f6.mean() == pytest.approx(7 / 24)
    wt = OP.waiting_time(t, f6, valid)
    # hours 0..6 feasible (wait 0), hour 7 waits 17 h for hour 24, hour 23 waits 1 h
    assert wt[0] == 0 and wt[6] == 0 and wt[7] == 17 and wt[23] == 1
    assert np.isnan(wt[-1])                                              # no later start known


def test_gap_splits_a_window():
    t = np.concatenate([_hours(10), _hours(10, "2001-01-01T12")])       # 2 h missing
    hs = np.ones(20)
    w, valid, _ = OP.workable({"hs": hs}, {"hs_max": 1.5})
    assert [r[1] for r in OP.runs(t, w, valid)] == [10, 10]
    assert not OP.feasible(t, w, valid, 11).any()
    nan = hs.copy(); nan[5] = np.nan
    w, valid, _ = OP.workable({"hs": nan}, {"hs_max": 1.5})
    assert [r[1] for r in OP.runs(_hours(20), w, valid)] == [5, 14]


def test_limits_combine_and_sector_exempts_waves_only():
    hs = np.array([1.0, 2.0, 2.0, 1.0])
    tp = np.array([10.0, 10.0, 18.0, 18.0])
    d = np.array([200.0, 90.0, 200.0, 200.0])
    u = np.array([0.0, 0.0, 0.0, 15.0]); v = np.zeros(4)
    lim = {"hs_max": 1.5, "tp_max": 16.0, "wind_max": 12.0}
    w, _, _ = OP.workable({"hs": hs, "tp": tp, "u10": u, "v10": v}, lim)
    assert w.tolist() == [True, False, False, False]
    lim["dir_from"] = [150.0, 250.0]                                    # waves from 90 deg are sheltered
    w, _, _ = OP.workable({"hs": hs, "tp": tp, "dir": d, "u10": u, "v10": v}, lim)
    assert w.tolist() == [True, True, False, False]                     # wind still applies at hour 3
    w, _, _ = OP.workable({"hs": hs, "dir": np.array([350.0, 20.0, 100, 10])}, {"hs_max": 1.5, "dir_from": [340, 30]})
    assert w.tolist() == [True, False, True, True]                      # sector across north


def test_period_from_te_when_no_tp():
    te = np.array([9.0, 9.0])
    w, _, notes = OP.workable({"hs": np.ones(2), "te": te}, {"tp_max": 9.5})
    assert w.tolist() == [False, False]                                 # Tp = 9 / 0.9 = 10 s
    assert notes and "derived" in notes[0]


def test_alpha_scales_only_planned_feasibility():
    n = 48
    t = _hours(n)
    hs = np.full(n, 1.4)
    res = OP.analyse(t, {"hs": hs}, _op(alpha=0.8))
    jan = res["monthly"][0]
    assert jan["workable"] == pytest.approx(1.0)                        # hs_max 1.5 for workable hours
    assert jan["operability"] == pytest.approx(0.0)                     # 0.8 x 1.5 = 1.2 < 1.4
    assert any("alpha" in s for s in res["notes"])


def test_tr_defaults_to_twice_duration():
    op = _op(contingency_h=None)
    assert op.tr_h == 12 and op.tr_defaulted
    res = OP.analyse(_hours(48), {"hs": np.ones(48)}, op)
    assert res["operation"]["tr_h"] == 12
    assert any("2 x duration" in s for s in res["notes"])


def test_coarse_record_refused_unless_allowed():
    t = np.datetime64("2001-01-01T00", "h") + np.arange(16) * 3 * OP.HOUR
    hs = np.ones(16)
    with pytest.raises(ValueError, match="hourly"):
        OP.analyse(t, {"hs": hs}, _op())
    res = OP.analyse(t, {"hs": hs}, _op(), allow_coarse=True)
    assert res["record"]["sampling_h"] == 3 and res["record"]["hours"] == 48
    assert any("3-hourly" in s for s in res["notes"])


@pytest.mark.parametrize("bad, msg", [
    ({"limits": {}}, "no limits"),
    ({"source": ""}, "source"),
    ({"limits": {"hs": 1}}, "unknown limit"),
    ({"limits": {"dir_from": [0, 90]}}, "wave limit"),
    ({"duration_h": 0}, "duration_h"),
    ({"alpha": 1.5}, "alpha"),
])
def test_operation_file_checks(bad, msg):
    with pytest.raises(ValueError, match=msg):
        _op(**bad)


def test_runs_assigned_to_start_month_once():
    # one 48 h workable window from 31 Jan 00 UTC, surrounded by rough hours
    t = _hours(24 * 60)
    hs = np.full(len(t), 3.0)
    i0 = 30 * 24
    hs[i0:i0 + 48] = 1.0
    res = OP.analyse(t, {"hs": hs}, _op(duration_h=24, contingency_h=24))
    jan, feb = res["monthly"][0], res["monthly"][1]
    assert jan["windows_per_month"]["48"]["mean"] == 1
    assert feb["windows_per_month"]["48"]["mean"] == 0
    assert jan["operability"] == pytest.approx(1 / (31 * 24))           # only 31 Jan 00 UTC fits TR 48 h


def test_monthly_spread_across_years():
    t = np.arange(np.datetime64("2001-01-01T00", "h"), np.datetime64("2003-01-01T00", "h"))
    yr = OP._years(t)
    hs = np.where(yr == 2001, 1.0, 3.0)                                 # 2001 calm, 2002 rough
    res = OP.analyse(t, {"hs": hs}, _op())
    jan = res["monthly"][0]
    assert jan["workable"] == pytest.approx(0.5)
    assert jan["workable_years"]["p10"] == pytest.approx(0.1) and jan["workable_years"]["p90"] == pytest.approx(0.9)
    assert res["annual"]["longest_stoppage_h"]["max"] == 8760


def test_markdown_and_outputs(tmp_path):
    n = 24 * 31
    t = _hours(n)
    hs = np.where((np.arange(n) // 12) % 2 == 0, 1.0, 2.0)
    res = OP.analyse(t, {"hs": hs}, _op(), label="P1")
    files = OP.write_outputs(res, tmp_path, meta={"workflow": "operations"}, plots=False)
    doc = json.loads(files[0].read_text())
    assert doc["standards_meta"]["workflow"] == "operations"
    md = files[1].read_text()
    assert "Source of the limits: **test**" in md and "| Jan |" in md


def test_load_operations(tmp_path):
    f = tmp_path / "ops.yaml"
    f.write_text("site: x\noperations:\n  - {name: a, limits: {hs_max: 1}, duration_h: 4, source: GUESSED}\n"
                 "months: [Dec, Jan]\n")
    d = OP.load_operations(f)
    assert d["months"] == [12, 1] and d["operations"][0].tr_h == 8


def test_script_offshore_on_synthetic_record(tmp_path):
    rec = tmp_path / "rec"; rec.mkdir()
    t = np.arange(np.datetime64("2001-01-01T00", "h"), np.datetime64("2003-01-01T00", "h"))
    lat = np.array([-7.0, -7.25]); lon = np.array([106.0, 106.25])
    rng = np.random.default_rng(1)
    for y in (2001, 2002):
        sel = OP._years(t) == y
        n = int(sel.sum())
        hs = (1.5 + 0.8 * np.sin(np.arange(n) / 200.0) + 0.1 * rng.standard_normal(n)).astype("f4")
        np.savez(rec / f"era5_{y}.npz", time=t[sel], lat=lat, lon=lon,
                 hs=np.repeat(hs[:, None, None], 4, axis=1).reshape(n, 2, 2))
    ops = tmp_path / "ops.yaml"
    ops.write_text("site: synthetic\noperations:\n  - {name: boat, limits: {hs_max: 1.8}, duration_h: 6, "
                   "contingency_h: 6, source: GUESSED test}\n")
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "operations.py"), "offshore", str(rec),
                        "--lon", "106.25", "--lat", "-7.25", "--ops", str(ops), "-o", str(out), "--no-plot"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    doc = json.loads((out / "boat" / "OFFSHORE" / "operations.json").read_text())
    assert 0 < doc["annual"]["workable"] < 1
    assert doc["standards_meta"]["guessed_inputs"] == ["boat limits"]
    assert (out / "operations_summary.md").is_file()


def test_hours_without_waves_are_workable_under_a_period_limit():
    series = {"hs": np.array([0.0, 1.0, np.nan]), "te": np.array([np.nan, 9.0, np.nan]),
              "dir": np.array([np.nan, 200.0, np.nan]), "calm": np.array([True, False, False])}
    limits = {"hs_max": 1.5, "tp_max": 14.0, "te_min": 5.0, "dir_from": [180, 220]}
    w, valid, _ = OP.workable(series, limits)
    assert w.tolist() == [True, True, False] and valid.tolist() == [True, True, False]
    # offshore and measured series do not say "no waves reach this point": a 0 may be "no data"
    del series["calm"]
    w, valid, _ = OP.workable(series, limits)
    assert w.tolist() == [False, True, False] and valid.tolist() == [False, True, False]


@pytest.mark.parametrize("with_record", [False, True])
def test_script_nearshore_counts_only_unreached_hours_as_without_waves(tmp_path, with_record):
    # 24 h of waves, 12 h in a sea state that sends none to the point, 12 h of a measured Hs 0
    t = _hours(48)
    off = np.repeat([1.0, 2.0, 0.0], [24, 12, 12])
    pt = tmp_path / "results" / "points" / "P"; pt.mkdir(parents=True)
    near = np.where(off == 1.0, 0.5, 0.0)
    te = np.where(near > 0, 9.0, np.nan)
    n = 36 if not with_record else 48                  # maps itself never sees a measured 0 here
    np.savez(pt / "transfer.npz", state_hs=[1.0, 2.0], state_te=[9.0, 9.0], state_dir=[200.0, 200.0],
             kh=[0.5, 0.0], kt=[1.0, 0.0], near_dir=[200.0, np.nan], ran=[True, True], state_dry=[False, False],
             depth=10.0, time=t[:n], hs=near[:n], te=te[:n], dir=np.where(near > 0, 200.0, np.nan)[:n],
             dry=np.zeros(n, bool))
    ops = tmp_path / "ops.yaml"
    ops.write_text("operations:\n  - {name: boat, limits: {hs_max: 1.5, tp_max: 14}, duration_h: 6, source: test}\n")
    args = []
    if with_record:
        rec = tmp_path / "rec"; rec.mkdir()
        cube = lambda v: np.repeat(v[:, None, None], 4, axis=1).reshape(48, 2, 2)
        np.savez(rec / "era5_2001.npz", time=t, lat=[-7.0, -7.25], lon=[106.0, 106.25], hs=cube(off),
                 te=cube(np.full(48, 9.0)), dir=cube(np.full(48, 200.0)))
        args = ["--record", str(rec), "--lon", "106.25", "--lat", "-7.25"]
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "operations.py"), "nearshore",
                        str(tmp_path / "results"), *args, "--ops", str(ops), "-o", str(out), "--no-plot"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    doc = json.loads((out / "boat" / "P" / "operations.json").read_text())
    jan = doc["monthly"][0]
    assert jan["hours"] == 36 and jan["workable"] == 1.0
    assert any("12 record samples have no waves" in c for c in doc["standards_meta"]["caveats"])
