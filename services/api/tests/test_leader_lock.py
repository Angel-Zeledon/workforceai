"""Leader lock: Redis / database / memory backends and the gated scheduler (two replicas)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server import leader, scheduler_lock
from pycaret_server.leader import DbLeaderBackend, MemoryLeaderBackend, RedisLeaderBackend


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t

    def dt(self) -> datetime:
        return datetime.fromtimestamp(self.t, UTC)


class FakeRedis:
    """The few commands the Redis backend uses (SET NX PX, GET, the two Lua scripts)."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.data: dict[str, tuple[str, float]] = {}

    def _get(self, key):
        v = self.data.get(key)
        if v is not None and v[1] <= self.clock():
            del self.data[key]
            return None
        return v

    def set(self, key, value, nx=False, px=None):
        if nx and self._get(key) is not None:
            return None
        self.data[key] = (value, self.clock() + px / 1000.0)
        return True

    def get(self, key):
        v = self._get(key)
        return v[0].encode() if v else None

    def eval(self, script, numkeys, key, token, *args):
        v = self._get(key)
        if v is None or v[0] != token:
            return 0
        if "PEXPIRE" in script:
            self.data[key] = (v[0], self.clock() + int(args[0]) / 1000.0)
        else:
            del self.data[key]
        return 1


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def db(tmp_path, monkeypatch):
    from pycaret_server.config import get_settings
    from pycaret_server.db import Base
    from pycaret_server.db import session as sess_mod

    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{tmp_path / 'l.db'}")
    get_settings.cache_clear()
    monkeypatch.setattr(
        sess_mod, "engine", create_engine(f"sqlite:///{tmp_path / 'l.db'}", connect_args={"check_same_thread": False})
    )
    monkeypatch.setattr(
        sess_mod, "session_factory", sessionmaker(bind=sess_mod.engine, autoflush=False, expire_on_commit=False)
    )
    Base.metadata.create_all(sess_mod.engine)
    yield
    leader.set_backend(None)
    get_settings.cache_clear()


def _backend(kind: str, clock: Clock):
    if kind == "memory":
        return MemoryLeaderBackend(clock)
    if kind == "redis":
        return RedisLeaderBackend(FakeRedis(clock))
    return DbLeaderBackend(clock.dt)


@pytest.fixture(params=["memory", "redis", "db"])
def backend(request, clock):
    if request.param == "db":
        request.getfixturevalue("db")
    return _backend(request.param, clock)


def test_single_leader_and_failover_after_ttl(backend, clock):
    assert backend.acquire("s", "A", 30)
    assert not backend.acquire("s", "B", 30)
    assert backend.holder("s") == "A"
    clock.t += 29
    assert backend.acquire("s", "A", 30)  # renewing keeps it
    clock.t += 29
    assert not backend.acquire("s", "B", 30)
    clock.t += 2  # A stopped renewing: expired
    assert backend.holder("s") is None
    assert backend.acquire("s", "B", 30)
    assert backend.holder("s") == "B"
    assert not backend.renew("s", "A", 30)  # the old leader cannot extend or take back
    assert not backend.acquire("s", "A", 30)


def test_renew_only_for_the_holder_and_not_after_expiry(backend, clock):
    assert not backend.renew("s", "A", 30)
    backend.acquire("s", "A", 10)
    assert backend.renew("s", "A", 10)
    assert not backend.renew("s", "B", 10)
    clock.t += 11
    assert not backend.renew("s", "A", 10)


def test_release_is_compare_and_delete(backend, clock):
    backend.acquire("s", "A", 30)
    assert not backend.release("s", "B")
    assert backend.holder("s") == "A"
    assert backend.release("s", "A")
    assert backend.holder("s") is None
    assert backend.acquire("s", "B", 30)  # a standby takes over at once
    assert not backend.release("s", "A")  # a stale release never frees the successor
    assert backend.holder("s") == "B"


def test_names_are_independent(backend):
    assert backend.acquire("one", "A", 30)
    assert backend.acquire("two", "B", 30)


def test_claim_is_first_writer_wins(backend, clock):
    assert backend.claim("job|100", "A", 60)
    assert not backend.claim("job|100", "B", 60)
    assert backend.claim("job|102", "B", 60)


def test_redis_release_script_never_deletes_other_token(clock):
    r = FakeRedis(clock)
    b = RedisLeaderBackend(r)
    b.acquire("s", "tokA", 5)
    clock.t += 6
    b.acquire("s", "tokB", 5)
    assert not b.release("s", "tokA")
    assert b.holder("s") == "tokB"


def test_db_epoch_increases_on_takeover_only(db, clock):
    b = DbLeaderBackend(clock.dt)
    b.acquire("s", "A", 10)
    b.acquire("s", "A", 10)
    assert scheduler_lock.current("s")["epoch"] == 1
    clock.t += 11
    b.acquire("s", "B", 10)
    assert scheduler_lock.current("s")["epoch"] == 2


def test_db_concurrent_acquire_one_winner(db):
    b = DbLeaderBackend()
    wins: list[str] = []

    def go(h):
        if b.acquire("race", h, 30):
            wins.append(h)

    ts = [threading.Thread(target=go, args=(f"h{i}",)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(wins) == 1


# ---------------------------------------------------------------- the scheduler


@pytest.fixture
def two(monkeypatch, clock):
    leader.set_backend(MemoryLeaderBackend(clock))
    scheduler_lock._leading.clear()
    yield
    leader.set_backend(None)


def _as(monkeypatch, who: str):
    monkeypatch.setattr(scheduler_lock, "PROCESS_ID", who)


def test_two_instances_one_leader_failover_no_double_fire(two, clock, monkeypatch):
    t0 = clock.dt()
    fired: list[tuple[str, str]] = []

    def tick(who: str, at: datetime) -> None:
        _as(monkeypatch, who)
        if scheduler_lock.may_run("job-1", now=at):
            fired.append((who, at.isoformat()))

    tick("A", t0)
    tick("B", t0)
    assert fired == [("A", t0.isoformat())]
    # same fire time delivered to both again: still once
    tick("A", t0)
    tick("B", t0)
    assert len(fired) == 1
    # A keeps renewing, B stays a standby
    for i in range(1, 4):
        clock.t += 20
        tick("B", clock.dt())
        tick("A", clock.dt())
    assert {w for w, _ in fired} == {"A"}
    # A dies (no renewal) -> after the TTL B takes over and fires
    clock.t += 61
    tick("B", clock.dt())
    assert fired[-1][0] == "B"
    # the old leader comes back: it is a standby now
    n = len(fired)
    clock.t += 10
    tick("A", clock.dt())
    assert len(fired) == n


def test_clean_shutdown_hands_over_immediately(two, clock, monkeypatch):
    _as(monkeypatch, "A")
    assert scheduler_lock.acquire()
    _as(monkeypatch, "B")
    assert not scheduler_lock.acquire()
    _as(monkeypatch, "A")
    scheduler_lock.release()
    _as(monkeypatch, "B")
    assert scheduler_lock.acquire()
    assert scheduler_lock.current()["is_me"]


def test_two_leaders_for_a_moment_still_fire_once(two, clock, monkeypatch):
    now = clock.dt()
    assert scheduler_lock.claim_tick("j", scheduler_lock.slot_for(now), "A")
    assert not scheduler_lock.claim_tick("j", scheduler_lock.slot_for(now), "B")


def test_disabled_lock_runs_everywhere(two, monkeypatch):
    monkeypatch.setenv("PYCARET_SCHEDULER_LEADER_LOCK", "false")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    try:
        for who in ("A", "B"):
            _as(monkeypatch, who)
            assert scheduler_lock.may_run("j")
    finally:
        get_settings.cache_clear()


def test_backend_error_skips_the_tick(monkeypatch):
    class Boom(MemoryLeaderBackend):
        def acquire(self, *a, **k):
            raise ConnectionError("redis down")

    leader.set_backend(Boom())
    try:
        assert scheduler_lock.may_run("j") is False
    finally:
        leader.set_backend(None)


def test_gate_wrapper_is_idempotent_and_exempts_local_jobs(two, monkeypatch):
    calls: list[int] = []

    def fn():
        calls.append(1)

    g = scheduler_lock.gate_scheduler_job(fn, "system:x")
    assert scheduler_lock.gate_scheduler_job(g, "system:x") is g
    assert scheduler_lock.gate_scheduler_job(fn, "serving_tick") is fn
    assert scheduler_lock.gate_scheduler_job(fn, scheduler_lock.LEASE_HEARTBEAT_JOB_ID) is fn
    _as(monkeypatch, "A")
    g()
    assert calls == [1]
    _as(monkeypatch, "B")
    g()
    assert calls == [1]  # B is a standby


def test_scheduler_gates_every_added_job(two):
    from pycaret_server.scheduler import _LeaderGatedScheduler

    s = _LeaderGatedScheduler(timezone="UTC")
    s.add_job(lambda: None, "interval", seconds=60, id="system:foo")
    s.add_job(lambda: None, "interval", seconds=60, id="serving_tick")
    assert getattr(s.get_job("system:foo").func, "_leader_gated", False)
    assert not getattr(s.get_job("serving_tick").func, "_leader_gated", False)


def test_renew_interval_setting(monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SCHEDULER_LEASE_SECONDS", "60")
    get_settings.cache_clear()
    assert scheduler_lock.renew_interval() == 20
    monkeypatch.setenv("PYCARET_SCHEDULER_LEASE_RENEW_SECONDS", "10")
    get_settings.cache_clear()
    assert scheduler_lock.renew_interval() == 10
    monkeypatch.setenv("PYCARET_SCHEDULER_LEASE_RENEW_SECONDS", "500")
    get_settings.cache_clear()
    assert scheduler_lock.renew_interval() == 30  # never above half the lease
    get_settings.cache_clear()


def test_backend_selection(monkeypatch):
    from pycaret_server.config import get_settings

    leader.set_backend(None)
    monkeypatch.delenv("PYCARET_LEADER_REDIS_URL", raising=False)
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")
    get_settings.cache_clear()
    assert leader.redis_url_for_leader() is None
    assert isinstance(leader.get_backend(), DbLeaderBackend)
    leader.set_backend(None)
    monkeypatch.setenv("PYCARET_LEADER_REDIS_URL", "redis://example.invalid:6379/2")
    get_settings.cache_clear()
    assert leader.redis_url_for_leader() == "redis://example.invalid:6379/2"
    leader.set_backend(None)
    monkeypatch.delenv("PYCARET_LEADER_REDIS_URL")
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "redis")
    get_settings.cache_clear()
    assert leader.redis_url_for_leader()
    leader.set_backend(None)
    get_settings.cache_clear()


def test_migration_chain():
    """The lease-epoch migration follows prediction tracing, and the chain has one head.

    (agents-ship: later revisions may merge heads with a tuple ``down_revision``, so the
    single-head check uses Alembic's own script graph instead of a regex.)
    """
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(leader.__file__).parent
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_revision("b3d5f7a9c1e2").down_revision == "a8c2e4f6b1d3"
    assert len(script.get_heads()) == 1
