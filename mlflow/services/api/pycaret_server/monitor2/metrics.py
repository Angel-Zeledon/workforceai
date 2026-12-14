"""Performance metrics from (prediction, real answer) pairs, without sklearn's input checks.

Pure functions over Python lists, so a window with odd labels (a class the model never
predicts, a single class, text numbers) gives numbers or ``None`` instead of an exception.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

CLASSIFICATION_METRICS = ("accuracy", "precision", "recall", "f1", "auc", "log_loss")
REGRESSION_METRICS = ("mae", "rmse", "mape", "r2", "bias")


def _r(v: float | None) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return round(float(v), 6)


def label_key(v: Any) -> str:
    """Text form of a class label (``1``, ``1.0`` and ``"1"`` are the same class)."""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, str):
        try:
            f = float(v)
        except ValueError:
            return v
        if f.is_integer() and v.strip().replace(".0", "", 1).lstrip("-").isdigit():
            return str(int(f))
    return str(v)


def auc(scores: Sequence[float], positives: Sequence[bool]) -> float | None:
    """ROC AUC by the rank-sum (Mann-Whitney) formula, ties averaged."""
    pairs = [
        (float(s), bool(p))
        for s, p in zip(scores, positives, strict=True)
        if s is not None and math.isfinite(float(s))
    ]
    n_pos = sum(1 for _, p in pairs if p)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return None
    pairs.sort(key=lambda t: t[0])
    ranks = [0.0] * len(pairs)
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[k] = avg
        i = j + 1
    rank_pos = sum(r for r, (_, p) in zip(ranks, pairs, strict=True) if p)
    return (rank_pos - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def classification(
    y_true: Sequence[Any],
    y_pred: Sequence[Any],
    *,
    positive: str | None,
    scores: Sequence[float | None] | None = None,
    multiclass: bool = False,
) -> dict[str, float | None]:
    """Accuracy, precision / recall / F1 (positive class, or macro when ``multiclass``), AUC, log loss."""
    t = [label_key(v) for v in y_true]
    p = [label_key(v) for v in y_pred]
    positive = None if positive is None else label_key(positive)
    n = len(t)
    out: dict[str, float | None] = dict.fromkeys(CLASSIFICATION_METRICS)
    if n == 0:
        return out
    out["accuracy"] = _r(sum(a == b for a, b in zip(t, p, strict=True)) / n)

    def prf(cls: str) -> tuple[float | None, float | None, float | None]:
        tp = sum(1 for a, b in zip(t, p, strict=True) if a == cls and b == cls)
        fp = sum(1 for a, b in zip(t, p, strict=True) if a != cls and b == cls)
        fn = sum(1 for a, b in zip(t, p, strict=True) if a == cls and b != cls)
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = (
            (2 * prec * rec / (prec + rec))
            if prec is not None and rec is not None and prec + rec
            else (0.0 if prec is not None and rec is not None else None)
        )
        return prec, rec, f1

    if multiclass or positive is None:
        classes = sorted(set(t))
        vals = [prf(c) for c in classes]

        def mean(i: int) -> float | None:
            xs = [v[i] for v in vals if v[i] is not None]
            return sum(xs) / len(xs) if xs else None

        out["precision"], out["recall"], out["f1"] = _r(mean(0)), _r(mean(1)), _r(mean(2))
    else:
        prec, rec, f1 = prf(positive)
        out["precision"], out["recall"], out["f1"] = _r(prec), _r(rec), _r(f1)
    if scores is not None and positive is not None and not multiclass:
        sc = [s for s in scores]
        ok = [(s, a == positive) for s, a in zip(sc, t, strict=True) if s is not None]
        if ok:
            out["auc"] = _r(auc([s for s, _ in ok], [y for _, y in ok]))
            eps = 1e-15
            ll = [
                -math.log(min(1 - eps, max(eps, s)))
                if y
                else -math.log(min(1 - eps, max(eps, 1 - s)))
                for s, y in ok
            ]
            out["log_loss"] = _r(sum(ll) / len(ll))
    return out


def regression(y_true: Sequence[Any], y_pred: Sequence[Any]) -> dict[str, float | None]:
    """MAE, RMSE, MAPE (rows with a non-zero real value), R2 and bias (mean of prediction - real)."""
    pairs = []
    for a, b in zip(y_true, y_pred, strict=True):
        try:
            fa, fb = float(a), float(b)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fa) and math.isfinite(fb):
            pairs.append((fa, fb))
    out: dict[str, float | None] = dict.fromkeys(REGRESSION_METRICS)
    n = len(pairs)
    if n == 0:
        return out
    errs = [b - a for a, b in pairs]
    out["mae"] = _r(sum(abs(e) for e in errs) / n)
    out["rmse"] = _r(math.sqrt(sum(e * e for e in errs) / n))
    nz = [(a, b) for a, b in pairs if a != 0]
    out["mape"] = _r(sum(abs((b - a) / a) for a, b in nz) / len(nz)) if nz else None
    mean_a = sum(a for a, _ in pairs) / n
    ss_tot = sum((a - mean_a) ** 2 for a, _ in pairs)
    ss_res = sum(e * e for e in errs)
    out["r2"] = _r(1 - ss_res / ss_tot) if ss_tot > 0 else None
    out["bias"] = _r(sum(errs) / n)
    return out


def main_metric(task: str) -> str:
    return "accuracy" if task == "classification" else "mae"


def higher_is_better(metric: str) -> bool:
    return metric in (
        "accuracy",
        "precision",
        "recall",
        "f1",
        "auc",
        "r2",
        "label_coverage",
        "attribution_ndcg",
    )
