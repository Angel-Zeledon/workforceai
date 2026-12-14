"""Password reset + notification preferences with a fake SMTP (Studio v2, Task 25)."""

from __future__ import annotations

import re
import threading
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
    # Reset is tested on its own; verification has test_email_verification.
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "false")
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


def test_no_base_url_disables_email(tmp_path, monkeypatch, outbox):
    gen = _make_client(tmp_path, monkeypatch, smtp=True)
    client = next(gen)
    try:
        monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL")
        from pycaret_server.config import get_settings

        get_settings.cache_clear()
        assert client.get(f"{API}/config").json()["email_enabled"] is False
        assert _forgot(client, "ada@example.com").status_code == 503
    finally:
        gen.close()


def test_prod_refuses_smtp_without_base_url(monkeypatch):
    from pydantic import ValidationError

    from pycaret_server.config import Settings

    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL", raising=False)
    kwargs = {
        "environment": "prod",
        "jwt_secret": "x" * 40,
        "secrets_key": "k",
        "smtp_host": "smtp.test",
        "_env_file": None,
    }
    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL"):
        Settings(**kwargs)
    ok = Settings(**kwargs, public_base_url="https://studio.example.com/")
    assert ok.public_base_url == "https://studio.example.com"
    # dev boots (the app only warns)
    Settings(**{**kwargs, "environment": "dev"})


@pytest.mark.parametrize(
    "bad", ["studio.example.com", "ftp://x.com", "https://x.com/?a=1", "https://x.com/#f"]
)
def test_base_url_must_be_absolute_http(bad):
    from pydantic import ValidationError

    from pycaret_server.config import Settings

    with pytest.raises(ValidationError):
        Settings(public_base_url=bad, _env_file=None)


def test_starttls_verifies_certificate(monkeypatch):
    import smtplib
    import ssl

    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("PYCARET_SMTP_USERNAME", "u")
    monkeypatch.setenv("PYCARET_SMTP_PASSWORD", "p")
    get_settings.cache_clear()
    calls: dict = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None, context=None):
            calls["init_context"] = context

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            calls["starttls_context"] = context

        def login(self, u, p):
            calls["login"] = True

        def send_message(self, msg):
            calls["sent"] = True

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    assert mailer.send_email("a@example.com", "s", "t", "<p>t</p>") is True
    ctx = calls["starttls_context"]
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True

    calls.clear()
    monkeypatch.setenv("PYCARET_SMTP_SSL", "true")
    get_settings.cache_clear()
    assert mailer.send_email("a@example.com", "s", "t", "<p>t</p>") is True
    assert calls["init_context"].verify_mode == ssl.CERT_REQUIRED
    assert "starttls_context" not in calls
    get_settings.cache_clear()


def test_login_refused_over_plaintext_remote(monkeypatch):
    import smtplib

    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("PYCARET_SMTP_USE_TLS", "false")
    monkeypatch.setenv("PYCARET_SMTP_USERNAME", "u")
    monkeypatch.setenv("PYCARET_SMTP_PASSWORD", "p")
    get_settings.cache_clear()
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: pytest.fail("must not connect"))
    assert mailer.send_email("a@example.com", "s", "t", "<p>t</p>") is False
    get_settings.cache_clear()


def test_subject_newlines_are_normalised(monkeypatch, outbox):
    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    get_settings.cache_clear()
    assert mailer.send_email("a@example.com", "Run failed: a\nb", "t", "<p>t</p>") is True
    assert outbox[0]["Subject"] == "Run failed: a b"
    get_settings.cache_clear()


def test_disabled_when_host_unset(no_smtp_client, outbox):
    r = _forgot(no_smtp_client, "ada@example.com")
    assert r.status_code == 503
    assert outbox == []


def test_forgot_does_no_per_account_work_on_request_path(client, monkeypatch):
    """Known and unknown emails schedule the same background callable and write nothing inline."""
    from pycaret_server.api import auth as auth_mod
    from pycaret_server.db import PasswordResetToken, get_session

    _signup(client)
    seen: list[str] = []
    monkeypatch.setattr(auth_mod, "_issue_reset", seen.append)
    assert _forgot(client, "ada@example.com").status_code == 202
    assert _forgot(client, "nobody@example.com").status_code == 202
    assert seen == ["ada@example.com", "nobody@example.com"]
    with get_session() as db:
        assert db.scalars(select(PasswordResetToken)).all() == []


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


def test_concurrent_resets_only_one_wins(client, outbox):
    _signup(client)
    _forgot(client, "ada@example.com")
    token = _token_from(outbox[0])
    codes: list[int] = []
    barrier = threading.Barrier(2)

    def go(pw: str) -> None:
        barrier.wait()
        r = client.post(f"{API}/reset-password", json={"token": token, "new_password": pw})
        codes.append(r.status_code)

    threads = [
        threading.Thread(target=go, args=(pw,))
        for pw in ("first-long-passphrase", "second-long-passphrase")
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [204, 400]


def test_forgot_and_reset_are_rate_limited(client, outbox):
    # per email: 3 per window, then 429 with Retry-After and a generic body
    for _ in range(3):
        assert _forgot(client, "ada@example.com").status_code == 202
    blocked = _forgot(client, "ada@example.com")
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers
    # per IP: 5 forgot requests in total (the blocked one above counted)
    assert _forgot(client, "b@example.com").status_code == 202
    assert _forgot(client, "c@example.com").status_code == 429
    # reset-confirm has its own per-IP budget (5)
    codes = [
        client.post(
            f"{API}/reset-password", json={"token": "x" * 32, "new_password": NEW_PW}
        ).status_code
        for _ in range(6)
    ]
    assert codes == [400] * 5 + [429]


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
        "cost_alert": True,  # added with the cost budgets; on by default like run_failed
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


def test_fire_run_event_hooks_only_terminal_success_and_failure(client, monkeypatch):
    from pycaret_server import notifications
    from pycaret_server.runs.orchestrator import _fire_run_event

    _signup(client)
    run_id = _make_run("succeeded")
    seen: list[str] = []
    monkeypatch.setattr(notifications, "notify_run_finished", seen.append)
    for event in ("run.succeeded", "run.failed", "run.cancelled", "trial.running"):
        _fire_run_event(run_id, event)
    assert seen == [run_id, run_id]


def test_html_part_escapes_experiment_name(client, outbox):
    from pycaret_server.db import Experiment, get_session
    from pycaret_server.notifications import notify_run_finished

    _signup(client)
    run_id = _make_run("failed")
    with get_session() as db:
        exp = db.scalars(select(Experiment)).first()
        exp.name = "<script>alert(1)</script> & co"
        db.commit()
    notify_run_finished(run_id)
    page = outbox[0].get_body(("html",)).get_content()
    assert "<script>" not in page
    assert "&lt;script&gt;" in page and "&amp; co" in page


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
    from pycaret_server.notifications import email_notifier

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
        payload = {
            "deployment_id": "d1",
            "breached_features": [{"feature": "age", "psi": 0.31, "threshold": 0.2}],
        }
        assert email_notifier(db, "drift_alert", payload) == "skipped"  # default: off
        assert outbox == []
        client.put(
            f"{API}/me/notifications",
            headers=h,
            json={"run_finished": False, "run_failed": True, "drift_alert": True},
        )
        assert email_notifier(db, "drift_alert", payload) == "sent"
        # No per-user switch covers retrain decisions: never emailed.
        assert email_notifier(db, "retrain_decision", {"deployment_id": "d1"}) == "skipped"
    assert len(outbox) == 1
    assert outbox[0]["Subject"] == "Drift alert: churn-api"
    assert "age: PSI 0.31 (threshold 0.2)" in outbox[0].get_body(("plain",)).get_content()


def test_send_async_works_after_shutdown_in_the_same_process(monkeypatch):
    """A second app lifespan in one process still sends mail (T25 parked item).

    ``shutdown()`` used to stop the module-level pool for good, so every later
    ``send_async`` logged "could not queue" and dropped the message.
    """
    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    get_settings.cache_clear()
    delivered: list[str] = []
    done = threading.Event()

    def fake_deliver(msg: EmailMessage) -> None:
        delivered.append(msg["To"])
        done.set()

    monkeypatch.setattr(mailer, "deliver", fake_deliver)
    try:
        mailer.send_async("first@example.com", "s", "t", "<p>t</p>")
        assert done.wait(5)
        mailer.shutdown()  # first lifespan ends
        mailer.shutdown()  # idempotent

        done.clear()
        mailer.send_async("second@example.com", "s", "t", "<p>t</p>")
        assert done.wait(5), "mail sent after shutdown() was dropped"
        assert delivered == ["first@example.com", "second@example.com"]
    finally:
        mailer.shutdown()
        get_settings.cache_clear()


def test_send_async_replaces_a_pool_shut_down_under_it(monkeypatch, caplog):
    """A pool shut down between lookup and submit is replaced, not silently lost."""
    from concurrent.futures import ThreadPoolExecutor

    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    get_settings.cache_clear()
    done = threading.Event()
    monkeypatch.setattr(mailer, "deliver", lambda msg: done.set())
    dead = ThreadPoolExecutor(max_workers=1)
    dead.shutdown()
    real_get = mailer._get_executor
    calls = iter([dead])
    monkeypatch.setattr(mailer, "_get_executor", lambda: next(calls, None) or real_get())
    try:
        mailer.send_async("a@example.com", "s", "t", "<p>t</p>")
        assert done.wait(5)
    finally:
        mailer.shutdown()
        get_settings.cache_clear()

    # When no pool can take the job, the drop is logged as an error.
    monkeypatch.setattr(mailer, "_get_executor", lambda: dead)
    with caplog.at_level("ERROR", logger="pycaret_server.mailer"):
        mailer.send_async("a@example.com", "Subject here", "t", "<p>t</p>")
    assert any("could not queue email" in r.getMessage() for r in caplog.records)
