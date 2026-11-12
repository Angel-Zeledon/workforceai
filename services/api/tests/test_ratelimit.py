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
