"""Pipeline Studio for time-series forecasting and anomaly detection (Task 29)."""

from __future__ import annotations

from io import BytesIO

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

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
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_orchestrator()


def _bootstrap(client: TestClient) -> tuple[dict, str, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers)
    return headers, ws_id, r.json()["id"]


def _upload(client: TestClient, headers: dict, ws_id: str, df: pd.DataFrame) -> tuple[str, str]:
    """Upload ``df`` as a CSV; return ``(data_source_id, dataset_id)``."""
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": ("data.csv", BytesIO(df.to_csv(index=False).encode()), "text/csv")},
        data={"name": "data.csv"},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    ds_id = r.json()["id"]
    r = client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    return ds_id, r.json()["id"]


def _series(n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    t = np.arange(n, dtype=float)
    return pd.DataFrame(
        {
            "month": pd.date_range("2018-01-01", periods=n, freq="MS").strftime("%Y-%m-%d"),
            "sales": 100 + 2 * t + 10 * np.sin(t / 2) + rng.normal(0, 1, n),
            "promo": rng.integers(0, 2, n).astype(float),
        }
    )


def _step(step_id: str, step_type: str, columns: list[str]) -> dict:
    return {"id": step_id, "type": step_type, "columns": columns, "params": {}, "enabled": True}


def _create(client, headers, pid, *, task, target, steps=(), selection=None, dataset_id=None):
    return client.post(
        f"/api/v1/projects/{pid}/pipeline-specs",
        json={
            "name": f"{task}-{len(steps)}-{id(selection)}",
            "task": task,
            "target_column": target,
            "dataset_id": dataset_id,
            "steps": list(steps),
            "model_selection": selection or {},
        },
        headers=headers,
    )


# ── creation / validation ──────────────────────────────────────────────


def test_time_series_spec_needs_a_target(client):
    headers, _ws, pid = _bootstrap(client)
    r = _create(client, headers, pid, task="time_series", target=None)
    assert r.status_code == 422
    assert "target" in r.json()["detail"]


@pytest.mark.parametrize(
    ("step", "message"),
    [
        (_step("s1", "imputation", ["sales"]), "cannot transform the target series"),
        (_step("s1", "standard_scaler", ["sales", "promo"]), "cannot also transform"),
        (_step("s1", "target_encoding", ["promo"]), "not available for time series"),
    ],
)
def test_time_series_steps_follow_target_and_exogenous_rules(client, step, message):
    headers, _ws, pid = _bootstrap(client)
    r = _create(client, headers, pid, task="time_series", target="sales", steps=[step])
    assert r.status_code == 422
    assert message in r.json()["detail"]


def test_time_series_steps_checked_on_update(client):
    headers, _ws, pid = _bootstrap(client)
    ok = [_step("s1", "log_transform", ["sales"]), _step("s2", "minmax_scaler", ["promo"])]
    spec = _create(client, headers, pid, task="time_series", target="sales", steps=ok).json()
    r = client.patch(
        f"/api/v1/pipeline-specs/{spec['id']}",
        json={"steps": [_step("s3", "feature_selection", ["promo"])]},
        headers=headers,
    )
    assert r.status_code == 422
    assert "not available for time series" in r.json()["detail"]


def test_validate_endpoint_reports_time_series_rules(client):
    headers, _ws, pid = _bootstrap(client)
    steps = [_step("s1", "log_transform", ["sales"]), _step("s2", "standard_scaler", ["promo"])]
    spec = _create(client, headers, pid, task="time_series", target="sales", steps=steps).json()
    r = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/validate",
        json={"available_columns": {"sales": "numeric", "promo": "numeric"}},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["valid"] is True
    assert r.json()["remaining_columns"] == ["promo"]


@pytest.mark.parametrize(
    "forecast",
    [{"fh": 0}, {"fh": 1.5}, {"fold": 1}, {"fold": 11}, {"fold_strategy": "rolling"}, {"x": 1}],
)
def test_forecast_settings_are_validated(client, forecast):
    headers, _ws, pid = _bootstrap(client)
    r = _create(
        client, headers, pid, task="time_series", target="sales", selection={"forecast": forecast}
    )
    assert r.status_code == 422, r.text


def test_forecast_settings_only_apply_to_time_series(client):
    headers, _ws, pid = _bootstrap(client)
    r = _create(
        client, headers, pid, task="regression", target="y", selection={"forecast": {"fh": 3}}
    )
    assert r.status_code == 422
    assert "time_series" in r.json()["detail"]


def test_execute_refuses_a_series_too_short_for_the_settings(client):
    headers, ws_id, pid = _bootstrap(client)
    ds_id, dataset_id = _upload(client, headers, ws_id, _series(20))
    selection = {"mode": "compare", "models": [{"id": "naive"}], "forecast": {"fh": 6, "fold": 3}}
    spec = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        selection=selection,
        dataset_id=dataset_id,
    ).json()
    r = client.post(
        f"/api/v1/pipeline-specs/{spec['id']}/execute",
        json={"data_source_id": ds_id},
        headers=headers,
    )
    assert r.status_code == 422
    assert "needs at least 25 rows" in r.json()["detail"]


# ── dispatch + execution ───────────────────────────────────────────────


def _rows(run_id: str):
    from pycaret_server.db import Job, Run, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, run_id)
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
        jobs = db.scalars(select(Job).where(Job.run_id == run_id)).all()
        return run, list(trials), list(jobs)


def _execute_and_wait(client, headers, spec_id: str, body: dict) -> str:
    r = client.post(f"/api/v1/pipeline-specs/{spec_id}/execute", json=body, headers=headers)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=300)
    return run_id


@pytest.mark.slow
def test_time_series_pipeline_trains_with_forecast_settings_and_steps(client):
    pytest.importorskip("sktime")
    headers, ws_id, pid = _bootstrap(client)
    ds_id, dataset_id = _upload(client, headers, ws_id, _series())
    steps = [_step("s1", "log_transform", ["sales"]), _step("s2", "standard_scaler", ["promo"])]
    selection = {
        "mode": "compare",
        "models": [{"id": "naive", "mode": "auto", "params": {}}, {"id": "theta"}],
        "forecast": {"fh": 6, "fold": 2, "fold_strategy": "sliding"},
    }
    spec = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=steps,
        selection=selection,
        dataset_id=dataset_id,
    )
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(client, headers, spec.json()["id"], {"data_source_id": ds_id})

    run, trials, jobs = _rows(run_id)
    assert run.snapshot["setup_params"] == {"fh": 6, "fold": 2, "fold_strategy": "sliding"}
    assert "forecast" not in run.snapshot["plan_params"]
    assert all("forecast" not in j.payload["plan_params"] for j in jobs)
    # No baseline for forecasting: it is a supervised tabular reference only.
    assert not any(t.is_baseline for t in trials)
    assert {t.model_id for t in trials} == {"naive", "theta"}
    for t in trials:
        assert t.status == "succeeded", t.error
        assert t.metrics, f"{t.model_id} has no CV metrics"
        assert "MASE" in t.metrics
        # The forecaster's own hyperparameters, not the wrapping pipeline's.
        assert "steps" not in t.params
    assert run.status == "succeeded"

    opts = client.get(f"/api/v1/runs/{run_id}/ensembles/options", headers=headers).json()
    assert opts["supported"] is False and opts["reason"]


@pytest.mark.slow
def test_anomaly_pipeline_trains_and_plots_score_distribution(client):
    pytest.importorskip("pyod")
    headers, ws_id, pid = _bootstrap(client)
    rng = np.random.default_rng(1)
    df = pd.DataFrame(rng.normal(0, 1, (120, 3)), columns=["a", "b", "c"])
    df.loc[:4, "a"] = 12.0  # a few clear outliers
    ds_id, dataset_id = _upload(client, headers, ws_id, df)
    spec = _create(
        client,
        headers,
        pid,
        task="anomaly",
        target=None,
        steps=[_step("s1", "standard_scaler", ["a", "b"])],
        selection={"mode": "compare", "models": [{"id": "iforest"}]},
        dataset_id=dataset_id,
    )
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(client, headers, spec.json()["id"], {"data_source_id": ds_id})

    run, trials, _jobs = _rows(run_id)
    assert not any(t.is_baseline for t in trials)
    (trial,) = trials
    assert trial.status == "succeeded", trial.error

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial.id}/plots/score_distribution", headers=headers
    )
    assert r.status_code == 200, r.text
    hist = r.json()["figure"]["data"][0]
    assert hist["type"] == "histogram"
    # Plotly may ship the scores as a typed array ({bdata, dtype}); either way
    # they are the trained model's real scores, one per row.
    x = hist["x"]
    assert (len(x) == len(df)) if isinstance(x, list) else x["dtype"] == "f8"


# ── frame preparation ─────────────────────────────────────────────────


def test_prepare_time_series_frame_indexes_by_the_date_column():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = _series(24).iloc[::-1].reset_index(drop=True)  # out of order on purpose
    out = prepare_time_series_frame(df, "sales")
    assert list(out.columns) == ["sales", "promo"]
    assert isinstance(out.index, pd.PeriodIndex)
    assert out.index.is_monotonic_increasing
    # A column a Studio step uses stays a column.
    assert "month" in prepare_time_series_frame(df, "sales", keep={"month"}).columns
    # No date column: unchanged.
    plain = df.drop(columns=["month"])
    assert prepare_time_series_frame(plain, "sales") is plain
