"""Request/response logging of a runtime into the monitoring store (``prediction_logs``).

Calls that come through the API gateway are logged by the gateway (it also does the
counters, metrics and challenger logs). Calls made directly to the runtime (in-cluster
services, stream consumers hosted next to it) are logged here: a bounded queue and one
writer thread, so a slow database never slows a prediction; a full queue drops the
record and counts it (``mymlflow_serving_log_dropped_total``).
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_log = logging.getLogger("pycaret.serving_runtime.logsink")

@dataclass
class LogRecord:
    deployment_id: str
    workspace_id: str
    request_id: str
    n_rows: int
    latency_ms: float | None
    status: str
    error: str | None
    rows: list[dict] | None
    predictions: list[dict] | None
    source: str | None = None


class LogSink:
    """Background writer of :class:`LogRecord` s."""

    def __init__(
        self,
        session_factory: Callable[[], Any] | None = None,
        *,
        size: int = 1000,
        on_drop: Callable[[], None] | None = None,
    ) -> None:
        self._factory = session_factory
        self._q: queue.Queue[LogRecord | None] = queue.Queue(maxsize=size)
        self._on_drop = on_drop
        self.dropped = 0
        self.written = 0
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._factory is not None

    def submit(self, record: LogRecord) -> bool:
        if self._factory is None:
            return False
        self._ensure()
        try:
            self._q.put_nowait(record)
            return True
        except queue.Full:
            self.dropped += 1
            if self._on_drop is not None:
                self._on_drop()
            return False

    def flush(self) -> None:
        """Block until every queued record is written (tests, shutdown)."""
        if self._thread is not None:
            self._q.join()

    def _ensure(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="serving-logsink", daemon=True
                )
                self._thread.start()

    def _run(self) -> None:
        while True:
            rec = self._q.get()
            if rec is None:
                self._q.task_done()
                return
            batch = [rec]
            while len(batch) < 100:
                try:
                    nxt = self._q.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self._q.task_done()
                    break
                batch.append(nxt)
            try:
                self._write(batch)
            except Exception:  # noqa: BLE001 - logging must never take the runtime down
                _log.warning("could not write %d prediction log records", len(batch), exc_info=True)
            finally:
                for _ in batch:
                    self._q.task_done()

    def _write(self, batch: list[LogRecord]) -> None:
        from pycaret_server.db import Deployment
        from pycaret_server.serving_ops.records import log_prediction

        assert self._factory is not None
        with self._factory() as db:
            for r in batch:
                d = db.get(Deployment, r.deployment_id)
                if d is None:
                    continue
                log_prediction(
                    db,
                    d,
                    request_id=r.request_id,
                    rows=r.rows or [{}] * r.n_rows,
                    preds=r.predictions,
                    latency_ms=r.latency_ms,
                    error=r.error if r.status != "ok" else None,
                    source=r.source or "runtime",
                    meta={"served_by": "runtime"},
                )
            db.commit()
        self.written += len(batch)
