"""Tamper-evident audit log: hash chain on new rows, verification, retention, honest limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, client, make_world  # noqa: F401
from sqlalchemy import delete, insert, update

from pycaret_server import audit
from pycaret_server.db import AuditLog
from pycaret_server.db import audit_chain as chain
from pycaret_server.db import session as sess_mod

API = "/api/v1"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _events(ws: str, n: int, action: str = "t.event") -> None:
    with sess_mod.session_factory() as db:
        for i in range(n):
            audit.record_event(db, action, workspace_id=ws, payload={"i": i, "nan": float("nan")})
        db.commit()


def _verify(w: World) -> dict:
    r = w.client.get(f"{API}/workspaces/{w.ws}/audit-chain/verify", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return r.json()


def test_new_rows_are_chained_and_verify(world: World):
    _events(world.ws, 5)
    res = _verify(world)
    assert res["status"] == "ok" and res["entries"] >= 5 and res["first_bad"] is None
    with sess_mod.session_factory() as db:
        rows = db.query(AuditLog).filter(AuditLog.chain_scope == world.ws).order_by(AuditLog.chain_seq).all()
    assert [r.chain_seq for r in rows] == list(range(1, len(rows) + 1))
    assert rows[0].prev_hash is None
    assert all(rows[i].prev_hash == rows[i - 1].entry_hash for i in range(1, len(rows)))
    assert res["head"] == {"seq": rows[-1].chain_seq, "hash": rows[-1].entry_hash}


def test_one_flush_with_several_rows_links_in_order(world: World):
    with sess_mod.session_factory() as db:
        for i in range(3):
            db.add(AuditLog(workspace_id=world.ws, action=f"a.{i}", method="EVENT", path="x"))
        db.commit()
    assert _verify(world)["status"] == "ok"


def test_scopes_are_independent(world: World):
    _events(world.ws, 2)
    _events(None, 2)  # no workspace: the _global chain
    with sess_mod.session_factory() as db:
        assert chain.verify_scope(db, chain.GLOBAL_SCOPE)["status"] == "ok"
        assert chain.verify_scope(db, world.ws)["status"] == "ok"
        assert chain.verify_scope(db, "no-such-scope")["status"] == "empty"


def test_edit_is_detected(world: World):
    _events(world.ws, 4)
    with sess_mod.session_factory() as db:
        row = db.query(AuditLog).filter(AuditLog.chain_scope == world.ws, AuditLog.action == "t.event").all()[1]
        db.execute(update(AuditLog).where(AuditLog.id == row.id).values(payload={"i": 999}))
        db.commit()
        seq, rid = row.chain_seq, row.id
    res = _verify(world)
    assert res["status"] == "broken"
    assert res["first_bad"] == {"seq": seq, "id": rid, "reason": "hash_mismatch"}


def test_changed_actor_or_user_link(world: World):
    _events(world.ws, 2)
    with sess_mod.session_factory() as db:
        row = db.query(AuditLog).filter(AuditLog.action == "t.event").first()
        db.execute(update(AuditLog).where(AuditLog.id == row.id).values(chain_actor="someone-else"))
        db.commit()
    assert _verify(world)["status"] == "broken"


def test_user_deletion_does_not_break_the_chain(world: World):
    uid = world.ids["editor"]
    with sess_mod.session_factory() as db:
        audit.record_event(db, "t.by_user", workspace_id=world.ws, user_id=uid)
        db.commit()
        # What the FK's ON DELETE SET NULL does.
        db.execute(update(AuditLog).where(AuditLog.user_id == uid).values(user_id=None))
        db.commit()
    assert _verify(world)["status"] == "ok"


def test_deleted_middle_row_is_a_gap_but_old_rows_may_go(world: World):
    _events(world.ws, 6)
    with sess_mod.session_factory() as db:
        seqs = [r.chain_seq for r in db.query(AuditLog).filter(AuditLog.chain_scope == world.ws).order_by(AuditLog.chain_seq)]
        # Retention removes the oldest rows: still verifiable from the first one left.
        db.execute(delete(AuditLog).where(AuditLog.chain_scope == world.ws, AuditLog.chain_seq <= seqs[1]))
        db.commit()
    res = _verify(world)
    assert res["status"] == "ok" and res["verified_from_seq"] == seqs[2]
    with sess_mod.session_factory() as db:
        db.execute(delete(AuditLog).where(AuditLog.chain_scope == world.ws, AuditLog.chain_seq == seqs[4]))
        db.commit()
    res = _verify(world)
    assert res["status"] == "broken" and res["first_bad"]["reason"] == "gap" and res["first_bad"]["seq"] == seqs[5]


def test_rows_before_the_migration_are_counted_not_chained(world: World):
    with sess_mod.session_factory() as db:
        db.execute(
            insert(AuditLog.__table__).values(
                id="legacy-1", workspace_id=world.ws, action="old.event", method="POST", path="/old",
                created_at=datetime.now(UTC) - timedelta(days=400),
            )
        )
        db.commit()
    _events(world.ws, 1)
    res = _verify(world)
    assert res["status"] == "ok" and res["unchained_rows"] >= 1


def test_http_writes_are_chained(world: World):
    r = world.client.post(f"{API}/workspaces/{world.ws}/projects", json={"name": "Chained"}, headers=world.h("admin"))
    assert r.status_code in (200, 201)
    with sess_mod.session_factory() as db:
        mid = db.query(AuditLog).filter(AuditLog.method == "POST", AuditLog.path.like("%/projects")).all()
    assert mid and all(m.entry_hash and len(m.entry_hash) == 64 for m in mid)


def test_chain_verify_needs_a_privileged_role(world: World):
    for who in ("editor", "wsviewer", "outsider"):
        r = world.client.get(f"{API}/workspaces/{world.ws}/audit-chain/verify", headers=world.h(who))
        assert r.status_code == 403
    assert world.client.get(f"{API}/workspaces/{world.ws}/audit-chain/verify", headers=world.h("wsadmin")).status_code == 200
