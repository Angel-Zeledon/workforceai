"""Run events cross processes: a worker pod's events reach a WebSocket on another API pod.

Two "processes" are simulated in one: the publisher side switches the module's origin id
to ``worker``; the subscriber side keeps its own. A tiny fake Redis shares the channels.
No network, no real Redis.
"""

from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest

from pycaret_server.runs import pubsub
from pycaret_server.runs.broker import event_broker


class _FakePubSub:
    def __init__(self, hub: _FakeRedis) -> None:
        self._hub = hub
        self._q: queue.Queue[str] = queue.Queue()
        self.closed = False

    def subscribe(self, channel: str) -> None:
        with self._hub.lock:
            self._hub.subs.setdefault(channel, []).append(self)

    def get_message(self, timeout: float = 0.0):
        try:
            data = self._q.get(timeout=timeout)
        except queue.Empty:
            return None
        return {"type": "message", "data": data}

    def close(self) -> None:
        self.closed = True


class _FakeRedis:
    """The few calls pubsub.py makes: ``publish`` and ``pubsub().subscribe/get_message/close``."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.subs: dict[str, list[_FakePubSub]] = {}
        self.published: list[tuple[str, str]] = []

    def publish(self, channel: str, message: str) -> int:
        with self.lock:
            self.published.append((channel, message))
            targets = list(self.subs.get(channel, []))
        for ps in targets:
            ps._q.put(message)
        return len(targets)

    def pubsub(self, ignore_subscribe_messages: bool = True) -> _FakePubSub:
        return _FakePubSub(self)


@pytest.fixture
def redis_world(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(
        pubsub, "get_settings", lambda: SimpleNamespace(runs_backend="redis", redis_url="fake://")
    )
    monkeypatch.setattr(pubsub, "_publisher", lambda: fake)
    monkeypatch.setattr(pubsub, "_subscriber_client", lambda: fake)
    monkeypatch.setattr(pubsub, "_POLL_SECONDS", 0.05)
    monkeypatch.setattr(pubsub, "_ORIGIN", "api-pod")
    monkeypatch.setattr(pubsub, "IDLE_GRACE_SECONDS", 0.0)
    event_broker.clear()
    yield fake
    event_broker.clear()  # idle subscriber threads now see no watcher and end
    deadline = time.monotonic() + 3
    while pubsub._subscribed and time.monotonic() < deadline:
        time.sleep(0.02)
    with pubsub._subscribed_lock:
        pubsub._subscribed.clear()
    event_broker.clear()


def _as_worker(monkeypatch, fn, *args):
    with monkeypatch.context() as m:
        m.setattr(pubsub, "_ORIGIN", "worker-pod")
        fn(*args)


def test_worker_events_reach_a_websocket_on_another_pod(redis_world, monkeypatch):
    async def scenario():
        q = event_broker.subscribe("run-1")
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-1")
        _as_worker(monkeypatch, pubsub.publish_to_redis, "run-1", {"kind": "trial.start", "n": 1})
        first = await asyncio.wait_for(q.get(), 5)
        _as_worker(monkeypatch, pubsub.publish_close_to_redis, "run-1")
        end = await asyncio.wait_for(q.get(), 5)
        return first, end

    first, end = asyncio.run(scenario())
    assert first == {"kind": "trial.start", "n": 1}
    assert end is event_broker.END


def test_a_process_does_not_receive_its_own_events_twice(redis_world):
    async def scenario():
        q = event_broker.subscribe("run-2")
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-2")
        pubsub.publish_to_redis("run-2", {"kind": "mine"})  # origin == this process: skipped
        redis_world.publish(
            pubsub._channel("run-2"), json.dumps({"o": "worker-pod", "e": {"kind": "theirs"}})
        )
        return await asyncio.wait_for(q.get(), 5)

    assert asyncio.run(scenario()) == {"kind": "theirs"}


def test_two_api_pods_each_serve_their_own_clients(redis_world, monkeypatch):
    """Each pod bridges the channel into its own broker; both sockets see the event."""
    async def scenario():
        q_a = event_broker.subscribe("run-3")  # pod A's client
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-3")
        # Pod B: another process, i.e. another broker and another subscription on the channel.
        other_broker = type(event_broker)()
        q_b = other_broker.subscribe("run-3")
        ps = redis_world.pubsub()
        ps.subscribe(pubsub._channel("run-3"))
        _as_worker(monkeypatch, pubsub.publish_to_redis, "run-3", {"kind": "x"})
        raw = await asyncio.to_thread(ps.get_message, 5)
        other_broker.publish("run-3", json.loads(raw["data"])["e"])
        return await asyncio.wait_for(q_a.get(), 5), await asyncio.wait_for(q_b.get(), 5)

    a, b = asyncio.run(scenario())
    assert a == b == {"kind": "x"}


def test_one_subscriber_thread_per_run_not_per_client(redis_world):
    async def scenario():
        event_broker.subscribe("run-4")
        event_broker.subscribe("run-4")
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-4")
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-4")

    asyncio.run(scenario())
    assert len(redis_world.subs[pubsub._channel("run-4")]) == 1


def test_noop_without_the_redis_backend(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(
        pubsub, "get_settings", lambda: SimpleNamespace(runs_backend="inprocess", redis_url="")
    )
    monkeypatch.setattr(pubsub, "_publisher", lambda: fake)
    pubsub.publish_to_redis("r", {"kind": "x"})
    event_broker.close_run("r")  # tries to propagate, does nothing
    pubsub.ensure_subscribed("r")
    assert fake.published == []
    assert not pubsub._subscribed


def test_database_says_terminal_closes_a_socket_whose_close_message_was_lost(
    redis_world, monkeypatch
):
    monkeypatch.setattr(pubsub, "DB_CHECK_SECONDS", 0.0)
    monkeypatch.setattr(pubsub, "_run_is_terminal", lambda run_id: True)

    async def scenario():
        q = event_broker.subscribe("run-5")
        await asyncio.to_thread(pubsub.ensure_subscribed, "run-5")
        return await asyncio.wait_for(q.get(), 5)

    assert asyncio.run(scenario()) is event_broker.END


def test_wait_for_polls_the_run_row_when_workers_are_remote(monkeypatch):
    from pycaret_server import db as db_pkg
    from pycaret_server import config as config_mod
    from pycaret_server.runs.orchestrator import RunOrchestrator

    statuses = iter(["running", "running", "succeeded"])
    seen: list[str] = []

    class _Sess:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, model, run_id):
            st = next(statuses)
            seen.append(st)
            return SimpleNamespace(status=st)

    monkeypatch.setattr(db_pkg, "get_session", lambda: _Sess())
    monkeypatch.setattr(
        config_mod, "get_settings", lambda: SimpleNamespace(runs_backend="redis")
    )
    RunOrchestrator._poll_db_until_terminal("r", 10.0, interval=0.01)
    assert seen == ["running", "running", "succeeded"]


def test_wait_for_does_not_poll_in_process(monkeypatch):
    from pycaret_server import config as config_mod
    from pycaret_server.runs.orchestrator import RunOrchestrator

    monkeypatch.setattr(
        config_mod, "get_settings", lambda: SimpleNamespace(runs_backend="inprocess")
    )
    RunOrchestrator._poll_db_until_terminal("r", 10.0)  # returns at once, no DB access
