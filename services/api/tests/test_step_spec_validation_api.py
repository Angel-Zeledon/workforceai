"""Pipeline specs: malformed steps are coded 422s per step, at create, update and validate."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_pipeline_specs_api import _bootstrap_and_project, client  # noqa: F401

SEL = {"mode": "single", "model_id": "lr"}


def _create(http, headers, project_id, steps):
    return http.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "steps": steps,
            "model_selection": SEL,
        },
        headers=headers,
    )


def _s(type_, **params):
    return {"id": "s1", "type": type_, "columns": ["a"], "params": params, "enabled": True}


@pytest.mark.parametrize(
    ("steps", "code", "field"),
    [
        ([{"type": "standard_scaler", "columns": ["a"]}], "step_missing_id", None),
        ([_s("bogus_step")], "step_unknown_type", None),
        ([_s("tfidf", max_features=0)], "step_param_out_of_range", "max_features"),
        ([_s("tfidf", max_features=-5)], "step_param_out_of_range", "max_features"),
        ([_s("pca", n_components="x")], "step_param_type", "n_components"),
        ([_s("power_transformer", method="nope")], "step_param_choice", "method"),
        ([_s("winsorization", limits=0.9)], "step_param_out_of_range", "limits"),
        ([_s("pca", n_components=3)], "step_components_exceed_columns", None),
        (
            [_s("standard_scaler"), {**_s("minmax_scaler"), "columns": ["b"]}],
            "step_duplicate_id",
            None,
        ),
    ],
)
def test_create_rejects_bad_steps_with_a_code(client: TestClient, steps, code, field):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    r = _create(client, headers, project_id, steps)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == code
    if field:
        assert body["params"]["field"] == field
        assert "step_id" in body["params"]


def test_update_rejects_with_the_same_codes(client: TestClient):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    ok = _create(client, headers, project_id, [_s("standard_scaler")])
    assert ok.status_code == 201, ok.text
    spec_id = ok.json()["id"]
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"steps": [_s("tfidf", max_features=0)]},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["code"] == "step_param_out_of_range"


def test_validate_reports_a_rename_collision_with_code(client: TestClient):  # noqa: F811
    headers, project_id = _bootstrap_and_project(client)
    step = {**_s("rename_columns", mapping={"a": "b"}), "columns": ["a"]}
    spec_id = _create(client, headers, project_id, [step]).json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/validate",
        json={"available_columns": {"a": "numeric", "b": "numeric", "y": "numeric"}},
        headers=headers,
    )
    err = r.json()["errors"][0]
    assert r.json()["valid"] is False
    assert err["code"] == "step_rename_collision" and err["params"]["name"] == "b"
