"""The Algorithms-step search (``tuning.method == "hpo"``) on the hyperparameter study engine.

One algorithm of a pipeline is tuned inside its training trial: the same samplers (random, grid,
Bayesian, CMA-ES), early stopping and editable search space as a study, run on the trial's own
worker (server or compute agent). The result is the model fitted with the best settings.
"""

from __future__ import annotations

from typing import Any

from pycaret.core.hpo import study as engine
from pycaret.core.hpo.local import LocalStudy
from pycaret.core.hpo.space import HpoSpecError
from pycaret.core.hpo.tabular import measured_for

#: Keys of ``tuning`` this method understands.
KEYS = {"method", "n_trials", "timeout", "folds", "sampler", "pruner", "space", "seed", "fixed_params"}
MAX_TRIALS = 200
MAX_TIMEOUT_S = 3600


def to_spec(tuning: dict[str, Any], *, task: str, metric: str | None, direction: str, default_space: list[dict]) -> engine.StudySpec:
    """The study spec of a ``tuning`` block (raises :class:`HpoSpecError` when it is not valid)."""
    sampler = tuning.get("sampler") or ("tpe" if engine.optuna_available() else "random")
    sampler = {"name": sampler} if isinstance(sampler, str) else dict(sampler)
    sampler.setdefault("seed", int(tuning.get("seed") or 0))
    pruner = tuning.get("pruner")
    pruner = {"name": pruner} if isinstance(pruner, str) else pruner
    folds = int(tuning.get("folds") or 5)
    if isinstance(pruner, dict) and pruner.get("name") == "hyperband":
        pruner = {"min_resource": 1, "max_resource": folds, **pruner}
    fixed = set(tuning.get("fixed_params") or [])
    space = tuning.get("space") or [p for p in default_space if p["name"] not in fixed]
    budget = {"max_trials": min(MAX_TRIALS, int(tuning.get("n_trials") or 20)), "parallelism": 1}
    if tuning.get("timeout"):
        budget["timeout_s"] = min(MAX_TIMEOUT_S, int(tuning["timeout"]))
    raw: dict[str, Any] = {
        "objectives": [{"metric": metric or "auto", "direction": direction}],
        "space": space,
        "sampler": sampler,
        "budget": budget,
        "cv": {"folds": folds},
    }
    if pruner:
        raw["pruner"] = pruner
    return engine.parse_spec(raw)


def tune(exp: Any, model: Any, tuning: dict[str, Any], *, metric: str | None, direction: str = "maximize") -> tuple[Any, dict[str, Any]]:
    """``(TuneResult, info)``: search ``model``'s settings, then fit it with the best ones."""
    spec = to_spec(tuning, task=str(exp.task), metric=metric, direction=direction, default_space=exp.hpo_default_space(model))
    objective = exp.hpo_prepare(
        model, objectives=spec.objectives, fold=spec.folds, measure=measured_for(spec), resource=spec.resource
    )
    study = LocalStudy(spec)
    study.optimize(objective, n_jobs=1)
    best = study.best()
    if not best:
        raise HpoSpecError("hpo_no_trial_succeeded", "no candidate finished", )
    result = exp.hpo_fit(model, dict(best[0].params), fold=spec.folds)
    counts: dict[str, int] = {}
    for t in study.trials:
        counts[t.state] = counts.get(t.state, 0) + 1
    info = {
        "method": "hpo",
        "sampler": spec.sampler,
        "pruner": (spec.pruner or {}).get("name", "none"),
        "folds": spec.folds,
        "n_trials": spec.max_trials,
        "trials_run": sum(counts.values()),
        "trials_pruned": counts.get("pruned", 0),
        "best_params": dict(best[0].params),
        "best_value": best[0].value,
    }
    return result, info


def apply(exp: Any, model: Any, tuning: dict[str, Any], *, optimize: str | None, task: str) -> tuple[Any, dict[str, Any], dict[str, Any] | None]:
    """``(tuned model, info for params._tuning, mean CV metrics of the fitted best model)``."""
    from pycaret.core.hpo.tabular import default_direction

    metric = optimize or ("auto" if task == "classification" else "R2")
    custom = exp._custom_metric(metric) if hasattr(exp, "_custom_metric") else None  # noqa: SLF001
    direction = ("maximize" if custom.greater_is_better else "minimize") if custom is not None else default_direction(metric)
    result, info = tune(exp, model, tuning, metric=metric, direction=direction)
    info["best_params"] = {k: (v.item() if hasattr(v, "item") else v) for k, v in info["best_params"].items()}
    tm = getattr(result, "metrics", None)
    metrics = None
    if tm is not None and hasattr(tm, "index") and "Mean" in tm.index:
        metrics = {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in tm.loc["Mean"].to_dict().items()}
    return result.pipeline, info, metrics
