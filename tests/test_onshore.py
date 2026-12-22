"""Unit tests for onshore interface workflows (src/swanagent/onshore.py & coastal_impact.py)."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")

from swanagent import onshore as ON


def _synthetic_concurrent_series(years: int = 5, rho_true: float = 0.55, seed: int = 12):
    rng = np.random.default_rng(seed)
    n = years * 2920  # 3-hourly
    t = np.datetime64("2015-01-01T00", "h") + np.arange(n, dtype="int64") * np.timedelta64(3, "h")
    z1 = rng.standard_normal(n)
    z2 = rho_true * z1 + np.sqrt(1.0 - rho_true ** 2) * rng.standard_normal(n)
    from scipy import stats
    u1 = stats.norm.cdf(z1)
    u2 = stats.norm.cdf(z2)
    hs = stats.weibull_min.ppf(np.clip(u1, 1e-6, 1 - 1e-6), 1.8, scale=1.5) + 0.2
    tp = np.exp(1.6 + 0.4 * np.log1p(hs) + rng.normal(0.0, 0.08, n))
    # Tide + correlated surge
    hours = np.arange(n, dtype=float) * 3.0
    tide = 0.65 * np.sin(2 * np.pi * hours / 12.42) + 0.20 * np.sin(2 * np.pi * hours / 23.93)
    surge = 0.15 * stats.norm.ppf(np.clip(u2, 1e-6, 1 - 1e-6))
    swl = tide + surge
    return t, hs, tp, swl


def test_toe_design_table(tmp_path: Path):
    design = {
        "points": {
            "BW_TOE": {
                "gpd": {
                    "periods": [1, 10, 50, 100],
                    "levels": [2.0, 3.0, 3.6, 4.0],
                    "lower": [1.8, 2.7, 3.2, 3.5],
                    "upper": [2.2, 3.3, 4.0, 4.5],
                }
            }
        },
        "storm_peaks_swan": {
            "BW_TOE": [{"tp": 12.0, "dir": 210.0}, {"tp": 13.0, "dir": 200.0}]
        },
        "standards_meta": {"datum": "MSL"},
    }
    wl = {
        "return_levels": {
            "gev": {
                "periods": [1, 10, 50, 100],
                "levels": [0.85, 1.00, 1.10, 1.15],
            }
        },
        "standards_meta": {"datum": "MSL"},
    }
    res = ON.toe_design_table(design, wl, point="BW_TOE", toe_depth=3.0)
    assert res["point"] == "BW_TOE"
    assert len(res["rows"]) == 4
    r100 = res["rows"][-1]
    assert r100["return_period_yr"] == 100.0
    assert r100["swl"] == 1.15
    assert abs(r100["water_depth_toe"] - 4.15) < 0.01
    # Depth-limited breaking should cap 4.0 m wave in 4.15 m water depth
    assert r100["depth_limited"] is True
    assert r100["hm0_toe"] < r100["hm0"]
    assert abs(r100["tm10"] - r100["tp"] / 1.1) < 0.1


def test_joint_hs_swl_dependence_vs_independence():
    t, hs, _, swl = _synthetic_concurrent_series(years=6, rho_true=0.6)
    res = ON.joint_hs_swl(t, hs, swl, periods=(1, 10, 50), dt_hours=3.0, n_pairs=7)
    assert res["dependence"]["kendall_tau"] > 0.05
    assert res["dependence"]["gaussian_copula_rho"] > 0.1
    c50 = res["curves"]["50"]
    assert len(c50["pairs_dependent"]) >= 3
    assert len(c50["pairs_independent"]) >= 3
    # Under positive dependence, at the same Hs the joint SWL must be higher than under independence
    dep_swl_mid = c50["pairs_dependent"][len(c50["pairs_dependent"]) // 2]["swl"]
    ind_swl_mid = c50["pairs_independent"][len(c50["pairs_independent"]) // 2]["swl"]
    assert dep_swl_mid > ind_swl_mid


def test_twl_flooding_screening_and_slr():
    t, hs, tp, swl = _synthetic_concurrent_series(years=4, rho_true=0.3)
    res = ON.twl_flooding_screening(
        t, swl, hs, tp, beach_slope=0.05, dune_toe=1.8, crest=2.8,
        datum="MSL", slr_offsets=[0.0, 0.5, 1.0],
    )
    assert res["summary"]["max_twl"] > res["summary"]["max_swl"]
    assert res["sallenger_regimes"] is not None
    tot_pct = sum(res["sallenger_regimes"].values())
    assert abs(tot_pct - 100.0) < 0.2
    # Flooding hours must increase monotonically with SLR
    h0 = res["slr_screening"][0]["crest"]["hours_per_yr"]
    h1 = res["slr_screening"][1]["crest"]["hours_per_yr"]
    h2 = res["slr_screening"][2]["crest"]["hours_per_yr"]
    assert h0 <= h1 <= h2 and h2 > h0


def test_slr_scenarios_structure_and_beach():
    res = ON.slr_scenarios(
        [0.0, 0.3, 0.5, 1.0],
        baseline_hs=2.2,
        baseline_tp=12.0,
        baseline_swl=1.0,
        structure={"type": "rubble_mound", "crest": 4.2, "slope": 0.5, "armour": "rock_2_layers_permeable"},
        beach_slope=0.05,
        dune_toe=2.0,
        crest=3.5,
        toe_depth=5.0,
        wl_response_k=0.05,
        q_limit=1.0,
    )
    sc = res["scenarios"]
    assert len(sc) == 4
    # Overtopping q and required crest raise must increase with SLR
    qs = [s["overtopping"]["q_design_l_s_m"] for s in sc]
    assert qs[0] < qs[1] < qs[2] < qs[3]
    twls = [s["beach"]["twl_m"] for s in sc]
    assert twls[0] < twls[1] < twls[2] < twls[3]
    assert sc[-1]["overtopping"]["required_crest_m"] > sc[0]["overtopping"]["required_crest_m"]


def test_coastal_impact_cli_toe_twl_slr(tmp_path: Path):
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import coastal_impact as CI

    # 1. slr CLI
    out_slr = tmp_path / "slr_out"
    rc = CI.main([
        "slr", "--slr", "0,0.5,1.0", "--hs", "2.5", "--tp", "12", "--swl", "1.0",
        "--structure-type", "rubble_mound", "--crest", "4.5", "--beach-slope", "0.05",
        "-o", str(out_slr),
    ])
    assert rc == 0
    assert (out_slr / "slr_scenarios.json").exists()
    assert (out_slr / "slr_scenarios.md").exists()

    # 2. toe CLI
    d_path = tmp_path / "design.json"
    d_path.write_text(json.dumps({
        "points": {"P1": {"gpd": {"periods": [1, 10, 100], "levels": [1.5, 2.3, 3.0], "lower": [1.3, 2.0, 2.6], "upper": [1.7, 2.6, 3.4]}}}
    }), encoding="utf-8")
    out_toe = tmp_path / "toe_out"
    rc2 = CI.main(["toe", str(d_path), "--point", "P1", "--toe-depth", "4.0", "--swl", "1.0", "-o", str(out_toe)])
    assert rc2 == 0
    assert (out_toe / "toe_design.json").exists()

    # 3. twl CLI (with --joint)
    t, hs, tp, swl = _synthetic_concurrent_series(years=1, rho_true=0.4)
    csv_path = tmp_path / "series.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time", "swl", "hs", "tp"])
        for ti, si, hi, tpi in zip(t[:300], swl[:300], hs[:300], tp[:300]):
            w.writerow([str(ti), f"{si:.3f}", f"{hi:.3f}", f"{tpi:.2f}"])
    out_twl = tmp_path / "twl_out"
    rc3 = CI.main([
        "twl", str(csv_path), "--beach-slope", "0.05", "--dune-toe", "1.5", "--crest", "2.5",
        "--slr", "0,0.5", "--joint", "--no-plot", "-o", str(out_twl),
    ])
    assert rc3 == 0
    twl_json = json.loads((out_twl / "twl_screening.json").read_text(encoding="utf-8"))
    assert "joint_hs_swl" in twl_json
    assert len(twl_json["slr_screening"]) == 2


def test_toe_cap_is_goda_and_uses_foreshore_slope():
    from swanagent import overtopping as OT
    design = {"points": {"P": {"gpd": {"periods": [1, 100], "levels": [3.0, 4.0]}}},
              "storm_peaks_swan": {"P": [{"tp": 12.0, "dir": 200.0}]}}
    flat = ON.toe_design_table(design, None, point="P", toe_depth=4.0, foreshore_slope=0.01)
    steep = ON.toe_design_table(design, None, point="P", toe_depth=4.0, foreshore_slope=0.05)
    for res, m in ((flat, 0.01), (steep, 0.05)):
        r = res["rows"][-1]
        goda, _, _ = OT.goda_hm0_toe(4.0, 12.0, 4.0, 4.0, m)
        assert abs(r["hm0_toe"] - round(min(goda, 4.0), 3)) < 1e-3
    assert flat["rows"][-1]["hm0_toe"] != steep["rows"][-1]["hm0_toe"]
    dflt = ON.toe_design_table(design, None, point="P", toe_depth=4.0)
    assert any("foreshore_slope" in d for d in dflt["standards_meta"]["defaulted_inputs"])


def test_joint_hs_swl_takes_time_step_from_time_stamps():
    t, hs, _, swl = _synthetic_concurrent_series(years=6, rho_true=0.6)
    auto = ON.joint_hs_swl(t, hs, swl, periods=(10,), n_pairs=5)
    assert auto["dt_hours"] == 3.0
    hourly = ON.joint_hs_swl(t, hs, swl, periods=(10,), dt_hours=1.0, n_pairs=5)
    assert hourly["curves"]["10"]["marginal_hs"] > auto["curves"]["10"]["marginal_hs"]


def _ev_dict(levels):
    """What swanagent.extremes.EVResult.to_dict writes into design.json and water_levels.json."""
    from swanagent import extremes as EV
    lv = np.asarray(levels, dtype=float)
    return EV.EVResult("GPD (peaks over threshold)", {"xi": 0.0, "scale": 0.2}, np.array([1.0, 10.0, 50.0, 100.0]),
                       lv, lv - 0.1, lv + 0.2, np.arange(47.0), 47.0, 0.9, threshold=1.0, rate=3.0).to_dict()


def _real_design():
    """Layout written by `design_waves.py nearshore`: peaks are {storm: {point: [hs, tp, dir]}}."""
    return {
        "points": {"P1": {"gev": _ev_dict([2.1, 2.9, 3.4, 3.7]), "gpd": _ev_dict([2.0, 3.0, 3.6, 4.0])}},
        "storm_peaks_swan": {"s1": {"P1": [2.9, 14.0, 350.0], "P2": [1.0, 5.0, 90.0]},
                             "s2": {"P1": [3.4, 16.0, 10.0], "P2": [1.1, 6.0, 90.0]}},
        "standards_meta": {"datum": "MSL"},
    }


def test_toe_table_reads_the_files_design_waves_writes(tmp_path: Path):
    wl = {"still_water_level": {"gev": _ev_dict([0.96, 1.04, 1.07, 1.08]), "gpd": _ev_dict([1.0, 1.05, 1.07, 1.08])},
          "standards_meta": {"datum": "MSL"}}
    (tmp_path / "design.json").write_text(json.dumps(_real_design()), encoding="utf-8")
    (tmp_path / "water_levels.json").write_text(json.dumps(wl), encoding="utf-8")
    res = ON.toe_design_table(tmp_path / "design.json", tmp_path / "water_levels.json", point="P1", toe_depth=12.0)
    r1, r100 = res["rows"][0], res["rows"][-1]
    assert (r1["hm0"], r100["hm0"]) == (2.0, 4.0)
    assert r100["hm0_ci90"] == [3.9, 4.2]
    assert (r1["swl"], r100["swl"]) == (0.96, 1.08)
    assert r100["tp"] == 15.0 and r100["dir_deg"] in (0.0, 360.0)      # this point's storms only


def test_toe_table_refuses_water_levels_without_return_levels():
    """A tide-only water_levels.json has still_water_level: null; +0.00 m must not be used for it."""
    with pytest.raises(ValueError, match="still.water"):
        ON.toe_design_table(_real_design(), {"still_water_level": None}, point="P1")
    res = ON.toe_design_table(_real_design(), {"still_water_level": None}, point="P1", swl_fixed=1.1)
    assert {r["swl"] for r in res["rows"]} == {1.1}


def test_toe_cli_states_assumed_values_in_the_markdown(tmp_path: Path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import coastal_impact as CI
    d = _real_design()
    d["storm_peaks_swan"] = {}
    (tmp_path / "design.json").write_text(json.dumps(d), encoding="utf-8")
    assert CI.main(["toe", str(tmp_path / "design.json"), "--point", "P1", "-o", str(tmp_path / "o")]) == 0
    md = (tmp_path / "o" / "toe_design.md").read_text(encoding="utf-8")
    assert "tp=10.0s" in md and "swl=0.0m" in md


def _beach_slr(**kw):
    return ON.slr_scenarios([0.0, 0.5], baseline_hs=2.0, baseline_tp=12.0, baseline_swl=1.0, beach_slope=0.05, **kw)


def test_slr_beach_runup_converts_hs_to_deep_water_like_overtopping():
    from swanagent import overtopping as OT
    res = _beach_slr(hs_depth=10.0)
    r2 = [s["beach"]["r2_m"] for s in res["scenarios"]]
    assert r2[0] == pytest.approx(OT.stockdon(2.0, 12.0, 0.05, 10.0)["R2"], abs=1e-3)
    assert r2[1] == pytest.approx(OT.stockdon(2.0, 12.0, 0.05, 10.5)["R2"], abs=1e-3)      # deeper by the SLR
    assert not any("deep-water" in d for d in res["standards_meta"]["defaulted_inputs"])


def test_slr_beach_runup_without_a_depth_says_hs_is_taken_as_deep_water():
    from swanagent import overtopping as OT
    res = _beach_slr()
    assert res["scenarios"][0]["beach"]["r2_m"] == pytest.approx(OT.stockdon(2.0, 12.0, 0.05)["R2"], abs=1e-3)
    assert any("deep-water" in d for d in res["standards_meta"]["defaulted_inputs"])


def test_slr_beach_runup_does_not_use_the_breaking_limited_toe_height():
    # Stockdon needs the offshore wave; the toe cap belongs to the structure
    a, b = _beach_slr(), _beach_slr(toe_depth=0.5)
    assert b["scenarios"][0]["depth_limited"]
    assert b["scenarios"][0]["beach"]["r2_m"] == a["scenarios"][0]["beach"]["r2_m"]


def test_twl_screening_converts_hs_to_deep_water(tmp_path):
    from swanagent import overtopping as OT
    t, hs, tp, swl = _synthetic_concurrent_series(years=1, rho_true=0.3)
    res = ON.twl_flooding_screening(t, swl, hs, tp, beach_slope=0.05, hs_depth=10.0)
    r2 = max(OT.stockdon(h, p, 0.05, 10.0)["R2"] for h, p in zip(hs, tp) if h > 0)
    assert res["summary"]["max_r2"] == pytest.approx(r2, abs=2e-3)
    assert not any("deep-water" in d for d in res["standards_meta"]["defaulted_inputs"])
    res = ON.twl_flooding_screening(t, swl, hs, tp, beach_slope=0.05)
    assert any("deep-water" in d for d in res["standards_meta"]["defaulted_inputs"])


def test_twl_figure_draws_the_run_up_of_the_table(tmp_path, monkeypatch):
    """Also on a flat (dissipative) beach, where Stockdon has another formula."""
    pytest.importorskip("matplotlib")
    from swanagent import overtopping as OT, style
    t, hs, tp, swl = _synthetic_concurrent_series(years=1, rho_true=0.3)
    seen = {}
    monkeypatch.setattr(style, "save", lambda fig, out, **k: seen.update(
        twl=next(np.asarray(ln.get_ydata(), float) for ln in fig.axes[0].lines if "TWL" in ln.get_label())))
    for slope in (0.05, 0.01):
        OT.plot_twl_timeseries(t, swl, hs, tp, slope, tmp_path / "x.png", hs_depth=10.0)
        res = ON.twl_flooding_screening(t, swl, hs, tp, beach_slope=slope, hs_depth=10.0)
        assert seen["twl"].max() == pytest.approx(res["summary"]["max_twl"], abs=2e-3)
