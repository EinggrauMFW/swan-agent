"""Wave energy resource: power formulas, occurrence tables, statistics, SWAN states and maps."""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from swanagent import energy as EN
from swanagent import request as RQ
from swangen import generate

from test_nonstat_nesting import SKIP_SWAN

ROOT = Path(__file__).resolve().parents[1]


def jonswap(f, hs, tp, gamma=3.3):
    fp = 1 / tp
    s = np.where(f <= fp, 0.07, 0.09)
    e = f ** -5 * np.exp(-1.25 * (fp / f) ** 4) * gamma ** np.exp(-((f - fp) ** 2) / (2 * s ** 2 * fp ** 2))
    return e * (hs / 4) ** 2 / np.trapezoid(e, f)


def record(years=4, seed=1):
    t = np.arange(np.datetime64("2001-01-01T00", "h"), np.datetime64(f"{2001 + years}-01-01T00", "h"),
                  np.timedelta64(3, "h"))
    rng = np.random.default_rng(seed)
    mon = (t.astype("datetime64[M]").astype(int) % 12) + 1
    season = 1 + 0.4 * np.cos(2 * np.pi * (mon - 7) / 12)          # July most energetic
    hs = np.clip(season * (1.6 + 0.5 * rng.standard_normal(len(t))), 0.2, None)
    te = np.clip(9 + 1.5 * rng.standard_normal(len(t)), 4, None)
    dr = np.where(rng.random(len(t)) < 0.7, 200, 270) + 10 * rng.standard_normal(len(t))
    return t, hs, te, dr % 360


# ------------------------------------------------------------------ physics

def test_deep_water_power_coefficient():
    assert EN.DEEP_COEF == pytest.approx(0.4906, abs=1e-4)
    assert EN.power(2.0, 10.0) == pytest.approx(19.62, abs=0.01)
    # finite depth tends to deep water, and to the shallow-water celerity in shallow water
    assert EN.power(2.0, 10.0, 2000.0) == pytest.approx(EN.power(2.0, 10.0), rel=1e-6)
    assert EN.group_velocity(40.0, 2.0) == pytest.approx(np.sqrt(9.81 * 2.0), rel=0.01)


def test_wavenumber_solves_dispersion():
    T = np.array([4.0, 8.0, 14.0]); h = np.array([3.0, 15.0, 60.0])
    k = EN.wavenumber(T, h)
    assert np.allclose(9.81 * k * np.tanh(k * h), (2 * np.pi / T) ** 2, rtol=1e-10)


def test_spectrum_power_equals_hs_te_formula_in_deep_water():
    f = np.linspace(0.03, 1.0, 400)
    e = jonswap(f, 2.5, 12.0)
    r = EN.spectrum_power(f, e)
    assert r["hs"] == pytest.approx(2.5, rel=1e-3)
    assert r["omni"] == pytest.approx(EN.power(r["hs"], r["te"]), rel=1e-6)
    assert r["te"] == pytest.approx(0.90 * 12.0, rel=0.03)            # IEC alpha for gamma 3.3


def test_spectrum_power_2d_net_flux_and_direction():
    f = np.linspace(0.04, 0.6, 120)
    dirs = np.arange(0, 360, 10.0)
    spread = np.exp(-0.5 * (((dirs - 220 + 180) % 360 - 180) / 20.0) ** 2)
    spread /= spread.sum() * 10.0                                     # per degree
    e2 = jonswap(f, 2.0, 10.0)[:, None] * spread[None, :]
    r = EN.spectrum_power(f, e2, depth=None, dirs=dirs)
    assert r["dir"] == pytest.approx(220, abs=0.5)
    assert 0.9 * r["omni"] < r["net"] < r["omni"]                    # spreading lowers the net flux


def test_power_from_table_names():
    tab = {"Hsig": [2.0, 0.0], "Tm_10": [10.0, -9.0], "Depth": [5000.0, -1.0],
           "X-Transp": [1.5, -9.0], "Y-Transp": [0.0, -9.0]}
    p = EN.power_from_table(tab)
    assert p[0] == pytest.approx(19.62, abs=0.01) and np.isnan(p[1])
    net = EN.power_from_table(tab, "net")
    assert net[0] == pytest.approx(1025 * 9.81 * 1.5 / 1000) and np.isnan(net[1])
    var = {"HS": np.array([[2.0]]), "TMM10": np.array([[10.0]]), "DEP": np.array([[5000.0]])}
    assert EN.power_from_table(var)[0, 0] == pytest.approx(19.62, abs=0.01)


# ------------------------------------------------------------------ statistics

def test_analyse_record_consistency():
    t, hs, te, dr = record()
    res = EN.analyse(t, hs, te=te, direction=dr, site="test")
    p = EN.power(hs, te)
    assert res["mean_power_kw"] == pytest.approx(p.mean())
    occ = res["occurrence"]
    assert np.sum(occ["hours_per_year"]) == pytest.approx(8766, rel=0.01)
    assert np.sum(occ["energy_mwh_per_m_year"]) == pytest.approx(res["annual_energy_mwh_per_m"], rel=0.01)
    assert occ["outside_percent"] == 0
    months = [m["mean_kw"] for m in res["monthly"]]
    assert int(np.argmax(months)) == 6 and res["seasonal_mean_kw"]["JJA"] > res["seasonal_mean_kw"]["DJF"]
    assert res["directional"]["power_weighted_dir"] == pytest.approx(220, abs=25)
    assert sum(res["directional"]["energy_percent"]) == pytest.approx(100)
    ex = res["exceedance_power"]
    assert ex["percent"][0] == pytest.approx(100) and ex["percent"][-1] == pytest.approx(0)
    assert len(res["annual_mean_kw"]) == 4 and "trend_kw_per_decade" in res
    assert "mean wave power" in EN.to_text(res)


def test_analyse_from_tp_says_so():
    t, hs, te, _ = record(1)
    res = EN.analyse(t, hs, tp=te / 0.9)
    assert "0.90 x Tp" in res["te_source"]
    assert res["mean_power_kw"] == pytest.approx(EN.power(hs, te).mean(), rel=1e-9)


def test_device_yield_from_power_matrix():
    t, hs, te, _ = record(2)
    occ = EN.occurrence_table(hs, te, years=2 * 8760 / 8766)
    m = np.ones(np.shape(occ["hours_per_year"]))                    # 1 kW in every bin
    y = EN.device_yield(occ, m)
    assert y["mean_power_kw"] == pytest.approx(1.0, rel=0.01)
    # same matrix on its own bin centres, cut at Hs 2 m: only part of the time
    hc = 0.5 * (np.array(occ["hs_edges"][1:]) + occ["hs_edges"][:-1])
    tc = 0.5 * (np.array(occ["te_edges"][1:]) + occ["te_edges"][:-1])
    m2 = np.where(hc[:, None] < 2.0, 1.0, 0.0) * np.ones((1, len(tc)))
    y2 = EN.device_yield(occ, m2, matrix_hs=hc, matrix_te=tc)
    assert y2["mean_power_kw"] == pytest.approx(np.mean(hs < 2.0), abs=0.01)


def test_write_outputs(tmp_path):
    pytest.importorskip("matplotlib")
    t, hs, te, dr = record(2)
    res = EN.analyse(t, hs, te=te, tp=te / 0.9, direction=dr, site="test")
    files = {p.name for p in EN.write_outputs(res, tmp_path)}
    assert {"energy.json", "energy.md", "occurrence_hs_te.csv", "occurrence_hs_tp.csv",
            "occurrence_hs_te.png", "monthly_power.png", "exceedance.png", "power_rose.png"} <= files
    assert json.loads((tmp_path / "energy.json").read_text())["site"] == "test"


def test_load_record_joins_hourly_and_3hourly(tmp_path):
    lat = np.array([-7.0, -7.25]); lon = np.array([106.0, 106.25])
    for y in (2001, 2002):
        th = np.arange(np.datetime64(f"{y}-01-01T00", "h"), np.datetime64(f"{y + 1}-01-01T00", "h"))
        hs = np.full((len(th), 2, 2), 1.5, np.float32); hs[:, 0, 0] = np.nan    # land cell
        (tmp_path / "a").mkdir(exist_ok=True); (tmp_path / "b").mkdir(exist_ok=True)
        np.savez(tmp_path / "a" / f"era5_{y}.npz", time=th, lat=lat, lon=lon, hs=hs)
        t3 = th[::3]
        np.savez(tmp_path / "b" / f"era5_{y}.npz", time=t3, lat=lat, lon=lon,
                 te=np.full((len(t3), 2, 2), 8.0, np.float32))
    t, x, cell = EN.load_record([tmp_path / "a", tmp_path / "b"], 106.0, -7.0, ("hs", "te"))
    assert len(t) == (8760 + 8760) // 3
    assert cell != (-7.0, 106.0) and np.all(x["hs"] == 1.5) and np.all(x["te"] == 8.0)


# ------------------------------------------------------------------ SWAN states and maps

def test_select_states_cover_energy_and_assign_everything():
    t, hs, te, dr = record()
    sel = EN.select_states(hs, te, dr, coverage=0.95, max_states=200)
    assert sel["coverage"] >= 0.95
    assert sel["assign"].min() >= 0 and sel["assign"].max() < len(sel["states"])
    assert sum(s["energy_share"] for s in sel["states"]) == pytest.approx(sel["coverage"])
    capped = EN.select_states(hs, te, dr, coverage=1.0, max_states=10)
    assert len(capped["states"]) == 10


def test_weighted_maps_reproduce_offshore_record():
    t, hs, te, dr = record()
    p = EN.power(hs, te)
    sel = EN.select_states(hs, te, dr, p)
    sp_off = np.array([EN.power(s["hs"], s["te"]) for s in sel["states"]])
    # a 'map' of 3 cells: unit transfer, half, and dry
    fields = np.stack([sp_off, 0.5 * sp_off, np.full_like(sp_off, np.nan)], axis=1)
    wm = EN.weighted_maps(fields, p, sel["assign"], sp_off, t)
    assert wm["year"][0] == pytest.approx(p.mean())
    assert wm["year"][1] == pytest.approx(0.5 * p.mean())
    assert np.isnan(wm["year"][2])
    mon = (t.astype("datetime64[M]").astype(int) % 12) + 1
    assert wm["Jul"][0] == pytest.approx(p[mon == 7].mean())
    assert wm["DJF"][0] == pytest.approx(p[np.isin(mon, (12, 1, 2))].mean())


def test_request_energy_adds_tmm10_and_transp(tmp_path):
    req = {"name": "e", "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
           "bathymetry": {"depth": 10.0}, "waves": {"hs": 1.0, "tp": 8.0, "dir": 270.0},
           "points": [{"name": "P", "x": 1000, "y": 500}], "map": True, "energy": True}
    spec, _ = RQ.build(copy.deepcopy(req), tmp_path / "a")
    qs = [r["table"]["quantities"] for o in spec["outputs"] for r in o["requests"] if "table" in r]
    assert qs and all("TMM10" in q and "TRANSP" in q for q in qs)
    swn, _ = generate(spec)
    assert "TRANSP" in swn.upper()
    req.pop("energy")
    spec, _ = RQ.build(req, tmp_path / "b")
    qs = [r["table"]["quantities"] for o in spec["outputs"] for r in o["requests"] if "table" in r]
    assert not any("TRANSP" in q for q in qs)


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_transp_matches_spectrum_power(tmp_path):
    """SWAN's TRANSP (times rho g) equals the net flux integrated from its own spectrum."""
    from swan_runner import parse_spec
    from swanagent.pipeline import run_request
    from swanagent.plots import load_run
    req = {"name": "en", "domain": {"origin": [0, 0], "length": [4000, 2000], "resolution": 100},
           "bathymetry": {"slope": {"start": 20, "end": 5, "axis": "x"}},
           "waves": {"hs": 2.0, "tp": 10.0, "dir": 250.0, "spread": 25.0},
           "physics": "propagation", "points": [{"name": "P1", "x": 2000, "y": 1000}],
           "map": False, "energy": True, "spectra": "2d"}
    f = tmp_path / "en.yaml"; f.write_text(yaml.safe_dump(req))
    out = run_request(f, tmp_path / "run")
    assert out.status in ("PASS", "WARN")
    run = load_run(tmp_path / "run")
    pt = run.points[0]
    spc = parse_spec(next((tmp_path / "run").glob("*_pts.spc")))
    dens = np.asarray(spc["spectra"][0][0]["density"])
    r = EN.spectrum_power(spc["freq"], dens, float(pt.var["DEP"][0, 0]), spc["dirs"])
    assert EN.power_from_table(pt.var, "net")[0, 0] == pytest.approx(r["net"], rel=0.01)
    assert EN.power_from_table(pt.var)[0, 0] == pytest.approx(r["omni"], rel=0.08)


def test_offshore_stops_before_it_writes_anything_for_an_unsafe_point_name(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import wave_energy as WE
    t, hs, te, dr = record(1)
    rec = tmp_path / "rec"; rec.mkdir()
    np.savez(rec / "era5_2001.npz", time=t, lat=np.array([0.0]), lon=np.array([0.0]),
             hs=hs[:, None, None], te=te[:, None, None], dir=dr[:, None, None])
    (tmp_path / "t.yaml").write_text(yaml.safe_dump({"nests": [{"points": [{"name": "../.."}]}]}))
    out = tmp_path / "energy"
    with pytest.raises(SystemExit, match="point name"):
        WE.main(["offshore", str(rec), "--lon", "0", "--lat", "0",
                 "--template", str(tmp_path / "t.yaml"), "-o", str(out)])
    assert not out.exists()


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_wave_energy_script_end_to_end(tmp_path):
    """offshore -> SWAN states -> maps on a small cartesian beach."""
    pytest.importorskip("matplotlib")
    t, hs, te, dr = record(2)
    rec = tmp_path / "rec"; rec.mkdir()
    for y in (2001, 2002):
        sel = t.astype("datetime64[Y]").astype(int) + 1970 == y
        np.savez(rec / f"era5_{y}.npz", time=t[sel], lat=np.array([0.0]), lon=np.array([0.0]),
                 hs=hs[sel, None, None], te=te[sel, None, None], dir=dr[sel, None, None])
    tmpl = {"name": "beach", "domain": {"origin": [0, 0], "length": [3000, 1500], "resolution": 100},
            "bathymetry": {"slope": {"start": 30, "end": 2, "axis": "x"}},
            "waves": {"hs": 1, "tp": 10, "dir": 270, "sides": "auto"}, "physics": "propagation",
            "points": [{"name": "OFF", "x": 300, "y": 750}, {"name": "NEAR", "x": 2600, "y": 750}],
            "map": True}
    (tmp_path / "t.yaml").write_text(yaml.safe_dump(tmpl))
    work = tmp_path / "energy"
    script = str(ROOT / "scripts" / "wave_energy.py")
    subprocess.run([sys.executable, script, "offshore", str(rec), "--lon", "0", "--lat", "0",
                    "--template", str(tmp_path / "t.yaml"), "--max-states", "4", "-o", str(work)], check=True)
    reqs = [l for l in (work / "requests.txt").read_text().splitlines() if l and not l.startswith("#")]
    assert len(reqs) == 4
    subprocess.run([sys.executable, "-m", "swanagent", "batch", str(work / "requests.txt"),
                    "-o", str(work / "out")], check=True)
    subprocess.run([sys.executable, script, "maps", str(work), "-o", str(work / "results")], check=True)
    s = json.loads((work / "results" / "energy_maps.json").read_text())
    assert s["states_run"] == 4 and set(s["points"]) == {"OFF", "NEAR"}
    assert s["points"]["NEAR"]["mean_power_kw"] < s["points"]["OFF"]["mean_power_kw"]
    assert (work / "results" / "power_map_year_main_map.png").exists()
    curve = tmp_path / "curve.csv"
    curve.write_text("freqs_hz,capture_width_m\n0.01,1\n2,1\n", encoding="utf-8")
    point = work / "results" / "points" / "NEAR"
    subprocess.run([sys.executable, script, "yield", str(point), "--capture-curve", str(curve),
                    "--axis-deg", "270", "-o", str(work / "device")], check=True)
    device = json.loads((work / "device" / "wec_yield.json").read_text(encoding="utf-8"))
    assert device["net_aep_mwh"] > 0 and device["interannual"]["n_years"] == 2
    assert len(device["states"]) == 4


def test_iec_parameters_1d_and_2d_spectra():
    f = np.linspace(0.04, 0.5, 200)
    fp = 0.1  # Tp = 10 s
    sigma = np.where(f <= fp, 0.07, 0.09)
    S1d = (f ** -5) * np.exp(-1.25 * (fp / f) ** 4) * (3.3 ** np.exp(-0.5 * ((f - fp) / (sigma * fp)) ** 2))
    m0 = np.trapezoid(S1d, f) if hasattr(np, "trapezoid") else np.trapz(S1d, f)
    S1d = S1d * ((2.0 / 4.0) ** 2 / m0)  # Hs = 2.0 m
    p1 = EN.iec_parameters(f, S1d)
    assert p1["hm0_m"] == pytest.approx(2.0, abs=0.02)
    assert 8.0 < p1["te_s"] < 10.0
    assert 0.15 < p1["eps0"] < 0.6
    assert p1["J_kw_m"] > 10.0

    # 2D unidirectional spectrum from 210 deg -> directionality_coeff near 1.0
    dirs = np.arange(0.0, 360.0, 10.0)
    w = np.exp(-0.5 * (((dirs - 210.0 + 180.0) % 360.0 - 180.0) / 15.0) ** 2)
    w = w / (w.sum() * 10.0)
    S2d = S1d[:, None] * w[None, :]
    p2 = EN.iec_parameters(f, S2d, dirs_deg=dirs)
    assert p2["directionality_coeff"] > 0.90
    assert abs(((p2["theta_j_max_deg"] - 210.0 + 180.0) % 360.0) - 180.0) <= 10.0


def test_variability_persistence_and_wec_yield_cli(tmp_path):
    t, hs, te, dr = record(3)
    res = EN.analyse(t, hs, te=te, direction=dr)
    assert "seasonal_variability_index" in res and res["seasonal_variability_index"] >= 0
    assert "iec_directionality" in res
    assert 0.0 < res["iec_directionality"]["directionality_coeff"] <= 1.0

    p = EN.power(hs, te)
    pers = EN.power_persistence(t, p, cut_in_kw_m=5.0)
    assert 0.0 <= pers["pct_above_cut_in"] <= 100.0
    assert pers["hours_per_yr_above"] >= 0.0

    ej = tmp_path / "energy.json"
    ej.write_text(json.dumps(res, default=float), encoding="utf-8")
    pm = tmp_path / "wec.yaml"
    pm.write_text(yaml.safe_dump({
        "name": "DemoWEC-500",
        "source": "Synthetic test matrix",
        "rated_power_kw": 500.0,
        "capture_width_m": 20.0,
        "hs_centres": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5],
        "te_centres": [5.0, 7.0, 9.0, 11.0, 13.0],
        "power_kw": [
            [0, 10, 20, 20, 10],
            [20, 60, 100, 90, 60],
            [50, 150, 240, 220, 150],
            [100, 280, 400, 380, 280],
            [150, 380, 480, 460, 350],
            [200, 450, 500, 500, 420],
            [200, 450, 500, 500, 420],
        ],
    }), encoding="utf-8")

    sys.path.insert(0, str(ROOT / "scripts"))
    import wave_energy as WE
    out_dir = tmp_path / "yield_out"
    rc = WE.main(["yield", str(ej), "--matrix", str(pm), "--availability", "0.95", "-o", str(out_dir)])
    assert rc == 0
    ydata = json.loads((out_dir / "wec_yield.json").read_text(encoding="utf-8"))
    assert ydata["device"] == "DemoWEC-500"
    assert ydata["net_aep_mwh"] > 0
    assert 0 < ydata["capacity_factor_pct"] <= 100.0
    assert ydata["capture_width_ratio"] is not None
    assert (out_dir / "wec_yield.md").exists()


# ------------------------------------------------------------------ gaps in Tp

GOLDEN = ROOT / "tests" / "fixtures" / "energy_analyse_gapless.json"


def gapless_record():
    """A year and a bit of 3-hourly samples with no gaps and no random numbers."""
    t = np.arange(np.datetime64("2001-01-01T00", "h"), np.datetime64("2002-03-01T00", "h"), np.timedelta64(3, "h"))
    i = np.arange(len(t))
    hs = 1.8 + 0.9 * np.sin(i / 37.0) + 0.3 * np.cos(i / 5.0)
    te = 9.0 + 2.0 * np.sin(i / 53.0)
    return t, hs, te, te / 0.88 + 0.5 * np.cos(i / 11.0), (210 + 40 * np.sin(i / 29.0)) % 360


def assert_same(new, old, where="res"):
    if isinstance(old, dict):
        assert new.keys() == old.keys(), where
        for k in old:
            assert_same(new[k], old[k], f"{where}.{k}")
    elif isinstance(old, list):
        assert len(new) == len(old), where
        for i, v in enumerate(old):
            assert_same(new[i], v, f"{where}[{i}]")
    elif isinstance(old, float):
        assert new == pytest.approx(old, rel=1e-12, abs=1e-12, nan_ok=True), where
    else:
        assert new == old, where


def test_analyse_without_gaps_is_unchanged():
    """The fixture holds the result analyse() gave at 65208c2, before Tp gaps were handled."""
    t, hs, te, tp, dr = gapless_record()
    res = json.loads(json.dumps(EN.analyse(t, hs, te=te, tp=tp, direction=dr, site="golden"), default=float))
    assert_same(res, json.loads(GOLDEN.read_text(encoding="utf-8")))


def test_analyse_keeps_hours_without_tp(tmp_path):
    t, hs, te, tp, dr = gapless_record()
    gap = tp.copy(); gap[t >= np.datetime64("2001-11-18T00", "h")] = np.nan
    have = np.isfinite(gap)
    full = EN.analyse(t, hs, te=te, direction=dr)
    res = EN.analyse(t, hs, te=te, tp=gap, direction=dr)
    for k in ("n", "start", "end", "years", "mean_power_kw", "annual_energy_mwh_per_m", "mean_hs", "mean_te",
              "annual_mean_kw", "monthly", "seasonal_mean_kw", "occurrence", "exceedance_power", "directional"):
        assert_same(res[k], full[k], k)
    # only the Tp results use fewer samples, and they say how many
    assert res["n_without_tp"] == int((~have).sum()) > 0
    assert res["mean_tp"] == pytest.approx(gap[have].mean())
    assert np.sum(res["occurrence_hs_tp"]["hours_per_year"]) == pytest.approx(8766)
    note = f"{int((~have).sum())} of {len(t)} samples have no Tp"
    assert note in EN.to_text(res)
    EN.write_outputs(res, tmp_path, plots=False)
    assert note in (tmp_path / "energy.md").read_text(encoding="utf-8")
    # no Tp at all: no Tp table, the rest as without tp
    none = EN.analyse(t, hs, te=te, tp=np.full(len(t), np.nan), direction=dr)
    assert "occurrence_hs_tp" not in none and "mean_tp" not in none
    assert none["n"] == len(t) == none["n_without_tp"]


def test_analyse_from_tp_still_drops_hours_without_tp():
    t, hs, te, tp, _ = gapless_record()
    gap = tp.copy(); gap[:100] = np.nan
    res = EN.analyse(t, hs, tp=gap)
    assert res["n"] == len(t) - 100 and "n_without_tp" not in res


# ------------------------------------------------------------------ dry output points

def fake_maps_run(tmp_path, monkeypatch, points, template_extra=None, args=("--no-plot",), nested=False):
    """A states folder with two finished state runs and no SWAN. ``points`` maps a name to the
    Hs ratio near/offshore in each state. None: dry by depth (NaN, as load_run gives SWAN's
    exception values). 0: wet but no waves reach it (Hs 0, no period)."""
    from types import SimpleNamespace as NS
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import wave_energy as WE
    work = tmp_path / "energy"; work.mkdir()
    states = [{"name": f"e{k:03d}", "hs": hs, "te": 9.0, "dir": 200.0, "p_off": float(EN.power(hs, 9.0))}
              for k, hs in enumerate((1.0, 2.0))]
    t = np.arange(np.datetime64("2001-01-01T00", "h"), np.datetime64("2002-01-01T00", "h"), np.timedelta64(3, "h"))
    assign = np.arange(len(t)) % 2
    hs = np.where(assign == 0, 1.0, 2.0)
    np.savez(work / "states.npz", time=t, hs=hs, te=np.full(len(t), 9.0), dir=np.full(len(t), 200.0),
             p=EN.power(hs, 9.0), assign=assign)
    (work / "states.json").write_text(json.dumps({"site": "fake", "record": [str(t[0]), str(t[-1])],
                                                  "coverage": 1.0, "wind": False, "states": states}))
    for s in states:
        rd = work / "out" / s["name"]; rd.mkdir(parents=True)
        (rd / "outcome.json").write_text(json.dumps({"status": "PASS"}))
        (work / f"{s['name']}.yaml").write_text(yaml.safe_dump({"name": s["name"], **(template_extra or {})}))

    class Map:
        name, var, x, y = "MAP", {"HS": np.array([[1.0]]), "TMM10": np.array([[9.0]]), "DEP": np.array([[20.0]])}, \
            np.array([0.0]), np.array([0.0])

        def __getitem__(self, key):
            return self.var[key]

    def grids(rd):
        k = int(rd.name[1:])
        near = [points[n][k] for n in points]
        var = {"HS": np.array([[np.nan if r is None else r * states[k]["hs"] for r in near]]),
               "TMM10": np.array([[9.0 if r else np.nan for r in near]]),
               "DEP": np.array([[np.nan if r is None else 20.0 for r in near]])}
        outer = NS(name="PTS", names=list(points), xy=np.zeros((len(points), 2)), var=var)
        runs = [("main", NS(maps=[Map()], spherical=False, points=[outer]))]
        if nested:
            finer = NS(name="BUOYS", names=list(points), xy=outer.xy + 1, var=dict(var, DEP=var["DEP"] / 2))
            runs.append(("inner", NS(maps=[], spherical=False, points=[finer])))
        return runs

    monkeypatch.setattr(WE, "_grids", grids)
    monkeypatch.setattr(WE, "_plot_maps", lambda *a, **k: None)
    out = tmp_path / "results"
    rc = WE.main(["maps", str(work), *args, "-o", str(out)])
    return rc, out, json.loads((out / "energy_maps.json").read_text(encoding="utf-8")), len(t)


def test_maps_reports_dry_points_and_finishes(tmp_path, monkeypatch, capsys):
    rc, out, s, n = fake_maps_run(tmp_path, monkeypatch,
                                  {"WET": (0.5, 0.5), "DRY": (None, None), "HALF": (None, 0.5)})
    text = capsys.readouterr().out
    assert rc == 0
    assert set(s["points"]) == {"WET", "HALF"} and not (out / "points" / "DRY").exists()
    assert s["dry_points"] == {"DRY": {"xy": [0.0, 0.0], "dropped_hours": n * 3}}
    assert (s["points"]["WET"]["dropped_hours"], s["points"]["HALF"]["dropped_hours"]) == (0, n // 2 * 3)
    # HALF is wet with state 1 (offshore Hs 2) only: its figures cover those hours alone
    half = s["points"]["HALF"]
    assert half["mean_power_kw"] == pytest.approx(float(EN.power(1.0, 9.0, 20.0)), rel=1e-6)
    assert half["annual_energy_mwh_per_m"] == pytest.approx(half["mean_power_kw"] * 8.766)
    assert half["depth_m"] == 20.0 and half["hours_without_waves"] == 0
    md = (out / "energy_points.md").read_text(encoding="utf-8")
    assert "mean power, P / offshore and annual energy are too high as whole-year values" in md
    for doc in (text, md):
        assert "DRY: dry in every sea state" in doc
        assert f"HALF: dry in {n // 2 * 3} of {n * 3} record hours" in doc
        assert "WET: dry" not in doc


def test_maps_with_every_point_dry_still_writes_the_maps(tmp_path, monkeypatch):
    rc, out, s, _ = fake_maps_run(tmp_path, monkeypatch, {"A": (None, None), "B": (None, None)})
    assert rc == 0 and s["points"] == {} and set(s["dry_points"]) == {"A", "B"}
    assert (out / "power_maps_main_map.npz").exists() and s["grids"]["main:MAP"]["max_mean_kw"] > 0


def test_maps_counts_hours_without_waves_as_zero(tmp_path, monkeypatch, capsys):
    rc, out, s, n = fake_maps_run(tmp_path, monkeypatch, {"LEE": (0.5, 0)})
    point = s["points"]["LEE"]
    mean = float(EN.power(0.5, 9.0, 20.0)) / 2                       # waves in every other sample only
    assert rc == 0 and s["dry_points"] == {}
    assert point["mean_power_kw"] == pytest.approx(mean, rel=1e-6)
    assert point["annual_energy_mwh_per_m"] == pytest.approx(mean * 8.766, rel=1e-6)
    assert point["mean_hs"] == pytest.approx(0.25) and point["mean_te"] == pytest.approx(9.0)
    assert (point["dropped_hours"], point["hours_without_waves"]) == (0, n // 2 * 3)
    assert all(v == pytest.approx(mean, rel=0.01) for v in point["seasonal_mean_kw"].values())
    res = json.loads((out / "points" / "LEE" / "energy.json").read_text(encoding="utf-8"))
    assert all(src["grid"] == "main" and src["set"] == "PTS" for src in res["spectrum_sources"].values())
    jpd = np.loadtxt(out / "points/LEE/sam_jpd_hs_te.csv", delimiter=",", skiprows=3)
    assert jpd[0, 1] == pytest.approx(50)
    assert res["n"] == n and res["n_without_waves"] == n // 2 and res["step_h"] == 3
    occ = res["occurrence"]
    assert np.sum(occ["hours_per_year"]) == pytest.approx(8766 / 2)
    assert np.sum(occ["energy_mwh_per_m_year"]) == pytest.approx(res["annual_energy_mwh_per_m"])
    text = capsys.readouterr().out
    assert f"LEE: no waves reach it in {n // 2 * 3} of {n * 3} record hours" in text and "dry" not in text
    assert f"{n // 2} of {n} samples have no waves" in (out / "points" / "LEE" / "energy.txt").read_text()
    z = np.load(out / "points" / "LEE" / "transfer.npz")
    assert (z["hs"] == 0).sum() == n // 2 and np.isnan(z["te"]).sum() == n // 2
    assert not z["dry"].any() and not z["state_dry"].any()


def test_maps_with_a_wet_point_that_never_gets_waves(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    rc, out, s, n = fake_maps_run(tmp_path, monkeypatch, {"LEE": (0, 0)}, args=())
    point = s["points"]["LEE"]
    assert rc == 0 and s["dry_points"] == {} and point["hours_without_waves"] == n * 3
    assert point["mean_power_kw"] == 0 and point["mean_hs"] == 0 and np.isnan(point["mean_te"])
    assert (out / "points" / "LEE" / "monthly_power.png").exists()


def test_maps_rerun_removes_the_folder_of_a_point_that_is_now_dry(tmp_path, monkeypatch):
    stale = tmp_path / "results" / "points" / "DRY"
    stale.mkdir(parents=True); (stale / "transfer.npz").write_bytes(b"old")
    fake_maps_run(tmp_path, monkeypatch, {"DRY": (None, None)})
    assert not stale.exists()


def test_maps_without_the_state_request_files_has_no_datum(tmp_path, monkeypatch, capsys):
    real = Path.read_text

    def gone(self, *a, **k):
        if self.name == "e000.yaml":
            raise FileNotFoundError(self)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", gone)
    rc, _, s, _ = fake_maps_run(tmp_path, monkeypatch, {"WET": (0.5, 0.5)}, {"datum": "LAT"})
    assert rc == 0 and s["standards_meta"]["datum"] == "unspecified"
    assert "e000.yaml is missing: vertical datum left unspecified" in capsys.readouterr().out


# ------------------------------------------------------------------ vertical datum

@pytest.mark.parametrize("template, datum", [({"datum": "LAT"}, "LAT"), ({}, "unspecified"),
                                             ({"datum": "unknown"}, "unspecified")])
def test_maps_writes_the_template_datum(tmp_path, monkeypatch, template, datum):
    _, out, s, _ = fake_maps_run(tmp_path, monkeypatch, {"WET": (0.5, 0.5)}, template)
    point = json.loads((out / "points" / "WET" / "energy.json").read_text(encoding="utf-8"))
    for sm in (s["standards_meta"], point["standards_meta"]):
        assert sm["datum"] == datum
        assert sm["provenance"]["datum"]["source"] == ("unknown" if datum == "unspecified" else "user")


def test_maps_datum_keeps_verification_and_bathymetry_datum(tmp_path, monkeypatch):
    _, _, s, _ = fake_maps_run(tmp_path, monkeypatch, {"WET": (0.5, 0.5)},
                               {"datum": "MSL", "datum_verified": True,
                                "bathymetry": {"depth": 10, "datum": "LAT"}})
    sm = s["standards_meta"]
    assert sm["datum"] == "MSL" and sm["provenance"]["datum"]["verified"] is True
    assert sm["provenance"]["bathymetry_datum"]["value"] == "LAT"
    assert sm["datum_alignment"]["status"] == "unresolved" and any("MSL vs LAT" in c for c in sm["caveats"])


def test_analyse_at_depth_does_not_claim_msl():
    t, hs, te, _ = record(1)
    assert EN.analyse(t, hs, te=te, depth=20.0)["standards_meta"]["datum"] == "unspecified"
    assert EN.analyse(t, hs, te=te)["standards_meta"]["datum"] == "deep water"


@pytest.mark.parametrize("bad", ["", "  ", ".", "..", "../..", "a/b", "a\\b", "C:swanfix_nosuch",
                                 "/swanfix_nosuch", "A.", "A ", "a?b", "NUL", "good"])
def test_maps_stops_before_it_touches_anything_for_an_unsafe_point_name(tmp_path, monkeypatch, bad):
    out = tmp_path / "results"
    kept = [tmp_path / "keep.txt", out / "keep.txt", out / "points" / "GOOD" / "energy.json"]
    for f in kept:
        f.parent.mkdir(parents=True, exist_ok=True); f.write_text("keep")
    with pytest.raises(SystemExit, match="point name"):           # a message: exit code 1
        fake_maps_run(tmp_path, monkeypatch, {"GOOD": (0.5, 0.5), bad: (None, None)})
    assert all(f.read_text() == "keep" for f in kept)
    assert (tmp_path / "energy" / "states.json").exists()
    assert sorted(p for p in out.rglob("*") if p.is_file()) == sorted(kept[1:])


@pytest.mark.parametrize("request_points", [
    {"points": [{"name": "A"}, {"name": "A"}]},
    {"points": [{"name": "A "}]},
    {"points": [{"name": str(Path("C:/swanfix_nosuch"))}]},
    {"points": [{"name": "A"}], "nests": [{"points": [{"name": "a"}]}]}])
def test_maps_checks_the_point_names_as_the_request_writes_them(tmp_path, monkeypatch, request_points):
    with pytest.raises(SystemExit, match="point name"):
        fake_maps_run(tmp_path, monkeypatch, {"A": (0.5, 0.5)}, template_extra=request_points)
    assert not (tmp_path / "results").exists()


def test_maps_keeps_working_for_unusual_but_safe_point_names(tmp_path, monkeypatch):
    names = ["Buoy 1.5 m", "R\u00edo-Grande_2", "PTS#1", ".hidden", "(north)", "A"]
    rc, out, s, _ = fake_maps_run(
        tmp_path, monkeypatch, {nm: (0.5, 0.5) for nm in names},
        template_extra={"points": [{"name": nm} for nm in names], "nests": [{"points": [{"name": "A"}]}]})
    assert rc == 0 and set(s["points"]) == set(names)
    assert all((out / "points" / nm / "transfer.npz").exists() for nm in names)


def test_only_a_real_point_folder_is_ever_deleted(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import wave_energy as WE
    points = tmp_path / "results" / "points"
    (points / "OLD").mkdir(parents=True); (points / "GOOD").mkdir()
    other = tmp_path / "other"; other.mkdir(); (other / "file").write_text("keep")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(other), str(points / "LINK"))
    else:
        (points / "LINK").symlink_to(other, target_is_directory=True)
    for nm in ("", ".", "..", "../..", "LINK", str(other), "MISSING"):
        WE._remove_point_folder(points, nm)
    assert (other / "file").read_text() == "keep"
    assert (points / "GOOD").is_dir() and (points / "LINK").exists()
    WE._remove_point_folder(points, "OLD")
    assert not (points / "OLD").exists()


def test_maps_records_winning_grid(tmp_path, monkeypatch):
    _, out, _, _ = fake_maps_run(tmp_path, monkeypatch, {"A": (.5, .5)}, nested=True)
    data = json.loads((out / "points/A/energy.json").read_text(encoding="utf-8"))
    assert data["depth_m"] == 10
    assert data["spectrum_sources"]["e000"] == {
        "grid": "inner", "set": "BUOYS", "xy": [1, 1], "spherical": False}
