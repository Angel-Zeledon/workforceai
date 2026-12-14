"""The run-level preflight: what is wrong, how bad it is, and the one-click fixes."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from pycaret_server.errors import ApiError
from pycaret_server.runs.number_text import parse_number_text
from pycaret_server.runs.run_preflight import refuse_blocking, run_preflight, suitability


def _frame(n: int = 80, **cols) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    a, b = rng.normal(size=n), rng.normal(size=n)
    df = pd.DataFrame({"a": a, "b": b, "c": rng.choice(["x", "y"], n)})
    df["y"] = np.where(a + rng.normal(scale=0.5, size=n) > 0, "yes", "no")
    for k, v in cols.items():
        df[k] = v
    return df


def _issues(df, task="classification", target="y", models=("lr",), setup=None, steps=None, **sel):
    selection = {"models": [m if isinstance(m, dict) else {"id": m} for m in models], **sel}
    found = run_preflight(
        df, task=task, target=target, selection=selection, setup_params=setup or {}, steps=steps
    )
    json.dumps([i.to_json() for i in found])  # the endpoint must be able to send it
    return {i.code: i for i in found}


def _actions(issue) -> list[str]:
    return [f["action"] for f in issue.fixes]


def test_a_good_dataset_has_no_issues():
    assert _issues(_frame(120)) == {}


# ------------------------------------------------------------------ target


def test_numeric_target_in_classification_offers_regression():
    df = _frame(y=np.random.default_rng(1).normal(size=80))
    i = _issues(df)["data_target_looks_continuous"]
    assert i.severity == "block"
    assert {"action": "switch_task", "params": {"task": "regression"}} in i.fixes


def test_id_target_in_classification():
    i = _issues(_frame(y=[f"cust{k}" for k in range(80)]))["data_target_looks_like_id"]
    assert i.severity == "block" and "pick_target" in _actions(i)


def test_text_target_in_regression_offers_classification():
    i = _issues(_frame(), task="regression")["data_target_is_text"]
    assert (
        i.severity == "block" and i.params["examples"] == "yes, no" or "no" in i.params["examples"]
    )
    assert {"action": "switch_task", "params": {"task": "classification"}} in i.fixes


def test_money_text_target_is_read_as_numbers_with_a_note():
    df = _frame(y=[f"${v:,.2f}" for v in np.linspace(1000, 9000, 80)])
    found = _issues(df, task="regression")
    assert not any(i.severity == "block" for i in found.values())
    assert found["preflight_target_read_as_number"].params["example"].startswith("$1,000")


def test_two_valued_number_suggests_classification():
    found = _issues(_frame(y=np.arange(80) % 2), task="regression")
    i = found["preflight_target_two_values"]
    assert i.severity == "warning" and _actions(i) == ["switch_task"]


def test_date_target_is_refused_but_ranges_are_classes():
    dates = pd.date_range("2022-01-01", periods=80).astype(str)
    assert "data_target_is_date" in _issues(_frame(y=dates))
    ranges = np.array(["1-2", "3-4", "5-6"])[np.arange(80) % 3]
    assert "data_target_is_date" not in _issues(_frame(y=ranges))


def test_rows_without_target_are_said():
    df = _frame()
    df.loc[:11, "y"] = None
    i = _issues(df)["preflight_target_rows_dropped"]
    assert i.severity == "warning" and i.params == {"dropped": 12, "total": 80}


def test_single_row_class_offers_leaving_it_out():
    df = _frame()
    df.loc[0, "y"] = "rare"
    i = _issues(df)["data_class_too_small"]
    assert i.severity == "block"
    assert i.fixes[0] == {"action": "drop_rare_classes", "params": {"classes": ["rare"], "rows": 1}}
    found = _issues(df, setup={"_drop_rare_classes": True})
    assert "data_class_too_small" not in found
    assert found["preflight_rare_classes_dropped"].params["classes"] == "rare"


def test_class_spellings_with_spaces_are_one_class():
    df = _frame()
    df.loc[::2, "y"] = df.loc[::2, "y"] + " "
    i = _issues(df)["preflight_target_spaces_merged"]
    assert i.params == {"before": 4, "after": 2}


def test_folds_capped_by_the_smallest_class_offer_the_number():
    df = _frame(y=["a"] * 72 + ["b"] * 8)
    i = _issues(df)["preflight_folds_reduced_class"]
    assert i.fixes == [{"action": "set_folds", "params": {"fold": 5}}]


def test_huge_target():
    df = _frame(y=np.random.default_rng(0).normal(size=80) * 1e200)
    assert _issues(df, task="regression")["data_target_too_large"].severity == "block"


# ----------------------------------------------------------------- columns


def test_leaky_and_id_columns_offer_dropping_them():
    df = _frame()
    df["answer"] = (df["y"] == "yes").astype(int)
    df["row"] = range(80)
    found = _issues(df)
    leak = found["data_column_gives_answer"]
    assert leak.params["column"] == "answer"
    assert leak.fixes == [{"action": "drop_columns", "params": {"columns": ["answer"]}}]
    assert found["data_id_columns"].fixes[0]["params"]["columns"] == ["row"]


def _drop(*cols):
    return {"id": "d1", "type": "drop_columns", "columns": list(cols), "params": {}, "enabled": True}


def test_no_advice_about_columns_the_steps_already_drop():
    df = _frame(price=[f"${v},000.00" for v in range(1, 81)])
    df["answer"] = (df["y"] == "yes").astype(int)
    df["row"] = range(80)
    found = _issues(df, steps=[_drop("answer", "row", "price")])
    for code in ("data_column_gives_answer", "data_id_columns", "data_numbers_stored_as_text"):
        assert code not in found
    # a disabled step does not count
    off = {**_drop("answer", "row"), "enabled": False}
    assert "data_id_columns" in _issues(df, steps=[off])


def test_unsupervised_id_advice_skips_dropped_columns():
    df = pd.DataFrame({"row": range(60), "a": np.random.default_rng(1).normal(size=60)})
    assert "data_id_columns" in _issues(df, task="clustering", target=None)
    found = _issues(df, task="clustering", target=None, steps=[_drop("row")])
    assert "data_id_columns" not in found


def test_regression_leak_is_found():
    rng = np.random.default_rng(0)
    y = rng.normal(size=80)
    found = _issues(_frame(y=y, price=y * 3 + 1), task="regression")
    assert found["data_column_gives_answer"].params["column"] == "price"


def test_no_usable_column_blocks():
    df = pd.DataFrame({"k": ["same"] * 40, "z": [1] * 40, "y": ["a", "b"] * 20})
    assert _issues(df)["data_no_usable_features"].severity == "block"


def test_unused_columns_and_text_numbers_are_named():
    df = _frame(empty=np.nan, price=[f"${v},000.00" for v in range(1, 81)])
    found = _issues(df)
    assert "empty" in found["data_columns_not_used"].params["columns"]
    assert found["data_numbers_stored_as_text"].params["columns"] == "price"


# ------------------------------------------------------------------- steps


def test_a_step_that_cannot_run_on_this_data_blocks_with_a_way_out():
    step = {
        "id": "s1",
        "type": "power_transformer",
        "columns": ["a"],
        "params": {"method": "box-cox"},
    }
    i = _issues(_frame(), steps=[step])["step_boxcox_needs_positive"]
    assert i.severity == "block"


def test_steps_that_need_a_target_are_refused_in_clustering():
    step = {"id": "s1", "type": "target_encoding", "columns": ["c"], "params": {}}
    i = _issues(_frame().drop(columns="y"), "clustering", None, ["kmeans"], steps=[step])[
        "step_needs_target_task"
    ]
    assert i.severity == "block" and i.fixes == [
        {"action": "remove_step", "params": {"step_id": "s1"}}
    ]


# ------------------------------------------------------------------ models


def test_settings_the_data_cannot_satisfy_name_the_model_and_the_value():
    manual = {"id": "knn", "mode": "manual", "params": {"n_neighbors": 500}}
    i = _issues(_frame(), models=[manual, "lr"])["model_neighbors_exceed_rows"]
    assert i.severity == "model" and i.model_id == "knn"
    assert _actions(i) == ["set_param", "remove_model"]


def test_impossible_combination_is_found_before_training():
    manual = {"id": "lr", "mode": "manual", "params": {"penalty": "l1", "solver": "lbfgs"}}
    i = _issues(_frame(), models=[manual, "dt"])["model_settings_impossible"]
    assert i.model_id == "lr" and _actions(i) == ["reset_params", "remove_model"]


def test_run_is_refused_only_when_no_model_is_left():
    bad = {"id": "knn", "mode": "manual", "params": {"n_neighbors": 500}}
    assert "no_selected_model_can_train" in _issues(_frame(), models=[bad])
    assert "no_selected_model_can_train" not in _issues(_frame(), models=[bad, "dt"])


def test_small_data_warns_lightgbm_and_suitability_lists_it():
    df = _frame(40)
    i = _issues(df, models=["lightgbm"])["model_leaf_needs_more_rows"]
    assert i.severity == "warning"
    per_model = suitability(df, "classification", "y")
    assert "lightgbm" in per_model and "dt" not in per_model


def test_more_clusters_than_rows():
    df = _frame(12).drop(columns="y")
    manual = {"id": "kmeans", "mode": "manual", "params": {"n_clusters": 50}}
    i = _issues(df, "clustering", None, [manual, "dbscan"])["model_clusters_exceed_rows"]
    assert i.fixes[0]["action"] == "set_param"


# --------------------------------------------------------- cv and unsupervised


@pytest.mark.parametrize(
    ("groups", "code", "action"),
    [
        (["g"] * 80, "cv_group_column_few_values", "clear_groups"),
        (["a", "b", "c", "d", None] * 16, "cv_group_column_has_gaps", "clear_groups"),
        (["a", "b", "c", "d"] * 20, "cv_more_folds_than_groups", "set_folds"),
    ],
)
def test_group_column_problems(groups, code, action):
    setup = {"fold": 5, "fold_strategy": "groupkfold", "fold_groups": "g"}
    i = _issues(_frame(g=groups), setup=setup)[code]
    assert i.severity == "block" and _actions(i)[0] == action


def test_identical_and_too_few_rows_in_clustering():
    same = pd.DataFrame({"a": [1.0] * 30, "b": ["k"] * 30})
    assert "data_rows_identical" in _issues(same, "clustering", None, ["kmeans"])
    tiny = pd.DataFrame({"a": [1.0, 2.0, 3.0]})
    assert "data_too_few_rows_unsupervised" in _issues(tiny, "anomaly", None, ["iforest"])


# ------------------------------------------------------------- time series


def _series(n: int = 60) -> pd.DataFrame:
    y = 50 + np.arange(n) + 5 * np.sin(np.arange(n))
    ds = pd.date_range("2018-01-01", periods=n, freq="MS").strftime("%Y-%m-%d")
    return pd.DataFrame({"ds": ds, "y": y})


def _ts(df, models=("naive",), **setup):
    return _issues(
        df, "time_series", "y", models, {"fh": 6, "fold": 2, "fold_strategy": "expanding", **setup}
    )


def test_good_series_has_no_issues():
    assert _ts(_series()) == {}


def test_horizon_too_long_offers_the_longest_possible():
    i = _ts(_series(15))["a_forecast_horizon_of_setup_with_setup2"]
    assert i.severity == "block"
    assert i.fixes[0] == {"action": "set_horizon", "params": {"fh": 4}}


def test_repeated_dates_offer_merging_them():
    df = pd.concat([_series(), _series().head(3)], ignore_index=True)
    i = _ts(df)["ts_date_duplicates"]
    assert [f["params"]["rule"] for f in i.fixes] == ["mean", "sum"]
    found = _ts(df, _duplicates="mean")
    assert found["preflight_duplicate_dates_merged"].params == {"merged": 3}


def test_unreadable_dates_offer_leaving_those_rows_out():
    df = _series()
    df.loc[2, "ds"] = "soon"
    df.loc[0, "ds"] = None
    found = _ts(df, _date_column="ds")
    i = found["ts_date_values_invalid"]
    assert i.fixes[0] == {"action": "drop_bad_dates", "params": {"rows": 2}}
    fixed = _ts(df, _date_column="ds", _bad_dates="drop")
    assert fixed["preflight_bad_dates_dropped"].params == {"dropped": 2}


def test_missing_months_and_values_are_filled_and_said():
    df = _series().drop(index=[10, 11, 30]).reset_index(drop=True)
    df.loc[20, "y"] = np.nan
    df.loc[40, "y"] = np.inf
    found = _ts(df)
    assert found["preflight_dates_filled"].params == {"count": 3}
    assert found["preflight_series_gaps_filled"].params == {"count": 5}


def test_text_series_and_several_dates():
    df = _series()
    df["y"] = "high"
    assert _ts(df)["ts_target_not_numeric"].severity == "block"
    df = _series()
    df["shipped"] = df["ds"]
    i = _ts(df)["ts_date_column_ambiguous"]
    assert [f["params"]["column"] for f in i.fixes] == ["ds", "shipped"]


def test_dates_written_as_numbers_are_offered_as_the_date_column():
    df = _series()
    df["ds"] = pd.to_datetime(df["ds"]).dt.strftime("%Y%m").astype(int)
    i = _ts(df)["data_no_date_column"]
    assert i.fixes == [{"action": "set_date_column", "params": {"column": "ds"}}]
    assert _ts(df, _date_column="ds") == {}


def test_season_longer_than_the_series():
    manual = {"id": "snaive", "mode": "manual", "params": {"sp": 500}}
    i = _ts(_series(), [manual, "naive"])["model_season_exceeds_series"]
    assert i.fixes[0]["action"] == "set_param"


# ---------------------------------------------------------------- refusing


def test_refuse_blocking_raises_the_coded_422():
    with pytest.raises(ApiError) as ei:
        refuse_blocking(_frame(8), task="classification", target="y")
    assert ei.value.status_code == 422 and ei.value.code == "data_too_few_rows"
    assert refuse_blocking(_frame(120), task="classification", target="y") == []


# -------------------------------------------------------------- number text


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["$1,234.50", "$12", "($3)"], [1234.5, 12, -3]),
        (["12 %", "3%"], [12, 3]),
        (["3,5", "10,25"], [3.5, 10.25]),
        (["1.234,50", "2.000,00"], [1234.5, 2000]),
        (["€ 1,000", "€ 2,500"], [1000, 2500]),
        ([" 1 ", "2"], [1, 2]),
    ],
)
def test_number_text_is_parsed(values, expected):
    assert parse_number_text(pd.Series(values)).tolist() == expected


@pytest.mark.parametrize(
    "values", [["1,234", "2,345"], ["yes", "no"], ["1,5", "2.5"], ["a1", "b2"], [None, None]]
)
def test_ambiguous_or_other_text_is_left_alone(values):
    assert parse_number_text(pd.Series(values, dtype=object)) is None


def test_seasonal_forecaster_on_a_series_without_a_season():
    df = _series()
    df["y"] = np.arange(60.0)
    i = _ts(df, ["snaive", "naive"])["model_needs_season"]
    assert i.severity == "model" and i.model_id == "snaive"


def test_a_date_column_with_a_typo_is_still_found():
    df = _series()
    df.loc[2, "ds"] = "soon"
    assert _ts(df)["ts_date_values_invalid"].fixes[0]["action"] == "drop_bad_dates"
    assert "preflight_bad_dates_dropped" in _ts(df, _bad_dates="drop")
