"""Bias mitigation: reweighing (pre-processing) and a threshold optimizer (post-processing).

Own implementation of two well-known ideas, with NumPy only:

* **Reweighing**: every training row gets the weight ``P(group) * P(label) / P(group, label)`` so that,
  after weighting, the label is independent of the group. The model is then refitted with those weights.
* **Threshold optimizer**: a cut-off per group on the model's probability, chosen on labelled rows so
  that the groups reach the same selection rate (``demographic_parity``) or the same true-positive
  rate (``equal_opportunity``), keeping as much overall accuracy as possible.

Nothing here decides anything: results are shown next to the original numbers and the user chooses.
A per-group cut-off uses the protected attribute when a decision is made; the result says so.
"""

from __future__ import annotations

from typing import Any

import numpy as np

CRITERIA = ("demographic_parity", "equal_opportunity")
METHODS = ("reweighing", "threshold_optimizer")
GRID = 41  # candidate common targets tried by the optimizer


def reweighing_weights(groups: Any, y: Any) -> np.ndarray:
    """Kamiran-Calders weights: independence of ``y`` and ``groups`` after weighting."""
    g = np.asarray(groups, dtype=object)
    lab = np.asarray(y, dtype=object)
    n = len(g)
    if n == 0:
        return np.ones(0)
    w = np.ones(n, dtype=float)
    for gv in set(g.tolist()):
        gm = g == gv
        p_g = gm.mean()
        for yv in set(lab.tolist()):
            cell = gm & (lab == yv)
            p_cell = cell.mean()
            if p_cell > 0:
                w[cell] = p_g * (lab == yv).mean() / p_cell
    return w


def apply_thresholds(groups: Any, score: Any, thresholds: dict[str, float], default: float) -> np.ndarray:
    """``score >= threshold of the row's group`` (``default`` for a group without one)."""
    g = np.asarray(groups, dtype=object)
    s = np.asarray(score, dtype=float)
    thr = np.array([thresholds.get(str(x), default) for x in g], dtype=float)
    return s >= thr


def optimize_thresholds(
    groups: Any,
    y_true: Any,
    score: Any,
    *,
    criterion: str,
    default: float = 0.5,
    min_rows: int = 30,
) -> dict[str, Any]:
    """Per-group cut-offs reaching ``criterion`` with the best overall accuracy.

    ``y_true`` is a bool array (the favourable outcome really happened), ``score`` the probability of it.
    Groups under ``min_rows`` keep ``default``. Returns the cut-offs, the common target and the groups used.
    """
    if criterion not in CRITERIA:
        raise ValueError(f"criterion must be one of {CRITERIA}")
    g = np.asarray(groups, dtype=object)
    y = np.asarray(y_true, dtype=bool)
    s = np.asarray(score, dtype=float)
    names = [str(x) for x, c in zip(*np.unique(g.astype(str), return_counts=True), strict=True) if c >= min_rows]
    gs = g.astype(str)
    masks = {n: gs == n for n in names}
    if criterion == "equal_opportunity":
        names = [n for n in names if (masks[n] & y).sum() >= 5]
    if len(names) < 2:
        return {"thresholds": {}, "target": None, "groups": names, "default": default, "feasible": False}
    best: tuple[float, float, dict[str, float]] | None = None
    base_rate = float((s >= default).mean())
    for target in np.linspace(0.02, 0.98, GRID):
        thr: dict[str, float] = {}
        for n in names:
            m = masks[n]
            pool = s[m & y] if criterion == "equal_opportunity" else s[m]
            # keep the top `target` share of the pool: the cut-off is the (1 - target) quantile
            thr[n] = float(np.quantile(pool, 1.0 - target, method="higher"))
        pred = apply_thresholds(gs, s, thr, default)
        acc = float((pred == y).mean())
        key = (acc, -abs(float(pred.mean()) - base_rate))
        if best is None or key > (best[0], best[1]):
            best = (acc, key[1], {**thr, "_target": float(target)})
    assert best is not None
    chosen = dict(best[2])
    target = chosen.pop("_target")
    return {"thresholds": chosen, "target": round(target, 4), "groups": names, "default": default, "feasible": True}


def group_table(groups: Any, y_true: Any, pred: Any) -> list[dict[str, Any]]:
    """Rows, selection rate, true-positive rate, false-positive rate and accuracy per group."""
    g = np.asarray(groups).astype(str)
    y = np.asarray(y_true, dtype=bool)
    p = np.asarray(pred, dtype=bool)
    out = []
    for name in sorted(set(g.tolist())):
        m = g == name
        pos, neg = (m & y).sum(), (m & ~y).sum()
        out.append(
            {
                "group": name,
                "n": int(m.sum()),
                "selection_rate": float(p[m].mean()),
                "tpr": float((p & y & m).sum() / pos) if pos else None,
                "fpr": float((p & ~y & m).sum() / neg) if neg else None,
                "accuracy": float((p[m] == y[m]).mean()),
            }
        )
    return out


def disparity(table: list[dict[str, Any]], key: str, min_rows: int) -> float | None:
    """Largest gap of ``key`` between groups of at least ``min_rows`` rows."""
    vals = [r[key] for r in table if r["n"] >= min_rows and r.get(key) is not None]
    return float(max(vals) - min(vals)) if len(vals) >= 2 else None


class ThresholdOptimizerPipeline:
    """A fitted pipeline whose ``predict`` uses a cut-off per group of one input column.

    Everything else (``predict_proba``, ``classes_``, ``feature_names_in_``) is the base pipeline's.
    The group column must be one of the model's inputs.
    """

    def __init__(self, base: Any, column: str, bins: list[float] | None, thresholds: dict[str, float],
                 default: float, positive_class: Any, classes: list[Any]) -> None:
        self.base = base
        self.column = column
        self.bins = list(bins) if bins else None
        self.thresholds = dict(thresholds)
        self.default = float(default)
        self.positive_class = positive_class
        self.negative_classes = [c for c in classes if str(c) != str(positive_class)]

    def __getattr__(self, name: str) -> Any:
        if name in ("base", "__setstate__", "__getstate__"):
            raise AttributeError(name)
        return getattr(self.base, name)

    def _positive_score(self, X: Any) -> np.ndarray:  # noqa: N803
        proba = np.asarray(self.base.predict_proba(X), dtype=float)
        names = [str(c) for c in self.base.classes_]
        return proba[:, names.index(str(self.positive_class))]

    def predict(self, X: Any) -> Any:  # noqa: N803
        from pycaret_server.fairness import metrics as M

        labels, _ = M.assign_groups(X[self.column], self.column, self.bins)
        yes = apply_thresholds(labels.to_numpy(dtype=object), self._positive_score(X), self.thresholds, self.default)
        no = self.negative_classes[0] if self.negative_classes else self.positive_class
        out = np.empty(len(yes), dtype=object)
        out[:] = no
        out[yes] = self.positive_class
        return out

    def predict_proba(self, X: Any) -> Any:  # noqa: N803
        return self.base.predict_proba(X)
