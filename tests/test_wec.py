"""Device yield from synthetic SWAN spectra and transferred records."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from swanagent import energy as en
from swancheck.coastal import jonswap

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import wave_energy as cli


def record(folder, time, hs, te, **extra):
    folder.mkdir(exist_ok=True)
    np.savez(folder / "transfer.npz", time=time, hs=hs, te=te, **extra)
    data = {"site": "A", "depth_m": 15, "occurrence": en.occurrence_table(hs, te)}
    (folder / "energy.json").write_text(json.dumps(data), encoding="utf-8")


def test_matrix_years_and_sam(tmp_path):
    t = np.arange("2019-01", "2021-03", dtype="datetime64[h]")
    h = np.where(t < np.datetime64("2020"), 1.25, 2.25)
    dry = np.arange(t.size) % 100 == 0
    calm = np.arange(t.size) % 100 == 1
    h[dry], h[calm] = np.nan, 0
    te = np.where(h > 0, 8.5, np.nan)
    record(tmp_path, t, h, te, dry=dry)
    matrix = tmp_path / "m.csv"
    matrix.write_text("Hs,8.5\n1.25,100\n2.25,200\n", encoding="utf-8")
    cli.main(["yield", str(tmp_path), "--matrix", str(matrix), "--availability", "0.5", "-o", str(tmp_path)])
    data = json.loads((tmp_path / "wec_yield.json").read_text(encoding="utf-8"))
    a = data["interannual"]
    assert a["n_years"] == 2 and a["p10_mwh"] < a["p50_mwh"] < a["p90_mwh"]
    assert a["p90_exceedance_mwh"] == a["p10_mwh"]
    assert a["p10_exceedance_mwh"] == a["p90_mwh"]
    assert "10 years" in a["caveat"]
    assert en.interannual_yield([123]) is None
    assert a["mean_mwh"] == pytest.approx(150 * .5 * 8.766 * 98 / 99, rel=.001)
    res = en.analyse(t, h, te=te, p=np.where(h > 0, 1., 0.))
    en.write_outputs(res, tmp_path, plots=False)
    jpd = np.loadtxt(tmp_path / "sam_jpd_hs_te.csv", delimiter=",", skiprows=3)
    assert jpd.shape == (20, 22)
    assert abs(jpd[:, 1:].sum() - 100) < 1e-6
    assert jpd[0, 1] == pytest.approx(100 * calm.sum() / (~dry).sum())
    assert jpd[2, 9] + jpd[4, 9] == pytest.approx(100 - jpd[0, 1])


def climate(root, f, e, dirs=None):
    """One stationary state at a point. Time series and spectrum have identical moments."""
    t = np.arange("2019-01", "2021-01", dtype="datetime64[h]")
    point = root / "results" / "points" / "A"
    point.mkdir(parents=True, exist_ok=True)
    m = en.spectrum_power(f, e, 15, dirs)
    record(point, t, np.full(t.size, m["hs"]), np.full(t.size, m["te"]))
    (root / "states.json").write_text(json.dumps({"states": [{"name": "e000", "p_off": 10}]}), encoding="utf-8")
    np.savez(root / "states.npz", time=t, p=np.full(t.size, 10.), assign=np.zeros(t.size, int))
    run = root / "out" / "e000"
    run.mkdir(parents=True, exist_ok=True)
    (run / "PTS.names").write_text("B\nA\n", encoding="utf-8")
    lines = ["SWAN 1", "LOCATIONS", "2", "0 0", "1 1", "AFREQ", str(len(f)), *map(str, f)]
    if dirs is None:
        e = np.where(e == 0, -99, e)  # SWAN's VaDens exception for empty frequency bins
        lines += ["QUANT", "1", "VaDens", "m2/Hz", "-99", "ZERO", "LOCATION 2", *map(str, e)]
    else:
        lines += ["NDIR", str(len(dirs)), *map(str, dirs), "QUANT", "1", "VaDens", "m2/Hz/degr",
                  "-99", "ZERO", "FACTOR", "1e-10", *(" ".join(map(str, r)) for r in np.rint(e * 1e10).astype(int))]
    (run / "e000_pts.spc").write_text("\n".join(lines), encoding="utf-8")
    return point


def run_curve(root, point, curve, *args):
    path = root / "device.yaml"
    path.write_text(yaml.safe_dump(curve), encoding="utf-8")
    cli.main(["yield", str(point), "--capture-curve", str(path), *args, "-o", str(root)])
    return json.loads((root / "wec_yield.json").read_text(encoding="utf-8"))


def test_jonswap_and_bimodal(tmp_path):
    f = np.geomspace(.02, 1, 501)
    e = jonswap(f, 8.5 / .903)
    # Scale the frequency axis to hit the occurrence centre exactly.
    f *= (np.trapezoid(e / f, f) / np.trapezoid(e, f)) / 8.5
    e *= (2.25 / 4) ** 2 / np.trapezoid(e, f)
    curve = {"freqs_hz": [.02, .08, .105, .14, 1.2], "p_abs_per_a2_w": [0, 1000, 10000, 0, 0]}
    point = climate(tmp_path, f, e)
    data = run_curve(tmp_path, point, curve)
    ref = en.wec_yield_assessment(point / "energy.json", tmp_path / "power_matrix.yaml")
    assert data["net_aep_mwh"] == pytest.approx(ref["net_aep_mwh"], rel=.02)
    assert abs(data["spectral_vs_matrix_bias_pct"]) < 2
    reference = data["matrix_net_aep_mwh"]
    # Equal variance at periods 12 s and 5 s gives the same Te and Hs.
    f = np.array([.04, 1/12, .105, .2, .25])
    e = np.zeros_like(f)
    e[[1, 3]] = (2.25 / 4) ** 2 / np.diff(f[::2])
    point = climate(tmp_path, f, e)
    data = run_curve(tmp_path, point, curve)
    want = .002 * np.trapezoid(e * np.interp(f, curve["freqs_hz"], curve["p_abs_per_a2_w"]), f)
    assert data["mean_power_kw"] == pytest.approx(want, abs=.005)
    assert data["matrix_net_aep_mwh"] == pytest.approx(reference)
    assert data["spectral_vs_matrix_bias_pct"] > 20
    assert data["interannual"]["n_years"] == 2
    assert "spectral_vs_matrix_bias_pct" in (tmp_path / "wec_yield.md").read_text(encoding="utf-8")
    defaults = " ".join(data["standards_meta"]["defaulted_inputs"])
    for key in ("pto_eff", "availability", "axis_deg", "saturation_model", "gamma"):
        assert key in defaults


def test_heading_and_clipping(tmp_path):
    f = np.array([.05, .1, .15])
    e = np.zeros((3, 4))
    e[1, 0] = 1 / 90
    curve = {"periods_s": [20, 5], "capture_width_m": [50, 50]}
    point = climate(tmp_path, f, e, [10, 100, 190, 280])
    omni = run_curve(tmp_path, point, curve)
    assert omni["warnings"] and "bound" in str(omni["warnings"])
    aligned = run_curve(tmp_path, point, curve, "--axis-deg", "10")
    assert "180-degree symmetry" in str(aligned["standards_meta"]["caveats"])
    assert aligned["net_aep_mwh"] == omni["net_aep_mwh"]
    e[1, :2] = .5 / 90
    point = climate(tmp_path, f, e, [10, 100, 190, 280])
    cross = run_curve(tmp_path, point, curve, "--axis-deg", "10")
    assert cross["net_aep_mwh"] == pytest.approx(omni["net_aep_mwh"] / 2, abs=.01)
    clip = run_curve(tmp_path, point, curve, "--rated-kw", "2", "--pto-eff", ".8", "--availability", ".5")
    assert clip["mean_power_kw"] == 1


def test_csv_periodic_interpolation_and_frequency_limits(tmp_path):
    from swanagent import wec
    path = tmp_path / "response.csv"
    path.write_text("freqs_hz,relative_dirs_deg,p_abs_per_a2_w\n"
                    "0.2,30,300\n0.1,-30,100\n0.1,30,200\n0.2,-30,200\n", encoding="utf-8")
    curve = wec.load_capture_curve(path)
    values = wec.response(curve, np.array([.01, .15, .3]), None, [5, 35], 5)
    np.testing.assert_allclose(values, [[0, 0], [200, 250], [0, 0]])
    with pytest.raises(ValueError, match="SPEC2D"):
        wec.absorbed_kw(curve, [.1, .2], [1, 1])
    path.write_text("freqs_hz,capture_width_m\n.2,-1\n.1,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="nonnegative"):
        wec.load_capture_curve(path)


def test_state_scaling_then_pto_and_cutoffs(tmp_path):
    f = np.array([.05, .1, .15])
    point = climate(tmp_path, f, np.array([0, 2., 0]))
    curve = {"freqs_hz": [.05, .15], "p_abs_per_a2_w": [10000, 10000]}
    t = np.arange("2019-01-01T00", "2019-01-01T06", dtype="datetime64[h]")
    h = np.array([0., .2, 1., 2., 4., np.nan])
    record(point, t, h, np.where(h > 0, 8., np.nan), dry=np.isnan(h),
           assign=np.zeros(6, int), p_off=np.array([0., 1., 5., 30., 40., np.nan]))
    data = run_curve(tmp_path, point, curve, "--pto-eff", ".5", "--cut-in-hs", ".3",
                     "--cut-out-hs", "4", "--rated-kw", "2", "--availability", ".8")
    # 2 kW mechanical at representative power, then 0.5x and 3x, then PTO and clip.
    assert data["states"][0]["mechanical_kw"] == pytest.approx(2)
    assert data["mean_power_kw"] == pytest.approx((.5 + 2) * .8 / 5)
    assert sum(data["monthly_aep_mwh"].values()) == pytest.approx(data["net_aep_mwh"])
    assert data["interannual"] is None
    assert data["excluded_hours"] == 1
    assert "gamma=3.3" in str(data["standards_meta"]["defaulted_inputs"])


def test_csv_record_and_missing_coverage(tmp_path):
    path = tmp_path / "record.csv"
    path.write_text("time,hs,te\n2020-01-01T00,1,5\n2020-01-01T03,0,\n", encoding="utf-8")
    table = en.occurrence_table([1], [5])
    data = en.wec_yield_assessment(table, {"power_kw": [[0], [0], [8]]}, record=path)
    assert data["valid_hours"] == 6
    assert data["monthly_aep_mwh"]["Jan"] == pytest.approx(4 * 8.766)
    assert data["interannual"] is None


def test_sam_rounding_and_storm_tail(tmp_path):
    path = tmp_path / "jpd.csv"
    t = np.arange(4, dtype=float) + 12
    t[-1] = np.nextafter(15., 0.)
    res = {"mean_power_kw": 1., "occurrence": en.occurrence_table([1], [14.5], te_edges=t)}
    en.write_sam_jpd(res, path)
    assert np.loadtxt(path, delimiter=",", skiprows=3)[2, 15] == 100
    res["occurrence"] = en.occurrence_table([11], [22.5])
    with pytest.warns(UserWarning, match="matching"):
        en.write_sam_jpd(res, path)
    assert np.loadtxt(path, delimiter=",", skiprows=3)[22, 23] == 100


def test_month_weights(tmp_path):
    from swanagent import wec
    time = np.arange("2019-01", "2021-03", dtype="datetime64[h]")
    power = np.where(en._months(time) == 1, 100., 0.)
    record(tmp_path, time, power, np.full(len(time), 5.5))
    stats = wec.read_record(tmp_path / "transfer.npz")
    res = wec.matrix_record_yield(stats, en.occurrence_table(power, stats["te"]),
                                  {"power_kw": [[100]], "hs_centres": [100], "te_centres": [5.5]}, 1.)
    assert res["monthly_aep_mwh"]["Jan"] == pytest.approx(74.4)
    assert res["gross_aep_mwh"] == pytest.approx(74.4)


def test_csv_assignments_and_step(tmp_path):
    from swanagent import wec
    path, transfer = tmp_path / "a.csv", tmp_path / "transfer.npz"
    t = np.arange("2020-01-01T00", "2020-01-01T03", dtype="datetime64[h]")
    path.write_text("time,hs,te\n" + "".join(f"{v},1,8\n" for v in t))
    np.savez(transfer, time=t, assign=[1, 1, 1], p_off=[1., 2., 3.])
    assert wec.read_record(path, transfer)["assign"].tolist() == [1, 1, 1]
    path.write_text(path.read_text().replace("T02", "T03"))
    with pytest.raises(ValueError, match="regular"):
        wec.read_record(path)


@pytest.mark.parametrize("header,xy", [("LONLAT", "1.0004 1.0004"), ("LOCATIONS", "1.4 1.4")])
def test_point_set_and_nested_grid(tmp_path, header, xy):
    from swanagent import wec
    climate(tmp_path, np.array([.05, .1, .15]), np.array([0., 2., 0.]))
    outer = tmp_path / "out/e000"
    nest = outer / "inner"
    nest.mkdir()
    raw = (outer / "e000_pts.spc").read_text().replace("LOCATIONS", header).replace("1 1", xy)
    (nest / "buoy.spc").write_text(raw)
    (nest / "other.spc").write_text("not the selected point set")
    (nest / "PTS.names").write_text("B\nA\nC\n")
    (nest / "inner.swn").write_text("SPEC 'PTS' SPEC1D 'other.spc'\nSPEC 'BUOYS' SPEC1D 'buoy.spc'\n")
    source = dict(grid="inner", set="BUOYS", xy=[1, 1], spherical=header == "LONLAT")
    assert wec.point_spectrum(outer, "A", None, source)[1][1] == 2
    (nest / "BUOYS.names").write_text("A\nB\n")
    assert wec.point_spectrum(outer, "A", None, source)[1][1] == 0
