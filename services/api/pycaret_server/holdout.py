"""Score a deployed model against a file of real outcomes (holdout evaluation)."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

MAX_ROWS = 50_000
MAX_BYTES = 10 * 1024 * 1024
MAX_CLASSES = 12


def infer_task(task: str | None, y: pd.Series) -> str:
    if task in ("classification", "regression"):
        return task
    numeric = pd.api.types.is_numeric_dtype(y) and not pd.api.types.is_bool_dtype(y)
    return "regression" if numeric and y.nunique() > 20 else "classification"


def _label(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (np.integer, np.floating, np.bool_)):
        v = v.item()
        if isinstance(v, float) and v.is_integer():
            v = int(v)
    return str(v)


def _num(x: float) -> float | None:
    return round(float(x), 6) if x is not None and math.isfinite(float(x)) else None


def classification_metrics(y_true: pd.Series, y_pred: pd.Series) -> tuple[dict, dict]:
    t = [_label(v) for v in y_true]
    p = [_label(v) for v in y_pred]
    n = len(t)
    classes = sorted(set(t) | set(p))
    correct = sum(a == b for a, b in zip(t, p, strict=True))
    per = {}
    recalls, f1s = [], []
    for c in classes:
        tp = sum(a == c and b == c for a, b in zip(t, p, strict=True))
        fp = sum(a != c and b == c for a, b in zip(t, p, strict=True))
        fn = sum(a == c and b != c for a, b in zip(t, p, strict=True))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[c] = {"precision": _num(prec), "recall": _num(rec), "f1": _num(f1), "support": tp + fn}
        if tp + fn:
            recalls.append(rec)
            f1s.append(f1)
    majority = Counter(t).most_common(1)[0][1] / n
    metrics = {
        "accuracy": _num(correct / n),
        "balanced_accuracy": _num(sum(recalls) / len(recalls)) if recalls else None,
        "macro_f1": _num(sum(f1s) / len(f1s)) if f1s else None,
        "baseline_accuracy": _num(majority),
    }
    top = [c for c, _ in Counter(t).most_common(MAX_CLASSES)]
    cm = Counter((a, b) for a, b in zip(t, p, strict=True) if a in top and b in top)
    details = {
        "classes": top,
        "confusion": [[cm.get((a, b), 0) for b in top] for a in top],
        "per_class": {c: per[c] for c in top},
    }
    return metrics, details


def regression_metrics(y_true: pd.Series, y_pred: pd.Series) -> tuple[dict, dict]:
    t = pd.to_numeric(y_true, errors="coerce").to_numpy(dtype=float)
    p = pd.to_numeric(y_pred, errors="coerce").to_numpy(dtype=float)
    ok = np.isfinite(t) & np.isfinite(p)
    t, p = t[ok], p[ok]
    err = p - t
    mae = float(np.abs(err).mean())
    rmse = float(np.sqrt((err**2).mean()))
    ss_tot = float(((t - t.mean()) ** 2).sum())
    r2 = 1 - float((err**2).sum()) / ss_tot if ss_tot > 0 else None
    nz = t != 0
    mape = float(np.abs(err[nz] / t[nz]).mean()) if nz.any() else None
    baseline = float(np.abs(t - t.mean()).mean())
    metrics = {
        "mae": _num(mae),
        "rmse": _num(rmse),
        "r2": _num(r2) if r2 is not None else None,
        "mape": _num(mape) if mape is not None else None,
        "baseline_mae": _num(baseline),
    }
    return metrics, {"scored_rows": int(ok.sum())}


def verdict(task: str, metrics: dict) -> str:
    """A plain-words reading: better, about equal or worse than guessing."""
    if task == "classification":
        acc, base = metrics.get("accuracy"), metrics.get("baseline_accuracy")
        if acc is None or base is None:
            return "unknown"
        return "better" if acc > base + 0.02 else ("worse" if acc < base - 0.02 else "similar")
    mae, base = metrics.get("mae"), metrics.get("baseline_mae")
    if mae is None or base is None or base == 0:
        return "unknown"
    return "better" if mae < base * 0.95 else ("worse" if mae > base * 1.05 else "similar")
