"""The annotator role is no access at all to resources fetched by id.

A user who is annotator in workspace A and a regular admin in workspace B must
get 403 on A's data source, run, experiment and deployment (the routes carry no
workspace in the path, so the workspace comes from the resource) and 200 on
B's. The check is the shared per-resource one (``_require_access`` and the
project-role checks), not a per-route rule.
"""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401
from test_security_deploy_authz import _deployment

API = "/api/v1"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _upload(client, headers, ws: str, name: str) -> str:
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": ("d.csv", io.BytesIO(b"a,b\n1,2\n3,4\n"), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _workspace_b(world: World):
    """A second workspace with a data source, a project, a run and a deployment."""
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    admin = world.h("admin")
    c = world.client
    r = c.post(f"{API}/workspaces", headers=admin, json={"name": "Workspace B"})
    assert r.status_code == 201, r.text
    ws_b = r.json()["id"]
    project = c.post(f"{API}/workspaces/{ws_b}/projects", headers=admin, json={"name": "PB"}).json()["id"]
    experiment = c.post(
        f"{API}/projects/{project}/experiments",
        headers=admin,
        json={"name": "EB", "task": "classification", "target": "y"},
    ).json()["id"]
    with sess_mod.session_factory() as db:
        run = Run(experiment_id=experiment, status="succeeded", created_by=world.ids["admin"])
        db.add(run)
        db.commit()
        run_id = run.id
    b = SimpleNamespace(ws=ws_b, ids=world.ids)
    return {
        "ws": ws_b,
        "experiment": f"{project}/experiments/{experiment}",
        "run": run_id,
        "data_source": _upload(c, admin, ws_b, "data-b"),
        "deployment": _deployment(b, "slug-b", "workspace"),
    }


def _mixed_user(world: World, ws_b: str) -> dict[str, str]:
    from pycaret_server.db import WorkspaceMember
    from pycaret_server.db import session as sess_mod

    uid, headers = add_user(world.ws, "mixed@example.com", "annotator")
    with sess_mod.session_factory() as db:
        db.add(WorkspaceMember(workspace_id=ws_b, user_id=uid, role="admin"))
        db.commit()
    return headers


def test_mixed_user_is_walled_out_of_a_and_free_in_b(world: World):
    c = world.client
    b = _workspace_b(world)
    mixed = _mixed_user(world, b["ws"])
    a = {
        "data_source": _upload(c, world.h("admin"), world.ws, "data-a"),
        "run": world.run,
        "experiment": f"{world.project}/experiments/{world.experiment}",
        "deployment": _deployment(world, "slug-a", "workspace"),
    }
    routes = {
        "data_source": "/data-sources/{}",
        "run": "/runs/{}",
        "experiment": "/projects/{}",
        "deployment": "/deployments/{}",
    }
    for kind, template in routes.items():
        denied = c.get(API + template.format(a[kind]), headers=mixed)
        assert denied.status_code == 403, (kind, denied.status_code, denied.text)
        assert denied.json()["code"] == "annotator_access_only", kind
        allowed = c.get(API + template.format(b[kind]), headers=mixed)
        assert allowed.status_code == 200, (kind, allowed.status_code, allowed.text)
    # The same wall for a write by id.
    r = c.delete(f"{API}/data-sources/{a['data_source']}", headers=mixed)
    assert r.status_code == 403 and r.json()["code"] == "annotator_access_only"


def test_annotator_with_an_explicit_project_grant_still_has_no_access(world: World):
    from pycaret_server.db import ProjectMember
    from pycaret_server.db import session as sess_mod

    uid, headers = add_user(world.ws, "granted@example.com", "annotator")
    with sess_mod.session_factory() as db:
        db.add(ProjectMember(project_id=world.project, user_id=uid, role="editor"))
        db.commit()
    for path in (f"/projects/{world.project}/experiments/{world.experiment}", f"/runs/{world.run}"):
        r = world.client.get(API + path, headers=headers)
        assert r.status_code == 403, (path, r.status_code)
    assert world.client.get(f"{API}/workspaces/{world.ws}/projects", headers=headers).status_code == 403
