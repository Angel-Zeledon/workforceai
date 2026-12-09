"""Evaluate one hyperparameter candidate of a tabular model by cross-validation.

:class:`TabularObjective` is the built-in "trial runner": it scores a candidate
fold by fold (reporting the running mean after each fold, so a pruner can stop a
bad candidate early) or, for warm-start estimators, trains it in chunks on the
first fold and reports the validation score at each checkpoint (resource
``iterations``). It also measures the secondary metrics a constraint or a second
objective may use: ``fit_time_s``, ``latency_ms`` (predicting 1000 rows) and
``model_size_mb`` (pickled size).

Values handed to ``report`` and returned are in the units of the objective: a
metric that sklearn signs as "greater is better" (``neg_mean_absolute_error``)
is flipped back, so MAE is a positive number to minimise.
"""

from __future__ import annotations

import math
import pickle
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from pycaret.core.hpo.study import Objective

MEASURED = ("fit_time_s", "latency_ms", "model_size_mb")
LATENCY_ROWS = 1000
MAX_CHECKPOINTS = 8
_ITER_PARAMS = ("n_estimators", "max_iter")

CLASSIFICATION_SCORERS = {
    "Accuracy": "accuracy", "AUC": "roc_auc", "Recall": "recall_macro", "Prec.": "precision_macro",
    "F1": "f1_macro", "PR-AUC": "average_precision", "LogLoss": "neg_log_loss",
}
REGRESSION_SCORERS = {
    "R2": "r2", "MAE": "neg_mean_absolute_error", "MSE": "neg_mean_squared_error",
    "RMSE": "neg_root_mean_squared_error", "MAPE": "neg_mean_absolute_percentage_error",
}


#: Metrics where a smaller number is better (the default direction offered in a UI).
MINIMISE = frozenset({"MAE", "MSE", "RMSE", "MAPE", "LogLoss", *MEASURED})


def default_direction(metric: str) -> str:
    return "minimize" if metric in MINIMISE else "maximize"


def metric_options(task: str) -> list[dict[str, str]]:
    """Metrics a study of a ``classification`` / ``regression`` model may optimise or constrain."""
    table = CLASSIFICATION_SCORERS if task == "classification" else REGRESSION_SCORERS
    names = [*table, *MEASURED]
    return [{"metric": n, "direction": default_direction(n)} for n in names]


class TrialPruned(Exception):
    """Raised inside an objective when the pruner says stop."""


@dataclass
class Evaluation:
    values: list[float]
    metrics: dict[str, float]
    reported: dict[int, float]


Resolver = Callable[[str], "tuple[Any, float]"]


def default_resolver(task: str, y: Any = None) -> Resolver:
    """Metric name -> (sklearn scorer, sign) for standalone use (no Experiment)."""
    table = CLASSIFICATION_SCORERS if task == "classification" else REGRESSION_SCORERS
    binary = y is None or len(set(np.asarray(y).tolist())) == 2

    def resolve(name: str) -> tuple[Any, float]:
        scorer = table.get(name, name)
        if task == "classification" and binary:
            scorer = {"recall_macro": "recall", "precision_macro": "precision", "f1_macro": "f1"}.get(scorer, scorer)
        if task == "classification" and not binary and scorer == "roc_auc":
            scorer = "roc_auc_ovr"
        sign = -1.0 if isinstance(scorer, str) and scorer.startswith("neg_") else 1.0
        return scorer, sign

    return resolve


def _take(a: Any, idx: Any) -> Any:
    return a.iloc[idx] if hasattr(a, "iloc") else np.asarray(a)[idx]


def _model_object(estimator: Any, prefix: str) -> Any:
    if prefix:
        try:
            return estimator.named_steps[prefix.rstrip("_")]
        except Exception:  # noqa: BLE001
            return None
    if hasattr(estimator, "steps"):
        return estimator.steps[-1][1]
    return estimator


def _model_param(estimator: Any, prefix: str) -> tuple[str, str] | None:
    """(param, mode) of a warm-start resource of the model, or None.

    ``mode`` is ``incremental`` when each fit call trains that many more
    iterations (MLP, SGD) and ``absolute`` when the value is the total (trees).
    """
    try:
        params = estimator.get_params()
    except Exception:  # noqa: BLE001
        return None
    if f"{prefix}warm_start" not in params:
        return None
    cls = type(_model_object(estimator, prefix)).__name__
    for name in _ITER_PARAMS:
        if f"{prefix}{name}" in params:
            return name, ("incremental" if name == "max_iter" and ("MLP" in cls or "SGD" in cls) else "absolute")
    return None


def checkpoints(final: int) -> list[int]:
    """Up to ``MAX_CHECKPOINTS`` increasing resource values ending at ``final``."""
    if final <= 1:
        return [max(1, int(final))]
    pts = {max(1, int(round(final * (i + 1) / MAX_CHECKPOINTS))) for i in range(MAX_CHECKPOINTS)}
    pts.add(int(final))
    return sorted(pts)


class TabularObjective:
    """Cross-validated score of ``estimator`` for a dict of hyperparameters."""

    def __init__(
        self,
        estimator: Any,
        X: Any,  # noqa: N803
        y: Any,
        cv: Any,
        objectives: list[Objective],
        resolve: Resolver,
        *,
        prefix: str = "",
        fit_kwargs: dict | None = None,
        resource: str = "cv_folds",
        measure: set[str] | frozenset[str] = frozenset(),
        groups: Any = None,
        max_iter_cap: int = 5000,
    ) -> None:
        from sklearn.model_selection import check_cv

        self.estimator = estimator
        self.X, self.y = X, y
        self.objectives = objectives
        self.prefix = prefix
        self.fit_kwargs = dict(fit_kwargs or {})
        self.resource = resource
        self.measure = set(measure)
        self.max_iter_cap = max_iter_cap
        self._scorers: dict[str, tuple[Any, float]] = {}
        from sklearn.metrics import check_scoring

        for o in objectives:
            if o.metric in MEASURED:
                continue
            scorer, sign = resolve(o.metric)
            self._scorers[o.metric] = (check_scoring(estimator, scoring=scorer), sign)
        splitter = check_cv(cv, y, classifier=_is_classifier(estimator))
        self.splits = list(splitter.split(X, y, groups))
        self.n_folds = len(self.splits)
        if not self._scorers:
            raise ValueError("at least one objective must be a model metric")
        self.primary = next(o.metric for o in objectives if o.metric in self._scorers)
        self.iterative = _model_param(estimator, prefix) if resource == "iterations" else None

    @property
    def max_resource(self) -> float:
        return float(self.n_folds)

    # -------------------------------------------------------------- internals

    def _fit(self, est: Any, tr: Any) -> None:
        est.fit(_take(self.X, tr), _take(self.y, tr), **self.fit_kwargs)

    def _score_all(self, est: Any, te: Any) -> dict[str, float]:
        Xv, yv = _take(self.X, te), _take(self.y, te)  # noqa: N806
        return {m: float(sc(est, Xv, yv)) * sign for m, (sc, sign) in self._scorers.items()}

    def _candidate(self, params: dict[str, Any]) -> Any:
        from sklearn.base import clone

        return clone(self.estimator).set_params(**{f"{self.prefix}{k}": v for k, v in params.items()})

    def _curve(self, params: dict[str, Any], report: Callable[[int, float], bool]) -> tuple[Any, dict[str, float]]:
        """Train on fold 0 in chunks, reporting the primary score at each checkpoint."""
        name, mode = self.iterative  # type: ignore[misc]
        est = self._candidate(params)
        final = params.get(name)
        if final is None:
            final = est.get_params()[f"{self.prefix}{name}"]
        final = int(min(int(final), self.max_iter_cap))
        tr, te = self.splits[0]
        est.set_params(**{f"{self.prefix}warm_start": True})
        prev = 0
        scores: dict[str, float] = {}
        for c in checkpoints(final):
            est.set_params(**{f"{self.prefix}{name}": (c - prev) if mode == "incremental" else c})
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self._fit(est, tr)
            prev = c
            scores = self._score_all(est, te)
            if report(c, scores[self.primary]):
                raise TrialPruned
        return est, scores

    def _measure(self, est: Any, te: Any, out: dict[str, float]) -> None:
        if "latency_ms" in self.measure:
            Xv = _take(self.X, te)  # noqa: N806
            n = min(LATENCY_ROWS, len(Xv))
            sample = _take(Xv, np.arange(n))
            times = []
            for _ in range(3):
                t0 = time.perf_counter()
                est.predict(sample)
                times.append((time.perf_counter() - t0) * 1000.0)
            out["latency_ms"] = float(np.median(times)) * (LATENCY_ROWS / max(n, 1))
        if "model_size_mb" in self.measure:
            out["model_size_mb"] = len(pickle.dumps(est)) / 1e6

    # ------------------------------------------------------------------- call

    def __call__(self, params: dict[str, Any], report: Callable[[int, float], bool] | None = None) -> Evaluation:
        """Score ``params``; ``report(step, value) -> True`` means stop (raises TrialPruned)."""
        report = report or (lambda _s, _v: False)
        started = time.perf_counter()
        reported: dict[int, float] = {}

        def rep(step: int, value: float) -> bool:
            reported[step] = value
            return bool(report(step, value))

        per_fold: dict[str, list[float]] = {m: [] for m in self._scorers}
        last_est: Any = None
        last_te: Any = None
        for i, (tr, te) in enumerate(self.splits):
            if i == 0 and self.iterative is not None:
                est, scores = self._curve(params, rep)
            else:
                est = self._candidate(params)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    self._fit(est, tr)
                scores = self._score_all(est, te)
            for m, v in scores.items():
                per_fold[m].append(v)
            last_est, last_te = est, te
            if self.resource == "cv_folds" and i < self.n_folds - 1:
                running = float(np.mean(per_fold[self.primary]))
                if rep(i + 1, running):
                    raise TrialPruned
        metrics: dict[str, float] = {m: float(np.mean(v)) for m, v in per_fold.items()}
        metrics[f"{self.primary}_std"] = float(np.std(per_fold[self.primary]))
        metrics["fit_time_s"] = time.perf_counter() - started
        self._measure(last_est, last_te, metrics)
        values = []
        for o in self.objectives:
            v = metrics.get(o.metric)
            if v is None or not math.isfinite(v):
                raise ValueError(f"objective {o.metric!r} produced no finite value")
            values.append(float(v))
        return Evaluation(values=values, metrics={k: v for k, v in metrics.items() if math.isfinite(v)}, reported=reported)


def _is_classifier(estimator: Any) -> bool:
    from sklearn.base import is_classifier

    try:
        return bool(is_classifier(estimator))
    except Exception:  # noqa: BLE001
        return False


def measured_for(spec: Any) -> set[str]:
    """Which of ``MEASURED`` the objectives and constraints of ``spec`` ask for."""
    names = {o.metric for o in spec.objectives} | {c.metric for c in spec.constraints}
    return {n for n in names if n in MEASURED}


__all__ = [
    "CLASSIFICATION_SCORERS",
    "MEASURED",
    "REGRESSION_SCORERS",
    "Evaluation",
    "TabularObjective",
    "MINIMISE",
    "TrialPruned",
    "checkpoints",
    "default_direction",
    "default_resolver",
    "metric_options",
    "measured_for",
]
