"""Per-algorithm recipes: traits, automatic adaptation, compilation."""

from __future__ import annotations

import pickle

import numpy as np
import pandas as pd
import pycaret.steps  # noqa: F401  (registers the catalogue)
import pytest
from pycaret.api.catalogue import model_cards
from pycaret.api.traits import TRAIT_REASONS, algorithm_traits
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret.steps.recipes import (
    AUTO_SCALE,
    RecipeError,
    describe_fitted,
    feature_sources,
    is_auto_step,
    resolve_recipe,
    scaled_columns,
)
from pycaret.steps.validation import StepValidationError, check_step_specs
from pycaret.tasks import ClassificationExperiment

CLF = TaskType.CLASSIFICATION


def _step(id: str, type: str, columns: list[str], **params) -> dict:  # noqa: A002
    return {"id": id, "type": type, "columns": columns, "params": params, "enabled": True}


def _resolve(model_id: str, steps: list[dict], mode: str = "auto", task=CLF, **kw):
    return resolve_recipe(task, model_id, steps, {"mode": mode, **kw})


# ------------------------------------------------------------------- traits


@pytest.mark.parametrize(
    "task", [TaskType.CLASSIFICATION, TaskType.REGRESSION, TaskType.CLUSTERING, TaskType.ANOMALY]
)
def test_every_catalogue_model_has_traits_with_a_known_reason(task) -> None:
    for card in model_cards(task):
        traits = algorithm_traits(task, card.id)
        assert traits.reason in TRAIT_REASONS, card.id
        assert card.traits == traits.to_dict()
        assert not (traits.scale_sensitive and traits.tree_based), card.id


def test_traits_of_well_known_models() -> None:
    assert algorithm_traits(CLF, "knn").scale_sensitive
    assert algorithm_traits(CLF, "lr").scale_sensitive
    assert algorithm_traits(CLF, "rf").tree_based
    import importlib.util

    # Traits come from the installed estimator, so only check what is installed.
    if importlib.util.find_spec("catboost"):
        assert algorithm_traits(CLF, "catboost").handles_categorical_natively
    if importlib.util.find_spec("lightgbm"):
        assert algorithm_traits(CLF, "lightgbm").handles_missing_natively
    assert not algorithm_traits(CLF, "nb").scale_sensitive
    assert not algorithm_traits(TaskType.REGRESSION, "lr").scale_sensitive  # least squares
    assert algorithm_traits(TaskType.CLUSTERING, "kmeans").scale_sensitive
    assert algorithm_traits(TaskType.ANOMALY, "iforest").tree_based


def test_an_unknown_model_is_left_alone() -> None:
    traits = algorithm_traits(CLF, "somebody_elses_model")
    assert not traits.scale_sensitive and not traits.tree_based


# --------------------------------------------------------------- resolution


def test_base_mode_is_the_steps_untouched() -> None:
    steps = [_step("s", "standard_scaler", ["a"])]
    r = _resolve("rf", steps, mode="base")
    assert r.steps == steps and r.notes == []


def test_auto_adds_scaling_at_the_end_for_a_scale_sensitive_model() -> None:
    steps = [_step("i", "imputation", ["a"], strategy="mean")]
    r = _resolve("knn", steps)
    assert r.steps[:1] == steps
    assert r.steps[-1]["type"] == AUTO_SCALE
    assert [n["code"] for n in r.notes] == ["recipe_scaling_added"]
    assert r.notes[0]["params"]["reason"] == algorithm_traits(CLF, "knn").reason


def test_auto_leaves_the_columns_the_user_already_scaled() -> None:
    r = _resolve("knn", [_step("s", "minmax_scaler", ["a"])])
    assert r.steps[-1]["params"]["exclude"] == ["a"]


def test_auto_drops_pure_scaling_for_tree_models() -> None:
    steps = [
        _step("s", "standard_scaler", ["a", "b"]),
        _step("o", "one_hot_encoding", ["cat"]),
        _step("p", "power_transformer", ["a"]),
    ]
    r = _resolve("rf", steps)
    assert [s["id"] for s in r.steps] == ["o"]
    assert r.notes[0]["code"] == "recipe_scaling_dropped"
    assert r.notes[0]["params"]["steps"] == ["s", "p"]


def test_auto_keeps_a_scaler_a_later_step_depends_on() -> None:
    steps = [
        _step("s", "standard_scaler", ["a", "b"]),
        _step("p", "pca", ["a", "b"], n_components=1),
    ]
    assert [s["id"] for s in _resolve("rf", steps).steps] == ["s", "p"]


def test_auto_follows_renames_when_looking_for_dependants() -> None:
    steps = [
        _step("s", "standard_scaler", ["a"]),
        _step("r", "rename_columns", ["a"], mapping={"a": "z"}),
        _step("p", "low_variance_removal", ["z"]),
    ]
    assert [s["id"] for s in _resolve("rf", steps).steps] == ["s", "r", "p"]
    assert scaled_columns(steps[:2]) == ["z"]


def test_auto_never_touches_encoding_dates_dropping_or_imputation() -> None:
    steps = [
        _step("i", "imputation", ["a"], strategy="mean"),
        _step("t", "target_encoding", ["cat"]),
        _step("d", "drop_columns", ["junk"]),
        _step("dt", "date_extraction", ["when"]),
        _step("l", "log_transform", ["a"]),
        _step("n", "normalizer", ["a", "b"]),
    ]
    for model in ("rf", "lightgbm", "knn"):
        kept = [s for s in _resolve(model, steps).steps if not is_auto_step(s)]
        assert kept == steps


def test_auto_changes_nothing_for_a_scale_free_model() -> None:
    steps = [_step("s", "standard_scaler", ["a"])]
    r = _resolve("nb", steps)
    assert r.steps == steps
    assert [n["code"] for n in r.notes] == ["recipe_base_used"]


def test_disabled_scalers_do_not_count() -> None:
    off = {**_step("s", "standard_scaler", ["a"]), "enabled": False}
    r = _resolve("knn", [off])
    assert r.steps[-1]["params"]["exclude"] == []
    assert [s["id"] for s in _resolve("rf", [off]).steps] == ["s"]


def test_custom_mode_uses_the_variant_as_it_is() -> None:
    variants = [{"id": "v1", "name": "Scaled", "steps": [_step("s", "robust_scaler", ["a"])]}]
    r = resolve_recipe(CLF, "knn", [], {"mode": "custom", "variant_id": "v1"}, variants)
    assert (r.mode, r.name, r.variant_id) == ("custom", "Scaled", "v1")
    assert r.steps == variants[0]["steps"] and r.notes == []


def test_custom_mode_needs_an_existing_variant() -> None:
    with pytest.raises(RecipeError) as err:
        resolve_recipe(CLF, "knn", [], {"mode": "custom", "variant_id": "gone"}, [])
    assert err.value.code == "recipe_variant_not_found"
    with pytest.raises(RecipeError) as err:
        resolve_recipe(CLF, "knn", [], {"mode": "weird"})
    assert err.value.code == "recipe_mode_invalid"


def test_time_series_is_always_base() -> None:
    steps = [_step("s", "standard_scaler", ["a"])]
    assert _resolve("naive", steps, task=TaskType.TIME_SERIES).steps == steps


def test_summary_is_plain_json() -> None:
    import json

    r = _resolve("knn", [_step("s", "standard_scaler", ["a"])])
    d = json.loads(json.dumps(r.to_dict()))
    assert set(d) == {"mode", "variant_id", "name", "steps", "auto_notes"}


def test_users_cannot_write_automatic_steps_into_a_spec() -> None:
    with pytest.raises(StepValidationError) as err:
        check_step_specs([_step("x", AUTO_SCALE, [])])
    assert err.value.code == "step_unknown_type"


# -------------------------------------------------------------- compilation


def _frame(n: int = 80, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "a": rng.normal(50, 10, n),
            "ratio": rng.random(n) / 100,
            "flag": rng.integers(0, 2, n),
            "cat": rng.choice(["x", "y", "z"], n),
            "when": pd.date_range("2024-01-01", periods=n).astype(str),
        }
    )


def test_compiled_scaling_covers_numeric_columns_only() -> None:
    df = _frame()
    steps = _resolve("knn", [_step("o", "one_hot_encoding", ["cat"])]).steps
    pipe = compile_pipeline_spec(steps, list(df.columns))
    out = pipe.fit_transform(df)
    assert abs(out["a"].mean()) < 1e-9 and abs(out["ratio"].std(ddof=0) - 1) < 1e-9
    assert set(out["flag"].unique()) == {0, 1}  # a yes/no column stays as it is
    onehot = [c for c in out.columns if c.startswith("cat_")]
    assert onehot and all(set(out[c].unique()) <= {0.0, 1.0} for c in onehot)
    assert abs(out["when_month"].mean()) < 1e-9  # derived date parts are scaled


def test_compiled_scaling_skips_what_the_user_scaled() -> None:
    df = _frame()
    steps = _resolve("knn", [_step("m", "minmax_scaler", ["a"])]).steps
    out = compile_pipeline_spec(steps, list(df.columns)).fit_transform(df)
    assert out["a"].min() == 0 and out["a"].max() == 1


def test_principal_components_are_not_scaled_again() -> None:
    df = _frame()
    base = [
        _step("s", "standard_scaler", ["a", "ratio"]),
        _step("p", "pca", ["a", "ratio"], n_components=2),
    ]
    plain = compile_pipeline_spec(base, list(df.columns)).fit_transform(df)
    auto = compile_pipeline_spec(_resolve("knn", base).steps, list(df.columns)).fit_transform(df)
    np.testing.assert_allclose(auto["pca0"], plain["pca0"])


def test_compiled_recipe_pickles_clones_and_keeps_the_guards() -> None:
    from sklearn.base import clone

    df = _frame()
    df.loc[3, "a"] = np.nan
    steps = _resolve("knn", []).steps
    pipe = clone(compile_pipeline_spec(steps, list(df.columns))).fit(df)
    again = pickle.loads(pickle.dumps(pipe))
    row = df.head(1).assign(a=np.nan, extra=1)
    assert again.transform(row).notna().all().all()


def test_non_negative_handling_compiles() -> None:
    from pycaret.steps.recipes import auto_non_negative_step

    df = _frame()
    df["a"] -= 60
    out = compile_pipeline_spec([auto_non_negative_step()], list(df.columns)).fit_transform(df)
    assert (out.to_numpy() >= 0).all()
    pipe = compile_pipeline_spec([auto_non_negative_step()], list(df.columns)).fit(df)
    assert (pipe.transform(df.assign(a=-1e6)).to_numpy() >= 0).all()


def test_scale_sensitive_models_get_better_on_mixed_scales() -> None:
    rng = np.random.default_rng(0)
    n = 300
    df = pd.DataFrame({"signal": rng.normal(size=n), "noise": rng.normal(size=n) * 1e4})
    df["target"] = (df["signal"] > 0).astype(int)
    cols = ["signal", "noise"]

    def acc(steps):
        exp = ClassificationExperiment(
            target="target",
            session_id=0,
            n_jobs=1,
            fold=3,
            custom_preprocessing=compile_pipeline_spec(steps, cols),
        ).fit(df)
        return exp.create_model("knn").metrics.loc["Mean", "Accuracy"]

    assert acc(_resolve("knn", []).steps) > acc([]) + 0.2


def test_dropping_a_monotone_scaler_does_not_change_a_tree() -> None:
    df = _frame(200)
    df["target"] = (df["a"] > 50).astype(int)
    cols = [c for c in df.columns if c != "target"]
    base = [_step("s", "standard_scaler", ["a", "ratio"])]

    def preds(steps):
        exp = ClassificationExperiment(
            target="target",
            session_id=0,
            n_jobs=1,
            fold=3,
            custom_preprocessing=compile_pipeline_spec(steps, cols),
        ).fit(df)
        return exp.create_model("dt").pipeline.predict(df[cols])

    np.testing.assert_array_equal(preds(base), preds(_resolve("dt", base).steps))


# ------------------------------------------------------ what was applied


def test_describe_fitted_lists_every_transformation_in_order() -> None:
    df = _frame()
    df["empty"] = np.nan
    steps = _resolve("knn", [_step("o", "one_hot_encoding", ["cat"])]).steps
    pipe = compile_pipeline_spec(steps, list(df.columns)).fit(df)
    kinds = [(d["kind"], d.get("step_id")) for d in describe_fitted(pipe, steps)]
    assert kinds == [
        ("fill_missing", None),
        ("step", "o"),
        ("auto_prepare", None),
        ("auto_scale", None),
    ]
    scaled = describe_fitted(pipe, steps)[-1]["columns"]
    assert "a" in scaled and "flag" not in scaled
    prep = describe_fitted(pipe, steps)[2]["notes"]
    assert {"code": "all_null_dropped", "column": "empty"} in prep


def test_feature_sources_map_transformed_names_to_the_original_columns() -> None:
    df = _frame()
    steps = [
        _step("o", "one_hot_encoding", ["cat"]),
        _step("r", "rename_columns", ["flag"], mapping={"flag": "yes"}),
        _step("p", "pca", ["a", "ratio"], n_components=1),
    ]
    pipe = compile_pipeline_spec(_resolve("knn", steps).steps, list(df.columns)).fit(df)
    src = feature_sources(pipe, list(df.columns))
    assert src["cat_x"] == ["cat"]
    assert src["yes"] == ["flag"]
    assert src["pca0"] == ["a", "ratio"]
    assert src["when_month"] == ["when"]
