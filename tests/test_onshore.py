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
