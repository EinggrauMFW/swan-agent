"""Guards added after the Sumba study (2026-12-17): transfer coverage check, fetch.sh never
overwrites an existing depth grid, console output on non-UTF-8 code pages."""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

from swanagent import transfer as TR
from swanagent.console import safe_console

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _dw():
    sys.path.insert(0, str(SCRIPTS))
    import design_waves as DW
    return DW


def _storms(n=400, seed=3):
    rng = np.random.default_rng(seed)
    hs = 2.0 + rng.gamma(2.0, 0.4, n)
    tp = 8 + 8 * rng.random(n)
    dr = rng.uniform(120, 290, n)
    t = np.datetime64("1980-01-01T00", "h") + np.sort(rng.choice(40 * 8766, n, replace=False)).astype("timedelta64[h]")
    return t, hs, tp, dr


def _near(hs, dr):
    # exposed to the south-east, sheltered from the west (like Wanokaka)
    return 0.45 * hs * np.exp(0.8 * np.cos(np.radians(dr - 135.0)))


def test_check_flags_storms_outside_the_swan_sample():
    t, hs, tp, dr = _storms()
    west = np.flatnonzero(dr > 240)[:25]                  # SWAN only for westerly storms
    tr = TR.fit_transfer("P", hs[west], tp[west], dr[west], _near(hs[west], dr[west]))
    pred = tr.predict(hs, tp, dr)
    c = TR.check_transfer("P", hs[west], tp[west], dr[west], _near(hs[west], dr[west]), hs, tp, dr, pred,
                          design100=3 * pred.max(), offshore100=hs.max())
    assert c["drivers_outside_pct"] > 80
    assert c["implausible"]
    assert c["warnings"][0].startswith("IMPLAUSIBLE")
    assert any("outside the SWAN storm sample" in w for w in c["warnings"])
    assert any("largest SWAN storm peak" in w for w in c["warnings"])


def test_check_is_quiet_when_the_sample_covers_the_drivers():
    t, hs, tp, dr = _storms()
    order = np.argsort(dr)
    pick = np.unique(np.r_[order[::16], np.argsort(hs)[-10:]])      # every direction + the largest
    near = _near(hs[pick], dr[pick])
    tr = TR.fit_transfer("P", hs[pick], tp[pick], dr[pick], near)
    pred = tr.predict(hs, tp, dr)
    c = TR.check_transfer("P", hs[pick], tp[pick], dr[pick], near, hs, tp, dr, pred,
                          design100=1.1 * pred.max(), offshore100=hs.max())
    assert c["warnings"] == [] and not c["implausible"]


def test_dir_span_wraps_north():
    assert TR._dir_span([350, 10, 5]) == (350.0, 10.0)


def _write_runs(root: Path, t, hs, tp, dr, chosen):
    root.mkdir()
    with open(root / "storm_catalogue.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["storm", "time", "hs", "tp", "dir", "wind", "swan"])
        w.writeheader()
        for i in range(len(hs)):
            w.writerow({"storm": f"s{i:04d}", "time": str(t[i]) + ":00", "hs": round(hs[i], 3), "tp": round(tp[i], 2),
                        "dir": round(dr[i], 1), "wind": 10.0, "swan": int(i in chosen)})
    for i in chosen:
        d = root / "out" / f"s{i:04d}"
        d.mkdir(parents=True)
        rows = [{"name": "BEACH", "peak": {"hs": float(_near(hs[i], dr[i])), "period": tp[i], "direction": dr[i]}}]
        (d / "outcome.json").write_text(json.dumps({"status": "PASS", "summary": [{"kind": "points", "rows": rows}]}))


@pytest.mark.parametrize("covered", [False, True])
def test_nearshore_reports_coverage(tmp_path, covered):
    pytest.importorskip("scipy")
    pytest.importorskip("matplotlib")
    DW = _dw()
    t, hs, tp, dr = _storms()
    chosen = (set(np.argsort(dr)[::16].tolist()) | set(np.argsort(hs)[-10:].tolist())) if covered \
        else set(np.flatnonzero(dr > 240)[:25].tolist())
    runs = tmp_path / "runs"
    _write_runs(runs, t, hs, tp, dr, chosen)
    out = runs / "results"
    assert DW.main(["nearshore", str(runs), "-o", str(out), "--boot", "20"]) == 0
    d = json.loads((out / "design.json").read_text())
    md = (out / "design_hs.md").read_text()
    assert "BEACH" in d["coverage"]
    if covered:
        assert d["warnings"] == {} and "## Warnings" not in md
    else:
        assert d["warnings"]["BEACH"]
        assert "## Warnings" in md and "BEACH (" in md
        assert any(x.startswith("BEACH transfer:") for x in d["standards_meta"]["extrapolated"])


def test_existing_bathymetry_is_never_fetched_over(tmp_path):
    DW = _dw()
    site = tmp_path / "site"
    (site / "tmpl").mkdir(parents=True)
    (site / "data").mkdir()
    tmpl = {"bathymetry": {"esri": {"path": "../data/batnas_site.asc"}}}
    assert DW.existing_bathymetry(tmpl, site / "tmpl", site / "design", "batnas_site.asc") is None
    (site / "data" / "batnas_site.asc").write_text("ncols 1\n")
    got = DW.existing_bathymetry(tmpl, site / "tmpl", site / "design", "batnas_site.asc")
    assert got is not None and got.resolve() == (site / "data" / "batnas_site.asc").resolve()
    # the generated fetch.sh comments the GMRT line out
    src = Path(DW.__file__).read_text()
    assert "is not fetched over it" in src


def test_safe_console_replaces_unencodable(monkeypatch):
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="cp1252"))
    safe_console()
    print("1h\u219210min")
    sys.stdout.flush()
    assert buf.getvalue() == b"1h?10min\n" or buf.getvalue() == b"1h?10min\r\n"


def test_metocean_runs_on_a_cp1252_console(tmp_path, monkeypatch):
    """The Sumba metocean step ended with UnicodeEncodeError on '\\u2192' (cp1252 console)."""
    pytest.importorskip("scipy")
    DW = _dw()
    rng = np.random.default_rng(1)
    n = 8 * 2920
    t = np.datetime64("2010-01-01T00", "h") + np.arange(n).astype("timedelta64[h]") * 3
    hs = 0.5 + rng.weibull(1.8, n) * 1.4
    rec = tmp_path / "rec"
    rec.mkdir()
    np.savez(rec / "era5_2010.npz", time=t, lat=np.array([-7.5]), lon=np.array([106.25]), hs=hs[:, None, None],
             tp=(6 + 3 * hs + rng.normal(0, 0.5, n))[:, None, None], dir=rng.uniform(180, 270, n)[:, None, None],
             u10=rng.normal(3, 3, n)[:, None, None], v10=rng.normal(0, 3, n)[:, None, None])
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert DW.main(["metocean", str(rec), "--lon", "106.25", "--lat", "-7.5", "-o", str(tmp_path / "m"),
                    "--periods", "1,10", "--boot", "20", "--no-plot"]) == 0
