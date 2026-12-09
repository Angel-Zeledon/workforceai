"""Audit export (CSV / JSON lines), retention, security events and the workspace key view."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from _project_world import add_user, client  # noqa: F401
from sqlalchemy import select

API = "/api/v1"


@pytest.fixture
def world(client):  # noqa: F811
    r = client.post(
        f"{API}/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Acme",
        },
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    boss_id, boss = add_user(ws, "boss@acme.io", "admin")
    member_id, member = add_user(ws, "plain@acme.io", "member")
    return SimpleNamespace(
        c=client, ws=ws, admin=admin, boss=boss, boss_id=boss_id, member=member, member_id=member_id
    )


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def seed(ws: str, n: int, *, action="thing.create", user_id=None, start=None, payload=None):
    from pycaret_server.db import AuditLog

    start = start or datetime.now(UTC) - timedelta(minutes=n)
    with _db() as db:
        for i in range(n):
            db.add(
                AuditLog(
                    workspace_id=ws,
                    user_id=user_id,
                    action=action,
                    method="POST",
                    path=f"/api/v1/x/{i}",
                    status_code=200,
                    payload=payload,
                    created_at=start + timedelta(seconds=i),
                )
            )
        db.commit()


def export(w, who="boss", **params):
    return w.c.get(f"{API}/workspaces/{w.ws}/audit-logs/export", params=params, headers=getattr(w, who))


def test_csv_export_has_header_rows_and_headers(world):
    seed(world.ws, 3, user_id=world.member_id)
    r = export(world, format="csv", action="thing.create")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and ".csv" in r.headers["content-disposition"]
    assert r.headers["x-export-rows"] == "3" and r.headers["x-export-truncated"] == "false"
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 3
    assert rows[0]["action"] == "thing.create" and rows[0]["user_email"] == "plain@acme.io"
    assert [r_["created_at"] for r_ in rows] == sorted((r_["created_at"] for r_ in rows), reverse=True)


def test_jsonl_export_and_filters(world):
    now = datetime.now(UTC)
    seed(world.ws, 2, action="a.one", user_id=world.member_id, start=now - timedelta(days=10))
    seed(world.ws, 2, action="b.two", user_id=world.boss_id, start=now - timedelta(hours=1))
    r = export(world, format="jsonl", action="b.two")
    assert r.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(x) for x in r.text.splitlines()]
    assert len(lines) == 2 and {x["action"] for x in lines} == {"b.two"}
    r = export(world, format="jsonl", user_id=world.member_id)
    assert {json.loads(x)["action"] for x in r.text.splitlines()} == {"a.one"}
    since = (now - timedelta(days=1)).isoformat()
    r = export(world, format="jsonl", since=since)
    assert all(json.loads(x)["action"] != "a.one" for x in r.text.splitlines())
    until = (now - timedelta(days=5)).isoformat()
    r = export(world, format="jsonl", until=until)
    assert {json.loads(x)["action"] for x in r.text.splitlines()} == {"a.one"}


def test_export_is_capped_and_streams_in_batches(world, monkeypatch):
    from pycaret_server import audit_export

    monkeypatch.setattr(audit_export, "BATCH", 7)
    seed(world.ws, 30)
    r = export(world, format="jsonl", limit=20)
    assert r.headers["x-export-rows"] == "20" and r.headers["x-export-truncated"] == "true"
    ids = [json.loads(x)["id"] for x in r.text.splitlines()]
    assert len(ids) == 20 and len(set(ids)) == 20  # no row repeated across batches
    r = export(world, format="jsonl")
    assert len(r.text.splitlines()) >= 30


def test_server_cap_wins_over_the_request(world, monkeypatch):
    monkeypatch.setenv("PYCARET_AUDIT_EXPORT_MAX_ROWS", "5")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    seed(world.ws, 12)
    r = export(world, format="jsonl", limit=10)
    assert len(r.text.splitlines()) == 5 and r.headers["x-export-truncated"] == "true"


def test_csv_neutralises_formulas(world):
    from pycaret_server.db import AuditLog

    with _db() as db:
        db.add(
            AuditLog(
                workspace_id=world.ws,
                action="=cmd|' /C calc'!A0",
                method="POST",
                path="@SUM(1)",
                created_at=datetime.now(UTC),
            )
        )
        db.commit()
    rows = list(csv.DictReader(io.StringIO(export(world, format="csv", action="=cmd|' /C calc'!A0").text)))
    assert rows[0]["action"].startswith("'=") and rows[0]["path"].startswith("'@")


def test_export_is_workspace_scoped_and_admin_only(world):
    from pycaret_server.db import Workspace

    with _db() as db:
        other = Workspace(name="Other", created_by=world.boss_id)
        db.add(other)
        db.commit()
        other_id = other.id
    seed(other_id, 4, action="secret.other")
    seed(world.ws, 1, action="mine.one")
    text = export(world, format="jsonl").text
    assert "secret.other" not in text and "mine.one" in text
    assert export(world, who="member").status_code == 403
    assert world.c.get(f"{API}/workspaces/{world.ws}/audit-logs/export").status_code == 401
    assert world.c.get(f"{API}/workspaces/nope/audit-logs/export", headers=world.admin).status_code == 404


def test_export_is_audited_and_rate_limited(world, monkeypatch):
    from pycaret_server.db import AuditLog

    seed(world.ws, 2)
    assert export(world, format="csv", action="thing.create").status_code == 200
    with _db() as db:
        ev = db.scalar(select(AuditLog).where(AuditLog.action == "audit.export"))
    assert ev.user_id == world.boss_id and ev.payload["rows"] == 2
    assert ev.payload["filters"]["action"] == "thing.create"
    monkeypatch.setenv("PYCARET_AUDIT_EXPORT_PER_HOUR", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    codes = [export(world, format="csv").status_code for _ in range(4)]
    assert 429 in codes


def test_evaluation_account_has_export_and_retention(world, monkeypatch):
    from pycaret_server.billing import plans

    monkeypatch.setattr(
        plans, "get_settings", lambda: SimpleNamespace(billing_enabled=True, legacy_plans=False)
    )
    assert export(world).status_code == 200
    r = world.c.put(f"{API}/workspaces/{world.ws}/audit-retention", json={"days": 90}, headers=world.boss)
    assert r.status_code == 200


def test_retired_lower_plan_gate_on_export_and_retention(world, monkeypatch):
    from pycaret_server.billing import plans

    monkeypatch.setattr(
        plans, "get_settings", lambda: SimpleNamespace(billing_enabled=True, legacy_plans=True)
    )
    r = export(world)
    assert r.status_code == 402 and r.json()["code"] == "plan_feature_required"
    r = world.c.put(f"{API}/workspaces/{world.ws}/audit-retention", json={"days": 90}, headers=world.boss)
    assert r.status_code == 402


def test_listing_still_works_on_every_plan_and_has_signin_events(world):
    r = world.c.post(f"{API}/auth/login", json={"email": "plain@acme.io", "password": "supersecret"})
    assert r.status_code == 200
    rows = world.c.get(f"{API}/workspaces/{world.ws}/audit-logs", params={"action": "auth.login.success"}, headers=world.boss).json()
    assert len(rows) == 1 and rows[0]["user_email"] == "plain@acme.io"
    out = export(world, format="jsonl", action="auth.login.success").text
    assert "plain@acme.io" in out


def test_other_workspaces_signins_stay_out(world):
    from pycaret_server.db import Workspace

    with _db() as db:
        other = Workspace(name="Other", created_by=world.boss_id)
        db.add(other)
        db.commit()
        other_id = other.id
    uid, _ = add_user(other_id, "far@other.io", "member")
    seed_login = world.c.post(f"{API}/auth/login", json={"email": "far@other.io", "password": "supersecret"})
    assert seed_login.status_code == 200
    assert "far@other.io" not in export(world, format="jsonl").text


def test_only_signin_events_since_joining_are_visible(world):
    from pycaret_server.db import AuditLog

    uid, _ = add_user(world.ws, "late@elsewhere.com", "member")
    with _db() as db:
        old = datetime.now(UTC) - timedelta(days=30)
        db.add(AuditLog(user_id=uid, action="auth.login.success", method="POST", path="/p", status_code=200, created_at=old))
        db.add(AuditLog(user_id=uid, action="auth.change-password", method="POST", path="/secret-path", status_code=200, payload={"k": "v"}))
        db.commit()
    world.c.post(f"{API}/auth/login", json={"email": "late@elsewhere.com", "password": "supersecret"})
    out = export(world, format="jsonl").text
    assert "/secret-path" not in out and "auth.change-password" not in out
    rows = [json.loads(line) for line in out.splitlines() if line]
    mine = [r for r in rows if r["user_email"] == "late@elsewhere.com"]
    assert len(mine) == 1 and mine[0]["action"] == "auth.login.success"
    listing = world.c.get(f"{API}/workspaces/{world.ws}/audit-logs", params={"limit": 500}, headers=world.boss).json()
    assert not any(r["action"] == "auth.change-password" for r in listing)


def test_api_keys_cannot_export_or_revoke_workspace_keys(world):
    # A personal (unbound) key reaches every workspace of its user: no export, no revoke.
    # (A key bound to this one workspace may export: see test_workspace_bound_key_can_export...)
    k = world.c.post(
        f"{API}/auth/api-keys",
        headers=world.boss,
        json={"name": "k", "scopes": ["read", "write"], "workspace_id": None},
    )
    assert k.status_code == 201, k.text
    key = {"X-API-Key": k.json()["token"]}
    r = world.c.get(f"{API}/workspaces/{world.ws}/audit-logs/export", headers=key)
    assert r.status_code == 403
    r = world.c.delete(f"{API}/workspaces/{world.ws}/api-keys/{k.json()['id']}", headers=key)
    assert r.status_code == 403


# ------------------------------------------------------------------ retention


def test_retention_setting_validation_and_roundtrip(world):
    url = f"{API}/workspaces/{world.ws}/audit-retention"
    assert world.c.get(url, headers=world.boss).json() == {"days": None}
    assert world.c.put(url, json={"days": 7}, headers=world.boss).status_code == 422
    assert world.c.put(url, json={"days": 99999}, headers=world.boss).status_code == 422
    assert world.c.put(url, json={"days": 90}, headers=world.member).status_code == 403
    assert world.c.put(url, json={"days": 90}, headers=world.boss).json() == {"days": 90}
    assert world.c.get(url, headers=world.boss).json() == {"days": 90}
    assert world.c.put(url, json={"days": None}, headers=world.boss).json() == {"days": None}
    from pycaret_server.db import AuditLog

    with _db() as db:
        evs = list(db.scalars(select(AuditLog).where(AuditLog.action == "audit.retention.update").order_by(AuditLog.created_at)))
    assert [e.payload["to_days"] for e in evs] == [90, None]


def test_retention_deletes_only_old_rows_of_that_workspace(world):
    from pycaret_server import audit_export
    from pycaret_server.db import AuditLog, Workspace

    with _db() as db:
        other = Workspace(name="Other", created_by=world.boss_id)
        db.add(other)
        db.commit()
        other_id = other.id
    old = datetime.now(UTC) - timedelta(days=200)
    seed(world.ws, 3, action="old.one", start=old)
    seed(world.ws, 2, action="new.one")
    seed(other_id, 3, action="old.other", start=old)
    assert audit_export.apply_retention() == 0  # no window set
    world.c.put(f"{API}/workspaces/{world.ws}/audit-retention", json={"days": 90}, headers=world.boss)
    assert audit_export.apply_retention() == 3
    with _db() as db:
        actions = [a for (a,) in db.execute(select(AuditLog.action)).all()]
    assert "old.one" not in actions and actions.count("new.one") == 2 and actions.count("old.other") == 3
    assert actions.count("audit.purge") == 1
    assert audit_export.apply_retention() == 0


# ------------------------------------------------------------------ members and keys


def test_member_changes_emit_events(world):
    from pycaret_server.db import AuditLog

    r = world.c.patch(
        f"{API}/workspaces/{world.ws}/members/{world.member_id}", json={"role": "viewer"}, headers=world.boss
    )
    assert r.status_code == 200, r.text
    with _db() as db:
        ev = db.scalar(select(AuditLog).where(AuditLog.action == "member.role.change"))
    assert ev.workspace_id == world.ws and ev.target_id == world.member_id
    assert ev.payload == {"from": "member", "to": "viewer"}
    r = world.c.delete(f"{API}/workspaces/{world.ws}/members/{world.member_id}", headers=world.boss)
    assert r.status_code == 204
    with _db() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "member.remove")) is not None


def _mint(w, headers, workspace_id):
    r = w.c.post(f"{API}/auth/api-keys", json={"name": "ci", "workspace_id": workspace_id, "scopes": ["read"]}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_key_events_and_workspace_admin_view(world):
    from pycaret_server.db import AuditLog

    key = _mint(world, world.member, world.ws)
    with _db() as db:
        ev = db.scalar(select(AuditLog).where(AuditLog.action == "api_key.create"))
    assert ev.workspace_id == world.ws and ev.target_id == key["id"]
    assert key["token"] not in json.dumps(ev.payload) and ev.payload["prefix"] == key["prefix"]
    url = f"{API}/workspaces/{world.ws}/api-keys"
    assert world.c.get(url, headers=world.member).status_code == 403
    listed = world.c.get(url, headers=world.boss).json()
    assert [k["id"] for k in listed] == [key["id"]] and listed[0]["owner_email"] == "plain@acme.io"
    assert "token" not in listed[0]
    # an unbound key of the member is not the workspace's to manage
    unbound = _mint(world, world.member, None)
    assert unbound["id"] not in [k["id"] for k in world.c.get(url, headers=world.boss).json()]
    assert world.c.delete(f"{url}/{unbound['id']}", headers=world.boss).status_code == 404
    assert world.c.delete(f"{url}/{key['id']}", headers=world.member).status_code == 403
    assert world.c.delete(f"{url}/{key['id']}", headers=world.boss).status_code == 204
    # the revoked key no longer authenticates
    assert world.c.get(f"{API}/auth/me", headers={"X-API-Key": key["token"]}).status_code == 401
    with _db() as db:
        rv = db.scalar(select(AuditLog).where(AuditLog.action == "api_key.revoke"))
    assert rv.user_id == world.boss_id and rv.payload["owner_id"] == world.member_id


def test_removing_a_member_revokes_their_workspace_keys(world):
    from pycaret_server.db import ApiKey

    key = _mint(world, world.member, world.ws)
    free = _mint(world, world.member, None)
    r = world.c.delete(f"{API}/workspaces/{world.ws}/members/{world.member_id}", headers=world.boss)
    assert r.status_code == 204
    with _db() as db:
        assert db.get(ApiKey, key["id"]).revoked_at is not None
        assert db.get(ApiKey, free["id"]).revoked_at is None  # unbound keys are unchanged


def test_workspace_bound_key_can_export_its_workspace_only(world):
    key = _mint(world, world.boss, world.ws)
    seed(world.ws, 1)
    r = world.c.get(
        f"{API}/workspaces/{world.ws}/audit-logs/export", params={"format": "jsonl"}, headers={"X-API-Key": key["token"]}
    )
    assert r.status_code == 200 and r.text
    # but it cannot rewrite sign-in or retention settings: session only
    r = world.c.put(
        f"{API}/workspaces/{world.ws}/audit-retention", json={"days": 90}, headers={"X-API-Key": key["token"]}
    )
    assert r.status_code == 403
