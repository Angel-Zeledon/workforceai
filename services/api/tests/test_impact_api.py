"""``GET /runs/{id}/trials/{id}/impact``: aggregated holdout, viewer access."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
from _project_world import client, make_world  # noqa: F401
from _timeouts import scaled


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    x = rng.normal(size=80)
    return pd.DataFrame(
        {
            "x": x,
            "seg": rng.choice(["a", "b"], 80),
            "y": np.where(x + rng.normal(scale=0.3, size=80) > 0, "yes", "no"),
        }
    )


def test_impact_counts_and_permissions(client):  # noqa: F811
    w = make_world(client)
    h = w.h("admin")
    r = client.post(
        f"/api/v1/pipeline-specs/{w.spec}/execute",
        json={"data_inline": _frame().to_dict("records")},
        headers=h,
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
    url = f"/api/v1/runs/{run}/trials/{trial}/impact"

    body = client.get(url, headers=h).json()
    c = body["classification"]
    assert body["kind"] == "classification" and body["rows_scored"] == body["rows_total"] == 24
    assert c["classes"] == ["no", "yes"] and c["positive_class"] == "yes"
    assert c["n_pos"] + c["n_neg"] == 24
    assert len(c["tp"]) == len(c["fp"]) == len(c["thresholds"]) == 101
    assert c["tp"][0] == c["n_pos"] and c["fp"][0] == c["n_neg"]  # act on everyone
    assert "rows" not in body and "predictions" not in body

    other = client.get(url, params={"positive_class": "no"}, headers=h).json()
    assert other["classification"]["positive_class"] == "no"
    assert other["classification"]["n_pos"] == c["n_neg"]
    r = client.get(url, params={"positive_class": "maybe"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "impact_unknown_class"

    # Anyone who can view the trial can read it; nobody else.
    assert client.get(url, headers=w.h("viewer")).status_code == 200
    assert client.get(url, headers=w.h("outsider")).status_code in (403, 404)
    assert client.get(url).status_code == 401
