"""Catch manual hyperparameters that can never work, before anything trains.

Two complementary checks:

* :func:`allowed_values`: one value against its hard limits. The limits come
  from scikit-learn's own ``_parameter_constraints`` where the estimator has
  them; a small table covers the libraries that only complain inside ``fit``
  (xgboost, lightgbm, catboost, pyod, sktime), plus a ceiling for "how many
  trees / rounds", which no library limits and which turns a typo into a run
  that never ends.
* :func:`probe_params`: the values *together*. The estimator is fitted on a
  small synthetic dataset with and without the user's values; an exception
  that only appears with them means the combination is impossible (an L1
  penalty with a solver that cannot do it, early stopping with no validation
  data, ...). Anything that depends on the user's data (more clusters than
  rows, a negative target for Poisson) is not judged here.
"""

from __future__ import annotations

import math
import numbers
import re
import warnings
from typing import Any

from pycaret.core.tasks import TaskType

# (low, low included, high, high included); ``None`` = unbounded.
_Limit = tuple[float | None, bool, float | None, bool]
_POSITIVE: _Limit = (0, False, None, False)
_NON_NEGATIVE: _Limit = (0, True, None, False)
_AT_LEAST_1: _Limit = (1, True, None, False)
_AT_LEAST_2: _Limit = (2, True, None, False)
_FRACTION: _Limit = (0, False, 1, True)

#: Rounds / trees: beyond this a run is a typo, not a model.
_ROUNDS: _Limit = (1, True, 10000, True)
_CEILINGS: dict[str, _Limit] = {
    name: _ROUNDS for name in ("n_estimators", "iterations", "n_iterations", "num_boost_round")
}

_LIMITS: dict[str, dict[str, _Limit]] = {
    "xgboost": {
        "learning_rate": _POSITIVE,
        "max_depth": _NON_NEGATIVE,
        "gamma": _NON_NEGATIVE,
        "min_child_weight": _NON_NEGATIVE,
        "subsample": _FRACTION,
        "colsample_bytree": _FRACTION,
        "colsample_bylevel": _FRACTION,
        "colsample_bynode": _FRACTION,
        "reg_alpha": _NON_NEGATIVE,
        "reg_lambda": _NON_NEGATIVE,
        "scale_pos_weight": _POSITIVE,
        "max_delta_step": _NON_NEGATIVE,
        "max_leaves": _NON_NEGATIVE,
        "max_bin": _AT_LEAST_2,
        "num_parallel_tree": _AT_LEAST_1,
    },
    "lightgbm": {
        "learning_rate": _POSITIVE,
        "num_leaves": (2, True, 131072, True),
        "subsample": _FRACTION,
        "colsample_bytree": _FRACTION,
        "bagging_fraction": _FRACTION,
        "feature_fraction": _FRACTION,
        "reg_alpha": _NON_NEGATIVE,
        "reg_lambda": _NON_NEGATIVE,
        "min_child_weight": _NON_NEGATIVE,
        "min_child_samples": _NON_NEGATIVE,
        "min_split_gain": _NON_NEGATIVE,
        "subsample_for_bin": _AT_LEAST_1,
    },
    "catboost": {
        "depth": (1, True, 16, True),
        "max_depth": (1, True, 16, True),
        "learning_rate": _POSITIVE,
        "eta": _POSITIVE,
        "l2_leaf_reg": _NON_NEGATIVE,
        "random_strength": _NON_NEGATIVE,
        "border_count": (1, True, 65535, True),
        "bagging_temperature": _NON_NEGATIVE,
        "subsample": _FRACTION,
        "rsm": _FRACTION,
    },
    "pyod": {
        "contamination": (0, False, 0.5, True),
        "n_neighbors": _AT_LEAST_1,
        "n_bins": _AT_LEAST_2,
        "alpha": (0, False, 1, False),
        "ref_set": _AT_LEAST_1,
        "perplexity": _AT_LEAST_1,
        "nu": _FRACTION,
        "n_clusters": _AT_LEAST_2,
        "beta": _AT_LEAST_1,
        "support_fraction": _FRACTION,
        "max_samples": _POSITIVE,
        "max_features": _POSITIVE,
        "leaf_size": _AT_LEAST_1,
        "p": _AT_LEAST_1,
        "tol": _NON_NEGATIVE,
        "eps": _POSITIVE,
    },
    "sktime": {
        "sp": _AT_LEAST_1,
        "window_length": _AT_LEAST_1,
        "degree": (0, True, 10, True),
        "smoothing": (0, True, 1, True),
        "maxiter": _AT_LEAST_1,
    },
    "pycaret": {
        "sp": _AT_LEAST_1,
        "window_length": _AT_LEAST_1,
        "degree": (1, True, 10, True),
    },
}


def _number(value: float) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:g}" if isinstance(value, float) else str(value)


def _limit_text(limit: _Limit) -> str:
    """Language-neutral range text: ``≥ 1``, ``0 – 1``, ``> 0, ≤ 0.5``."""
    lo, lo_in, hi, hi_in = limit
    if lo is not None and hi is not None and lo_in and hi_in:
        return f"{_number(lo)} – {_number(hi)}"
    parts = []
    if lo is not None:
        parts.append(f"{'≥' if lo_in else '>'} {_number(lo)}")
    if hi is not None:
        parts.append(f"{'≤' if hi_in else '<'} {_number(hi)}")
    return ", ".join(parts)


def _inside(limit: _Limit, value: float) -> bool:
    lo, lo_in, hi, hi_in = limit
    if lo is not None and (value < lo or (value == lo and not lo_in)):
        return False
    return not (hi is not None and (value > hi or (value == hi and not hi_in)))


def _is_interval(c: Any) -> bool:
    return hasattr(c, "left") and hasattr(c, "right") and hasattr(c, "closed")


def _constraint_text(constraints: list[Any]) -> str | None:
    """The numeric / choice parts of a scikit-learn constraint list, as text."""
    from pycaret.api.param_ranges import option_sort_key

    parts: list[str] = []
    for c in constraints:
        if _is_interval(c):
            lo = None if c.left is None or c.left == -math.inf else float(c.left)
            hi = None if c.right is None or c.right == math.inf else float(c.right)
            if lo is not None or hi is not None:
                parts.append(
                    _limit_text(
                        (lo, c.closed in ("left", "both"), hi, c.closed in ("right", "both"))
                    )
                )
        elif hasattr(c, "options"):
            parts.extend(sorted((str(o) for o in c.options if o is not None), key=option_sort_key))
        elif c is None:
            parts.append("None")
    return ", ".join(dict.fromkeys(parts)) or None


def _container(task: TaskType, model_id: str) -> Any:
    from pycaret.api.catalogue import model_containers

    try:
        return model_containers(task).get(model_id)
    except Exception:  # noqa: BLE001 - an unavailable registry judges nothing
        return None


def allowed_values(task: TaskType, model_id: str, name: str, value: Any) -> str | None:
    """What ``model_id`` accepts for ``name`` when ``value`` is outside it, else ``None``.

    The text is symbols and numbers only (``≥ 1, None``), so it reads the same
    in any language. Values that cannot be judged are accepted.
    """
    class_def = getattr(_container(task, model_id), "class_def", None)
    if class_def is None:
        return None
    if isinstance(value, numbers.Real) and not isinstance(value, bool):
        package = (getattr(class_def, "__module__", "") or "").split(".", 1)[0]
        for limit in (_LIMITS.get(package, {}).get(name), _CEILINGS.get(name)):
            if limit is not None and not _inside(limit, float(value)):
                return _limit_text(limit)
    constraints = getattr(class_def, "_parameter_constraints", None)
    if not isinstance(constraints, dict) or not isinstance(constraints.get(name), list):
        return None
    try:
        from sklearn.utils._param_validation import make_constraint

        if any(make_constraint(c).is_satisfied_by(value) for c in constraints[name]):
            return None
        return _constraint_text(constraints[name])
    except Exception:  # noqa: BLE001 - private sklearn API: never block on it
        return None


# ------------------------------------------------------------ combinations

#: Probed with a token budget: they cost time and cannot be "incompatible".
_PROBE_CAPS = {
    "n_estimators": 5,
    "iterations": 5,
    "max_iter": 50,
    "n_init": 1,
    "n_iter": 20,
    "max_fun": 200,
    "max_trials": 20,
    "n_restarts_optimizer": 0,
    "maxiter": 20,
}
_PROBE_ROWS = 80
#: Messages about the number of rows / columns / values, not about the settings.
_DATA_DEPENDENT = re.compile(
    r"n_samples|neighbors|number of (samples|features|rows|atoms)|n_features|"
    r"more clusters than samples|larger than|is too large|fewer|least populated|"
    r"target label|label must be greater|negative|not enough|converge|n_components",
    re.I,
)


def _probe_data(task: TaskType) -> tuple[Any, Any]:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(_PROBE_ROWS, 4)), columns=list("abcd"))  # noqa: N806
    signal = X["a"] + 0.5 * X["b"] + rng.normal(scale=0.2, size=_PROBE_ROWS)
    if task == TaskType.CLASSIFICATION:
        return X, (signal > signal.median()).astype(int)
    return X, signal - signal.min() + 1.0  # positive, so no loss objects to its sign


def _fit_error(container: Any, task: TaskType, params: dict[str, Any]) -> str | None:
    X, y = _probe_data(task)  # noqa: N806
    merged = {**dict(getattr(container, "args", {}) or {}), **params}
    for name, cap in _PROBE_CAPS.items():
        value = merged.get(name)
        if isinstance(value, int) and not isinstance(value, bool):
            merged[name] = min(value, cap)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            model = container.class_def(**merged)
            if task in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
                model.fit(X, y)
                model.predict(X.head(5))
            else:
                model.fit(X)
        except MemoryError:
            return None
        except Exception as e:  # noqa: BLE001 - any refusal is the answer
            return clean_reason(e)
    return None


def clean_reason(exc: BaseException) -> str:
    """One readable line of a library's error: no paths, stamps or tracebacks."""
    text = str(exc).strip()
    text = re.split(r"Stack trace|Traceback|\n\s*\n", text)[0]
    text = re.sub(r"^\[\d\d:\d\d:\d\d\]\s*", "", text)
    text = re.sub(r"\S*[\\/]\S*\.(cpp|cu|cc|h|py)\b[:,]?(\d+:)?", "", text)
    text = re.sub(r"\s+at\s*,?\s*line \d+\s*\.?", "", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    text = re.sub(r"\s+", " ", " ".join(lines[:2])).strip()
    return text[:300] or type(exc).__name__


def probe_params(task: TaskType, model_id: str, params: dict[str, Any]) -> str | None:
    """Why ``params`` can never work together for ``model_id``, or ``None``.

    Fits a token-sized version on 80 synthetic rows. Time series models and
    estimators that fail even with their defaults are not judged.
    """
    if not params or task == TaskType.TIME_SERIES:
        return None
    container = _container(task, model_id)
    if container is None or getattr(container, "class_def", None) is None:
        return None
    reason = _fit_error(container, task, dict(params))
    if reason is None or _DATA_DEPENDENT.search(reason):
        return None
    if _fit_error(container, task, {}) is not None:
        return None  # broken without the user's values too: not their doing
    return reason
