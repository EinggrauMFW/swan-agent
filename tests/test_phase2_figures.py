"""Tests for Phase 2 P1 figures (A1-A5, B1, B3, B4, D1, D4, D6, E3, E6, G2, G3, H4)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import numpy as np
import pytest

from swanagent import extremes as EX
from swanagent import operations as OP
from swanagent import overtopping as OT
from swanagent import plots as PL
from swanagent import style as ST
from swanagent import validate as VA


def _synth_run(tmp_path):
    x = np.linspace(106.35, 106.60, 20)
    y = np.linspace(-7.15, -6.92, 18)
    X, Y = np.meshgrid(x, y)
    depth = np.where((X > 106.54) & (Y > -6.98), -5.0, 60.0 * np.maximum(0.05, (-6.94 - Y) / 0.20))
    hs = np.where(depth <= 0, np.nan, 2.2 * np.clip((np.maximum(depth, 0.5) / 30.0) ** 0.25, 0.2, 1.1))
    tp = np.where(depth <= 0, np.nan, 11.5 + 1.5 * (X - 106.35))
    dr = np.where(depth <= 0, np.nan, 205.0 - 15.0 * (1.0 - np.clip(depth / 60.0, 0, 1)))
    m = PL.MapData("BAY", x, y, [dt.datetime(2024, 3, 9, 12)], {"HS": hs[None], "TPS": tp[None], "DIR": dr[None], "DEP": depth[None]})
    p = PL.PointData("PTS", ["OFF", "PORT"], np.array([[106.42, -7.10], [106.52, -6.99]]),
                     [dt.datetime(2024, 3, 9, 12)], {"HS": np.array([[2.4, 1.1]])})
    swn = SimpleNamespace(obstacles=[], nautical=True, cgrid=None)
    return PL.Run(
        folder=tmp_path, name="test_bay", swn=swn, swn_text="", nautical=True, spherical=True,
        maps=[m], points=[p], bottom=PL.Bottom(x=x, y=y, depth=depth),
        nest_boxes=[("harb", (106.49, -7.02, 0.0, 0.06, 0.05))],
        obstacles=[{"name": "BW", "line": [[106.51, -6.995], [106.53, -6.985]], "estimated": True}],
    )


def _assert_fig_and_sidecar(path, fig_id):
    assert path.is_file(), f"missing figure {path}"
    sc = ST.read_sidecar(path)
    assert sc is not None and sc["figure_id"] == fig_id


def test_phase2_maps_b1_b3_b4_d1(tmp_path):
    pytest.importorskip("matplotlib")
    run = _synth_run(tmp_path)
    m = run.maps[0]
    _assert_fig_and_sidecar(PL.plot_setup_domain(run, tmp_path / "setup_domain.png",
                                                 boundary_sides={"S": "ERA5", "W": "ERA5"}, theme="swan"), "B1")
    _assert_fig_and_sidecar(PL.plot_tp_map(run, m, out=tmp_path / "tp_map.png", theme="swan"), "B3")
    _assert_fig_and_sidecar(PL.plot_dir_map(run, m, out=tmp_path / "dir_map.png", theme="swan"), "B3")
    _assert_fig_and_sidecar(PL.plot_hs_ratio_map(run, m, out=tmp_path / "hs_ratio_map.png", theme="swan"), "B4")
    _assert_fig_and_sidecar(PL.plot_agitation_map(run, m, out=tmp_path / "agitation_map.png", theme="swan"), "D1")


def test_phase2_metocean_a1_a2_a3_a4_a5_e3(tmp_path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("scipy")
    rng = np.random.default_rng(1)
    n = 2000
    t = np.arange("2020-01-01", "2020-01-01", dtype="datetime64[3h]")
    t = np.datetime64("2020-01-01T00") + np.arange(n) * np.timedelta64(3, "h")
    hs = rng.weibull(2.0, n) * 2.0 + 0.3
    tp = np.clip(6.0 + 2.2 * np.sqrt(hs) + rng.normal(0, 0.8, n), 3.0, 18.0)
    dr = (210.0 + rng.normal(0, 35.0, n)) % 360.0
    u10 = rng.normal(4.0, 3.0, n)
    v10 = rng.normal(5.0, 3.0, n)

    _assert_fig_and_sidecar(EX.plot_wave_rose(hs, dr, tmp_path / "wave_rose.png", theme="swan"), "A1")
    _assert_fig_and_sidecar(EX.plot_wind_rose(u10, v10, tmp_path / "wind_rose.png", theme="swan"), "A2")
    _assert_fig_and_sidecar(EX.plot_scatter_hs_tp(hs, tp, tmp_path / "scatter_hs_tp.png", theme="swan"), "A3")
    _assert_fig_and_sidecar(EX.plot_env_contours(hs, tp, tmp_path / "env_contours.png", theme="swan"), "A4")
    _assert_fig_and_sidecar(EX.plot_monthly_box(t, hs, tmp_path / "monthly_box.png", theme="swan"), "A5")
    _assert_fig_and_sidecar(EX.plot_design_spectrum(4.5, 13.5, tmp_path / "design_spectrum.png", theme="swan"), "E3")


def test_phase2_operations_d4_e6(tmp_path):
    pytest.importorskip("matplotlib")
    rng = np.random.default_rng(2)
    t = np.datetime64("2022-01-01T00") + np.arange(8760) * np.timedelta64(1, "h")
    hs = np.clip(1.4 + rng.normal(0, 0.5, len(t)), 0.2, 4.5)
    op = OP.Operation(name="Berth", duration_h=12.0, limits={"hs_max": 1.5}, source="test")
    r1 = OP.analyse(t, {"hs": hs}, op, label="Berth A")
    r2 = OP.analyse(t, {"hs": hs * 0.8}, op, label="Berth B")
    _assert_fig_and_sidecar(OP.plot_berth_operability({"Berth A": r1, "Berth B": r2},
                                                       tmp_path / "berth_operability.png", theme="swan"), "D4")
    _assert_fig_and_sidecar(OP.plot_operability_heatmap(t, hs, tmp_path / "operability_heatmap.png", theme="swan"), "E6")


def test_phase2_coastal_d6_h4_and_validation_g2_g3(tmp_path):
    pytest.importorskip("matplotlib")
    _assert_fig_and_sidecar(
        OT.plot_crest_design([1, 10, 50, 100], {"1 l/s/m": [4.1, 5.0, 5.8, 6.2], "10 l/s/m": [3.2, 4.0, 4.7, 5.1]},
                             tmp_path / "crest_design.png", existing_crest=4.5, guessed=["slope 1:2"], theme="swan"),
        "D6",
    )
    t = np.datetime64("2024-03-08T00") + np.arange(72) * np.timedelta64(1, "h")
    swl = 0.7 * np.sin(2 * np.pi * np.arange(72) / 12.42)
    hs = 1.0 + 1.8 * np.exp(-((np.arange(72) - 36) / 10.0) ** 2)
    tp = np.full(72, 12.0)
    _assert_fig_and_sidecar(
        OT.plot_twl_timeseries(t, swl, hs, tp, 0.05, tmp_path / "twl_timeseries.png",
                               crest=3.2, dune_toe=2.1, guessed=["slope 0.05"], theme="swan"),
        "H4",
    )
    rng = np.random.default_rng(3)
    obs = rng.uniform(0.5, 4.0, 80)
    mod = obs + rng.normal(0.05, 0.2, 80)
    _assert_fig_and_sidecar(VA.plot_qq(obs, mod, tmp_path / "qq_hs.png", theme="swan"), "G2")
    _assert_fig_and_sidecar(VA.plot_validation_timeseries(t[:60], obs[:60], mod[:60],
                                                          tmp_path / "validation_timeseries.png", theme="swan"), "G3")
