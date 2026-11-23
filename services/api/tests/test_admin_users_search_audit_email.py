"""POL-G1b fix round: ``/admin/users?q=`` search + ``user_email`` on audit logs."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"
API = "/api/v1"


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


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _signup(client: TestClient, email: str, name: str | None = None) -> dict:
    body = {"email": email, "password": PW, "accept_terms": True}
    if name:
        body["display_name"] = name
    r = client.post(f"{API}/auth/signup", json=body)
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _add_user(email: str, name: str | None = None) -> None:
    from pycaret_server.db import User

    with _db() as db:
        db.add(User(email=email, display_name=name, password_hash="x", is_active=True))
        db.commit()


def _set_superuser(email: str, value: bool) -> None:
    from pycaret_server.db import User

    with _db() as db:
        u = db.scalar(select(User).where(User.email == email))
        u.is_superuser = value
        db.commit()


def _admin_headers(client: TestClient) -> dict:
    h = _signup(client, "root@example.com", "Root")
    _set_superuser("root@example.com", True)
    return h


def _emails(r) -> set[str]:
    return {u["email"] for u in r.json()["items"]}


# ------------------------------------------------------------ /admin/users


def test_users_search_matches_email_and_name_substring(client) -> None:
    h = _admin_headers(client)
    _add_user("alice@example.com", "Alice Wonder")
    _add_user("bob@corp.io", "Robert Builder")
    r = client.get(f"{API}/admin/users", params={"q": "ALICE"}, headers=h)
    assert r.status_code == 200
    assert _emails(r) == {"alice@example.com"}
    r = client.get(f"{API}/admin/users", params={"q": "corp.io"}, headers=h)
    assert _emails(r) == {"bob@corp.io"}
    r = client.get(f"{API}/admin/users", params={"q": "builder"}, headers=h)
    assert _emails(r) == {"bob@corp.io"}


def test_users_search_wildcards_match_literally(client) -> None:
    h = _admin_headers(client)
    _add_user("plain@example.com", "Plain")
    _add_user("snake_case@example.com", "Snake")
    _add_user("snakeXcase@example.com", "Other")
    _add_user("pct@example.com", "100% Real")
    # "%" must not behave as match-all
    r = client.get(f"{API}/admin/users", params={"q": "%"}, headers=h)
    assert _emails(r) == {"pct@example.com"}
    assert r.json()["total"] == 1
    # "_" must not behave as single-char wildcard
    r = client.get(f"{API}/admin/users", params={"q": "snake_case"}, headers=h)
    assert _emails(r) == {"snake_case@example.com"}
    # backslash is literal too
    r = client.get(f"{API}/admin/users", params={"q": "\\"}, headers=h)
    assert r.json()["items"] == []
    assert r.json()["total"] == 0


def test_users_total_with_filter_and_paging(client) -> None:
    h = _admin_headers(client)
    for i in range(5):
        _add_user(f"match{i}@example.com", f"M{i}")
    _add_user("other@example.com", "Other")
    r = client.get(f"{API}/admin/users", params={"q": "match", "limit": 2}, headers=h)
    body = r.json()
    assert len(body["items"]) == 2
    assert body["total"] == 5
    r = client.get(f"{API}/admin/users", params={"q": "match", "limit": 2, "offset": 4}, headers=h)
    assert len(r.json()["items"]) == 1
    assert r.json()["total"] == 5
    # no filter: everyone (root + 5 + other)
    assert client.get(f"{API}/admin/users", headers=h).json()["total"] == 7


def test_users_limit_offset_bounds_rejected(client) -> None:
    h = _admin_headers(client)
    for params in ({"limit": 0}, {"limit": -1}, {"limit": 501}, {"offset": -1}):
        r = client.get(f"{API}/admin/users", params=params, headers=h)
        assert r.status_code == 422, params


def test_users_forbidden_for_non_superuser(client) -> None:
    h = _signup(client, "root@example.com")
    _set_superuser("root@example.com", False)
    r = client.get(f"{API}/admin/users", params={"q": "root"}, headers=h)
    assert r.status_code == 403


# ------------------------------------------------------------- audit email


def _seed_audit(workspace_id: str, user_id: str | None, action: str) -> None:
    from pycaret_server.db import AuditLog

    with _db() as db:
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                user_id=user_id,
                action=action,
                method="POST",
                path="/x",
                status_code=200,
            )
        )
        db.commit()


def _user_id(email: str) -> str:
    from pycaret_server.db import User

    with _db() as db:
        return db.scalar(select(User.id).where(User.email == email))


def test_admin_audit_logs_include_user_email(client) -> None:
    h = _admin_headers(client)
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    _seed_audit(ws, _user_id("root@example.com"), "g1b.with_user")
    _seed_audit(ws, None, "g1b.no_user")
    r = client.get(f"{API}/admin/audit-logs", params={"action": "g1b.with_user"}, headers=h)
    assert r.status_code == 200
    assert [row["user_email"] for row in r.json()] == ["root@example.com"]
    r = client.get(f"{API}/admin/audit-logs", params={"action": "g1b.no_user"}, headers=h)
    assert r.json()[0]["user_email"] is None


def test_admin_audit_logs_forbidden_for_non_superuser(client) -> None:
    h = _signup(client, "root@example.com")
    _set_superuser("root@example.com", False)
    r = client.get(f"{API}/admin/audit-logs", headers=h)
    assert r.status_code == 403
    assert "user_email" not in r.text


def test_workspace_audit_logs_include_user_email_for_admin(client) -> None:
    h = _signup(client, "owner@example.com")
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    _seed_audit(ws, _user_id("owner@example.com"), "g1b.ws_action")
    r = client.get(
        f"{API}/workspaces/{ws}/audit-logs", params={"action": "g1b.ws_action"}, headers=h
    )
    assert r.status_code == 200
    assert [row["user_email"] for row in r.json()] == ["owner@example.com"]


def test_workspace_audit_logs_forbidden_for_outsider(client) -> None:
    h = _signup(client, "owner@example.com")
    ws = client.get(f"{API}/workspaces", headers=h).json()[0]["id"]
    _seed_audit(ws, _user_id("owner@example.com"), "g1b.ws_action")
    other = _signup(client, "outsider@example.com")
    r = client.get(f"{API}/workspaces/{ws}/audit-logs", headers=other)
    assert r.status_code in (403, 404)
    assert "owner@example.com" not in r.text
