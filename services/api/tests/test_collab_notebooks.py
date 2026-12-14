"""collab-notebooks: the co-editing relay (rooms, ordering, presence, caps, reconnect, compaction),
snapshots, restore, cell comments, access and the route classification."""

from __future__ import annotations

import base64
import json

import pytest
from _project_world import World, client, make_world  # noqa: F401
from starlette.websockets import WebSocketDisconnect

API = "/api/v1"


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def settings(monkeypatch, **env) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_hub():
    from pycaret_server.collab.hub import hub

    hub.reset()
    yield
    hub.reset()


@pytest.fixture
def w(client, monkeypatch) -> World:  # noqa: F811
    world = make_world(client)
    settings(monkeypatch, PYCARET_COLLAB_ENABLED="true")
    return world


def new_nb(w: World) -> str:
    r = w.client.post(f"{API}/projects/{w.project}/notebooks", json={"name": "nb"}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def ticket(w: World, nid: str, who: str = "admin") -> dict:
    r = w.client.post(f"{API}/notebooks/{nid}/collab/ticket", headers=w.h(who))
    assert r.status_code == 200, r.text
    return r.json()


class Sock:
    """A connected socket that has said hello and read ``ready``."""

    def __init__(self, w: World, nid: str, who: str = "admin", since: int = 0, epoch: int | None = None, tkt=None):
        self.w, self.nid, self.who = w, nid, who
        t = tkt or ticket(w, nid, who)
        self.cm = w.client.websocket_connect(t["ws_path"])
        self.ws = self.cm.__enter__()
        self.ws.send_text(json.dumps({"t": "hello", "ticket": t["ticket"], "since": since, "epoch": epoch}))
        self.ready = self.recv()

    def send(self, **frame) -> None:
        self.ws.send_text(json.dumps(frame))

    def recv(self) -> dict:
        return json.loads(self.ws.receive_text())

    def close(self) -> None:
        self.cm.__exit__(None, None, None)

    def __enter__(self) -> Sock:
        return self

    def __exit__(self, *a) -> None:
        self.close()


# ------------------------------------------------------------------ status, ticket, access


def test_off_by_default_status_and_ticket(client, monkeypatch):  # noqa: F811
    world = make_world(client)
    nid = new_nb(world)
    st = world.client.get(f"{API}/notebooks/{nid}/collab/status", headers=world.h("admin")).json()
    assert st["enabled"] is False and st["role"] == "editor"
    r = world.client.post(f"{API}/notebooks/{nid}/collab/ticket", headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "collab_disabled"


def test_socket_refuses_when_disabled(client):  # noqa: F811
    world = make_world(client)
    nid = new_nb(world)
    with world.client.websocket_connect(f"{API}/notebooks/{nid}/collab/ws") as ws:
        frame = json.loads(ws.receive_text())
        assert frame["code"] == "collab_disabled" and frame["fatal"] is True


def test_roles_and_outsiders(w: World):
    nid = new_nb(w)
    assert ticket(w, nid, "editor")["role"] == "editor"
    assert ticket(w, nid, "viewer")["role"] == "viewer"
    r = w.client.post(f"{API}/notebooks/{nid}/collab/ticket", headers=w.h("outsider"))
    assert r.status_code in (403, 404)
    assert w.client.get(f"{API}/notebooks/{nid}/collab/status", headers=w.h("outsider")).status_code in (403, 404)


def test_resource_access_can_only_lower(w: World, monkeypatch):
    from pycaret_server.collab import access

    nid = new_nb(w)
    monkeypatch.setattr(access, "resource_level", lambda db, user, nb: access.VIEWER)
    assert ticket(w, nid, "editor")["role"] == "viewer"
    monkeypatch.setattr(access, "resource_level", lambda db, user, nb: None)
    assert ticket(w, nid, "editor")["role"] == "editor"  # no access list installed: project role decides
    monkeypatch.setattr(access, "project_level", lambda db, user, nb: access.VIEWER)
    monkeypatch.setattr(access, "resource_level", lambda db, user, nb: access.EDITOR)
    assert ticket(w, nid, "editor")["role"] == "viewer"  # a grant never raises a project viewer


# ------------------------------------------------------------------ the relay


def test_two_editors_share_ordered_updates_and_presence(w: World):
    nid = new_nb(w)
    with Sock(w, nid, "admin") as a:
        assert a.ready["seed"] is True and a.ready["you"]["role"] == "editor" and a.ready["seq"] == 0
        with Sock(w, nid, "editor") as b:
            assert b.ready["seed"] is False
            assert [p["user"]["name"] for p in b.ready["peers"]] == ["Admin"]
            assert a.recv()["t"] == "join"
            a.send(t="update", u=b64(b"one"))
            ack = a.recv()
            assert ack == {"t": "ack", "seq": 1}
            got = b.recv()
            assert got["t"] == "update" and got["seq"] == 1 and base64.b64decode(got["u"]) == b"one"
            b.send(t="update", u=b64(b"two"))
            assert b.recv()["t"] == "ack"
            assert a.recv()["seq"] == 2
            # presence carries the server's idea of who sent it, never the client's
            b.send(t="presence", p={"cell": "c1", "anchor": 3, "head": 5, "user": "someone-else"})
            pr = a.recv()
            assert pr["t"] == "presence" and pr["p"] == {"cell": "c1", "anchor": 3, "head": 5}
            assert pr["conn"] == b.ready["you"]["conn"]
    # a late joiner reads the stored log
    with Sock(w, nid, "admin") as c:
        assert [base64.b64decode(u["u"]) for u in c.ready["updates"]] == [b"one", b"two"]
        assert c.ready["seed"] is False and c.ready["seq"] == 2


def test_seed_goes_to_exactly_one_editor_and_passes_on(w: World):
    nid = new_nb(w)
    a = Sock(w, nid, "admin")
    with Sock(w, nid, "editor") as b:
        assert a.ready["seed"] is True and b.ready["seed"] is False
        a.close()  # the seeder left without seeding
        with Sock(w, nid, "wsadmin") as c:
            assert c.ready["seed"] is True


def test_viewer_reads_but_cannot_write(w: World):
    nid = new_nb(w)
    with Sock(w, nid, "admin") as a, Sock(w, nid, "viewer") as v:
        assert v.ready["you"]["role"] == "viewer" and v.ready["seed"] is False
        a.recv()  # join
        v.send(t="update", u=b64(b"nope"))
        err = v.recv()
        assert err["t"] == "error" and err["code"] == "collab_read_only" and err["fatal"] is False
        a.send(t="update", u=b64(b"yes"))
        assert a.recv()["seq"] == 1
        assert v.recv()["seq"] == 1  # the viewer still follows along
        v.send(t="presence", p={"cell": "c2"})
        assert a.recv()["t"] == "presence"  # viewers show up too


def test_bad_ticket_and_other_notebooks_ticket(w: World):
    nid, other = new_nb(w), new_nb(w)
    tk = ticket(w, other)
    with w.client.websocket_connect(f"{API}/notebooks/{nid}/collab/ws") as ws:
        ws.send_text(json.dumps({"t": "hello", "ticket": tk["ticket"]}))
        assert json.loads(ws.receive_text())["code"] == "collab_ticket_invalid"
    with w.client.websocket_connect(f"{API}/notebooks/{nid}/collab/ws") as ws:
        ws.send_text("not json")
        assert json.loads(ws.receive_text())["fatal"] is True


def test_bad_frames_do_not_kill_the_socket(w: World):
    nid = new_nb(w)
    with Sock(w, nid) as a:
        a.ws.send_text("{not json")
        assert a.recv()["code"] == "collab_bad_frame"
        a.send(t="update", u="***")
        assert a.recv()["code"] == "collab_bad_frame"
        a.send(t="ping")
        assert a.recv() == {"t": "pong"}


def test_reconnect_since_gets_only_what_is_missing(w: World):
    nid = new_nb(w)
    with Sock(w, nid) as a:
        for i in range(3):
            a.send(t="update", u=b64(f"u{i}".encode()))
            a.recv()
    with Sock(w, nid, since=2) as b:
        assert [u["seq"] for u in b.ready["updates"]] == [3]


def test_compaction_replaces_the_prefix_by_a_snapshot(w: World):
    nid = new_nb(w)
    with Sock(w, nid) as a:
        for i in range(4):
            a.send(t="update", u=b64(f"u{i}".encode()))
            a.recv()
        a.send(t="compact", upto=3, u=b64(b"STATE3"))
        a.send(t="ping")
        assert a.recv() == {"t": "pong"}
    with Sock(w, nid) as late:
        snap = late.ready["snapshot"]
        assert snap["seq"] == 3 and base64.b64decode(snap["u"]) == b"STATE3"
        assert [u["seq"] for u in late.ready["updates"]] == [4]
    with Sock(w, nid, since=3) as ok:  # already past the snapshot: no snapshot again
        assert ok.ready["snapshot"] is None and [u["seq"] for u in ok.ready["updates"]] == [4]
    from pycaret_server.collab import store
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        doc = store.get_doc(db, nid)
        assert store.log_length(db, doc) == 2
        assert store.compact(db, doc, upto=99, data=b"x", user_id=None) is False  # ahead of the head
        assert store.compact(db, doc, upto=1, data=b"x", user_id=None) is False  # behind the snapshot


def test_ack_hints_compaction_once(w: World, monkeypatch):
    settings(monkeypatch, PYCARET_COLLAB_COMPACT_AFTER="10")
    nid = new_nb(w)
    with Sock(w, nid) as a:
        hints = []
        for i in range(12):
            a.send(t="update", u=b64(b"x"))
            hints.append(bool(a.recv().get("compact")))
        assert hints.count(True) == 1 and hints.index(True) == 9


def test_update_larger_than_the_frame_cap_is_refused(w: World, monkeypatch):
    settings(monkeypatch, PYCARET_COLLAB_MAX_FRAME_BYTES="2048")
    nid = new_nb(w)
    with Sock(w, nid) as a:
        a.send(t="update", u=b64(b"x" * 4000))
        assert a.recv()["code"] == "collab_frame_too_large"


def test_document_size_cap(w: World, monkeypatch):
    from pycaret_server.collab import limits

    monkeypatch.setattr(limits, "max_doc_bytes", lambda db, ws: 100)
    nid = new_nb(w)
    with Sock(w, nid) as a:
        a.send(t="update", u=b64(b"x" * 60))
        assert a.recv()["t"] == "ack"
        a.send(t="update", u=b64(b"x" * 60))
        err = a.recv()
        assert err["code"] == "collab_doc_too_large" and err["fatal"] is False


def test_evaluation_cap_on_editors_demotes_extra_editors(w: World, monkeypatch):
    from pycaret_server.collab import limits

    real = limits.cap
    monkeypatch.setattr(limits, "cap", lambda db, ws, key: 1 if key == "max_collab_editors" else real(db, ws, key))
    nid = new_nb(w)
    with Sock(w, nid, "admin") as a, Sock(w, nid, "editor") as b:
        assert a.ready["you"]["role"] == "editor"
        assert b.ready["you"]["role"] == "viewer" and b.ready["you"]["capped"] is True


def test_evaluation_cap_on_live_documents(w: World, monkeypatch):
    from pycaret_server.collab import limits

    real = limits.cap
    monkeypatch.setattr(limits, "cap", lambda db, ws, key: 1 if key == "max_collab_docs" else real(db, ws, key))
    first, second = new_nb(w), new_nb(w)
    ticket(w, first)
    r = w.client.post(f"{API}/notebooks/{second}/collab/ticket", headers=w.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "collab_docs_limit"
    again = w.client.post(f"{API}/notebooks/{first}/collab/ticket", headers=w.h("admin"))
    assert again.status_code == 200  # the document that exists keeps working
    from pycaret_server.api.billing import _collab_usage
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        rows = {u.key: (u.current, u.max) for u in _collab_usage(db, w.ws, lambda attr: 1)}
    assert rows == {"collab_docs": (1, 1), "collab_comments": (0, 1)}


def test_room_full(w: World, monkeypatch):
    settings(monkeypatch, PYCARET_COLLAB_MAX_PEERS_PER_ROOM="1")
    nid = new_nb(w)
    with Sock(w, nid, "admin"):
        t = ticket(w, nid, "editor")
        with w.client.websocket_connect(t["ws_path"]) as ws:
            ws.send_text(json.dumps({"t": "hello", "ticket": t["ticket"]}))
            assert json.loads(ws.receive_text())["code"] == "collab_room_full"


def test_revoked_access_closes_the_socket(w: World, monkeypatch):
    settings(monkeypatch, PYCARET_COLLAB_RECHECK_SECONDS="5")
    from pycaret_server.collab import access
    from pycaret_server.collab import hub as hub_mod

    nid = new_nb(w)
    monkeypatch.setattr(hub_mod.asyncio, "sleep", _fast_sleep(hub_mod.asyncio.sleep))
    with Sock(w, nid, "editor") as e:
        monkeypatch.setattr(access, "level", lambda db, user, nb: None)
        frames = []
        with pytest.raises(WebSocketDisconnect):
            for _ in range(5):
                frames.append(e.recv())
        assert any(f.get("code") == "collab_access_revoked" for f in frames)


def _fast_sleep(real):
    async def sleep(seconds, *a, **k):
        return await real(0.01 if seconds >= 5 else seconds, *a, **k)

    return sleep


# ------------------------------------------------------------------ snapshots and restore


NB = {
    "nbformat": 4, "nbformat_minor": 5, "metadata": {},
    "cells": [{"cell_type": "code", "id": "c1", "metadata": {}, "outputs": [], "execution_count": None, "source": ["1+1"]}],
}


def test_snapshot_records_a_collab_version_and_dedups(w: World):
    nid = new_nb(w)
    r = w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": NB}, headers=w.h("admin"))
    assert r.status_code == 200 and r.json()["changed"] is True
    again = w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": NB}, headers=w.h("editor"))
    assert again.json()["changed"] is False and again.json()["version"] == r.json()["version"]
    vs = w.client.get(f"{API}/notebooks/{nid}/versions", headers=w.h("admin")).json()
    assert vs[0]["source"] == "collab"
    bad = w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": {"cells": 1}}, headers=w.h("admin"))
    assert bad.status_code == 422 and bad.json()["code"] == "collab_notebook_invalid"
    ro = w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": NB}, headers=w.h("viewer"))
    assert ro.status_code == 403 and ro.json()["code"] == "collab_read_only"


def test_saved_frame_reaches_the_room(w: World):
    nid = new_nb(w)
    with Sock(w, nid) as a:
        w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": NB}, headers=w.h("editor"))
        assert a.recv()["t"] == "saved"


def test_restore_resets_the_log_and_sends_everyone_back_to_start(w: World):
    nid = new_nb(w)
    v = w.client.post(f"{API}/notebooks/{nid}/collab/snapshot", json={"content": NB}, headers=w.h("admin")).json()["version"]
    with Sock(w, nid) as a:
        a.send(t="update", u=b64(b"junk"))
        a.recv()
        epoch0 = a.ready["epoch"]
        r = w.client.post(f"{API}/notebooks/{nid}/collab/restore", json={"version": v}, headers=w.h("admin"))
        assert r.status_code == 200 and r.json()["epoch"] == epoch0 + 1
        with pytest.raises(WebSocketDisconnect) as gone:
            a.recv()
        assert gone.value.code == 4205
    with Sock(w, nid, since=1, epoch=epoch0) as b:  # a client of the old epoch starts over
        assert b.ready["reset"] is True and b.ready["updates"] == [] and b.ready["seed"] is True
        assert b.ready["epoch"] == epoch0 + 1
    miss = w.client.post(f"{API}/notebooks/{nid}/collab/restore", json={"version": 99}, headers=w.h("admin"))
    assert miss.status_code == 404


# ------------------------------------------------------------------ comments


def comment(w, nid, who="admin", **kw):
    body = {"cell_id": "c1", "body": "check this", **kw}
    return w.client.post(f"{API}/notebooks/{nid}/collab/comments", json=body, headers=w.h(who))


def test_comment_threads_replies_resolve_and_delete(w: World):
    nid = new_nb(w)
    r = comment(w, nid, quote="df = load()\nmore")
    assert r.status_code == 201, r.text
    root = r.json()
    assert root["quote"] == "df = load()" and root["can_edit"] and root["resolved"] is False
    reply = comment(w, nid, "editor", parent_id=root["id"], cell_id="ignored", body="done")
    assert reply.status_code == 201 and reply.json()["cell_id"] == "c1" and reply.json()["parent_id"] == root["id"]
    nested = comment(w, nid, parent_id=reply.json()["id"])
    assert nested.status_code == 404 and nested.json()["code"] == "collab_comment_not_found"
    other = comment(w, nid, cell_id="c2", body="elsewhere").json()

    lst = w.client.get(f"{API}/notebooks/{nid}/collab/comments", headers=w.h("viewer")).json()
    assert lst["total"] == 3
    assert [c["id"] for c in w.client.get(f"{API}/notebooks/{nid}/collab/comments?cell_id=c2", headers=w.h("viewer")).json()["items"]] == [other["id"]]

    ed = w.client.patch(f"{API}/notebooks/{nid}/collab/comments/{root['id']}", json={"resolved": True}, headers=w.h("editor"))
    assert ed.status_code == 200 and ed.json()["resolved"] is True
    done = w.client.get(f"{API}/notebooks/{nid}/collab/comments?resolved=true", headers=w.h("admin")).json()
    assert {c["id"] for c in done["items"]} == {root["id"], reply.json()["id"]}  # replies follow their thread
    open_ = w.client.get(f"{API}/notebooks/{nid}/collab/comments?resolved=false", headers=w.h("admin")).json()
    assert [c["id"] for c in open_["items"]] == [other["id"]]
    on_reply = w.client.patch(f"{API}/notebooks/{nid}/collab/comments/{reply.json()['id']}", json={"resolved": True}, headers=w.h("admin"))
    assert on_reply.status_code == 409 and on_reply.json()["code"] == "collab_resolve_root_only"

    steal = w.client.patch(f"{API}/notebooks/{nid}/collab/comments/{root['id']}", json={"body": "mine"}, headers=w.h("editor"))
    assert steal.status_code == 403 and steal.json()["code"] == "collab_comment_not_yours"
    mine = w.client.patch(f"{API}/notebooks/{nid}/collab/comments/{root['id']}", json={"body": "edited"}, headers=w.h("admin"))
    assert mine.json()["body"] == "edited" and mine.json()["edited_at"]

    no = w.client.delete(f"{API}/notebooks/{nid}/collab/comments/{root['id']}", headers=w.h("editor"))
    assert no.status_code == 403
    assert w.client.delete(f"{API}/notebooks/{nid}/collab/comments/{root['id']}", headers=w.h("admin")).status_code == 204
    left = w.client.get(f"{API}/notebooks/{nid}/collab/comments", headers=w.h("admin")).json()
    assert [c["id"] for c in left["items"]] == [other["id"]]  # the reply went with its thread


def test_viewers_read_comments_but_cannot_write_them(w: World):
    nid = new_nb(w)
    ro = comment(w, nid, "viewer")
    assert ro.status_code == 403 and ro.json()["code"] == "collab_read_only"
    assert w.client.get(f"{API}/notebooks/{nid}/collab/comments", headers=w.h("viewer")).status_code == 200
    assert comment(w, nid, "outsider").status_code in (403, 404)


def test_comment_validation_and_mentions(w: World):
    nid = new_nb(w)
    assert comment(w, nid, body="   ").status_code in (422,)
    long = comment(w, nid, body="x" * 6000)
    assert long.status_code == 422 and long.json()["code"] == "collab_comment_too_long"
    m = comment(w, nid, body="@editor please look").json()
    assert [x["user_id"] for x in m["mentions"]] == [w.ids["editor"]]
    empty_patch = w.client.patch(f"{API}/notebooks/{nid}/collab/comments/{m['id']}", json={}, headers=w.h("admin"))
    assert empty_patch.status_code == 422 and empty_patch.json()["code"] == "collab_nothing_to_change"


def test_comments_evaluation_cap_and_usage(w: World, monkeypatch):
    from pycaret_server.collab import limits

    real = limits.cap
    monkeypatch.setattr(limits, "cap", lambda db, ws, key: 1 if key == "max_collab_comments" else real(db, ws, key))
    nid = new_nb(w)
    assert comment(w, nid).status_code == 201
    r = comment(w, nid)
    assert r.status_code == 402 and r.json()["code"] == "collab_comments_limit"
    assert r.json()["params"] == {"used": 1, "cap": 1}


def test_comment_change_reaches_the_room(w: World):
    nid = new_nb(w)
    with Sock(w, nid) as a:
        comment(w, nid, "editor")
        assert a.recv() == {"t": "comments", "cell": "c1"}


# ------------------------------------------------------------------ classification, schema


def test_routes_are_classified_and_tagged():
    from fastapi.routing import APIRoute

    from pycaret_server import authz
    from pycaret_server.app import create_app

    routes = [r for r in create_app().routes if isinstance(r, APIRoute) and "/collab/" in r.path]
    assert len(routes) >= 8
    for r in routes:
        assert "notebook-collab" in r.tags
        for m in r.methods - {"HEAD"}:
            perm, src = authz.classify(m, r.path, r.tags)
            assert src != "fallback"
            if m == "GET":
                assert authz.PERMISSIONS[perm] == "read"


def test_migration_matches_models():
    import importlib.util
    import pathlib

    from pycaret_server.collab import models

    path = next(pathlib.Path(models.__file__).parents[1].glob("migrations/versions/*0400a4b39118*.py"))
    spec = importlib.util.spec_from_file_location("m", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.down_revision == "c56ac0cde771"
    src = path.read_text()
    for t in (models.CollabDoc, models.CollabUpdate, models.CollabComment):
        assert f'"{t.__tablename__}"' in src
        for col in t.__table__.columns:
            assert f'"{col.name}"' in src, (t.__tablename__, col.name)
