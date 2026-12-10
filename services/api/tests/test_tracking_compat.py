"""The MLflow-protocol layer (/api/2.0/mlflow), exercised at the HTTP level (no mlflow install)."""

from __future__ import annotations

import pytest
from test_tracking import API, T, World, _h, client, make  # noqa: F401

M = "/api/2.0/mlflow"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


def _bearer_key(w: World, scopes=("track",), **kw) -> dict[str, str]:
    r = w.c.post(
        f"{API}/auth/api-keys",
        json={"name": "k", "scopes": list(scopes), "workspace_id": w.ws, **kw},
        headers=w.admin,
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_the_client_flow_works_with_a_bearer_key(w: World) -> None:
    c, h = w.c, _bearer_key(w)

    # set_experiment: get-by-name misses, then create
    r = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "iris"}, headers=h)
    assert r.status_code == 404 and r.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"
    assert "message" in r.json()
    eid = c.post(f"{M}/experiments/create", json={"name": "iris"}, headers=h).json()["experiment_id"]
    again = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "iris"}, headers=h)
    exp = again.json()["experiment"]
    assert exp["experiment_id"] == eid and exp["name"] == "iris" and exp["lifecycle_stage"] == "active"
    # a taken name is RESOURCE_ALREADY_EXISTS (HTTP 400); get-by-name finds it, so
    # "get or create" clients keep working
    dup = c.post(f"{M}/experiments/create", json={"name": "iris"}, headers=h)
    assert dup.status_code == 400 and dup.json()["error_code"] == "RESOURCE_ALREADY_EXISTS"
    assert c.get(f"{M}/experiments/get", params={"experiment_id": eid}, headers=h).status_code == 200

    # start_run
    run = c.post(
        f"{M}/runs/create",
        json={
            "experiment_id": eid,
            "start_time": 1_700_000_000_000,
            "tags": [{"key": "mlflow.runName", "value": "first"}, {"key": "team", "value": "ml"}],
        },
        headers=h,
    ).json()["run"]
    rid = run["info"]["run_id"]
    assert run["info"]["status"] == "RUNNING" and run["info"]["run_name"] == "first"
    assert run["info"]["start_time"] == 1_700_000_000_000

    # the logging calls
    assert c.post(f"{M}/runs/log-parameter", json={"run_id": rid, "key": "lr", "value": "0.1"}, headers=h).json() == {}
    assert c.post(f"{M}/runs/set-tag", json={"run_id": rid, "key": "stage", "value": "dev"}, headers=h).json() == {}
    assert (
        c.post(
            f"{M}/runs/log-metric",
            json={"run_id": rid, "key": "loss", "value": 0.5, "timestamp": 1_700_000_001_000, "step": 0},
            headers=h,
        ).status_code
        == 200
    )
    r = c.post(
        f"{M}/runs/log-batch",
        json={
            "run_id": rid,
            "metrics": [
                {"key": "loss", "value": 0.3, "timestamp": 1_700_000_002_000, "step": 1},
                {"key": "acc", "value": 0.9, "timestamp": 1_700_000_002_000, "step": 1},
            ],
            "params": [{"key": "epochs", "value": "5"}],
            "tags": [{"key": "mlflow.source.name", "value": "train.py"}],
        },
        headers=h,
    )
    assert r.status_code == 200 and r.json() == {}

    # end_run
    r = c.post(
        f"{M}/runs/update",
        json={"run_id": rid, "status": "FINISHED", "end_time": 1_700_000_009_000},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["run_info"]["status"] == "FINISHED"
    assert r.json()["run_info"]["end_time"] == 1_700_000_009_000

    got = c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"]
    data = got["data"]
    assert {p["key"]: p["value"] for p in data["params"]} == {"lr": "0.1", "epochs": "5"}
    assert {t["key"]: t["value"] for t in data["tags"]}["stage"] == "dev"
    assert {m["key"]: m["value"] for m in data["metrics"]} == {"loss": 0.3, "acc": 0.9}
    hist = c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "loss"}, headers=h)
    assert [(m["step"], m["value"], m["timestamp"]) for m in hist.json()["metrics"]] == [
        (0, 0.5, 1_700_000_001_000),
        (1, 0.3, 1_700_000_002_000),
    ]

    # the same run through the native API, and in the project list with the badge
    native = c.get(f"{T}/runs/{rid}", headers=w.admin).json()
    assert native["source"] == "code" and native["status"] == "succeeded" and native["name"] == "first"
    items = c.get(f"{API}/projects/{native['project_id']}/runs", headers=w.admin).json()["items"]
    assert [i["source"] for i in items if i["id"] == rid] == ["code"]


@pytest.mark.parametrize("status,expected", [("FAILED", "failed"), ("KILLED", "cancelled")])
def test_update_maps_the_end_status(w: World, status, expected) -> None:
    h = _bearer_key(w)
    eid = w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=h).json()["experiment_id"]
    rid = w.c.post(f"{M}/runs/create", json={"experiment_id": eid}, headers=h).json()["run"]["info"]["run_id"]
    w.c.post(f"{M}/runs/update", json={"run_id": rid, "status": status}, headers=h)
    assert w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["status"] == expected


def test_x_api_key_header_and_session_tokens_also_work(w: World) -> None:
    key = w.key(["track"], workspace=True)
    r = w.c.post(f"{M}/experiments/create", json={"name": "a"}, headers=key)
    assert r.status_code == 200, r.text
    r = w.c.post(f"{M}/experiments/create", json={"name": "b"}, headers=w.admin)  # a JWT
    assert r.status_code == 200, r.text


def test_experiment_names_with_a_project_prefix(w: World) -> None:
    h = _bearer_key(w)
    eid = w.c.post(f"{M}/experiments/create", json={"name": "proj/deep"}, headers=h).json()["experiment_id"]
    rows = w.c.get(f"{T}/projects/{w.project}/experiments", headers=w.admin).json()
    assert [(e["id"], e["name"]) for e in rows] == [(eid, "deep")]
    got = w.c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "proj/deep"}, headers=h)
    assert got.json()["experiment"]["name"] == "proj/deep"
    # an unknown project is an error, never an implicit project
    r = w.c.post(f"{M}/experiments/create", json={"name": "ghost/e"}, headers=h)
    assert r.status_code == 404 and r.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"
    # a plain name goes to the "Code runs" project, created on first use
    w.c.post(f"{M}/experiments/create", json={"name": "plain"}, headers=h)
    names = [p["name"] for p in w.c.get(f"{API}/workspaces/{w.ws}/projects", headers=w.admin).json()]
    assert "Code runs" in names


def test_errors_use_the_protocol_body(w: World) -> None:
    h = _bearer_key(w)
    eid = w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=h).json()["experiment_id"]
    rid = w.c.post(f"{M}/runs/create", json={"experiment_id": eid}, headers=h).json()["run"]["info"]["run_id"]
    cases = [
        (f"{M}/runs/log-metric", {"run_id": rid, "key": "m", "value": "NaN"}, 400, "INVALID_PARAMETER_VALUE"),
        (f"{M}/runs/log-metric", {"key": "m", "value": 1}, 400, "INVALID_PARAMETER_VALUE"),
        (f"{M}/runs/log-metric", {"run_id": "nope", "key": "m", "value": 1}, 404, "RESOURCE_DOES_NOT_EXIST"),
        (f"{M}/runs/log-parameter", {"run_id": rid, "key": "p", "value": "1"}, 200, None),
        (f"{M}/runs/log-parameter", {"run_id": rid, "key": "p", "value": "2"}, 400, "RESOURCE_ALREADY_EXISTS"),
        (f"{M}/runs/create", {}, 400, "INVALID_PARAMETER_VALUE"),
        (f"{M}/runs/create", {"experiment_id": "nope"}, 404, "RESOURCE_DOES_NOT_EXIST"),
    ]
    for url, body, status, error_code in cases:
        r = w.c.post(url, json=body, headers=h)
        assert r.status_code == status, (url, body, r.text)
        if error_code:
            assert r.json()["error_code"] == error_code and r.json()["message"]
    r = w.c.post(f"{M}/runs/log-metric", content=b"[1,2]", headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"


def test_auth_errors_use_the_protocol_body(w: World) -> None:
    r = w.c.post(f"{M}/experiments/create", json={"name": "e"})
    assert r.status_code == 401 and r.json()["error_code"] == "UNAUTHENTICATED"
    r = w.c.post(
        f"{M}/experiments/create", json={"name": "e"}, headers={"Authorization": "Bearer pck_wrong"}
    )
    assert r.status_code == 401 and r.json()["error_code"] == "UNAUTHENTICATED"
    read_only = _bearer_key(w, scopes=("read",))
    r = w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=read_only)
    assert r.status_code == 403 and r.json()["error_code"] == "PERMISSION_DENIED"
    # a read key may read
    r = w.c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "zzz"}, headers=read_only)
    assert r.status_code == 404


def test_a_key_of_another_scope_is_refused(w: World) -> None:
    for scopes in (("predict",), ("llm",)):
        h = _bearer_key(w, scopes=scopes)
        r = w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=h)
        assert r.status_code == 403, scopes


def test_ambiguous_workspace_is_a_clear_error(w: World) -> None:
    other = w.c.post(f"{API}/workspaces", json={"name": "second"}, headers=w.admin)
    assert other.status_code in (200, 201), other.text
    unbound = w.c.post(
        f"{API}/auth/api-keys", json={"name": "k", "scopes": ["track"]}, headers=w.admin
    ).json()["token"]
    r = w.c.post(
        f"{M}/experiments/create", json={"name": "e"}, headers={"Authorization": f"Bearer {unbound}"}
    )
    assert r.status_code == 400 and "workspace" in r.json()["message"]
    bound = _bearer_key(w)
    assert w.c.post(f"{M}/experiments/create", json={"name": "e"}, headers=bound).status_code == 200


def test_caps_apply_to_the_compat_calls_too(make) -> None:  # noqa: F811
    c = make(PYCARET_TRACKING_MAX_PARAMS_PER_RUN="2", PYCARET_TRACKING_MAX_BATCH_METRICS="2")
    w = World(c)
    h = _bearer_key(w)
    eid = c.post(f"{M}/experiments/create", json={"name": "e"}, headers=h).json()["experiment_id"]
    rid = c.post(f"{M}/runs/create", json={"experiment_id": eid}, headers=h).json()["run"]["info"]["run_id"]
    r = c.post(
        f"{M}/runs/log-batch",
        json={"run_id": rid, "params": [{"key": f"p{i}", "value": "1"} for i in range(3)]},
        headers=h,
    )
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    r = c.post(
        f"{M}/runs/log-batch",
        json={"run_id": rid, "metrics": [{"key": "m", "value": 1, "step": i} for i in range(3)]},
        headers=h,
    )
    assert r.status_code == 400


def test_calls_outside_the_protocol_do_not_exist(w: World) -> None:
    h = _bearer_key(w)
    for method, path in (
        ("POST", "runs/bulk-delete"),
        ("POST", "experiments/purge"),
        ("GET", "experiments/list-all"),
        ("POST", "runs/log-artifact"),
    ):
        r = w.c.request(method, f"{M}/{path}", json={}, headers=h)
        assert r.status_code in (404, 405), (path, r.status_code)


def test_get_or_create_clients_find_the_existing_experiment(w: World) -> None:
    """The client pattern: get-by-name first, create only when missing; a create race answers
    RESOURCE_ALREADY_EXISTS and the client looks the name up again."""
    c, h = w.c, _bearer_key(w)

    def get_or_create(name: str) -> str:
        got = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": name}, headers=h)
        if got.status_code == 200:
            return got.json()["experiment"]["experiment_id"]
        assert got.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"
        made = c.post(f"{M}/experiments/create", json={"name": name}, headers=h)
        if made.status_code == 400 and made.json()["error_code"] == "RESOURCE_ALREADY_EXISTS":
            return get_or_create(name)
        assert made.status_code == 200, made.text
        return made.json()["experiment_id"]

    first = get_or_create("churn")
    assert get_or_create("churn") == first
    assert get_or_create("proj/deep") == get_or_create("proj/deep")
    dup = c.post(f"{M}/experiments/create", json={"name": "proj/deep"}, headers=h)
    assert dup.status_code == 400 and dup.json()["error_code"] == "RESOURCE_ALREADY_EXISTS"

    # a deleted experiment still holds its name, and get-by-name says it is deleted
    assert c.post(f"{M}/experiments/delete", json={"experiment_id": first}, headers=h).status_code == 200
    dup = c.post(f"{M}/experiments/create", json={"name": "churn"}, headers=h)
    assert dup.json()["error_code"] == "RESOURCE_ALREADY_EXISTS"
    got = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "churn"}, headers=h)
    assert got.json()["experiment"]["lifecycle_stage"] == "deleted"
