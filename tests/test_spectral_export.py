"""Point spectra, using the finished-run fixture shared by the conversion writers."""
import hashlib
import json

import numpy as np
import pytest

from swanagent import spectral_export as se
from test_convert import T3, cli, make_run, snapshot


def spectra(d, frame="CDIR", times=(), sph=False, name="r"):
    kind = "SPEC2D" if frame else "SPEC1D"
    x, y = make_run(d, name=name, sph=sph, times=times,
                    extra=f"SET NOR 60\nSPEC 'PTS' {kind} 'test.spc'\n")
    (d / "PTS.names").write_text("Đà Nẵng\n=1+1\nDRY\n", encoding="utf-8")
    coords = [(x[j, i], y[j, i]) for j, i in [(1, 5), (2, 2), (0, 0)]]
    text = "SWAN 1\n" + ("LONLAT" if sph else "LOCATIONS") + "\n3\n"
    text += "".join(f"{a:.4f} {b:.4f}\n" for a, b in coords) + "AFREQ\n3\n0.1\n0.2\n0.4\n"
    if frame:
        text += f"{frame}\n4\n270\n0\n90\n180\nQUANT\n1\nVaDens\nm2/Hz/degr\n-99\n"
    else:
        text += "QUANT\n2\nVaDens\nm2/Hz\n-99\nCDIR\ndegr\n-999\n"
    for i, t in enumerate(times or [""]):
        amp = [1, 3, 2][i]
        text += t + "\n"
        text += (f"FACTOR\n0.01\n0 0 0 0\n0 {amp} 0 0\n0 0 0 0\n" if frame else
                 f"LOCATION 1\n-99 -999\n{amp} 0\n0 0\n")
        text += "ZERO\nNODATA\n"
    (d / "test.spc").write_text(text)
    return np.asarray(coords)


@pytest.mark.parametrize("frame,expected", [("CDIR", 240), ("NDIR", 0), (None, 240)])
def test_verified(tmp_path, frame, expected):
    nc = pytest.importorskip("netCDF4")
    d = tmp_path / "r"
    xy = spectra(d, frame, T3, sph=True)
    before = snapshot(d)
    assert cli(d, "--to", "spectra") == 0
    assert snapshot(d) == before
    out = d / "converted"
    manifest = json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))
    files = [e for e in manifest["files"] if e["format"] == "spectra"]
    assert len(files) == 4
    for e in files:
        assert e["sha256"] == hashlib.sha256((out / e["file"]).read_bytes()).hexdigest()
        assert e["check"]["parseval_max_abs_hm0_m"] < 1e-6
    assert any("Hsig" in n for n in manifest["notices"])
    with nc.Dataset(out / "r_spectra.nc") as ds:
        assert list(ds["point_name"][:]) == ["Đà Nẵng", "=1+1", "DRY"]
        np.testing.assert_allclose(ds["lon"][:], xy[:, 0], rtol=0, atol=1e-10)
        assert ds["dep"][1, 0] == 9
        assert ds["time"].size == 3
        assert ds["mean_from_deg"][1, 0] == pytest.approx(expected)
        if frame:
            assert np.all(np.diff(ds["dir"][:]) > 0)
            np.testing.assert_equal(ds["dir_going_to_cartesian_deg"][:], (270 - ds["dir"][:]) % 360)
            data = ds["efth"][:]
            np.testing.assert_allclose(ds["ef"][:], data.sum(axis=-1) * 90)
            assert ds["ef"].grid_mapping == "crs" and ds["crs"].epsg_code == "EPSG:4326"
            assert ds["dir"][data[1, 0, 1].argmax()] == expected
        else:
            data = ds["ef"][:]
        assert data[:, 2].mask.all() and (data[:, 1] == 0).all()
        assert ds["hm0"][1, 0] == pytest.approx(4 * np.sqrt(0.15 * (2.7 if frame else 3)))
        assert ds["J_kw_m"][1, 0] > 0
    csv = (out / "spectra_1d/r_Đà Nẵng.csv").read_text(encoding="utf-8")
    assert "2024-03-08T03:00:00Z" in csv and "bed slope guessed" in csv
    assert '% point_name: "=1+1"' in (out / "spectra_1d/r_=1+1.csv").read_text(encoding="utf-8")


def test_combined_map_and_spectra(tmp_path):
    pytest.importorskip("netCDF4")
    pytest.importorskip("pyproj")
    d = tmp_path / "r"
    spectra(d, sph=True)
    assert cli(d, "--to", "netcdf,spectra") == 0
    assert {p.name for p in (d / "converted").glob("*.nc")} == {"r.nc", "r_spectra.nc"}


def test_csv_nested_and_rollback(tmp_path, monkeypatch):
    d = tmp_path / "r"
    spectra(d, None, T3)
    spectra(d / "nest", name="nest")
    args = [d, "--to", "spectra", "--spectra-csv-only", "--spectra-all-times"]
    assert cli(*args) == 0
    folder = d / "converted/spectra_1d"
    assert len(list(folder.glob("*.csv"))) == 6
    rows = [r for r in (folder / "r_Đà Nẵng.csv").read_text(encoding="utf-8").splitlines() if not r.startswith("%")]
    assert len(rows) == 10
    f, sf, w, sw = map(float, rows[5].split(",")[1:])
    np.testing.assert_allclose([f, sf, w, sw], [.2, 3, .4*np.pi, 3/(2*np.pi)])
    manifest = d / "converted/convert_manifest.json"
    stamp = manifest.stat().st_mtime_ns
    assert cli(*args) == 1
    assert manifest.stat().st_mtime_ns == stamp
    save = np.savetxt

    def corrupt(stream, values, **kw):
        if "nest_" in str(stream.name):
            values[:, 3] *= 2
        save(stream, values, **kw)

    monkeypatch.setattr(np, "savetxt", corrupt)
    before = {p: p.stat().st_mtime_ns for p in folder.iterdir()}
    assert cli(*args, "--overwrite") == 1
    assert before == {p: p.stat().st_mtime_ns for p in folder.iterdir()}
    assert cli(*args, "-o", tmp_path / "fresh") == 1
    assert not list((tmp_path / "fresh").rglob("*.csv"))


def test_negative(tmp_path):
    d = tmp_path / "r"
    spectra(d)
    p = d / "test.spc"
    p.write_text(p.read_text().replace("0 1 0 0", "0 -1 0 0"))
    result = se.cv.convert(d, ["spectra"], spectra_csv_only=True)
    assert "negative" in result["failed"][0]["error"]
    assert not result["written"]


def test_publish_restores_existing_files(tmp_path, monkeypatch):
    d = tmp_path / "r"
    spectra(d)
    args = [d, "--to", "spectra", "--spectra-csv-only"]
    assert cli(*args) == 0
    folder = d / "converted/spectra_1d"
    first = folder / "r_Đà Nẵng.csv"
    first.write_text("previous export")
    replace = se.os.replace

    def locked(src, dst):
        if dst == folder / "r_DRY.csv" and src.suffix == ".csv":
            raise PermissionError("locked")
        replace(src, dst)

    monkeypatch.setattr(se.os, "replace", locked)
    assert cli(*args, "--overwrite") == 1
    assert first.read_text() == "previous export"
    assert len(list(folder.glob("*.csv"))) == 3


def test_minute_crs_and_boundary(tmp_path):
    nc = pytest.importorskip("netCDF4")
    pytest.importorskip("pyproj")
    d = tmp_path / "r"
    xy = spectra(d, times=["20240308.005950", "20240308.025950"])
    deck = d / "r.swn"
    deck.write_text(deck.read_text().replace("SPEC 'PTS'", "SPEC 'NEST1' SPEC2D 'edge.nst'\nSPEC 'PTS'"))
    sp = d / "test.spc"
    sp.write_text(sp.read_text().replace(".4000 ", ".0000 "))
    assert cli(d, "--to", "spectra", "--epsg", 32748) == 0
    with nc.Dataset(d / "converted/r_spectra.nc") as ds:
        assert ds["dep"][0, 0] == 9
        assert ds["time"][0] % 3600 == 59 * 60
        assert ds["time"].calendar == "standard"
        assert ds["freq"].standard_name == "wave_frequency"
        assert ds["x"].standard_name == "projection_x_coordinate"
        np.testing.assert_array_equal(ds["x"][:], xy[:, 0])
        assert ds["crs"].epsg_code == "EPSG:32748"


def test_curve_and_duplicate_minutes(tmp_path):
    d = tmp_path / "r"
    xy = spectra(d, times=T3)
    deck = d / "r.swn"
    x, y = xy[0]
    deck.write_text(deck.read_text().replace("SPEC 'PTS'", f"CURVE 'C' {x} {y} 2 {x+2} {y}\nSPEC 'C'"))
    sp = d / "test.spc"
    lines = sp.read_text().splitlines()
    lines[3:6] = [f"{x+i:.0f} {y:.0f}" for i in range(3)]
    sp.write_text("\n".join(lines))
    res = se.cv.convert(d, ["spectra"], spectra_csv_only=True)
    assert len(res["written"]) == 3
    assert res["written"][0]["check"]["file"]["hs_max_x"] == x
    sp.write_text(sp.read_text().replace(T3[1], "20240308.000030"))
    res = se.cv.convert(d, ["spectra"], spectra_csv_only=True)
    assert not res["written"] and any("one minute" in n for n in res["notices"])


def test_missing_netcdf(tmp_path, monkeypatch):
    d = tmp_path / "r"
    spectra(d)
    original = se.cv.importlib.import_module

    def missing(name, *args):
        if name == "netCDF4":
            raise ModuleNotFoundError(name)
        return original(name, *args)

    monkeypatch.setattr(se.cv.importlib, "import_module", missing)
    error = se.cv.convert(d, ["spectra"])["failed"][0]["error"]
    assert "spectra needs netCDF4" in error and "--spectra-csv-only" in error
