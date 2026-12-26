import json
import numpy as np
import pytest
from swanagent.energy import load_record
from swanagent.openmeteo import openmeteo_record

def fake(url, wind_dir=(270, 0), hs=(1.5, None), wind_times=None, year=None, hours=None):
    """A reply covering every hour of the year in the URL; ``hs``/``wind_dir`` give the first two."""
    year = year or int(url.split("start_date=")[1][:4])
    t = np.arange(f"{year}-01-01T00", f"{year + 1}-01-01T00", dtype="datetime64[h]")[:hours]
    n = len(t)
    t = [f"{x}:00" for x in t]
    pad = lambda first: (list(first) + [first[0]] * n)[:n]
    if url.startswith("https://marine-api.open-meteo.com/v1/marine"):
        return {"latitude": -7.5, "longitude": 106.5, "hourly": {"time": t, "wave_height": pad(hs),
                "wave_period": [9] * n, "wave_peak_period": [12] * n, "wave_direction": [200] * n}}
    return {"latitude": -7.5, "longitude": 106.25, "hourly": {"time": wind_times or t,
            "wind_speed_10m": [10] * n, "wind_direction_10m": pad(wind_dir)}}

def test_year_file_is_read_by_load_record(tmp_path):
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=lambda u: fake(u, hs=(1.5, 2.0)))
    t, v, cell = load_record(tmp_path, 106.25, -7.5)
    assert list(v["hs"][:2]) == [1.5, 2.0] and list(v["te"][:2]) == [9, 9] and cell == (-7.5, 106.5)

def test_wind_is_coming_from_and_null_is_nan(tmp_path):
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
    d = np.load(tmp_path / "era5_2001.npz")
    assert np.allclose(d["u10"].ravel()[:2], [10, 0], atol=1e-5)
    assert np.allclose(d["v10"].ravel()[:2], [0, -10], atol=1e-5)
    assert np.isnan(d["hs"].ravel()[1]) and d["hs"].shape == (8760, 1, 1)

def test_source_file_carries_attribution(tmp_path):
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
    s = json.loads((tmp_path / "source.json").read_text(encoding="utf-8"))
    assert s["source"] == "Open-Meteo" and s["licence"] == "CC BY 4.0"
    assert s["attribution"] == "Weather data by Open-Meteo.com"
    assert s["requested"] == {"lon": 106.25, "lat": -7.5}
    assert s["models"] == {"waves": "era5_ocean", "wind": "era5"}

def test_other_site_in_same_folder_is_refused(tmp_path):
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
    with pytest.raises(ValueError, match="another site"):
        openmeteo_record(119.5, -10.5, 2001, 2001, tmp_path, get=fake)

def test_finished_year_is_not_fetched_again(tmp_path):
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=lambda u: pytest.fail("fetched again"))

def test_failure_leaves_no_year_file(tmp_path):
    def boom(url):
        raise OSError("network down")
    with pytest.raises(OSError):
        openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=boom)
    assert list(tmp_path.glob("*.npz")) == []

def test_different_time_axes_are_refused(tmp_path):
    with pytest.raises(ValueError, match="time"):
        openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=lambda u: fake(u, wind_times=["x", "y"]))

def test_unfinished_year_is_refused(tmp_path):
    with pytest.raises(ValueError, match="finished"):
        openmeteo_record(106.25, -7.5, 2001, 9999, tmp_path, get=fake)

def test_command_uses_box_centre(tmp_path, monkeypatch):
    from swanagent import fetch, openmeteo
    seen = []
    monkeypatch.setattr(openmeteo, "openmeteo_record", lambda *a, **k: seen.append(a))
    assert fetch.main(["openmeteo-record", "--bbox", "106", "-8", "106.5", "-7",
                       "--start", "2001", "--end", "2002", "-o", str(tmp_path)]) == 0
    assert seen == [(106.25, -7.5, 2001, 2002, str(tmp_path))]

def test_nulls_are_counted_in_the_log(tmp_path):
    lines = []
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake, log=lines.append)
    assert "hs 1" in lines[0] and "tp 0" in lines[0]

def test_interrupted_fetch_keeps_finished_years_and_resumes(tmp_path):
    def limited(url):
        if "start_date=2002" in url:
            raise OSError("429 Too Many Requests")
        return fake(url)
    with pytest.raises(OSError):
        openmeteo_record(106.25, -7.5, 2001, 2002, tmp_path, get=limited)
    assert [f.name for f in tmp_path.glob("*.npz")] == ["era5_2001.npz"]
    urls = []
    openmeteo_record(106.25, -7.5, 2001, 2002, tmp_path, get=lambda u: urls.append(u) or fake(u))
    assert len(urls) == 2 and all("start_date=2002" in u for u in urls)
    assert sorted(f.name for f in tmp_path.glob("*.npz")) == ["era5_2001.npz", "era5_2002.npz"]

@pytest.mark.parametrize("day, ok", [(2, False), (11, True)])
def test_year_waits_for_the_era5_lag(tmp_path, monkeypatch, day, ok):
    from swanagent import openmeteo

    class Clock(openmeteo.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2002, 1, day, tzinfo=tz)

    monkeypatch.setattr(openmeteo, "datetime", Clock)
    if ok:
        openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
        assert (tmp_path / "era5_2001.npz").exists()
    else:
        with pytest.raises(ValueError, match="11 January"):
            openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)

def test_wind_is_asked_for_a_sea_cell(tmp_path):
    urls = []
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=lambda u: urls.append(u) or fake(u))
    assert "cell_selection=sea" in urls[1]

@pytest.mark.parametrize("reply", [dict(hours=744), dict(year=2001)], ids=["short", "wrong-year"])
def test_reply_that_does_not_cover_the_year_is_refused(tmp_path, reply):
    with pytest.raises(ValueError, match="time axis"):
        openmeteo_record(106.25, -7.5, 2003, 2003, tmp_path, get=lambda u: fake(u, **reply))
    assert list(tmp_path.iterdir()) == []

def test_year_without_wave_data_is_refused_and_folder_stays_free(tmp_path):
    with pytest.raises(ValueError, match="no wave data"):
        openmeteo_record(10, 48, 2001, 2001, tmp_path, get=lambda u: fake(u, hs=(None, None)))
    assert list(tmp_path.iterdir()) == []

def test_missing_peak_period_alone_is_accepted(tmp_path):
    def no_tp(url):
        reply = fake(url)
        if "wave_peak_period" in reply["hourly"]:
            reply["hourly"]["wave_peak_period"] = [None] * len(reply["hourly"]["time"])
        return reply
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=no_tp)
    assert (tmp_path / "era5_2001.npz").exists()

def test_log_names_wave_and_wind_cell(tmp_path):
    lines = []
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake, log=lines.append)
    assert "wave cell -7.5, 106.5" in lines[0] and "wind cell -7.5, 106.25" in lines[0]

def test_start_after_end_is_refused(tmp_path):
    with pytest.raises(ValueError, match="after"):
        openmeteo_record(106.25, -7.5, 2002, 2001, tmp_path, get=fake)

def test_source_file_is_replaced_atomically(tmp_path, monkeypatch):
    from swanagent import openmeteo
    real, targets = openmeteo.os.replace, []
    monkeypatch.setattr(openmeteo.os, "replace", lambda a, b: targets.append(b.name) or real(a, b))
    openmeteo_record(106.25, -7.5, 2001, 2001, tmp_path, get=fake)
    assert targets == ["source.json", "era5_2001.npz"]
