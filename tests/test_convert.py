"""swanagent convert: NetCDF, GeoTIFF, GeoPackage and Excel from a finished run (no SWAN needed).

The hand-made runs hold one highest node at an uneven place (not on a symmetry line), so a
flipped, transposed or half-cell-shifted output fails. Coordinates in the tables are rounded
the way SWAN 41.51 prints them (whole metres, 3 decimals of a degree).
"""
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from swanagent import convert as CV
from swanagent.cli import main

ALL = "netcdf"                    # every format
UTM = 32748                       # WGS 84 / UTM 48S
X0, Y0 = 676400.4, 9226123.4      # inside zone 48S
T3 = ["20240308.000000", "20240308.030000", "20240308.060000"]
LABEL = {"TIME": "Time", "XP": "Xp", "YP": "Yp", "DEP": "Depth", "HS": "Hsig", "TPS": "TPsmoo",
         "DIR": "Dir", "DIST": "Dist"}


def _table(cols, rows, name, nd=0):
    """A SWAN table; ``nd`` decimals for the coordinates, as SWAN prints them."""
    def cell(c, v):
        return v if isinstance(v, str) else (f"{v:.{nd}f}" if c in ("XP", "YP") else f"{v:.6g}")
    head = ["%", "%", f"% Run:A1    Table:{name}               SWAN version:41.51AB", "%",
            "%  " + "  ".join(LABEL[c] for c in cols), "%  " + "  ".join("[ ]" for _ in cols), "%"]
    return "\n".join(head + ["  ".join(cell(c, v) for c, v in zip(cols, r)) for r in rows]) + "\n"


def _field(X, Y, k=0):
    """Hs, period, direction, depth on (ny, nx) nodes: highest at node (j=1, i=nx-2), one dry
    node at (0, 0), directions either side of north."""
    ny, nx = X.shape
    J, I = np.mgrid[0:ny, 0:nx]
    hs = 1.0 + 0.01 * I + 0.003 * J + 0.1 * (k == 1)
    hs[1, nx - 2] = 3.0 + 0.5 * (k == 1)
    dr = np.where(I % 2 == 0, 359.0, 1.0)
    tp, dep = 8.0 + 0.1 * J, 20.0 - 0.5 * I
    hs[0, 0], tp[0, 0], dr[0, 0], dep[0, 0] = -9.0, -9.0, -999.0, -99.0
    return hs, tp, dr, dep


def _outcome(d, name, sph, **kw):
    oc = {"name": name, "status": "PASS", "stage": "done", "convention": "nautical",
          "coordinates": "spherical" if sph else "cartesian", "notes": [], "nests": [], "checks": [],
          "run": {"version": "41.51AB", "warnings": [], "errors": []},
          "standards_meta": {"datum": "unspecified", "guessed_inputs": ["bed slope guessed"],
                             "defaulted_inputs": ["bottom friction: default"],
                             "extrapolated": ["100-year value extrapolated"], "caveats": []}}
    (d / "outcome.json").write_text(json.dumps({**oc, **kw}, ensure_ascii=False), encoding="utf-8")


def make_run(d, name="r", grid="regular", sph=False, times=(), nx=7, ny=5, step=None, x0=None, y0=None,
             angle=0.0, nautical=True, extra="", **outcome):
    """A finished run folder with a map, a points and a transect table; returns the exact nodes."""
    d = Path(d)
    d.mkdir(parents=True)
    step = step or ((0.01, 0.02) if sph else (50.0, 80.0))
    x0, y0 = (106.54328 if x0 is None else x0, -7.12345 if y0 is None else y0) if sph else (
        X0 if x0 is None else x0, Y0 if y0 is None else y0)
    J, I = np.mgrid[0:ny, 0:nx]
    U, V, a = I * step[0], J * step[1], math.radians(angle)
    if grid == "curvilinear":
        V = V + 0.1 * step[1] * np.sin(I)
    X, Y = x0 + U * math.cos(a) - V * math.sin(a), y0 + U * math.sin(a) + V * math.cos(a)
    lx, ly, nd = (nx - 1) * step[0], (ny - 1) * step[1], 3 if sph else 0
    tcol, tout = (["TIME"], " OUTPUT 20240308.000000 3. HR") if times else ([], "")
    cols = tcol + ["XP", "YP", "DEP", "HS", "TPS", "DIR"]
    rows = []
    for k, t in enumerate(times or [None]):
        hs, tp, dr, dep = _field(X, Y, k)
        rows += [([t] if t else []) + [X[j, i], Y[j, i], dep[j, i], hs[j, i], tp[j, i], dr[j, i]]
                 for j in range(ny) for i in range(nx)]
    cg, frame, sname = f"CGRID {x0:.6f} {y0:.6f} {angle:g} {lx:g} {ly:g} {nx - 1} {ny - 1} CIRCLE 36 0.03 1. 37\n", "", "MAP"
    if grid in ("regular", "rotated"):
        frame = f"FRAME 'MAP' {x0:.6f} {y0:.6f} {angle:g} {lx:g} {ly:g} {nx - 1} {ny - 1}\n"
    elif grid == "curvilinear":
        sname = "COMPGRID"
        cg = f"CGRID CURVILINEAR {nx - 1} {ny - 1} CIRCLE 36 0.03 1. 37\nREADGRID COORDINATES 1. 'g.grd' 3 0 0 FREE\n"
        (d / "g.grd").write_text("\n".join(" ".join(f"{v:.6f}" for v in r) for A in (X, Y) for r in A) + "\n")
    else:
        sname = "COMPGRID"
        cg = "CGRID UNSTRUCTURED CIRCLE 36 0.03 1. 37\nREADGRID UNSTRUCTURED TRIANGLE 'm'\n"
        n = lambda j, i: j * nx + i + 1  # noqa: E731
        tri = [t for j in range(ny - 1) for i in range(nx - 1)
               for t in ((n(j, i), n(j, i + 1), n(j + 1, i + 1)), (n(j, i), n(j + 1, i + 1), n(j + 1, i)))]
        (d / "m.node").write_text(f"{X.size} 2 0 1\n" + "".join(
            f"{k + 1} {x:.6f} {y:.6f} 1\n" for k, (x, y) in enumerate(zip(X.ravel(), Y.ravel()))))
        (d / "m.ele").write_text(f"{len(tri)} 3 0\n" + "".join(f"{k + 1} {a} {b} {c}\n" for k, (a, b, c) in enumerate(tri)))
    P = [(X[1, nx - 2], Y[1, nx - 2], 3.0), (X[2, 2], Y[2, 2], 1.026), (X[0, 0], Y[0, 0], -9.0)]
    pr = [([t] if t else []) + [x, y, 9.0, h + 0.5 * (k == 1) * (h > 0), 8.0, 359.0]
          for k, t in enumerate(times or [None]) for x, y, h in P]
    C = [(X[2, 0] + f * (X[2, -1] - X[2, 0]), Y[2, 0] + f * (Y[2, -1] - Y[2, 0]), f) for f in (0, .25, .5, .75, 1)]
    cr = [([t] if t else []) + [x, y, 1000 * f, 9.0, 1.0 + f + 0.5 * (k == 1), 8.0, 10.0]
          for k, t in enumerate(times or [None]) for x, y, f in C]
    (d / f"{name}.swn").write_text(
        f"PROJ '{name}' 'A1'\nSET {'NAUTICAL' if nautical else 'CARTESIAN'}\nCOORD {'SPHERICAL' if sph else 'CARTESIAN'}\n"
        + cg + extra + "POINTS 'PTS' " + " ".join(f"{x:.6f} {y:.6f}" for x, y, _ in P) + "\n"
        f"TABLE 'PTS' HEAD 'pts.tab' {' '.join(tcol + ['XP', 'YP', 'DEP', 'HS', 'TPS', 'DIR'])}{tout}\n"
        f"CURVE 'T1' {C[0][0]:.6f} {C[0][1]:.6f} 4 {C[-1][0]:.6f} {C[-1][1]:.6f}\n"
        f"TABLE 'T1' HEAD 't1.tab' {' '.join(tcol + ['XP', 'YP', 'DIST', 'DEP', 'HS', 'TPS', 'DIR'])}{tout}\n"
        + frame + f"TABLE '{sname}' HEAD 'map.tab' {' '.join(cols)}{tout}\nCOMPUTE\nSTOP\n", encoding="utf-8")
    (d / "PTS.names").write_text("PEAK\n=1+1\nDRY\n", encoding="utf-8")
    (d / "map.tab").write_text(_table(cols, rows, sname, nd))
    (d / "pts.tab").write_text(_table(cols, pr, "PTS", nd))
    (d / "t1.tab").write_text(_table(tcol + ["XP", "YP", "DIST", "DEP", "HS", "TPS", "DIR"], cr, "T1", nd))
    _outcome(d, name, sph, **outcome)
    return X, Y


def snapshot(d):
    return {p.relative_to(d).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in Path(d).rglob("*") if p.is_file() and "converted" not in p.parts}


def run_cli(*a):
    return main(["convert", *map(str, a)])


# ------------------------------------------------------------------ rules shared by all formats
def test_fail_run_needs_allow_fail(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True, status="FAIL", error="SWAN stopped")
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 1
    assert "--allow-fail" in capsys.readouterr().err and not (tmp_path / "r" / "converted").exists()


def test_unknown_format_and_not_a_run(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    assert run_cli(tmp_path / "r", "--to", "kmz") == 1 and "kmz" in capsys.readouterr().err
    assert run_cli(tmp_path, "--to", "netcdf", "-o", tmp_path / "o") == 1
    (tmp_path / "empty").mkdir()
    assert run_cli(tmp_path / "empty", "--to", "netcdf") == 1 and "outcome.json" in capsys.readouterr().err


def test_output_folder_may_not_be_a_run_folder(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    before = snapshot(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "netcdf", "-o", tmp_path / "r", "--overwrite") == 1
    assert "run folder" in capsys.readouterr().err and snapshot(tmp_path / "r") == before


@pytest.mark.parametrize("fmt, lib", [("netcdf", "netCDF4")])
def test_missing_library_is_one_line_with_the_command(tmp_path, capsys, monkeypatch, fmt, lib):
    import sys
    make_run(tmp_path / "r", sph=True)
    monkeypatch.setitem(sys.modules, lib, None)
    assert run_cli(tmp_path / "r", "--to", fmt) == 1
    line = [ln for ln in capsys.readouterr().err.splitlines() if lib in ln]
    assert len(line) == 1 and 'pip install "swan-agent[convert]"' in line[0]


# ------------------------------------------------------------------ NetCDF
def _nc(p):
    nc = pytest.importorskip("netCDF4")
    return nc.Dataset(p)


def test_netcdf_regular_lonlat_all_times(tmp_path):
    X, Y = make_run(tmp_path / "r", sph=True, times=T3)
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert ds["hs"].dimensions == ("time", "lat", "lon") and ds["hs"].shape == (3, 5, 7)
        assert np.allclose(ds["lon"][:], X[0], atol=1e-6) and np.allclose(ds["lat"][:], Y[:, 0], atol=1e-6)
        import netCDF4
        t = netCDF4.num2date(ds["time"][:], ds["time"].units, only_use_cftime_datetimes=False)
        assert list(t) == [datetime(2024, 3, 8, h) for h in (0, 3, 6)]
        hs = ds["hs"][:]
        assert np.unravel_index(np.ma.argmax(hs), hs.shape) == (1, 1, 5) and hs.max() == pytest.approx(3.5)
        for v in ("hs", "tps", "dir", "dep"):
            assert ds[v][:].mask[:, 0, 0].all() and ds[v][:].mask.sum() == 3
        assert ds["dir"].standard_name == "sea_surface_wave_from_direction" and ds["dir"].units == "degree"
        assert ds["hs"].grid_mapping == "crs" and ds["crs"].grid_mapping_name == "latitude_longitude"
        assert ds.Conventions.startswith("CF-") and ds.projection.startswith("EPSG:4326")


def test_netcdf_metres_without_epsg_says_so(tmp_path):
    X, Y = make_run(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert "not given" in ds.projection and "crs" not in ds.variables
        assert ds["hs"].dimensions == ("y", "x") and not hasattr(ds["x"], "standard_name")
        assert np.allclose(ds["x"][:], X[0], atol=1e-5) and np.allclose(ds["y"][:], Y[:, 0], atol=1e-5)


def test_netcdf_metres_with_epsg(tmp_path):
    make_run(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "netcdf", "--epsg", UTM) == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert ds["x"].standard_name == "projection_x_coordinate"
        assert ds["crs"].grid_mapping_name == "transverse_mercator" and "32748" in ds.projection


@pytest.mark.parametrize("grid, angle, sph", [("rotated", 30.0, False), ("curvilinear", 0.0, False), ("curvilinear", 0.0, True)])
def test_netcdf_two_dimensional_coordinates(tmp_path, grid, angle, sph):
    X, Y = make_run(tmp_path / "r", grid=grid, angle=angle, sph=sph, times=T3)
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        xn, yn = ("lon", "lat") if sph else ("x", "y")
        assert ds["hs"].dimensions == ("time", "j", "i") and ds["hs"].coordinates == f"{yn} {xn}"
        tol = 1e-6 if sph else 1e-3          # SWAN printed whole metres / 3 decimals; the deck is exact
        assert np.allclose(ds[xn][:], X, atol=tol) and np.allclose(ds[yn][:], Y, atol=tol)
        for k in range(3):
            want = np.where(_field(X, Y, k)[0] < 0, np.nan, _field(X, Y, k)[0])
            assert np.allclose(ds["hs"][k].filled(np.nan), want, atol=1e-4, equal_nan=True)


def test_netcdf_triangles_are_ugrid(tmp_path):
    X, Y = make_run(tmp_path / "r", grid="mesh", sph=True)
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        m = ds["mesh"]
        assert m.cf_role == "mesh_topology" and m.topology_dimension == 2 and "UGRID" in ds.Conventions
        assert ds["hs"].mesh == "mesh" and ds["hs"].location == "node"
        tri = ds[m.face_node_connectivity]
        assert tri.shape == (48, 3) and tri.start_index == 0 and tri[:].max() == 34
        assert np.allclose(ds["node_lon"][:], X.ravel(), atol=1e-6) and int(np.ma.argmax(ds["hs"][:])) == 7 + 5


def test_nest_gets_its_own_file_and_run_is_untouched(tmp_path):
    make_run(tmp_path / "r", sph=True, times=T3)
    make_run(tmp_path / "r" / "fine", name="fine", sph=True, times=T3, nx=9, step=(0.002, 0.003))
    _outcome(tmp_path / "r", "r", True, status="WARN", nests=[{"name": "fine"}],
             checks=[{"name": "nest_boundary", "status": "WARN", "detail": "differs by 12%"}])
    before = snapshot(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    assert snapshot(tmp_path / "r") == before
    out = tmp_path / "r" / "converted"
    assert sorted(p.name for p in out.iterdir()) == ["convert_manifest.json", "fine.nc", "r.nc"]
    man = json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))
    for f in man["files"]:
        assert f["sha256"] == hashlib.sha256((out / f["file"]).read_bytes()).hexdigest() and f["check"]["ok"]
    for n in ("r", "fine"):
        with _nc(out / f"{n}.nc") as ds:
            assert ds.run_status == "WARN" and "differs by 12%" in ds.warnings
            assert "bed slope guessed" in ds.guessed_inputs and "friction" in ds.defaulted_inputs
            assert "100-year" in ds.extrapolated and ds.vertical_datum == "not given"
            assert ds.swan_version == "41.51AB" and "coming from" in ds.direction_convention


def test_existing_output_needs_overwrite_and_formats_add_up(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    out = tmp_path / "r" / "converted"
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    was = (out / "r.nc").stat().st_mtime_ns
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 1
    assert "--overwrite" in capsys.readouterr().err and (out / "r.nc").stat().st_mtime_ns == was
    assert run_cli(tmp_path / "r", "--to", "netcdf", "--overwrite") == 0


def test_folder_with_spaces_and_non_english_letters(tmp_path):
    d = tmp_path / "Đà Nẵng run été"
    make_run(d, name="site", sph=True)
    assert run_cli(d, "--to", ALL) == 0
    out = d / "converted"
    assert sorted(p.name for p in out.iterdir()) == sorted(
        ["convert_manifest.json", *(f"site{CV.FORMATS[f][0]}" for f in ALL.split(","))])
    nc = pytest.importorskip("netCDF4")
    with nc.Dataset("m.nc", memory=(out / "site.nc").read_bytes()) as ds:
        assert ds["hs"][:].max() == pytest.approx(3.0)


def test_cartesian_directions_become_nautical(tmp_path):
    make_run(tmp_path / "r", nautical=False, convention="cartesian")
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:      # 359 / 1 deg going to, from x
        assert ds["dir"][2, 2] == pytest.approx(271.0) and ds["dir"][2, 1] == pytest.approx(269.0)
        assert "converted" in ds.direction_convention


def test_wrong_file_never_lands(tmp_path, monkeypatch, capsys):
    """A written file that does not match the run is a failure and is not left behind."""
    make_run(tmp_path / "r", sph=True)
    real = CV._nc_values
    monkeypatch.setattr(CV, "_nc_values", lambda a: real(a)[..., ::-1])
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 1
    assert "does not match" in capsys.readouterr().err
    left = [p.name for p in (tmp_path / "r" / "converted").iterdir()]
    assert left == ["convert_manifest.json"]


def test_nothing_wet_and_failed_nest(tmp_path, capsys):
    """A nest that never ran does not stop the main grid of an allowed FAIL run."""
    make_run(tmp_path / "r", sph=True, status="FAIL", nests=[{"name": "fine"}])
    (tmp_path / "r" / "fine").mkdir()
    (tmp_path / "r" / "fine" / "outcome.json").write_text(json.dumps({"name": "fine", "status": "FAIL", "error": "not run"}))
    assert run_cli(tmp_path / "r", "--to", "netcdf", "--allow-fail") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert ds.run_status == "FAIL" and "not run" in ds.warnings and "FAIL" in ds.title
