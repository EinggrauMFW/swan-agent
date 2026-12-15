"""swanagent sweep: variant requests, path lookup, comparison table."""
import csv
import json
import os
from pathlib import Path

import pytest
import yaml

from swanagent import sweep as SW
from swanagent.cli import main

try:
    from swanagent.paths import swan_exe
    swan_exe()
    HAVE_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") != "1"
except Exception:  # noqa: BLE001
    HAVE_SWAN = False

PORT = {
    "name": "port", "domain": {"origin": [0, 0], "length": [1000, 1000], "resolution": 100},
    "bathymetry": {"depth": 10}, "waves": {"hs": 2, "tp": 10, "dir": 270},
    "nests": [{"name": "harb", "domain": {"origin": [200, 200], "length": [500, 500], "resolution": 20},
               "nests": [{"name": "basin", "domain": {"origin": [300, 300], "length": [200, 200], "resolution": 5},
                          "obstacles": [{"name": "west_bw", "line": [[320, 300], [320, 450]], "crest": 3,
                                         "transmission": "goda"}]}]}],
}


def test_parse_set_and_paths():
    assert SW.parse_set("obstacles.0.crest=2,3.5,true,goda") == ("obstacles.0.crest", [2, 3.5, True, "goda"])
    for bad in ("crest", "=2", "a.b=2,,3"):
        with pytest.raises(SW.SweepError):
            SW.parse_set(bad)
    v = SW.variants(PORT, [("obstacles.west_bw.crest", [2, 4])], stem="port")
    assert [n for n, _, _ in v] == ["port_crest2", "port_crest4"]
    assert v[0][1]["nests"][0]["nests"][0]["obstacles"][0]["crest"] == 2      # found in the nest
    assert PORT["nests"][0]["nests"][0]["obstacles"][0]["crest"] == 3        # base untouched
    v = SW.variants(PORT, [("nests.harb.nests.basin.obstacles.0.crest", [1]), ("waves.hs", [1, 3])], stem="p")
    assert [n for n, _, _ in v] == ["p_crest1_hs1", "p_crest1_hs3"]
    assert [n for n, _, _ in SW.variants(PORT, [("waves.hs", [1, 2]), ("waves.tp", [8, 12])], zip_=True)] == [
        "run_hs1_tp8", "run_hs2_tp12"]
    v = SW.variants(PORT, [("waves.spread", [20])])                           # new key under an existing one
    assert v[0][1]["waves"]["spread"] == 20
    with pytest.raises(SW.SweepError, match="not found"):
        SW.variants(PORT, [("obstacles.east_bw.crest", [2])])
    with pytest.raises(SW.SweepError, match="same number"):
        SW.variants(PORT, [("waves.hs", [1, 2]), ("waves.tp", [8])], zip_=True)
    twice = dict(PORT, nests=[PORT["nests"][0], dict(PORT["nests"][0], name="harb2")])
    with pytest.raises(SW.SweepError, match="several nests"):
        SW.variants(twice, [("obstacles.west_bw.crest", [2])])


def test_dry_run_writes_variants_with_absolute_paths(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "b.asc").write_text("x")
    req = dict(PORT, bathymetry={"esri": {"path": "data/b.asc"}})
    base = tmp_path / "base.yaml"
    base.write_text(yaml.safe_dump(req))
    assert main(["sweep", str(base), "--set", "obstacles.west_bw.crest=2,4", "-o", str(tmp_path / "sw"),
                 "--dry-run"]) == 0
    files = sorted((tmp_path / "sw" / "variants").glob("*.yaml"))
    assert [f.name for f in files] == ["base_crest2.yaml", "base_crest4.yaml"]
    r = yaml.safe_load(files[1].read_text())
    assert Path(r["bathymetry"]["esri"]["path"]).is_absolute()
    assert files[1].read_text().startswith("# sweep variant of base.yaml: obstacles.west_bw.crest=4")


def _fake_run(d: Path, name, rows, status="PASS"):
    d.mkdir(parents=True, exist_ok=True)
    (d / "outcome.json").write_text(json.dumps({"name": name, "status": status, "summary": [
        {"kind": "points", "rows": [{"name": n, "hs": h, "period": 10.0, "direction": 270.0, "peak": None}
                                    for n, h in rows]}]}))


def test_compare_table(tmp_path):
    rows = [("b_crest2", None, {"crest": 2}), ("b_crest4", None, {"crest": 4})]
    _fake_run(tmp_path / "b_crest2", "b", [("P1", 2.0)])
    _fake_run(tmp_path / "b_crest2" / "basin", "basin", [("K1", 0.40)])
    _fake_run(tmp_path / "b_crest4", "b", [("P1", 2.0)])
    _fake_run(tmp_path / "b_crest4" / "basin", "basin", [("K1", 0.30)], status="WARN")
    res = SW.compare(tmp_path, rows)
    assert [v["status"] for v in res["variants"]] == ["PASS", "WARN"]       # worst of the nested runs
    md = (tmp_path / "sweep.md").read_text()
    assert "| basin | K1 | 0.400 | 0.300 (-25.0%) |" in md
    recs = list(csv.DictReader((tmp_path / "sweep.csv").open()))
    assert {(r["variant"], r["grid"], r["point"], r["hs_change_pct"]) for r in recs} >= {
        ("b_crest4", "basin", "K1", "-25.0")}


@pytest.mark.skipif(not HAVE_SWAN, reason="no SWAN executable")
def test_sweep_runs_sloping_beach(tmp_path):
    base = Path(__file__).resolve().parents[1] / "examples" / "sloping_beach.yaml"
    out = tmp_path / "sw"
    rc = main(["sweep", str(base), "--set", "waves.hs=1,2", "-o", str(out), "--no-plot"])
    assert rc == 0
    res = json.loads((out / "sweep.json").read_text())
    hs = {(p["variant"], p["point"]): p["hs"] for p in res["points"]}
    assert hs[("sloping_beach_hs2", "P1")] > hs[("sloping_beach_hs1", "P1")] > 0
    assert (out / "sloping_beach_hs1" / "batch_done.json").exists()
