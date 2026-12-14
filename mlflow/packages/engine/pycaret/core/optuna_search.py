"""Bayesian (optuna TPE) hyperparameter search for the supervised tune path.

Optional: needs the ``tuning`` extra (``pip install 'pycaret[tuning]'``).
optuna is imported lazily so the engine never requires it.

The search drives optuna's ask-and-tell interface and scores every candidate
with sklearn's own ``cross_validate``; no CV loop is reimplemented here. The
returned :class:`OptunaSearch` exposes the same attributes ``tune_model``
reads from ``RandomizedSearchCV`` (``best_params_``, ``best_estimator_``,
``best_score_``, ``cv_results_``) plus the study and the stop reason.
"""

from __future__ import annotations

import math
import time
import warnings
from dataclasses import dataclass, field
from typing import Any

INSTALL_HINT = "optuna is not installed; install it with: pip install 'pycaret[tuning]'"


def require_optuna() -> Any:
    """Import optuna or raise ``ImportError`` naming the extra to install."""
    try:
        import optuna
    except ImportError as exc:  # pragma: no cover - exercised only without optuna
        raise ImportError(INSTALL_HINT) from exc
    return optuna


@dataclass
class OptunaSearch:
    """Outcome of :func:`run_optuna_search`, shaped like a fitted sklearn search."""

    study: Any
    best_params_: dict[str, Any]
    best_estimator_: Any
    best_score_: float
    cv_results_: dict[str, list[Any]]
    n_trials_requested: int
    timeout: float | None
    stopped_by_timeout: bool
    history: list[dict[str, Any]] = field(default_factory=list)


def optuna_search_space(container: Any | None, custom_grid: dict | None) -> dict[str, Any]:
    """Optuna distributions for a model, from ``custom_grid`` or the registry.

    Registry: the discrete ``tune_grid`` becomes categorical choices, overridden
    by the real ``tune_distribution`` ranges where those convert. A
    ``custom_grid`` may hold lists (categorical), optuna distributions, or
    PyCaret ``Distribution`` objects.
    """
    optuna = require_optuna()
    from pycaret.internal.distributions import Distribution

    def convert(name: str, value: Any) -> Any:
        if isinstance(value, optuna.distributions.BaseDistribution):
            return value
        if isinstance(value, Distribution):
            return value.get_optuna()
        if isinstance(value, (list, tuple)):
            return optuna.distributions.CategoricalDistribution(list(value))
        raise ValueError(
            f"optuna search cannot use {type(value).__name__} for parameter {name!r}; "
            "pass a list of values or an optuna distribution"
        )

    if custom_grid is not None:
        return {name: convert(name, value) for name, value in custom_grid.items()}
    if container is None:
        return {}
    space: dict[str, Any] = {}
    with warnings.catch_warnings():
        # Non-primitive choices (e.g. class_weight dicts) work in memory; optuna
        # only warns that they would not survive a persistent storage.
        warnings.simplefilter("ignore")
        for name, values in (getattr(container, "tune_grid", None) or {}).items():
            try:
                space[name] = optuna.distributions.CategoricalDistribution(list(values))
            except Exception:  # noqa: BLE001 - leave an unconvertible entry out
                continue
        for name, dist in (getattr(container, "tune_distribution", None) or {}).items():
            try:
                space[name] = convert(name, dist)
            except Exception:  # noqa: BLE001 - keep the categorical grid entry
                continue
    return space


def _plain(value: Any) -> Any:
    return value.item() if hasattr(value, "item") and hasattr(value, "dtype") else value


def run_optuna_search(
    estimator: Any,
    space: dict[str, Any],
    X: Any,
    y: Any,
    *,
    cv: Any,
    scoring: str,
    n_trials: int,
    timeout: float | None,
    seed: int | None,
    n_jobs: int | None,
    fit_kwargs: dict | None = None,
    param_prefix: str = "",
) -> OptunaSearch:
    """TPE search over ``space``: at most ``n_trials`` candidates within ``timeout`` s.

    ``param_prefix`` goes before every parameter when it is set on ``estimator``
    (a pipeline's model step); the study and the history keep the plain names.

    Each candidate is a clone of ``estimator`` with the sampled params, scored by
    ``cross_validate`` (higher is better: sklearn scorers are signed that way).
    A candidate whose CV fails or yields a non-finite score is recorded as
    failed and never chosen. The timeout is checked before each candidate after
    the first, so the search stops after the candidate in flight when it runs out.
    """
    optuna = require_optuna()
    from optuna.trial import TrialState
    from sklearn.base import clone
    from sklearn.model_selection import cross_validate

    if n_trials < 1:
        raise ValueError(f"n_trials must be at least 1, got {n_trials}")
    if timeout is not None and timeout <= 0:
        raise ValueError(f"timeout must be positive, got {timeout}")

    # optuna logs every trial at INFO through its own process-global logger;
    # quiet it for this search only and give other optuna users their level back.
    previous_verbosity = optuna.logging.get_verbosity()
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    try:
        study = optuna.create_study(
            direction="maximize", sampler=optuna.samplers.TPESampler(seed=seed)
        )
        deadline = time.perf_counter() + timeout if timeout is not None else None
        stopped_by_timeout = False
        history: list[dict[str, Any]] = []

        for _ in range(n_trials):
            # The first candidate always runs, so a search never ends empty-handed.
            if history and deadline is not None and time.perf_counter() >= deadline:
                stopped_by_timeout = True
                break
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                trial = study.ask(space)
            params = {k: _plain(v) for k, v in trial.params.items()}
            started = time.perf_counter()
            mean: float | None = None
            std: float | None = None
            try:
                model = clone(estimator).set_params(
                    **{f"{param_prefix}{k}": v for k, v in params.items()}
                )
                scores = cross_validate(
                    model,
                    X,
                    y,
                    cv=cv,
                    scoring=scoring,
                    n_jobs=n_jobs,
                    error_score=float("nan"),
                    params=fit_kwargs or None,
                )["test_score"]
                m, s = float(scores.mean()), float(scores.std())
                if math.isfinite(m):
                    mean, std = m, (s if math.isfinite(s) else None)
            except Exception:  # noqa: BLE001 - a bad candidate must not end the search
                mean = None
            duration = time.perf_counter() - started
            if mean is None:
                study.tell(trial, state=TrialState.FAIL)
            else:
                study.tell(trial, mean)
            history.append(
                {
                    "number": trial.number,
                    "mean_test_score": mean,
                    "std_test_score": std,
                    "params": params,
                    "state": "complete" if mean is not None else "fail",
                    "duration_s": round(duration, 4),
                }
            )
    finally:
        optuna.logging.set_verbosity(previous_verbosity)

    completed = [t for t in study.trials if t.state == TrialState.COMPLETE]
    if not completed:
        raise RuntimeError("optuna search failed: no candidate produced a finite CV score")
    best_params = {k: _plain(v) for k, v in study.best_params.items()}
    best_estimator = clone(estimator).set_params(
        **{f"{param_prefix}{k}": v for k, v in best_params.items()}
    )
    best_estimator.fit(X, y, **(fit_kwargs or {}))

    cv_results = {
        key: [row[key] for row in history]
        for key in ("mean_test_score", "std_test_score", "params", "state", "duration_s")
    }
    return OptunaSearch(
        study=study,
        best_params_=best_params,
        best_estimator_=best_estimator,
        best_score_=float(study.best_value),
        cv_results_=cv_results,
        n_trials_requested=n_trials,
        timeout=timeout,
        stopped_by_timeout=stopped_by_timeout,
        history=history,
    )
