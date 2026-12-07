"""Saved batch jobs and holdout evaluation (uses the batch test fixtures)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from test_batch_predictions import (  # noqa: F401
    _auth,
    _bootstrap,
    _csv,
    _frame,
    _make_deployment,
    _wait,
    client,
)

BD = "/api/v1/deployments/{dep}/batch-definitions"
EV = "/api/v1/deployments/{dep}/evaluations"


def _upload(client, tok, url, name, blob, **data):
    return client.post(
        url, headers=_auth(tok), files={"file": (name, blob, "text/csv")}, data=data or None
    )


def test_saved_batch_job_lifecycle(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    h = _auth(tok)
    r = client.post(BD.format(dep=dep), json={}, headers=h)
    assert r.status_code == 400 and r.json()["code"] == "batch_definition_name_required"
    r = client.post(BD.format(dep=dep), json={"name": "Monday list"}, headers=h)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    run = _upload(client, tok, f"/api/v1/batch-definitions/{sid}/run", "a.csv", _csv(_frame(20)))
    assert run.status_code == 202, run.text
    done = _wait(client, tok, run.json()["id"])
    assert done["status"] == "succeeded" and done["options"]["definition_id"] == sid
    # a plain batch job does not show up in the definition's history
    plain = client.post(
        f"/api/v1/deployments/{dep}/batch",
        headers=h,
        files={"file": ("b.csv", _csv(_frame(5)), "text/csv")},
    )
    _wait(client, tok, plain.json()["id"])
    runs = client.get(f"/api/v1/batch-definitions/{sid}/runs", headers=h).json()
    assert [x["id"] for x in runs] == [done["id"]]
    one = client.get(BD.format(dep=dep), headers=h).json()[0]
    assert one["run_count"] == 1 and one["last_run_at"]
    r = client.patch(f"/api/v1/batch-definitions/{sid}", json={"name": "Weekly"}, headers=h)
    assert r.json()["name"] == "Weekly"
    assert client.delete(f"/api/v1/batch-definitions/{sid}", headers=h).status_code == 204
    assert client.get(f"/api/v1/batch-definitions/{sid}/runs", headers=h).status_code == 404


def test_holdout_classification(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    df = _frame(200)
    df["outcome"] = (df["age"] + df["income"] > 0).astype(int)
    r = _upload(client, tok, EV.format(dep=dep), "new.csv", _csv(df), target="outcome")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["task"] == "classification" and body["n_rows"] == 200
    assert body["metrics"]["accuracy"] > 0.9 and body["verdict"] == "better"
    assert len(body["details"]["confusion"]) == 2
    listed = client.get(EV.format(dep=dep), headers=_auth(tok)).json()
    assert [e["id"] for e in listed] == [body["id"]] and "details" not in listed[0]
    got = client.get(f"/api/v1/evaluations/{body['id']}", headers=_auth(tok))
    assert got.json()["details"]["classes"]


def test_holdout_regression_and_errors(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, classifier=False)
    df = _frame(100)
    df["y"] = df["age"] * 2 + df["income"]
    r = _upload(client, tok, EV.format(dep=dep), "r.csv", _csv(df), target="y")
    assert r.status_code == 201, r.text
    assert r.json()["task"] == "regression" and r.json()["metrics"]["mae"] < 1e-6
    r = _upload(client, tok, EV.format(dep=dep), "r.csv", _csv(df), target="nope")
    assert r.status_code == 422 and r.json()["code"] == "evaluation_target_missing"
    bad = df.drop(columns=["score"])
    r = _upload(client, tok, EV.format(dep=dep), "r.csv", _csv(bad), target="y")
    assert r.status_code == 422 and r.json()["code"] == "evaluation_file_unreadable"
    r = _upload(client, tok, EV.format(dep=dep), "r.txt", b"x", target="y")
    assert r.status_code == 415


def test_holdout_metric_helpers():
    from pycaret_server import holdout

    m, d = holdout.classification_metrics(pd.Series([1, 1, 0, 0]), pd.Series([1.0, 0.0, 0.0, 0.0]))
    assert m["accuracy"] == 0.75 and sorted(d["classes"]) == ["0", "1"]
    m, _ = holdout.regression_metrics(pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 2.0, 4.0]))
    assert abs(m["mae"] - 1 / 3) < 1e-5 and np.isfinite(m["r2"])


def test_holdout_too_many_classes_is_refused_and_metrics_match() -> None:
    from pycaret_server import holdout
    from pycaret_server.errors import ApiError

    y = pd.Series(range(150))
    with pytest.raises(ApiError) as exc:
        holdout.classification_metrics(y, y)
    assert exc.value.code == "evaluation_too_many_classes"
    m, d = holdout.classification_metrics(pd.Series(["a", "a", "b", "b"]), pd.Series(["a", "b", "b", "b"]))
    assert m["accuracy"] == 0.75 and m["balanced_accuracy"] == 0.75
    assert d["per_class"]["b"]["precision"] == round(2 / 3, 6) and d["per_class"]["a"]["recall"] == 0.5
