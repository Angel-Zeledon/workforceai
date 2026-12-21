"""Guards for the Redis queue adapter's idle-poll contract.

``dequeue_job`` documents "the job id or None on timeout" and the worker
loop is written against exactly that. Before these tests every idle poll
raised instead: ``redis-py`` >= 6 defaults ``socket_timeout`` to 5s, the
same value as the worker's default ``BRPOP`` timeout, so the client tore
the read down at the instant the server was about to answer ``nil``.
Steady-state idle produced a traceback every poll, and each abandoned
read is a window in which a destructive ``BRPOP`` reply can be lost.

These exercise the adapter against a fake client so they run without a
live Redis; the against-a-real-server proof lives in the task report.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
import redis

# The adapter is loaded straight off disk rather than as
# ``pycaret_server.runs.queue_redis``, because importing it through the package
# would execute ``pycaret_server/runs/__init__.py`` -> ``orchestrator`` ->
# ``pycaret_server.db.session``, and that module builds its engine from
# ``settings.database_url`` AT IMPORT TIME. At collection time that resolves to
# the repo-root ``./pycaret.db``, which every pytest-xdist worker then shares:
# the workers race each other through the Alembic baseline and the suite dies
# with "table users already exists". Every other module here dodges that by
# deferring the import until its fixture has pointed PYCARET_DATABASE_URL at a
# per-test tmp path. This module builds no app, so it skips the package
# entirely — ``queue_redis`` itself imports nothing but ``typing``.
_QUEUE_REDIS_PATH = (
    Path(__file__).resolve().parents[1] / "pycaret_server" / "runs" / "queue_redis.py"
)
_spec = importlib.util.spec_from_file_location("_queue_redis_under_test", _QUEUE_REDIS_PATH)
assert _spec is not None and _spec.loader is not None
queue_redis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(queue_redis)


class _FakeClient:
    """Minimal stand-in for ``redis.Redis`` that records how it was built."""

    def __init__(self, *, brpop_result: Any = None, brpop_raises: BaseException | None = None):
        self.brpop_result = brpop_result
        self.brpop_raises = brpop_raises
        self.brpop_calls: list[dict[str, Any]] = []

    def brpop(self, keys: list[str], timeout: float | None = None) -> Any:
        self.brpop_calls.append({"keys": keys, "timeout": timeout})
        if self.brpop_raises is not None:
            raise self.brpop_raises
        return self.brpop_result


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch):
    """Patch ``_client`` and hand back a recorder for the kwargs it received."""
    captured: dict[str, Any] = {}
    holder: dict[str, _FakeClient] = {}

    def _install(client: _FakeClient) -> None:
        holder["client"] = client

    def _fake(redis_url: str, *, socket_timeout: float | None = None) -> _FakeClient:
        captured["redis_url"] = redis_url
        captured["socket_timeout"] = socket_timeout
        return holder["client"]

    monkeypatch.setattr(queue_redis, "_client", _fake)
    return _install, captured


@pytest.mark.parametrize("blocking_timeout", [0.0, 0.5, 5.0, 30.0, 300.0])
def test_socket_deadline_always_outlives_the_blocking_timeout(blocking_timeout: float) -> None:
    """The whole defect was the two deadlines being equal.

    Asserted as a relationship rather than an absolute number so the margin
    cannot silently evaporate if someone retunes the worker's poll interval.
    """
    assert queue_redis._socket_timeout_for(blocking_timeout) > blocking_timeout


def test_dequeue_job_gives_the_socket_a_margined_deadline(fake_client) -> None:
    """A bare ``_client`` inherits redis-py's 5s default — the bug's root cause."""
    install, captured = fake_client
    install(_FakeClient(brpop_result=None))

    queue_redis.dequeue_job(["default"], redis_url="redis://x:6379/0", timeout=5.0)

    assert captured["socket_timeout"] == queue_redis._socket_timeout_for(5.0)
    assert captured["socket_timeout"] > 5.0


def test_idle_poll_returns_none_when_redis_answers_nil(fake_client) -> None:
    install, _ = fake_client
    install(_FakeClient(brpop_result=None))

    assert queue_redis.dequeue_job(["default"], redis_url="redis://x:6379/0") is None


def test_idle_poll_returns_none_when_the_socket_read_times_out(fake_client) -> None:
    """The documented contract, honoured explicitly.

    The margin above makes this path unlikely, not impossible — a socket
    deadline can only be scheduled later than the server's, never guaranteed
    to fire second under clock skew or a stalled process.
    """
    install, _ = fake_client
    install(_FakeClient(brpop_raises=redis.exceptions.TimeoutError("Timeout reading from socket")))

    assert queue_redis.dequeue_job(["default"], redis_url="redis://x:6379/0") is None


def test_a_genuinely_unreachable_redis_still_raises(fake_client) -> None:
    """The reason the catch is narrow.

    ``ConnectionError`` is a sibling of ``TimeoutError`` under ``RedisError``,
    not a subclass, so a dead Redis reaches the worker's error handling instead
    of being mistaken for an empty queue forever.
    """
    install, _ = fake_client
    install(_FakeClient(brpop_raises=redis.exceptions.ConnectionError("Error 111 connecting")))

    with pytest.raises(redis.exceptions.ConnectionError):
        queue_redis.dequeue_job(["default"], redis_url="redis://x:6379/0")


def test_a_queued_job_is_still_returned(fake_client) -> None:
    """The margin must not come at the cost of delivering work."""
    install, _ = fake_client
    install(_FakeClient(brpop_result=("pycaret:queue:default", "job-42")))

    assert queue_redis.dequeue_job(["default"], redis_url="redis://x:6379/0") == "job-42"


def test_queue_priority_order_is_preserved(fake_client) -> None:
    """GPU workers list ``[gpu, default]`` and rely on BRPOP's left-to-right scan."""
    install, _ = fake_client
    client = _FakeClient(brpop_result=("pycaret:queue:gpu", "job-7"))
    install(client)

    queue_redis.dequeue_job(["gpu", "default"], redis_url="redis://x:6379/0")

    assert client.brpop_calls[0]["keys"] == [
        "pycaret:queue:gpu",
        "pycaret:queue:default:short",
        "pycaret:queue:default",
    ]


def test_other_helpers_keep_the_library_default_socket_timeout() -> None:
    """``_client`` must not pass ``socket_timeout=None`` through.

    redis-py reads an explicit ``None`` as "block forever", which would turn
    ``is_healthy`` — the worker's pre-flight gate — into a hang instead of a
    fast, reportable failure.
    """
    pool = queue_redis._client("redis://x:6379/0").connection_pool
    assert pool.connection_class(**pool.connection_kwargs).socket_timeout is not None
