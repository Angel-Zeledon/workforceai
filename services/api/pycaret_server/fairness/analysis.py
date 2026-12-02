"""Fairness analysis of one fitted pipeline on its holdout.

The holdout is the same split the run used (``model_report.facts._split``); the
protected column does not have to be a model input. Warnings and mitigations are
returned as ``{"kind", "params"}`` so the web and the PDF word them themselves.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.fairness import metrics as M
from pycaret_server.fairness import proxies as P

MAX_ATTRIBUTES = 5
SENSITIVE_WORDS = (
    "sex",
    "sexo",
    "gender",
    "genero",
    "age",
    "edad",
    "race",
    "raza",
    "ethnic",
    "etnia",
    "religion",
    "nationality",
    "nacionalidad",
    "country",
    "pais",
    "region",
    "marital",
    "civil",
    "disab",
    "discapacidad",
    "zip",
    "postal",
    "nationality",
)


def looks_sensitive(name: str) -> bool:
    low = str(name).lower()
    return any(w in low for w in SENSITIVE_WORDS)


def default_positive(classes: list[str], y: pd.Series) -> str:
    """Last class of a two-class target, else the rarest class."""
    if len(classes) == 2:
        return classes[-1]
    counts = y.astype(str).value_counts()
    return min(classes, key=lambda c: int(counts.get(c, 0)))


def candidates(df: pd.DataFrame, target: str) -> list[dict[str, Any]]:
    """Columns that can be protected attributes, sensitive-looking ones first."""
    out = []
    for c in df.columns:
        if c == target:
            continue
        s = df[c]
        n_unique = int(s.nunique(dropna=True))
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        if n_unique < 2 or (not numeric and n_unique > 50):
            continue
        out.append(
            {
                "column": str(c),
                "kind": "numeric" if numeric else "categorical",
                "n_unique": n_unique,
                "suggested": looks_sensitive(c),
                "is_age": numeric and M.looks_like_age(c),
            }
        )
    out.sort(key=lambda r: (not r["suggested"], r["column"]))
    return out[:200]


def _warnings(
    groups: list[dict[str, Any]],
    disparities: dict[str, Any],
    proxies: list[dict[str, Any]],
    is_input: bool,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    small = [g["value"] for g in groups if g["small"]]
    if small:
        out.append({"kind": "small_groups", "params": {"groups": small, "min_rows": M.MIN_GROUP_ROWS}})
    limited = [g["value"] for g in groups if g["limited"]]
    if limited:
        out.append(
            {"kind": "limited_groups", "params": {"groups": limited, "rows": M.LIMITED_GROUP_ROWS}}
        )
    if sum(1 for g in groups if not g["small"]) < 2:
        out.append({"kind": "no_comparison", "params": {"min_rows": M.MIN_GROUP_ROWS}})
    if is_input:
        out.append({"kind": "protected_is_input", "params": {}})
    if proxies:
        out.append({"kind": "proxies", "params": {"columns": [p["column"] for p in proxies]}})
    return out


def _mitigations(
    overall: str,
    warnings: list[dict[str, Any]],
    proxies: list[dict[str, Any]],
    is_input: bool,
    what_if: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    kinds = {w["kind"] for w in warnings}
    out: list[dict[str, Any]] = []
    if proxies:
        out.append({"kind": "remove_proxies", "params": {"columns": [p["column"] for p in proxies[:5]]}})
    if is_input and overall in ("review", "risk"):
        out.append({"kind": "remove_protected_input", "params": {}})
    if what_if is not None and overall in ("review", "risk"):
        out.append({"kind": "per_group_thresholds", "params": {"legal_warning": True}})
    if kinds & {"small_groups", "limited_groups", "no_comparison"}:
        out.append({"kind": "collect_more_data", "params": {}})
    if overall in ("review", "risk"):
        out.append({"kind": "check_labels", "params": {}})
        out.append({"kind": "human_review", "params": {}})
    return out


def _importance_map(explain: dict[str, Any] | None) -> dict[str, float]:
    rows = (explain or {}).get("importance") or []
    vals = {str(r["column"]): float(r["mean"]) for r in rows if "column" in r and r.get("mean")}
    total = sum(v for v in vals.values() if v > 0)
    return {k: v / total for k, v in vals.items() if v > 0} if total > 0 else {}


def analyze(
    pipeline: Any,
    df: pd.DataFrame,
    target: str,
    task: str,
    snap: dict[str, Any],
    columns: list[dict[str, Any]],
    *,
    positive_class: str | None = None,
    inputs: set[str],
    explain: dict[str, Any] | None = None,
    holdout: tuple[pd.DataFrame, pd.Series] | None = None,
    total_rows: int | None = None,
) -> dict[str, Any]:
    """The stored shape of one analysis: one block per protected attribute."""
    from pycaret_server.api.runs import _same_label_space
    from pycaret_server.model_report.facts import _split

    X_test, y_test = holdout if holdout is not None else _split(df, target, task, snap)
    preds = np.asarray(pipeline.predict(X_test))
    importance = _importance_map(explain)
    result: dict[str, Any] = {
        "version": 1,
        "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "task": task,
        "target": target,
        "rows_scored": int(len(X_test)),
        "min_group_rows": M.MIN_GROUP_ROWS,
        "thresholds": {k: dict(v) for k, v in M.THRESHOLDS.items()},
        "positive_class": None,
        "attributes": [],
    }
    y_pos = pred_pos = correct = proba_pos = None
    classes: list[str] = []
    if task == "classification":
        truth, pred = _same_label_space(df[target], y_test, preds)
        classes = sorted(set(truth.unique()) | set(pd.unique(pred)))
        known = [str(c) for c in np.unique(df[target].dropna())]
        classes = known or classes
        positive = positive_class if positive_class in classes else default_positive(classes, df[target])
        result["positive_class"] = positive
        result["classes"] = classes
        truth_s, pred_s = truth.to_numpy(dtype=object), np.asarray(pred, dtype=object)
        y_pos = np.asarray(truth_s == positive, dtype=bool)
        pred_pos = np.asarray(pred_s == positive, dtype=bool)
        correct = np.asarray(truth_s == pred_s, dtype=bool)
        if len(classes) == 2 and hasattr(pipeline, "predict_proba"):
            try:
                proba = np.asarray(pipeline.predict_proba(X_test), dtype=float)
                names = [str(c) for c in getattr(pipeline, "classes_", classes)]
                if not set(classes) <= set(names) and len(names) == len(classes):
                    names = classes
                if proba.ndim == 2 and proba.shape[1] == len(names) and positive in names:
                    proba_pos = proba[:, names.index(positive)]
            except Exception:  # noqa: BLE001 - what-if is optional
                proba_pos = None
        truth_num = None
    else:
        truth_num = np.asarray(y_test, dtype=float)
        pred_num = np.asarray(preds, dtype=float)
    for spec in columns[:MAX_ATTRIBUTES]:
        col = spec["column"]
        labels, info = M.assign_groups(X_test[col], col, spec.get("bins"))
        labels_arr = labels.to_numpy(dtype=object)
        if task == "classification":
            groups = M.classification_groups(labels_arr, y_pos, pred_pos, correct)
            disp = M.classification_disparities(groups)
            what_if = None
            if proba_pos is not None and sum(1 for g in groups if not g["small"]) >= 2:
                what_if = M.per_group_threshold_whatif(labels_arr, y_pos, proba_pos, pred_pos)
        else:
            groups = M.regression_groups(labels_arr, truth_num, pred_num)
            overall_mae = float(np.abs(pred_num - truth_num).mean()) if len(truth_num) else None
            disp = M.regression_disparities(groups, overall_mae)
            what_if = None
        feats = P.scan(
            X_test,
            labels,
            {col},
            importance,
        )
        is_input = col in inputs
        overall = M.overall_verdict(disp)
        warns = _warnings(groups, disp, feats, is_input)
        result["attributes"].append(
            {
                "column": col,
                "grouping": info,
                "is_model_input": is_input,
                "groups": groups,
                "disparities": disp,
                "overall": overall,
                "warnings": warns,
                "proxies": feats,
                "what_if": what_if,
                "mitigations": _mitigations(overall, warns, feats, is_input, what_if),
            }
        )
    if total_rows is not None:
        result["rows_total"] = int(total_rows)
    return result
