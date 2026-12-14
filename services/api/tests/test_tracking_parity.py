"""Tracking at parity: experiments lifecycle, nested runs, notes, soft delete, search,
dataset inputs, artifact browsing and previews, logged models and the registry, caps."""

from __future__ import annotations

import json

import pytest
from test_tracking import API, T, World, _code, client, make, w  # noqa: F401 - fixtures

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _metrics(w: World, rid: str, **values: float) -> None:
    r = w.c.post(
        f"{T}/runs/{rid}/metrics",
        json={"metrics": [{"key": k, "value": v, "step": 1} for k, v in values.items()]},
        headers=w.admin,
    )
    assert r.status_code == 200, r.text


def _put(w: World, rid: str, path: str, body: bytes, h=None):
    return w.c.put(f"{T}/runs/{rid}/files/{path}", content=body, headers=h or w.admin)


# ---------------------------------------------------------------- nested runs + notes


def test_runs_nest_under_a_parent_and_show_their_children(w: World) -> None:
    exp = w.experiment()
    parent = w.run(experiment_id=exp, name="sweep")["id"]
    child = w.run(experiment_id=exp, name="trial 1", parent_run_id=parent, notes="first *try*")["id"]
    got = w.c.get(f"{T}/runs/{child}", headers=w.admin).json()
    assert got["parent_run_id"] == parent and got["notes"] == "first *try*"
    assert w.c.get(f"{T}/runs/{parent}", headers=w.admin).json()["children"] == 1

    # A loop and a self-parent are refused with a stable reason.
    r = w.c.patch(f"{T}/runs/{parent}", json={"parent_run_id": child}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_parent_invalid"
    assert r.json()["params"]["reason"] == "loop"
    r = w.c.patch(f"{T}/runs/{child}", json={"parent_run_id": child}, headers=w.admin)
    assert r.json()["params"]["reason"] == "self"
    r = w.c.patch(f"{T}/runs/{child}", json={"parent_run_id": "nope"}, headers=w.admin)
    assert r.json()["params"]["reason"] == "not_found"

    r = w.c.patch(f"{T}/runs/{child}", json={"clear_parent": True, "notes": ""}, headers=w.admin)
    assert r.status_code == 200 and r.json()["parent_run_id"] is None and r.json()["notes"] is None


def test_nesting_depth_is_capped(make) -> None:
    w = World(make(PYCARET_TRACKING_MAX_NESTING_DEPTH="3"))
    exp = w.experiment()
    a = w.run(experiment_id=exp)["id"]
    b = w.run(experiment_id=exp, parent_run_id=a)["id"]
    c = w.run(experiment_id=exp, parent_run_id=b)["id"]  # three levels are allowed
    r = w.c.post(f"{T}/runs", json={"experiment_id": exp, "parent_run_id": c}, headers=w.admin)
    assert r.status_code == 422 and r.json()["params"]["reason"] == "depth"


def test_notes_are_capped(make) -> None:
    w = World(make(PYCARET_TRACKING_MAX_NOTES_LENGTH="100"))
    rid = w.run()["id"]
    r = w.c.patch(f"{T}/runs/{rid}", json={"notes": "x" * 101}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_notes_too_long"


def test_a_parent_in_another_workspace_is_not_found(w: World) -> None:
    rid = w.run()["id"]
    other = w.user("eve@example.com")  # member of ws, but makes her own workspace
    ws2 = w.c.post(f"{API}/workspaces", json={"name": "other"}, headers=other)
    assert ws2.status_code == 201, ws2.text
    p2 = w.c.post(f"{API}/workspaces/{ws2.json()['id']}/projects", json={"name": "p"}, headers=other)
    e2 = w.c.post(f"{T}/experiments", json={"project_id": p2.json()["id"], "name": "e"}, headers=other)
    r = w.c.post(
        f"{T}/runs", json={"experiment_id": e2.json()["id"], "parent_run_id": rid}, headers=other
    )
    assert r.status_code == 422 and r.json()["params"]["reason"] == "not_found"


# ---------------------------------------------------------------- soft delete


def test_deleted_runs_hide_refuse_writes_and_restore(w: World) -> None:
    exp = w.experiment()
    keep = w.run(experiment_id=exp, name="keep")["id"]
    gone = w.run(experiment_id=exp, name="gone")["id"]
    assert w.c.delete(f"{T}/runs/{gone}", headers=w.admin).status_code == 204
    assert w.c.get(f"{T}/runs/{gone}", headers=w.admin).json()["deleted"] is True

    r = w.c.post(f"{T}/runs/{gone}/metrics", json={"metrics": [{"key": "a", "value": 1}]}, headers=w.admin)
    assert r.status_code == 409 and _code(r) == "tracking_run_deleted"
    assert _put(w, gone, "a.txt", b"x").status_code == 409
    r = w.c.post(f"{T}/runs/{gone}/finish", json={"status": "succeeded"}, headers=w.admin)
    assert _code(r) == "tracking_run_deleted"

    found = w.c.post(f"{T}/runs/search", json={"experiment_ids": [exp]}, headers=w.admin).json()
    assert [x["id"] for x in found["runs"]] == [keep]
    deleted = w.c.post(
        f"{T}/runs/search", json={"experiment_ids": [exp], "view": "deleted"}, headers=w.admin
    ).json()
    assert [x["id"] for x in deleted["runs"]] == [gone] and deleted["runs"][0]["deleted"] is True
    listed = w.c.get(f"{API}/projects/{w.project}/runs", headers=w.admin).json()
    items = listed["items"] if isinstance(listed, dict) else listed
    assert gone not in {x["id"] for x in items}

    r = w.c.post(f"{T}/runs/{gone}/restore", headers=w.admin)
    assert r.status_code == 200 and r.json()["deleted"] is False
    assert w.c.post(
        f"{T}/runs/{gone}/metrics", json={"metrics": [{"key": "a", "value": 1}]}, headers=w.admin
    ).status_code == 200


def test_viewers_cannot_delete_runs(w: World) -> None:
    rid = w.run()["id"]
    viewer = w.user("v@example.com", role="viewer")
    assert w.c.get(f"{T}/runs/{rid}", headers=viewer).status_code == 200
    assert w.c.delete(f"{T}/runs/{rid}", headers=viewer).status_code in (403, 404)
    assert w.c.patch(f"{T}/runs/{rid}", json={"notes": "x"}, headers=viewer).status_code in (403, 404)


def test_tags_can_be_removed(w: World) -> None:
    rid = w.run(tags={"team": "ml", "stage": "dev"})["id"]
    assert w.c.delete(f"{T}/runs/{rid}/tags/team", headers=w.admin).status_code == 204
    assert w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["tags"] == {"stage": "dev"}
    r = w.c.delete(f"{T}/runs/{rid}/tags/team", headers=w.admin)
    assert r.status_code == 404 and _code(r) == "tracking_tag_not_found"


# ---------------------------------------------------------------- experiments


def test_experiments_list_rename_tag_delete_and_restore(w: World) -> None:
    exp = w.experiment(name="alpha")
    w.run(experiment_id=exp)
    listed = w.c.get(f"{T}/experiments", params={"workspace_id": w.ws}, headers=w.admin).json()
    assert [(e["name"], e["runs"]) for e in listed] == [("alpha", 1)]
    assert w.c.get(f"{T}/experiments", headers=w.admin).status_code == 422

    r = w.c.patch(
        f"{T}/experiments/{exp}",
        json={"name": "beta", "tags": {"owner": "ana", "tmp": "1"}},
        headers=w.admin,
    )
    assert r.status_code == 200 and r.json()["name"] == "beta"
    r = w.c.patch(f"{T}/experiments/{exp}", json={"tags": {"tmp": None}}, headers=w.admin)
    assert r.json()["tags"] == {"owner": "ana"}

    assert w.c.delete(f"{T}/experiments/{exp}", headers=w.admin).status_code == 204
    r = w.c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin)
    assert r.status_code == 409 and _code(r) == "tracking_experiment_deleted"
    active = w.c.get(f"{T}/experiments", params={"project_id": w.project}, headers=w.admin).json()
    assert active == []
    deleted = w.c.get(
        f"{T}/experiments", params={"project_id": w.project, "view": "deleted"}, headers=w.admin
    ).json()
    assert [e["id"] for e in deleted] == [exp]
    assert w.c.post(f"{T}/experiments/{exp}/restore", headers=w.admin).json()["deleted"] is False
    assert w.c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin).status_code == 201


# ---------------------------------------------------------------- search


def test_search_filters_orders_and_pages(w: World) -> None:
    exp = w.experiment()
    ids = {}
    for name, auc, model in (("a", 0.7, "xgb"), ("b", 0.9, "xgb"), ("c", 0.8, "rf")):
        ids[name] = w.run(experiment_id=exp, name=name, params={"model": model})["id"]
        _metrics(w, ids[name], auc=auc)
    body = {
        "experiment_ids": [exp],
        "filter": "metrics.auc > 0.75 AND params.model = 'xgb'",
        "order_by": ["metrics.auc DESC"],
    }
    r = w.c.post(f"{T}/runs/search", json=body, headers=w.admin)
    assert r.status_code == 200, r.text
    assert [x["name"] for x in r.json()["runs"]] == ["b"]
    assert r.json()["runs"][0]["metrics"]["auc"] == pytest.approx(0.9)
    assert r.json()["runs"][0]["params"] == {"model": "xgb"}

    first = w.c.post(
        f"{T}/runs/search",
        json={"project_id": w.project, "order_by": ["metrics.auc ASC"], "max_results": 2},
        headers=w.admin,
    ).json()
    assert [x["name"] for x in first["runs"]] == ["a", "c"] and first["next_page_token"]
    second = w.c.post(
        f"{T}/runs/search",
        json={"project_id": w.project, "order_by": ["metrics.auc ASC"], "max_results": 2, "page_token": first["next_page_token"]},
        headers=w.admin,
    ).json()
    assert [x["name"] for x in second["runs"]] == ["b"] and not second["next_page_token"]

    bad = w.c.post(f"{T}/runs/search", json={"experiment_ids": [exp], "filter": "metrics.auc >"}, headers=w.admin)
    assert bad.status_code == 422 and _code(bad) == "tracking_search_invalid"
    assert w.c.post(f"{T}/runs/search", json={}, headers=w.admin).status_code == 422


def test_search_works_with_a_read_only_key_and_not_across_workspaces(w: World) -> None:
    exp = w.experiment()
    w.run(experiment_id=exp)
    read = w.key(["read"])
    assert w.c.post(f"{T}/runs/search", json={"experiment_ids": [exp]}, headers=read).status_code == 200
    stranger = w.c.post(
        f"{API}/auth/signup", json={"email": "x@example.com", "password": "supersecret-pass", "accept_terms": True}
    ).json()["access_token"]
    r = w.c.post(
        f"{T}/runs/search", json={"experiment_ids": [exp]}, headers={"Authorization": f"Bearer {stranger}"}
    )
    assert r.status_code == 404


# ---------------------------------------------------------------- inputs


def test_dataset_inputs_are_recorded_once(w: World) -> None:
    rid = w.run()["id"]
    item = {"name": "train.csv", "digest": "abc123", "context": "training", "schema": {"cols": ["a"]}}
    r = w.c.post(f"{T}/runs/{rid}/inputs", json={"datasets": [item, item]}, headers=w.admin)
    assert r.status_code == 200, r.text
    assert len(r.json()["inputs"]) == 1
    w.c.post(f"{T}/runs/{rid}/inputs", json={"datasets": [item]}, headers=w.admin)
    inputs = w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()["inputs"]
    assert [(i["name"], i["context"]) for i in inputs] == [("train.csv", "training")]

    r = w.c.post(
        f"{T}/runs/{rid}/inputs", json={"datasets": [{"name": "x", "dataset_id": "missing"}]}, headers=w.admin
    )
    assert r.status_code == 404 and _code(r) == "tracking_dataset_not_found"


def test_inputs_are_capped(make) -> None:
    w = World(make(PYCARET_TRACKING_MAX_INPUTS_PER_RUN="2"))
    rid = w.run()["id"]
    many = [{"name": f"d{i}", "digest": str(i)} for i in range(3)]
    r = w.c.post(f"{T}/runs/{rid}/inputs", json={"datasets": many}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_inputs"


# ---------------------------------------------------------------- artifacts


def test_artifacts_browse_one_folder_at_a_time(w: World) -> None:
    rid = w.run()["id"]
    for path, body in (
        ("notes.txt", b"hello"),
        ("plots/roc.png", PNG),
        ("plots/deep/pr.png", PNG),
        ("data.csv", b"a,b\n1,2\n3,4\n"),
    ):
        assert _put(w, rid, path, body).status_code == 201
    root = w.c.get(f"{T}/runs/{rid}/artifacts", headers=w.admin).json()
    assert root["path"] == ""
    items = {i["path"]: i for i in root["items"]}
    assert items["plots"]["is_dir"] is True and items["notes.txt"]["size_bytes"] == 5
    assert root["items"][0]["is_dir"] is True  # folders first
    sub = w.c.get(f"{T}/runs/{rid}/artifacts", params={"path": "plots"}, headers=w.admin).json()
    assert {i["path"] for i in sub["items"]} == {"plots/deep", "plots/roc.png"}

    assert w.c.delete(f"{T}/runs/{rid}/files/notes.txt", headers=w.admin).status_code == 204
    root = w.c.get(f"{T}/runs/{rid}/artifacts", headers=w.admin).json()
    assert "notes.txt" not in {i["path"] for i in root["items"]}
    assert w.c.delete(f"{T}/runs/{rid}/files/notes.txt", headers=w.admin).status_code == 404


def test_previews_by_kind(w: World) -> None:
    rid = w.run()["id"]
    _put(w, rid, "data.csv", b"a,b\n1,2\n3,4\n")
    _put(w, rid, "cfg.json", json.dumps({"lr": 0.1}).encode())
    _put(w, rid, "confusion_matrices/test.json", json.dumps({"labels": ["n", "y"], "matrix": [[5, 1], [2, 7]]}).encode())
    _put(w, rid, "page.html", b"<script>alert(1)</script><p>hi</p>")
    _put(w, rid, "w.bin", b"\x00\x01\x02")
    _put(w, rid, "roc.png", PNG)

    def pv(path: str) -> dict:
        r = w.c.get(f"{T}/runs/{rid}/preview/{path}", headers=w.admin)
        assert r.status_code == 200, r.text
        return r.json()

    csv_ = pv("data.csv")
    assert csv_["kind"] == "csv" and csv_["columns"] == ["a", "b"] and csv_["rows"] == [["1", "2"], ["3", "4"]]
    assert pv("cfg.json") == {**pv("cfg.json"), "kind": "json", "data": {"lr": 0.1}}
    cm = pv("confusion_matrices/test.json")
    assert cm["kind"] == "confusion_matrix" and cm["matrix"] == [[5, 1], [2, 7]]
    html = pv("page.html")
    assert html["kind"] == "html" and "<script>" in html["text"]  # text only; the UI sandboxes it
    assert pv("w.bin")["kind"] == "binary"
    img = pv("roc.png")
    assert img["kind"] == "image" and img["raw_url"].endswith("/raw/roc.png")

    raw = w.c.get(f"{T}/runs/{rid}/raw/roc.png", headers=w.admin)
    assert raw.status_code == 200 and raw.headers["content-type"] == "image/png"
    assert "sandbox" in raw.headers["content-security-policy"]
    assert raw.headers["x-content-type-options"] == "nosniff"
    r = w.c.get(f"{T}/runs/{rid}/raw/page.html", headers=w.admin)
    assert r.status_code == 415 and _code(r) == "tracking_preview_unsupported"


def test_csv_preview_is_cut_to_the_row_cap(make) -> None:
    w = World(make(PYCARET_TRACKING_PREVIEW_CSV_ROWS="2"))
    rid = w.run()["id"]
    _put(w, rid, "big.csv", b"a\n" + b"".join(f"{i}\n".encode() for i in range(10)))
    got = w.c.get(f"{T}/runs/{rid}/preview/big.csv", headers=w.admin).json()
    assert got["rows"] == [["0"], ["1"]] and got["truncated"] is True


def test_files_url_falls_back_to_the_api_on_a_local_store(w: World) -> None:
    rid = w.run()["id"]
    _put(w, rid, "dir/a b.txt", b"x")
    got = w.c.get(f"{T}/runs/{rid}/files-url/dir/a b.txt", headers=w.admin).json()
    assert got["direct"] is False and got["url"] == f"/api/v1/tracking/runs/{rid}/files/dir/a%20b.txt"
    assert w.c.get(f"{T}/runs/{rid}/files-url/nope.txt", headers=w.admin).status_code == 404


def test_compare_lists_confusion_matrices_and_system_metrics(w: World) -> None:
    exp = w.experiment()
    ids = [w.run(experiment_id=exp, name=f"r{i}")["id"] for i in range(8)]
    _put(w, ids[0], "confusion_matrices/val.json", b'{"labels":["a"],"matrix":[[1]]}')
    _metrics(w, ids[1], **{"system/cpu_percent": 12.0, "acc": 0.5})
    r = w.c.get(f"{T}/compare", params=[("run_id", i) for i in ids], headers=w.admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["runs"]) == 8 and body["runs"][0]["confusion_matrices"] == ["val.json"]
    assert body["system_metrics"] == ["system/cpu_percent"]


# ---------------------------------------------------------------- logged models


def _logged_model(w: World, rid: str) -> str:
    r = w.c.post(
        f"{T}/models",
        json={
            "run_id": rid,
            "name": "model",
            "flavor": "sklearn",
            "signature": {"inputs": [{"name": "x", "type": "double"}]},
            "input_example": [[1.0]],
            "params": {"alpha": 1},
        },
        headers=w.admin,
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending" and r.json()["deployable"] is False
    return r.json()["id"]


def test_log_a_model_upload_finalize_and_register(w: World) -> None:
    rid = w.run(name="train")["id"]
    _metrics(w, rid, auc=0.88)
    mid = _logged_model(w, rid)
    r = w.c.put(f"{T}/models/{mid}/files/model.pkl", content=b"not really a pickle", headers=w.admin)
    assert r.status_code == 201, r.text
    w.c.put(f"{T}/models/{mid}/files/meta/MLmodel", content=b"flavor: sklearn", headers=w.admin)

    early = w.c.post(f"{T}/models/{mid}/register", json={"registered_model_name": "churn"}, headers=w.admin)
    assert early.status_code == 409 and _code(early) == "tracking_model_not_ready"
    r = w.c.post(f"{T}/models/{mid}/finalize", json={"status": "ready"}, headers=w.admin)
    assert r.status_code == 200 and r.json()["status"] == "ready" and r.json()["file_count"] == 2

    listing = w.c.get(f"{T}/models/{mid}/artifacts", headers=w.admin).json()
    assert {i["path"] for i in listing["items"]} == {"meta", "model.pkl"}
    dl = w.c.get(f"{T}/models/{mid}/files/model.pkl", headers=w.admin)
    assert dl.content == b"not really a pickle" and "attachment" in dl.headers["content-disposition"]

    run = w.c.get(f"{T}/runs/{rid}", headers=w.admin).json()
    assert [m["id"] for m in run["models"]] == [mid]
    exp_models = w.c.get(f"{T}/experiments/{run['experiment_id']}/models", headers=w.admin).json()
    assert [m["id"] for m in exp_models] == [mid]

    reg = w.c.post(f"{T}/models/{mid}/register", json={"registered_model_name": "churn"}, headers=w.admin)
    assert reg.status_code == 201, reg.text
    v = reg.json()
    assert v["deployable"] is False and v["logged_model_id"] == mid
    assert v["stored_path"] == f"tracking-model:{mid}"

    # The server never loads these bytes: deploying the version is refused.
    dep = w.c.post(
        f"{API}/registered-models/{v['registered_model_id']}/versions/{v['id']}/deployments",
        json={"endpoint_slug": "churn-code"},
        headers=w.admin,
    )
    assert dep.status_code == 409 and _code(dep) == "registry_version_not_deployable"

    assert w.c.delete(f"{T}/models/{mid}", headers=w.admin).status_code == 204
    assert w.c.get(f"{T}/models/{mid}", headers=w.admin).json()["deleted"] is True


def test_model_registration_needs_the_write_scope(w: World) -> None:
    rid = w.run()["id"]
    mid = _logged_model(w, rid)
    w.c.put(f"{T}/models/{mid}/files/m.bin", content=b"x", headers=w.admin)
    w.c.post(f"{T}/models/{mid}/finalize", json={"status": "ready"}, headers=w.admin)
    track = w.key(["track"])
    r = w.c.post(f"{T}/models/{mid}/register", json={"registered_model_name": "m"}, headers=track)
    assert r.status_code == 403
    assert w.c.post(f"{T}/models/{mid}/register", json={"registered_model_name": "m"}, headers=w.key(["write"])).status_code == 201


def test_models_are_capped_per_run(make) -> None:
    w = World(make(PYCARET_TRACKING_MAX_LOGGED_MODELS_PER_RUN="1"))
    rid = w.run()["id"]
    _logged_model(w, rid)
    r = w.c.post(f"{T}/models", json={"run_id": rid, "name": "again"}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_models"


def test_model_files_are_capped(make) -> None:
    w = World(make(PYCARET_TRACKING_MAX_FILES_PER_MODEL="1"))
    mid = _logged_model(w, w.run()["id"])
    assert w.c.put(f"{T}/models/{mid}/files/a", content=b"1", headers=w.admin).status_code == 201
    assert w.c.put(f"{T}/models/{mid}/files/a", content=b"2", headers=w.admin).status_code == 201  # replace
    r = w.c.put(f"{T}/models/{mid}/files/b", content=b"3", headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_too_many_files"


def test_a_model_needs_an_experiment_or_a_run(w: World) -> None:
    r = w.c.post(f"{T}/models", json={"name": "m"}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_scope_required"
    other = w.experiment(name="other")
    rid = w.run()["id"]
    r = w.c.post(f"{T}/models", json={"name": "m", "run_id": rid, "experiment_id": other}, headers=w.admin)
    assert _code(r) == "tracking_model_run_mismatch"


# ---------------------------------------------------------------- evaluation caps


def test_evaluation_caps_on_runs_and_usage(w: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import PlanLimits

    limits = PlanLimits(max_tracking_runs=2, max_tracking_bytes=10)
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("evaluation", limits))
    exp = w.experiment()
    rid = w.run(experiment_id=exp)["id"]
    w.run(experiment_id=exp)
    r = w.c.post(f"{T}/runs", json={"experiment_id": exp}, headers=w.admin)
    assert r.status_code == 422 and _code(r) == "tracking_workspace_limit"
    assert r.json()["params"]["max"] == 2
    r = _put(w, rid, "big.bin", b"x" * 11)
    assert r.status_code == 413 and _code(r) == "tracking_workspace_bytes_limit"
    assert _put(w, rid, "small.bin", b"x" * 10).status_code == 201


def test_usage_page_lists_tracking_items(make) -> None:
    # The per-feature usage items are part of the billing overview only when billing is on.
    w = World(make(PYCARET_EVALUATION_MODE="true"))
    w.run()
    r = w.c.get(f"{API}/workspaces/{w.ws}/billing", headers=w.admin)
    assert r.status_code == 200, r.text
    keys = {u["key"]: u for u in r.json()["usage"]}
    assert keys["tracking_runs"]["current"] == 1
    assert "tracking_storage" in keys


# ---------------------------------------------------------------- policy units


def test_demo_rules_and_scopes_for_the_new_routes() -> None:
    from pycaret_server.auth.scopes import required_scopes
    from pycaret_server.demo import route_restriction

    assert route_restriction("POST", "/api/v1/tracking/runs/search") is None
    assert route_restriction("PATCH", "/api/v1/tracking/runs/{run_id}") is not None
    assert route_restriction("PUT", "/api/2.0/mlflow-artifacts/artifacts/{path:path}") is not None
    assert route_restriction("POST", "/api/v1/workspaces/{workspace_id}/tracking/reports") is not None
    assert required_scopes("POST", "/api/v1/tracking/runs/search") == frozenset({"read", "track"})
    assert required_scopes("POST", "/api/v1/tracking/models/{model_id}/register") == frozenset({"write"})
    assert "track" in required_scopes("POST", "/api/v1/tracking/models")


def test_preview_helper_never_returns_html_as_markup() -> None:
    from pycaret_server.api.tracking_v2 import preview_of

    out = preview_of("x/report.HTML", 10, b"<b>x</b>", False)
    assert out["kind"] == "html" and out["text"] == "<b>x</b>"
    assert preview_of("a.json", 3, b"{", False)["kind"] == "text"
    assert preview_of("a.json", 3, b'{"a"', True)["kind"] == "text"  # cut JSON is shown as text
    assert preview_of("noext", 3, b"\x00\x00", False)["kind"] == "binary"
