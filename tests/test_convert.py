"""swanagent convert: NetCDF, GeoTIFF, GeoPackage and Excel from a finished run (no SWAN needed).

The hand-made runs hold one highest node at an uneven place (not on a symmetry line), so a
flipped, transposed or half-cell-shifted output fails. Coordinates in the tables are rounded
the way SWAN 41.51 prints them (whole metres, 3 decimals of a degree).
"""
import hashlib
import importlib.util
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from swanagent import convert as CV
from swanagent.cli import main

HAVE = all(importlib.util.find_spec(m) for m in ("netCDF4", "rasterio", "pyproj", "pyogrio", "shapely", "openpyxl"))

ALL = "netcdf,geotiff,gpkg,xlsx"                   # every format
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
    elif grid == "compgrid":                      # regular, on the computational grid itself
        sname = "COMPGRID"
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
    if not HAVE:
        pytest.skip('needs the optional extra: pip install -e ".[convert]"')
    return cli(*a)


def cli(*a):
    return main(["convert", *map(str, a)])


# ------------------------------------------------------------------ rules shared by all formats
def test_fail_run_needs_allow_fail(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True, status="FAIL", error="SWAN stopped")
    assert cli(tmp_path / "r", "--to", "netcdf") == 1
    assert "--allow-fail" in capsys.readouterr().err and not (tmp_path / "r" / "converted").exists()


def test_unknown_format_and_not_a_run(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    assert cli(tmp_path / "r", "--to", "kmz") == 1 and "kmz" in capsys.readouterr().err
    assert cli(tmp_path, "--to", "netcdf", "-o", tmp_path / "o") == 1
    (tmp_path / "empty").mkdir()
    assert cli(tmp_path / "empty", "--to", "netcdf") == 1 and "outcome.json" in capsys.readouterr().err


def test_output_folder_may_not_be_a_run_folder(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    before = snapshot(tmp_path / "r")
    assert cli(tmp_path / "r", "--to", "netcdf", "-o", tmp_path / "r", "--overwrite") == 1
    assert "run folder" in capsys.readouterr().err and snapshot(tmp_path / "r") == before


@pytest.mark.parametrize("fmt, lib", [("netcdf", "netCDF4"), ("geotiff", "rasterio"), ("gpkg", "pyogrio"), ("xlsx", "openpyxl")])
def test_missing_library_is_one_line_with_the_command(tmp_path, capsys, monkeypatch, fmt, lib):
    import sys
    make_run(tmp_path / "r", sph=True)
    monkeypatch.setitem(sys.modules, lib, None)
    assert cli(tmp_path / "r", "--to", fmt) == 1
    line = [ln for ln in capsys.readouterr().err.splitlines() if lib in ln]
    assert len(line) == 1 and 'pip install "swan-agent[convert]"' in line[0]


@pytest.mark.parametrize("grid", ["regular", "mesh"])
def test_works_without_the_plot_extra(tmp_path, grid):
    """Reading a run must not need matplotlib: it is another optional extra."""
    import subprocess
    import sys
    if not HAVE:
        pytest.skip("needs the convert extra")
    make_run(tmp_path / "r", sph=True, grid=grid)
    code = ("import sys\nfor m in ('matplotlib', 'cmocean'): sys.modules[m] = None\n"
            "from swanagent.cli import main\nsys.exit(main(['convert', sys.argv[1], '--to', 'netcdf,geotiff']))")
    p = subprocess.run([sys.executable, "-c", code, str(tmp_path / "r")], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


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


@pytest.mark.parametrize("line, nautical", [("SET NAUTICAL", True), ("SET LEVEL 1. NAUT", True), ("SET CARTESIAN", False),
                                            ("SET LEVEL 1. &\n NAUTICAL", True), ("SET LEVEL 1. $ not NAUTICAL", False)])
def test_direction_convention_of_the_command_file(tmp_path, line, nautical):
    (tmp_path / "a.swn").write_text(line + "\n", encoding="utf-8")
    assert CV.PL.load_run(tmp_path).nautical is nautical


@pytest.mark.parametrize("grid", ["regular", "compgrid", "curvilinear", "mesh"])
def test_a_location_at_minus_nine_degrees_is_not_an_exception_value(tmp_path, grid):
    """SWAN prints latitude -9 like its exception value; the row of nodes must not vanish."""
    X, Y = make_run(tmp_path / "r", grid=grid, sph=True, y0=-9.02)       # row j=1 lies at -9.0
    assert run_cli(tmp_path / "r", "--to", "netcdf,geotiff,gpkg") == 0
    out = tmp_path / "r" / "converted"
    with _nc(out / "r.nc") as ds, _tif(out / "r.tif") as tif:
        lat = ds["node_lat" if grid == "mesh" else "lat"][:]
        assert np.allclose(np.ma.filled(lat, np.nan), {"regular": Y[:, 0], "compgrid": Y[:, 0], "mesh": Y.ravel()}.get(grid, Y), atol=1e-6)
        assert ds["hs"][:].max() == pytest.approx(3.0) and np.nanmax(tif.read(1)) > 2
    g = _layer(out / "r.gpkg", "points")[1]
    assert (g[0].x, g[0].y) == pytest.approx((X[1, 5], Y[1, 5]), abs=1e-6)


def test_grid_finer_than_the_printed_digits(tmp_path):
    """Cells of 0.0005 degrees: SWAN prints neighbouring nodes with the same coordinates."""
    X, Y = make_run(tmp_path / "r", grid="compgrid", sph=True, step=(0.0005, 0.0005))
    assert run_cli(tmp_path / "r", "--to", "netcdf,geotiff") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert np.allclose(ds["lon"][:], X[0], atol=1e-6) and np.allclose(ds["lat"][:], Y[:, 0], atol=1e-6)
        assert ds["hs"][:].reshape(Y.shape)[1, 5] == pytest.approx(3.0)


def test_direction_convention_ignores_comments_and_reads_nor(tmp_path):
    make_run(tmp_path / "r", sph=True, nautical=False, extra="SET NOR=60 $ not NAUTICAL\n")
    assert run_cli(tmp_path / "r", "--to", "netcdf") == 0
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        d = np.ma.filled(ds["dir"][:], np.nan).reshape(5, 7)
        assert d[1, 0] == pytest.approx((180 + 60 - 359) % 360) and d[1, 1] == pytest.approx(180 + 60 - 1)


def test_times_with_seconds_agree_between_formats(tmp_path):
    make_run(tmp_path / "r", sph=True, times=["20240308.005950", "20240308.013050", "20240308.020000"])
    assert run_cli(tmp_path / "r", "--to", "netcdf,xlsx") == 0
    want = [datetime(2024, 3, 8, 0, 59), datetime(2024, 3, 8, 1, 30), datetime(2024, 3, 8, 2, 0)]
    with _nc(tmp_path / "r" / "converted" / "r.nc") as ds:
        assert [datetime(1970, 1, 1) + timedelta(seconds=float(t)) for t in ds["time"][:]] == want
    import openpyxl
    ws = openpyxl.load_workbook(tmp_path / "r" / "converted" / "r.xlsx")["Time series"]
    assert sorted({c for row in ws.iter_rows(values_only=True) for c in row if isinstance(c, datetime)}) == want


@pytest.mark.parametrize("table", ["pts", "map"])
def test_two_outputs_in_one_minute_leave_out_that_table_only(tmp_path, capsys, table):
    """One location at 00:00:50, 00:01:10 and 00:01:30: the first minute has fewer rows than the second."""
    X, Y = make_run(tmp_path / "r", sph=True, times=T3)
    d, t = tmp_path / "r", ["20240308.000050", "20240308.000110", "20240308.000130"]
    if table == "pts":
        deck = (d / "r.swn").read_text(encoding="utf-8")
        (d / "r.swn").write_text("\n".join(f"POINTS 'PTS' {X[1, 5]:.6f} {Y[1, 5]:.6f}" if ln.startswith("POINTS") else ln
                                           for ln in deck.splitlines()), encoding="utf-8")
        (d / "pts.tab").write_text(_table(["TIME", "XP", "YP", "HS"], [[v, X[1, 5], Y[1, 5], 1.0] for v in t], "PTS", 3))
    else:
        text = (d / "map.tab").read_text()
        for old, new in zip(T3, t):
            text = text.replace(old, new)
        (d / "map.tab").write_text(text)
    assert run_cli(d, "--to", "netcdf,xlsx") == (table == "map")
    assert "same output time twice" in capsys.readouterr().err
    out = d / "converted"
    assert (out / "r.nc").exists() == (table == "pts")
    rows = _rows(_book(out / "r.xlsx")["Points"])
    assert any("PEAK" in map(str, r.values()) for r in rows) == (table == "map")
    assert _rows(_book(out / "r.xlsx")["Transects"])


def test_points_from_a_file_keep_their_names(tmp_path):
    make_run(tmp_path / "r", sph=True, times=T3)
    swn = tmp_path / "r" / "r.swn"
    lines = swn.read_text(encoding="utf-8").splitlines()
    k = next(i for i, ln in enumerate(lines) if ln.startswith("POINTS"))
    v = lines[k].split()[2:]
    (tmp_path / "r" / "pts.loc").write_text("\n".join(f"{a} {b}" for a, b in zip(v[::2], v[1::2])) + "\n")
    lines[k] = "POINTS 'PTS' FILE 'pts.loc'"
    swn.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert run_cli(tmp_path / "r", "--to", "gpkg") == 0
    rows = CV.RS.collect(tmp_path / "r", ("point",))[0]
    assert [r["name"] for r in rows[:4]] == ["PEAK", "=1+1", "DRY", "PEAK"]


def test_interpolated_map_covers_the_whole_grid(tmp_path):
    X, Y = make_run(tmp_path / "r", grid="mesh", step=(30.0, 44.0))      # 176 m is 5.9 pixels of 30 m
    assert run_cli(tmp_path / "r", "--to", "geotiff", "--epsg", UTM) == 0
    with _tif(tmp_path / "r" / "converted" / "r.tif") as ds:
        b = ds.bounds
        assert b.left <= X.min() and b.right >= X.max() and b.bottom <= Y.min() and b.top >= Y.max()


def test_curvilinear_single_exception_value_marks_either_coordinate(tmp_path):
    make_run(tmp_path / "r", grid="curvilinear", sph=True)
    d = tmp_path / "r"
    swn = d / "r.swn"
    swn.write_text(swn.read_text(encoding="utf-8").replace("CURVILINEAR 6 4", "CURVILINEAR 6 4 EXCEPTION -999."), encoding="utf-8")
    g = (d / "g.grd").read_text().split("\n")
    g[0] = " ".join(["-999.", *g[0].split()[1:]])                        # X of node (0, 0) only
    (d / "g.grd").write_text("\n".join(g))
    _, X, Y, _ = CV._comp_grid(CV.PL.load_run(d))
    assert np.isnan(X[0, 0]) and np.isnan(Y[0, 0]) and np.isfinite(X).sum() == X.size - 1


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


def test_each_grid_has_its_own_peak_time_and_names_it(tmp_path):
    """As in the figures of the run: a nest that peaks later is shown at its own time."""
    make_run(tmp_path / "r", sph=True, times=T3, nests=[{"name": "fine"}])
    make_run(tmp_path / "r" / "fine", name="fine", sph=True, times=["20240308.030000", "20240308.060000", "20240308.090000"])
    assert run_cli(tmp_path / "r", "--to", "geotiff") == 0
    for n, t in (("r", "03:00"), ("fine", "06:00")):
        with _tif(tmp_path / "r" / "converted" / f"{n}.tif") as ds:
            assert f"this grid's peak time 2024-03-08 {t} UTC" in ds.descriptions[0] and np.nanmax(ds.read(1)) == 3.5


def test_two_maps_of_one_folder_each_have_their_own_peak_time(tmp_path):
    X, Y = make_run(tmp_path / "r", sph=True, times=T3)
    d, cols = tmp_path / "r", ["TIME", "XP", "YP", "DEP", "HS", "TPS", "DIR"]
    rows = []
    for k, t in enumerate(T3):                    # highest one output later than in the first map
        hs, tp, dr, dep = _field(X, Y, k - 1)
        rows += [[t, *v] for v in zip(*(a.ravel() for a in (X, Y, dep, hs, tp, dr)))]
    (d / "map2.tab").write_text(_table(cols, rows, "M2", 3))
    deck = (d / "r.swn").read_text(encoding="utf-8")
    frame = next(ln for ln in deck.splitlines() if ln.startswith("FRAME")).replace("'MAP'", "'M2'")
    (d / "r.swn").write_text(deck.replace("COMPUTE", f"{frame}\nTABLE 'M2' HEAD 'map2.tab' {' '.join(cols)}\nCOMPUTE"),
                             encoding="utf-8")
    assert run_cli(d, "--to", "geotiff") == 0
    for n, t in (("r", "03:00"), ("r_M2", "06:00")):
        with _tif(d / "converted" / f"{n}.tif") as ds:
            assert f"peak time 2024-03-08 {t} UTC" in ds.descriptions[0] and np.nanmax(ds.read(1)) == 3.5


def test_manifest_lists_only_files_of_this_run(tmp_path, capsys):
    make_run(tmp_path / "a", name="a", sph=True)
    make_run(tmp_path / "b", name="b", sph=True)
    out = tmp_path / "out"

    def listed():
        return [f["file"] for f in json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))["files"]]
    assert run_cli(tmp_path / "a", "--to", "netcdf", "-o", out) == 0
    assert run_cli(tmp_path / "a", "--to", "xlsx", "-o", out) == 0
    assert listed() == ["a.nc", "a.xlsx"] and "another run" not in capsys.readouterr().err
    assert run_cli(tmp_path / "b", "--to", "xlsx", "-o", out) == 0
    assert listed() == ["b.xlsx"] and (out / "a.nc").exists()
    err = capsys.readouterr().err
    assert "a.nc, a.xlsx" in err and "another run" in err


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


# ------------------------------------------------------------------ GeoTIFF
BANDS = ["hs_peak_time", "hs_max", "tp_peak_time", "dir_peak_time", "depth_peak_time"]


def _tif(p):
    return pytest.importorskip("rasterio").open(p)


def _at(ds, band, x, y):
    return next(ds.sample([(x, y)], indexes=band))[0]


@pytest.mark.parametrize("sph", [True, False])
def test_geotiff_regular_grid_is_north_up_with_nodes_at_pixel_centres(tmp_path, sph):
    X, Y = make_run(tmp_path / "r", sph=sph, times=T3)
    assert run_cli(tmp_path / "r", "--to", "geotiff", *([] if sph else ["--epsg", UTM])) == 0
    with _tif(tmp_path / "r" / "converted" / "r.tif") as ds:
        dx, dy = (0.01, 0.02) if sph else (50.0, 80.0)
        assert ds.crs.to_epsg() == (4326 if sph else UTM) and (ds.height, ds.width) == X.shape
        t = ds.transform
        assert (t.a, t.e) == pytest.approx((dx, -dy)) and (t.b, t.d) == (0, 0)
        assert t.c == pytest.approx(X[0, 0] - dx / 2, abs=1e-6) and t.f == pytest.approx(Y[-1, 0] + dy / 2, abs=1e-6)
        assert [d.split(":")[0] for d in ds.descriptions] == BANDS and list(ds.units) == ["m", "m", "s", "degree", "m"]
        assert "2024-03-08 03:00 UTC" in ds.descriptions[0] and "not one moment" in ds.descriptions[1]
        want = _field(X, Y, 1)
        for b, a in ((1, want[0]), (2, want[0]), (3, want[1]), (4, want[2]), (5, want[3])):
            for j in range(5):
                for i in range(7):
                    v = _at(ds, b, X[j, i], Y[j, i])
                    assert np.isnan(v) if (j, i) == (0, 0) else v == pytest.approx(a[j, i], abs=1e-4)
        hs = ds.read(1)
        assert np.unravel_index(np.nanargmax(hs), hs.shape) == (3, 5)        # node j=1 is the 4th row from the north
        assert ds.tags()["interpolated"] == "no" and "bed slope" in ds.tags()["guessed_inputs"]


def test_geotiff_in_metres_needs_epsg_and_other_formats_go_on(tmp_path, capsys):
    make_run(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "geotiff,netcdf") == 1
    err = capsys.readouterr().err
    assert "--epsg" in err and "metres" in err and "geotiff" in err
    assert sorted(p.name for p in (tmp_path / "r" / "converted").iterdir()) == ["convert_manifest.json", "r.nc"]


@pytest.mark.parametrize("code, say", [(4326, "not a projection"), (2263, "not in metres"), (999999, "no such code")])
def test_wrong_epsg_is_refused(tmp_path, capsys, code, say):
    pytest.importorskip("pyproj")
    make_run(tmp_path / "r")
    assert run_cli(tmp_path / "r", "--to", "geotiff", "--epsg", code) == 1
    assert say in capsys.readouterr().err and not (tmp_path / "r" / "converted").exists()


def test_epsg_outside_its_area_warns_in_the_file_too(tmp_path, capsys):
    make_run(tmp_path / "r", x0=0.0, y0=0.0)
    assert run_cli(tmp_path / "r", "--to", "geotiff", "--epsg", UTM) == 0
    assert "area of use" in capsys.readouterr().err
    with _tif(tmp_path / "r" / "converted" / "r.tif") as ds:
        assert "area of use" in ds.tags()["warnings"]


def test_epsg_on_a_lonlat_run_is_refused(tmp_path, capsys):
    make_run(tmp_path / "r", sph=True)
    assert run_cli(tmp_path / "r", "--to", "netcdf", "--epsg", UTM) == 1 and "EPSG:4326" in capsys.readouterr().err


@pytest.mark.parametrize("grid, angle, sph", [("rotated", 30.0, False), ("curvilinear", 0.0, False),
                                              ("mesh", 0.0, True), ("mesh", 20.0, False)])
def test_geotiff_other_grids_are_interpolated_and_say_so(tmp_path, capsys, grid, angle, sph):
    X, Y = make_run(tmp_path / "r", grid=grid, angle=angle, sph=sph, times=T3, nx=12, ny=9)
    assert run_cli(tmp_path / "r", "--to", "geotiff", *([] if sph else ["--epsg", UTM])) == 0
    assert "interpolated" in capsys.readouterr().out
    out = tmp_path / "r" / "converted"
    with _tif(out / "r.tif") as ds:
        assert ds.tags()["interpolated"].startswith("yes") and all("interpolated" in d for d in ds.descriptions)
        t, hs, dr = ds.transform, ds.read(1), ds.read(4)
        assert t.e < 0 and t.b == t.d == 0
        # highest pixel next to the highest node, and never above it
        r, c = np.unravel_index(np.nanargmax(hs), hs.shape)
        px, py = t.c + (c + 0.5) * t.a, t.f + (r + 0.5) * t.e
        assert abs(px - X[1, 10]) <= abs(t.a) and abs(py - Y[1, 10]) <= abs(t.e) and 2.0 < np.nanmax(hs) <= 3.5
        # directions of 359 and 1 meet at north, never at 180
        assert np.nanmin(np.cos(np.radians(dr))) > 0.999 and np.nanmin(dr) >= 0 and np.nanmax(dr) < 360
        # nothing outside the domain or next to the dry node
        assert np.isnan(_at(ds, 1, X[0, 0], Y[0, 0]))
        if angle:
            assert np.isnan(hs[0, 0]) and np.isnan(hs[-1, -1])
        assert 0.3 < np.isfinite(hs).mean() < 1.0
    chk = json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))["files"][0]["check"]
    assert chk["interpolated"] is True and 0 <= chk["node_difference"]["mean_abs"] <= chk["node_difference"]["max_abs"]


def test_resampling_reproduces_a_plane_and_leaves_holes_open():
    """Linear interpolation is exact for a plane; a hole in the mesh (an island) stays empty."""
    J, I = np.mgrid[0:7, 0:7]
    x, y = (I * 10.0).ravel(), (J * 10.0).ravel()
    tri = CV._cell_triangles(x.reshape(7, 7), y.reshape(7, 7))
    c = x[tri].mean(1), y[tri].mean(1)
    tri = tri[~((c[0] > 20) & (c[0] < 40) & (c[1] > 20) & (c[1] < 40))]
    at = CV._Resample(x, y, tri, 3.0)
    got = at(0.2 * x - 0.1 * y + 5)
    px, py = np.meshgrid(at.x0 + 3.0 * np.arange(at.nx), at.y1 - 3.0 * np.arange(at.ny))
    ok = np.isfinite(got)
    assert np.allclose(got[ok], (0.2 * px - 0.1 * py + 5)[ok])
    assert np.array_equal(ok, ~((px > 20) & (px < 40) & (py > 20) & (py < 40)))


def test_partly_failed_conversion_keeps_the_good_files(tmp_path, capsys, monkeypatch):
    make_run(tmp_path / "r", sph=True)
    s, per, _, chk = CV.FORMATS["geotiff"]

    def broken(path, d, g):
        path.write_bytes(b"half")
        raise OSError("disk full")
    monkeypatch.setitem(CV.FORMATS, "geotiff", (s, per, broken, chk))
    assert run_cli(tmp_path / "r", "--to", "geotiff,netcdf") == 1
    assert "disk full" in capsys.readouterr().err
    out = tmp_path / "r" / "converted"
    assert sorted(p.name for p in out.iterdir()) == ["convert_manifest.json", "r.nc"]
    man = json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))
    assert [f["format"] for f in man["failed"]] == ["geotiff"] and [f["file"] for f in man["files"]] == ["r.nc"]


# ------------------------------------------------------------------ GeoPackage
def _layer(p, name, **k):
    raw = pytest.importorskip("pyogrio").raw
    shapely = pytest.importorskip("shapely")
    meta, _, geom, cols = raw.read(p, layer=name, **k)
    return meta, (shapely.from_wkb(geom) if geom is not None else None), dict(zip(meta["fields"], cols))


OBST = ("$ obstacle west (estimated)\nOBSTACLE TRANSM 0.2 REFL 0.3 LINE 676500 9226200 676600 9226300\n"
        "$ obstacle pier\nOBSTACLE DAM GODA 3. 2.6 0.15 LINE 676450 9226200 676450 9226300\n")


def test_geopackage_layers_locations_and_values(tmp_path):
    X, Y = make_run(tmp_path / "r", times=T3, extra=OBST, nests=[{"name": "fine"}],
                    notes=["obstacle west: position and shape are ESTIMATED, not surveyed",
                           "obstacle west: user note: traced from a photo"])
    make_run(tmp_path / "r" / "fine", name="fine", grid="mesh", times=T3, step=(10.0, 10.0))
    (tmp_path / "r" / "zones.json").write_text(json.dumps([{"name": "bay", "polygons": [
        [[676410, 9226130], [676500, 9226130], [676500, 9226200]], [[676600, 9226300], [676650, 9226300], [676650, 9226350]]]}]))
    assert run_cli(tmp_path / "r", "--to", "gpkg", "--epsg", UTM) == 0
    p = tmp_path / "r" / "converted" / "r.gpkg"
    raw = pytest.importorskip("pyogrio").raw
    import pyogrio
    assert {n for n, _ in pyogrio.list_layers(p)} == {"points", "transects", "zones", "obstacles", "grid_outlines", "run_info"}
    meta, g, f = _layer(p, "points")
    assert meta["crs"] == f"EPSG:{UTM}" and list(f["name"]) == ["PEAK", "=1+1", "DRY"] * 2 and list(f["grid"]) == ["r"] * 3 + ["fine"] * 3
    assert (g[0].x, g[0].y) == pytest.approx((X[1, 5], Y[1, 5]), abs=1e-5)         # not SWAN's whole metres
    assert f["hs_m"][0] == pytest.approx(3.5) and f["dir_deg"][0] == 359 and np.isnan(f["hs_m"][2]) and np.isnan(f["dep_m"][2])
    assert f["time_of_highest_hs_utc"][0] == np.datetime64("2024-03-08T03:00") and np.isnat(f["time_of_highest_hs_utc"][2])
    _, g, f = _layer(p, "transects")
    assert list(f["name"]) == ["T1", "T1"] and g[0].geom_type == "LineString" and len(g[0].coords) == 5
    assert g[0].coords[-1] == pytest.approx((X[2, -1], Y[2, -1]), abs=1e-5) and f["highest_hs_m"][0] == pytest.approx(2.5)
    _, g, f = _layer(p, "zones")
    assert list(f["name"]) == ["bay"] and len(g[0].geoms) == 2 and g[0].area == pytest.approx(3150 + 1250)
    _, g, f = _layer(p, "obstacles")
    assert list(f["name"]) == ["west", "pier"] and list(f["estimated"]) == [True, False]
    assert "traced from a photo" in f["note"][0] and "ESTIMATED" in f["note"][0]
    assert f["transmission"][0] == pytest.approx(0.2) and np.isnan(f["transmission"][1]) and list(f["transmission_type"]) == ["constant", "dam"]
    assert g[0].coords[:] == [(676500, 9226200), (676600, 9226300)]
    _, g, f = _layer(p, "grid_outlines")
    assert list(f["grid"]) == ["r", "fine"] and list(f["parent"]) == [None, "r"]
    assert g[0].area == pytest.approx(300 * 320) and g[1].area == pytest.approx(60 * 40)
    _, g, f = _layer(p, "run_info")
    info = dict(zip(f["key"], f["value"]))
    assert g is None and info["run_status"] == "PASS" and "west" in info["guessed_inputs"] and info["time_zone"] == "UTC"


def test_geopackage_lonlat_stationary_and_metres_refused(tmp_path, capsys):
    X, Y = make_run(tmp_path / "a", sph=True)
    assert run_cli(tmp_path / "a", "--to", "gpkg") == 0
    meta, g, f = _layer(tmp_path / "a" / "converted" / "r.gpkg", "points")
    assert meta["crs"] == "EPSG:4326" and (g[0].x, g[0].y) == pytest.approx((X[1, 5], Y[1, 5]), abs=1e-6)
    assert "time_of_highest_hs_utc" not in f
    make_run(tmp_path / "b")
    assert run_cli(tmp_path / "b", "--to", "gpkg") == 1 and "--epsg" in capsys.readouterr().err


def test_distance_along_a_line_is_in_metres_on_lonlat_runs_too(tmp_path):
    """SWAN 41.51 prints Dist in m, also with spherical coordinates."""
    make_run(tmp_path / "r", sph=True)
    assert run_cli(tmp_path / "r", "--to", "gpkg,xlsx") == 0
    out = tmp_path / "r" / "converted"
    _, _, f = _layer(out / "r.gpkg", "transects")
    assert not [c for c in f if c.startswith("dist") and "deg" in c]
    row = _rows(_book(out / "r.xlsx")["Transects"])[-1]
    assert row["Distance along the line (m)"] == 1000 and "Longitude (deg)" in row


def test_outline_of_a_mesh_keeps_its_hole():
    pytest.importorskip("shapely")
    J, I = np.mgrid[0:7, 0:7]
    x, y = (I * 10.0).ravel(), (J * 10.0).ravel()
    tri = CV._cell_triangles(x.reshape(7, 7), y.reshape(7, 7))
    cx, cy = x[tri].mean(1), y[tri].mean(1)
    p = CV._outline_polygon(x, y, tri[~((cx > 20) & (cx < 40) & (cy > 20) & (cy < 40))])
    assert p.area == pytest.approx(3600 - 400)


# ------------------------------------------------------------------ Excel
def _book(p):
    return pytest.importorskip("openpyxl").load_workbook(p)


def _rows(ws):
    head, *rows = ws.iter_rows(values_only=True)
    return [dict(zip(head, r)) for r in rows]


def test_excel_sheets_numbers_dates_and_text(tmp_path):
    X, Y = make_run(tmp_path / "r", times=T3, notes=["assumption: sea level 0.3 m"])
    t1 = tmp_path / "r" / "t1.tab"                     # a dry station keeps its place along the line
    t1.write_text(t1.read_text().replace("0  9  1  8  10", "0  -99  -9  -9  -999"))
    assert run_cli(tmp_path / "r", "--to", "xlsx") == 0        # metres, no --epsg: allowed, and said
    wb = _book(tmp_path / "r" / "converted" / "r.xlsx")
    assert wb.sheetnames == ["Summary", "Points", "Time series", "Transects", "Warnings and assumptions"]
    info = {r[0]: r[1] for r in wb["Summary"].iter_rows(values_only=True)}
    assert info["run"] == "r" and "not given" in info["projection"] and info["time_zone"] == "UTC"
    hs, tm = "Significant wave height (m)", "Time (UTC)"
    pts = _rows(wb["Points"])
    assert [r["Name"] for r in pts] == ["PEAK", "=1+1", "DRY"] and pts[0][hs] == 3.5 and pts[2][hs] is None
    assert pts[0]["Time of highest Hs (UTC)"] == datetime(2024, 3, 8, 3) and pts[0]["x (m)"] == pytest.approx(X[1, 5], abs=1e-5)
    name = next(c for c in wb["Points"]["C"] if c.value == "=1+1")
    assert name.data_type == "s"                       # text, not a formula
    ts = _rows(wb["Time series"])
    assert len(ts) == 9 and [r[tm] for r in ts[::3]] == [datetime(2024, 3, 8, h) for h in (0, 3, 6)]
    assert [r[hs] for r in ts[::3]] == [3.0, 3.5, 3.0]
    tr = _rows(wb["Transects"])
    assert len(tr) == 15 and tr[0][hs] is None and tr[0]["Distance along the line (m)"] == 0 and tr[4][hs] == 2.0
    text = {(r["Subject"], r["Text"]) for r in _rows(wb["Warnings and assumptions"])}
    assert {("guessed input", "bed slope guessed"), ("defaulted input", "bottom friction: default"),
            ("extrapolated", "100-year value extrapolated"), ("assumption", "sea level 0.3 m")} <= text


def test_excel_stops_at_the_row_limit(tmp_path, capsys, monkeypatch):
    make_run(tmp_path / "r", sph=True, times=T3)
    monkeypatch.setattr(CV, "MAX_ROWS", 9)             # 9 rows of data and the header do not fit
    assert run_cli(tmp_path / "r", "--to", "xlsx") == 1
    err = capsys.readouterr().err
    assert "Time series" in err and "10 rows" in err and not list((tmp_path / "r" / "converted").glob("*.xlsx"))


def test_excel_drops_control_characters(tmp_path):
    make_run(tmp_path / "r", sph=True, notes=["bad \x07 bell"])
    assert run_cli(tmp_path / "r", "--to", "xlsx") == 0
    rows = _rows(_book(tmp_path / "r" / "converted" / "r.xlsx")["Warnings and assumptions"])
    assert any(r["Text"] == "bad  bell" for r in rows)


# ------------------------------------------------------------------ all formats together
def test_every_format_carries_fail_and_agrees_on_the_highest_wave(tmp_path):
    X, Y = make_run(tmp_path / "r", sph=True, times=T3, status="FAIL", error="SWAN stopped early")
    assert run_cli(tmp_path / "r", "--to", ALL, "--allow-fail") == 0
    out = tmp_path / "r" / "converted"
    man = json.loads((out / "convert_manifest.json").read_text(encoding="utf-8"))
    assert man["run_status"] == "FAIL" and {f["format"] for f in man["files"]} == set(ALL.split(","))
    for f in man["files"]:
        assert f["check"]["file"]["hs_max"] == pytest.approx(3.5)
        assert (f["check"]["file"]["hs_max_x"], f["check"]["file"]["hs_max_y"]) == pytest.approx((X[1, 5], Y[1, 5]), abs=1e-6)
    with _nc(out / "r.nc") as ds, _tif(out / "r.tif") as tif:
        assert ds.run_status == "FAIL" and tif.tags()["run_status"] == "FAIL"
    info = {r[0]: r[1] for r in _book(out / "r.xlsx")["Summary"].iter_rows(values_only=True)}
    f = _layer(out / "r.gpkg", "run_info")[2]
    assert info["run_status"] == "FAIL" and dict(zip(f["key"], f["value"]))["run_status"] == "FAIL"


def _batch_runner(req, rundir, threads, timeout, plot, theme=None):
    """Stands in for SWAN; at module level because a batch runs it in a worker process."""
    made = Path(req).parent / "made"
    make_run(made, name="x", sph=True)
    Path(rundir).mkdir(parents=True, exist_ok=True)
    for p in made.iterdir():
        p.replace(Path(rundir) / p.name)
    made.rmdir()
    return "PASS"


_batch_runner.bindings = lambda req: []
_batch_runner.solver = lambda threads, mpi: json.loads(
    (Path(__file__).parent / "fixtures" / "solver_identity" / "serial_reference.json").read_text())


def test_batch_reuse_and_run_record_survive_a_conversion(tmp_path):
    """The default output folder lies in the run folder; a batch must still reuse the run and
    its record must still be valid."""
    from swanagent import batch, runrecord
    (tmp_path / "x.yaml").write_text("name: x\n")

    def go():
        return batch.run_batch([str(tmp_path / "x.yaml")], tmp_path / "out", runner=_batch_runner, plot=False,
                               log=lambda *a, **k: None)["x"]
    rd = tmp_path / "out" / "x"
    first = go()
    assert first["action"] == "ran", first
    before = snapshot(rd)
    assert run_cli(rd, "--to", ALL) == 0
    assert snapshot(rd) == before and go()["action"] == "reused" and (rd / "converted" / "x.nc").exists()
    assert runrecord.read(rd)[1] == []
