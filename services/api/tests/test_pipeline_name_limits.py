"""A pipeline name is trimmed, never empty and never longer than the backing experiment allows."""

from __future__ import annotations

import pytest
from test_pipeline_specs_api import _bootstrap_and_project, client  # noqa: F401

BODY = {"task": "classification", "steps": [], "model_selection": {"mode": "single"}}


def _create(client, headers, project_id, name):  # noqa: F811
    return client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={"name": name, **BODY},
        headers=headers,
    )


@pytest.mark.parametrize("name", ["", "   "])
def test_blank_name_is_refused_with_a_code(client, name):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    r = _create(client, headers, project_id, name)
    assert r.status_code == 422
    assert r.json()["code"] == "pipeline_name_empty"


def test_long_name_is_refused_with_a_code_and_the_limit(client):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    r = _create(client, headers, project_id, "x" * 101)
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "pipeline_name_too_long"
    assert body["params"] == {"max": 100, "length": 101}


def test_name_is_trimmed_and_the_duplicate_check_sees_it(client):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    assert _create(client, headers, project_id, "  Sales  ").json()["name"] == "Sales"
    r = _create(client, headers, project_id, "Sales ")
    assert r.status_code == 409
    assert r.json()["code"] == "a_pipeline_named_name_already_exists"


def test_a_name_of_exactly_the_limit_is_fine_and_can_be_cloned(client):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    r = _create(client, headers, project_id, "y" * 100)
    assert r.status_code == 201, r.text
    cloned = client.post(f"/api/v1/pipeline-specs/{r.json()['id']}/clone", json={}, headers=headers)
    assert cloned.status_code == 201, cloned.text
    assert cloned.json()["name"].endswith("(copy)")


def test_saving_an_old_version_with_expect_latest_is_a_coded_conflict(client):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    v1 = _create(client, headers, project_id, "Stale").json()
    v2 = client.patch(f"/api/v1/pipeline-specs/{v1['id']}", json={"steps": []}, headers=headers)
    assert v2.status_code == 201, v2.text
    # Another tab still holds v1 and saves with expect_latest.
    r = client.patch(
        f"/api/v1/pipeline-specs/{v1['id']}",
        json={"steps": [], "expect_latest": True},
        headers=headers,
    )
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "pipeline_changed_elsewhere"
    assert body["params"]["latest_id"] == v2.json()["id"]
    # The newest one saves fine, and without the flag restoring an old one still works.
    ok = client.patch(
        f"/api/v1/pipeline-specs/{v2.json()['id']}",
        json={"steps": [], "expect_latest": True},
        headers=headers,
    )
    assert ok.status_code == 201
    assert (
        client.patch(
            f"/api/v1/pipeline-specs/{v1['id']}", json={"steps": []}, headers=headers
        ).status_code
        == 201
    )


def test_template_names_are_checked_like_pipeline_names(client):  # noqa: F811
    headers, ws_id, _ = __import__("test_pipeline_specs_api")._bootstrap_workspace_and_project(
        client
    )
    for name, code in (("  ", "pipeline_name_empty"), ("z" * 101, "pipeline_name_too_long")):
        r = client.post(
            f"/api/v1/workspaces/{ws_id}/pipeline-templates",
            json={
                "name": name,
                "task": "classification",
                "steps": [],
                "model_selection": {"mode": "single"},
            },
            headers=headers,
        )
        assert r.status_code == 422, r.text
        assert r.json()["code"] == code
