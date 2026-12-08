"""Out-of-time validation: ``fold_strategy="time_holdout"`` + ``time_column``.

Business rows carry a date and the model is used on the next period, so the
holdout must be the most recent rows and every CV fold must be scored on rows
later than the ones it trained on. A random split mixes periods and scores a
model that only "remembers" the period too well.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.core.errors import ConfigurationError
from pycaret.core.time_split import holdout_split, order_key, time_holdout_cut
from sklearn.model_selection import TimeSeriesSplit


def _frame(task: str, n: int = 300, seed: int = 3) -> pd.DataFrame:
    """Daily rows, shuffled, whose relation to the target drifts over time."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2025-01-01", periods=n, freq="D")
    x = rng.normal(size=n)
    noise = rng.normal(scale=0.3, size=n)
    trend = np.linspace(0, 2, n)
    df = pd.DataFrame(
        {
            "invoice_date": dates.strftime("%Y-%m-%d"),
            "x": x,
            "z": rng.normal(size=n),
        }
    )
    signal = x + trend + noise
    df["target"] = (signal > 1).astype(int) if task == "classification" else signal
    return df.sample(frac=1.0, random_state=seed).reset_index(drop=True)


def _exp(task: str, **kwargs):
    from pycaret.tasks import ClassificationExperiment, RegressionExperiment

    cls = ClassificationExperiment if task == "classification" else RegressionExperiment
    params = {
        "target": "target",
        "session_id": 1,
        "n_jobs": 1,
        "fold": 3,
        "fold_strategy": "time_holdout",
        "time_column": "invoice_date",
    }
    params.update(kwargs)
    return cls(**params)


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_holdout_is_the_most_recent_period(task):
    df = _frame(task)
    exp = _exp(task).fit(df)
    train_dates = pd.to_datetime(exp.X_train["invoice_date"])
    test_dates = pd.to_datetime(exp.X_test["invoice_date"])
    assert train_dates.max() < test_dates.min()
    # About 30 % of the rows, the default train_size of 0.7.
    assert abs(len(exp.X_test) - 90) <= 1
    period = exp._fit_state["time_holdout"]
    assert period["column"] == "invoice_date"
    assert period["test_from"] == test_dates.min().date().isoformat()
    assert period["test_to"] == "2025-10-27"
    assert period["train_rows"] == len(exp.X_train)


def test_training_rows_are_in_time_order_and_folds_look_forward():
    df = _frame("classification")
    exp = _exp("classification").fit(df)
    dates = pd.to_datetime(exp.X_train["invoice_date"]).to_numpy()
    assert (np.diff(dates).astype(int) >= 0).all()
    cv = exp._fit_state["fold_generator"]
    assert isinstance(cv, TimeSeriesSplit)
    for tr, va in cv.split(exp.X_train):
        assert dates[tr].max() < dates[va].min()


def test_random_split_mixes_periods_time_split_does_not():
    """The wrong premise this fixes: with a random split the test rows come from every month."""
    from pycaret.tasks import ClassificationExperiment

    df = _frame("classification")
    rnd = ClassificationExperiment(target="target", session_id=1, n_jobs=1, fold=3).fit(df)
    rnd_test = pd.to_datetime(rnd.X_test["invoice_date"])
    rnd_train = pd.to_datetime(rnd.X_train["invoice_date"])
    assert rnd_test.min() < rnd_train.max()  # the holdout overlaps the training period
    timed = _exp("classification").fit(df)
    assert (
        pd.to_datetime(timed.X_test["invoice_date"]).min()
        > pd.to_datetime(timed.X_train["invoice_date"]).max()
    )


def test_a_day_is_never_split_between_train_and_test():
    dates = ["2025-01-01"] * 4 + ["2025-01-02"] * 4 + ["2025-01-03"] * 4
    cut = time_holdout_cut(pd.Series(dates), 0.7, column="d")
    train_days = {dates[i] for i in cut.train_positions}
    test_days = {dates[i] for i in cut.test_positions}
    assert not train_days & test_days
    assert test_days == {"2025-01-03"}


def test_rows_without_a_date_go_to_training():
    values = pd.Series(["2025-01-01", None, "2025-01-02", "n/a", "2025-01-03", "2025-01-04"])
    cut = time_holdout_cut(values, 0.5, column="d")
    assert set(cut.test_positions) <= {0, 2, 4, 5}
    assert {1, 3} <= set(cut.train_positions)
    assert cut.to_dict()["rows_without_date"] == 2


def test_numbers_order_by_value():
    key = order_key(pd.Series([2024, 2026, 2025]))
    assert list(key) == [2024.0, 2026.0, 2025.0]
    cut = time_holdout_cut(pd.Series([2024, 2026, 2025, 2024]), 0.75, column="year")
    assert list(cut.test_positions) == [1]


@pytest.mark.parametrize(
    ("values", "code"),
    [
        (["a", "b", "c", "2025-01-01"], "cv_time_column_unreadable"),
        (["2025-01-01"] * 5, "cv_time_column_one_date"),
    ],
)
def test_unusable_date_columns_raise_coded_errors(values, code):
    with pytest.raises(ConfigurationError) as err:
        time_holdout_cut(pd.Series(values), 0.7, column="d")
    assert err.value.code == code


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"time_column": None}, "cv_time_holdout_needs_column"),
        ({"time_column": "missing"}, "cv_time_column_missing"),
        ({"time_column": "target"}, "cv_time_column_is_target"),
        ({"fold_groups": "z"}, "cv_time_holdout_no_groups"),
        ({"fold_strategy": "kfold"}, "cv_time_column_ignored"),
    ],
)
def test_invalid_time_settings_raise_coded_errors(kwargs, code):
    with pytest.raises(ConfigurationError) as err:
        _exp("regression", **kwargs).fit(_frame("regression"))
    assert err.value.code == code


def test_compare_tune_stack_and_calibrate_work_with_time_folds():
    exp = _exp("classification").fit(_frame("classification"))
    best = exp.compare_models(include=["lr", "dt"]).best
    assert exp.tune_model(best, n_iter=2).pipeline is not None
    lr = exp.create_model("lr").pipeline
    dt = exp.create_model("dt").pipeline
    assert exp.stack_models([lr, dt]).pipeline is not None
    assert exp.calibrate_model(lr).pipeline is not None
    preds = exp.predict_model(best)
    assert preds.metrics is not None


def test_server_style_split_matches_the_engine():
    """``holdout_split`` (used to score saved models) picks the engine's holdout rows."""
    df = _frame("regression")
    exp = _exp("regression").fit(df)
    X, y = df.drop(columns=["target"]), df["target"]
    _, X_test, _, _, period = holdout_split(
        X, y, classification=False, fold_strategy="time_holdout", time_column="invoice_date"
    )
    assert sorted(X_test.index) == sorted(exp.X_test.index)
    assert period == exp._fit_state["time_holdout"]


def test_time_series_task_refuses_time_holdout():
    from pycaret.tasks import TimeSeriesExperiment

    exp = TimeSeriesExperiment(fold_strategy="time_holdout")
    with pytest.raises(ConfigurationError) as err:
        exp._check_fold_strategy_for_time_series()
    assert err.value.code == "cv_strategy_not_for_ts"


@pytest.mark.parametrize("as_datetime", [False, True])
def test_the_date_feeds_the_model_as_parts_never_as_a_raw_value(as_datetime):
    """Owner decision: the date column becomes year / month / day / day-of-week."""
    df = _frame("classification")
    if as_datetime:
        df["invoice_date"] = pd.to_datetime(df["invoice_date"])
    exp = _exp("classification").fit(df)
    cols = list(exp._fit_state["X_train_transformed"].columns)
    assert "invoice_date" not in cols
    assert {"invoice_date_year", "invoice_date_month", "invoice_date_dayofweek"} <= set(cols)
    created = exp.create_model("lr", verbose=False)
    # A deployed pipeline gets raw rows and expands the date itself.
    pred = created.pipeline.predict(df.drop(columns=["target"]).head(5))
    assert len(pred) == 5


@pytest.mark.parametrize("task", ["clustering", "anomaly"])
def test_unsupervised_dates_are_parts_too(task):
    from pycaret.tasks import AnomalyExperiment, ClusteringExperiment

    df = _frame("regression").drop(columns=["target"])
    cls = ClusteringExperiment if task == "clustering" else AnomalyExperiment
    exp = cls(session_id=1, n_jobs=1).fit(df)
    cols = list(exp._fit_state["X_transformed"].columns)
    assert "invoice_date" not in cols and "invoice_date_month" in cols
