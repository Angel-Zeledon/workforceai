"""Comments on experiments, pipeline specs and runs (Studio v2 Task 27)."""

from __future__ import annotations

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _thread(w: World, target: str) -> str:
    return {
        "experiment": f"/api/v1/experiments/{w.experiment}/comments",
        "run": f"/api/v1/runs/{w.run}/comments",
        "spec": f"/api/v1/pipeline-specs/{w.spec}/comments",
    }[target]


def _post(w: World, who: str, body: str, target: str = "experiment"):
    return w.client.post(_thread(w, target), json={"body": body}, headers=w.h(who))


def test_post_and_list_on_every_target(world: World) -> None:
    for target in ("experiment", "run", "spec"):
        r = _post(world, "editor", "**Looks good**", target)
        assert r.status_code == 201, r.text
        c = r.json()
        assert c["body"] == "**Looks good**"
        assert c["author"]["email"] == "editor@example.com"
        assert c["project_id"] == world.project
        assert c["target_type"] == {"spec": "pipeline_spec"}.get(target, target)
        assert c["can_edit"] is True and c["can_delete"] is True
        assert c["edited_at"] is None
        listed = world.client.get(_thread(world, target), headers=world.h("viewer")).json()
        assert listed["total"] == 1
        [item] = listed["items"]
        assert item["id"] == c["id"]
        # Not the author: no edit, no delete.
        assert item["can_edit"] is False and item["can_delete"] is False


def test_threads_are_separate(world: World) -> None:
    _post(world, "editor", "on experiment", "experiment")
    _post(world, "editor", "on run", "run")
    assert world.client.get(_thread(world, "run"), headers=world.h("editor")).json()["total"] == 1
    exp = world.client.get(_thread(world, "experiment"), headers=world.h("editor")).json()
    assert [c["body"] for c in exp["items"]] == ["on experiment"]


def test_viewers_read_but_cannot_post(world: World) -> None:
    for who in ("viewer", "wsviewer"):
        for target in ("experiment", "run", "spec"):
            assert _post(world, who, "nope", target).status_code == 403, (who, target)
            r = world.client.get(_thread(world, target), headers=world.h(who))
            assert r.status_code == 200, (who, target)


def test_outsider_gets_404(world: World) -> None:
    assert _post(world, "outsider", "x").status_code == 404
    r = world.client.get(_thread(world, "run"), headers=world.h("outsider"))
    assert r.status_code == 404
    cid = _post(world, "editor", "x").json()["id"]
    r = world.client.patch(
        f"/api/v1/comments/{cid}", json={"body": "y"}, headers=world.h("outsider")
    )
    assert r.status_code == 404
    r = world.client.delete(f"/api/v1/comments/{cid}", headers=world.h("outsider"))
    assert r.status_code == 404


def test_invalid_bodies_rejected(world: World) -> None:
    for body in ("", "   \n  ", "x" * 10_001):
        assert _post(world, "editor", body).status_code == 422
    cid = _post(world, "editor", "ok").json()["id"]
    r = world.client.patch(
        f"/api/v1/comments/{cid}", json={"body": "  "}, headers=world.h("editor")
    )
    assert r.status_code == 422


def test_unknown_target_404(world: World) -> None:
    r = world.client.post(
        "/api/v1/runs/does-not-exist/comments", json={"body": "x"}, headers=world.h("admin")
    )
    assert r.status_code == 404


# ------------------------------------------------------------------ edit / delete


def test_author_edits(world: World) -> None:
    cid = _post(world, "editor", "first").json()["id"]
    r = world.client.patch(
        f"/api/v1/comments/{cid}", json={"body": "second"}, headers=world.h("editor")
    )
    assert r.status_code == 200
    assert r.json()["body"] == "second"
    assert r.json()["edited_at"] is not None


def test_only_author_edits(world: World) -> None:
    cid = _post(world, "editor", "mine").json()["id"]
    for who in ("owner", "wsadmin", "admin", "viewer"):
        r = world.client.patch(
            f"/api/v1/comments/{cid}", json={"body": "hijack"}, headers=world.h(who)
        )
        assert r.status_code == 403, who


def test_author_demoted_to_viewer_cannot_edit_but_can_delete(world: World) -> None:
    cid = _post(world, "editor", "mine").json()["id"]
    world.client.post(
        f"/api/v1/projects/{world.project}/members",
        json={"user_id": world.ids["editor"], "role": "viewer"},
        headers=world.h("owner"),
    )
    r = world.client.patch(f"/api/v1/comments/{cid}", json={"body": "x"}, headers=world.h("editor"))
    assert r.status_code == 403
    listed = world.client.get(_thread(world, "experiment"), headers=world.h("editor")).json()
    assert listed["items"][0]["can_edit"] is False
    assert listed["items"][0]["can_delete"] is True
    r = world.client.delete(f"/api/v1/comments/{cid}", headers=world.h("editor"))
    assert r.status_code == 204


def test_author_deletes(world: World) -> None:
    cid = _post(world, "editor", "bye").json()["id"]
    assert (
        world.client.delete(f"/api/v1/comments/{cid}", headers=world.h("editor")).status_code == 204
    )
    assert (
        world.client.get(_thread(world, "experiment"), headers=world.h("editor")).json()["total"]
        == 0
    )


def test_non_author_non_admin_cannot_delete(world: World) -> None:
    cid = _post(world, "editor", "keep").json()["id"]
    for who in ("owner", "viewer"):
        r = world.client.delete(f"/api/v1/comments/{cid}", headers=world.h(who))
        assert r.status_code == 403, who


def test_workspace_admin_moderates(world: World) -> None:
    for who in ("wsadmin", "admin"):
        cid = _post(world, "editor", "spam").json()["id"]
        listed = world.client.get(_thread(world, "experiment"), headers=world.h(who)).json()
        assert listed["items"][0]["can_delete"] is True
        assert listed["items"][0]["can_edit"] is False
        r = world.client.delete(f"/api/v1/comments/{cid}", headers=world.h(who))
        assert r.status_code == 204, who


def test_missing_comment_404(world: World) -> None:
    r = world.client.patch("/api/v1/comments/nope", json={"body": "x"}, headers=world.h("admin"))
    assert r.status_code == 404
    assert world.client.delete("/api/v1/comments/nope", headers=world.h("admin")).status_code == 404


# ------------------------------------------------------------------ mentions


def test_mentions_resolve_members_with_access(world: World) -> None:
    r = _post(world, "editor", "cc @viewer and @owner@example.com, also @viewer again")
    assert r.status_code == 201
    mentions = r.json()["mentions"]
    assert [m["user_id"] for m in mentions] == [world.ids["viewer"], world.ids["owner"]]
    assert mentions[0]["handle"] == "viewer"


def test_mentions_ignore_outsiders_unknowns_and_emails(world: World) -> None:
    r = _post(world, "editor", "ping @outsider @nobody, mail bob@viewer.com or editor@example.com")
    assert r.json()["mentions"] == []


def test_mention_trailing_punctuation(world: World) -> None:
    r = _post(world, "editor", "Thanks @owner.")
    assert [m["user_id"] for m in r.json()["mentions"]] == [world.ids["owner"]]


def test_mentions_skip_members_without_access_when_private(client, monkeypatch) -> None:  # noqa: F811
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    get_settings.cache_clear()
    w = make_world(client)
    # ``editor`` has no grant on a private project: not mentionable.
    r = w.client.post(
        f"/api/v1/experiments/{w.experiment}/comments",
        json={"body": "@editor @viewer"},
        headers=w.h("owner"),
    )
    assert r.status_code == 201
    assert [m["user_id"] for m in r.json()["mentions"]] == [w.ids["viewer"]]


def test_shared_local_part_needs_full_email(world: World) -> None:
    add_user(world.ws, "editor@other.org", "member")
    members = world.client.get(
        f"/api/v1/projects/{world.project}/members", headers=world.h("editor")
    ).json()["items"]
    handles = {m["email"]: m["handle"] for m in members}
    assert handles["editor@example.com"] == "editor@example.com"
    assert handles["editor@other.org"] == "editor@other.org"
    r = _post(world, "owner", "@editor@other.org please check")
    assert len(r.json()["mentions"]) == 1
    assert r.json()["mentions"][0]["handle"] == "editor@other.org"


def test_edit_recomputes_mentions(world: World) -> None:
    cid = _post(world, "editor", "@viewer").json()["id"]
    r = world.client.patch(
        f"/api/v1/comments/{cid}", json={"body": "@owner instead"}, headers=world.h("editor")
    )
    assert [m["user_id"] for m in r.json()["mentions"]] == [world.ids["owner"]]


# ------------------------------------------------------------------ lifecycle


def test_spec_thread_survives_new_versions(world: World) -> None:
    _post(world, "editor", "on v1", "spec")
    r = world.client.patch(
        f"/api/v1/pipeline-specs/{world.spec}", json={"name": "S v2"}, headers=world.h("editor")
    )
    assert r.status_code == 201, r.text
    new_id = r.json()["id"]
    assert new_id != world.spec
    thread = world.client.get(
        f"/api/v1/pipeline-specs/{new_id}/comments", headers=world.h("editor")
    ).json()
    assert [c["body"] for c in thread["items"]] == ["on v1"]


def test_deleting_experiment_removes_its_threads(world: World) -> None:
    _post(world, "editor", "e", "experiment")
    _post(world, "editor", "r", "run")
    r = world.client.delete(
        f"/api/v1/projects/{world.project}/experiments/{world.experiment}",
        headers=world.h("editor"),
    )
    assert r.status_code == 204
    from pycaret_server.db import Comment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.query(Comment).count() == 0


def test_deleting_project_removes_comments(world: World) -> None:
    _post(world, "editor", "e", "experiment")
    r = world.client.delete(
        f"/api/v1/workspaces/{world.ws}/projects/{world.project}", headers=world.h("owner")
    )
    assert r.status_code == 204
    from pycaret_server.db import Comment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.query(Comment).count() == 0


def test_pagination(world: World) -> None:
    for i in range(3):
        _post(world, "editor", f"c{i}")
    r = world.client.get(
        _thread(world, "experiment") + "?limit=2&offset=1", headers=world.h("editor")
    ).json()
    assert r["total"] == 3
    assert [c["body"] for c in r["items"]] == ["c1", "c2"]
