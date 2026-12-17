"""Bounded retries for recoverable network/provider errors with attempt history (RUN-06).

Retries only transient/recoverable failures (HTTP 408/429/5xx, URLError, timeouts,
connection resets, incomplete reads). Non-recoverable errors (4xx client/auth/not-found,
malformed requests, ValueError) fail immediately on attempt 1 without retrying.
Every attempt is recorded in an explicit attempt history list.
"""
from __future__ import annotations

import http.client
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Callable, TypeVar

T = TypeVar("T")

RECOVERABLE_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})


class RetryError(RuntimeError):
    """Raised when a provider call fails after bounded retries or on a non-recoverable error."""

    def __init__(self, message: str, *, attempts: list[dict], cause: BaseException):
        super().__init__(message)
        self.attempts = list(attempts)
        self.cause = cause


def is_recoverable(exc: BaseException) -> bool:
    """Return True only for transient transport/server errors worth retrying."""
    if isinstance(exc, urllib.error.HTTPError):
        return int(getattr(exc, "code", 0) or 0) in RECOVERABLE_HTTP_CODES
    if isinstance(
        exc,
        (
            urllib.error.URLError,
            TimeoutError,
            socket.timeout,
            ConnectionError,
            http.client.IncompleteRead,
            http.client.RemoteDisconnected,
        ),
    ):
        return True
    return False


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
) -> bytes:
    """Fetch ``req_or_url`` and return response bytes with bounded retries on recoverable errors."""
    open_fn = opener if opener is not None else urllib.request.urlopen

    def _once() -> bytes:
        with open_fn(req_or_url, timeout=timeout) as resp:
            return resp.read()

    return retry_call(
        _once,
        max_attempts=max_attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        backoff=backoff,
        sleep=sleep,
        history=history,
    )
