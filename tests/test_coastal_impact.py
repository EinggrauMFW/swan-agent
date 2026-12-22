"""Longshore transport (swanagent.sediment) and run-up / overtopping (swanagent.overtopping)."""
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from swanagent import overtopping as OT
from swanagent import sediment as SD

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- breaking

def test_breaking_normal_incidence_hits_breaker_index():
    hb, db, ab = SD.breaking_waves(2.0, 10.0, 0.0, 20.0)
    assert hb[()] == pytest.approx(SD.GAMMA_B * db[()], rel=1e-3)
    assert ab[()] == pytest.approx(0.0)
    # Komar & Gaughan (1972): Hb = 0.39 g^0.2 (T H0^2)^0.4 for deep-water H0 (here H0 ~ Hs at 20 m)
    h0 = OT.deshoal(2.0, 10.0, 20.0)
    komar = 0.39 * 9.81 ** 0.2 * (10.0 * h0 ** 2) ** 0.4
    assert hb[()] == pytest.approx(komar, rel=0.15)


def test_refraction_turns_waves_towards_the_normal_and_keeps_sign():
    hb, db, ab = SD.breaking_waves([1.5, 1.5], [9.0, 9.0], [30.0, -30.0], [10.0, 10.0])
    assert 0 < ab[0] < 30 and -30 < ab[1] < 0
    assert ab[0] == pytest.approx(-ab[1])
    # Snell: sin(a)/c constant
    c0, _ = SD._celerity(9.0, 10.0)
    cb, _ = SD._celerity(9.0, db[0])
    assert math.sin(math.radians(ab[0])) / cb == pytest.approx(math.sin(math.radians(30)) / c0, rel=1e-3)


def test_offshore_going_waves_give_nothing():
    hb, _, _ = SD.breaking_waves(2.0, 10.0, 120.0, 10.0)
    assert hb[()] == 0


# --------------------------------------------------------------------------- transport formulas

def test_cerc_coefficient():
    # K rho sqrt(g) / (16 sqrt(gamma) (rho_s - rho)(1 - n)) with K 0.39, gamma 0.78
    coef = 0.39 * 1025 * math.sqrt(9.81) / (16 * math.sqrt(0.78) * (2650 - 1025) * 0.6)
    assert SD.cerc(1.0, 45.0)[()] == pytest.approx(coef, rel=1e-9)
    assert SD.cerc(2.0, 10.0)[()] == pytest.approx(coef * 2 ** 2.5 * math.sin(math.radians(20)), rel=1e-9)
    assert SD.cerc(1.0, -45.0)[()] == pytest.approx(-coef)


def test_kamphuis_formula():
    q = SD.kamphuis(1.2, 10.0, 8.0, slope=0.05, d50_mm=0.3)[()]
    ref = 2.27 / (1625 * 0.6) * 1.2 ** 2 * 10 ** 1.5 * 0.05 ** 0.75 * 0.0003 ** -0.25 * math.sin(math.radians(16)) ** 0.6
    assert q == pytest.approx(ref, rel=1e-9)
    # coarser sand and gentler beach -> less transport
    assert SD.kamphuis(1.2, 10, 8, slope=0.02, d50_mm=1.0)[()] < q


def test_transport_direction_convention():
    # coast facing south (normal 180); stations numbered towards the east. An observer on the
    # beach looks south: east is on the left, so stations run to the LEFT -> sign -1.
    st = [SD.Station("A", 0.0, -0.01, 0.0, 0.0, 0.0, 180.0, 10, 1000), SD.Station("B", 0.01, -0.01, 0.01, 0.0, 1000.0, 180.0, 10, 1000)]
    sign = SD.station_sign(st)
    assert list(sign) == [-1.0, -1.0]
    # waves from the south-west (210) push sand to the east = towards higher stations: positive
    tr = SD.transport(1.5, 10.0, 210.0, 10.0, 180.0, sign=sign[0])
    assert tr["cerc"][()] > 0 and tr["kamphuis"][()] > 0
    tr = SD.transport(1.5, 10.0, 150.0, 10.0, 180.0, sign=sign[0])
    assert tr["cerc"][()] < 0


def test_annual_rates_and_shoreline_change():
    t = np.arange(np.datetime64("2001-01-01T00"), np.datetime64("2003-01-01T00"), np.timedelta64(3, "h"))
    q = np.where(np.arange(len(t)) % 2 == 0, 0.02, -0.01)
    r = SD.annual_rates(t, q)
    years = len(t) * 3 / 8766
    assert r["positive"] == pytest.approx(0.02 * 3 * 3600 * (len(t) // 2) / years, rel=1e-6)
    assert r["net"] == pytest.approx(r["positive"] + r["negative"])
    assert r["gross"] > abs(r["net"])
    assert sum(r["monthly_net"]) == pytest.approx(r["net"], rel=1e-6)
    sc = SD.shoreline_change([0, 1000, 2000], [0, 50_000, 100_000], dc=8.0, berm=2.0)
    assert np.allclose(sc["rate"], -5.0)                 # 50 m3/m/yr over a 10 m active height
    hot = SD.hotspots(["A", "B", "C"], sc["x_mid"], sc["rate"], 1.0)
    assert len(hot) == 2 and hot[0]["kind"] == "erosion"


def test_closure_depth_hallermeier():
    hs = np.r_[np.full(1000, 1.0), np.full(10, 3.0)]
    cd = SD.closure_depth(hs, te=np.full(len(hs), 12.0), hours_per_year=8766 * 5 / 1010)
    assert cd["He"] == pytest.approx(3.0)
    assert cd["Dc"] == pytest.approx(2.28 * 3 - 68.5 * 9 / (9.81 * 144))


def test_shore_stations_on_a_straight_coast():
    lon = np.linspace(0, 0.1, 101); lat = np.linspace(-0.05, 0.02, 71)
    LON, LAT = np.meshgrid(lon, lat)
    elev = LAT * 111_000 * 0.01          # 1:100 slope, shoreline at lat 0, sea to the south
    st = SD.shore_stations(lon, lat, elev, box=(0, -0.05, 0.1, 0.02), spacing=2000, ref_depth=10)
    assert len(st) >= 4
    for s in st:
        assert s.normal == pytest.approx(180, abs=3)
        assert s.depth == pytest.approx(10, abs=0.6)
        assert s.distance == pytest.approx(1000, abs=60)
    assert np.all(np.diff([s.chainage for s in st]) > 0)


# --------------------------------------------------------------------------- overtopping

def test_rubble_mound_overtopping_by_hand():
    hm0, rc, gf, gb, gc = 2.2, 1.9, 0.45, 0.7, 3.0
    ref = 0.09 * math.exp(-(1.5 * rc / (hm0 * gf * gb)) ** 1.3) * math.sqrt(9.81 * hm0 ** 3)
    ref *= min(1, 3.06 * math.exp(-1.5 * gc / hm0))
    assert OT.q_rubble_mound(hm0, rc, gf, gb, gc) == pytest.approx(ref, rel=1e-9)
    assert OT.q_rubble_mound(hm0, rc, gf, gb, gc, "design") > OT.q_rubble_mound(hm0, rc, gf, gb, gc)
    assert OT.q_rubble_mound(hm0, rc + 1, gf, gb) < OT.q_rubble_mound(hm0, rc, gf, gb)


def test_smooth_slope_and_vertical_wall():
    # zero freeboard: breaking-wave branch 0.023/sqrt(tan a) * xi, capped by 0.09
    hm0, tm, tan_a = 1.0, 6.0, 1 / 3
    xi = OT.iribarren(tan_a, hm0, tm)
    q = OT.q_slope(hm0, tm, tan_a, 0.0)
    assert q == pytest.approx(min(0.023 / math.sqrt(tan_a) * xi, 0.09) * math.sqrt(9.81), rel=1e-9)
    assert OT.q_vertical(1.0, 0.0) == pytest.approx(0.047 * math.sqrt(9.81))
    assert OT.gamma_beta(30, "rubble_mound") == pytest.approx(1 - 0.0063 * 30)


def test_runup_eurotop():
    ru, xi = OT.runup(1.0, 6.0, 1 / 4)
    assert ru == pytest.approx(min(1.65 * xi, 4 - 1.5 / math.sqrt(xi)))
    ru, xi = OT.runup(1.0, 6.0, 1 / 6)                  # breaking branch
    assert ru == pytest.approx(1.65 * xi)
    ru_d, _ = OT.runup(1.0, 6.0, 1 / 6, approach="design")
    assert ru_d == pytest.approx(1.75 * xi)


def test_design_runup_cap_is_1_07():
    # EurOtop 2018 eq. 5.5: the non-breaking maximum of the design approach is 1.07 times the mean one
    ru, xi = OT.runup(1.0, 12.0, 1 / 2, gbeta=0.9)
    ru_d, _ = OT.runup(1.0, 12.0, 1 / 2, gbeta=0.9, approach="design")
    assert 1.65 * xi > 4 - 1.5 / math.sqrt(xi)                 # the maximum governs
    assert ru == pytest.approx(0.9 * (4 - 1.5 / math.sqrt(xi)))
    assert ru_d == pytest.approx(1.07 * ru)


def test_oblique_runup_factor_differs_from_overtopping():
    # EurOtop 2018 eq. 5.28 (run-up, 0.0022) and eq. 5.29 (overtopping, 0.0033), smooth slopes
    assert OT.gamma_beta(40, "slope_runup") == pytest.approx(1 - 0.0022 * 40)
    assert OT.gamma_beta(85, "slope_runup") == pytest.approx(0.824)
    assert OT.gamma_beta(40, "slope") == pytest.approx(1 - 0.0033 * 40)
    s = {"name": "S", "type": "slope", "toe": -5.0, "crest": 6.0, "slope": 6, "at_toe": True}
    waves = {"levels": [{"T": 100, "hs": 2.0}], "tp": 8.0}
    r0 = OT.assess_structure(dict(s, beta=0), waves, {"msl": 0.0})["rows"][0]
    r = OT.assess_structure(dict(s, beta=40), waves, {"msl": 0.0})["rows"][0]
    assert r["ru2"] / r0["ru2"] == pytest.approx(1 - 0.0022 * 40)
    assert r["ru2_design"] / r0["ru2_design"] == pytest.approx(1 - 0.0022 * 40)
    assert r["gamma_beta"] == pytest.approx(1 - 0.0033 * 40)   # overtopping keeps its own factor
    assert r["gamma_beta_runup"] == pytest.approx(1 - 0.0022 * 40)
    # rubble mounds: eq. 6.9 for both
    r = OT.assess_structure(dict(s, type="rubble_mound", slope=1.5, beta=40), waves, {"msl": 0.0})["rows"][0]
    assert r["gamma_beta_runup"] == r["gamma_beta"] == pytest.approx(1 - 0.0063 * 40)


def test_stockdon():
    r = OT.stockdon(1.5, 10.0, 0.08)                  # deep-water input
    L0 = 9.81 * 100 / (2 * math.pi); hl = math.sqrt(1.5 * L0)
    assert r["R2"] == pytest.approx(1.1 * (0.35 * 0.08 * hl + math.sqrt(1.5 * L0 * (0.563 * 0.08 ** 2 + 0.004)) / 2))
    r = OT.stockdon(1.5, 10.0, 0.01)                  # dissipative
    assert r["dissipative"] and r["R2"] == pytest.approx(0.043 * hl)


def test_people_limit():
    assert OT.people_limit(1.0) == pytest.approx(10)
    assert OT.people_limit(2.0) == pytest.approx(1)
    assert OT.people_limit(3.0) == pytest.approx(0.3)
    assert OT.people_limit(0.3) == float("inf")


def test_overtopping_cli_on_the_example(tmp_path):
    cfg = ROOT / "examples" / "pelabuhanratu_structures.yaml"
    out_new = tmp_path / "new"
    out_old = tmp_path / "old"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "coastal_impact.py"), "overtopping", str(cfg),
                        "-o", str(out_new), "--no-plot"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    res = json.loads((out_new / "overtopping.json").read_text())
    assert res["legacy"] is False
    bw = res["structures"][0]
    assert bw["type"] == "rubble_mound" and "crest" in bw["estimated"]
    assert "foreshore_slope" in bw["estimated"]
    assert bw["toe_method"] == "goda"
    q = [row["q_design_l"] for row in bw["rows"] if row["level"] == "MHWS"]
    assert q == sorted(q)                              # rises with the return period
    assert bw["rows"][0]["checks"]["breakwater_no_damage"]["required_crest_m"] is not None
    md = (out_new / "overtopping.md").read_text()
    assert "Guessed" in md and "Crest sensitivity" in md and "Required crest" in md

    r_old = subprocess.run([sys.executable, str(ROOT / "scripts" / "coastal_impact.py"), "overtopping", str(cfg),
                            "--legacy", "-o", str(out_old), "--no-plot"], capture_output=True, text=True)
    assert r_old.returncode == 0, r_old.stderr
    res_old = json.loads((out_old / "overtopping.json").read_text())
    assert res_old["legacy"] is True
    assert res_old["structures"][0]["toe_method"] == "legacy_0.55"


def test_eurotop_vertical_all_regimes():
    # 1. No influencing foreshore: Eq. 7.1 (mean) & Eq. 7.2 (design)
    qm, im = OT.q_vertical_eurotop(2.0, 8.0, 2.0, 20.0, foreshore=False, approach="mean")
    qd, id_ = OT.q_vertical_eurotop(2.0, 8.0, 2.0, 20.0, foreshore=False, approach="design")
    assert im["eq"] == "Eq. 7.1" and id_["eq"] == "Eq. 7.2"
    assert qm == pytest.approx(0.047 * math.exp(-((2.35 * 1.0) ** 1.3)) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert qd == pytest.approx(0.054 * math.exp(-((2.12 * 1.0) ** 1.3)) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert OT.q_vertical(2.0, 2.0, approach="design") == pytest.approx(qd, rel=1e-9)

    # 2. Influencing foreshore, non-impulsive (h^2/(Hm0 Lm-1,0) > 0.23): Eq. 7.5 & Eq. 7.6
    # Tm-1,0 = 6.0 -> L0 = 56.21 m; h = 8.0, Hm0 = 2.0 -> h^2/(Hm0 L0) = 64/112.4 = 0.569 > 0.23
    qm, im = OT.q_vertical_eurotop(2.0, 6.0, 2.5, 8.0, foreshore=True, approach="mean")
    qd, id_ = OT.q_vertical_eurotop(2.0, 6.0, 2.5, 8.0, foreshore=True, approach="design")
    assert im["regime"] == "non_impulsive" and im["impulsive_param"] > 0.23
    assert im["eq"] == "Eq. 7.5" and id_["eq"] == "Eq. 7.6"
    assert qm == pytest.approx(0.05 * math.exp(-2.78 * 1.25) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert qd == pytest.approx(0.062 * math.exp(-2.61 * 1.25) * math.sqrt(9.81 * 8.0), rel=1e-9)

    # 3. Influencing foreshore, impulsive (h^2/(Hm0 Lm-1,0) <= 0.23): Eqs. 7.7/7.9 (low) & 7.8/7.10 (high)
    # Tm-1,0 = 10.0 -> L0 = 156.13 m; h = 4.0, Hm0 = 2.0 -> param = 16/312.26 = 0.051 <= 0.23
    l0 = 9.81 * 100.0 / (2 * math.pi)
    imp_scale = math.sqrt(l0 / 4.0)
    # Low freeboard Rc/Hm0 = 1.0 < 1.35
    qm_lo, im_lo = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 4.0, approach="mean")
    qd_lo, id_lo = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 4.0, approach="design")
    assert im_lo["eq"] == "Eq. 7.7" and id_lo["eq"] == "Eq. 7.9"
    assert qm_lo == pytest.approx(0.011 * imp_scale * math.exp(-2.2 * 1.0) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert qd_lo == pytest.approx(0.0155 * imp_scale * math.exp(-2.2 * 1.0) * math.sqrt(9.81 * 8.0), rel=1e-9)
    # High freeboard Rc/Hm0 = 2.0 >= 1.35
    qm_hi, im_hi = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, approach="mean")
    qd_hi, id_hi = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, approach="design")
    assert im_hi["eq"] == "Eq. 7.8" and id_hi["eq"] == "Eq. 7.10"
    assert qm_hi == pytest.approx(0.0014 * imp_scale * (2.0 ** -3) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert qd_hi == pytest.approx(0.0020 * imp_scale * (2.0 ** -3) * math.sqrt(9.81 * 8.0), rel=1e-9)


def test_eurotop_vertical_composite_batter_and_oblique():
    l0 = 9.81 * 100.0 / (2 * math.pi)
    imp_scale = math.sqrt(l0 / 5.0)
    # Composite mound d = 2.0 < 0.6 * 5.0 = 3.0 -> d/h = 0.4; param = (2/2)*(5/l0) = 0.032 <= 0.65
    qm_c_lo, im_c_lo = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 5.0, d_mound=2.0, approach="mean")
    qd_c_lo, id_c_lo = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 5.0, d_mound=2.0, approach="design")
    assert im_c_lo["regime"] == "composite_impulsive" and im_c_lo["eq"] == "Eq. 7.15"
    assert qm_c_lo == pytest.approx(1.3 * math.sqrt(0.4) * 0.011 * imp_scale * math.exp(-2.2) * math.sqrt(9.81 * 8.0), rel=1e-9)
    assert qd_c_lo == pytest.approx(1.3 * math.sqrt(0.4) * 0.0155 * imp_scale * math.exp(-2.2) * math.sqrt(9.81 * 8.0), rel=1e-9)

    qm_c_hi, im_c_hi = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 5.0, d_mound=2.0, approach="mean")
    assert im_c_hi["eq"] == "Eq. 7.14"
    assert qm_c_hi == pytest.approx(1.3 * math.sqrt(0.4) * 0.0014 * imp_scale * (2.0 ** -3) * math.sqrt(9.81 * 8.0), rel=1e-9)

    # Mound with d >= 0.6*h has no significant influence (Eq. 7.3) -> plain vertical
    _, info_nomound = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 5.0, d_mound=3.5, approach="mean")
    assert info_nomound["regime"] == "impulsive" and info_nomound["eq"] == "Eq. 7.8"

    # Battered wall under impulsive conditions: Eq. 7.11 (10:1 -> 1.3x, 5:1 -> 1.9x)
    q0, _ = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, approach="mean")
    q10, i10 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, batter="10:1", approach="mean")
    q5, i5 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, batter="5:1", approach="mean")
    assert q10 == pytest.approx(1.3 * q0, rel=1e-9) and "Eq. 7.11" in i10["eq"]
    assert q5 == pytest.approx(1.9 * q0, rel=1e-9) and "Eq. 7.11" in i5["eq"]

    # Oblique non-impulsive: Eq. 7.16 + Eq. 7.17
    assert OT.gamma_beta(20, "vertical") == pytest.approx(1.0 - 0.0062 * 20)
    assert OT.gamma_beta(60, "vertical") == pytest.approx(0.72)
    q_ni_30, i_ni_30 = OT.q_vertical_eurotop(2.0, 6.0, 2.5, 8.0, beta=30.0, approach="mean")
    gb30 = 1.0 - 0.0062 * 30.0
    assert i_ni_30["eq"] == "Eq. 7.16, Eq. 7.17"
    assert q_ni_30 == pytest.approx(0.05 * math.exp(-2.78 * 1.25 / gb30) * math.sqrt(9.81 * 8.0), rel=1e-9)

    # Oblique impulsive: Eq. 7.18 (15 deg), Eq. 7.19 (30 deg), Eq. 7.20 (design)
    q_imp0, _ = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=0.0, approach="mean")
    q_imp15, i15 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=15.0, approach="mean")
    q_imp30, i30 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=30.0, approach="mean")
    imp_p = 16.0 / (2.0 * l0)
    k15 = min(1.0, max(0.375 * (imp_p * 2.0) ** -0.46, math.exp(-0.267 * 2.0)))
    k30 = min(1.0, max(0.0454 * (imp_p * 2.0) ** -0.96, math.exp(-0.495 * 2.0)))
    assert q_imp15 == pytest.approx(q_imp0 * k15, rel=1e-9) and "Eq. 7.18" in i15["eq"]
    assert q_imp30 == pytest.approx(q_imp0 * k30, rel=1e-9) and "Eq. 7.19" in i30["eq"]
    qd_imp0, _ = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=0.0, approach="design")
    qd_imp15, id15 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=15.0, approach="design")
    qd_imp30, id30 = OT.q_vertical_eurotop(2.0, 10.0, 4.0, 4.0, beta=30.0, approach="design")
    assert qd_imp15 == pytest.approx(qd_imp0, rel=1e-9) and "Eq. 7.20" in id15["eq"]
    assert qd_imp30 == pytest.approx(qd_imp0 * k15, rel=1e-9) and "Eq. 7.20" in id30["eq"]
    # Eqs. 7.18-7.19 are given for 1.35 <= Rc/Hm0 <= 4; outside that the result says so
    assert "extrapolated" not in i15["eq"]
    _, i_low = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 4.0, beta=15.0, approach="mean")
    assert "k_beta extrapolated" in i_low["eq"]
    _, i_60 = OT.q_vertical_eurotop(2.0, 10.0, 2.0, 4.0, beta=60.0, approach="mean")
    assert "extrapolated" not in i_60["eq"]


def test_goda_and_swan_toe_and_legacy():
    # Goda Eq. 3.30
    l0 = 9.81 * 100.0 / (2 * math.pi)
    hb = OT.goda_hb(4.0, l0, slope=0.02)
    ref_hb = 0.17 * l0 * (1.0 - math.exp(-1.5 * math.pi * (4.0 / l0) * (1.0 + 15.0 * (0.02 ** (4.0 / 3.0)))))
    assert hb == pytest.approx(ref_hb, rel=1e-9)

    # Goda Eqs. 3.31-3.34: shallow surf zone breaking caps a large wave
    hm0_toe, limited, meta = OT.goda_hm0_toe(4.0, 10.0, 20.0, 3.0, foreshore_slope=0.02)
    assert limited is True and hm0_toe < 3.0 and meta["beta0"] is not None
    # Deep toe (h / L0 >= 0.2): pure shoaling, not depth-limited
    hm0_deep, lim_deep, meta_deep = OT.goda_hm0_toe(2.0, 5.0, 30.0, 15.0, foreshore_slope=0.02)
    assert lim_deep is False and meta_deep["beta0"] is None
    assert hm0_deep == pytest.approx(meta_deep["h_shoal"], rel=1e-9)

    # assess_structure: vertical wall new vs legacy, and toe_method="swan"
    s_vert = {"name": "Seawall", "type": "vertical", "crest": 3.5, "toe": -3.0, "limits": ["buildings"]}
    wv = {"point": "P1", "depth": 12.0, "tp": 10.0, "levels": [{"T": 100.0, "hs": 3.0}]}
    levels = {"SWL": 1.0}
    res_new = OT.assess_structure(s_vert, wv, levels, legacy=False)
    row_new = res_new["rows"][0]
    assert row_new["ru2"] is None
    assert row_new["q_design_l"] is not None and row_new["q_design_l"] > row_new["q_mean_l"]
    assert res_new["toe_method"] == "goda"
    assert "foreshore_slope" in res_new["estimated"]
    req_c = row_new["checks"]["buildings"]["required_crest_m"]
    assert req_c is not None
    # Verify bisection solution meets the limit
    q_at_req, _ = OT.q_vertical_eurotop(row_new["hm0"], row_new["tm10"], req_c - 1.0, 4.0, approach="design")
    assert q_at_req * 1000.0 == pytest.approx(1.0, rel=1e-3)
    # Markdown renders "-" for Ru2% when None
    md = OT.to_markdown({"site": "Test", "water_levels": levels, "structures": [{**res_new, "waves": {**wv, "method": "given", "tp_source": "given"}}]})
    assert "| - |" in md

    # Legacy mode restores 0.55*h cap, 1.8*Hm0 Ru2%, and Eq. 7.1-only (q_design_l is None)
    res_leg = OT.assess_structure(s_vert, wv, levels, legacy=True)
    row_leg = res_leg["rows"][0]
    assert row_leg["hm0"] == pytest.approx(0.55 * 4.0, rel=1e-9)
    assert row_leg["depth_limited"] is True
    assert row_leg["ru2"] == pytest.approx(1.8 * row_leg["hm0"], rel=1e-9)
    assert row_leg["q_design_l"] is None
    assert res_leg["toe_method"] == "legacy_0.55"

    # SWAN directly at toe: no shoaling or 0.55 cap
    s_swan = {"name": "Seawall", "type": "vertical", "crest": 3.5, "toe": -3.0, "toe_method": "swan"}
    res_swan = OT.assess_structure(s_swan, wv, levels, legacy=False)
    assert res_swan["toe_method"] == "swan"
    assert res_swan["rows"][0]["hm0"] == pytest.approx(3.0)
    assert res_swan["rows"][0]["depth_limited"] is False


def test_toe_waves_are_depth_limited_without_a_deeper_point():
    """Without a design-point depth (or with one shallower than the toe), the Hs given is taken
    at the toe and Goda's surf-zone limit still applies (review of PR 48: a 4 m wave used to
    pass a 2 m deep toe unchanged, labelled "swan")."""
    s = {"name": "Wall", "type": "vertical", "crest": 3.0, "toe": -1.0}
    levels = {"SWL": 1.0}                                    # toe depth 2 m
    for depth in (None, 1.5):
        wv = {"point": "P", "depth": depth, "tp": 10.0, "levels": [{"T": 100.0, "hs": 4.0}]}
        res = OT.assess_structure(s, wv, levels)
        row = res["rows"][0]
        assert res["toe_method"] == "goda"
        assert row["depth_limited"] is True
        assert row["hm0"] < 0.8 * 2.0
        if depth is None:
            assert "waves.depth" in res["estimated"]
    # small waves at a deep toe are not changed by the limit
    wv = {"point": "P", "depth": None, "tp": 8.0, "levels": [{"T": 1.0, "hs": 0.5}]}
    row = OT.assess_structure({**s, "toe": -9.0}, wv, levels)["rows"][0]
    assert row["hm0"] == pytest.approx(0.5, rel=1e-6) and row["depth_limited"] is False


def test_batter_factor_held_beyond_five_to_one():
    """Eq. 7.11 gives x1.3 for 10:1 and x1.9 for 5:1 walls; flatter batters are not extrapolated."""
    assert OT._batter_factor_impulsive(OT._parse_batter("10:1")) == pytest.approx(1.3)
    assert OT._batter_factor_impulsive(OT._parse_batter("5:1")) == pytest.approx(1.9)
    assert OT._batter_factor_impulsive(OT._parse_batter("3:1")) == pytest.approx(1.9)
    q51, _ = OT.q_vertical_eurotop(2.0, 8.0, 1.0, 4.0, batter="5:1")
    q31, info = OT.q_vertical_eurotop(2.0, 8.0, 1.0, 4.0, batter="3:1")
    assert info["regime"] == "impulsive"
    assert q31 == pytest.approx(q51) and "held at 1.9" in info["eq"]


def test_shore_stations_min_distance_keeps_points_off_the_shore():
    lon = np.linspace(0, 0.1, 101); lat = np.linspace(-0.05, 0.02, 71)
    LON, LAT = np.meshgrid(lon, lat)
    elev = LAT * 111_000 * 0.01
    st = SD.shore_stations(lon, lat, elev, box=(0, -0.05, 0.1, 0.02), spacing=2000, ref_depth=10,
                           min_distance=1500)
    assert st and all(s.distance >= 1500 and s.depth > 10 for s in st)
    assert all("minimum distance" in s.notes[0] for s in st)


def test_birkemeier_closure_and_dean_profile():
    rng = np.random.default_rng(3)
    hs = rng.weibull(1.8, size=5000) * 1.5
    tp = np.full_like(hs, 10.0)
    cd = SD.closure_depth(hs, tp=tp)
    assert cd["Dc_birkemeier"] < cd["Dc_hallermeier"]
    assert cd["Dc_birkemeier_simple"] == pytest.approx(1.57 * cd["He"])

    prof = SD.dean_profile(0.3, cd["Dc"])
    assert 0.08 < prof["dean_A"] < 0.20
    assert prof["active_width_m"] > 100.0
    assert prof["depth_m"][-1] == pytest.approx(cd["Dc"], abs=0.05)


def test_equilibrium_shoreline_orientation():
    # Waves tightly clustered around 210 deg -> stable equilibrium normal should be ~210 deg
    rng = np.random.default_rng(4)
    n = 400
    hs = rng.uniform(1.0, 2.5, size=n)
    tp = np.full(n, 10.0)
    dr = (210.0 + rng.normal(0.0, 8.0, size=n)) % 360.0
    eq = SD.equilibrium_orientation(hs, tp, dr, depth=10.0, current_normal=195.0)
    assert eq["equilibrium_normal_deg"] == pytest.approx(210.0, abs=3.0)
    assert eq["offset_from_current_deg"] == pytest.approx(15.0, abs=3.0)


def test_equilibrium_orientation_lists_only_real_balance_points():
    """Bearings no wave reaches have zero drift, but they are not balance points."""
    rng = np.random.default_rng(4)
    dr = (210.0 + rng.normal(0.0, 8.0, size=400)) % 360.0
    eq = SD.equilibrium_orientation(rng.uniform(1.0, 2.5, 400), np.full(400, 10.0), dr, depth=10.0)
    assert sum(q == 0 for q in eq["curve"]["q_net_m3_yr"]) > 20                 # the shadow side
    assert [r["stability"] for r in eq["roots"]] == ["stable"]
    # two swells 120 deg apart: a stable shoreline for each and an unstable one between them
    dr2 = np.r_[np.full(200, 150.0), np.full(200, 270.0)]
    eq = SD.equilibrium_orientation(np.full(400, 2.0), np.full(400, 10.0), dr2, depth=10.0)
    st = [(r["stability"], r["normal_deg"]) for r in eq["roots"]]
    assert [s for s, _ in st] == ["stable", "unstable", "stable"], st
    assert st[1][1] == pytest.approx(210.0, abs=2.0)


def test_storm_erosion_kriebel_dean_and_cli(tmp_path):
    e_short = SD.storm_erosion_kriebel_dean(3.5, 11.0, surge=1.0, duration_h=6.0, d50_mm=0.3)
    e_long = SD.storm_erosion_kriebel_dean(3.5, 11.0, surge=1.0, duration_h=36.0, d50_mm=0.3)
    assert 0.0 < e_short["r_max_m"] < e_long["r_max_m"] <= e_long["r_inf_m"]
    assert e_long["eroded_volume_m3_per_m"] > e_short["eroded_volume_m3_per_m"]

    scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import coastal_impact as CI
    out = tmp_path / "morph"
    rc = CI.main([
        "morphology", "--d50", "0.3", "--he", "3.2", "--te", "10.0",
        "--storm-hs", "3.5", "--surge", "1.0", "--duration-h", "18", "-o", str(out),
    ])
    assert rc == 0
    assert (out / "morphology.json").exists()
    assert (out / "morphology.md").exists()


def test_stations_cli_keeps_the_station_file_longshore_reads(tmp_path):
    pytest.importorskip("matplotlib")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import coastal_impact as CI

    # 1:100 beach, 200 m cells, sea to the south, shoreline half way up the grid
    y = np.arange(40) * 200.0
    rows = [" ".join([f"{(v - 4000.0) * 0.01:.3f}"] * 60) for v in y[::-1]]
    asc = tmp_path / "bathy.asc"
    asc.write_text("ncols 60\nnrows 40\nxllcorner 0\nyllcorner 0\ncellsize 200\nNODATA_value -9999\n"
                   + "\n".join(rows) + "\n", encoding="utf-8")
    out = tmp_path / "coast"
    CI.main(["stations", "--bathy", str(asc), "--cartesian", "--box", "0", "0", "11800", "7800",
             "--spacing", "2000", "-o", str(out)])
    assert (out / "stations.png").exists()
    meta = json.loads((out / "stations.json").read_text(encoding="utf-8"))
    assert len(meta["stations"]) >= 3 and {"name", "sign", "normal"} <= set(meta["stations"][0])
