"""What is wrong with a run, told before it trains, with the fix next to it.

``runs.preflight`` repairs or refuses the data inside the worker. This module
asks the same questions earlier, on the data the run will use, and adds the
ones only a whole run can answer: do the steps work on this data, are the
hyperparameters possible, is each chosen algorithm suited to it. The result is
a list of :class:`Issue`, each with a severity, a machine-readable code (texts
in ``errors:codes.*`` for what blocks, ``errors:notes.*`` for warnings) and
*fixes*: changes the editor can apply in one click.

Severities: ``block`` (the run would fail or mean nothing: it is refused),
``model`` (this algorithm will fail or is pointless here; the others can run)
and ``warning`` (it runs; the user should know).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status
from pycaret.core.tasks import TaskType
from pycaret.steps.base import STEP_REGISTRY, canonical_step_type

from pycaret_server.errors import ApiError, coded_params
from pycaret_server.runs.preflight import MIN_ROWS, preflight_supervised
from pycaret_server.runs.suitability import model_issues, train_rows

_log = logging.getLogger(__name__)
_UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_ENTITY
_SUPERVISED = ("classification", "regression")
#: Rows the steps are tried on; enough to meet every failure a fit can have.
DRY_RUN_ROWS = 2000
#: Below this a score is a rough guess.
FEW_ROWS = 50
#: Share of the most frequent class above which accuracy says little.
IMBALANCED = 0.9

Fix = dict[str, Any]


@dataclass
class Issue:
    """One problem, its severity and the one-click changes that solve it."""

    code: str
    severity: str
    params: dict[str, Any] = field(default_factory=dict)
    model_id: str | None = None
    step_id: str | None = None
    fixes: list[Fix] = field(default_factory=list)
    #: English text, for API clients without the web's catalogue.
    message: str = ""
    #: The error a blocking issue is refused with.
    error: ApiError | None = None

    def to_json(self) -> dict[str, Any]:
        """JSON shape of the preflight endpoint."""
        return {
            "code": self.code,
            "severity": self.severity,
            "params": self.params,
            "model_id": self.model_id,
            "step_id": self.step_id,
            "fixes": self.fixes,
            "message": self.message,
        }


def _fix(action: str, **params: Any) -> Fix:
    return {"action": action, "params": params}


def _block(error: ApiError, fixes: list[Fix] | None = None) -> Issue:
    return Issue(
        code=error.code,
        severity="block",
        params=dict(error.params),
        step_id=error.params.get("step_id") or None,
        fixes=fixes or [],
        message=str(error.detail),
        error=error,
    )


def _from_exception(exc: BaseException, fixes: list[Fix] | None = None) -> Issue | None:
    """A blocking issue for a coded exception; ``None`` when it carries no code."""
    if isinstance(exc, ApiError):
        return _block(exc, fixes)
    code, params = coded_params(exc)
    if code is None:
        return None
    issue = Issue(code=code, severity="block", params=params, fixes=fixes or [], message=str(exc))
    issue.step_id = params.get("step_id") or None
    issue.error = _as_api_error(code, str(exc), params)
    return issue


def _as_api_error(code: str, message: str, params: dict[str, Any]) -> ApiError:
    error = ApiError(_UNPROCESSABLE, code, message)
    error.params = dict(params)
    return error


def _warn(code: str, *, fixes: list[Fix] | None = None, **params: Any) -> Issue:
    return Issue(code=code, severity="warning", params=params, fixes=fixes or [])


# ------------------------------------------------------------------- entry


def run_preflight(
    df: pd.DataFrame,
    *,
    task: str,
    target: str | None,
    selection: dict[str, Any] | None = None,
    setup_params: dict[str, Any] | None = None,
    steps: list[dict[str, Any]] | None = None,
) -> list[Issue]:
    """Every issue of running this pipeline on ``df``, most severe first."""
    selection = dict(selection or {})
    setup = dict(setup_params or {})
    steps = [s for s in steps or [] if isinstance(s, dict) and s.get("enabled", True)]
    issues: list[Issue] = []
    issues += _step_issues(task, steps)
    data = df
    folds = _folds(setup)
    if task in _SUPERVISED:
        issues += _group_issues(df, setup)
        issues += _time_issues(df, setup, target, steps)
        data, found = _supervised_data(df, target, task, setup, steps)
        issues += found
    elif task == TaskType.TIME_SERIES.value:
        from pycaret_server.runs.ts_preflight import time_series_issues

        data, found = time_series_issues(
            df,
            target,
            setup,
            steps,
            _block,
            _from_exception,
            _warn,
            selected=[e["id"] for e in _entries(selection)],
        )
        issues += found
    elif task in (TaskType.CLUSTERING.value, TaskType.ANOMALY.value):
        data, found = _unsupervised_data(df, task, setup, steps)
        issues += found
    if task != TaskType.TIME_SERIES.value and not _blocked(issues):
        issues += _dry_run(data, target if task in _SUPERVISED else None, steps)
    issues += _selected_model_issues(data, task, target, selection, folds, steps)
    if not _blocked(issues):
        issues += _all_models_unsuited(issues, selection)
    order = {"block": 0, "model": 1, "warning": 2}
    return sorted(issues, key=lambda i: order.get(i.severity, 3))


def refuse_blocking(df: pd.DataFrame, **kwargs: Any) -> list[Issue]:
    """Raise the first blocking issue as a coded 422; return the rest otherwise."""
    issues = run_preflight(df, **kwargs)
    for issue in issues:
        if issue.severity == "block" and issue.error is not None:
            raise issue.error
    return issues


def _blocked(issues: list[Issue]) -> bool:
    return any(i.severity == "block" for i in issues)


def _folds(setup: dict[str, Any]) -> int:
    fold = setup.get("fold", 10)
    return int(fold) if isinstance(fold, (int, float)) and not isinstance(fold, bool) else 10


# -------------------------------------------------------------------- data


def _supervised_data(
    df: pd.DataFrame, target: str | None, task: str, setup: dict[str, Any], steps: list[dict]
) -> tuple[pd.DataFrame, list[Issue]]:
    if not target or target not in df.columns:
        return df, [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "data_target_missing_column",
                    f"the target column {target!r} is not in this dataset",
                    target=str(target or ""),
                ),
                [_fix("pick_target")],
            )
        ]
    try:
        pre = preflight_supervised(df, target, task, setup, list(steps))
    except ApiError as e:
        return df, [_block(e, _data_fixes(e, df, target, task))]
    issues = [
        Issue(
            code=n["code"],
            severity="warning",
            params=n["params"],
            fixes=_note_fixes(n, task),
        )
        for n in pre.notes
    ]
    out, y = pre.df, pre.df[target]
    n = len(out)
    if n < FEW_ROWS:
        issues.append(_warn("data_few_rows", rows=n))
    if task == "classification":
        share = float(y.value_counts(normalize=True).iloc[0])
        if share >= IMBALANCED:
            top = str(y.value_counts().index[0])
            issues.append(_warn("data_imbalanced", value=top, share=f"{share:.0%}"))
    else:
        zeros = int((y == 0).sum())
        if zeros and zeros < n:
            issues.append(_warn("data_target_zeros_mape", zeros=zeros))
    features = [c for c in out.columns if c != target]
    if len(features) > n:
        issues.append(_warn("data_more_columns_than_rows", columns=len(features), rows=n))
    issues += _column_issues(out, target, task, _dropped_by(steps))
    return out, issues


def _dropped_by(steps: list[dict[str, Any]]) -> set[str]:
    """Columns an enabled "drop columns" step already removes: no advice about them."""
    return {
        str(c)
        for s in steps
        if s.get("type") == "drop_columns" and s.get("enabled", True)
        for c in s.get("columns") or []
    }


def _column_issues(
    df: pd.DataFrame, target: str, task: str, dropped: set[str] | None = None
) -> list[Issue]:
    """Columns that give the answer away, or only number the rows."""
    from pycaret_server.runs.result_checks import leak_suspects

    issues: list[Issue] = []
    sample = df.head(DRY_RUN_ROWS)
    X = sample.drop(columns=[target])  # noqa: N806
    X = X.drop(columns=[c for c in X.columns if str(c) in (dropped or set())])  # noqa: N806
    try:
        leaks = leak_suspects(X, sample[target], task)
    except Exception:  # noqa: BLE001 - advice only
        leaks = []
    for c in leaks[:3]:
        issues.append(
            _warn(
                "data_column_gives_answer",
                column=c,
                target=target,
                fixes=[_fix("drop_columns", columns=[c])],
            )
        )
    ids = [c for c in X.columns if c not in leaks and _is_row_id(X[c])]
    if ids:
        issues.append(
            _warn(
                "data_id_columns",
                columns=", ".join(map(str, ids[:5])),
                fixes=[_fix("drop_columns", columns=[str(c) for c in ids])],
            )
        )
    from pycaret_server.runs.number_text import parse_number_text

    texty = [
        str(c)
        for c in X.columns
        if X[c].dtype == object and parse_number_text(X[c].head(500)) is not None
    ]
    if texty:
        issues.append(_warn("data_numbers_stored_as_text", columns=", ".join(texty[:5])))
    return issues


def _is_row_id(s: pd.Series) -> bool:
    n = int(s.notna().sum())
    if n < 20 or s.nunique() != n:
        return False
    if pd.api.types.is_integer_dtype(s):
        steps = s.sort_values().diff().dropna()
        return bool((steps == 1).mean() > 0.9)
    if pd.api.types.is_numeric_dtype(s):
        return False
    from pycaret.steps.dtypes import infer_kind

    if infer_kind(s) == "datetime":
        return False
    return bool((s.dropna().astype(str).str.split().str.len() == 1).all())


def _data_fixes(e: ApiError, df: pd.DataFrame, target: str, task: str) -> list[Fix]:  # noqa: C901
    code = e.code
    if code == "data_class_too_small":
        counts = df[target].value_counts()
        singles = [str(k) for k, v in counts.items() if v < 2]
        fixes: list[Fix] = []
        if singles and len(counts) - len(singles) >= 2:
            fixes.append(_fix("drop_rare_classes", classes=singles[:5], rows=len(singles)))
        fixes.append(_fix("pick_target"))
        return fixes
    if code == "data_target_looks_continuous":
        return [_fix("switch_task", task="regression"), _fix("pick_target")]
    if code == "data_target_mostly_numbers":
        return [_fix("drop_text_targets", rows=e.params.get("rows")), _fix("pick_target")]
    if code == "data_target_is_text":
        return [_fix("switch_task", task="classification"), _fix("pick_target")]
    if code in (
        "data_target_looks_like_id",
        "data_target_is_date",
        "data_target_single_value",
        "data_target_all_missing",
        "data_target_too_large",
        "data_target_too_small",
    ):
        return [_fix("pick_target")]
    if code in ("data_too_few_rows", "data_too_few_rows_unsupervised"):
        return [_fix("change_data")]
    if code == "step_column_is_target":
        return [_fix("open_step", step_id=e.params.get("step_id"))]
    return []


def _note_fixes(note: dict[str, Any], task: str) -> list[Fix]:
    code, params = note["code"], note["params"]
    if code.startswith("preflight_folds_reduced"):
        return [_fix("set_folds", fold=params["used"])]
    if code == "preflight_target_two_values" and task == "regression":
        return [_fix("switch_task", task="classification")]
    return []


def _unsupervised_data(
    df: pd.DataFrame, task: str, setup: dict[str, Any], steps: list[dict[str, Any]] | None = None
) -> tuple[pd.DataFrame, list[Issue]]:
    try:
        pre = preflight_supervised(df, None, task, setup)
    except ApiError as e:
        return df, [_block(e, [_fix("change_data")])]
    issues = [Issue(code=n["code"], severity="warning", params=n["params"]) for n in pre.notes]
    n = len(pre.df)
    if n < FEW_ROWS:
        issues.append(_warn("data_few_rows", rows=n))
    distinct = len(pre.df.drop_duplicates())
    if distinct < 0.2 * n:
        issues.append(_warn("data_mostly_duplicates", distinct=distinct, rows=n))
    gone = _dropped_by(steps or [])
    ids = [c for c in pre.df.columns if str(c) not in gone and _is_row_id(pre.df[c])]
    if ids:
        issues.append(
            _warn(
                "data_id_columns",
                columns=", ".join(map(str, ids[:5])),
                fixes=[_fix("drop_columns", columns=[str(c) for c in ids])],
            )
        )
    return pre.df, issues


def _group_issues(df: pd.DataFrame, setup: dict[str, Any]) -> list[Issue]:
    """The group column of a group-aware cross-validation, on the real data."""
    groups = setup.get("fold_groups")
    if not isinstance(groups, str) or not groups:
        return []
    clear = _fix("clear_groups")
    if groups not in df.columns:
        return [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "cv_group_column_missing",
                    f"the group column {groups!r} is not in this dataset",
                    column=groups,
                ),
                [clear],
            )
        ]
    g = df[groups]
    n_groups = int(g.nunique(dropna=True))
    if g.isna().any():
        missing = int(g.isna().sum())
        return [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "cv_group_column_has_gaps",
                    f"{missing} rows have no value in the group column {groups!r}",
                    column=groups,
                    missing=missing,
                ),
                [clear],
            )
        ]
    if n_groups < 3:
        return [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "cv_group_column_few_values",
                    f"the group column {groups!r} has {n_groups} different value(s); at least 3 "
                    "are needed to keep groups apart in training, validation and test",
                    column=groups,
                    groups=n_groups,
                ),
                [clear],
            )
        ]
    train_size = setup.get("train_size", 0.7)
    train_size = float(train_size) if isinstance(train_size, (int, float)) else 0.7
    usable = max(2, int(np.floor(n_groups * train_size)))
    folds = _folds(setup)
    if folds > usable:
        return [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "cv_more_folds_than_groups",
                    f"{folds} folds need at least {folds} groups in the training part; "
                    f"{groups!r} leaves about {usable}",
                    column=groups,
                    folds=folds,
                    usable=usable,
                ),
                [_fix("set_folds", fold=usable), clear],
            )
        ]
    if n_groups == len(df):
        return [_warn("cv_group_per_row", column=groups, fixes=[clear])]
    return []


#: Share of sampled values that must read as dates for a column to count as one.
DATE_LIKE_SHARE = 0.9
#: Values sampled per column when looking for a date column.
DATE_SAMPLE = 200


def date_like_columns(
    df: pd.DataFrame, target: str | None, skip: set[str] | None = None
) -> list[str]:
    """Columns that hold dates (a date type, or text such as ``2025-03-01``).

    Numbers are left out: a year or an amount can't be told apart.
    """
    import re

    from pycaret.core.time_split import order_key

    punct = re.compile(r"[-/:.]")
    out: list[str] = []
    for col in df.columns:
        if col == target or str(col) in (skip or set()):
            continue
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            if s.nunique(dropna=True) >= 3:
                out.append(str(col))
            continue
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        sample = s.dropna().astype(str).head(DATE_SAMPLE)
        if len(sample) < 3 or not sample.map(lambda v: bool(punct.search(v))).all():
            continue
        if not sample.str.contains(r"\d", regex=True).all():
            continue
        parsed = order_key(sample)
        if parsed.notna().mean() >= DATE_LIKE_SHARE and parsed.nunique() >= 3:
            out.append(str(col))
    return out


def _time_issues(
    df: pd.DataFrame, setup: dict[str, Any], target: str | None, steps: list[dict[str, Any]]
) -> list[Issue]:
    """Out-of-time validation on the real data, or the suggestion to use it.

    Data with a date column evaluated on a random split scores the model on the
    same months it learned from; the warning offers the time split in one click.
    """
    from pycaret.core.time_split import TIME_HOLDOUT, time_holdout_cut

    strategy = setup.get("fold_strategy")
    column = setup.get("time_column")
    clear = _fix("clear_time_holdout")
    if strategy == TIME_HOLDOUT:
        if not isinstance(column, str) or column not in df.columns:
            return [
                _block(
                    ApiError(
                        _UNPROCESSABLE,
                        "cv_time_column_missing",
                        f"time_column {column!r} is not in the data",
                        column=str(column),
                    ),
                    [clear],
                )
            ]
        train_size = setup.get("train_size", 0.7)
        train_size = float(train_size) if isinstance(train_size, (int, float)) else 0.7
        try:
            cut = time_holdout_cut(df[column], train_size, column=column)
        except ValueError as exc:
            issue = _from_exception(exc, [clear])
            return [issue] if issue is not None else []
        period = cut.to_dict()
        return [
            _warn(
                "cv_time_holdout_period",
                column=column,
                test_from=period["test_from"],
                test_to=period["test_to"],
                test_rows=period["test_rows"],
            )
        ]
    if setup.get("fold_groups") or (strategy is not None and not isinstance(strategy, str)):
        return []
    dates = date_like_columns(df, target, _dropped_by(steps))
    if not dates:
        return []
    return [
        _warn(
            "cv_dates_random_split",
            column=dates[0],
            fixes=[_fix("set_time_holdout", column=dates[0])],
        )
    ]


# ------------------------------------------------------------------- steps


def _step_issues(task: str, steps: list[dict[str, Any]]) -> list[Issue]:
    """Steps that learn from a target, in a task that has none."""
    if task in _SUPERVISED:
        return []
    issues = []
    for step in steps:
        cls = STEP_REGISTRY.get(canonical_step_type(str(step.get("type"))))
        if cls is None or not cls.requires_target:
            continue
        step_id = str(step.get("id"))
        issues.append(
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "step_needs_target_task",
                    f"step {step_id}: {cls.name} learns from a target column, and {task} has none",
                    step_id=step_id,
                    step_type=cls.id,
                ),
                [_fix("remove_step", step_id=step_id)],
            )
        )
    return issues


def _dry_run(df: pd.DataFrame, target: str | None, steps: list[dict[str, Any]]) -> list[Issue]:
    """Fit the preprocessing on a sample: any step failure is found here."""
    from pycaret.steps.compiler import compile_pipeline_spec

    from pycaret_server.runs.step_failures import coded_step_failure

    frame = df.head(DRY_RUN_ROWS)
    frame = frame.rename(columns={c: str(c) for c in frame.columns})
    y = frame[target] if target and target in frame.columns else None
    X = frame.drop(columns=[target]) if y is not None else frame  # noqa: N806
    if y is not None and not pd.api.types.is_numeric_dtype(y):
        y = pd.Series(pd.factorize(y)[0], index=y.index)
    try:
        out = compile_pipeline_spec(steps, list(X.columns)).fit_transform(X, y)
    except Exception as e:  # noqa: BLE001 - every failure is the answer
        issue = _from_exception(coded_step_failure(e))
        if issue is None:
            # Not one we can explain: training will say it, with its reason.
            _log.info("preflight dry run failed: %s: %s", type(e).__name__, e)
            return []
        if issue.step_id:
            issue.fixes = [
                _fix("open_step", step_id=issue.step_id),
                _fix("remove_step", step_id=issue.step_id),
            ]
        return [issue]
    out = pd.DataFrame(out)
    if all(out[c].nunique(dropna=False) <= 1 for c in out.columns):
        return [
            _block(
                ApiError(
                    _UNPROCESSABLE,
                    "data_no_usable_features",
                    "no usable feature column is left to learn from: every column is empty, "
                    "constant, free text, or removed by a step",
                ),
                [_fix("go_steps")],
            )
        ]
    if out.shape[1] > 5 * max(len(out), 1) and out.shape[1] > 200:
        return [_warn("data_steps_make_many_columns", columns=int(out.shape[1]), rows=len(out))]
    return _dropped_columns(steps, X)


def _dropped_columns(steps: list[dict[str, Any]], X: pd.DataFrame) -> list[Issue]:  # noqa: N803
    """Columns the automatic preparation throws away, named before training."""
    from pycaret.steps.autoprep import DROP_CODES, AutoFeaturePrep

    used = {c for s in steps for c in s.get("columns") or []}
    prep = AutoFeaturePrep().fit(X[[c for c in X.columns if c not in used]])
    dropped = [n["column"] for n in prep.notes_ if n["code"] in DROP_CODES]
    if not dropped:
        return []
    return [_warn("data_columns_not_used", columns=", ".join(dropped[:6]), count=len(dropped))]


# ------------------------------------------------------------------ models


def _entries(selection: dict[str, Any]) -> list[dict[str, Any]]:
    models = selection.get("models")
    if isinstance(models, list):
        return [m for m in models if isinstance(m, dict) and isinstance(m.get("id"), str)]
    if isinstance(selection.get("model_id"), str):
        return [{"id": selection["model_id"]}]
    return []


def _selected_model_issues(
    df: pd.DataFrame,
    task: str,
    target: str | None,
    selection: dict[str, Any],
    folds: int,
    steps: list[dict[str, Any]],
) -> list[Issue]:
    from pycaret.api.param_checks import probe_params

    entries = _entries(selection)
    issues: list[Issue] = []
    try:
        task_type = TaskType(task)
    except ValueError:
        return issues
    rows = train_rows(len(df), task, folds)
    for entry in entries:
        model_id = entry["id"]
        params = dict(entry.get("params") or {}) if entry.get("mode") == "manual" else {}
        for found in model_issues(df, task_type, target, model_id, params, rows):
            issues.append(
                Issue(
                    code=found["code"],
                    severity=found["severity"],
                    params=found["params"],
                    model_id=model_id,
                    fixes=[*found.get("fixes", []), _fix("remove_model", model_id=model_id)],
                )
            )
        if not params:
            continue
        reason = probe_params(task_type, model_id, params)
        if reason is not None:
            issues.append(
                Issue(
                    code="model_settings_impossible",
                    severity="model",
                    params={"reason": reason},
                    model_id=model_id,
                    fixes=[
                        _fix("reset_params", model_id=model_id),
                        _fix("remove_model", model_id=model_id),
                    ],
                    message=f"{model_id}: {reason}",
                )
            )
    return issues


def _all_models_unsuited(issues: list[Issue], selection: dict[str, Any]) -> list[Issue]:
    ids = {e["id"] for e in _entries(selection)}
    unsuited = {i.model_id for i in issues if i.severity == "model" and i.model_id}
    if not ids or ids - unsuited:
        return []
    return [
        _block(
            ApiError(
                _UNPROCESSABLE,
                "no_selected_model_can_train",
                "none of the selected algorithms can be trained on this data with these settings",
                models=", ".join(sorted(ids)),
            ),
            [_fix("go_models")],
        )
    ]


def suitability(
    df: pd.DataFrame, task: str, target: str | None, folds: int = 10
) -> dict[str, list[dict[str, Any]]]:
    """Issues per catalogue algorithm (defaults) on ``df``, for the Models step."""
    from pycaret.api.catalogue import model_cards

    try:
        task_type = TaskType(task)
        ids = [c.id for c in model_cards(task_type)]
    except Exception:  # noqa: BLE001 - an unavailable catalogue has nothing to say
        return {}
    data = df
    if task in _SUPERVISED:
        try:
            data = preflight_supervised(df, target, task, {}).df
        except ApiError:
            return {}
    rows = train_rows(len(data), task, folds)
    if len(data) < MIN_ROWS and task != TaskType.TIME_SERIES.value:
        return {}
    out = {m: model_issues(data, task_type, target, m, {}, rows) for m in ids}
    return {m: found for m, found in out.items() if found}
