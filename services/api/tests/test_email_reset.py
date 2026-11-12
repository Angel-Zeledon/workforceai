"""Password reset + notification preferences with a fake SMTP (Studio v2, Task 25)."""

from __future__ import annotations

import re
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"
NEW_PW = "another-long-passphrase"
API = "/api/v1/auth"


def _make_client(tmp_path, monkeypatch, *, smtp: bool) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "https://studio.example.com")
    monkeypatch.delenv("PYCARET_SMTP_HOST", raising=False)
    if smtp:
        monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")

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
    """Fake SMTP: capture messages and make the async sender synchronous."""
    from pycaret_server import mailer

    sent: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", sent.append)
    monkeypatch.setattr(mailer, "send_async", mailer.send_email)
    return sent


@pytest.fixture
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch, smtp=True)


@pytest.fixture
def no_smtp_client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch, smtp=False)


def _signup(client: TestClient, email: str = "ada@example.com") -> dict:
    r = client.post(
        f"{API}/signup",
        json={"email": email, "password": PW, "display_name": "Ada", "accept_terms": True},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _token_from(msg: EmailMessage) -> str:
    body = msg.get_body(preferencelist=("plain",)).get_content()
    m = re.search(r"https://studio\.example\.com/reset-password\?token=([\w-]+)", body)
    assert m, body
    return m.group(1)


def _forgot(client: TestClient, email: str):
    return client.post(f"{API}/forgot-password", json={"email": email})


def test_config_reports_email_enabled(client):
    assert client.get(f"{API}/config").json()["email_enabled"] is True


def test_config_reports_email_disabled(no_smtp_client):
    assert no_smtp_client.get(f"{API}/config").json()["email_enabled"] is False


def test_disabled_when_host_unset(no_smtp_client, outbox):
    r = _forgot(no_smtp_client, "ada@example.com")
    assert r.status_code == 503
    assert outbox == []


def test_unknown_email_gets_identical_response_and_no_mail(client, outbox):
    _signup(client)
    known = _forgot(client, "ada@example.com")
    unknown = _forgot(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert len(outbox) == 1  # only the real account got a message


def test_reset_flow_multipart_and_login(client, outbox):
    tokens = _signup(client)
    assert _forgot(client, "Ada@Example.com").status_code == 202
    msg = outbox[0]
    assert msg["To"] == "ada@example.com"
    assert msg.is_multipart()
    assert msg.get_body(preferencelist=("html",)) is not None
    token = _token_from(msg)

    r = client.post(f"{API}/reset-password", json={"token": token, "new_password": NEW_PW})
    assert r.status_code == 204, r.text
    ok = client.post(f"{API}/login", json={"email": "ada@example.com", "password": NEW_PW})
    assert ok.status_code == 200
    old = client.post(f"{API}/login", json={"email": "ada@example.com", "password": PW})
    assert old.status_code == 401
    # sessions from before the reset are revoked
    rt = client.post(f"{API}/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rt.status_code == 401


def test_token_single_use(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    token = _token_from(outbox[0])
    body = {"token": token, "new_password": NEW_PW}
    assert client.post(f"{API}/reset-password", json=body).status_code == 204
    again = client.post(f"{API}/reset-password", json={**body, "new_password": "yet-another-pass1"})
    assert again.status_code == 400


def test_token_stored_hashed(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    token = _token_from(outbox[0])
    from pycaret_server.db import PasswordResetToken, get_session

    with get_session() as db:
        rows = db.scalars(select(PasswordResetToken)).all()
    assert len(rows) == 1
    assert rows[0].token_hash != token
    assert len(rows[0].token_hash) == 64


def test_expired_token_rejected(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    token = _token_from(outbox[0])
    from pycaret_server.db import PasswordResetToken, get_session

    with get_session() as db:
        row = db.scalars(select(PasswordResetToken)).one()
        assert row.expires_at.replace(tzinfo=UTC) - datetime.now(UTC) <= timedelta(minutes=30)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    r = client.post(f"{API}/reset-password", json={"token": token, "new_password": NEW_PW})
    assert r.status_code == 400


def test_newer_token_invalidates_older(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    _forgot(client, "ada@example.com")
    first, second = (_token_from(m) for m in outbox)
    body = {"new_password": NEW_PW}
    assert client.post(f"{API}/reset-password", json={"token": first, **body}).status_code == 400
    assert client.post(f"{API}/reset-password", json={"token": second, **body}).status_code == 204


def test_password_rules_enforced(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    token = _token_from(outbox[0])
    short = client.post(f"{API}/reset-password", json={"token": token, "new_password": "short"})
    assert short.status_code == 422
    long = client.post(f"{API}/reset-password", json={"token": token, "new_password": "é" * 40})
    assert long.status_code == 422  # 80 bytes > bcrypt's 72
    # the rejected attempts did not consume the token
    ok = client.post(f"{API}/reset-password", json={"token": token, "new_password": NEW_PW})
    assert ok.status_code == 204


def test_send_failure_does_not_break_response(client, monkeypatch):
    from pycaret_server import mailer

    def boom(msg):
        raise OSError("smtp down")

    monkeypatch.setattr(mailer, "deliver", boom)
    _signup(client)
    assert _forgot(client, "ada@example.com").status_code == 202


# --------------------------------------------------------------- preferences


def _auth(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_preference_defaults_and_update(client):
    h = _auth(_signup(client))
    got = client.get(f"{API}/me/notifications", headers=h).json()
    assert got == {
        "run_finished": False,
        "run_failed": True,
        "drift_alert": False,
        "email_enabled": True,
    }
    put = client.put(
        f"{API}/me/notifications",
        headers=h,
        json={"run_finished": True, "run_failed": False, "drift_alert": True},
    )
    assert put.status_code == 200
    assert client.get(f"{API}/me/notifications", headers=h).json()["run_finished"] is True


def _make_run(status: str) -> str:
    from pycaret_server.db import Experiment, Project, Run, User, Workspace, get_session

    with get_session() as db:
        user = db.scalars(select(User)).first()
        ws = Workspace(name=f"w-{status}", created_by=user.id)
        db.add(ws)
        db.flush()
        proj = Project(workspace_id=ws.id, name="p", created_by=user.id)
        db.add(proj)
        db.flush()
        exp = Experiment(
            project_id=proj.id,
            name="churn",
            task="classification",
            target="y",
            created_by=user.id,
        )
        db.add(exp)
        db.flush()
        run = Run(experiment_id=exp.id, status=status, created_by=user.id, error="boom")
        db.add(run)
        db.commit()
        return run.id


def test_run_notifications_respect_preferences(client, outbox):
    from pycaret_server.notifications import notify_run_finished

    h = _auth(_signup(client))
    failed = _make_run("failed")
    ok = _make_run("succeeded")

    notify_run_finished(failed)  # default: run_failed on
    notify_run_finished(ok)  # default: run_finished off
    assert [m["Subject"] for m in outbox] == ["Run failed: churn"]
    assert "https://studio.example.com/runs/" in outbox[0].get_body(("plain",)).get_content()

    client.put(
        f"{API}/me/notifications",
        headers=h,
        json={"run_finished": True, "run_failed": False, "drift_alert": False},
    )
    outbox.clear()
    notify_run_finished(failed)
    notify_run_finished(ok)
    assert [m["Subject"] for m in outbox] == ["Run finished: churn"]


def test_run_notification_never_raises_and_off_without_smtp(no_smtp_client, outbox):
    from pycaret_server.notifications import notify_run_finished

    _signup(no_smtp_client)
    notify_run_finished(_make_run("failed"))
    notify_run_finished("does-not-exist")
    assert outbox == []


def test_drift_alert_respects_preferences(client, outbox):
    from pycaret_server.db import Deployment, Run, get_session
    from pycaret_server.notifications import notify_drift_alert

    h = _auth(_signup(client))
    run_id = _make_run("succeeded")

    with get_session() as db:
        creator = db.get(Run, run_id).created_by

        class _Dep:
            id = "d1"
            workspace_id = "w1"
            endpoint_slug = "churn-api"
            created_by = creator

        real_get = db.get
        db.get = lambda model, key: _Dep() if model is Deployment else real_get(model, key)
        notify_drift_alert(db, "d1", 0.31, "moderate")  # default: off
        assert outbox == []
        client.put(
            f"{API}/me/notifications",
            headers=h,
            json={"run_finished": False, "run_failed": True, "drift_alert": True},
        )
        notify_drift_alert(db, "d1", 0.31, "moderate")
    assert len(outbox) == 1
    assert "churn-api" in outbox[0]["Subject"]
