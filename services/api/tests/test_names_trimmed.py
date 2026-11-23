"""Names are trimmed: a blank or padded name never reaches the database."""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def test_blank_workspace_name_is_rejected(world: World) -> None:
    for blank in ("   ", "\t\n"):
        r = world.client.post("/api/v1/workspaces", json={"name": blank}, headers=world.h("admin"))
        assert r.status_code == 422, r.text


def test_workspace_name_is_stored_trimmed_and_padding_is_no_new_name(world: World) -> None:
    h = world.h("outsider")
    r = world.client.post("/api/v1/workspaces", json={"name": "  Ventas  "}, headers=h)
    assert r.status_code == 201 and r.json()["name"] == "Ventas"
    again = world.client.post("/api/v1/workspaces", json={"name": "Ventas "}, headers=h)
    assert again.status_code == 409
    assert again.json()["code"] == "workspace_name_already_exists"


def test_blank_rename_is_rejected(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}"
    r = world.client.patch(url, json={"name": "  "}, headers=world.h("admin"))
    assert r.status_code == 422, r.text


def test_blank_project_name_is_rejected_and_padded_one_is_trimmed(world: World) -> None:
    url = f"/api/v1/workspaces/{world.ws}/projects"
    h = world.h("admin")
    assert world.client.post(url, json={"name": "   "}, headers=h).status_code == 422
    r = world.client.post(url, json={"name": " Churn "}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Churn"
    dup = world.client.post(url, json={"name": "Churn"}, headers=h)
    assert dup.status_code == 409
