"""A model trained on text labels answers with them, everywhere it is asked."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
from _project_world import client, make_world  # noqa: F401
from _timeouts import scaled


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    x = rng.normal(size=60)
    return pd.DataFrame(
        {
            "x": x,
            "seg": rng.choice(["a", "b"], 60),
            "y": np.where(x + rng.normal(scale=0.3, size=60) > 0, "yes", "no"),
        }
    )


def test_trial_and_deployment_predict_the_original_labels(client):  # noqa: F811
    w = make_world(client)
    h = w.h("admin")
    rows = _frame().to_dict("records")
    r = client.post(
        f"/api/v1/pipeline-specs/{w.spec}/execute", json={"data_inline": rows}, headers=h
    )
    assert r.status_code < 300, r.text
    run = r.json().get("run_id") or r.json()["id"]
    deadline = time.time() + scaled(120)
    while time.time() < deadline:
        status = client.get(f"/api/v1/runs/{run}", headers=h).json()["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert status == "succeeded"
    trials = client.get(f"/api/v1/runs/{run}/trials", headers=h).json()
    trials = trials["items"] if isinstance(trials, dict) else trials
    trial = next(t for t in trials if t["model_id"] == "lr" and not t.get("is_baseline"))["id"]

    new = [{"x": 3.0, "seg": "a"}, {"x": -3.0, "seg": "b"}]
    base = f"/api/v1/runs/{run}/trials/{trial}"
    body = client.post(f"{base}/predict", json={"rows": new}, headers=h).json()
    assert body["predictions"] == ["yes", "no"]
    assert body["classes"] == ["no", "yes"]

    # Slicing the holdout used to fail with a 500 for any text target.
    r = client.get(f"{base}/cohorts", params={"column": "seg"}, headers=h)
    assert r.status_code == 200, r.text
    assert all(0 <= c["metrics"]["accuracy"] <= 1 for c in r.json()["rows"])
    assert max(c["metrics"]["accuracy"] for c in r.json()["rows"]) > 0.6
    for kind in ("confusion_matrix", "roc_curve"):
        r = client.get(f"{base}/plots/{kind}", headers=h)
        assert r.status_code == 200, (kind, r.text[:300])

    pipe = client.post(f"{base}/promote", json={"name": "m"}, headers=h).json()["id"]
    r = client.post(
        f"/api/v1/pipelines/{pipe}/deployments",
        json={"endpoint_slug": "labels-dep", "auth_mode": "workspace"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/deployments/labels-dep/predict", json={"rows": new}, headers=h)
    assert [p["prediction"] for p in r.json()["predictions"]] == ["yes", "no"]
    assert set(r.json()["predictions"][0]["probabilities"]) == {"no", "yes"}
    for target in ("joblib", "onnx"):
        r = client.get(f"{base}/export/{target}", headers=h)
        assert r.status_code == 200 or r.json()["code"], (target, r.text[:300])
