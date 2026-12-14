"""Batching, non-blocking monitoring client.

Design rules, in priority order:

1. ``log`` / ``log_actual`` must never raise or block the caller's predict
   path: they only append to a bounded in-memory queue.
2. A background daemon thread ships batches; transient failures retry with
   exponential backoff, permanent failures (4xx other than 429) drop the batch
   with a warning.
3. Whatever is queued is flushed on ``close()`` and at interpreter exit.
"""

from __future__ import annotations

import atexit
import collections
import datetime as _dt
import logging
import math
import os
import threading
import time
import uuid
import weakref
from typing import Any

import httpx

__all__ = ["Monitor", "from_env"]

_log = logging.getLogger("pycaret_monitor")

_KEY_HEADER = "X-PyCaret-Monitor-Key"
_MAX_BATCH = 1000  # server-side cap per request
_MAX_RETRY_AFTER = 30.0


def _normalise_url(url: str) -> str:
    """Return the ``.../external-deployments/{id}`` base from any of its URLs."""
    url = url.strip().rstrip("/")
    for suffix in ("/predictions", "/actuals"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def _jsonable(value: Any) -> Any:
    """Best-effort conversion of numpy / pandas / datetime values to JSON types."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None  # JSON has no NaN/Infinity
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if hasattr(value, "tolist"):  # numpy scalar / array
        return _jsonable(value.tolist())
    if hasattr(value, "item"):
        return _jsonable(value.item())
    return str(value)


def _features_dict(features: Any) -> dict[str, Any]:
    if hasattr(features, "to_dict"):
        if hasattr(features, "columns"):  # DataFrame: first row
            rows = features.to_dict("records")
            if len(rows) != 1:
                raise ValueError("log() takes one row; pass a one-row DataFrame")
            features = rows[0]
        else:  # Series
            features = features.to_dict()
    if not isinstance(features, dict):
        raise TypeError("features must be a dict, a Series or a one-row DataFrame")
    return {str(k): _jsonable(v) for k, v in features.items()}


class Monitor:
    """Ship predictions and ground truth to PyCaret Studio.

    Parameters
    ----------
    url : str
        The ingestion URL shown by Studio (``.../external-deployments/<id>/predictions``;
        the bare ``.../external-deployments/<id>`` form is accepted too).
    key : str
        The deployment's ingestion key (``pcm_...``).
    batch_size : int
        Records per request (max 1000).
    flush_interval : float
        Seconds between background flushes.
    max_queue : int
        Records buffered per kind; when full the OLDEST is dropped with a warning.
    max_retries : int
        Retries after the first attempt for transient failures.
    backoff : float
        First retry delay in seconds; doubles each attempt (capped at 30 s).
    timeout : float
        Per-request HTTP timeout in seconds.
    """

    def __init__(
        self,
        url: str,
        key: str,
        *,
        batch_size: int = 100,
        flush_interval: float = 5.0,
        max_queue: int = 10_000,
        max_retries: int = 4,
        backoff: float = 0.5,
        timeout: float = 10.0,
    ) -> None:
        self._base = _normalise_url(url)
        self._key = key
        self._batch_size = max(1, min(int(batch_size), _MAX_BATCH))
        self._flush_interval = max(0.05, float(flush_interval))
        self._max_queue = max(1, int(max_queue))
        self._max_retries = max(0, int(max_retries))
        self._backoff = max(0.0, float(backoff))
        self._timeout = float(timeout)
        self._client = httpx.Client(timeout=self._timeout)

        self._lock = threading.Lock()
        self._preds: collections.deque[dict] = collections.deque()
        self._actuals: collections.deque[dict] = collections.deque()
        self._dropped = 0
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._send_lock = threading.Lock()  # one sender at a time (worker or flush())
        self._closed = False

        self._thread = threading.Thread(target=self._run, name="pycaret-monitor", daemon=True)
        self._thread.start()
        ref = weakref.ref(self)
        self._atexit_cb = lambda: (m := ref()) and m.close()
        atexit.register(self._atexit_cb)

    # ------------------------------------------------------------------ public

    def log(
        self,
        features: Any,
        prediction: Any,
        probabilities: Any = None,
        request_id: str | None = None,
    ) -> str | None:
        """Queue one prediction. Returns its ``request_id`` (None if it was invalid).

        Never raises. Pass your own ``request_id`` to attach ground truth later
        with :meth:`log_actual`.
        """
        try:
            rid = request_id or uuid.uuid4().hex
            record: dict[str, Any] = {
                "features": _features_dict(features),
                "prediction": _jsonable(prediction),
                "request_id": str(rid),
                "timestamp": _dt.datetime.now(_dt.UTC).isoformat(),
            }
            if probabilities is not None:
                record["probabilities"] = _jsonable(probabilities)
            return record["request_id"] if self._enqueue(self._preds, record) else None
        except Exception:  # noqa: BLE001 - never break the caller's predict path
            _log.warning("pycaret-monitor: dropped an invalid record", exc_info=True)
            return None

    def log_actual(self, request_id: str, actual: Any) -> None:
        """Queue the ground truth for an earlier prediction. Never raises."""
        try:
            self._enqueue(
                self._actuals, {"request_id": str(request_id), "actual": _jsonable(actual)}
            )
        except Exception:  # noqa: BLE001
            _log.warning("pycaret-monitor: dropped an invalid actual", exc_info=True)

    def flush(self, timeout: float | None = None) -> None:
        """Send everything queued now (blocking, at most ``timeout`` seconds). Never raises.

        Note: a batch is removed from the queue before it is sent, so if every
        retry fails (or ``timeout`` expires mid-send) that batch is lost.
        """
        try:
            deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
            self._drain_all(deadline)
        except Exception:  # noqa: BLE001
            _log.warning("pycaret-monitor: flush failed", exc_info=True)

    def close(self, timeout: float = 5.0) -> None:
        """Stop the worker and flush what is left, in at most ``timeout`` seconds.

        Safe to call repeatedly. Records that cannot be sent in time are dropped.
        """
        if self._closed:
            return
        self._closed = True
        try:
            atexit.unregister(self._atexit_cb)
        except Exception:  # noqa: BLE001
            pass
        deadline = time.monotonic() + max(0.0, timeout)
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(max(0.0, deadline - time.monotonic()))
        self.flush(max(0.0, deadline - time.monotonic()))
        try:
            self._client.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> Monitor:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def dropped(self) -> int:
        """Records discarded because the queue overflowed."""
        return self._dropped

    # ---------------------------------------------------------------- internals

    def _enqueue(self, q: collections.deque, record: dict) -> bool:
        if self._closed:
            return False
        warn = False
        with self._lock:
            if len(q) >= self._max_queue:
                q.popleft()
                self._dropped += 1
                warn = self._dropped == 1 or self._dropped % 1000 == 0
            q.append(record)
            ready = len(q) >= self._batch_size
        if warn:
            _log.warning(
                "pycaret-monitor: queue full (%d); dropping oldest records (%d dropped so far)",
                self._max_queue,
                self._dropped,
            )
        if ready:
            self._wake.set()
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self._flush_interval)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self._drain_all()
            except Exception:  # noqa: BLE001
                _log.warning("pycaret-monitor: background flush failed", exc_info=True)

    def _drain_all(self, deadline: float | None = None) -> None:
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        if not self._send_lock.acquire(timeout=-1 if remaining is None else remaining):
            return
        try:
            for q, path in ((self._preds, "predictions"), (self._actuals, "actuals")):
                while True:
                    if deadline is not None and time.monotonic() >= deadline:
                        return  # leave the rest queued rather than pop-and-drop
                    with self._lock:
                        n = min(len(q), self._batch_size)
                        batch = [q.popleft() for _ in range(n)]
                    if not batch:
                        break
                    self._send(path, batch, deadline)
        finally:
            self._send_lock.release()

    def _send(self, path: str, batch: list[dict], deadline: float | None = None) -> None:
        url = f"{self._base}/{path}"
        delay = self._backoff
        for attempt in range(self._max_retries + 1):
            wait = delay
            req_timeout = self._timeout
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                req_timeout = min(req_timeout, left)
            try:
                resp = self._client.post(
                    url,
                    json={"records": batch},
                    headers={_KEY_HEADER: self._key},
                    timeout=req_timeout,
                )
            except httpx.HTTPError as exc:
                _log.debug("pycaret-monitor: %s failed: %s", path, type(exc).__name__)
            else:
                if resp.status_code < 300:
                    self._note_rejections(path, resp)
                    return
                if resp.status_code != 429 and resp.status_code < 500:
                    _log.warning(
                        "pycaret-monitor: %s rejected with HTTP %d; dropping %d records",
                        path,
                        resp.status_code,
                        len(batch),
                    )
                    return
                retry_after = resp.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    wait = min(float(retry_after), _MAX_RETRY_AFTER)
            if attempt == self._max_retries:
                break
            sleep_for = min(wait, _MAX_RETRY_AFTER)
            if deadline is not None:
                sleep_for = min(sleep_for, deadline - time.monotonic())
                if sleep_for <= 0:
                    break
            if self._stop.is_set():
                # Closing: still retry, but never hold the interpreter up for long.
                time.sleep(min(sleep_for, 0.5))
            else:
                self._stop.wait(sleep_for)
            delay = min(delay * 2, _MAX_RETRY_AFTER)
        _log.warning(
            "pycaret-monitor: giving up on %s after retries; dropping %d records",
            path,
            len(batch),
        )

    @staticmethod
    def _note_rejections(path: str, resp: httpx.Response) -> None:
        try:
            body = resp.json()
        except ValueError:
            return
        rejected = body.get("rejected") if isinstance(body, dict) else 0
        if rejected:
            _log.warning(
                "pycaret-monitor: server rejected %s record(s) on %s: %s",
                rejected,
                path,
                body.get("errors", [])[:3],
            )


def from_env() -> Monitor | None:
    """Build a Monitor from ``PYCARET_MONITOR_URL`` / ``PYCARET_MONITOR_KEY``.

    Returns ``None`` when either is unset so serving code can call
    ``monitor = from_env()`` and ``if monitor: monitor.log(...)`` unconditionally.
    """
    url = os.environ.get("PYCARET_MONITOR_URL", "").strip()
    key = os.environ.get("PYCARET_MONITOR_KEY", "").strip()
    if not url or not key:
        return None
    return Monitor(url, key)
