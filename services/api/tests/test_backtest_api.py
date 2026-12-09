"""Check a model on new data: the job over the API (trial and deployment), errors, retrain."""

from __future__ import annotations

import io
import time

import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled
from test_model_report import _frame, _setup


def _new_data(task: str = "classification", n: int = 300, seed: int = 7) -> pd.DataFrame:
    """Rows from the same process as the model's training data, other draws."""
    rng = np.random.RandomState(seed)
    a, b = rng.normal(size=n), rng.normal(size=n)
    seg = rng.choice(["north", "south", "east"], size=n)
    if task == "classification":
        y = np.where(a + 0.3 * b + rng.normal(scale=0.8, size=n) > 0, "yes", "no")
    else:
        y = 10 * a + 2 * b + rng.normal(scale=2, size=n)
    return pd.DataFrame({"a": a, "b": b, "seg": seg, "y": y})


def _upload(w: World, df: pd.DataFrame, name: str) -> str:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload",
        headers=w.h("admin"),
        files={"file": (f"{name}.csv", buf.getvalue(), "text/csv")},
        data={"name": name},
    )
    assert r.status_code < 300, r.text
    return r.json()["id"]


def _trial_url(w: World, tail: str = "") -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/backtests{tail}"


def _wait(w: World, job_id: str, who: str = "admin") -> dict:
    deadline = time.time() + scaled(120)
    while time.time() < deadline:
        job = w.client.get(f"/api/v1/backtests/{job_id}", headers=w.h(who)).json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.3)
    raise AssertionError("the check did not finish")


def _check(w: World, df: pd.DataFrame, name: str, who: str = "editor", **body) -> dict:
    ds = _upload(w, df, name)
    r = w.client.post(_trial_url(w), json={"data_source_id": ds, **body}, headers=w.h(who))
    assert r.status_code == 202, r.text
    return _wait(w, r.json()["id"])


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    _setup(w, "classification")
    return w


def test_a_check_puts_new_numbers_next_to_the_original_ones(world: World) -> None:
    job = _check(world, _new_data(), "fresh")
    assert job["status"] == "succeeded", job.get("error")
    res = job["result"]
    assert res["task"] == "classification" and res["target"] == "y"
    by = {m["name"]: m for m in res["metrics"]}
    assert by["AUC"]["original"] == 0.9 and by["Accuracy"]["original"] == 0.83
    assert 0.5 < by["AUC"]["new"] <= 1 and by["PR-AUC"]["original"] is None
    assert res["data"]["rows_scored"] == 300 and res["data"]["small"] is False
    v = res["verdict"]
    assert v["status"] in ("better", "as_good") and v["metric"] in by
    assert v["threshold"] is not None and v["margin_pct"] == 5.0
    # No saved decision: the business view says so instead of inventing a rule.
    assert res["business"] == {"available": False, "reason": "no_decision_rule"}
    assert res["drift"]["status"] in ("not_enough_rows", "none", "mild", "moderate", "severe")
    assert job["created_by"] == world.ids["editor"]
    # A viewer reads it; the list has it without the whole result.
    assert world.client.get(f"/api/v1/backtests/{job['id']}", headers=world.h("viewer")).status_code == 200
    listed = world.client.get(_trial_url(world), headers=world.h("viewer")).json()
    assert listed[0]["id"] == job["id"] and "result" not in listed[0]
    assert listed[0]["summary"]["verdict"] == v["status"]


def test_a_model_that_fell_behind_is_called_worse_with_its_threshold(world: World) -> None:
    df = _new_data()
    df["y"] = np.where(df["y"] == "yes", "no", "yes")  # the world flipped
    res = _check(world, df, "flipped")["result"]
    v = res["verdict"]
    assert v["status"] == "worse", v
    assert v["new"] < v["original"] and v["threshold"] < v["original"]


def test_the_business_view_follows_the_saved_decision(world: World) -> None:
    values = {"cases": 1000, "value": 100, "act_cost": 5, "miss_cost": 10, "tn_value": 0, "success_pct": 100}
    put = world.client.put(
        f"/api/v1/runs/{world.run}/trials/{world.trial}/decision",
        json={"currency": "EUR", "values": values, "threshold": 0.5},
        headers=world.h("editor"),
    )
    assert put.status_code == 200, put.text
    res = _check(world, _new_data(), "with-decision")["result"]
    b = res["business"]
    assert b["available"] and b["source"] == "saved_decision"
    assert b["positive_class"] == "yes" and b["threshold"] == 0.5
    assert b["acted"] == b["right"] + b["wrong"] and b["rows"] == 300
    assert b["real_positives"] == b["caught"] + b["missed"]
    assert 0 <= b["right_share"] <= 1 and b["original"]["right_share"] is not None
    assert b["money"]["currency"] == "EUR" and b["money"]["net"] is not None


def test_a_small_file_is_scored_but_says_how_many_rows_are_needed(world: World) -> None:
    res = _check(world, _new_data(n=12), "tiny")["result"]
    assert res["data"]["small"] is True and res["data"]["needed"] >= 30
    assert res["verdict"]["status"] == "unclear" and res["verdict"]["reason"] == "too_few_rows"
    w = next(w for w in res["warnings"] if w["code"] == "small_file")
    assert w["params"]["rows"] == 12 and w["params"]["needed"] >= 30


def test_extra_columns_are_ignored_and_listed(world: World) -> None:
    df = _new_data()
    df["customer_id"] = range(len(df))
    res = _check(world, df, "extra")["result"]
    assert res["data"]["ignored_columns"] == ["customer_id"]
    assert any(w["code"] == "extra_columns_ignored" for w in res["warnings"])


def test_rows_without_an_outcome_are_left_out_and_counted(world: World) -> None:
    df = _new_data()
    df.loc[:19, "y"] = None
    res = _check(world, df, "gaps")["result"]
    assert res["data"]["rows_scored"] == 280 and res["data"]["rows_without_outcome"] == 20


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda d: d.drop(columns=["y"]), "backtest_target_missing"),
        (lambda d: d.drop(columns=["a"]), "backtest_missing_columns"),
        (lambda d: d.assign(y=None), "backtest_target_empty"),
    ],
)
def test_bad_files_are_refused_with_a_coded_error(world: World, change, code) -> None:
    job = _check(world, change(_new_data()), f"bad-{code}")
    assert job["status"] == "failed"
    assert job["error"]["code"] == code
    assert job.get("result") is None


def test_missing_columns_are_listed(world: World) -> None:
    job = _check(world, _new_data().drop(columns=["a", "seg"]), "two-missing")
    err = job["error"]
    assert err["code"] == "backtest_missing_columns"
    assert set(err["params"]["columns"]) == {"a", "seg"} and err["params"]["count"] == 2


def test_target_can_be_named_in_the_request(world: World) -> None:
    df = _new_data().rename(columns={"y": "outcome"})
    res = _check(world, df, "renamed", target="outcome")["result"]
    assert res["target"] == "outcome" and res["data"]["rows_scored"] == 300


def test_access_and_unknown_ids(world: World) -> None:
    ds = _upload(world, _new_data(), "perm")
    body = {"data_source_id": ds}
    assert world.client.post(_trial_url(world), json=body, headers=world.h("viewer")).status_code == 403
    assert world.client.post(_trial_url(world), json=body, headers=world.h("outsider")).status_code in (403, 404)
    assert world.client.post(_trial_url(world), json=body).status_code == 401
    assert world.client.post(_trial_url(world), json={"data_source_id": ds, "x": 1}, headers=world.h("editor")).status_code == 422
    other = world.client.post(_trial_url(world), json={"data_source_id": "nope"}, headers=world.h("editor"))
    assert other.status_code == 404 and other.json()["code"] == "data_source_not_found"
    gone = world.client.get("/api/v1/backtests/does-not-exist", headers=world.h("viewer"))
    assert gone.status_code == 404 and gone.json()["code"] == "backtest_not_found"
    job = _check(world, _new_data(), "mine")
    assert world.client.get(f"/api/v1/backtests/{job['id']}", headers=world.h("outsider")).status_code in (403, 404)
    limits = world.client.get("/api/v1/backtests/limits", headers=world.h("viewer")).json()
    assert limits["min_rows"]["classification"] == 30 and "time_series" in limits["tasks"]


def test_one_check_runs_at_a_time_per_workspace(world: World) -> None:
    from pycaret_server.backtest import service
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        service.new_job(db, {"workspace_id": world.ws, "progress": {"phase": "queued"}})
    ds = _upload(world, _new_data(), "busy")
    r = world.client.post(_trial_url(world), json={"data_source_id": ds}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "backtest_already_running"


def test_retrain_previews_then_starts_a_run_once(world: World, monkeypatch) -> None:
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Run, world.run).pipeline_spec_id = world.spec
        db.commit()
    started: list[dict] = []

    class _Resp:
        id = "run-from-backtest"

    def fake_execute(spec_id, payload, user, db, request):  # noqa: ARG001
        started.append({"spec": spec_id, "ds": payload.data_source_id})
        return _Resp()

    monkeypatch.setattr("pycaret_server.api.pipeline_specs.execute_pipeline_spec", fake_execute)
    job = _check(world, _new_data(), "retrain-data")
    url = f"/api/v1/backtests/{job['id']}/retrain"
    # A viewer may read the check but not retrain from it.
    assert world.client.post(url, json={"confirm": True}, headers=world.h("viewer")).status_code == 403
    only = {"mode": "new_only"}
    prev = world.client.post(url, json=only, headers=world.h("editor")).json()
    assert prev["status"] == "preview" and prev["pipeline_spec_id"] == world.spec
    assert prev["promotes_automatically"] is False and prev["rows"] == 300 and not started
    assert prev["mode"] == "new_only" and prev["rows_new"] == 300
    done = world.client.post(url, json={**only, "confirm": True}, headers=world.h("editor"))
    assert done.status_code == 200, done.text
    assert done.json()["run_id"] == "run-from-backtest" and started == [
        {"spec": world.spec, "ds": job["data_source_id"]}
    ]
    again = world.client.post(url, json={**only, "confirm": True}, headers=world.h("editor"))
    assert again.status_code == 409 and again.json()["code"] == "backtest_retrain_already_started"
    assert world.client.get(f"/api/v1/backtests/{job['id']}", headers=world.h("viewer")).json()["retrain"]["run_id"] == "run-from-backtest"


def test_retrain_combines_the_original_data_with_the_new_rows_by_default(world: World, monkeypatch) -> None:
    from pycaret_server.backtest import service
    from pycaret_server.db import DataSource, Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Run, world.run).pipeline_spec_id = world.spec
        db.commit()
    new = _new_data()
    buf = io.StringIO()
    new.to_csv(buf, index=False)
    echoed = pd.read_csv(io.StringIO(buf.getvalue())).head(10)  # 10 rows that are already known
    original = pd.concat([_new_data(n=100, seed=3), echoed], ignore_index=True)
    monkeypatch.setattr(service, "original_training_frame", lambda _s, _r: original)
    started: list[str] = []

    class _Resp:
        id = "run-combined"

    def fake_execute(spec_id, payload, user, db, request):  # noqa: ARG001
        started.append(payload.data_source_id)
        return _Resp()

    monkeypatch.setattr("pycaret_server.api.pipeline_specs.execute_pipeline_spec", fake_execute)
    job = _check(world, new, "combine-me")
    url = f"/api/v1/backtests/{job['id']}/retrain"
    prev = world.client.post(url, json={}, headers=world.h("editor")).json()
    assert prev["mode"] == "combined" and prev["rows_original"] == 110 and prev["rows_new"] == 300
    assert prev["duplicates_removed"] == 10 and prev["rows_combined"] == 400 and prev["rows"] == 400
    assert not started
    done = world.client.post(url, json={"confirm": True}, headers=world.h("editor"))
    assert done.status_code == 200, done.text
    assert started and started[0] != job["data_source_id"]
    with sess_mod.session_factory() as db:
        assert db.get(DataSource, started[0]).config["rows"] == 400
    assert done.json()["data_source_id"] == started[0]


def test_retrain_says_so_when_the_original_data_is_gone(world: World, monkeypatch) -> None:
    from pycaret_server.backtest import service
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Run, world.run).pipeline_spec_id = world.spec
        db.commit()
    monkeypatch.setattr(service, "original_training_frame", lambda _s, _r: None)
    job = _check(world, _new_data(), "no-original")
    r = world.client.post(f"/api/v1/backtests/{job['id']}/retrain", json={}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "backtest_retrain_original_unavailable"


def test_preflight_says_what_is_wrong_before_anything_starts(world: World) -> None:
    url = _trial_url(world, "/preflight")

    def pre(df, name, who="editor", **extra):
        ds = _upload(world, df, name)
        r = world.client.post(url, json={"data_source_id": ds, **extra}, headers=world.h(who))
        assert r.status_code == 200, r.text
        return r.json()

    good = pre(_new_data(), "pf-good")
    assert good["ok"] is True and good["rows"] == 300 and good["errors"] == [] and good["small"] is False
    extra = _new_data().assign(customer_id=1)
    assert pre(extra, "pf-extra")["extra_columns"] == ["customer_id"]
    miss = pre(_new_data().drop(columns=["a", "seg"]), "pf-miss")
    assert miss["ok"] is False and set(miss["missing_columns"]) == {"a", "seg"}
    assert miss["errors"][0]["code"] == "backtest_missing_columns" and miss["errors"][0]["params"]["count"] == 2
    no_y = pre(_new_data().drop(columns=["y"]), "pf-noy")
    assert no_y["errors"][0] == {"code": "backtest_target_missing", "params": {"target": "y"}}
    assert pre(_new_data().assign(y=None), "pf-empty")["errors"][0]["code"] == "backtest_target_empty"
    tiny = pre(_new_data(n=12), "pf-tiny")
    assert tiny["ok"] is True and tiny["small"] is True and tiny["needed"] >= 30
    assert tiny["warnings"][0]["code"] == "small_file" and tiny["warnings"][0]["params"]["rows"] == 12
    assert pre(_new_data().rename(columns={"y": "outcome"}), "pf-named", target="outcome")["ok"] is True
    ds = _upload(world, _new_data(), "pf-perm")
    assert world.client.post(url, json={"data_source_id": ds}, headers=world.h("viewer")).status_code == 403
    assert world.client.post(url, json={"data_source_id": "nope"}, headers=world.h("editor")).status_code == 404
    # Nothing was started by any of it.
    assert world.client.get(_trial_url(world), headers=world.h("viewer")).json() == []


def test_retrain_needs_a_recipe_and_a_finished_check(world: World) -> None:
    job = _check(world, _new_data(), "no-recipe")
    r = world.client.post(f"/api/v1/backtests/{job['id']}/retrain", json={}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "backtest_retrain_no_recipe"
    failed = _check(world, _new_data().drop(columns=["y"]), "no-y")
    r = world.client.post(f"/api/v1/backtests/{failed['id']}/retrain", json={}, headers=world.h("editor"))
    assert r.status_code == 409 and r.json()["code"] == "backtest_not_finished"


def test_a_deployment_is_checked_at_its_action_rule(world: World) -> None:
    from pycaret_server.db import Deployment, Pipeline, Trial
    from pycaret_server.db import session as sess_mod

    values = {"cases": 1000, "value": 100, "act_cost": 5, "miss_cost": 10, "tn_value": 0, "success_pct": 100}
    world.client.put(
        _trial_url(world).replace("/backtests", "/decision"),
        json={"currency": "EUR", "values": values, "threshold": 0.7},
        headers=world.h("editor"),
    )
    with sess_mod.session_factory() as db:
        t = db.get(Trial, world.trial)
        pipe = Pipeline(
            workspace_id=world.ws,
            name="bt",
            stored_path=t.stored_path,
            origin_run_id=world.run,
            created_by=world.ids["admin"],
        )
        db.add(pipe)
        db.flush()
        t.fitted_pipeline_id = pipe.id
        dep = Deployment(
            workspace_id=world.ws,
            pipeline_id=pipe.id,
            run_id=world.run,
            trial_id=world.trial,
            endpoint_slug="bt-dep",
            status="active",
            auth_mode="workspace",
            created_by=world.ids["admin"],
        )
        db.add(dep)
        db.commit()
        dep_id = dep.id
    turn_on = world.client.put(
        f"/api/v1/deployments/{dep_id}/decision", json={"enabled": True}, headers=world.h("editor")
    )
    assert turn_on.status_code == 200, turn_on.text
    ds = _upload(world, _new_data(), "dep-data")
    url = "/api/v1/deployments/bt-dep/backtests"
    denied = world.client.post(url, json={"data_source_id": ds}, headers=world.h("wsviewer"))
    assert denied.status_code == 403
    r = world.client.post(url, json={"data_source_id": ds}, headers=world.h("editor"))
    assert r.status_code == 202, r.text
    job = _wait(world, r.json()["id"])
    assert job["status"] == "succeeded", job.get("error")
    res = job["result"]
    assert res["subject"]["kind"] == "deployment" and res["subject"]["deployment_id"] == dep_id
    assert res["business"]["source"] == "deployment_rule" and res["business"]["threshold"] == 0.7
    assert {m["name"]: m["original"] for m in res["metrics"]}["AUC"] == 0.9
    listed = world.client.get(url, headers=world.h("wsviewer")).json()
    assert [j["id"] for j in listed] == [job["id"]]


def test_a_regression_model_is_checked_on_its_error_metrics(client) -> None:  # noqa: F811
    w = make_world(client)
    _setup(w, "regression")
    res = _check(w, _new_data("regression"), "reg")["result"]
    by = {m["name"]: m for m in res["metrics"]}
    assert by["MAE"]["original"] == 1.6 and by["MAE"]["new"] is not None
    assert by["MAE"]["higher_is_better"] is False and by["R2"]["higher_is_better"] is True
    assert res["business"] is None and res["baseline"]["metric"] == "MAE"
    assert res["verdict"]["status"] in ("better", "as_good", "worse")


def test_a_forecast_is_scored_against_the_actuals_that_arrived_later(client) -> None:  # noqa: F811
    pytest.importorskip("sktime")
    import cloudpickle
    from sktime.forecasting.naive import NaiveForecaster

    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    w = make_world(client)
    dates = pd.date_range("2020-01-01", periods=48, freq="MS")
    y = pd.Series(100 + 2.0 * np.arange(60), dtype=float)
    train = pd.DataFrame({"ds": dates.strftime("%Y-%m-%d"), "y": y[:48].to_numpy()})
    model = NaiveForecaster(strategy="last")
    model.fit(pd.Series(y[:42].to_numpy(), index=pd.period_range("2020-01", periods=42, freq="M")))
    stored = get_object_store().put_bytes("t/forecast.pkl", cloudpickle.dumps(model))
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": "time_series",
            "target": "y",
            "setup_params": {"fh": 6, "fold": 3},
            "data_inline": train.to_dict(orient="records"),
            "data_inline_rows": len(train),
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.metrics = stored, {"MASE": 1.0, "MAE": 5.0, "RMSE": 6.0}
        db.commit()
    later = pd.date_range("2024-01-01", periods=12, freq="MS")
    new = pd.DataFrame({"ds": later.strftime("%Y-%m-%d"), "y": y[48:].to_numpy()})
    old = train.tail(3)  # rows the model already knew are ignored, and counted
    job = _check(w, pd.concat([old, new], ignore_index=True), "later")
    assert job["status"] == "succeeded", job.get("error")
    res = job["result"]
    assert res["task"] == "time_series" and res["data"]["rows_scored"] == 12
    by = {m["name"]: m for m in res["metrics"]}
    assert by["MASE"]["original"] == 1.0 and by["MASE"]["new"] > 0
    assert len(res["series"]) == 12 and res["series"][0]["actual"] == y[48]
    assert any(x["code"] == "rows_not_after_cutoff" and x["params"]["count"] == 3 for x in res["warnings"])
    # A file that only repeats known dates has nothing to score.
    nothing = _check(w, train.tail(5), "known")
    assert nothing["status"] == "failed" and nothing["error"]["code"] == "backtest_ts_no_new_rows"
