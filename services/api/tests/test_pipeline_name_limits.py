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
