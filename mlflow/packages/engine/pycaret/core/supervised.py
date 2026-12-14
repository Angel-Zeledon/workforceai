"""`SupervisedExperiment` — base for classification / regression / time-series.

Adds the supervised-learning verb set on top of `Experiment`:
`compare_models`, `tune_model`, `ensemble_model`, `blend_models`,
`stack_models`, `calibrate_model`, `finalize_model`, `interpret_model`,
`automl`, `get_leaderboard`.

Every verb returns a typed result dataclass and emits a structured event
through `self.logger`.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from pycaret.core.experiment import Experiment
from pycaret.core.results import (
    BlendResult,
    CalibrateResult,
    CompareResult,
    CreateResult,
    EnsembleResult,
    FinalizeResult,
    StackResult,
    TuneResult,
)
from pycaret.logging.events import EventKind

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pandas as pd

#: Grid search refuses a space with more combinations than this unless the
#: caller passes another ``max_grid_size``. The control plane reuses it as its
#: own limit (``pycaret_server.tuning_limits.MAX_GRID_COMBINATIONS``).
DEFAULT_MAX_GRID_SIZE = 500
#: ``compare_models`` ranks classification by this metric when no ``sort`` is
#: given. The control plane ranks a run's trials by the same default
#: (``pycaret_server.runs.ranking.TASK_DEFAULT_METRIC``).
DEFAULT_CLASSIFICATION_SORT = "AUC"


class _LogUniformInt:
    """Integer log-uniform sampler with the ``rvs`` interface sklearn expects."""

    def __init__(self, lower: int, upper: int) -> None:
        from scipy.stats import loguniform

        self._dist = loguniform(max(lower, 1), max(upper, 1))
        self._lower, self._upper = lower, upper

    def rvs(self, size: int | None = None, random_state: Any = None) -> Any:
        import numpy as np

        raw = self._dist.rvs(size=size, random_state=random_state)
        return np.clip(np.rint(raw), self._lower, self._upper).astype(int)


def _random_search_space(container: Any) -> dict[str, Any]:
    """Search space for randomised search, preferring real distributions.

    ``tune_distribution`` entries become scipy samplers (continuous ranges are
    sampled, not just their grid points); anything not expressible falls back
    to the discrete ``tune_grid`` entry.
    """
    from scipy.stats import loguniform, randint, uniform

    from pycaret.internal.distributions import (
        CategoricalDistribution,
        IntUniformDistribution,
        UniformDistribution,
    )

    space: dict[str, Any] = dict(getattr(container, "tune_grid", None) or {})
    dists = getattr(container, "tune_distribution", None) or {}
    for name, d in dists.items():
        try:
            if isinstance(d, UniformDistribution):
                space[name] = (
                    loguniform(d.lower, d.upper)
                    if d.log and d.lower > 0
                    else uniform(d.lower, d.upper - d.lower)
                )
            elif isinstance(d, IntUniformDistribution):
                space[name] = (
                    _LogUniformInt(d.lower, d.upper)
                    if d.log and d.lower > 0
                    else randint(d.lower, d.upper + 1)
                )
            elif isinstance(d, CategoricalDistribution):
                space[name] = list(d.values)
        except Exception:  # noqa: BLE001 - keep the discrete grid entry
            continue
    return space


def _grid_size(space: dict[str, Any]) -> int:
    """Number of combinations in a discrete ``param_grid``."""
    size = 1
    for values in space.values():
        size *= max(len(list(values)), 1)
    return size


def _plain_params(params: dict[str, Any]) -> dict[str, Any]:
    """Convert numpy scalars in a params dict to plain Python values."""
    return {
        k: (v.item() if hasattr(v, "item") and hasattr(v, "dtype") else v)
        for k, v in params.items()
    }


class SupervisedExperiment(Experiment):
    """Base for supervised tasks."""

    # --------------------------------------------------------- comparison

    # Models excluded by default when turbo=True — known to be slow on
    # datasets larger than a few hundred rows. Mirrors the legacy default.
    #
    # `torch_mlp` / `keras_mlp` are here for the same reason `mlp` is: training
    # a network for N epochs on every CV fold dominates the runtime of a default
    # `compare_models()`. They remain first-class registry entries — pass them
    # in `include=[...]`, or call `compare_models(turbo=False)`, to rank them
    # against the classical models on identical folds.
    #
    # NOTE: this frozenset, not the containers' `is_turbo` flag, is what the
    # native compare path actually consults; the flag only reaches the model
    # catalogue (`ModelCard.is_turbo`). Keep the two in agreement.
    _TURBO_EXCLUDE = frozenset({"rbfsvm", "gpc", "mlp", "torch_mlp", "keras_mlp"})

    def compare_models(
        self,
        *,
        include: list[Any] | None = None,
        exclude: list[str] | None = None,
        fold: Any | None = None,
        groups: Any | None = None,
        cross_validation: bool = True,
        sort: str | None = None,
        n_select: int = 1,
        turbo: bool = True,
        errors: str = "ignore",
        fit_kwargs: dict | None = None,
        round: int = 4,
        verbose: bool = False,
    ) -> CompareResult:
        """Train every (or every selected) model in the registry + rank.

        Session-26 drain (supervised path): no longer delegates to
        ``self._legacy.compare_models``. Iterates the model registry,
        calls ``self.create_model`` per model (which already runs CV via
        the shared metric registry), and assembles the leaderboard from
        each model's ``Mean`` metrics row.

        Parameters
        ----------
        include : list of str or estimator objects, optional
            Restrict the comparison to these models. Strings are looked
            up in the registry; objects are wrapped via ``create_model``.
            If ``None``, every active registry entry is used.
        exclude : list of str, optional
            Registry IDs to omit. Applied after ``include``.
        fold : int or cross-validator, optional
            Defaults to the experiment's configured CV generator.
        groups : str or array-like, optional
            Group labels for this call only, replacing ``fold_groups``: a column
            name, or one label per training row. Needs a group
            ``fold_strategy`` (or a group splitter as ``fold``).
        cross_validation : bool, default=True
            If False, each model is fit-only (no CV); leaderboard rows
            still come from a single train-only metric pass.
        sort : str, optional
            Metric column to rank by. Accepts PyCaret display names
            (``"Accuracy"``, ``"AUC"``, ``"R2"``, ...). Default:
            ``"AUC"`` for classification (``"Accuracy"`` when no model
            reports an AUC), ``"R2"`` for regression. Accuracy rewards a
            model that always predicts the common class on imbalanced data;
            AUC measures how well it ranks the rows, which is what a
            threshold or a "contact the top N" decision uses.
        n_select : int, default=1
            How many top-ranked models to return.
        turbo : bool, default=True
            If True, ``rbfsvm`` / ``gpc`` / ``mlp`` are skipped (slow on
            anything but tiny datasets).
        errors : str, default="ignore"
            ``"ignore"`` skips a model on per-model failure; ``"raise"``
            propagates.
        fit_kwargs : dict, optional
            Forwarded to each model's ``.fit()``.
        round : int, default=4
            Decimal places for the leaderboard.
        verbose : bool, default=False
            Reserved; currently ignored (legacy progress hook).

        Returns
        -------
        CompareResult
            - ``best`` — top-1 fitted Pipeline (preprocessor + best model).
            - ``models`` — top-K Pipelines.
            - ``leaderboard`` — DataFrame indexed by ranked model name,
              with metric-Mean columns + a ``Model`` ID column.
            - ``ranked_ids`` — list of model IDs in rank order.
        """
        self._require_fitted()

        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._compare_models_legacy(
                include=include,
                exclude=exclude,
                fold=fold,
                cross_validation=cross_validation,
                sort=sort,
                n_select=n_select,
                turbo=turbo,
                fit_kwargs=fit_kwargs,
                round=round,
                verbose=verbose,
            )

        return self._compare_models_supervised_native(
            include=include,
            exclude=exclude,
            fold=fold,
            groups=groups,
            cross_validation=cross_validation,
            sort=sort,
            n_select=n_select,
            turbo=turbo,
            errors=errors,
            fit_kwargs=fit_kwargs or {},
            round=round,
            verbose=verbose,
        )

    def _compare_models_supervised_native(
        self,
        *,
        include: list[Any] | None,
        exclude: list[str] | None,
        fold: Any | None,
        cross_validation: bool,
        groups: Any | None = None,
        sort: str | None,
        n_select: int,
        turbo: bool,
        errors: str,
        fit_kwargs: dict,
        round: int,
        verbose: bool,
    ) -> CompareResult:
        """Native compare_models for classification + regression."""
        import pandas as _pd

        from pycaret.core.tasks import TaskType

        t0 = time.perf_counter()

        # ---- decide which models to compare
        registry = self._fit_state.get("model_registry", {})
        if include is not None:
            candidates = list(include)
        else:
            candidates = [mid for mid, c in registry.items() if not getattr(c, "is_special", False)]
        if exclude:
            candidates = [c for c in candidates if c not in set(exclude)]
        if turbo:
            candidates = [
                c for c in candidates if not (isinstance(c, str) and c in self._TURBO_EXCLUDE)
            ]

        # ---- default sort metric per task
        default_sort = sort is None
        if sort is None:
            sort = (
                self._default_classification_metric()
                if self.task == TaskType.CLASSIFICATION
                else "R2"
            )

        self.logger.log(
            EventKind.MODEL_COMPARE_STARTED,
            message=f"Comparing {len(candidates)} model{'s' if len(candidates) != 1 else ''} (sort by {sort})",
            payload={
                "n_candidates": len(candidates),
                "candidates": [str(c) for c in candidates],
                "sort": sort,
            },
        )

        # ---- per-model training loop
        rows: list[dict] = []
        pipelines: dict[str, Any] = {}
        # Resolve the splitter once: a bad fold / groups setting fails the
        # whole comparison here instead of being swallowed per model.
        cv = self._resolve_cv(fold, groups)
        for idx, cand in enumerate(candidates):
            cand_label = str(cand)
            t_iter = time.perf_counter()
            try:
                created = self.create_model(
                    cand,
                    fold=cv,
                    cross_validation=cross_validation,
                    fit_kwargs=fit_kwargs,
                    round=round,
                    verbose=False,
                )
            except Exception as exc:
                # Per-model failure event — surfaces as a red row in the UI
                # event log so users know which model bombed without
                # opening the failed-run debugger.
                self.logger.log(
                    EventKind.MODEL_COMPARED,
                    message=f"✗ {cand_label} failed ({idx + 1}/{len(candidates)}): {type(exc).__name__}",
                    duration_ms=(time.perf_counter() - t_iter) * 1000,
                    payload={
                        "model_id": cand_label,
                        "rank_index": idx,
                        "n_candidates": len(candidates),
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                )
                if errors == "raise":
                    raise
                continue

            mid = created.model_id
            pipelines[mid] = created.pipeline

            row: dict[str, Any] = {"Model": mid}
            if created.metrics is not None and "Mean" in created.metrics.index:
                mean_row = created.metrics.loc["Mean"].to_dict()
                row.update(mean_row)
            rows.append(row)

            # Per-model success event — rank-positioned so the UI can
            # render "✓ {Model} ({i}/{n}) — {sort_metric} {value}" without
            # waiting for MODEL_COMPARE_FINISHED.
            primary = row.get(sort)
            metric_str = f" — {sort} {primary:.4f}" if isinstance(primary, (int, float)) else ""
            self.logger.log(
                EventKind.MODEL_COMPARED,
                message=f"✓ {mid} ({idx + 1}/{len(candidates)}){metric_str}",
                duration_ms=(time.perf_counter() - t_iter) * 1000,
                payload={
                    "model_id": mid,
                    "rank_index": idx,
                    "n_candidates": len(candidates),
                    "status": "succeeded",
                    "metrics": {
                        k: (float(v) if isinstance(v, (int, float)) else str(v))
                        for k, v in row.items()
                        if k != "Model"
                    },
                },
            )

        if not rows:
            # Nothing succeeded — return an empty CompareResult rather than
            # raising, matching the documented `errors="ignore"` semantics.
            self.logger.log(
                EventKind.MODEL_COMPARE_FINISHED,
                duration_ms=(time.perf_counter() - t0) * 1000,
                payload={"n_select": n_select, "n_succeeded": 0},
            )
            return CompareResult(
                best=None,
                models=[],
                leaderboard=_pd.DataFrame(),
                ranked_ids=[],
            )

        # ---- assemble leaderboard
        leaderboard = _pd.DataFrame(rows)
        # Sort: descending for greater-is-better metrics, ascending for error.
        if default_sort and self.task == TaskType.CLASSIFICATION:
            # PR-AUC, then AUC, then Accuracy: the first one the models reported.
            for name in (sort, DEFAULT_CLASSIFICATION_SORT, "Accuracy"):
                if name in leaderboard.columns and leaderboard[name].notna().sum() > 0:
                    sort = name
                    break
        custom_sort = self._custom_metric(sort)
        ascending = (
            (not bool(custom_sort.greater_is_better))
            if custom_sort is not None
            else self._sort_metric_is_ascending(sort)
        )
        if sort in leaderboard.columns:
            leaderboard = leaderboard.sort_values(by=sort, ascending=ascending).reset_index(
                drop=True
            )
        leaderboard = leaderboard.round(round)

        ranked_ids: list[str] = leaderboard["Model"].astype(str).tolist()
        top_ids = ranked_ids[: max(1, n_select)]
        models = [pipelines[mid] for mid in top_ids]

        winner = ranked_ids[0] if ranked_ids else None
        self.logger.log(
            EventKind.MODEL_COMPARE_FINISHED,
            message=(
                f"Compared {len(rows)} model{'s' if len(rows) != 1 else ''}, winner: {winner}"
                if winner
                else f"Compared {len(rows)} models — no winner"
            ),
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={
                "n_select": n_select,
                "n_succeeded": len(rows),
                "winner": winner,
                "ranked_ids": ranked_ids,
            },
        )

        self._set_last_metrics(leaderboard)
        # session 47 — preserve a copy so get_leaderboard() is stable even if
        # the caller mutates the DataFrame returned in CompareResult.
        if hasattr(self, "_fit_state"):
            self._fit_state["last_leaderboard"] = leaderboard.copy()
        return CompareResult(
            best=models[0] if models else None,
            models=models,
            leaderboard=leaderboard,
            ranked_ids=ranked_ids,
        )

    def _custom_metric(self, name: Any) -> Any:
        """The metric container a user added with ``add_metric`` under ``name`` (id or name), else ``None``."""
        if not isinstance(name, str) or not name:
            return None
        try:
            registry = self._get_metric_registry() or {}
        except Exception:  # noqa: BLE001
            return None
        for mid, c in registry.items():
            if getattr(c, "is_custom", False) and name in (mid, getattr(c, "name", None), getattr(c, "display_name", None)):
                return c
        return None

    def add_estimator(
        self,
        id: str,
        name: str,
        estimator_class: Any,
        args: dict | None = None,
        tune_grid: dict | None = None,
    ) -> Any:
        """Register a scikit-learn compatible estimator class so ``create_model`` / ``compare_models`` use it.

        The class must implement ``fit`` and ``predict`` (and ``get_params``); a classifier must
        also be a scikit-learn classifier. ``tune_grid`` (``{param: [values]}``) enables tuning.
        Returns the registered container.
        """
        from pycaret.core.tasks import TaskType

        self._require_fitted()
        if not isinstance(id, str) or not id.strip():
            raise ValueError("add_estimator: id must be a non-empty string")
        for attr in ("fit", "predict", "get_params"):
            if not callable(getattr(estimator_class, attr, None)):
                raise TypeError(f"add_estimator: the class has no {attr}(); it must be scikit-learn compatible")
        registry = self._fit_state.setdefault("model_registry", {})
        if self.task == TaskType.CLASSIFICATION:
            from pycaret.containers.models.classification import ClassifierContainer as _C
        elif self.task == TaskType.REGRESSION:
            from pycaret.containers.models.regression import RegressorContainer as _C
        else:
            raise NotImplementedError(f"add_estimator() is not supported for task {self.task.value!r}")
        container = _C(
            id=id,
            name=name,
            class_def=estimator_class,
            is_turbo=False,
            args=dict(args or {}),
            tune_grid=dict(tune_grid or {}),
            tune_distribution={},
        )
        registry[id] = container
        return container

    @staticmethod
    def _sort_metric_is_ascending(sort: str) -> bool:
        """Return True if the metric is "smaller is better" (errors etc.)."""
        ascending_metrics = {
            "MAE",
            "mae",
            "MSE",
            "mse",
            "RMSE",
            "rmse",
            "RMSLE",
            "rmsle",
            "MAPE",
            "mape",
            "neg_mean_absolute_error",
            "neg_mean_squared_error",
            "neg_root_mean_squared_error",
            "neg_mean_absolute_percentage_error",
        }
        # neg_* sklearn names: bigger is better (less negative). Treat as desc.
        if sort.startswith("neg_"):
            return False
        return sort in ascending_metrics

    def _compare_models_legacy(self, **kwargs: Any) -> CompareResult:
        """Phase 6 stub. The legacy fallback was removed when
        ``pycaret/internal/pycaret_experiment/`` was deleted. Reachable
        only when called on a non-supervised, non-TS experiment that
        doesn't override ``compare_models`` itself — i.e. clustering /
        anomaly. Drain those if needed.
        """
        raise NotImplementedError(
            f"compare_models() is not yet supported natively for task "
            f"{self.task.value!r}. Phase 6 removed the legacy fallback. "
            "Open an issue if you need cross-model comparison for this task."
        )

    # --------------------------------------------------------- tuning

    # Map PyCaret metric display names → sklearn built-in scorer strings.
    # Classification. Unknown → fall through to "accuracy" default.
    _CLF_OPTIMIZE_SKLEARN = {
        "Accuracy": "accuracy",
        "accuracy": "accuracy",
        "AUC": "roc_auc",
        "roc_auc": "roc_auc",
        "Recall": "recall",
        "recall": "recall",
        "Prec.": "precision",
        "Precision": "precision",
        "precision": "precision",
        "F1": "f1",
        "f1": "f1",
        "PR-AUC": "average_precision",
        "average_precision": "average_precision",
    }

    def _rare_class(self) -> Any:
        """Encoded rare class of an imbalanced two-class target, else ``None``."""
        from pycaret.core.imbalance import focus_class

        return focus_class(getattr(self, "_fit_state", None), getattr(self, "positive_class", None))

    def _default_classification_metric(self) -> str:
        """Ranking metric when none is given (audit H5).

        PR-AUC when the class acted on (``positive_class``, else the minority of
        two) is under 10 % of the rows, else AUC.
        """
        from pycaret.core.imbalance import PR_AUC

        return PR_AUC if self._rare_class() is not None else DEFAULT_CLASSIFICATION_SORT

    def _classification_scoring(self, optimize: str | None) -> Any:
        """Search scorer for ``optimize``; by default PR-AUC (rare class), AUC
        (two classes) or Accuracy (more than two, where AUC is not one number).
        """
        from pycaret.core.imbalance import PR_AUC, pr_auc_scorer

        rare = self._rare_class()
        if optimize is None:
            if rare is not None:
                return pr_auc_scorer(rare)
            y = (getattr(self, "_fit_state", None) or {}).get("y_train_transformed")
            two_classes = y is not None and len(set(y)) == 2
            return "roc_auc" if two_classes else "accuracy"
        if optimize in (PR_AUC, "average_precision") and rare is not None:
            return pr_auc_scorer(rare)
        return self._CLF_OPTIMIZE_SKLEARN.get(optimize, "accuracy")

    # Regression. Default "R2".
    _REG_OPTIMIZE_SKLEARN = {
        "R2": "r2",
        "r2": "r2",
        "MAE": "neg_mean_absolute_error",
        "MSE": "neg_mean_squared_error",
        "RMSE": "neg_root_mean_squared_error",
        "MAPE": "neg_mean_absolute_percentage_error",
    }

    def tune_model(
        self,
        estimator: Any,
        *,
        fold: Any | None = None,
        groups: Any | None = None,
        n_iter: int = 10,
        custom_grid: dict | None = None,
        optimize: str | None = None,
        fit_kwargs: dict | None = None,
        round: int = 4,
        verbose: bool = False,
        search_algorithm: str = "random",
        fixed_params: Iterable[str] | None = None,
        max_grid_size: int = DEFAULT_MAX_GRID_SIZE,
        timeout: float | None = None,
    ) -> TuneResult:
        """Hyperparameter search via ``RandomizedSearchCV`` or ``GridSearchCV``.

        Session-25 drain (supervised path): no longer delegates to
        ``self._legacy.tune_model``. Pulls the model's search space from
        the engine's registry (or accepts a ``custom_grid``), runs
        ``RandomizedSearchCV`` on the base estimator, and returns a fitted
        Pipeline (preprocessor + best estimator). Clustering / anomaly /
        time-series fall back to legacy delegation (future drain).

        Parameters
        ----------
        estimator : sklearn-compatible object, Pipeline, or registry ID
            From ``create_model``, a Pipeline; its last step is the model
            being tuned. A registry ID (``"lr"``) or a bare estimator
            are also accepted.
        fold : int or cross-validator, optional
            Defaults to the experiment's configured CV generator.
        groups : str or array-like, optional
            Group labels for this call only, replacing ``fold_groups``: a column
            name, or one label per training row. Needs a group
            ``fold_strategy`` (or a group splitter as ``fold``).
        n_iter : int, default=10
            Random-search iterations; for ``"optuna"`` the trial budget.
        custom_grid : dict, optional
            Replaces the registry's default search space. Use un-prefixed
            parameter names (we unwrap to the bare estimator first).
        optimize : str, optional
            Metric to optimise. Accepts either PyCaret-style names
            (``"Accuracy"``, ``"AUC"``, ``"MAE"``, ``"R2"``) or sklearn
            scorer names. Defaults to ``"accuracy"`` (clf) / ``"r2"`` (reg).
        fit_kwargs : dict, optional
            Forwarded to the underlying ``.fit()`` inside the search.
        round : int, default=4
            Decimal places for the returned metrics DataFrame.
        verbose : bool, default=False
            Reserved; currently ignored (legacy progress hook).
        search_algorithm : {"random", "grid", "optuna"}, default="random"
            ``"random"`` samples ``n_iter`` candidates (continuous ranges are
            sampled from the registry's ``tune_distribution`` when present);
            ``"grid"`` exhausts the registry's discrete ``tune_grid``;
            ``"optuna"`` runs a Bayesian (TPE) search of up to ``n_iter``
            trials. It needs the ``tuning`` extra (``pycaret[tuning]``).
            Unlike random/grid (which score a failing candidate 0.0), a
            candidate whose CV fails is recorded as failed and never chosen.
        fixed_params : iterable of str, optional
            Parameter names held at the estimator's current value: they are
            removed from the search space.
        max_grid_size : int, default=DEFAULT_MAX_GRID_SIZE (500)
            Grid search refuses a space with more combinations than this.
        timeout : float, optional
            ``"optuna"`` only: stop starting new trials after this many
            seconds (the trial in flight finishes). ``None`` means no limit.

        Returns
        -------
        TuneResult
            - ``pipeline`` — fitted Pipeline with the tuned model.
            - ``best_params`` — dict of winning hyperparameters.
            - ``search`` — the ``RandomizedSearchCV`` / ``GridSearchCV``
              instance, or an ``OptunaSearch`` (its ``study`` holds every trial).
            - ``cv_results`` — DataFrame of sklearn's ``cv_results_``.
            - ``metrics`` — per-fold metrics (same shape as
              ``CreateResult.metrics``) for the tuned model.
        """
        self._require_fitted()

        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._tune_model_legacy(
                estimator,
                fold=fold,
                n_iter=n_iter,
                custom_grid=custom_grid,
                optimize=optimize,
                verbose=verbose,
            )

        return self._tune_model_supervised_native(
            estimator,
            fold=fold,
            groups=groups,
            n_iter=n_iter,
            custom_grid=custom_grid,
            optimize=optimize,
            fit_kwargs=fit_kwargs or {},
            round=round,
            verbose=verbose,
            search_algorithm=search_algorithm,
            fixed_params=frozenset(fixed_params or ()),
            max_grid_size=max_grid_size,
            timeout=timeout,
        )

    # ---------------------- tune_model — native supervised path

    def _tune_model_supervised_native(
        self,
        estimator: Any,
        *,
        fold: Any | None,
        n_iter: int,
        groups: Any | None = None,
        custom_grid: dict | None,
        optimize: str | None,
        fit_kwargs: dict,
        round: int,
        verbose: bool,
        search_algorithm: str = "random",
        fixed_params: frozenset[str] = frozenset(),
        max_grid_size: int = DEFAULT_MAX_GRID_SIZE,
        timeout: float | None = None,
    ) -> TuneResult:
        from copy import deepcopy

        import pandas as _pd
        from sklearn.model_selection import GridSearchCV, RandomizedSearchCV
        from sklearn.pipeline import Pipeline as SkPipeline

        from pycaret.core.tasks import TaskType

        if search_algorithm not in ("random", "grid", "optuna"):
            raise ValueError(
                f"search_algorithm must be 'random', 'grid' or 'optuna', got {search_algorithm!r}"
            )
        grid = search_algorithm == "grid"
        use_optuna = search_algorithm == "optuna"
        if use_optuna:
            from pycaret.core.optuna_search import require_optuna

            require_optuna()  # fail before any work when the extra is missing
        t0 = time.perf_counter()

        # ---- resolve estimator → (bare model, model_id) and the recipe before it
        recipe = self._recipe_of(estimator)
        if isinstance(estimator, SkPipeline):
            model_id, bare_model = estimator.steps[-1]
        elif isinstance(estimator, str):
            bare_model, model_id = self._resolve_supervised_estimator(estimator, {})
        else:
            bare_model = estimator
            model_id = type(estimator).__name__

        self.logger.log(
            EventKind.MODEL_TUNE_STARTED,
            payload={
                "estimator": model_id,
                "n_iter": n_iter,
                "search_algorithm": search_algorithm,
            },
        )

        # The MLP search space names ``hidden_layer_size_<i>`` parameters, which
        # only the registry's tunable subclass understands; swap it in.
        _container = self._fit_state.get("model_registry", {}).get(model_id)
        _tunable = getattr(_container, "tunable", None)
        if (
            _tunable is not None
            and type(bare_model) is getattr(_container, "class_def", None)
            and hasattr(_tunable, "_hidden_layer_size_kwargs_to_hidden_layer_sizes")
        ):
            bare_model = _tunable(**bare_model.get_params())

        # ---- search space: custom_grid > registry.tune_distributions > tune_grid
        search_space = custom_grid
        if use_optuna:
            from pycaret.core.optuna_search import optuna_search_space

            container = self._fit_state.get("model_registry", {}).get(model_id)
            search_space = optuna_search_space(container, custom_grid)
        elif search_space is None:
            registry = self._fit_state.get("model_registry", {})
            container = registry.get(model_id)
            if container is not None:
                search_space = (
                    dict(getattr(container, "tune_grid", None) or {})
                    if grid
                    else _random_search_space(container)
                )
        if search_space:
            search_space = {k: v for k, v in search_space.items() if k not in fixed_params}
        if grid and search_space:
            size = _grid_size(search_space)
            if size > max_grid_size:
                raise ValueError(
                    f"grid search over {model_id!r} has {size} combinations "
                    f"(limit {max_grid_size}); use random search instead"
                )
        if not search_space:
            # No tuning possible — fall through to a plain CV fit.
            tuned = self._create_combined(
                bare_model,
                fold=fold,
                groups=groups,
                fit_kwargs=fit_kwargs,
                round=round,
                recipe=recipe,
                step_name=model_id,
            )
            self.logger.log(
                EventKind.MODEL_TUNED,
                duration_ms=(time.perf_counter() - t0) * 1000,
                payload={"estimator": model_id, "note": "no search space"},
            )
            return TuneResult(
                pipeline=tuned.pipeline,
                best_params=tuned.params,
                search=None,
                cv_results=None,
                metrics=tuned.metrics,
            )

        # ---- resolve scoring
        _custom = self._custom_metric(optimize)
        if _custom is not None:
            scoring = _custom.scorer
        elif self.task == TaskType.CLASSIFICATION:
            scoring = self._classification_scoring(optimize)
        else:
            scoring = self._REG_OPTIMIZE_SKLEARN.get(optimize or "R2", "r2")

        # ---- raw training rows + CV generator. The recipe is refitted on each
        # fold's training rows; the cache keeps that to one fit per fold.
        from pycaret.core.recipe_cv import MODEL_STEP, strip_prefix, with_model

        X_train = self._fit_state["X_train"]
        y_train = self._fit_state["y_train_transformed"]
        cv = self._resolve_cv(fold, groups)
        candidate = recipe.member(deepcopy(bare_model), self._training_cache())
        prefix = f"{MODEL_STEP}__"
        search_fit_kwargs = {f"{prefix}{k}": v for k, v in fit_kwargs.items()}

        # ---- run the search
        if use_optuna:
            from pycaret.core.optuna_search import run_optuna_search

            search = run_optuna_search(
                candidate,
                search_space,
                X_train,
                y_train,
                cv=cv,
                scoring=scoring,
                n_trials=n_iter,
                timeout=timeout,
                seed=self.session_id,
                n_jobs=self.n_jobs,
                fit_kwargs=search_fit_kwargs,
                param_prefix=prefix,
            )
        elif grid:
            search = GridSearchCV(
                estimator=candidate,
                param_grid={f"{prefix}{k}": v for k, v in search_space.items()},
                cv=cv,
                scoring=scoring,
                n_jobs=self.n_jobs,
                refit=True,
                error_score=0.0,
            )
        else:
            search = RandomizedSearchCV(
                estimator=candidate,
                param_distributions={f"{prefix}{k}": v for k, v in search_space.items()},
                n_iter=n_iter,
                cv=cv,
                scoring=scoring,
                n_jobs=self.n_jobs,
                refit=True,
                random_state=self.session_id,
                error_score=0.0,
            )
        if not use_optuna:
            search.fit(X_train, y_train, **search_fit_kwargs)
        best_params = _plain_params(strip_prefix(search.best_params_, prefix))

        # ---- assemble the tuned Pipeline from the recipe its model was fitted on
        best_member = search.best_estimator_
        best_model = best_member.steps[-1][1]
        tuned_pipeline = with_model(deepcopy(best_member.steps[0][1].fitted_), model_id, best_model)
        search.best_estimator_ = tuned_pipeline

        # ---- cv_results_ DataFrame + per-fold metrics (re-uses session-24 helper)
        try:
            cv_results_df = _pd.DataFrame(search.cv_results_)
            cv_results_df.columns = [
                c.replace(f"param_{prefix}", "param_", 1) for c in cv_results_df.columns
            ]
            cv_results_df["params"] = [strip_prefix(p, prefix) for p in cv_results_df["params"]]
        except Exception:
            cv_results_df = None
        try:
            metrics_df = self._cross_validate_supervised(
                model=best_model, X=X_train, y=y_train, cv=cv, round_=round, recipe=recipe
            )
        except Exception:
            metrics_df = None

        # Widen the tuned-event payload with the CV metrics + best
        # score so a live chart can plot the tuned trial next to its
        # un-tuned predecessor with no extra round-trip.
        tuned_mean: dict[str, Any] = {}
        try:
            if metrics_df is not None and "Mean" in metrics_df.index:
                tuned_mean = {
                    k: (float(v) if isinstance(v, (int, float)) else v)
                    for k, v in metrics_df.loc["Mean"].to_dict().items()
                }
        except Exception:  # noqa: BLE001
            tuned_mean = {}

        self.logger.log(
            EventKind.MODEL_TUNED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={
                "estimator": model_id,
                "model_id": model_id,
                "best_params": best_params,
                "search_algorithm": search_algorithm,
                "metrics": tuned_mean,
                "best_score": (
                    float(search.best_score_)
                    if hasattr(search, "best_score_")
                    and isinstance(search.best_score_, (int, float))
                    else None
                ),
            },
        )

        self._set_last_metrics(metrics_df)
        return TuneResult(
            pipeline=tuned_pipeline,
            best_params=best_params,
            search=search,
            cv_results=cv_results_df,
            metrics=metrics_df,
        )

    def _tune_model_legacy(self, estimator: Any, **kwargs: Any) -> TuneResult:
        """Phase 6 stub. The legacy fallback was removed when
        ``pycaret/internal/pycaret_experiment/`` was deleted.
        Clustering / anomaly don't have a native tune path yet.
        """
        raise NotImplementedError(
            f"tune_model() is not yet supported natively for task "
            f"{self.task.value!r}. Phase 6 removed the legacy fallback."
        )

    # ------------------------------------------------ hyperparameter studies
    # ``pycaret.core.hpo`` owns the search (samplers, pruners, ask / tell); these two
    # verbs only expose this experiment's data, folds, scorers and registry space.

    def _hpo_resolve(self, estimator: Any) -> tuple[Any, Any, str, Any]:
        """(recipe, bare model, model id, registry container) of a trial pipeline."""
        from sklearn.pipeline import Pipeline as SkPipeline

        recipe = self._recipe_of(estimator)
        if isinstance(estimator, SkPipeline):
            model_id, bare_model = estimator.steps[-1]
        elif isinstance(estimator, str):
            bare_model, model_id = self._resolve_supervised_estimator(estimator, {})
        else:
            bare_model, model_id = estimator, type(estimator).__name__
        container = self._fit_state.get("model_registry", {}).get(model_id)
        tunable = getattr(container, "tunable", None)
        if (
            tunable is not None
            and type(bare_model) is getattr(container, "class_def", None)
            and hasattr(tunable, "_hidden_layer_size_kwargs_to_hidden_layer_sizes")
        ):
            bare_model = tunable(**bare_model.get_params())
        return recipe, bare_model, model_id, container

    def hpo_default_space(self, estimator: Any) -> list[dict[str, Any]]:
        """The registry's search space for this model as an editable JSON space."""
        from pycaret.core.hpo.space import space_from_registry

        self._require_fitted()
        return space_from_registry(self._hpo_resolve(estimator)[3])

    def hpo_prepare(
        self,
        estimator: Any,
        *,
        objectives: list[Any],
        fold: Any | None = None,
        groups: Any | None = None,
        fit_kwargs: dict | None = None,
        measure: Any = frozenset(),
        resource: str = "cv_folds",
    ) -> Any:
        """A :class:`~pycaret.core.hpo.tabular.TabularObjective` over this experiment's training rows.

        ``objectives`` are ``hpo.study.Objective`` items whose metric is a PyCaret
        metric name (``"AUC"``, ``"MAE"``) or ``"auto"`` (the same default as
        ``tune_model``) plus the measured ones (``latency_ms``, ``model_size_mb``,
        ``fit_time_s``). The candidate is the recipe + model pipeline ``tune_model``
        searches, so the recipe is refitted on each fold's training rows only.
        """
        from copy import deepcopy

        from pycaret.core.hpo.tabular import TabularObjective
        from pycaret.core.recipe_cv import MODEL_STEP
        from pycaret.core.tasks import TaskType

        self._require_fitted()
        recipe, bare_model, _model_id, _container = self._hpo_resolve(estimator)
        prefix = f"{MODEL_STEP}__"
        candidate = recipe.member(deepcopy(bare_model), self._training_cache())

        def resolve(name: str) -> tuple[Any, float]:
            custom = self._custom_metric(name)
            if custom is not None:
                # The container's scorer is sign-flipped for losses; flip back to the metric's own units.
                return custom.scorer, (1.0 if custom.greater_is_better else -1.0)
            if self.task == TaskType.CLASSIFICATION:
                scorer = self._classification_scoring(None if name in ("auto", "") else name)
            else:
                scorer = self._REG_OPTIMIZE_SKLEARN.get(name, "r2")
            return scorer, (-1.0 if isinstance(scorer, str) and scorer.startswith("neg_") else 1.0)

        return TabularObjective(
            candidate,
            self._fit_state["X_train"],
            self._fit_state["y_train_transformed"],
            self._resolve_cv(fold, groups),
            objectives,
            resolve,
            prefix=prefix,
            fit_kwargs={f"{prefix}{k}": v for k, v in (fit_kwargs or {}).items()},
            resource=resource,
            measure=set(measure),
        )

    def hpo_fit(
        self,
        estimator: Any,
        params: dict[str, Any],
        *,
        fold: Any | None = None,
        groups: Any | None = None,
        fit_kwargs: dict | None = None,
        round: int = 4,
    ) -> TuneResult:
        """Train the model with exactly ``params`` (a study's best config) and return its pipeline."""
        from sklearn.base import clone

        self._require_fitted()
        recipe, bare_model, model_id, _container = self._hpo_resolve(estimator)
        model = clone(bare_model).set_params(**params)
        fitted = self._create_combined(
            model,
            fold=fold,
            groups=groups,
            fit_kwargs=fit_kwargs or {},
            round=round,
            recipe=recipe,
            step_name=model_id,
        )
        self.logger.log(
            EventKind.MODEL_TUNED,
            payload={"estimator": model_id, "model_id": model_id, "best_params": dict(params), "search_algorithm": "hpo"},
        )
        return TuneResult(
            pipeline=fitted.pipeline,
            best_params=dict(params),
            search=None,
            cv_results=None,
            metrics=fitted.metrics,
        )

    # --------------------------------------------------------- ensembling
    # Sessions 27 (drain): ensemble_model / blend_models / stack_models /
    # calibrate_model / finalize_model are all native for supervised tasks.
    # Each is a thin wrapper around an sklearn meta-estimator + the same
    # `deepcopy(self.preprocess_pipeline) + [(name, model)]` Pipeline assembly
    # used by `create_model`. Time-series / clustering / anomaly delegate.

    def _unwrap_estimator(self, estimator: Any) -> tuple[Any, str]:
        """Return (bare estimator, model_id) from a Pipeline or a bare model.

        Pipelines come in from create_model / tune_model / compare_models;
        their last step is the model. Bare estimators are accepted too —
        registry IDs are resolved via `_resolve_supervised_estimator`.
        """
        from sklearn.pipeline import Pipeline as SkPipeline

        if isinstance(estimator, SkPipeline):
            model_id, bare = estimator.steps[-1]
            return bare, model_id
        if isinstance(estimator, str):
            return self._resolve_supervised_estimator(estimator, {})
        return estimator, type(estimator).__name__

    def _create_combined(
        self,
        model: Any,
        *,
        fold: Any | None,
        groups: Any | None,
        fit_kwargs: dict | None,
        round: int,
        step_name: str,
        recipe: Any | None = None,
        raw: bool = False,
    ) -> CreateResult:
        """Cross-validate and train a model built by another verb."""
        return self._create_model_supervised_native(
            model,
            fold=fold,
            cross_validation=True,
            groups=groups,
            fit_kwargs=fit_kwargs or {},
            round=round,
            verbose=False,
            estimator_kwargs={},
            recipe=recipe,
            raw=raw,
            step_name=step_name,
        )

    def _members(self, estimators: list[Any]) -> list[tuple[str, Any, Any]]:
        """``(unique name, bare model, recipe)`` per estimator of a combination."""
        from copy import deepcopy

        out = []
        for i, est in enumerate(estimators):
            bare, mid = self._unwrap_estimator(est)
            out.append((f"{mid}_{i}", deepcopy(bare), self._recipe_of(est)))
        return out

    def ensemble_model(
        self,
        estimator: Any,
        *,
        method: str = "Bagging",
        n_estimators: int = 10,
        fold: Any | None = None,
        groups: Any | None = None,
        round: int = 4,
        fit_kwargs: dict | None = None,
        verbose: bool = False,
    ) -> EnsembleResult:
        """Bagging or Boosting wrapper around a base estimator.

        Session-27 drain. ``method="Bagging"`` uses
        ``BaggingClassifier``/``BaggingRegressor``; ``method="Boosting"`` uses
        ``AdaBoostClassifier``/``AdaBoostRegressor``. Returns a fitted
        Pipeline (preprocessor + ensemble).
        """
        self._require_fitted()
        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._ensemble_model_legacy(
                estimator,
                method=method,
                n_estimators=n_estimators,
                fold=fold,
                verbose=verbose,
            )

        from copy import deepcopy

        t0 = time.perf_counter()
        bare, model_id = self._unwrap_estimator(estimator)
        self.logger.log(
            EventKind.MODEL_ENSEMBLE_STARTED,
            payload={"estimator": model_id, "method": method},
        )

        if method == "Bagging":
            if self.task == TaskType.CLASSIFICATION:
                from sklearn.ensemble import BaggingClassifier

                meta = BaggingClassifier(
                    estimator=deepcopy(bare),
                    n_estimators=n_estimators,
                    random_state=self.session_id,
                    n_jobs=self.n_jobs,
                )
            else:
                from sklearn.ensemble import BaggingRegressor

                meta = BaggingRegressor(
                    estimator=deepcopy(bare),
                    n_estimators=n_estimators,
                    random_state=self.session_id,
                    n_jobs=self.n_jobs,
                )
            wrapped_name = f"Bagging[{model_id}]"
        elif method == "Boosting":
            if self.task == TaskType.CLASSIFICATION:
                from sklearn.ensemble import AdaBoostClassifier

                meta = AdaBoostClassifier(
                    estimator=deepcopy(bare),
                    n_estimators=n_estimators,
                    random_state=self.session_id,
                )
            else:
                from sklearn.ensemble import AdaBoostRegressor

                meta = AdaBoostRegressor(
                    estimator=deepcopy(bare),
                    n_estimators=n_estimators,
                    random_state=self.session_id,
                )
            wrapped_name = f"AdaBoost[{model_id}]"
        else:
            raise ValueError(f"method must be 'Bagging' or 'Boosting', got {method!r}")

        # Train via create_model so we get CV metrics + a Pipeline: the source's
        # recipe first, refitted in each fold, then the bagged / boosted model.
        created = self._create_combined(
            meta,
            fold=fold,
            groups=groups,
            fit_kwargs=fit_kwargs,
            round=round,
            recipe=self._recipe_of(estimator),
            step_name=wrapped_name,
        )

        self.logger.log(
            EventKind.MODEL_ENSEMBLED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={"estimator": wrapped_name},
        )
        return EnsembleResult(pipeline=created.pipeline, method=method, metrics=created.metrics)

    def blend_models(
        self,
        estimators: list[Any],
        *,
        method: str = "auto",
        weights: list[float] | None = None,
        fold: Any | None = None,
        groups: Any | None = None,
        round: int = 4,
        fit_kwargs: dict | None = None,
        verbose: bool = False,
    ) -> BlendResult:
        """Soft / hard voting ensemble across multiple estimators.

        Session-27 drain. Wraps sklearn ``VotingClassifier`` / ``VotingRegressor``.
        Classification ``method="auto"`` picks ``"soft"`` when every base
        model has ``predict_proba``, else ``"hard"``.
        """
        self._require_fitted()
        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._blend_models_legacy(
                estimators,
                method=method,
                weights=weights,
                fold=fold,
                verbose=verbose,
            )

        t0 = time.perf_counter()
        members = self._members(estimators)
        # Members that share one recipe get one shared preprocessing; otherwise
        # every member takes raw rows and applies its own.
        shared = len({r.key for _n, _m, r in members}) == 1
        cache = self._training_cache()
        unwrapped = [(n, m if shared else r.member(m, cache)) for n, m, r in members]

        self.logger.log(
            EventKind.MODEL_BLEND_STARTED,
            payload={"n_models": len(unwrapped), "method": method},
        )

        if self.task == TaskType.CLASSIFICATION:
            from sklearn.ensemble import VotingClassifier

            voting = method
            if voting == "auto":
                voting = (
                    "soft" if all(hasattr(m, "predict_proba") for _, m, _r in members) else "hard"
                )
            meta = VotingClassifier(
                estimators=unwrapped,
                voting=voting,
                weights=weights,
                n_jobs=self.n_jobs,
            )
        else:
            from sklearn.ensemble import VotingRegressor

            meta = VotingRegressor(estimators=unwrapped, weights=weights, n_jobs=self.n_jobs)

        created = self._create_combined(
            meta,
            fold=fold,
            groups=groups,
            fit_kwargs=fit_kwargs,
            round=round,
            recipe=members[0][2] if shared else None,
            raw=not shared,
            step_name="Voting",
        )
        self.logger.log(
            EventKind.MODEL_BLENDED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={"n_models": len(unwrapped)},
        )
        return BlendResult(pipeline=created.pipeline, metrics=created.metrics)

    def stack_models(
        self,
        estimators: list[Any],
        *,
        meta_model: Any | None = None,
        fold: Any | None = None,
        groups: Any | None = None,
        round: int = 4,
        fit_kwargs: dict | None = None,
        verbose: bool = False,
    ) -> StackResult:
        """Two-layer stacking ensemble with a meta-learner.

        Session-27 drain. Wraps sklearn ``StackingClassifier`` /
        ``StackingRegressor``. The meta-learner defaults to ``LogisticRegression``
        for classification, ``LinearRegression`` for regression — matching
        the legacy default.
        """
        self._require_fitted()
        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._stack_models_legacy(
                estimators,
                meta_model=meta_model,
                fold=fold,
                verbose=verbose,
            )

        from copy import deepcopy

        t0 = time.perf_counter()
        # Members take raw rows, so the inner folds that feed the meta-learner
        # refit the recipe too.
        cache = self._training_cache()
        unwrapped = [(n, r.member(m, cache)) for n, m, r in self._members(estimators)]

        if meta_model is not None:
            meta_bare, meta_id = self._unwrap_estimator(meta_model)
        else:
            if self.task == TaskType.CLASSIFICATION:
                from sklearn.linear_model import LogisticRegression

                meta_bare = LogisticRegression(max_iter=1000, random_state=self.session_id)
                meta_id = "LogisticRegression"
            else:
                from sklearn.linear_model import LinearRegression

                meta_bare = LinearRegression()
                meta_id = "LinearRegression"

        self.logger.log(
            EventKind.MODEL_STACK_STARTED,
            payload={"n_models": len(unwrapped), "meta": meta_id},
        )

        cv = self._resolve_cv(fold, groups)
        from sklearn.model_selection import TimeSeriesSplit

        if isinstance(cv, TimeSeriesSplit):
            # Stacking needs every training row predicted once (a partition);
            # an expanding window leaves the oldest rows out. Contiguous
            # blocks in time order are the closest partition.
            from sklearn.model_selection import KFold

            cv = KFold(n_splits=cv.n_splits, shuffle=False)
        if self.task == TaskType.CLASSIFICATION:
            from sklearn.ensemble import StackingClassifier

            meta = StackingClassifier(
                estimators=unwrapped,
                final_estimator=deepcopy(meta_bare),
                cv=cv,
                n_jobs=self.n_jobs,
            )
        else:
            from sklearn.ensemble import StackingRegressor

            meta = StackingRegressor(
                estimators=unwrapped,
                final_estimator=deepcopy(meta_bare),
                cv=cv,
                n_jobs=self.n_jobs,
            )

        created = self._create_combined(
            meta,
            fold=fold,
            groups=groups,
            fit_kwargs=fit_kwargs,
            round=round,
            raw=True,
            step_name=f"Stacking[{meta_id}]",
        )
        self.logger.log(
            EventKind.MODEL_STACKED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={"n_models": len(unwrapped), "meta": meta_id},
        )
        return StackResult(pipeline=created.pipeline, metrics=created.metrics)

    # --------------------------------------------------------- calibration / finalize

    def calibrate_model(
        self,
        estimator: Any,
        *,
        method: str = "sigmoid",
        cv: int | Any | None = None,
        fold: Any | None = None,
        groups: Any | None = None,
        round: int = 4,
        fit_kwargs: dict | None = None,
        verbose: bool = False,
    ) -> CalibrateResult:
        """Probability calibration via ``CalibratedClassifierCV``.

        Session-27 drain. Classification only — calibration is undefined for
        regression. ``method`` is ``"sigmoid"`` (Platt scaling) or
        ``"isotonic"``.
        """
        self._require_fitted()
        from pycaret.core.tasks import TaskType

        if self.task != TaskType.CLASSIFICATION:
            raise ValueError(
                "calibrate_model is only valid for classification tasks. "
                f"This is a {self.task.value} experiment."
            )

        from copy import deepcopy

        from sklearn.calibration import CalibratedClassifierCV

        t0 = time.perf_counter()
        bare, model_id = self._unwrap_estimator(estimator)
        self.logger.log(
            EventKind.MODEL_CALIBRATE_STARTED,
            payload={"estimator": model_id, "method": method},
        )

        # The calibration folds refit the recipe as well: each takes raw rows.
        member = self._recipe_of(estimator).member(deepcopy(bare), self._training_cache())
        meta = CalibratedClassifierCV(
            estimator=member,
            method=method,
            cv=cv
            if isinstance(cv, str)
            else self._resolve_cv(cv if cv is not None else fold, groups),
            n_jobs=self.n_jobs,
        )

        created = self._create_combined(
            meta,
            fold=fold,
            groups=groups,
            fit_kwargs=fit_kwargs,
            round=round,
            raw=True,
            step_name=f"Calibrated[{model_id}]",
        )
        self.logger.log(
            EventKind.MODEL_CALIBRATED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={"estimator": model_id, "method": method},
        )
        return CalibrateResult(pipeline=created.pipeline, method=method, metrics=created.metrics)

    def finalize_model(self, estimator: Any) -> FinalizeResult:
        """Re-fit ``estimator`` on the **full** training set (train + holdout).

        Session-27 drain. Used right before deploying — the holdout has
        already served its purpose, so squeeze it back into training. Returns
        a fresh fitted Pipeline; the input is left untouched.
        """
        self._require_fitted()
        from pycaret.core.tasks import TaskType

        if self.task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
            return self._finalize_model_legacy(estimator)

        from copy import deepcopy

        import pandas as pd

        from pycaret.core.recipe_cv import with_model

        t0 = time.perf_counter()
        bare, model_id = self._unwrap_estimator(estimator)
        # Re-fit the whole pipeline (recipe + model) on every row, train + test.
        X_full = pd.concat([self._fit_state["X_train"], self._fit_state["X_test"]]).sort_index()
        y_full = self._fit_state["y_transformed"]
        pipeline = with_model(self._recipe_of(estimator).pre, model_id, deepcopy(bare))
        pipeline.fit(X_full, y_full)
        self.logger.log(
            EventKind.MODEL_FINALIZED,
            duration_ms=(time.perf_counter() - t0) * 1000,
            payload={"estimator": model_id, "n_rows": int(len(X_full))},
        )
        return FinalizeResult(pipeline=pipeline)

    # --- phase 6 stubs for non-supervised tasks
    # The legacy fallbacks were removed when ``pycaret/internal/
    # pycaret_experiment/`` was deleted. Clustering / anomaly don't have
    # native paths for these meta-estimator verbs (they don't really apply
    # to unsupervised tasks). TS overrides finalize_model in its subclass
    # (s44) so reaches a different entry point.

    def _ensemble_model_legacy(self, estimator: Any, **kwargs: Any) -> EnsembleResult:
        raise NotImplementedError(
            f"ensemble_model() not supported for task {self.task.value!r}. "
            "Bagging / boosting are supervised-only; phase 6 removed the legacy fallback."
        )

    def _blend_models_legacy(self, estimators: list[Any], **kwargs: Any) -> BlendResult:
        raise NotImplementedError(
            f"blend_models() not supported for task {self.task.value!r}. "
            "Voting is supervised-only; phase 6 removed the legacy fallback."
        )

    def _stack_models_legacy(self, estimators: list[Any], **kwargs: Any) -> StackResult:
        raise NotImplementedError(
            f"stack_models() not supported for task {self.task.value!r}. "
            "Stacking is supervised-only; phase 6 removed the legacy fallback."
        )

    def _finalize_model_legacy(self, estimator: Any) -> FinalizeResult:
        raise NotImplementedError(
            f"finalize_model() not yet supported natively for task "
            f"{self.task.value!r}. Phase 6 removed the legacy fallback."
        )

    # --------------------------------------------------------- interpretation

    def interpret_model(
        self,
        estimator: Any,
        *,
        plot: str | None = None,
        observation: int | None = None,
        X_new: Any = None,
        background_size: int = 100,
    ) -> Any:
        """Build a SHAP explanation for a fitted estimator or pipeline.

        Session 47 reimplementation. Returns a ``shap.Explanation`` object so
        callers can render any plot they want via ``shap.plots.*``. As a
        convenience, ``plot=`` will also render one of the common plots inline.

        SHAP is an optional dependency: install with
        ``pip install pycaret[interpret]``.

        Parameters
        ----------
        estimator
            Either a fitted ``sklearn.pipeline.Pipeline`` (preprocessor + model)
            or a bare fitted estimator. When a pipeline is passed, the
            preprocessor is used to transform ``X`` before the explainer runs
            on the final estimator.
        plot : str, optional
            One of ``'summary'`` / ``'beeswarm'``, ``'bar'``, ``'waterfall'``.
            ``None`` (default) just returns the Explanation without plotting.
        observation : int, optional
            Row index for ``'waterfall'`` plots. Defaults to 0.
        X_new : DataFrame, optional
            Data to explain. Defaults to ``self.X_test`` from the fitted
            experiment.
        background_size : int, default 100
            Number of training rows used as the SHAP background distribution.
            Capped automatically when the training set is smaller.

        Returns
        -------
        shap.Explanation
            Per-row SHAP values plus base value + data references.

        Raises
        ------
        ImportError
            When ``shap`` is not installed.
        RuntimeError
            When neither ``X_new`` is provided nor ``X_test`` is available.
        """
        self._require_fitted()
        try:
            import shap
        except ImportError as e:
            raise ImportError(
                "interpret_model() requires the optional 'shap' dependency. "
                "Install with: pip install pycaret[interpret]"
            ) from e

        if X_new is not None:
            X = X_new.copy() if hasattr(X_new, "copy") else X_new
        else:
            X = self._fit_state.get("X_test") if hasattr(self, "_fit_state") else None
            if X is None:
                raise RuntimeError(
                    "interpret_model() needs an explicit `X_new=` argument when "
                    "the experiment has no X_test (e.g. unsupervised tasks)."
                )

        # Split pipeline → (preprocessor.transform, final estimator).
        if hasattr(estimator, "steps") and len(estimator.steps) > 1:
            X_transformed = estimator[:-1].transform(X)
            final_est = estimator.steps[-1][1]
        else:
            X_transformed = X
            final_est = estimator

        # Background for explainers that need one (Kernel / Permutation).
        # Use training data when available, sampled down for speed.
        # through the pipeline's own recipe.
        background = (
            self._fit_state.get("X_train_transformed") if hasattr(self, "_fit_state") else None
        )
        if hasattr(estimator, "steps") and len(estimator.steps) > 1:
            X_train = self._fit_state.get("X_train") if hasattr(self, "_fit_state") else None
            if X_train is not None:
                background = estimator[:-1].transform(X_train)
        if background is None or len(background) == 0:
            background = X_transformed
        if len(background) > background_size:
            try:
                background = shap.utils.sample(
                    background, background_size, random_state=self.session_id or 42
                )
            except Exception:
                background = background[:background_size]

        explainer = shap.Explainer(final_est, background)
        explanation = explainer(X_transformed)

        if plot is None:
            return explanation

        if plot in ("summary", "beeswarm"):
            shap.plots.beeswarm(explanation)
        elif plot == "bar":
            shap.plots.bar(explanation)
        elif plot == "waterfall":
            idx = observation if observation is not None else 0
            shap.plots.waterfall(explanation[idx])
        else:
            raise ValueError(
                f"Unknown plot kind: {plot!r}. "
                "Supported: 'summary' / 'beeswarm', 'bar', 'waterfall'. "
                "For other plots, call shap.plots.* directly on the returned Explanation."
            )

        return explanation

    # --------------------------------------------------------- leaderboard / automl

    def automl(
        self,
        *,
        optimize: str | None = None,
        n_iter: int = 10,
        turbo: bool = True,
        fold: Any | None = None,
        include: list[Any] | None = None,
        exclude: list[str] | None = None,
        fit_kwargs: dict | None = None,
        round: int = 4,
        verbose: bool = False,
    ) -> Any:
        """Run ``compare_models()`` then ``tune_model()`` on the winner.

        Session 47 reimplementation. Convenience wrapper for the canonical
        AutoML loop: rank every (or every selected) model in the registry by
        ``optimize``, take the top one, hyperparameter-search it, return the
        tuned ``sklearn.pipeline.Pipeline``.

        For finer control — selecting the top-N then ensembling, plotting
        intermediate leaderboards, custom search grids — call ``compare_models``
        and ``tune_model`` directly. ``automl()`` is the sane default; the
        primitives are the API.

        Parameters
        ----------
        optimize : str, optional
            Metric to rank by AND tune toward. Defaults to the task's primary
            metric (Accuracy / R²).
        n_iter : int, default 10
            ``RandomizedSearchCV`` iterations passed to ``tune_model``.
        turbo : bool, default True
            Skip slow estimators in the comparison phase.
        include / exclude : list, optional
            Restrict the model registry passed to ``compare_models``.
        fold, fit_kwargs, round, verbose
            Passed through to both phases.

        Returns
        -------
        sklearn.pipeline.Pipeline
            The tuned best pipeline (preprocessor + tuned estimator).

        Raises
        ------
        RuntimeError
            If ``compare_models`` produced no successful candidate to tune.
        """
        compare_result = self.compare_models(
            include=include,
            exclude=exclude,
            fold=fold,
            sort=optimize,
            n_select=1,
            turbo=turbo,
            fit_kwargs=fit_kwargs,
            round=round,
            verbose=verbose,
        )
        if compare_result.best is None:
            raise RuntimeError(
                "automl(): compare_models produced no successful candidate to tune. "
                "Check `errors='raise'` on compare_models for the underlying failure."
            )
        tune_result = self.tune_model(
            compare_result.best,
            fold=fold,
            n_iter=n_iter,
            optimize=optimize,
            fit_kwargs=fit_kwargs,
            round=round,
            verbose=verbose,
        )
        return tune_result.pipeline

    def get_leaderboard(self) -> pd.DataFrame:
        """Return the leaderboard from the most recent ``compare_models()`` call.

        Session 47 reimplementation. Reads from ``self._fit_state["last_leaderboard"]``,
        which ``compare_models`` snapshots after each successful run. The
        DataFrame is a defensive copy, so the caller can mutate it freely
        without disturbing future ``get_leaderboard()`` calls.

        Raises ``RuntimeError`` if ``compare_models`` has not run yet — the
        canonical way to access a leaderboard remains
        ``compare_models(...).leaderboard``; this accessor exists only to
        retrieve it after the fact.
        """
        self._require_fitted()
        if not hasattr(self, "_fit_state"):
            raise RuntimeError(
                "get_leaderboard() requires compare_models() to have run first. "
                "Equivalent: `result = exp.compare_models(); result.leaderboard`."
            )
        leaderboard = self._fit_state.get("last_leaderboard")
        if leaderboard is None:
            raise RuntimeError(
                "get_leaderboard() requires compare_models() to have run first. "
                "Equivalent: `result = exp.compare_models(); result.leaderboard`."
            )
        return leaderboard.copy()
