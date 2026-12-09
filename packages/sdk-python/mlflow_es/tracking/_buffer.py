"""Write-behind buffer for metric points."""

from __future__ import annotations

import atexit
import logging
import threading
import weakref
from collections.abc import Callable
from typing import Any

from mlflow_es.errors import MlflowEsError

logger = logging.getLogger("mlflow_es.tracking")


class TrackingFlushError(MlflowEsError):
    """Metric points could not be sent; ``errors`` holds every failure seen."""

    def __init__(self, errors: list[BaseException]) -> None:
        self.errors = list(errors)
        first = self.errors[0] if self.errors else "unknown"
        super().__init__(f"{len(self.errors)} metric upload(s) failed; first error: {first}")


_OPEN: weakref.WeakSet[MetricBuffer] = weakref.WeakSet()


def _flush_all() -> None:
    for buf in list(_OPEN):
        try:
            buf.flush()
        except Exception:  # noqa: BLE001
            logger.exception("final metric flush failed")


atexit.register(_flush_all)


class MetricBuffer:
    """Collects points and sends them from a daemon thread every ``interval`` seconds
    or as soon as ``max_points`` are waiting. ``flush`` and ``close`` are synchronous.

    Failures are logged and kept; ``close`` returns them so the caller can raise.
    """

    def __init__(
        self,
        send: Callable[[list[dict[str, Any]]], None],
        *,
        interval: float = 2.0,
        max_points: int = 500,
    ) -> None:
        self._send = send
        self.interval = interval
        self.max_points = max_points
        self._points: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._wake = threading.Event()
        self._closed = False
        self._thread: threading.Thread | None = None
        self.errors: list[BaseException] = []
        _OPEN.add(self)

    def add(self, points: list[dict[str, Any]]) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("the run has ended; metrics can no longer be logged")
            self._points.extend(points)
            full = len(self._points) >= self.max_points
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._loop, name="mlflow-es-metric-flush", daemon=True
                )
                self._thread.start()
        if full:
            self._wake.set()

    def _loop(self) -> None:
        while not self._closed:
            self._wake.wait(self.interval)
            self._wake.clear()
            self.flush()

    def flush(self) -> None:
        """Send everything buffered now; a failure is recorded, not raised."""
        with self._send_lock:
            with self._lock:
                batch, self._points = self._points, []
            if not batch:
                return
            try:
                self._send(batch)
            except Exception as exc:  # noqa: BLE001 - surfaced by close()
                logger.error("could not upload %d metric point(s): %s", len(batch), exc)
                self.errors.append(exc)

    def close(self) -> list[BaseException]:
        with self._lock:
            self._closed = True
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=30.0)
        self.flush()
        _OPEN.discard(self)
        return list(self.errors)
