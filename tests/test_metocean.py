"""Unit tests for metocean core workflows (src/swanagent/metocean.py & design_waves.py metocean)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")

from swanagent import extremes as EV
from swanagent import metocean as MO


def _synthetic_metocean_record(years: int = 12, seed: int = 42):
    """Build a realistic 3-hourly synthetic metocean record with storms, seasonality, and wind."""
    rng = np.random.default_rng(seed)
    n_per_yr = 2920  # 3-hourly
    n = years * n_per_yr
    t = np.datetime64("2010-01-01T00", "h") + np.arange(n, dtype="int64") * np.timedelta64(3, "h")
    months = ((t.astype("datetime64[M]").astype("int64") % 12) + 1)

    # Seasonal wave climate + episodic storm pulses
    season_fac = 1.0 + 0.35 * np.cos(2 * np.pi * (months - 7) / 12.0)
    hs = rng.weibull(1.8, size=n) * 1.4 * season_fac + 0.25
    # Add ~6 storms per year with 24 h duration
    n_storms = years * 6
    centers = rng.integers(20, n - 20, size=n_storms)
    for c in centers:
        amp = float(rng.exponential(1.4) + 1.8)
        idx = np.arange(c - 4, c + 5)
        hs[idx] = np.maximum(hs[idx], amp * np.exp(-0.5 * ((idx - c) / 2.0) ** 2))

    tp = np.exp(1.6 + 0.42 * np.log1p(hs) + rng.normal(0.0, 0.12, size=n))
    # Dominant SSW swell (200 deg) + secondary SE wind sea (140 deg)
    dr = np.where(rng.random(n) < 0.72, rng.normal(205.0, 22.0, n), rng.normal(135.0, 28.0, n)) % 360.0

    # Wind components correlated with Hs
    wspd = np.maximum(0.5, 4.5 + 2.2 * hs + rng.normal(0.0, 1.5, n))
    wdir_from = (dr + rng.normal(0.0, 20.0, n)) % 360.0
    # Convert nautical coming-from back to (u10, v10) going-towards
    rad = np.deg2rad((wdir_from - 180.0) % 360.0)
    u10 = wspd * np.sin(rad)
    v10 = wspd * np.cos(rad)
    return t, hs, tp, dr, u10, v10


def test_environmental_contours_iform_and_isorm(tmp_path: Path):
    _, hs, tp, _, _, _ = _synthetic_metocean_record(years=10)
    iform = MO.environmental_contours(hs, tp, periods=(1, 10, 50, 100), method="iform")
    isorm = MO.environmental_contours(hs, tp, periods=(1, 10, 50, 100), method="isorm")

    assert iform["method"] == "iform"
    assert isorm["method"] == "isorm"
    # ISORM must be strictly more conservative than IFORM at every return period
    prev_if = 0.0
    for k in ("1", "10", "50", "100"):
        ci = iform["contours"][k]
        cs = isorm["contours"][k]
        assert cs["beta"] > ci["beta"]
        hs_i = ci["design_states"]["max_hs"]["hs"]
        hs_s = cs["design_states"]["max_hs"]["hs"]
        assert hs_s > hs_i > prev_if
        prev_if = hs_i
        lo, hi = ci["design_states"]["tp_range_at_90pct_max_hs"]
        assert 0 < lo <= hi

    # Plotting helper supports both methods
    pytest.importorskip("matplotlib")
    p_iso = EV.plot_env_contours(hs, tp, tmp_path / "isorm.png", periods=(1, 10, 50), method="isorm")
    assert Path(p_iso).exists()


def test_wind_statistics_and_gust_scaling():
    t, _, _, _, u10, v10 = _synthetic_metocean_record(years=12)
    res = MO.wind_statistics(t, u10, v10, periods=(1, 10, 50), n_boot=80)
    assert res["weibull"]["shape"] > 1.0
    assert res["weibull"]["scale"] > 3.0
    assert abs(sum(res["rose"]["col_totals"]) - 100.0) < 0.2
    gpd = res["extremes"]["gpd"]
    for pk in ("1", "10", "50"):
        u1 = gpd["u10_1h"][pk]["level"]
        u10m = gpd["u10_10min"][pk]["level"]
        u3 = gpd["u10_3s_gust"][pk]["level"]
        assert u1 < u10m < u3
        assert abs(u10m / u1 - MO.DEFAULT_GUST_10MIN) < 0.02
    assert any("gust_factor_10min" in x for x in res["standards_meta"]["defaulted_inputs"])


def test_directional_and_seasonal_extremes_and_consistency():
    t, hs, _, dr, _, _ = _synthetic_metocean_record(years=12)
    dres = MO.directional_extremes(t, hs, dr, sectors=8, periods=(1, 10, 50), n_boot=60)
    assert dres["sectors"] == 8
    # Dominant S/SW sectors should fit cleanly; empty N sector should be insufficient_data
    assert dres["by_sector"]["S"]["status"] == "ok" or dres["by_sector"]["SW"]["status"] == "ok"
    assert dres["by_sector"]["N"]["status"] == "insufficient_data"
    assert "10" in dres["consistency"]["by_period"]
    assert dres["consistency"]["by_period"]["10"]["ratio_max_to_omni"] > 0.5

    sres = MO.seasonal_extremes(t, hs, periods=(1, 10, 50), n_boot=60)
    assert set(sres["by_season"].keys()) == {"DJF", "MAM", "JJA", "SON"}
    ok_seasons = [k for k, v in sres["by_season"].items() if v["status"] == "ok"]
    assert len(ok_seasons) >= 3
    assert "50" in sres["consistency"]["by_period"]


def test_climate_summary_tables_and_csv(tmp_path: Path):
    t, hs, tp, dr, _, _ = _synthetic_metocean_record(years=6)
    hd = MO.hs_dir_table(hs, dr, sectors=16)
    assert abs(sum(hd["row_totals"]) - 100.0) < 0.2
    assert abs(sum(hd["col_totals"]) - 100.0) < 0.2

    ht = MO.hs_tp_table(hs, tp)
    assert abs(sum(ht["row_totals"]) - 100.0) < 0.2
    assert abs(sum(ht["col_totals"]) - 100.0) < 0.2

    mo = MO.monthly_statistics(t, hs, name="Hs")
    assert set(mo["months"].keys()) == set(MO.MONTH_NAMES) | {"Annual"}
    ann = mo["months"]["Annual"]
    assert ann["p10"] < ann["p50"] < ann["p90"] < ann["p99"] <= ann["max"]

    p1 = MO.write_table_csv(hd, tmp_path / "hs_dir.csv")
    p2 = MO.write_monthly_csv(mo, tmp_path / "monthly.csv")
    assert p1.exists() and "Total_%" in p1.read_text(encoding="utf-8")
    assert p2.exists() and "Annual" in p2.read_text(encoding="utf-8")


def test_eva_diagnostics_gof_and_declustering():
    t, hs, _, _, _, _ = _synthetic_metocean_record(years=15)
    diag = MO.eva_diagnostics(t, hs, periods=(1, 10, 50), n_boot_gof=60, n_boot_ev=80)
    assert 0.0 < diag["gof"]["gev"]["ks_pvalue"] <= 1.0
    assert 0.0 < diag["gof"]["gev"]["ad_pvalue"] <= 1.0
    assert 0.0 < diag["gof"]["gpd"]["ks_pvalue"] <= 1.0
    assert 0.0 < diag["gof"]["gpd"]["ad_pvalue"] <= 1.0
    assert len(diag["declustering_sensitivity"]) == 5
    assert diag["declustering_spread_Tmax"]["spread_pct"] is not None

    # Sanity check: true GEV sample should not be rejected by KS/AD
    rng = np.random.default_rng(7)
    from scipy import stats
    true_gev = stats.genextreme.rvs(0.05, loc=3.0, scale=0.6, size=40, random_state=rng)
    p_hat = EV.fit_gev(true_gev, method="mle")
    gof = MO.goodness_of_fit(true_gev, "gev", p_hat, n_boot=80, seed=7)
    assert gof["ks_pvalue"] > 0.05
    assert gof["ad_pvalue"] > 0.05


def test_design_waves_metocean_cli(tmp_path: Path):
    t, hs, tp, dr, u10, v10 = _synthetic_metocean_record(years=10)
    rec = tmp_path / "rec"
    rec.mkdir()
    # Save single era5_2010.npz with a 1x1 lat/lon grid
    np.savez(
        rec / "era5_2010.npz",
        time=t,
        lat=np.array([-7.5]),
        lon=np.array([106.25]),
        hs=hs[:, None, None],
        tp=tp[:, None, None],
        dir=dr[:, None, None],
        u10=u10[:, None, None],
        v10=v10[:, None, None],
    )
    out = tmp_path / "metocean_out"
    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import design_waves as DW

    rc = DW.main([
        "metocean", str(rec),
        "--lon", "106.25", "--lat", "-7.5",
        "-o", str(out),
        "--site", "Synthetic Test",
        "--periods", "1,10,50",
        "--boot", "60",
        "--no-plot",
    ])
    assert rc == 0
    data = json.loads((out / "metocean.json").read_text(encoding="utf-8"))
    assert "contours_iform" in data and "contours_isorm" in data
    assert "wind" in data and "directional" in data and "seasonal" in data
    assert "eva_diagnostics" in data
    assert [r["return_period_yr"] for r in data["contour_check"]["iform"]["rows"]] == [1.0, 10.0, 50.0]
    assert "Contours against" in (out / "metocean.md").read_text(encoding="utf-8")
    assert (out / "metocean.md").exists()
    assert (out / "hs_dir_table.csv").exists()
    assert (out / "hs_tp_table.csv").exists()
    assert (out / "monthly_hs.csv").exists()
    assert (out / "monthly_u10.csv").exists()


def _heavy_tail_record(years: int = 40, seed: int = 7):
    """Narrow swell climate with storms on top: one Weibull through all sea states misses the storms."""
    rng = np.random.default_rng(seed)
    n = years * 2922
    t = np.datetime64("1980-01-01T00", "h") + np.arange(n, dtype="int64") * np.timedelta64(3, "h")
    slow = np.convolve(rng.normal(size=n + 40), np.ones(41) / np.sqrt(41), mode="valid")
    hs = 1.9 + 0.35 * slow
    for c in rng.integers(20, n - 20, size=years * 4):
        idx = np.arange(c - 6, c + 7)
        hs[idx] = np.maximum(hs[idx], (2.7 + rng.exponential(0.35)) * np.exp(-0.5 * ((idx - c) / 5.0) ** 2))
    hs = np.maximum(hs, 0.4)
    tp = np.exp(1.9 + 0.5 * np.log1p(hs) + rng.normal(0.0, 0.1, n))
    return t, hs, tp


def test_contours_reach_the_storm_return_levels():
    t, hs, tp = _heavy_tail_record()
    periods = (1, 10, 50, 100)
    ev = EV.analyse(t, hs, periods=periods, n_boot=5)
    iform = MO.environmental_contours(hs, tp, periods=periods, storms=ev["gpd"])
    top = [iform["contours"][f"{T}"]["design_states"]["max_hs"]["hs"] for T in periods]
    assert top == pytest.approx(ev["gpd"].levels, abs=2e-3)
    weibull = MO.environmental_contours(hs, tp, periods=periods)
    assert weibull["contours"]["100"]["design_states"]["max_hs"]["hs"] < 0.8 * top[-1]
    assert any("return levels" in c for c in weibull["standards_meta"]["caveats"])
    json.dumps(iform)                          # the model goes into metocean.json


def test_storm_marginal_is_continuous_and_keeps_the_observed_body():
    t, hs, tp = _heavy_tail_record()
    gpd = EV.analyse(t, hs, periods=(1, 100), n_boot=5)["gpd"]
    fit = MO.fit_joint_hs_tp(hs, tp, storms=gpd.to_dict())
    p = np.logspace(-0.3, -7, 4000)
    x = MO._hs_isf(fit, p)
    assert np.all(np.diff(x) >= 0) and np.max(np.diff(x)) < 0.05
    assert MO._hs_isf(fit, [0.5, 0.2]) == pytest.approx(np.quantile(hs, [0.5, 0.8]), abs=0.01)
    with pytest.raises(ValueError, match="threshold"):
        MO.fit_joint_hs_tp(hs, tp, storms={**gpd.to_dict(), "threshold": 1.0})


def test_contour_check_warns_when_contours_miss_the_storms():
    t, hs, tp = _heavy_tail_record()
    res = EV.analyse(t, hs, periods=(1, 100), n_boot=5)
    ev = {k: res[k].to_dict() for k in ("gev", "gpd")}
    good = MO.contour_check(MO.environmental_contours(hs, tp, periods=(1, 100), storms=ev["gpd"]), ev)
    assert good["warnings"] == [] and [r["return_period_yr"] for r in good["rows"]] == [1.0, 100.0]
    bad = MO.contour_check(MO.environmental_contours(hs, tp, periods=(1, 100)), ev)
    assert any("100-yr" in w and "below" in w for w in bad["warnings"])
    md = MO.format_metocean_markdown({"contour_check": {"iform": bad}})
    assert "GEV" in md and bad["warnings"][-1] in md


def _write_record(folder: Path, t, **var):
    folder.mkdir()
    np.savez(folder / "era5_2010.npz", time=t, lat=np.array([-7.5]), lon=np.array([106.25]),
             **{k: v[:, None, None] for k, v in var.items()})
    return str(folder)


def _run_metocean(tmp_path: Path, *records) -> tuple[dict, str]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import design_waves as DW
    out = tmp_path / "out"
    assert DW.main(["metocean", *records, "--lon", "106.25", "--lat", "-7.5", "-o", str(out), "--periods", "1,10",
                    "--boot", "20", "--no-plot"]) == 0
    return (json.loads((out / "metocean.json").read_text(encoding="utf-8")),
            (out / "metocean.md").read_text(encoding="utf-8"))


def test_metocean_joins_record_folders(tmp_path: Path):
    """Hs in one folder (every step), period and direction in another (every second step)."""
    t, hs, tp, dr, u10, v10 = _synthetic_metocean_record(years=6)
    data, md = _run_metocean(tmp_path, _write_record(tmp_path / "te", t[::2], tp=tp[::2], dir=dr[::2]),
                             _write_record(tmp_path / "hs", t, hs=hs))
    assert max(m["n"] for m in data["monthly_hs"]["months"].values()) == len(t)      # full Hs record kept
    assert "contours_iform" in data and "directional" in data
    assert data["standards_meta"]["not_assessed"] == ["wind_statistics"]
    assert "## Not assessed" in md and "u10" in md


def test_metocean_says_what_an_hs_only_record_leaves_out(tmp_path: Path):
    t, hs, *_ = _synthetic_metocean_record(years=6)
    data, md = _run_metocean(tmp_path, _write_record(tmp_path / "hs", t, hs=hs))
    assert "environmental_contours" in data["standards_meta"]["not_assessed"]
    tail = md[md.index("## Not assessed"):]
    for word in ("contours", "directional", "wind", "tp", "dir", "u10", "v10"):
        assert word in tail.lower()


def test_metocean_complete_record_has_no_not_assessed_section(tmp_path: Path):
    t, hs, tp, dr, u10, v10 = _synthetic_metocean_record(years=6)
    _, md = _run_metocean(tmp_path, _write_record(tmp_path / "all", t, hs=hs, tp=tp, dir=dr, u10=u10, v10=v10))
    assert "Not assessed" not in md
