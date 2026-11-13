"""API test: GET /trials/{id}/explain on a real fitted trial (Task 19)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from _timeouts import scaled, scaled_s
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app + orchestrator per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    app = create_app()
    with TestClient(app) as c:
        yield c

    reset_orchestrator()
    event_broker.clear()


# ---------------------------------------------------------------- helpers


def _bootstrap(client: TestClient) -> dict:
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
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _make_experiment(client: TestClient, headers: dict, task: str, project: str) -> str:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": project},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "baseline",
            "task": task,
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _submit_and_wait(
    client: TestClient, headers: dict, exp_id: str, dataset: str, plan_params: dict | None
) -> str:
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "create",
            "model_id": "lr",
            "sklearn_dataset": dataset,
            "plan_params": {"verbose": False, **(plan_params or {})},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    r = client.post(f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(120)}", headers=headers)
    assert r.status_code == 200
    assert r.json()["status"] == "succeeded", r.json().get("error")
    trials = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    assert len(trials) == 1, trials
    return trials[0]["id"]


def _wait_explain(trial_id: str, timeout_s: float = 90.0) -> None:
    """Explainability is stored in a second commit after the trial succeeds."""
    import time

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    deadline = time.monotonic() + scaled(timeout_s)
    while time.monotonic() < deadline:
        with sess_mod.session_factory() as db:
            t = db.get(Trial, trial_id)
            if t is not None and t.explain:
                return
        time.sleep(0.25)
    raise AssertionError("explainability was never stored")


def _create_fitted_trial(
    client: TestClient, headers: dict, model_id: str = "lr"
) -> tuple[str, str]:
    """Submit + wait a 'create' run against iris. Returns (run_id, trial_id)."""
    exp_id = _make_experiment(client, headers, "classification", "Iris")
    trial_id = _submit_and_wait(client, headers, exp_id, "iris", None)
    _wait_explain(trial_id)
    return "", trial_id


def _create_fitted_regression_trial(
    client: TestClient, headers: dict, plan_params: dict | None = None
) -> str:
    exp_id = _make_experiment(client, headers, "regression", "Diabetes")
    trial_id = _submit_and_wait(client, headers, exp_id, "diabetes", plan_params)
    _wait_explain(trial_id)
    return trial_id


# ---------------------------------------------------------------- tests


def test_trial_explain_endpoint(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert len(body["importance"]) == 4  # iris has four input columns
    assert {"column", "mean", "std"} <= set(body["importance"][0])
    means = [row["mean"] for row in body["importance"]]
    assert means == sorted(means, reverse=True)
    assert set(body["overfit"]) == {"metric", "train", "holdout", "flagged"}
    assert body["overfit"]["metric"] == "Accuracy"


def test_trial_explain_regression_end_to_end(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    trial_id = _create_fitted_regression_trial(client, headers)
    body = client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers).json()
    assert body["status"] == "ok"
    assert len(body["importance"]) == 10  # diabetes has ten input columns
    assert body["overfit"]["metric"] == "R2"


def test_trial_explain_failed_and_skipped_are_200(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    for stored in (
        {"status": "failed", "error": "ValueError: boom"},
        {"status": "skipped", "reason": "not supported"},
    ):
        with sess_mod.session_factory() as db:
            db.get(Trial, trial_id).explain = stored
            db.commit()
        r = client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers)
        assert r.status_code == 200
        assert r.json() == stored


def test_trial_explain_404_when_no_record(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    with sess_mod.session_factory() as db:
        db.get(Trial, trial_id).explain = None
        db.commit()
    assert client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers).status_code == 404
    assert client.get("/api/v1/trials/nope/explain", headers=headers).status_code == 404


def test_trial_explain_denied_to_other_workspace_member(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.auth import hash_password
    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import User

    with sess_mod.session_factory() as db:
        db.add(
            User(
                email="outsider@example.com",
                password_hash=hash_password("outsiderpass1"),
                is_active=True,
                is_superuser=False,
            )
        )
        db.commit()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "outsider@example.com", "password": "outsiderpass1"},
    )
    assert r.status_code == 200, r.text
    outsider = {"Authorization": f"Bearer {r.json()['access_token']}"}
    # Project roles (T27): a caller with no access to the trial's project gets
    # the same 404 as for a missing trial, so trial ids cannot be probed.
    r = client.get(f"/api/v1/trials/{trial_id}/explain", headers=outsider)
    assert r.status_code == 404
    assert "status" not in r.json()
    assert client.get(f"/api/v1/trials/{trial_id}/explain").status_code in (401, 403)


def test_safe_explain_reports_failure_and_skip(client: TestClient) -> None:
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import _safe_explain

    failed = _safe_explain(object(), object(), TaskType.CLASSIFICATION)
    assert failed["status"] == "failed"
    assert "error" in failed
    other = next(t for t in TaskType if t not in (TaskType.CLASSIFICATION, TaskType.REGRESSION))
    assert _safe_explain(object(), object(), other)["status"] == "skipped"


def test_configured_metric_comes_from_run_plan_params(client: TestClient) -> None:
    from pycaret_server.runs.orchestrator import _configured_metric

    assert _configured_metric({"sort": "RMSE"}, {}) == "RMSE"
    assert _configured_metric(None, {"optimize": "F1"}) == "F1"
    assert _configured_metric({"optimize": "MAE", "sort": "R2"}) == "MAE"
    assert _configured_metric(None, {}) is None
