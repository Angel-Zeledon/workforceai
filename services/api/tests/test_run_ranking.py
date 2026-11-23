"""Runs rank by the user's metric, else the task default, with engine direction."""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.runs.ranking import choose_metric, rank_metrics

NAN = float("nan")


def _order(task, metrics, **plan):
    order, by = rank_metrics(task, metrics, (plan or None,))
    return order, by


def test_user_metric_wins_over_default():
    rows = [{"Accuracy": 0.9, "F1": 0.5}, {"Accuracy": 0.8, "F1": 0.7}]
    assert _order("classification", rows, sort="F1") == ([1, 0], "F1")


def test_task_defaults():
    assert _order("classification", [{"Accuracy": 0.7}, {"Accuracy": 0.9}])[1] == "Accuracy"
    assert _order("regression", [{"R2": 0.1, "MAE": 1}, {"R2": 0.5, "MAE": 2}]) == ([1, 0], "R2")
    assert _order("clustering", [{"Silhouette": 0.1}, {"Silhouette": 0.4}]) == (
        [1, 0],
        "Silhouette",
    )


def test_time_series_mase_lower_is_better():
    rows = [{"MASE": 2.0, "RMSE": 1.0}, {"MASE": 0.8, "RMSE": 9.0}]
    assert _order("time_series", rows) == ([1, 0], "MASE")


def test_lower_is_better_user_metric():
    rows = [{"MAE": 3.0}, {"MAE": 1.0}]
    assert _order("regression", rows, sort="MAE") == ([1, 0], "MAE")


def test_non_finite_and_missing_last_stable():
    rows = [{"Accuracy": NAN}, {"Accuracy": 0.5}, {}, {"Accuracy": float("inf")}, {"Accuracy": 0.9}]
    assert _order("classification", rows)[0] == [4, 1, 0, 2, 3]


def test_anomaly_unranked_and_unknown_metric_falls_back():
    rows = [{"X": 1.0}, {"X": 2.0}]
    assert _order("anomaly", rows) == ([0, 1], None)
    assert choose_metric("classification", "Nope", [{"AUC": 0.9}]) == "AUC"
    assert _order("anomaly", rows, sort="X")[1] == "X"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def _finalise(client, task, plan_params, trials):
    """Create a run with ``trials`` = [(model, status, metrics)], reconcile, return (run json, trials)."""
    from pycaret_server.db import Experiment, Project, Run, Trial, get_session
    from pycaret_server.runs.orchestrator import reconcile_run_status

    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "a@example.com",
            "password": "supersecret",
            "display_name": "A",
            "workspace_name": "W",
        },
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    p = client.post(
        f"/api/v1/workspaces/{ws}/projects", json={"name": f"P{uuid.uuid4().hex[:6]}"}, headers=h
    ).json()["id"]
    exp_id = client.post(
        f"/api/v1/projects/{p}/experiments",
        json={"name": "e", "task": task, "target": "t", "setup_params": {}},
        headers=h,
    ).json()["id"]
    me = client.get("/api/v1/auth/me", headers=h).json()
    s = get_session()
    try:
        wsid = s.get(Project, s.get(Experiment, exp_id).project_id).workspace_id
        run = Run(
            experiment_id=exp_id,
            status="running",
            created_by=me["id"],
            snapshot={"plan_params": plan_params},
        )
        s.add(run)
        s.commit()
        for model, status, metrics in trials:
            s.add(
                Trial(
                    run_id=run.id,
                    experiment_id=exp_id,
                    workspace_id=wsid,
                    name=model,
                    model_id=model,
                    kind="compare",
                    status=status,
                    metrics=metrics,
                )
            )
        s.commit()
        run_id = run.id
        reconcile_run_status(s, run_id)
    finally:
        s.close()
    body = client.get(f"/api/v1/runs/{run_id}", headers=h).json()
    items = client.get(f"/api/v1/runs/{run_id}/trials", headers=h).json()["items"]
    return body, {t["model_id"]: t for t in items}


def test_finalise_ranks_by_chosen_metric(client):
    body, t = _finalise(
        client,
        "classification",
        {"sort": "F1"},
        [
            ("a", "succeeded", {"Accuracy": 0.9, "F1": 0.5}),
            ("b", "succeeded", {"Accuracy": 0.8, "F1": 0.7}),
            ("c", "failed", {}),
        ],
    )
    assert body["ranked_by"] == "F1"
    assert t["b"]["rank"] == 1 and t["b"]["is_best"] and t["a"]["rank"] == 2
    assert t["c"]["rank"] is None and not t["c"]["is_best"]
    assert [r["Model"] for r in body["leaderboard"]] == ["b", "a"]


def test_finalise_clustering_default_silhouette(client):
    body, t = _finalise(
        client,
        "clustering",
        {},
        [("k1", "succeeded", {"Silhouette": 0.2}), ("k2", "succeeded", {"Silhouette": 0.6})],
    )
    assert body["ranked_by"] == "Silhouette" and t["k2"]["is_best"]


def test_finalise_anomaly_unranked_by(client):
    body, _ = _finalise(client, "anomaly", {}, [("i", "succeeded", {"Foo": 1.0})])
    assert body["ranked_by"] is None


def test_late_trials_are_ranked_into_a_finished_run(client):
    """An ensemble / tuned trial finishing after the run did is ranked and may be best."""
    from pycaret_server.db import Run, Trial, get_session
    from pycaret_server.runs.orchestrator import reconcile_run_status

    body, t = _finalise(
        client,
        "classification",
        {},
        [
            ("a", "succeeded", {"Accuracy": 0.8}),
            ("b", "succeeded", {"Accuracy": 0.7}),
        ],
    )
    run_id = body["id"]
    s = get_session()
    try:
        base = s.query(Trial).filter(Trial.run_id == run_id).first()
        late = Trial(
            run_id=run_id,
            experiment_id=base.experiment_id,
            workspace_id=base.workspace_id,
            name="ens",
            model_id="ens",
            kind="blend",
            status="running",
        )
        s.add(late)
        s.commit()
        # Still in flight: nothing moves.
        reconcile_run_status(s, run_id)
        assert s.get(Trial, late.id).rank is None
        late.status = "succeeded"
        late.metrics = {"Accuracy": 0.95}
        s.commit()
        reconcile_run_status(s, run_id)
        s.expire_all()
        rows = {x.model_id: x for x in s.query(Trial).filter(Trial.run_id == run_id)}
    finally:
        s.close()
    assert rows["ens"].rank == 1 and rows["ens"].is_best
    assert rows["a"].rank == 2 and not rows["a"].is_best
    assert rows["b"].rank == 3
    s = get_session()
    try:
        board = [r["Model"] for r in s.get(Run, run_id).leaderboard]
    finally:
        s.close()
    assert board == ["ens", "a", "b"]
