"""A workspace or project that still serves predictions is not deleted silently."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _add_deployment(world: World, *, project: bool, status: str = "active") -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Deployment, RegisteredModel

    with sess_mod.session_factory() as s:
        uid = world.ids["admin"] if "admin" in world.ids else None
        rm = RegisteredModel(
            workspace_id=world.ws,
            project_id=world.project if project else None,
            name="m1",
            created_by=uid,
        )
        s.add(rm)
        s.flush()
        s.add(
            Deployment(
                workspace_id=world.ws,
                registered_model_id=rm.id,
                endpoint_slug=f"slug-{status}-{project}",
                status=status,
                created_by=uid,
            )
        )
        s.commit()


def test_project_with_live_deployment_cannot_be_deleted(world: World) -> None:
    _add_deployment(world, project=True)
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    r = world.client.delete(url, headers=world.h("owner"))
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "project_has_live_deployments"
    assert r.json()["params"]["count"] == 1


def test_paused_deployment_does_not_block_project_delete(world: World) -> None:
    _add_deployment(world, project=True, status="paused")
    url = f"/api/v1/workspaces/{world.ws}/projects/{world.project}"
    assert world.client.delete(url, headers=world.h("owner")).status_code == 204


def test_workspace_with_live_deployment_cannot_be_deleted(world: World) -> None:
    _add_deployment(world, project=False)
    r = world.client.delete(f"/api/v1/workspaces/{world.ws}", headers=world.h("admin"))
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "workspace_has_live_deployments"
