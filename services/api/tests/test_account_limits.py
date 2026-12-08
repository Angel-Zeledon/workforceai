"""Abuse limits of the hosted plans: per person, per run, per dataset shape.

``test_billing`` covers the workspace quotas; here the limits that hold
across one person's workspaces, the training time limit and the run
parameter allowlist. Nothing trains: dispatch is exercised up to the queue.
"""

from __future__ import annotations

import io
import json
import threading
import time
from datetime import UTC, datetime

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

from pycaret_server.billing.account_limits import TrainingBudget, TrainingTimeExceeded
from pycaret_server.runs import time_limit
from pycaret_server.runs.failure_codes import classify_failure
from pycaret_server.runs.run_params import check_run_params, reaches_outside


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


@pytest.fixture
def hosted(world: World, monkeypatch) -> World:
    """Billing on (ONVO test keys); trials are queued but never executed."""
    from pycaret_server.config import get_settings
    from pycaret_server.runs import dispatch

    monkeypatch.setenv("PYCARET_LEGACY_PLANS", "true")  # Free / Pro / Team paths
    monkeypatch.setenv("PYCARET_ONVO_SECRET_KEY", "onvo_test_secret_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PUBLISHABLE_KEY", "onvo_test_publishable_key_x")
    monkeypatch.setenv("PYCARET_ONVO_PRICE_ID_PRO", "cmpricepro0001")
    get_settings.cache_clear()
    assert get_settings().billing_enabled
    monkeypatch.setattr(dispatch, "_enqueue_or_submit", lambda jobs, settings: None)
    return world


def _set_limits(monkeypatch, plan: str = "free", **limits) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_PLAN_LIMITS", json.dumps({plan: limits}))
    get_settings.cache_clear()


def _own_workspace(w: World, who: str, name: str, plan: str = "free") -> str:
    from pycaret_server.db import Workspace, WorkspaceMember

    with _db() as db:
        ws = Workspace(name=name, created_by=w.ids[who], plan=plan)
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=w.ids[who], role="admin"))
        db.commit()
        return ws.id


def _create_ws(w: World, name: str, who: str = "outsider"):
    return w.client.post("/api/v1/workspaces", json={"name": name}, headers=w.h(who))


def _run(w: World, who: str = "editor", **body):
    body = {"plan": "create", "model_id": "lr", "sklearn_dataset": "iris", **body}
    return w.client.post(f"/api/v1/experiments/{w.experiment}/runs", json=body, headers=w.h(who))


def _upload(w: World, name: str, content: bytes, kind: str = "upload", ext: str = "csv"):
    return w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/{kind}",
        files={"file": (f"{name}.{ext}", content, "application/octet-stream")},
        data={"name": name},
        headers=w.h("admin"),
    )


# ------------------------------------------------------------ workspaces


def test_owned_workspaces_are_limited_per_person(hosted: World) -> None:
    assert _create_ws(hosted, "One").status_code == 201
    assert _create_ws(hosted, "Two").status_code == 201
    r = _create_ws(hosted, "Three")
    assert r.status_code == 402 and r.json()["code"] == "workspace_limit_reached"
    assert r.json()["params"] == {"owned": 2, "cap": 2}
    # Being a member of other people's workspaces does not count, and a
    # superuser is never limited.
    assert _create_ws(hosted, "Own", who="editor").status_code == 201
    for i in range(3):
        assert _create_ws(hosted, f"Admin {i}", who="admin").status_code == 201
    # Deleting one makes room; a paid workspace raises the person's limit.
    mine = hosted.client.get("/api/v1/workspaces", headers=hosted.h("outsider")).json()
    hosted.client.delete(f"/api/v1/workspaces/{mine[0]['id']}", headers=hosted.h("outsider"))
    assert _create_ws(hosted, "Again").status_code == 201
    _own_workspace(hosted, "outsider", "Paid", plan="pro")
    assert _create_ws(hosted, "Fourth").status_code == 201


def test_self_hosted_has_none_of_these_limits(world: World, monkeypatch) -> None:
    from pycaret_server.runs import dispatch

    monkeypatch.setattr(dispatch, "_enqueue_or_submit", lambda jobs, settings: None)
    _set_limits(
        monkeypatch,
        max_owned_workspaces=0,
        max_projects=0,
        max_concurrent_runs_per_user=0,
        max_runs_per_day=0,
        max_dataset_rows=0,
        max_dataset_columns=0,
        max_storage_bytes=0,
        max_trial_seconds=1,
        max_run_seconds=1,
        min_schedule_seconds=10**6,
    )
    assert _create_ws(world, "One").status_code == 201
    r = world.client.post(
        f"/api/v1/workspaces/{world.ws}/projects", json={"name": "P2"}, headers=world.h("admin")
    )
    assert r.status_code == 201, r.text
    for _ in range(3):
        assert _run(world).status_code == 202
    assert _upload(world, "d", b"a,y\n1,0\n").status_code == 201
    from pycaret_server.runs.orchestrator import _training_budget

    assert _training_budget(world.run).seconds is None


def test_projects_per_workspace(hosted: World, monkeypatch) -> None:
    _set_limits(monkeypatch, max_projects=1)
    r = hosted.client.post(
        f"/api/v1/workspaces/{hosted.ws}/projects", json={"name": "P2"}, headers=hosted.h("admin")
    )
    assert r.status_code == 402 and r.json()["code"] == "project_limit_reached"


# ------------------------------------------------------------------- runs


def test_concurrent_runs_are_limited_per_person_across_workspaces(
    hosted: World, monkeypatch
) -> None:
    assert _run(hosted).status_code == 202
    assert _run(hosted).status_code == 202
    r = _run(hosted)
    assert r.status_code == 429 and r.json()["code"] == "concurrent_run_limit_reached"
    assert r.json()["params"] == {"active": 2, "cap": 2} and r.headers["Retry-After"]
    # Another member is not affected by this one; the superuser never is.
    assert _run(hosted, who="owner").status_code == 202
    assert _run(hosted, who="admin").status_code == 202
    # The same person is limited in their own workspace too.
    from pycaret_server.billing.account_limits import admit_run

    other = _own_workspace(hosted, "editor", "Mine")
    with _db() as db, pytest.raises(Exception) as err:
        admit_run(db, other, hosted.ids["editor"])
    assert err.value.code == "concurrent_run_limit_reached"
    # Finished work frees the slots.
    from pycaret_server.db import Run, Trial

    with _db() as db:
        for row in [*db.query(Run).all(), *db.query(Trial).all()]:
            row.status = "cancelled"
        db.commit()
    assert _run(hosted).status_code == 202


def test_daily_runs_are_a_ledger_that_deleting_does_not_refill(hosted: World, monkeypatch) -> None:
    from pycaret_server.db import Job, Run, Trial, UserDailyUsage

    _set_limits(monkeypatch, max_runs_per_day=2, max_concurrent_runs_per_user=99)
    for _ in range(2):
        assert _run(hosted).status_code == 202
    with _db() as db:
        mine = {r.id for r in db.query(Run).filter(Run.created_by == hosted.ids["editor"])}
        for model in (Job, Trial):
            db.query(model).filter(model.run_id.in_(mine)).delete()
        db.query(Run).filter(Run.id.in_(mine)).delete()
        db.commit()
    r = _run(hosted)
    assert r.status_code == 429 and r.json()["code"] == "daily_run_limit_reached"
    assert 0 < int(r.headers["Retry-After"]) <= 86400
    assert _run(hosted, who="owner").status_code == 202  # per person
    with _db() as db:
        rows = db.query(UserDailyUsage).filter_by(user_id=hosted.ids["editor"]).all()
        assert [(x.day, x.bucket, x.used) for x in rows] == [
            (datetime.now(UTC).date().isoformat(), "runs:free", 2)
        ]
        rows[0].day = "2020-01-01"  # the next day starts again
        db.commit()
    assert _run(hosted).status_code == 202


def test_tune_and_blend_count_as_runs(hosted: World, monkeypatch) -> None:
    from pycaret_server.api import runs as runs_api
    from pycaret_server.db import Run, Trial

    monkeypatch.setattr(runs_api, "_submit_action", lambda spec: None)
    with _db() as db:
        db.get(Run, hosted.run).snapshot = {
            "task": "classification",
            "target": "target",
            "sklearn_dataset": "iris",
        }
        db.get(Trial, hosted.trial).stored_path = "file:///nowhere/lr.pkl"
        db.commit()
    _set_limits(monkeypatch, max_runs_per_day=1, max_concurrent_runs_per_user=1)
    url = f"/api/v1/runs/{hosted.run}/trials/{hosted.trial}/tune"
    r = hosted.client.post(url, json={"n_iter": 10**9}, headers=hosted.h("editor"))
    assert r.status_code == 422 and r.json()["code"] == "field_out_of_range"
    r = hosted.client.post(url, json={"fold": 10**6}, headers=hosted.h("editor"))
    assert r.status_code == 422
    r = hosted.client.post(url, json={"n_iter": 5}, headers=hosted.h("editor"))
    assert r.status_code == 202, r.text
    r = hosted.client.post(url, json={}, headers=hosted.h("editor"))
    assert r.status_code == 429 and r.json()["code"] == "concurrent_run_limit_reached"


# ---------------------------------------------------------------- storage


def test_free_storage_is_pooled_over_the_owners_workspaces(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded, check_storage_left
    from pycaret_server.db import DataSource

    _set_limits(monkeypatch, max_storage_bytes=1000)
    a = _own_workspace(hosted, "outsider", "A")
    b = _own_workspace(hosted, "outsider", "B")
    paid = _own_workspace(hosted, "outsider", "Paid", plan="pro")
    with _db() as db:
        db.add(
            DataSource(
                workspace_id=a,
                name="big",
                kind="csv_upload",
                config={"size_bytes": 900},
                created_by=hosted.ids["outsider"],
            )
        )
        db.commit()
        check_storage_left(db, b, 100)
        with pytest.raises(PlanLimitExceeded):
            check_storage_left(db, b, 101)
        check_storage_left(db, paid, 10_000)
    overview = hosted.client.get(
        f"/api/v1/workspaces/{b}/billing", headers=hosted.h("outsider")
    ).json()
    assert {u["key"]: u["current"] for u in overview["usage"]}["storage"] == 900
    assert overview["storage_shared"] is True


def test_a_full_storage_refuses_new_runs_and_batches(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded, check_batch_upload
    from pycaret_server.db import Trial

    _set_limits(monkeypatch, max_storage_bytes=1000)
    with _db() as db:
        db.get(Trial, hosted.trial).size_bytes = 1000
        db.commit()
        with pytest.raises(PlanLimitExceeded):
            check_batch_upload(db, hosted.ws, 1)
    r = _run(hosted)
    assert r.status_code == 402 and r.json()["detail"]["limit"] == "storage"


# ---------------------------------------------------------- dataset shape


def test_dataset_rows_and_columns_on_every_upload_path(hosted: World, monkeypatch) -> None:
    import pandas as pd

    _set_limits(monkeypatch, max_dataset_rows=2, max_dataset_columns=2, max_datasets=99)
    long, wide = pd.DataFrame({"a": [1, 2, 3]}), pd.DataFrame({"a": [1], "b": [1], "c": [1]})

    def xlsx(df):
        buf = io.BytesIO()
        df.to_excel(buf, index=False)
        return buf.getvalue()

    def parquet(df):
        buf = io.BytesIO()
        df.to_parquet(buf)
        return buf.getvalue()

    for kind, ext, dump in (
        ("upload", "csv", lambda d: d.to_csv(index=False).encode()),
        ("upload-excel", "xlsx", xlsx),
        ("upload-parquet", "parquet", parquet),
        ("upload-json", "json", lambda d: d.to_json(orient="records").encode()),
    ):
        r = _upload(hosted, f"l{ext}", dump(long), kind, ext)
        assert (r.status_code, r.json()["code"]) == (402, "dataset_rows_limit"), (kind, r.text)
        r = _upload(hosted, f"w{ext}", dump(wide), kind, ext)
        assert (r.status_code, r.json()["code"]) == (402, "dataset_columns_limit"), (kind, r.text)


def test_stored_size_counts_after_conversion(hosted: World, monkeypatch) -> None:
    import pandas as pd

    buf = io.BytesIO()
    pd.DataFrame({"a": ["x" * 200] * 2000}).to_parquet(buf)
    assert len(buf.getvalue()) < 20_000  # compresses well; the CSV is 400 KB
    _set_limits(monkeypatch, max_dataset_bytes=50_000)
    r = _upload(hosted, "p", buf.getvalue(), "upload-parquet", "parquet")
    assert r.status_code == 402 and r.json()["detail"]["limit"] == "dataset_size"


def test_sparse_files_are_refused_before_they_expand(world: World, monkeypatch) -> None:
    """Server-wide shape limits hold on a self-hosted server too."""
    import openpyxl

    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_UPLOAD_MAX_COLUMNS", "100")
    monkeypatch.setenv("PYCARET_UPLOAD_MAX_CELLS", "10000")
    get_settings.cache_clear()
    header = ",".join(f"c{i}" for i in range(101)).encode()
    r = _upload(world, "wide", header + b"\n" + b",".join([b"1"] * 101))
    assert (r.status_code, r.json()["code"]) == (413, "upload_too_many_columns"), r.text
    quoted = ('"' + "," * 200 + '",b\n1,2\n').encode()  # one column whose name has commas
    assert _upload(world, "quoted", quoted).status_code == 201
    records = json.dumps([{f"k{i}": 1} for i in range(60)]).encode()  # 60 x 60 objects
    r = _upload(world, "sparse", records, "upload-json", "json")
    assert (r.status_code, r.json()["code"]) == (413, "upload_too_many_cells"), r.text
    book = openpyxl.Workbook()
    book.active["A1"], book.active["A2"], book.active.cell(500, 60).value = "a", 1, 1
    buf = io.BytesIO()
    book.save(buf)
    r = _upload(world, "far", buf.getvalue(), "upload-excel", "xlsx")
    assert (r.status_code, r.json()["code"]) == (413, "upload_too_many_cells"), r.text

    from pycaret_server.batch_predictions import BatchError, read_frame

    with pytest.raises(BatchError):
        read_frame(buf.getvalue(), "excel")


def test_inline_rows_are_bounded_on_hosted(hosted: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_INLINE_DATA_MAX_CELLS", "100")
    get_settings.cache_clear()
    rows = [{f"k{i}": 1, "y": i % 2} for i in range(20)]  # sparse: 20 x 21 cells
    r = _run(hosted, sklearn_dataset=None, data_inline=rows, target="y")
    assert (r.status_code, r.json()["code"]) == (413, "inline_data_too_large"), r.text


def test_prediction_log_bytes_per_day(hosted: World, monkeypatch) -> None:
    from pycaret_server.api.deployments import _log_sample
    from pycaret_server.billing.account_limits import require_log_bytes

    from types import SimpleNamespace

    _set_limits(monkeypatch, max_log_bytes_per_day=100)
    dep = SimpleNamespace(id="no-such-deployment", workspace_id=hosted.ws)
    with _db() as db:
        assert _log_sample(db, dep, [{"a": 1}]) == [{"a": 1}]
        assert _log_sample(db, dep, [{"a": "x" * 200}]) is None  # served, not stored
        require_log_bytes(db, hosted.ws, 50)
        with pytest.raises(Exception) as err:
            require_log_bytes(db, hosted.ws, 60)
    assert err.value.code == "daily_log_limit_reached" and err.value.headers["Retry-After"]


# -------------------------------------------------------------- schedules


def test_schedule_frequency(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.account_limits import _shortest_gap

    assert _shortest_gap({"interval_seconds": 30}) == 30
    assert _shortest_gap({"cron": "* * * * *"}) == 60
    assert _shortest_gap({"cron": "0 */6 * * *"}) == 6 * 3600
    assert _shortest_gap({"cron": "0,5 3 * * *"}) == 300
    url = f"/api/v1/workspaces/{hosted.ws}/schedules"
    body = {"kind": "retrain", "target_id": hosted.experiment}
    for schedule in ({"interval_seconds": 60}, {"cron": "*/10 * * * *"}):
        r = hosted.client.post(url, json={**body, "schedule": schedule}, headers=hosted.h("admin"))
        assert (r.status_code, r.json()["code"]) == (402, "schedule_too_frequent"), r.text
    r = hosted.client.post(
        url, json={**body, "schedule": {"cron": "0 3 * * *"}}, headers=hosted.h("admin")
    )
    assert r.status_code == 201, r.text


# ---------------------------------------------------------- training time


def _busy(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        sum(range(500))


def test_limited_stops_a_busy_thread_and_is_silent_otherwise() -> None:
    with time_limit.limited(TrainingBudget(None)):
        pass
    with time_limit.limited(TrainingBudget(30, "trial", 30)):
        pass
    seen: list[TrainingTimeExceeded] = []
    t0 = time.monotonic()
    with pytest.raises(TrainingTimeExceeded) as err:
        with time_limit.limited(TrainingBudget(0.3, "trial", 900), seen.append):
            try:
                _busy(60)
            except Exception:  # noqa: BLE001 - engine code often does this
                pytest.fail("the timeout must not be an ordinary exception")
    assert time.monotonic() - t0 < 30
    assert seen == [err.value]
    assert "15 min" in str(err.value) and "fewer rows" in str(err.value)
    _busy(0.3)  # nothing is left pending for this thread
    # The block's own error wins when it comes first.
    with pytest.raises(ValueError):
        with time_limit.limited(TrainingBudget(30, "trial", 30)):
            raise ValueError("engine")


def test_limited_replaces_a_dedicated_worker_stuck_in_native_code(monkeypatch) -> None:
    exits: list[bool] = []
    monkeypatch.setattr(time_limit, "_hard_exit", lambda: exits.append(True))
    monkeypatch.setattr(time_limit, "_dedicated_worker", True)
    release = threading.Event()
    done: list[str] = []

    def stuck() -> None:
        try:
            with time_limit.limited(TrainingBudget(0.2, "trial", 60), grace=0.5):
                release.wait(20)  # one blocking call: no bytecode runs
        except TrainingTimeExceeded:
            done.append("timeout")

    t = threading.Thread(target=stuck)
    t.start()
    deadline = time.monotonic() + 15
    while not exits and time.monotonic() < deadline:
        time.sleep(0.05)
    release.set()
    t.join(15)
    assert exits and done == ["timeout"]


def test_failure_codes_of_the_time_limits() -> None:
    trial = f"TrainingTimeExceeded: {TrainingTimeExceeded('trial', 900)}"
    run = f"TrainingTimeExceeded: {TrainingTimeExceeded('run', 3600)}"
    assert classify_failure(trial) == ("failure_trial_time_limit", {"minutes": 15})
    assert classify_failure(run) == ("failure_run_time_limit", {"minutes": 60})


def test_budget_of_a_run_is_its_own_training_time(hosted: World, monkeypatch) -> None:
    from pycaret_server.billing.account_limits import training_budget
    from pycaret_server.db import Trial

    _set_limits(monkeypatch, max_trial_seconds=100, max_run_seconds=250)
    with _db() as db:
        assert training_budget(db, hosted.run).seconds == 100
        t = db.get(Trial, hosted.trial)
        t.duration_ms = 200_000.0
        db.commit()
        budget = training_budget(db, hosted.run)
        assert budget.seconds == 50 and budget.scope == "run"
        t.duration_ms = 250_000.0
        db.commit()
        with pytest.raises(TrainingTimeExceeded, match="250|4 min"):
            training_budget(db, hosted.run)
        # A tune / blend on a finished run only has the per-model limit.
        assert training_budget(db, hosted.run, whole_run=False).seconds == 100


def test_a_trial_over_its_time_fails_with_the_code_and_the_run_moves_on(
    hosted: World, monkeypatch
) -> None:
    from pycaret_server.db import Job, Run, Trial
    from pycaret_server.runs import orchestrator

    monkeypatch.setattr(
        orchestrator,
        "_training_budget",
        lambda run_id, whole_run=True: TrainingBudget(0.4, "trial", 900),
    )
    monkeypatch.setattr(orchestrator, "_fit_experiment_from_payload", lambda *a, **k: _busy(90))
    r = _run(hosted)
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    with _db() as db:
        job_id = db.query(Job).filter(Job.run_id == run_id).one().id
    t0 = time.monotonic()
    orchestrator.execute_trial_job(job_id)
    assert time.monotonic() - t0 < 60
    with _db() as db:
        trial = db.query(Trial).filter(Trial.run_id == run_id).one()
        assert trial.status == "failed" and trial.duration_ms > 0
        assert classify_failure(trial.error)[0] == "failure_trial_time_limit"
        assert db.get(Run, run_id).status == "failed"
    # The run's budget is gone: the next trial is not even started.
    monkeypatch.undo()


# -------------------------------------------------------------- run params


def _check(**kw):
    from pycaret_server.runs.dispatch import _COMPARE_ONLY_KEYS

    base = {
        "task": "classification",
        "plan": "create",
        "model_id": "lr",
        "plan_params": {},
        "setup_params": {},
        "dispatch_keys": _COMPARE_ONLY_KEYS,
    }
    return check_run_params(**{**base, **kw})


def test_run_parameters_that_reach_files_or_hosts_are_refused() -> None:
    for name in (
        "train_dir",
        "output_borders",
        "input_borders",
        "snapshot_file",
        "forcedsplits_filename",
        "machines",
        "local_listen_port",
        "init_model",
        "callbacks",
        "memory",
    ):
        assert reaches_outside(name), name
        with pytest.raises(Exception) as err:
            _check(plan_params={name: "x"})
        assert err.value.code == "run_param_not_allowed"
        with pytest.raises(Exception) as err:
            _check(plan="compare", plan_params={"model_params": {"lr": {name: "x"}}})
        assert err.value.code == "run_param_not_allowed"
    for name in ("importance_type", "border_count", "fit_path", "n_estimators", "C"):
        assert not reaches_outside(name), name
    for bad in (
        {"plan_params": {"fit_kwargs": {"init_model": "/etc/passwd"}}},
        {"plan_params": {"not_a_parameter": 1}},
        {"setup_params": {"_pipeline_spec_steps": []}},
        {"setup_params": {"logger": "x"}},
        {"plan_params": {"variants": [{"custom_preprocessing": "x"}]}},
    ):
        with pytest.raises(Exception) as err:
            _check(**bad)
        assert err.value.code == "run_param_not_allowed", bad


def test_ordinary_run_parameters_pass_and_n_jobs_is_clamped() -> None:
    import os

    out = _check(
        plan_params={"C": 0.5, "fold": 3, "verbose": False, "fit_kwargs": {}, "n_jobs": 10_000},
        setup_params={"_date_column": "d", "fold": 3},
    )
    assert out == {"C": 0.5, "fold": 3, "verbose": False, "n_jobs": os.cpu_count()}
    out = _check(plan="compare", plan_params={"include": ["lr"], "sort": "AUC", "n_jobs": -1})
    assert out == {"include": ["lr"], "sort": "AUC", "n_jobs": -1}


def test_dispatch_refuses_them_for_every_caller(world: World) -> None:
    r = _run(world, plan_params={"train_dir": "/data"})
    assert r.status_code == 422 and r.json()["code"] == "run_param_not_allowed"
    assert r.json()["params"] == {"name": "train_dir"}


def test_migration_chain(tmp_path, monkeypatch) -> None:
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server

    root = Path(pycaret_server.__file__).resolve().parent
    cfg = Config()
    cfg.set_main_option("script_location", str(root / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert "f2a6d8c4b1e9" in {s.revision for s in script.walk_revisions()}
    assert add_user is not None
