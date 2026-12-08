"""Prepare data end to end: preview, build, lineage, refresh, caps, roles."""

from __future__ import annotations

import time
from collections.abc import Generator

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ORDERS = b"order_id,cust,amount,day\n1,10,5.0,2024-01-01\n2,10,7.5,2024-01-05\n3,20,3.0,2024-01-09\n4,30,9.0,2024-02-01\n"
CUSTS = b"id,name,churned\n10,Ann,0\n20,Bob,1\n40,Dee,0\n"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    # Builds run in-process here (the tests patch the server); the isolated path has its own tests.
    monkeypatch.setenv("PYCARET_DATAPREP_ISOLATE", "false")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture
def env(client):
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return client, headers, ws


def upload(env, name: str, data: bytes) -> dict:
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": (f"{name}.csv", data, "text/csv")},
        data={"name": name},
    )
    assert r.status_code == 201, r.text
    return r.json()


def recipe_for(orders: dict, custs: dict, **over) -> dict:
    r = {
        "version": 1,
        "inputs": [
            {"alias": "orders", "data_source_id": orders["id"]},
            {"alias": "custs", "data_source_id": custs["id"]},
        ],
        "steps": [
            {
                "id": "j",
                "op": "join",
                "source": "orders",
                "with": "custs",
                "how": "left",
                "keys": [{"left": "cust", "right": "id"}],
            },
            {
                "id": "f",
                "op": "filter",
                "conditions": [{"column": "amount", "operator": "gt", "value": 4}],
            },
        ],
    }
    r.update(over)
    return r


def wait_built(env, ds_id: str, timeout: float = 30.0) -> dict:
    client, headers, _ = env
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/v1/data-sources/{ds_id}", headers=headers).json()
        if d["config"].get("status") in ("ready", "failed"):
            return d
        time.sleep(0.05)
    raise AssertionError("the dataset was not built in time")


def create(env, name: str, recipe: dict, **extra) -> dict:
    client, headers, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep",
        headers=headers,
        json={"name": name, "recipe": recipe, **extra},
    )
    assert r.status_code == 202, r.text
    return r.json()


def read_csv(env, ds: dict) -> pd.DataFrame:
    import io

    from pycaret_server.datasources.uploads import read_upload_bytes

    return pd.read_csv(io.BytesIO(read_upload_bytes(ds["config"], workspace_id=ds["workspace_id"])))


# ----------------------------------------------------------------- schema


def test_schema_lists_ops_functions_and_limits(env):
    client, headers, _ = env
    body = client.get("/api/v1/data-prep/schema", headers=headers).json()
    assert {"join", "union", "filter", "group_by", "pivot", "unpivot", "compute"} <= set(
        body["ops"]
    )
    assert "if" in body["functions"] and "year" in body["functions"]
    assert body["limits"]["steps"] == 30
    assert client.get("/api/v1/data-prep/schema").status_code == 401


# ---------------------------------------------------------------- preview


def test_preview_reports_rows_columns_and_first_rows_per_step(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview",
        headers=headers,
        json={"recipe": recipe_for(orders, custs)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["error"] is None and body["sampled"] is False
    j, f = body["steps"]
    assert (j["rows_in"], j["rows_out"]) == (4, 4) and (f["rows_in"], f["rows_out"]) == (4, 3)
    assert j["preview"][0]["name"] == "Ann" and j["columns"][0] == {
        "name": "order_id",
        "type": "number",
    }
    assert body["rows"] == 3 and [c["name"] for c in body["columns"]][-2:] == ["name", "churned"]
    assert body["inputs"]["orders"]["total_rows"] == 4


def test_preview_returns_a_step_error_as_data_not_as_http_error(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    rec = recipe_for(orders, custs)
    rec["steps"].append({"op": "compute", "name": "x", "expression": "__import__('os')"})
    body = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    ).json()
    assert body["error"]["code"] == "dataprep_expr_forbidden"
    assert body["error"]["step"] == "s3" and len(body["steps"]) == 3
    assert body["rows"] is None


def test_preview_warns_about_a_join_that_multiplies_rows(env):
    client, headers, ws = env
    orders = upload(env, "orders", ORDERS)
    dup = upload(env, "dup", b"id,tag\n20,a\n20,b\n10,c\n")
    rec = recipe_for(orders, dup)
    rec["inputs"][1]["alias"] = "custs"
    body = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    ).json()
    codes = [w["code"] for w in body["warnings"]]
    assert "join_duplicate_keys" in codes and "join_rows_multiplied" in codes


def test_preview_checks_the_recipe_and_its_inputs(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    url = f"/api/v1/workspaces/{ws}/data-prep/preview"
    bad = client.post(
        url, headers=headers, json={"recipe": {"version": 1, "inputs": [], "steps": []}}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "dataprep_recipe_invalid"
    rec = recipe_for(orders, custs)
    rec["inputs"][0]["data_source_id"] = "00000000-0000-0000-0000-000000000000"
    missing = client.post(url, headers=headers, json={"recipe": rec})
    assert missing.status_code == 404 and missing.json()["code"] == "dataprep_input_not_found"
    assert client.post(url, json={"recipe": rec}).status_code == 401


def test_preview_reads_only_the_first_rows_of_big_inputs(env, monkeypatch):
    client, headers, ws = env
    monkeypatch.setenv("PYCARET_DATAPREP_PREVIEW_INPUT_ROWS", "100")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    big = upload(env, "big", ("a,b\n" + "".join(f"{i},{i}\n" for i in range(250))).encode())
    rec = {
        "version": 1,
        "inputs": [{"alias": "big", "data_source_id": big["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "a", "ascending": False}]}],
    }
    body = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    ).json()
    assert body["sampled"] is True and body["rows"] == 100
    assert body["inputs"]["big"] == {
        "name": "big",
        "total_rows": 250,
        "used_rows": 100,
        "sampled": True,
    }


# ------------------------------------------------------------------ create


def test_create_builds_a_normal_dataset_in_the_background(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = create(env, "orders + customers", recipe_for(orders, custs), description="joined")
    assert ds["kind"] == "derived" and ds["config"]["status"] in ("building", "ready")
    done = wait_built(env, ds["id"])
    cfg = done["config"]
    assert cfg["status"] == "ready" and cfg["error"] is None
    assert cfg["rows"] == 3 and cfg["columns"][-2:] == ["name", "churned"]
    assert [s["rows_out"] for s in cfg["steps"]] == [4, 3]
    frame = read_csv(env, done)
    assert frame["order_id"].tolist() == [1, 2, 4]
    assert frame.loc[frame["order_id"] == 1, "name"].iloc[0] == "Ann"
    # it is an ordinary dataset: listed, profiled, versioned
    listed = client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=headers).json()
    assert "orders + customers" in [d["name"] for d in listed]
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert prof.status_code == 200 and prof.json()["shape"]["rows"] == 3
    versions = client.get(f"/api/v1/data-sources/{ds['id']}/datasets", headers=headers).json()
    assert [v["version"] for v in versions] == [1] and versions[0]["row_count"] == 3


def test_synthetic_copy_accepts_a_derived_dataset(env):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    done = wait_built(env, create(env, "d", recipe_for(orders, custs))["id"])
    assert done["config"]["status"] == "ready"
    r = client.post(
        f"/api/v1/data-sources/{done['id']}/synthetic", headers=headers, json={"rows": 50}
    )
    assert r.status_code in (201, 422)
    if r.status_code == 422:
        assert r.json()["code"] != "synthetic_source_unsupported"


def test_failed_builds_keep_the_error_and_are_not_trainable(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    rec = recipe_for(orders, custs)
    rec["steps"].append({"op": "select", "columns": ["nope"]})
    done = wait_built(env, create(env, "broken", rec)["id"])
    err = done["config"]["status"], done["config"]["error"]
    assert (
        err[0] == "failed"
        and err[1]["code"] == "dataprep_unknown_column"
        and err[1]["step"] == "s3"
    )
    assert "path" not in done["config"]
    p = client.post(f"/api/v1/workspaces/{ws}/projects", json={"name": "P"}, headers=headers).json()
    e = client.post(
        f"/api/v1/projects/{p['id']}/experiments",
        json={"name": "e", "task": "classification", "target": "churned"},
        headers=headers,
    ).json()
    run = client.post(
        f"/api/v1/experiments/{e['id']}/runs",
        json={"plan": "setup", "data_source_id": done["id"], "target": "churned"},
        headers=headers,
    )
    assert run.status_code == 409 and run.json()["code"] == "dataprep_input_not_ready"


def test_empty_result_is_a_failed_build(env):
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    rec = recipe_for(orders, custs)
    rec["steps"].append(
        {"op": "filter", "conditions": [{"column": "amount", "operator": "gt", "value": 999}]}
    )
    done = wait_built(env, create(env, "nothing", rec)["id"])
    assert done["config"]["error"]["code"] == "dataprep_empty_result"


def test_name_must_be_free_and_inputs_must_be_files_of_this_workspace(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep",
        headers=headers,
        json={"name": "orders", "recipe": recipe_for(orders, custs)},
    )
    assert r.status_code == 409 and r.json()["code"] == "data_source_name_already_exists"
    # a connector source cannot be an input
    pg = client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=headers,
        json={"name": "pg", "kind": "postgres"},
    )
    assert pg.status_code == 201
    rec = recipe_for(orders, custs)
    rec["inputs"][1]["data_source_id"] = pg.json()["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep", headers=headers, json={"name": "x", "recipe": rec}
    )
    assert r.status_code == 422 and r.json()["code"] == "dataprep_input_unsupported"


def test_viewers_cannot_build_but_members_can_preview(env):
    from _project_world import add_user

    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    _uid, vh = add_user(ws, "viewer@example.com", "viewer")
    _uid, outsider = add_user(None, "out@example.com", None)
    rec = recipe_for(orders, custs)
    url = f"/api/v1/workspaces/{ws}/data-prep"
    assert client.post(f"{url}/preview", headers=vh, json={"recipe": rec}).status_code == 200
    assert client.post(f"{url}/preview", headers=outsider, json={"recipe": rec}).status_code == 403
    r = client.post(url, headers=vh, json={"name": "v", "recipe": rec})
    assert r.status_code == 403
    ds = wait_built(env, create(env, "mine", rec)["id"])
    assert client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=vh).status_code == 200
    assert client.post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=vh).status_code == 403
    put = client.put(f"/api/v1/data-sources/{ds['id']}/recipe", headers=vh, json={"recipe": rec})
    assert put.status_code == 403
    assert (
        client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=outsider).status_code
        == 403
    )


# ----------------------------------------------------------- caps and plans


def test_input_row_cap_fails_the_build_with_a_code(env, monkeypatch):
    monkeypatch.setenv("PYCARET_DATAPREP_MAX_INPUT_ROWS", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    big = upload(env, "big", ("a,b\n" + "".join(f"{i},{i}\n" for i in range(1500))).encode())
    rec = {
        "version": 1,
        "inputs": [{"alias": "big", "data_source_id": big["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "a"}]}],
    }
    done = wait_built(env, create(env, "capped", rec)["id"])
    assert done["config"]["error"]["code"] == "dataprep_input_too_large"


def test_output_rows_follow_the_plan(env, monkeypatch):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.billing import account_limits

    def deny(db, workspace_id, *, rows, columns):  # noqa: ARG001
        from pycaret_server.errors import ApiError

        raise ApiError(402, "dataset_rows_limit", "over the plan", rows=rows, cap=2)

    monkeypatch.setattr(account_limits, "check_dataset_shape", deny)
    done = wait_built(env, create(env, "plan", recipe_for(orders, custs))["id"])
    assert (
        done["config"]["status"] == "failed"
        and done["config"]["error"]["code"] == "dataset_rows_limit"
    )


def test_concurrent_builds_are_limited_per_workspace(env, monkeypatch):
    client, headers, ws = env
    monkeypatch.setenv("PYCARET_DATAPREP_MAX_CONCURRENT_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import service

    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)  # the build never starts
    create(env, "first", recipe_for(orders, custs))
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep",
        headers=headers,
        json={"name": "second", "recipe": recipe_for(orders, custs)},
    )
    assert r.status_code == 429 and r.json()["code"] == "dataprep_busy"


def test_a_build_that_died_does_not_block_the_workspace(env, monkeypatch):
    client, headers, ws = env
    monkeypatch.setenv("PYCARET_DATAPREP_MAX_CONCURRENT_PER_WORKSPACE", "1")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import service

    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    first = create(env, "first", recipe_for(orders, custs))
    monkeypatch.setattr(service, "is_stale_build", lambda ds: True)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep",
        headers=headers,
        json={"name": "second", "recipe": recipe_for(orders, custs)},
    )
    assert r.status_code == 202 and first["id"] != r.json()["id"]


# --------------------------------------------------- lineage and refreshing


def test_derivation_lineage_and_dependents(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "joined", recipe_for(orders, custs))["id"])
    d = client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=headers).json()
    assert d["derived"] is True and d["status"] == "ready" and d["stale"] is False
    assert {i["name"] for i in d["inputs"]} == {"orders", "custs"} and all(
        i["exists"] for i in d["inputs"]
    )
    assert {u["id"] for u in d["upstream"]} == {orders["id"], custs["id"]}
    up = client.get(f"/api/v1/data-sources/{orders['id']}/derivation", headers=headers).json()
    assert up["derived"] is False and up["dependents"] == [{"id": ds["id"], "name": "joined"}]
    edges = client.get(
        f"/api/v1/workspaces/{ws}/lineage",
        headers=headers,
        params={"node_kind": "data_source", "node_id": ds["id"], "depth": 1},
    ).json()["edges"]
    pairs = {(e["source"]["id"], e["target"]["id"], e["relation"]) for e in edges}
    assert (orders["id"], ds["id"], "derived_into") in pairs and (
        custs["id"],
        ds["id"],
        "derived_into",
    ) in pairs


def test_chained_derived_datasets_list_every_ancestor(env):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    first = wait_built(env, create(env, "first", recipe_for(orders, custs))["id"])
    rec = {
        "version": 1,
        "inputs": [{"alias": "f", "data_source_id": first["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "amount"}]}],
    }
    second = wait_built(env, create(env, "second", rec)["id"])
    assert second["config"]["status"] == "ready"
    d = client.get(f"/api/v1/data-sources/{second['id']}/derivation", headers=headers).json()
    assert {u["id"] for u in d["upstream"]} == {first["id"], orders["id"], custs["id"]}


def test_a_derived_input_must_be_ready(env, monkeypatch):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import service

    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    pending = create(env, "pending", recipe_for(orders, custs))
    rec = {
        "version": 1,
        "inputs": [{"alias": "p", "data_source_id": pending["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "amount"}]}],
    }
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep", headers=headers, json={"name": "z", "recipe": rec}
    )
    assert r.status_code == 409 and r.json()["code"] == "dataprep_input_not_ready"


def test_recompute_picks_up_changed_inputs_and_replaces_the_file(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "joined", recipe_for(orders, custs))["id"])
    old_path = ds["config"]["path"]
    assert ds["config"]["rows"] == 3
    # the input file changes (as a refresh of a re-uploaded source would)
    import hashlib
    import pathlib
    import tempfile

    from pycaret_server.api.data_sources import _store_upload
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    newer = ORDERS + b"5,20,50.0,2024-03-01\n"
    with tempfile.TemporaryDirectory() as tmp:
        f = pathlib.Path(tmp) / "x.csv"
        f.write_bytes(newer)
        uri = _store_upload(upload_key(ws, "11111111-1111-4111-8111-111111111111", ".csv"), f)
    with sess_mod.session_factory() as db:
        src = db.get(DataSource, orders["id"])
        src.config = {
            **src.config,
            "path": uri,
            "sha256": hashlib.sha256(newer).hexdigest(),
            "rows": 5,
        }
        db.commit()
    d = client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=headers).json()
    assert d["stale"] is True and [i["changed"] for i in d["inputs"]] == [True, False]
    r = client.post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=headers)
    assert r.status_code == 202
    again = wait_built(env, ds["id"])
    # wait until the second build finished (status goes building -> ready)
    for _ in range(100):
        again = client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).json()
        if again["config"]["status"] == "ready" and again["config"]["rows"] == 4:
            break
        time.sleep(0.05)
    assert again["config"]["rows"] == 4 and again["config"]["path"] != old_path
    versions = client.get(f"/api/v1/data-sources/{ds['id']}/datasets", headers=headers).json()
    assert [v["version"] for v in versions] == [2, 1]
    d = client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=headers).json()
    assert d["stale"] is False


def test_refreshing_an_input_rebuilds_the_datasets_that_follow_it(env, monkeypatch):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    follow = wait_built(
        env, create(env, "follow", recipe_for(orders, custs), auto_recompute=True)["id"]
    )
    still = wait_built(env, create(env, "still", recipe_for(orders, custs))["id"])
    from pycaret_server.dataprep import service

    calls: list[str] = []
    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: calls.append(ds_id))
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    # nothing changed: a refresh queues nothing
    assert (
        client.post(f"/api/v1/data-sources/{orders['id']}/refresh", headers=headers).status_code
        == 201
    )
    assert calls == []
    with sess_mod.session_factory() as db:
        src = db.get(DataSource, orders["id"])
        src.config = {**src.config, "sha256": "changed"}
        db.commit()
    assert (
        client.post(f"/api/v1/data-sources/{orders['id']}/refresh", headers=headers).status_code
        == 201
    )
    assert calls == [follow["id"]] and still["id"] not in calls


def test_editing_the_recipe_rebuilds_and_cycles_are_refused(env):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    first = wait_built(env, create(env, "first", recipe_for(orders, custs))["id"])
    rec = recipe_for(orders, custs)
    rec["steps"][1]["conditions"][0]["value"] = 8
    r = client.put(
        f"/api/v1/data-sources/{first['id']}/recipe", headers=headers, json={"recipe": rec}
    )
    assert r.status_code == 202
    for _ in range(200):
        d = client.get(f"/api/v1/data-sources/{first['id']}", headers=headers).json()
        if d["config"]["status"] == "ready" and d["config"]["rows"] == 1:
            break
        time.sleep(0.05)
    assert d["config"]["rows"] == 1
    child = wait_built(
        env,
        create(
            env,
            "child",
            {
                "version": 1,
                "inputs": [{"alias": "f", "data_source_id": first["id"]}],
                "steps": [{"op": "sort", "by": [{"column": "amount"}]}],
            },
        )["id"],
    )
    loop = {
        "version": 1,
        "inputs": [{"alias": "c", "data_source_id": child["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "amount"}]}],
    }
    r = client.put(
        f"/api/v1/data-sources/{first['id']}/recipe", headers=headers, json={"recipe": loop}
    )
    assert r.status_code == 422 and r.json()["code"] == "dataprep_cycle"
    selfref = {
        "version": 1,
        "inputs": [{"alias": "c", "data_source_id": first["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "amount"}]}],
    }
    r = client.put(
        f"/api/v1/data-sources/{first['id']}/recipe", headers=headers, json={"recipe": selfref}
    )
    assert r.status_code == 422 and r.json()["code"] == "dataprep_cycle"


def test_recipe_and_recompute_need_a_derived_dataset(env):
    client, headers, _ = env
    orders = upload(env, "orders", ORDERS)
    r = client.post(f"/api/v1/data-sources/{orders['id']}/recompute", headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "dataprep_not_derived"
    assert client.post("/api/v1/data-sources/nope/recompute", headers=headers).status_code == 404


def test_deleting_a_derived_dataset_removes_its_file_but_not_its_inputs(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "joined", recipe_for(orders, custs))["id"])
    assert client.delete(f"/api/v1/data-sources/{ds['id']}", headers=headers).status_code == 204
    from pycaret_server.datasources.uploads import local_file

    assert local_file(ds["config"]["path"]) is None
    assert client.get(f"/api/v1/data-sources/{orders['id']}", headers=headers).status_code == 200
    # the inputs can go too; nothing else points at them
    assert client.delete(f"/api/v1/data-sources/{orders['id']}", headers=headers).status_code == 204


# ------------------------------------------------- the build is killable


def test_a_build_in_a_child_process_produces_the_same_dataset(env, monkeypatch):
    monkeypatch.setenv("PYCARET_DATAPREP_ISOLATE", "true")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    done = wait_built(env, create(env, "isolated", recipe_for(orders, custs))["id"], timeout=90)
    assert done["config"]["status"] == "ready" and done["config"]["rows"] == 3
    assert read_csv(env, done)["order_id"].tolist() == [1, 2, 4]


def test_run_isolated_kills_the_child_at_the_deadline():
    import sys

    from pycaret_server.dataprep import service

    t0 = time.time()
    ok, reason = service.run_isolated(
        "x", 0.5, argv=[sys.executable, "-c", "import time; time.sleep(60)"], memory_mb=0
    )
    assert (ok, reason) == (False, "timeout") and time.time() - t0 < 10
    assert service.run_isolated("x", 20, argv=[sys.executable, "-c", "pass"], memory_mb=0) == (
        True,
        "ok",
    )
    assert service.run_isolated(
        "x", 20, argv=[sys.executable, "-c", "raise SystemExit(3)"], memory_mb=0
    ) == (False, "exit 3")


def test_a_killed_build_is_a_failed_dataset_with_a_timeout_code(env, monkeypatch):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import service

    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    ds = create(env, "slow", recipe_for(orders, custs))
    monkeypatch.setenv("PYCARET_DATAPREP_ISOLATE", "true")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(service, "run_isolated", lambda *a, **k: (False, "timeout"))
    assert service.execute(ds["id"]) is False
    d = client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).json()
    assert d["config"]["status"] == "failed" and d["config"]["error"]["code"] == "dataprep_timeout"
    monkeypatch.setattr(service, "run_isolated", lambda *a, **k: (False, "exit 3"))
    client.post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=headers)
    assert service.execute(ds["id"]) is False
    d = client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).json()
    assert d["config"]["error"]["code"] == "dataprep_step_failed"


# ------------------------------------- review fixes: preview, quotas, demo, inputs


def _set_env(monkeypatch, **kv):
    for k, v in kv.items():
        monkeypatch.setenv(k, v)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def test_preview_streams_the_head_and_never_reads_the_whole_file(env, monkeypatch):
    client, headers, ws = env
    _set_env(monkeypatch, PYCARET_DATAPREP_PREVIEW_INPUT_ROWS="100")
    rows = "".join(f"{i},{'x' * 40}\n" for i in range(150_000))
    big = upload(env, "big", ("a,b\n" + rows).encode())
    from pycaret_server.dataprep import service
    from pycaret_server.datasources import uploads

    def whole_file(*a, **k):
        raise AssertionError("a preview must not load the whole file")

    monkeypatch.setattr(uploads, "read_upload_bytes", whole_file)
    seen = {"bytes": 0}
    real_open = service.open_upload

    import io

    class Counting(io.RawIOBase):
        def __init__(self, fh):
            self.fh = fh

        def readable(self):
            return True

        def readinto(self, buf):
            data = self.fh.read(len(buf))
            seen["bytes"] += len(data)
            buf[: len(data)] = data
            return len(data)

        def close(self):
            self.fh.close()
            super().close()

    monkeypatch.setattr(service, "open_upload", lambda *a, **k: io.BufferedReader(Counting(real_open(*a, **k)), 65536))
    rec = {
        "version": 1,
        "inputs": [{"alias": "big", "data_source_id": big["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "a"}]}],
    }
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    )
    assert r.status_code == 200 and r.json()["rows"] == 100
    assert 0 < seen["bytes"] < len(rows) / 4


def test_preview_gives_back_the_database_connection_before_computing(env, monkeypatch):
    _client, _headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import engine, service

    state = {}
    real_run = engine.run
    with _session() as db:

        def run(*a, **k):
            state["open_transaction"] = db.in_transaction()
            return real_run(*a, **k)

        monkeypatch.setattr(service.engine, "run", run)
        body = service.preview(db, ws, recipe_for(orders, custs))
    assert body["error"] is None and state == {"open_transaction": False}


def test_preview_has_its_own_short_time_budget():
    from pycaret_server.dataprep import service

    assert service.limits_for(preview=True).timeout_seconds == 15.0
    assert service.limits_for(preview=False).timeout_seconds == 120.0


def test_ten_concurrent_previews_run_two_at_a_time_and_the_rest_get_429(env, monkeypatch):
    import threading

    from pycaret_server.dataprep import engine, service
    from pycaret_server.errors import ApiError

    _client, _headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    rec = recipe_for(orders, custs)
    gate = threading.Event()
    lock = threading.Lock()
    live = {"now": 0, "peak": 0}
    real_run = engine.run

    def slow_run(*a, **k):
        with lock:
            live["now"] += 1
            live["peak"] = max(live["peak"], live["now"])
        gate.wait(10)
        with lock:
            live["now"] -= 1
        return real_run(*a, **k)

    monkeypatch.setattr(service.engine, "run", slow_run)
    results: list[str] = []

    def one():
        with _session() as db:
            try:
                service.preview(db, ws, rec)
                results.append("ok")
            except ApiError as exc:
                results.append(f"{exc.status_code}:{exc.code}")

    threads = [threading.Thread(target=one) for _ in range(10)]
    for t in threads:
        t.start()
    end = time.time() + 15
    while time.time() < end and results.count("429:dataprep_busy") < 8:
        time.sleep(0.02)
    gate.set()
    for t in threads:
        t.join(20)
    assert results.count("429:dataprep_busy") == 8 and results.count("ok") == 2
    assert live["peak"] == 2


def test_demo_accounts_may_preview_but_not_build(env):
    from _project_world import add_user

    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "mine", recipe_for(orders, custs))["id"])
    uid, dh = add_user(ws, "demo@demo.invalid", "editor")
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import User

    with _session() as db:
        u = db.get(User, uid)
        u.is_demo = True
        u.demo_expires_at = datetime.now(UTC) + timedelta(hours=1)
        db.commit()
    rec = recipe_for(orders, custs)
    base = f"/api/v1/workspaces/{ws}/data-prep"
    assert client.post(f"{base}/preview", headers=dh, json={"recipe": rec}).status_code == 200
    calls = [
        client.post(base, headers=dh, json={"name": "d", "recipe": rec}),
        client.put(f"/api/v1/data-sources/{ds['id']}/recipe", headers=dh, json={"recipe": rec}),
        client.post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=dh),
    ]
    for r in calls:
        assert r.status_code == 403 and r.json()["detail"]["code"] == "demo_restricted"
    assert client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=dh).status_code == 200


def test_a_build_in_a_demo_workspace_stays_under_the_demo_size_cap(env, monkeypatch):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from _project_world import add_user

    from pycaret_server.db import User, Workspace

    uid, _ = add_user(None, "owner@demo.invalid", None)
    with _session() as db:
        u = db.get(User, uid)
        u.is_demo = True
        db.get(Workspace, ws).created_by = uid
        db.commit()
    _set_env(monkeypatch, PYCARET_DEMO_MAX_UPLOAD_BYTES="20")
    done = wait_built(env, create(env, "toobig", recipe_for(orders, custs))["id"])
    assert done["config"]["status"] == "failed"
    assert done["config"]["error"]["code"] == "demo_restricted"


def test_a_build_counts_against_the_storage_cap_by_the_bytes_it_adds(env, monkeypatch):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.billing import plans

    asked: list[int] = []
    mode = {"full": True}

    def storage(db, workspace_id, adding=0):  # noqa: ARG001
        asked.append(adding)
        if mode["full"]:
            raise plans.PlanLimitExceeded(limit="storage", current=10, max_=5, plan="free")

    monkeypatch.setattr(plans, "check_storage_left", storage)
    done = wait_built(env, create(env, "nospace", recipe_for(orders, custs))["id"])
    assert done["config"]["status"] == "failed" and done["config"]["error"]["code"] == "plan_limit"
    assert asked and asked[0] > 0
    # a rebuild only needs the growth over the file it replaces
    mode["full"] = False
    ok = wait_built(env, create(env, "fine", recipe_for(orders, custs))["id"])
    asked.clear()
    client.post(f"/api/v1/data-sources/{ok['id']}/recompute", headers=headers)
    time.sleep(0.5)
    wait_built(env, ok["id"])
    assert asked == [0]


def test_inputs_moved_or_deleted_after_the_recipe_was_saved_fail_the_build(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "mine", recipe_for(orders, custs))["id"])
    from pycaret_server.db import DataSource, Workspace

    with _session() as db:
        other = Workspace(name="Other", created_by=db.get(DataSource, orders["id"]).created_by)
        db.add(other)
        db.flush()
        db.get(DataSource, orders["id"]).workspace_id = other.id
        db.commit()
    assert client.post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=headers).status_code == 202
    done = wait_built(env, ds["id"])
    assert done["config"]["status"] == "failed"
    assert done["config"]["error"]["code"] == "dataprep_input_not_found"


def test_excel_and_parquet_inputs_are_refused_with_a_code(env):
    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.db import DataSource

    with _session() as db:
        db.get(DataSource, custs["id"]).kind = "excel_upload"
        db.commit()
    url = f"/api/v1/workspaces/{ws}/data-prep"
    r = client.post(f"{url}/preview", headers=headers, json={"recipe": recipe_for(orders, custs)})
    assert r.status_code == 422 and r.json()["code"] == "dataprep_input_format"
    r = client.post(
        url, headers=headers, json={"name": "x", "recipe": recipe_for(orders, custs)}
    )
    assert r.status_code == 422 and r.json()["code"] == "dataprep_input_format"


def test_an_edit_refused_because_the_dataset_is_building_changes_nothing(env, monkeypatch):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    from pycaret_server.dataprep import service

    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    ds = create(env, "busy", recipe_for(orders, custs))
    other = recipe_for(orders, custs)
    other["steps"] = other["steps"][:1]
    r = client.put(
        f"/api/v1/data-sources/{ds['id']}/recipe", headers=headers, json={"recipe": other}
    )
    assert r.status_code == 409 and r.json()["code"] == "dataprep_already_building"
    after = client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).json()
    assert len(after["config"]["recipe"]["steps"]) == 2


def test_dependents_follow_the_workspace_cap_and_the_rest_wait_their_turn(env, monkeypatch):
    client, headers, _ = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    names = ["d1", "d2", "d3"]
    ids = [
        wait_built(env, create(env, n, recipe_for(orders, custs), auto_recompute=True)["id"])["id"]
        for n in names
    ]
    from pycaret_server.dataprep import service
    from pycaret_server.db import DataSource

    _set_env(monkeypatch, PYCARET_DATAPREP_MAX_CONCURRENT_PER_WORKSPACE="1")
    queued: list[str] = []
    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: queued.append(ds_id))
    with _session() as db:
        src = db.get(DataSource, orders["id"])
        src.config = {**src.config, "sha256": "changed"}
        db.commit()
        assert service.queue_dependents(db, orders["id"], only_auto=True) == 1
        assert len(queued) == 1
        waiting = [i for i in ids if (db.get(DataSource, i).config or {}).get("deferred")]
        assert len(waiting) == 2
        # the running one finishes: the next held-back rebuild is queued, one at a time
        first = db.get(DataSource, queued[0])
        first.config = {**first.config, "status": "ready"}
        db.commit()
        assert service.drain_deferred(db, first.workspace_id) == 1
        assert len(queued) == 2


def test_the_child_gets_a_trimmed_environment_and_no_preexec_fn(monkeypatch):
    import subprocess
    import sys

    from pycaret_server.dataprep import service

    monkeypatch.setenv("PYCARET_SMTP_PASSWORD", "hunter2")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    monkeypatch.setenv("SOME_OTHER_TOKEN", "leak")
    monkeypatch.setenv("PYCARET_DATABASE_URL", "sqlite:///x.db")
    env_seen = {}
    kwargs_seen = {}
    real = subprocess.Popen

    def spy(cmd, **kw):
        env_seen.update(kw["env"])
        kwargs_seen.update(kw)
        return real([sys.executable, "-c", "pass"], **{**kw, "env": kw["env"]})

    monkeypatch.setattr(service.subprocess, "Popen", spy)
    assert service.run_isolated("x", 20, memory_mb=512)[0] is True
    assert "preexec_fn" not in kwargs_seen
    assert "PYCARET_SMTP_PASSWORD" not in env_seen and "SOME_OTHER_TOKEN" not in env_seen
    assert "AWS_SECRET_ACCESS_KEY" not in env_seen
    assert env_seen["PYCARET_DATABASE_URL"] == "sqlite:///x.db"
    assert env_seen["DATAPREP_CHILD_MEMORY_MB"] == "512"
    assert env_seen["OMP_NUM_THREADS"] == "1"
    assert int(env_seen["DATAPREP_CHILD_FILE_MB"]) > 0 and int(env_seen["DATAPREP_CHILD_CPU_SECONDS"]) > 0


@pytest.mark.skipif(__import__("os").name != "posix", reason="resource limits are POSIX only")
def test_the_child_limits_itself_at_start_up():
    import subprocess
    import sys

    code = (
        "import resource\n"
        "from pycaret_server.dataprep.build_main import apply_limits\n"
        "apply_limits()\n"
        "print(resource.getrlimit(resource.RLIMIT_FSIZE)[0], resource.getrlimit(resource.RLIMIT_CPU)[0])\n"
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        env={**__import__("os").environ, "DATAPREP_CHILD_FILE_MB": "7", "DATAPREP_CHILD_CPU_SECONDS": "99"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert out == [str(7 * 1024 * 1024), "99"]


def test_derivation_of_a_dataset_is_closed_to_non_members(env):
    from _project_world import add_user

    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "mine", recipe_for(orders, custs))["id"])
    _uid, outsider = add_user(None, "out2@example.com", None)
    r = client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=outsider)
    assert r.status_code == 403 and "orders" not in r.text


def test_the_child_env_holds_no_secret_and_carries_the_billing_flag(monkeypatch):
    from pycaret_server.dataprep import service

    secrets = {
        "PYCARET_STRIPE_SECRET_KEY": "sk_x",
        "PYCARET_STRIPE_WEBHOOK_SECRET": "whsec_x",
        "PYCARET_ONVO_SECRET_KEY": "onvo_x",
        "PYCARET_ONVO_WEBHOOK_SECRET": "w",
        "PYCARET_JWT_SECRET": "j" * 40,
        "PYCARET_SECRETS_KEY": "fernet",
        "PYCARET_SMTP_PASSWORD": "p",
        "PYCARET_GOOGLE_CLIENT_SECRET": "g",
        "PYCARET_LLM_OPENAI_API_KEY": "k",
        "PYCARET_STORAGE_ACCESS_KEY": "a",
        "PYCARET_STORAGE_SECRET_KEY": "s",
        "AWS_SECRET_ACCESS_KEY": "aws",
    }
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    for k, v in secrets.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PYCARET_DATABASE_URL", "sqlite:///x.db")
    monkeypatch.setattr(
        type(service.get_settings()), "billing_enabled", property(lambda self: True)
    )
    env = service._child_env("/tmp/x", 512)
    for name in secrets:
        assert name not in env
    assert env["PYCARET_ENVIRONMENT"] == "dev"
    assert env["PYCARET_DATAPREP_CHILD_BILLING"] == "1"
    assert env["PYCARET_DATABASE_URL"] == "sqlite:///x.db"  # the child reads the data source row
    # a remote object store is the one case where its keys must reach the child
    monkeypatch.setenv("PYCARET_STORAGE_BACKEND", "s3")
    get_settings.cache_clear()
    try:
        assert service._child_env("/tmp/x", 0)["PYCARET_STORAGE_SECRET_KEY"] == "s"
    finally:
        get_settings.cache_clear()


def test_the_billing_flag_alone_turns_the_child_plan_caps_on(monkeypatch):
    from pycaret_server.config import Settings

    base = {"environment": "dev"}
    assert Settings(**base).billing_enabled is False
    assert Settings(**base, dataprep_child_billing=True).billing_enabled is True
    assert Settings(**base, dataprep_child_billing=False).billing_enabled is False


def test_an_input_with_a_giant_text_cell_is_refused(env):
    client, headers, ws = env
    cell = b"x" * 150_000
    big = upload(env, "wide", b"a,b" + bytes([10]) + b"1," + cell + bytes([10]) + b"2,y" + bytes([10]))
    rec = {
        "version": 1,
        "inputs": [{"alias": "wide", "data_source_id": big["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "a"}]}],
    }
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    )
    assert r.status_code == 413 and r.json()["code"] == "dataprep_text_too_long"


# ------------------------------------------------------------ sweep-a leftovers


def _status_of(env, ds_id: str) -> dict:
    client, headers, _ = env
    return client.get(f"/api/v1/data-sources/{ds_id}", headers=headers).json()["config"]


def test_a_child_killed_at_the_memory_ceiling_reports_the_memory_cap(env, monkeypatch):
    """S9: a kill or a crash at the address-space ceiling is a memory problem, not a column-type one."""
    from pycaret_server.dataprep import service

    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    ds = create(env, "oom", recipe_for(orders, custs))
    _set_env(monkeypatch, PYCARET_DATAPREP_ISOLATE="true")
    for reason in ("exit -9", "exit 1", "exit 137"):
        monkeypatch.setattr(service, "run_isolated", lambda *a, _r=reason, **k: (False, _r))
        env[0].post(f"/api/v1/data-sources/{ds['id']}/recompute", headers=env[1])
        assert service.execute(ds["id"]) is False
        err = _status_of(env, ds["id"])["error"]
        assert err["code"] == "dataprep_memory_over_cap" and err["params"]["cap"] > 0
        assert err["params"]["reason"] == reason


def test_derivation_never_names_a_source_of_another_workspace(env):
    """S3: forged inputs pointing at another workspace's data source are reported as missing."""
    from pycaret_server.db import DataSource, Workspace

    client, headers, ws = env
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    ds = wait_built(env, create(env, "mine", recipe_for(orders, custs))["id"])
    with _session() as db:
        from pycaret_server.db import User

        other = Workspace(name="Other", created_by=db.query(User).first().id)
        db.add(other)
        db.flush()
        foreign = DataSource(
            created_by=db.query(User).first().id,
            workspace_id=other.id,
            name="TOP-SECRET-NAME",
            kind="derived",
            config={"status": "ready", "inputs": [], "rows": 99},
        )
        db.add(foreign)
        db.flush()
        mine = db.get(DataSource, ds["id"])
        cfg = dict(mine.config)
        cfg["inputs"] = [{"alias": "x", "data_source_id": foreign.id, "name": "x", "sha256": "z"}]
        mine.config = cfg
        db.commit()
        foreign_id = foreign.id
    body = client.get(f"/api/v1/data-sources/{ds['id']}/derivation", headers=headers).json()
    assert "TOP-SECRET-NAME" not in str(body)
    assert body["inputs"][0]["exists"] is False and body["inputs"][0]["kind"] is None
    assert foreign_id not in body["upstream"] and all(u["id"] != foreign_id for u in body["upstream"])
    with _session() as db:
        from pycaret_server.dataprep import service

        ups = service.upstream_ids(db, ds["id"], workspace_id=ws)
        assert foreign_id not in ups and ups <= {orders["id"], custs["id"]}


def test_parallel_requests_that_all_passed_admit_cannot_exceed_the_cap(env, monkeypatch):
    """S5: the cap is re-checked after the row is marked building."""
    from pycaret_server.dataprep import service

    client, headers, ws = env
    _set_env(monkeypatch, PYCARET_DATAPREP_MAX_CONCURRENT_PER_WORKSPACE="1")
    orders, custs = upload(env, "orders", ORDERS), upload(env, "custs", CUSTS)
    monkeypatch.setattr(service, "submit", lambda ds_id, job_id: None)
    first = create(env, "first", recipe_for(orders, custs))
    # every request passes admit() (it runs before any of them is marked building)
    monkeypatch.setattr(service, "admit", lambda *a, **k: None)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep",
        headers=headers,
        json={"name": "second", "recipe": recipe_for(orders, custs)},
    )
    assert r.status_code == 429 and r.json()["code"] == "dataprep_busy"
    with _session() as db:
        from pycaret_server.db import DataSource

        names = [d.name for d in db.query(DataSource).filter(DataSource.workspace_id == ws).all()]
    assert "second" not in names  # no stray draft is left behind
    assert _status_of(env, first["id"])["status"] == "building"
    # a recompute of another (finished) dataset is refused the same way and put back as it was
    with _session() as db:
        from pycaret_server.db import DataSource

        d = db.get(DataSource, first["id"])
        cfg = dict(d.config)
        cfg["status"] = "ready"
        d.config = cfg
        db.commit()
    third = create(env, "third", recipe_for(orders, custs))  # takes the one slot
    r = client.post(f"/api/v1/data-sources/{first['id']}/recompute", headers=headers)
    assert r.status_code == 429 and r.json()["code"] == "dataprep_busy"
    assert _status_of(env, first["id"])["status"] == "ready"
    assert _status_of(env, third["id"])["status"] == "building"


def test_an_input_with_too_many_columns_is_refused_before_it_is_parsed(env, monkeypatch):
    """S-a: the header is checked first, then the table."""
    client, headers, ws = env
    _set_env(monkeypatch, PYCARET_DATAPREP_MAX_COLUMNS="5")
    head = ",".join(f"c{i}" for i in range(8))
    wide = upload(env, "wide", (head + chr(10) + ",".join("1" for _ in range(8)) + chr(10)).encode())
    rec = {
        "version": 1,
        "inputs": [{"alias": "wide", "data_source_id": wide["id"]}],
        "steps": [{"op": "sort", "by": [{"column": "c0"}]}],
    }
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    )
    assert r.status_code == 413 and r.json()["code"] == "dataprep_columns_over_cap"
    # a quoted comma in a name is not counted as a column
    ok = upload(env, "ok", b'"a,b",c,d' + bytes([10]) + b"1,2,3" + bytes([10]))
    rec["inputs"][0]["data_source_id"] = ok["id"]
    rec["steps"][0]["by"][0]["column"] = "c"
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-prep/preview", headers=headers, json={"recipe": rec}
    )
    assert r.status_code == 200, r.text
