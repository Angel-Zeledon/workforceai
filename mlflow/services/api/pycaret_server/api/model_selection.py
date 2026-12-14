"""Validation and run-plan mapping for ``PipelineSpec.model_selection``.

The selection may carry ``models: [{id, mode, params}]`` — several algorithms,
each either ``auto`` (engine defaults) or ``manual`` (user-chosen
hyperparameters). Manual params are checked against the engine catalogue so a
typo fails at save time instead of inside a worker.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.api.catalogue import model_card, tuning_space
from pycaret.api.param_checks import allowed_values
from pycaret.core.tasks import TaskType

from pycaret_server.api.cv_settings import validate_validation_block
from pycaret_server.errors import ApiError
from pycaret_server.tuning_limits import (
    DEFAULT_TUNING_FOLDS,
    DEFAULT_TUNING_ITER,
    DEFAULT_TUNING_TIMEOUT_S,
    DEFAULT_TUNING_TRIALS,
    GRID_FALLBACK_ITER,
    MAX_GRID_COMBINATIONS,
    MAX_TUNING_FOLDS,
    MAX_TUNING_ITER,
    MAX_TUNING_TIMEOUT_S,
    MAX_TUNING_TRIALS,
    MIN_TUNING_FOLDS,
    MIN_TUNING_ITER,
    MIN_TUNING_TIMEOUT_S,
    MIN_TUNING_TRIALS,
    grid_combinations,
    optuna_available,
)

_MODES = ("auto", "manual")

# Forecast settings of a time-series selection (``selection["forecast"]``).
# Mirrored by ``apps/web/src/components/ForecastSettings.helpers.ts``.
FORECAST_KEYS = (
    "fh",
    "fold",
    "fold_strategy",
    "date_column",
    "duplicates",
    "bad_dates",
    "drop_text_target",
    "gap_fill",
    "calendar",
    "series_column",
)
#: What to do with rows that share a date / have no readable one (the user's
#: choice; without it such data is refused). Reserved setup-param keys.
DUPLICATES_SETUP_KEY = "_duplicates"
BAD_DATES_SETUP_KEY = "_bad_dates"
DROP_TEXT_SETUP_KEY = "_drop_text_targets"
DUPLICATE_CHOICES = ("mean", "sum", "last")
#: What a missing date / empty value of the series means (default: from the
#: target's name at creation, see ``with_new_pipeline_gap_fill``; unset =
#: interpolate).
GAP_FILL_SETUP_KEY = "_gap_fill"
GAP_FILL_CHOICES = ("zero", "interpolate")
#: Holiday calendar ``{"country": "MX", "events": true}`` added as columns.
CALENDAR_SETUP_KEY = "_calendar"
#: Column naming the series (SKU, store) of a dataset holding many series,
#: and the most series one run may train (stamped at execute).
SERIES_COLUMN_SETUP_KEY = "_series_column"
SERIES_CAP_SETUP_KEY = "_series_cap"
BAD_DATE_CHOICES = ("drop",)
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
_TUNING_METHODS = ("none", "random", "grid", "optuna", "hpo")
_TUNING_KEYS = {
    "method", "n_iter", "folds", "n_trials", "timeout", "strict_grid", "fallback",
    # method "hpo": the hyperparameter study engine
    "sampler", "pruner", "space", "seed",
}
_TUNING_TASKS = (TaskType.CLASSIFICATION, TaskType.REGRESSION)


def _unprocessable(code: str, detail: str, **params: object) -> ApiError:
    return ApiError(422, code, detail, **params)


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
    kind = card.kind
    if kind == ParameterKind.ENUM:
        if not any(_same_value(value, c) for c in card.choices or []):
            raise _unprocessable(
                "param_value_not_allowed",
                f"model {model_id!r} parameter {card.name!r}: {value!r} is not one of {list(card.choices or [])}",
                model_id=model_id,
                param=card.name,
                value=value,
                value2=list(card.choices or []),
            )
    elif kind == ParameterKind.INT:
        if not isinstance(value, int) or isinstance(value, bool):
            raise _unprocessable(
                "param_expected_integer",
                f"model {model_id!r} parameter {card.name!r}: expected an integer, got {value!r}",
                model_id=model_id,
                param=card.name,
                value=value,
            )
    elif kind == ParameterKind.FLOAT:
        if not _is_number(value) or (isinstance(value, float) and not math.isfinite(value)):
            raise _unprocessable(
                "param_expected_number",
                f"model {model_id!r} parameter {card.name!r}: expected a number, got {value!r}",
                model_id=model_id,
                param=card.name,
                value=value,
            )
    elif kind == ParameterKind.BOOL and not isinstance(value, bool):
        raise _unprocessable(
            "param_expected_boolean",
            f"model {model_id!r} parameter {card.name!r}: expected a boolean, got {value!r}",
            model_id=model_id,
            param=card.name,
            value=value,
        )


def _is_default(card: ParameterCard, value: Any) -> bool:
    return _same_value(value, card.default) and type(value) is type(card.default)


def _int_in(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def tuning_methods() -> list[str]:
    """Search methods this server can run (``none`` is implied)."""
    return ["random", "grid"] + (["optuna"] if optuna_available() else []) + ["hpo"]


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
        if isinstance(t.get("fallback"), dict):
            out["fallback"] = t["fallback"]
    if method == "optuna":
        out["n_trials"] = t.get("n_trials", DEFAULT_TUNING_TRIALS)
        out["timeout"] = t.get("timeout", DEFAULT_TUNING_TIMEOUT_S)
    if method == "hpo":
        out["n_trials"] = t.get("n_trials", DEFAULT_TUNING_TRIALS)
        out["timeout"] = t.get("timeout", DEFAULT_TUNING_TIMEOUT_S)
        for key in ("sampler", "pruner", "space", "seed"):
            if t.get(key) is not None:
                out[key] = t[key]
    return out


def _validate_hpo(model_id: str, tuning: dict[str, Any]) -> None:
    """Sampler, early stopping and the edited search space of a ``method: "hpo"`` block."""
    from pycaret.core.hpo import pruners as hpo_pruners
    from pycaret.core.hpo import study as hpo_study
    from pycaret.core.hpo.space import HpoSpecError, parse_space

    from pycaret_server.hpo.errors import api_error

    try:
        sampler = tuning.get("sampler") or "tpe"
        name = sampler.get("name") if isinstance(sampler, dict) else sampler
        if name not in hpo_study.SAMPLERS:
            raise HpoSpecError("hpo_sampler_invalid", f"unknown sampler {str(name)[:30]!r}", sampler=str(name)[:30])
        if name not in hpo_study.available_samplers():
            raise HpoSpecError("hpo_sampler_unavailable", hpo_study.INSTALL_HINT, sampler=str(name))
        pruner = tuning.get("pruner")
        if pruner:
            hpo_pruners.make_pruner({"name": pruner} if isinstance(pruner, str) else pruner, max_resource=27)
        if tuning.get("space") is not None:
            parse_space(tuning["space"])
    except HpoSpecError as exc:
        raise api_error(exc) from exc


def _validate_tuning(task_type: TaskType, model_id: str, tuning: Any, fixed: set[str]) -> None:
    """Raise 422 for a malformed or unsatisfiable per-model ``tuning`` block."""
    if not isinstance(tuning, dict):
        raise _unprocessable(
            "tuning_must_be_object",
            f"model {model_id!r} tuning must be an object",
            model_id=model_id,
        )
    method = tuning.get("method", "none")
    if method not in _TUNING_METHODS:
        raise _unprocessable(
            "tuning_method_invalid",
            f"model {model_id!r} tuning: method must be one of {list(_TUNING_METHODS)}",
            model_id=model_id,
            tuning_methods=list(_TUNING_METHODS),
        )
    unknown = set(tuning) - _TUNING_KEYS
    if unknown:
        raise _unprocessable(
            "tuning_unknown_keys",
            f"model {model_id!r} tuning: unknown keys {sorted(unknown)}",
            model_id=model_id,
            unknown=sorted(unknown),
        )
    if "n_iter" in tuning and not _int_in(tuning["n_iter"], MIN_TUNING_ITER, MAX_TUNING_ITER):
        raise _unprocessable(
            "tuning_n_iter_range",
            f"model {model_id!r} tuning: n_iter must be an integer from {MIN_TUNING_ITER} to {MAX_TUNING_ITER}",
            model_id=model_id,
            min_tuning_iter=MIN_TUNING_ITER,
            max_tuning_iter=MAX_TUNING_ITER,
        )
    if "folds" in tuning and not _int_in(tuning["folds"], MIN_TUNING_FOLDS, MAX_TUNING_FOLDS):
        raise _unprocessable(
            "tuning_folds_range",
            f"model {model_id!r} tuning: folds must be an integer from {MIN_TUNING_FOLDS} to {MAX_TUNING_FOLDS}",
            model_id=model_id,
            min_tuning_folds=MIN_TUNING_FOLDS,
            max_tuning_folds=MAX_TUNING_FOLDS,
        )
    if "n_trials" in tuning and not _int_in(
        tuning["n_trials"], MIN_TUNING_TRIALS, MAX_TUNING_TRIALS
    ):
        raise _unprocessable(
            "tuning_n_trials_range",
            f"model {model_id!r} tuning: n_trials must be an integer from {MIN_TUNING_TRIALS} to {MAX_TUNING_TRIALS}",
            model_id=model_id,
            min_tuning_trials=MIN_TUNING_TRIALS,
            max_tuning_trials=MAX_TUNING_TRIALS,
        )
    if "timeout" in tuning and not _int_in(
        tuning["timeout"], MIN_TUNING_TIMEOUT_S, MAX_TUNING_TIMEOUT_S
    ):
        raise _unprocessable(
            "tuning_timeout_range",
            f"model {model_id!r} tuning: timeout must be a whole number of seconds from "
            f"{MIN_TUNING_TIMEOUT_S} to {MAX_TUNING_TIMEOUT_S}",
            model_id=model_id,
            min_tuning_timeout_s=MIN_TUNING_TIMEOUT_S,
            max_tuning_timeout_s=MAX_TUNING_TIMEOUT_S,
        )
    if method == "none":
        return
    if method == "optuna" and not optuna_available():
        raise _unprocessable(
            "tuning_optuna_missing",
            # Same wording as OPTUNA_MISSING (the worker's message), spelled out
            # so the error-code scan can read the template.
            f"model {model_id!r} tuning: Bayesian search needs optuna, which is not installed on "
            "this server (install pycaret-server[tuning])",
            model_id=model_id,
        )
    if task_type not in _TUNING_TASKS:
        raise _unprocessable(
            "tuning_task_unsupported",
            f"model {model_id!r} tuning: tuning is only available for classification and regression",
            model_id=model_id,
        )
    if method == "hpo":
        _validate_hpo(model_id, tuning)
        if tuning.get("space"):
            return  # an edited space replaces the registry's
    space = tuning_space(task_type, model_id, fixed)
    if space is None or not space["params"]:
        if fixed:
            raise _unprocessable(
                "tuning_no_search_space_after_manual",
                f"model {model_id!r} tuning: {model_id!r} has no search space "
                "left after your manual parameters",
                model_id=model_id,
            )
        raise _unprocessable(
            "tuning_no_search_space",
            f"model {model_id!r} tuning: {model_id!r} has no search space",
            model_id=model_id,
        )
    if method == "grid":
        grid = space["grid_sizes"]
        size = grid_combinations(grid)
        if not grid or size > MAX_GRID_COMBINATIONS:
            if tuning.get("strict_grid") is True:
                # The user insisted on an exhaustive grid: refuse it, as before.
                if not grid:
                    raise _unprocessable(
                        "tuning_grid_not_discrete",
                        f"model {model_id!r} tuning: grid search has no discrete grid for {model_id!r}; "
                        "use random search",
                        model_id=model_id,
                    )
                raise _unprocessable(
                    "tuning_grid_too_large",
                    f"model {model_id!r} tuning: grid search would try {size} combinations "
                    f"(limit {MAX_GRID_COMBINATIONS}); use random search or fix more "
                    "parameters manually",
                    model_id=model_id,
                    combinations=size,
                    limit=MAX_GRID_COMBINATIONS,
                )
            # Not insisted on: run a random search of the same budget instead
            # of failing. The rewrite is stored with the spec and the trial
            # notes it (``_tuning_fallback``); ``fallback`` says why.
            for key in ("n_trials", "timeout", "strict_grid"):
                tuning.pop(key, None)
            tuning["method"] = "random"
            tuning["n_iter"] = GRID_FALLBACK_ITER
            tuning["fallback"] = {
                "from": "grid",
                "reason": "grid_too_large" if grid else "grid_not_discrete",
                "combinations": size if grid else None,
                "limit": MAX_GRID_COMBINATIONS,
                "n_iter": GRID_FALLBACK_ITER,
            }


def _validate_forecast(task: str, forecast: Any) -> None:
    """Raise 422 for a malformed ``forecast`` block, or one on a non-forecasting task."""
    if task != TaskType.TIME_SERIES.value:
        raise _unprocessable(
            "model_selection_forecast_only_applies_to_time",
            "model_selection.forecast only applies to time_series tasks",
        )
    if not isinstance(forecast, dict):
        raise _unprocessable(
            "model_selection_forecast_must_be_an_object",
            "model_selection.forecast must be an object",
        )
    unknown = set(forecast) - set(FORECAST_KEYS)
    if unknown:
        raise _unprocessable(
            "model_selection_forecast_unknown_keys_unknown",
            f"model_selection.forecast: unknown keys {sorted(unknown)}",
            unknown=sorted(unknown),
        )
    if "fh" in forecast and not _int_in(forecast["fh"], MIN_FH, MAX_FH):
        raise _unprocessable(
            "forecast_horizon_fh_must_be_an_integer",
            f"forecast horizon (fh) must be an integer from {MIN_FH} to {MAX_FH}",
            min_fh=MIN_FH,
            max_fh=MAX_FH,
        )
    if "fold" in forecast and not _int_in(forecast["fold"], MIN_FORECAST_FOLDS, MAX_FORECAST_FOLDS):
        raise _unprocessable(
            "fold_must_be_an_integer_from_min",
            f"fold must be an integer from {MIN_FORECAST_FOLDS} to {MAX_FORECAST_FOLDS}",
            min_forecast_folds=MIN_FORECAST_FOLDS,
            max_forecast_folds=MAX_FORECAST_FOLDS,
        )
    if "fold_strategy" in forecast and forecast["fold_strategy"] not in FOLD_STRATEGIES:
        raise _unprocessable(
            "fold_strategy_must_be_one_of_fold",
            f"fold_strategy must be one of {list(FOLD_STRATEGIES)}",
            fold_strategies=list(FOLD_STRATEGIES),
        )
    if forecast.get("duplicates") not in (None, *DUPLICATE_CHOICES):
        raise _unprocessable(
            "forecast_duplicates_invalid",
            f"duplicates must be one of {list(DUPLICATE_CHOICES)}",
            choices=list(DUPLICATE_CHOICES),
        )
    if forecast.get("bad_dates") not in (None, *BAD_DATE_CHOICES):
        raise _unprocessable(
            "forecast_bad_dates_invalid",
            f"bad_dates must be one of {list(BAD_DATE_CHOICES)}",
            choices=list(BAD_DATE_CHOICES),
        )
    if not isinstance(forecast.get("drop_text_target", False), bool):
        raise _unprocessable(
            "forecast_drop_text_target_invalid",
            "drop_text_target must be true or false",
        )
    date_column = forecast.get("date_column")
    if date_column is not None and (not isinstance(date_column, str) or not date_column.strip()):
        raise _unprocessable(
            "date_column_must_be_a_column_name",
            "date_column must be a column name (or omitted to detect it)",
        )
    if forecast.get("gap_fill") not in (None, *GAP_FILL_CHOICES):
        raise _unprocessable(
            "forecast_gap_fill_invalid",
            f"gap_fill must be one of {list(GAP_FILL_CHOICES)}",
            choices=list(GAP_FILL_CHOICES),
        )
    _validate_calendar(forecast.get("calendar"))
    series = forecast.get("series_column")
    if series is not None and (
        not isinstance(series, str) or not series.strip() or series == date_column
    ):
        raise _unprocessable(
            "forecast_series_column_invalid",
            "series_column must be a column name other than the date column (or omitted "
            "for a single series)",
        )


def _validate_calendar(calendar: Any) -> None:
    """422 unless ``calendar`` is omitted or ``{country, events?}`` with a known country."""
    from pycaret.utils.calendars import COUNTRIES

    if calendar is None:
        return
    ok = (
        isinstance(calendar, dict)
        and set(calendar) <= {"country", "events"}
        and calendar.get("country") in COUNTRIES
        and isinstance(calendar.get("events", True), bool)
    )
    if not ok:
        raise _unprocessable(
            "forecast_calendar_invalid",
            f"calendar needs a country among {list(COUNTRIES)} (and optionally events: true/false)",
            countries=list(COUNTRIES),
        )


def with_new_pipeline_gap_fill(
    task: str, target: str | None, selection: dict[str, Any]
) -> dict[str, Any]:
    """``selection`` with the gap rule a new forecasting pipeline starts with.

    Only at creation (create, template, use case; never a clone or an
    update): a target named like sales (``ventas``, ``units``) records
    ``gap_fill: zero``. Other names keep no rule, which means estimated, so
    an unset rule is always the behaviour pipelines had before.
    """
    from pycaret_server.runs.time_series import GAP_FILL_ZERO, default_gap_fill

    if task != TaskType.TIME_SERIES.value or not target:
        return selection
    forecast = selection.get("forecast")
    forecast = dict(forecast) if isinstance(forecast, dict) else {}
    if forecast.get("gap_fill") or default_gap_fill(target) != GAP_FILL_ZERO:
        return selection
    return {**selection, "forecast": {**forecast, "gap_fill": GAP_FILL_ZERO}}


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
    if forecast.get("duplicates"):
        out[DUPLICATES_SETUP_KEY] = forecast["duplicates"]
    if forecast.get("bad_dates"):
        out[BAD_DATES_SETUP_KEY] = forecast["bad_dates"]
    if forecast.get("drop_text_target"):
        out[DROP_TEXT_SETUP_KEY] = True
    if forecast.get("gap_fill"):
        out[GAP_FILL_SETUP_KEY] = forecast["gap_fill"]
    if forecast.get("calendar"):
        out[CALENDAR_SETUP_KEY] = dict(forecast["calendar"])
    if forecast.get("series_column"):
        out[SERIES_COLUMN_SETUP_KEY] = forecast["series_column"]
    return out


def time_series_choices(setup: dict[str, Any] | None) -> dict[str, Any]:
    """The data choices in ``setup`` as ``prepare_time_series_frame`` arguments."""
    setup = setup or {}
    choices: dict[str, Any] = {
        "date_column": setup.get(DATE_COLUMN_SETUP_KEY),
        "duplicates": setup.get(DUPLICATES_SETUP_KEY),
        "bad_dates": setup.get(BAD_DATES_SETUP_KEY),
        "drop_text": bool(setup.get(DROP_TEXT_SETUP_KEY)),
    }
    if setup.get(GAP_FILL_SETUP_KEY):
        choices["gap_fill"] = setup[GAP_FILL_SETUP_KEY]
    if isinstance(setup.get(CALENDAR_SETUP_KEY), dict):
        choices["calendar"] = dict(setup[CALENDAR_SETUP_KEY])
    if setup.get(SERIES_COLUMN_SETUP_KEY):
        from pycaret_server.config import get_settings

        cap = setup.get(SERIES_CAP_SETUP_KEY)
        choices["series_column"] = setup[SERIES_COLUMN_SETUP_KEY]
        choices["series_cap"] = int(cap) if cap else get_settings().forecast_max_series
        if "fh" in setup and "fold" in setup:
            choices["series_min_rows"] = min_rows_for_forecast(setup)
    return choices


def min_rows_for_forecast(setup: dict[str, Any]) -> int:
    """Fewest rows a series needs for this horizon and fold count.

    The holdout takes ``fh`` points and each of the ``fold`` CV windows
    another ``fh``; at least one point must remain to train the first fold.
    """
    return (int(setup["fold"]) + 1) * int(setup["fh"]) + 1


RECIPE_MODES = ("base", "auto", "custom")


def recipe_tag(task: str, recipe: Any) -> str:
    """Short identity of an entry's recipe: ``""`` (base), ``"auto"`` or the variant id.

    Forecasting always trains on the base steps, so it has no tag.
    """
    if task == TaskType.TIME_SERIES.value or not isinstance(recipe, dict):
        return ""
    mode = recipe.get("mode", "base")
    if mode == "auto":
        return "auto"
    if mode == "custom":
        return str(recipe.get("variant_id") or "")
    return ""


def trial_key(task: str, model_id: str, recipe: Any) -> str:
    """Name of the trial an entry becomes: the model id, plus ``@<recipe tag>``."""
    tag = recipe_tag(task, recipe)
    return f"{model_id}@{tag}" if tag else model_id


def _recipe_ref(task: str, recipe: Any) -> dict[str, Any]:
    """The ``{mode, variant_id?}`` an entry carries (forecasting: always base)."""
    tag = recipe_tag(task, recipe)
    if not tag:
        return {"mode": "base"}
    if tag == "auto":
        return {"mode": "auto"}
    return {"mode": "custom", "variant_id": tag}


def _check_recipe(task: str, model_id: str, recipe: Any, variant_ids: set[Any]) -> str:
    """Raise 422 for a malformed ``recipe`` of one entry; returns its tag."""
    if recipe is None:
        return ""
    if not isinstance(recipe, dict):
        raise _unprocessable(
            "recipe_must_be_object",
            f"model {model_id!r}: recipe must be an object",
            model_id=model_id,
        )
    mode = recipe.get("mode", "base")
    if mode not in RECIPE_MODES:
        raise _unprocessable(
            "recipe_mode_invalid",
            f"model {model_id!r}: recipe mode must be one of {list(RECIPE_MODES)}",
            model_id=model_id,
            modes=list(RECIPE_MODES),
        )
    wanted = recipe.get("variant_id")
    if mode == "custom" and (not isinstance(wanted, str) or wanted not in variant_ids):
        raise _unprocessable(
            "recipe_variant_not_found",
            f"model {model_id!r}: recipe variant {recipe.get('variant_id')!r} does not exist",
            model_id=model_id,
            variant_id=str(recipe.get("variant_id")),
        )
    return recipe_tag(task, recipe)


def validate_model_selection(task: str, selection: dict[str, Any] | None) -> None:
    """Validate a model selection's ``models`` list and its ``forecast`` /
    ``validation`` blocks (422 on error)."""
    from pycaret_server.llm_vs.service import normalize as _check_llm_candidates

    _check_llm_candidates(task, selection)
    if (selection or {}).get("forecast") is not None:
        _validate_forecast(task, selection["forecast"])
    if (selection or {}).get("validation") is not None:
        validate_validation_block(task, selection["validation"])
    if (selection or {}).get("automl") is not None or (selection or {}).get("imbalance") is not None:
        # AutoML mode / budgets and class balancing (``pycaret_server.automl``).
        from pycaret_server.automl import imbalance as _imbalance
        from pycaret_server.automl import modes as _modes

        _modes.parse(selection.get("automl"))
        _imbalance.parse(selection.get("imbalance"), task)
    models = (selection or {}).get("models")
    if not models:
        return
    if not isinstance(models, list):
        raise _unprocessable(
            "model_selection_models_must_be_a_list", "model_selection.models must be a list"
        )
    try:
        task_type = TaskType(task)
    except ValueError:
        return  # the caller reports invalid tasks itself
    seen: set[str] = set()
    variant_ids = {
        v.get("id")
        for v in (selection or {}).get("recipe_variants") or []
        if isinstance(v, dict) and isinstance(v.get("id"), str)
    }
    for i, entry in enumerate(models):
        if not isinstance(entry, dict):
            raise _unprocessable(
                "model_selection_models_i_must_be_an",
                f"model_selection.models[{i}] must be an object",
                i=i,
            )
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id:
            raise _unprocessable(
                "model_selection_models_i_id_must_be",
                f"model_selection.models[{i}].id must be a non-empty string",
                i=i,
            )
        recipe_tag = _check_recipe(task, model_id, entry.get("recipe"), variant_ids)
        identity = f"{model_id}@{recipe_tag}" if recipe_tag else model_id
        if identity in seen:
            raise _unprocessable(
                "model_model_id_is_listed_more_than",
                f"model {model_id!r} is listed more than once",
                model_id=model_id,
            )
        seen.add(identity)
        mode = entry.get("mode", "auto")
        if mode not in _MODES:
            raise _unprocessable(
                "model_model_id_mode_must_be_one",
                f"model {model_id!r}: mode must be one of {list(_MODES)}",
                model_id=model_id,
                modes=list(_MODES),
            )
        params = entry.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise _unprocessable(
                "model_model_id_params_must_be_an",
                f"model {model_id!r}: params must be an object",
                model_id=model_id,
            )
        card = model_card(task_type, model_id)
        if card is None:
            raise _unprocessable(
                "unknown_model_model_id_for_task_task",
                f"unknown model {model_id!r} for task {task!r}",
                model_id=model_id,
                task=task,
            )
        if mode == "manual":
            by_name = {p.name: p for p in card.hyperparameters}
            for name, value in params.items():
                param = by_name.get(name)
                if param is None:
                    raise _unprocessable(
                        "model_model_id_has_no_parameter_name",
                        f"model {model_id!r} has no parameter {name!r}",
                        model_id=model_id,
                        name=name,
                    )
                _check_value(model_id, param, value)
                allowed = allowed_values(task_type, model_id, name, value)
                if allowed is not None and not _is_default(param, value):
                    raise _unprocessable(
                        "param_out_of_range",
                        f"model {model_id!r} parameter {name!r}: {value!r} is outside what it "
                        f"accepts ({allowed})",
                        model_id=model_id,
                        param=name,
                        value=value,
                        allowed=allowed,
                    )
        if entry.get("tuning") is not None:
            fixed = set(params) if mode == "manual" else set()
            _validate_tuning(task_type, model_id, entry["tuning"], fixed)


def run_plan_from_selection(
    selection: dict[str, Any],
    task: str | None = None,
) -> tuple[str, str | None, dict[str, Any]]:
    """Map a model selection to ``(plan, model_id, plan_params)`` for ``RunCreate``.

    A non-empty ``models`` list is authoritative: it runs as a compare over
    those ids, in order, with ``model_params`` carrying only manual entries.
    The ``forecast`` and ``validation`` blocks never reach plan params (see
    ``forecast_setup_params`` / ``validation_setup_params``).

    When any entry names a recipe other than ``base``, ``trial_entries`` lists
    one item per trial (``key``, ``id``, ``recipe``, ``params``, ``tuning``): the
    same algorithm may then appear twice. ``include`` still lists each
    algorithm once; manual params and tuning ride on the entries instead of
    ``model_params`` / ``model_tuning``.
    """
    models = selection.get("models")
    if models:
        # Legacy include/exclude keys must not override the authoritative ids
        # (dispatch prefers ``include_models``).
        drop = (
            "mode",
            "model_id",
            "models",
            "include",
            "include_models",
            "forecast",
            "validation",
            "llm",
            "recipe_variants",
            # Built below from the validated models, never taken from the client.
            "trial_entries",
        )
        plan_params = {k: v for k, v in selection.items() if k not in drop}
        plan_params.pop("exclude", None)
        plan_params.pop("exclude_models", None)
        plan_params["include"] = list(dict.fromkeys(m["id"] for m in models))
        if any(recipe_tag(task or "", m.get("recipe")) for m in models):
            plan_params["trial_entries"] = [
                {
                    "key": trial_key(task or "", m["id"], m.get("recipe")),
                    "id": m["id"],
                    "recipe": _recipe_ref(task or "", m.get("recipe")),
                    "params": dict(m.get("params") or {}) if m.get("mode") == "manual" else {},
                    "tuning": (
                        normalise_tuning(m["tuning"])
                        if (m.get("tuning") or {}).get("method", "none") != "none"
                        else None
                    ),
                }
                for m in models
            ]
            return "compare", None, plan_params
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
        if k
        not in (
            "mode",
            "model_id",
            "forecast",
            "validation",
            "llm",
            "recipe_variants",
            "trial_entries",
        )
    }
    return ("compare" if mode == "compare" else "create"), selection.get("model_id"), plan_params
