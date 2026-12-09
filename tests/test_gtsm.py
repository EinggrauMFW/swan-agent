import zipfile

import numpy as np
import pytest

xr = pytest.importorskip("xarray")
pytest.importorskip("netCDF4")

from swanagent import gtsm as G  # noqa: E402


def _fake_month(path, var, year, month, xs, ys, scale=1.0):
    t = np.arange(np.datetime64(f"{year}-{month:02d}-01T00"), np.datetime64(f"{year}-{month:02d}-03T00"),
                  np.timedelta64(1, "h"))
    hrs = (t - t[0]).astype(float)
    v = scale * np.sin(2 * np.pi * hrs[:, None] / 12.42) + 0.01 * np.arange(len(xs))[None, :]
    ds = xr.Dataset({var: (("time", "stations"), v.astype(np.float32))},
                    coords={"time": t, "stations": np.arange(len(xs)),
                            "station_x_coordinate": ("stations", xs), "station_y_coordinate": ("stations", ys)})
    ds.to_netcdf(path)
    return t


def test_plan_hourly_and_daily():
    reqs, names = G.plan("hourly", months=["2024-03", "2017-11", "2024-03"])
    assert names == ["hourly_201711", "hourly_202403"]
    assert reqs[0] == {"variable": ["total_water_level", "storm_surge_residual"], "experiment": "reanalysis",
                       "temporal_aggregation": ["hourly"], "year": ["2017"], "month": ["11"], "version": ["v3"]}
    reqs, names = G.plan("daily_maximum", 1979, 1980)
    assert names == ["dmax_1979", "dmax_1980"] and len(reqs[0]["month"]) == 12
    with pytest.raises(ValueError, match="1950-2024"):
        G.plan("hourly", months=["2025-02"])


def test_canon_ignores_list_and_order():
    r = G.cds_request(["total_water_level", "storm_surge_residual"], "hourly", 2024, [3])
    echo = dict(r, variable=["storm_surge_residual", "total_water_level"], month="3", year=2024)
    assert G._canon(echo) == G._canon(r)
    assert G._canon(dict(r, month=["04"])) != G._canon(r)


def test_extract_and_load(tmp_path):
    xs = np.array([106.50, 106.55, 120.0, 106.30])
    ys = np.array([-7.00, -6.99, -7.0, -7.40])
    a, b = tmp_path / "reanalysis_waterlevel_hourly_2024_03_v3.nc", tmp_path / "reanalysis_surge_hourly_2024_03_v3.nc"
    t = _fake_month(a, "waterlevel", 2024, 3, xs, ys, 0.6)
    _fake_month(b, "surge", 2024, 3, xs, ys, 0.0)
    z = tmp_path / "dl.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.write(a, a.name); f.write(b, b.name)
    part = G.extract(z, (105.8, -7.7, 106.9, -6.8), tmp_path / "gtsm" / "hourly_202403.npz", log=lambda *x: None)
    d = np.load(part)
    assert list(d["station"]) == [0, 1, 3]                       # the station at 120E is outside
    assert d["total"].shape == (len(t), 3) and d["surge"].shape == (len(t), 3)
    tt, v, info = G.load(tmp_path / "gtsm", 106.54, -6.99)
    assert info["station"] == 1 and info["km"] < 2
    assert len(tt) == len(t) and np.allclose(v["total"][:3], 0.6 * np.sin(2 * np.pi * np.arange(3) / 12.42) + 0.01, atol=1e-5)
    with pytest.raises(ValueError, match="km"):
        G.load(tmp_path / "gtsm", 110.0, -7.0)


class _Remote:
    def __init__(self, rid, req, path):
        self.request_id, self.request, self.collection_id = rid, req, G.DATASET
        self.status, self.path = "successful", path

    def download(self, target):
        import shutil
        shutil.copy(self.path, target)


class _Client:
    def __init__(self, src):
        self.src, self.submitted = src, []

    def get_jobs(self, limit, status):
        return type("J", (), {"request_ids": []})()

    def submit(self, coll, req):
        self.submitted.append(req["month"])
        return _Remote(f"r{len(self.submitted)}", req, self.src)


def test_fetch_gtsm_resumes(tmp_path):
    xs, ys = np.array([106.5]), np.array([-7.0])
    nc = tmp_path / "w.nc"
    _fake_month(nc, "waterlevel", 2024, 3, xs, ys)
    out = tmp_path / "gtsm"
    out.mkdir()
    (out / "hourly_202402.npz").write_bytes(b"x")                 # already here: not asked again
    c = _Client(nc)
    G.fetch_gtsm((105.8, -7.7, 106.9, -6.8), out, "hourly", months=["2024-02", "2024-03"], client=c,
                 poll_s=0, log=lambda *a: None)
    assert c.submitted == [["03"]]
    assert (out / "hourly_202403.npz").exists() and not list(out.glob("*.tmp*"))
