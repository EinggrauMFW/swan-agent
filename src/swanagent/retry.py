"""Bounded retries for recoverable network/provider errors with sanitized, run-isolated history (RUN-06).

Retries only transient/recoverable failures:
- HTTP 408, 429, 500, 502, 503, 504
- Temporary DNS failures (``socket.gaierror`` with ``errno == socket.EAI_AGAIN`` only)
- Direct or ``URLError``-wrapped transient transport errors (timeouts, connection resets,
  incomplete reads, remote disconnects)

Non-recoverable errors fail immediately on attempt 1 with zero sleep:
- HTTP 4xx other than 408/429 (400, 401, 403, 404, 422, ...)
- Permanent DNS failures (e.g. ``socket.EAI_NONAME``)
- Direct or ``URLError``-wrapped SSL / certificate verification errors (``ssl.SSLError``)
- Permanent or unknown ``URLError.reason`` values, ``ValueError``, etc.

Error text and target sanitization:
- Every recorded target and error string is scrubbed via ``sanitize_target`` / ``sanitize_text``
  so credentials, userinfo, query parameters, and signed tokens cannot leak into attempt records
  or persisted JSON.

Run isolation & persistence:
- Use ``provider_history_scope(run_id, persist_path=...)`` to isolate concurrent or interleaved
  runs in the same process via ``contextvars`` and auto-persist each run's sanitized history.

Provider retry ownership:
- ``fetch.gmrt``, ``validate._download`` (IMOS), ``bathyedit.osm_land``: owned here via
  ``urlopen_with_retry``.
- ``era5spec`` / CDS clients: owned by ``ecmwf-datastores`` / ``cdsapi`` + CDS queue polling
  (do not double-wrap CDS requests with this helper).
"""
from __future__ import annotations

import contextvars
import errno
import http
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")

RECOVERABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})
_EAI_AGAIN = getattr(socket, "EAI_AGAIN", None)
_TRANSIENT_ERRNOS = frozenset({
    getattr(errno, name)
    for name in ("ETIMEDOUT", "ECONNRESET", "ECONNREFUSED", "EHOSTUNREACH", "ENETUNREACH", "EPIPE", "EAI_AGAIN")
    if hasattr(errno, name)
})
_TRANSIENT_REASON_HINTS = ("timed out", "temporary failure", "connection reset", "try again")

_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>'\"\)\]]+")
_SECRET_KV_RE = re.compile(
    r"(?i)\b(token|sig|signature|key|api[_-]?key|password|passwd|secret|auth|credential|access_token)=([^\s&'\"<>]+)"
)
_AUTH_HEADER_RE = re.compile(
    r"(?im)\b(authorization|proxy-authorization|x-api-key|api-key|cookie|set-cookie)\s*:\s*[^\r\n]+"
)

_HISTORY_LOCK = threading.Lock()
_PROVIDER_HISTORY: list[dict] = []


class _HistoryScope:
    def __init__(self, run_id: str, persist_path: Path | None = None):
        self.run_id = str(run_id)
        self.persist_path = Path(persist_path) if persist_path is not None else None
        self.records: list[dict] = []
        self._lock = threading.Lock()

    def append(self, rec: dict) -> None:
        with self._lock:
            self.records.append(rec)
            if self.persist_path is not None:
                _atomic_write_json(self.persist_path, self.records)

    def flush(self) -> None:
        if self.persist_path is not None:
            with self._lock:
                _atomic_write_json(self.persist_path, self.records)


_ACTIVE_SCOPE: contextvars.ContextVar[_HistoryScope | None] = contextvars.ContextVar(
    "swanagent_provider_history_scope", default=None
)


class provider_history_scope(AbstractContextManager):
    """Isolate provider attempt history for one run (safe across interleaved/nested runs)."""

    def __init__(self, run_id: str, *, persist_path: str | Path | None = None):
        self.scope = _HistoryScope(run_id, Path(persist_path) if persist_path is not None else None)
        self._token: contextvars.Token | None = None

    def __enter__(self) -> "_HistoryScope":
        self._token = _ACTIVE_SCOPE.set(self.scope)
        return self.scope

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.scope.flush()
        finally:
            if self._token is not None:
                _ACTIVE_SCOPE.reset(self._token)
                self._token = None


def _atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


class RetryError(RuntimeError):
    """Raised when a provider call fails after bounded retries or on a non-recoverable error."""

    def __init__(self, message: str, *, attempts: list[dict], cause: BaseException):
        super().__init__(message)
        self.attempts = list(attempts)
        self.cause = cause


def _is_transient_gaierror(exc: socket.gaierror) -> bool:
    """Only temporary DNS resolution errors (EAI_AGAIN) are recoverable; EAI_NONAME is permanent."""
    return _EAI_AGAIN is not None and getattr(exc, "errno", None) == _EAI_AGAIN


def _is_transient_reason(reason: object) -> bool:
    if isinstance(reason, ssl.SSLError):
        return False
    # Classify socket.gaierror BEFORE generic OSError/transport handling
    if isinstance(reason, socket.gaierror):
        return _is_transient_gaierror(reason)
    if isinstance(
        reason,
        (
            TimeoutError,
            socket.timeout,
            ConnectionError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
        ),
    ):
        return True
    if isinstance(reason, OSError):
        return getattr(reason, "errno", None) in _TRANSIENT_ERRNOS
    if isinstance(reason, str):
        low = reason.lower()
        return any(h in low for h in _TRANSIENT_REASON_HINTS)
    return False


def is_recoverable(exc: BaseException) -> bool:
    """Return True only for transient transport/server errors worth retrying.

    ``HTTPError`` is checked before ``URLError``; ``socket.gaierror`` is checked before generic
    transport handling (only ``EAI_AGAIN`` is recoverable; ``EAI_NONAME`` is permanent);
    ``ssl.SSLError`` (direct or wrapped inside ``URLError``) and unknown ``URLError.reason``
    values return False.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return int(getattr(exc, "code", 0) or 0) in RECOVERABLE_HTTP_CODES
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, socket.gaierror):
        return _is_transient_gaierror(exc)
    if isinstance(exc, urllib.error.URLError):
        return _is_transient_reason(exc.reason)
    if isinstance(
        exc,
        (
            TimeoutError,
            socket.timeout,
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


def sanitize_text(text: str | None) -> str | None:
    """Scrub URLs (credentials + query strings), auth headers, and secret key=value pairs."""
    if text is None:
        return None
    cleaned = _AUTH_HEADER_RE.sub(r"\1: <redacted>", str(text))
    cleaned = _URL_IN_TEXT_RE.sub(lambda m: sanitize_target(m.group(0)), cleaned)
    cleaned = _SECRET_KV_RE.sub(r"\1=<redacted>", cleaned)
    return cleaned


def _safe_error_summary(exc: BaseException) -> str:
    """Bounded, safe error summary derived only from exception class and status/errno codes.

    Never copies arbitrary provider exception text (which may echo Authorization headers,
    API keys, cookies, or signed URLs) into attempt records or RetryError messages.
    """
    if isinstance(exc, urllib.error.HTTPError):
        code = int(getattr(exc, "code", 0) or 0)
        try:
            phrase = http.HTTPStatus(code).phrase
        except ValueError:
            phrase = "HTTP error"
        return f"HTTP {code} {phrase}" if code else "HTTP error"
    if isinstance(exc, ssl.SSLError):
        return f"SSL/TLS error ({type(exc).__name__})"
    if isinstance(exc, socket.gaierror):
        if _is_transient_gaierror(exc):
            return "DNS temporary resolution failure (EAI_AGAIN)"
        if getattr(exc, "errno", None) == getattr(socket, "EAI_NONAME", None):
            return "DNS permanent resolution failure (EAI_NONAME)"
        return "DNS resolution error"
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, BaseException):
            return _safe_error_summary(exc.reason)
        return "URL transport error"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "request timed out"
    if isinstance(exc, ConnectionError):
        return f"connection error ({type(exc).__name__})"
    if isinstance(exc, (http.client.IncompleteRead, http.client.RemoteDisconnected)):
        return f"HTTP transport error ({type(exc).__name__})"
    return f"provider error ({type(exc).__name__})"


def record_provider_call(
    provider: str,
    target,
    attempts: list[dict],
    *,
    cache_hit: bool = False,
) -> dict:
    """Record a sanitized provider call into the active run scope (or fallback process history)."""
    scope = _ACTIVE_SCOPE.get()
    rec = {
        "provider": str(provider),
        "target": sanitize_target(target),
        "cache_hit": bool(cache_hit),
        "recorded_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "attempts": list(attempts),
    }
    if scope is not None:
        rec["run_id"] = scope.run_id
        scope.append(rec)
    else:
        with _HISTORY_LOCK:
            _PROVIDER_HISTORY.append(rec)
    return rec


def last_provider_history() -> list[dict]:
    """Return recorded provider call history for the active scope (or fallback process list)."""
    scope = _ACTIVE_SCOPE.get()
    if scope is not None:
        with scope._lock:
            return list(scope.records)
    with _HISTORY_LOCK:
        return list(_PROVIDER_HISTORY)


def clear_provider_history() -> None:
    """Clear the active scope's (or fallback process) provider call history."""
    scope = _ACTIVE_SCOPE.get()
    if scope is not None:
        with scope._lock:
            scope.records.clear()
        return
    with _HISTORY_LOCK:
        _PROVIDER_HISTORY.clear()


def write_attempt_history(path: str | Path, records: list[dict] | None = None) -> Path:
    """Persist sanitized provider attempt history to JSON for durable run records."""
    p = Path(path)
    data = last_provider_history() if records is None else list(records)
    _atomic_write_json(p, data)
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
    """Call ``fn()`` with bounded retries on recoverable errors, recording sanitized attempts."""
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
            safe_err = _safe_error_summary(exc)
            _record(
                {
                    "attempt": attempt,
                    "started_utc": started,
                    "elapsed_s": round(time.monotonic() - t0, 4),
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "status_code": status_code,
                    "error": safe_err,
                    "recoverable": rec,
                    "delay_s": delay,
                }
            )
            if not rec or attempt >= max_attempts:
                kind = "after retries" if rec else "non-recoverable"
                raise RetryError(
                    f"Provider call failed ({kind}, {attempt}/{max_attempts} attempt(s)): {safe_err}",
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
