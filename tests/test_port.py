"""Unit tests for port & harbour engineering workflows (src/swanagent/port.py & scripts/port_design.py)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from swanagent import port as PT


def test_agitation_study_and_berth_exceedance():
    cases = [
        {"name": "S_10s", "dir": 180.0, "tp": 10.0, "hs_off": 2.0, "points": {"BERTH_A": 0.40, "BERTH_B": 0.70}},
        {"name": "SW_12s", "dir": 225.0, "tp": 12.0, "hs_off": 2.0, "points": {"BERTH_A": 0.30, "BERTH_B": 0.50}},
        {"name": "SE_8s", "dir": 135.0, "tp": 8.0, "hs_off": 2.0, "points": {"BERTH_A": 0.60, "BERTH_B": 0.90}},
    ]
    rng = np.random.default_rng(1)
    n = 1000
    rec = {
        "hs": rng.weibull(1.8, size=n) * 1.8 + 0.3,
        "tp": rng.uniform(7.0, 14.0, size=n),
        "dir": rng.uniform(130.0, 230.0, size=n),
    }
    berths = {
        "BERTH_A": {"hs_max": 0.5, "source": "BS 6349-1-1 Annex E general cargo"},
        "BERTH_B": {"hs_max": 0.5, "source": "BS 6349-1-1 Annex E general cargo"},
    }
    res = PT.agitation_study(cases, berths=berths, offshore_record=rec)
    assert res["summary"]["BERTH_A"]["kd_max"] == 0.3
    assert res["summary"]["BERTH_B"]["kd_max"] == 0.45
    # BERTH_B is more exposed -> strictly higher exceedance % than BERTH_A
    assert res["exceedance"]["BERTH_B"]["exceedance_pct"] > res["exceedance"]["BERTH_A"]["exceedance_pct"]


def test_armour_design_hudson_vdm_vangent_and_toe():
    res = PT.armour_design(
        hm0=3.0, tm10=10.5, slope=0.5, h_toe=6.5, toe_ht=4.5,
        permeability=0.4, damage_s=2.0, n_waves=3000,
    )
    # All three formulas should give physically plausible multi-tonne rock armour (~2 to 10 t for Hs=3 m)
    for key in ("hudson", "van_der_meer", "van_gent"):
        assert 1.0 < res[key]["m50_tonnes"] < 15.0
        assert 0.5 < res[key]["dn50_m"] < 2.0
    assert res["layer_geometry"]["thickness_m"] > 1.5
    assert res["toe"] is not None
    assert 0.05 < res["toe"]["m50_tonnes"] < res["van_der_meer"]["m50_tonnes"]


def test_crest_design_matrix_monotone():
    res = PT.crest_design_matrix(
        return_periods=[1, 10, 50, 100],
        hm0_by_T=[1.5, 2.2, 2.8, 3.2],
        tm10_by_T=[8.0, 10.0, 11.0, 12.0],
        swl_by_T=[0.8, 1.0, 1.1, 1.15],
        q_limits=(0.1, 1.0, 5.0),
        existing_crest=4.0,
    )
    c1 = res["req_crest_by_q"]["1 l/s/m"]
    c01 = res["req_crest_by_q"]["0.1 l/s/m"]
    # Stricter q limit requires higher crest; longer return period requires higher crest
    assert c1[0] < c1[1] < c1[2] < c1[3]
    assert all(a > b for a, b in zip(c01, c1))


def test_berth_downtime_by_berth():
    t = np.datetime64("2020-01-01T00", "h") + np.arange(8760, dtype="int64") * np.timedelta64(1, "h")
    rng = np.random.default_rng(5)
    hs_inner = rng.weibull(1.5, size=t.size) * 0.35
    hs_outer = rng.weibull(1.5, size=t.size) * 0.70
    res = PT.berth_downtime(
        {"INNER": {"time": t, "hs": hs_inner}, "OUTER": {"time": t, "hs": hs_outer}},
        {
            "INNER": {"hs_max": 0.5, "source": "PIANC / BS 6349"},
            "OUTER": {"hs_max": 0.5, "source": "PIANC / BS 6349"},
        },
    )
    assert res["berths"]["INNER"]["workable_pct"] > res["berths"]["OUTER"]["workable_pct"]
    assert len(res["monthly_operability"]["INNER"]) == 12


def test_port_design_cli(tmp_path: Path):
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import port_design as PD

    rc1 = PD.main(["armour", "--hm0", "3.0", "--tm10", "11.0", "--h-toe", "6.0", "--toe-ht", "4.2", "-o", str(tmp_path / "arm")])
    assert rc1 == 0 and (tmp_path / "arm" / "armour_design.json").exists()

    rc2 = PD.main([
        "crest", "--periods", "1,10,50,100", "--hm0", "1.5,2.2,2.8,3.2",
        "--tm10", "8,10,11,12", "--swl", "0.8,1.0,1.1,1.15", "--no-plot", "-o", str(tmp_path / "cr"),
    ])
    assert rc2 == 0 and (tmp_path / "cr" / "crest_design.json").exists()

    cfg = tmp_path / "ag.yaml"
    cfg.write_text(yaml.safe_dump({
        "cases": [{"name": "S1", "dir": 180, "tp": 10, "hs_off": 2.0, "points": {"B1": 0.4}}]
    }), encoding="utf-8")
    rc3 = PD.main(["agitation", str(cfg), "-o", str(tmp_path / "ag")])
    assert rc3 == 0 and (tmp_path / "ag" / "agitation.json").exists()


def test_van_der_meer_uses_mean_period_and_flags_coverage():
    res = PT.armour_design(hm0=3.0, tm10=10.5, slope=0.5)
    vdm = res["van_der_meer"]
    assert abs(vdm["tm_s"] - 10.5 * 1.1 * 0.7777) < 0.02      # JONSWAP gamma 3.3 estimate
    assert vdm["xi_m"] < res["inputs"]["xi_m10"]
    assert any(d.startswith("Tm=") for d in res["standards_meta"]["defaulted_inputs"])
    given = PT.armour_design(hm0=3.0, tm10=10.5, slope=0.5, tm=9.0)
    assert given["van_der_meer"]["tm_s"] == 9.0
    assert not any(d.startswith("Tm=") for d in given["standards_meta"]["defaulted_inputs"])

    cases = [{"name": "S", "dir": 180.0, "tp": 10.0, "hs_off": 2.0, "points": {"B": 0.4}}]
    rec = {"hs": np.full(4, 1.0), "tp": np.array([10.0, 10.0, 10.0, 16.0]),
           "dir": np.array([180.0, 190.0, 270.0, 180.0])}
    out = PT.agitation_study(cases, berths={"B": {"hs_max": 0.5, "source": "test"}}, offshore_record=rec)
    assert out["exceedance"]["B"]["coverage"]["outside_pct"] == 50.0
    assert out["standards_meta"]["extrapolated"]


def _run_folder(folder: Path, waves: dict | None, hs_berth: float = 0.6) -> Path:
    """A finished run folder as `swanagent request` leaves it: outcome.json (no spec in it) and request.yaml."""
    folder.mkdir(parents=True)
    (folder / "outcome.json").write_text(json.dumps({
        "name": folder.name, "status": "PASS", "nests": [],
        "summary": [{"kind": "points", "rows": [{"name": "B1", "hs": hs_berth, "tp": 9.8, "dir": 255.0}]}],
    }), encoding="utf-8")
    if waves is not None:
        (folder / "request.yaml").write_text(yaml.safe_dump({"name": folder.name, "waves": waves}), encoding="utf-8")
    return folder


def test_agitation_takes_the_offshore_wave_from_the_run_folder(tmp_path: Path):
    run = _run_folder(tmp_path / "sw_hs2.0", {"hs": 2.0, "tp": 12, "dir": 250, "spread": 25})
    for case in (run, run / "outcome.json", {"run": str(run)}):
        row = PT.agitation_study([case])["matrix"]["B1"][0]
        assert (row["hs_off"], row["tp_s"], row["dir_deg"]) == (2.0, 12.0, 250.0)
        assert row["kd"] == pytest.approx(0.3)
        assert row["case"] == "sw_hs2.0"


@pytest.mark.parametrize("waves", [None, {"era5": "era5.nc"}, {"hs": 2.0, "dir": 250},
                                   {"series": [{"time": "2020-01-01T00:00", "hs": 2.0, "tp": 10, "dir": 250}]}])
def test_agitation_refuses_a_run_without_one_offshore_wave(tmp_path: Path, waves):
    """It used to assume Hs 1 m, Tp 10 s, 0 deg without saying so."""
    run = _run_folder(tmp_path / "run", waves)
    with pytest.raises(ValueError, match="offshore wave"):
        PT.agitation_study([run])
    # stated values make the same run usable
    row = PT.agitation_study([{"run": str(run), "hs_off": 1.5, "tp": 11, "dir": 200}])["matrix"]["B1"][0]
    assert row["kd"] == pytest.approx(0.4) and row["dir_deg"] == 200.0


def test_crest_cli_keeps_its_results_next_to_the_figure(tmp_path: Path):
    pytest.importorskip("matplotlib")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import port_design as PD
    out = tmp_path / "cr"
    assert PD.main(["crest", "--periods", "1,100", "--hm0", "1.5,3.0", "--tm10", "8,11", "--swl", "0.8,1.1",
                    "-o", str(out)]) == 0
    assert (out / "crest_design.png").exists()
    assert "req_crest_by_q" in json.loads((out / "crest_design.json").read_text(encoding="utf-8"))
