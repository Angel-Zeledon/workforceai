"""Warnings on a trained model whose result should not be taken at face value.

Training can "succeed" and still say nothing: every prediction the same, a
perfect score because a column contains the answer, a single cluster, a
forecast outside anything the series ever did. Each check returns a *note*
(``{"code", "params"}``, strings in ``errors:notes.*``) that the worker stores
with the trial, next to the repairs the preflight made, so the leaderboard and
the trial page can show it. A check never fails a trial: anything odd inside a
check is swallowed.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

_log = logging.getLogger(__name__)

#: Fewer rows than this and any score is a rough guess.
FEW_ROWS = 50
#: A relative error this large only happens by dividing by (almost) zero.
_ABSURD = 1e6
#: A cross-validated score this good is usually a column that gives the answer away.
_PERFECT = 0.9999
#: Single-feature agreement with the target that makes a column the suspect.
_LEAK_CORR = 0.995
MAX_ROWS = 2000

Note = dict[str, Any]


def _note(code: str, **params: Any) -> Note:
    return {"code": code, "params": params}


def _num(metrics: dict[str, Any], key: str) -> float | None:
    v = metrics.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def drop_absurd_metrics(metrics: dict[str, Any]) -> tuple[dict[str, Any], list[Note]]:
    """Leave out relative errors that divided by (almost) zero, naming them."""
    bad = [
        k
        for k in ("MAPE", "SMAPE", "RMSLE", "MASE", "RMSSE")
        if (v := _num(metrics, k)) is not None and abs(v) > _ABSURD
    ]
    if not bad:
        return metrics, []
    kept = {k: v for k, v in metrics.items() if k not in bad}
    return kept, [_note("result_metric_meaningless", metrics=", ".join(bad))]


def _run(check: Callable[[], list[Note]]) -> list[Note]:
    try:
        return check()
    except Exception:  # noqa: BLE001 - a check never fails a trial
        _log.warning("result check failed", exc_info=True)
        return []


def result_notes(
    exp: Any, model: Any, task: str, metrics: dict[str, Any], *, is_baseline: bool = False
) -> list[Note]:
    """Every warning that applies to a trained trial."""
    if is_baseline:
        return []
    if task in ("classification", "regression"):
        return _run(lambda: _supervised(exp, model, task, metrics))
    if task == "clustering":
        return _run(lambda: _clusters(exp, model))
    if task == "anomaly":
        return _run(lambda: _anomalies(exp, model))
    if task == "time_series":
        return _run(lambda: _forecast(exp, model))
    return []


# -------------------------------------------------------------- supervised


def _supervised(exp: Any, model: Any, task: str, metrics: dict[str, Any]) -> list[Note]:
    notes: list[Note] = []
    X, y = exp.X_train, exp.y_train  # noqa: N806
    n = len(exp.X)
    if n < FEW_ROWS:
        notes.append(_note("result_few_rows", rows=n))
    sample = X.head(MAX_ROWS)
    pred = pd.Series(list(model.predict(sample)))
    dummy = _is_dummy(model)
    if not dummy and len(pred) > 5 and pred.nunique(dropna=False) == 1:
        notes.append(_note("result_constant_predictions"))
    score = _num(metrics, "Accuracy" if task == "classification" else "R2")
    if score is not None and score >= _PERFECT:
        suspects = leak_suspects(X.head(MAX_ROWS), y.head(MAX_ROWS), task)
        if suspects:
            notes.append(_note("result_perfect_score_column", columns=", ".join(suspects[:3])))
        else:
            notes.append(_note("result_perfect_score"))
    if not dummy and score is not None and task == "regression" and score < 0:
        notes.append(_note("result_worse_than_average", r2=round(score, 3)))
    if not dummy and score is not None and task == "classification":
        share = float(pd.Series(exp.y).value_counts(normalize=True).iloc[0])
        if score <= share + 0.005:
            notes.append(
                _note(
                    "result_not_better_than_guess",
                    accuracy=f"{score:.0%}",
                    share=f"{share:.0%}",
                )
            )
    return notes


def _is_dummy(model: Any) -> bool:
    last = model.steps[-1][1] if hasattr(model, "steps") else model
    return type(last).__name__.startswith("Dummy")


def leak_suspects(X: pd.DataFrame, y: pd.Series, task: str) -> list[str]:  # noqa: N803
    """Columns that, alone, give the target away."""
    if len(X) < 10:
        return []
    out: list[str] = []
    codes = pd.Series(pd.factorize(y)[0] if task == "classification" else y.to_numpy())
    for c in X.columns:
        s = X[c].reset_index(drop=True)
        if pd.api.types.is_bool_dtype(s):
            s = s.astype(int)
        if task == "classification":
            # A column determines the class when no value of it has two classes.
            ok = s.notna()
            uniq = s[ok].nunique()
            if uniq < 2 or uniq > max(20, 0.2 * ok.sum()):
                if not pd.api.types.is_numeric_dtype(s):
                    continue
                order = s[ok].argsort()
                changes = int((codes[ok].iloc[order].diff().fillna(0) != 0).sum())
                if uniq >= 2 and changes == codes[ok].nunique() - 1:
                    out.append(str(c))
                continue
            if codes[ok].groupby(s[ok].astype(str)).nunique().max() == 1:
                out.append(str(c))
        elif pd.api.types.is_numeric_dtype(s):
            r = abs(s.astype(float).corr(codes.astype(float)))
            if math.isfinite(r) and r >= _LEAK_CORR:
                out.append(str(c))
    return out


# ------------------------------------------------------------ unsupervised


def _labels(exp: Any, model: Any) -> pd.Series:
    fitted = model.steps[-1][1] if hasattr(model, "steps") else model
    labels = getattr(fitted, "labels_", None)
    if labels is None or len(labels) != len(exp.X):
        labels = model.predict(exp.X.head(MAX_ROWS))
    return pd.Series(np.asarray(labels).ravel())


def _clusters(exp: Any, model: Any) -> list[Note]:
    labels = _labels(exp, model)
    n = len(labels)
    notes: list[Note] = []
    if n < FEW_ROWS:
        notes.append(_note("result_few_rows", rows=n))
    noise = float((labels == -1).mean())
    sizes = labels[labels != -1].value_counts()
    if len(sizes) == 0:
        notes.append(_note("result_all_noise"))
    elif len(sizes) == 1:
        notes.append(
            _note("result_single_cluster")
            if noise == 0
            else _note("result_single_cluster_noise", noise=f"{noise:.0%}")
        )
    elif len(sizes) >= max(3, 0.5 * n):
        notes.append(_note("result_too_many_clusters", clusters=int(len(sizes)), rows=n))
    elif noise > 0.5:
        notes.append(_note("result_mostly_noise", noise=f"{noise:.0%}"))
    elif sizes.iloc[0] / n > 0.95:
        notes.append(_note("result_one_big_cluster", share=f"{sizes.iloc[0] / n:.0%}"))
    if not notes or notes[0]["code"] == "result_few_rows":
        distinct = len(exp.X.drop_duplicates())
        if distinct <= len(sizes) and distinct < n:
            notes.append(_note("result_few_distinct_rows", distinct=distinct, rows=n))
    return notes


def _anomalies(exp: Any, model: Any) -> list[Note]:
    labels = _labels(exp, model)
    n = len(labels)
    notes: list[Note] = []
    if n < FEW_ROWS:
        notes.append(_note("result_few_rows", rows=n))
    rate = float((labels == 1).mean())
    if rate == 0:
        notes.append(_note("result_no_anomalies"))
    elif rate > 0.5:
        notes.append(_note("result_too_many_anomalies", share=f"{rate:.0%}"))
    return notes


# ------------------------------------------------------------- time series


def _forecast(exp: Any, model: Any) -> list[Note]:
    y = pd.to_numeric(pd.Series(np.asarray(exp.y, dtype=float)), errors="coerce").dropna()
    notes: list[Note] = []
    if len(y) < 24:
        notes.append(_note("result_short_series", rows=len(y)))
    x_test = getattr(exp, "X_test", None)
    fh = exp._fit_state["fh"]  # noqa: SLF001
    pred = model.predict(fh=fh) if x_test is None else model.predict(fh=fh, X=x_test)
    values = np.asarray(pred, dtype=float).ravel()
    if not np.isfinite(values).all():
        notes.append(_note("result_forecast_not_finite"))
        return notes
    if len(y) and y.nunique() == 1:
        notes.append(_note("result_constant_series"))
        return notes
    span = float(y.max() - y.min())
    if span > 0 and float(np.abs(values - y.mean()).max()) > 10 * span:
        notes.append(_note("result_forecast_extreme"))
    return notes
