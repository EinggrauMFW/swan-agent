"""Fixes found running the agent at a second real site (Demak, Java Sea, Dec 2026)."""
import json

import numpy as np
import pytest

from swanagent import pipeline as PL
from swanagent import providers as PV

xr = pytest.importorskip("xarray")


def _era5(path, tp_missing_cells=()):
    """Tiny ERA5-like file: 2x3 cells, 4 hours; chosen cells have Hs but no peak period."""
    t = np.array(["2025-01-26T00", "2025-01-26T01", "2025-01-26T02", "2025-01-26T03"], "datetime64[ns]")
    lat = np.array([-6.5, -6.25], "f4")
    lon = np.array([110.25, 110.5, 110.75], "f4")
    shape = (len(t), len(lat), len(lon))
    hs = np.full(shape, 1.0, "f4")
    tp = np.full(shape, 5.0, "f4")
    tm = np.full(shape, 4.0, "f4")
    for (i, j) in tp_missing_cells:
        tp[:, i, j] = np.nan
    ds = xr.Dataset({
        "significant_height_of_combined_wind_waves_and_swell": (("time", "latitude", "longitude"), hs),
        "peak_wave_period": (("time", "latitude", "longitude"), tp),
        "mean_wave_direction": (("time", "latitude", "longitude"), np.full(shape, 300.0, "f4")),
        "wave_spectral_directional_width": (("time", "latitude", "longitude"), np.full(shape, 0.5, "f4")),
        "mean_wave_period": (("time", "latitude", "longitude"), tm),
    }, coords={"time": t, "latitude": lat, "longitude": lon})
    ds.to_netcdf(path)
    return path


def _grid():
    return PV.Grid(110.3, -6.6, 0.5, 0.3, 50, 30)


def test_era5_tpar_prefers_cells_with_peak_period(tmp_path):
    # the cell nearest the N-side east end (110.75, -6.25) has Hs but no Tp, as in the Java Sea
    f = _era5(tmp_path / "e.nc", tp_missing_cells=[(1, 2)])
    bp = PV.ERA5BoundaryTPAR(str(f), _grid(), 0.25, "2025-01-26T00", "2025-01-26T03")
    bp.conditions(["N"], tmp_path, "t")
    text = "".join(p.read_text() for p in tmp_path.glob("t_*.tpar"))
    assert "nan" not in text.lower()
    assert all(pt["era5"]["longitude"] != pytest.approx(110.75) or pt["era5"]["latitude"] != pytest.approx(-6.25)
               for pt in bp.points)


def test_era5_tpar_fills_tp_from_mean_period_when_no_cell_has_it(tmp_path):
    f = _era5(tmp_path / "e.nc", tp_missing_cells=[(i, j) for i in range(2) for j in range(3)])
    bp = PV.ERA5BoundaryTPAR(str(f), _grid(), 0.25, "2025-01-26T00", "2025-01-26T03")
    bp.conditions(["N"], tmp_path, "t")
    rows = [ln.split() for p in sorted(tmp_path.glob("t_*.tpar")) for ln in p.read_text().splitlines()[1:]]
    assert rows and all(float(r[2]) == pytest.approx(4.0 * 1.15) for r in rows)
    assert any("peak period missing" in n for n in bp.notes)


def test_ffill():
    a = PV._ffill(np.array([np.nan, 2.0, np.nan, 3.0, np.nan]), 9.0)
    assert a.tolist() == [2.0, 2.0, 2.0, 3.0, 3.0]
    assert PV._ffill(np.array([np.nan, np.nan]), 9.0).tolist() == [9.0, 9.0]


def test_all_hs_zero_flags_dead_runs():
    dead = [{"rows": [{"hs": 0.0, "peak": {"hs": 0.0}}], "stats": {}},
            {"rows": [], "stats": {"hs_max": 0.0, "run_hs_max": 0.0}}]
    assert PL._all_hs_zero(dead)
    live = json.loads(json.dumps(dead))
    live[1]["stats"]["run_hs_max"] = 0.4          # waves only at the start, then gone: still dead
    assert PL._all_hs_zero(live)
    live[1]["stats"]["hs_max"] = 0.4
    assert not PL._all_hs_zero(live)
    assert not PL._all_hs_zero([{"rows": [{"hs": None}], "stats": {}}])


def test_mud_layer_capped_by_depth():
    from swanagent import request as R
    g = PV.Grid(0.0, 0.0, 1000.0, 1000.0, 10, 10)
    bathy = PV.LinearSlope(0.1, 5.0, "x", 0.0, 1000.0)
    arr, n = R._cap_mud(np.full((11, 11), 0.3), g, bathy, -0.05, 0.5)
    X, _ = g.coords_2d()
    h = 0.1 + 4.9 * X / 1000.0 - 0.05
    assert np.all(arr <= 0.5 * h + 1e-9)
    assert arr.max() == pytest.approx(0.3) and n > 0


def test_mud_request_note(tmp_path):
    from swanagent import request as R
    req = {"name": "m", "domain": {"origin": [0, 0], "length": [1000, 1000], "resolution": 100},
           "bathymetry": {"slope": {"start": 5.0, "end": 0.1, "axis": "x"}},
           "waves": {"hs": 0.5, "tp": 4, "dir": 270}, "mud": {"layer": 0.3}}
    spec, notes = R.build(req, tmp_path)
    assert spec["physics"]["mud"] is True  # layer now comes from INPGRID MUDLAYER
    assert any("mud layer capped" in n for n in notes)


def test_all_hs_zero_accepts_table_summaries():
    from swanagent.summary import PointRow, TableSummary
    import dataclasses
    fields = {f.name for f in dataclasses.fields(PointRow)}
    row = PointRow(**{k: (0.0 if k == "hs" else None) for k in fields if k not in ("extra", "peak")})
    t = TableSummary("a.tab", "PTS", "points", None, None, rows=[row])
    assert PL._all_hs_zero([t])


def test_stofs_mesh_cache_path(tmp_path):
    from swanagent.tide import _mesh_cache_path
    assert _mesh_cache_path(None, 10, (1, 2, 3, 4)) is None
    p = _mesh_cache_path(tmp_path / "data" / "stofs.nc", 12785004, (110.0, -7.1, 110.9, -6.3))
    assert p.parent == tmp_path / "data" and p.name.startswith(".stofs_nodes_12785004_110.00_-7.10")


def test_request_yaml_with_bom(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_bytes("\ufeff# comment\nname: bom\n".encode("utf-8"))
    assert PL.load_spec(f) == {"name": "bom"}


def test_stofs_parallel_chunk_read_matches_h5py(tmp_path):
    h5py = pytest.importorskip("h5py")
    fsspec = pytest.importorskip("fsspec")
    from swanagent.tide import _parallel_read
    f = tmp_path / "z.nc"
    rng = np.random.default_rng(1)
    z = rng.normal(size=(5, 1000))
    with h5py.File(f, "w") as h:
        h.create_dataset("zeta", data=z, chunks=(1, 128), compression="gzip", shuffle=True)
        h.create_dataset("x", data=z[0], chunks=(128,), compression="gzip", shuffle=True)
    fs = fsspec.filesystem("file")
    with h5py.File(f, "r") as h:
        rows = _parallel_read(fs, str(f), h["zeta"], 300, 777, [1, 4])
        assert np.array_equal(rows[0], z[1, 300:777]) and np.array_equal(rows[1], z[4, 300:777])
        assert np.array_equal(_parallel_read(fs, str(f), h["x"], 0, 1000)[0], z[0])


def test_mud_cap_uses_shallowest_neighbour():
    from swanagent import request as R
    g = PV.Grid(0.0, 0.0, 1000.0, 1000.0, 10, 10)
    bathy = PV.LinearSlope(0.1, 5.0, "x", 0.0, 1000.0)
    arr, _ = R._cap_mud(np.full((11, 11), 0.3), g, bathy, 0.0, 0.5)
    X, _ = g.coords_2d()
    h_left = 0.1 + 4.9 * np.clip(X - 100.0, 0, None) / 1000.0   # depth one cell shoreward
    assert np.all(arr <= 0.5 * h_left + 1e-9)


def test_nan_in_tables(tmp_path):
    (tmp_path / "a.tab").write_text("% header nan\n20250126.000000 1.0 0.5\n20250126.110000 0.0 NaN\n")
    (tmp_path / "b.tab").write_text("% ok\n20250126.000000 1.0 0.5\n")
    assert PL._nan_in_tables(tmp_path, [{"file": "b.tab"}]) is None
    n, first = PL._nan_in_tables(tmp_path, [{"file": "a.tab"}, {"file": "b.tab"}])
    assert n == 1 and first == "a.tab 20250126.110000"
