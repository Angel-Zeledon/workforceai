"""Score the current model and a candidate on the same holdout rows.

A retrain used to compare the deployed model's *stored* score (measured on an
older dataset, maybe a different split) with the candidate's cross-validation
score on the new data: two numbers measured on different rows, so a candidate
could "win" only because the new data were easier, and a model was promoted
on a stale number. A promotion decision now scores both saved pipelines on
the retrain run's own holdout (the newest rows for an out-of-time split, see
:mod:`pycaret_server.runs.holdout`), with the same formula, right before it
decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Holdout rows scored at most (a fixed-seed sample above it), to bound the work.
MAX_ROWS = 20_000

CLASSIFICATION_METRICS = ("Accuracy", "AUC", "PR-AUC", "Recall", "Prec.", "F1", "Kappa", "MCC")
REGRESSION_METRICS = ("MAE", "MSE", "RMSE", "R2", "MAPE")


class NotComparable(Exception):
    """The two models can't be scored on the same rows; the reason is in the message."""


@dataclass(frozen=True)
class SameHoldout:
    """Both models' ``metric`` on the same ``rows`` holdout rows."""

    metric: str
    current: float
    candidate: float
    rows: int
    period: dict[str, Any] | None = None


def supported(metric: str, task: str | None) -> bool:
    """True when ``metric`` can be recomputed on a holdout for ``task``."""
    if task == "classification":
        return metric in CLASSIFICATION_METRICS
    if task == "regression":
        return metric in REGRESSION_METRICS
    return False


def _classification(
    pipe: Any, X: Any, y: Any, metric: str, positive_class: str | None = None
) -> float:
    import numpy as np
    from sklearn import metrics as skm

    from pycaret_server.api.impact import _classes

    y_true = np.asarray(y).astype(str)
    labels = sorted(set(y_true))
    binary = len(labels) == 2
    # The engine's positive class: the second of the sorted labels.
    positive = labels[1] if binary else None
    if metric == "PR-AUC":
        return _rare_class_average_precision(pipe, X, y, y_true, labels, positive_class)
    if metric == "AUC":
        if not hasattr(pipe, "predict_proba"):
            raise NotComparable("a model gives no probabilities, so AUC can't be measured")
        proba = np.asarray(pipe.predict_proba(X))
        classes = _classes(pipe, y)
        if proba.ndim != 2 or proba.shape[1] != len(classes):
            raise NotComparable("the model's probabilities do not match its classes")
        if binary:
            if positive not in classes:
                raise NotComparable(f"the model does not know the class {positive!r}")
            return float(skm.roc_auc_score(y_true == positive, proba[:, classes.index(positive)]))
        return float(
            skm.roc_auc_score(y_true, proba, multi_class="ovr", average="weighted", labels=classes)
        )
    pred = np.asarray(pipe.predict(X)).astype(str)
    if metric == "Accuracy":
        return float(skm.accuracy_score(y_true, pred))
    if metric == "Kappa":
        return float(skm.cohen_kappa_score(y_true, pred))
    if metric == "MCC":
        return float(skm.matthews_corrcoef(y_true, pred))
    score = {"Recall": skm.recall_score, "Prec.": skm.precision_score, "F1": skm.f1_score}[metric]
    if binary:
        return float(score(y_true, pred, pos_label=positive, average="binary", zero_division=0))
    return float(score(y_true, pred, average="weighted", zero_division=0))


def pr_auc_class(labels: list, y_true: Any, positive_class: str | None = None) -> str:
    """The class PR-AUC is about, as the engine scores it: ``positive_class`` when it is
    one of the two labels, else the rarer one (backtests and same-row retrains share it)."""
    import numpy as np

    if positive_class is not None and str(positive_class) in labels:
        return str(positive_class)
    t = np.asarray(y_true).astype(str)
    return min(labels, key=lambda c: int((t == c).sum()))


def _rare_class_average_precision(
    pipe: Any, X: Any, y: Any, y_true: Any, labels: list, positive_class: str | None = None
) -> float:
    """Average precision of the class acted on (``positive_class`` when it is one
    of the two, else the rarer), as the engine's PR-AUC."""
    import numpy as np
    from sklearn import metrics as skm

    from pycaret_server.api.impact import _classes

    if len(labels) != 2:
        raise NotComparable("PR-AUC needs exactly two classes")
    if not hasattr(pipe, "predict_proba"):
        raise NotComparable("a model gives no probabilities, so PR-AUC can't be measured")
    rare = pr_auc_class(labels, y_true, positive_class)
    proba = np.asarray(pipe.predict_proba(X))
    classes = _classes(pipe, y)
    if proba.ndim != 2 or proba.shape[1] != len(classes) or rare not in classes:
        raise NotComparable("the model's probabilities do not match its classes")
    return float(skm.average_precision_score(y_true == rare, proba[:, classes.index(rare)]))


def _regression(pipe: Any, X: Any, y: Any, metric: str) -> float:
    import numpy as np
    from sklearn import metrics as skm

    y_true = np.asarray(y, dtype=float)
    pred = np.asarray(pipe.predict(X), dtype=float)
    if metric == "MAE":
        return float(skm.mean_absolute_error(y_true, pred))
    if metric == "MSE":
        return float(skm.mean_squared_error(y_true, pred))
    if metric == "RMSE":
        return float(np.sqrt(skm.mean_squared_error(y_true, pred)))
    if metric == "R2":
        return float(skm.r2_score(y_true, pred))
    return float(skm.mean_absolute_percentage_error(y_true, pred))


def metric_on(
    pipe: Any, X: Any, y: Any, metric: str, task: str | None, positive_class: str | None = None
) -> float:
    """``metric`` of ``pipe`` on ``(X, y)``. Raises :class:`NotComparable`."""
    import math

    if not supported(metric, task):
        raise NotComparable(f"{metric} can't be recomputed on held-out rows for {task}")
    try:
        if task == "classification":
            value = _classification(pipe, X, y, metric, positive_class)
        else:
            value = _regression(pipe, X, y, metric)
    except NotComparable:
        raise
    except Exception as exc:  # noqa: BLE001 — any failure means "not comparable"
        raise NotComparable(f"scoring failed: {type(exc).__name__}: {exc}") from exc
    if not math.isfinite(value):
        raise NotComparable(f"{metric} is not a finite number on these rows")
    return value


def compare_on_run_holdout(
    db: Any,
    run: Any,
    current_stored: str | None,
    candidate_stored: str | None,
    metric: str,
    task: str | None,
) -> SameHoldout:
    """Score both saved pipelines on ``run``'s holdout. Raises :class:`NotComparable`."""
    from pycaret_server.api.impact import _holdout_frame, _load_pipe
    from pycaret_server.errors import ApiError
    from pycaret_server.runs.holdout import holdout_split

    if not current_stored or not candidate_stored:
        raise NotComparable("a model file is missing")
    if not supported(metric, task):
        raise NotComparable(f"{metric} can't be recomputed on held-out rows for {task}")
    try:
        df, target, snap = _holdout_frame(run, db)
        _, X_test, _, y_test, period = holdout_split(df, target, str(task), snap)
        current = _load_pipe(current_stored)
        candidate = _load_pipe(candidate_stored)
    except ApiError as exc:
        raise NotComparable(str(exc.detail)) from exc
    except Exception as exc:  # noqa: BLE001
        raise NotComparable(f"{type(exc).__name__}: {exc}") from exc
    keep = y_test.notna()
    X_test, y_test = X_test[keep], y_test[keep]
    if len(X_test) == 0:
        raise NotComparable("the holdout has no rows with a known answer")
    if len(X_test) > MAX_ROWS:
        X_test = X_test.sample(n=MAX_ROWS, random_state=0)
        y_test = y_test.loc[X_test.index]
    positive = (snap.get("setup_params") or {}).get("positive_class")
    positive = str(positive) if positive is not None else None
    return SameHoldout(
        metric=metric,
        current=metric_on(current, X_test, y_test, metric, task, positive),
        candidate=metric_on(candidate, X_test, y_test, metric, task, positive),
        rows=int(len(X_test)),
        period=period,
    )
