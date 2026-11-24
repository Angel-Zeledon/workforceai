"""What each algorithm needs from its input data (traits).

A *trait* is a fact about how an algorithm treats features, used to adapt the
preprocessing recipe to the algorithm (``pycaret.steps.recipes``): distance
and gradient based models want comparable scales, tree models do not care,
some models cannot take negative numbers. Traits are derived from the
estimator's module path plus a few explicit overrides, so a model added to a
registry gets sensible traits without touching this file. ``reason`` is a
stable code the web translates.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import cache
from typing import Any

from pycaret.core.tasks import TaskType

#: Stable reason codes (translated by the web).
TRAIT_REASONS = frozenset(
    {
        "distance_based",
        "margin_based",
        "gradient_based",
        "regularised",
        "tree_splits",
        "scale_free",
        "non_negative_input",
        "not_assessed",
    }
)


@dataclass(frozen=True)
class AlgorithmTraits:
    """Data requirements of one algorithm."""

    scale_sensitive: bool = False
    tree_based: bool = False
    needs_non_negative: bool = False
    handles_categorical_natively: bool = False
    handles_missing_natively: bool = False
    reason: str = "not_assessed"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_TREE_MODULES = ("sklearn.ensemble", "sklearn.tree", "xgboost", "lightgbm", "catboost")
_DISTANCE_MODULES = ("sklearn.neighbors", "sklearn.cluster", "sklearn.gaussian_process")
_MARGIN_MODULES = ("sklearn.svm",)
_GRADIENT_MODULES = ("sklearn.neural_network", "pycaret.deep")
_REGULARISED_MODULES = ("sklearn.linear_model",)
_SCALE_FREE_MODULES = ("sklearn.naive_bayes", "sklearn.dummy", "sklearn.discriminant_analysis")
# Poisson / Gamma regression need a non-negative *target*, not non-negative features.
_NON_NEGATIVE_CLASSES = frozenset({"MultinomialNB", "ComplementNB", "CategoricalNB"})

# (task, id) overrides, and ids that are scale free whatever their module.
_OVERRIDES: dict[tuple[TaskType, str], AlgorithmTraits] = {
    # Ordinary least squares gives the same predictions on rescaled columns.
    (TaskType.REGRESSION, "lr"): AlgorithmTraits(reason="scale_free"),
    (TaskType.CLUSTERING, "kmodes"): AlgorithmTraits(reason="scale_free"),
    (TaskType.ANOMALY, "hbos"): AlgorithmTraits(reason="scale_free"),
    (TaskType.ANOMALY, "iforest"): AlgorithmTraits(tree_based=True, reason="tree_splits"),
}
_NATIVE_MISSING = ("xgboost", "lightgbm", "catboost")


def _from_module(task: TaskType, model_id: str, module: str, class_name: str) -> AlgorithmTraits:
    missing = any(m in module for m in _NATIVE_MISSING)
    categorical = "catboost" in module
    if class_name in _NON_NEGATIVE_CLASSES:
        return AlgorithmTraits(needs_non_negative=True, reason="non_negative_input")
    if task == TaskType.TIME_SERIES:
        return AlgorithmTraits(reason="not_assessed")
    if any(m in module for m in _TREE_MODULES):
        return AlgorithmTraits(
            tree_based=True,
            handles_missing_natively=missing,
            handles_categorical_natively=categorical,
            reason="tree_splits",
        )
    if any(m in module for m in _SCALE_FREE_MODULES):
        return AlgorithmTraits(reason="scale_free")
    if any(m in module for m in _DISTANCE_MODULES):
        return AlgorithmTraits(scale_sensitive=True, reason="distance_based")
    if any(m in module for m in _MARGIN_MODULES):
        return AlgorithmTraits(scale_sensitive=True, reason="margin_based")
    if any(m in module for m in _GRADIENT_MODULES):
        return AlgorithmTraits(scale_sensitive=True, reason="gradient_based")
    if any(m in module for m in _REGULARISED_MODULES):
        return AlgorithmTraits(scale_sensitive=True, reason="regularised")
    if "pyod" in module:
        return AlgorithmTraits(scale_sensitive=True, reason="distance_based")
    return AlgorithmTraits()


@cache
def algorithm_traits(task: TaskType, model_id: str) -> AlgorithmTraits:
    """Traits of ``model_id`` for ``task`` (all-false, ``not_assessed`` if unknown)."""
    from pycaret.api.catalogue import model_containers

    override = _OVERRIDES.get((task, model_id))
    container = model_containers(task).get(model_id)
    if container is None:
        return override or AlgorithmTraits()
    class_def = getattr(container, "class_def", None)
    module = str(getattr(class_def, "__module__", "") or "")
    name = str(getattr(class_def, "__name__", "") or "")
    base = _from_module(task, model_id, module, name)
    if override is None:
        return base
    return AlgorithmTraits(
        scale_sensitive=override.scale_sensitive,
        tree_based=override.tree_based,
        needs_non_negative=base.needs_non_negative,
        handles_categorical_natively=base.handles_categorical_natively,
        handles_missing_natively=base.handles_missing_natively,
        reason=override.reason,
    )
