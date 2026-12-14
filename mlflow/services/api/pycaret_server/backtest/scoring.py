"""Pure scoring maths of a backtest: metrics, the verdict and the business view.

Nothing here touches the database. Each function takes arrays of what really
happened and what the model said, so it is tested on small synthetic data.
Names follow the metrics the engine stores on a trial (``Accuracy``, ``AUC``,
``MAE`` ...), so a recomputed value sits next to the number it is compared with.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

#: Fewest labelled rows (forecast: points) from which a verdict is given.
MIN_ROWS = {"classification": 30, "regression": 30, "time_series": 3}
#: A rare class needs at least this many rows to say anything about it.
MIN_PER_CLASS = 5
#: A metric may be this share worse than the original before it is "worse".
MARGIN = 0.05
LOWER_IS_BETTER = frozenset({"MAE", "RMSE", "MSE", "MAPE", "SMAPE", "MASE", "RMSSE"})
#: Metrics in 0..1 whose noise is that of a proportion.
_PROPORTIONS = frozenset({"Accuracy", "AUC", "PR-AUC", "F1", "Recall", "Prec."})
#: Names the engine or a newer ranking may store the same metric under.
_ALIASES = {
    "PR-AUC": ("PR-AUC", "PR AUC", "PRAUC", "Average Precision", "AP"),
    "Prec.": ("Prec.", "Precision"),
}


def higher_is_better(metric: str) -> bool:
    return metric.upper() not in LOWER_IS_BETTER


def original_value(metrics: dict[str, Any] | None, name: str) -> float | None:
    """The stored value of ``name`` (case-insensitive, with known aliases), else ``None``."""
    if not metrics:
        return None
    wanted = {a.lower() for a in _ALIASES.get(name, (name,))}
    for key, value in metrics.items():
        if str(key).lower() in wanted and isinstance(value, (int, float)) and not isinstance(
            value, bool
        ):
            v = float(value)
            return v if math.isfinite(v) else None
    return None


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, 6) if math.isfinite(v) else None


# ------------------------------------------------------------- metrics


def classification_metrics(
    y_true: list[str],
    y_pred: list[str],
    proba: np.ndarray | None,
    classes: list[str],
    positive: str | None,
    pr_auc_positive: str | None = None,
) -> dict[str, float | None]:
    """Accuracy, AUC, PR-AUC, F1, Recall and Prec. of ``y_pred`` against ``y_true``.

    Two classes: AUC, F1, Recall and Prec. are those of ``positive``. PR-AUC is about the class
    the engine scored it on (``runs.same_holdout.pr_auc_class``: the run's ``positive_class``,
    else the rarer class), so it compares with the training value.
    More: AUC is one-vs-rest weighted; F1, Recall and Prec. are weighted.
    A value that cannot be computed on this file (one class only) is ``None``.
    """
    from sklearn.metrics import (
        average_precision_score,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
    )

    t = np.asarray(y_true, dtype=object)
    p = np.asarray(y_pred, dtype=object)
    out: dict[str, float | None] = {"Accuracy": _num(float((t == p).mean())) if len(t) else None}
    binary = len(classes) == 2
    avg: Any = "binary" if binary else "weighted"
    kw: dict[str, Any] = {"zero_division": 0, "average": avg}
    if binary:
        pos = positive if positive in classes else classes[-1]
        kw["pos_label"] = pos
    present = len(set(t.tolist())) >= 2
    out["Recall"] = _num(recall_score(t, p, **kw)) if len(t) else None
    out["Prec."] = _num(precision_score(t, p, **kw)) if len(t) else None
    out["F1"] = _num(f1_score(t, p, **kw)) if len(t) else None
    out["AUC"] = None
    out["PR-AUC"] = None
    if proba is not None and present and proba.ndim == 2 and proba.shape[1] == len(classes):
        try:
            if binary:
                j = classes.index(kw["pos_label"])
                is_pos = (t == kw["pos_label"]).astype(int)
                out["AUC"] = _num(roc_auc_score(is_pos, proba[:, j]))
                from pycaret_server.runs.same_holdout import pr_auc_class

                pr_cls = pr_auc_class(classes, t, pr_auc_positive)
                out["PR-AUC"] = _num(
                    average_precision_score((t == pr_cls).astype(int), proba[:, classes.index(pr_cls)])
                )
            elif set(t.tolist()) <= set(classes):
                out["AUC"] = _num(
                    roc_auc_score(
                        t,
                        proba,
                        multi_class="ovr",
                        average="weighted",
                        labels=classes,
                    )
                )
        except ValueError:
            pass
    return out


def regression_metrics(y_true: Any, y_pred: Any) -> dict[str, float | None]:
    """R2, MAE, RMSE, MSE and MAPE (a fraction; rows with a true value of 0 are left out)."""
    t = np.asarray(y_true, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    ok = np.isfinite(t) & np.isfinite(p)
    t, p = t[ok], p[ok]
    if len(t) == 0:
        return {k: None for k in ("R2", "MAE", "RMSE", "MSE", "MAPE")}
    err = p - t
    ss_tot = float(((t - t.mean()) ** 2).sum())
    nz = t != 0
    return {
        "R2": _num(1 - float((err**2).sum()) / ss_tot) if ss_tot > 0 else None,
        "MAE": _num(np.abs(err).mean()),
        "RMSE": _num(math.sqrt(float((err**2).mean()))),
        "MSE": _num((err**2).mean()),
        "MAPE": _num(np.abs(err[nz] / t[nz]).mean()) if nz.any() else None,
    }


def forecast_metrics(
    actual: Any, predicted: Any, y_train: Any, sp: int = 1
) -> dict[str, float | None]:
    """MASE, MAE, RMSE, MAPE and SMAPE of a forecast against the actuals that arrived.

    MASE scales the error by the in-sample error of a naive (seasonal) forecast
    on the series the model was trained on, as the engine does.
    """
    t = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    ok = np.isfinite(t) & np.isfinite(p)
    t, p = t[ok], p[ok]
    if len(t) == 0:
        return {k: None for k in ("MASE", "MAE", "RMSE", "MAPE", "SMAPE")}
    err = p - t
    mae = float(np.abs(err).mean())
    ytr = np.asarray(y_train, dtype=float)
    ytr = ytr[np.isfinite(ytr)]
    step = max(1, int(sp))
    scale = float(np.abs(ytr[step:] - ytr[:-step]).mean()) if len(ytr) > step else 0.0
    nz = t != 0
    denom = np.abs(t) + np.abs(p)
    good = denom > 0
    return {
        "MASE": _num(mae / scale) if scale > 0 else None,
        "MAE": _num(mae),
        "RMSE": _num(math.sqrt(float((err**2).mean()))),
        "MAPE": _num(np.abs(err[nz] / t[nz]).mean()) if nz.any() else None,
        "SMAPE": _num((2 * np.abs(err[good]) / denom[good]).mean()) if good.any() else None,
    }


# ------------------------------------------------------------- verdict


def noise(metric: str, value: float, n: int, n_min_class: int | None = None) -> float:
    """Half-width (about 95%) the metric may move by chance on ``n`` rows.

    A proportion uses its binomial error; for ranking metrics the smaller class
    sets the effective size. Error metrics use ``1.96 / sqrt(n)`` of their size.
    """
    if n <= 0:
        return float("inf")
    if metric in _PROPORTIONS:
        eff = n
        if metric != "Accuracy" and n_min_class is not None:
            eff = max(1, min(n, 2 * n_min_class))
        m = min(0.99, max(0.01, value))
        return 1.96 * math.sqrt(m * (1 - m) / eff)
    if metric == "R2":
        return 1.96 / math.sqrt(n)
    return 1.96 / math.sqrt(n) * abs(value)


def verdict(
    metric: str | None,
    original: float | None,
    new: float | None,
    n: int,
    *,
    n_min_class: int | None = None,
    needed: int | None = None,
) -> dict[str, Any]:
    """``{status, metric, original, new, threshold, margin_pct, noise, rows}``.

    ``status``: ``better`` / ``as_good`` / ``worse`` / ``unclear``. The model is
    ``worse`` when the new value is more than ``max(5% of the original, the
    chance noise on n rows)`` on the bad side of the original; ``threshold`` is
    that boundary. ``unclear`` when there is nothing to compare or the file is
    below ``needed`` rows.
    """
    base: dict[str, Any] = {
        "metric": metric,
        "original": original,
        "new": new,
        "rows": n,
        "margin_pct": MARGIN * 100,
        "needed": needed,
        "threshold": None,
        "noise": None,
    }
    if metric is None or original is None or new is None:
        return {**base, "status": "unclear", "reason": "no_comparable_metric"}
    z = noise(metric, new, n, n_min_class)
    allowed = max(MARGIN * abs(original), z)
    higher = higher_is_better(metric)
    threshold = original - allowed if higher else original + allowed
    base.update(threshold=_num(threshold), noise=_num(z))
    if needed is not None and (n < needed):
        return {**base, "status": "unclear", "reason": "too_few_rows"}
    if higher:
        status = "worse" if new < threshold else ("better" if new > original + allowed else "as_good")
    else:
        status = "worse" if new > threshold else ("better" if new < original - allowed else "as_good")
    return {**base, "status": status, "reason": None}


def compare(
    new: dict[str, float | None],
    original: dict[str, Any] | None,
    order: list[str],
    primary: str | None,
) -> list[dict[str, Any]]:
    """One row per metric: the original holdout value next to the one on the new data."""
    rows = []
    for name in order:
        n = new.get(name)
        o = original_value(original, name)
        if n is None and o is None:
            continue
        rows.append(
            {
                "name": name,
                "original": o,
                "new": n,
                "delta": _num(n - o) if n is not None and o is not None else None,
                "higher_is_better": higher_is_better(name),
                "primary": name == primary,
            }
        )
    return rows


# ------------------------------------------------------------ business


def business_view(
    is_positive: Any,
    score: Any,
    *,
    positive_class: str,
    threshold: float,
    source: str,
    values: dict[str, Any] | None = None,
    currency: str | None = None,
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What the action rule would have done on these rows, and what it was worth.

    ``is_positive`` says who really was the class acted on; ``score`` is the
    model's probability of it. Counts are exact on the file; money applies the
    saved decision's per-case values to those counts (``values`` is the stored
    ``TrialDecision.values``); ``summary`` is the holdout summary saved with it.
    """
    pos = np.asarray(is_positive, dtype=bool)
    s = np.nan_to_num(np.asarray(score, dtype=float), nan=0.0, posinf=1.0, neginf=0.0)
    n = int(len(pos))
    hit = s >= threshold
    tp, fp = int((hit & pos).sum()), int((hit & ~pos).sum())
    fn, tn = int((~hit & pos).sum()), int((~hit & ~pos).sum())
    acted = tp + fp
    n_pos = tp + fn
    out: dict[str, Any] = {
        "available": True,
        "source": source,
        "positive_class": positive_class,
        "threshold": threshold,
        "rows": n,
        "acted": acted,
        "acted_share": acted / n if n else None,
        "right": tp,
        "wrong": fp,
        "right_share": tp / acted if acted else None,
        "real_positives": n_pos,
        "caught": tp,
        "missed": fn,
        "caught_share": tp / n_pos if n_pos else None,
        "original": None,
        "money": None,
    }
    if summary:
        c = summary.get("of_100_contacted_real")
        r = summary.get("of_100_real_reached")
        out["original"] = {
            "acted_share": _num(summary.get("share")),
            "right_share": _num(c / 100.0) if isinstance(c, (int, float)) else None,
            "caught_share": _num(r / 100.0) if isinstance(r, (int, float)) else None,
        }
    if values:
        out["money"] = _money(values, currency, summary, n, tp, fp, fn, tn)
    return out


def _money(
    values: dict[str, Any],
    currency: str | None,
    summary: dict[str, Any] | None,
    n: int,
    tp: int,
    fp: int,
    fn: int,
    tn: int,
) -> dict[str, Any] | None:
    """Net value of the rule on the file (exact counts x the per-case values)."""

    def g(key: str, default: float = 0.0) -> float:
        x = values.get(key, default)
        return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else default

    value, cost, miss, tn_value = g("value"), g("act_cost"), g("miss_cost"), g("tn_value")
    success = g("success_pct", 100.0) / 100.0
    net = tp * (success * value - cost) - fp * cost - fn * miss + tn * tn_value
    nothing = -(tp + fn) * miss + (fp + tn) * tn_value
    cases = g("cases")
    expected = None
    if summary and cases > 0 and isinstance(summary.get("net"), (int, float)):
        expected = float(summary["net"]) / cases * n
    return {
        "currency": currency,
        "net": _num(net),
        "nothing": _num(nothing),
        "expected": _num(expected) if expected is not None else None,
    }
