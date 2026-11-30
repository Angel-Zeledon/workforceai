"""Public sales contact form: validation, abuse guards, storage, email, CORS."""

from __future__ import annotations

import logging
from collections.abc import Generator
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

URL = "/api/v1/public/contact"
ORIGIN = "https://mymlflow.com"


def _payload(**over) -> dict:
    body = {
        "name": "Ada Lovelace",
        "company": "Analytical Engines",
        "email": "ada@example.com",
        "role": "Head of data",
        "team_size": "21-100",
        "country": "UK",
        "message": "We would like a quote for 30 seats.",
        "consent": True,
        "website": "",
        "started_at": 1_000_000,
        "submitted_at": 1_010_000,
    }
    body.update(over)
    return body


@pytest.fixture
def outbox(monkeypatch) -> list[EmailMessage]:
    from pycaret_server import mailer

    sent: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", sent.append)
    return sent


def _client(tmp_path, monkeypatch, **env) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    monkeypatch.delenv("PYCARET_SALES_EMAIL", raising=False)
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
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from _client(tmp_path, monkeypatch)


def _leads():
    from pycaret_server.db import SalesLead
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return list(db.scalars(select(SalesLead)))


def test_success_stores_lead_and_sends_both_emails(client, outbox) -> None:
    r = client.post(URL, json=_payload())
    assert r.status_code == 201, r.text
    assert r.json() == {"status": "received"}
    (lead,) = _leads()
    assert lead.email == "ada@example.com" and lead.notified_at is not None
    assert len(outbox) == 2
    sales, ack = outbox
    assert sales["To"] == "contacto@mymlflow.com"
    assert sales["Reply-To"] == "ada@example.com"
    assert "30 seats" in sales.get_body(preferencelist=("plain",)).get_content()
    assert ack["To"] == "ada@example.com" and "Reply-To" not in ack
    assert "within one business day" in ack.get_body(preferencelist=("plain",)).get_content()


def test_sales_email_is_configurable(tmp_path, monkeypatch, outbox) -> None:
    gen = _client(tmp_path, monkeypatch, PYCARET_SALES_EMAIL="deals@corp.test")
    c = next(gen)
    assert c.post(URL, json=_payload()).status_code == 201
    assert outbox[0]["To"] == "deals@corp.test"
    gen.close()


def test_lead_is_kept_when_smtp_fails(client, monkeypatch) -> None:
    from pycaret_server import mailer

    def boom(msg):
        raise OSError("smtp down")

    monkeypatch.setattr(mailer, "deliver", boom)
    assert client.post(URL, json=_payload()).status_code == 201
    (lead,) = _leads()
    assert lead.notified_at is None


def test_no_smtp_still_stores(tmp_path, monkeypatch, outbox) -> None:
    gen = _client(tmp_path, monkeypatch)
    c = next(gen)
    monkeypatch.delenv("PYCARET_SMTP_HOST")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    assert c.post(URL, json=_payload()).status_code == 201
    assert len(_leads()) == 1 and outbox == []
    gen.close()


@pytest.mark.parametrize(
    "over",
    [
        {"name": ""},
        {"company": "   "},
        {"email": "not-an-email"},
        {"team_size": "huge"},
        {"message": ""},
        {"message": "x" * 2001},
        {"consent": False},
        {"consent": 1},
        {"consent": "true"},
    ],
)
def test_validation_rejects(client, over) -> None:
    assert client.post(URL, json=_payload(**over)).status_code == 422
    assert _leads() == []


def test_optional_fields_may_be_omitted(client) -> None:
    body = _payload()
    del body["role"], body["country"]
    assert client.post(URL, json=body).status_code == 201


def test_honeypot_looks_like_success_but_stores_nothing(client, outbox) -> None:
    r = client.post(URL, json=_payload(website="http://spam.example"))
    assert r.status_code == 201
    assert _leads() == [] and outbox == []


def test_too_fast_is_rejected(client, outbox) -> None:
    r = client.post(URL, json=_payload(started_at=5000, submitted_at=6000))
    assert r.status_code == 400
    assert _leads() == [] and outbox == []


def test_header_injection_is_neutralised(client, outbox) -> None:
    r = client.post(
        URL,
        json=_payload(name="Eve\r\nBcc: evil@example.com", company="Co\nX-Evil: 1"),
    )
    assert r.status_code == 201
    for m in outbox:
        assert m["Bcc"] is None and m["X-Evil"] is None
        assert "\n" not in m["Subject"]
    # a CR/LF in the email address is not a valid address at all
    assert client.post(URL, json=_payload(email="a@b.co\r\nBcc: x@y.z")).status_code == 422


def test_per_ip_hourly_limit(client) -> None:
    for _ in range(3):
        assert client.post(URL, json=_payload()).status_code == 201
    r = client.post(URL, json=_payload())
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_global_cap(tmp_path, monkeypatch, outbox) -> None:
    gen = _client(
        tmp_path,
        monkeypatch,
        PYCARET_RATE_LIMIT_CONTACT_GLOBAL_DAY="2",
        PYCARET_TRUST_FORWARDED_FOR="true",
    )
    c = next(gen)
    for i in range(2):
        r = c.post(URL, json=_payload(), headers={"X-Forwarded-For": f"203.0.113.{i + 1}"})
        assert r.status_code == 201
    r = c.post(URL, json=_payload(), headers={"X-Forwarded-For": "203.0.113.99"})
    assert r.status_code == 429
    gen.close()


def test_message_body_is_not_logged_or_audited(client, caplog) -> None:
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    caplog.set_level(logging.DEBUG)
    client.post(URL, json=_payload(message="TOP-SECRET-BODY"))
    assert "TOP-SECRET-BODY" not in caplog.text
    with sess_mod.session_factory() as db:
        rows = list(db.scalars(select(AuditLog)))
    assert all("TOP-SECRET-BODY" not in str(r.__dict__) for r in rows)


def test_cors_allows_landing_origin_only_on_this_path(client) -> None:
    pre = client.options(
        URL,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == ORIGIN
    for origin in ("https://www.mymlflow.com",):
        ok = client.post(URL, json=_payload(), headers={"Origin": origin})
        assert ok.headers["access-control-allow-origin"] == origin
    bad = client.options(
        URL, headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"}
    )
    assert bad.status_code == 400 and "access-control-allow-origin" not in bad.headers
    other = client.options(
        "/api/v1/setup/status",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in other.headers


def test_openapi_lists_public_tag(client) -> None:
    spec = client.get("/api/v1/openapi.json").json()
    assert spec["paths"][URL]["post"]["tags"] == ["Public"]
    assert any(t["name"] == "Public" for t in spec["tags"])


def test_migration_has_single_head() -> None:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server

    root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    # Later migrations (demo accounts, c8f4d2a6e9b1) chain on top of this one.
    assert "c9a4e1f7b305" in {r.revision for r in script.walk_revisions()}
