"""ERA5 2D wave spectra -> SWAN boundary spectral files.

Synthetic ERA5 files are written in ECMWF's own encoding (log10 of m2/Hz/rad, directions the
waves travel TO, missing below a threshold and on land) so the reader is tested against the
convention, not against itself. The last test runs SWAN twice on a small deep-water box,
once from the converted spectra and once from the same sea state as parametric TPAR input,
and checks that Hs and direction agree.
"""
import math
import os
from pathlib import Path

import numpy as np
import pytest

from swanagent import era5spec as E5
from swanagent import request as RQ
from swanagent.paths import swan_exe
from swangen import generate

xr = pytest.importorskip("xarray")
pd = pytest.importorskip("pandas")


def _have_swan():
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return False


SKIP_SWAN = os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan()


def jonswap_era5(hs, tp, dir_from, spread=25.0, gamma=3.3):
    """(30 freq, 24 dir) spectrum in m2/Hz/rad on ERA5 bins (direction going TO)."""
    f = E5.era5_frequencies()
    fp = 1.0 / tp
    sig = np.where(f <= fp, 0.07, 0.09)
    s = f ** -5 * np.exp(-1.25 * (fp / f) ** 4) * gamma ** np.exp(-((f - fp) ** 2) / (2 * sig ** 2 * fp ** 2))
    s *= (hs / 4) ** 2 / np.trapezoid(s, f)                         # m2/Hz, m0 = (Hs/4)^2
    sp = math.radians(spread)
    s2 = 2.0 / sp ** 2 - 1.0                                          # cos^2s(theta/2), SWAN's DSPR DEGREES
    to = E5.era5_directions()
    th = np.radians(to - (dir_from + 180.0))
    d = np.abs(np.cos(th / 2)) ** (2 * s2)
    d /= d.sum() * math.radians(15.0)                                 # per radian, integrates to 1
    return s[:, None] * d[None, :]


def era5_dataset(times, lats, lons, seastate, land=()):
    """xarray Dataset like cfgrib's view of a CDS GRIB: log10 values, NaN = missing."""
    nt, ny, nx = len(times), len(lats), len(lons)
    v = np.full((nt, 24, 30, ny, nx), np.nan)
    for k, t in enumerate(times):
        hs, tp, dr = seastate(k)
        e = jonswap_era5(hs, tp, dr)                                  # (freq, dir)
        lg = np.where(e > 1e-4, np.log10(np.maximum(e, 1e-30)), np.nan)
        v[k] = lg.T[:, :, None, None]
    for (i, j) in land:
        v[:, :, :, i, j] = np.nan
    return xr.Dataset({"d2fd": (("time", "directionNumber", "frequencyNumber", "latitude", "longitude"), v)},
                      coords={"time": pd.to_datetime(times), "directionNumber": np.arange(1, 25),
                              "frequencyNumber": np.arange(1, 31), "latitude": lats, "longitude": lons})


def write_grib(ds, path):
    """Write the dataset as GRIB1 messages the way MARS stores param 251.140."""
    ec = pytest.importorskip("eccodes")
    with open(path, "wb") as f:
        for k, t in enumerate(pd.to_datetime(ds.time.values)):
            for d in range(24):
                for fr in range(30):
                    h = ec.codes_grib_new_from_samples("regular_ll_sfc_grib1")
                    for key, val in [("centre", "ecmf"), ("setLocalDefinition", 1), ("localDefinitionNumber", 1),
                                     ("marsClass", "ea"), ("marsStream", "wave"), ("marsType", "an"),
                                     ("table2Version", 140), ("indicatorOfParameter", 251)]:
                        ec.codes_set(h, key, val)
                    try:
                        ec.codes_set(h, "localDefinitionNumber", 13)
                    except Exception:
                        pass
                    for key, val in [("numberOfDirections", 24), ("numberOfFrequencies", 30),
                                     ("directionNumber", d + 1), ("frequencyNumber", fr + 1)]:
                        try:
                            ec.codes_set(h, key, val)
                        except Exception:
                            pass
                    ec.codes_set(h, "directionScalingFactor", 1000)
                    ec.codes_set(h, "frequencyScalingFactor", 1000000)
                    ec.codes_set_array(h, "scaledDirections", [int(1000 * x) for x in E5.era5_directions()])
                    ec.codes_set_array(h, "scaledFrequencies", [int(1e6 * x) for x in E5.era5_frequencies()])
                    ec.codes_set(h, "dataDate", int(t.strftime("%Y%m%d")))
                    ec.codes_set(h, "dataTime", int(t.strftime("%H%M")))
                    lat, lon = ds.latitude.values, ds.longitude.values
                    ec.codes_set(h, "Ni", len(lon)); ec.codes_set(h, "Nj", len(lat))
                    ec.codes_set(h, "latitudeOfFirstGridPointInDegrees", float(lat[0]))
                    ec.codes_set(h, "latitudeOfLastGridPointInDegrees", float(lat[-1]))
                    ec.codes_set(h, "longitudeOfFirstGridPointInDegrees", float(lon[0]))
                    ec.codes_set(h, "longitudeOfLastGridPointInDegrees", float(lon[-1]))
                    ec.codes_set(h, "iDirectionIncrementInDegrees", float(abs(lon[1] - lon[0])))
                    ec.codes_set(h, "jDirectionIncrementInDegrees", float(abs(lat[1] - lat[0])))
                    ec.codes_set(h, "bitmapPresent", 1)
                    vals = ds.d2fd.values[k, d, fr].ravel()
                    ec.codes_set(h, "missingValue", 9999)
                    ec.codes_set_values(h, np.where(np.isfinite(vals), vals, 9999))
                    ec.codes_write(h, f)
                    ec.codes_release(h)
    return path


TIMES = pd.date_range("2024-03-08T00:00", periods=4, freq="1h")
LATS = np.array([-7.0, -7.5, -8.0])                 # north -> south, as MARS delivers
LONS = np.array([105.5, 106.0, 106.5, 107.0])


def _state(k):
    return 2.0 + 0.5 * k, 12.0, 200.0               # Hs, Tp, dir (from SSW)


@pytest.fixture
def era5_nc(tmp_path):
    ds = era5_dataset(TIMES, LATS, LONS, _state, land=[(0, 3)])
    ds = ds.rename(time="valid_time")               # the CDS netCDF naming
    p = tmp_path / "spec.nc"
    ds.to_netcdf(p)
    return p


def test_bins_follow_ecmwf():
    f = E5.era5_frequencies()
    assert len(f) == 30 and f[0] == pytest.approx(0.03453) and f[-1] == pytest.approx(0.03453 * 1.1 ** 29)
    d = E5.era5_directions()
    assert len(d) == 24 and d[0] == 7.5 and d[-1] == 352.5


def test_open_converts_units_and_direction(era5_nc):
    ds = E5.open_spectra(era5_nc)
    assert ds.efth.dims == ("time", "latitude", "longitude", "freq", "dir")
    assert not ds.wet.values[0, 3] and ds.wet.values[1, 1]
    assert np.all(np.diff(ds.dir.values) > 0) and ds.dir.values[0] == 7.5      # sorted, nautical from
    p = E5.integrate(ds.efth.values[:, 1, 1], ds.freq.values, ds.dir.values)
    # the 1e-4 truncation and 10% bins cost a little energy
    np.testing.assert_allclose(p["hs"], [2.0, 2.5, 3.0, 3.5], rtol=0.03)
    assert abs(p["dir"][0] - 200.0) < 2.0                                      # coming FROM, not going to
    assert 11.0 < p["tp"][0] < 13.5


def test_sp2_roundtrip(tmp_path, era5_nc):
    ds = E5.open_spectra(era5_nc)
    e = ds.efth.values[:, 1, 1]
    p = E5.write_sp2(tmp_path / "a.sp2", ds.time.values, 106.0, -7.5, ds.freq.values, ds.dir.values, e)
    times, f, d, back = E5.read_sp2(p)
    assert times[0] == "20240308.000000" and len(times) == 4
    np.testing.assert_allclose(f, ds.freq.values, rtol=1e-5)
    np.testing.assert_allclose(back[:, 0], e, atol=e.max() / 99999 * 0.51)
    text = p.read_text()
    assert "NDIR" in text and "LONLAT" in text and "m2/Hz/degr" in text


def test_grib_reader_matches_netcdf(tmp_path):
    pytest.importorskip("cfgrib")
    ds = era5_dataset(TIMES[:2], LATS, LONS, _state, land=[(0, 3)])
    g = write_grib(ds, tmp_path / "spec.grib")
    a = E5.open_spectra(g)
    ds.to_netcdf(tmp_path / "spec.nc")
    b = E5.open_spectra(tmp_path / "spec.nc")
    assert a.efth.shape == b.efth.shape and not a.wet.values[0, 3]
    np.testing.assert_allclose(a.efth.values, b.efth.values, rtol=0.02, atol=1e-6)   # GRIB packs to ~9 bits


REQ = {"name": "e5s", "coordinates": "spherical",
       "domain": {"origin": [105.8, -7.7], "length": [0.8, 0.5], "resolution": 0.05},
       "bathymetry": {"depth": 500},
       "time": {"start": "2024-03-08T00:00", "end": "2024-03-08T03:00", "step": "20 min", "output": "1 hr"},
       "points": [{"name": "C", "lon": 106.2, "lat": -7.45}]}


def test_request_builds_spectral_boundary(tmp_path, era5_nc):
    req = dict(REQ, waves={"era5_spectra": str(era5_nc)})
    spec, notes = RQ.build(req, tmp_path / "run")
    text, _ = generate(spec)
    assert "BOUN SIDE S" in text and ".sp2'" in text
    files = sorted((tmp_path / "run").glob("*.sp2"))
    assert files and all(f.read_text().startswith("SWAN   1") for f in files)
    assert any("facing waves from 2" in n for n in notes)          # side choice uses the spectra's direction


def test_request_refuses_short_file(tmp_path, era5_nc):
    req = dict(REQ, waves={"era5_spectra": str(era5_nc)})
    req["time"] = dict(REQ["time"], end="2024-03-08T06:00")
    with pytest.raises(RQ.RequestError, match="do not cover"):
        RQ.build(req, tmp_path / "run")


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_swan_spectra_match_parametric(tmp_path, era5_nc):
    """Same sea state given as ERA5 spectra and as TPAR: SWAN's Hs and direction in the
    middle of a deep box must agree, which checks units and the direction flip end to end."""
    from swanagent.pipeline import run_request
    series = [{"time": str(t), "hs": _state(k)[0], "tp": _state(k)[1], "dir": _state(k)[2], "spread": 25}
              for k, t in enumerate(TIMES)]
    common = dict(REQ)
    a = run_request(dict(common, waves={"era5_spectra": str(era5_nc), "sides": ["S", "W", "E"]}), tmp_path / "spec")
    b = run_request(dict(common, waves={"series": series, "sides": ["S", "W", "E"]}), tmp_path / "tpar")
    assert a.status in ("PASS", "WARN"), a.report_text()
    assert b.status in ("PASS", "WARN"), b.report_text()
    ra, rb = a.summary[0].rows[0], b.summary[0].rows[0]
    # measured 2026-12-08: Hs within 0.2 %, direction within 0.1 deg at every hour
    assert ra.peak["hs"] == pytest.approx(rb.peak["hs"], rel=0.03)
    assert ra.peak["hs"] == pytest.approx(3.0, rel=0.05)
    assert abs((ra.direction - rb.direction + 180) % 360 - 180) < 3
    assert abs((ra.direction - 200 + 180) % 360 - 180) < 5


def test_cds_requests_grouped_by_month():
    days = E5.cds_days("2024-03-08T00:00", "2024-03-14T00:00")
    assert len(days) == 7 and days[0][1] == list(range(24)) and days[-1][1] == [0]
    ch = E5.cds_chunks("2024-03-08T00:00", "2024-03-14T00:00")
    assert len(ch) == 7 and ch[0][0][0] == ch[0][0][1]                    # hourly: one day per request
    ch = E5.cds_chunks("2024-03-08T00:00", "2024-03-14T00:00", step_h=3)
    assert [(a.day, b.day, len(h)) for (a, b), h in ch] == [(8, 10, 8), (11, 13, 8), (14, 14, 1)]
    r = E5.cds_request((105.8, -7.7, 106.9, -6.8), ch[0][0], ch[0][1])
    assert r["param"] == "251.140" and r["stream"] == "wave" and r["date"] == "2024-03-08/to/2024-03-10"
    assert r["area"] == "-6.3/105.3/-8.2/107.4" and r["grid"] == "0.25/0.25"
    assert len(r["direction"].split("/")) == 24 and len(r["frequency"].split("/")) == 30
    ch = E5.cds_chunks("2024-02-27T00:00", "2024-03-02T18:00", step_h=6)  # month edge
    assert [(a.month, a.day, b.day) for (a, b), _ in ch] == [(2, 27, 29), (3, 1, 2)]


class _FakeRemote:
    def __init__(self, rid, req, states):
        self.request_id, self.collection_id, self._req, self._states = rid, E5.CDS_DATASET, req, list(states)

    @property
    def request(self):          # as the CDS echoes it: lists, times with :00
        r = dict(self._req)
        r["time"] = [f"{t}" for t in r["time"].split("/")]
        r["area"] = [float(v) for v in r["area"].split("/")]
        return r

    @property
    def status(self):
        return self._states.pop(0) if len(self._states) > 1 else self._states[0]

    def download(self, target):
        open(target, "wb").write(f"GRIB{self._req['date']}".encode())


class _FakeClient:
    def __init__(self, existing):
        self.remotes = {r.request_id: r for r in existing}
        self.submitted = []

    def get_jobs(self, limit=None, status=None):
        class J: pass
        j = J()
        j.request_ids = [rid for rid, r in self.remotes.items()
                         if (r._states[0] == "successful") == (status == "successful") and status != "accepted"]
        return j

    def get_remote(self, rid):
        return self.remotes[rid]

    def submit(self, coll, req):
        r = _FakeRemote(f"new{len(self.submitted)}", req, ["accepted", "running", "successful"])
        self.submitted.append(req["date"])
        self.remotes[r.request_id] = r
        return r


def test_fetch_cds_resumes_earlier_jobs(tmp_path):
    bbox = (105.8, -7.7, 106.9, -6.8)
    ch = E5.cds_chunks("2024-03-08T00:00", "2024-03-14T00:00", step_h=3)
    reqs = [E5.cds_request(bbox, d, h) for d, h in ch]
    done = _FakeRemote("old-done", reqs[0], ["successful"])          # finished while no one waited
    busy = _FakeRemote("old-busy", reqs[1], ["running", "successful"])
    c = _FakeClient([done, busy])
    out = E5.fetch_cds(bbox, "2024-03-08T00:00", "2024-03-14T00:00", tmp_path / "s.grib", step_h=3,
                       client=c, poll_s=0, log=lambda *a: None)
    assert c.submitted == ["2024-03-14"]                             # only the missing request
    assert out.read_bytes() == b"GRIB2024-03-08/to/2024-03-10GRIB2024-03-11/to/2024-03-13GRIB2024-03-14"
    assert not list(tmp_path.glob("*.part"))


def test_fetch_cds_gives_up_but_keeps_jobs(tmp_path):
    bbox = (105.8, -7.7, 106.9, -6.8)
    c = _FakeClient([])
    c.submit = lambda coll, req, c=c: c.remotes.setdefault(req["date"], _FakeRemote(req["date"], req, ["accepted"]))
    with pytest.raises(E5.StillQueued, match="run again later"):
        E5.fetch_cds(bbox, "2024-03-08T00:00", "2024-03-14T00:00", tmp_path / "s.grib", step_h=3,
                     client=c, poll_s=0, max_wait_min=0, log=lambda *a: None)
    assert len(c.remotes) == 1                                       # one waiting at a time (CDS limit)


def test_fetch_cds_waits_for_other_queued_jobs(tmp_path):
    """An unrelated queued request of the same dataset holds the only slot: submit nothing
    until it is gone; a rejected job is not resubmitted in the same round."""
    bbox = (105.8, -7.7, 106.9, -6.8)
    other = _FakeRemote("other", dict(E5.cds_request(bbox, *E5.cds_days("2024-03-08", "2024-03-08T23:00")[0]),
                                      time="00:00:00"), ["running", "running", "successful"])
    c = _FakeClient([other])
    c.get_jobs = lambda limit=None, status=None: type("J", (), {"request_ids": ["other"] if status == "running" else []})()
    logs = []
    out = E5.fetch_cds(bbox, "2024-03-08T00:00", "2024-03-14T00:00", tmp_path / "s.grib", step_h=3,
                       client=c, poll_s=0, log=logs.append)
    assert any("hold queue slots" in m for m in logs)
    assert c.submitted == ["2024-03-08/to/2024-03-10", "2024-03-11/to/2024-03-13", "2024-03-14"]
    assert out.exists()


def test_canon_matches_cds_echo():
    r = E5.cds_request((105.8, -7.7, 106.9, -6.8), *E5.cds_chunks("2024-03-08", "2024-03-10T21:00", step_h=3)[0])
    echo = dict(r, date=["2024-03-08", "2024-03-09", "2024-03-10"], time=[f"{h:02d}:00" for h in range(0, 24, 3)],
                area=[-6.3, 105.3, -8.2, 107.4], grid=["0.25", "0.25"])
    assert E5._canon(echo) == E5._canon(r)
    assert E5._canon(dict(echo, date=["2024-03-08"])) != E5._canon(r)


def test_fetch_cds_resubmits_deleted_job(tmp_path):
    bbox = (105.8, -7.7, 106.9, -6.8)
    reqs = [E5.cds_request(bbox, d, h) for d, h in E5.cds_chunks("2024-03-08T00:00", "2024-03-14T00:00", step_h=3)]

    class Gone(_FakeRemote):
        @property
        def status(self):
            raise RuntimeError("404 Client Error: Not Found (job not found)")

    c = _FakeClient([Gone("gone", reqs[0], ["running"])])
    c.get_jobs = lambda limit=None, status=None: type("J", (), {"request_ids": ["gone"] if status == "running" else []})()
    E5.fetch_cds(bbox, "2024-03-08T00:00", "2024-03-14T00:00", tmp_path / "s.grib", step_h=3,
                 client=c, poll_s=0, log=lambda *a: None)
    assert c.submitted[0] == "2024-03-08/to/2024-03-10"


# ---------------------------------------------------------------- real CDS ERA5 spectrum fixture

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_real_era5_spectrum_fixture_matches_era5_params(tmp_path):
    """Regression test on real CDS ERA5 2D spectra (Pelabuhan Ratu, 2017-11-30 storm peak).

    Confirms log10 decoding, m2/Hz/rad -> m2/Hz/deg conversion, going-to -> nautical
    coming-from direction flip, frequency bin integration (Hs, Tm-1,0, mwd) within 5% of
    ERA5's own swh, mwp, and mwd, and lossless SWAN .sp2 round-trip."""
    import json
    nc = FIXTURES / "era5_spec_pratu_sample.nc"
    ref = json.loads((FIXTURES / "era5_spec_pratu_ref.json").read_text())
    ds = E5.open_spectra(nc)
    assert ds.efth.shape[3:] == (30, 24)
    assert ds.wet.values.all()
    assert ds.dir.attrs["convention"] == "nautical, coming from"
    assert np.all(np.diff(ds.freq.values) > 0)
    assert np.all(np.diff(ds.dir.values) > 0)

    by_time = {}
    for rec in ref["records"]:
        by_time.setdefault(rec["time"], []).append(rec)

    for ti, t in enumerate(ds.time.values):
        tkey = str(t)[:19]
        recs = by_time[tkey]
        p_all = E5.integrate(ds.efth.values[ti], ds.freq.values, ds.dir.values)
        swh_mean = float(np.mean([r["swh"] for r in recs]))
        mwp_mean = float(np.mean([r["mwp"] for r in recs]))
        mwd_rad = np.radians([r["mwd"] for r in recs])
        mwd_mean = float(np.degrees(np.arctan2(np.sin(mwd_rad).mean(), np.cos(mwd_rad).mean())) % 360.0)
        hs_mean = float(p_all["hs"].mean())
        tm10_mean = float(p_all["tm10"].mean())
        dir_rad = np.radians(p_all["dir"].ravel())
        dir_mean = float(np.degrees(np.arctan2(np.sin(dir_rad).mean(), np.cos(dir_rad).mean())) % 360.0)

        assert abs(hs_mean - swh_mean) / swh_mean < 0.05
        assert abs(tm10_mean - mwp_mean) / mwp_mean < 0.05
        dir_diff = abs(((dir_mean - mwd_mean + 180.0) % 360.0) - 180.0)
        assert dir_diff < 5.0

    # Round-trip one real storm cell through SWAN .sp2
    sp2 = E5.write_sp2(tmp_path / "real_pratu.sp2", ds.time.values,
                       float(ds.longitude.values[1]), float(ds.latitude.values[1]),
                       ds.freq.values, ds.dir.values, ds.efth.values[:, 1, 1])
    times, f, d, back = E5.read_sp2(sp2)
    assert len(times) == ds.sizes["time"]
    p0 = E5.integrate(ds.efth.values[:, 1, 1], ds.freq.values, ds.dir.values)
    p1 = E5.integrate(back[:, 0], f, d)
    np.testing.assert_allclose(p1["hs"], p0["hs"], rtol=0.005)
    np.testing.assert_allclose(p1["tm10"], p0["tm10"], rtol=0.005)
    assert np.all(np.abs(((p1["dir"] - p0["dir"] + 180.0) % 360.0) - 180.0) < 0.5)


@pytest.mark.skipif(SKIP_SWAN, reason="no SWAN executable, or SWANAGENT_SKIP_SWAN=1")
def test_real_era5_spectrum_fixture_runs_in_swan(tmp_path):
    """SWAN ingests a real CDS ERA5 2D spectral boundary and preserves boundary Hs and direction."""
    from swanagent.pipeline import run_request
    nc = FIXTURES / "era5_spec_pratu_sample.nc"
    ds = E5.open_spectra(nc)
    p0 = E5.integrate(ds.efth.values[:, 1, 1], ds.freq.values, ds.dir.values)
    req = {
        "name": "real_spec_smoke",
        "coordinates": "spherical",
        "domain": {"origin": [105.8, -7.7], "length": [0.3, 0.3], "resolution": 0.05},
        "bathymetry": {"depth": 1000},
        "time": {"start": "2017-11-30T00:00", "end": "2017-11-30T09:00", "step": "20 min", "output": "3 hr"},
        "physics": "propagation",
        "waves": {"era5_spectra": str(nc), "sides": ["S", "W", "N"]},
        "map": False,
        "points": [{"name": "MID", "lon": 105.95, "lat": -7.55}],
    }
    res = run_request(req, tmp_path / "run")
    assert res.status in ("PASS", "WARN"), res.report_text()
    row = res.summary[0].rows[0]
    assert row.peak["hs"] == pytest.approx(float(p0["hs"].max()), rel=0.10)
    assert abs(((row.direction - float(p0["dir"][2]) + 180.0) % 360.0) - 180.0) < 15.0
