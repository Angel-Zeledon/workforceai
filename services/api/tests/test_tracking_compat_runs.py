"""The MLflow-protocol layer, wide: search, nested runs, lifecycle, history, artifacts, logged models.

Hand-written request / response fixtures (``fixtures/mlflow_protocol/compat_*.json``) are replayed
against the TestClient; the rest checks behaviour. No ``mlflow`` package is used anywhere.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_tracking import API, PW, T, World, _h, client, make  # noqa: F401
from test_tracking_compat import _bearer_key

M = "/api/2.0/mlflow"
MA = "/api/2.0/mlflow-artifacts/artifacts"
FIX = Path(__file__).parent / "fixtures" / "mlflow_protocol"


@pytest.fixture
def w(client) -> World:  # noqa: F811
    return World(client)


# ------------------------------------------------------------ fixture replay


def _sub(obj: Any, ctx: dict[str, Any]) -> Any:
    if isinstance(obj, str):
        for k, v in ctx.items():
            obj = obj.replace("${" + k + "}", str(v))
        return obj
    if isinstance(obj, list):
        return [_sub(i, ctx) for i in obj]
    if isinstance(obj, dict):
        return {k: _sub(v, ctx) for k, v in obj.items()}
    return obj


def _dig(obj: Any, path: str) -> Any:
    for part in path.split("."):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def _shape(shape: Any, value: Any, where: str = "$") -> None:
    """Check ``value`` against a tiny shape language: type names, ``a|b``, ``[elem]``, ``{key: shape}``."""
    if isinstance(shape, str):
        if shape == "any":
            return
        checks = {
            "null": lambda v: v is None,
            "str": lambda v: isinstance(v, str),
            "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "num": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "bool": lambda v: isinstance(v, bool),
            "list": lambda v: isinstance(v, list),
            "dict": lambda v: isinstance(v, dict),
        }
        assert any(checks[t](value) for t in shape.split("|")), f"{where}: expected {shape}, got {value!r}"
    elif isinstance(shape, list):
        assert isinstance(value, list), f"{where}: expected a list, got {value!r}"
        for i, item in enumerate(value):
            _shape(shape[0], item, f"{where}[{i}]")
    else:
        assert isinstance(value, dict), f"{where}: expected an object, got {value!r}"
        for key, sub in shape.items():
            name = key.lstrip("?")
            if name not in value:
                assert key.startswith("?"), f"{where}: missing field {name}"
                continue
            _shape(sub, value[name], f"{where}.{name}")


def _request(c, h, step: dict[str, Any], ctx: dict[str, Any]):
    base = MA if step.get("base") == "artifacts" else M
    kwargs: dict[str, Any] = {}
    if "query" in step:
        kwargs["params"] = _sub(step["query"], ctx)
    if "json" in step:
        kwargs["json"] = _sub(step["json"], ctx)
    if "content" in step:
        kwargs["content"] = step["content"].encode()
    return c.request(step["method"], base + _sub(step.get("path", ""), ctx), headers=h, **kwargs)


def _replay(w: World, h: dict[str, str], name: str) -> dict[str, Any]:
    steps = json.loads((FIX / name).read_text(encoding="utf-8"))["steps"]
    ctx: dict[str, Any] = {}
    for step in steps:
        r = _request(w.c, h, step, ctx)
        label = f"{name}: {step['name']}: {r.text[:300]}"
        assert r.status_code == step["status"], label
        if "body_equals" in step:
            assert r.content == step["body_equals"].encode(), label
            continue
        body = r.json()
        if "exact" in step:
            assert body == step["exact"], label
        if "shape" in step:
            _shape(step["shape"], body)
        for var, path in step.get("save", {}).items():
            ctx[var] = _dig(body, path)
        for path, want in step.get("equals", {}).items():
            assert _dig(body, path) == _sub(want, ctx), f"{label} ({path})"
    return ctx


def test_fixture_session_of_runs(w: World) -> None:
    ctx = _replay(w, _bearer_key(w), "compat_flow_runs.json")
    # what the client logged is what the native API shows
    native = w.c.get(f"{T}/runs/{ctx['rid']}", headers=w.admin).json()
    assert native["notes"] == "fixture notes" and native["name"] == "fx-run" and native["deleted"] is False


def test_fixture_session_of_logged_models(w: World) -> None:
    ctx = _replay(w, _bearer_key(w), "compat_flow_models.json")
    got = w.c.get(f"{M}/logged-models/{ctx['mid']}/artifacts/files", params={"artifact_file_path": "MLmodel"}, headers=_bearer_key(w))
    assert got.status_code == 200 and got.content == b"flavors: {}"
    nested = w.c.get(f"{MA}/{ctx['exp']}/models/{ctx['mid']}/artifacts/data/model.bin", headers=_bearer_key(w))
    assert nested.content == b"binary-ish"


def test_error_fixtures_use_the_protocol_body(w: World) -> None:
    h = _bearer_key(w)
    for case in json.loads((FIX / "compat_errors.json").read_text(encoding="utf-8"))["cases"]:
        r = _request(w.c, h, case, {})
        assert r.status_code == case["status"], (case, r.text)
        body = r.json()
        assert set(body) == {"error_code", "message"} and body["message"], case
        assert body["error_code"] == case["error_code"], case


# ------------------------------------------------------------------ helpers


def _post(c, h, path: str, body: dict[str, Any] | None = None):
    return c.post(f"{M}/{path}", json=body or {}, headers=h)


def _exp(c, h, name: str = "e") -> str:
    r = _post(c, h, "experiments/create", {"name": name})
    assert r.status_code == 200, r.text
    return r.json()["experiment_id"]


def _run(c, h, eid: str, **body: Any) -> str:
    r = _post(c, h, "runs/create", {"experiment_id": eid, **body})
    assert r.status_code == 200, r.text
    return r.json()["run"]["info"]["run_id"]


def _log(c, h, rid: str, **body: Any) -> None:
    r = _post(c, h, "runs/log-batch", {"run_id": rid, **body})
    assert r.status_code == 200, r.text


def _names(r) -> list[str]:
    assert r.status_code == 200, r.text
    return [x["info"]["run_name"] for x in r.json()["runs"]]


def _tags(run: dict[str, Any]) -> dict[str, str]:
    return {t["key"]: t["value"] for t in run["data"]["tags"]}


# ---------------------------------------------------------------- run search


def test_run_search_filters_orders_and_pages(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    accs = [0.1, 0.9, 0.5, 0.7, 0.3]
    for i, acc in enumerate(accs):
        rid = _run(c, h, eid, tags=[{"key": "mlflow.runName", "value": f"r{i}"}])
        _log(
            c, h, rid,
            metrics=[{"key": "acc", "value": acc, "timestamp": 1_700_000_000_000 + i, "step": 0}],
            params=[{"key": "model", "value": "a" if i % 2 == 0 else "b"}],
        )

    def search(**body: Any):
        return _post(c, h, "runs/search", {"experiment_ids": [eid], **body})

    # order by a metric and page through all five
    seen: list[str] = []
    token = None
    pages = 0
    while True:
        r = search(order_by=["metrics.acc DESC"], max_results=2, **({"page_token": token} if token else {}))
        seen += _names(r)
        pages += 1
        token = r.json().get("next_page_token")
        if not token:
            break
    assert seen == ["r1", "r3", "r2", "r4", "r0"] and pages == 3

    assert sorted(_names(search(filter="metrics.acc >= 0.5"))) == ["r1", "r2", "r3"]
    assert sorted(_names(search(filter="params.model = 'a'"))) == ["r0", "r2", "r4"]
    assert _names(search(filter="tags.mlflow.runName = 'r2'")) == ["r2"]
    assert _names(search(filter='tags."mlflow.runName" = \'r4\'')) == ["r4"]
    assert _names(search(filter="attributes.run_name = 'r1'")) == ["r1"]
    assert sorted(_names(search(filter="tags.mlflow.runName like 'r%' and metrics.acc < 0.4"))) == ["r0", "r4"]
    assert _names(search(order_by=["tags.mlflow.runName ASC"])) == ["r0", "r1", "r2", "r3", "r4"]
    assert _names(search(order_by=["attributes.start_time DESC"]))[0] == "r4"
    assert _names(search(filter="attributes.status = 'RUNNING'", max_results=1)) != []

    # a page token belongs to its search
    first = search(order_by=["metrics.acc DESC"], max_results=2).json()["next_page_token"]
    r = search(order_by=["metrics.acc ASC"], max_results=2, page_token=first)
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    r = search(filter="metrics.acc >>> 1")
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"

    # views
    gone = search(filter="tags.mlflow.runName = 'r0'").json()["runs"][0]["info"]["run_id"]
    assert _post(c, h, "runs/delete", {"run_id": gone}).status_code == 200
    assert len(search().json()["runs"]) == 4
    assert _names(search(run_view_type="DELETED_ONLY")) == ["r0"]
    assert len(search(run_view_type="ALL").json()["runs"]) == 5
    assert search(run_view_type="NOPE").status_code == 400


# ---------------------------------------------------------- nested runs, notes


def test_nested_runs_and_notes_through_special_tags(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    parent = _run(c, h, eid, tags=[{"key": "mlflow.runName", "value": "sweep"}])
    child = _run(c, h, eid, tags=[{"key": "mlflow.parentRunId", "value": parent}, {"key": "k", "value": "v"}])

    got = c.get(f"{M}/runs/get", params={"run_id": child}, headers=h).json()["run"]
    assert _tags(got)["mlflow.parentRunId"] == parent and _tags(got)["k"] == "v"
    kids = _post(c, h, "runs/search", {"experiment_ids": [eid], "filter": f"tags.mlflow.parentRunId = '{parent}'"})
    assert [r["info"]["run_id"] for r in kids.json()["runs"]] == [child]
    native = c.get(f"{T}/runs/{child}", headers=w.admin).json()
    assert native["parent_run_id"] == parent

    # notes through a tag, and back
    note = "# findings\n\nbest so far"
    assert _post(c, h, "runs/set-tag", {"run_id": child, "key": "mlflow.note.content", "value": note}).status_code == 200
    assert c.get(f"{T}/runs/{child}", headers=w.admin).json()["notes"] == note
    got = c.get(f"{M}/runs/get", params={"run_id": child}, headers=h).json()["run"]
    assert _tags(got)["mlflow.note.content"] == note

    # name through a tag; run name tag is not a stored tag row
    assert _post(c, h, "runs/set-tag", {"run_id": child, "key": "mlflow.runName", "value": "fold-1"}).status_code == 200
    assert c.get(f"{T}/runs/{child}", headers=w.admin).json()["name"] == "fold-1"
    r = _post(c, h, "runs/log-batch", {"run_id": child, "tags": [{"key": "mlflow.runName", "value": "fold-2"}]})
    assert r.status_code == 200
    got = c.get(f"{M}/runs/get", params={"run_id": child}, headers=h).json()["run"]
    assert got["info"]["run_name"] == "fold-2" and _tags(got)["mlflow.runName"] == "fold-2"

    # a parent that makes no sense is refused
    assert _post(c, h, "runs/set-tag", {"run_id": child, "key": "mlflow.parentRunId", "value": child}).status_code == 400
    assert _post(c, h, "runs/set-tag", {"run_id": child, "key": "mlflow.parentRunId", "value": "nope"}).status_code == 400
    bad = _post(c, h, "runs/create", {"experiment_id": eid, "tags": [{"key": "mlflow.parentRunId", "value": "nope"}]})
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    count = _post(c, h, "runs/search", {"experiment_ids": [eid]}).json()["runs"]
    assert len(count) == 2  # the refused create left no run behind

    # delete-tag clears the special ones, and plain tags
    assert _post(c, h, "runs/delete-tag", {"run_id": child, "key": "mlflow.parentRunId"}).status_code == 200
    assert _post(c, h, "runs/delete-tag", {"run_id": child, "key": "mlflow.note.content"}).status_code == 200
    assert _post(c, h, "runs/delete-tag", {"run_id": child, "key": "k"}).status_code == 200
    native = c.get(f"{T}/runs/{child}", headers=w.admin).json()
    assert native["parent_run_id"] is None and not native["notes"]
    miss = _post(c, h, "runs/delete-tag", {"run_id": child, "key": "k"})
    assert miss.status_code == 404 and miss.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"


# -------------------------------------------------------------- lifecycle


def test_deleted_runs_and_experiments_answer_invalid_state(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h, "life")
    rid = _run(c, h, eid)
    assert _post(c, h, "runs/delete", {"run_id": rid}).json() == {}
    got = c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"]
    assert got["info"]["lifecycle_stage"] == "deleted"
    writes = [
        ("runs/log-metric", {"run_id": rid, "key": "m", "value": 1}),
        ("runs/log-parameter", {"run_id": rid, "key": "p", "value": "1"}),
        ("runs/set-tag", {"run_id": rid, "key": "t", "value": "1"}),
        ("runs/log-batch", {"run_id": rid, "params": [{"key": "q", "value": "1"}]}),
        ("runs/log-inputs", {"run_id": rid, "datasets": []}),
        ("runs/log-model", {"run_id": rid, "model_json": "{}"}),
        ("runs/update", {"run_id": rid, "status": "FINISHED"}),
        ("runs/delete-tag", {"run_id": rid, "key": "t"}),
    ]
    for path, body in writes:
        r = _post(c, h, path, body)
        assert r.status_code == 400 and r.json()["error_code"] == "INVALID_STATE", (path, r.text)
    up = c.put(f"{MA}/{eid}/{rid}/artifacts/a.txt", content=b"x", headers=h)
    assert up.status_code == 400 and up.json()["error_code"] == "INVALID_STATE"
    assert _post(c, h, "runs/restore", {"run_id": rid}).json() == {}
    assert _post(c, h, "runs/log-metric", {"run_id": rid, "key": "m", "value": 1}).status_code == 200
    assert _post(c, h, "runs/delete", {"run_id": rid}).status_code == 200  # twice is fine
    assert _post(c, h, "runs/delete", {"run_id": rid}).status_code == 200

    # an experiment
    assert _post(c, h, "experiments/delete", {"experiment_id": eid}).json() == {}
    assert c.get(f"{M}/experiments/get", params={"experiment_id": eid}, headers=h).json()["experiment"][
        "lifecycle_stage"
    ] == "deleted"
    r = _post(c, h, "runs/create", {"experiment_id": eid})
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_STATE"
    assert _post(c, h, "experiments/restore", {"experiment_id": eid}).json() == {}
    assert _post(c, h, "runs/create", {"experiment_id": eid}).status_code == 200


# ------------------------------------------------------------ experiments


def test_experiment_search_update_and_tags(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    ids = {n: _exp(c, h, n) for n in ("alpha", "beta", "gamma")}
    assert _post(c, h, "experiments/set-experiment-tag", {"experiment_id": ids["beta"], "key": "team", "value": "x"}).json() == {}

    def search(**body: Any):
        r = _post(c, h, "experiments/search", body)
        assert r.status_code == 200, r.text
        return r.json()

    assert [e["name"] for e in search(order_by=["name DESC"])["experiments"]] == ["gamma", "beta", "alpha"]
    assert [e["name"] for e in search(order_by=["creation_time ASC", "name ASC"])["experiments"]][0] in ("alpha", "beta", "gamma")
    first = search(order_by=["name DESC"], max_results=2)
    assert [e["name"] for e in first["experiments"]] == ["gamma", "beta"] and first["next_page_token"]
    second = search(order_by=["name DESC"], max_results=2, page_token=first["next_page_token"])
    assert [e["name"] for e in second["experiments"]] == ["alpha"] and "next_page_token" not in second
    assert [e["name"] for e in search(filter="name LIKE 'a%'")["experiments"]] == ["alpha"]
    assert [e["name"] for e in search(filter="attribute.name = 'beta'")["experiments"]] == ["beta"]
    assert [e["name"] for e in search(filter="tags.team = 'x'")["experiments"]] == ["beta"]
    assert search(filter="tags.team = 'y'")["experiments"] == []
    assert len(search(filter="creation_time > 0")["experiments"]) == 3
    assert len(search(filter="attribute.creation_time > 99999999999999")["experiments"]) == 0
    beta = search(filter="name = 'beta'")["experiments"][0]
    assert beta["tags"] == [{"key": "team", "value": "x"}] and beta["artifact_location"] == f"mlflow-artifacts:/{ids['beta']}"

    # rename; a taken name is a conflict
    assert _post(c, h, "experiments/update", {"experiment_id": ids["beta"], "new_name": "beta2"}).json() == {}
    got = c.get(f"{M}/experiments/get-by-name", params={"experiment_name": "beta2"}, headers=h)
    assert got.json()["experiment"]["experiment_id"] == ids["beta"]
    clash = _post(c, h, "experiments/update", {"experiment_id": ids["alpha"], "new_name": "gamma"})
    assert clash.status_code == 409 and clash.json()["error_code"] == "RESOURCE_ALREADY_EXISTS"
    assert _post(c, h, "experiments/update", {"experiment_id": ids["alpha"]}).status_code == 400

    # delete tag, delete / restore and the views
    assert _post(c, h, "experiments/delete-experiment-tag", {"experiment_id": ids["beta"], "key": "team"}).json() == {}
    assert search(filter="tags.team = 'x'")["experiments"] == []
    assert _post(c, h, "experiments/delete", {"experiment_id": ids["alpha"]}).json() == {}
    assert sorted(e["name"] for e in search()["experiments"]) == ["beta2", "gamma"]
    gone = search(view_type="DELETED_ONLY")["experiments"]
    assert [(e["name"], e["lifecycle_stage"]) for e in gone] == [("alpha", "deleted")]
    assert len(search(view_type="ALL")["experiments"]) == 3
    assert _post(c, h, "experiments/restore", {"experiment_id": ids["alpha"]}).json() == {}
    assert len(search()["experiments"]) == 3

    # a project prefix: the project is part of the name and cannot change by renaming
    pid = _exp(c, h, "proj/deep")
    names = [e["name"] for e in search()["experiments"]]
    assert "proj/deep" in names
    moved = _post(c, h, "experiments/update", {"experiment_id": pid, "new_name": "other/deep"})
    assert moved.status_code == 400
    assert _post(c, h, "experiments/update", {"experiment_id": pid, "new_name": "proj/deeper"}).status_code == 200


# ------------------------------------------------------------ inputs, models


def test_log_inputs_keeps_json_parsed_and_text_as_text(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    rid = _run(c, h, _exp(c, h))
    ds = {"name": "d", "digest": "x1", "source_type": "s3", "source": "s3://b/k", "schema": "{\"cols\": [1, 2]}", "profile": "n/a"}
    body = {"run_id": rid, "datasets": [{"tags": [{"key": "mlflow.data.context", "value": "eval"}], "dataset": ds}]}
    assert _post(c, h, "runs/log-inputs", body).json() == {}
    assert _post(c, h, "runs/log-inputs", body).json() == {}  # the same input twice is one input
    got = c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"]
    inputs = got["inputs"]["dataset_inputs"]
    assert len(inputs) == 1
    assert json.loads(inputs[0]["dataset"]["schema"]) == {"cols": [1, 2]}
    assert inputs[0]["dataset"]["profile"] == "n/a"
    assert inputs[0]["tags"] == [{"key": "mlflow.data.context", "value": "eval"}]
    # searchable by the dataset fields of the filter language
    r = _post(c, h, "runs/search", {"experiment_ids": [got["info"]["experiment_id"]], "filter": "datasets.name = 'd'"})
    assert [x["info"]["run_id"] for x in r.json()["runs"]] == [rid]
    assert _post(c, h, "runs/log-inputs", {"run_id": rid, "datasets": [{"tags": []}]}).status_code == 400


def test_log_model_history_tag_stays_under_the_tag_cap(make) -> None:  # noqa: F811
    w = World(make(PYCARET_TRACKING_MAX_TAG_VALUE_LENGTH="300"))
    c, h = w.c, _bearer_key(w)
    rid = _run(c, h, _exp(c, h))
    for i in range(4):
        entry = json.dumps({"artifact_path": f"m{i}", "n": i, "pad": "x" * 100})
        assert _post(c, h, "runs/log-model", {"run_id": rid, "model_json": entry}).status_code == 200
    tag = _tags(c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"])["mlflow.log-model.history"]
    history = json.loads(tag)
    assert len(tag) <= 300 and 1 <= len(history) < 4 and history[-1]["n"] == 3
    assert _post(c, h, "runs/log-model", {"run_id": rid, "model_json": "not json"}).status_code == 400
    assert _post(c, h, "runs/log-model", {"run_id": rid, "model_json": "[1]"}).status_code == 400


# ---------------------------------------------------------------- metrics


def test_metric_history_pages_exactly(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    rid = _run(c, h, _exp(c, h))
    order = [(3, 30.0), (0, 0.0), (1, 10.0), (2, 20.0), (3, 30.5), (4, 40.0), (5, 50.0)]
    _log(c, h, rid, metrics=[{"key": "m", "value": v, "timestamp": 1000 + i, "step": s} for i, (s, v) in enumerate(order)])
    _log(c, h, rid, metrics=[{"key": "other", "value": 1.0, "timestamp": 1, "step": 0}])

    def page(token=None, **extra: Any):
        params = {"run_id": rid, "metric_key": "m", "max_results": 3, **extra}
        if token:
            params["page_token"] = token
        r = c.get(f"{M}/metrics/get-history", params=params, headers=h)
        assert r.status_code == 200, r.text
        return r.json()

    one = page()
    assert [(p["step"], p["value"]) for p in one["metrics"]] == [(0, 0.0), (1, 10.0), (2, 20.0)]
    two = page(one["next_page_token"])
    assert [(p["step"], p["value"]) for p in two["metrics"]] == [(3, 30.0), (3, 30.5), (4, 40.0)]
    three = page(two["next_page_token"])
    assert [(p["step"], p["value"]) for p in three["metrics"]] == [(5, 50.0)] and "next_page_token" not in three
    whole = c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "m"}, headers=h).json()
    assert len(whole["metrics"]) == 7 and "next_page_token" not in whole

    r = c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "m", "page_token": "garbage"}, headers=h)
    assert r.status_code == 400 and r.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    r = c.get(
        f"{M}/metrics/get-history",
        params={"run_id": rid, "metric_key": "other", "page_token": one["next_page_token"]},
        headers=h,
    )
    assert r.status_code == 400  # a token belongs to its metric
    r = c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "m", "max_results": 0}, headers=h)
    assert r.status_code == 400


def test_bulk_interval_samples_every_run(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    long_run, short_run = _run(c, h, eid), _run(c, h, eid)
    _log(c, h, long_run, metrics=[{"key": "loss", "value": 1.0 / (s + 1), "timestamp": s, "step": s} for s in range(100)])
    _log(c, h, short_run, metrics=[{"key": "loss", "value": 0.5, "timestamp": s, "step": s} for s in range(3)])

    def bulk(**params: Any):
        return c.get(f"{M}/metrics/get-history-bulk-interval", params={"metric_key": "loss", **params}, headers=h)

    r = bulk(run_ids=[long_run, short_run], max_results=10)
    assert r.status_code == 200, r.text
    points = r.json()["metrics"]
    mine = [p for p in points if p["run_id"] == long_run]
    assert 2 <= len(mine) <= 10 and mine[0]["step"] == 0 and mine[-1]["step"] == 99
    assert [p["step"] for p in mine] == sorted(p["step"] for p in mine)
    assert [p["step"] for p in points if p["run_id"] == short_run] == [0, 1, 2]
    assert all(set(p) == {"key", "value", "timestamp", "step", "run_id"} for p in points)

    window = bulk(run_ids=[long_run], start_step=50, end_step=59, max_results=100).json()["metrics"]
    assert [p["step"] for p in window] == list(range(50, 60))
    assert bulk(run_ids=[long_run]).status_code == 200  # the default sample size
    assert bulk(run_ids=[long_run], max_results=2501).status_code == 400
    assert bulk(run_ids=[long_run], max_results=0).status_code == 400
    assert bulk(run_ids=[f"r{i}" for i in range(101)]).status_code == 400
    assert bulk().status_code == 400
    missing = bulk(run_ids=["nope"])
    assert missing.status_code == 404 and missing.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"


# -------------------------------------------------------------- artifacts


def test_artifact_service_upload_list_download_delete(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    rid = _run(c, h, eid)
    base = f"{MA}/{eid}/{rid}/artifacts"
    assert c.put(f"{base}/top.txt", content=b"top", headers=h).json() == {}
    assert c.put(f"{base}/a/b/deep.txt", content=b"deep bytes", headers=h).status_code == 200
    assert c.put(f"{base}/a/side.csv", content=b"x,y\n1,2\n", headers=h).status_code == 200
    assert c.put(f"{base}/top.txt", content=b"replaced", headers=h).status_code == 200  # same path replaces

    root = c.get(MA, params={"path": f"{eid}/{rid}/artifacts"}, headers=h).json()["files"]
    assert {(f["path"], f["is_dir"]) for f in root} == {("top.txt", False), ("a", True)}
    assert {f["path"]: f.get("file_size") for f in root}["top.txt"] == len(b"replaced")
    sub = c.get(MA, params={"path": f"{eid}/{rid}/artifacts/a"}, headers=h).json()["files"]
    assert {(f["path"], f["is_dir"]) for f in sub} == {("b", True), ("side.csv", False)}
    assert c.get(f"{base}/a", headers=h).json() == {"files": sub}  # a folder path lists it
    assert c.get(MA, params={"path": f"{eid}/{rid}"}, headers=h).json()["files"] == [{"path": "artifacts", "is_dir": True}]

    got = c.get(f"{base}/a/b/deep.txt", headers=h)
    assert got.status_code == 200 and got.content == b"deep bytes"
    assert "attachment" in got.headers["content-disposition"]
    listing = c.get(f"{M}/artifacts/list", params={"run_id": rid, "path": "a"}, headers=h).json()
    assert listing["root_uri"] == f"mlflow-artifacts:/{eid}/{rid}/artifacts"
    assert {f["path"] for f in listing["files"]} == {"a/b", "a/side.csv"}
    # the same files the native API sees
    assert {f["name"] for f in c.get(f"{T}/runs/{rid}/files", headers=w.admin).json()} == {
        "top.txt", "a/b/deep.txt", "a/side.csv"
    }

    # wrong experiment id, bad paths, empty body
    other = _exp(c, h, "other")
    assert c.put(f"{MA}/{other}/{rid}/artifacts/x.txt", content=b"x", headers=h).status_code == 404
    assert c.get(f"{MA}/{other}/{rid}/artifacts/top.txt", headers=h).status_code == 404
    assert c.put(f"{MA}/{eid}/{rid}/nothing/x.txt", content=b"x", headers=h).status_code == 400
    assert c.put(f"{base}/", content=b"x", headers=h).status_code in (400, 404)
    empty = c.put(f"{base}/empty.txt", content=b"", headers=h)
    assert empty.status_code == 400 and empty.json()["error_code"] == "INVALID_PARAMETER_VALUE"
    assert c.get(f"{base}/missing.txt", headers=h).status_code == 404

    # delete a file, then a folder with everything inside
    assert c.delete(f"{base}/top.txt", headers=h).json() == {}
    assert c.get(f"{base}/top.txt", headers=h).status_code == 404
    assert c.delete(f"{base}/a", headers=h).json() == {}
    assert c.get(MA, params={"path": f"{eid}/{rid}/artifacts"}, headers=h).json()["files"] == []
    assert c.delete(f"{base}/a", headers=h).status_code == 404
    assert c.get(f"{T}/runs/{rid}/files", headers=w.admin).json() == []


def test_artifact_upload_obeys_the_file_cap_with_the_protocol_body(make) -> None:  # noqa: F811
    w = World(make(PYCARET_TRACKING_MAX_FILE_BYTES="1024"))
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    rid = _run(c, h, eid)
    r = c.put(f"{MA}/{eid}/{rid}/artifacts/big.bin", content=b"x" * 2048, headers=h)
    assert r.status_code == 400 and set(r.json()) == {"error_code", "message"}
    assert c.put(f"{MA}/{eid}/{rid}/artifacts/ok.bin", content=b"x" * 512, headers=h).status_code == 200
    r = c.put(f"{MA}/{eid}/{rid}/artifacts/x.bin", content=b"x", headers={})
    assert r.status_code == 401 and r.json()["error_code"] == "UNAUTHENTICATED"


# ------------------------------------------------------------ logged models


def test_logged_model_lifecycle_search_and_files(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid = _exp(c, h)
    rid = _run(c, h, eid)
    a = _post(c, h, "logged-models", {
        "experiment_id": eid, "name": "alpha", "model_type": "sklearn", "source_run_id": rid,
        "params": [{"key": "depth", "value": "3"}], "tags": [{"key": "stage", "value": "dev"}],
    }).json()["model"]["info"]["model_id"]
    b = _post(c, h, "logged-models", {"experiment_id": eid, "name": "beta", "model_type": "xgboost"}).json()["model"]["info"]["model_id"]

    got = c.get(f"{M}/logged-models/{a}", headers=h).json()["model"]
    assert got["info"]["status"] == "LOGGED_MODEL_PENDING" and got["data"]["params"] == [{"key": "depth", "value": "3"}]
    base = f"{MA}/{eid}/models/{a}/artifacts"
    assert c.put(f"{base}/MLmodel", content=b"flavors", headers=h).status_code == 200
    assert c.put(f"{base}/nested/dir/weights.bin", content=b"w", headers=h).status_code == 200
    top = c.get(f"{M}/logged-models/{a}/artifacts/directories", headers=h).json()
    assert {(f["path"], f["is_dir"]) for f in top["files"]} == {("MLmodel", False), ("nested", True)}
    assert top["root_uri"] == f"mlflow-artifacts:/{eid}/models/{a}/artifacts"
    inner = c.get(
        f"{M}/logged-models/{a}/artifacts/directories", params={"artifact_directory_path": "nested/dir"}, headers=h
    ).json()
    assert inner["files"] == [{"path": "nested/dir/weights.bin", "is_dir": False, "file_size": 1}]
    assert c.get(f"{MA}/{eid}/models/{a}/artifacts/MLmodel", headers=h).content == b"flavors"
    wrong = c.get(f"{MA}/{eid}/models/{b}/artifacts/MLmodel", headers=h)
    assert wrong.status_code == 404  # b has no such file
    assert c.put(f"{MA}/{eid}x/models/{a}/artifacts/z", content=b"x", headers=h).status_code == 404

    assert _post(c, h, f"logged-models/{a}/params", {"params": [{"key": "lr", "value": "0.1"}]}).json() == {}
    assert _post(c, h, f"logged-models/{a}/params", {"params": [{"key": "lr", "value": "0.1"}]}).status_code == 200
    clash = _post(c, h, f"logged-models/{a}/params", {"params": [{"key": "depth", "value": "4"}]})
    assert clash.status_code == 409 and clash.json()["error_code"] == "RESOURCE_ALREADY_EXISTS"
    r = c.patch(f"{M}/logged-models/{a}/tags", json={"tags": [{"key": "owner", "value": "me"}]}, headers=h)
    assert r.json() == {}
    assert c.delete(f"{M}/logged-models/{a}/tags/stage", headers=h).json() == {}
    tags = {t["key"] for t in c.get(f"{M}/logged-models/{a}", headers=h).json()["model"]["info"]["tags"]}
    assert tags == {"owner"}

    bad = c.patch(f"{M}/logged-models/{a}", json={"status": "LOGGED_MODEL_PENDING"}, headers=h)
    assert bad.status_code == 400
    ok = c.patch(f"{M}/logged-models/{a}", json={"status": "LOGGED_MODEL_READY"}, headers=h)
    assert ok.json()["model"]["info"]["status"] == "LOGGED_MODEL_READY"
    failed = c.patch(f"{M}/logged-models/{b}", json={"status": "LOGGED_MODEL_UPLOAD_FAILED"}, headers=h)
    assert failed.json()["model"]["info"]["status"] == "LOGGED_MODEL_UPLOAD_FAILED"

    def search(**body: Any):
        r = _post(c, h, "logged-models/search", {"experiment_ids": [eid], **body})
        assert r.status_code == 200, r.text
        return [m["info"]["name"] for m in r.json()["models"]], r.json()

    assert search(order_by=[{"field_name": "name", "ascending": True}])[0] == ["alpha", "beta"]
    assert search(order_by=[{"field_name": "name", "ascending": False}])[0] == ["beta", "alpha"]
    assert search(filter="model_type = 'xgboost'")[0] == ["beta"]
    assert search(filter="params.depth = '3'")[0] == ["alpha"]
    assert search(filter="params.lr = '0.1' and name LIKE 'a%'")[0] == ["alpha"]
    assert search(filter="tags.owner = 'me'")[0] == ["alpha"]
    assert search(filter="metrics.acc > 0.5")[0] == []
    names, body = search(order_by=[{"field_name": "name", "ascending": True}], max_results=1)
    assert names == ["alpha"] and body["next_page_token"]
    names, body = search(
        order_by=[{"field_name": "name", "ascending": True}], max_results=1, page_token=body["next_page_token"]
    )
    assert names == ["beta"] and "next_page_token" not in body
    assert _post(c, h, "logged-models/search", {"experiment_ids": [eid], "order_by": [{"field_name": "bogus"}]}).status_code == 400
    assert _post(c, h, "logged-models/search", {"experiment_ids": [eid], "filter": "name >>"}).status_code == 400

    # the run lists its model; deleting the model hides it
    run = c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"]
    assert [m["model_id"] for m in run["outputs"]["model_outputs"]] == [a]
    assert c.delete(f"{M}/logged-models/{a}", headers=h).json() == {}
    assert c.get(f"{M}/logged-models/{a}", headers=h).status_code == 404
    assert search()[0] == ["beta"]
    assert c.get(f"{MA}/{eid}/models/{a}/artifacts/MLmodel", headers=h).status_code == 404
    run = c.get(f"{M}/runs/get", params={"run_id": rid}, headers=h).json()["run"]
    assert "outputs" not in run


def test_runs_outputs_links_models_of_the_same_experiment(w: World) -> None:
    c, h = w.c, _bearer_key(w)
    eid, other = _exp(c, h, "one"), _exp(c, h, "two")
    rid = _run(c, h, eid)
    mine = _post(c, h, "logged-models", {"experiment_id": eid, "name": "m"}).json()["model"]["info"]["model_id"]
    theirs = _post(c, h, "logged-models", {"experiment_id": other, "name": "m"}).json()["model"]["info"]["model_id"]
    assert _post(c, h, "runs/outputs", {"run_id": rid, "models": [{"model_id": mine, "step": 1}]}).json() == {}
    assert c.get(f"{M}/logged-models/{mine}", headers=h).json()["model"]["info"]["source_run_id"] == rid
    assert _post(c, h, "runs/outputs", {"run_id": rid, "models": [{"model_id": theirs}]}).status_code == 400
    assert _post(c, h, "runs/outputs", {"run_id": rid, "models": [{"model_id": "nope"}]}).status_code == 404
    mismatch = _post(c, h, "logged-models", {"experiment_id": other, "name": "x", "source_run_id": rid})
    assert mismatch.status_code == 400


# ---------------------------------------------------------- scopes, isolation


def test_scopes_of_the_new_calls(w: World) -> None:
    c = w.c
    track, read = _bearer_key(w), _bearer_key(w, scopes=("read",))
    eid = _exp(c, track)
    rid = _run(c, track, eid)
    mid = _post(c, track, "logged-models", {"experiment_id": eid, "name": "m"}).json()["model"]["info"]["model_id"]

    for h in (read, track):  # searching is a read sent as POST
        assert _post(c, h, "runs/search", {"experiment_ids": [eid]}).status_code == 200
        assert _post(c, h, "experiments/search").status_code == 200
        assert _post(c, h, "logged-models/search", {"experiment_ids": [eid]}).status_code == 200
        assert c.get(f"{M}/logged-models/{mid}", headers=h).status_code == 200
        assert c.get(f"{MA}", params={"path": f"{eid}/{rid}/artifacts"}, headers=h).status_code == 200
        assert c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "m"}, headers=h).status_code == 200
    writes = [
        ("runs/create", {"experiment_id": eid}),
        ("runs/delete", {"run_id": rid}),
        ("runs/restore", {"run_id": rid}),
        ("runs/log-inputs", {"run_id": rid, "datasets": []}),
        ("runs/log-model", {"run_id": rid, "model_json": "{}"}),
        ("runs/outputs", {"run_id": rid, "models": []}),
        ("experiments/update", {"experiment_id": eid, "new_name": "zzz"}),
        ("experiments/delete", {"experiment_id": eid}),
        ("experiments/restore", {"experiment_id": eid}),
        ("experiments/set-experiment-tag", {"experiment_id": eid, "key": "k", "value": "v"}),
        ("logged-models", {"experiment_id": eid, "name": "m2"}),
        (f"logged-models/{mid}/params", {"params": []}),
    ]
    for path, body in writes:
        r = _post(c, read, path, body)
        assert r.status_code == 403 and r.json()["error_code"] == "PERMISSION_DENIED", (path, r.text)
    assert c.put(f"{MA}/{eid}/{rid}/artifacts/x.txt", content=b"x", headers=read).status_code == 403
    assert c.delete(f"{MA}/{eid}/{rid}/artifacts/x.txt", headers=read).status_code == 403
    assert c.patch(f"{M}/logged-models/{mid}", json={"status": "LOGGED_MODEL_READY"}, headers=read).status_code == 403
    assert c.delete(f"{M}/logged-models/{mid}", headers=read).status_code == 403
    for scopes in (("predict",), ("llm",)):
        other = _bearer_key(w, scopes=scopes)
        assert _post(c, other, "runs/search", {"experiment_ids": [eid]}).status_code == 403


def test_another_workspace_sees_nothing_of_ours(w: World) -> None:
    c, mine = w.c, _bearer_key(w)
    eid = _exp(c, mine)
    rid = _run(c, mine, eid)
    mid = _post(c, mine, "logged-models", {"experiment_id": eid, "name": "m", "source_run_id": rid}).json()["model"]["info"]["model_id"]
    assert c.put(f"{MA}/{eid}/{rid}/artifacts/a.txt", content=b"a", headers=mine).status_code == 200

    outsider = _h(
        c.post(
            f"{API}/auth/signup", json={"email": "out@example.com", "password": PW, "accept_terms": True}
        ).json()["access_token"]
    )
    key = c.post(f"{API}/auth/api-keys", json={"name": "k", "scopes": ["track"]}, headers=outsider).json()["token"]
    foe = {"Authorization": f"Bearer {key}"}
    absent = "00000000-0000-4000-8000-000000000000"

    def same_as_missing(real, fake) -> None:
        assert real.status_code == fake.status_code == 404, (real.text, fake.text)
        assert real.json()["error_code"] == fake.json()["error_code"] == "RESOURCE_DOES_NOT_EXIST"
        assert real.json()["message"] == fake.json()["message"]

    same_as_missing(
        c.get(f"{M}/runs/get", params={"run_id": rid}, headers=foe),
        c.get(f"{M}/runs/get", params={"run_id": absent}, headers=foe),
    )
    same_as_missing(
        c.get(f"{M}/metrics/get-history", params={"run_id": rid, "metric_key": "m"}, headers=foe),
        c.get(f"{M}/metrics/get-history", params={"run_id": absent, "metric_key": "m"}, headers=foe),
    )
    same_as_missing(
        c.get(f"{M}/artifacts/list", params={"run_id": rid}, headers=foe),
        c.get(f"{M}/artifacts/list", params={"run_id": absent}, headers=foe),
    )
    same_as_missing(
        c.get(f"{M}/metrics/get-history-bulk-interval", params={"run_ids": [rid], "metric_key": "m"}, headers=foe),
        c.get(f"{M}/metrics/get-history-bulk-interval", params={"run_ids": [absent], "metric_key": "m"}, headers=foe),
    )
    same_as_missing(
        _post(c, foe, "runs/search", {"experiment_ids": [eid]}),
        _post(c, foe, "runs/search", {"experiment_ids": [absent]}),
    )
    same_as_missing(
        c.get(f"{M}/logged-models/{mid}", headers=foe), c.get(f"{M}/logged-models/{absent}", headers=foe)
    )
    same_as_missing(
        _post(c, foe, "logged-models/search", {"experiment_ids": [eid]}),
        _post(c, foe, "logged-models/search", {"experiment_ids": [absent]}),
    )
    same_as_missing(
        c.get(f"{MA}/{eid}/{rid}/artifacts/a.txt", headers=foe),
        c.get(f"{MA}/{absent}/{absent}/artifacts/a.txt", headers=foe),
    )
    assert c.put(f"{MA}/{eid}/{rid}/artifacts/b.txt", content=b"b", headers=foe).status_code == 404
    assert c.delete(f"{MA}/{eid}/{rid}/artifacts/a.txt", headers=foe).status_code == 404
    for path, body in (
        ("runs/delete", {"run_id": rid}),
        ("runs/set-tag", {"run_id": rid, "key": "k", "value": "v"}),
        ("runs/log-inputs", {"run_id": rid, "datasets": []}),
        ("experiments/delete", {"experiment_id": eid}),
        ("experiments/update", {"experiment_id": eid, "new_name": "mine-now"}),
        ("logged-models", {"experiment_id": eid, "name": "x", "source_run_id": rid}),
    ):
        assert _post(c, foe, path, body).status_code == 404, path
    assert _post(c, foe, "experiments/search").json()["experiments"] == []
    # nothing of ours changed
    assert c.get(f"{M}/runs/get", params={"run_id": rid}, headers=mine).json()["run"]["info"]["lifecycle_stage"] == "active"
    assert c.get(f"{MA}/{eid}/{rid}/artifacts/a.txt", headers=mine).content == b"a"
