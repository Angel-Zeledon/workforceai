"""Smart run diff: pure service + endpoint."""

from __future__ import annotations

from pycaret_server.runs.run_diff import diff_runs

from test_runs import _bootstrap, _headers, client  # noqa: F401


def _run(snapshot=None, metrics=None):
    return {"snapshot": snapshot or {}, "metrics": metrics or {}}


def test_config_changes_added_removed_changed():
    a = _run({"plan_params": {"n_estimators": 100, "depth": 3}})
    b = _run({"plan_params": {"n_estimators": 200, "lr": 0.1}})
    h = diff_runs(a, b)["hyperparameters"]
    assert h["changed"] == [{"key": "n_estimators", "old": 100, "new": 200}]
    assert [x["key"] for x in h["added"]] == ["lr"]
    assert [x["key"] for x in h["removed"]] == ["depth"]


def test_feature_add_remove_and_seed():
    a = _run({"feature_columns": ["x", "y"], "setup_params": {"session_id": 1}})
    b = _run({"feature_columns": ["y", "z"], "setup_params": {"session_id": 2}})
    d = diff_runs(a, b)
    assert d["features"]["added"] == ["z"] and d["features"]["removed"] == ["x"]
    assert d["seed"] == {"old": 1, "new": 2, "changed": True}


def test_missing_stats_skipped_gracefully():
    d = diff_runs(_run({"data_inline_rows": 100}), _run({"data_inline_rows": 150}))
    ds = d["dataset"]
    assert ds["stats_available"] is False and ds["null_rate"] is None and ds["columns"] == []
    assert ds["rows"]["delta"] == 50 and ds["changed"]


def test_distribution_shift_and_impact_order():
    sa = {
        "dataset_stats": {"rows": 100, "null_rate": 0.0, "columns": {"age": {"mean": 40, "std": 10}}},
        "plan_params": {"a": 1},
        "feature_columns": ["age"],
    }
    sb = {
        "dataset_stats": {"rows": 200, "null_rate": 0.05, "columns": {"age": {"mean": 50, "std": 10}}},
        "plan_params": {"a": 2},
        "feature_columns": ["age", "z"],
    }
    d = diff_runs(_run(sa), _run(sb))
    assert d["dataset"]["columns"][0]["column"] == "age"
    assert [i["area"] for i in d["impact"]] == ["dataset", "features", "hyperparameters"]
    assert d["impact_is_heuristic"] is True


def test_metric_delta_sign():
    up = diff_runs(_run(metrics={"Accuracy": 0.8}), _run(metrics={"Accuracy": 0.9}))["metric"]
    assert up["delta"] > 0 and up["direction"] == "improved"
    err = diff_runs(
        _run({"plan_params": {"optimize": "RMSE"}}, {"RMSE": 2.0}),
        _run({"plan_params": {"optimize": "RMSE"}}, {"RMSE": 3.0}),
    )["metric"]
    assert err["delta"] > 0 and err["direction"] == "worsened"
    assert diff_runs(_run(), _run())["metric"]["available"] is False


def test_identical():
    assert diff_runs(_run({"plan_params": {"a": 1}}), _run({"plan_params": {"a": 1}}))["identical"]


def test_endpoint_and_cross_workspace_404(client):  # noqa: F811
    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Experiment, Run

    tok = _bootstrap(client)
    h = _headers(tok)
    ws_id = client.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    p_id = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P"}, headers=h).json()["id"]
    exp_id = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={"name": "e", "task": "classification", "target": "t"},
        headers=h,
    ).json()["id"]
    uid = client.get("/api/v1/auth/me", headers=h).json()["id"]
    with sess_mod.session_factory() as db:
        ids = []
        for n, snap in enumerate(({"plan_params": {"a": 1}}, {"plan_params": {"a": 2}})):
            r = Run(experiment_id=exp_id, status="succeeded", created_by=uid, snapshot=snap)
            db.add(r)
            db.flush()
            ids.append(r.id)
        db.commit()
    r = client.get(f"/api/v1/runs/{ids[0]}/diff/{ids[1]}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["hyperparameters"]["changed"][0]["key"] == "a"
    # missing run -> same 404 pattern
    r = client.get(f"/api/v1/runs/{ids[0]}/diff/nope", headers=h)
    assert r.status_code == 404 and r.json()["code"] == "run_not_found"
    # other user outside the workspace
    r2 = client.post(
        "/api/v1/auth/register",
        json={"email": "o@example.com", "password": "supersecret", "display_name": "O"},
    )
    if r2.status_code in (200, 201):
        oh = {"Authorization": f"Bearer {r2.json()['access_token']}"}
        assert client.get(f"/api/v1/runs/{ids[0]}/diff/{ids[1]}", headers=oh).status_code == 404
