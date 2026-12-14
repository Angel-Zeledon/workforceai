"""Pipeline Studio for time-series forecasting and anomaly detection (Task 29)."""

from __future__ import annotations

from io import BytesIO

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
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


def _upload(
    client: TestClient, headers: dict, ws_id: str, df: pd.DataFrame, name: str = "data.csv"
) -> tuple[str, str]:
    """Upload ``df`` as a CSV; return ``(data_source_id, dataset_id)``."""
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": (name, BytesIO(df.to_csv(index=False).encode()), "text/csv")},
        data={"name": name},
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

    get_orchestrator().wait_for(run_id, timeout=scaled(300))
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
    assert run.snapshot["setup_params"] == {
        "fh": 6,
        "fold": 2,
        "fold_strategy": "sliding",
        # A new pipeline whose series is named like sales records the zero rule.
        "_gap_fill": "zero",
        "_time_index": "date_column",
    }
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
def test_anomaly_pipeline_trains_and_plots_score_distribution(client, monkeypatch, tmp_path):
    pytest.importorskip("pyod")
    headers, ws_id, pid = _bootstrap(client)
    rng = np.random.default_rng(1)
    df = pd.DataFrame(rng.normal(0, 1, (120, 3)), columns=["a", "b", "c"])
    df.loc[:4, "a"] = 12.0  # a few clear outliers
    df = pd.concat([df, df.assign(a=df["a"] + 0.01)], ignore_index=True)  # 240 rows > cap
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
    assert (r.json()["rows_scored"], r.json()["rows_total"]) == (len(df), len(df))

    # Row cap: a fixed-seed sample of at most N rows, and the result is cached
    # per trial so the model and data are not reloaded on later requests.
    monkeypatch.setenv("PYCARET_ANOMALY_PLOT_MAX_ROWS", "100")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    url = f"/api/v1/runs/{run_id}/trials/{trial.id}/plots/score_distribution"
    first = client.get(url, headers=headers)
    assert first.status_code == 200, first.text
    assert (first.json()["rows_scored"], first.json()["rows_total"]) == (100, len(df))
    cached = list((tmp_path / "artifacts" / "plot-cache" / trial.id).glob("*-100.json"))
    assert len(cached) == 1

    from pycaret_server.api import plots

    def _no_recompute(*_a, **_kw):
        raise AssertionError("cached plot was recomputed")

    monkeypatch.setattr(plots, "_compute_run_plot", _no_recompute)
    monkeypatch.setattr(plots, "_load_pipeline_artifact", _no_recompute)
    again = client.get(url, headers=headers)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()


# ── frame preparation ─────────────────────────────────────────────────


def _bad(fn, match):
    from pycaret_server.runs.time_series import TimeSeriesDataError

    with pytest.raises(TimeSeriesDataError, match=match):
        fn()


def test_prepare_time_series_frame_sorts_and_indexes_by_the_date_column():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = _series(24).sample(frac=1, random_state=3).reset_index(drop=True)  # shuffled
    out = prepare_time_series_frame(df, "sales")
    assert list(out.columns) == ["sales", "promo"]
    assert isinstance(out.index, pd.PeriodIndex)
    assert out.index.is_monotonic_increasing
    expected = _series(24)["sales"].to_numpy()
    np.testing.assert_allclose(out["sales"].to_numpy(), expected)


def test_prepare_time_series_frame_never_falls_back_silently():
    from pycaret_server.runs.time_series import prepare_time_series_frame

    df = _series(24)
    # No date column at all: row order is the time order, and that is reported.
    plain = df.drop(columns=["month"])
    kept = prepare_time_series_frame(plain, "sales")
    assert kept.attrs["time_index"] == "row_order"
    np.testing.assert_allclose(kept["sales"].to_numpy(), plain["sales"].to_numpy())
    assert prepare_time_series_frame(df, "sales").attrs["time_index"] == "date_column"
    # Two date-like columns: ambiguous.
    two = df.assign(shipped=df["month"])
    _bad(lambda: prepare_time_series_frame(two, "sales"), "Several columns look like dates")
    # ...unless one is named explicitly.
    out = prepare_time_series_frame(two, "sales", date_column="month")
    assert out.index.name == "month" and "shipped" in out.columns
    # A step may not use the date column (it becomes the index).
    step = [_step("s1", "drop_columns", ["month"])]
    _bad(lambda: prepare_time_series_frame(df, "sales", steps=step), "uses the date column")
    # Missing / unreadable and duplicate timestamps.
    nat = df.copy()
    nat.loc[5, "month"] = "not a date"
    _bad(lambda: prepare_time_series_frame(nat, "sales", date_column="month"), "unreadable")
    dup = df.copy()
    dup.loc[5, "month"] = dup.loc[4, "month"]
    _bad(lambda: prepare_time_series_frame(dup, "sales"), "duplicate timestamp")
    # An explicit date column must exist and differ from the target.
    _bad(lambda: prepare_time_series_frame(df, "sales", date_column="nope"), "not in this dataset")
    _bad(
        lambda: prepare_time_series_frame(df, "sales", date_column="sales"), "series being forecast"
    )


def test_worker_load_fails_the_run_on_duplicate_timestamps():
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import RunOrchestrator, RunSpec
    from pycaret_server.runs.time_series import TimeSeriesDataError

    df = _series(24)
    df.loc[5, "month"] = df.loc[4, "month"]
    spec = RunSpec(
        run_id="r",
        experiment_id="e",
        task=TaskType.TIME_SERIES,
        target="sales",
        setup_params={"fh": 3, "fold": 2},
        data_inline=df.to_dict(orient="records"),
    )
    with pytest.raises(TimeSeriesDataError, match="duplicate timestamp"):
        RunOrchestrator(max_workers=1)._load_data(spec)


@pytest.mark.parametrize(
    ("frame", "steps", "forecast", "message"),
    [
        ("two-dates", [], {}, "Several columns look like dates ('month', 'shipped')"),
        ("plain", [_step("s1", "standard_scaler", ["month"])], {}, "uses the date column"),
        ("dup", [], {}, "duplicate timestamp"),
    ],
)
def test_execute_rejects_series_without_reliable_time_order(
    client, frame, steps, forecast, message
):
    headers, ws_id, pid = _bootstrap(client)
    df = _series(30)
    if frame == "two-dates":
        df = df.assign(shipped=df["month"])
    elif frame == "dup":
        df.loc[5, "month"] = df.loc[4, "month"]
    selection = {
        "mode": "compare",
        "models": [{"id": "naive"}],
        "forecast": {"fh": 3, "fold": 2, **forecast},
    }
    spec = _create(
        client, headers, pid, task="time_series", target="sales", steps=steps, selection=selection
    )
    assert spec.status_code == 201, spec.text
    r = client.post(
        f"/api/v1/pipeline-specs/{spec.json()['id']}/execute",
        json={"data_inline": df.to_dict(orient="records")},
        headers=headers,
    )
    assert r.status_code == 422, r.text
    assert message in r.json()["detail"]


def test_explicit_date_column_rules_are_checked_on_save(client):
    headers, _ws, pid = _bootstrap(client)
    sel = {"forecast": {"date_column": "month"}}
    r = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=[_step("s1", "drop_columns", ["month"])],
        selection=sel,
    )
    assert r.status_code == 422 and "uses the date column" in r.json()["detail"]
    r = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        selection={"forecast": {"date_column": "sales"}},
    )
    assert r.status_code == 422 and "series being forecast" in r.json()["detail"]
    r = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        selection={"forecast": {"date_column": 3}},
    )
    assert r.status_code == 422


def test_auto_detected_date_column_rules_are_checked_on_save(client):
    """Without an explicit date column, the dataset's only date-like column is
    the time index: a step using it is refused on create, update and clone."""
    headers, ws_id, pid = _bootstrap(client)
    _ds, dataset_id = _upload(client, headers, ws_id, _series(30))
    uses_month = [_step("s1", "standard_scaler", ["month"])]
    sel_a, sel_b, sel_c = {}, {"mode": "compare"}, {"mode": "compare", "models": []}
    r = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=uses_month,
        selection=sel_a,
        dataset_id=dataset_id,
    )
    assert r.status_code == 422, r.text
    assert "uses the date column 'month'" in r.json()["detail"]

    ok = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=[_step("s1", "standard_scaler", ["promo"])],
        selection=sel_b,
        dataset_id=dataset_id,
    )
    assert ok.status_code == 201, ok.text
    r = client.patch(
        f"/api/v1/pipeline-specs/{ok.json()['id']}", json={"steps": uses_month}, headers=headers
    )
    assert r.status_code == 422 and "uses the date column 'month'" in r.json()["detail"]

    # Two date-like columns: none is auto-detected, so the date-column rule cannot
    # fire; a step on a date column is still refused by the column-type rule.
    two = _series(30).assign(shipped=lambda d: d["month"])
    _ds2, two_id = _upload(client, headers, ws_id, two, name="two-dates.csv")
    r = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=uses_month,
        selection=sel_c,
        dataset_id=two_id,
    )
    assert r.status_code == 422, r.text
    assert "is datetime" in r.json()["detail"]
    # Cloning a valid pipeline onto the two-date dataset saves it; the clone onto
    # the single-date dataset keeps working with steps that avoid the date column.
    r = client.post(
        f"/api/v1/pipeline-specs/{ok.json()['id']}/clone",
        json={"dataset_id": two_id},
        headers=headers,
    )
    assert r.status_code == 201, r.text


def test_date_column_from_schema():
    from pycaret_server.runs.time_series import date_column_from_schema

    rows = [{"day": f"2024-01-0{i}", "y": float(i), "city": "north"} for i in range(1, 6)]
    cols = [
        {"name": "day", "dtype": "object"},
        {"name": "y", "dtype": "float64"},
        {"name": "city", "dtype": "str"},
    ]
    assert date_column_from_schema({"columns": cols, "sample_rows": rows}, "y") == "day"
    # A typed datetime column counts even without sample rows.
    typed = [{"name": "ts", "dtype": "datetime64[ns]"}, {"name": "y", "dtype": "int64"}]
    assert date_column_from_schema({"columns": typed, "sample_rows": []}, "y") == "ts"
    # The target is never the date column; several or no candidates give None.
    assert date_column_from_schema({"columns": typed}, "ts") is None
    two = [*cols, {"name": "ts", "dtype": "datetime64[ns]"}]
    assert date_column_from_schema({"columns": two, "sample_rows": rows}, "y") is None
    assert date_column_from_schema(None, "y") is None


@pytest.mark.slow
def test_series_without_a_date_column_runs_in_row_order_and_says_so(client):
    pytest.importorskip("sktime")
    headers, _ws, pid = _bootstrap(client)
    df = _series(40).drop(columns=["month"])
    selection = {"mode": "compare", "models": [{"id": "naive"}], "forecast": {"fh": 3, "fold": 2}}
    spec = _create(client, headers, pid, task="time_series", target="sales", selection=selection)
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(
        client, headers, spec.json()["id"], {"data_inline": df.to_dict(orient="records")}
    )
    run, trials, _jobs = _rows(run_id)
    assert run.snapshot["setup_params"]["_time_index"] == "row_order"
    (trial,) = trials
    assert trial.status == "succeeded", trial.error
    assert trial.metrics


# ── follow-ups (GTS) ──────────────────────────────────────────────────


def test_validate_endpoint_reports_a_step_using_the_date_column(client):
    """The date column becomes the series' index, so a step using it is
    reported by validate too (explicit choice, or the dataset's only date)."""
    headers, ws_id, pid = _bootstrap(client)
    _ds, dataset_id = _upload(client, headers, ws_id, _series(30))
    cols = {"month": "datetime", "sales": "numeric", "promo": "numeric"}
    two = _series(30).assign(shipped=lambda d: d["month"])
    _ds2, two_id = _upload(client, headers, ws_id, two, name="two-dates.csv")
    uses = [_step("s1", "standard_scaler", ["shipped"])]
    explicit = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=uses,
        selection={"forecast": {"date_column": "month"}},
        dataset_id=two_id,
    )
    # A date column is also refused by the column-type rule of the step.
    assert explicit.status_code == 422, explicit.text
    assert "is datetime" in explicit.json()["detail"]
    # With the date column chosen, the clearer coded message comes first.
    chosen = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=[_step("s1", "standard_scaler", ["month"])],
        selection={"forecast": {"date_column": "month"}},
        dataset_id=two_id,
    )
    assert chosen.status_code == 422, chosen.text
    assert "uses the date column 'month'" in chosen.json()["detail"]

    ok = _create(
        client,
        headers,
        pid,
        task="time_series",
        target="sales",
        steps=[_step("s1", "standard_scaler", ["promo"])],
        dataset_id=dataset_id,
    ).json()
    r = client.post(
        f"/api/v1/pipeline-specs/{ok['id']}/validate",
        json={"available_columns": cols},
        headers=headers,
    )
    assert r.json()["valid"] is True

    # A spec saved before its dataset was known: validate checks the date
    # column it will get (auto-detected from the linked dataset).
    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(PipelineSpec, ok["id"])
        row.steps_json = [_step("s1", "standard_scaler", ["month"])]
        db.commit()
    r = client.post(
        f"/api/v1/pipeline-specs/{ok['id']}/validate",
        json={"available_columns": cols},
        headers=headers,
    )
    body = r.json()
    assert body["valid"] is False
    assert body["errors"][0]["step_id"] == "s1"
    assert "uses the date column 'month'" in body["errors"][0]["message"]


@pytest.mark.slow
def test_forecaster_without_intervals_gets_point_cv_metrics(client):
    """``polytrend`` has no prediction intervals: its trial still gets every
    point metric, and the interval-only COVERAGE metric is left out."""
    pytest.importorskip("sktime")
    headers, _ws, pid = _bootstrap(client)
    selection = {
        "mode": "compare",
        "models": [{"id": "polytrend"}],
        "forecast": {"fh": 3, "fold": 2},
    }
    spec = _create(client, headers, pid, task="time_series", target="sales", selection=selection)
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(
        client, headers, spec.json()["id"], {"data_inline": _series(40).to_dict(orient="records")}
    )
    _run, trials, _jobs = _rows(run_id)
    (trial,) = trials
    assert trial.status == "succeeded", trial.error
    for name in ("MASE", "MAE", "RMSE", "MAPE"):
        assert np.isfinite(trial.metrics[name]), (name, trial.metrics)
    assert "COVERAGE" not in trial.metrics


@pytest.mark.slow
def test_anomaly_score_plot_works_for_inline_data_runs(client):
    """Inline rows are kept on the run snapshot, so the score plot re-scores
    exactly the rows the detector was trained on (no 404, nothing made up)."""
    pytest.importorskip("pyod")
    headers, _ws, pid = _bootstrap(client)
    rng = np.random.default_rng(2)
    df = pd.DataFrame(rng.normal(0, 1, (90, 3)), columns=["a", "b", "c"])
    df.loc[:3, "b"] = -15.0
    spec = _create(
        client,
        headers,
        pid,
        task="anomaly",
        target=None,
        steps=[_step("s1", "standard_scaler", ["a", "b"])],
        selection={"mode": "compare", "models": [{"id": "iforest"}]},
    )
    assert spec.status_code == 201, spec.text
    run_id = _execute_and_wait(
        client, headers, spec.json()["id"], {"data_inline": df.to_dict(orient="records")}
    )
    _run, trials, _jobs = _rows(run_id)
    (trial,) = trials
    assert trial.status == "succeeded", trial.error

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial.id}/plots/score_distribution", headers=headers
    )
    assert r.status_code == 200, r.text
    assert (r.json()["rows_scored"], r.json()["rows_total"]) == (len(df), len(df))

    from pycaret.plots.anomaly import _scores_and_labels

    from pycaret_server.api.plots import _load_pipeline_artifact

    pipe = _load_pipeline_artifact(trial.stored_path)
    scores, _ = _scores_and_labels(pipe, df)
    np.testing.assert_allclose(scores, pipe.steps[-1][1].decision_scores_, rtol=1e-6)
    x = r.json()["figure"]["data"][0]["x"]
    if isinstance(x, list):
        np.testing.assert_allclose(sorted(x), sorted(scores), rtol=1e-6)
