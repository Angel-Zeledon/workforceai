"""Task 24: per-deployment drift thresholds/alerts and guarded scheduled retraining.

Scheduled work is exercised by calling the scheduler handlers directly
(``run_drift_monitor`` / ``run_deployment_retrain``) — nothing sleeps, and
retrain runs are stubbed at ``dispatch_run`` so no model is trained.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

KEY_HEADER = "X-PyCaret-Monitor-Key"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "t24.db"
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
    from pycaret_server.api.external_deployments import reset_rate_limits
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.notifications import register_email_notifier
    from pycaret_server.runs.orchestrator import reset_orchestrator
    from pycaret_server.scheduler import shutdown_scheduler
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    reset_rate_limits()
    shutdown_scheduler()
    with TestClient(create_app()) as c:
        yield c
    register_email_notifier(None)
    shutdown_scheduler()
    reset_registry()
    reset_orchestrator()
    get_settings.cache_clear()


@pytest.fixture
def fired(monkeypatch) -> list[tuple[str, dict]]:
    """Capture webhook fan-out instead of starting delivery threads."""
    calls: list[tuple[str, dict]] = []
    import pycaret_server.webhooks as wh

    monkeypatch.setattr(
        wh, "fire_event_async", lambda event, payload: calls.append((event, payload))
    )
    return calls


def _auth(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _bootstrap(client: TestClient) -> tuple[dict, str]:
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
    tok = r.json()
    ws = client.get("/api/v1/workspaces", headers=_auth(tok)).json()[0]["id"]
    return tok, ws


def _session():
    from pycaret_server.db import get_session

    return get_session()


def _user_id(s) -> str:
    from pycaret_server.db import User

    return s.scalars(select(User).limit(1)).one().id


def _seed(ws: str, *, current_metrics: dict | None = None) -> dict[str, str]:
    """Workspace graph: recipe v1/v2, dataset v1/v2, deployed pipeline v1."""
    from pycaret_server.db import (
        Dataset,
        DataSource,
        Deployment,
        Experiment,
        Pipeline,
        PipelineSpec,
        Project,
        Trial,
    )

    s = _session()
    try:
        uid = _user_id(s)
        proj = Project(workspace_id=ws, name="p", created_by=uid)
        s.add(proj)
        s.flush()
        exp = Experiment(
            project_id=proj.id, name="e", task="classification", target="y", created_by=uid
        )
        ds = DataSource(
            workspace_id=ws, name="d", kind="csv_upload", config={"path": "x.csv"}, created_by=uid
        )
        s.add_all([exp, ds])
        s.flush()
        d1 = Dataset(workspace_id=ws, data_source_id=ds.id, version=1, created_by=uid)
        d2 = Dataset(workspace_id=ws, data_source_id=ds.id, version=2, created_by=uid)
        s.add_all([d1, d2])
        s.flush()
        fam = "fam-spec"
        sel = {"mode": "compare"}
        spec1 = PipelineSpec(
            experiment_id=exp.id,
            dataset_id=d1.id,
            name="churn",
            family_id=fam,
            version=1,
            model_selection_json=sel,
            created_by=uid,
        )
        spec2 = PipelineSpec(
            experiment_id=exp.id,
            dataset_id=d1.id,
            name="churn",
            family_id=fam,
            version=2,
            model_selection_json=sel,
            created_by=uid,
        )
        s.add_all([spec1, spec2])
        s.flush()
        pipe = Pipeline(
            workspace_id=ws,
            name="churn-model",
            stored_path="prev.pkl",
            sha256="a" * 64,
            family_id="fam-pipe",
            version=1,
            created_by=uid,
            pipeline_spec_id=spec1.id,
            pipeline_spec_version=1,
        )
        s.add(pipe)
        s.flush()
        cur = Trial(
            workspace_id=ws,
            model_id="lr",
            status="succeeded",
            metrics=current_metrics if current_metrics is not None else {"Accuracy": 0.80},
            fitted_pipeline_id=pipe.id,
        )
        s.add(cur)
        s.flush()
        dep = Deployment(
            workspace_id=ws,
            pipeline_id=pipe.id,
            trial_id=cur.id,
            endpoint_slug="churn-prod",
            status="active",
            created_by=uid,
        )
        s.add(dep)
        s.commit()
        return {
            "deployment": dep.id,
            "pipeline": pipe.id,
            "spec1": spec1.id,
            "spec2": spec2.id,
            "dataset2": d2.id,
            "data_source": ds.id,
            "experiment": exp.id,
            "user": uid,
        }
    finally:
        s.close()


def _log_predictions(ws: str, dep_id: str, *, drift: bool, n: int = 60) -> None:
    """Older half ~ x in [0, 1); newer half shifted far away when ``drift``."""
    from pycaret_server.db import PredictionLog

    s = _session()
    try:
        t0 = datetime.now(UTC) - timedelta(hours=2)
        for i in range(2 * n):
            newer = i >= n
            x = (i % 10) / 10.0 + (5.0 if (drift and newer) else 0.0)
            s.add(
                PredictionLog(
                    deployment_id=dep_id,
                    workspace_id=ws,
                    request_id=f"r{i}",
                    n_rows=1,
                    status="ok",
                    request_sample=[{"x": x, "stable": float(i % 7), "color": ["a", "b"][i % 2]}],
                    created_at=t0 + timedelta(seconds=i),
                )
            )
        s.commit()
    finally:
        s.close()


# ===================================================================== drift


def test_drift_settings_default_then_upsert(client):
    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]

    r = client.get(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schedule_id"] is None and body["psi_threshold"] == 0.2
    assert body["enabled"] is False

    r = client.put(
        f"/api/v1/deployments/{dep}/drift-settings",
        headers=_auth(tok),
        json={"psi_threshold": 0.3, "feature_thresholds": {"x": 1.5}, "interval_seconds": 600},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schedule_id"] and body["enabled"] is True
    assert body["psi_threshold"] == 0.3 and body["feature_thresholds"] == {"x": 1.5}
    assert body["interval_seconds"] == 600

    # Second PUT updates the same schedule row instead of adding another.
    r = client.put(
        f"/api/v1/deployments/{dep}/drift-settings",
        headers=_auth(tok),
        json={"psi_threshold": 0.25, "enabled": False},
    )
    assert r.json()["schedule_id"] == body["schedule_id"]
    sched = client.get(f"/api/v1/workspaces/{ws}/schedules", headers=_auth(tok)).json()["items"]
    assert [x["kind"] for x in sched] == ["drift_monitor"]
    assert sched[0]["spec"]["psi_threshold"] == 0.25 and sched[0]["enabled"] is False

    bad = client.put(
        f"/api/v1/deployments/{dep}/drift-settings",
        headers=_auth(tok),
        json={"psi_threshold": 0.2, "feature_thresholds": {"x": -1}},
    )
    assert bad.status_code == 400


def test_scheduled_check_opens_alert_once_and_notifies(client, fired):
    from pycaret_server.db import DriftAlert
    from pycaret_server.notifications import register_email_notifier
    from pycaret_server.scheduler import run_drift_monitor

    emails: list[tuple[str, dict]] = []
    register_email_notifier(lambda db, kind, payload: emails.append((kind, payload)) or "sent")
    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    _log_predictions(ws, dep, drift=True)
    sched_id = client.put(
        f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok), json={}
    ).json()["schedule_id"]

    run_drift_monitor(job_id=sched_id)

    alerts = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()
    assert alerts["total"] == 1
    a = alerts["items"][0]
    assert a["status"] == "open" and a["psi_threshold"] == 0.2
    breached = {b["feature"] for b in a["breached_features"]}
    assert "x" in breached and "stable" not in breached and "color" not in breached
    assert a["max_psi"] > 0.2
    assert a["notifications"] == {"webhook": "queued", "email": "sent"}
    assert [e for e, _ in fired] == ["drift.alert"]
    assert fired[0][1]["deployment_id"] == dep and fired[0][1]["alert_id"] == a["id"]
    assert [k for k, _ in emails] == ["drift_alert"]

    # The breach persists: same alert, bumped, nobody re-notified.
    run_drift_monitor(job_id=sched_id)
    alerts = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()
    assert alerts["total"] == 1 and alerts["items"][0]["occurrences"] == 2
    assert len(fired) == 1 and len(emails) == 1

    sched = client.get(f"/api/v1/schedules/{sched_id}", headers=_auth(tok)).json()
    assert sched["last_status"] == "ok"

    # A clean report (here: externally POSTed) resolves the incident.
    now = datetime.now(UTC)
    r = client.post(
        f"/api/v1/deployments/{dep}/drift-reports",
        headers=_auth(tok),
        json={
            "window_start": (now - timedelta(days=1)).isoformat(),
            "window_end": now.isoformat(),
            "drift_score": 0.01,
            "feature_drift_json": {"x": {"score": 0.01, "kind": "psi"}},
        },
    )
    assert r.status_code == 201, r.text
    s = _session()
    try:
        row = s.scalars(select(DriftAlert)).one()
        assert row.status == "resolved" and row.resolved_at is not None
    finally:
        s.close()


def test_feature_override_suppresses_alert_and_email_seam_is_optional(client, fired):
    from pycaret_server.scheduler import run_drift_monitor

    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    _log_predictions(ws, dep, drift=True)
    sched_id = client.put(
        f"/api/v1/deployments/{dep}/drift-settings",
        headers=_auth(tok),
        json={"psi_threshold": 0.2, "feature_thresholds": {"x": 100.0}},
    ).json()["schedule_id"]
    run_drift_monitor(job_id=sched_id)
    assert (
        client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()["total"]
        == 0
    )
    assert fired == []

    # Lower the override: alert fires; with no email module, email is reported, not raised.
    client.put(
        f"/api/v1/deployments/{dep}/drift-settings",
        headers=_auth(tok),
        json={"psi_threshold": 0.2, "feature_thresholds": {"x": 0.5}},
    )
    run_drift_monitor(job_id=sched_id)
    items = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()[
        "items"
    ]
    assert len(items) == 1
    assert items[0]["breached_features"][0]["threshold"] == 0.5
    assert items[0]["notifications"]["email"] == "not_configured"


def test_external_deployment_drift_alert_and_acknowledge(client, fired):
    from pycaret_server.db import Trial

    tok, ws = _bootstrap(client)
    s = _session()
    try:
        t = Trial(workspace_id=ws, model_id="lr", kind="standard", status="succeeded")
        s.add(t)
        s.commit()
        trial_id = t.id
    finally:
        s.close()
    ext = client.post(
        f"/api/v1/workspaces/{ws}/external-deployments",
        headers=_auth(tok),
        json={"name": "prod-eu", "trial_id": trial_id, "platform": "aws-ecs"},
    ).json()
    recs = [
        {
            "features": {"age": 30.0 + (i % 10) + (50.0 if i >= 60 else 0.0)},
            "prediction": i % 2,
            "request_id": f"q{i}",
        }
        for i in range(120)
    ]
    r = client.post(
        f"/api/v1/external-deployments/{ext['id']}/predictions",
        headers={KEY_HEADER: ext["key"]},
        json={"records": recs},
    )
    assert r.status_code == 200, r.text
    dep = ext["deployment_id"]

    r = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["report"] is not None and body["alert"]["status"] == "open"

    listed = client.get(f"/api/v1/workspaces/{ws}/drift-alerts", headers=_auth(tok)).json()
    assert listed["total"] == 1 and listed["items"][0]["deployment_label"] == "prod-eu"
    assert (
        client.get(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok)).json()[
            "external"
        ]
        is True
    )

    alert_id = listed["items"][0]["id"]
    r = client.post(f"/api/v1/drift-alerts/{alert_id}/acknowledge", headers=_auth(tok))
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    open_only = client.get(
        f"/api/v1/workspaces/{ws}/drift-alerts", params={"status": "open"}, headers=_auth(tok)
    ).json()
    assert open_only["total"] == 0

    # Retraining is not offered for external deployments.
    assert (
        client.get(f"/api/v1/deployments/{dep}/retrain-settings", headers=_auth(tok)).status_code
        == 404
    )


# ================================================================= retrain


class _FakeDispatch:
    """Stands in for ``dispatch_run``: writes a queued Run, records the request."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail: str | None = None

    def __call__(
        self, db, experiment, body, *, user_id, triggered_by, triggered_by_id, pipeline_spec
    ):
        from fastapi import HTTPException

        from pycaret_server.db import Run

        if self.fail:
            raise HTTPException(400, self.fail)
        self.calls.append(
            {
                "data_source_id": body.data_source_id,
                "plan": body.plan,
                "spec_version": pipeline_spec.version,
                "triggered_by": triggered_by,
                "triggered_by_id": triggered_by_id,
            }
        )
        run = Run(
            experiment_id=experiment.id,
            status="queued",
            created_by=user_id,
            snapshot={"triggered_by": triggered_by, "triggered_by_id": triggered_by_id},
            pipeline_spec_id=pipeline_spec.id,
            pipeline_spec_version=pipeline_spec.version,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return run


@pytest.fixture
def fake_dispatch(monkeypatch) -> _FakeDispatch:
    import pycaret_server.runs.dispatch as dispatch_mod

    fake = _FakeDispatch()
    monkeypatch.setattr(dispatch_mod, "dispatch_run", fake)
    return fake


def _finish_run(run_id: str, trials: list[dict], *, status: str = "succeeded") -> None:
    """Simulate workers: add trials, then let the real reconciler settle the run."""
    from pycaret_server.db import Run, Trial
    from pycaret_server.runs.orchestrator import reconcile_run_status

    s = _session()
    try:
        run = s.get(Run, run_id)
        from pycaret_server.db import Experiment, Project

        exp = s.get(Experiment, run.experiment_id)
        ws = s.get(Project, exp.project_id).workspace_id
        for i, t in enumerate(trials):
            trial = Trial(
                run_id=run_id,
                experiment_id=run.experiment_id,
                workspace_id=ws,
                model_id=t.get("model_id", f"m{i}"),
                status=t.get("status", status),
                metrics=t.get("metrics"),
                stored_path=f"cand-{i}.pkl",
                sha256=f"{i}" * 64,
            )
            s.add(trial)
        run.status = "running"
        s.commit()
        reconcile_run_status(s, run_id)
    finally:
        s.close()


def _retrain_schedule(client, tok, dep, **spec) -> str:
    body = {"interval_seconds": 3600, **spec}
    r = client.put(f"/api/v1/deployments/{dep}/retrain-settings", headers=_auth(tok), json=body)
    assert r.status_code == 200, r.text
    return r.json()["schedule_id"]


def _decisions(client, tok, dep) -> list[dict]:
    r = client.get(f"/api/v1/deployments/{dep}/retrain-decisions", headers=_auth(tok))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_retrain_settings_resolve_latest_recipe_and_dataset(client):
    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    r = client.get(f"/api/v1/deployments/{ids['deployment']}/retrain-settings", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schedule_id"] is None
    assert body["resolved_pipeline_spec"]["version"] == 2
    assert body["resolved_dataset"]["version"] == 2
    assert body["effective_primary_metric"] == "Accuracy" and body["higher_is_better"] is True
    assert body["current_metrics"] == {"Accuracy": 0.8}
    assert body["problems"] == []

    bad = client.put(
        f"/api/v1/deployments/{ids['deployment']}/retrain-settings",
        headers=_auth(tok),
        json={"margin_type": "percent"},
    )
    assert bad.status_code == 400


def test_retrain_promotes_winner_as_new_pipeline_version(client, fake_dispatch, fired):
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep, margin=0.02)

    run_deployment_retrain(job_id=sched_id)
    assert fake_dispatch.calls == [
        {
            "data_source_id": ids["data_source"],
            "plan": "compare",
            "spec_version": 2,
            "triggered_by": "retrain_schedule",
            "triggered_by_id": sched_id,
        }
    ]
    (pending,) = _decisions(client, tok, dep)
    assert pending["status"] == "pending" and pending["dataset_version"] == 2

    # Completing the run settles the decision through the reconcile hook.
    _finish_run(
        pending["run_id"],
        [
            {"model_id": "rf", "metrics": {"Accuracy": 0.86}},
            {"model_id": "dt", "metrics": {"Accuracy": 0.83}},
            {"model_id": "xx", "status": "failed"},
        ],
    )
    (d,) = _decisions(client, tok, dep)
    assert d["status"] == "promoted", d["reason"]
    assert d["primary_metric"] == "Accuracy" and d["higher_is_better"] is True
    assert d["current_value"] == pytest.approx(0.80)
    assert d["candidate_value"] == pytest.approx(0.86)
    assert d["candidate_model_id"] == "rf"
    assert d["previous_pipeline"]["version"] == 1 and d["new_pipeline"]["version"] == 2
    assert "beats current" in d["reason"]

    s = _session()
    try:
        deployment = s.get(Deployment, dep)
        new_pipe = s.get(Pipeline, deployment.pipeline_id)
        old_pipe = s.get(Pipeline, ids["pipeline"])
        assert new_pipe.id != old_pipe.id and new_pipe.family_id == "fam-pipe"
        assert new_pipe.stored_path == "cand-0.pkl"
        # The previous artifact is untouched (immutable).
        assert old_pipe.stored_path == "prev.pkl" and old_pipe.version == 1
        assert deployment.trial_id == d["candidate_trial_id"]
    finally:
        s.close()
    assert [e for e, p in fired if e == "retrain.decision"] == ["retrain.decision"]

    # Next tick compares against the newly promoted model (0.86), which nobody beats.
    run_deployment_retrain(job_id=sched_id)
    latest = _decisions(client, tok, dep)[0]
    _finish_run(latest["run_id"], [{"model_id": "rf", "metrics": {"Accuracy": 0.87}}])
    latest = _decisions(client, tok, dep)[0]
    assert latest["status"] == "kept", latest["reason"]
    assert latest["current_value"] == pytest.approx(0.86)
    assert "does not reach the required margin" in latest["reason"]


def test_retrain_lower_is_better_metric_and_relative_margin(client, fake_dispatch):
    from pycaret_server.retraining import finalize_for_run
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws, current_metrics={"RMSE": 10.0, "R2": 0.5})
    dep = ids["deployment"]
    sched_id = _retrain_schedule(
        client, tok, dep, primary_metric="RMSE", margin=0.05, margin_type="relative"
    )

    # RMSE 9.8 is lower (better) but only 2% < 5% relative margin: kept.
    run_deployment_retrain(job_id=sched_id)
    run_id = _decisions(client, tok, dep)[0]["run_id"]
    _finish_run(run_id, [{"metrics": {"RMSE": 9.8, "R2": 0.9}}])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "kept" and d["higher_is_better"] is False
    assert d["candidate_value"] == pytest.approx(9.8)

    # RMSE 9.0 (10% better) clears it; the best candidate is the *lowest* RMSE.
    run_deployment_retrain(job_id=sched_id)
    run_id = _decisions(client, tok, dep)[0]["run_id"]
    _finish_run(
        run_id,
        [
            {"model_id": "a", "metrics": {"RMSE": 9.5}},
            {"model_id": "b", "metrics": {"RMSE": 9.0}},
        ],
    )
    s = _session()
    try:
        finalize_for_run(s, run_id)  # idempotent second call
    finally:
        s.close()
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "promoted", d["reason"]
    assert d["candidate_model_id"] == "b" and d["candidate_value"] == pytest.approx(9.0)
    assert len([x for x in _decisions(client, tok, dep) if x["status"] == "promoted"]) == 1


def test_retrain_absent_metric_failed_run_and_inflight_are_logged(client, fake_dispatch):
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep, primary_metric="AUC")

    # Configured metric absent on the current model -> kept with a reason.
    run_deployment_retrain(job_id=sched_id)
    first = _decisions(client, tok, dep)[0]

    # A tick while the run is still going logs a skip instead of dispatching twice.
    run_deployment_retrain(job_id=sched_id)
    assert len(fake_dispatch.calls) == 1
    skipped = _decisions(client, tok, dep)[0]
    assert skipped["status"] == "skipped" and "still running" in skipped["reason"]

    _finish_run(first["run_id"], [{"metrics": {"AUC": 0.9, "Accuracy": 0.95}}])
    first = next(x for x in _decisions(client, tok, dep) if x["id"] == first["id"])
    assert first["status"] == "kept"
    assert "AUC is not recorded for the current model" in first["reason"]
    assert first["new_pipeline"] is None

    # A failed run -> failed decision, deployment untouched.
    client.put(
        f"/api/v1/deployments/{dep}/retrain-settings",
        headers=_auth(tok),
        json={"interval_seconds": 3600},
    )
    run_deployment_retrain(job_id=sched_id)
    latest = _decisions(client, tok, dep)[0]
    _finish_run(latest["run_id"], [{"status": "failed"}], status="failed")
    latest = _decisions(client, tok, dep)[0]
    assert latest["status"] == "failed" and "failed" in latest["reason"]

    # Dispatch errors are logged as failed decisions too, and surface on the schedule.
    fake_dispatch.fail = "data source kind 's3' not yet supported for runs"
    run_deployment_retrain(job_id=sched_id)
    latest = _decisions(client, tok, dep)[0]
    assert latest["status"] == "failed" and "not yet supported" in latest["reason"]
    sched = client.get(f"/api/v1/schedules/{sched_id}", headers=_auth(tok)).json()
    assert sched["last_status"] == "error"

    s = _session()
    try:
        from pycaret_server.db import Deployment

        assert s.get(Deployment, dep).pipeline_id == ids["pipeline"]
    finally:
        s.close()


def test_retrain_never_picks_a_baseline_trial(client, fake_dispatch, monkeypatch):
    """A baseline trial (Task 20) can top the metric but must not be promoted."""
    from pycaret_server.db import Trial
    from pycaret_server.scheduler import run_deployment_retrain

    if not hasattr(Trial, "is_baseline"):
        # Before Task 20 merges, emulate the attribute on instances.
        monkeypatch.setattr(Trial, "is_baseline", False, raising=False)
    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep)
    run_deployment_retrain(job_id=sched_id)
    run_id = _decisions(client, tok, dep)[0]["run_id"]

    s = _session()
    try:
        from pycaret_server.db import Experiment, Project, Run

        run = s.get(Run, run_id)
        exp = s.get(Experiment, run.experiment_id)
        ws_id = s.get(Project, exp.project_id).workspace_id
        base = Trial(
            run_id=run_id,
            experiment_id=run.experiment_id,
            workspace_id=ws_id,
            model_id="dummy",
            status="succeeded",
            metrics={"Accuracy": 0.99},
            stored_path="base.pkl",
        )
        real = Trial(
            run_id=run_id,
            experiment_id=run.experiment_id,
            workspace_id=ws_id,
            model_id="rf",
            status="succeeded",
            metrics={"Accuracy": 0.85},
            stored_path="rf.pkl",
        )
        s.add_all([base, real])
        s.commit()
        base_id = base.id
    finally:
        s.close()

    import pycaret_server.retraining as rt

    real_decide = rt._decide

    def _decide_with_baseline(db, decision, run):
        for t in db.scalars(select(Trial).where(Trial.id == base_id)):
            t.is_baseline = True
        return real_decide(db, decision, run)

    monkeypatch.setattr(rt, "_decide", _decide_with_baseline)
    _finish_run(run_id, [])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "promoted", d["reason"]
    assert d["candidate_model_id"] == "rf" and d["candidate_value"] == pytest.approx(0.85)
