"""Rate limiting on public auth endpoints (Studio v2, Task 37)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.ratelimit import RateLimiter

API = "/api/v1/auth"
PW = "correct-horse-battery"


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")
    return db_file


def _make_client(db_file) -> tuple[TestClient, Clock]:
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    app = create_app()
    clock = Clock()
    app.state.rate_limiter = RateLimiter(clock=clock)
    return TestClient(app), clock


@pytest.fixture
def client(env) -> Generator[tuple[TestClient, Clock]]:
    c, clock = _make_client(env)
    with c:
        yield c, clock


def _login(c: TestClient, email: str = "a@example.com", **kw):
    return c.post(f"{API}/login", json={"email": email, "password": "wrong-password-1"}, **kw)


def _signup(c: TestClient, i: int, **kw):
    return c.post(
        f"{API}/signup",
        json={"email": f"u{i}@example.com", "password": PW, "accept_terms": True},
        **kw,
    )


def test_login_per_email_limit_and_case_insensitive(client):
    c, _ = client
    for i in range(5):
        assert _login(c, ["a@example.com", "A@Example.com"][i % 2]).status_code == 401
    r = _login(c, "A@EXAMPLE.COM")
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    # Same body regardless of whether the account exists.
    assert _login(c, "a@example.com").json() == r.json()


def test_login_per_ip_limit(client):
    c, _ = client
    for i in range(10):
        assert _login(c, f"user{i}@example.com").status_code == 401
    r = _login(c, "another@example.com")
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_signup_per_ip_limit(client):
    c, _ = client
    for i in range(5):
        assert _signup(c, i).status_code == 201
    r = _signup(c, 99)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 60


def test_window_reset(client):
    c, clock = client
    for _ in range(5):
        _login(c)
    r = _login(c)
    assert r.status_code == 429
    clock.t += int(r.headers["Retry-After"]) - 1
    assert _login(c).status_code == 429
    clock.t += 2
    assert _login(c).status_code == 401


def test_forwarded_for_ignored_by_default(client):
    c, _ = client
    for i in range(10):
        _login(c, f"user{i}@example.com", headers={"X-Forwarded-For": f"9.9.9.{i}"})
    r = _login(c, "x@example.com", headers={"X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 429


def test_forwarded_for_trusted(env, monkeypatch):
    monkeypatch.setenv("PYCARET_TRUST_FORWARDED_FOR", "true")
    c, _ = _make_client(env)
    with c:
        for i in range(10):
            hdr = {"X-Forwarded-For": "spoofed, 9.9.9.9"}
            assert _login(c, f"user{i}@example.com", headers=hdr).status_code == 401
        blocked = _login(c, "x@example.com", headers={"X-Forwarded-For": "x, 9.9.9.9"})
        assert blocked.status_code == 429
        # A different real client (rightmost entry) is unaffected.
        other = _login(c, "y@example.com", headers={"X-Forwarded-For": "x, 8.8.8.8"})
        assert other.status_code == 401


def test_limiter_unit():
    clock = Clock()
    lim = RateLimiter(clock=clock)
    assert lim.hit("k", 2, 10) == 0
    assert lim.hit("k", 2, 10) == 0
    assert lim.hit("k", 2, 10) == 10
    clock.t += 10
    assert lim.hit("k", 2, 10) == 0
    lim.reset()
    assert lim.hit("k", 1, 10) == 0


# --- in-memory bounds -------------------------------------------------------


def test_memory_keys_evicted_after_window():
    clock = Clock()
    lim = RateLimiter(clock=clock)
    for i in range(300):
        lim.hit(f"k{i}", 5, 10)
    assert len(lim._hits) == 300
    clock.t += 11
    for _ in range(RateLimiter._SWEEP_EVERY):  # triggers a sweep
        lim.hit("live", 1000, 10)
    assert set(lim._hits) == {"live"}


def test_memory_key_cap_holds():
    lim = RateLimiter(clock=Clock(), max_keys=50)
    for i in range(500):
        lim.hit(f"k{i}", 5, 3600)
    assert len(lim._hits) == 50
    assert "k499" in lim._hits
    assert "k0" not in lim._hits


# --- forwarded-for parsing --------------------------------------------------


class _Req:
    def __init__(self, xff: str | None, peer: str = "10.0.0.1") -> None:
        self.headers = {"x-forwarded-for": xff} if xff is not None else {}
        self.client = type("C", (), {"host": peer})()


class _Cfg:
    def __init__(self, trust: bool = True, hops: int = 1) -> None:
        self.trust_forwarded_for = trust
        self.forwarded_for_hops = hops


def test_client_ip_hops_two_and_spoof():
    from pycaret_server.ratelimit import client_ip

    cfg = _Cfg(hops=2)
    assert client_ip(_Req("1.1.1.1, 10.1.1.1"), cfg) == "1.1.1.1"
    # Client-prepended entries do not change the selected one.
    assert client_ip(_Req("6.6.6.6, 1.1.1.1, 10.1.1.1"), cfg) == "1.1.1.1"


def test_client_ip_short_header_and_garbage_fall_back_to_peer():
    from pycaret_server.ratelimit import client_ip

    assert client_ip(_Req("1.1.1.1"), _Cfg(hops=2)) == "10.0.0.1"
    assert client_ip(_Req(None), _Cfg(hops=1)) == "10.0.0.1"
    assert client_ip(_Req("not-an-ip"), _Cfg(hops=1)) == "10.0.0.1"
    assert client_ip(_Req("1.1.1.1, <script>"), _Cfg(hops=1)) == "10.0.0.1"
    assert client_ip(_Req("1.1.1.1"), _Cfg(trust=False)) == "10.0.0.1"


def test_client_ip_ipv6_collapsed_to_64():
    from pycaret_server.ratelimit import client_ip

    a = client_ip(_Req("2001:db8:1:2::1"), _Cfg())
    b = client_ip(_Req("2001:db8:1:2:ffff::9"), _Cfg())
    assert a == b == "2001:db8:1:2::/64"


# --- redis path -------------------------------------------------------------


class FakeRedis:
    """Mimics the sliding-window Lua script's semantics for ``eval``."""

    def __init__(self) -> None:
        self.sets: dict[str, list[float]] = {}
        self.calls: list[tuple] = []

    def eval(self, script, numkeys, key, now, window, limit, member):
        self.calls.append((numkeys, key, now, window, limit))
        hits = [t for t in self.sets.get(key, []) if t > now - window]
        if len(hits) >= limit:
            self.sets[key] = hits
            return str(min(hits)).encode()  # redis returns bytes
        hits.append(now)
        self.sets[key] = hits
        return None


class BrokenRedis:
    def __init__(self) -> None:
        self.n = 0

    def eval(self, *a, **kw):
        self.n += 1
        raise ConnectionError("down")


def test_redis_allow_deny_retry_after_and_hashed_key():
    clock = Clock()
    fake = FakeRedis()
    lim = RateLimiter(clock=clock, redis_client=fake)
    assert lim.hit("login:email:victim@example.com", 2, 60) == 0
    clock.t += 10
    assert lim.hit("login:email:victim@example.com", 2, 60) == 0
    assert lim.hit("login:email:victim@example.com", 2, 60) == 50  # oldest at t0
    numkeys, key, *_ = fake.calls[0]
    assert numkeys == 1
    assert key.startswith("pycaret:rl:") and "victim" not in key
    assert not lim._hits  # memory untouched while redis is healthy
    clock.t += 50
    assert lim.hit("login:email:victim@example.com", 2, 60) == 0


def test_redis_error_falls_back_to_memory_with_cooldown(caplog):
    clock = Clock()
    broken = BrokenRedis()
    lim = RateLimiter(clock=clock, redis_client=broken)
    with caplog.at_level("WARNING", logger="pycaret_server.ratelimit"):
        assert lim.hit("k", 2, 60) == 0
        assert lim.hit("k", 2, 60) == 0
        assert lim.hit("k", 2, 60) > 0  # still limited, per process
    assert broken.n == 1  # cooldown: redis not retried per request
    assert len([r for r in caplog.records if "redis error" in r.message]) == 1
    clock.t += RateLimiter._REDIS_COOLDOWN + 1
    lim.hit("k", 2, 60)
    assert broken.n == 2  # retried after cooldown, no extra log spam
    assert len([r for r in caplog.records if "redis error" in r.message]) == 1


def test_bad_redis_url_does_not_raise():
    lim = RateLimiter(clock=Clock(), redis_url="not-a-url://x")
    assert lim.hit("k", 1, 10) == 0
    assert lim.hit("k", 1, 10) > 0
