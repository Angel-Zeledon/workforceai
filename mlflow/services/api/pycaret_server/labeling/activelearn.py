"""Active learning: which unlabeled items would teach the most.

A small model (TF-IDF features + logistic regression, trained on the items people already
labeled) scores every open item; the less sure it is, the higher the item goes in the queue.
Items that came with a confidence (a pre-label from a model or an AI job) can use that
confidence instead, which is the only option for images and for spans and boxes.
"""

from __future__ import annotations

import math
from typing import Any

MEASURES = ("least_confidence", "margin", "entropy")
STRATEGIES = ("model", "prelabel_confidence")
MIN_LABELED = 20
MIN_PER_CLASS = 2
MAX_FEATURES = 5000


class NotEnoughLabels(Exception):
    def __init__(self, have: int, need: int) -> None:
        super().__init__(f"{have} labeled, {need} needed")
        self.have, self.need = have, need


def item_text(payload: dict[str, Any]) -> str:
    """The words the small model reads: the text, or ``column=value`` tokens for a table row."""
    if isinstance(payload.get("text"), str):
        return payload["text"]
    fields = payload.get("fields")
    if isinstance(fields, dict):
        out = []
        for k, v in fields.items():
            sv = str(v).strip()
            if sv:
                tok = "_".join(sv.lower().split())
                out.append(f"{k}={tok} {sv}")
        return " ".join(out)
    return ""


def uncertainty(probs: list[float], measure: str) -> float:
    """0 (sure) .. 1 (no idea) for one item's class probabilities."""
    ps = sorted((max(0.0, float(p)) for p in probs), reverse=True)
    total = sum(ps) or 1.0
    ps = [p / total for p in ps]
    if len(ps) < 2:
        return 0.0
    if measure == "margin":
        return 1.0 - (ps[0] - ps[1])
    if measure == "entropy":
        h = -sum(p * math.log(p) for p in ps if p > 0)
        return h / math.log(len(ps))
    return 1.0 - ps[0]


def confidence_uncertainty(confidence: float | None) -> float | None:
    if confidence is None:
        return None
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        return None
    return min(1.0, max(0.0, 1.0 - c))


def score_with_model(
    labeled: list[tuple[str, Any]],
    open_texts: list[str],
    *,
    multilabel: bool,
    measure: str,
) -> tuple[list[float], dict[str, Any]]:
    """``(uncertainty per open text, info)``; trains on ``labeled`` = ``[(text, label)]``."""
    from collections import Counter

    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression

    if len(labeled) < MIN_LABELED:
        raise NotEnoughLabels(len(labeled), MIN_LABELED)
    texts = [t for t, _ in labeled]
    vec = TfidfVectorizer(max_features=MAX_FEATURES, ngram_range=(1, 2), sublinear_tf=True)
    X = vec.fit_transform(texts)
    Xo = vec.transform(open_texts) if open_texts else None
    info: dict[str, Any] = {"trained_on": len(labeled), "features": int(X.shape[1])}
    if multilabel:
        import numpy as np
        from sklearn.preprocessing import MultiLabelBinarizer

        mlb = MultiLabelBinarizer()
        Y = mlb.fit_transform([lab for _, lab in labeled])
        keep = [j for j in range(Y.shape[1]) if 0 < Y[:, j].sum() < len(labeled)]
        if not keep:
            raise NotEnoughLabels(len(labeled), MIN_LABELED)
        scores = np.zeros(len(open_texts))
        accs = []
        for j in keep:
            clf = LogisticRegression(max_iter=300).fit(X, Y[:, j])
            accs.append(float(clf.score(X, Y[:, j])))
            if Xo is not None:
                p = clf.predict_proba(Xo)[:, 1]
                scores += np.array([uncertainty([1 - q, q], "least_confidence") * 2 for q in p])
        if keep and len(open_texts):
            scores = scores / len(keep)
        info["train_accuracy"] = round(sum(accs) / len(accs), 3)
        return [float(min(1.0, s)) for s in scores], info
    counts = Counter(str(lab) for _, lab in labeled)
    classes = [c for c, n in counts.items() if n >= MIN_PER_CLASS]
    if len(classes) < 2:
        raise NotEnoughLabels(len(labeled), MIN_LABELED)
    rows = [i for i, (_, lab) in enumerate(labeled) if str(lab) in classes]
    y = [str(labeled[i][1]) for i in rows]
    Xr = X[rows]
    clf = LogisticRegression(max_iter=300).fit(Xr, y)
    info["classes"] = len(classes)
    info["train_accuracy"] = round(float(clf.score(Xr, y)), 3)
    if len(y) >= 30 and min(Counter(y).values()) >= 3:
        from sklearn.model_selection import cross_val_score

        try:
            info["cv_accuracy"] = round(float(cross_val_score(
                LogisticRegression(max_iter=300), Xr, y, cv=3).mean()), 3)
        except ValueError:
            pass
    if Xo is None:
        return [], info
    proba = clf.predict_proba(Xo)
    return [uncertainty(list(p), measure) for p in proba], info
