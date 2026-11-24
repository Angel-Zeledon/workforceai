"""Workspace-bound API keys act inside their workspace and nowhere else."""

from __future__ import annotations

import re

import pytest
from _project_world import World, client, make_world  # noqa: F401

API = "/api/v1"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _mint(w: World, who: str, workspace_id: str | None, scopes=("read", "write", "predict")):
    r = w.client.post(
        f"{API}/auth/api-keys",
        headers=w.h(who),
        json={"name": "k", "scopes": list(scopes), "workspace_id": workspace_id},
    )
    assert r.status_code == 201, r.text
    assert r.json()["workspace_id"] == workspace_id
    return {"X-API-Key": r.json()["token"]}


def _second_workspace(w: World, who: str) -> str:
    r = w.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=w.h(who))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _fill(w: World) -> dict[str, str]:
    """Rows in the first workspace, one per path parameter worth attacking."""
    from pycaret_server.db import (
        DataSource,
        Deployment,
        Notebook,
        NotebookSession,
        Pipeline,
        PipelineSpec,
        RegisteredModel,
        RegisteredModelVersion,
        Secret,
    )

    with _session() as db:
        pipe = Pipeline(
            workspace_id=w.ws, name="m", stored_path="file:///x.pkl", created_by=w.ids["admin"]
        )
        model = RegisteredModel(workspace_id=w.ws, name="m", created_by=w.ids["admin"])
        source = DataSource(
            workspace_id=w.ws, name="d", kind="csv_upload", config={}, created_by=w.ids["admin"]
        )
        secret = Secret(workspace_id=w.ws, name="s", value_encrypted="x", created_by=w.ids["admin"])
        db.add_all([pipe, model, source, secret])
        db.flush()
        version = RegisteredModelVersion(
            registered_model_id=model.id, version=1, stored_path="file:///x.pkl", status="staging"
        )
        dep = Deployment(
            workspace_id=w.ws,
            pipeline_id=pipe.id,
            endpoint_slug="first-dep",
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add_all([version, dep])
        db.flush()
        book = Notebook(
            workspace_id=w.ws, project_id=w.project, name="n", created_by=w.ids["admin"]
        )
        db.add(book)
        db.flush()
        nb = NotebookSession(
            workspace_id=w.ws, notebook_id=book.id, user_id=w.ids["admin"], status="stopped"
        )
        db.add(nb)
        db.commit()
        family = db.get(PipelineSpec, w.spec).family_id
        return {
            "family_id": family,
            "workspace_id": w.ws,
            "project_id": w.project,
            "experiment_id": w.experiment,
            "spec_id": w.spec,
            "run_id": w.run,
            "trial_id": w.trial,
            "pipeline_id": pipe.id,
            "model_id": model.id,
            "version_id": version.id,
            "deployment_id": dep.id,
            "deployment_ref": dep.id,
            "endpoint_slug": "first-dep",
            "model_name": "m",
            "data_source_id": source.id,
            "secret_id": secret.id,
            "notebook_id": book.id,
            "session_id": nb.id,
            "user_id": w.ids["admin"],
        }


def test_bound_key_lists_only_its_workspace(world: World) -> None:
    other = _second_workspace(world, "admin")
    key = _mint(world, "admin", other)
    assert [x["id"] for x in world.client.get(f"{API}/workspaces", headers=key).json()] == [other]
    assert world.client.get(f"{API}/workspaces/{other}/projects", headers=key).status_code == 200
    made = world.client.post(f"{API}/workspaces/{other}/projects", json={"name": "Q"}, headers=key)
    assert made.status_code == 201, made.text
    # The same user's unbound key still reaches both.
    free = _mint(world, "admin", None)
    got = {x["id"] for x in world.client.get(f"{API}/workspaces", headers=free).json()}
    assert got == {other, world.ws}


def test_bound_key_reaches_nothing_of_another_workspace(world: World) -> None:
    """Every route with a path parameter, aimed at the other workspace's ids."""
    ids = _fill(world)
    other = _second_workspace(world, "admin")
    bound = _mint(world, "admin", other)
    free = _mint(world, "admin", None)

    leaks: list[str] = []
    reached_by_free = 0
    for route in world.client.app.routes:
        path = getattr(route, "path", "")
        params = re.findall(r"{(\w+)}", path)
        if not path.startswith(API) or not params or not hasattr(route, "methods"):
            continue
        if path.startswith((f"{API}/auth/", f"{API}/admin/", f"{API}/academy", f"{API}/public")):
            continue
        url = re.sub(r"{(\w+)}", lambda m: ids.get(m.group(1), "missing"), path)
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            body = {"json": {"rows": [{"x": 1}]}} if method in ("POST", "PUT", "PATCH") else {}
            r = world.client.request(method, url, headers=bound, **body)
            # A filtered-to-nothing list is as good as a refusal.
            hidden = method == "GET" and r.content == b"[]"
            if r.status_code >= 500 or (r.status_code < 400 and not hidden):
                leaks.append(f"{method} {path} -> {r.status_code}")
            if method == "GET":
                try:
                    free_code = world.client.get(url, headers=free).status_code
                except Exception:  # noqa: BLE001 - a fake artifact path; not under test
                    continue
                reached_by_free += free_code == 200
    assert leaks == []
    # The sweep proves something only if the same ids are reachable when unbound.
    assert reached_by_free > 25


def test_bound_key_cannot_touch_the_account(world: World) -> None:
    other = _second_workspace(world, "admin")
    key = _mint(world, "admin", other)
    c = world.client
    assert c.get(f"{API}/auth/me", headers=key).status_code == 200
    for method, path in (
        ("GET", "/auth/api-keys"),
        ("DELETE", "/auth/api-keys/x"),
        ("POST", "/workspaces"),
        ("PUT", "/auth/me/notifications"),
    ):
        r = c.request(method, f"{API}{path}", headers=key, json={"name": "n"})
        assert r.status_code == 403, (path, r.text)
        assert r.json()["code"] == "api_key_limited_to_one_workspace"
    # No superuser powers either, whatever the owner is.
    assert c.get(f"{API}/admin/users", headers=key).status_code == 403


def test_minting_rules(world: World) -> None:
    c = world.client
    url = f"{API}/auth/api-keys"
    admin_scope = c.post(
        url,
        headers=world.h("admin"),
        json={"name": "k", "scopes": ["admin"], "workspace_id": world.ws},
    )
    assert admin_scope.status_code == 422
    assert admin_scope.json()["code"] == "workspace_bound_key_cannot_have_admin_scope"
    stranger = c.post(
        url, headers=world.h("outsider"), json={"name": "k", "workspace_id": world.ws}
    )
    assert stranger.status_code == 403
    assert (
        c.post(
            url, headers=world.h("admin"), json={"name": "k", "workspace_id": "nope"}
        ).status_code
        == 404
    )


def test_bound_key_keeps_scopes_and_the_members_role(world: World) -> None:
    read = _mint(world, "editor", world.ws, scopes=("read",))
    body = {"name": "x", "task": "classification", "target": "y"}
    url = f"{API}/projects/{world.project}/experiments"
    assert world.client.get(url, headers=read).status_code == 200
    assert world.client.post(url, json=body, headers=read).status_code == 403
    viewer = _mint(world, "viewer", world.ws)
    assert world.client.post(url, json=body, headers=viewer).status_code == 403


def test_bound_key_dies_with_the_membership(world: World) -> None:
    from pycaret_server.db import WorkspaceMember

    key = _mint(world, "editor", world.ws)
    url = f"{API}/workspaces/{world.ws}/projects"
    assert world.client.get(url, headers=key).status_code == 200
    with _session() as db:
        row = db.query(WorkspaceMember).filter_by(user_id=world.ids["editor"]).one()
        db.delete(row)
        db.commit()
    assert world.client.get(url, headers=key).status_code == 403


def test_the_mark_is_per_session() -> None:
    """Binding one session leaves the next one (another request) untouched."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from pycaret_server.auth.workspace_binding import bind_session, bound_workspace_id
    from pycaret_server.db import Base, User, Workspace, WorkspaceMember

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        u = User(email="a@b.co", display_name="A", password_hash="x")
        db.add(u)
        db.flush()
        for name in ("w1", "w2"):
            w = Workspace(name=name, created_by=u.id)
            db.add(w)
            db.flush()
            db.add(WorkspaceMember(workspace_id=w.id, user_id=u.id, role="admin"))
        db.commit()
        ids = {w.name: w.id for w in db.scalars(select(Workspace))}
        for name in ("w1", "w2"):  # same statement, two different bindings
            with Session(engine) as bound:
                bind_session(bound, ids[name])
                rows = bound.scalars(select(WorkspaceMember)).all()
                assert [r.workspace_id for r in rows] == [ids[name]]
                # Inside a subquery too.
                inner = select(WorkspaceMember.workspace_id)
                seen = bound.scalars(select(Workspace.name).where(Workspace.id.in_(inner))).all()
                assert seen == [name]
                own = bound.scalars(
                    select(WorkspaceMember).where(WorkspaceMember.workspace_id != ids[name])
                ).all()
                assert own == []
        with Session(engine) as free:
            assert bound_workspace_id(free) is None
            assert len(free.scalars(select(WorkspaceMember)).all()) == 2
