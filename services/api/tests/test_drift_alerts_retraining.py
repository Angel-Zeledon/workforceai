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


def _seed(
    ws: str,
    *,
    current_metrics: dict | None = None,
    task: str = "classification",
    training_rows: list[dict] | None = None,
) -> dict[str, str]:
    """Workspace graph: recipe v1/v2, dataset v1/v2, deployed pipeline v1.

    The deployment went live a day ago; ``training_rows`` attaches a training
    run (inline data) to it for the drift reference fallback.
    """
    from pycaret_server.db import (
        Dataset,
        DataSource,
        Deployment,
        Experiment,
        Pipeline,
        PipelineSpec,
        Project,
        Run,
        Trial,
    )

    s = _session()
    try:
        uid = _user_id(s)
        proj = Project(workspace_id=ws, name="p", created_by=uid)
        s.add(proj)
        s.flush()
        exp = Experiment(project_id=proj.id, name="e", task=task, target="y", created_by=uid)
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
        run_id = None
        if training_rows is not None:
            run = Run(
                experiment_id=exp.id,
                status="succeeded",
                created_by=uid,
                snapshot={"data_inline": training_rows, "target": "y"},
            )
            s.add(run)
            s.flush()
            run_id = run.id
        dep = Deployment(
            workspace_id=ws,
            pipeline_id=pipe.id,
            trial_id=cur.id,
            run_id=run_id,
            endpoint_slug="churn-prod",
            status="active",
            live_since=datetime.now(UTC) - timedelta(days=1),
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
    _log_rows(
        ws,
        dep_id,
        [
            {
                "x": (i % 10) / 10.0 + (5.0 if (drift and i >= n) else 0.0),
                "stable": float(i % 7),
                "color": ["a", "b"][i % 2],
            }
            for i in range(2 * n)
        ],
    )


_LOG_CLOCK = {"t": datetime.now(UTC) - timedelta(hours=12)}


def _log_rows(ws: str, dep_id: str, rows: list[dict]) -> None:
    """One prediction log per row, timestamps strictly increasing across calls."""
    from pycaret_server.db import PredictionLog

    s = _session()
    try:
        for i, row in enumerate(rows):
            _LOG_CLOCK["t"] += timedelta(seconds=1)
            s.add(
                PredictionLog(
                    deployment_id=dep_id,
                    workspace_id=ws,
                    request_id=f"r{i}",
                    n_rows=1,
                    status="ok",
                    request_sample=[row],
                    created_at=_LOG_CLOCK["t"],
                )
            )
        s.commit()
    finally:
        s.close()


def _settings(client, tok, dep, **body) -> dict:
    r = client.put(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok), json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _post_report(client, tok, dep, features: dict) -> None:
    now = datetime.now(UTC)
    r = client.post(
        f"/api/v1/deployments/{dep}/drift-reports",
        headers=_auth(tok),
        json={
            "window_start": (now - timedelta(days=1)).isoformat(),
            "window_end": now.isoformat(),
            "drift_score": 0.1,
            "feature_drift_json": features,
        },
    )
    assert r.status_code == 201, r.text


def _alerts(client, tok, dep) -> dict:
    r = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok))
    assert r.status_code == 200, r.text
    return r.json()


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
    sched_id = _settings(client, tok, dep, min_samples=50)["schedule_id"]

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
    payload = fired[0][1]
    assert payload["deployment_id"] == dep and payload["alert_id"] == a["id"]
    # Superset of the pre-threshold payload: legacy keys are still there.
    assert payload["event"] == "opened" and payload["workspace_id"] == ws
    assert payload["drift_status"] in {"none", "mild", "moderate", "severe"}
    assert payload["drift_score"] > 0 and payload["report_id"]
    assert payload["breached_features"][0]["feature"] == "x"
    assert [k for k, _ in emails] == ["drift_alert"]

    # The breach persists: same alert, bumped, nobody re-notified.
    run_drift_monitor(job_id=sched_id)
    alerts = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()
    assert alerts["total"] == 1 and alerts["items"][0]["occurrences"] == 2
    assert len(fired) == 1 and len(emails) == 1

    sched = client.get(f"/api/v1/schedules/{sched_id}", headers=_auth(tok)).json()
    assert sched["last_status"] == "ok"

    # Two consecutive clean reports (here: externally POSTed) resolve it.
    _post_report(client, tok, dep, {"x": {"score": 0.01, "kind": "psi"}})
    assert _alerts(client, tok, dep)["items"][0]["status"] == "open"
    _post_report(client, tok, dep, {"x": {"score": 0.01, "kind": "psi"}})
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
        json={"psi_threshold": 0.2, "feature_thresholds": {"x": 100.0}, "min_samples": 50},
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
        json={"psi_threshold": 0.2, "feature_thresholds": {"x": 0.5}, "min_samples": 50},
    )
    run_drift_monitor(job_id=sched_id)
    items = client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=_auth(tok)).json()[
        "items"
    ]
    assert len(items) == 1
    assert items[0]["breached_features"][0]["threshold"] == 0.5
    assert items[0]["notifications"]["email"] == "not_configured"


@pytest.mark.parametrize("opted_in", [True, False])
def test_drift_alert_emails_once_through_account_email_preferences(
    client, fired, monkeypatch, opted_in
):
    """Integration T24 x T25: the seam's email channel is account email.

    One alert -> exactly one email to the deployment creator when their
    ``drift_alert`` switch is on, none when it is off; a persisting breach
    (second check, same incident) never re-mails.
    """
    from email.message import EmailMessage

    from pycaret_server import mailer
    from pycaret_server.config import get_settings
    from pycaret_server.notifications import set_prefs
    from pycaret_server.scheduler import run_drift_monitor

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", "https://studio.example.com")
    get_settings.cache_clear()
    outbox: list[EmailMessage] = []
    monkeypatch.setattr(mailer, "deliver", outbox.append)
    monkeypatch.setattr(mailer, "send_async", mailer.send_email)

    tok, ws = _bootstrap(client)
    s = _session()
    try:
        set_prefs(
            s,
            _user_id(s),
            {"run_finished": False, "run_failed": True, "drift_alert": opted_in},
        )
    finally:
        s.close()
    dep = _seed(ws)["deployment"]
    _log_predictions(ws, dep, drift=True)
    sched_id = _settings(client, tok, dep, min_samples=50)["schedule_id"]

    run_drift_monitor(job_id=sched_id)
    run_drift_monitor(job_id=sched_id)  # breach persists: same incident

    alerts = _alerts(client, tok, dep)
    assert alerts["total"] == 1
    alert = alerts["items"][0]
    assert alert["occurrences"] == 2
    assert [e for e, _ in fired] == ["drift.alert"]
    if opted_in:
        assert alert["notifications"]["email"] == "sent"
        assert len(outbox) == 1
        msg = outbox[0]
        assert msg["To"] == "admin@example.com"
        assert msg["Subject"] == "Drift alert: churn-prod"
        text = msg.get_body(("plain",)).get_content()
        assert "x: PSI" in text
        assert f"https://studio.example.com/deployments/{dep}" in text
    else:
        assert alert["notifications"]["email"] == "skipped"
        assert outbox == []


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
    _settings(client, tok, dep, min_samples=50)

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


def test_binary_feature_shift_alerts(client, fired):
    """A 0/1 flag moving from 10% to 90% ones must alert (single-bucket PSI bug)."""
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=50)
    ref = [{"flag": 1 if i % 10 == 0 else 0} for i in range(100)]
    cur = [{"flag": 0 if i % 10 == 0 else 1} for i in range(100)]
    _log_rows(ws, dep, ref + cur)

    r = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok))
    assert r.status_code == 200, r.text
    entry = r.json()["report"]["feature_drift_json"]["flag"]
    assert entry["kind"] == "psi" and entry["psi"] > 1.0
    assert r.json()["alert"]["breached_features"][0]["feature"] == "flag"


def test_features_below_min_samples_are_not_scored(client, fired):
    """A check that scores no feature stores nothing instead of a 0.0 "none" report."""
    from pycaret_server.db import DriftReport
    from pycaret_server.scheduler import run_drift_monitor

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _log_predictions(ws, dep, drift=True)  # 60 values per side < default 500

    r = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["report"] is None and body["alert"] is None and fired == []
    assert "No feature has 500 values" in body["message"]
    assert "Nothing was recorded" in body["message"]
    assert body["message_code"] == "drift_too_few_values"
    assert body["message_params"]["min_samples"] == 500

    sched_id = _settings(client, tok, dep)["schedule_id"]
    run_drift_monitor(job_id=sched_id)
    sched = client.get(f"/api/v1/schedules/{sched_id}", headers=_auth(tok)).json()
    assert sched["last_status"] == "skipped" and "No feature has" in sched["last_error"]

    s = _session()
    try:
        assert s.scalars(select(DriftReport)).all() == []
    finally:
        s.close()
    settings = client.get(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok)).json()
    assert settings["min_samples"] == 500 and settings["window_rows"] == 500
    assert settings["min_rows"] == 1000 and settings["logs_since_live"] == 120


def test_partially_scored_report_keeps_under_sampled_features_unscored(client, fired):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=50, reference_rows=60, window_rows=60)
    # "rare" only appears in every tenth log: below the minimum on both sides.
    rows = []
    for i in range(120):
        row = {"x": (i % 20) / 20.0}
        if i % 10 == 0:
            row["rare"] = 1.0
        rows.append(row)
    _log_rows(ws, dep, rows)
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    report = body["report"]
    assert report["feature_drift_json"]["x"]["psi"] is not None
    rare = report["feature_drift_json"]["rare"]
    assert rare["kind"] == "insufficient_data" and rare["psi"] is None
    # The mean only covers the scored feature.
    assert report["drift_score"] == report["feature_drift_json"]["x"]["score"]


def test_windows_follow_the_settings_and_min_samples_must_fit(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=50, reference_rows=60, window_rows=80)
    _log_rows(ws, dep, [{"x": (i % 20) / 20.0} for i in range(200)])
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    entry = body["report"]["feature_drift_json"]["x"]
    assert entry["n_reference"] == 60 and entry["n_current"] == 80

    for bad in (
        {"min_samples": 600},  # > default reference_rows / window_rows (500)
        {"min_samples": 300, "reference_rows": 1000, "window_rows": 200},
        {"min_samples": 300, "reference_rows": 200, "window_rows": 1000},
    ):
        r = client.put(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok), json=bad)
        assert r.status_code == 422, r.text
        assert "cannot exceed" in r.json()["detail"]
    sched_id = _settings(client, tok, dep)["schedule_id"]
    r = client.patch(
        f"/api/v1/schedules/{sched_id}",
        headers=_auth(tok),
        json={"spec": {"min_samples": 800, "reference_rows": 1000}},  # window stays 500
    )
    assert r.status_code == 422 and "window_rows" in r.json()["detail"]
    ok = _settings(client, tok, dep, min_samples=800, reference_rows=1000, window_rows=1000)
    assert ok["min_rows"] == 1600


def test_wide_model_without_drift_raises_no_alert_at_defaults(client, fired):
    """24 unchanged features (numeric and long-tail categorical) stay quiet.

    At the old 200-per-side defaults about half of all checks on a model this
    wide breached somewhere; at 500 per side a null breach is ~1e-7 per feature.
    """
    import random

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep)  # defaults: 500 / 500 / 500
    rng = random.Random(2024)
    levels = [f"L{i}" for i in range(30)]
    weights = [1.0 / (i + 1) for i in range(30)]  # Zipf-like long tail

    def batch() -> list[dict]:
        out = []
        for _ in range(500):
            row: dict[str, Any] = {f"g{j}": rng.gauss(0, 1) for j in range(12)}
            row.update({f"u{j}": rng.random() for j in range(8)})
            row.update({f"c{j}": rng.choices(levels, weights)[0] for j in range(4)})
            out.append(row)
        return out

    _log_rows(ws, dep, batch())  # the pinned reference
    for _ in range(4):
        _log_rows(ws, dep, batch())
        body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
        fd = body["report"]["feature_drift_json"]
        assert len(fd) == 24 and all(e["psi"] is not None for e in fd.values())
        assert all(e["n_reference"] == 500 and e["n_current"] == 500 for e in fd.values())
        assert max(e["psi"] for e in fd.values()) < 0.16  # every check is clean
        assert body["alert"] is None
    assert fired == [] and _alerts(client, tok, dep)["total"] == 0


def test_flat_high_cardinality_categoricals_stay_quiet_but_a_real_shift_alerts(client, fired):
    """Zip/SKU-like columns (100 and 1000 equally likely levels) at the defaults.

    Picking "top" levels from the reference used to select noise winners that
    were often absent next window (1000 levels: ~96% of no-drift checks
    breached). A skewed column whose mix really changes must still alert.
    """
    import random

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep)  # defaults: 500 / 500 / 500
    rng = random.Random(31)
    zips = [f"Z{i:03d}" for i in range(100)]
    skus = [f"S{i:04d}" for i in range(1000)]
    channels = [f"C{i}" for i in range(30)]
    zipf = [1.0 / (i + 1) for i in range(30)]

    def batch(channel_weights: list[float]) -> list[dict]:
        return [
            {
                "zip": rng.choice(zips),
                "sku": rng.choice(skus),
                "channel": rng.choices(channels, channel_weights)[0],
            }
            for _ in range(500)
        ]

    _log_rows(ws, dep, batch(zipf))  # the pinned reference
    for _ in range(4):
        _log_rows(ws, dep, batch(zipf))
        body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
        fd = body["report"]["feature_drift_json"]
        assert fd["channel"]["psi"] < 0.16, fd
        # No zip/sku level holds 5% of the reference: not monitored, not "0.000".
        for f in ("zip", "sku"):
            assert fd[f]["kind"] == "not_monitored" and fd[f]["psi"] is None, fd
        assert body["alert"] is None
    assert fired == []
    settings = client.get(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok)).json()
    features = {f["name"]: f for f in settings["features"]}
    assert features["zip"]["not_monitored"] and features["zip"]["psi"] is None
    assert not features["channel"]["not_monitored"]

    _log_rows(ws, dep, batch(list(reversed(zipf))))  # the channel mix really shifts
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    assert [b["feature"] for b in body["alert"]["breached_features"]] == ["channel"]
    assert [e for e, _ in fired] == ["drift.alert"]


def test_column_without_a_common_level_is_not_monitored_even_when_it_collapses(client, fired):
    """N3-3: a flat ID-like column would score PSI 0.000 ("stable") by construction."""
    import random

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=200, reference_rows=200, window_rows=200)
    rng = random.Random(11)
    ids = [f"U{i:04d}" for i in range(1000)]
    _log_rows(ws, dep, [{"user": rng.choice(ids), "x": rng.random()} for _ in range(200)])
    # All traffic collapses onto one id: invisible to a pooled frequency PSI.
    _log_rows(ws, dep, [{"user": "U0001", "x": rng.random()} for _ in range(200)])
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    fd = body["report"]["feature_drift_json"]
    assert fd["user"] == {
        "score": 0.0,
        "kind": "not_monitored",
        "psi": None,
        "reason": "no_common_level",
        "n_reference": 200,
        "n_current": 200,
    }
    # Only the scored feature counts towards the report score.
    assert body["report"]["drift_score"] == fd["x"]["score"]
    assert body["alert"] is None and fired == []


def test_check_with_only_unmonitorable_features_is_not_stored(client, fired):
    import random

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=200, reference_rows=200, window_rows=200)
    rng = random.Random(12)
    ids = [f"U{i:04d}" for i in range(1000)]
    _log_rows(ws, dep, [{"user": rng.choice(ids)} for _ in range(400)])
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    assert body["report"] is None
    assert "1 feature(s) have no level with 5% of the reference" in body["message"]
    assert body["message_code"] == "drift_no_monitorable_feature"
    assert body["message_params"] == {"unmonitored": 1, "min_share": 5}


def test_drift_check_route_runs_off_the_event_loop():
    """The training fallback reads a CSV synchronously; callers must stay threaded."""
    import inspect

    from pycaret_server.api.drift_alerts import check_drift_now
    from pycaret_server.drift_monitor import check_drift

    assert not inspect.iscoroutinefunction(check_drift_now)
    assert not inspect.iscoroutinefunction(check_drift)


def test_categorical_psi_pools_rare_levels_and_keeps_two_level_behaviour():
    import random

    from pycaret_server.drift_monitor import _psi_categorical

    rng = random.Random(5)
    # Two levels: a 10% -> 90% flip is a huge shift; the same mix is ~0.
    assert _psi_categorical([1] * 50 + [0] * 450, [1] * 450 + [0] * 50) > 1.0
    assert _psi_categorical(["a", "b"] * 250, ["a", "b"] * 250) == pytest.approx(0.0)
    # A common level that loses its share breaches even among 1000 rare levels.
    rare = [f"S{i}" for i in range(1000)]
    ref = ["top"] * 200 + rng.choices(rare, k=300)
    cur = ["top"] * 50 + rng.choices(rare, k=450)
    assert _psi_categorical(ref, cur) > 0.2
    # Flat 1000 levels, no drift: every level is under 5%, one pooled bucket.
    assert _psi_categorical(rng.choices(rare, k=500), rng.choices(rare, k=500)) == 0.0


def test_null_false_breach_rate_is_low_at_default_sample_size():
    """Seeded simulation: checks of 20 unchanged features each."""
    import random

    from pycaret_server.drift_monitor import DEFAULT_MIN_SAMPLES, _psi, _psi_categorical

    rng = random.Random(7)
    levels = [f"L{i}" for i in range(40)]
    weights = [1.0 / (i + 1) for i in range(40)]

    def breaching_checks(n: int, trials: int = 25) -> int:
        hits = 0
        for _ in range(trials):
            psis = [
                _psi([rng.gauss(0, 1) for _ in range(n)], [rng.gauss(0, 1) for _ in range(n)])
                for _ in range(16)
            ]
            psis += [
                _psi_categorical(
                    rng.choices(levels, weights, k=n), rng.choices(levels, weights, k=n)
                )
                for _ in range(4)
            ]
            hits += max(psis) > 0.2
        return hits

    assert breaching_checks(DEFAULT_MIN_SAMPLES) == 0
    # The test discriminates: the old 200-per-side default breaches often.
    assert breaching_checks(200) >= 3


def test_training_reference_is_not_loaded_when_the_current_side_is_too_small(
    client, fired, monkeypatch
):
    import pycaret_server.drift_monitor as dm

    calls: list[str] = []
    monkeypatch.setattr(dm, "_training_reference", lambda db, dep: calls.append(dep.id))
    tok, ws = _bootstrap(client)
    dep = _seed(ws, training_rows=[{"x": 0.1, "y": 0}] * 50)["deployment"]
    _log_rows(ws, dep, [{"x": 0.5} for _ in range(70)])  # 70 values < default 500
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    assert body["report"] is None and "70 of 1000" in body["message"]
    assert calls == []


def test_hysteresis_keeps_alert_open_inside_the_band(client, fired):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, resolve_ratio=0.8, resolve_after=2)

    def psi(v: float) -> dict:
        return {"x": {"psi": v, "score": min(v, 1.0), "kind": "psi"}}

    _post_report(client, tok, dep, psi(0.30))  # opens
    _post_report(client, tok, dep, psi(0.18))  # below 0.2 but above 0.16: not clean
    _post_report(client, tok, dep, psi(0.10))  # clean streak 1
    assert _alerts(client, tok, dep)["items"][0]["status"] == "open"
    _post_report(client, tok, dep, psi(0.25))  # breach again: same incident, streak reset
    _post_report(client, tok, dep, psi(0.10))
    items = _alerts(client, tok, dep)["items"]
    assert len(items) == 1 and items[0]["status"] == "open" and items[0]["occurrences"] == 2
    _post_report(client, tok, dep, psi(0.10))  # second consecutive clean check
    assert _alerts(client, tok, dep)["items"][0]["status"] == "resolved"
    assert [e for e, _ in fired] == ["drift.alert"]


def test_psi_equal_to_threshold_is_a_breach(client, fired):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, psi_threshold=0.25)
    _post_report(client, tok, dep, {"x": {"psi": 0.25, "score": 0.25, "kind": "psi"}})
    items = _alerts(client, tok, dep)["items"]
    assert len(items) == 1 and items[0]["status"] == "open"
    assert items[0]["breached_features"][0]["psi"] == 0.25


def test_drift_settings_expose_resolve_ratio(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    r = client.get(f"/api/v1/deployments/{dep}/drift-settings", headers=_auth(tok))
    assert r.json()["resolve_ratio"] == 0.8


def test_report_without_psi_values_is_a_no_op(client, fired):
    from pycaret_server.db import DriftAlert

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _post_report(client, tok, dep, {"x": {"psi": 0.5, "score": 0.5, "kind": "psi"}})
    for _ in range(3):  # chi2-only / insufficient-data reports carry no PSI
        _post_report(
            client,
            tok,
            dep,
            {
                "c": {"score": 0.01, "kind": "chi2"},
                "x": {"score": 0.0, "kind": "insufficient_data", "psi": None},
            },
        )
    s = _session()
    try:
        row = s.scalars(select(DriftAlert)).one()
        assert row.status == "open" and row.clean_streak == 0 and row.occurrences == 1
    finally:
        s.close()


def test_sustained_drift_keeps_alert_open_with_pinned_reference(client, fired):
    """Once drifted traffic fills a sliding window the old check self-resolved."""
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=50, reference_rows=60)
    normal = [{"x": (i % 20) / 20.0} for i in range(60)]
    shifted = [{"x": 5.0 + (i % 20) / 20.0} for i in range(60)]
    _log_rows(ws, dep, normal + shifted)
    assert client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()["alert"]
    for _ in range(3):  # 180 more drifted logs: only drifted data in any recent window
        _log_rows(ws, dep, shifted)
        body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
        assert body["alert"]["status"] == "open"
    assert _alerts(client, tok, dep)["items"][0]["occurrences"] == 4
    assert len(fired) == 1


def test_reference_restarts_when_a_new_model_goes_live(client, fired):
    """Logs from before ``live_since`` are not part of the reference."""
    from pycaret_server.db import Deployment

    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep, min_samples=50, reference_rows=60)
    _log_rows(ws, dep, [{"x": (i % 20) / 20.0} for i in range(120)])
    s = _session()
    try:
        s.get(Deployment, dep).live_since = _LOG_CLOCK["t"] + timedelta(seconds=1)
        s.commit()
    finally:
        s.close()
    shifted = [{"x": 5.0 + (i % 20) / 20.0} for i in range(120)]
    _log_rows(ws, dep, shifted)
    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    # The new model's own traffic is the reference: no drift.
    assert body["alert"] is None and body["report"]["feature_drift_json"]["x"]["psi"] < 0.2


def test_training_sample_reference_when_few_logs(client, fired):
    tok, ws = _bootstrap(client)
    rows = [{"x": (i % 20) / 20.0, "y": i % 2} for i in range(300)]
    dep = _seed(ws, training_rows=rows)["deployment"]
    _settings(client, tok, dep, min_samples=50)
    _log_rows(ws, dep, [{"x": 5.0 + (i % 20) / 20.0} for i in range(70)])  # < 100 logs

    body = client.post(f"/api/v1/deployments/{dep}/drift-check", headers=_auth(tok)).json()
    report = body["report"]
    assert report is not None and "y" not in report["feature_drift_json"]
    assert report["feature_drift_json"]["x"]["n_reference"] == 300
    assert body["alert"]["breached_features"][0]["feature"] == "x"


def test_second_drift_monitor_schedule_is_rejected(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _settings(client, tok, dep)
    r = client.post(
        f"/api/v1/workspaces/{ws}/schedules",
        headers=_auth(tok),
        json={"kind": "drift_monitor", "target_id": dep, "schedule": {"interval_seconds": 60}},
    )
    assert r.status_code == 409, r.text


def _member_headers(ws: str, email: str, role: str) -> dict:
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User, WorkspaceMember

    s = _session()
    try:
        u = User(
            email=email,
            display_name=email.split("@")[0],
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        s.add(u)
        s.flush()
        s.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role=role))
        s.commit()
        token = create_access_token(user_id=u.id, email=u.email, is_superuser=False)
    finally:
        s.close()
    return {"Authorization": f"Bearer {token}"}


def test_read_only_roles_cannot_acknowledge_but_members_can(client, fired):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _post_report(client, tok, dep, {"x": {"psi": 0.5, "score": 0.5, "kind": "psi"}})
    alert_id = _alerts(client, tok, dep)["items"][0]["id"]
    for role in ("viewer", "service_account"):
        h = _member_headers(ws, f"{role}@example.com", role)
        r = client.post(f"/api/v1/drift-alerts/{alert_id}/acknowledge", headers=h)
        assert r.status_code == 403, (role, r.text)
        assert client.get(f"/api/v1/deployments/{dep}/drift-alerts", headers=h).status_code == 200
    assert _alerts(client, tok, dep)["items"][0]["status"] == "open"
    h = _member_headers(ws, "member@example.com", "member")
    r = client.post(f"/api/v1/drift-alerts/{alert_id}/acknowledge", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"


def test_second_deployment_retrain_schedule_is_rejected(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    _retrain_schedule(client, tok, dep)
    r = client.post(
        f"/api/v1/workspaces/{ws}/schedules",
        headers=_auth(tok),
        json={
            "kind": "deployment_retrain",
            "target_id": dep,
            "schedule": {"interval_seconds": 3600},
        },
    )
    assert r.status_code == 409, r.text
    assert "deployment_retrain" in r.json()["detail"]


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


def _stored_scores(db, run, dep, winner, metric, task):
    """Stands in for scoring both model files on the run's holdout (no files here):
    the current model's recorded value and the candidate's, as if measured on 50 rows.
    The real scoring is covered in ``test_retrain_same_holdout.py``."""
    from pycaret_server.retraining import _numeric, current_model_metrics
    from pycaret_server.runs.same_holdout import NotComparable, SameHoldout

    cur = _numeric((current_model_metrics(db, dep) or {}).get(metric))
    cand = _numeric((winner.metrics or {}).get(metric))
    if cur is None or cand is None:
        raise NotComparable(f"{metric} is not recorded for the current model")
    return SameHoldout(metric=metric, current=cur, candidate=cand, rows=50)


@pytest.fixture
def fake_dispatch(monkeypatch) -> _FakeDispatch:
    import pycaret_server.retraining as retraining_mod
    import pycaret_server.runs.dispatch as dispatch_mod

    fake = _FakeDispatch()
    monkeypatch.setattr(dispatch_mod, "dispatch_run", fake)
    monkeypatch.setattr(retraining_mod, "score_same_holdout", _stored_scores)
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
    sched_id = _retrain_schedule(client, tok, dep)
    # The settings route rejects a metric the model does not report; a policy
    # can still go stale (rollback to a model without it), simulated here by
    # writing the schedule spec directly.
    r = client.patch(
        f"/api/v1/schedules/{sched_id}",
        headers=_auth(tok),
        json={"spec": {"primary_metric": "AUC", "margin": 0.0, "margin_type": "absolute"}},
    )
    assert r.status_code == 200, r.text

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


def _same_rows(monkeypatch, current: float | None, candidate: float, rows: int = 80) -> list:
    """Score both models on "the same rows" with fixed values; records each call."""
    import pycaret_server.retraining as rt
    from pycaret_server.runs.same_holdout import NotComparable, SameHoldout

    calls: list = []

    def fake(db, run, dep, winner, metric, task):
        calls.append((run.id, winner.model_id, metric))
        if current is None:
            raise NotComparable("could not load the holdout dataset")
        return SameHoldout(metric=metric, current=current, candidate=candidate, rows=rows)

    monkeypatch.setattr(rt, "score_same_holdout", fake)
    return calls


def test_retrain_never_promotes_on_a_stale_stored_score(client, fake_dispatch, monkeypatch):
    """Audit H5: the deployed model's stored 0.60 was measured on old data. On the
    retrain run's rows it scores 0.80 and the candidate 0.79, so it is kept."""
    from pycaret_server.db import Deployment
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws, current_metrics={"Accuracy": 0.60})
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep)
    calls = _same_rows(monkeypatch, current=0.80, candidate=0.79, rows=120)
    run_deployment_retrain(job_id=sched_id)
    run_id = _decisions(client, tok, dep)[0]["run_id"]
    _finish_run(run_id, [{"model_id": "rf", "metrics": {"Accuracy": 0.95}}])
    d = _decisions(client, tok, dep)[0]
    assert calls == [(run_id, "rf", "Accuracy")]
    assert d["status"] == "kept", d["reason"]
    assert d["current_value"] == pytest.approx(0.80) and d["candidate_value"] == pytest.approx(0.79)
    assert "on the same 120 held-out rows" in d["reason"]
    assert d["reason_code"] == "retrain_kept_same_rows"
    s = _session()
    try:
        assert s.get(Deployment, dep).pipeline_id == ids["pipeline"]
    finally:
        s.close()


def test_retrain_default_margin_is_one_percent_of_the_current_value(
    client, fake_dispatch, monkeypatch
):
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws)
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep)
    settings = client.get(f"/api/v1/deployments/{dep}/retrain-settings", headers=_auth(tok))
    assert settings.json()["margin"] == pytest.approx(0.01)
    assert settings.json()["margin_type"] == "relative"

    # 0.805 vs 0.800 is +0.005, under 1 % of 0.80 (0.008): noise, kept.
    _same_rows(monkeypatch, current=0.80, candidate=0.805)
    run_deployment_retrain(job_id=sched_id)
    _finish_run(_decisions(client, tok, dep)[0]["run_id"], [{"metrics": {"Accuracy": 0.9}}])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "kept" and d["margin"] == pytest.approx(0.01), d["reason"]
    assert "required margin 0.0080" in d["reason"]

    # 0.82 clears it.
    _same_rows(monkeypatch, current=0.80, candidate=0.82)
    run_deployment_retrain(job_id=sched_id)
    _finish_run(_decisions(client, tok, dep)[0]["run_id"], [{"metrics": {"Accuracy": 0.9}}])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "promoted", d["reason"]
    assert d["reason_code"] == "retrain_promoted_same_rows"


def test_no_margin_reads_as_the_default_and_an_explicit_zero_is_kept():
    from pycaret_server.retraining import retrain_config

    assert retrain_config({})["margin"] == 0.01
    assert retrain_config({})["margin_type"] == "relative"
    assert retrain_config({"margin": None, "margin_type": "absolute"})["margin_type"] == "relative"
    # A 0 saved on purpose keeps meaning "any improvement".
    assert retrain_config({"margin": 0.0, "margin_type": "absolute"})["margin"] == 0.0
    assert retrain_config({"margin": 0})["margin_type"] == "absolute"
    assert retrain_config({"margin": 0.03, "margin_type": "absolute"}) == {
        "pipeline_spec_id": None,
        "primary_metric": None,
        "margin": 0.03,
        "margin_type": "absolute",
        "timeout_hours": 6.0,
        "exclude_acted": True,
    }


def test_retrain_keeps_the_model_when_the_same_rows_cannot_be_scored(
    client, fake_dispatch, monkeypatch
):
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws, current_metrics={"Accuracy": 0.50})
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep)
    _same_rows(monkeypatch, current=None, candidate=0.99)
    run_deployment_retrain(job_id=sched_id)
    _finish_run(_decisions(client, tok, dep)[0]["run_id"], [{"metrics": {"Accuracy": 0.99}}])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "kept" and d["new_pipeline"] is None, d["reason"]
    assert d["reason_code"] == "retrain_not_comparable"
    assert d["reason_params"]["detail"] == "could not load the holdout dataset"


def test_metric_direction_comes_from_the_engine_with_fallback():
    from pycaret_server.retraining import higher_is_better

    assert higher_is_better("R2", "regression") is True
    assert higher_is_better("MAE", "regression") is False  # engine container
    assert higher_is_better("Accuracy", "classification") is True
    assert higher_is_better("MedAE", "regression") is False
    assert higher_is_better("SMAPE", "time_series") is False
    assert higher_is_better("MASE", None) is False
    # Lower is better, in the engine container and in the server fallback.
    assert higher_is_better("Davies-Bouldin", "clustering") is False
    assert higher_is_better("Davies-Bouldin", None) is False
    assert higher_is_better("Silhouette", "clustering") is True


def test_known_lower_is_better_fallback_agrees_with_the_engine():
    """The server fallback may only fill gaps, never contradict the engine."""
    from pycaret_server.retraining import KNOWN_LOWER_IS_BETTER, engine_metric_directions

    for task in ("classification", "regression", "clustering", "anomaly", "time_series"):
        for name, greater in engine_metric_directions(task).items():
            if name.lower() in KNOWN_LOWER_IS_BETTER:
                assert greater is False, (task, name)
    assert engine_metric_directions("clustering")["Davies-Bouldin"] is False


def test_retrain_medae_worse_candidate_is_kept(client, fake_dispatch):
    from pycaret_server.scheduler import run_deployment_retrain

    tok, ws = _bootstrap(client)
    ids = _seed(ws, current_metrics={"MedAE": 5.0, "R2": 0.5}, task="regression")
    dep = ids["deployment"]
    sched_id = _retrain_schedule(client, tok, dep, primary_metric="MedAE")
    run_deployment_retrain(job_id=sched_id)
    run_id = _decisions(client, tok, dep)[0]["run_id"]
    _finish_run(run_id, [{"metrics": {"MedAE": 6.0, "R2": 0.9}}])
    d = _decisions(client, tok, dep)[0]
    assert d["status"] == "kept" and d["higher_is_better"] is False, d["reason"]


def test_retrain_settings_reject_unknown_metric_and_large_relative_margin(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    r = client.put(
        f"/api/v1/deployments/{dep}/retrain-settings",
        headers=_auth(tok),
        json={"primary_metric": "Acuracy"},
    )
    assert r.status_code == 422 and "Accuracy" in r.text
    r = client.put(
        f"/api/v1/deployments/{dep}/retrain-settings",
        headers=_auth(tok),
        json={"margin": 5, "margin_type": "relative"},
    )
    assert r.status_code == 400 and "fraction" in r.text
    ok = client.put(
        f"/api/v1/deployments/{dep}/retrain-settings",
        headers=_auth(tok),
        json={"primary_metric": "Accuracy", "timeout_hours": 2},
    )
    assert ok.status_code == 200 and ok.json()["timeout_hours"] == 2


def _set_run_status(run_id: str, status: str) -> None:
    from pycaret_server.db import Run

    s = _session()
    try:
        s.get(Run, run_id).status = status
        s.commit()
    finally:
        s.close()


def _age_decision(decision_id: str, hours: float) -> None:
    from pycaret_server.db import RetrainDecision

    s = _session()
    try:
        s.get(RetrainDecision, decision_id).created_at = datetime.now(UTC) - timedelta(hours=hours)
        s.commit()
    finally:
        s.close()


def _pending(client, tok, dep) -> dict:
    return next(d for d in _decisions(client, tok, dep) if d["status"] == "pending")


def test_stale_retrain_times_out_and_unblocks_the_schedule(client, fake_dispatch, monkeypatch):
    from pycaret_server.db import RetrainDecision
    from pycaret_server.runs.orchestrator import get_orchestrator
    from pycaret_server.scheduler import run_deployment_retrain

    cancelled: list[str] = []
    monkeypatch.setattr(get_orchestrator(), "cancel", lambda rid: cancelled.append(rid) or True)
    tok, ws = _bootstrap(client)
    dep = _seed(ws)["deployment"]
    sched_id = _retrain_schedule(client, tok, dep, timeout_hours=6)
    run_deployment_retrain(job_id=sched_id)
    stuck = _pending(client, tok, dep)

    _age_decision(stuck["id"], 7)
    run_deployment_retrain(job_id=sched_id)
    by_id = {d["id"]: d for d in _decisions(client, tok, dep)}
    assert by_id[stuck["id"]]["status"] == "failed"
    assert "Timed out" in by_id[stuck["id"]]["reason"]
    assert cancelled == [stuck["run_id"]]
    # The timed-out run is still queued: no second, concurrent retrain.
    assert len(fake_dispatch.calls) == 1
    newest = _decisions(client, tok, dep)[0]
    assert newest["status"] == "skipped" and "has not stopped yet" in newest["reason"]
    run_deployment_retrain(job_id=sched_id)
    run_deployment_retrain(job_id=sched_id)
    assert len(fake_dispatch.calls) == 1
    # The wait is logged once, not on every tick.
    waits = [
        d for d in _decisions(client, tok, dep) if "has not stopped yet" in (d["reason"] or "")
    ]
    assert len(waits) == 1

    # Once the cancelled run has stopped, the next tick retrains.
    _set_run_status(stuck["run_id"], "cancelled")
    run_deployment_retrain(job_id=sched_id)
    assert len(fake_dispatch.calls) == 2

    # A decision stuck in "deciding" (crash mid-decision, its run finished) is settled too.
    latest = _pending(client, tok, dep)
    _set_run_status(latest["run_id"], "succeeded")
    s = _session()
    try:
        row = s.get(RetrainDecision, latest["id"])
        row.status = "deciding"
        s.commit()
        s.execute(
            RetrainDecision.__table__.update()
            .where(RetrainDecision.id == latest["id"])
            .values(updated_at=datetime.now(UTC) - timedelta(hours=2))
        )
        s.commit()
    finally:
        s.close()
    run_deployment_retrain(job_id=sched_id)
    by_id = {d["id"]: d for d in _decisions(client, tok, dep)}
    assert by_id[latest["id"]]["status"] == "failed"
    assert len(fake_dispatch.calls) == 3

    # A run orphaned by a restart never stops; after 2 x timeout it stops blocking.
    orphan = _pending(client, tok, dep)
    _age_decision(orphan["id"], 13)
    run_deployment_retrain(job_id=sched_id)
    assert {d["id"]: d for d in _decisions(client, tok, dep)}[orphan["id"]]["status"] == "failed"
    assert len(fake_dispatch.calls) == 4


def test_unknown_metric_message_names_the_engine_catalogue_fallback(client):
    tok, ws = _bootstrap(client)
    dep = _seed(ws, current_metrics={})["deployment"]  # the model reports no metrics
    r = client.put(
        f"/api/v1/deployments/{dep}/retrain-settings",
        headers=_auth(tok),
        json={"primary_metric": "Acuracy"},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "reports no metrics" in detail and "classification" in detail
    assert "Accuracy" in detail


def test_retrain_decision_reasons_carry_stable_codes():
    from pycaret_server.retraining import classify_decision_reason as c

    assert c("A previous retrain (run r1) is still running.") == (
        "retrain_in_flight",
        {"run_id": "r1"},
    )
    assert c("External deployments are served outside Studio, so x")[0] == "retrain_external"
    assert c("Pipeline 'iris' has no dataset to train on.") == (
        "retrain_no_dataset",
        {"name": "iris"},
    )
    assert c("The retrain run failed: boom.") == (
        "retrain_run_ended",
        {"run_status": "failed", "detail": "boom"},
    )
    assert c("The retrain run cancelled.") == ("retrain_run_ended", {"run_status": "cancelled"})
    code, params = c(
        "Candidate accuracy 0.9500 beats current 0.9000 by 0.0500 "
        "(higher is better; required margin 0.0100). Deployment now serves iris v3."
    )
    assert code == "retrain_promoted"
    assert params == {
        "metric": "accuracy",
        "candidate": "0.9500",
        "current": "0.9000",
        "improvement": "0.0500",
        "direction": "higher",
        "margin": "0.0100",
        "name": "iris",
        "version": "3",
    }
    code, params = c(
        "Candidate rmse 1.2000 vs current 1.1000: improvement -0.1000 does not reach the "
        "required margin 0.0500 (lower is better); kept the current model."
    )
    assert code == "retrain_kept" and params["improvement"] == "-0.1000"
    assert c("Timed out: the retrain run did not finish within 6 h; kept the current model.") == (
        "retrain_timed_out",
        {"hours": "6"},
    )
    code, params = c(
        "Candidate AUC 0.8600 beats current 0.8000 by 0.0600 on the same 120 held-out rows "
        "(higher is better; required margin 0.0080). Deployment now serves iris v3."
    )
    assert code == "retrain_promoted_same_rows" and params["rows"] == "120"
    code, params = c(
        "Candidate AUC 0.8050 vs current 0.8000 on the same 50 held-out rows: improvement "
        "0.0050 does not reach the required margin 0.0080 (higher is better); kept the "
        "current model."
    )
    assert code == "retrain_kept_same_rows" and params["margin"] == "0.0080"
    assert c(
        "The current model and the candidate could not be scored on the same rows "
        "(a model file is missing); kept the current model."
    ) == ("retrain_not_comparable", {"detail": "a model file is missing"})
    assert c("something new") == (None, {})
    assert c(None) == (None, {})
