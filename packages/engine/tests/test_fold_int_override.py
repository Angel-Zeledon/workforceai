"""Per-call ``fold=<int>`` override on every CV-running verb.

Bug F2: ``create_model(..., fold=3)`` passed the raw ``int`` through as the
CV splitter and crashed on ``cv.split`` (``AttributeError``). Every verb that
routes through ``create_model`` (compare / ensemble / blend / stack /
calibrate) inherited the crash, and ``tune_model`` silently lost its per-fold
metrics. An int ``fold`` must resolve to a splitter built the same way setup
builds the experiment's own one: ``StratifiedKFold`` for classification,
``KFold`` for regression (both shuffled with the session seed) and the sktime
window splitter for time series.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _clf_frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    X = rng.normal(size=(240, 4))
    y = (X[:, 0] + 0.5 * X[:, 1] + rng.normal(scale=0.5, size=240) > 0).astype(int)
    df = pd.DataFrame(X, columns=["a", "b", "c", "d"])
    df["target"] = y
    return df


def _reg_frame() -> pd.DataFrame:
    rng = np.random.default_rng(1)
    X = rng.normal(size=(240, 4))
    y = 2 * X[:, 0] - X[:, 2] + rng.normal(scale=0.3, size=240)
    df = pd.DataFrame(X, columns=["a", "b", "c", "d"])
    df["target"] = y
    return df


@pytest.fixture(scope="module")
def clf_exp():
    from pycaret.tasks import ClassificationExperiment

    return ClassificationExperiment(target="target", session_id=42, n_jobs=1, fold=5).fit(
        _clf_frame()
    )


@pytest.fixture(scope="module")
def reg_exp():
    from pycaret.tasks import RegressionExperiment

    return RegressionExperiment(target="target", session_id=42, n_jobs=1, fold=5).fit(_reg_frame())


def _n_folds(metrics: pd.DataFrame) -> int:
    return sum(1 for idx in metrics.index if str(idx).startswith("Fold "))


# --------------------------------------------------------------- the resolver


def test_int_fold_resolves_to_stratified_kfold_for_classification(clf_exp):
    from sklearn.model_selection import StratifiedKFold

    cv = clf_exp._resolve_cv(3)
    assert isinstance(cv, StratifiedKFold)
    assert cv.get_n_splits() == 3
    assert cv.shuffle is True
    assert cv.random_state == 42


def test_int_fold_resolves_to_kfold_for_regression(reg_exp):
    from sklearn.model_selection import KFold, StratifiedKFold

    cv = reg_exp._resolve_cv(3)
    assert isinstance(cv, KFold)
    assert not isinstance(cv, StratifiedKFold)
    assert cv.get_n_splits() == 3
    assert cv.shuffle is True
    assert cv.random_state == 42


def test_none_fold_resolves_to_setup_generator(clf_exp):
    assert clf_exp._resolve_cv(None) is clf_exp._fit_state["fold_generator"]


def test_splitter_fold_passes_through(clf_exp):
    from sklearn.model_selection import KFold

    splitter = KFold(n_splits=4)
    assert clf_exp._resolve_cv(splitter) is splitter


@pytest.mark.parametrize("bad", [1, 0, -2, True])
def test_invalid_int_fold_is_rejected(clf_exp, bad):
    from pycaret.core.errors import ConfigurationError

    with pytest.raises(ConfigurationError):
        clf_exp._resolve_cv(bad)


# ------------------------------------------------------------------ the verbs


def test_create_model_fold_int_classification(clf_exp):
    res = clf_exp.create_model("lr", fold=3)
    assert res.metrics is not None
    assert _n_folds(res.metrics) == 3


def test_create_model_fold_int_regression(reg_exp):
    res = reg_exp.create_model("lr", fold=3)
    assert res.metrics is not None
    assert _n_folds(res.metrics) == 3


def test_compare_models_fold_int(clf_exp):
    res = clf_exp.compare_models(include=["lr", "dt"], fold=3, errors="raise")
    assert len(res.leaderboard) == 2


@pytest.mark.parametrize("exp_name", ["clf_exp", "reg_exp"])
def test_tune_model_fold_int_keeps_metrics(request, exp_name):
    exp = request.getfixturevalue(exp_name)
    res = exp.tune_model("dt", fold=3, n_iter=2)
    assert res.metrics is not None
    assert _n_folds(res.metrics) == 3


@pytest.mark.parametrize("exp_name", ["clf_exp", "reg_exp"])
def test_ensemble_model_fold_int(request, exp_name):
    exp = request.getfixturevalue(exp_name)
    base = exp.create_model("dt", cross_validation=False)
    res = exp.ensemble_model(base.pipeline, n_estimators=3, fold=3)
    assert _n_folds(res.metrics) == 3


@pytest.mark.parametrize("exp_name", ["clf_exp", "reg_exp"])
def test_blend_models_fold_int(request, exp_name):
    exp = request.getfixturevalue(exp_name)
    a = exp.create_model("lr", cross_validation=False)
    b = exp.create_model("dt", cross_validation=False)
    res = exp.blend_models([a.pipeline, b.pipeline], fold=3)
    assert _n_folds(res.metrics) == 3


@pytest.mark.parametrize("exp_name", ["clf_exp", "reg_exp"])
def test_stack_models_fold_int(request, exp_name):
    from sklearn.model_selection import KFold

    exp = request.getfixturevalue(exp_name)
    a = exp.create_model("lr", cross_validation=False)
    b = exp.create_model("dt", cross_validation=False)
    res = exp.stack_models([a.pipeline, b.pipeline], fold=3)
    assert _n_folds(res.metrics) == 3
    # The inner stacking CV follows the same resolved splitter.
    inner_cv = res.pipeline.steps[-1][1].cv
    assert isinstance(inner_cv, KFold) or type(inner_cv).__name__ == "StratifiedKFold"
    assert inner_cv.get_n_splits() == 3


def test_calibrate_model_fold_int(clf_exp):
    base = clf_exp.create_model("lr", cross_validation=False)
    res = clf_exp.calibrate_model(base.pipeline, fold=3)
    assert _n_folds(res.metrics) == 3


# ----------------------------------------------------------------- time series


@pytest.fixture(scope="module")
def ts_exp():
    pytest.importorskip("sktime")
    import pycaret.datasets
    from pycaret.tasks import TimeSeriesExperiment

    df = pycaret.datasets.get_data("airline", verbose=False)
    return TimeSeriesExperiment(fh=12, session_id=42, fold=3).fit(df)


@pytest.mark.slow
def test_int_fold_resolves_to_ts_window_splitter(ts_exp):
    setup_cv = ts_exp._fit_state["fold_generator"]
    cv = ts_exp._resolve_cv(2)
    assert type(cv) is type(setup_cv)
    assert cv.get_n_splits(ts_exp._fit_state["y_train"]) == 2


@pytest.mark.slow
def test_ts_create_model_fold_int(ts_exp):
    res = ts_exp.create_model("naive", fold=2)
    assert res.metrics is not None
    assert _n_folds(res.metrics) == 2
