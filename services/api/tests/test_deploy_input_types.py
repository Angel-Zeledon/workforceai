"""Wrong-typed bodies on the deployment routes are a 400 with a code, never a 500."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_security_deploy_authz import _deployment, _session


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _pipeline_of(dep_id: str) -> str:
    from pycaret_server.db import Deployment

    with _session() as db:
        return db.get(Deployment, dep_id).pipeline_id


@pytest.mark.parametrize("slug", [123, ["a"], {"a": 1}, True])
def test_create_with_a_non_text_slug_is_a_400(world: World, slug) -> None:
    pipeline = _pipeline_of(_deployment(world, "seed-one", "workspace"))
    r = world.client.post(
        f"/api/v1/pipelines/{pipeline}/deployments",
        json={"endpoint_slug": slug},
        headers=world.h("admin"),
    )
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "endpoint_slug_must_match_a_z0_9"


@pytest.mark.parametrize("target", [123, ["a"], {"a": 1}])
def test_rollback_with_a_non_text_pipeline_id_is_a_400(world: World, target) -> None:
    dep = _deployment(world, "seed-two", "workspace")
    r = world.client.post(
        f"/api/v1/deployments/{dep}/rollback",
        json={"pipeline_id": target},
        headers=world.h("admin"),
    )
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "pipeline_id_is_required"
