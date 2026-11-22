"""Validation and run-plan mapping for ``PipelineSpec.model_selection``.

The selection may carry ``models: [{id, mode, params}]`` — several algorithms,
each either ``auto`` (engine defaults) or ``manual`` (user-chosen
hyperparameters). Manual params are checked against the engine catalogue so a
typo fails at save time instead of inside a worker.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import HTTPException
from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.api.catalogue import model_card, tuning_space
from pycaret.core.tasks import TaskType

from pycaret_server.api.cv_settings import validate_validation_block
from pycaret_server.tuning_limits import (
    DEFAULT_TUNING_FOLDS,
    DEFAULT_TUNING_ITER,
    DEFAULT_TUNING_TIMEOUT_S,
    DEFAULT_TUNING_TRIALS,
    MAX_GRID_COMBINATIONS,
    MAX_TUNING_FOLDS,
    MAX_TUNING_ITER,
    MAX_TUNING_TIMEOUT_S,
    MAX_TUNING_TRIALS,
    MIN_TUNING_FOLDS,
    MIN_TUNING_ITER,
    MIN_TUNING_TIMEOUT_S,
    MIN_TUNING_TRIALS,
    OPTUNA_MISSING,
    optuna_available,
)

_MODES = ("auto", "manual")

# Forecast settings of a time-series selection (``selection["forecast"]``).
# Mirrored by ``apps/web/src/components/ForecastSettings.helpers.ts``.
FORECAST_KEYS = ("fh", "fold", "fold_strategy", "date_column")
#: Reserved setup-param key carrying the explicit date column to the worker
#: (not a ``TimeSeriesExperiment`` argument; the worker pops it).
DATE_COLUMN_SETUP_KEY = "_date_column"
#: Reserved setup-param key recording, at execute, how the series is ordered:
#: ``"date_column"`` or ``"row_order"`` (no date column; rows kept as given).
TIME_INDEX_SETUP_KEY = "_time_index"
DEFAULT_FH = 12
DEFAULT_FORECAST_FOLDS = 3
DEFAULT_FOLD_STRATEGY = "expanding"
MIN_FH, MAX_FH = 1, 500
MIN_FORECAST_FOLDS, MAX_FORECAST_FOLDS = 2, 10
FOLD_STRATEGIES = ("expanding", "sliding")
_TUNING_METHODS = ("none", "random", "grid", "optuna")
_TUNING_KEYS = {"method", "n_iter", "folds", "n_trials", "timeout"}
_TUNING_TASKS = (TaskType.CLASSIFICATION, TaskType.REGRESSION)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(422, detail)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same_value(a: Any, b: Any) -> bool:
    """Equality that keeps ``True`` apart from ``1`` (but lets ``1`` equal ``1.0``)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return a == b and (type(a) is type(b) or (_is_number(a) and _is_number(b)))


def _check_value(model_id: str, card: ParameterCard, value: Any) -> None:
    """Raise 422 when ``value`` cannot be a legal setting for ``card``.

    Min/max are search-space hints in the catalogue, not hard limits, so they
    are deliberately not enforced. Kinds outside the rules accept anything.
    """
    # The catalogue's own default is always legal, even where its inferred
    # kind disagrees with it (e.g. max_features="sqrt" typed as float).
    if _same_value(value, card.default) and type(value) is type(card.default):
        return
    where = f"model {model_id!r} parameter {card.name!r}"
    kind = card.kind
    if kind == ParameterKind.ENUM:
        if not any(_same_value(value, c) for c in card.choices or []):
            raise _unprocessable(f"{where}: {value!r} is not one of {list(card.choices or [])}")
    elif kind == ParameterKind.INT:
        if not isinstance(value, int) or isinstance(value, bool):
            raise _unprocessable(f"{where}: expected an integer, got {value!r}")
    elif kind == ParameterKind.FLOAT:
        if not _is_number(value) or (isinstance(value, float) and not math.isfinite(value)):
            raise _unprocessable(f"{where}: expected a number, got {value!r}")
    elif kind == ParameterKind.BOOL and not isinstance(value, bool):
        raise _unprocessable(f"{where}: expected a boolean, got {value!r}")


def _int_in(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def tuning_methods() -> list[str]:
    """Search methods this server can run (``none`` is implied)."""
    return ["random", "grid"] + (["optuna"] if optuna_available() else [])


def normalise_tuning(tuning: Any) -> dict[str, Any]:
    """Defaults-filled tuning dict for the worker.

    ``{method, folds}`` plus ``n_iter`` (random) or ``n_trials`` + ``timeout``
    (optuna); keys that do not apply to the method are dropped.
    """
    t = dict(tuning or {})
    method = t.get("method", "none")
    out: dict[str, Any] = {"method": method}
    if method != "none":
        out["folds"] = t.get("folds", DEFAULT_TUNING_FOLDS)
    if method == "random":
        out["n_iter"] = t.get("n_iter", DEFAULT_TUNING_ITER)
    if method == "optuna":
        out["n_trials"] = t.get("n_trials", DEFAULT_TUNING_TRIALS)
        out["timeout"] = t.get("timeout", DEFAULT_TUNING_TIMEOUT_S)
    return out


def _validate_tuning(task_type: TaskType, model_id: str, tuning: Any, fixed: set[str]) -> None:
    """Raise 422 for a malformed or unsatisfiable per-model ``tuning`` block."""
    where = f"model {model_id!r} tuning"
    if not isinstance(tuning, dict):
        raise _unprocessable(f"{where} must be an object")
    method = tuning.get("method", "none")
    if method not in _TUNING_METHODS:
        raise _unprocessable(f"{where}: method must be one of {list(_TUNING_METHODS)}")
    unknown = set(tuning) - _TUNING_KEYS
    if unknown:
        raise _unprocessable(f"{where}: unknown keys {sorted(unknown)}")
    if "n_iter" in tuning and not _int_in(tuning["n_iter"], MIN_TUNING_ITER, MAX_TUNING_ITER):
        raise _unprocessable(
            f"{where}: n_iter must be an integer from {MIN_TUNING_ITER} to {MAX_TUNING_ITER}"
        )
    if "folds" in tuning and not _int_in(tuning["folds"], MIN_TUNING_FOLDS, MAX_TUNING_FOLDS):
        raise _unprocessable(
            f"{where}: folds must be an integer from {MIN_TUNING_FOLDS} to {MAX_TUNING_FOLDS}"
        )
    if "n_trials" in tuning and not _int_in(
        tuning["n_trials"], MIN_TUNING_TRIALS, MAX_TUNING_TRIALS
    ):
        raise _unprocessable(
            f"{where}: n_trials must be an integer from {MIN_TUNING_TRIALS} to {MAX_TUNING_TRIALS}"
        )
    if "timeout" in tuning and not _int_in(
        tuning["timeout"], MIN_TUNING_TIMEOUT_S, MAX_TUNING_TIMEOUT_S
    ):
        raise _unprocessable(
            f"{where}: timeout must be a whole number of seconds from "
            f"{MIN_TUNING_TIMEOUT_S} to {MAX_TUNING_TIMEOUT_S}"
        )
    if method == "none":
        return
    if method == "optuna" and not optuna_available():
        raise _unprocessable(f"{where}: {OPTUNA_MISSING}")
    if task_type not in _TUNING_TASKS:
        raise _unprocessable(f"{where}: tuning is only available for classification and regression")
    space = tuning_space(task_type, model_id, fixed)
    if space is None or not space["params"]:
        raise _unprocessable(
            f"{where}: {model_id!r} has no search space"
            + (" left after your manual parameters" if fixed else "")
        )
    if method == "grid":
        grid = space["grid_sizes"]
        size = 1
        for n in grid.values():
            size *= max(n, 1)
        if not grid:
            raise _unprocessable(
                f"{where}: grid search has no discrete grid for {model_id!r}; use random search"
            )
        if size > MAX_GRID_COMBINATIONS:
            raise _unprocessable(
                f"{where}: grid search would try {size} combinations "
                f"(limit {MAX_GRID_COMBINATIONS}); use random search or fix more parameters manually"
            )


def _validate_forecast(task: str, forecast: Any) -> None:
    """Raise 422 for a malformed ``forecast`` block, or one on a non-forecasting task."""
    if task != TaskType.TIME_SERIES.value:
        raise _unprocessable("model_selection.forecast only applies to time_series tasks")
    if not isinstance(forecast, dict):
        raise _unprocessable("model_selection.forecast must be an object")
    unknown = set(forecast) - set(FORECAST_KEYS)
    if unknown:
        raise _unprocessable(f"model_selection.forecast: unknown keys {sorted(unknown)}")
    if "fh" in forecast and not _int_in(forecast["fh"], MIN_FH, MAX_FH):
        raise _unprocessable(f"forecast horizon (fh) must be an integer from {MIN_FH} to {MAX_FH}")
    if "fold" in forecast and not _int_in(forecast["fold"], MIN_FORECAST_FOLDS, MAX_FORECAST_FOLDS):
        raise _unprocessable(
            f"fold must be an integer from {MIN_FORECAST_FOLDS} to {MAX_FORECAST_FOLDS}"
        )
    if "fold_strategy" in forecast and forecast["fold_strategy"] not in FOLD_STRATEGIES:
        raise _unprocessable(f"fold_strategy must be one of {list(FOLD_STRATEGIES)}")
    date_column = forecast.get("date_column")
    if date_column is not None and (not isinstance(date_column, str) or not date_column.strip()):
        raise _unprocessable("date_column must be a column name (or omitted to detect it)")


def forecast_setup_params(task: str, selection: dict[str, Any] | None) -> dict[str, Any]:
    """Experiment settings a forecasting selection implies (``{}`` for other tasks).

    ``fh`` / ``fold`` / ``fold_strategy`` are constructor arguments of
    ``TimeSeriesExperiment``, not ``create_model`` arguments, so they ride on
    the run's setup params rather than on each trial's plan params. An
    explicit ``date_column`` rides along under ``DATE_COLUMN_SETUP_KEY``.
    Only an integer horizon (periods 1..fh) is supported, not a list of steps.
    """
    if task != TaskType.TIME_SERIES.value:
        return {}
    forecast = dict((selection or {}).get("forecast") or {})
    out: dict[str, Any] = {
        "fh": forecast.get("fh", DEFAULT_FH),
        "fold": forecast.get("fold", DEFAULT_FORECAST_FOLDS),
        "fold_strategy": forecast.get("fold_strategy", DEFAULT_FOLD_STRATEGY),
    }
    if forecast.get("date_column"):
        out[DATE_COLUMN_SETUP_KEY] = forecast["date_column"]
    return out


def min_rows_for_forecast(setup: dict[str, Any]) -> int:
    """Fewest rows a series needs for this horizon and fold count.

    The holdout takes ``fh`` points and each of the ``fold`` CV windows
    another ``fh``; at least one point must remain to train the first fold.
    """
    return (int(setup["fold"]) + 1) * int(setup["fh"]) + 1


def validate_model_selection(task: str, selection: dict[str, Any] | None) -> None:
    """Validate a model selection's ``models`` list and its ``forecast`` /
    ``validation`` blocks (422 on error)."""
    if (selection or {}).get("forecast") is not None:
        _validate_forecast(task, selection["forecast"])
    if (selection or {}).get("validation") is not None:
        validate_validation_block(task, selection["validation"])
    models = (selection or {}).get("models")
    if not models:
        return
    if not isinstance(models, list):
        raise _unprocessable("model_selection.models must be a list")
    try:
        task_type = TaskType(task)
    except ValueError:
        return  # the caller reports invalid tasks itself
    seen: set[str] = set()
    for i, entry in enumerate(models):
        if not isinstance(entry, dict):
            raise _unprocessable(f"model_selection.models[{i}] must be an object")
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id:
            raise _unprocessable(f"model_selection.models[{i}].id must be a non-empty string")
        if model_id in seen:
            raise _unprocessable(f"model {model_id!r} is listed more than once")
        seen.add(model_id)
        mode = entry.get("mode", "auto")
        if mode not in _MODES:
            raise _unprocessable(f"model {model_id!r}: mode must be one of {list(_MODES)}")
        params = entry.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise _unprocessable(f"model {model_id!r}: params must be an object")
        card = model_card(task_type, model_id)
        if card is None:
            raise _unprocessable(f"unknown model {model_id!r} for task {task!r}")
        if mode == "manual":
            by_name = {p.name: p for p in card.hyperparameters}
            for name, value in params.items():
                param = by_name.get(name)
                if param is None:
                    raise _unprocessable(f"model {model_id!r} has no parameter {name!r}")
                _check_value(model_id, param, value)
        if entry.get("tuning") is not None:
            fixed = set(params) if mode == "manual" else set()
            _validate_tuning(task_type, model_id, entry["tuning"], fixed)


def run_plan_from_selection(
    selection: dict[str, Any],
) -> tuple[str, str | None, dict[str, Any]]:
    """Map a model selection to ``(plan, model_id, plan_params)`` for ``RunCreate``.

    A non-empty ``models`` list is authoritative: it runs as a compare over
    those ids, in order, with ``model_params`` carrying only manual entries.
    The ``forecast`` and ``validation`` blocks never reach plan params (see
    ``forecast_setup_params`` / ``validation_setup_params``).
    """
    models = selection.get("models")
    if models:
        # Legacy include/exclude keys must not override the authoritative ids
        # (dispatch prefers ``include_models``).
        drop = ("mode", "model_id", "models", "include", "include_models", "forecast", "validation")
        plan_params = {k: v for k, v in selection.items() if k not in drop}
        plan_params.pop("exclude", None)
        plan_params.pop("exclude_models", None)
        plan_params["include"] = [m["id"] for m in models]
        model_params = {
            m["id"]: dict(m.get("params") or {}) for m in models if m.get("mode") == "manual"
        }
        if model_params:
            plan_params["model_params"] = model_params
        model_tuning = {
            m["id"]: normalise_tuning(m["tuning"])
            for m in models
            if (m.get("tuning") or {}).get("method", "none") != "none"
        }
        if model_tuning:
            plan_params["model_tuning"] = model_tuning
        return "compare", None, plan_params
    mode = selection.get("mode", "single")
    plan_params = {
        k: v
        for k, v in selection.items()
        if k not in ("mode", "model_id", "forecast", "validation")
    }
    return ("compare" if mode == "compare" else "create"), selection.get("model_id"), plan_params
