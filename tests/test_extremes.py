"""Extreme-value statistics: fits recover known distributions, samples are built right.

Synthetic data only (no network, no SWAN). Needs scipy.
"""
import numpy as np
import pytest

pytest.importorskip("scipy")
from scipy import stats

from swanagent import extremes as EV


def test_gev_fit_recovers_parameters():
    xi, loc, scale = 0.1, 3.0, 0.5
    x = stats.genextreme.rvs(-xi, loc, scale, size=4000, random_state=3)
    for method in ("mle", "lmom"):
        p = EV.fit_gev(x, method)
        assert p[0] == pytest.approx(xi, abs=0.04)
        assert p[1] == pytest.approx(loc, abs=0.04)
        assert p[2] == pytest.approx(scale, abs=0.03)


def test_gev_level_matches_scipy():
    p = (-0.15, 3.0, 0.4)
    for T in (2, 10, 100):
        expect = stats.genextreme.ppf(np.exp(-1 / T), 0.15, 3.0, 0.4)
        assert EV.gev_level(p, T) == pytest.approx(expect, rel=1e-9)
    # Gumbel limit
    assert EV.gev_level((0.0, 3.0, 0.4), 100) == pytest.approx(stats.gumbel_r.ppf(np.exp(-0.01), 3.0, 0.4))


def test_gpd_fit_and_level():
    xi, scale = -0.1, 0.6
    y = stats.genpareto.rvs(xi, 0, scale, size=5000, random_state=4)
    p = EV.fit_gpd(y)
    assert p[0] == pytest.approx(xi, abs=0.04)
    assert p[1] == pytest.approx(scale, abs=0.04)
    # 3 storms/yr above u=2: the 1/(3T) exceedance quantile of the excess
    lev = EV.gpd_level((xi, scale), 2.0, 3.0, 50)
    assert lev == pytest.approx(2.0 + stats.genpareto.isf(1 / 150, xi, 0, scale), rel=1e-9)


def _synthetic(years=40, seed=5):
    rng = np.random.default_rng(seed)
    t = np.arange(np.datetime64("1980-01-01T00", "h"), np.datetime64(f"{1980 + years}-01-01T00", "h"))
    n = len(t)
    base = 1.5 + 0.3 * np.sin(2 * np.pi * np.arange(n) / 8766 * 1)
    x = base + 0.1 * rng.standard_normal(n)
    # storms: ~4/yr, 2-day bumps, Gumbel heights
    for k in rng.choice(n - 100, int(4 * years), replace=False):
        h = rng.gumbel(1.5, 0.5)
        x[k:k + 48] += h * np.exp(-0.5 * ((np.arange(48) - 24) / 8.0) ** 2)
    return t, x


def test_annual_maxima_and_peaks():
    t, x = _synthetic()
    yrs, am, idx = EV.annual_maxima(t, x)
    assert len(yrs) == 40 and np.all(am == x[idx])
    u, pk, years = EV.pot_sample(t, x, rate=3)
    assert years == pytest.approx(40, abs=0.05)
    assert len(pk) == 120 and np.all(x[pk] > u)
    # peaks are at least 48 h apart
    assert np.min(np.diff(t[pk]).astype(int)) > 48
    # an incomplete year is dropped
    x2 = x.copy(); x2[:5000] = np.nan
    yrs2, _, _ = EV.annual_maxima(t, x2)
    assert 1980 not in yrs2 and len(yrs2) == 39


def test_analyse_methods_agree_and_intervals_bracket(tmp_path):
    t, x = _synthetic()
    res = EV.analyse(t, x, periods=(1, 10, 50, 100), n_boot=200)
    g, p = res["gev"], res["gpd"]
    for r in (g, p):
        assert np.all(np.diff(r.levels) > 0)
        assert np.all(r.lower <= r.levels + 1e-9) and np.all(r.upper >= r.levels - 1e-9)
    # the two methods agree within their intervals at 10 and 50 years
    for T in (10, 50):
        assert abs(g.level(T) - p.level(T)) < max(g.upper[1] - g.lower[1], 0.3)
    txt = EV.to_text(res)
    assert "GEV" in txt and "GPD" in txt
    assert res["stability"] and all("xi" in s for s in res["stability"])
    pytest.importorskip("matplotlib")
    f = EV.return_level_plot(res, tmp_path / "rl.png", title="test")
    assert f.exists() and f.stat().st_size > 10000


def test_transfer_fit_recovers_known_relation():
    from swanagent import transfer as TR
    rng = np.random.default_rng(7)
    n = 40
    hs = rng.uniform(2.5, 5, n); tp = rng.uniform(10, 18, n); d = rng.uniform(150, 260, n)
    true = 0.5 * hs ** 0.9 * (tp / 14) ** 0.3 * np.exp(0.2 * np.cos(np.radians(d - 220)))
    near = true * np.exp(rng.normal(0, 0.05, n))
    tr = TR.fit_transfer("P", hs, tp, d, near)
    assert tr.terms == ("hs", "tp", "dir") and tr.r2 > 0.8
    assert 0.03 < tr.sigma < 0.08
    assert tr.coef[1] == pytest.approx(0.9, abs=0.15)
    assert np.allclose(tr.predict(hs, tp, d), true, rtol=0.08)
    # few storms: fewer terms
    assert TR.fit_transfer("P", hs[:8], tp[:8], d[:8], near[:8]).terms == ("hs",)


def test_select_storms_covers_top_and_directions():
    from swanagent import transfer as TR
    rng = np.random.default_rng(8)
    n = 300
    hs = rng.gumbel(3, 0.4, n); tp = rng.uniform(9, 18, n); d = rng.uniform(140, 290, n)
    sel = TR.select_storms(hs, tp, d, n_top=20, n_dir=8, n_mid=4)
    assert set(np.argsort(hs)[::-1][:20]) <= set(sel)
    assert 24 <= len(sel) <= 32 and len(set(sel)) == len(sel)
    bins = np.digitize(d[sel], [150, 195, 215, 235, 255, 300])
    assert len(set(bins)) >= 5
    # the old Pelabuhan Ratu bins still work when given
    sel2 = TR.select_storms(hs, tp, d, n_top=20, n_dir=8, n_mid=4, dir_bins=(150, 195, 215, 235, 255, 300))
    assert len(set(np.digitize(d[sel2], [150, 195, 215, 235, 255, 300]))) >= 5


def test_direction_bins_from_storms_and_across_north():
    from swanagent import transfer as TR
    rng = np.random.default_rng(11)
    d = rng.uniform(140, 290, 400)
    e = TR.direction_bins(d, 5)
    assert len(e) == 6 and e[0] < 140.5 and e[-1] > 289.5
    counts = np.histogram(d, e)[0]
    assert counts.min() >= 60                              # about equal storm counts
    # a north-facing coast: storms from 320 to 40 deg
    dn = (rng.uniform(-40, 40, 400)) % 360
    en = TR.direction_bins(dn, 4)
    assert np.all(np.diff(en) > 0) and en[-1] - en[0] < 90   # one contiguous sector, not 0-360
    hs = rng.gumbel(3, 0.4, 400); tp = rng.uniform(8, 14, 400)
    sel = TR.select_storms(hs, tp, dn, n_top=10, n_dir=8, n_mid=4)
    du = (dn[sel] - en[0]) % 360 + en[0]
    assert len(set(np.digitize(du, en[1:-1]))) == 4         # every bin got storms


def test_nearshore_extremes_scatter_raises_tail_and_brackets():
    from swanagent import transfer as TR
    rng = np.random.default_rng(9)
    t = np.sort(np.datetime64("1980-01-01T00", "h") + rng.integers(0, 40 * 8766, 600).astype("timedelta64[h]"))
    pred = 1.0 + rng.gumbel(0.3, 0.15, 600)
    r0 = TR.nearshore_extremes(t, pred, 0.0, 40.0, (1, 10, 100), n_rep=5, n_boot=100)
    r1 = TR.nearshore_extremes(t, pred, 0.12, 40.0, (1, 10, 100), n_rep=20, n_boot=100)
    for k in ("gev", "gpd"):
        assert r1[k].level(100) > r0[k].level(100)
        assert np.all(r1[k].lower <= r1[k].levels) and np.all(r1[k].upper >= r1[k].levels)
