"""Jobs survive a lost worker, a cancel frees the worker, short work goes first.

Production, 2026-12-20: with one worker, a cancelled training that kept
computing (or a restart in the middle of one) left every later job waiting.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker

from pycaret_server import worker
from pycaret_server.db import Base, Job, get_session
from pycaret_server.db import session as sess_mod
from pycaret_server.runs import queue_redis


@pytest.fixture
def queued(tmp_path, monkeypatch) -> list[tuple[str, str]]:
    """An empty database, and what was put on the Redis queue."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    monkeypatch.setattr(sess_mod, "engine", engine)
    monkeypatch.setattr(sess_mod, "session_factory", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        queue_redis, "enqueue_job", lambda job_id, *, queue="default", redis_url, **kw: sent.append((job_id, queue))
    )
    monkeypatch.setattr(queue_redis, "heartbeat", lambda *a, **k: None)
    return sent


def _job(**values) -> str:
    with get_session() as s:
        job = Job(**{"kind": "trial", "status": "queued", "queue": "default", "payload": {}, **values})
        s.add(job)
        s.commit()
        return job.id


def _read(job_id: str) -> Job:
    with get_session() as s:
        job = s.get(Job, job_id)
        s.expunge(job)
        return job


def _ago(seconds: float) -> datetime:
    return datetime.now(UTC) - timedelta(seconds=seconds)


def _lost(**values) -> str:
    return _job(
        **{
            "status": "running",
            "locked_by": "worker-dead",
            "locked_at": _ago(900),
            "started_at": _ago(900),
            "heartbeat_at": _ago(600),
            "attempts": 1,
            **values,
        }
    )


def test_a_training_of_a_dead_worker_goes_back_to_the_queue(queued) -> None:
    job_id = _lost()
    worker.recover_lost_jobs(redis_url="redis://x")
    job = _read(job_id)
    assert (job.status, job.locked_by) == ("queued", None)
    assert queued == [(job_id, "default")]


def test_a_training_that_keeps_losing_its_worker_ends_as_failed(queued) -> None:
    job_id = _lost(attempts=3, max_attempts=3)
    worker.recover_lost_jobs(redis_url="redis://x")
    job = _read(job_id)
    assert job.status == "failed"
    assert "worker lost" in job.error
    assert queued == []


def test_work_that_reaches_other_systems_is_never_repeated(queued) -> None:
    job_id = _lost(kind="crm_push")
    worker.recover_lost_jobs(redis_url="redis://x")
    assert _read(job_id).status == "failed"
    assert queued == []


@pytest.mark.parametrize(
    "values",
    [
        {"heartbeat_at": 5},  # alive
        {"locked_by": "agent:1"},  # a compute agent has its own sweep
        {"locked_by": "inprocess"},
        {"heartbeat_at": None, "locked_at": 300},  # a worker of the previous version
    ],
)
def test_live_jobs_are_left_alone(queued, values) -> None:
    # Seconds become dates here: pytest builds the parameters long before a slow suite reaches this test.
    job_id = _lost(**{k: _ago(v) if isinstance(v, int) else v for k, v in values.items()})
    worker.recover_lost_jobs(redis_url="redis://x")
    assert _read(job_id).status == "running"
    assert queued == []


def test_a_job_that_will_be_retried_is_really_queued_again(queued, monkeypatch) -> None:
    def boom(job, session):
        raise RuntimeError("database went away")

    monkeypatch.setitem(worker._HANDLERS, "trial", boom)
    job_id = _job()
    worker._claim_and_run(job_id, worker_id="w1", redis_url="redis://x")
    assert _read(job_id).status == "queued"
    assert queued == [(job_id, "default")]


def test_a_failed_push_to_another_system_is_not_retried(queued, monkeypatch) -> None:
    def boom(job, session):
        raise RuntimeError("no")

    monkeypatch.setitem(worker._HANDLERS, "crm_push", boom)
    job_id = _job(kind="crm_push")
    worker._claim_and_run(job_id, worker_id="w1", redis_url="redis://x")
    assert _read(job_id).status == "failed"
    assert queued == []


def test_a_running_job_shows_it_is_alive(queued, monkeypatch) -> None:
    monkeypatch.setattr(worker, "WATCH_SECONDS", 0.05)
    seen: list[datetime | None] = []

    def slow(job, session):
        time.sleep(0.5)
        seen.append(_read(job.id).heartbeat_at)

    monkeypatch.setitem(worker._HANDLERS, "trial", slow)
    worker._claim_and_run(_job(), worker_id="w1", redis_url="redis://x")
    assert seen[0] is not None


def _cancel_soon(job_id: str) -> None:
    def cancel():
        time.sleep(0.3)
        with get_session() as s:
            s.execute(update(Job).where(Job.id == job_id).values(status="cancelled"))
            s.commit()

    threading.Thread(target=cancel, daemon=True).start()


def test_cancelling_a_training_frees_the_worker(queued, monkeypatch) -> None:
    monkeypatch.setattr(worker, "WATCH_SECONDS", 0.05)

    def endless(job, session):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            try:
                time.sleep(0.01)
            except Exception:  # noqa: BLE001 - engine code swallows a candidate's error
                pass

    monkeypatch.setitem(worker._HANDLERS, "trial", endless)
    job_id = _job()
    _cancel_soon(job_id)
    t0 = time.monotonic()
    worker._claim_and_run(job_id, worker_id="w1", redis_url="redis://x")
    assert time.monotonic() - t0 < 4
    job = _read(job_id)
    assert (job.status, job.locked_by) == ("cancelled", None)


def test_a_cancelled_training_stuck_in_native_code_replaces_the_worker(queued, monkeypatch) -> None:
    monkeypatch.setattr(worker, "WATCH_SECONDS", 0.05)
    monkeypatch.setattr(worker, "CANCEL_GRACE_SECONDS", 0.3)
    replaced: list[bool] = []
    monkeypatch.setattr(worker, "_replace_process", lambda: replaced.append(True))
    monkeypatch.setitem(worker._HANDLERS, "trial", lambda job, session: time.sleep(2))
    job_id = _job()
    _cancel_soon(job_id)
    worker._claim_and_run(job_id, worker_id="w1", redis_url="redis://x")
    assert replaced == [True]


def test_short_work_goes_before_waiting_trainings(monkeypatch) -> None:
    lists: dict[str, list[str]] = {}

    class Fake:
        def lpush(self, key, value):
            lists.setdefault(key, []).insert(0, value)

        def brpop(self, keys, timeout):
            for k in keys:
                if lists.get(k):
                    return k, lists[k].pop()
            return None

    monkeypatch.setattr(queue_redis, "_client", lambda *a, **k: Fake())
    for name in ("training-1", "training-2"):
        queue_redis.enqueue_job(name, queue="default", redis_url="r", training=True)
    for name in ("predict-1", "predict-2"):
        queue_redis.enqueue_job(name, queue="default", redis_url="r")
    order = [queue_redis.dequeue_job(["default"], redis_url="r", timeout=1) for _ in range(4)]
    assert order == ["predict-1", "predict-2", "training-1", "training-2"]
