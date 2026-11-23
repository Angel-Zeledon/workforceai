"""API tests for Blend / Stack ensembles from the results screen (Task 31).

- 422 validation + failure isolation run against hand-inserted Run/Trial
  rows (nothing fitted).
- One real end-to-end test trains two fast iris models, then blends and
  stacks them as new trials of the same run.

Fixture + helpers are duplicated locally, matching this suite's convention
of self-contained test files.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator

import pytest
from _timeouts import scaled, scaled_s
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    with TestClient(create_app()) as c:
        yield c

    reset_orchestrator()
    event_broker.clear()


# ---------------------------------------------------------------- helpers


def _headers(client: TestClient) -> dict:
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
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _experiment(client: TestClient, headers: dict, task: str = "classification") -> str:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": f"Iris {uuid.uuid4().hex[:6]}"},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "ens",
            "task": task,
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _fake_run(
    client: TestClient,
    headers: dict,
    models: list[str],
    *,
    task: str = "classification",
    snapshot: dict | None = None,
) -> tuple[str, list[str]]:
    """Insert a succeeded Run + succeeded Trials directly (nothing fitted)."""
    from pycaret_server.db import Experiment, Project, Run, Trial, get_session

    exp_id = _experiment(client, headers, task)
    me = client.get("/api/v1/auth/me", headers=headers).json()
    s = get_session()
    try:
        exp = s.get(Experiment, exp_id)
        ws_id = s.get(Project, exp.project_id).workspace_id
        run = Run(
            experiment_id=exp_id,
            status="succeeded",
            created_by=me["id"],
            snapshot=snapshot if snapshot is not None else {"task": task},
        )
        s.add(run)
        s.commit()
        ids = []
        for m in models:
            t = Trial(
                run_id=run.id,
                experiment_id=exp_id,
                workspace_id=ws_id,
                name=m,
                model_id=m,
                kind="compare",
                status="succeeded",
                stored_path=f"file:///nowhere/{m}.pkl",
                metrics={"Accuracy": 0.9},
            )
            s.add(t)
            s.commit()
            ids.append(t.id)
        return run.id, ids
    finally:
        s.close()


def _wait_trial(client: TestClient, headers: dict, run_id: str, trial_id: str) -> dict:
    deadline = time.monotonic() + scaled(120)
    while time.monotonic() < deadline:
        items = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
        row = next(t for t in items if t["id"] == trial_id)
        if row["status"] not in ("queued", "running"):
            return row
        time.sleep(0.3)
    raise AssertionError(f"trial {trial_id} did not finish")


# ----------------------------------------------------------- validation


def test_options_and_422s(client: TestClient) -> None:
    headers = _headers(client)
    run_id, (lr, ridge) = _fake_run(client, headers, ["lr", "ridge"])

    opts = client.get(f"/api/v1/runs/{run_id}/ensembles/options", headers=headers).json()
    assert opts["supported"] is True
    by_id = {t["id"]: t for t in opts["trials"]}
    assert by_id[lr]["supports_proba"] is True
    assert by_id[ridge]["supports_proba"] is False

    url = f"/api/v1/runs/{run_id}/ensembles"
    r = client.post(url, json={"kind": "blend", "trial_ids": [lr]}, headers=headers)
    assert r.status_code == 422 and "at least 2" in r.json()["detail"]
    r = client.post(
        url, json={"kind": "blend", "trial_ids": [lr, ridge], "method": "soft"}, headers=headers
    )
    assert r.status_code == 422 and "Soft voting" in r.json()["detail"]
    r = client.post(
        url,
        json={"kind": "stack", "trial_ids": [lr, ridge], "meta_learner": "catboost"},
        headers=headers,
    )
    assert r.status_code == 422 and "not offered" in r.json()["detail"]
    r = client.post(url, json={"kind": "vote", "trial_ids": [lr, ridge]}, headers=headers)
    assert r.status_code == 422  # pydantic: kind is blend | stack

    other_run, (other,) = _fake_run(client, headers, ["rf"])
    r = client.post(url, json={"kind": "blend", "trial_ids": [lr, other]}, headers=headers)
    # Trials of another run read as unknown, so their names never leak.
    assert r.status_code == 422 and "not found in this run" in r.json()["detail"]
    assert "rf" not in r.json()["detail"]
    assert other_run != run_id

    r = client.post(
        "/api/v1/runs/nope/ensembles",
        json={"kind": "blend", "trial_ids": [lr, ridge]},
        headers=headers,
    )
    assert r.status_code == 404
    r = client.post(url, json={"kind": "blend", "trial_ids": [lr, ridge]})
    assert r.status_code == 401


def test_unsupported_task_is_rejected(client: TestClient) -> None:
    headers = _headers(client)
    run_id, ids = _fake_run(client, headers, ["kmeans", "ap"], task="clustering")
    opts = client.get(f"/api/v1/runs/{run_id}/ensembles/options", headers=headers).json()
    assert opts["supported"] is False and "classification and regression" in opts["reason"]
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 422


def test_failed_ensemble_leaves_the_run_succeeded(client: TestClient) -> None:
    """The snapshot carries no dataset, so the job fails; the run must not flip."""
    headers = _headers(client)
    run_id, ids = _fake_run(client, headers, ["lr", "nb"])
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "stack", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert body["kind"] == "stacked"
    assert body["parent_trial_ids"] == ids

    row = _wait_trial(client, headers, run_id, body["id"])
    assert row["status"] == "failed"
    assert "dataset" in row["error"] or "sklearn_dataset" in row["error"]
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "succeeded"


def test_coded_failure_keeps_the_ensemble_record(client: TestClient, monkeypatch) -> None:
    """A coded engine error is merged into ``params``; ``_ensemble`` is not lost."""
    from pycaret.core.errors import ConfigurationError

    from pycaret_server.runs import orchestrator

    def _boom(*_a, **_k):
        raise ConfigurationError("bad metric", code="metric_unknown", metric="zzz")

    monkeypatch.setattr(orchestrator, "_fit_experiment_from_payload", _boom)
    headers = _headers(client)
    run_id, ids = _fake_run(client, headers, ["lr", "nb"])
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    row = _wait_trial(client, headers, run_id, r.json()["id"])
    assert row["status"] == "failed"
    assert row["error_code"] == "metric_unknown"
    assert row["error_params"] == {"metric": "zzz"}
    detail = client.get(f"/api/v1/runs/{run_id}/trials/{row['id']}", headers=headers).json()
    assert detail["error_code"] == "metric_unknown"
    assert "_ensemble" in detail["params"]


# ------------------------------------------------------------- end to end


def test_blend_and_stack_end_to_end(client: TestClient) -> None:
    from pycaret_server.db import Trial, get_session

    headers = _headers(client)
    exp_id = _experiment(client, headers)
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "compare",
            "sklearn_dataset": "iris",
            "plan_params": {"include_models": ["lr", "nb"], "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    run = client.post(
        f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(120)}", headers=headers
    ).json()
    assert run["status"] == "succeeded", run.get("error")
    members = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    # The auto-added baseline (T20) is a reference model, never an ensemble member.
    ids = [t["id"] for t in members if not t.get("is_baseline")]
    assert len(ids) == 2

    s = get_session()
    try:
        before = {t.id: (t.stored_path, t.sha256) for t in s.query(Trial).filter(Trial.id.in_(ids))}
    finally:
        s.close()

    url = f"/api/v1/runs/{run_id}/ensembles"
    blend = client.post(url, json={"kind": "blend", "trial_ids": ids}, headers=headers)
    assert blend.status_code == 202, blend.text
    assert blend.json()["name"] == "Blend (2 models, soft voting)"
    stack = client.post(
        url, json={"kind": "stack", "trial_ids": ids, "meta_learner": "lr"}, headers=headers
    )
    assert stack.status_code == 202, stack.text

    member_keys = set(members[0]["metrics"])
    for created, kind in ((blend.json(), "blended"), (stack.json(), "stacked")):
        row = _wait_trial(client, headers, run_id, created["id"])
        assert row["status"] == "succeeded", row["error"]
        assert row["kind"] == kind
        assert row["has_artifact"] is True
        assert set(row["parent_trial_ids"]) == set(ids)
        assert set(row["metrics"]) == member_keys
        assert 0.0 <= row["metrics"]["Accuracy"] <= 1.0

    detail = client.get(f"/api/v1/runs/{run_id}/trials/{blend.json()['id']}", headers=headers)
    assert detail.json()["params"]["_ensemble"]["method"] == "soft"

    # Members untouched; run still succeeded.
    s = get_session()
    try:
        after = {t.id: (t.stored_path, t.sha256) for t in s.query(Trial).filter(Trial.id.in_(ids))}
    finally:
        s.close()
    assert after == before
    assert client.get(f"/api/v1/runs/{run_id}", headers=headers).json()["status"] == "succeeded"

    # The ensemble's artifact downloads like any trial's.
    dl = client.get(f"/api/v1/runs/{run_id}/trials/{blend.json()['id']}/download", headers=headers)
    assert dl.status_code == 200 and len(dl.content) > 0


def test_members_from_different_search_variants_are_rejected(client: TestClient) -> None:
    from pycaret_server.db import Job, get_session

    headers = _headers(client)
    run_id, ids = _fake_run(client, headers, ["lr", "nb"])
    s = get_session()
    try:
        for tid, override in zip(ids, ({}, {"normalize": True}), strict=True):
            s.add(
                Job(
                    kind="trial",
                    status="succeeded",
                    run_id=run_id,
                    correlation_id=tid,
                    payload={"variant_override": override},
                )
            )
        s.commit()
    finally:
        s.close()
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 422 and "preprocessing variants" in r.json()["detail"]


def test_regression_average_end_to_end_reuses_round(client: TestClient) -> None:
    """Averaging on diabetes; the run's ``round`` reaches the ensemble too."""
    headers = _headers(client)
    exp_id = _experiment(client, headers, "regression")
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "compare",
            "sklearn_dataset": "diabetes",
            "plan_params": {"include_models": ["lr", "ridge"], "round": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    run = client.post(
        f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(120)}", headers=headers
    ).json()
    assert run["status"] == "succeeded", run.get("error")
    ids = [
        t["id"]
        for t in client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
        if not t.get("is_baseline")
    ]

    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    assert r.json()["name"] == "Blend (2 models, averaging)"
    row = _wait_trial(client, headers, run_id, r.json()["id"])
    assert row["status"] == "succeeded", row["error"]
    assert "R2" in row["metrics"]
    for v in row["metrics"].values():
        assert round(v, 2) == v  # round=2 forwarded from the run's plan_params


def test_run_scored_without_cv_is_rejected_with_a_reason(client: TestClient) -> None:
    headers = _headers(client)
    run_id, ids = _fake_run(
        client,
        headers,
        ["lr", "nb"],
        snapshot={"task": "classification", "plan_params": {"cross_validation": False}},
    )
    opts = client.get(f"/api/v1/runs/{run_id}/ensembles/options", headers=headers).json()
    assert opts["supported"] is False and "cross-validation turned off" in opts["reason"]
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 422 and "can't reproduce" in r.json()["detail"]


def test_submit_failure_marks_the_trial_failed_and_is_audited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that can't be submitted must not leave a trial queued forever."""
    from sqlalchemy import select

    from pycaret_server.db import AuditLog, Job, get_session
    from pycaret_server.runs import orchestrator

    class _Broken:
        def submit_job(self, *_a, **_k):
            raise RuntimeError("worker pool is down")

    headers = _headers(client)
    run_id, ids = _fake_run(client, headers, ["lr", "nb"])
    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: _Broken())
    r = client.post(
        f"/api/v1/runs/{run_id}/ensembles",
        json={"kind": "blend", "trial_ids": ids},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    trial_id = r.json()["id"]
    row = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    assert row["status"] == "failed"
    assert "worker pool is down" in row["error"]

    s = get_session()
    try:
        # Trial and job were committed together.
        assert s.scalars(select(Job).where(Job.correlation_id == trial_id)).first() is not None
        audited = s.scalars(
            select(AuditLog).where(AuditLog.path == f"/api/v1/runs/{run_id}/ensembles")
        ).all()
    finally:
        s.close()
    assert len(audited) == 1 and audited[0].method == "POST"


def test_reasons_are_coded_for_the_web(client: TestClient) -> None:
    """Every reason carries a stable code (+ params) next to the English text."""
    headers = _headers(client)
    run_id, (lr, ridge) = _fake_run(client, headers, ["lr", "ridge"])
    url = f"/api/v1/runs/{run_id}/ensembles"

    r = client.post(url, json={"kind": "blend", "trial_ids": [lr]}, headers=headers)
    body = r.json()
    assert r.status_code == 422 and body["code"] == "ensemble_request_invalid"
    assert body["params"] == {"reason_code": "ensemble_too_few_models", "min": 2}

    r = client.post(
        url, json={"kind": "blend", "trial_ids": [lr, ridge], "method": "soft"}, headers=headers
    )
    p = r.json()["params"]
    assert p["reason_code"] == "ensemble_soft_needs_proba" and p["names"] == "ridge"

    clustering, ids = _fake_run(client, headers, ["kmeans", "ap"], task="clustering")
    opts = client.get(f"/api/v1/runs/{clustering}/ensembles/options", headers=headers).json()
    assert opts["reason_code"] == "ensemble_task_unsupported"
    assert opts["reason_params"] == {"task": "clustering"}
    assert {t["reason_code"] for t in opts["trials"]} == {"ensemble_task_unsupported"}


def test_bagging_rejects_an_out_of_range_estimator_count(client: TestClient) -> None:
    headers = _headers(client)
    run_id, (lr,) = _fake_run(client, headers, ["lr"])
    url = f"/api/v1/runs/{run_id}/trials/{lr}/ensemble"
    for bad in (500, 1, "many"):
        r = client.post(url, json={"method": "Bagging", "n_estimators": bad}, headers=headers)
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["code"] == "n_estimators_out_of_range"
        assert r.json()["params"] == {"min": 2, "max": 200}
