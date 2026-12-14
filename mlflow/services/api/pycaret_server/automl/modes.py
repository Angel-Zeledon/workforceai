"""AutoML depth modes: which algorithms a run tries, in how many stages, on how much data.

``plan_params.automl`` (or a pipeline's ``model_selection.automl``)::

    {"mode": "quick" | "autopilot" | "comprehensive" | "manual",
     "max_minutes": 1-1440 | null,     # wall clock from the run's start
     "max_models": 1-100 | null,       # candidates kept, in priority order
     "early_stopping": {"patience": 2-20, "min_delta": >= 0} | null}

- ``quick``: a short list of fast, usually strong algorithms, 3 folds.
- ``autopilot``: the task's default list. Classification / regression screen
  every candidate on a sample of the rows (stage 1), then retrain the best few
  on all rows with a small random search (stage 2).
- ``comprehensive``: every algorithm this server can run; stage 1 on all rows,
  stage 2 tunes the best few with a larger search.
- ``manual``: the user's own list; budgets and early stopping still apply.

Time series, clustering and anomaly detection run one stage (sampling rows of a
series breaks it, and the unsupervised tasks have nothing to tune towards).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pycaret_server.errors import ApiError

MODES = ("quick", "autopilot", "comprehensive", "manual")
MAX_MODELS_CAP = 100
MAX_MINUTES_CAP = 1440
MIN_PATIENCE, MAX_PATIENCE = 2, 20
QUICK_FOLDS = 3

#: Autopilot screening sample: share of the rows, never fewer than the floor.
AUTOPILOT_SAMPLE = 0.32
AUTOPILOT_MIN_SAMPLE_ROWS = 1000
AUTOPILOT_TOP = 4
AUTOPILOT_ITER = 10
COMPREHENSIVE_TOP = 5
COMPREHENSIVE_ITER = 25
#: Tasks with a second (retrain + tune) stage.
STAGED_TASKS = ("classification", "regression")

#: Fast algorithms that are usually near the top, per task (kept when installed).
QUICK_MODELS: dict[str, list[str]] = {
    "classification": ["lightgbm", "rf", "et", "lr", "dt", "ridge", "nb"],
    "regression": ["lightgbm", "rf", "et", "gbr", "ridge", "lr", "dt"],
    "time_series": ["naive", "snaive", "ets", "theta", "exp_smooth"],
    "clustering": ["kmeans", "birch", "hclust"],
    "anomaly": ["iforest", "lof", "knn", "pca"],
}
#: Gradient-boosting libraries Autopilot adds to the default list when installed.
BOOSTERS = ("lightgbm", "xgboost", "catboost")
#: Order in which candidates survive a ``max_models`` cut (others keep their order after these).
PRIORITY = (
    "lightgbm",
    "rf",
    "et",
    "xgboost",
    "catboost",
    "gbc",
    "gbr",
    "lr",
    "ridge",
    "ets",
    "theta",
    "auto_arima",
    "kmeans",
    "iforest",
)
#: Never a candidate of its own (the baseline row already is the dummy model).
_EXCLUDED = frozenset({"dummy"})


@dataclass(frozen=True)
class AutoMLSettings:
    """Validated ``automl`` block."""

    mode: str = "manual"
    max_minutes: int | None = None
    max_models: int | None = None
    patience: int | None = None
    min_delta: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "max_minutes": self.max_minutes,
            "max_models": self.max_models,
            "early_stopping": (
                {"patience": self.patience, "min_delta": self.min_delta}
                if self.patience
                else None
            ),
        }


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "automl_setting_invalid", message, field=field)


def _int_in(raw: Any, field: str, lo: int, hi: int) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or not lo <= raw <= hi:
        raise _invalid(field, f"automl.{field} must be a whole number from {lo} to {hi}")
    return raw


def parse(raw: Any) -> AutoMLSettings | None:
    """The validated settings of an ``automl`` block (``None`` when absent); 422 otherwise."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise _invalid("automl", "automl must be an object")
    unknown = set(raw) - {"mode", "max_minutes", "max_models", "early_stopping"}
    if unknown:
        raise _invalid(sorted(unknown)[0], f"automl has no setting {sorted(unknown)[0]!r}")
    mode = raw.get("mode", "manual")
    if mode not in MODES:
        raise ApiError(
            422,
            "automl_mode_invalid",
            f"automl.mode must be one of {list(MODES)}",
            modes=list(MODES),
        )
    max_minutes = _int_in(raw.get("max_minutes"), "max_minutes", 1, MAX_MINUTES_CAP)
    max_models = _int_in(raw.get("max_models"), "max_models", 1, MAX_MODELS_CAP)
    patience: int | None = None
    min_delta = 0.0
    stop = raw.get("early_stopping")
    if stop is not None:
        if not isinstance(stop, dict):
            raise _invalid("early_stopping", "automl.early_stopping must be an object")
        patience = _int_in(stop.get("patience", 3), "patience", MIN_PATIENCE, MAX_PATIENCE)
        delta = stop.get("min_delta", 0.0)
        if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not 0 <= delta <= 1:
            raise _invalid("min_delta", "automl.early_stopping.min_delta must be from 0 to 1")
        min_delta = float(delta)
    return AutoMLSettings(mode, max_minutes, max_models, patience, min_delta)


def available_models(task: str) -> list[str]:
    """Algorithm ids this server can train for ``task`` (installed packages only)."""
    from pycaret.api.catalogue import model_containers
    from pycaret.core.tasks import TaskType

    try:
        containers = model_containers(TaskType(task))
    except ValueError:
        return []
    return [
        mid
        for mid, c in containers.items()
        if getattr(c, "active", True) is not False and mid not in _EXCLUDED
    ]


def _prioritised(ids: list[str]) -> list[str]:
    first = [m for m in PRIORITY if m in ids]
    return first + [m for m in ids if m not in first]


def candidates(
    task: str,
    settings: AutoMLSettings,
    *,
    manual: list[str],
    disabled: frozenset[str] = frozenset(),
) -> tuple[list[str], list[str]]:
    """``(kept, cut)``: the candidates of a run and those a ``max_models`` cap left out.

    ``manual`` is what the run would train without a mode (the user's list or
    the task default); the modes other than ``manual`` replace it.
    """
    from pycaret_server.runs.decompose import default_model_ids

    available = set(available_models(task))
    if settings.mode == "quick":
        ids = [m for m in QUICK_MODELS.get(task, []) if m in available]
    elif settings.mode == "autopilot":
        ids = list(default_model_ids(task))
        if task in STAGED_TASKS:
            ids += [m for m in BOOSTERS if m in available and m not in ids]
        ids = _prioritised([m for m in ids if not available or m in available])
    elif settings.mode == "comprehensive":
        ids = _prioritised(sorted(available))
    else:
        ids = list(manual)
    ids = [m for m in dict.fromkeys(ids) if m not in disabled]
    if settings.max_models is not None and len(ids) > settings.max_models:
        return ids[: settings.max_models], ids[settings.max_models :]
    return ids, []


def staged(task: str, settings: AutoMLSettings) -> bool:
    """Whether the run has a retrain-and-tune second stage."""
    return settings.mode in ("autopilot", "comprehensive") and task in STAGED_TASKS


def _server() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def server_defaults() -> dict[str, Any]:
    """The install's search shape (``PYCARET_AUTOML_*``), shown by ``GET /automl/limits``."""
    st = _server()
    return {
        "autopilot_sample": float(st.automl_autopilot_sample),
        "autopilot_top": int(st.automl_autopilot_top),
        "comprehensive_top": int(st.automl_comprehensive_top),
        "min_sample_rows": int(st.automl_min_sample_rows),
        "full_data_below_rows": int(st.automl_full_data_below_rows),
        "min_rows_per_class": int(st.automl_min_rows_per_class),
    }


def stage_one_sample(task: str, settings: AutoMLSettings) -> float | None:
    """Share of the rows stage 1 trains on (``None``: all rows)."""
    if settings.mode == "autopilot" and task in STAGED_TASKS:
        share = float(_server().automl_autopilot_sample)
        return None if share >= 1.0 else share
    return None


def stage_two_size(settings: AutoMLSettings) -> int:
    st = _server()
    return int(
        st.automl_comprehensive_top if settings.mode == "comprehensive" else st.automl_autopilot_top
    )


def apply_caps(
    settings: AutoMLSettings, max_models: int | None, max_minutes: int | None
) -> tuple[AutoMLSettings, dict[str, Any]]:
    """Cut the budgets to the account's caps (``None`` = no cap).

    A run that asks for more, or for no limit, gets the cap; the second value
    says which budgets were cut (``{"max_models": 30}``) so the run can show it.
    """
    from dataclasses import replace

    cut: dict[str, Any] = {}
    models, minutes = settings.max_models, settings.max_minutes
    if max_models is not None and (models is None or models > max_models):
        models = max_models
        cut["max_models"] = max_models
    if max_minutes is not None and (minutes is None or minutes > max_minutes):
        minutes = max_minutes
        cut["max_minutes"] = max_minutes
    return replace(settings, max_models=models, max_minutes=minutes), cut


def stage_two_tuning(settings: AutoMLSettings) -> dict[str, Any]:
    """The search stage-2 trials run after training (the worker's ``tuning`` block)."""
    from pycaret_server.tuning_limits import (
        DEFAULT_TUNING_FOLDS,
        DEFAULT_TUNING_TIMEOUT_S,
        optuna_available,
    )

    if settings.mode == "comprehensive":
        if optuna_available():
            return {
                "method": "optuna",
                "folds": DEFAULT_TUNING_FOLDS,
                "n_trials": COMPREHENSIVE_ITER,
                "timeout": DEFAULT_TUNING_TIMEOUT_S,
            }
        return {"method": "random", "folds": DEFAULT_TUNING_FOLDS, "n_iter": COMPREHENSIVE_ITER}
    return {"method": "random", "folds": DEFAULT_TUNING_FOLDS, "n_iter": AUTOPILOT_ITER}


def plan_block(
    task: str,
    settings: AutoMLSettings,
    kept: list[str],
    cut: list[str],
    capped: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What the run snapshot records about its search (read by the log and the worker)."""
    return {
        **settings.as_dict(),
        "task": task,
        "stages": 2 if staged(task, settings) else 1,
        "sample": stage_one_sample(task, settings),
        "min_sample_rows": int(_server().automl_min_sample_rows),
        "full_data_below_rows": int(_server().automl_full_data_below_rows),
        "min_rows_per_class": int(_server().automl_min_rows_per_class),
        "stage_two_size": stage_two_size(settings) if staged(task, settings) else 0,
        "stage_two_tuning": stage_two_tuning(settings) if staged(task, settings) else None,
        "candidates": list(kept),
        "cut_by_max_models": list(cut),
        "folds": QUICK_FOLDS if settings.mode == "quick" else None,
        "capped_by_account": dict(capped or {}),
    }
