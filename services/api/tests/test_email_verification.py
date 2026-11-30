"""Email verification on sign-up, the unverified-user gate, security notices.

Fake SMTP as in ``test_email_reset``: ``mailer.deliver`` appends to an
outbox and ``send_async`` runs inline.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import pycaret_server

PW = "correct-horse-battery"
NEW_PW = "another-long-passphrase"
API = "/api/v1/auth"
BASE = "https://studio.example.com"
_SERVER_ROOT = Path(pycaret_server.__file__).resolve().parents[1]


def _make_client(
    tmp_path, monkeypatch, *, smtp: bool = True, require: str | None = None
) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.delenv("PYCARET_SMTP_HOST", raising=False)
    monkeypatch.delenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", raising=False)
    if smtp:
        monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    if require is not None:
        monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", require)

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
def outbox(monkeypatch) -> list[EmailMessage]:
    from pycaret_server import mailer

    sent: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", sent.append)
    monkeypatch.setattr(mailer, "send_async", mailer.send_email)
    return sent


@pytest.fixture
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch)


def _signup(client: TestClient, email: str = "ada@example.com"):
    return client.post(
        f"{API}/signup",
        json={"email": email, "password": PW, "display_name": "Ada", "accept_terms": True},
    )


def _login(client: TestClient, email: str = "ada@example.com", password: str = PW) -> dict:
    r = client.post(f"{API}/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _auth(pair: dict) -> dict:
    return {"Authorization": f"Bearer {pair['access_token']}"}


def _plain(msg: EmailMessage) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def _verify_token(msg: EmailMessage) -> str:
    m = re.search(r"https://studio\.example\.com/verify-email\?token=([\w-]+)", _plain(msg))
    assert m, _plain(msg)
    return m.group(1)


def _verify(
    client: TestClient, token: str, pair: dict | None = None, email: str = "ada@example.com"
):
    """POST /verify-email as the account's owner (signed in, as the web does)."""
    pair = pair or _login(client, email)
    return client.post(f"{API}/verify-email", json={"token": token}, headers=_auth(pair))


def _resend(client: TestClient, pair: dict):
    return client.post(f"{API}/resend-verification", headers=_auth(pair))


def _db():
    from pycaret_server.db import get_session

    return get_session()


# ------------------------------------------------------------------ config


def test_config_reports_verification_required(client):
    body = client.get(f"{API}/config").json()
    assert body["email_verification_required"] is True


def test_verification_off_without_smtp(tmp_path, monkeypatch, outbox):
    gen = _make_client(tmp_path, monkeypatch, smtp=False)
    c = next(gen)
    try:
        assert c.get(f"{API}/config").json()["email_verification_required"] is False
        r = _signup(c)
        assert r.status_code == 201, r.text  # pre-verification behaviour
        assert c.get("/api/v1/workspaces", headers=_auth(r.json())).status_code == 200
    finally:
        gen.close()


def test_flag_false_keeps_signup_login(tmp_path, monkeypatch, outbox):
    gen = _make_client(tmp_path, monkeypatch, require="false")
    c = next(gen)
    try:
        assert c.get(f"{API}/config").json()["email_verification_required"] is False
        r = _signup(c)
        assert r.status_code == 201, r.text
        assert c.get("/api/v1/workspaces", headers=_auth(r.json())).status_code == 200
        assert outbox == []
    finally:
        gen.close()


def test_flag_defaults_to_public_signup():
    from pycaret_server.config import Settings

    assert Settings(allow_public_signup=True).email_verification_enabled() is True
    assert Settings(allow_public_signup=False).email_verification_enabled() is False
    assert (
        Settings(
            allow_public_signup=True, require_email_verification=False
        ).email_verification_enabled()
        is False
    )
    assert (
        Settings(
            allow_public_signup=False, require_email_verification=True
        ).email_verification_enabled()
        is True
    )


def test_prod_refuses_verification_without_email(monkeypatch):
    from pydantic import ValidationError

    from pycaret_server.config import Settings

    monkeypatch.delenv("PYCARET_SMTP_HOST", raising=False)
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", raising=False)
    prod = {
        "environment": "prod",
        "jwt_secret": "x" * 64,
        "secrets_key": "k" * 44,
        "allow_public_signup": True,
    }
    with pytest.raises(ValidationError, match="PYCARET_REQUIRE_EMAIL_VERIFICATION"):
        Settings(**prod)
    # Explicitly off, or email configured: boots.
    Settings(**prod, require_email_verification=False)
    Settings(**prod, smtp_host="smtp.hostinger.com", public_base_url=BASE)


# ----------------------------------------------------------------- sign-up


def test_signup_returns_pending_and_sends_link(client, outbox):
    r = _signup(client)
    assert r.status_code == 202, r.text
    body = r.json()
    assert "access_token" not in body and "refresh_token" not in body
    assert body["verification_required"] is True
    assert len(outbox) == 1
    msg = outbox[0]
    assert msg["To"] == "ada@example.com"
    assert "verify" in msg["Subject"].lower()
    token = _verify_token(msg)
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert f"{BASE}/verify-email?token={token}" in html

    from pycaret_server.db import EmailVerificationToken, User

    with _db() as db:
        row = db.scalar(select(EmailVerificationToken))
        user = db.scalar(select(User))
        assert row is not None and row.token_hash != token and token not in row.token_hash
        assert row.email == "ada@example.com"
        assert user.email_verified_at is None
        expires = row.expires_at.replace(tzinfo=UTC)
        assert timedelta(hours=23) < expires - datetime.now(UTC) <= timedelta(hours=24)


def test_signup_existing_account_is_indistinguishable(client, outbox):
    first = _signup(client)
    token = _verify_token(outbox[0])
    assert _verify(client, token).status_code == 200
    outbox.clear()

    again = _signup(client, "ADA@example.com")
    fresh = _signup(client, "grace@example.com")
    assert again.status_code == fresh.status_code == first.status_code == 202
    assert again.json() == fresh.json()
    # The owner of the existing account gets a notice, not a token.
    to_ada = [m for m in outbox if m["To"] == "ada@example.com"]
    assert len(to_ada) == 1
    assert "verify-email?token=" not in _plain(to_ada[0])
    assert f"{BASE}/login" in _plain(to_ada[0])
    assert f"{BASE}/forgot-password" in _plain(to_ada[0])


def test_signup_again_while_unverified_sends_no_new_link(client, outbox):
    """Verifying needs the password, so a repeat sign-up gets the sign-in / reset notice.

    Someone who pre-registered a victim's address cannot have the victim
    verify it: the victim never learns that password, and a reset (which
    also verifies) replaces it and revokes every session.
    """
    _signup(client)
    assert _signup(client).status_code == 202
    assert len(outbox) == 2
    assert "verify-email?token=" not in _plain(outbox[1])
    assert f"{BASE}/forgot-password" in _plain(outbox[1])


def test_verify_requires_the_owner_session(client, outbox):
    _signup(client)
    token = _verify_token(outbox[0])
    # Not signed in: refused, token not consumed.
    assert client.post(f"{API}/verify-email", json={"token": token}).status_code == 401
    # Signed in as someone else: refused, token not consumed.
    _signup(client, "grace@example.com")
    grace = _login(client, "grace@example.com")
    assert _verify(client, token, grace).status_code == 400
    assert _verify(client, token).status_code == 200


# -------------------------------------------------------------------- gate


def test_unverified_user_can_log_in_but_is_gated(client, outbox):
    _signup(client)
    pair = _login(client)
    h = _auth(pair)

    me = client.get(f"{API}/me", headers=h)
    assert me.status_code == 200
    assert me.json()["email_verification_pending"] is True
    assert me.json()["email_verified_at"] is None

    for method, path, kwargs in [
        ("get", "/api/v1/workspaces", {}),
        ("patch", f"{API}/me", {"json": {"display_name": "X"}}),
        (
            "post",
            f"{API}/change-password",
            {"json": {"current_password": PW, "new_password": NEW_PW}},
        ),
        ("get", f"{API}/me/export", {}),
        ("post", f"{API}/api-keys", {"json": {"name": "k", "scopes": ["read"]}}),
    ]:
        r = getattr(client, method)(path, headers=h, **kwargs)
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"]["code"] == "email_unverified", path

    # Refresh and logout still work.
    r = client.post(f"{API}/refresh", json={"refresh_token": pair["refresh_token"]})
    assert r.status_code == 200
    assert (
        client.post(f"{API}/logout", json={"refresh_token": r.json()["refresh_token"]}).status_code
        == 204
    )


def test_verify_unlocks_the_account(client, outbox):
    _signup(client)
    pair = _login(client)
    token = _verify_token(outbox[0])
    r = _verify(client, token)
    assert r.status_code == 200, r.text
    assert r.json()["verified"] is True

    h = _auth(pair)  # the same access token now works
    assert client.get("/api/v1/workspaces", headers=h).status_code == 200
    me = client.get(f"{API}/me", headers=h).json()
    assert me["email_verification_pending"] is False
    assert me["email_verified_at"] is not None


def test_verify_token_is_single_use(client, outbox):
    _signup(client)
    token = _verify_token(outbox[0])
    assert _verify(client, token).status_code == 200
    r = _verify(client, token)
    assert r.status_code == 400
    assert "invalid or expired" in r.json()["detail"]


def test_verify_rejects_expired_and_unknown_tokens(client, outbox):
    _signup(client)
    token = _verify_token(outbox[0])
    from pycaret_server.db import EmailVerificationToken

    with _db() as db:
        row = db.scalar(select(EmailVerificationToken))
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert _verify(client, token).status_code == 400
    assert _verify(client, "x" * 43).status_code == 400


def test_verify_rejects_token_for_another_address(client, outbox):
    """A token is bound to the address it was sent to."""
    _signup(client)
    token = _verify_token(outbox[0])
    from pycaret_server.db import EmailVerificationToken

    with _db() as db:
        row = db.scalar(select(EmailVerificationToken))
        row.email = "someone-else@example.com"
        db.commit()
    assert _verify(client, token).status_code == 400


def test_websocket_refuses_unverified_user(client, outbox):
    from starlette.websockets import WebSocketDisconnect

    _signup(client)
    pair = _login(client)
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/v1/runs/nope/events/ws?token={pair['access_token']}"):
            pass
    assert exc.value.code == 4403


# ------------------------------------------------------------------ resend


def test_resend_mails_only_unverified_users(client, outbox):
    _signup(client)
    _signup(client, "grace@example.com")
    assert _verify(client, _verify_token(outbox[1]), email="grace@example.com").status_code == 200
    outbox.clear()

    ada = _resend(client, _login(client))
    grace = _resend(client, _login(client, "grace@example.com"))
    assert ada.status_code == grace.status_code == 202
    assert ada.json() == grace.json()
    assert [m["To"] for m in outbox] == ["ada@example.com"]
    _verify_token(outbox[0])


def test_resend_invalidates_older_links(client, outbox):
    _signup(client)
    old = _verify_token(outbox[0])
    pair = _login(client)
    _resend(client, pair)
    new = _verify_token(outbox[1])
    assert _verify(client, old, pair).status_code == 400
    assert _verify(client, new, pair).status_code == 200


def test_resend_is_rate_limited_per_email(client, outbox):
    _signup(client)  # counts against the same per-email bucket
    pair = _login(client)
    codes = [_resend(client, pair).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
    assert len(outbox) == 3
    # Sign-up shares the bucket: a mail-bomb through repeated sign-ups stops too.
    assert _signup(client).status_code == 429


def test_resend_requires_sign_in(client):
    assert client.post(f"{API}/resend-verification").status_code == 401


def test_resend_503_without_email(tmp_path, monkeypatch, outbox):
    gen = _make_client(tmp_path, monkeypatch, smtp=False)
    c = next(gen)
    try:
        pair = _signup(c).json()
        assert _resend(c, pair).status_code == 503
    finally:
        gen.close()


def test_tokens_never_reach_the_logs(client, outbox, caplog, monkeypatch):
    from pycaret_server import mailer

    caplog.set_level(logging.DEBUG)
    _signup(client)
    token = _verify_token(outbox[0])

    def boom(msg):
        raise RuntimeError(f"smtp down {msg['To']}")

    monkeypatch.setattr(mailer, "deliver", boom)
    pair = _login(client)
    _resend(client, pair)
    _verify(client, token, pair)
    assert token not in caplog.text
    assert "verify-email?token=" not in caplog.text


# -------------------------------------------------------- bootstrap admin


def test_bootstrap_admin_is_verified(client, outbox):
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "root@example.com",
            "password": PW,
            "display_name": "Root",
            "workspace_name": "Main",
        },
    )
    assert r.status_code == 201, r.text
    h = _auth(r.json())
    assert client.get("/api/v1/workspaces", headers=h).status_code == 200
    assert client.get(f"{API}/me", headers=h).json()["email_verification_pending"] is False


# -------------------------------------------------------- security notices


def _verified_user(client, outbox) -> dict:
    _signup(client)
    assert _verify(client, _verify_token(outbox[0])).status_code == 200
    outbox.clear()
    return _login(client)


def test_password_change_sends_security_notice(client, outbox):
    pair = _verified_user(client, outbox)
    r = client.post(
        f"{API}/change-password",
        headers=_auth(pair),
        json={
            "current_password": PW,
            "new_password": NEW_PW,
            "refresh_token": pair["refresh_token"],
        },
    )
    assert r.status_code == 204, r.text
    assert len(outbox) == 1
    msg = outbox[0]
    assert msg["To"] == "ada@example.com"
    assert "password" in msg["Subject"].lower()
    text = _plain(msg)
    assert "changed" in text
    assert f"{BASE}/forgot-password" in text
    assert NEW_PW not in text and PW not in text


def test_password_reset_sends_security_notice(client, outbox):
    _verified_user(client, outbox)
    assert (
        client.post(f"{API}/forgot-password", json={"email": "ada@example.com"}).status_code == 202
    )
    m = re.search(r"/reset-password\?token=([\w-]+)", _plain(outbox[0]))
    assert m
    outbox.clear()
    r = client.post(f"{API}/reset-password", json={"token": m.group(1), "new_password": NEW_PW})
    assert r.status_code == 204, r.text
    assert len(outbox) == 1
    assert "reset" in _plain(outbox[0])
    assert "reset-password?token=" not in _plain(outbox[0])


def test_reset_verifies_the_address(client, outbox):
    """A reset link proves control of the inbox, like a verification link."""
    _signup(client)
    outbox.clear()
    client.post(f"{API}/forgot-password", json={"email": "ada@example.com"})
    m = re.search(r"/reset-password\?token=([\w-]+)", _plain(outbox[0]))
    assert (
        client.post(
            f"{API}/reset-password", json={"token": m.group(1), "new_password": NEW_PW}
        ).status_code
        == 204
    )
    pair = _login(client, password=NEW_PW)
    assert client.get("/api/v1/workspaces", headers=_auth(pair)).status_code == 200


# --------------------------------------------------------------- migration


def test_migration_is_the_single_head_and_backfills(tmp_path, monkeypatch):
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from pycaret_server.db.bootstrap import _run_alembic

    cfg = Config(str(_SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_ROOT / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    rev = script.get_revision("b7d2e9c4a1f8")
    assert rev.down_revision == "e3b9d4f7a2c6"
    # Later migrations (demo accounts, c8f4d2a6e9b1) chain on top of this one.
    assert "b7d2e9c4a1f8" in {r.revision for r in script.walk_revisions()}

    db_file = tmp_path / "mig.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "e3b9d4f7a2c6", url=url)
    con = sqlite3.connect(db_file)
    con.execute(
        "INSERT INTO users (id, email, is_active, is_superuser, token_version, created_at, "
        "updated_at) VALUES ('u1', 'old@example.com', 1, 1, 0, '2026-11-01 00:00:00', "
        "'2026-11-01 00:00:00')"
    )
    con.commit()
    con.close()

    _run_alembic("upgrade", "head", url=url)
    con = sqlite3.connect(db_file)
    (verified,) = con.execute("SELECT email_verified_at FROM users WHERE id = 'u1'").fetchone()
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert verified is not None
    assert "email_verification_tokens" in tables

    _run_alembic("downgrade", "e3b9d4f7a2c6", url=url)
    con = sqlite3.connect(db_file)
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    con.close()
    assert "email_verified_at" not in cols


# ---------------------------------------------------------------- branding


def test_mail_is_branded_and_from_has_display_name(client, outbox, monkeypatch):
    monkeypatch.setenv("PYCARET_SMTP_FROM", "no-reply@mymlflow.com")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    _signup(client)
    msg = outbox[0]
    assert msg["From"] == "mymlflow <no-reply@mymlflow.com>"
    assert "mymlflow" in msg["Subject"]
    assert "PyCaret" not in msg["Subject"] + _plain(msg)
    html = msg.get_body(preferencelist=("html",)).get_content()
    assert ">mymlflow</p>" in html and "PyCaret" not in html


def test_from_with_display_name_is_kept(monkeypatch):
    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_FROM_NAME", "mymlflow")
    get_settings.cache_clear()
    try:
        assert mailer._from_header("Ops <contacto@mymlflow.com>") == "Ops <contacto@mymlflow.com>"
        assert mailer._from_header("contacto@mymlflow.com") == "mymlflow <contacto@mymlflow.com>"
        monkeypatch.setenv("PYCARET_SMTP_FROM_NAME", "")
        get_settings.cache_clear()
        assert mailer._from_header("contacto@mymlflow.com") == "contacto@mymlflow.com"
    finally:
        get_settings.cache_clear()
