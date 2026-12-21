"""Security package sau: sessions, API keys, login hardening, probes, logs.

Findings AU-3, AU-4, AU-5, AU-7, AU-8, AU-9 and AU-10 of the Studio v2
security audit. AU-6 (sign-up confirms registered emails) is accepted by
owner ruling and only documented.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"
NEW_PW = "another-long-passphrase"
API = "/api/v1"
EMAIL = "ada@example.com"


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")
    monkeypatch.setenv("PYCARET_TRUST_FORWARDED_FOR", "true")
    for k, v in env.items():
        monkeypatch.setenv(k, v)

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
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch)


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _signup_in_the_past(client, monkeypatch) -> dict:
    """Sign up with the token clock 30 s behind, so its access token is 'old'."""
    from pycaret_server.auth import tokens

    real = tokens._now_ts
    monkeypatch.setattr(tokens, "_now_ts", lambda: real() - 30)
    r = client.post(
        f"{API}/auth/signup",
        json={"email": EMAIL, "password": PW, "accept_terms": True},
    )
    monkeypatch.setattr(tokens, "_now_ts", real)
    assert r.status_code == 201, r.text
    return r.json()


def _mint_key(client, headers, **body) -> TestClient:
    return client.post(f"{API}/auth/api-keys", json={"name": "ci", **body}, headers=headers)


def _login(client, password=PW, ip="203.0.113.1", email=EMAIL):
    return client.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
    )


# ─────────────────────────── AU-3: password change/reset cuts access tokens


def test_change_password_invalidates_outstanding_access_tokens(client, monkeypatch) -> None:
    t = _signup_in_the_past(client, monkeypatch)
    old = _bearer(t["access_token"])
    assert client.get(f"{API}/auth/me", headers=old).status_code == 200
    r = client.post(
        f"{API}/auth/change-password",
        json={"current_password": PW, "new_password": NEW_PW, "refresh_token": t["refresh_token"]},
        headers=old,
    )
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    # The caller's kept session refreshes into a working access token.
    fresh = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert fresh.status_code == 200
    assert (
        client.get(f"{API}/auth/me", headers=_bearer(fresh.json()["access_token"])).status_code
        == 200
    )


def test_reset_password_invalidates_outstanding_access_tokens(client, monkeypatch) -> None:
    from pycaret_server.db import PasswordResetToken, User

    t = _signup_in_the_past(client, monkeypatch)
    old = _bearer(t["access_token"])
    token = "reset-token-for-the-test-0123456789"
    with _db() as db:
        uid = db.scalar(select(User.id).where(User.email == EMAIL))
        db.add(
            PasswordResetToken(
                user_id=uid,
                token_hash=hashlib.sha256(token.encode()).hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
        db.commit()
    r = client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": NEW_PW})
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401


def test_token_minted_in_the_same_second_is_still_cut_off(client) -> None:
    """No clock trick: the version counter has no same-second window."""
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    old = _bearer(t["access_token"])
    r = client.post(
        f"{API}/auth/change-password",
        json={"current_password": PW, "new_password": NEW_PW},
        headers=old,
    )
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    fresh = _login(client, NEW_PW).json()["access_token"]
    assert client.get(f"{API}/auth/me", headers=_bearer(fresh)).status_code == 200


def test_token_without_version_claim_matches_version_zero(client) -> None:
    """Tokens minted before the counter existed keep working until a bump."""
    import jwt

    from pycaret_server.config import get_settings

    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    s = get_settings()
    claims = jwt.decode(t["access_token"], s.jwt_secret, algorithms=[s.jwt_algorithm])
    assert claims["tv"] == 0
    del claims["tv"]
    legacy = jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert client.get(f"{API}/auth/me", headers=_bearer(legacy)).status_code == 200


def test_password_change_does_not_revoke_api_keys(client, monkeypatch) -> None:
    """Owner ruling: keys are listed for the user to revoke, not auto-revoked."""
    t = _signup_in_the_past(client, monkeypatch)
    key = _mint_key(client, _bearer(t["access_token"])).json()["token"]
    client.post(
        f"{API}/auth/change-password",
        json={"current_password": PW, "new_password": NEW_PW},
        headers=_bearer(t["access_token"]),
    )
    assert client.get(f"{API}/auth/me", headers={"X-PyCaret-Key": key}).status_code == 200


# ─────────────────────────────────────── AU-4: API key scopes + workspace


def test_read_scoped_key_cannot_write(client) -> None:
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    r = _mint_key(client, _bearer(t["access_token"]), scopes=["read"])
    assert r.status_code == 201, r.text
    h = {"X-PyCaret-Key": r.json()["token"]}
    assert client.get(f"{API}/workspaces", headers=h).status_code == 200
    w = client.post(f"{API}/workspaces", json={"name": "from-ci"}, headers=h)
    assert w.status_code == 403


def test_write_scoped_key_can_write(client) -> None:
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    key = _mint_key(client, _bearer(t["access_token"]), scopes=["read", "write"]).json()["token"]
    w = client.post(f"{API}/workspaces", json={"name": "ci-0"}, headers={"X-PyCaret-Key": key})
    assert w.status_code in (200, 201), w.text


def test_unscoped_key_is_read_only_never_full_access(client) -> None:
    """Omitting scopes mints a least-privilege ``read`` key; ``[]`` is refused."""
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    h = _bearer(t["access_token"])
    minted = _mint_key(client, h, scopes=None)
    assert minted.status_code == 201
    assert minted.json()["scopes"] == ["read"]
    key = minted.json()["token"]
    assert client.get(f"{API}/workspaces", headers={"X-PyCaret-Key": key}).status_code == 200
    w = client.post(f"{API}/workspaces", json={"name": "nope"}, headers={"X-PyCaret-Key": key})
    assert w.status_code == 403
    empty = client.post(f"{API}/auth/api-keys", json={"name": "e", "scopes": []}, headers=h)
    assert empty.status_code == 422
    assert "api_key_scopes_required" in empty.text


def test_legacy_stored_empty_scopes_are_read_only() -> None:
    from pycaret_server.auth.scopes import granted_scopes

    assert granted_scopes(None) == frozenset({"read"})
    assert granted_scopes([]) == frozenset({"read"})
    assert granted_scopes(["runs:read"]) == frozenset({"read"})
    # ``write`` also implies ``track`` (logging runs from code, see auth/scopes.py _EXPANDS).
    assert granted_scopes(["write"]) == frozenset({"read", "write", "predict", "track"})
    assert granted_scopes(["predict"]) == frozenset({"predict"})
    assert granted_scopes(["admin"]) == frozenset({"admin"})


@pytest.mark.parametrize("body", [{"scopes": ["admin"]}, {"scopes": ["read", "*"]}])
def test_unknown_scopes_are_rejected(client, body) -> None:
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    assert _mint_key(client, _bearer(t["access_token"]), **body).status_code == 422


def test_legacy_workspace_bound_key_acts_in_its_workspace_only(client) -> None:
    """Rows bound before enforcement existed are limited, not widened."""
    from pycaret_server.db import ApiKey

    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    h = _bearer(t["access_token"])
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    second = client.post(f"{API}/workspaces", json={"name": "Second"}, headers=h).json()["id"]
    key = _mint_key(client, h).json()
    with _db() as db:
        row = db.get(ApiKey, key["id"])
        row.workspace_id = ws
        db.commit()
    k = {"X-PyCaret-Key": key["token"]}
    assert client.get(f"{API}/workspaces/{ws}", headers=k).status_code == 200
    assert client.get(f"{API}/workspaces/{second}", headers=k).status_code == 403


def test_legacy_unknown_scope_key_is_read_only(client) -> None:
    from pycaret_server.db import ApiKey

    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    key = _mint_key(client, _bearer(t["access_token"])).json()
    with _db() as db:
        db.get(ApiKey, key["id"]).scopes = ["runs:read"]
        db.commit()
    h = {"X-PyCaret-Key": key["token"]}
    assert client.get(f"{API}/auth/me", headers=h).status_code == 200
    assert client.post(f"{API}/workspaces", json={"name": "x"}, headers=h).status_code == 403


# ─────────────────────────────────────────── AU-5: login timing oracle


def test_unknown_email_still_runs_a_password_check(client, monkeypatch) -> None:
    from pycaret_server.api import auth as auth_api

    calls: list[str] = []
    real = auth_api.verify_password

    def spy(plain, hashed):
        calls.append(hashed)
        return real(plain, hashed)

    monkeypatch.setattr(auth_api, "verify_password", spy)
    r = _login(client, email="nobody@example.com")
    assert r.status_code == 401
    assert len(calls) == 1, "a dummy bcrypt check must run for unknown accounts"


# ────────────────────────────────────────── AU-7: targeted lockout


def test_failures_from_one_ip_do_not_lock_out_another(client) -> None:
    client.post(f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True})
    codes = [_login(client, "wrong-password-xx", ip="198.51.100.7").status_code for _ in range(6)]
    assert codes[-1] == 429, codes
    assert _login(client, PW, ip="203.0.113.9").status_code == 200


def test_failure_throttle_is_per_email_and_ip(tmp_path, monkeypatch) -> None:
    """One IP burning through its failure budget never locks the victim out."""
    gen = _make_client(
        tmp_path,
        monkeypatch,
        PYCARET_RATE_LIMIT_LOGIN_EMAIL_IP_FAILURES="2",
        PYCARET_RATE_LIMIT_LOGIN_EMAIL_GLOBAL="2",
    )
    client = next(gen)
    try:
        client.post(
            f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
        )
        attacker = "198.51.100.66"
        codes = [_login(client, "wrong-password-xx", ip=attacker).status_code for _ in range(3)]
        assert codes == [401, 401, 429], codes
        # The attacker is throttled even with the right password...
        assert _login(client, PW, ip=attacker).status_code == 429
        # ...and the victim, from an address that has not been failing, is not.
        assert _login(client, PW, ip="203.0.113.9").status_code == 200
    finally:
        gen.close()


def test_soft_global_backoff_never_blocks_a_clean_ip(tmp_path, monkeypatch) -> None:
    """The per-email cap only slows IPs that have themselves failed.

    Replaces the round-0 test that asserted a hard per-email cap, under
    which a correct password from a clean IP got 429 once other IPs had
    failed: that rule let a third party lock a chosen account out.
    """
    gen = _make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_LOGIN_EMAIL_GLOBAL="3")
    client = next(gen)
    try:
        client.post(
            f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
        )
        # Successes never count towards the cap.
        for i in range(4):
            assert _login(client, PW, ip=f"192.0.2.{i + 1}").status_code == 200
        for i in range(3):
            assert _login(client, "wrong-password-xx", ip=f"198.51.100.{i + 1}").status_code == 401
        # The account is now "under attack": a clean IP still gets in...
        assert _login(client, PW, ip="203.0.113.50").status_code == 200
        # ...an IP that already failed for this email must wait, right password or not...
        assert _login(client, PW, ip="198.51.100.1").status_code == 429
        # ...and a fresh attacker IP gets one guess, then waits too.
        assert _login(client, "wrong-password-xx", ip="198.51.100.99").status_code == 401
        assert _login(client, "wrong-password-xx", ip="198.51.100.99").status_code == 429
    finally:
        gen.close()


# ─────────────────────────────────── AU-8: refresh token reuse detection


def _backdate_revocation(refresh_token: str, seconds: int) -> None:
    """Move the session's revocation (and rotation, if any) into the past."""
    from pycaret_server.db import Session as UserSession

    h = hashlib.sha256(refresh_token.encode()).hexdigest()
    past = datetime.now(UTC) - timedelta(seconds=seconds)
    with _db() as db:
        row = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == h))
        assert row.revoked_at is not None
        row.revoked_at = past
        if row.rotated_at is not None:
            row.rotated_at = past
        db.commit()


def _signup_and_second_device(client) -> tuple[dict, dict]:
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    return t, _login(client).json()


def _refresh_status(client, token: str) -> int:
    return client.post(f"{API}/auth/refresh", json={"refresh_token": token}).status_code


def test_stale_token_after_logout_is_a_plain_401(client) -> None:
    t, other = _signup_and_second_device(client)
    client.post(f"{API}/auth/logout", json={"refresh_token": t["refresh_token"]})
    _backdate_revocation(t["refresh_token"], 3600)
    assert _refresh_status(client, t["refresh_token"]) == 401
    assert _refresh_status(client, other["refresh_token"]) == 200, "no family revocation"


def test_stale_token_after_password_change_is_a_plain_401(client) -> None:
    t, other = _signup_and_second_device(client)
    r = client.post(
        f"{API}/auth/change-password",
        json={"current_password": PW, "new_password": NEW_PW, "refresh_token": t["refresh_token"]},
        headers=_bearer(t["access_token"]),
    )
    assert r.status_code == 204
    _backdate_revocation(other["refresh_token"], 3600)
    # Device B's stale token must not log device A out.
    assert _refresh_status(client, other["refresh_token"]) == 401
    assert _refresh_status(client, t["refresh_token"]) == 200


def test_reused_refresh_token_revokes_every_session(client) -> None:
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    other = _login(client).json()
    rotated = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert rotated.status_code == 200
    _backdate_revocation(t["refresh_token"], 3600)

    replay = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert replay.status_code == 401
    for rt in (rotated.json()["refresh_token"], other["refresh_token"]):
        assert client.post(f"{API}/auth/refresh", json={"refresh_token": rt}).status_code == 401


def test_lost_refresh_answer_does_not_sign_out(client) -> None:
    """A reload or a network cut loses the new token: the old one, seconds later, still works."""
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    first = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert first.status_code == 200
    second = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert second.status_code == 200
    assert second.json()["refresh_token"] != first.json()["refresh_token"]
    for pair in (first.json(), second.json()):  # neither tab signs the other out
        assert _refresh_status(client, pair["refresh_token"]) == 200


def test_rotated_token_is_dead_after_sign_out(client) -> None:
    """The grace never brings back a session its owner closed."""
    t = client.post(
        f"{API}/auth/signup", json={"email": EMAIL, "password": PW, "accept_terms": True}
    ).json()
    new = client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]}).json()
    client.post(f"{API}/auth/logout", json={"refresh_token": new["refresh_token"]})
    assert _refresh_status(client, t["refresh_token"]) == 401


# ──────────────────────────────────────────── AU-9: /readyz error text


def test_readyz_does_not_echo_database_errors(client, monkeypatch) -> None:
    from pycaret_server.db import session as sess_mod

    class _Broken:
        def connect(self):
            raise RuntimeError("could not connect: password=hunter2 host=10.0.0.5")

    monkeypatch.setattr(sess_mod, "engine", _Broken())
    r = client.get("/readyz")
    assert r.status_code == 503
    assert "hunter2" not in r.text and "10.0.0.5" not in r.text
    assert r.json()["database"] == "unavailable"


# ─────────────────────────────────────────── AU-10: worker Redis URL logs


def test_worker_never_logs_the_redis_password(monkeypatch, caplog) -> None:
    from pycaret_server import worker
    from pycaret_server.runs import queue_redis

    monkeypatch.setattr(queue_redis, "is_healthy", lambda url: False)
    with caplog.at_level(logging.INFO):
        code = worker.serve(queues=["default"], redis_url="redis://:pw-AU10@redis:6379/0")
    assert code == 2
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "redis:6379" in text
    assert "pw-AU10" not in text


def test_redact_redis_url() -> None:
    from pycaret_server.redaction import redact_redis_url

    assert redact_redis_url("redis://:pw@host:6379/0") == "redis://***@host:6379/0"
    assert redact_redis_url("rediss://user:pw@h/1") == "rediss://***@h/1"
    assert redact_redis_url("redis://localhost:6379/0") == "redis://localhost:6379/0"
