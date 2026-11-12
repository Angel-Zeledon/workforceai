"""Project roles (Studio v2 Task 27): every permission edge.

Roles in the shared world (see ``_project_world``): ``admin`` (superuser),
``wsadmin`` (workspace admin), ``owner`` / ``editor`` / ``viewer`` (project
roles of plain workspace members), ``wsviewer`` (workspace viewer, no
grant) and ``outsider`` (no membership).
"""

from __future__ import annotations

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

READERS = ("admin", "wsadmin", "owner", "editor", "viewer", "wsviewer")
EDITORS = ("admin", "wsadmin", "owner", "editor")
EVERYONE = (*READERS, "outsider")


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


# ------------------------------------------------------------------ access


EXPECTED_ROLES = {
    "admin": "owner",
    "wsadmin": "owner",
    "owner": "owner",
    "editor": "editor",
    "viewer": "viewer",
    "wsviewer": "viewer",
}


def test_access_reports_effective_role(world: World) -> None:
    for who, role in EXPECTED_ROLES.items():
        r = world.client.get(f"/api/v1/projects/{world.project}/access", headers=world.h(who))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["role"] == role, who
        assert body["can_edit"] == (role in ("editor", "owner")), who
        assert body["can_manage"] == (role == "owner"), who
        assert body["default_role"] == "editor"


def test_outsider_gets_404_not_403(world: World) -> None:
    r = world.client.get(f"/api/v1/projects/{world.project}/access", headers=world.h("outsider"))
    assert r.status_code == 404


# ------------------------------------------------------------------ reads


READ_ROUTES = [
    "/api/v1/workspaces/{ws}/projects/{project}",
    "/api/v1/projects/{project}/experiments",
    "/api/v1/projects/{project}/experiments/{experiment}",
    "/api/v1/experiments/{experiment}/runs",
    "/api/v1/experiments/{experiment}/trials",
    "/api/v1/runs/{run}",
    "/api/v1/runs/{run}/trials",
    "/api/v1/runs/{run}/events",
    "/api/v1/trials/{trial}",
    "/api/v1/projects/{project}/pipeline-specs",
    "/api/v1/pipeline-specs/{spec}",
    "/api/v1/projects/{project}/analyses",
    "/api/v1/projects/{project}/notebooks",
    "/api/v1/projects/{project}/members",
    "/api/v1/experiments/{experiment}/comments",
    "/api/v1/runs/{run}/comments",
    "/api/v1/pipeline-specs/{spec}/comments",
]


def _fmt(w: World, path: str) -> str:
    return path.format(
        ws=w.ws,
        project=w.project,
        experiment=w.experiment,
        run=w.run,
        trial=w.trial,
        spec=w.spec,
    )


def test_read_routes_matrix(world: World) -> None:
    for path in READ_ROUTES:
        for who in EVERYONE:
            r = world.client.get(_fmt(world, path), headers=world.h(who))
            assert r.status_code == (200 if who in READERS else 404), (path, who, r.status_code)


def test_project_list_includes_my_role(world: World) -> None:
    r = world.client.get(f"/api/v1/workspaces/{world.ws}/projects", headers=world.h("viewer"))
    assert r.status_code == 200
    [p] = r.json()
    assert p["id"] == world.project
    assert p["my_role"] == "viewer"


# ------------------------------------------------------------------ writes


def _write_calls(w: World, who: str) -> list[tuple[str, str, dict]]:
    return [
        (
            "post",
            f"/api/v1/projects/{w.project}/experiments",
            {"name": f"E-{who}", "task": "classification", "target": "y"},
        ),
        ("patch", f"/api/v1/trials/{w.trial}", {"name": "renamed"}),
        ("patch", f"/api/v1/runs/{w.run}/trials/{w.trial}", {"notes": "n"}),
        ("post", f"/api/v1/projects/{w.project}/notebooks", {"name": "nb"}),
        ("post", f"/api/v1/experiments/{w.experiment}/comments", {"body": "hi"}),
    ]


def test_write_routes_matrix(world: World) -> None:
    for who in EVERYONE:
        for method, path, body in _write_calls(world, who):
            r = getattr(world.client, method)(path, json=body, headers=world.h(who))
            if who in EDITORS:
                assert r.status_code in (200, 201), (who, path, r.text)
            elif who in READERS:
                assert r.status_code == 403, (who, path, r.status_code)
            else:
                assert r.status_code == 404, (who, path, r.status_code)


def test_spec_edit_needs_editor(world: World) -> None:
    for who in EVERYONE:
        r = world.client.patch(
            f"/api/v1/pipeline-specs/{world.spec}",
            json={"name": f"S-{who}"},
            headers=world.h(who),
        )
        expected = 201 if who in EDITORS else 403 if who in READERS else 404
        assert r.status_code == expected, (who, r.text)


def test_cannot_delete_spec_or_experiment_without_editor(world: World) -> None:
    for who in ("viewer", "wsviewer", "outsider"):
        expected = 404 if who == "outsider" else 403
        r = world.client.delete(f"/api/v1/pipeline-specs/{world.spec}", headers=world.h(who))
        assert r.status_code == expected, who
        r = world.client.delete(
            f"/api/v1/projects/{world.project}/experiments/{world.experiment}",
            headers=world.h(who),
        )
        assert r.status_code == expected, who


def test_editor_can_delete_experiment(world: World) -> None:
    r = world.client.delete(
        f"/api/v1/projects/{world.project}/experiments/{world.experiment}",
        headers=world.h("editor"),
    )
    assert r.status_code == 204


def test_delete_project_needs_owner(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    for who in ("editor", "viewer", "wsviewer"):
        assert world.client.delete(url, headers=world.h(who)).status_code == 403, who
    # Outsiders are not even members of the workspace.
    assert world.client.delete(url, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.delete(url, headers=world.h("owner")).status_code == 204


def test_workspace_admin_can_delete_project(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    assert world.client.delete(url, headers=world.h("wsadmin")).status_code == 204


def test_promote_run_needs_editor(world: World) -> None:
    r = world.client.post(f"/api/v1/runs/{world.run}/promote", json={}, headers=world.h("viewer"))
    assert r.status_code == 403
    r = world.client.post(f"/api/v1/runs/{world.run}/promote", json={}, headers=world.h("outsider"))
    assert r.status_code == 404


# ------------------------------------------------------------------ project creation


def test_creator_becomes_owner(world: World) -> None:
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "Mine"}, headers=world.h("editor")
    )
    assert r.status_code == 201, r.text
    assert r.json()["my_role"] == "owner"
    pid = r.json()["id"]
    members = world.client.get(f"/api/v1/projects/{pid}/members", headers=world.h("editor"))
    me = next(m for m in members.json()["items"] if m["user_id"] == world.ids["editor"])
    assert me["explicit_role"] == "owner"
    assert me["source"] == "explicit"


def test_workspace_viewer_cannot_create_project(world: World) -> None:
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "X"}, headers=world.h("wsviewer")
    )
    assert r.status_code == 403


# ------------------------------------------------------------------ members API


def test_members_list_shapes(world: World) -> None:
    r = world.client.get(f"/api/v1/projects/{world.project}/members", headers=world.h("viewer"))
    assert r.status_code == 200
    body = r.json()
    assert body["default_role"] == "editor"
    by_email = {m["email"]: m for m in body["items"]}
    assert "outsider@example.com" not in by_email
    assert by_email["admin@example.com"]["source"] == "workspace_admin"
    assert by_email["admin@example.com"]["role"] == "owner"
    assert by_email["wsadmin@example.com"]["role"] == "owner"
    assert by_email["owner@example.com"]["explicit_role"] == "owner"
    assert by_email["editor@example.com"]["source"] == "default"
    assert by_email["editor@example.com"]["role"] == "editor"
    assert by_email["viewer@example.com"]["role"] == "viewer"
    assert by_email["wsviewer@example.com"]["role"] == "viewer"
    assert by_email["editor@example.com"]["handle"] == "editor"


def test_non_owner_cannot_manage_roles(world: World) -> None:
    base = f"/api/v1/projects/{world.project}/members"
    for who in ("editor", "viewer", "wsviewer"):
        r = world.client.post(
            base, json={"user_id": world.ids["editor"], "role": "viewer"}, headers=world.h(who)
        )
        assert r.status_code == 403, who
        r = world.client.patch(
            f"{base}/{world.ids['viewer']}", json={"role": "editor"}, headers=world.h(who)
        )
        assert r.status_code == 403, who
        r = world.client.delete(f"{base}/{world.ids['viewer']}", headers=world.h(who))
        assert r.status_code == 403, who


def test_outsider_cannot_manage_roles(world: World) -> None:
    r = world.client.post(
        f"/api/v1/projects/{world.project}/members",
        json={"user_id": world.ids["outsider"], "role": "editor"},
        headers=world.h("outsider"),
    )
    assert r.status_code == 404


@pytest.mark.parametrize("who", ["owner", "wsadmin"])
def test_owner_grant_change_and_remove(world: World, who: str) -> None:
    base = f"/api/v1/projects/{world.project}/members"
    target = world.ids["editor"]
    r = world.client.post(base, json={"user_id": target, "role": "viewer"}, headers=world.h(who))
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "viewer"
    # The demotion bites immediately.
    r = world.client.post(
        f"/api/v1/projects/{world.project}/experiments",
        json={"name": "E3", "task": "classification", "target": "y"},
        headers=world.h("editor"),
    )
    assert r.status_code == 403
    # Duplicate grant -> 409.
    r = world.client.post(base, json={"user_id": target, "role": "owner"}, headers=world.h(who))
    assert r.status_code == 409
    r = world.client.patch(f"{base}/{target}", json={"role": "owner"}, headers=world.h(who))
    assert r.status_code == 200
    assert r.json()["role"] == "owner"
    access = world.client.get(f"/api/v1/projects/{world.project}/access", headers=world.h("editor"))
    assert access.json()["can_manage"] is True
    r = world.client.delete(f"{base}/{target}", headers=world.h(who))
    assert r.status_code == 204
    access = world.client.get(f"/api/v1/projects/{world.project}/access", headers=world.h("editor"))
    assert access.json()["role"] == "editor"  # back to the default


def test_cannot_grant_to_non_member_or_admin(world: World) -> None:
    base = f"/api/v1/projects/{world.project}/members"
    r = world.client.post(
        base, json={"user_id": world.ids["outsider"], "role": "editor"}, headers=world.h("owner")
    )
    assert r.status_code == 404
    r = world.client.post(
        base, json={"user_id": world.ids["wsadmin"], "role": "viewer"}, headers=world.h("owner")
    )
    assert r.status_code == 400
    r = world.client.post(
        base, json={"user_id": world.ids["admin"], "role": "viewer"}, headers=world.h("owner")
    )
    assert r.status_code == 400


def test_invalid_role_rejected(world: World) -> None:
    r = world.client.post(
        f"/api/v1/projects/{world.project}/members",
        json={"user_id": world.ids["editor"], "role": "superuser"},
        headers=world.h("owner"),
    )
    assert r.status_code == 422


def test_patch_or_delete_missing_grant_is_404(world: World) -> None:
    base = f"/api/v1/projects/{world.project}/members/{world.ids['editor']}"
    assert (
        world.client.patch(base, json={"role": "viewer"}, headers=world.h("owner")).status_code
        == 404
    )
    assert world.client.delete(base, headers=world.h("owner")).status_code == 404


def test_explicit_grant_lifts_workspace_viewer(world: World) -> None:
    r = world.client.post(
        f"/api/v1/projects/{world.project}/members",
        json={"user_id": world.ids["wsviewer"], "role": "editor"},
        headers=world.h("owner"),
    )
    assert r.status_code == 201
    r = world.client.patch(
        f"/api/v1/trials/{world.trial}", json={"name": "x"}, headers=world.h("wsviewer")
    )
    assert r.status_code == 200


def test_grant_without_workspace_membership_grants_nothing(world: World) -> None:
    # A stale ProjectMember row for someone who is not a workspace member.
    from pycaret_server.db import ProjectMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.add(ProjectMember(project_id=world.project, user_id=world.ids["outsider"], role="owner"))
        db.commit()
    r = world.client.get(f"/api/v1/projects/{world.project}/access", headers=world.h("outsider"))
    assert r.status_code == 404


def test_removing_workspace_member_drops_project_roles(world: World) -> None:
    r = world.client.delete(
        f"/api/v1/workspaces/{world.ws}/members/{world.ids['viewer']}", headers=world.h("admin")
    )
    assert r.status_code == 204, r.text
    from pycaret_server.db import ProjectMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        rows = db.query(ProjectMember).filter(ProjectMember.user_id == world.ids["viewer"]).all()
        assert rows == []


def test_deleting_project_removes_grants(world: World) -> None:
    r = world.client.delete(
        f"/api/v1/workspaces/{world.ws}/projects/{world.project}", headers=world.h("owner")
    )
    assert r.status_code == 204
    from pycaret_server.db import ProjectMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.query(ProjectMember).filter_by(project_id=world.project).count() == 0


# ------------------------------------------------------------------ default role settings


@pytest.fixture
def private_world(client, monkeypatch) -> World:  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    return make_world(client)


def test_default_none_hides_projects_without_grant(private_world: World) -> None:
    w = private_world
    # ``editor`` has no grant: the project is invisible.
    r = w.client.get(f"/api/v1/workspaces/{w.ws}/projects", headers=w.h("editor"))
    assert r.status_code == 200
    assert r.json() == []
    r = w.client.get(f"/api/v1/projects/{w.project}/experiments", headers=w.h("editor"))
    assert r.status_code == 404
    r = w.client.get(f"/api/v1/runs/{w.run}", headers=w.h("wsviewer"))
    assert r.status_code == 404
    # Explicit grants and admins still see it.
    for who in ("viewer", "owner", "wsadmin"):
        r = w.client.get(f"/api/v1/workspaces/{w.ws}/projects", headers=w.h(who))
        assert [p["id"] for p in r.json()] == [w.project], who
    members = w.client.get(f"/api/v1/projects/{w.project}/members", headers=w.h("owner")).json()
    by_email = {m["email"]: m for m in members["items"]}
    assert members["default_role"] == "none"
    assert by_email["editor@example.com"]["role"] is None


def test_default_viewer_makes_members_read_only(client, monkeypatch) -> None:  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "viewer")
    get_settings.cache_clear()
    w = make_world(client)
    r = w.client.get(f"/api/v1/projects/{w.project}/access", headers=w.h("editor"))
    assert r.json()["role"] == "viewer"
    r = w.client.patch(f"/api/v1/trials/{w.trial}", json={"name": "x"}, headers=w.h("editor"))
    assert r.status_code == 403


def test_extra_member_added_later_gets_default(world: World) -> None:
    uid, hdr = add_user(world.ws, "late@example.com", "data_scientist")
    r = world.client.get(f"/api/v1/projects/{world.project}/access", headers=hdr)
    assert r.json()["role"] == "editor"
    assert uid
