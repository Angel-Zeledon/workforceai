"""Imbalanced classes: what a classification trial does about a rare class.

``plan_params.imbalance`` (or ``model_selection.imbalance``)::

    {"method": "none" | "class_weight" | "oversample" | "smote" | "undersample",
     "ratio": 0.1-1.0}        # resampling only: smaller classes vs the largest

- ``class_weight`` sets the algorithm's own balancing setting when it has one
  (``class_weight="balanced"``, CatBoost ``auto_class_weights="Balanced"``,
  XGBoost ``scale_pos_weight`` for two classes). The model is otherwise the
  same, so tuning still works. Algorithms without such a setting train as
  usual and say so in their notes.
- The resampling methods wrap the algorithm in the engine's
  ``ResampledClassifier``, which rebalances only the rows it is fitted on: the
  training part of each cross-validation fold, never the rows it is scored on.
  Tuning is skipped for these trials (the search space belongs to the inner
  algorithm).

Choosing the decision threshold is the existing decision / cost panel.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.errors import ApiError

METHODS = ("none", "class_weight", "oversample", "smote", "undersample")
RESAMPLING = ("oversample", "smote", "undersample")
MIN_RATIO = 0.1
#: ``create_model`` arguments that are not the algorithm's hyperparameters.
_CREATE_OPTIONS = frozenset({"fold", "groups", "cross_validation", "round", "verbose", "fit_kwargs"})


def parse(raw: Any, task: str | None) -> dict[str, Any] | None:
    """The validated ``imbalance`` block (``None`` when absent or ``none``); 422 otherwise."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ApiError(422, "imbalance_setting_invalid", "imbalance must be an object", field="imbalance")
    method = raw.get("method", "none")
    if method not in METHODS:
        raise ApiError(
            422,
            "imbalance_method_invalid",
            f"imbalance.method must be one of {list(METHODS)}",
            methods=list(METHODS),
        )
    if method == "none":
        return None
    if task is not None and str(task) != "classification":
        raise ApiError(
            422,
            "imbalance_classification_only",
            "class balancing only applies to classification",
        )
    out: dict[str, Any] = {"method": method}
    if method in RESAMPLING:
        ratio = raw.get("ratio", 1.0)
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not (
            MIN_RATIO <= float(ratio) <= 1.0
        ):
            raise ApiError(
                422,
                "imbalance_setting_invalid",
                "imbalance.ratio must be from 0.1 to 1",
                field="ratio",
            )
        out["ratio"] = float(ratio)
    return out


def _balancing_param(model: Any, y: Any) -> tuple[str, Any] | None:
    """The algorithm's own class-balancing setting, when it has one."""
    import numpy as np

    params = model.get_params(deep=False) if hasattr(model, "get_params") else {}
    if "class_weight" in params:
        return "class_weight", "balanced"
    if "auto_class_weights" in params:
        return "auto_class_weights", "Balanced"
    if "scale_pos_weight" in params and y is not None:
        labels, counts = np.unique(np.asarray(y), return_counts=True)
        if len(labels) == 2 and counts.min() > 0:
            return "scale_pos_weight", float(counts.max() / counts.min())
    return None


def prepare(
    exp: Any, model_id: str, plan_params: dict[str, Any], block: dict[str, Any] | None
) -> tuple[Any, dict[str, Any], dict[str, Any] | None]:
    """``(estimator or id, create_model kwargs, record)`` for one trial.

    ``record`` (``None`` without balancing) is stored on the trial as
    ``params["_imbalance"]``: method, ratio, the setting used, or why none.
    """
    if not block:
        return model_id, plan_params, None
    method = block["method"]
    options = {k: v for k, v in plan_params.items() if k in _CREATE_OPTIONS}
    hyper = {k: v for k, v in plan_params.items() if k not in _CREATE_OPTIONS}
    state = getattr(exp, "_fit_state", None) or {}
    y = state.get("y_train_transformed", state.get("y_train"))
    model, _ = exp._resolve_supervised_estimator(model_id, hyper)  # noqa: SLF001
    if method == "class_weight":
        found = _balancing_param(model, y)
        if found is None:
            return model_id, plan_params, {"method": method, "applied": False}
        name, value = found
        return model_id, {**plan_params, name: value}, {
            "method": method,
            "applied": True,
            "param": name,
            "value": value,
        }
    from pycaret.core.resample import ResampledClassifier

    wrapped = ResampledClassifier(
        estimator=model,
        method=method,
        ratio=float(block.get("ratio", 1.0)),
        random_state=int(getattr(exp, "session_id", 0) or 0),
    )
    return wrapped, options, {
        "method": method,
        "applied": True,
        "ratio": float(block.get("ratio", 1.0)),
    }


def is_resampling(block: Any) -> bool:
    return isinstance(block, dict) and block.get("method") in RESAMPLING
