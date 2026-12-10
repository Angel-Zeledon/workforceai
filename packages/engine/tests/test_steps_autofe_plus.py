"""Leakage-safe feature-engineering steps: target_encoding_plus, lag_features,
stability_selection."""

from __future__ import annotations

import math
import pickle

import numpy as np
import pandas as pd
import pytest
from pycaret.steps.base import STEP_REGISTRY, get_step
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret.steps.validation import StepValidationError, check_step_specs
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.tree import DecisionTreeClassifier

NEW_IDS = ("target_encoding_plus", "lag_features", "stability_selection")


def _te(**params):
    return get_step("target_encoding_plus").build(params)


# ------------------------------------------------------------------ registry


def test_registry_has_the_three_steps():
    for step_id in NEW_IDS:
        assert step_id in STEP_REGISTRY
    assert STEP_REGISTRY["target_encoding_plus"].requires_target
    assert STEP_REGISTRY["stability_selection"].requires_target
    assert STEP_REGISTRY["target_encoding_plus"].category == "encoding"
    assert STEP_REGISTRY["lag_features"].category == "feature_engineering"
    assert STEP_REGISTRY["stability_selection"].category == "feature_selection"


@pytest.mark.parametrize("step_id", NEW_IDS)
def test_param_schema_is_valid_and_defaults_pass_validation(step_id):
    cls = get_step(step_id)
    cards = cls.param_schema()
    assert cards
    assert len({c.name for c in cards}) == len(cards)
    defaults = {c.name: c.default for c in cards}
    check_step_specs([{"id": "s", "type": step_id, "columns": ["a"], "params": defaults}])
    assert cls.validate_params(defaults) is None
    card = cls.to_card()
    assert card.id == step_id


# ------------------------------------------------------- target encoding plus


@pytest.fixture
def binary():
    X = pd.DataFrame({"c": ["a", "a", "b", "b", "a", "b"]})  # noqa: N806
    y = pd.Series([1, 1, 0, 0, 1, 0])
    return X, y


def test_m_estimate_values_without_smoothing(binary):
    X, y = binary  # noqa: N806
    tr = _te(variant="m_estimate", smoothing=0.0)
    tr.fit_transform(X, y)
    out = tr.transform(pd.DataFrame({"c": ["a", "b", "unseen", None]})).ravel()
    assert out.tolist() == [1.0, 0.0, 0.5, 0.5]  # unseen and missing -> prior


def test_m_estimate_smoothing_pulls_toward_prior(binary):
    X, y = binary  # noqa: N806
    tr = _te(variant="m_estimate", smoothing=2.0).fit(X, y)
    out = tr.transform(pd.DataFrame({"c": ["a", "b"]})).ravel()
    assert out == pytest.approx([(3 + 1) / (3 + 2), (0 + 1) / (3 + 2)])


def test_m_estimate_regression_target():
    X = pd.DataFrame({"c": ["a", "a", "b", "b"]})  # noqa: N806
    y = pd.Series([10.0, 20.0, 40.0, 60.0])
    tr = _te(variant="m_estimate", smoothing=0.0).fit(X, y)
    assert tr.transform(X).ravel().tolist() == [15.0, 15.0, 50.0, 50.0]


def test_m_estimate_two_class_string_target_uses_the_second_class():
    X = pd.DataFrame({"c": ["a", "a", "b", "b"]})  # noqa: N806
    y = pd.Series(["no", "yes", "no", "no"])
    tr = _te(smoothing=0.0).fit(X, y)
    assert tr.transform(X).ravel().tolist() == [0.5, 0.5, 0.0, 0.0]


def test_woe_values(binary):
    X, y = binary  # noqa: N806
    tr = _te(variant="woe", smoothing=2.0).fit(X, y)
    out = tr.transform(pd.DataFrame({"c": ["a", "b", "unseen"]})).ravel()
    eps = 1e-6
    assert out[0] == pytest.approx(math.log((0.8 + eps) / (0.2 + eps)), rel=1e-6)
    assert out[1] == pytest.approx(-out[0], rel=1e-3)
    assert out[2] == pytest.approx(0.0, abs=1e-5)  # prior 0.5 -> no evidence


def test_woe_refuses_three_classes():
    X = pd.DataFrame({"c": list("aabbcc")})  # noqa: N806
    y = pd.Series([0, 1, 2, 0, 1, 2])
    with pytest.raises(StepValidationError) as ei:
        _te(variant="woe").fit(X, y)
    assert ei.value.code == "te_plus_needs_two_classes"
    assert ei.value.params["classes"] == 3


def test_per_class_columns_and_values():
    X = pd.DataFrame({"c": ["a", "a", "b", "b", "b", "b"]})  # noqa: N806
    y = pd.Series(["u", "v", "w", "w", "w", "u"])
    tr = _te(variant="per_class", smoothing=0.0).fit(X, y)
    assert list(tr.get_feature_names_out()) == ["c__te_u", "c__te_v", "c__te_w"]
    out = tr.transform(pd.DataFrame({"c": ["a", "b", "unseen"]}))
    assert out.shape == (3, 3)
    assert out[0].tolist() == pytest.approx([0.5, 0.5, 0.0])
    assert out[1].tolist() == pytest.approx([0.25, 0.0, 0.75])
    assert out[2].tolist() == pytest.approx([2 / 6, 1 / 6, 3 / 6])  # prior
    assert out.sum(axis=1) == pytest.approx([1.0, 1.0, 1.0])


def test_per_class_refuses_a_continuous_target():
    X = pd.DataFrame({"c": list("aabb")})  # noqa: N806
    with pytest.raises(StepValidationError) as ei:
        _te(variant="per_class").fit(X, pd.Series([0.1, 0.25, 0.7, 0.9]))
    assert ei.value.code == "te_plus_needs_classes"


def test_multiclass_string_target_refused_for_m_estimate():
    X = pd.DataFrame({"c": list("aabbcc")})  # noqa: N806
    with pytest.raises(StepValidationError) as ei:
        _te().fit(X, pd.Series(list("xyzxyz")))
    assert ei.value.code == "te_plus_needs_numeric_target"


@pytest.mark.parametrize("variant", ["m_estimate", "woe", "per_class"])
def test_needs_a_target(variant):
    with pytest.raises(StepValidationError) as ei:
        _te(variant=variant).fit(pd.DataFrame({"c": ["a", "b"]}))
    assert ei.value.code == "step_needs_target"


@pytest.mark.parametrize("variant", ["m_estimate", "woe", "per_class"])
def test_feature_names_match_output_width(variant):
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"c1": rng.choice(list("abc"), 60), "c2": rng.choice(list("pq"), 60)})  # noqa: N806
    y = pd.Series(rng.integers(0, 2 if variant != "per_class" else 3, 60))
    tr = _te(variant=variant)
    out = tr.fit_transform(X, y)
    assert out.shape == (60, len(tr.get_feature_names_out()))
    assert tr.transform(X.head(5)).shape[1] == out.shape[1]
    assert np.isfinite(out).all()


def test_training_rows_are_encoded_out_of_fold():
    rng = np.random.default_rng(3)
    n = 100
    X = pd.DataFrame({"c": rng.choice(list("abcd"), n)})  # noqa: N806
    y = pd.Series(rng.integers(0, 2, n))
    tr = _te(smoothing=0.0)
    oof = tr.fit_transform(X, y).ravel()
    full = tr.transform(X).ravel()
    assert not np.allclose(oof, full)  # a row's own target is not in its encoding
    assert np.array_equal(oof, _te(smoothing=0.0).fit_transform(X, y).ravel())  # deterministic


def test_an_id_column_does_not_give_a_perfect_score():
    rng = np.random.default_rng(1)
    n = 200
    X = pd.DataFrame({"code": [f"id{i}" for i in range(n)]})  # noqa: N806
    y = pd.Series(rng.integers(0, 2, n))  # pure noise
    pipe = Pipeline([("te", _te(smoothing=1.0)), ("tree", DecisionTreeClassifier(random_state=0))])
    scores = cross_val_score(pipe, X, y, cv=4)
    assert scores.mean() < 0.7
    enc = _te(smoothing=1.0).fit_transform(X, y).ravel()
    assert not np.allclose(enc, y.to_numpy())


def test_a_real_signal_is_still_learned_in_a_pipeline():
    rng = np.random.default_rng(2)
    n = 300
    c = rng.choice(list("abcde"), n)
    p = pd.Series(c).map({"a": 0.9, "b": 0.8, "c": 0.5, "d": 0.2, "e": 0.1}).to_numpy()
    y = pd.Series((rng.random(n) < p).astype(int))
    X = pd.DataFrame({"c": c})  # noqa: N806
    pipe = Pipeline([("te", _te()), ("lr", LogisticRegression())])
    assert cross_val_score(pipe, X, y, cv=4).mean() > 0.65


def test_works_inside_the_compiler_and_names_per_class_columns():
    rng = np.random.default_rng(4)
    n = 90
    X = pd.DataFrame({"c": rng.choice(list("abc"), n), "x": rng.normal(size=n)})  # noqa: N806
    y = pd.Series(rng.integers(0, 3, n))
    steps = [
        {
            "id": "s1",
            "type": "target_encoding_plus",
            "columns": ["c"],
            "params": {"variant": "per_class"},
        }
    ]
    pipe = compile_pipeline_spec(steps, initial_columns=list(X.columns))
    out = pipe.fit_transform(X, y)
    assert {"c__te_0", "c__te_1", "c__te_2", "x"} <= set(out.columns)
    assert "c" not in out.columns
    assert pipe.transform(X.head(4)).shape[0] == 4


def test_target_encoding_plus_pickles_and_clones(binary):
    from sklearn.base import clone

    X, y = binary  # noqa: N806
    tr = _te(variant="woe", smoothing=2.0)
    tr.fit_transform(X, y)
    again = pickle.loads(pickle.dumps(tr))
    assert np.array_equal(again.transform(X), tr.transform(X))
    assert clone(tr).get_params() == tr.get_params()


# --------------------------------------------------------------- lag features


def _lag(**params):
    return get_step("lag_features").build(params)


def _series(n: int = 6) -> pd.DataFrame:
    return pd.DataFrame(
        {"date": pd.date_range("2024-01-01", periods=n, freq="D"), "v": 10.0 * np.arange(1, n + 1)}
    )


def test_lag_and_rolling_values():
    df = _series()
    tr = _lag(date_column="date", lags=[1, 2], windows=[3], stats=["mean", "std"])
    out = tr.fit_transform(df)
    nan = np.nan
    expect = {
        "v__lag1": [nan, 10, 20, 30, 40, 50],
        "v__lag2": [nan, nan, 10, 20, 30, 40],
        "v__roll3_mean": [nan, 10, 15, 20, 30, 40],
        "v__roll3_std": [nan, nan, np.std([10, 20], ddof=1), 10, 10, 10],
    }
    for name, values in expect.items():
        assert out[name].to_numpy() == pytest.approx(values, nan_ok=True), name
    assert list(out.columns) == list(df.columns) + list(expect)
    assert list(tr.get_feature_names_out()) == list(out.columns)


def test_rows_keep_their_order_and_dates_decide_the_lags():
    df = _series()
    shuffled = df.iloc[[3, 0, 5, 1, 4, 2]]
    out = _lag(date_column="date", lags=[1], windows=[2], stats=["mean"]).fit_transform(shuffled)
    assert list(out.index) == [3, 0, 5, 1, 4, 2]
    by_date = out.sort_values("date")
    assert by_date["v__lag1"].to_numpy() == pytest.approx([np.nan, 10, 20, 30, 40, 50], nan_ok=True)


def test_a_row_never_sees_its_own_value():
    df = _series()
    kw = {"date_column": "date", "lags": [1, 2], "windows": [3], "stats": ["mean", "std"]}
    base = _lag(**kw).fit_transform(df)
    changed = df.copy()
    changed.loc[3, "v"] = 9999.0
    other = _lag(**kw).fit_transform(changed)
    new_cols = [c for c in base.columns if "__" in c]
    assert base.loc[3, new_cols].equals(other.loc[3, new_cols]) or np.allclose(
        base.loc[3, new_cols].to_numpy(dtype=float),
        other.loc[3, new_cols].to_numpy(dtype=float),
        equal_nan=True,
    )
    assert other.loc[4, "v__lag1"] == 9999.0  # the next row does see it


def test_groups_are_lagged_apart():
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-01", "2024-01-02", "2024-01-02", "2024-01-03"]),
            "g": ["a", "b", "a", "b", "a"],
            "v": [1.0, 100.0, 2.0, 200.0, 3.0],
        }
    )
    out = _lag(
        date_column="date", group_column="g", lags=[1], windows=[2], stats=["mean"]
    ).fit_transform(df)
    assert out["v__lag1"].to_numpy() == pytest.approx([np.nan, np.nan, 1, 100, 2], nan_ok=True)
    assert out["v__roll2_mean"].to_numpy() == pytest.approx(
        [np.nan, np.nan, 1, 100, 1.5], nan_ok=True
    )
    assert "g__lag1" not in out.columns and "date__lag1" not in out.columns


def test_new_rows_use_the_remembered_history():
    df = _series()
    tr = _lag(date_column="date", lags=[1, 2], windows=[2], stats=["mean"])
    tr.fit(df.head(4))
    new = df.iloc[4:].reset_index(drop=True)
    out = tr.transform(new)
    assert out["v__lag1"].tolist() == [40.0, 50.0]
    assert out["v__lag2"].tolist() == [30.0, 40.0]
    assert out["v__roll2_mean"].tolist() == [35.0, 45.0]


def test_new_rows_in_a_group_use_that_groups_history():
    train = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-01", "2024-01-02", "2024-01-02"]),
            "g": ["a", "b", "a", "b"],
            "v": [1.0, 100.0, 2.0, 200.0],
        }
    )
    new = pd.DataFrame(
        {"date": pd.to_datetime(["2024-01-03", "2024-01-03"]), "g": ["b", "c"], "v": [300.0, 7.0]}
    )
    tr = _lag(date_column="date", group_column="g", lags=[1], windows=[2], stats=["mean"])
    tr.fit(train)
    out = tr.transform(new)
    assert out["v__lag1"].to_numpy() == pytest.approx([200.0, np.nan], nan_ok=True)  # c is new
    assert out["v__roll2_mean"].to_numpy() == pytest.approx([150.0, np.nan], nan_ok=True)


def test_scoring_the_training_rows_again_does_not_double_count():
    df = _series()
    tr = _lag(date_column="date", lags=[1, 3], windows=[3], stats=["mean", "std"])
    first = tr.fit_transform(df)
    again = tr.transform(df)
    pd.testing.assert_frame_equal(first, again)


def test_a_batch_of_new_rows_mixes_history_and_earlier_rows_of_the_batch():
    df = _series(8)
    tr = _lag(date_column="date", lags=[1, 3], windows=[2], stats=["mean"])
    tr.fit(df.head(4))
    out = tr.transform(df.iloc[4:])
    whole = _lag(date_column="date", lags=[1, 3], windows=[2], stats=["mean"]).fit_transform(df)
    pd.testing.assert_frame_equal(out, whole.iloc[4:])


def test_without_a_date_column_rows_are_taken_in_order():
    df = _series()[["v"]]
    tr = _lag(lags=[1], windows=[2], stats=["mean"])
    out = tr.fit_transform(df)
    assert out["v__lag1"].to_numpy() == pytest.approx([np.nan, 10, 20, 30, 40, 50], nan_ok=True)
    tr.fit(df.head(3))
    new = tr.transform(pd.DataFrame({"v": [40.0, 50.0]}))
    assert new["v__lag1"].tolist() == [30.0, 40.0]


def test_missing_date_or_group_column_is_a_coded_error():
    df = _series()
    with pytest.raises(StepValidationError) as ei:
        _lag(date_column="nope").fit(df)
    assert ei.value.code == "lag_column_missing"
    assert ei.value.params["field"] == "date_column"
    with pytest.raises(StepValidationError) as ei2:
        _lag(date_column="date", group_column="nope").fit(df)
    assert ei2.value.params["field"] == "group_column"


def test_missing_values_and_dates_give_nan_not_errors():
    df = _series()
    df.loc[2, "v"] = np.nan
    df.loc[4, "date"] = pd.NaT
    out = _lag(date_column="date", lags=[1], windows=[2], stats=["mean"]).fit_transform(df)
    assert len(out) == len(df)
    assert math.isnan(out.loc[4, "v__lag1"])  # no date: no history
    assert out.loc[3, "v__lag1"] != out.loc[3, "v__lag1"]  # previous value was missing


def test_non_numeric_columns_are_not_lagged():
    df = _series()
    df["txt"] = list("abcdef")
    out = _lag(date_column="date", lags=[1], windows=[2], stats=["mean"]).fit_transform(df)
    assert not any(c.startswith("txt__") for c in out.columns)


def test_lag_validation_messages():
    cls = get_step("lag_features")
    assert cls.validate_params({"lags": [1, 7], "windows": [7]}) is None
    assert cls.validate_params({"lags": [0]})
    assert cls.validate_params({"windows": [1]})
    assert cls.validate_params({"lags": "7"})
    assert cls.validate_params({"stats": ["max"]})


def test_lag_added_columns_match_the_output():
    cls = get_step("lag_features")
    params = {"date_column": "date", "lags": [1, 2], "windows": [3], "stats": ["mean"]}
    added = cls.added_columns(["date", "v"], params)
    out = _lag(**params).fit_transform(_series())
    assert added == [c for c in out.columns if c not in ("date", "v")]


def test_lag_inside_the_compiler_and_pickle():
    df = _series(20)
    y = pd.Series(np.arange(20) % 2)
    steps = [
        {
            "id": "s1",
            "type": "lag_features",
            "columns": ["date", "v"],
            "params": {"date_column": "date", "lags": [1], "windows": [3], "stats": ["mean"]},
        }
    ]
    pipe = compile_pipeline_spec(steps, initial_columns=list(df.columns))
    out = pipe.fit_transform(df, y)
    assert "v__lag1" in out.columns and len(out) == 20
    again = pickle.loads(pickle.dumps(pipe))
    assert list(again.transform(df.head(5)).columns) == list(out.columns)


# -------------------------------------------------------- stability selection


def _stab(**params):
    return get_step("stability_selection").build(params)


def _signal_frame(task: str, n: int = 400):
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(n, 6)), columns=[f"x{i}" for i in range(6)])  # noqa: N806
    score = 2.0 * X["x0"] + 2.0 * X["x1"]
    if task == "classification":
        y = pd.Series((score + rng.normal(scale=0.5, size=n) > 0).astype(int))
    else:
        y = pd.Series(score + rng.normal(scale=0.5, size=n))
    return X, y


@pytest.mark.parametrize(
    ("selector", "task"),
    [("l1", "classification"), ("l1", "regression"), ("tree", "classification"), ("tree", "regression")],
)
def test_picks_the_informative_columns_and_drops_noise(selector, task):
    X, y = _signal_frame(task)  # noqa: N806
    tr = _stab(selector=selector, n_rounds=20)
    out = tr.fit_transform(X, y)
    freq = tr.selection_frequency_
    assert set(freq) == set(X.columns)
    assert freq["x0"] >= 0.9 and freq["x1"] >= 0.9
    assert all(freq[f"x{i}"] < 0.6 for i in range(2, 6))
    assert {"x0", "x1"} <= set(out.columns)
    assert not {"x2", "x3", "x4", "x5"} & set(out.columns)
    assert list(tr.get_feature_names_out()) == list(out.columns)
    assert all(0.0 <= f <= 1.0 for f in freq.values())


def test_stability_is_deterministic():
    X, y = _signal_frame("classification")  # noqa: N806
    a = _stab(n_rounds=10).fit(X, y).selection_frequency_
    b = _stab(n_rounds=10).fit(X, y).selection_frequency_
    assert a == b


def test_keeps_at_least_one_column_even_with_a_strict_threshold():
    X, y = _signal_frame("classification")  # noqa: N806
    out = _stab(threshold=1.0, n_rounds=5).fit_transform(X.iloc[:, 2:], y)  # noise only
    assert out.shape[1] >= 1


def test_max_features_caps_the_columns():
    X, y = _signal_frame("classification")  # noqa: N806
    out = _stab(max_features=1, threshold=0.1, n_rounds=10).fit_transform(X, y)
    assert out.shape[1] == 1


def test_non_numeric_columns_pass_through_untouched():
    X, y = _signal_frame("classification")  # noqa: N806
    X["city"] = np.where(np.arange(len(X)) % 2 == 0, "a", "b")  # noqa: N806
    tr = _stab(n_rounds=10).fit(X, y)
    out = tr.transform(X)
    assert "city" in out.columns
    assert "city" not in tr.selection_frequency_


def test_string_labels_and_missing_values_are_handled():
    X, y = _signal_frame("classification")  # noqa: N806
    X.loc[::7, "x2"] = np.nan  # noqa: N806
    labels = y.map({0: "no", 1: "yes"})
    tr = _stab(n_rounds=10).fit(X, labels)
    assert {"x0", "x1"} <= set(tr.transform(X).columns)


def test_stability_selection_needs_a_target():
    X, _ = _signal_frame("classification")  # noqa: N806
    with pytest.raises(StepValidationError) as ei:
        _stab().fit(X)
    assert ei.value.code == "step_needs_target"


def test_stability_selection_in_a_pipeline_cross_validates():
    X, y = _signal_frame("classification")  # noqa: N806
    pipe = Pipeline([("sel", _stab(n_rounds=10)), ("lr", LogisticRegression())])
    assert cross_val_score(pipe, X, y, cv=3).mean() > 0.8


def test_stability_selection_pickles_and_keeps_frequencies():
    X, y = _signal_frame("classification")  # noqa: N806
    tr = _stab(n_rounds=10).fit(X, y)
    again = pickle.loads(pickle.dumps(tr))
    assert again.selection_frequency_ == tr.selection_frequency_
    pd.testing.assert_frame_equal(again.transform(X), tr.transform(X))


def test_stability_selection_inside_the_compiler():
    X, y = _signal_frame("classification")  # noqa: N806
    steps = [
        {
            "id": "s1",
            "type": "stability_selection",
            "columns": list(X.columns),
            "params": {"n_rounds": 10},
        }
    ]
    pipe = compile_pipeline_spec(steps, initial_columns=list(X.columns))
    out = pipe.fit_transform(X, y)
    assert {"x0", "x1"} <= set(out.columns)
    assert out.shape[1] < X.shape[1]


def test_new_steps_are_marked_not_exportable_to_onnx():
    from pycaret.steps.autofe import onnx_blocker

    for step in ("target_encoding_plus", "lag_features", "stability_selection"):
        assert onnx_blocker(step), step
