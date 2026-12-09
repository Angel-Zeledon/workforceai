"""Out-of-time validation through the API (audit finding H1).

Data with a date is used on the next period, so the Studio offers (and checks)
``validation: {fold_strategy: "time_holdout", time_column}``: the newest rows
become the test. Every reader that scores a saved model on "its holdout"
(impact, decision, charts, cohorts, report) cuts the same newest rows, and the
preflight suggests the split when a dated dataset is evaluated at random.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from test_fold_groups_api import _project, client  # noqa: F401 — shared fixture

from pycaret_server.api.cv_settings import (
    check_group_settings,
    validate_validation_block,
    validation_setup_params,
)
from pycaret_server.errors import ApiError
from pycaret_server.runs.holdout import holdout_period, holdout_split, split_settings
from pycaret_server.runs.run_preflight import run_preflight

TIMED = {"fold": 3, "fold_strategy": "time_holdout", "time_column": "invoice_date"}


def _frame(n: int = 160, seed: int = 4) -> pd.DataFrame:
    """Invoices over ``n`` days (shuffled) whose late-payment rate rises over time."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="D")
    amount = rng.normal(100, 30, size=n)
    trend = np.linspace(-1, 1, n)
    late = (0.01 * (amount - 100) + trend + rng.normal(scale=0.6, size=n) > 0).astype(int)
    df = pd.DataFrame(
        {
            "invoice_date": dates.strftime("%Y-%m-%d"),
            "amount": amount,
            "segment": rng.choice(["a", "b", "c"], size=n),
            "target": late,
        }
    )
    return df.sample(frac=1.0, random_state=seed).reset_index(drop=True)


# ------------------------------------------------------------------ settings


@pytest.mark.parametrize(
    ("task", "block", "code"),
    [
        ("classification", {"fold_strategy": "time_holdout"}, "cv_time_holdout_needs_column"),
        (
            "regression",
            {"fold_strategy": "kfold", "time_column": "invoice_date"},
            "cv_time_column_ignored",
        ),
        (
            "classification",
            {**TIMED, "fold_groups": "segment"},
            "cv_time_holdout_no_groups",
        ),
        ("classification", {**TIMED, "time_column": ""}, "cv_time_holdout_needs_column"),
    ],
)
def test_bad_time_settings_are_coded_422s(task, block, code):
    with pytest.raises(ApiError) as err:
        validate_validation_block(task, block)
    assert err.value.code == code


def test_time_settings_pass_and_ride_on_setup_params():
    validate_validation_block("classification", TIMED)
    validate_validation_block("regression", TIMED)
    out = validation_setup_params("classification", {"validation": TIMED})
    assert out == TIMED


def test_time_column_is_checked_against_target_and_dataset():
    with pytest.raises(ApiError) as err:
        check_group_settings(
            "classification", {**TIMED, "time_column": "target"}, where="v", target="target"
        )
    assert err.value.code == "cv_time_column_is_target"
    with pytest.raises(ApiError) as err:
        check_group_settings("classification", TIMED, where="v", columns=["amount", "target"])
    assert err.value.code == "cv_time_column_missing"


def test_time_series_cannot_use_time_holdout():
    with pytest.raises(ApiError):
        validate_validation_block("time_series", TIMED)
    with pytest.raises(ApiError) as err:
        check_group_settings("clustering", TIMED, where="setup_params")
    assert err.value.code == "cv_time_holdout_task"


# ------------------------------------------------------------- holdout helper


def test_holdout_helper_cuts_the_newest_rows():
    df = _frame()
    snap = {"setup_params": {**TIMED, "train_size": 0.75}}
    X_train, X_test, _, y_test, period = holdout_split(df, "target", "classification", snap)
    assert (
        pd.to_datetime(X_test["invoice_date"]).min() > pd.to_datetime(X_train["invoice_date"]).max()
    )
    assert len(X_test) == 40 and len(y_test) == 40
    assert period["test_to"] == "2025-06-09"
    assert holdout_period(snap, df) == period


def test_random_holdout_uses_the_runs_own_seed():
    """The seed and share live under setup_params; the old readers looked at the top level."""
    from sklearn.model_selection import train_test_split

    df = _frame()
    snap = {"setup_params": {"session_id": 123, "train_size": 0.6}}
    assert split_settings(snap)["seed"] == 123
    _, X_test, _, _, period = holdout_split(df, "target", "classification", snap)
    _, expected, _, _ = train_test_split(
        df.drop(columns=["target"]),
        df["target"],
        train_size=0.6,
        random_state=123,
        stratify=df["target"],
    )
    assert period is None
    assert sorted(X_test.index) == sorted(expected.index)


# ------------------------------------------------------------------ preflight


def _codes(df, setup=None, steps=None):
    found = run_preflight(
        df,
        task="classification",
        target="target",
        selection={"models": [{"id": "lr"}]},
        setup_params=setup or {},
        steps=steps,
    )
    return {i.code: i for i in found}


def test_dated_data_on_a_random_split_gets_the_suggestion():
    issues = _codes(_frame())
    hint = issues["cv_dates_random_split"]
    assert hint.severity == "warning"
    assert hint.params == {"column": "invoice_date"}
    assert hint.fixes == [{"action": "set_time_holdout", "params": {"column": "invoice_date"}}]


def test_no_suggestion_without_dates_or_once_dropped():
    df = _frame().drop(columns=["invoice_date"])
    assert "cv_dates_random_split" not in _codes(df)
    dropped = [{"id": "s1", "type": "drop_columns", "columns": ["invoice_date"], "params": {}}]
    assert "cv_dates_random_split" not in _codes(_frame(), steps=dropped)


def test_time_holdout_reports_the_tested_period():
    issues = _codes(_frame(), setup=TIMED)
    assert "cv_dates_random_split" not in issues
    note = issues["cv_time_holdout_period"]
    assert note.params["column"] == "invoice_date"
    assert note.params["test_to"] == "2025-06-09"


def test_unreadable_date_column_blocks_with_a_fix():
    df = _frame()
    df["invoice_date"] = "unknown"
    issue = _codes(df, setup=TIMED)["cv_time_column_unreadable"]
    assert issue.severity == "block"
    assert issue.fixes == [{"action": "clear_time_holdout", "params": {}}]


# ---------------------------------------------------------------- end to end


def test_execute_trains_on_the_past_and_impact_says_which_dates(client):  # noqa: F811
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    headers, pid = _project(client)
    r = client.post(
        f"/api/v1/projects/{pid}/pipeline-specs",
        json={
            "name": "late payments",
            "task": "classification",
            "target_column": "target",
            "steps": [],
            "model_selection": {
                "models": [{"id": "lr", "mode": "auto", "params": {}}],
                "validation": TIMED,
            },
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    rows = _frame().to_dict(orient="records")
    r = client.post(
        f"/api/v1/pipeline-specs/{r.json()['id']}/execute",
        json={"data_inline": rows},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    get_orchestrator().wait_for(run_id, timeout=scaled(90))
    body = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
    assert body["status"] == "succeeded", body
    assert (body["snapshot"]["setup_params"] or {}).get("time_column") == "invoice_date"
    with sess_mod.session_factory() as db:
        from sqlalchemy import select

        trial = db.scalars(
            select(Trial).where(Trial.run_id == run_id, Trial.status == "succeeded")
        ).first()
        assert trial is not None
        trial_id = trial.id
    r = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}/impact", headers=headers)
    assert r.status_code == 200, r.text
    impact = r.json()
    assert impact["holdout_period"]["column"] == "invoice_date"
    assert impact["holdout_period"]["test_to"] == "2025-06-09"
    assert impact["rows_total"] == impact["holdout_period"]["test_rows"]


class _StubDb:
    """``db.get`` for one dataset, so the new-pipeline default is tested alone."""

    def __init__(self, columns, rows, workspace_id="ws"):
        from types import SimpleNamespace

        schema = {"columns": columns, "sample_rows": rows}
        self.dataset = SimpleNamespace(workspace_id=workspace_id, schema_json=schema)

    def get(self, _model, _id):
        return self.dataset


DATED_SCHEMA = (
    [{"name": "invoice_date"}, {"name": "amount", "dtype": "float64"}, {"name": "target"}],
    [{"invoice_date": f"2025-01-{d:02d}", "amount": 1.0, "target": "late"} for d in range(1, 9)],
)


def test_a_new_pipeline_on_dated_data_tests_on_the_newest_rows():
    """Owner decision: new pipelines with a date column start on the time split."""
    from pycaret_server.api.pipeline_specs import _new_pipeline_validation as default

    db = _StubDb(*DATED_SCHEMA)
    picked = default(db, {"mode": "single"}, "classification", "target", "d1", "ws")
    assert picked["validation"] == {"fold_strategy": "time_holdout", "time_column": "invoice_date"}
    assert picked["mode"] == "single"
    # A split the caller chose, another task, no target, no dates, another
    # workspace: left as it is.
    chosen = {"validation": {"fold": 5, "fold_strategy": "kfold"}}
    assert default(db, chosen, "regression", "target", "d1", "ws") == chosen
    assert default(db, {}, "time_series", "target", "d1", "ws") == {}
    assert default(db, {}, "classification", None, "d1", "ws") == {}
    assert default(db, {}, "classification", "target", "d1", "other") == {}
    undated = _StubDb([{"name": "amount", "dtype": "float64"}], [{"amount": 1.0}])
    assert default(undated, {}, "classification", "target", "d1", "ws") == {}
