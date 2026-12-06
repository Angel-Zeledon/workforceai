"""Predict one row and say what pushed the result: a per-feature what-if.

The repo only has a *global* importance (permutation, per trial), so the local
explanation is a what-if: score the row once as entered and once per visible
feature with that feature replaced by its typical value (the field's
``baseline``: median, most frequent category, median date). The change of the
score is that feature's push. Everything is scored in ONE batch call.

Score: probability of the predicted class (classification with probabilities)
or the estimate itself (regression). A model without probabilities or with a
non-numeric answer gets a prediction and no reasons.
"""

from __future__ import annotations

from typing import Any

MAX_REASONS = 5
#: A push smaller than this share of the biggest one is noise.
MIN_RELATIVE_PUSH = 0.05


def _py(v: Any) -> Any:
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except ImportError:  # pragma: no cover
        pass
    return v


def _score_rows(pipe: Any, rows: list[dict[str, Any]]) -> tuple[list[Any], Any, list[Any] | None]:
    import pandas as pd

    from pycaret_server.serving import conform_input, predict_typed

    df = conform_input(pipe, pd.DataFrame.from_records(rows))
    y = list(predict_typed(pipe, df))
    proba, classes = None, None
    if hasattr(pipe, "predict_proba"):
        try:
            proba = pipe.predict_proba(df)
            classes = [_py(c) for c in getattr(pipe, "classes_", [])]
        except Exception:  # noqa: BLE001 - a bare prediction still works
            proba, classes = None, None
    return y, proba, classes


def predict_with_reasons(
    pipe: Any,
    fields: list[dict[str, Any]],
    row: dict[str, Any],
    decision: dict[str, Any] | None,
) -> dict[str, Any]:
    """Prediction, optional decision and the top pushes for ``row`` ({column: value})."""
    visible = [f for f in fields if not f.get("hidden")]
    variants: list[dict[str, Any]] = []
    for f in visible:
        v = dict(row)
        v[f["column"]] = f.get("baseline")
        variants.append(v)
    y, proba, classes = _score_rows(pipe, [row, *variants])

    label = _py(y[0])
    out: dict[str, Any] = {"prediction": label, "confidence": None, "decision": None, "reasons": []}

    scores: list[float] | None = None
    if proba is not None and classes:
        idx = next((i for i, c in enumerate(classes) if str(c) == str(label)), None)
        if idx is not None:
            scores = [float(p[idx]) for p in proba]
            out["confidence"] = scores[0]
        if decision:
            pos = next(
                (i for i, c in enumerate(classes) if str(c) == str(decision.get("positive_class"))),
                None,
            )
            if pos is not None and len(classes) == 2:
                p = float(proba[0][pos])
                yes = p >= float(decision["threshold"])
                out["decision"] = {
                    "positive": yes,
                    "probability": p,
                    "threshold": float(decision["threshold"]),
                    "text": decision["yes_text"] if yes else decision["no_text"],
                }
    elif proba is None:
        try:
            scores = [float(v) for v in y]
        except (TypeError, ValueError):
            scores = None
    if scores is not None:
        effects = [(f, scores[0] - scores[i + 1]) for i, f in enumerate(visible)]
        biggest = max((abs(e) for _f, e in effects), default=0.0)
        keep = [
            (f, e)
            for f, e in sorted(effects, key=lambda fe: -abs(fe[1]))
            if biggest > 0 and abs(e) >= biggest * MIN_RELATIVE_PUSH and abs(e) > 1e-9
        ][:MAX_REASONS]
        for f, e in keep:
            out["reasons"].append(
                {
                    "key": f["key"],
                    "label": f["label"],
                    "kind": f["kind"],
                    "value": row.get(f["column"]),
                    "direction": "up" if e > 0 else "down",
                    "strength": round(abs(e) / biggest, 3),
                    "effect": e,
                }
            )
    return out
