"""Academy learner accounts: magic links, sessions, isolation, limits, CORS."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from _academy import (
    BASE,
    ORIGIN,
    auth,
    body_text,
    db_session,
    install_outbox,
    link_token,
    make_client,
    sign_up,
)
from fastapi.testclient import TestClient
from sqlalchemy import select, update


@pytest.fixture
def outbox(monkeypatch):
    return install_outbox(monkeypatch)


@pytest.fixture
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from make_client(tmp_path, monkeypatch)


def test_signup_emails_a_branded_magic_link_that_signs_in(client, outbox) -> None:
    r = client.post(
        f"{BASE}/auth/signup",
        json={"name": "  Ada   Lovelace ", "email": "Ada@Example.com", "locale": "en"},
    )
    assert r.status_code == 202 and r.json() == {"status": "check_inbox"}
    (msg,) = outbox
    assert msg["To"] == "ada@example.com"
    assert "Mlflow Learning" in msg["Subject"]
    text = body_text(msg)
    assert "https://learning.mlflow.es/courses/signin/#token=" in text
    assert "30 minutes" in text and "Hi Ada" in text

    v = client.post(f"{BASE}/auth/verify", json={"token": link_token(msg)})
    assert v.status_code == 200, v.text
    body = v.json()
    assert body["token"].startswith("lrn_")
    assert body["learner"]["name"] == "Ada Lovelace"
    assert body["learner"]["email"] == "ada@example.com"
    me = client.get(f"{BASE}/me", headers=auth(body))
    assert me.status_code == 200 and me.json()["name"] == "Ada Lovelace"


def test_spanish_link_and_copy(client, outbox) -> None:
    client.post(
        f"{BASE}/auth/signup", json={"name": "María", "email": "m@example.com", "locale": "es"}
    )
    text = body_text(outbox[-1])
    assert "https://learning.mlflow.es/es/courses/signin/#token=" in text
    assert "Hola, María" in text and "caduca en 30 minutos" in text
    assert "Confirma tu correo" in outbox[-1]["Subject"]


def test_only_token_hashes_are_stored(client, outbox) -> None:
    session = sign_up(client, outbox)
    from pycaret_server.db import AcademyLoginToken, AcademySession

    with db_session() as db:
        stored = [r.token_hash for r in db.scalars(select(AcademySession))]
        stored += [r.token_hash for r in db.scalars(select(AcademyLoginToken))]
    assert session["token"] not in stored
    assert all(len(h) == 64 for h in stored)


def test_link_works_once(client, outbox) -> None:
    client.post(f"{BASE}/auth/signup", json={"name": "Ada", "email": "ada@example.com"})
    token = link_token(outbox[-1])
    assert client.post(f"{BASE}/auth/verify", json={"token": token}).status_code == 200
    again = client.post(f"{BASE}/auth/verify", json={"token": token})
    assert again.status_code == 400
    assert again.json()["detail"]["code"] == "invalid_link"


def test_expired_link_is_refused(client, outbox) -> None:
    client.post(f"{BASE}/auth/signup", json={"name": "Ada", "email": "ada@example.com"})
    from pycaret_server.db import AcademyLoginToken

    with db_session() as db:
        db.execute(
            update(AcademyLoginToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    r = client.post(f"{BASE}/auth/verify", json={"token": link_token(outbox[-1])})
    assert r.status_code == 400


def test_new_link_invalidates_the_previous_one(client, outbox) -> None:
    client.post(f"{BASE}/auth/signup", json={"name": "Ada", "email": "ada@example.com"})
    first = link_token(outbox[-1])
    client.post(f"{BASE}/auth/signin", json={"email": "ada@example.com"})
    second = link_token(outbox[-1])
    assert client.post(f"{BASE}/auth/verify", json={"token": first}).status_code == 400
    assert client.post(f"{BASE}/auth/verify", json={"token": second}).status_code == 200


def test_signin_unknown_address_answers_the_same_and_sends_nothing(client, outbox) -> None:
    r = client.post(f"{BASE}/auth/signin", json={"email": "nobody@example.com"})
    assert r.status_code == 202 and r.json() == {"status": "check_inbox"}
    assert outbox == []


def test_signup_on_verified_address_sends_signin_link_and_keeps_name(client, outbox) -> None:
    sign_up(client, outbox, name="Ada Lovelace")
    r = client.post(f"{BASE}/auth/signup", json={"name": "Mallory", "email": "ada@example.com"})
    assert r.status_code == 202
    assert "sign-in link" in outbox[-1]["Subject"].lower()
    v = client.post(f"{BASE}/auth/verify", json={"token": link_token(outbox[-1])}).json()
    assert v["learner"]["name"] == "Ada Lovelace"


def test_hijacker_name_is_not_applied_by_the_owners_link(client, outbox) -> None:
    """A sign-up with someone else's unverified address cannot fix their name."""
    client.post(f"{BASE}/auth/signup", json={"name": "Mallory", "email": "ada@example.com"})
    client.post(f"{BASE}/auth/signup", json={"name": "Ada Lovelace", "email": "ada@example.com"})
    v = client.post(f"{BASE}/auth/verify", json={"token": link_token(outbox[-1])}).json()
    assert v["learner"]["name"] == "Ada Lovelace"


def test_signout_revokes_the_session(client, outbox) -> None:
    session = sign_up(client, outbox)
    assert client.post(f"{BASE}/auth/signout", headers=auth(session)).status_code == 204
    assert client.get(f"{BASE}/me", headers=auth(session)).status_code == 401


def test_expired_session_is_refused(client, outbox) -> None:
    session = sign_up(client, outbox)
    from pycaret_server.db import AcademySession

    with db_session() as db:
        db.execute(
            update(AcademySession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    r = client.get(f"{BASE}/me", headers=auth(session))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer lrn_nope", "Basic abc", "Bearer x"])
def test_bad_bearer_is_401(client, header) -> None:
    assert client.get(f"{BASE}/me", headers={"Authorization": header}).status_code == 401


def test_learner_token_never_opens_the_app(client, outbox) -> None:
    session = sign_up(client, outbox)
    for path in ("/api/v1/auth/me", "/api/v1/workspaces"):
        assert client.get(path, headers=auth(session)).status_code == 401


def test_app_token_never_opens_the_academy(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_ALLOW_PUBLIC_SIGNUP="true")
    c = next(gen)
    r = c.post(
        "/api/v1/auth/signup",
        json={
            "email": "dev@example.com",
            "password": "correct-horse-battery",
            "display_name": "Dev",
            "accept_terms": True,
        },
    )
    assert r.status_code == 201, r.text
    app_token = r.json()["access_token"]
    assert c.get(f"{BASE}/me", headers={"Authorization": f"Bearer {app_token}"}).status_code == 401
    gen.close()


def test_learner_is_not_an_app_user(client, outbox) -> None:
    sign_up(client, outbox)
    from pycaret_server.db import User

    with db_session() as db:
        assert db.scalars(select(User).where(User.email == "ada@example.com")).first() is None


def test_patch_me_and_delete_me(client, outbox) -> None:
    session = sign_up(client, outbox)
    r = client.patch(f"{BASE}/me", json={"name": "Ada King", "locale": "es"}, headers=auth(session))
    assert r.status_code == 200 and r.json()["name"] == "Ada King" and r.json()["locale"] == "es"
    assert (
        client.patch(f"{BASE}/me", json={"name": "   "}, headers=auth(session)).status_code == 422
    )
    assert client.delete(f"{BASE}/me", headers=auth(session)).status_code == 204
    assert client.get(f"{BASE}/me", headers=auth(session)).status_code == 401
    from pycaret_server.db import AcademyLearner

    with db_session() as db:
        assert db.scalars(select(AcademyLearner)).first() is None


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "email": "a@example.com"},
        {"name": "   ", "email": "a@example.com"},
        {"name": "Ada", "email": "not-an-email"},
        {"name": "Ada", "email": "a@example.com", "locale": "fr"},
        {"name": "x" * 121, "email": "a@example.com"},
    ],
)
def test_signup_validation(client, body) -> None:
    assert client.post(f"{BASE}/auth/signup", json=body).status_code == 422


def test_no_smtp_is_503(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_SMTP_HOST=None)
    c = next(gen)
    r = c.post(f"{BASE}/auth/signup", json={"name": "Ada", "email": "a@example.com"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"
    gen.close()


def test_disabled_academy_is_404(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_ACADEMY_ENABLED="false")
    c = next(gen)
    assert c.get(f"{BASE}/courses").status_code == 404
    assert c.post(f"{BASE}/auth/signin", json={"email": "a@example.com"}).status_code == 404
    gen.close()


def test_mail_limit_per_email_is_shared_by_signup_and_signin(client, outbox) -> None:
    body = {"name": "Ada", "email": "ada@example.com"}
    assert client.post(f"{BASE}/auth/signup", json=body).status_code == 202
    assert client.post(f"{BASE}/auth/signin", json={"email": "ada@example.com"}).status_code == 202
    assert client.post(f"{BASE}/auth/signup", json=body).status_code == 202
    r = client.post(f"{BASE}/auth/signin", json={"email": "ADA@example.com"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert len(outbox) == 3


def test_auth_limit_per_ip(client, outbox) -> None:
    for i in range(10):
        r = client.post(f"{BASE}/auth/signin", json={"email": f"u{i}@example.com"})
        assert r.status_code == 202
    assert client.post(f"{BASE}/auth/signin", json={"email": "z@example.com"}).status_code == 429


def test_ip_limit_follows_trusted_forwarded_for(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(
        tmp_path,
        monkeypatch,
        PYCARET_TRUST_FORWARDED_FOR="true",
        PYCARET_RATE_LIMIT_ACADEMY_AUTH_IP="2",
    )
    c = next(gen)

    def hit(ip: str, n: int) -> int:
        return c.post(
            f"{BASE}/auth/signin",
            json={"email": f"x{n}@example.com"},
            headers={"X-Forwarded-For": ip},
        ).status_code

    assert [hit("203.0.113.1", n) for n in range(3)] == [202, 202, 429]
    assert hit("203.0.113.2", 9) == 202
    gen.close()


def test_untrusted_forwarded_for_cannot_dodge_the_limit(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_ACADEMY_AUTH_IP="2")
    c = next(gen)
    codes = [
        c.post(
            f"{BASE}/auth/signin",
            json={"email": f"y{n}@example.com"},
            headers={"X-Forwarded-For": f"198.51.100.{n}"},
        ).status_code
        for n in range(3)
    ]
    assert codes == [202, 202, 429]
    gen.close()


def test_verify_limit_per_ip(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_ACADEMY_VERIFY_IP="3")
    c = next(gen)
    codes = [c.post(f"{BASE}/auth/verify", json={"token": "x" * 40}).status_code for _ in range(4)]
    assert codes == [400, 400, 400, 429]
    gen.close()


def test_cors_preflight_and_response_for_learning_site_only(client) -> None:
    pre = client.options(
        f"{BASE}/auth/signup",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == ORIGIN
    assert "authorization" in pre.headers["access-control-allow-headers"]
    assert "access-control-allow-credentials" not in pre.headers

    r = client.get(f"{BASE}/courses", headers={"Origin": ORIGIN})
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert "Retry-After" in r.headers["access-control-expose-headers"]

    evil = client.options(
        f"{BASE}/auth/signup",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert evil.status_code == 400
    plain = client.get(f"{BASE}/courses", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in plain.headers


def test_cors_does_not_leak_to_app_routes(client) -> None:
    pre = client.options(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    assert pre.headers.get("access-control-allow-origin") != ORIGIN


def test_academy_requests_are_not_audited(client, outbox) -> None:
    sign_up(client, outbox)
    from pycaret_server.db import AuditLog

    with db_session() as db:
        paths = [a.path for a in db.scalars(select(AuditLog))]
    assert not any("/academy" in p for p in paths)
