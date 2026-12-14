"""Opening public sign-up: the whole public journey and what a stranger may reach.

The settings mirror production: public sign-up on, verification mail on,
billing on with ONVO in test mode, two trusted proxy hops, demo on.
Mail is a fake SMTP outbox as in ``test_email_verification``.
"""

from __future__ import annotations

import re
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.signup_policy import canonical_email

PW = "correct-horse-battery"
API = "/api/v1"
BASE = "https://studio.example.com"


@pytest.fixture
def outbox(monkeypatch) -> list[EmailMessage]:
    from pycaret_server import mailer

    sent: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", sent.append)
    monkeypatch.setattr(mailer, "send_async", mailer.send_email)
    return sent


@pytest.fixture
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    env = {
        "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
        "JWT_SECRET": "test-secret-only-please-0123456789abcdef",
        "ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "ALLOW_PUBLIC_SIGNUP": "true",
        "PUBLIC_BASE_URL": BASE,
        "SMTP_HOST": "smtp.test",
        "ONVO_SECRET_KEY": "onvo_test_secret_key_x",
        "ONVO_PUBLISHABLE_KEY": "onvo_test_publishable_key_x",
        "ONVO_PRICE_ID_PRO": "cmpricepro0001",
        "DEMO_ENABLED": "true",
        "TRUST_FORWARDED_FOR": "true",
        "FORWARDED_FOR_HOPS": "2",
        "RATE_LIMIT_LOGIN_IP": "100",
        "RATE_LIMIT_LOGIN_EMAIL": "100",
    }
    for k, v in env.items():
        monkeypatch.setenv(f"PYCARET_{k}", v)
    for k in ("REQUIRE_EMAIL_VERIFICATION", "ALLOW_PRIVATE_EGRESS", "EGRESS_ALLOWED_HOSTS"):
        monkeypatch.delenv(f"PYCARET_{k}", raising=False)

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        env["DATABASE_URL"], connect_args={"check_same_thread": False}, future=True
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


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _xff(ip: str) -> dict[str, str]:
    """What the API sees behind caddy and the web container's nginx."""
    return {"X-Forwarded-For": f"{ip}, 172.18.0.5"}


def _signup(c: TestClient, email: str, ip: str = "203.0.113.7", **extra):
    body = {"email": email, "password": PW, "display_name": "Ada", "accept_terms": True, **extra}
    return c.post(f"{API}/auth/signup", json=body, headers=_xff(ip))


def _login(c: TestClient, email: str, password: str = PW) -> dict[str, str]:
    r = c.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _plain(msg: EmailMessage) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def _token(msg: EmailMessage, page: str) -> str:
    m = re.search(rf"{re.escape(BASE)}/{page}\?token=([\w-]+)", _plain(msg))
    assert m, _plain(msg)
    return m.group(1)


def _verified(c: TestClient, outbox: list[EmailMessage], email: str, ip: str) -> dict[str, str]:
    assert _signup(c, email, ip).status_code == 202
    h = _login(c, email)
    token = _token([m for m in outbox if m["To"] == email][-1], "verify-email")
    r = c.post(f"{API}/auth/verify-email", json={"token": token}, headers=h)
    assert r.status_code == 200, r.text
    return h


# ------------------------------------------------------------- the journey


def test_password_journey_end_to_end(client: TestClient, outbox: list[EmailMessage]) -> None:
    c = client
    cfg = c.get(f"{API}/auth/config").json()
    assert cfg["allow_public_signup"] and cfg["email_verification_required"]
    assert _signup(c, "ada@example.com", accept_terms=False).status_code == 422
    assert outbox == []

    first = _signup(c, "ada@example.com")
    assert first.status_code == 202 and "access_token" not in first.text
    h = _login(c, "ada@example.com")
    me = c.get(f"{API}/auth/me", headers=h).json()
    assert me["email_verification_pending"] and me["is_superuser"] is False

    # Verification is enforced: nothing but me / verify / resend answers.
    for method, path in (
        ("GET", "/workspaces"),
        ("POST", "/workspaces"),
        ("POST", "/auth/api-keys"),
        ("GET", "/auth/me/export"),
        ("GET", "/admin/system"),
    ):
        r = c.request(method, API + path, json={}, headers=h)
        assert r.status_code == 403 and r.json()["code"] == "email_unverified", path

    # An expired link does not verify; a fresh one from "resend" does.
    from pycaret_server.db import EmailVerificationToken

    old = _token(outbox[-1], "verify-email")
    with _db() as db:
        for t in db.scalars(select(EmailVerificationToken)):
            t.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    r = c.post(f"{API}/auth/verify-email", json={"token": old}, headers=h)
    assert r.status_code == 400
    assert c.post(f"{API}/auth/resend-verification", headers=h).status_code == 202
    new = _token(outbox[-1], "verify-email")
    assert c.post(f"{API}/auth/verify-email", json={"token": new}, headers=h).status_code == 200
    assert c.post(f"{API}/auth/verify-email", json={"token": new}, headers=h).status_code == 400

    # First login: a personal workspace and a first project, on the free plan.
    ws = c.get(f"{API}/workspaces", headers=h).json()
    assert len(ws) == 1 and "Ada" in ws[0]["name"]
    billing = c.get(f"{API}/workspaces/{ws[0]['id']}/billing", headers=h).json()
    assert billing["plan"] == "evaluation" and billing["limits"]["max_owned_workspaces"] == 2
    assert billing["billing_enabled"] is False and billing["plans"] == []  # nothing to buy
    assert billing["evaluation"] is True and billing["license_url"]
    assert billing["limits"]["gpu"] is False
    r = c.post(f"{API}/workspaces/{ws[0]['id']}/projects", json={"name": "P"}, headers=h)
    assert r.status_code == 201, r.text

    # A repeat sign-up looks the same and only notifies the owner.
    again = _signup(c, "ADA@example.com", ip="203.0.113.8")
    assert (again.status_code, again.json()) == (first.status_code, first.json())
    assert "verify-email?token" not in _plain(outbox[-1])

    # Password reset signs every session out.
    r = c.post(f"{API}/auth/forgot-password", json={"email": "ada@example.com"})
    assert r.status_code == 202
    r = c.post(f"{API}/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r.status_code == 202
    token = _token(outbox[-1], "reset-password")
    body = {"token": token, "new_password": "another-long-passphrase"}
    assert c.post(f"{API}/auth/reset-password", json=body).status_code == 204
    assert c.get(f"{API}/auth/me", headers=h).status_code == 401
    h = _login(c, "ada@example.com", "another-long-passphrase")

    # Export and erasure; the address is free again afterwards.
    export = c.get(f"{API}/auth/me/export", headers=h)
    assert export.json()["profile"]["email"] == "ada@example.com"
    r = c.request("DELETE", f"{API}/auth/me", json={"confirm_email": "ada@example.com"}, headers=h)
    assert r.status_code == 204, r.text
    assert c.get(f"{API}/auth/me", headers=h).status_code == 401
    from pycaret_server.db import Workspace

    with _db() as db:
        assert db.scalars(select(Workspace)).all() == []
    assert _signup(c, "ada@example.com", ip="203.0.113.9").status_code == 429  # 3 mails an hour
    c.app.state.rate_limiter.reset()
    assert _signup(c, "ada@example.com", ip="203.0.113.9").status_code == 202
    assert _token(outbox[-1], "verify-email")


def test_google_account_can_set_a_password(client: TestClient, outbox: list) -> None:
    from pycaret_server.db import User

    with _db() as db:
        now = datetime.now(UTC)
        db.add(User(email="g@example.com", is_active=True, email_verified_at=now))
        db.add(User(email="unproven@example.com", is_active=True))
        db.commit()
    for email in ("g@example.com", "unproven@example.com"):
        r = client.post(f"{API}/auth/forgot-password", json={"email": email})
        assert r.status_code == 202
    assert [m["To"] for m in outbox] == ["g@example.com"]
    body = {"token": _token(outbox[0], "reset-password"), "new_password": PW}
    assert client.post(f"{API}/auth/reset-password", json=body).status_code == 204
    _login(client, "g@example.com")


def test_invited_person_and_demo_visitor_can_sign_up(client: TestClient, outbox: list) -> None:
    c = client
    owner = _verified(c, outbox, "owner@example.com", "198.51.100.1")
    ws = c.get(f"{API}/workspaces", headers=owner).json()[0]["id"]
    invite = {"email": "new@example.com", "role": "member"}
    r = c.post(f"{API}/workspaces/{ws}/members", json=invite, headers=owner)
    assert r.status_code == 404  # must sign up first
    new = _verified(c, outbox, "new@example.com", "198.51.100.2")
    r = c.post(f"{API}/workspaces/{ws}/members", json=invite, headers=owner)
    assert r.status_code == 201, r.text
    # Being invited does not use up the invitee's own workspaces.
    for name in ("Mine",):
        r = c.post(f"{API}/workspaces", json={"name": name}, headers=new)
        assert r.status_code == 201, r.text
    assert c.post(f"{API}/workspaces", json={"name": "X"}, headers=new).status_code == 402

    # A demo visitor signs up from the same network, and the demo account
    # itself can neither buy nor open workspaces.
    r = c.post(f"{API}/auth/demo", json={"accept_terms": True}, headers=_xff("198.51.100.3"))
    assert r.status_code == 201, r.text
    demo = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.post(f"{API}/workspaces", json={"name": "D"}, headers=demo).status_code == 403
    demo_ws = r.json()["demo"]["workspace_id"]
    r = c.post(
        f"{API}/workspaces/{demo_ws}/billing/onvo/checkout", json={"plan": "pro"}, headers=demo
    )
    assert r.status_code == 403
    _verified(c, outbox, "visitor@example.com", "198.51.100.3")


def test_member_lookup_is_rate_limited(client: TestClient, outbox: list, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    h = _verified(client, outbox, "owner@example.com", "198.51.100.1")
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    monkeypatch.setattr(get_settings(), "rate_limit_member_add_user", 2)
    codes = [
        client.post(
            f"{API}/workspaces/{ws}/members",
            json={"email": f"p{i}@example.com", "role": "member"},
            headers=h,
        ).status_code
        for i in range(3)
    ]
    assert codes == [404, 404, 429]


# ------------------------------------------------------- sign-up abuse


def test_canonical_mailbox() -> None:
    assert canonical_email("A.b+x@Gmail.com") == "ab@gmail.com"
    assert canonical_email("a.b@googlemail.com") == "ab@gmail.com"
    assert canonical_email("a.b+x@example.com") == "a.b@example.com"
    assert canonical_email("+x@example.com") == "+x@example.com"


def test_aliases_of_a_mailbox_are_the_same_account(client: TestClient, outbox: list) -> None:
    from pycaret_server.db import User

    first = _signup(client, "j.doe@gmail.com", "192.0.2.1")
    assert _signup(client, "x_y@example.com", "192.0.2.2").status_code == 202
    for i, alias in enumerate(("jdoe+a@gmail.com", "j.d.o.e@googlemail.com")):
        r = _signup(client, alias, f"192.0.2.{10 + i}")
        assert (r.status_code, r.json()) == (202, first.json()), alias
        assert outbox[-1]["To"] == "j.doe@gmail.com"  # the owner gets the notice
    assert _signup(client, "x_y+1@example.com", "192.0.2.20").status_code == 202
    # Not the same mailbox: other name, other domain, LIKE wildcards.
    assert _signup(client, "xzy@example.com", "192.0.2.21").status_code == 202
    assert _signup(client, "x_y@other.example", "192.0.2.22").status_code == 202
    with _db() as db:
        emails = set(db.scalars(select(User.email)))
    assert emails == {"j.doe@gmail.com", "x_y@example.com", "xzy@example.com", "x_y@other.example"}
    # One mailbox shares one verification-mail budget (3 per hour).
    r = _signup(client, "j.doe+late@gmail.com", "192.0.2.30")
    assert r.status_code == 429


def test_throwaway_domains_are_refused(client: TestClient, outbox: list, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setattr(
        get_settings(), "signup_blocked_email_domains", "bad-mail.com; spam-mail.net"
    )
    for i, email in enumerate(
        ("a@mailinator.com", "a@sub.yopmail.com", "a@bad-mail.com", "a@x.spam-mail.net")
    ):
        r = _signup(client, email, f"192.0.2.{i + 1}")
        assert (r.status_code, r.json()["code"]) == (422, "email_domain_not_allowed"), email
    assert outbox == []
    assert _signup(client, "a@notmailinator.com", "192.0.2.50").status_code == 202


def test_self_hosted_sign_up_is_not_filtered(client: TestClient, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "onvo_secret_key", None)
    assert _signup(client, "a@mailinator.com", "192.0.2.1").status_code == 202
    assert _signup(client, "a+x@mailinator.com", "192.0.2.2").status_code == 202
    from pycaret_server.db import User

    with _db() as db:
        assert len(db.scalars(select(User.id)).all()) == 2


def test_limits_per_address_behind_two_proxies(client: TestClient, outbox: list) -> None:
    codes = [_signup(client, f"u{i}@example.com", "203.0.113.50").status_code for i in range(6)]
    assert codes == [202] * 5 + [429]
    # A forged entry on the left does not buy a new bucket; another client has its own.
    r = client.post(
        f"{API}/auth/signup",
        json={"email": "z@example.com", "password": PW, "accept_terms": True},
        headers={"X-Forwarded-For": "8.8.8.8, 203.0.113.50, 172.18.0.5"},
    )
    assert r.status_code == 429
    assert _signup(client, "other@example.com", "203.0.113.51").status_code == 202


def test_global_ceiling_on_sign_up_mail(client: TestClient, outbox: list, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_signup_global", 2)
    codes = [_signup(client, f"u{i}@example.com", f"192.0.2.{i + 1}").status_code for i in range(3)]
    assert codes == [202, 202, 429] and len(outbox) == 2


# ------------------------------------------- what a free user may reach


def _owner(c: TestClient, outbox: list) -> tuple[dict[str, str], str]:
    h = _verified(c, outbox, "owner@example.com", "198.51.100.1")
    return h, c.get(f"{API}/workspaces", headers=h).json()[0]["id"]


_INTERNAL = (
    "http://127.0.0.1:8020/api/v1/setup/status",
    "http://localhost/x",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/",
    "http://[::1]/",
    "file:///etc/passwd",
)


def test_webhooks_and_alerts_cannot_reach_internal_hosts(
    client: TestClient, outbox: list, monkeypatch
) -> None:
    h, ws = _owner(client, outbox)
    for url in _INTERNAL:
        r = client.post(
            f"{API}/workspaces/{ws}/webhooks",
            json={"url": url, "event_types": ["run.succeeded"]},
            headers=h,
        )
        assert r.status_code in (400, 422), url
        for kind, key in (("webhook", "url"), ("slack", "webhook_url")):
            r = client.post(
                f"{API}/workspaces/{ws}/alert-rules",
                json={
                    "name": "a",
                    "metric": "m",
                    "comparator": "gt",
                    "threshold": 1,
                    "destination_kind": kind,
                    "destination_config": {key: url},
                },
                headers=h,
            )
            assert (r.status_code, r.json()["code"]) == (422, "destination_not_allowed"), url

    # A name that resolves to an internal address is refused when it is dialled.
    from pycaret_server import webhooks
    from pycaret_server.db import WebhookSubscription
    from pycaret_server.monitoring import delivery
    from pycaret_server.security import egress

    monkeypatch.setattr(egress, "resolve", lambda host, port=None: ["10.1.2.3"])
    row = WebhookSubscription(url="https://innocent.example/x", event_types=[], enabled=True)
    slept: list[float] = []
    monkeypatch.setattr(webhooks.time, "sleep", slept.append)
    webhooks._deliver(None, row, "test.ping", {"workspace_id": ws})
    assert row.last_error.startswith("EgressBlockedError") and slept == []
    ok, err = delivery.deliver_fired_rule(
        {"destination_kind": "webhook", "destination_config": {"url": "https://innocent.example"}}
    )
    assert ok is False and "EgressBlockedError" in err
    ok, err = delivery.deliver_fired_rule(
        {"destination_kind": "slack", "destination_config": {"webhook_url": "file:///etc/passwd"}}
    )
    assert ok is False


def test_alert_mail_goes_to_members_only(client: TestClient, outbox: list) -> None:
    from pycaret_server.monitoring.delivery import deliver_fired_rule

    h, ws = _owner(client, outbox)
    body = {
        "name": "a\nBcc: x@evil.example",
        "metric": "m",
        "comparator": "gt",
        "threshold": 1,
        "destination_kind": "email",
        "destination_config": {"to": ["stranger@example.com"]},
    }
    r = client.post(f"{API}/workspaces/{ws}/alert-rules", json=body, headers=h)
    assert (r.status_code, r.json()["code"]) == (422, "alert_recipients_must_be_members")
    body["destination_config"] = {"to": ["Owner@example.com"]}
    assert (
        client.post(f"{API}/workspaces/{ws}/alert-rules", json=body, headers=h).status_code == 201
    )
    n = len(outbox)
    fired = {
        "workspace_id": ws,
        "name": body["name"],
        "destination_kind": "email",
        "destination_config": {"to": ["stranger@example.com", "Owner@example.com"]},
    }
    assert deliver_fired_rule(fired) == (True, None)
    assert [m["To"] for m in outbox[n:]] == ["Owner@example.com"]
    assert "\n" not in outbox[-1]["Subject"]
    fired["destination_config"] = {"to": ["stranger@example.com"]}
    assert deliver_fired_rule(fired)[0] is False


def test_alert_rules_only_see_their_own_workspace(client: TestClient, outbox: list) -> None:
    from pycaret_server.api.monitoring import evaluate_rules_for_workspace
    from pycaret_server.db import AlertRule, MetricPoint

    h, ws = _owner(client, outbox)
    _verified(client, outbox, "victim@example.com", "198.51.100.9")
    with _db() as db:
        from pycaret_server.db import User, Workspace

        victim = db.scalar(select(User).where(User.email == "victim@example.com"))
        other = db.scalar(select(Workspace).where(Workspace.created_by == victim.id)).id
        db.add(MetricPoint(workspace_id=other, metric="m", ts_bucket=datetime.now(UTC), value=9.0))
        db.add(
            AlertRule(
                workspace_id=ws,
                name="spy",
                metric="m",
                comparator="gt",
                threshold=0.0,
                window_seconds=3600,
                destination_kind="email",
                destination_config={},
                created_by=victim.id,
            )
        )
        db.commit()
        assert evaluate_rules_for_workspace(db, ws) == []
    r = client.post(
        f"{API}/workspaces/{ws}/alert-rules",
        json={
            "name": "a",
            "metric": "m",
            "comparator": "gt",
            "threshold": 1,
            "destination_kind": "email",
            "deployment_id": "not-mine",
        },
        headers=h,
    )
    assert r.status_code == 404


_GIT_BAD = (
    ("file:///data", "main", None),
    ("/data/repo", "main", None),
    ("ext::sh -c touch% /tmp/x", "main", None),
    ("--upload-pack=touch /tmp/x", "main", None),
    ("ssh://git@example.com/x.git", "main", None),
    ("http://github.com/x/y.git", "main", None),
    ("https://u:p@github.com/x/y.git", "main", None),
    ("https://127.0.0.1/x.git", "main", None),
    ("https://169.254.169.254/x.git", "main", None),
    ("https://github.com/x/y.git", "--receive-pack=touch /tmp/x", None),
    ("https://github.com/x/y.git", "a:b", None),
    ("https://github.com/x/y.git", "a..b", None),
    ("https://github.com/x/y.git", "main", "../../data"),
    ("https://github.com/x/y.git", "main", "a/.git/hooks"),
    ("https://github.com/x/y.git", "main", "C:\\data"),
)


def test_git_targets_stay_on_public_https(client: TestClient, outbox: list, monkeypatch) -> None:
    from pycaret_server.git import service

    h, ws = _owner(client, outbox)
    url = f"{API}/workspaces/{ws}/git-repositories"
    for target, branch, prefix in _GIT_BAD:
        body = {"provider": "github", "url": target, "default_branch": branch}
        r = client.post(url, json={**body, "path_prefix": prefix}, headers=h)
        assert (r.status_code, r.json()["code"]) == (400, "git_target_not_allowed"), target
    good = {"provider": "github", "url": "https://github.com/x/y.git", "path_prefix": "ml/out"}
    r = client.post(url, json=good, headers=h)
    assert r.status_code == 201, r.text
    repo_id = r.json()["id"]
    r = client.patch(f"{url}/{repo_id}", json={"path_prefix": "../x"}, headers=h)
    assert r.status_code == 400

    # A row saved before the check is refused when it is used, before git runs.
    from pycaret_server.db import GitRepository

    ran: list = []
    monkeypatch.setattr(service.subprocess, "run", lambda *a, **k: ran.append(a))
    with _db() as db:
        repo = db.get(GitRepository, repo_id)
        repo.url = "file:///data"
        db.commit()
        out = service.publish_project(db, repo, "p")
    assert out["ok"] is False and ran == []


def test_git_runs_without_server_secrets_hooks_or_other_protocols(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from pycaret_server.git import service

    monkeypatch.setenv("PYCARET_JWT_SECRET", "s3cret")
    seen: dict = {}

    def run(args, **kw):
        seen.update(args=args, **kw)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(service.subprocess, "run", run)
    service._git(["push"], cwd=str(tmp_path), pin="github.com:443:140.82.121.3")
    assert "s3cret" not in str(seen["env"]) and seen["timeout"]
    assert seen["env"]["GIT_ALLOW_PROTOCOL"] == "https"
    for flag in ("core.symlinks=false", "core.hooksPath=/dev/null", "http.followRedirects=false"):
        assert flag in seen["args"]


def test_connectors_and_llm_stay_behind_the_egress_guard(client: TestClient, outbox: list) -> None:
    h, ws = _owner(client, outbox)
    for config in ({"url": "http://127.0.0.1/"}, {"url": "http://169.254.169.254/"}):
        r = client.post(
            f"{API}/workspaces/{ws}/connections",
            json={"name": "c" + config["url"], "kind": "http", "config": config},
            headers=h,
        )
        if r.status_code == 201:
            r = client.post(f"{API}/workspaces/{ws}/connections/{r.json()['id']}/test", headers=h)
            assert r.json()["ok"] is False
    for kind in ("csv_upload", "excel_upload", "parquet_upload"):
        r = client.post(
            f"{API}/workspaces/{ws}/connections",
            json={"name": kind, "kind": kind, "config": {"path": "/etc/passwd"}},
            headers=h,
        )
        assert r.status_code == 400
    r = client.put(
        f"{API}/workspaces/{ws}/llm/settings",
        json={
            "provider": "openai",
            "api_key": "k",
            "base_url": "http://10.0.0.1/v1",
            "default_model": "m",
        },
        headers=h,
    )
    assert r.status_code == 422


def test_admin_surface_is_closed_to_a_free_user(client: TestClient, outbox: list) -> None:
    h, _ws = _owner(client, outbox)
    for method, path in (
        ("GET", "/admin/queues"),
        ("GET", "/admin/workers"),
        ("GET", "/admin/system"),
        ("GET", "/admin/users"),
        ("GET", "/admin/backup"),
    ):
        r = client.request(method, API + path, headers=h)
        assert r.status_code in (403, 404, 405), (path, r.status_code)
    r = client.post(
        f"{API}/admin/restore",
        files={"file": ("b.tar.gz", b"x", "application/gzip")},
        data={"confirm": "true"},
        headers=h,
    )
    assert r.status_code == 403, r.text
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "x@example.com", "password": PW, "workspace_name": "W"},
    )
    assert r.status_code == 409
    assert client.get(f"{API}/setup/status").json()["user_count"] == 1


def test_notebook_backend_is_the_operators_and_local_when_sign_up_is_open() -> None:
    from pycaret_server.config import Settings

    ok = {
        "environment": "prod",
        "jwt_secret": "x" * 64,
        "secrets_key": "k",
        "allow_public_signup": True,
        "smtp_host": "smtp.test",
        "public_base_url": BASE,
    }
    assert Settings(**ok).notebook_backend == "local"
    with pytest.raises(ValueError, match="NOTEBOOK_BACKEND"):
        Settings(**ok, notebook_backend="docker")
    # Closed sign-up keeps the docker backend available to the operator.
    assert Settings(**{**ok, "allow_public_signup": False}, notebook_backend="docker")
