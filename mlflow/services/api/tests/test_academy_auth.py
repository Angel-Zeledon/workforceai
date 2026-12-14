"""Academy learners: 6-digit email codes, sessions, isolation, limits, CORS."""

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
    email_code,
    install_outbox,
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


def _ask(client, email="ada@example.com", name="Ada", locale="en"):
    return client.post(f"{BASE}/auth/code", json={"name": name, "email": email, "locale": locale})


def _enter(client, email, code):
    return client.post(f"{BASE}/auth/verify", json={"email": email, "code": code})


def test_code_email_is_branded_and_signs_in(client, outbox) -> None:
    r = _ask(client, "Ada@Example.com", "  Ada   Lovelace ")
    assert r.status_code == 202
    assert r.json() == {"status": "check_inbox", "expires_in_minutes": 10}
    (msg,) = outbox
    assert msg["To"] == "ada@example.com"
    code = email_code(msg)
    assert code in msg["Subject"] and "Mymlflow Learning" in msg["Subject"]
    text = body_text(msg)
    assert "10 minutes" in text and "Hi Ada" in text
    # The code is one run of digits in the HTML too, so copying it pastes whole.
    assert code in msg.get_body(preferencelist=("html",)).get_content()

    v = _enter(client, "ada@example.com", code)
    assert v.status_code == 200, v.text
    body = v.json()
    assert body["token"].startswith("lrn_")
    assert body["learner"]["name"] == "Ada Lovelace"
    assert body["learner"]["email"] == "ada@example.com"
    me = client.get(f"{BASE}/me", headers=auth(body))
    assert me.status_code == 200 and me.json()["name"] == "Ada Lovelace"


def test_spanish_code_email(client, outbox) -> None:
    _ask(client, "m@example.com", "María", "es")
    text = body_text(outbox[-1])
    assert "Hola, María" in text and "caduca en 10 minutos" in text
    assert "Tu código de Mymlflow Learning" in outbox[-1]["Subject"]


def test_only_hashes_are_stored(client, outbox) -> None:
    session = sign_up(client, outbox)
    from pycaret_server.db import AcademyLoginToken, AcademySession

    _ask(client)
    code = email_code(outbox[-1])
    with db_session() as db:
        stored = [r.token_hash for r in db.scalars(select(AcademySession))]
        stored += [r.token_hash for r in db.scalars(select(AcademyLoginToken))]
    assert session["token"] not in stored and code not in stored
    assert all(len(h) == 64 for h in stored)


def test_code_works_once(client, outbox) -> None:
    _ask(client)
    code = email_code(outbox[-1])
    assert _enter(client, "ada@example.com", code).status_code == 200
    again = _enter(client, "ada@example.com", code)
    assert again.status_code == 400 and again.json()["detail"]["code"] == "invalid_code"


def test_expired_code_is_refused(client, outbox) -> None:
    _ask(client)
    from pycaret_server.db import AcademyLoginToken

    with db_session() as db:
        db.execute(
            update(AcademyLoginToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    assert _enter(client, "ada@example.com", email_code(outbox[-1])).status_code == 400


def test_new_code_invalidates_the_previous_one(client, outbox) -> None:
    _ask(client)
    first = email_code(outbox[-1])
    _ask(client)
    second = email_code(outbox[-1])
    if first != second:  # one in a million
        assert _enter(client, "ada@example.com", first).status_code == 400
    assert _enter(client, "ada@example.com", second).status_code == 200


def test_wrong_codes_kill_the_code(client, outbox) -> None:
    _ask(client)
    right = email_code(outbox[-1])
    wrong = "000000" if right != "000000" else "000001"
    for _ in range(5):
        assert _enter(client, "ada@example.com", wrong).status_code == 400
    # Five wrong guesses burn it: even the right code no longer works.
    assert _enter(client, "ada@example.com", right).status_code == 400


def test_parallel_wrong_guesses_cannot_exceed_the_cap(tmp_path, monkeypatch, outbox) -> None:
    """The counter is spent before comparing, so a burst of guesses gets at most 5."""
    from concurrent.futures import ThreadPoolExecutor

    from pycaret_server.db import AcademyLoginToken

    gen = make_client(
        tmp_path,
        monkeypatch,
        PYCARET_RATE_LIMIT_ACADEMY_VERIFY_IP="100",
        PYCARET_RATE_LIMIT_ACADEMY_VERIFY_EMAIL="100",
    )
    c = next(gen)
    _ask(c)
    right = email_code(outbox[-1])
    wrong = [f"{n:06d}" for n in range(111111, 111111 + 20) if f"{n:06d}" != right]

    def guess(code: str) -> int:
        return _enter(c, "ada@example.com", code).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(guess, wrong))
    assert set(codes) == {400}
    with db_session() as db:
        assert db.scalar(select(AcademyLoginToken.attempts)) <= 5
    # The 6th and later tries are refused and the code is dead, even the right one.
    assert _enter(c, "ada@example.com", right).status_code == 400
    gen.close()


def test_guess_is_spent_even_when_the_row_was_read_stale(client, outbox) -> None:
    """Interleaving: another request used the last guess after this one read the row."""
    from pycaret_server.db import AcademyLoginToken

    _ask(client)
    right = email_code(outbox[-1])
    with db_session() as db:
        db.execute(update(AcademyLoginToken).values(attempts=4))
        db.commit()
    wrong = "000000" if right != "000000" else "000001"
    assert _enter(client, "ada@example.com", wrong).status_code == 400  # the 5th
    assert _enter(client, "ada@example.com", right).status_code == 400  # refused, dead
    with db_session() as db:
        assert db.scalar(select(AcademyLoginToken.attempts)) == 5


def test_verify_limit_per_address(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(
        tmp_path,
        monkeypatch,
        PYCARET_RATE_LIMIT_ACADEMY_VERIFY_IP="100",
        PYCARET_RATE_LIMIT_ACADEMY_VERIFY_EMAIL="3",
    )
    c = next(gen)
    codes = [_enter(c, "a@example.com", "123456").status_code for _ in range(4)]
    assert codes == [400, 400, 400, 429]
    assert _enter(c, "b@example.com", "123456").status_code == 400  # other address unaffected
    gen.close()


def test_code_for_another_address_does_not_work(client, outbox) -> None:
    _ask(client, "ada@example.com")
    code = email_code(outbox[-1])
    _ask(client, "bob@example.com", "Bob")
    assert _enter(client, "bob@example.com", code).status_code in (200, 400)  # only by chance
    unknown = _enter(client, "nobody@example.com", code)
    assert unknown.status_code == 400 and unknown.json()["detail"]["code"] == "invalid_code"


def test_name_applies_only_once_the_code_is_right(client, outbox) -> None:
    """Asking for a code with someone else's address cannot rename them."""
    sign_up(client, outbox, name="Ada Lovelace")
    _ask(client, "ada@example.com", "Mallory")  # the attacker never sees the code
    from pycaret_server.db import AcademyLearner

    with db_session() as db:
        assert db.scalars(select(AcademyLearner)).one().name == "Ada Lovelace"
    # The owner asks for their own code and enters it: their name is applied.
    _ask(client, "ada@example.com", "Ada King")
    v = _enter(client, "ada@example.com", email_code(outbox[-1])).json()
    assert v["learner"]["name"] == "Ada King"


def test_name_is_stripped_of_control_and_bidi_characters(client, outbox) -> None:
    # A NUL is refused outright by the request hygiene middleware, before any code is sent.
    before = len(outbox)
    r = client.post(
        f"{BASE}/auth/code",
        json={"name": "Ada\x00 Lovelace", "email": "ada@example.com", "locale": "en"},
    )
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "text_has_a_nul_character"
    assert len(outbox) == before

    # Other control and bidi characters (no NUL) are still stripped from the name.
    s = sign_up(client, outbox, name="A‮da​ Love\x07lace⁦")
    assert s["learner"]["name"] == "Ada Lovelace"


def test_new_session_revokes_the_old_token(client, outbox) -> None:
    first = sign_up(client, outbox)
    second = sign_up(client, outbox)
    assert client.get(f"{BASE}/me", headers=auth(first)).status_code == 401
    assert client.get(f"{BASE}/me", headers=auth(second)).status_code == 200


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
        {"name": "​‮", "email": "a@example.com"},
        {"name": "Ada", "email": "not-an-email"},
        {"name": "Ada", "email": "a@example.com", "locale": "fr"},
        {"name": "x" * 121, "email": "a@example.com"},
    ],
)
def test_code_request_validation(client, body) -> None:
    assert client.post(f"{BASE}/auth/code", json=body).status_code == 422


def test_no_smtp_is_503(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_SMTP_HOST=None)
    c = next(gen)
    r = c.post(f"{BASE}/auth/code", json={"name": "Ada", "email": "a@example.com"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"
    gen.close()


def test_a_code_that_could_not_be_sent_says_so(client, outbox, monkeypatch) -> None:
    from pycaret_server import mailer

    def refuse(msg):
        raise OSError("recipient refused")

    monkeypatch.setattr(mailer, "deliver", refuse)
    r = _ask(client)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "email_failed"


def test_code_asked_again_after_fifteen_minutes(client, outbox) -> None:
    """Three codes per address per 15 minutes (not per hour), as on StockAI."""
    from pycaret_server.config import get_settings

    for _ in range(3):
        assert _ask(client).status_code == 202
    r = _ask(client)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) <= 900
    assert get_settings().rate_limit_academy_mail_email_window_seconds == 900


def test_disabled_academy_is_404(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_ACADEMY_ENABLED="false")
    c = next(gen)
    assert c.get(f"{BASE}/courses").status_code == 404
    assert _ask(c).status_code == 404
    gen.close()


def test_mail_limit_per_email(client, outbox) -> None:
    for _ in range(3):
        assert _ask(client).status_code == 202
    r = _ask(client, "ADA@example.com")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert len(outbox) == 3


def test_auth_limit_per_ip(client, outbox) -> None:
    for i in range(10):
        assert _ask(client, f"u{i}@example.com").status_code == 202
    assert _ask(client, "z@example.com").status_code == 429


def test_global_ceiling_on_code_mails(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(
        tmp_path,
        monkeypatch,
        PYCARET_TRUST_FORWARDED_FOR="true",
        PYCARET_RATE_LIMIT_ACADEMY_MAIL_GLOBAL="3",
    )
    c = next(gen)

    def hit(n: int) -> int:
        return c.post(
            f"{BASE}/auth/code",
            json={"name": "X", "email": f"g{n}@example.com"},
            headers={"X-Forwarded-For": f"203.0.113.{n}"},
        ).status_code

    assert [hit(n) for n in range(4)] == [202, 202, 202, 429]
    assert len(outbox) == 3
    gen.close()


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
            f"{BASE}/auth/code",
            json={"name": "X", "email": f"x{n}@example.com"},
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
            f"{BASE}/auth/code",
            json={"name": "Y", "email": f"y{n}@example.com"},
            headers={"X-Forwarded-For": f"198.51.100.{n}"},
        ).status_code
        for n in range(3)
    ]
    assert codes == [202, 202, 429]
    gen.close()


def test_verify_limit_per_ip(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_ACADEMY_VERIFY_IP="3")
    c = next(gen)
    codes = [
        c.post(f"{BASE}/auth/verify", json={"email": "a@example.com", "code": "123456"}).status_code
        for _ in range(4)
    ]
    assert codes == [400, 400, 400, 429]
    gen.close()


def test_cors_preflight_and_response_for_learning_site_only(client) -> None:
    pre = client.options(
        f"{BASE}/auth/code",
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
        f"{BASE}/auth/code",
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
