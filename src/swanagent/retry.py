"""Bounded retries for recoverable network/provider errors with attempt history (RUN-06).

Retries only transient/recoverable failures:
- HTTP 408, 429, 500, 502, 503, 504
- Direct or ``URLError``-wrapped transient transport errors (timeouts, connection resets,
  temporary DNS failures, incomplete reads, remote disconnects)

Non-recoverable errors fail immediately on attempt 1 with zero sleep:
- HTTP 4xx other than 408/429 (400, 401, 403, 404, 422, ...)
- Direct or ``URLError``-wrapped SSL / certificate verification errors (``ssl.SSLError``)
- Permanent or unknown ``URLError.reason`` values, ``ValueError``, etc.

Provider retry ownership:
- ``fetch.gmrt``, ``validate._download`` (IMOS), ``bathyedit.osm_land``: owned here via
  ``urlopen_with_retry``.
- ``era5spec`` / CDS clients: owned by ``ecmwf-datastores`` / ``cdsapi`` + CDS queue polling
  (do not double-wrap CDS requests with this helper).
"""
from __future__ import annotations

import errno
import http.client
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")

RECOVERABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})
_TRANSIENT_ERRNOS = frozenset({
    getattr(errno, name)
    for name in ("ETIMEDOUT", "ECONNRESET", "ECONNREFUSED", "EHOSTUNREACH", "ENETUNREACH", "EPIPE", "EAI_AGAIN")
    if hasattr(errno, name)
})
_TRANSIENT_REASON_HINTS = ("timed out", "temporary failure", "connection reset", "dns failure", "try again")

_HISTORY_LOCK = threading.Lock()
_PROVIDER_HISTORY: list[dict] = []


class RetryError(RuntimeError):
    """Raised when a provider call fails after bounded retries or on a non-recoverable error."""

    def __init__(self, message: str, *, attempts: list[dict], cause: BaseException):
        super().__init__(message)
        self.attempts = list(attempts)
        self.cause = cause


def _is_transient_reason(reason: object) -> bool:
    if isinstance(reason, ssl.SSLError):
        return False
    if isinstance(
        reason,
        (
            TimeoutError,
            socket.timeout,
            socket.gaierror,
            ConnectionError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
        ),
    ):
        return True
    if isinstance(reason, OSError):
        if getattr(reason, "errno", None) in _TRANSIENT_ERRNOS:
            return True
        return False
    if isinstance(reason, str):
        low = reason.lower()
        return any(h in low for h in _TRANSIENT_REASON_HINTS)
    return False


def is_recoverable(exc: BaseException) -> bool:
    """Return True only for transient transport/server errors worth retrying.

    ``HTTPError`` is checked before ``URLError``; ``ssl.SSLError`` (direct or wrapped inside
    ``URLError``) and unknown/permanent ``URLError.reason`` values return False.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return int(getattr(exc, "code", 0) or 0) in RECOVERABLE_HTTP_CODES
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, urllib.error.URLError):
        return _is_transient_reason(exc.reason)
    if isinstance(
        exc,
        (
            TimeoutError,
            socket.timeout,
            socket.gaierror,
            ConnectionError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
        ),
    ):
        return True
    return False


def sanitize_target(req_or_url) -> str:
    """Return ``scheme://host/path`` without credentials, query parameters, or signed tokens."""
    raw = req_or_url.full_url if hasattr(req_or_url, "full_url") else str(req_or_url)
    parsed = urllib.parse.urlsplit(raw)
    if not parsed.scheme and not parsed.netloc:
        return raw.split("?", 1)[0]
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def record_provider_call(
    provider: str,
    target,
    attempts: list[dict],
    *,
    cache_hit: bool = False,
) -> dict:
    """Record a sanitized provider call (network attempts or cache hit) in the module history."""
    rec = {
        "provider": str(provider),
        "target": sanitize_target(target),
        "cache_hit": bool(cache_hit),
        "recorded_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "attempts": list(attempts),
    }
    with _HISTORY_LOCK:
        _PROVIDER_HISTORY.append(rec)
    return rec


def last_provider_history() -> list[dict]:
    """Return a shallow copy of recorded provider call history."""
    with _HISTORY_LOCK:
        return list(_PROVIDER_HISTORY)


def clear_provider_history() -> None:
    """Clear the in-memory provider call history."""
    with _HISTORY_LOCK:
        _PROVIDER_HISTORY.clear()


def write_attempt_history(path: str | Path, records: list[dict] | None = None) -> Path:
    """Persist sanitized provider attempt history to JSON for durable run records."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = last_provider_history() if records is None else list(records)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return p


def read_attempt_history(path: str | Path) -> list[dict]:
    """Reload persisted provider attempt history from JSON."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _retry_after_seconds(exc: BaseException) -> float | None:
    headers = getattr(exc, "headers", None)
    if headers is None:
        return None
    raw = headers.get("Retry-After") if hasattr(headers, "get") else None
    if raw is None:
        return None
    try:
        val = float(str(raw).strip())
        return val if val >= 0 else None
    except ValueError:
        return None


def retry_call(
    fn: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    backoff: float = 2.0,
    sleep: Callable[[float], None] | None = None,
    is_recoverable_fn: Callable[[BaseException], bool] = is_recoverable,
    history: list[dict] | None = None,
) -> T:
    """Call ``fn()`` with bounded retries on recoverable errors, recording every attempt."""
    if max_attempts < 1:
        raise ValueError(f"max_attempts must be >= 1, got {max_attempts}")
    sleep_fn = sleep if sleep is not None else time.sleep
    attempts: list[dict] = []

    def _record(entry: dict) -> None:
        attempts.append(entry)
        if history is not None:
            history.append(entry)

    last_exc: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t0 = time.monotonic()
        try:
            res = fn()
            _record(
                {
                    "attempt": attempt,
                    "started_utc": started,
                    "elapsed_s": round(time.monotonic() - t0, 4),
                    "ok": True,
                    "error_type": None,
                    "status_code": None,
                    "error": None,
                    "recoverable": None,
                    "delay_s": None,
                }
            )
            return res
        except Exception as exc:
            last_exc = exc
            rec = bool(is_recoverable_fn(exc))
            status_code = int(exc.code) if isinstance(exc, urllib.error.HTTPError) else None
            delay: float | None = None
            if rec and attempt < max_attempts:
                ra = _retry_after_seconds(exc)
                raw_delay = ra if ra is not None else base_delay * (backoff ** (attempt - 1))
                delay = min(max_delay, max(0.0, float(raw_delay)))
            _record(
                {
                    "attempt": attempt,
                    "started_utc": started,
                    "elapsed_s": round(time.monotonic() - t0, 4),
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "status_code": status_code,
                    "error": str(exc),
                    "recoverable": rec,
                    "delay_s": delay,
                }
            )
            if not rec or attempt >= max_attempts:
                kind = "after retries" if rec else "non-recoverable"
                raise RetryError(
                    f"Provider call failed ({kind}, {attempt}/{max_attempts} attempt(s)): {exc}",
                    attempts=attempts,
                    cause=exc,
                ) from exc
            if delay is not None and delay > 0:
                sleep_fn(delay)

    assert last_exc is not None
    raise RetryError("Provider call failed", attempts=attempts, cause=last_exc) from last_exc


def urlopen_with_retry(
    req_or_url,
    *,
    timeout: float = 120.0,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    backoff: float = 2.0,
    sleep: Callable[[float], None] | None = None,
    opener: Callable | None = None,
    history: list[dict] | None = None,
    provider: str | None = None,
) -> bytes:
    """Fetch ``req_or_url`` and return response bytes with bounded retries on recoverable errors."""
    open_fn = opener if opener is not None else urllib.request.urlopen
    local_attempts: list[dict] = []

    def _once() -> bytes:
        with open_fn(req_or_url, timeout=timeout) as resp:
            return resp.read()

    try:
        data = retry_call(
            _once,
            max_attempts=max_attempts,
            base_delay=base_delay,
            max_delay=max_delay,
            backoff=backoff,
            sleep=sleep,
            history=local_attempts,
        )
        return data
    finally:
        if history is not None:
            history.extend(local_attempts)
        if provider:
            record_provider_call(provider, req_or_url, local_attempts, cache_hit=False)
