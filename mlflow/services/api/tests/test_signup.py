"""Public sign-up + terms acceptance (Studio v2, Task 8)."""

from __future__ import annotations

import os
import sqlite3
import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"


def _make_client(tmp_path, monkeypatch, *, signup: bool) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true" if signup else "false")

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
    yield from _make_client(tmp_path, monkeypatch, signup=True)


@pytest.fixture
def closed_client(tmp_path, monkeypatch) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch, signup=False)


def _body(**over):
    body = {"email": "Ada@Example.com", "password": PW, "display_name": "Ada", "accept_terms": True}
    body.update(over)
    return body


def test_config_reflects_enabled(client) -> None:
    on = client.get("/api/v1/auth/config").json()
    expected = {
        "allow_public_signup": True,
        "terms_version": "2026-11-11",
        "email_enabled": False,
        "email_verification_required": False,
        "demo_enabled": False,
        "google_enabled": False,
    }
    # The public config also carries the notebook settings (added later, tested elsewhere):
    # this test pins the sign-up related keys only.
    assert {k: on[k] for k in expected} == expected


def test_config_reflects_disabled(closed_client) -> None:
    off = closed_client.get("/api/v1/auth/config").json()
    assert off["allow_public_signup"] is False


def test_signup_disabled_is_403(closed_client) -> None:
    assert closed_client.post("/api/v1/auth/signup", json=_body()).status_code == 403


def test_signup_success_logs_in_and_owns_workspace(client) -> None:
    r = client.post("/api/v1/auth/signup", json=_body())
    assert r.status_code == 201, r.text
    tokens = r.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["email"] == "ada@example.com"
    assert me["is_superuser"] is False
    assert me["terms_version"] == "2026-11-11"
    assert me["terms_accepted_at"] is not None
    ws = client.get("/api/v1/workspaces", headers=headers).json()
    items = ws if isinstance(ws, list) else ws.get("items", ws)
    assert [w["name"] for w in items] == ["Ada's workspace"]
    # Password works for a regular login and the refresh token rotates.
    login = client.post("/api/v1/auth/login", json={"email": "ada@example.com", "password": PW})
    assert login.status_code == 200
    ref = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert ref.status_code == 200


def test_signup_workspace_name_falls_back_to_local_part_and_dedupes(client) -> None:
    for email in ("bob@one.com", "bob@two.com"):
        r = client.post("/api/v1/auth/signup", json=_body(email=email, display_name=None))
        assert r.status_code == 201
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    names = [w["name"] for w in client.get("/api/v1/workspaces", headers=headers).json()]
    assert names == ["bob's workspace 2"]


def test_signup_rejects_bad_input(client) -> None:
    url = "/api/v1/auth/signup"
    assert client.post(url, json=_body(accept_terms=False)).status_code == 422
    assert client.post(url, json=_body(email="not-an-email")).status_code == 422
    assert client.post(url, json=_body(password="short")).status_code == 422
    assert client.post(url, json=_body(password="x" * 9)).status_code == 422


@pytest.mark.parametrize("value", ["yes", "true", 1, 0, False, None])
def test_signup_accept_terms_must_be_literal_true(client, value) -> None:
    r = client.post("/api/v1/auth/signup", json=_body(accept_terms=value))
    assert r.status_code == 422


def test_signup_password_over_72_bytes_is_422_not_500(client) -> None:
    pw = "é" * 60  # 60 chars, 120 UTF-8 bytes
    r = client.post("/api/v1/auth/signup", json=_body(password=pw))
    assert r.status_code == 422
    assert "72 bytes" in r.text
    ok = client.post("/api/v1/auth/signup", json=_body(password="é" * 36))  # exactly 72
    assert ok.status_code == 201


def test_signup_survives_workspace_name_race(client, monkeypatch) -> None:
    from pycaret_server.api import auth as auth_mod

    assert client.post("/api/v1/auth/signup", json=_body()).status_code == 201
    real = auth_mod._personal_workspace_name
    calls = {"n": 0}

    def racy(db, display_name, email):
        calls["n"] += 1
        # First pick returns a name that is already taken (lost race); retries are real.
        return "Ada's workspace" if calls["n"] == 1 else real(db, display_name, email)

    monkeypatch.setattr(auth_mod, "_personal_workspace_name", racy)
    r = client.post("/api/v1/auth/signup", json=_body(email="ada2@example.com"))
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    names = [w["name"] for w in client.get("/api/v1/workspaces", headers=headers).json()]
    assert (
        len(names) == 1
        and names[0].startswith("Ada's workspace ")
        and names[0] != "Ada's workspace"
    )


def test_signup_duplicate_email_is_case_insensitive_409(client) -> None:
    assert client.post("/api/v1/auth/signup", json=_body()).status_code == 201
    a = client.post("/api/v1/auth/signup", json=_body(email="ada@example.com"))
    b = client.post("/api/v1/auth/signup", json=_body(email="ADA@EXAMPLE.COM"))
    assert a.status_code == b.status_code == 409
    assert a.json() == b.json()


def test_migration_upgrade_and_downgrade_sqlite(tmp_path: Path) -> None:
    import pycaret_server

    root = str(Path(pycaret_server.__file__).resolve().parents[1])
    db = tmp_path / "m.db"
    env = {**os.environ, "ALEMBIC_URL": f"sqlite:///{db}"}

    def run(*args: str) -> str:
        r = subprocess.run(
            ["uv", "run", "alembic", *args], cwd=root, env=env, capture_output=True, text=True
        )
        assert r.returncode == 0, r.stderr
        return r.stdout

    def cols() -> set[str]:
        conn = sqlite3.connect(db)
        try:
            return {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        finally:
            conn.close()

    run("upgrade", "head")
    assert {"terms_accepted_at", "terms_version"} <= cols()
    # Step down to t8's parent revision (not "-1": later migrations sit above it).
    run("downgrade", "a8b9c0d1e2f3")
    assert not ({"terms_accepted_at", "terms_version"} & cols())
    run("upgrade", "head")
    assert {"terms_accepted_at", "terms_version"} <= cols()
    assert run("heads").count("(head)") == 1
