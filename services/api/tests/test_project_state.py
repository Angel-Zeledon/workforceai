"""Personal project state: last place in each step, unsaved drafts (FLOWSTATE)."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _url(w: World, key: str = "") -> str:
    return f"/api/v1/projects/{w.project}/my-state" + (f"/{key}" if key else "")


def _put(w: World, who: str, key: str, value):
    return w.client.put(_url(w, key), json={"value": value}, headers=w.h(who))


def _get(w: World, who: str, key: str):
    return w.client.get(_url(w, key), headers=w.h(who))


def test_round_trip_replace_and_delete(world: World) -> None:
    empty = _get(world, "editor", "flow")
    assert empty.status_code == 200 and empty.json()["value"] is None
    r = _put(world, "editor", "flow", {"v": 1, "steps": {"data": {"url": "/x", "at": 1}}})
    assert r.status_code == 200, r.text
    assert r.json()["updated_at"]
    assert _put(world, "editor", "flow", {"v": 1}).status_code == 200
    assert _get(world, "editor", "flow").json()["value"] == {"v": 1}
    for _ in range(2):  # idempotent
        assert (
            world.client.delete(_url(world, "flow"), headers=world.h("editor")).status_code == 204
        )
    assert _get(world, "editor", "flow").json()["value"] is None


def test_state_is_private_per_user(world: World) -> None:
    _put(world, "editor", "flow", {"mine": True})
    assert _get(world, "owner", "flow").json()["value"] is None
    _put(world, "owner", "flow", {"mine": False})
    world.client.delete(_url(world, "flow"), headers=world.h("owner"))
    assert _get(world, "editor", "flow").json()["value"] == {"mine": True}


def test_every_reader_may_store_and_outsiders_get_404(world: World) -> None:
    for who in ("admin", "wsadmin", "owner", "editor", "viewer", "wsviewer"):
        assert _put(world, who, "flow", {"v": 1}).status_code == 200, who
    assert _put(world, "outsider", "flow", {"v": 1}).status_code == 404
    assert _get(world, "outsider", "flow").status_code == 404
    assert world.client.get(_url(world), headers=world.h("outsider")).status_code == 404
    assert world.client.delete(_url(world, "flow"), headers=world.h("outsider")).status_code == 404
    assert world.client.get(_url(world, "flow")).status_code == 401


def test_list_by_prefix(world: World) -> None:
    _put(world, "editor", "flow", {"v": 1})
    _put(world, "editor", "draft:fam-1:spec-1", {"n": 1})
    _put(world, "editor", "draft:fam-1:spec-2", {"n": 2})
    _put(world, "editor", "draft:fam-2:spec-3", {"n": 3})
    r = world.client.get(_url(world), params={"prefix": "draft:fam-1:"}, headers=world.h("editor"))
    assert sorted(i["key"] for i in r.json()["items"]) == [
        "draft:fam-1:spec-1",
        "draft:fam-1:spec-2",
    ]
    # LIKE wildcards in the prefix are literal.
    r = world.client.get(_url(world), params={"prefix": "%"}, headers=world.h("editor"))
    assert r.json()["items"] == []


@pytest.mark.parametrize("key", ["Flow", "a b", "draft:", "draft:a:b:c", "x" * 130])
def test_bad_keys(world: World, key: str) -> None:
    assert _put(world, "editor", key, {}).status_code == 422


def test_value_must_be_an_object_and_bounded(world: World) -> None:
    assert _put(world, "editor", "flow", [1]).status_code == 422
    big = _put(world, "editor", "flow", {"x": "a" * (256 * 1024)})
    assert big.status_code == 413
    assert big.json()["code"] == "project_state_too_large"


def test_oldest_drafts_make_room(world: World, monkeypatch) -> None:
    from pycaret_server.api import project_state

    monkeypatch.setattr(project_state, "MAX_STATE_KEYS", 3)
    _put(world, "editor", "flow", {"v": 1})
    for i in range(5):
        _put(world, "editor", f"draft:f:s{i}", {"i": i})
    keys = {
        i["key"] for i in world.client.get(_url(world), headers=world.h("editor")).json()["items"]
    }
    assert keys == {"flow", "draft:f:s2", "draft:f:s3", "draft:f:s4"}


def test_removed_with_the_project_and_the_account(world: World) -> None:
    from pycaret_server.db import Project, UserProjectState
    from pycaret_server.db import session as sess_mod

    _put(world, "editor", "flow", {"v": 1})
    _put(world, "owner", "flow", {"v": 1})
    with sess_mod.session_factory() as db:
        db.delete(db.get(Project, world.project))
        db.commit()
        assert db.query(UserProjectState).count() == 0


def test_account_deletion_removes_it(world: World) -> None:
    from pycaret_server.db import User, UserProjectState
    from pycaret_server.db import session as sess_mod

    _put(world, "editor", "flow", {"v": 1})
    me = world.client.get("/api/v1/auth/me", headers=world.h("editor")).json()
    r = world.client.request(
        "DELETE", "/api/v1/auth/me", json={"confirm_email": me["email"]}, headers=world.h("editor")
    )
    assert r.status_code == 204, r.text
    with sess_mod.session_factory() as db:
        assert db.query(UserProjectState).count() == 0
        assert db.get(User, me["id"]) is not None
