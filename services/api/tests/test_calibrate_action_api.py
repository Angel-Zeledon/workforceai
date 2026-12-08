"""Calibrating a classifier's probabilities as a follow-on trial (audit H5).

When a decision reads the probability (a threshold, an expected value, a
"contact the top N" list), "70 %" has to mean about 7 in 10. The calibrate
action trains a calibrated copy of a trial in the same run, like tune and
ensemble do.
"""

from __future__ import annotations

import time

import pytest
from _timeouts import scaled
from test_recipes_api import (  # noqa: F401 — shared fixture and helpers
    _entry,
    _iris_rows,
    _load,
    _project,
    _spec,
    _wait_run,
    client,
)


def _trained_run(client, headers, pid) -> tuple[str, dict]:  # noqa: F811
    spec = _spec(client, headers, pid, {"models": [_entry("lr")]})
    run_id = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    ).json()["id"]
    _wait_run(client, headers, run_id)
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    return run_id, next(t for t in items if t["model_id"] == "lr")


def _wait_kind(client, headers, run_id, kind: str) -> dict:  # noqa: F811
    deadline = time.monotonic() + scaled(180)
    while time.monotonic() < deadline:
        items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
        row = next((t for t in items if t.get("kind") == kind), None)
        if row is not None and row["status"] not in ("queued", "running"):
            return row
        time.sleep(0.3)
    raise AssertionError(f"no {kind} trial appeared")


def test_calibrate_adds_a_calibrated_trial(client) -> None:  # noqa: F811
    import pandas as pd

    headers, pid = _project(client)
    run_id, source = _trained_run(client, headers, pid)
    r = client.post(
        f"/api/v1/runs/{run_id}/trials/{source['id']}/calibrate",
        json={"method": "sigmoid"},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    assert r.json()["action"] == "calibrate"
    row = _wait_kind(client, headers, run_id, "calibrated")
    assert row["status"] == "succeeded", row.get("error")
    assert row["model_id"] == "lr_calibrated"
    assert row["parent_trial_ids"] == [source["id"]]
    assert "Accuracy" in (row["metrics"] or {})
    proba = _load(row["id"]).predict_proba(pd.DataFrame(_iris_rows()))
    assert proba.shape == (12, 3)


def test_calibrate_rejects_bad_requests(client) -> None:  # noqa: F811
    headers, pid = _project(client)
    run_id, source = _trained_run(client, headers, pid)
    url = f"/api/v1/runs/{run_id}/trials/{source['id']}/calibrate"
    r = client.post(url, json={"method": "beta"}, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "calibrate_method_invalid", r.text


# ------------------------------------------------------------------- gains


def test_gains_table_in_plain_numbers() -> None:
    from pycaret_server.api.gains import gains_table

    # 100 rows, 20 positives, all ranked on top: the first fifth catches them all.
    is_pos = [True] * 20 + [False] * 80
    score = [0.9] * 20 + [0.1] * 80
    g = gains_table(is_pos, score)
    assert g["base_rate"] == 0.2 and len(g["groups"]) == 10
    first, second, last = g["groups"][0], g["groups"][1], g["groups"][-1]
    assert (first["share_to"], first["rate"], first["lift"]) == (0.1, 1.0, 5.0)
    assert second["captured"] == 1.0 and last["captured"] == 1.0
    # 0.9 said where 100 % happened, 0.1 where 0 %: 0.1 points off on average.
    assert g["calibration_gap"] == pytest.approx(0.1) and g["brier"] == pytest.approx(0.01)
    # Few rows: fewer groups, never empty ones.
    assert len(gains_table([True, False] * 6, [0.6, 0.4] * 6)["groups"]) == 2


def test_gains_endpoint(client) -> None:  # noqa: F811
    headers, pid = _project(client)
    run_id, source = _trained_run(client, headers, pid)
    r = client.get(f"/api/v1/runs/{run_id}/trials/{source['id']}/gains", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["positive_class"] in body["classes"]
    assert body["rows"] == body["rows_scored"] and body["groups"]
    assert body["groups"][-1]["captured"] == 1.0
    assert 0.0 <= body["calibration_gap"] <= 1.0


def test_shared_snapshots_and_reports_name_the_calibrated_kind() -> None:
    from pycaret_server.model_report.text import S as TEXT
    from pycaret_server.sharing import page, snapshot

    assert "calibrated" in snapshot.KINDS
    assert page._map("en", "kinds")["calibrated"] == "Calibrated"
    assert page._map("es", "kinds")["calibrated"] == "Calibrado"
    assert TEXT["en"]["kind_calibrated"] == "calibrated"


def test_the_class_to_find_follows_the_choice_already_made() -> None:
    import pandas as pd

    from pycaret_server.api.impact import default_positive

    uneven = pd.Series(["ok"] * 90 + ["fraud"] * 10)
    even = pd.Series(["no"] * 48 + ["yes"] * 52)
    assert default_positive(["fraud", "ok"], uneven) == "fraud"  # the rare one
    assert default_positive(["no", "yes"], even) == "yes"  # near even: "yes"
    assert default_positive(["fraud", "ok"], uneven, preferred="ok") == "ok"  # saved choice
    assert default_positive(["fraud", "ok"], uneven, preferred="gone") == "fraud"
    three = pd.Series(["a"] * 5 + ["b"] * 30 + ["c"] * 20)
    assert default_positive(["a", "b", "c"], three) == "a"
