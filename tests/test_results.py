"""Tidy results file per run (results.csv / results.parquet + results_meta.json)."""
import json
import os
from pathlib import Path

import pytest

from swanagent import pipeline as PL
from swanagent import results as RS
from swanagent.cli import main

try:
    from swanagent.paths import swan_exe
    swan_exe()
    HAVE_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") != "1"
except Exception:  # noqa: BLE001
    HAVE_SWAN = False

EX = Path(__file__).resolve().parents[1] / "examples"


def _fake_run(d: Path):
    """A hand-made finished run: a points table and a map, with a nest folder."""
    d.mkdir(parents=True)
    (d / "r.swn").write_text("PROJ 'r' 'A1'\nPOINTS 'PTS' 1. 1. 2. 2.\nFRAME 'MAP' 0. 0. 0. 2. 2. 1 1\n"
                             "TABLE 'PTS' HEAD 'r_pts.tab' TIME XP YP HS TPS\n"
                             "TABLE 'MAP' HEAD 'r_map.tab' XP YP HS\nCOMPUTE NONSTAT 20240101.000000 1 HR 20240101.010000\nSTOP\n")
    (d / "PTS.names").write_text("A\nB\n")
    hdr = "%\n%\n% Run:A1 Table:{t} SWAN version:41.51\n%\n%  {c}\n%  {u}\n%\n"
    (d / "r_pts.tab").write_text(hdr.format(t="PTS", c="Time Xp Yp Hsig TPsmoo", u="[] [m] [m] [m] [sec]")
                                 + "20240101.000000 1. 1. 1.0 8.\n20240101.000000 2. 2. -9. -9.\n"
                                   "20240101.010000 1. 1. 1.5 9.\n20240101.010000 2. 2. 0.5 -9.\n")
    (d / "r_map.tab").write_text(hdr.format(t="MAP", c="Xp Yp Hsig", u="[m] [m] [m]")
                                 + "0. 0. 0.2\n2. 0. 0.4\n0. 2. -9.\n2. 2. 0.3\n")
    (d / "outcome.json").write_text(json.dumps({"name": "r", "status": "PASS", "convention": "nautical",
                                                "coordinates": "cartesian",
                                                "nests": [{"name": "fine", "nests": []}]}))
    (d / "fine").mkdir()
    (d / "fine" / "fine.swn").write_text("PROJ 'fine' 'A1'\nFRAME 'MAP' 0. 0. 0. 1. 1. 1 1\n"
                                         "TABLE 'MAP' HEAD 'fine_map.tab' XP YP HS\nCOMPUTE\nSTOP\n")
    (d / "fine" / "fine_map.tab").write_text(hdr.format(t="MAP", c="Xp Yp Hsig", u="[m] [m] [m]")
                                             + "0. 0. 0.1\n1. 0. 0.1\n0. 1. 0.1\n1. 1. 0.1\n")
    (d / "fine" / "outcome.json").write_text(json.dumps({"name": "fine", "status": "WARN"}))
    (d / "fine" / "zones.json").write_text(json.dumps([{"name": "z", "polygons": [[[0, 0], [1, 0], [1, 1]]]}]))


def test_collect_rows_and_meta(tmp_path):
    _fake_run(tmp_path / "r")
    rows, meta = RS.collect(tmp_path / "r")
    pts = [r for r in rows if r["kind"] == "point"]
    assert [(r["name"], r["time"], r["hs"]) for r in pts] == [
        ("A", "2024-01-01 00:00", 1.0), ("B", "2024-01-01 00:00", None),
        ("A", "2024-01-01 01:00", 1.5), ("B", "2024-01-01 01:00", 0.5)]
    maps = [r for r in rows if r["kind"] == "map"]
    assert len(maps) == 8 and {r["grid"] for r in maps} == {"r", "fine"}
    assert meta["columns"][:5] == RS.FIXED and "hs" in meta["columns"] and meta["units"]["hs"] == "m"
    assert [g["name"] for g in meta["grids"]] == ["r", "fine"] and meta["grids"][1]["parent"] == "r"
    assert meta["zones"]["fine"][0]["name"] == "z" and meta["direction_convention"].startswith("nautical")


def test_write_csv_and_load(tmp_path):
    pd = pytest.importorskip("pandas")
    _fake_run(tmp_path / "r")
    assert main(["results", str(tmp_path / "r"), "--format", "csv"]) == 0
    df = RS.load(tmp_path / "r")
    assert len(df) == 12 and pd.isna(df.loc[(df.name == "B") & (df.time == "2024-01-01 00:00"), "hs"]).all()
    assert df.attrs["meta"]["file"] == "results.csv"
    assert df.loc[(df.kind == "point") & (df.name == "A"), "hs"].max() == 1.5


@pytest.mark.parametrize("xp, yp, dist", [("676400.4", "9226123.4", "12345.67"),      # UTM
                                          ("106.54328", "-6.98895", "0.0012345")])     # lon/lat
def test_csv_keeps_coordinates_as_in_the_table(tmp_path, xp, yp, dist):
    """The CSV holds the table's own digits: 6 significant figures moved a UTM northing by 3.4 m."""
    pytest.importorskip("pandas")
    d = tmp_path / "r"
    d.mkdir()
    (d / "r.swn").write_text(f"PROJ 'r' 'A1'\nCURVE 'T' {xp} {yp} 1 {xp} {yp}\n"
                             "TABLE 'T' HEAD 't.tab' XP YP DIST DEP HS\nCOMPUTE\nSTOP\n")
    (d / "t.tab").write_text("%\n%\n% Run:A1 Table:T SWAN version:41.51\n%\n%  Xp Yp Dist Depth Hsig\n"
                             f"%  [m] [m] [m] [m] [m]\n%\n{xp} {yp} {dist} 1746.7361 1.23456\n")
    (d / "outcome.json").write_text(json.dumps({"name": "r", "status": "PASS"}))
    text = RS.write(d, "csv").read_text(encoding="utf-8")
    assert text.splitlines()[1].split(",")[5:] == [xp, yp, dist, "1746.7361", "1.23456"]
    row = RS.load(d).iloc[0]
    assert (row.xp, row.yp, row.dist) == (float(xp), float(yp), float(dist))


def test_write_parquet_keeps_meta(tmp_path):
    pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    _fake_run(tmp_path / "r")
    p = RS.write(tmp_path / "r", "parquet")
    assert p.name == "results.parquet" and not (tmp_path / "r" / "results.csv").exists()
    meta = json.loads(pq.read_schema(p).metadata[b"swanagent"])
    assert meta["run"] == "r" and meta["rows"] == 12


@pytest.mark.skipif(not HAVE_SWAN, reason="no SWAN executable")
def test_request_writes_results(tmp_path):
    pytest.importorskip("pandas")
    out = PL.run_request(str(EX / "sloping_beach.yaml"), tmp_path / "run")
    assert out.status in ("PASS", "WARN")
    df = RS.load(tmp_path / "run")
    assert set(df.kind) == {"point", "transect", "map"}
    assert list(df.loc[df.kind == "point", "name"]) == ["P1", "P2", "P3"]
    assert (df.loc[df.kind == "point", "hs"] > 0).all()
