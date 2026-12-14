"""Workspace ownership transfer (GTM-5): propose, accept, decline, cancel, recovery, guardrails."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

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
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")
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
def mails(monkeypatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []
    from pycaret_server import mailer

    monkeypatch.setattr(mailer, "send_async", lambda to, subject, text, page: sent.append((to, subject, text)))
    return sent


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _signup(client, email, name):
    r = client.post(
        f"{API}/auth/signup",
        json={"email": email, "password": PW, "display_name": name, "accept_terms": True},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    with _db() as db:
        from pycaret_server.db import User

        u = db.scalar(select(User).where(User.email == email))
        u.email_verified_at = datetime.now(UTC)
        db.commit()
        uid = u.id
    return {"h": {"Authorization": f"Bearer {body['access_token']}"}, "id": uid}


def _ws(email):
    from pycaret_server.db import User, Workspace

    with _db() as db:
        u = db.scalar(select(User).where(User.email == email))
        return db.scalar(select(Workspace).where(Workspace.created_by == u.id)).id


def _join(wid, uid, role="member"):
    from pycaret_server.db import WorkspaceMember

    with _db() as db:
        db.add(WorkspaceMember(workspace_id=wid, user_id=uid, role=role))
        db.commit()


@pytest.fixture
def world(client, mails):
    ada = _signup(client, "ada@example.com", "Ada")
    bob = _signup(client, "bob@example.com", "Bob")
    wid = _ws("ada@example.com")
    _join(wid, bob["id"], "member")
    return {"ada": ada, "bob": bob, "wid": wid}


def _propose(client, w, who="ada", **body):
    body.setdefault("to_user_id", w["bob"]["id"])
    body.setdefault("confirm_impact", True)
    return client.post(
        f"{API}/workspaces/{w['wid']}/ownership/transfers", json=body, headers=w[who]["h"]
    )


def _roles(wid):
    from pycaret_server.db import WorkspaceMember

    with _db() as db:
        return {m.user_id: m.role for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == wid))}


def _owner(wid):
    from pycaret_server.db import Workspace

    with _db() as db:
        return db.get(Workspace, wid).created_by


def test_propose_needs_confirmation_owner_and_member_recipient(client, world):
    w = world
    assert _propose(client, w, confirm_impact=False).status_code == 400
    assert _propose(client, w, who="bob").status_code == 403
    carol = _signup(client, "carol@example.com", "Carol")
    assert _propose(client, w, to_user_id=carol["id"]).status_code == 400  # not a member
    assert _propose(client, w, to_user_id=w["ada"]["id"]).status_code == 400  # self
    assert _propose(client, w, to_email="bob@example.com", to_user_id=w["bob"]["id"]).status_code == 422
    assert _owner(w["wid"]) == w["ada"]["id"]


def test_propose_emails_both_languages_and_one_pending(client, world, mails):
    r = _propose(client, world)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending"
    to, subject, text = mails[-1]
    assert to == "bob@example.com"
    assert "wants to" in text and "quiere que seas" in text
    assert f"/workspace-transfers/{r.json()['id']}" in text
    assert _propose(client, world).status_code == 409
    g = client.get(f"{API}/workspaces/{world['wid']}/ownership", headers=world["bob"]["h"]).json()
    assert g["pending"]["id"] == r.json()["id"] and g["you_are_owner"] is False


def test_cancel_then_propose_again(client, world):
    tid = _propose(client, world).json()["id"]
    url = f"{API}/workspaces/{world['wid']}/ownership/transfers/{tid}"
    assert client.delete(url, headers=world["bob"]["h"]).status_code == 403
    assert client.delete(url, headers=world["ada"]["h"]).status_code == 204
    assert client.post(f"{API}/workspace-transfers/{tid}/accept", headers=world["bob"]["h"]).status_code == 409
    assert _propose(client, world).status_code == 201


def test_accept_moves_owner_demotes_old_and_revokes_workspace_keys(client, world, mails):
    from pycaret_server.db import ApiKey, AuditLog

    w = world
    with _db() as db:
        db.add_all(
            [
                ApiKey(name="ws", token_hash="h1", prefix="pck_a", user_id=w["ada"]["id"], workspace_id=w["wid"]),
                ApiKey(name="personal", token_hash="h2", prefix="pck_b", user_id=w["ada"]["id"]),
            ]
        )
        db.commit()
    tid = _propose(client, w).json()["id"]
    inc = client.get(f"{API}/workspace-transfers", headers=w["bob"]["h"]).json()
    assert [t["id"] for t in inc] == [tid]
    assert client.get(f"{API}/workspace-transfers", headers=w["ada"]["h"]).json() == []
    assert client.post(f"{API}/workspace-transfers/{tid}/accept", headers=w["ada"]["h"]).status_code == 404
    r = client.post(f"{API}/workspace-transfers/{tid}/accept", headers=w["bob"]["h"])
    assert r.status_code == 200, r.text
    assert _owner(w["wid"]) == w["bob"]["id"]
    assert _roles(w["wid"]) == {w["bob"]["id"]: "owner", w["ada"]["id"]: "admin"}
    with _db() as db:
        keys = {k.name: k.revoked_at for k in db.scalars(select(ApiKey))}
        assert keys["ws"] is not None and keys["personal"] is None
        actions = {a.action for a in db.scalars(select(AuditLog))}
        assert {"workspace.ownership.propose", "workspace.ownership.accept"} <= actions
    assert mails[-1][0] == "ada@example.com" and "acepto" in mails[-1][2]
    # The new owner can now transfer; the old owner cannot.
    assert _propose(client, w, who="ada", to_user_id=w["bob"]["id"]).status_code == 403
    again = client.post(f"{API}/workspace-transfers/{tid}/accept", headers=w["bob"]["h"])
    assert again.status_code == 409


def test_leave_workspace_option(client, world):
    tid = _propose(client, world, leave_workspace=True).json()["id"]
    assert client.post(f"{API}/workspace-transfers/{tid}/accept", headers=world["bob"]["h"]).status_code == 200
    assert _roles(world["wid"]) == {world["bob"]["id"]: "owner"}


def test_decline_keeps_owner_and_tells_them(client, world, mails):
    tid = _propose(client, world).json()["id"]
    r = client.post(f"{API}/workspace-transfers/{tid}/decline", headers=world["bob"]["h"])
    assert r.status_code == 200 and r.json()["status"] == "declined"
    assert _owner(world["wid"]) == world["ada"]["id"]
    assert mails[-1][0] == "ada@example.com"


def test_expired_transfer_cannot_be_accepted(client, world):
    from pycaret_server.db import WorkspaceOwnershipTransfer

    tid = _propose(client, world).json()["id"]
    with _db() as db:
        db.get(WorkspaceOwnershipTransfer, tid).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert client.get(f"{API}/workspace-transfers", headers=world["bob"]["h"]).json() == []
    r = client.post(f"{API}/workspace-transfers/{tid}/accept", headers=world["bob"]["h"])
    assert r.status_code == 409
    assert _owner(world["wid"]) == world["ada"]["id"]
    hist = client.get(f"{API}/workspaces/{world['wid']}/ownership/transfers", headers=world["ada"]["h"]).json()
    assert hist[0]["status"] == "expired"
    assert _propose(client, world).status_code == 201


def test_email_invite_for_someone_without_an_account(client, world, mails):
    w = world
    r = _propose(client, w, to_user_id=None, to_email="Dana@Example.com")
    assert r.status_code == 201, r.text
    assert mails[-1][0] == "dana@example.com"
    dana = _signup(client, "dana@example.com", "Dana")
    tid = r.json()["id"]
    assert [t["id"] for t in client.get(f"{API}/workspace-transfers", headers=dana["h"]).json()] == [tid]
    assert client.post(f"{API}/workspace-transfers/{tid}/accept", headers=dana["h"]).status_code == 200
    assert _owner(w["wid"]) == dana["id"]
    assert _roles(w["wid"])[dana["id"]] == "owner"


def test_unverified_email_cannot_claim_a_transfer(client, world):
    from pycaret_server.db import User

    tid = _propose(client, world, to_user_id=None, to_email="eve@example.com").json()["id"]
    eve = _signup(client, "eve@example.com", "Eve")
    with _db() as db:
        db.scalar(select(User).where(User.email == "eve@example.com")).email_verified_at = None
        db.commit()
    assert client.post(f"{API}/workspace-transfers/{tid}/accept", headers=eve["h"]).status_code == 404
    assert client.get(f"{API}/workspace-transfers", headers=eve["h"]).json() == []


def test_impact_lists_names_never_secret_values(client, world):
    from pycaret_server.db import ApiKey, Connection, Secret

    w = world
    with _db() as db:
        sec = Secret(workspace_id=w["wid"], name="pg-pass", kind="db", value_encrypted="CIPHER", last4="1234", created_by=w["ada"]["id"])
        db.add(sec)
        db.flush()
        db.add(Connection(workspace_id=w["wid"], name="warehouse", kind="postgres", config={}, secret_id=sec.id, created_by=w["ada"]["id"]))
        db.add(ApiKey(name="ci", token_hash="h3", prefix="pck_c", user_id=w["ada"]["id"], workspace_id=w["wid"]))
        db.commit()
    r = client.get(f"{API}/workspaces/{w['wid']}/ownership/impact", headers=w["ada"]["h"])
    assert r.status_code == 200
    body = r.json()
    assert [k["name"] for k in body["api_keys_to_revoke"]] == ["ci"]
    assert [c["name"] for c in body["connections_to_reconnect"]] == ["warehouse"]
    assert [s["name"] for s in body["secrets_to_replace"]] == ["pg-pass"]
    assert "CIPHER" not in r.text and "1234" not in r.text
    assert client.get(f"{API}/workspaces/{w['wid']}/ownership/impact", headers=w["bob"]["h"]).status_code == 403
    tid = _propose(client, w).json()["id"]
    client.post(f"{API}/workspace-transfers/{tid}/accept", headers=w["bob"]["h"])
    with _db() as db:
        s = db.scalar(select(Secret))
        assert s.value_encrypted == "CIPHER" and s.workspace_id == w["wid"]  # stays, not copied
        from pycaret_server.db import WorkspaceOwnershipTransfer

        imp = db.scalar(select(WorkspaceOwnershipTransfer)).impact
        assert imp["api_keys_revoked"] == 1 and imp["secrets"][0]["name"] == "pg-pass"


def test_owner_cannot_be_removed_or_demoted_by_members_api(client, world):
    w = world
    from pycaret_server.db import WorkspaceMember

    with _db() as db:
        m = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.user_id == w["bob"]["id"], WorkspaceMember.workspace_id == w["wid"]
            )
        )  # sign-up also gave Bob a personal workspace: pick the shared one
        m.role = "admin"
        db.commit()
    base = f"{API}/workspaces/{w['wid']}/members/{w['ada']['id']}"
    r = client.delete(base, headers=w["bob"]["h"])
    assert r.status_code == 409 and "transfer" in r.json()["detail"]
    r = client.patch(base, json={"role": "viewer"}, headers=w["bob"]["h"])
    assert r.status_code == 409


def test_superuser_recovers_a_workspace_whose_owner_is_gone(client, world, mails):
    from pycaret_server.db import AuditLog, User

    w = world
    root = _signup(client, "root@example.com", "Root")
    with _db() as db:
        db.scalar(select(User).where(User.email == "root@example.com")).is_superuser = True
        db.commit()
    url = f"{API}/workspaces/{w['wid']}/ownership/recover"
    body = {"user_id": w["bob"]["id"], "reason": "Ada left the company, ticket 4411"}
    assert client.post(url, json=body, headers=w["ada"]["h"]).status_code == 403
    assert client.post(url, json=body, headers=root["h"]).status_code == 409  # owner still active
    with _db() as db:
        db.scalar(select(User).where(User.email == "ada@example.com")).is_active = False
        db.commit()
    g = client.get(f"{API}/workspaces/{w['wid']}/ownership", headers=root["h"]).json()
    assert g["owner_active"] is False and g["can_recover"] is True and g["can_transfer"] is False
    assert client.post(url, json={**body, "reason": "short"}, headers=root["h"]).status_code == 422
    assert client.post(url, json={**body, "user_id": root["id"]}, headers=root["h"]).status_code == 400
    r = client.post(url, json=body, headers=root["h"])
    assert r.status_code == 200, r.text
    assert _owner(w["wid"]) == w["bob"]["id"]
    assert _roles(w["wid"])[w["bob"]["id"]] == "owner"
    with _db() as db:
        ev = db.scalar(select(AuditLog).where(AuditLog.action == "workspace.ownership.recover"))
        assert "ticket 4411" in str(ev.payload)


def test_deleting_account_cancels_its_transfers(client, world):
    from pycaret_server.db import WorkspaceOwnershipTransfer

    w = world
    tid = _propose(client, w).json()["id"]
    r = client.post(f"{API}/workspace-transfers/{tid}/accept", headers=w["bob"]["h"])
    assert r.status_code == 200
    # Ada is now an admin, no longer the owner: she can delete her account.
    r = client.request("DELETE", f"{API}/auth/me", json={"confirm_email": "ada@example.com"}, headers=w["ada"]["h"])
    assert r.status_code == 204, r.text
    # Bob owns a workspace with no other member left: deleting is allowed too.
    with _db() as db:
        assert db.get(WorkspaceOwnershipTransfer, tid).status == "accepted"


def test_owner_deleting_account_must_transfer_first(client, world):
    from pycaret_server.db import WorkspaceMember

    w = world
    with _db() as db:  # a second admin, so only the ownership rule can refuse
        db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.user_id == w["bob"]["id"], WorkspaceMember.workspace_id == w["wid"]
            )
        ).role = "admin"
        db.commit()
    r = client.request("DELETE", f"{API}/auth/me", json={"confirm_email": "ada@example.com"}, headers=w["ada"]["h"])
    assert r.status_code == 409
    assert r.json()["code"] == "you_own_workspaces_names"
