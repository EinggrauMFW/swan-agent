"""Tests for frequency- and direction-dependent obstacle transmission (TRANS1D / TRANS2D)."""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
import pytest

from swanagent import plots, request as RQ
from swanagent.paths import swan_exe
from swancheck import coastal as CO
from swancheck.checks import FAIL, PASS, WARN, check_run
from swancheck.parsers import parse_spc, parse_swn, parse_table
from swancheck.spectra import hs_tm01
from swangen import Generator, SpecError, generate
from swangen.generator import resolve_obstacle_transmission, spectral_grid_bins


def _have_swan() -> bool:
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()


def _base_spec(*, spectrum: dict | None = None, set_cfg: dict | None = None) -> dict:
    return {
        "project": {"name": "OBSTTEST", "nr": "T1"},
        "set": set_cfg or {"convention": "nautical"},
        "mode": {"nonstationary": False, "dim": 2},
        "grid": {
            "type": "regular",
            "origin": [0, 0],
            "length": [2000, 1000],
            "cells": [40, 20],
            "spectrum": spectrum or {"circle": True, "mdc": 12, "flow": 0.04, "fhigh": 0.5, "msc": 10},
        },
        "inputs": [{
            "quantity": "bottom",
            "grid": {"origin": [0, 0], "cells": [40, 20], "spacing": [50, 50]},
            "read": {"file": "bot.bot"},
        }],
        "boundary": {"sides": [{"side": "W", "shape": "jonswap", "hs": 2.0, "tp": 10, "dir": 270}]},
        "physics": {"gen": {"generation": 3}, "switch_off": ["quadrupl"]},
        "compute": {},
    }


def _write_fake_map_run(folder: Path, swn_text: str, hs_grid: np.ndarray) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "case.swn").write_text(swn_text, encoding="utf-8")
    ny, nx = hs_grid.shape
    xs = np.linspace(50, 950, nx)
    ys = np.linspace(50, 950, ny)
    lines = [
        "% Run:C1   Table:COMPGRID   SWAN version:41.51AB",
        "%           Xp            Yp           Hsig          Dir",
    ]
    for j in range(ny):
        for i in range(nx):
            lines.append(f" {xs[i]:12.3f} {ys[j]:12.3f} {hs_grid[j, i]:12.5f} {270.0:12.3f}")
    (folder / "case_map.tab").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ swangen
def test_swangen_trans1d_direct_wrapping_and_order():
    spec = _base_spec(spectrum={"circle": True, "mdc": 12, "flow": 0.03, "fhigh": 1.0, "msc": 37})
    coefs = [round(0.1 + 0.8 * (1.0 - k / 37), 3) for k in range(38)]
    spec["physics"]["obstacles"] = [{
        "comment": "obstacle bw1",
        "transmission": {"trans1d": coefs},
        "reflection": {"coef": 0.3, "diffuse": 2},
        "line": [[1000, 200], [1000, 800]],
    }]
    txt, _ = generate(spec)
    lines = txt.splitlines()
    assert all(len(ln) <= 180 for ln in lines)

    swn_path_line = " ".join(lines)
    assert "OBST" in swn_path_line
    # Ordering in SWAN 41.51: TRANS1D -> REFL -> LINE
    i_t = swn_path_line.index("TRANS1D")
    i_r = swn_path_line.index("REFL")
    i_l = swn_path_line.index("LINE")
    assert i_t < i_r < i_l
    assert "RDIFF 2" in swn_path_line

    # Verify _logical_lines + parse_swn round-trips wrapped lines cleanly
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "run.swn"
        p.write_text(txt, encoding="utf-8")
        swn = parse_swn(p)
        assert len(swn.obstacles) == 1
        ob = swn.obstacles[0]
        assert ob["name"] == "bw1"
        assert ob["trans_mode"] == "trans1d"
        assert ob["trans"] is None
        assert len(ob["trans_values"]) == 38
        assert ob["refl"] == pytest.approx(0.3)


def test_swangen_trans1d_tables_and_inferred_msc():
    # msc omitted: SWAN computes NINT(log(1.0/0.03)/log(1.1)) = 37 -> 38 freqs
    spec = _base_spec(spectrum={"circle": True, "mdc": 12, "flow": 0.03, "fhigh": 1.0})
    freqs, dirs, is_sec = spectral_grid_bins(spec)
    assert not is_sec and freqs is not None and len(freqs) == 38 and len(dirs) == 12

    # Unsorted periods table -> 1/T ascending in frequency
    spec["physics"]["obstacles"] = [{
        "transmission": {"trans1d": {"periods": [5.0, 20.0], "values": [0.2, 0.8]}},
        "line": [[1000, 200], [1000, 800]],
    }]
    kind, vals, mx = resolve_obstacle_transmission(spec["physics"]["obstacles"][0]["transmission"], spec)
    assert kind == "trans1d" and len(vals) == 38
    assert vals[0] == pytest.approx(0.8)    # 0.03 Hz -> period > 20 s clamped to 0.8
    assert vals[-1] == pytest.approx(0.2)   # 1.0 Hz -> period < 5 s clamped to 0.2
    assert mx == pytest.approx(0.8)

    # Pair list & row-dict table forms
    kind2, vals2, _ = resolve_obstacle_transmission({"trans1d": [[0.2, 0.2], [0.05, 0.8]]}, spec)
    kind3, vals3, _ = resolve_obstacle_transmission(
        {"trans1d": {"table": [{"period": 5.0, "kt": 0.2}, {"period": 20.0, "kt": 0.8}]}}, spec
    )
    assert kind2 == "trans1d" and len(vals2) == 38
    assert vals3 == pytest.approx(vals)


def test_swangen_trans2d_circle_and_sector_conventions():
    # CIRCLE: mdc=4 -> cdirs=[45, 135, 225, 315], NAUTICAL -> ndirs=[225, 135, 45, 315]
    spec = _base_spec(
        spectrum={"circle": True, "mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 1},
        set_cfg={"convention": "nautical", "nor": 90.0},
    )
    freqs, dirs, is_sec = spectral_grid_bins(spec)
    assert not is_sec
    assert list(freqs) == pytest.approx([0.1, 0.2])
    assert list(dirs) == pytest.approx([225.0, 135.0, 45.0, 315.0])

    # Interpolated directional peak at nautical 225 deg must land on row 0 (dirs[0] == 225)
    kind, mat, mx = resolve_obstacle_transmission({
        "trans2d": {
            "dirs": [45.0, 135.0, 225.0, 315.0],
            "freqs": [0.1, 0.2],
            "values": [
                [0.1, 0.1],   # 45
                [0.2, 0.2],   # 135
                [0.9, 0.8],   # 225 -> should map to row 0
                [0.3, 0.3],   # 315
            ],
        }
    }, spec)
    assert kind == "trans2d" and mx == pytest.approx(0.9)
    assert mat[0] == pytest.approx([0.9, 0.8])
    assert mat[1] == pytest.approx([0.2, 0.2])
    assert mat[2] == pytest.approx([0.1, 0.1])
    assert mat[3] == pytest.approx([0.3, 0.3])

    # SECTOR [240, 300] with mdc=4 has mdc + 1 = 5 direction rows
    spec_sec = _base_spec(spectrum={"sector": [240, 300], "mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 1})
    _, sec_dirs, is_sec2 = spectral_grid_bins(spec_sec)
    assert is_sec2 and len(sec_dirs) == 5
    assert list(sec_dirs) == pytest.approx([300.0, 285.0, 270.0, 255.0, 240.0])

    with pytest.raises(SpecError, match="expected 5 direction rows, got 4"):
        resolve_obstacle_transmission({"trans2d": [[0.5, 0.5]] * 4}, spec_sec)
    flat_spec = _base_spec(spectrum={"sector": [240, 300], "mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 1})
    flat_spec["physics"]["obstacles"] = [{
        "transmission": {"trans2d": [0.5] * 10},
        "line": [[1000, 200], [1000, 800]],
    }]
    txt, _ = generate(flat_spec)
    assert "TRANS2D" in txt


def test_swangen_obstacle_validation_and_freeboard_warning():
    spec = _base_spec(spectrum={"circle": True, "mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 2})

    # Kt out of [0, 1]
    bad = _base_spec(spectrum=spec["grid"]["spectrum"])
    bad["physics"]["obstacles"] = [{"transmission": {"trans1d": [0.5, 1.2, 0.5]}, "line": [[0, 0], [100, 100]]}]
    with pytest.raises(SpecError):
        generate(bad)

    # bool rejected
    bad["physics"]["obstacles"] = [{"transmission": {"trans1d": [True, 0.5, 0.5]}, "line": [[0, 0], [100, 100]]}]
    with pytest.raises(SpecError):
        generate(bad)

    # wrong length
    bad["physics"]["obstacles"] = [{"transmission": {"trans1d": [0.5, 0.5]}, "line": [[0, 0], [100, 100]]}]
    with pytest.raises(SpecError, match="expected 3"):
        generate(bad)

    # Kr^2 + max(Kt)^2 > 1
    bad["physics"]["obstacles"] = [{
        "transmission": {"trans1d": [0.2, 0.85, 0.3]},
        "reflection": {"coef": 0.6},
        "line": [[0, 0], [100, 100]],
    }]
    with pytest.raises(SpecError, match="<= 1"):
        generate(bad)

    # REFL with SECTOR fails
    sec = _base_spec(spectrum={"sector": [240, 300], "mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 2})
    sec["physics"]["obstacles"] = [{
        "transmission": {"trans1d": [0.2, 0.3, 0.4]},
        "reflection": {"coef": 0.3},
        "line": [[1000, 200], [1000, 800]],
    }]
    with pytest.raises(SpecError, match="CIRCLE"):
        generate(sec)

    # FREEBOARD + TRANS1D warns while keeping TRANS1D -> REFL -> FREEBOARD -> LINE order
    ok = _base_spec(spectrum=spec["grid"]["spectrum"])
    ok["physics"]["obstacles"] = [{
        "transmission": {"trans1d": [0.2, 0.5, 0.7]},
        "reflection": {"coef": 0.4},
        "freeboard": {"hgt": 1.5, "gammat": 1.0, "gammar": 1.0},
        "line": [[1000, 200], [1000, 800]],
    }]
    gen = Generator(ok)
    txt = gen.render()
    assert any("freeboard" in w.lower() and "TRANS1D" in w for w in gen.warnings)
    line = " ".join(txt.splitlines())
    assert line.index("TRANS1D") < line.index("REFL") < line.index("FREEB") < line.index("LINE")


# ------------------------------------------------------------------ request.py
def test_request_trans1d_2d_nudging_and_modes(tmp_path):
    req = {
        "name": "rtrans",
        "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
        "bathymetry": {"depth": 15.0},
        "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0},
        "spectrum": {"mdc": 12, "flow": 0.04, "fhigh": 0.5, "msc": 10},
        "obstacles": [
            {
                "name": "lowpass",
                "line": [[1000, 200], [1000, 800]],  # x=1000 lies on grid line (dx=100) -> nudged 25 m
                "transmission": {"freqs": [0.05, 0.25], "values": [0.85, 0.15]},
                "reflection": 0.4,
            },
            {
                "name": "dirfilt",
                "line": [[1525, 225], [1525, 775]],
                "transmission": {
                    "dirs": [180, 270, 360],
                    "periods": [4.0, 16.0],
                    "values": [[0.2, 0.2], [0.8, 0.8], [0.2, 0.2]],
                },
                "reflection": 0.3,
            },
            {
                "name": "constwall",
                "line": [[1725, 225], [1725, 775]],
                "transmission": 0.25,
            },
            {
                "name": "godawall",
                "line": [[1825, 225], [1825, 775]],
                "crest": 1.2,
                "transmission": "goda",
            },
        ],
    }
    spec, notes = RQ.build(req, tmp_path)
    obs = spec["physics"]["obstacles"]
    assert len(obs) == 4
    # Quarter-cell nudging preserved: x=1000 moved by +25 -> 1025
    assert obs[0]["line"][0][0] == pytest.approx(1025.0)
    assert any("moved" in n and "lowpass" in n for n in notes)
    assert "trans1d" in obs[0]["transmission"] and len(obs[0]["transmission"]["trans1d"]) == 11
    assert "trans2d" in obs[1]["transmission"] and len(obs[1]["transmission"]["trans2d"]) == 12
    assert obs[2]["transmission"] == pytest.approx(0.25)
    assert "goda" in obs[3]["transmission"]
    assert any("TRANS1D" in n for n in notes)
    assert any("TRANS2D" in n for n in notes)

    # Check reflection^2 + max(Kt)^2 > 1 rejected in request
    bad = dict(req, obstacles=[{
        "name": "too_much",
        "line": [[1025, 225], [1025, 775]],
        "transmission": {"freqs": [0.05, 0.25], "values": [0.9, 0.1]},
        "reflection": 0.5,
    }])
    with pytest.raises(RQ.RequestError, match="exceed 1"):
        RQ.build(bad, tmp_path / "bad")


def test_request_transmission_csv_resolve_paths_and_errors(tmp_path):
    data_dir = tmp_path / "inputs"
    data_dir.mkdir()
    (data_dir / "bw1d.csv").write_text("# freq_hz, kt\nfreq,kt\n0.05,0.9\n0.25,0.2\n", encoding="utf-8")
    (data_dir / "bw2d.csv").write_text(
        "dir,period,kt\n"
        "240,12,0.7\n240,5,0.2\n"
        "300,12,0.3\n300,5,0.1\n",
        encoding="utf-8",
    )
    (data_dir / "incomplete2d.csv").write_text("dir,freq,kt\n240,0.1,0.5\n240,0.2,0.5\n300,0.1,0.5\n", encoding="utf-8")

    req = {
        "name": "csvrun",
        "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
        "bathymetry": {"depth": 15.0},
        "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0},
        "spectrum": {"mdc": 8, "flow": 0.05, "fhigh": 0.4, "msc": 6},
        "obstacles": [{"name": "top1d", "line": [[1025, 225], [1025, 775]], "transmission": {"file": "inputs/bw1d.csv"}}],
        "nests": [{
            "name": "inner",
            "domain": {"origin": [500, 200], "length": [1000, 600], "resolution": 50},
            "obstacles": [{"name": "nest2d", "line": [[1225, 325], [1225, 675]],
                           "transmission": {"trans2d": {"file": "inputs/bw2d.csv"}}}],
        }],
    }
    resolved = RQ.resolve_paths(req, tmp_path)
    assert Path(resolved["obstacles"][0]["transmission"]["file"]).is_absolute()
    assert Path(resolved["nests"][0]["obstacles"][0]["transmission"]["trans2d"]["file"]).is_absolute()

    runs = RQ.build_runs(resolved, tmp_path / "run")
    assert len(runs) == 2
    assert "trans1d" in runs[0].spec["physics"]["obstacles"][0]["transmission"]
    nest_obs = runs[1].spec["physics"]["obstacles"]
    assert any("trans2d" in o["transmission"] for o in nest_obs)

    # Validation errors
    base = {
        "name": "err",
        "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
        "bathymetry": {"depth": 15.0},
        "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0},
    }
    bad_cases = [
        {"line": [[500, 200], [500, 800]], "transmission": "trans1d"},
        {"line": [[500, 200], [500, 800]], "transmission": True},
        {"line": [[500, 200], [500, 800]], "transmission": {"file": str(data_dir / "missing.csv")}},
        {"line": [[500, 200], [500, 800]], "transmission": {"file": str(data_dir / "incomplete2d.csv")}},
        {"line": [[500, 200], [500, 800]], "transmission": {"trans1d": {"file": str(data_dir / "bw2d.csv")}}},
        {"line": [[500, 200], [500, 800]], "transmission": {"freqs": [0.1, 0.2], "values": [0.5, 0.5]}, "crest": 1.0},
    ]
    for ob in bad_cases:
        with pytest.raises(RQ.RequestError):
            RQ.build(base | {"obstacles": [ob]}, tmp_path / "ebad")


def test_request_nest_different_spectrum_skips_off_nest_obstacle(tmp_path):
    req = {
        "name": "nests",
        "domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 100},
        "bathymetry": {"depth": 15.0},
        "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0},
        "spectrum": {"mdc": 8, "flow": 0.05, "fhigh": 0.4, "msc": 6},
        "obstacles": [{
            "name": "outer_only",
            "line": [[225, 225], [225, 775]],
            "transmission": {"trans1d": [0.5] * 7},  # matches main (msc+1=7), NOT nest (msc+1=11)
        }],
        "nests": [{
            "name": "harbour",
            "domain": {"origin": [1000, 200], "length": [800, 600], "resolution": 50},
            "spectrum": {"mdc": 8, "flow": 0.05, "fhigh": 0.4, "msc": 10},
        }],
    }
    runs = RQ.build_runs(req, tmp_path)
    assert len(runs) == 2
    assert "obstacles" in runs[0].spec["physics"]
    assert "obstacles" not in runs[1].spec["physics"]


# ------------------------------------------------------------------ swancheck & plots
def test_swancheck_parsers_checks_and_plots(tmp_path):
    swn_txt = (
        "PROJ 'CHK' 'C1'\n"
        "SET NAUT\n"
        "MODE STAT TWOD\n"
        "CGRID 0 0 0 1000 1000 10 10 CIRCLE 4 0.1 0.2 2\n"
        "OBST FIG 100 100 100 900\n"
        "$ obstacle bw_1d\n"
        "OBST TRANS1D 0.95 0.5 0.15 &\n"
        "     REFL 0.2 LINE 400 100 400 900\n"
        "$ obstacle bw_2d\n"
        "OBST TRANS2D 0.4 0.4 0.4 0.5 0.5 0.5 &\n"
        "     0.6 0.6 0.6 0.3 0.3 0.3 LINE 700 100 700 900\n"
        "TABLE 'COMPGRID' HEADER 'case_map.tab' XP YP HSIGN DIR\n"
        "COMPUTE\n"
        "STOP\n"
    )
    # Create synthetic Hs drop across bw_1d (x=400) and flat near bw_2d (x=700, max Kt=0.6 < 0.9 -> no_effect WARN)
    hs_grid = np.full((10, 10), 1.5, float)
    hs_grid[:, 4:] = 0.8   # clear drop across x=400, flat across x=700!
    d = tmp_path / "synthetic"
    _write_fake_map_run(d, swn_txt, hs_grid)

    swn = parse_swn(d / "case.swn")
    assert swn.nautical is True
    assert swn.cgrid["angle"] == 0.0
    assert swn.cgrid["spectrum"] == {"mdc": 4, "flow": 0.1, "fhigh": 0.2, "msc": 2}
    assert [o["name"] for o in swn.obstacles] == ["bw_1d", "bw_2d"]
    assert swn.obstacles[0]["trans_mode"] == "trans1d" and swn.obstacles[0]["trans_values"] == [0.95, 0.5, 0.15]
    assert swn.obstacles[1]["trans_mode"] == "trans2d" and len(swn.obstacles[1]["trans_values"]) == 12

    rep = check_run(d, "case.swn")
    c_map = {c.name: c for c in rep.checks}
    assert c_map["obstacle:bw_1d"].status == PASS
    assert "TRANS1D Kt 0.15-0.95" in c_map["obstacle:bw_1d"].detail
    assert c_map["obstacle:bw_1d"].metrics["trans_mode"] == "trans1d"
    assert c_map["obstacle:bw_1d"].metrics["trans_range"] == [0.15, 0.95]
    # bw_2d has max Kt=0.6 (<0.9) and flat Hs -> triggers no_effect WARN
    assert c_map["obstacle:bw_2d"].status == WARN
    assert "TRANS2D Kt 0.3-0.6" in c_map["obstacle:bw_2d"].detail

    # Now make bw_1d also flat (ratio ~ 1.0), verify max(Kt)=0.95 >= 0.9 avoids spurious WARN
    hs_flat = np.full((10, 10), 1.5, float)
    d2 = tmp_path / "flat"
    _write_fake_map_run(d2, swn_txt, hs_flat)
    c_flat = {c.name: c for c in check_run(d2, "case.swn").checks}
    assert c_flat["obstacle:bw_1d"].status == PASS
    assert c_flat["obstacle:bw_2d"].status == WARN

    # Plot generation
    figs = plots.plot_run(d, animate=False, three_d=False)
    fig_names = {p.name for p in figs}
    assert "obstacles_zoom.png" in fig_names
    assert "obstacles_transmission.png" in fig_names
    assert (d / "figures" / "obstacles_transmission.png").stat().st_size > 1000


def test_coastal_transmitted_hs_1d_and_2d():
    freqs = np.array([0.05, 0.10, 0.15, 0.20, 0.25])
    e1 = np.array([0.2, 1.0, 0.8, 0.4, 0.1])
    hs_in = 4.0 * math.sqrt(float(np.trapezoid(e1, freqs)))
    kt_const = np.full_like(freqs, 0.4)
    assert CO.transmitted_hs_1d(freqs, e1, kt_const) == pytest.approx(hs_in * 0.4, rel=1e-6)

    # Full-circle 2D check
    dirs = np.array([45.0, 135.0, 225.0, 315.0])
    e2 = np.outer(np.array([0.1, 0.2, 0.5, 0.2]) / 360.0, e1)  # E(dir, f)
    kt2 = np.full_like(e2, 0.6)
    e1_from_2d = np.sum(e2, axis=0) * (360.0 / len(dirs))
    hs_2d_in = 4.0 * math.sqrt(float(np.trapezoid(e1_from_2d, freqs)))
    assert CO.transmitted_hs_2d(freqs, dirs, e2, kt2) == pytest.approx(hs_2d_in * 0.6, rel=1e-6)

    # Sector 2D check (nautical descending order)
    s_dirs = np.array([300.0, 285.0, 270.0, 255.0, 240.0])
    e2s = np.ones((len(s_dirs), len(freqs))) * 0.01
    kt2s = np.full_like(e2s, 0.5)
    assert CO.transmitted_hs_2d(freqs, s_dirs, e2s, kt2s) == pytest.approx(
        CO.transmitted_hs_2d(freqs, s_dirs, e2s, np.ones_like(e2s)) * 0.5, rel=1e-6
    )


# ------------------------------------------------------------------ live SWAN 41.51
@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_live_trans1d_low_pass_filter(tmp_path):
    from swanagent.pipeline import run_request

    # Broadband wave spectrum in uniform deep water so only TRANS1D changes the spectrum:
    # Low frequencies (<= 0.10 Hz) transmit at Kt=0.90; high frequencies (>= 0.14 Hz) blocked at Kt=0.10.
    req = {
        "name": "live_t1d",
        "domain": {"origin": [0, 0], "length": [4000, 4000], "resolution": 100},
        "bathymetry": {"depth": 40.0},
        "physics": "propagation",
        "waves": {"hs": 2.0, "tp": 8.0, "dir": 270.0, "spread": 10.0},
        "spectrum": {"mdc": 24, "flow": 0.04, "fhigh": 0.5, "msc": 20},
        "spectra": "1d",
        "points": [
            {"name": "INC", "x": 1000, "y": 2000},
            {"name": "TR", "x": 3000, "y": 2000},
        ],
        "obstacles": [{
            "name": "lowpass",
            "line": [[2000, 0], [2000, 4000]],
            "transmission": {"freqs": [0.04, 0.10, 0.14, 0.50], "values": [0.90, 0.90, 0.10, 0.10]},
        }],
        "map": True,
    }
    res = run_request(req, tmp_path / "run")
    assert res.status == PASS and res.check_status == PASS
    ob_check = next(c for c in res.checks if c["name"] == "obstacle:lowpass")
    assert ob_check["status"] == PASS and "TRANS1D" in ob_check["detail"]

    swn = parse_swn(tmp_path / "run" / "live_t1d.swn")
    spc = parse_spc(tmp_path / "run" / "live_t1d_pts.spc")
    pt_tab = parse_table(tmp_path / "run" / "live_t1d_pts.tab")
    hs_inc_tab, hs_tr_tab = pt_tab["HS"][:2]

    e_inc = spc.energy_1d(0, 0)
    e_tr = spc.energy_1d(0, 1)
    assert e_inc is not None and e_tr is not None
    hs_inc_s, tm_inc = hs_tm01(spc.freqs, e_inc)
    hs_tr_s, tm_tr = hs_tm01(spc.freqs, e_tr)

    kt_vals = np.array(swn.obstacles[0]["trans_values"], float)
    hs_expected = CO.transmitted_hs_1d(spc.freqs, e_inc, kt_vals)
    # 1. Transmitted Hs behind obstacle matches spectral integral of incident E(f) * Kt(f)^2
    assert abs(hs_tr_s - hs_expected) < 0.08
    assert abs(hs_tr_tab - hs_expected) < 0.08
    # 2. Low-pass filter removes high-frequency sea and shifts mean period TM01 strictly higher
    assert tm_tr > tm_inc + 0.5


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_live_trans2d_directional_selectivity(tmp_path):
    from swanagent.pipeline import run_request

    def _run_case(sub: str, pass_west: bool):
        # Sharp narrow directional forcing from 270 deg; pass 270 deg in run A, block 270 deg in run B.
        req = {
            "name": f"t2d_{sub}",
            "domain": {"origin": [0, 0], "length": [4000, 4000], "resolution": 100},
            "bathymetry": {"depth": 40.0},
            "physics": "propagation",
            "waves": {"hs": 2.0, "tp": 10.0, "dir": 270.0, "spread": 5.0},
            "spectrum": {"mdc": 24, "flow": 0.04, "fhigh": 0.5, "msc": 16},
            "spectra": "2d",
            "points": [
                {"name": "INC", "x": 1000, "y": 2000},
                {"name": "TR", "x": 3000, "y": 2000},
            ],
            "obstacles": [{
                "name": "dirwall",
                "line": [[2000, 0], [2000, 4000]],
                "transmission": {
                    "dirs": [240.0, 255.0, 270.0, 285.0, 300.0],
                    "freqs": [0.04, 0.50],
                    "values": (
                        [[0.10, 0.10], [0.85, 0.85], [0.85, 0.85], [0.85, 0.85], [0.10, 0.10]]
                        if pass_west else
                        [[0.85, 0.85], [0.10, 0.10], [0.10, 0.10], [0.10, 0.10], [0.85, 0.85]]
                    ),
                },
            }],
            "map": True,
        }
        wdir = tmp_path / sub
        res = run_request(req, wdir)
        assert res.status == PASS and res.check_status == PASS
        pt_tab = parse_table(wdir / f"t2d_{sub}_pts.tab")
        spc = parse_spc(wdir / f"t2d_{sub}_pts.spc")
        swn = parse_swn(wdir / f"t2d_{sub}.swn")
        return pt_tab["HS"][0], pt_tab["HS"][1], spc, swn

    hs_inc_a, hs_tr_a, spc_a, swn_a = _run_case("passw", True)
    hs_inc_b, hs_tr_b, _, _ = _run_case("blockw", False)

    assert hs_inc_a == pytest.approx(hs_inc_b, abs=0.05)
    # Direction-selective transmission: passing 270 deg transmits ~0.85*Hs, blocking 270 deg drops to ~0.10*Hs
    assert hs_tr_a > 1.5
    assert hs_tr_b < 0.35

    # Compare SWAN transmitted Hs in pass_west against 2D spectral reference using swn's TRANS2D matrix
    kt_mat = np.array(swn_a.obstacles[0]["trans_values"], float).reshape(len(spc_a.dirs), len(spc_a.freqs))
    e_inc_2d = spc_a.data[0][0].T   # (nd, nf)
    hs_ref_a = CO.transmitted_hs_2d(spc_a.freqs, spc_a.dirs, e_inc_2d, kt_mat)
    assert abs(hs_tr_a - hs_ref_a) < 0.1
