"""Group-aware cross-validation: ``fold_groups`` + group fold strategies.

Rows that share a group label (a patient, a store, a user) must never sit on
both sides of a split, or the scores leak. ``fold_groups`` names those labels;
the engine then keeps every group whole in the train/test split and in every
CV fold of every verb (compare, create, tune, ensemble, blend, stack,
calibrate), and ``finalize_model`` still works on the bound splitters.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.core.errors import ConfigurationError
from sklearn.model_selection import GroupKFold, StratifiedGroupKFold

N_GROUPS = 24


def _frame(task: str) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    n = 360
    X = rng.normal(size=(n, 3))
    if task == "classification":
        y = (X[:, 0] + rng.normal(scale=0.5, size=n) > 0).astype(int)
    else:
        y = 2 * X[:, 0] - X[:, 1] + rng.normal(scale=0.3, size=n)
    df = pd.DataFrame(X, columns=["a", "b", "c"])
    df["patient"] = [f"p{i % N_GROUPS:02d}" for i in range(n)]
    df["target"] = y
    return df


def _exp(task: str, **kwargs):
    from pycaret.tasks import ClassificationExperiment, RegressionExperiment

    cls = ClassificationExperiment if task == "classification" else RegressionExperiment
    params = {"target": "target", "session_id": 42, "n_jobs": 1, "fold": 3}
    params.update(kwargs)
    return cls(**params)


class _RecordingGroupKFold(GroupKFold):
    """GroupKFold that records, per ``split`` call, whether groups arrived and
    whether any validation group also appeared on the training side."""

    calls: list[dict] = []  # class-level: survives the deepcopies sklearn makes

    def split(self, X, y=None, groups=None):
        folds = list(super().split(X, y, groups))
        g = np.asarray(groups)
        leaks = sum(len(set(g[tr]) & set(g[va])) for tr, va in folds)
        type(self).calls.append({"groups": groups is not None, "leaks": leaks})
        yield from folds


def _validation_groups(splitter, X, y) -> list[set]:
    groups = splitter.groups_for(X)
    return [set(groups[va]) for _, va in splitter.split(X, y)]


@pytest.fixture(scope="module")
def clf_exp():
    return _exp("classification", fold_strategy="groupkfold", fold_groups="patient").fit(
        _frame("classification")
    )


@pytest.fixture(scope="module")
def reg_exp():
    return _exp("regression", fold_strategy="groupkfold", fold_groups="patient").fit(
        _frame("regression")
    )


# ------------------------------------------------------------------ setup


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_group_column_is_not_a_feature(task, clf_exp, reg_exp):
    exp = clf_exp if task == "classification" else reg_exp
    assert "patient" not in exp.X_train.columns
    assert "patient" not in exp._fit_state["X_train_transformed"].columns
    assert exp._fit_state["fold_groups_column"] == "patient"


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_train_test_split_keeps_groups_whole(task, clf_exp, reg_exp):
    exp = clf_exp if task == "classification" else reg_exp
    groups = exp._fit_state["fold_groups"]
    train_groups = set(groups.loc[exp.X_train.index])
    test_groups = set(groups.loc[exp.X_test.index])
    assert train_groups and test_groups
    assert not train_groups & test_groups


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_no_group_in_more_than_one_validation_fold(task, clf_exp, reg_exp):
    exp = clf_exp if task == "classification" else reg_exp
    cv = exp._resolve_cv(None)
    assert isinstance(cv.splitter, GroupKFold)
    X = exp._fit_state["X_train_transformed"]
    y = exp._fit_state["y_train_transformed"]
    folds = _validation_groups(cv, X, y)
    assert len(folds) == 3
    seen: set = set()
    for fold_groups in folds:
        assert not seen & fold_groups
        seen |= fold_groups
    # and no validation group is ever trained on in the same fold
    groups = cv.groups_for(X)
    for tr, va in cv.split(X, y):
        assert not set(groups[tr]) & set(groups[va])


def test_fold_int_override_stays_group_aware(clf_exp):
    cv = clf_exp._resolve_cv(4)
    assert isinstance(cv.splitter, GroupKFold)
    assert cv.get_n_splits() == 4
    X = clf_exp._fit_state["X_train_transformed"]
    groups = cv.groups_for(X)
    for tr, va in cv.split(X, clf_exp._fit_state["y_train_transformed"]):
        assert not set(groups[tr]) & set(groups[va])


def test_stratified_group_kfold_for_classification():
    exp = _exp("classification", fold_strategy="stratifiedgroupkfold", fold_groups="patient").fit(
        _frame("classification")
    )
    cv = exp._resolve_cv(None)
    assert isinstance(cv.splitter, StratifiedGroupKFold)
    assert cv.splitter.shuffle is True and cv.splitter.random_state == 42
    X = exp._fit_state["X_train_transformed"]
    groups = cv.groups_for(X)
    for tr, va in cv.split(X, exp._fit_state["y_train_transformed"]):
        assert not set(groups[tr]) & set(groups[va])


def test_array_like_fold_groups_aligned_with_data():
    df = _frame("regression")
    labels = df.pop("patient").to_numpy()
    exp = _exp("regression", fold_strategy="groupkfold", fold_groups=labels).fit(df)
    groups = exp._fit_state["fold_groups"]
    assert exp._fit_state["fold_groups_column"] is None
    assert not set(groups.loc[exp.X_train.index]) & set(groups.loc[exp.X_test.index])
    assert list(groups.loc[df.index]) == list(labels)


def test_predict_on_new_data_that_still_has_the_group_column(clf_exp):
    model = clf_exp.create_model("lr").pipeline
    new = _frame("classification").drop(columns=["target"]).head(5)
    assert len(model.predict(new)) == 5


# ------------------------------------------------------------ validation


@pytest.mark.parametrize(
    ("task", "kwargs", "match"),
    [
        ("regression", {"fold_strategy": "groupkfold"}, "fold_groups"),
        (
            "classification",
            {"fold_strategy": "stratifiedgroupkfold"},
            "fold_groups",
        ),
        ("regression", {"fold_groups": "patient"}, "fold_strategy"),
        ("classification", {"fold_groups": "patient"}, "fold_strategy"),
        (
            "regression",
            {"fold_strategy": "stratifiedgroupkfold", "fold_groups": "patient"},
            "classification",
        ),
        ("regression", {"fold_strategy": "groupkfold", "fold_groups": "nope"}, "nope"),
        ("regression", {"fold_strategy": "groupkfold", "fold_groups": "target"}, "target"),
        ("regression", {"fold_strategy": "groupkfold", "fold_groups": [1, 2, 3]}, "rows"),
    ],
)
def test_invalid_group_configs_raise_clearly(task, kwargs, match):
    with pytest.raises(ConfigurationError, match=match):
        _exp(task, **kwargs).fit(_frame(task))


def test_missing_group_labels_raise():
    df = _frame("regression")
    df.loc[3, "patient"] = None
    with pytest.raises(ConfigurationError, match="missing"):
        _exp("regression", fold_strategy="groupkfold", fold_groups="patient").fit(df)


def test_too_few_groups_for_the_folds_raise():
    df = _frame("regression")
    df["patient"] = [f"p{i % 4}" for i in range(len(df))]
    with pytest.raises(ConfigurationError, match="groups"):
        _exp("regression", fold_strategy="groupkfold", fold_groups="patient", fold=5).fit(df)


# ------------------------------------------------------------------ verbs


def _check_calls():
    calls = _RecordingGroupKFold.calls
    assert calls, "the group splitter was never used"
    assert all(c["groups"] for c in calls)
    assert sum(c["leaks"] for c in calls) == 0


@pytest.fixture
def recording():
    _RecordingGroupKFold.calls = []
    yield _RecordingGroupKFold(n_splits=3)
    _RecordingGroupKFold.calls = []


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_create_model_uses_groups(task, clf_exp, reg_exp, recording):
    exp = clf_exp if task == "classification" else reg_exp
    res = exp.create_model("dt", fold=recording)
    assert res.metrics is not None
    _check_calls()


def test_compare_models_uses_groups(clf_exp, recording):
    clf_exp.compare_models(include=["lr", "dt"], fold=recording)
    _check_calls()


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_tune_model_uses_groups(task, clf_exp, reg_exp, recording):
    exp = clf_exp if task == "classification" else reg_exp
    res = exp.tune_model("dt", fold=recording, n_iter=2)
    assert res.metrics is not None
    _check_calls()


def test_ensemble_model_uses_groups(reg_exp, recording):
    reg_exp.ensemble_model("dt", n_estimators=3, fold=recording)
    _check_calls()


def test_blend_models_uses_groups(clf_exp, recording):
    clf_exp.blend_models(["lr", "dt"], fold=recording)
    _check_calls()


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_stack_models_uses_groups_inside_and_outside(task, clf_exp, reg_exp, recording):
    exp = clf_exp if task == "classification" else reg_exp
    first = "lr" if task == "classification" else "lr"
    res = exp.stack_models([first, "dt"], fold=recording)
    _check_calls()
    # The stack's own (inner) splitter is group-bound too.
    stack = res.pipeline.steps[-1][1]
    assert hasattr(stack.cv, "groups_for")


def test_stack_with_default_cv_is_group_bound_and_finalizes(clf_exp):
    res = clf_exp.stack_models(["lr", "dt"])
    stack = res.pipeline.steps[-1][1]
    assert isinstance(stack.cv.splitter, GroupKFold)
    final = clf_exp.finalize_model(res.pipeline)
    assert final.pipeline is not None


def test_calibrate_model_uses_groups(clf_exp, recording):
    clf_exp.calibrate_model("lr", fold=recording)
    _check_calls()


# ----------------------------------------------------- per-call groups=


def test_per_call_groups_override_by_column(clf_exp):
    # Re-group by a coarser label taken from a feature column.
    res = clf_exp.create_model("lr", groups="patient")
    assert res.metrics is not None
    cv = clf_exp._resolve_cv(None, groups="patient")
    assert isinstance(cv.splitter, GroupKFold)


def test_per_call_groups_array_matches_training_rows(reg_exp, recording):
    n = len(reg_exp._fit_state["X_train_transformed"])
    labels = np.arange(n) % 6
    reg_exp.create_model("dt", fold=recording, groups=labels)
    _check_calls()
    with pytest.raises(ConfigurationError, match="training rows"):
        reg_exp.create_model("dt", groups=labels[:-1])


def test_per_call_groups_need_a_group_strategy_or_splitter():
    df = _frame("regression")
    exp = _exp("regression").fit(df.drop(columns=["patient"]))
    n = len(exp._fit_state["X_train_transformed"])
    with pytest.raises(ConfigurationError, match="group"):
        exp.create_model("dt", groups=np.arange(n) % 6)
    # an explicit group splitter is fine
    res = exp.create_model("dt", fold=GroupKFold(n_splits=3), groups=np.arange(n) % 6)
    assert res.metrics is not None


def test_non_group_experiment_is_unchanged():
    from sklearn.model_selection import KFold

    exp = _exp("regression").fit(_frame("regression").drop(columns=["patient"]))
    cv = exp._resolve_cv(None)
    assert type(cv) is KFold
    assert exp._fit_state["fold_groups"] is None


# --------------------------------------------------------------- time series


def test_time_series_rejects_groups():
    from pycaret.tasks import TimeSeriesExperiment

    exp = TimeSeriesExperiment(fold_strategy="groupkfold")
    with pytest.raises(ConfigurationError, match="time series"):
        exp._check_fold_strategy_for_time_series()
    with pytest.raises(ConfigurationError, match="time series"):
        exp._resolve_cv(3, groups=[1, 2, 3])


# --------------------------------------------------------------- describe


def test_describe_exposes_group_settings():
    from pycaret.api.describe import describe_setup_params
    from pycaret.core.tasks import TaskType

    def by_name(task):
        return {p.name: p for p in describe_setup_params(task).parameters}

    clf = by_name(TaskType.CLASSIFICATION)
    assert "stratifiedgroupkfold" in clf["fold_strategy"].choices
    assert "groupkfold" in clf["fold_strategy"].choices
    assert clf["fold_groups"].kind.value == "column"
    reg = by_name(TaskType.REGRESSION)
    assert "groupkfold" in reg["fold_strategy"].choices
    assert "stratifiedgroupkfold" not in reg["fold_strategy"].choices
    assert "fold_groups" in reg
    ts = by_name(TaskType.TIME_SERIES)
    assert "fold_groups" not in ts
    assert not {"groupkfold", "stratifiedgroupkfold"} & set(ts["fold_strategy"].choices)
