"""Aggregates behind the Impact calculator: counts per threshold, never rows.

The web app turns these counts and the person's own numbers (value of a catch,
cost of acting, cost of a miss) into money, so changing a number never calls
the server again. Everything here is a pure function of the holdout's labels
and the model's scores.
"""

from __future__ import annotations

from typing import Any

import numpy as np

#: Holdout rows scored at most (a bigger holdout is sampled, and says so).
MAX_ROWS = 50_000
#: Decision thresholds returned: 0.00, 0.01 ... 1.00.
N_THRESHOLDS = 101
SAMPLE_SEED = 0


def sample_indices(n: int, cap: int = MAX_ROWS, seed: int = SAMPLE_SEED) -> np.ndarray:
    """Sorted indices of at most ``cap`` of ``n`` rows (all of them when ``n <= cap``)."""
    if n <= cap:
        return np.arange(n)
    idx = np.random.RandomState(seed).choice(n, size=cap, replace=False)
    idx.sort()
    return idx


def threshold_counts(is_positive: Any, score: Any) -> dict[str, Any]:
    """True / false positives when acting on every row scored at or above a threshold.

    Parameters
    ----------
    is_positive : array-like of bool
        Whether each holdout row truly is the positive class.
    score : array-like of float
        The model's probability of the positive class for each row.

    Returns
    -------
    dict
        ``thresholds``, ``tp`` and ``fp`` (one entry per threshold), ``n_pos`` and
        ``n_neg``. Misses and true negatives follow: ``fn = n_pos - tp``,
        ``tn = n_neg - fp``.
    """
    pos = np.asarray(is_positive, dtype=bool)
    s = np.asarray(score, dtype=float)
    if pos.shape != s.shape:
        raise ValueError("labels and scores differ in length")
    s = np.nan_to_num(s, nan=0.0, posinf=1.0, neginf=0.0)
    thresholds = np.round(np.linspace(0.0, 1.0, N_THRESHOLDS), 2)
    pos_sorted = np.sort(s[pos])
    neg_sorted = np.sort(s[~pos])
    # Rows at or above t: everything minus those strictly below it.
    tp = len(pos_sorted) - np.searchsorted(pos_sorted, thresholds, side="left")
    fp = len(neg_sorted) - np.searchsorted(neg_sorted, thresholds, side="left")
    return {
        "thresholds": [float(t) for t in thresholds],
        "tp": [int(v) for v in tp],
        "fp": [int(v) for v in fp],
        "n_pos": int(len(pos_sorted)),
        "n_neg": int(len(neg_sorted)),
    }


def acted_counts(is_positive: Any, acted: Any) -> dict[str, int]:
    """True / false positives of a model that simply acts or not (the baseline)."""
    pos = np.asarray(is_positive, dtype=bool)
    act = np.asarray(acted, dtype=bool)
    return {"tp": int((pos & act).sum()), "fp": int((~pos & act).sum())}


def error_sums(actual: Any, predicted: Any) -> dict[str, float]:
    """Sums that give the cost of over- and under-estimating, and its spread.

    ``over`` is how much a prediction is above the real value, ``under`` how
    much it is below. With a cost per unit of each, the mean cost per
    prediction is ``a * sum_over / n + b * sum_under / n``, and its variance
    follows from the squared sums (a row is never over and under at once).
    """
    a = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    if a.shape != p.shape:
        raise ValueError("actual and predicted differ in length")
    ok = np.isfinite(a) & np.isfinite(p)
    err = (p - a)[ok]
    over = np.clip(err, 0.0, None)
    under = np.clip(-err, 0.0, None)
    return {
        "n": int(ok.sum()),
        "sum_over": float(over.sum()),
        "sum_over_sq": float((over**2).sum()),
        "sum_under": float(under.sum()),
        "sum_under_sq": float((under**2).sum()),
        "n_over": int((over > 0).sum()),
        "n_under": int((under > 0).sum()),
    }
