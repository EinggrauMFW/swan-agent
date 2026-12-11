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
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "coastal_impact.py"), "overtopping", str(cfg),
                        "-o", str(tmp_path), "--no-plot"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    res = json.loads((tmp_path / "overtopping.json").read_text())
    bw = res["structures"][0]
    assert bw["type"] == "rubble_mound" and "crest" in bw["estimated"]
    q = [row["q_design_l"] for row in bw["rows"] if row["level"] == "MHWS"]
    assert q == sorted(q)                              # rises with the return period
    md = (tmp_path / "overtopping.md").read_text()
    assert "Guessed" in md and "Crest sensitivity" in md


def test_shore_stations_min_distance_keeps_points_off_the_shore():
    lon = np.linspace(0, 0.1, 101); lat = np.linspace(-0.05, 0.02, 71)
    LON, LAT = np.meshgrid(lon, lat)
    elev = LAT * 111_000 * 0.01
    st = SD.shore_stations(lon, lat, elev, box=(0, -0.05, 0.1, 0.02), spacing=2000, ref_depth=10,
                           min_distance=1500)
    assert st and all(s.distance >= 1500 and s.depth > 10 for s in st)
    assert all("minimum distance" in s.notes[0] for s in st)
