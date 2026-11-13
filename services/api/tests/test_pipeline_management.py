# ruff: noqa: F811
from __future__ import annotations

from io import BytesIO

from test_pipeline_specs_api import (  # noqa: F401
    _bootstrap_workspace_and_project,
    _upload_csv_and_snapshot,
    client,
)

BAD_STEP = {"id": "s1", "type": "drop_columns", "columns": ["ghost"], "params": {}, "enabled": True}
CITY_STEP = {"id": "s1", "type": "drop_columns", "columns": ["city"], "params": {}, "enabled": True}


def _spec(client, headers, project_id, dataset_id, steps=None, name="base", ms=None):
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": name,
            "task": "classification",
            "target_column": "y",
            "dataset_id": dataset_id,
            "steps": steps or [],
            "model_selection": ms or {"mode": "single"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _setup(client):
    headers, ws_id, project_id = _bootstrap_workspace_and_project(client)
    _ds, dataset_id = _upload_csv_and_snapshot(client, headers, ws_id)
    return headers, ws_id, project_id, dataset_id


def _dataset(client, headers, ws_id, csv: bytes, name: str) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": (name, BytesIO(csv), "text/csv")},
        data={"name": name},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    r = client.post(f"/api/v1/data-sources/{r.json()['id']}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _other_workspace_dataset(client, headers) -> tuple[str, str]:
    r = client.post("/api/v1/workspaces", json={"name": "Other"}, headers=headers)
    assert r.status_code == 201, r.text
    ws2 = r.json()["id"]
    return ws2, _dataset(client, headers, ws2, b"amount,y\n1,0\n2,1\n", "other.csv")


def test_clone_same_dataset_makes_new_family(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    r = client.post(f"/api/v1/pipeline-specs/{src['id']}/clone", json={}, headers=headers)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["family_id"] != src["family_id"] and c["version"] == 1
    assert c["name"] == "base (copy)" and c["dataset_id"] == did
    assert c["experiment_id"] != src["experiment_id"]


def test_clone_target_override_validated_even_on_same_dataset(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    url = f"/api/v1/pipeline-specs/{src['id']}/clone"
    r = client.post(url, json={"target_column": "nope"}, headers=headers)
    assert r.status_code == 422, r.text
    r = client.post(url, json={"dataset_id": did, "target_column": "nope"}, headers=headers)
    assert r.status_code == 422, r.text
    assert client.post(url, json={"target_column": "amount"}, headers=headers).status_code == 201


def test_clone_onto_second_valid_dataset(client):
    headers, ws_id, pid, did = _setup(client)
    src = _spec(client, headers, pid, did, steps=[CITY_STEP])
    did2 = _dataset(client, headers, ws_id, b"amount,city,y\n5,rome,1\n6,oslo,0\n", "second.csv")
    r = client.post(
        f"/api/v1/pipeline-specs/{src['id']}/clone",
        json={"dataset_id": did2, "name": "on second"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["dataset_id"] == did2 and r.json()["name"] == "on second"
    assert len(r.json()["steps"]) == 1


def test_clone_retarget_missing_column_is_422(client):
    headers, ws_id, pid, did = _setup(client)
    src = _spec(client, headers, pid, did, steps=[CITY_STEP])
    did2 = _dataset(client, headers, ws_id, b"amount,y\n5,1\n6,0\n", "nocity.csv")
    r = client.post(
        f"/api/v1/pipeline-specs/{src['id']}/clone", json={"dataset_id": did2}, headers=headers
    )
    assert r.status_code == 422, r.text
    assert "city" in r.text


def test_clone_cross_workspace_dataset_is_404(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    _ws2, foreign = _other_workspace_dataset(client, headers)
    url = f"/api/v1/pipeline-specs/{src['id']}/clone"
    assert client.post(url, json={"dataset_id": foreign}, headers=headers).status_code == 404
    assert client.post(url, json={"dataset_id": "missing"}, headers=headers).status_code == 404


def test_clone_revalidates_model_selection(client):
    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    with sess_mod.session_factory() as db:
        row = db.get(PipelineSpec, src["id"])
        row.model_selection_json = {"mode": "single", "models": [{"id": "no_such_model"}]}
        db.commit()
    r = client.post(f"/api/v1/pipeline-specs/{src['id']}/clone", json={}, headers=headers)
    assert r.status_code == 422, r.text


def test_delete_soft_deletes_family_but_keeps_reads(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did)
    v2 = client.patch(f"/api/v1/pipeline-specs/{src['id']}", json={"name": "v2"}, headers=headers)
    assert client.delete(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/pipeline-specs", headers=headers).json() == []
    # Reads by id and the version list keep working for old run links.
    assert client.get(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 200
    vs = client.get(
        f"/api/v1/pipeline-specs/family/{src['family_id']}/versions", headers=headers
    ).json()
    assert [v["version"] for v in vs] == [1, 2]
    # Writes and execution are blocked, on any version of the family.
    for sid in (src["id"], v2.json()["id"]):
        sp = f"/api/v1/pipeline-specs/{sid}"
        assert client.patch(sp, json={"name": "x"}, headers=headers).status_code == 404
        assert client.post(f"{sp}/execute", json={}, headers=headers).status_code == 404
        assert client.post(f"{sp}/clone", json={}, headers=headers).status_code == 404
        r = client.post(f"{sp}/save-as-template", json={}, headers=headers)
        assert r.status_code == 404
    assert client.delete(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 404


def test_create_reusing_deleted_name_works_and_live_duplicate_is_409(client):
    headers, _ws, pid, did = _setup(client)
    src = _spec(client, headers, pid, did, name="dup")
    assert client.delete(f"/api/v1/pipeline-specs/{src['id']}", headers=headers).status_code == 204
    again = _spec(client, headers, pid, did, name="dup")
    assert again["family_id"] != src["family_id"]
    r = client.post(
        f"/api/v1/projects/{pid}/pipeline-specs",
        json={"name": "dup", "task": "classification", "target_column": "y"},
        headers=headers,
    )
    assert r.status_code == 409, r.text


def test_template_roundtrip_and_column_validation(client):
    headers, ws_id, pid, did = _setup(client)
    src = _spec(client, headers, pid, did, steps=[BAD_STEP])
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

    url_del = f"/api/v1/pipeline-templates/{tpl['id']}"
    assert client.delete(url_del, headers=headers).status_code == 204
    assert (
        client.get(f"/api/v1/workspaces/{ws_id}/pipeline-templates", headers=headers).json() == []
    )


def test_template_use_rules(client):
    headers, ws_id, pid, did = _setup(client)
    src = _spec(client, headers, pid, did, steps=[CITY_STEP])
    tpl = client.post(
        f"/api/v1/pipeline-specs/{src['id']}/save-as-template", json={}, headers=headers
    ).json()
    url = f"/api/v1/pipeline-templates/{tpl['id']}/create-pipeline"
    # classification + dataset requires a target
    r = client.post(url, json={"project_id": pid, "name": "a", "dataset_id": did}, headers=headers)
    assert r.status_code == 422 and "target_column" in r.text
    r = client.post(
        url,
        json={"project_id": pid, "name": "a", "dataset_id": did, "target_column": "y"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    # foreign project (another workspace) is rejected
    ws2, _ = _other_workspace_dataset(client, headers)
    p2 = client.post(f"/api/v1/workspaces/{ws2}/projects", json={"name": "P2"}, headers=headers)
    r = client.post(url, json={"project_id": p2.json()["id"], "name": "b"}, headers=headers)
    assert r.status_code == 404, r.text
    assert (
        client.post(url, json={"project_id": "nope", "name": "b"}, headers=headers).status_code
        == 404
    )
    # foreign workspace: the template is not visible there
    assert client.get(f"/api/v1/workspaces/{ws2}/pipeline-templates", headers=headers).json() == []
    # a time_series override is validated like any time_series pipeline: it
    # needs the series to forecast as its target
    r = client.post(
        url, json={"project_id": pid, "name": "c", "task": "time_series"}, headers=headers
    )
    assert r.status_code == 422, r.text


def test_template_payload_validation(client):
    headers, ws_id, _pid, _did = _setup(client)
    url = f"/api/v1/workspaces/{ws_id}/pipeline-templates"
    base = {"name": "t", "task": "classification", "steps": [], "model_selection": {}}
    ts = {**base, "name": "ts", "task": "time_series"}
    assert client.post(url, json=ts, headers=headers).status_code == 201
    assert client.post(url, json={**base, "task": "bogus"}, headers=headers).status_code == 400
    assert client.post(url, json={**base, "name": "x" * 129}, headers=headers).status_code == 422
    assert client.post(url, json={**base, "name": ""}, headers=headers).status_code == 422
    assert client.post(url, json=base, headers=headers).status_code == 201
