"""RUN-06: Bounded provider retries for recoverable errors with attempt history."""
from __future__ import annotations

import io
import urllib.error
from pathlib import Path

import pytest

from swanagent import bathyedit, fetch, validate
from swanagent.retry import RetryError, is_recoverable, retry_call, urlopen_with_retry


def _http_err(code: int, msg: str = "err", headers: dict | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url="https://example.test/data",
        code=code,
        msg=msg,
        hdrs=headers or {},
        fp=io.BytesIO(b""),
    )


class _FakeResp:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_is_recoverable_classification():
    for code in (408, 429, 500, 502, 503, 504):
        assert is_recoverable(_http_err(code)) is True
    for code in (400, 401, 403, 404, 422):
        assert is_recoverable(_http_err(code)) is False
    assert is_recoverable(urllib.error.URLError("temporary failure in name resolution")) is True
    assert is_recoverable(urllib.error.URLError("dns failure")) is False
    assert is_recoverable(TimeoutError("timed out")) is True
    assert is_recoverable(ConnectionResetError("reset")) is True
    assert is_recoverable(ValueError("bad parameter")) is False


def test_temporary_interruption_recovers_and_records_history():
    calls = {"n": 0}
    sleeps: list[float] = []
    history: list[dict] = []

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(503, "Service Unavailable")
        if calls["n"] == 2:
            raise TimeoutError("read timed out")
        return b"ok-data"

    result = retry_call(
        flaky,
        max_attempts=3,
        base_delay=0.5,
        backoff=2.0,
        sleep=sleeps.append,
        history=history,
    )
    assert result == b"ok-data"
    assert calls["n"] == 3
    assert sleeps == [0.5, 1.0]
    assert len(history) == 3
    assert history[0]["ok"] is False and history[0]["recoverable"] is True and history[0]["status_code"] == 503
    assert history[1]["ok"] is False and history[1]["recoverable"] is True and history[1]["error_type"] == "TimeoutError"
    assert history[2]["ok"] is True and history[2]["attempt"] == 3


def test_invalid_request_fails_immediately_without_retry():
    calls = {"n": 0}
    sleeps: list[float] = []
    history: list[dict] = []

    def bad_req():
        calls["n"] += 1
        raise _http_err(400, "Bad Request")

    with pytest.raises(RetryError) as ei:
        retry_call(bad_req, max_attempts=4, base_delay=0.5, sleep=sleeps.append, history=history)

    assert calls["n"] == 1
    assert sleeps == []
    assert len(history) == 1
    assert history[0]["ok"] is False
    assert history[0]["recoverable"] is False
    assert history[0]["status_code"] == 400
    assert ei.value.attempts == history
    assert isinstance(ei.value.cause, urllib.error.HTTPError)


def test_persistent_outage_stops_at_max_attempts_and_keeps_history():
    calls = {"n": 0}
    sleeps: list[float] = []

    def always_down():
        calls["n"] += 1
        raise _http_err(503, "Down")

    with pytest.raises(RetryError) as ei:
        retry_call(always_down, max_attempts=3, base_delay=1.0, max_delay=1.5, sleep=sleeps.append)

    assert calls["n"] == 3
    assert sleeps == [1.0, 1.5]
    assert len(ei.value.attempts) == 3
    assert all(not a["ok"] and a["recoverable"] for a in ei.value.attempts)


def test_urlopen_with_retry_respects_retry_after_cap():
    calls = {"n": 0}
    sleeps: list[float] = []

    def opener(req, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(429, "Too Many Requests", headers={"Retry-After": "999"})
        return _FakeResp(b"payload")

    data = urlopen_with_retry(
        "https://example.test/x",
        max_attempts=2,
        base_delay=0.5,
        max_delay=5.0,
        sleep=sleeps.append,
        opener=opener,
    )
    assert data == b"payload"
    assert sleeps == [5.0]


def test_gmrt_retries_transient_503_and_does_not_retry_400(tmp_path, monkeypatch):
    calls = {"n": 0}
    grid = b"ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 1\n-1 -1\n-1 -1\n"

    def fake_urlopen(req, timeout=600):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(503, "Busy")
        return _FakeResp(grid)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda _: None)
    out = tmp_path / "gmrt.asc"
    fetch.gmrt((106.0, -7.5, 106.5, -7.0), out, log=lambda *_: None)
    assert out.read_bytes() == grid
    assert calls["n"] == 2

    calls["n"] = 0

    def fake_400(req, timeout=600):
        calls["n"] += 1
        raise _http_err(400, "Bad bbox")

    monkeypatch.setattr("urllib.request.urlopen", fake_400)
    with pytest.raises(RetryError):
        fetch.gmrt((106.0, -7.5, 106.5, -7.0), tmp_path / "gmrt2.asc", log=lambda *_: None)
    assert calls["n"] == 1


def test_validate_download_retries_503_but_not_404(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fake_404(req, timeout=120):
        calls["n"] += 1
        raise _http_err(404, "Not Found")

    monkeypatch.setattr("urllib.request.urlopen", fake_404)
    monkeypatch.setattr("time.sleep", lambda _: None)
    assert validate._download("https://example.test/missing.nc", tmp_path / "m.nc") is None
    assert calls["n"] == 1

    calls["n"] = 0

    def fake_flaky(req, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(503, "Unavailable")
        return _FakeResp(b"netcdf-bytes")

    monkeypatch.setattr("urllib.request.urlopen", fake_flaky)
    dest = tmp_path / "ok.nc"
    got = validate._download("https://example.test/ok.nc", dest)
    assert got == dest and dest.read_bytes() == b"netcdf-bytes"
    assert calls["n"] == 2


def test_osm_land_retries_transient_timeout(tmp_path, monkeypatch):
    calls = {"n": 0}
    osm_xml = (
        b"<osm>"
        b'<node id="1" lat="-7.1" lon="106.1"/>'
        b'<node id="2" lat="-7.1" lon="106.2"/>'
        b'<node id="3" lat="-7.2" lon="106.2"/>'
        b'<node id="4" lat="-7.1" lon="106.1"/>'
        b'<way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/>'
        b'<tag k="natural" v="coastline"/></way>'
        b"</osm>"
    )

    def fake_urlopen(req, timeout=300):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("transient timeout")
        return _FakeResp(osm_xml)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda _: None)
    out = tmp_path / "land.geojson"
    bathyedit.osm_land((106.0, -7.3, 106.3, -7.0), out, log=lambda *_: None)
    assert out.exists() and calls["n"] == 2


def test_ssl_and_permanent_urlerror_do_not_retry():
    import ssl
    from urllib.error import URLError

    direct_ssl = ssl.SSLCertVerificationError("certificate verify failed")
    wrapped_ssl = URLError(direct_ssl)
    unknown_reason = URLError(ValueError("unsupported scheme"))

    assert is_recoverable(direct_ssl) is False
    assert is_recoverable(wrapped_ssl) is False
    assert is_recoverable(unknown_reason) is False

    # Wrapped transient reason IS recoverable
    assert is_recoverable(URLError(TimeoutError("connect timed out"))) is True
    assert is_recoverable(URLError(ConnectionResetError("reset by peer"))) is True

    for err in (direct_ssl, wrapped_ssl, unknown_reason):
        delays: list[float] = []
        with pytest.raises(RetryError) as ei:
            retry_call(lambda e=err: (_ for _ in ()).throw(e), max_attempts=3, sleep=delays.append)
        assert len(ei.value.attempts) == 1
        assert ei.value.attempts[0]["recoverable"] is False
        assert ei.value.cause is err
        assert delays == []


def test_provider_callers_record_sanitized_history_and_cache_hits(tmp_path, monkeypatch):
    from swanagent.retry import (
        clear_provider_history,
        last_provider_history,
        read_attempt_history,
        sanitize_target,
        write_attempt_history,
    )

    # Sanitization strips credentials and query tokens
    assert sanitize_target("https://user:secret@example.test/api/data?token=abc&sig=xyz") == "https://example.test/api/data"

    clear_provider_history()
    # 1. IMOS download: retry on 503 then succeed, then cache hit on second call
    calls = {"n": 0}

    def fake_imos(req, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(503, "Busy")
        return _FakeResp(b"netcdf-bytes")

    monkeypatch.setattr("urllib.request.urlopen", fake_imos)
    monkeypatch.setattr("time.sleep", lambda _: None)
    dest = tmp_path / "tile.nc"
    validate._download("https://example.test/imos/tile.nc?signed=secret", dest)
    validate._download("https://example.test/imos/tile.nc?signed=secret", dest)

    recs = last_provider_history()
    assert len(recs) == 2
    assert recs[0]["provider"] == "imos_altimetry"
    assert recs[0]["cache_hit"] is False
    assert len(recs[0]["attempts"]) == 2
    assert "secret" not in recs[0]["target"]
    assert recs[1]["cache_hit"] is True
    assert recs[1]["attempts"] == []

    # 2. Durable round-trip via write/read helper
    hist_file = tmp_path / "provider_history.json"
    write_attempt_history(hist_file, recs)
    reloaded = read_attempt_history(hist_file)
    assert reloaded == recs


def test_error_text_never_leaks_url_tokens_or_credentials(tmp_path):
    from urllib.error import URLError
    import swanagent.retry as R

    R.clear_provider_history()

    def fake(url, timeout):
        raise URLError("failed " + url)

    caller_hist: list[dict] = []
    with pytest.raises(RetryError) as ei:
        urlopen_with_retry(
            "https://user:CANARY_PW@example.test/data?token=FAKE_MARKER&sig=CANARY_SIG",
            provider="test",
            opener=fake,
            max_attempts=1,
            history=caller_hist,
        )

    out_path = tmp_path / "mock.json"
    R.write_attempt_history(out_path)
    raw = out_path.read_text(encoding="utf-8")
    for secret in ("FAKE_MARKER", "CANARY_PW", "CANARY_SIG"):
        assert secret not in raw
        assert secret not in str(caller_hist)
        assert secret not in str(ei.value.attempts)


def test_gaierror_eai_noname_permanent_vs_eai_again_transient():
    import socket
    from urllib.error import URLError

    noname = socket.gaierror(socket.EAI_NONAME, "not found")
    again = socket.gaierror(socket.EAI_AGAIN, "temporary")

    assert is_recoverable(noname) is False
    assert is_recoverable(URLError(noname)) is False
    assert is_recoverable(again) is True
    assert is_recoverable(URLError(again)) is True

    # Permanent EAI_NONAME: 1 attempt, 0 sleeps
    delays: list[float] = []
    with pytest.raises(RetryError) as ei:
        retry_call(lambda: (_ for _ in ()).throw(URLError(noname)), max_attempts=3, sleep=delays.append)
    assert len(ei.value.attempts) == 1
    assert delays == []

    # Temporary EAI_AGAIN: retries and recovers within budget
    n = {"c": 0}
    delays2: list[float] = []

    def flaky_dns():
        n["c"] += 1
        if n["c"] == 1:
            raise URLError(again)
        return b"ok"

    assert retry_call(flaky_dns, max_attempts=3, base_delay=0.25, sleep=delays2.append) == b"ok"
    assert n["c"] == 2 and delays2 == [0.25]


def test_interleaved_runs_isolated_and_auto_persisted(tmp_path, monkeypatch):
    from swanagent.retry import provider_history_scope, read_attempt_history

    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=120: _FakeResp(b"netcdf-bytes"),
    )

    p_a = tmp_path / "run_a_history.json"
    p_b = tmp_path / "run_b_history.json"

    scope_a = provider_history_scope("run-A", persist_path=p_a)
    scope_b = provider_history_scope("run-B", persist_path=p_b)

    # Interleave: enter A, do call A1; enter B, do call B1, exit B (finishes first); do call A2, exit A
    with scope_a:
        validate._download("https://example.test/a1.nc?tok=MARK_A", tmp_path / "a1.nc")
        with scope_b:
            validate._download("https://example.test/b1.nc?tok=MARK_B", tmp_path / "b1.nc")
        validate._download("https://example.test/a2.nc?tok=MARK_A", tmp_path / "a2.nc")

    assert p_a.exists() and p_b.exists()
    raw_a = p_a.read_text(encoding="utf-8")
    raw_b = p_b.read_text(encoding="utf-8")
    assert "MARK_A" not in raw_a and "MARK_B" not in raw_a
    assert "MARK_A" not in raw_b and "MARK_B" not in raw_b

    recs_a = read_attempt_history(p_a)
    recs_b = read_attempt_history(p_b)
    assert len(recs_a) == 2 and all(r["run_id"] == "run-A" for r in recs_a)
    assert len(recs_b) == 1 and all(r["run_id"] == "run-B" for r in recs_b)
    assert all("b1.nc" not in r["target"] for r in recs_a)
    assert all("a1.nc" not in r["target"] and "a2.nc" not in r["target"] for r in recs_b)


@pytest.mark.parametrize(
    "raw_msg",
    [
        "Authorization: Bearer TEST_MARKER",
        "authorization:   basic TEST_MARKER",
        "X-API-Key: TEST_MARKER\nHost: example.test",
        "proxy-authorization: Bearer TEST_MARKER\nhttps://user:TEST_MARKER@example.test/x?sig=TEST_MARKER",
    ],
)
def test_header_canary_absent_from_all_retry_outputs(tmp_path, raw_msg):
    import json
    from urllib.error import URLError
    import swanagent.retry as R

    marker = "TEST_MARKER"

    def fake(url, timeout):
        raise URLError(raw_msg)

    out = tmp_path / "events.json"
    caller: list[dict] = []
    with R.provider_history_scope("case-A", persist_path=out):
        with pytest.raises(RetryError) as ei:
            urlopen_with_retry(
                "https://example.test/data",
                provider="fixture",
                opener=fake,
                max_attempts=1,
                history=caller,
            )
        attempts = ei.value.attempts
        message = str(ei.value)
        scoped = R.last_provider_history()

    raw = out.read_text(encoding="utf-8")
    assert json.loads(raw) == scoped and len(scoped) == 1
    assert len(caller) == len(attempts) == len(scoped[0]["attempts"]) == 1
    for where, val in (
        ("caller", caller),
        ("RetryError.attempts", attempts),
        ("RetryError message", message),
        ("scoped", scoped),
        ("persisted JSON", raw),
    ):
        assert marker not in json.dumps(val), f"marker leaked in {where}: {val!r}"
    # Useful safe metadata remains intact
    rec = scoped[0]
    assert rec["provider"] == "fixture" and rec["run_id"] == "case-A"
    assert rec["target"] == "https://example.test/data"
    assert rec["attempts"][0]["error_type"] == "URLError"
    assert rec["attempts"][0]["ok"] is False


def test_recovered_provider_attempt_does_not_retain_credentials(tmp_path):
    import json
    import swanagent.retry as R

    marker = "RECOVER_CANARY"
    calls = {"n": 0}

    def flaky(url, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _http_err(503, f"Authorization: Bearer {marker}")
        return _FakeResp(b"ok-bytes")

    out = tmp_path / "recovered.json"
    caller: list[dict] = []
    with R.provider_history_scope("case-B", persist_path=out):
        data = urlopen_with_retry(
            f"https://example.test/data?token={marker}",
            provider="fixture",
            opener=flaky,
            max_attempts=2,
            base_delay=0.1,
            sleep=lambda _: None,
            history=caller,
        )
        scoped = R.last_provider_history()

    assert data == b"ok-bytes"
    assert len(caller) == 2 and caller[0]["ok"] is False and caller[1]["ok"] is True
    assert caller[0]["status_code"] == 503
    raw = out.read_text(encoding="utf-8")
    assert marker not in raw
    assert marker not in json.dumps(caller)
    assert marker not in json.dumps(scoped)


@pytest.mark.parametrize(
    "mode,expected_calls,expected_summary",
    [
        ("permanent", 1, "URL transport error"),
        ("exhausted", 3, "HTTP 503"),
    ],
)
def test_fetch_cli_failure_keeps_provider_headers_out_of_stderr(
    tmp_path, mode, expected_calls, expected_summary
):
    import os
    import subprocess
    import sys
    import uuid

    src = Path(__file__).resolve().parent.parent / "src"
    marker = "TEST_" + uuid.uuid4().hex
    child = r"""
import os, runpy, sys
from unittest.mock import patch
from urllib.error import HTTPError, URLError

mode = os.environ["PROBE_CASE"]
marker = os.environ["PROBE_MARKER"]
calls = 0
def fake_open(request, *args, **kwargs):
    global calls
    calls += 1
    if mode == "permanent":
        raise URLError("Authorization: Bearer " + marker)
    raise HTTPError("https://example.test/grid", 503, "X-API-Key: " + marker, {}, None)

sys.argv = ["swanagent.fetch", "gmrt", "--bbox", "106", "-7", "107", "-6", "-o", "unused.asc"]
with patch("urllib.request.urlopen", side_effect=fake_open), patch("time.sleep"):
    try:
        runpy.run_module("swanagent.fetch", run_name="__main__")
    finally:
        print("mock_calls=" + str(calls), file=sys.stderr)
"""
    env = dict(os.environ, PYTHONPATH=str(src), PROBE_CASE=mode, PROBE_MARKER=marker)
    p = subprocess.run(
        [sys.executable, "-B", "-c", child],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert p.returncode != 0
    assert f"mock_calls={expected_calls}" in p.stderr.splitlines()
    assert expected_summary in p.stderr
    assert marker not in p.stdout
    assert marker not in p.stderr
    assert not (tmp_path / "unused.asc").exists()


def test_retry_error_default_traceback_hides_provider_message():
    import traceback
    import uuid
    from urllib.error import URLError

    marker = "TB_" + uuid.uuid4().hex
    original = URLError("Authorization: Bearer " + marker)

    def fail_once():
        raise original

    with pytest.raises(RetryError) as caught:
        retry_call(fail_once, max_attempts=2, sleep=lambda _: None)

    wrapped = caught.value
    rendered = "".join(
        traceback.format_exception(type(wrapped), wrapped, wrapped.__traceback__, chain=True)
    )
    assert wrapped.cause is original
    assert "Provider call failed" in rendered
    assert "URL transport error" in rendered
    assert marker not in rendered


def test_retry_error_logging_keeps_original_cause_private():
    import logging
    import uuid

    marker = "LOG_" + uuid.uuid4().hex
    original = _http_err(503, "X-API-Key: " + marker)

    def fail_always():
        raise original

    records: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    logger = logging.getLogger("swanagent.test_retry_log")
    logger.handlers.clear()
    logger.propagate = False
    handler = _ListHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
    logger.addHandler(handler)

    try:
        retry_call(fail_always, max_attempts=2, base_delay=0.01, sleep=lambda _: None)
    except RetryError as exc:
        assert exc.cause is original
        logger.exception("provider fetch failed")

    assert len(records) == 1
    formatted = records[0]
    assert "HTTP 503" in formatted
    assert marker not in formatted
