"""Run every enabled stream consumer, one thread each, with database leases.

``pycaret-server stream-consumers`` (its own container, profile ``streams``) runs a
:class:`Supervisor`. Several supervisors may run at once: a consumer is taken by the
one that holds its lease (``lease_owner`` / ``lease_until``, renewed every loop), so a
consumer never runs twice and is picked up by another supervisor when one dies.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from pycaret_server.serving_ops.models import StreamConsumer
from pycaret_server.serving_ops.streams.consumer import ConsumerRunner

_log = logging.getLogger("pycaret.serving_ops.streams")

LEASE_SECONDS = 60


def _now() -> datetime:
    return datetime.now(UTC)


def claim(
    db: Session, consumer_id: str, owner: str, *, seconds: int = LEASE_SECONDS, model: Any = StreamConsumer
) -> bool:
    """Take or renew the lease of one consumer (atomic UPDATE).

    ``model`` is any table with ``enabled`` / ``lease_owner`` / ``lease_until`` (serving stream
    consumers by default, feature stream ingests too).
    """
    now = _now()
    n = db.execute(
        update(model)
        .where(
            model.id == consumer_id,
            model.enabled.is_(True),
            or_(
                model.lease_owner.is_(None),
                model.lease_owner == owner,
                model.lease_until.is_(None),
                model.lease_until < now,
            ),
        )
        .values(lease_owner=owner, lease_until=now + timedelta(seconds=seconds))
    ).rowcount
    db.commit()
    return bool(n)


def release(db: Session, consumer_id: str, owner: str, *, model: Any = StreamConsumer) -> None:
    db.execute(
        update(model)
        .where(model.id == consumer_id, model.lease_owner == owner)
        .values(lease_owner=None, lease_until=None, state="stopped")
    )
    db.commit()


class _Worker:
    def __init__(self, runner: ConsumerRunner) -> None:
        self.runner = runner
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=self._loop, name=f"stream-{runner.consumer_id[:8]}", daemon=True
        )

    def _loop(self) -> None:
        backoff = 1.0
        while not self.stop.is_set():
            try:
                n = self.runner.run_batch()
                backoff = 1.0
                if n == 0:
                    self.stop.wait(0.2)
            except Exception:  # noqa: BLE001 - keep the thread alive, back off
                _log.exception("stream consumer %s failed", self.runner.consumer_id)
                self.runner.close()
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 60.0)
        self.runner.close()


class Supervisor:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        *,
        owner: str | None = None,
        poll_seconds: float = 5.0,
        block_ms: int = 1000,
    ) -> None:
        self._factory = session_factory
        self.owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self.poll_seconds = poll_seconds
        self.block_ms = block_ms
        self.workers: dict[str, _Worker] = {}
        self._stop = threading.Event()

    def _kinds(self) -> list[tuple[Any, Any]]:
        """``(table, runner class)`` of everything this supervisor runs: scoring consumers and
        feature stream ingests."""
        from pycaret_server.featstore.models import FeatureStreamIngest
        from pycaret_server.featstore.streaming import IngestRunner

        return [(StreamConsumer, ConsumerRunner), (FeatureStreamIngest, IngestRunner)]

    def sync_once(self) -> None:
        """Start the consumers this supervisor holds, stop the ones it lost."""
        wanted: dict[str, Any] = {}
        with self._factory() as db:
            for model, runner_cls in self._kinds():
                ids = db.scalars(select(model.id).where(model.enabled.is_(True))).all()
                for cid in ids:
                    if claim(db, cid, self.owner, model=model):
                        wanted[cid] = runner_cls
            for cid in list(self.workers):
                if cid not in wanted:
                    self._stop_worker(cid)
                    for model, _cls in self._kinds():
                        release(db, cid, self.owner, model=model)
        for cid, runner_cls in wanted.items():
            w = self.workers.get(cid)
            if w is None or not w.thread.is_alive():
                runner = runner_cls(
                    cid, self._factory, consumer_name=self.owner, block_ms=self.block_ms
                )
                w = _Worker(runner)
                self.workers[cid] = w
                w.thread.start()

    def _stop_worker(self, cid: str) -> None:
        w = self.workers.pop(cid, None)
        if w is not None:
            w.stop.set()
            w.thread.join(timeout=10)

    def run(self) -> None:
        _log.info("stream supervisor %s started", self.owner)
        while not self._stop.is_set():
            try:
                self.sync_once()
            except Exception:  # noqa: BLE001
                _log.exception("stream supervisor sync failed")
            self._stop.wait(self.poll_seconds)
        self.shutdown()

    def stop(self) -> None:
        self._stop.set()

    def shutdown(self) -> None:
        for cid in list(self.workers):
            self._stop_worker(cid)
            try:
                with self._factory() as db:
                    for model, _cls in self._kinds():
                        release(db, cid, self.owner, model=model)
            except Exception:  # noqa: BLE001
                pass


_in_api: Supervisor | None = None
_in_api_thread: threading.Thread | None = None


def start_in_api(session_factory: Callable[[], Session]) -> Supervisor:
    """Run the supervisor inside the API process (``stream_consumers_in_api``)."""
    global _in_api, _in_api_thread
    if _in_api is None:
        _in_api = Supervisor(session_factory)
        _in_api_thread = threading.Thread(target=_in_api.run, name="stream-supervisor", daemon=True)
        _in_api_thread.start()
    return _in_api


def stop_in_api() -> None:
    global _in_api, _in_api_thread
    if _in_api is not None:
        _in_api.stop()
        if _in_api_thread is not None:
            _in_api_thread.join(timeout=15)
    _in_api = None
    _in_api_thread = None


def wait_forever(sup: Supervisor) -> None:  # pragma: no cover - CLI loop
    try:
        sup.run()
    except KeyboardInterrupt:
        sup.stop()
        sup.shutdown()
    time.sleep(0)
