"""Shared helpers for the academy tests (learning.mymlflow.com API)."""

from __future__ import annotations

import re
from collections.abc import Generator
from email.message import EmailMessage

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BASE = "/api/v1/academy"
ORIGIN = "https://learning.mymlflow.com"
_CODE = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "academy.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", "false")
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)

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


def install_outbox(monkeypatch) -> list[EmailMessage]:
    from pycaret_server import mailer

    sent: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", sent.append)
    return sent


def body_text(msg: EmailMessage) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def email_code(msg: EmailMessage) -> str:
    m = _CODE.search(body_text(msg))
    assert m, "no 6-digit code in the email"
    return m.group(1)


def sign_up(
    client: TestClient,
    outbox: list[EmailMessage],
    *,
    name: str = "Ada Lovelace",
    email: str = "ada@example.com",
    locale: str = "en",
) -> dict:
    """Ask for a code, enter it, return the verify payload."""
    before = len(outbox)
    r = client.post(f"{BASE}/auth/code", json={"name": name, "email": email, "locale": locale})
    assert r.status_code == 202, r.text
    assert len(outbox) == before + 1
    v = client.post(f"{BASE}/auth/verify", json={"email": email, "code": email_code(outbox[-1])})
    assert v.status_code == 200, v.text
    return v.json()


def auth(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['token']}"}


def db_session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()
