"""Error analysis: where (for which kinds of rows) does the model fail most?

The model scores its holdout. A row is an *error* when the predicted class differs from the
real one (classification) or the absolute error is above a threshold (regression; default the
75th percentile of the absolute errors, so the worst quarter). A shallow decision tree then
learns the error flag from the raw inputs: each leaf is a cohort described by a few readable
conditions, with its size, error rate and share of all errors. Categories are coded in order
of their own error rate (for a yes/no target that ordering contains the best split of the
levels), so a split reads as ``region in {north, east}``. Missing numbers are handled by the
tree itself and shown as ``(or missing)`` on the side they go to.

The heatmap is the error rate over one or two inputs (numbers in up to 8 quantile bins,
categories as their 7 most frequent levels plus ``(other)``, and ``(missing)``).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pycaret_server.xai.shapley import Budget, ExplainError

MAX_LEVELS = 30
HEAT_BINS = 8
HEAT_LEVELS = 7
MAX_SET_VALUES = 12


def _errors(md: Any, budget: Budget, error_threshold: float | None) -> tuple[np.ndarray, dict]:
    from pycaret_server.xai.context import predict_labels

    vals = md.values()
    budget.spend(len(vals))
    preds = predict_labels(md.ctx, vals)
    y = list(md.y)
    if md.task == "classification":
        err = np.array([str(p) != str(a) for p, a in zip(preds, y, strict=True)], dtype=bool)
        return err, {"kind": "misclassified"}
    p = np.array([float(v) if v is not None else np.nan for v in preds], dtype=float)
    a = np.array([float(v) if v is not None else np.nan for v in y], dtype=float)
    abs_err = np.abs(p - a)
    ok = np.isfinite(abs_err)
    if not ok.any():
        raise ExplainError("rai_no_labelled_rows", "the holdout has no rows with a real value")
    if error_threshold is None:
        thr = float(np.quantile(abs_err[ok], 0.75))
        source = "p75"
    else:
        thr = float(error_threshold)
        source = "given"
    err = np.where(ok, abs_err > thr, False)
    return err, {"kind": "abs_error_above", "threshold": round(thr, 6), "source": source}


def _encode(md: Any, err: np.ndarray, features: list[str]) -> tuple[np.ndarray, dict[str, Any]]:
    """Float matrix for the tree; ``info[feature]`` says how to read a threshold back."""
    import pandas as pd

    cols = []
    info: dict[str, Any] = {}
    for f in features:
        s = md.X[f]
        prof = md.ctx.profiles.get(f, {})
        if prof.get("kind") == "number" and not pd.api.types.is_bool_dtype(s):
            cols.append(pd.to_numeric(s, errors="coerce").to_numpy(dtype=float))
            info[f] = {"kind": "number"}
            continue
        text = s.astype(object).where(s.notna(), None)
        levels = [str(v) for v in text.dropna()]
        counts: dict[str, list[int]] = {}
        for v, e in zip(text, err, strict=True):
            if v is None:
                continue
            c = counts.setdefault(str(v), [0, 0])
            c[0] += 1
            c[1] += int(e)
        top = sorted(counts, key=lambda k: (-counts[k][0], k))[:MAX_LEVELS]
        other = len(set(levels)) > len(top)
        keyed = {k: counts[k] for k in top}
        if other:
            rest = [counts[k] for k in counts if k not in keyed]
            keyed["(other)"] = [sum(r[0] for r in rest), sum(r[1] for r in rest)]
        order = sorted(keyed, key=lambda k: (keyed[k][1] / max(1, keyed[k][0]), k))
        code = {k: i for i, k in enumerate(order)}
        col = np.array(
            [
                np.nan if v is None else float(code.get(str(v), code.get("(other)", np.nan)))
                for v in text
            ],
            dtype=float,
        )
        cols.append(col)
        info[f] = {"kind": "choice", "order": order}
    for f, col in zip(features, cols, strict=True):
        info[f]["has_missing"] = bool(np.isnan(col).any())
    return np.column_stack(cols) if cols else np.zeros((len(err), 0)), info


def _condition(
    info: dict[str, Any], feature: str, thr: float, left: bool, missing_left: bool
) -> dict[str, Any]:
    missing = bool(info.get("has_missing")) and missing_left == left
    if info["kind"] == "number":
        return {
            "feature": feature,
            "op": "le" if left else "gt",
            "value": round(float(thr), 6),
            "missing": bool(missing),
        }
    order = info["order"]
    cut = int(math.floor(thr))
    chosen = order[: cut + 1] if left else order[cut + 1 :]
    return {
        "feature": feature,
        "op": "in",
        "values": chosen[:MAX_SET_VALUES],
        "more": max(0, len(chosen) - MAX_SET_VALUES),
        "missing": bool(missing),
    }


def condition_text(c: dict[str, Any], lang: str = "en") -> str:
    """One condition in plain words (used by the scorecard)."""
    miss = (" (or missing)" if lang == "en" else " (o vacío)") if c.get("missing") else ""
    if c["op"] in ("le", "gt"):
        sym = "<=" if c["op"] == "le" else ">"
        return f"{c['feature']} {sym} {c['value']:g}{miss}"
    vals = ", ".join(str(v) for v in c.get("values", []))
    more = c.get("more") or 0
    if more:
        vals += f" +{more}"
    word = "in" if lang == "en" else "en"
    return f"{c['feature']} {word} {{{vals}}}{miss}"


def _bins(md: Any, feature: str) -> tuple[list[str], np.ndarray]:
    import pandas as pd

    s = md.X[feature]
    prof = md.ctx.profiles.get(feature, {})
    if prof.get("kind") == "number" and not pd.api.types.is_bool_dtype(s):
        v = pd.to_numeric(s, errors="coerce").to_numpy(dtype=float)
        ok = np.isfinite(v)
        edges = (
            np.unique(np.quantile(v[ok], np.linspace(0, 1, HEAT_BINS + 1)))
            if ok.any()
            else np.array([])
        )
        if len(edges) < 2:
            labels = [f"{edges[0]:g}"] if len(edges) else []
            idx = np.where(ok, 0, -1)
        else:
            labels = [f"{edges[i]:.4g} - {edges[i + 1]:.4g}" for i in range(len(edges) - 1)]
            idx = np.clip(np.searchsorted(edges, v, side="right") - 1, 0, len(edges) - 2)
            idx = np.where(ok, idx, -1)
        if (~ok).any():
            labels.append("(missing)")
            idx = np.where(ok, idx, len(labels) - 1)
        return labels, idx.astype(int)
    text = [
        None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
        for v in s.astype(object)
    ]
    counts: dict[str, int] = {}
    for v in text:
        if v is not None:
            counts[v] = counts.get(v, 0) + 1
    top = sorted(counts, key=lambda k: (-counts[k], k))[:HEAT_LEVELS]
    labels = list(top)
    has_other = len(counts) > len(top)
    if has_other:
        labels.append("(other)")
    if any(v is None for v in text):
        labels.append("(missing)")
    pos = {k: i for i, k in enumerate(labels)}
    idx = np.array(
        [pos["(missing)"] if v is None else pos.get(v, pos.get("(other)", -1)) for v in text],
        dtype=int,
    )
    return labels, idx


def heatmap(md: Any, err: np.ndarray, x: str, y: str | None) -> dict[str, Any]:
    for f in [x] + ([y] if y else []):
        if f not in md.features:
            raise ExplainError(
                "explain_unknown_feature",
                f"{str(f)[:200]!r} is not an input of this model",
                feature=str(f)[:200],
            )
    xl, xi = _bins(md, x)
    yl, yi = _bins(md, y) if y else (["(all)"], np.zeros(len(err), dtype=int))
    cells = []
    for a in range(len(xl)):
        for b in range(len(yl)):
            m = (xi == a) & (yi == b)
            n = int(m.sum())
            e = int(err[m].sum())
            cells.append(
                {"x": a, "y": b, "n": n, "errors": e, "error_rate": round(e / n, 6) if n else None}
            )
    return {"x": x, "y": y, "x_bins": xl, "y_bins": yl, "cells": cells}


def analyze(
    md: Any,
    *,
    budget: Budget,
    max_depth: int = 3,
    min_leaf_rows: int | None = None,
    features: list[str] | None = None,
    error_threshold: float | None = None,
    heat_x: str | None = None,
    heat_y: str | None = None,
) -> dict[str, Any]:
    """Tree of error cohorts (+ optional heatmap) over the model's holdout."""
    from sklearn.tree import DecisionTreeClassifier

    feats = [f for f in (features or md.features) if f in md.features]
    if features and len(feats) != len(features):
        bad = next(f for f in features if f not in md.features)
        raise ExplainError(
            "explain_unknown_feature",
            f"{str(bad)[:200]!r} is not an input of this model",
            feature=str(bad)[:200],
        )
    feats = [f for f in feats if md.ctx.profiles.get(f, {}).get("blocked") != "id"]
    n = len(md.X)
    if n < 20:
        raise ExplainError(
            "rai_too_few_rows", "the holdout is too small for an error analysis", rows=n, needed=20
        )
    err, definition = _errors(md, budget, error_threshold)
    total_err = int(err.sum())
    out: dict[str, Any] = {
        "task": md.task,
        "rows": n,
        "errors": total_err,
        "error_rate": round(total_err / n, 6),
        "error_definition": definition,
        "features": feats,
        "nodes": [],
        "cohorts": [],
    }
    leaf = int(min_leaf_rows) if min_leaf_rows else max(20, int(0.02 * n))
    leaf = max(5, min(leaf, n // 2))
    depth = max(1, min(4, int(max_depth)))
    if feats and 0 < total_err < n:
        X, info = _encode(md, err, feats)
        tree = DecisionTreeClassifier(max_depth=depth, min_samples_leaf=leaf, random_state=0)
        tree.fit(X, err.astype(int))
        t = tree.tree_
        path = tree.decision_path(X).tocsc()
        node_n = np.asarray(path.sum(axis=0)).ravel()
        node_e = np.asarray(path.T @ err.astype(float)).ravel()
        missing_left = getattr(t, "missing_go_to_left", np.ones(t.node_count, dtype=bool))
        conds: dict[int, list[dict[str, Any]]] = {0: []}
        parent: dict[int, int | None] = {0: None}
        depth_of = {0: 0}
        stack = [0]
        nodes = []
        while stack:
            i = stack.pop()
            is_leaf = t.children_left[i] == t.children_right[i]
            ni, ei = int(node_n[i]), int(node_e[i])
            nodes.append(
                {
                    "id": i,
                    "parent": parent[i],
                    "depth": depth_of[i],
                    "condition": conds[i][-1] if conds[i] else None,
                    "n": ni,
                    "errors": ei,
                    "error_rate": round(ei / ni, 6) if ni else 0.0,
                    "coverage": round(ei / total_err, 6) if total_err else 0.0,
                    "leaf": bool(is_leaf),
                }
            )
            if is_leaf:
                continue
            f = feats[int(t.feature[i])]
            thr = float(t.threshold[i])
            ml = bool(missing_left[i])
            for child, left in ((int(t.children_right[i]), False), (int(t.children_left[i]), True)):
                conds[child] = [*conds[i], _condition(info[f], f, thr, left, ml)]
                parent[child] = i
                depth_of[child] = depth_of[i] + 1
                stack.append(child)
        nodes.sort(key=lambda r: r["id"])
        out["nodes"] = nodes
        cohorts = []
        for nd in nodes:
            if not nd["leaf"] or nd["n"] == 0:
                continue
            cohorts.append(
                {
                    "node": nd["id"],
                    "conditions": conds[nd["id"]],
                    "n": nd["n"],
                    "share": round(nd["n"] / n, 6),
                    "errors": nd["errors"],
                    "error_rate": nd["error_rate"],
                    "coverage": nd["coverage"],
                    "lift": round(nd["error_rate"] / (total_err / n), 4) if total_err else 0.0,
                }
            )
        cohorts.sort(key=lambda c: (-c["error_rate"], -c["n"], c["node"]))
        out["cohorts"] = cohorts
    if heat_x:
        out["heatmap"] = heatmap(md, err, heat_x, heat_y)
    return out
