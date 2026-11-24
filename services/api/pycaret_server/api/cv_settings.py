"""Validation of cross-validation settings: fold count, fold strategy, fold groups.

Two surfaces carry them:

- a classic experiment's ``setup_params`` (``fold`` / ``fold_strategy`` /
  ``fold_groups`` go straight to the engine's ``Experiment`` constructor);
- a Pipeline Studio selection's ``model_selection.validation`` block, which
  ``validation_setup_params`` turns into the same setup params at execute.

``fold_groups`` names the column that says which group each row belongs to (a
patient, a store, a user). The engine keeps every group whole in the
train/test split and in every CV fold and drops the column from the features,
so it can't be the target or a column a pipeline step works on. Group-aware CV
does not apply to time series (folds follow time order) or to unsupervised
tasks (no CV).

Mirrored by ``apps/web/src/components/ValidationSettings.helpers.ts``.
"""

from __future__ import annotations

from typing import Any

from pycaret.core.tasks import TaskType

from pycaret_server.errors import ApiError

VALIDATION_KEYS = ("fold", "fold_strategy", "fold_groups")
#: ``validation.drop_rare_classes``: leave out classes with a single row (they
#: cannot be in both the training and the test part). Not an engine argument.
DROP_RARE_CLASSES = "drop_rare_classes"
#: ``validation.drop_text_target`` (regression): leave out the rows whose target
#: is text in a column of numbers ("N/D"). Not an engine argument.
DROP_TEXT_TARGET = "drop_text_target"
GROUP_FOLD_STRATEGIES = ("groupkfold", "stratifiedgroupkfold")
MIN_CV_FOLDS, MAX_CV_FOLDS = 2, 20
_STRATEGIES: dict[TaskType, tuple[str, ...]] = {
    TaskType.CLASSIFICATION: ("stratifiedkfold", "kfold", "groupkfold", "stratifiedgroupkfold"),
    TaskType.REGRESSION: ("kfold", "groupkfold"),
}
_TS_GROUPS = (
    "group-aware cross-validation is not available for time series: folds must follow time order"
)


def _unprocessable(code: str, detail: str, **params: object) -> ApiError:
    return ApiError(422, code, detail, **params)


def _task(task: str) -> TaskType | None:
    try:
        return TaskType(task)
    except ValueError:
        return None


def fold_strategies(task: str) -> tuple[str, ...]:
    """``fold_strategy`` values the Studio offers for ``task`` (empty: no CV choice)."""
    parsed = _task(task)
    return _STRATEGIES.get(parsed, ()) if parsed is not None else ()


def check_group_settings(
    task: str,
    settings: dict[str, Any],
    *,
    where: str,
    target: str | None = None,
    columns: list[str] | None = None,
    steps: list[dict[str, Any]] | None = None,
) -> None:
    """Raise 422 when ``fold_strategy`` / ``fold_groups`` can't work for ``task``.

    Only the group-related rules are checked, so classic ``setup_params`` that
    never mention groups keep their current (unvalidated) behaviour.
    ``columns`` (the dataset's) and ``steps`` (the pipeline's) are checked
    when given.
    """
    strategy = settings.get("fold_strategy")
    groups = settings.get("fold_groups")
    is_group = isinstance(strategy, str) and strategy in GROUP_FOLD_STRATEGIES
    if groups is None and not is_group:
        return
    parsed = _task(task)
    if parsed == TaskType.TIME_SERIES:
        raise _unprocessable(
            "where_ts_groups", f"{where}: {_TS_GROUPS}", where=where, ts_groups=_TS_GROUPS
        )
    if parsed not in _STRATEGIES:
        raise _unprocessable(
            "where_group_aware_cross_validation_only_applies",
            f"{where}: group-aware cross-validation only applies to classification and regression",
            where=where,
        )
    if strategy == "stratifiedgroupkfold" and parsed != TaskType.CLASSIFICATION:
        raise _unprocessable(
            "where_fold_strategy_stratifiedgroupkfold_is_only",
            f"{where}: fold_strategy 'stratifiedgroupkfold' is only for classification; "
            "use 'groupkfold'",
            where=where,
        )
    if groups is None:
        raise _unprocessable(
            "where_fold_strategy_strategy_needs_fold_groups",
            f"{where}: fold_strategy {strategy!r} needs fold_groups, the column that says "
            "which group each row belongs to",
            where=where,
            strategy=strategy,
        )
    if not isinstance(groups, str) or not groups.strip():
        raise _unprocessable(
            "where_fold_groups_must_be_a_column",
            f"{where}: fold_groups must be a column name",
            where=where,
        )
    if not is_group:
        choices = " or ".join(repr(s) for s in GROUP_FOLD_STRATEGIES if s in _STRATEGIES[parsed])
        raise _unprocessable(
            "where_fold_groups_is_set_but_fold",
            f"{where}: fold_groups is set but fold_strategy {strategy!r} ignores groups; "
            f"use {choices}",
            where=where,
            strategy=strategy,
            choices=choices,
        )
    if target is not None and groups == target:
        raise _unprocessable(
            "where_fold_groups_groups_is_the_target",
            f"{where}: fold_groups {groups!r} is the target column; pick the column that "
            "identifies each row's group",
            where=where,
            groups=groups,
        )
    if columns is not None and groups not in columns:
        raise _unprocessable(
            "where_fold_groups_column_groups_does_not",
            f"{where}: fold_groups column {groups!r} does not exist in the dataset",
            where=where,
            groups=groups,
        )
    for step in steps or []:
        if step.get("enabled", True) and groups in (step.get("columns") or []):
            raise _unprocessable(
                "where_column_groups_is_the_group_column",
                f"{where}: column {groups!r} is the group column, so pipeline step "
                f"{step.get('id')!r} can't use it (it is removed from the features)",
                where=where,
                groups=groups,
                get=step.get("id"),
            )


def _int_in(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def validate_validation_block(task: str, block: Any) -> None:
    """Raise 422 for a malformed ``model_selection.validation`` block."""
    where = "model_selection.validation"
    parsed = _task(task)
    if parsed == TaskType.TIME_SERIES:
        raise _unprocessable(
            "where_does_not_apply_to_time_series",
            f"{where} does not apply to time series; set the folds under model_selection.forecast",
            where=where,
        )
    if parsed not in _STRATEGIES:
        raise _unprocessable(
            "where_only_applies_to_classification_and_regress",
            f"{where} only applies to classification and regression tasks",
            where=where,
        )
    if not isinstance(block, dict):
        raise _unprocessable("where_must_be_an_object", f"{where} must be an object", where=where)
    unknown = set(block) - {*VALIDATION_KEYS, DROP_RARE_CLASSES, DROP_TEXT_TARGET}
    if unknown:
        raise _unprocessable(
            "where_unknown_keys_unknown",
            f"{where}: unknown keys {sorted(unknown)}",
            where=where,
            unknown=sorted(unknown),
        )
    if "fold" in block and not _int_in(block["fold"], MIN_CV_FOLDS, MAX_CV_FOLDS):
        raise _unprocessable(
            "where_fold_must_be_an_integer_from",
            f"{where}: fold must be an integer from {MIN_CV_FOLDS} to {MAX_CV_FOLDS}",
            where=where,
            min_cv_folds=MIN_CV_FOLDS,
            max_cv_folds=MAX_CV_FOLDS,
        )
    if not isinstance(block.get(DROP_RARE_CLASSES, False), bool):
        raise _unprocessable(
            "validation_drop_rare_classes_must_be_boolean",
            f"{where}: {DROP_RARE_CLASSES} must be true or false",
            where=where,
        )
    if not isinstance(block.get(DROP_TEXT_TARGET, False), bool):
        raise _unprocessable(
            "validation_drop_text_target_must_be_boolean",
            f"{where}: {DROP_TEXT_TARGET} must be true or false",
            where=where,
        )
    strategy = block.get("fold_strategy")
    if strategy is not None and strategy not in _STRATEGIES[parsed]:
        raise _unprocessable(
            "where_fold_strategy_must_be_one_of",
            f"{where}: fold_strategy must be one of {list(_STRATEGIES[parsed])} for {task}",
            where=where,
            value=list(_STRATEGIES[parsed]),
            task=task,
        )
    check_group_settings(task, block, where=where)


def validation_setup_params(task: str, selection: dict[str, Any] | None) -> dict[str, Any]:
    """Experiment setup params a selection's ``validation`` block implies (``{}`` if none).

    Like the forecast settings, these are constructor arguments of the
    engine's ``Experiment``, so they ride on the run's setup params rather than
    on each trial's plan params.
    """
    block = (selection or {}).get("validation")
    if not block or _task(task) not in _STRATEGIES:
        return {}
    out = {k: block[k] for k in VALIDATION_KEYS if block.get(k) is not None}
    if block.get(DROP_RARE_CLASSES) and _task(task) == TaskType.CLASSIFICATION:
        from pycaret_server.runs.preflight import DROP_RARE_KEY

        out[DROP_RARE_KEY] = True
    if block.get(DROP_TEXT_TARGET) and _task(task) == TaskType.REGRESSION:
        from pycaret_server.runs.preflight import DROP_TEXT_KEY

        out[DROP_TEXT_KEY] = True
    return out
