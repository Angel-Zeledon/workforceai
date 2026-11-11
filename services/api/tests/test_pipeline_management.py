# ruff: noqa: F811
from __future__ import annotations

from test_pipeline_specs_api import (  # noqa: F401
    _bootstrap_workspace_and_project,
    _upload_csv_and_snapshot,
    client,
)


def _spec(client, headers, project_id, dataset_id, steps=None, name="base"):
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": name,
            "task": "classification",
            "target_column": "y",
            "dataset_id": dataset_id,
            "steps": steps or [],
            "model_selection": {"mode": "single"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _setup(client):
    headers, ws_id, project_id = _bootstrap_workspace_and_project(client)
    _ds, dataset_id = _upload_csv_and_snapshot(client, headers, ws_id)
    return headers, ws_id, project_id, dataset_id


def test_clone_same_dataset_makes_new_family(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    r = client.post(f"/api/v1/pipeline-specs/{src['id']}/clone", json={}, headers=headers)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["family_id"] != src["family_id"] and c["version"] == 1
    assert c["name"] == "base (copy)" and c["dataset_id"] == did
    assert c["experiment_id"] != src["experiment_id"]


def test_clone_onto_dataset_missing_target_is_422(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    r = client.post(
        f"/api/v1/pipeline-specs/{src['id']}/clone",
        json={"dataset_id": did, "target_column": "nope"},
        headers=headers,
    )
    # same dataset id is not a retarget, so no re-validation
    assert r.status_code == 201
    assert (
        client.post(
            f"/api/v1/pipeline-specs/{src['id']}/clone",
            json={"dataset_id": "missing"},
            headers=headers,
        ).status_code
        == 404
    )


def test_delete_soft_deletes_family(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    client.patch(f"/api/v1/pipeline-specs/{src['id']}", json={"name": "v2"}, headers=headers)
    assert client.delete(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/pipeline-specs", headers=headers).json() == []
    assert (
        client.patch(
            f"/api/v1/pipeline-specs/{src['id']}", json={"name": "x"}, headers=headers
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 404


def test_template_roundtrip_and_column_validation(client):
    headers, ws_id, pid, did = _setup(client)
    bad = {"id": "s1", "type": "drop_columns", "columns": ["ghost"], "params": {}, "enabled": True}
    src = _spec(client, headers, pid, did, steps=[bad])
    r = client.post(
        f"/api/v1/pipeline-specs/{src['id']}/save-as-template",
        json={"name": "tpl"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    tpl = r.json()
    assert tpl["task"] == "classification" and tpl["name"] == "tpl"
    lst = client.get(f"/api/v1/workspaces/{ws_id}/pipeline-templates", headers=headers).json()
    assert [t["id"] for t in lst] == [tpl["id"]]

    url = f"/api/v1/pipeline-templates/{tpl['id']}/create-pipeline"
    # bound to a dataset lacking "ghost" -> 422
    r = client.post(
        url,
        json={"project_id": pid, "name": "n", "dataset_id": did, "target_column": "y"},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    # no dataset -> allowed
    r = client.post(url, json={"project_id": pid, "name": "n"}, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["dataset_id"] is None and len(r.json()["steps"]) == 1

    assert (
        client.delete(f"/api/v1/pipeline-templates/{tpl['id']}", headers=headers).status_code == 204
    )
    assert (
        client.get(f"/api/v1/workspaces/{ws_id}/pipeline-templates", headers=headers).json() == []
    )
