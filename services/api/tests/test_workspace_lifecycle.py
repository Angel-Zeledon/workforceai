"""Workspace and project rename/delete, name clashes, stable listing order (polish G2)."""

from __future__ import annotations

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _ws(w: World, who: str, name: str, **extra):
    return w.client.post("/api/v1/workspaces", json={"name": name, **extra}, headers=w.h(who))


def test_other_tenants_name_does_not_conflict_or_leak(world: World) -> None:
    # "Default" is the admin's workspace; an outsider creating it must succeed.
    r = _ws(world, "outsider", "Default")
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Default (2)"
    # Someone who is a member of "Default" owns it as far as they are concerned.
    assert _ws(world, "wsviewer", "Default").status_code == 409
    _, hdr = add_user(None, "third@example.com", None)
    world.headers["third"] = hdr
    assert _ws(world, "third", "Default").json()["name"] == "Default (3)"


def test_own_duplicate_still_conflicts(world: World) -> None:
    assert _ws(world, "outsider", "Ventas").status_code == 201
    r = _ws(world, "outsider", "Ventas")
    assert r.status_code == 409
    assert r.json()["code"] == "workspace_name_already_exists"


def test_list_order_is_newest_first(world: World) -> None:
    _ws(world, "admin", "Second")
    _ws(world, "admin", "Third")
    names = [
        w["name"] for w in world.client.get("/api/v1/workspaces", headers=world.h("admin")).json()
    ]
    assert names == ["Third", "Second", "Default"]


def test_rename_workspace_admin_only(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}"
    r = world.client.patch(
        url, json={"name": "Renamed", "description": "d"}, headers=world.h("wsadmin")
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed" and r.json()["description"] == "d"
    # Omitted fields stay untouched.
    r = world.client.patch(url, json={"description": None}, headers=world.h("admin"))
    assert r.json()["name"] == "Renamed" and r.json()["description"] is None
    for who in ("editor", "wsviewer"):
        assert world.client.patch(url, json={"name": "X"}, headers=world.h(who)).status_code == 403
    assert (
        world.client.patch(url, json={"name": "X"}, headers=world.h("outsider")).status_code == 403
    )
    assert world.client.patch(url, json={"name": ""}, headers=world.h("admin")).status_code == 422


def test_rename_workspace_own_clash_409_other_clash_suffix(world: World) -> None:
    other = _ws(world, "wsadmin", "Mine").json()["id"]
    url = f"/api/v1/workspaces/{other}"
    r = world.client.patch(url, json={"name": "Default"}, headers=world.h("wsadmin"))
    # "Default" belongs to another workspace the caller is also a member of -> real clash.
    assert r.status_code == 409
    again = _ws(world, "outsider", "Solo").json()["id"]
    r = world.client.patch(
        f"/api/v1/workspaces/{again}", json={"name": "Mine"}, headers=world.h("outsider")
    )
    assert r.status_code == 200 and r.json()["name"] == "Mine (2)"


def test_delete_workspace_roles(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}"
    assert world.client.delete(url, headers=world.h("editor")).status_code == 403
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204
    assert world.client.get(url, headers=world.h("admin")).status_code == 404


def test_rename_project(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    r = world.client.patch(url, json={"name": "P2", "description": "x"}, headers=world.h("owner"))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "P2" and r.json()["description"] == "x"
    for who in ("editor", "viewer", "wsviewer"):
        assert world.client.patch(url, json={"name": "Z"}, headers=world.h(who)).status_code == 403
    assert (
        world.client.patch(url, json={"name": "Z"}, headers=world.h("outsider")).status_code == 404
    )
    # Clash inside the workspace.
    world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "Other"}, headers=world.h("admin")
    )
    r = world.client.patch(url, json={"name": "Other"}, headers=world.h("owner"))
    assert r.status_code == 409
    assert r.json()["code"] == "project_name_already_exists"
    # Renaming to its own name is a no-op, not a clash.
    assert world.client.patch(url, json={"name": "P2"}, headers=world.h("owner")).status_code == 200


def test_delete_project_owner_only(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    assert world.client.delete(url, headers=world.h("editor")).status_code == 403
    assert world.client.delete(url, headers=world.h("owner")).status_code == 204


def test_projects_list_order_newest_first(world: World) -> None:
    base = f"/api/v1/workspaces/{world.ws}/projects"
    world.client.post(base, json={"name": "Later"}, headers=world.h("admin"))
    names = [p["name"] for p in world.client.get(base, headers=world.h("admin")).json()]
    assert names == ["Later", "P"]
