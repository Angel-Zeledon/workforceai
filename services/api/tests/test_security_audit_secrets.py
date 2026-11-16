"""Security package sau: audit-log secrets, shipped JWT secret, probe + log leaks.

Findings AU-1, AU-2, AU-9 and AU-10 of the Studio v2 security audit.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"
API = "/api/v1"
REPO = Path(__file__).resolve().parents[3]

SECRET_VALUE = "s3cr3t-db-password-AU1"
WEBHOOK_SECRET = "whsec-signing-secret-AU1"
SLACK_URL = "https://hooks.slack.com/services/T000/B000/XXXXslackpathsecret"
HEADER_TOKEN = "Bearer header-token-AU1"
LLM_KEY = "sk-llm-key-AU1"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")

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


def _signup(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        f"{API}/auth/signup",
        json={"email": "ada@example.com", "password": PW, "accept_terms": True},
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=headers).json()[0]["id"]
    return headers, ws


def _audit_dump() -> str:
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        rows = db.query(AuditLog).all()
        return json.dumps([[r.path, r.payload] for r in rows])


# ─────────────────────────────────────────────── AU-1: audit log secrets


def test_audit_log_never_stores_workspace_secret_values(client) -> None:
    h, ws = _signup(client)
    r = client.post(
        f"{API}/workspaces/{ws}/secrets",
        json={"name": "db", "kind": "password", "value": SECRET_VALUE},
        headers=h,
    )
    assert r.status_code == 201, r.text
    dump = _audit_dump()
    assert f"/workspaces/{ws}/secrets" in dump, "the call itself is still audited"
    assert SECRET_VALUE not in dump


def test_audit_log_never_stores_webhook_secret_or_url(client) -> None:
    h, ws = _signup(client)
    r = client.post(
        f"{API}/workspaces/{ws}/webhooks",
        json={"url": SLACK_URL, "event_types": ["run.failed"], "secret": WEBHOOK_SECRET},
        headers=h,
    )
    assert r.status_code == 201, r.text
    hook = r.json()["id"]
    r = client.patch(f"{API}/webhooks/{hook}", json={"secret": WEBHOOK_SECRET + "2"}, headers=h)
    assert r.status_code == 200, r.text
    dump = _audit_dump()
    assert WEBHOOK_SECRET not in dump
    assert "slackpathsecret" not in dump


def test_audit_log_never_stores_connection_headers(client) -> None:
    h, ws = _signup(client)
    r = client.post(
        f"{API}/workspaces/{ws}/connections",
        json={
            "name": "api",
            "kind": "http",
            "config": {
                "url": "https://example.com/data",
                "headers": {"Authorization": HEADER_TOKEN},
            },
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert "header-token-AU1" not in _audit_dump()


def test_audit_log_never_stores_llm_api_key(client) -> None:
    h, ws = _signup(client)
    client.put(
        f"{API}/workspaces/{ws}/llm/settings",
        json={"provider": "openai", "api_key": LLM_KEY, "model_name": "gpt-x"},
        headers=h,
    )
    assert LLM_KEY not in _audit_dump()


@pytest.mark.parametrize(
    "field",
    [
        "value",
        "secret",
        "secret_value",
        "private_key",
        "credentials",
        "credentials_json",
        "authorization",
        "Authorization",
        "headers",
        "client_secret",
        "x-api-key",
        "aws_secret_access_key",
        "service_account_json",
    ],
)
def test_scrub_redacts_secret_bearing_fields(field) -> None:
    from pycaret_server.audit import _scrub

    out = _scrub({"outer": [{field: "leak-me", "name": "kept"}]})
    assert "leak-me" not in json.dumps(out)
    assert out["outer"][0]["name"] == "kept"


def test_scrub_masks_credentials_embedded_in_urls() -> None:
    from pycaret_server.audit import _scrub

    out = _scrub({"url": "postgresql://admin:pw-in-url@db:5432/x", "name": "n"})
    assert "pw-in-url" not in json.dumps(out)
    assert out["name"] == "n"


def _alembic_cfg():
    from alembic.config import Config

    import pycaret_server

    server_root = Path(pycaret_server.__file__).resolve().parents[1]
    cfg = Config(str(server_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(server_root / "pycaret_server" / "migrations"))
    return cfg


def test_sau_migration_is_on_the_single_head_chain() -> None:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(_alembic_cfg())
    heads = script.get_heads()
    assert len(heads) == 1
    chain = []
    rev = script.get_revision(heads[0])
    while rev is not None:
        chain.append(rev.revision)
        rev = script.get_revision(rev.down_revision) if rev.down_revision else None
    assert "a3522c874369" in chain
    # Re-chained on merge after the then-single head (FL-1 text revisions).
    assert script.get_revision("a3522c874369").down_revision == "c4e7a2d9b1f3"


def test_sau_migration_redacts_existing_audit_rows(tmp_path, monkeypatch) -> None:
    from pycaret_server.db.bootstrap import _run_alembic

    db_file = tmp_path / "mig.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "492abec9d229", url=url)

    rows = [
        ("a1", "/api/v1/workspaces/w/secrets", {"name": "db", "value": SECRET_VALUE}),
        ("a2", "/api/v1/workspaces/w/webhooks", {"url": SLACK_URL, "secret": WEBHOOK_SECRET}),
        (
            "a3",
            "/api/v1/workspaces/w/connections",
            {"name": "c", "config": {"headers": {"Authorization": HEADER_TOKEN}}},
        ),
        ("a4", "/api/v1/workspaces", {"name": "plain workspace"}),
        ("a5", "/api/v1/runs/x/notes", {"_value": "raw-scalar-secret-AU1"}),
    ]
    con = sqlite3.connect(db_file)
    for rid, path, payload in rows:
        con.execute(
            "INSERT INTO audit_logs (id, action, method, path, payload, created_at) "
            "VALUES (?, 'x.create', 'POST', ?, ?, '2026-11-01 00:00:00')",
            (rid, path, json.dumps(payload)),
        )
    con.commit()
    con.close()

    _run_alembic("upgrade", "head", url=url)

    con = sqlite3.connect(db_file)
    stored = dict(con.execute("SELECT id, payload FROM audit_logs").fetchall())
    con.close()
    dump = json.dumps(stored)
    for leaked in (SECRET_VALUE, WEBHOOK_SECRET, "slackpathsecret", "header-token-AU1"):
        assert leaked not in dump
    assert json.loads(stored["a4"]) == {"name": "plain workspace"}, "harmless rows untouched"
    assert "raw-scalar-secret-AU1" not in dump, "legacy scalar bodies are redacted"

    # Idempotent: downgrading and upgrading again leaves the rows as they are.
    _run_alembic("downgrade", "c4e7a2d9b1f3", url=url)
    _run_alembic("upgrade", "head", url=url)
    con = sqlite3.connect(db_file)
    assert dict(con.execute("SELECT id, payload FROM audit_logs").fetchall()) == stored
    con.close()

    _run_alembic("downgrade", "492abec9d229", url=url)


# ─────────────────────────────────────── AU-2: shipped compose JWT secret


@pytest.fixture
def settings(monkeypatch):
    for key in list(os.environ):
        if key.startswith("PYCARET_"):
            monkeypatch.delenv(key, raising=False)
    from pycaret_server.config import Settings

    def _build(**kwargs):
        return Settings(_env_file=None, **kwargs)

    return _build


_GOOD_KEY = "sJ8kK4h1mVxQ0pR2tY6uZ9wC3eF5gH7jL0nP8sT4vX0="


@pytest.mark.parametrize(
    "secret",
    [
        "dev-only-jwt-secret-CHANGE-IN-PROD",
        "dev-only-jwt-secret-do-not-use-in-prod",
        "dev-only-do-not-ship-but-long-enough-for-hmac",
        "please-changeme-this-is-a-long-placeholder-secret",
        "Replace-Me-with-a-real-secret-0123456789abcdef",
    ],
)
def test_prod_guard_rejects_known_placeholder_jwt_secrets(settings, secret) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        settings(environment="prod", secrets_key=_GOOD_KEY, jwt_secret=secret)


def test_prod_guard_accepts_a_random_secret(settings) -> None:
    import secrets

    s = settings(environment="prod", secrets_key=_GOOD_KEY, jwt_secret=secrets.token_hex(32))
    assert s.environment == "prod"


def test_placeholder_secret_warns_at_startup_in_dev(settings, caplog) -> None:
    from pycaret_server.config import warn_on_weak_secrets

    s = settings(environment="dev", jwt_secret="dev-only-jwt-secret-CHANGE-IN-PROD")
    with caplog.at_level(logging.WARNING):
        warn_on_weak_secrets(s)
    assert any("PYCARET_JWT_SECRET" in r.getMessage() for r in caplog.records)


def test_compose_ships_no_jwt_secret_and_closed_signup() -> None:
    compose = (REPO / "compose.yml").read_text(encoding="utf-8")
    assert "dev-only-jwt-secret" not in compose
    assert "CHANGE-IN-PROD" not in compose
    assert "PYCARET_ALLOW_PUBLIC_SIGNUP: ${PYCARET_ALLOW_PUBLIC_SIGNUP:-false}" in compose


def test_entrypoint_generates_and_persists_a_jwt_secret() -> None:
    script = (REPO / "infra" / "docker" / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "PYCARET_JWT_SECRET" in script
    assert "jwt.secret" in script
    assert "export PYCARET_JWT_SECRET" in script
