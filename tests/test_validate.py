"""Altimetry validation: tile naming, sampling, colocation rules, statistics and an end-to-end
run on a small synthetic lon/lat run with a hand-made altimetry CSV (no network)."""
from datetime import datetime, timedelta
import json
from pathlib import Path

import numpy as np
import pytest

from swanagent import validate as V

T0 = datetime(2024, 3, 8)
TIMES = ["20240308.000000", "20240308.120000", "20240309.000000", "20240309.120000"]


def test_tile_url_naming():
    u = V.tile_url("JASON-3", -8, 106)
    assert u.endswith("/JASON-3/020S_100E/IMOS_SRS-Surface-Waves_MW_JASON-3_FV02_008S-106E-DM00.nc")
    assert "/000N_000E/" in V.tile_url("SARAL", 0, 0) and "_000N-000E-" in V.tile_url("SARAL", 0, 0)
    # western longitudes are stored 0..360 east; 20 degree folders by the tile's south-west corner
    u = V.tile_url("SARAL", 25, -75)
    assert "/020N_280E/" in u and "_025N-285E-" in u
    assert "/040S_" in V.tile_url("SARAL", -21, 10)
    assert list(V._tiles((105.8, -7.7, 106.9, -6.8))) == [(-8, 105), (-8, 106), (-7, 105), (-7, 106)]


def test_active_missions():
    m = V.active_missions("2024-03-01", "2024-03-31")
    assert "SENTINEL-6A" in m and "SWOT" in m and "ENVISAT" not in m and "TOPEX" not in m
    assert "TOPEX" in V.active_missions("1999-01-01", "1999-02-01")


def _grid():
    x = np.array([106.0, 106.1, 106.2])
    y = np.array([-7.6, -7.5, -7.4])
    times = [T0, T0 + timedelta(hours=12)]
    hs = np.zeros((2, 3, 3))
    hs[0] = 1.0 + (x[None, :] - 106.0) * 10          # 1.0 .. 3.0 west to east
    hs[1] = hs[0] + 1.0
    hs[:, 2, 2] = np.nan                               # dry corner
    return V.Grid("g", x, y, times, hs)


def test_grid_sample_bilinear_in_space_linear_in_time():
    g = _grid()
    assert g.sample(106.05, -7.55, T0) == pytest.approx(1.5)
    assert g.sample(106.05, -7.55, T0 + timedelta(hours=6)) == pytest.approx(2.0)
    assert np.isnan(g.sample(106.15, -7.45, T0))       # next to the dry corner
    assert np.isnan(g.sample(105.9, -7.5, T0))         # outside
    assert np.isnan(g.sample(106.05, -7.55, T0 + timedelta(hours=13)))
    assert np.isnan(g.sample(106.05, -7.55, T0 + timedelta(hours=2), spinup_h=3))


def test_stats():
    s = V.stats([1.1, 2.2, 2.9], [1.0, 2.0, 3.0])
    assert s["n"] == 3
    assert s["bias"] == pytest.approx(0.0667, abs=1e-3)
    assert s["rmse"] == pytest.approx(np.sqrt((0.01 + 0.04 + 0.01) / 3))
    assert s["si"] == pytest.approx(s["rmse"] / 2.0)
    assert s["r"] > 0.99
    assert V.stats([], [])["n"] == 0


def _obs(t, lon, lat, hs, qc=1, coast=50.0, mission="JASON-3"):
    return dict(time=t, mission=mission, lon=lon, lat=lat, hs=hs, hs_raw=hs, qc=qc, hs_std=0.1, n_obs=20,
                dist_coast_km=coast, depth=1000.0)


def test_colocate_rules_and_passes():
    g = _grid()
    t = T0 + timedelta(hours=6)
    rows = [_obs(t, 106.05, -7.55, 2.0),
            _obs(t + timedelta(seconds=1), 106.05, -7.50, 2.1),
            _obs(t + timedelta(seconds=2), 106.05, -7.45, 2.2, coast=5.0),
            _obs(t + timedelta(seconds=3), 106.05, -7.45, 2.2, qc=4),
            _obs(t + timedelta(seconds=4), 105.5, -7.5, 2.0),
            _obs(T0 + timedelta(hours=1), 106.05, -7.55, 1.0, mission="SARAL"),
            _obs(t, 106.05, -7.55, -1.0, mission="CFOSAT")]
    col = V.colocate(rows, [g], min_coast_km=15, qc_ok=(1,), spinup_h=3)
    why = [r["why"] for r in col]
    assert why == ["used", "used", "within 15 km of coast", "quality flag 4", "outside wet model grid",
                   "spin-up", "no valid altimeter Hs"]
    assert col[0]["model_hs"] == pytest.approx(2.0)
    assert col[0]["pass"] == col[1]["pass"] != col[5]["pass"]
    res = V.summarise(col, 15)
    assert res["swan"]["n"] == 2 and res["n_passes"] == 1
    assert res["swan_near_coast"]["n"] == 1
    assert res["excluded"]["spin-up"] == 1


def test_finest_grid_wins():
    coarse = _grid()
    fine = V.Grid("fine", np.array([106.0, 106.05, 106.1]), np.array([-7.6, -7.55, -7.5]), coarse.times,
                  np.full((2, 3, 3), 9.0))
    col = V.colocate([_obs(T0 + timedelta(hours=6), 106.07, -7.53, 2.0)], sorted([coarse, fine], key=lambda g: g.res),
                     spinup_h=0)
    assert col[0]["grid"] == "fine" and col[0]["model_hs"] == pytest.approx(9.0)


def _table(cols, rows):
    head = ["%", "%", "% Run:A1    Table:MAP               SWAN version:41.51AB", "%",
            "%       " + "  ".join(cols), "%       " + "  ".join("[ ]" for _ in cols), "%"]
    return "\n".join(head + ["  ".join(v if isinstance(v, str) else f"{float(v):.6f}" for v in r) for r in rows]) + "\n"


@pytest.fixture
def lonlat_run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "site.swn").write_text(
        "PROJECT 'site' 'A1'\nSET NAUTICAL\nMODE NONSTATIONARY TWODIMENSIONAL\nCOORD SPHERICAL\n"
        "CGRID REGULAR 106. -7.6 0. 0.4 0.3 4 3 CIRCLE 36 0.03 1.0 37\n"
        "FRAME 'MAP' 106. -7.6 0. 0.4 0.3 4 3\n"
        "TABLE 'MAP' HEADER 'site_map.tab' TIME XP YP DEP HS DIR OUTPUT 20240308.000000 12. HR\n"
        "COMPUTE NONSTAT 20240308.000000 20. MIN 20240309.120000\nSTOP\n")
    rows = []
    for k, t in enumerate(TIMES):
        for j in range(4):
            for i in range(5):
                x, y = 106.0 + 0.1 * i, -7.6 + 0.1 * j
                land = j == 3 and i >= 3
                rows.append([t, x, y, -99.0 if land else 500.0, -9.0 if land else 2.0 + 0.2 * k, 200.0])
    (run / "site_map.tab").write_text(_table(["Time", "Xp", "Yp", "Depth", "Hsig", "Dir"], rows))
    obs = []
    for p, t in enumerate([T0 + timedelta(hours=15), T0 + timedelta(hours=27)]):
        for n in range(8):
            obs.append(_obs(t + timedelta(seconds=n), 106.12 + 0.01 * n, -7.58 + 0.035 * n,
                            2.1 + 0.2 * p + 0.02 * n, coast=40 - 4 * n, mission=["JASON-3", "SARAL"][p]))
    csvp = tmp_path / "alt.csv"
    V.write_obs_csv(obs, csvp)
    return run, csvp


def test_validate_run_end_to_end(lonlat_run, tmp_path):
    run, csvp = lonlat_run
    assert len(V.read_obs_csv(csvp)) == 16
    res = V.validate_run(run, obs=csvp, plots=False)
    out = run / "validation"
    assert (out / "stats.json").exists() and (out / "colocated.csv").exists()
    md = (out / "altimetry.md").read_text()
    assert "| SWAN |" in md and "2 passes" in md
    assert res["n_passes"] == 2
    # model at 15 h = 2.0 + 0.2 * 1.25 = 2.25; obs 2.1 .. 2.2 for the first pass
    assert res["passes"][0]["bias"] == pytest.approx(2.25 - np.mean([2.1 + 0.02 * n for n in range(7)
                                                                     if 40 - 4 * n >= 15]), abs=1e-3)


def test_validate_run_figures(lonlat_run):
    pytest.importorskip("matplotlib")
    run, csvp = lonlat_run
    res = V.validate_run(run, obs=csvp)
    names = sorted(Path(p).name for p in res["figures"])
    assert names == ["altimetry_passes.png", "altimetry_scatter.png", "altimetry_tracks.png", "qq_hs.png"]


def test_extended_skill_metrics_and_circular_dir():
    o = np.linspace(0.5, 4.5, 50)
    m = o * 1.05 + 0.1
    st = V.stats(m, o)
    assert 0.0 < st["hh"] < 0.2
    assert 0.95 < st["willmott_d"] <= 1.0
    assert st["mae"] > 0.0
    assert "p99_bias" in st["qq_tails"] and st["qq_tails"]["p99_bias"] > 0

    # Circular wrapping across north
    ds = V.dir_stats([355.0, 5.0, 10.0], [5.0, 355.0, 10.0])
    assert ds["bias_deg"] == pytest.approx(0.0, abs=1e-6)
    assert ds["mae_deg"] == pytest.approx(20.0 / 3.0, abs=0.05)


def test_peak_timing_and_insitu_readers_and_validation(tmp_path: Path):
    # Hourly series over 10 days with two clean storm peaks; model lags obs by +2 h and +0.2 m
    n = 240
    t = np.datetime64("2024-01-01T00", "h") + np.arange(n, dtype="int64") * np.timedelta64(1, "h")
    hrs = np.arange(n, dtype=float)
    obs = 1.0 + 2.5 * np.exp(-0.5 * ((hrs - 72.0) / 5.0) ** 2) + 2.2 * np.exp(-0.5 * ((hrs - 180.0) / 5.0) ** 2)
    mod = 1.0 + 2.7 * np.exp(-0.5 * ((hrs - 74.0) / 5.0) ** 2) + 2.4 * np.exp(-0.5 * ((hrs - 182.0) / 5.0) ** 2)

    pk = V.peak_timing_stats(t, mod, obs, threshold_q=0.90, min_gap_h=24.0)
    assert pk["n_peaks"] == 2
    assert pk["peak_bias"] == pytest.approx(0.2, abs=0.05)
    assert pk["timing_mean_h"] == pytest.approx(2.0, abs=0.2)

    # NDBC standard meteorological text file
    ndbc = tmp_path / "46001.txt"
    ndbc.write_text(
        "#YY  MM DD hh mm WDIR WSPD GST  WVHT   DPD   APD MWD\n"
        "#yr  mo dy hr mn degT m/s  m/s     m   sec   sec degT\n"
        "2024 01 02 00 00 200  8.0  9.5  1.50  10.0   7.5 210\n"
        "2024 01 02 01 00 205  8.5 10.0 99.00  99.0  99.0 999\n"
        "2024 01 02 02 00 210  9.0 10.5  1.80  11.0   8.0 215\n",
        encoding="utf-8",
    )
    d_ndbc = V.read_insitu(ndbc)
    assert d_ndbc["format"] == "ndbc"
    assert len(d_ndbc["hs"]) == 3
    assert np.isnan(d_ndbc["hs"][1])
    assert d_ndbc["hs"][2] == pytest.approx(1.80)

    # CSV + validate_insitu end-to-end
    buoy_csv = tmp_path / "buoy.csv"
    lines = ["time,hs,tp,dir"] + [f"{str(ti)}:00,{hi:.3f},10.0,210.0" for ti, hi in zip(t, obs)]
    buoy_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "val_insitu"
    res = V.validate_insitu(
        t, mod, buoy_csv, model_tp=np.full(n, 10.2), model_dir=np.full(n, 215.0),
        outdir=out, spinup_h=12.0, plots=False,
    )
    assert res["hs"]["n"] == n - 12
    assert res["hs"]["willmott_d"] > 0.95
    assert res["dir"]["bias_deg"] == pytest.approx(5.0, abs=0.1)
    assert (out / "insitu_stats.json").exists()
    assert (out / "insitu.md").exists()
    assert (out / "insitu_colocated.csv").exists()


def test_unstructured_grid_sampling_and_node_coords(tmp_path):
    """UnstructuredGrid interpolates linearly in space/time, honours spinup, and reads full-precision .node."""
    x = np.array([116.0, 117.0, 116.0, 117.0])
    y = np.array([-9.5, -9.5, -8.5, -8.5])
    tris = np.array([[0, 1, 2], [1, 3, 2]])
    t0, t1 = datetime(2024, 8, 1, 0, 0), datetime(2024, 8, 2, 0, 0)
    # Hs = 1 + (x - 116) at t0, and +1 m higher at t1
    hs0 = np.array([1.0, 2.0, 1.0, 2.0])
    hs1 = hs0 + 1.0
    g = V.UnstructuredGrid("mesh", x, y, tris, [t0, t1], np.vstack([hs0, hs1]))
    # Midpoint at t0 + 12h -> 1.5 + 0.5 = 2.0
    tmid = datetime(2024, 8, 1, 12, 0)
    assert g.sample(116.5, -9.0, tmid, spinup_h=0.0) == pytest.approx(2.0, abs=1e-6)
    # Inside spinup -> NaN
    assert np.isnan(g.sample(116.5, -9.0, tmid, spinup_h=13.0))
    # Outside mesh -> NaN
    assert np.isnan(g.sample(115.0, -9.0, tmid, spinup_h=0.0))

    # Full-precision .node lookup overrides rounded COMPGRID coordinates
    node_file = tmp_path / "mesh.node"
    node_file.write_text(
        "4 2 0 1\n"
        "1 116.123456 -9.500000 1\n"
        "2 117.000000 -9.500000 1\n"
        "3 116.123456 -8.500000 1\n"
        "4 117.000000 -8.500000 1\n",
        encoding="utf-8",
    )
    class _StubMap:
        x = np.array([116.1235, 117.0, 116.1235, 117.0])
        y = np.array([-9.5, -9.5, -8.5, -8.5])
    nx, ny = V._mesh_node_coords(tmp_path, "mesh", _StubMap())
    assert nx[0] == pytest.approx(116.123456)
    assert ny[0] == pytest.approx(-9.5)


def test_insitu_cli_uses_point_table_times(tmp_path, capsys):
    """Load a real point table and match its timestamps to the buoy CSV."""
    from swanagent.cli import main

    run = tmp_path / "run"
    run.mkdir()
    (run / "demo.swn").write_text(
        "PROJECT 'demo' 'A1'\n"
        "POINTS 'BUOY' 100. 100.\n"
        "TABLE 'BUOY' NOHEAD 'buoy.tab' TIME XP YP HS OUTPUT 20240308.000000 1. HR\n",
        encoding="utf-8",
    )
    (run / "buoy.tab").write_text(
        "20240308.000000 100 100 1.1\n20240308.010000 100 100 1.4\n",
        encoding="utf-8",
    )
    observations = tmp_path / "buoy.csv"
    observations.write_text(
        "time,hs\n2024-03-08T00:00,1.0\n2024-03-08T01:10,1.3\n",
        encoding="utf-8",
    )
    out = tmp_path / "validation"
    assert main([
        "validate", str(run), "--insitu", str(observations),
        "--point", "BUOY", "--spinup", "0", "--max-dt-min", "15",
        "--no-plot", "-o", str(out),
    ]) == 0
    assert "Matched points: **2**" in capsys.readouterr().out
    assert (out / "insitu_colocated.csv").read_text(encoding="utf-8").splitlines() == [
        "time,obs_hs,model_hs",
        "2024-03-08T00:00,1.0000,1.1000",
        "2024-03-08T01:10,1.3000,1.4000",
    ]


@pytest.mark.parametrize("count", [4, 6])
def test_insitu_plot_outputs_use_observations_first(tmp_path, monkeypatch, count):
    pytest.importorskip("matplotlib")
    times = np.datetime64("2024-03-08T00", "h") + np.arange(count) * np.timedelta64(1, "h")
    observed = np.linspace(1.0, 1.5, count)
    modeled = observed + 0.1
    buoy = tmp_path / "buoy.csv"
    buoy.write_text(
        "time,hs\n" + "".join(f"{time}:00,{hs:.1f}\n" for time, hs in zip(times, observed)),
        encoding="utf-8",
    )
    observed = np.round(observed, 1)
    plot_ts, plot_qq = V.plot_validation_timeseries, V.plot_qq

    def timeseries(t, obs, model, out, **kwargs):
        np.testing.assert_allclose(obs, observed)
        np.testing.assert_allclose(model, modeled)
        return plot_ts(t, obs, model, out, **kwargs)

    def qq(obs, model, out, **kwargs):
        np.testing.assert_allclose(obs, observed)
        np.testing.assert_allclose(model, modeled)
        return plot_qq(obs, model, out, **kwargs)

    monkeypatch.setattr(V, "plot_validation_timeseries", timeseries)
    monkeypatch.setattr(V, "plot_qq", qq)
    out = tmp_path / "validation"
    result = V.validate_insitu(times, modeled, buoy, outdir=out, spinup_h=0)
    kinds = [Path(path).name for path in result["figures"]]
    assert "insitu_timeseries.png" in kinds
    assert ("insitu_qq.png" in kinds) == (count >= 5)
    for kind in kinds:
        assert (out / kind).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def _two_point_run(folder: Path, names=("Mooring", "Harbour"), quantities="TPS") -> Path:
    """Run folder as the request builder writes it: all points in the one table PTS."""
    folder.mkdir()
    (folder / "demo.swn").write_text(
        "PROJECT 'demo' 'A1'\nSET NAUTICAL\nPOINTS 'PTS' 100. 100. 200. 200.\n"
        f"TABLE 'PTS' NOHEAD 'pts.tab' TIME XP YP HS {quantities} DIR OUTPUT 20240308.000000 1. HR\n",
        encoding="utf-8",
    )
    (folder / "PTS.names").write_text("\n".join(names) + "\n", encoding="utf-8")
    (folder / "pts.tab").write_text("".join(
        f"20240308.{h:02d}0000 100 100 {1 + h / 10} 10 200\n20240308.{h:02d}0000 200 200 {3 + h / 10} 6 90\n"
        for h in range(4)), encoding="utf-8")
    return folder


def _insitu_cli(run, obs_text, out, *extra):
    from swanagent.cli import main
    obs = out.parent / f"{out.name}.csv"
    obs.write_text(obs_text, encoding="utf-8")
    return main(["validate", str(run), "--insitu", str(obs), "--spinup", "0", "--no-plot", "-o", str(out), *extra])


OBS_UTC = "time,hs,tp,dir\n" + "".join(f"2024-03-08T{h:02d}:00,{1 + h / 10},9,190\n" for h in range(4))


@pytest.mark.parametrize("quantity", ["TPS", "RTP"])
@pytest.mark.parametrize("point,bias,tp_bias,dir_bias", [("Mooring", 0, 1, 10), ("Harbour", 2, -3, -100),
                                                         ("PTS#2", 2, -3, -100)])
def test_insitu_cli_scores_one_point_of_a_shared_table(tmp_path, capsys, quantity, point, bias, tp_bias, dir_bias):
    run = _two_point_run(tmp_path / "run", quantities=quantity)
    out = tmp_path / "val"
    assert _insitu_cli(run, OBS_UTC, out, "--point", point) == 0
    res = json.loads((out / "insitu_stats.json").read_text(encoding="utf-8"))
    assert (res["hs"]["n"], res["tp"]["n"], res["dir"]["n"]) == (4, 4, 4)
    assert res["hs"]["bias"] == pytest.approx(bias)
    assert res["tp"]["bias"] == pytest.approx(tp_bias)
    assert res["dir"]["bias_deg"] == pytest.approx(dir_bias)
    text = capsys.readouterr().out
    assert "Peak period Tp (n=4)" in text and "Direction (n=4)" in text
    rows = (out / "insitu_colocated.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == "time,obs_hs,model_hs,obs_tp,model_tp,obs_dir,model_dir"
    assert len(rows) == 5


@pytest.mark.parametrize("args", [(), ("--point", "PTS"), ("--point", "nowhere")])
def test_insitu_cli_asks_which_point(tmp_path, capsys, args):
    run = _two_point_run(tmp_path / "run")
    assert _insitu_cli(run, OBS_UTC, tmp_path / "val", *args) == 1
    err = capsys.readouterr().err
    assert "Mooring, Harbour" in err
    assert not (tmp_path / "val").exists()


def test_insitu_cli_converts_local_time(tmp_path):
    run = _two_point_run(tmp_path / "run")
    wib = "time,hs\n" + "".join(f"2024-03-08T{h + 7:02d}:00+07:00,{1 + h / 10}\n" for h in range(4))
    assert _insitu_cli(run, wib, tmp_path / "val", "--point", "Mooring") == 0
    res = json.loads((tmp_path / "val" / "insitu_stats.json").read_text(encoding="utf-8"))
    assert res["hs"]["n"] == 4
    assert res["hs"]["rmse"] == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize("text", [
    "2024-03-08T07:30+07:00", "2024-03-08 07:30:59.5 +0700", "2024-03-07T19:30-05", "2024-03-08T00:30Z",
    "2024-03-08 00:30:00 UTC", "2024-03-08T00:30", "2024-03-08 00:30:15",
])
def test_observation_time_is_utc(text):
    assert V._obs_time(text) == np.datetime64("2024-03-08T00:30", "m")


@pytest.mark.parametrize("text", ["2024-03-08 07:30 WIB", "2024-03-08 07:30 PM", "08/03/2024 07:30"])
def test_observation_time_not_understood(text):
    with pytest.raises(ValueError, match="offset from UTC"):
        V._obs_time(text)


def test_cmems_missing_samples_are_nan(tmp_path):
    nc = pytest.importorskip("netCDF4")
    path = tmp_path / "mooring.nc"
    with nc.Dataset(path, "w") as ds:
        ds.createDimension("TIME", 3)
        ds.createVariable("TIME", "f8", ("TIME",)).units = "days since 1950-01-01T00:00:00Z"
        ds["TIME"][:] = [27000, 27000.5, 27001]
        for name in ("VHM0", "VTPK", "VMDR"):
            v = ds.createVariable(name, "i2", ("TIME",), fill_value=-32768)
            v.scale_factor = 0.01
            v[:] = np.ma.array([1.0, 2.0, 3.0], mask=[False, True, False])
    obs = V.read_insitu(path)
    for key in ("hs", "tp", "dir"):
        np.testing.assert_allclose(obs[key], [1.0, np.nan, 3.0])
