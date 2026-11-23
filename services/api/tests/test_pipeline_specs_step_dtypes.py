# ruff: noqa: F811
"""A step configured on a column kind it cannot process is a coded 422 naming column and step."""

from __future__ import annotations

from test_pipeline_specs_api import (  # noqa: F401  (client is a fixture)
    _bootstrap_workspace_and_project,
    _upload_csv_and_snapshot,
    client,
)

_SCALER_ON_CITY = [
    {"id": "s1", "type": "standard_scaler", "columns": ["city"], "params": {}, "enabled": True}
]


def _body(steps, dataset_id):
    return {
        "name": "P",
        "task": "classification",
        "target_column": "y",
        "dataset_id": dataset_id,
        "steps": steps,
        "model_selection": {"mode": "single", "model_id": "lr"},
    }


def test_create_refuses_numeric_step_on_a_string_column(client):
    headers, ws_id, project_id = _bootstrap_workspace_and_project(client)
    _ds, dataset_id = _upload_csv_and_snapshot(client, headers, ws_id)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json=_body(_SCALER_ON_CITY, dataset_id),
        headers=headers,
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "step_step_id_cannot_run_on_column"
    assert body["params"]["column"] == "city"
    assert body["params"]["step_id"] == "s1"
    assert body["params"]["step_type"] == "standard_scaler"


def test_update_refuses_incompatible_step_and_accepts_compatible_one(client):
    headers, ws_id, project_id = _bootstrap_workspace_and_project(client)
    _ds, dataset_id = _upload_csv_and_snapshot(client, headers, ws_id)
    ok = [
        {
            "id": "s1",
            "type": "standard_scaler",
            "columns": ["amount"],
            "params": {},
            "enabled": True,
        }
    ]
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json=_body(ok, dataset_id),
        headers=headers,
    )
    assert r.status_code == 201, r.text
    spec_id = r.json()["id"]
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}", json={"steps": _SCALER_ON_CITY}, headers=headers
    )
    assert r.status_code == 422
    assert r.json()["code"] == "step_step_id_cannot_run_on_column"


def test_execute_refuses_incompatible_step_with_inline_data(client):
    headers, _ws_id, project_id = _bootstrap_workspace_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json=_body(_SCALER_ON_CITY, None),
        headers=headers,
    )
    assert r.status_code == 201, r.text
    spec_id = r.json()["id"]
    rows = [{"amount": float(i), "city": "ab"[i % 2], "y": i % 2} for i in range(20)]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute", json={"data_inline": rows}, headers=headers
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "step_step_id_cannot_run_on_column"
    assert body["params"]["dtype"] == "categorical"


def test_validate_returns_code_and_params(client):
    headers, _ws_id, project_id = _bootstrap_workspace_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json=_body(_SCALER_ON_CITY, None),
        headers=headers,
    )
    spec_id = r.json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/validate",
        json={"available_columns": {"city": "categorical", "y": "numeric"}},
        headers=headers,
    )
    err = r.json()["errors"][0]
    assert err["code"] == "step_step_id_cannot_run_on_column"
    assert err["params"]["column"] == "city"
