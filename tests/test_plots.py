"""Figures from a run folder. Uses a small synthetic run (no SWAN needed); one test also
runs SWAN on the sloping-beach example when an executable is available."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from swanagent import plots as PL  # noqa: E402
from swanagent import pipeline  # noqa: E402

T0 = ["20240308.000000", "20240308.030000", "20240308.060000"]
NX, NY = 6, 4            # cells -> 7 x 5 nodes
PTS = [(100.0, 100.0), (500.0, 300.0)]


def _table(cols, rows, name):
    head = ["%", "%", f"% Run:A1    Table:{name}               SWAN version:41.51AB", "%",
            "%       " + "  ".join(cols), "%       " + "  ".join("[ ]" for _ in cols), "%"]
    return "\n".join(head + ["  ".join(v if isinstance(v, str) else f"{float(v):.6f}" for v in r) for r in rows]) + "\n"


def _spc2d(times, locs, f, d):
    L = ["SWAN   1                                Swan standard spectral file, version",
         "$   Data produced by SWAN version 41.51AB", "TIME", "     1", "LOCATIONS", f"{len(locs)}"]
    L += [f"{x} {y}" for x, y in locs]
    L += ["AFREQ", f"{len(f)}"] + [f"{v:.4f}" for v in f]
    L += ["NDIR", f"{len(d)}"] + [f"{v:.1f}" for v in d]
    L += ["QUANT", "1", "VaDens", "m2/Hz/degr", "-0.9900E+02"]
    for ti, t in enumerate(times):
        L.append(f"{t}                         date and time")
        for li in range(len(locs)):
            L += ["FACTOR", "1.0E-05"]
            for fi, fv in enumerate(f):
                row = []
                for dv in d:
                    e = np.exp(-((fv - 0.08) / 0.02) ** 2) * np.exp(-(((dv - 250 + 180) % 360 - 180) / 25) ** 2)
                    row.append(int(round(1e4 * e * (1 + ti) / (1 + li))))
                L.append(" ".join(f"{v:5d}" for v in row))
    return "\n".join(L) + "\n"


@pytest.fixture
def synth_run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "demo.swn").write_text(
        "PROJECT 'demo' 'A1'\nSET NAUTICAL\nMODE NONSTATIONARY TWODIMENSIONAL\n"
        "CGRID REGULAR 0. 0. 0. 600. 400. 6 4 CIRCLE 36 0.03 1.0 37\n"
        "FRAME 'MAP' 0. 0. 0. 600. 400. 6 4\n"
        "TABLE 'MAP' HEADER 'demo_map.tab' TIME XP YP DEP HS TPS DIR OUTPUT 20240308.000000 3. HR\n"
        "POINTS 'PTS' 100. 100. 500. 300.\n"
        "TABLE 'PTS' HEADER 'demo_pts.tab' TIME XP YP DEP HS TPS DIR OUTPUT 20240308.000000 3. HR\n"
        "SPECOUT 'PTS' SPEC2D 'demo_pts.spc' OUTPUT 20240308.000000 3. HR\n"
        "CURVE 'T1' 0. 200. 20 600. 200.\n"
        "TABLE 'T1' HEADER 'demo_t1.tab' TIME XP YP DIST DEP HS TPS DIR OUTPUT 20240308.000000 3. HR\n"
        "COMPUTE NONSTAT 20240308.000000 20. MIN 20240308.060000\nSTOP\n")
    (run / "PTS.names").write_text("OFFSHORE\nBEACH\n")
    cols = ["Time", "Xp", "Yp", "Depth", "Hsig", "TPsmoo", "Dir"]
    rows = []
    for k, t in enumerate(T0):
        for j in range(NY + 1):
            for i in range(NX + 1):
                x, y = i * 100.0, j * 100.0
                dep = 20.0 - x / 30.0
                land = dep <= 0 or (i == NX and j == NY)
                rows.append([t, x, y, -99.0 if land else dep, -9.0 if land else 1.0 + 0.3 * k - x / 1000,
                             -9.0 if land else 10.0, -999.0 if land else 250.0 + 5 * k])
    (run / "demo_map.tab").write_text(_table(cols, rows, "MAP"))
    rows = [[t, x, y, 20 - x / 30, 1.0 + 0.3 * k - x / 1000, 10.0, 250.0] for k, t in enumerate(T0) for x, y in PTS]
    (run / "demo_pts.tab").write_text(_table(cols, rows, "PTS"))
    cols_c = ["Time", "Xp", "Yp", "Dist", "Depth", "Hsig", "TPsmoo", "Dir"]
    rows = [[t, i * 30.0, 200.0, i * 30.0, 20 - i, 1.0 + 0.3 * k - i / 50, 10.0, 250.0]
            for k, t in enumerate(T0) for i in range(21)]
    (run / "demo_t1.tab").write_text(_table(cols_c, rows, "T1"))
    f = np.geomspace(0.03, 1.0, 38)
    d = np.arange(5, 360, 10.0)
    (run / "demo_pts.spc").write_text(_spc2d(T0, PTS, f, d))
    return run


def test_load_run_reads_every_output(synth_run):
    r = PL.load_run(synth_run)
    assert r.nautical and not r.spherical
    m = r.maps[0]
    assert m["HS"].shape == (3, NY + 1, NX + 1) and len(m.times) == 3
    assert np.isnan(m["HS"][0, NY, NX])                       # land / exception -> NaN
    assert r.points[0].names == ["OFFSHORE", "BEACH"] and r.points[0].var["HS"].shape == (3, 2)
    assert r.curves[0].dist.size == 21
    name, spc, names = r.spectra[0]
    assert spc.is_2d and spc.dir_key == "NDIR" and len(spc.times) == 3
    assert PL._peak_index(r) == 2                             # Hs grows with time


def test_partial_last_time_level_is_dropped(synth_run):
    p = synth_run / "demo_map.tab"
    lines = p.read_text().splitlines()
    p.write_text("\n".join(lines[:-5]) + "\n")                # run still writing the last map
    assert len(PL.load_run(synth_run).maps[0].times) == 2


def test_plot_run_writes_all_figures(synth_run):
    files = {f.name for f in PL.plot_run(synth_run, log=print)}
    want = {"hs_map_peak.png", "hs_map_max.png", "hs_animation.gif", "hs_3d.png", "timeseries.png",
            "spectra_polar.png", "spectra_1d.png", "spectrogram.png", "transect_t1.png", "transect_t1_time.png"}
    assert want <= files
    for f in want:
        assert (synth_run / "figures" / f).stat().st_size > 2000


def test_plot_run_without_animation_or_3d(synth_run):
    files = {f.name for f in PL.plot_run(synth_run, animate=False, three_d=False)}
    assert "hs_animation.gif" not in files and "hs_3d.png" not in files and "hs_map_peak.png" in files


def test_arrows_point_where_waves_go():
    u, v = PL._going_to(np.array([270.0]), nautical=True)     # from the west -> travels east
    assert u[0] == pytest.approx(1.0) and abs(v[0]) < 1e-9
    u, v = PL._going_to(np.array([90.0]), nautical=False)     # cartesian 90 = towards +y
    assert abs(u[0]) < 1e-9 and v[0] == pytest.approx(1.0)


def test_nested_run_gets_overlay_map(synth_run, tmp_path):
    sub = synth_run / "fine"
    sub.mkdir()
    for f in synth_run.iterdir():
        if f.is_file():
            (sub / f.name.replace("demo", "fine")).write_text(f.read_text().replace("demo", "fine"))
    (sub / "PTS.names").write_text("OFFSHORE\nBEACH\n")
    with open(synth_run / "demo.swn", "a") as fh:
        fh.write("NGRID 'NEST1' 100. 100. 0. 300. 200. 30 20\n")
    files = [Path(f) for f in PL.plot_run(synth_run, animate=False, three_d=False)]
    assert synth_run / "figures" / "hs_map_nested.png" in files
    assert sub / "figures" / "hs_map_peak.png" in files


def test_make_figures_records_them_in_outcome(synth_run):
    out = pipeline.RunOutcome(name="demo", workdir=synth_run, status="PASS", run={"completed": True})
    pipeline.make_figures(out, animate=False, three_d=False)
    d = json.loads((synth_run / "outcome.json").read_text())
    assert any(f.endswith("hs_map_peak.png") for f in d["figures"])
    assert "figures:" in (synth_run / "report.txt").read_text()


def _have_swan():
    from swanagent.paths import swan_exe
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_request_cli_draws_figures(tmp_path):
    from swanagent.cli import main
    ex = Path(__file__).resolve().parent.parent / "examples" / "sloping_beach.yaml"
    rc = main(["request", str(ex), "-o", str(tmp_path / "beach"), "--no-animation"])
    assert rc == 0
    figs = {p.name for p in (tmp_path / "beach" / "figures").iterdir()}
    assert {"hs_map_peak.png", "transect_t1.png", "spectra_polar.png", "hs_3d.png"} <= figs
