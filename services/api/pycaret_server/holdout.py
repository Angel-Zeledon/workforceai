"""Score a deployed model against a file of real outcomes (holdout evaluation)."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError

MAX_ROWS = 50_000
MAX_BYTES = 10 * 1024 * 1024
MAX_CLASSES = 12
MAX_DISTINCT_CLASSES = 100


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
    t = pd.Series([_label(v) for v in y_true])
    p = pd.Series([_label(v) for v in y_pred])
    n = len(t)
    classes = sorted(set(t) | set(p))
    if len(classes) > MAX_DISTINCT_CLASSES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "evaluation_too_many_classes",
            f"the result column has more than {MAX_DISTINCT_CLASSES} different values",
            max=MAX_DISTINCT_CLASSES,
        )
    index = {c: i for i, c in enumerate(classes)}
    ti = t.map(index).to_numpy()
    pi = p.map(index).to_numpy()
    k = len(classes)
    cmat = np.bincount(ti * k + pi, minlength=k * k).reshape(k, k)
    tp = np.diag(cmat).astype(float)
    support = cmat.sum(axis=1).astype(float)
    predicted = cmat.sum(axis=0).astype(float)
    prec = np.divide(tp, predicted, out=np.zeros(k), where=predicted > 0)
    rec = np.divide(tp, support, out=np.zeros(k), where=support > 0)
    denom = prec + rec
    f1 = np.divide(2 * prec * rec, denom, out=np.zeros(k), where=denom > 0)
    seen = support > 0
    per = {
        c: {
            "precision": _num(float(prec[i])),
            "recall": _num(float(rec[i])),
            "f1": _num(float(f1[i])),
            "support": int(support[i]),
        }
        for c, i in index.items()
    }
    majority = float(support.max()) / n
    metrics = {
        "accuracy": _num(float(tp.sum()) / n),
        "balanced_accuracy": _num(float(rec[seen].mean())) if seen.any() else None,
        "macro_f1": _num(float(f1[seen].mean())) if seen.any() else None,
        "baseline_accuracy": _num(majority),
    }
    top = [c for c, _ in Counter(t).most_common(MAX_CLASSES)]
    sel = [index[c] for c in top]
    details = {
        "classes": top,
        "confusion": [[int(cmat[a, b]) for b in sel] for a in sel],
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
