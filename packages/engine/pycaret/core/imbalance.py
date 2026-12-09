"""Two-class targets where one class is rare (audit H5).

When the class a business acts on (fraud, churn, a late payment; the
``positive_class`` setting when given, else the minority class) is under
about 10 % of the rows, AUC stays high even for a model whose top-scored rows
are mostly false alarms. The area under the precision-recall curve (average
precision, "PR-AUC") measures how pure the top of the ranking is for that rare
class, so a fitted experiment adds it as a metric and ranks and tunes by it.
Two-class tasks that are not imbalanced rank and tune by AUC; tasks with more
than two classes keep Accuracy for tuning.
"""

from __future__ import annotations

from typing import Any

#: A class below this share of the training rows is "rare".
RARE_CLASS_SHARE = 0.10
#: Display name of the metric, as it appears in leaderboards and trial metrics.
PR_AUC = "PR-AUC"


def rare_class(y: Any, positive: Any = None) -> int | None:
    """Encoded label of the rare class of a two-class target, else ``None``.

    ``positive`` is the class the user acts on (``positive_class``), when set:
    it is the one measured, and only when it is rare. Without it, the minority
    class of the two.
    """
    import numpy as np

    values = np.asarray(y)
    if values.size == 0:
        return None
    labels, counts = np.unique(values, return_counts=True)
    if len(labels) != 2:
        return None
    if positive is not None:
        hits = [i for i, label in enumerate(labels) if label == positive]
        if not hits:
            return None
        i = hits[0]
    else:
        i = int(np.argmin(counts))
    if counts[i] / values.size >= RARE_CLASS_SHARE:
        return None
    return int(labels[i]) if np.issubdtype(labels.dtype, np.integer) else labels[i]


def positive_code(positive_class: Any, label_encoder: Any) -> int | None:
    """Encoded label of ``positive_class`` (compared as text), ``None`` if unset or unknown."""
    if positive_class is None or label_encoder is None:
        return None
    classes = [str(c) for c in getattr(label_encoder, "classes_", [])]
    wanted = str(positive_class)
    return classes.index(wanted) if wanted in classes else None


def focus_class(fit_state: dict | None, positive_class: Any = None) -> int | None:
    """The rare class a fitted experiment ranks by PR-AUC on, else ``None``."""
    state = fit_state or {}
    y = state.get("y_train_transformed")
    if y is None:
        return None
    return rare_class(y, positive_code(positive_class, state.get("label_encoder")))


class RareClassAveragePrecision:
    """Average precision of the rare class from the probability of class 1.

    The engine hands two-class probability metrics the probability of the
    encoded class ``1``; when the rare class is ``0`` the score is flipped.
    A module-level class, so a fitted experiment still pickles.
    """

    __name__ = "average_precision_rare_class"

    def __init__(self, rare: Any) -> None:
        self.rare = rare

    def __call__(self, y_true: Any, y_score: Any, sample_weight: Any = None, **_: Any) -> float:
        import numpy as np
        from sklearn.metrics import average_precision_score

        y = np.asarray(y_true) == self.rare
        score = np.asarray(y_score, dtype=float)
        if score.ndim == 2:
            score = score[:, 1]
        if self.rare == 0:
            score = 1.0 - score
        return float(average_precision_score(y, score, sample_weight=sample_weight))


def pr_auc_scorer(rare: Any) -> Any:
    """A scorer for searches: average precision of ``rare`` from ``predict_proba``."""
    from sklearn.metrics import average_precision_score, make_scorer

    return make_scorer(average_precision_score, response_method="predict_proba", pos_label=rare)


def pr_auc_container(rare: Any) -> Any:
    """The metric container added to an imbalanced two-class experiment."""
    from pycaret.containers.metrics.classification import ClassificationMetricContainer

    return ClassificationMetricContainer(
        id="prauc",
        name="Precision-recall AUC",
        display_name=PR_AUC,
        score_func=RareClassAveragePrecision(rare),
        scorer=pr_auc_scorer(rare),
        target="pred_proba",
        is_multiclass=False,
    )
