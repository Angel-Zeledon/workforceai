"""Cross-validation refits the whole recipe (preprocessing + model) in every fold."""

from __future__ import annotations

import pickle

import numpy as np
import pandas as pd
import pycaret.steps  # noqa: F401  (registers the catalogue)
import pytest
from pycaret.core.errors import PredictSchemaError
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret.tasks import ClassificationExperiment, RegressionExperiment
from sklearn.base import BaseEstimator, TransformerMixin, clone
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

FITS: list[int] = []


class _Spy(TransformerMixin, BaseEstimator):
    """Counts its fits and how many rows each one saw."""

    def fit(self, X, y=None):  # noqa: N803
        FITS.append(len(X))
        self.seen_ = len(X)
        self.feature_names_in_ = np.asarray(X.columns, dtype=object)
        return self

    def transform(self, X):  # noqa: N803
        return X

    def get_feature_names_out(self, input_features=None):
        return self.feature_names_in_


@pytest.fixture(autouse=True)
def _reset_fits():
    FITS.clear()


def _data(n: int = 120, seed: int = 0, *, regression: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(
        {
            "a": rng.normal(size=n),
            "b": rng.normal(size=n) * 1000,
            "cat": rng.choice(["x", "y", "z"], n),
        }
    )
    signal = df["a"] + (df["cat"] == "x") * 1.0 + rng.normal(scale=0.5, size=n)
    df["target"] = signal if regression else (signal > 0.3).astype(int)
    return df


def _spy_exp(df: pd.DataFrame, cls=ClassificationExperiment, **kw):
    exp = cls(
        target="target",
        session_id=0,
        n_jobs=1,
        fold=kw.pop("fold", 4),
        custom_preprocessing=Pipeline([("spy", _Spy())]).set_output(transform="pandas"),
        **kw,
    )
    return exp.fit(df)


def _spec_exp(df: pd.DataFrame, steps: list[dict], cls=ClassificationExperiment, **kw):
    cols = [c for c in df.columns if c != "target"]
    exp = cls(
        target="target",
        session_id=0,
        n_jobs=1,
        fold=kw.pop("fold", 4),
        custom_preprocessing=compile_pipeline_spec(steps, cols),
        **kw,
    )
    return exp.fit(df)


def _scale(*cols: str) -> dict:
    return {"id": "s", "type": "standard_scaler", "columns": list(cols), "params": {}}


# ------------------------------------------------------------ create_model


def test_create_model_refits_the_recipe_on_each_folds_training_rows() -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]])
    n_train = len(exp.X_train)
    FITS.clear()
    exp.create_model("lr")
    assert len(FITS) == 4
    assert all(n < n_train for n in FITS)


def test_every_model_of_a_comparison_shares_the_fold_fits() -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]])
    FITS.clear()
    exp.compare_models(include=["lr", "nb", "dt"])
    assert len(FITS) == 4, "the folds are the same, so the recipe is fitted once per fold"


def test_feature_selection_on_noise_no_longer_looks_predictive() -> None:
    rng = np.random.default_rng(1)
    cols = [f"f{i}" for i in range(200)]
    df = pd.DataFrame(rng.normal(size=(160, 200)), columns=cols)
    df["target"] = rng.integers(0, 2, 160)
    steps = [{"id": "fs", "type": "feature_selection", "columns": cols, "params": {}}]
    exp = _spec_exp(df, steps, fold=5)
    auc = exp.create_model("lr").metrics.loc["Mean", "AUC"]
    assert auc < 0.65  # 0.75+ when the selection saw the validation rows


def test_target_encoding_of_a_noise_column_scores_at_chance() -> None:
    rng = np.random.default_rng(0)
    n = 200
    df = pd.DataFrame({"noise": rng.integers(0, 60, n).astype(str), "x": rng.normal(size=n)})
    df["target"] = rng.integers(0, 2, n)
    steps = [{"id": "te", "type": "target_encoding", "columns": ["noise"], "params": {}}]
    exp = _spec_exp(df, steps, fold=5)
    auc = exp.create_model("rf").metrics.loc["Mean", "AUC"]
    assert auc < 0.58  # 0.64 when the encoding saw the validation rows


def test_classic_preprocessing_flags_are_refitted_per_fold_too() -> None:
    df = _data()
    exp = ClassificationExperiment(
        target="target", session_id=0, n_jobs=1, fold=3, normalize=True, feature_selection=True
    ).fit(df)
    res = exp.create_model("lr")
    assert res.metrics.loc["Mean", "Accuracy"] > 0.6
    assert len(res.pipeline.predict(df.drop(columns="target"))) == len(df)


def test_duplicate_row_index_still_cross_validates() -> None:
    df = _data(60)
    df = pd.concat([df, df.sample(frac=1, random_state=1)])  # every label twice
    exp = _spec_exp(df, [_scale("a", "b")])
    assert exp.create_model("lr").metrics.loc["Mean", "Accuracy"] > 0.5


# ------------------------------------------------------------------- tuning


@pytest.mark.parametrize("algorithm", ["random", "grid"])
def test_tuning_searches_on_raw_folds_and_reports_plain_parameter_names(algorithm) -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]], fold=3)
    FITS.clear()
    tuned = exp.tune_model(
        "lr", n_iter=3, search_algorithm=algorithm, custom_grid={"C": [0.01, 1.0, 10.0]}
    )
    assert set(tuned.best_params) == {"C"}
    assert all(set(p) == {"C"} for p in tuned.cv_results["params"])
    assert "param_C" in tuned.cv_results.columns
    # One recipe fit per fold, whatever the number of candidates.
    assert len(FITS) == 3
    assert tuned.pipeline.steps[-1][0] == "lr"
    assert isinstance(tuned.pipeline.steps[-1][1], LogisticRegression)
    assert tuned.pipeline.steps[-1][1].C == tuned.best_params["C"]
    assert tuned.metrics.loc["Mean", "Accuracy"] > 0.5


def test_optuna_tuning_uses_raw_folds_and_plain_names() -> None:
    pytest.importorskip("optuna")
    exp = _spy_exp(_data()[["a", "b", "target"]], fold=3)
    FITS.clear()
    tuned = exp.tune_model(
        "lr", n_iter=3, search_algorithm="optuna", custom_grid={"C": [0.01, 1.0, 10.0]}
    )
    assert set(tuned.best_params) == {"C"}
    assert set(tuned.search.study.best_params) == {"C"}
    assert len(FITS) == 3


def test_tuning_a_pipeline_keeps_that_pipelines_recipe() -> None:
    df = _data()
    model = _spec_exp(df, [_scale("a", "b")]).create_model("lr").pipeline
    plain = _spec_exp(df, [])
    tuned = plain.tune_model(model, n_iter=2, custom_grid={"C": [0.1, 1.0]})
    assert "s" in tuned.pipeline.named_steps
    assert len(tuned.pipeline.predict(df.drop(columns="target").head(5))) == 5


def test_tuning_with_a_stochastic_recipe_keeps_the_recipe_the_model_was_fitted_on() -> None:
    df = _data(300)
    steps = [{"id": "q", "type": "quantile_transformer", "columns": ["a", "b"], "params": {}}]
    exp = _spec_exp(df, steps, fold=3)
    tuned = exp.tune_model("lr", n_iter=2, custom_grid={"C": [0.1, 1.0]})
    Xt = tuned.pipeline[:-1].transform(exp.X_train)
    assert list(Xt.columns) == list(tuned.pipeline.steps[-1][1].feature_names_in_)


# --------------------------------------------------------- bag / boost / blend


@pytest.mark.parametrize("method", ["Bagging", "Boosting"])
def test_bag_and_boost_cross_validate_the_recipe(method) -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]], fold=3)
    FITS.clear()
    res = exp.ensemble_model("dt", method=method, n_estimators=3)
    assert len(FITS) == 3
    assert res.metrics.loc["Mean", "Accuracy"] > 0.5


def test_bagging_a_pipeline_keeps_its_own_recipe() -> None:
    df = _data()
    model = _spec_exp(df, [_scale("a", "b")]).create_model("lr").pipeline
    res = _spec_exp(df, []).ensemble_model(model, n_estimators=3)
    assert "s" in res.pipeline.named_steps


def test_blending_same_recipe_members_keeps_one_shared_preprocessing() -> None:
    df = _data()
    exp = _spec_exp(df, [_scale("a", "b")])
    members = [exp.create_model(m).pipeline for m in ("lr", "nb")]
    # Members are loaded from storage in the app: equality is by content.
    members = [pickle.loads(pickle.dumps(m)) for m in members]
    res = exp.blend_models(members, method="soft")
    assert "s" in res.pipeline.named_steps
    assert type(res.pipeline.steps[-1][1].estimators_[0]) is LogisticRegression


def test_blending_members_with_different_recipes_feeds_raw_rows_to_each() -> None:
    df = _data()
    m1 = _spec_exp(df, [_scale("a", "b")]).create_model("lr").pipeline
    plain = _spec_exp(df, [])
    m2 = plain.create_model("nb").pipeline
    res = plain.blend_models([m1, m2], method="soft")
    X = df.drop(columns="target").head(20)
    expected = (m1.predict_proba(X) + m2.predict_proba(X)) / 2
    np.testing.assert_allclose(res.pipeline.predict_proba(X), expected, atol=1e-6)
    assert res.metrics.loc["Mean", "Accuracy"] > 0.5
    # Raw columns in, extra ones ignored, gaps filled, a missing one is typed.
    row = X.head(1).assign(extra="ignored", a=np.nan)[["extra", "cat", "b", "a"]]
    assert len(res.pipeline.predict(row)) == 1
    with pytest.raises(PredictSchemaError) as err:
        res.pipeline.predict(X.drop(columns="cat"))
    assert err.value.code == "predict_missing_columns"
    # The artifact carries no training cache.
    blob = pickle.dumps(res.pipeline)
    assert b"CachedRecipe" not in blob
    np.testing.assert_allclose(pickle.loads(blob).predict_proba(X), expected, atol=1e-6)


def test_blending_regressors_with_different_recipes() -> None:
    df = _data(regression=True)
    m1 = _spec_exp(df, [_scale("a", "b")], RegressionExperiment).create_model("ridge").pipeline
    plain = _spec_exp(df, [], RegressionExperiment)
    m2 = plain.create_model("dt").pipeline
    res = plain.blend_models([m1, m2])
    X = df.drop(columns="target").head(10)
    np.testing.assert_allclose(
        res.pipeline.predict(X), (m1.predict(X) + m2.predict(X)) / 2, atol=1e-6
    )


# --------------------------------------------------------------- stack / calibrate


def test_stacking_refits_the_recipe_in_the_inner_folds() -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]], fold=3)
    n_train = len(exp.X_train)
    FITS.clear()
    res = exp.stack_models(["lr", "nb"])
    # Inner folds of the outer folds: fits on far fewer rows than an outer fold.
    assert min(FITS) < n_train * 0.5
    # Same recipe everywhere: one shared preprocessing, bare members (as before).
    assert res.pipeline.steps[0][0] == "spy"
    assert type(res.pipeline.steps[-1][1].estimators_[0]) is LogisticRegression
    assert len(res.pipeline.predict(exp.X_test)) == len(exp.X_test)


def test_stacking_shared_artifact_is_self_contained() -> None:
    df = _data()
    exp = _spec_exp(df, [_scale("a", "b")])
    res = exp.stack_models(["lr", "nb"])
    X = df.drop(columns="target")
    assert res.metrics.loc["Mean", "Accuracy"] > 0.5
    assert (res.pipeline.predict(X) == df["target"]).mean() > 0.6
    assert b"CachedRecipe" not in pickle.dumps(res.pipeline)
    # It can be refitted as a whole (trial CV endpoint, finalize).
    clone(res.pipeline).fit(exp.X_train, exp.y_train)


def test_stacking_members_with_different_recipes() -> None:
    df = _data()
    m1 = _spec_exp(df, [_scale("a", "b")]).create_model("lr").pipeline
    plain = _spec_exp(df, [])
    res = plain.stack_models([m1, "nb"])
    X = df.drop(columns="target").head(8)
    assert len(res.pipeline.predict(X.assign(extra=1))) == 8
    members = res.pipeline.steps[-1][1].estimators_
    assert "s" in members[0].named_steps and "s" not in members[1].named_steps
    assert b"CachedRecipe" not in pickle.dumps(res.pipeline)


def test_calibration_refits_the_recipe_in_its_folds() -> None:
    exp = _spy_exp(_data()[["a", "b", "target"]], fold=3)
    n_train = len(exp.X_train)
    FITS.clear()
    res = exp.calibrate_model("nb")
    assert min(FITS) < n_train * 0.5
    proba = res.pipeline.predict_proba(exp.X_test)
    assert proba.shape == (len(exp.X_test), 2)
    assert b"CachedRecipe" not in pickle.dumps(res.pipeline)


# ------------------------------------------------------------------ finalize


def test_finalize_refits_the_recipe_on_every_row() -> None:
    df = _data()[["a", "b", "target"]]
    exp = _spy_exp(df)
    pipe = exp.create_model("lr").pipeline
    FITS.clear()
    final = exp.finalize_model(pipe)
    assert FITS == [len(df)]
    assert final.pipeline.steps[0][1].seen_ == len(df)
    assert pipe.steps[0][1].seen_ < len(df), "the input is left untouched"


def test_finalize_an_ensemble_of_different_recipes() -> None:
    df = _data()
    m1 = _spec_exp(df, [_scale("a", "b")]).create_model("lr").pipeline
    plain = _spec_exp(df, [])
    res = plain.blend_models([m1, "nb"], method="soft")
    final = plain.finalize_model(res.pipeline).pipeline
    X = df.drop(columns="target").head(5)
    assert len(final.predict(X)) == 5
    assert "s" in final.steps[-1][1].estimators_[0].named_steps
