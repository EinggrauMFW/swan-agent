import numpy as np
import pytest

pytest.importorskip("utide")
from swanagent import waterlevel as W  # noqa: E402


def _tide(t):
    h = (t - np.datetime64("2000-01-01T00", "m")).astype(float) / 60.0
    return 0.45 * np.cos(2 * np.pi * h / 12.4206012) + 0.2 * np.cos(2 * np.pi * h / 23.9344697 + 1.0)


def _parts(folder):
    folder.mkdir()
    lon, lat, st = np.array([106.54, 106.3]), np.array([-6.99, -7.3]), np.array([7, 9])
    for ym in ("2001-03", "2010-07", "2019-11"):
        t = np.arange(np.datetime64(ym + "-01T00", "m"), np.datetime64(ym + "-28T00", "m"), np.timedelta64(60, "m"))
        tide = _tide(t)
        surge = np.full_like(tide, 0.05)
        msl = 0.02 * (int(ym[:4]) - 2000) / 10
        tot = tide + surge + msl
        np.savez(folder / f"hourly_{ym.replace('-', '')}.npz", time=t, lon=lon, lat=lat, station=st,
                 total=np.c_[tot, tot + 0.03], surge=np.c_[surge, surge], tide=np.c_[tide, tide])
    td = np.arange(np.datetime64("2005-01-01"), np.datetime64("2006-01-01")).astype("datetime64[m]")
    th = (td[:, None] + np.arange(0, 1440, 60).astype("timedelta64[m]")).ravel()
    dm = _tide(th).reshape(-1, 24).max(axis=1) + 0.1 + 0.01
    np.savez(folder / "dmax_2005.npz", time=td, lon=lon, lat=lat, station=st,
             total=np.c_[dm, dm], surge=np.full((len(td), 2), 0.1))


def test_storm_levels(tmp_path):
    _parts(tmp_path / "g")
    sl = W.StormLevels(tmp_path / "g", 106.54, -6.99, log=lambda *a: None, nodal=False)  # synthetic tide has no nodal cycle
    assert sl.model.rms < 0.01
    amp = sl.model.amplitudes()
    assert abs(amp["M2"] - 0.45) < 0.01 and abs(amp["K1"] - 0.2) < 0.01
    # inside an hourly month: GTSM total as is
    hrs, lvl, p = sl.series("2010-07-05T00", "2010-07-05T06")
    assert p["source"] == "gtsm_hourly" and np.allclose(lvl, _tide(hrs.astype("datetime64[m]")) + 0.05 + 0.02, atol=1e-6)
    # elsewhere: harmonic tide + msl of the nearest year + daily maximum surge
    hrs, lvl, p = sl.series("2005-06-01T00", "2005-06-01T12")
    assert p["source"] == "harmonic+surge_dmax"
    assert np.allclose(lvl, _tide(hrs.astype("datetime64[m]")) + 0.1 + 0.01, atol=0.01)
    s = sl.at_storm("2025-02-05T20")
    assert s["wl_src"] == "harmonic" and s["wl_surge"] == 0.0
    lv = W.tide_levels(sl.model, "2001-01-01", "2002-01-01")
    assert abs(lv["MHWS"] - 0.45) < 0.02 and lv["HAT"] > lv["MHWS"] > lv["MLWS"] > lv["LAT"]
    assert abs(sl.msl(2005) - 0.01) < 0.01
    tt = np.arange(np.datetime64("2024-01-01T00", "m"), np.datetime64("2024-07-01T00", "m"), np.timedelta64(60, "m"))
    sl2 = W.StormLevels(tmp_path / "g", 106.54, -6.99, log=lambda *a: None, nodal=False, tide_series=(tt, _tide(tt)))
    assert "given" in sl2.tide_source and sl2.model.rms < 0.01
    chk = sl2.check()
    assert chk == {}                      # no day with both hourly and daily-max data in this set
    sp = W.station_spread(tmp_path / "g", hrs[:0].tolist() + [np.datetime64("2010-07-05T03", "h")], 7)
    assert abs(sp[9]["max_diff"] - 0.03) < 1e-6


def test_transfer_with_water_level():
    from swanagent import transfer as TR
    rng = np.random.default_rng(3)
    n = 40
    hs, tp, d = rng.uniform(3, 5, n), rng.uniform(9, 18, n), rng.uniform(160, 280, n)
    wl = rng.uniform(-0.6, 0.7, n)
    near = 0.4 * hs ** 0.9 * np.exp(0.12 * wl + rng.normal(0, 0.02, n))
    tr = TR.fit_transfer("P", hs, tp, d, near, wl=wl)
    assert tr.terms[-1] == "wl" and abs(tr.coef[-1] - 0.12) < 3 * tr.wl_se + 0.01
    assert abs(tr.wl_effect() - 100 * (np.exp(0.06) - 1)) < 2
    assert tr.predict(hs[:2], tp[:2], d[:2], wl[:2]).shape == (2,)
    with pytest.raises(ValueError, match="water level"):
        tr.predict(hs, tp, d)
    assert TR.fit_transfer("P", hs, tp, d, near).wl_effect() == 0.0


def test_level_response_from_pairs():
    from swanagent import transfer as TR
    rng = np.random.default_rng(5)
    n = 30
    hs, tp, d = rng.uniform(3, 5, n), rng.uniform(9, 18, n), rng.uniform(160, 280, n)
    msl = 0.4 * hs ** 0.9 * np.exp(rng.normal(0, 0.1, n))           # storm-to-storm scatter
    wl = rng.uniform(-0.2, 0.9, n)
    with_wl = msl * np.exp(0.02 * wl + rng.normal(0, 0.002, n))
    base = TR.fit_transfer("P", hs, tp, d, msl)
    lr = TR.level_response(base, wl, with_wl, msl)
    assert abs(lr.k - 0.02) < 0.01 and lr.n_pairs == n
    assert np.allclose(lr.predict(hs, tp, d, np.zeros(n)), base.predict(hs, tp, d))
    assert lr.sigma == base.sigma and "wl (paired)" in lr.terms
    assert lr.to_dict()["n_pairs"] == n
