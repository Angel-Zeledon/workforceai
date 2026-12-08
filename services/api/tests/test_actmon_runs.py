"""BIZFIX H4 + H6 on batch files and scheduled lists: the action rule, ids, control group, drift, retrain."""

from __future__ import annotations

import io
import time

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled
from test_batch_predictions import FEATURES, _make_deployment


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("PYCARET_RATE_LIMIT_PRED_RUN_NOW_USER", "1000")
    from pycaret_server.config import get_settings
    from pycaret_server.serving import reset_registry

    get_settings.cache_clear()
    reset_registry()
    yield
    get_settings.cache_clear()
    reset_registry()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _frame(n: int, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(rng.normal(size=(n, 3)), columns=FEATURES)
    df.insert(0, "customer", [f"c{i}" for i in range(n)])
    return df


def _with_rule(w: World, dep: str, threshold: float = 0.5) -> None:
    from pycaret_server.db import Deployment, get_session

    s = get_session()
    try:
        d = s.get(Deployment, dep)
        d.trial_id = w.trial
        d.decision_rule = {"trial_id": w.trial, "positive_class": "1", "threshold": threshold}
        s.commit()
    finally:
        s.close()


def _batch(w: World, dep: str, df: pd.DataFrame, **params) -> dict:
    r = w.client.post(
        f"/api/v1/deployments/{dep}/batch",
        headers=w.h("admin"),
        files={"file": ("people.csv", df.to_csv(index=False).encode(), "text/csv")},
        params=params,
    )
    assert r.status_code == 202, r.text
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        body = w.client.get(f"/api/v1/batch-jobs/{r.json()['id']}", headers=w.h("admin")).json()
        if body["status"] in ("succeeded", "failed"):
            assert body["status"] == "succeeded", body
            return body
        time.sleep(0.1)
    raise AssertionError("batch job did not finish")


def _download(w: World, url: str) -> pd.DataFrame:
    r = w.client.get(url, headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return pd.read_csv(io.BytesIO(r.content))


def _db():
    from pycaret_server.db import get_session

    return get_session()


def _monitoring(model, row_id: str, field: str) -> dict:
    """The run's monitoring summary: stored right after the run reports success."""
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        s = _db()
        try:
            got = (getattr(s.get(model, row_id), field) or {}).get("monitoring")
        finally:
            s.close()
        if got is not None:
            return got
        time.sleep(0.1)
    raise AssertionError(f"no monitoring summary for {row_id}")


def test_batch_file_gets_the_rule_ids_control_group_and_its_own_drift_check(world: World) -> None:
    from pycaret_server import drift_monitor
    from pycaret_server.db import BatchPrediction, PredictionLog, ScoredRow
    from sqlalchemy import select

    w = world
    dep = _make_deployment(w.ws)
    _with_rule(w, dep)
    job = _batch(w, dep, _frame(400), id_column="customer", control_pct=20)
    out = _download(w, f"/api/v1/batch-jobs/{job['id']}/download")
    # The same cut-off as the online endpoint, plus rank and the control group.
    assert (out["decision"] == np.where(out["probability_1"] >= 0.5, "yes", "no")).all()
    assert out.loc[out["probability_1"].idxmax(), "rank"] == 1
    assert sorted(out["rank"]) == list(range(1, 401))
    assert set(out["control"]) <= {0, 1} and out["control"].sum() > 0
    assert (out.loc[out["control"] == 1, "decision"] == "yes").all()

    mon = _monitoring(BatchPrediction, job["id"], "options")
    s = _db()
    try:
        rows = s.scalars(select(ScoredRow).where(ScoredRow.source_id == job["id"])).all()
        assert len(rows) == 400 and {r.source for r in rows} == {"batch"}
        by_id = {r.business_id: r for r in rows}
        held = set(out.loc[out["control"] == 1, "customer"])
        assert {b for b, r in by_id.items() if r.control} == held
        assert by_id["c0"].decision == out.loc[0, "decision"]
        log = s.scalar(select(PredictionLog).where(PredictionLog.request_id == job["id"]))
        assert log.source == "batch" and log.n_rows == 400
        assert mon["logged"] is True and mon["scored_ids"] == 400
        # First run of a model whose training data cannot be read: nothing to compare yet.
        assert mon["drift"]["reason_code"] == "drift_run_no_reference"
    finally:
        s.close()

    # Same customers next run: the same control group (stable per customer).
    second = _batch(w, dep, _frame(400), id_column="customer", control_pct=20)
    again = _download(w, f"/api/v1/batch-jobs/{second['id']}/download")
    assert set(again.loc[again["control"] == 1, "customer"]) == held

    # 400 rows against the first run's 400: below the clear minimum, which is said.
    s = _db()
    try:
        drift = _monitoring(BatchPrediction, second["id"], "options")["drift"]
        assert drift["reason_code"] == "drift_run_too_few_rows"
        assert drift["reason_params"]["needed"] == drift_monitor.run_rows_needed(400, 500) == 667
    finally:
        s.close()

    # 1000 rows against the first run's 400 are enough: a report is stored.
    big = _batch(w, dep, _frame(1000, seed=2), id_column="customer")
    s = _db()
    try:
        mon = _monitoring(BatchPrediction, big["id"], "options")
        assert mon["drift"]["report_id"]
        # Online drift checks never read run logs.
        res = drift_monitor.check_drift(s, dep, None)
        assert res.report is None and res.reason_code == "drift_not_enough_logs"
        assert res.reason_params["total"] == 0
    finally:
        s.close()


def test_batch_without_rule_or_id_column_still_logs_and_warns(world: World) -> None:
    from pycaret_server.db import BatchPrediction, ScoredRow
    from sqlalchemy import func, select

    w = world
    dep = _make_deployment(w.ws)
    job = _batch(w, dep, _frame(60), id_column="missing")
    out = _download(w, f"/api/v1/batch-jobs/{job['id']}/download")
    assert "decision" not in out.columns and "rank" not in out.columns
    assert any("missing" in x for x in job["warnings"] or [])
    assert _monitoring(BatchPrediction, job["id"], "options")["logged"] is True
    s = _db()
    try:
        assert s.scalar(select(func.count()).select_from(ScoredRow)) == 0
    finally:
        s.close()
    bad = w.client.post(
        f"/api/v1/deployments/{dep}/batch",
        headers=w.h("admin"),
        files={"file": ("p.csv", b"age\n1\n", "text/csv")},
        params={"control_pct": 80},
    )
    assert bad.status_code == 422


def test_scheduled_list_has_the_rule_and_keeps_its_ids(world: World) -> None:
    from pycaret_server.db import PredictionRun, ScoredRow
    from sqlalchemy import select

    w = world
    dep = _make_deployment(w.ws)
    _with_rule(w, dep, threshold=0.5)
    df = _frame(40)
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": ("customers.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": "customers"},
    )
    assert r.status_code == 201, r.text
    body = {
        "name": "Weekly list",
        "data_source_id": r.json()["id"],
        "timetable": {"frequency": "weekly", "weekday": 0, "hour": 8},
        "timezone": "UTC",
        "output": {
            "sort": {"column": "probability_1", "descending": True},
            "top_n": 10,
            "id_columns": ["customer"],
            "control_pct": 50,
        },
        "delivery": {},
    }
    r = w.client.post(f"/api/v1/deployments/{dep}/prediction-schedules", headers=w.h("admin"), json=body)
    assert r.status_code in (200, 201), r.text
    assert r.json()["output"]["control_pct"] == 50
    bad = w.client.post(
        f"/api/v1/deployments/{dep}/prediction-schedules",
        headers=w.h("admin"),
        json={**body, "output": {**body["output"], "control_pct": 70}},
    )
    assert bad.status_code in (400, 422) and bad.json()["code"] == "pred_output_invalid"

    run = w.client.post(f"/api/v1/prediction-schedules/{r.json()['id']}/run-now", headers=w.h("admin"))
    assert run.status_code == 202, run.text
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        got = w.client.get(f"/api/v1/prediction-runs/{run.json()['id']}", headers=w.h("admin")).json()
        if got["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.1)
    assert got["status"] == "succeeded", got
    out = _download(w, f"/api/v1/prediction-runs/{got['id']}/download")
    assert len(out) == 10 and list(out["rank"]) == list(range(1, 11))
    assert (out["decision"] == np.where(out["probability_1"] >= 0.5, "yes", "no")).all()
    assert "control" in out.columns
    assert (out.loc[out["control"] == 1, "decision"] == "yes").all()
    assert _monitoring(PredictionRun, got["id"], "details")["scored_ids"] == 40
    s = _db()
    try:
        rows = s.scalars(select(ScoredRow).where(ScoredRow.source_id == got["id"])).all()
        assert len(rows) == 40 and {r.source for r in rows} == {"schedule"}
        assert all(r.decision in ("yes", "no") for r in rows)
        listed_control = set(out.loc[out["control"] == 1, "customer"])
        assert {r.business_id for r in rows if r.control} == listed_control
    finally:
        s.close()


def _retrain_world(w: World, dep: str, *, acted: list[str], exclude: bool = True) -> str:
    from datetime import UTC, datetime

    from pycaret_server.db import RetrainDecision, Run, ScheduledJob, ScoredRow

    s = _db()
    try:
        job = ScheduledJob(
            workspace_id=w.ws,
            kind="deployment_retrain",
            target_id=dep,
            schedule={"cron": "0 3 * * 1"},
            spec={"exclude_acted": exclude},
        )
        s.add(job)
        s.flush()
        run = s.get(Run, w.run)
        run.snapshot = {"triggered_by": "retrain_schedule", "triggered_by_id": job.id}
        s.add(RetrainDecision(workspace_id=w.ws, deployment_id=dep, schedule_id=job.id, run_id=w.run))
        for i, bid in enumerate(acted):
            s.add(
                ScoredRow(
                    deployment_id=dep,
                    workspace_id=w.ws,
                    source="schedule",
                    source_id="r1",
                    id_key="customer",
                    business_id=bid,
                    decision="yes",
                    control=i == 0,  # held out on purpose: kept for training
                    scored_at=datetime.now(UTC),
                )
            )
        s.commit()
        return job.id
    finally:
        s.close()


def _notes(job_id: str) -> dict | None:
    from pycaret_server.db import RetrainDecision
    from sqlalchemy import select

    s = _db()
    try:
        return s.scalar(select(RetrainDecision).where(RetrainDecision.schedule_id == job_id)).action_notes
    finally:
        s.close()


def test_retrain_leaves_out_acted_on_customers_and_says_so(world: World) -> None:
    from pycaret_server.action_monitor import exclude_acted

    w = world
    dep = _make_deployment(w.ws)
    job = _retrain_world(w, dep, acted=["c0", "c1", "c2", "c3"])
    df = _frame(20)
    s = _db()
    try:
        kept = exclude_acted(s, w.run, df)
    finally:
        s.close()
    # c0 was the control group: it stays. c1..c3 were acted on: out.
    assert sorted(set(df["customer"]) - set(kept["customer"])) == ["c1", "c2", "c3"]
    assert _notes(job) == {"excluded_acted_rows": 3}
    # Runs that are not retrains, and data without the id column, are untouched.
    s = _db()
    try:
        assert exclude_acted(s, None, df) is df
        assert exclude_acted(s, w.run, df.drop(columns=["customer"])).shape == (20, 3)
    finally:
        s.close()


def test_retrain_never_drops_more_than_half_and_can_be_turned_off(world: World) -> None:
    from pycaret_server.action_monitor import exclude_acted

    w = world
    dep = _make_deployment(w.ws)
    job = _retrain_world(w, dep, acted=["x"] + [f"c{i}" for i in range(15)])
    df = _frame(20)
    s = _db()
    try:
        assert len(exclude_acted(s, w.run, df)) == 20
    finally:
        s.close()
    assert _notes(job) == {"excluded_acted_rows_skipped": 15}

    # Turned off in the retrain settings: nothing is left out.
    _retrain_world(w, dep, acted=["x", "c1"], exclude=False)
    s = _db()
    try:
        assert len(exclude_acted(s, w.run, df)) == 20
    finally:
        s.close()


def test_retrain_settings_carry_exclude_acted() -> None:
    from pycaret_server.retraining import retrain_config

    assert retrain_config({})["exclude_acted"] is True
    assert retrain_config({"exclude_acted": False})["exclude_acted"] is False


def test_migration_is_the_single_head_and_reversible(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server
    from pycaret_server.db import Base

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    # Re-chained on integration (INT20b) after the recommender revisions.
    parent = script.get_revision("f1a3c5e7b9d2").down_revision
    assert parent == "f2a6d8c4b1e3"

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    mine = {"scored_rows", "prediction_outcomes"}
    Base.metadata.create_all(engine, tables=[t for n, t in Base.metadata.tables.items() if n not in mine])
    with engine.begin() as c:  # the tables as they were before this revision
        c.execute(sa.text("DROP INDEX IF EXISTS ix_prediction_logs_source"))
        c.execute(sa.text("ALTER TABLE prediction_logs DROP COLUMN source"))
        c.execute(sa.text("ALTER TABLE retrain_decisions DROP COLUMN action_notes"))
    command.stamp(cfg, parent)
    command.upgrade(cfg, "f1a3c5e7b9d2")
    insp = sa.inspect(engine)
    assert mine <= set(insp.get_table_names())
    assert "source" in {c["name"] for c in insp.get_columns("prediction_logs")}
    assert "action_notes" in {c["name"] for c in insp.get_columns("retrain_decisions")}
    command.downgrade(cfg, parent)
    insp = sa.inspect(engine)
    assert not mine & set(insp.get_table_names())
    assert "source" not in {c["name"] for c in insp.get_columns("prediction_logs")}
    assert "action_notes" not in {c["name"] for c in insp.get_columns("retrain_decisions")}
    command.upgrade(cfg, "f1a3c5e7b9d2")
    assert mine <= set(sa.inspect(engine).get_table_names())
    engine.dispose()
