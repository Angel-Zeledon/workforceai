"""Metrics computed by the training script on the eval split (pure Python, no numpy needed)."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence


def accuracy(y_true: Sequence[str], y_pred: Sequence[str]) -> float:
    if not y_true:
        return 0.0
    return sum(1 for a, b in zip(y_true, y_pred, strict=False) if a == b) / len(y_true)


def macro_f1(y_true: Sequence[str], y_pred: Sequence[str]) -> float:
    labels = sorted(set(y_true) | set(y_pred))
    if not labels:
        return 0.0
    scores: list[float] = []
    for lab in labels:
        tp = sum(1 for a, b in zip(y_true, y_pred, strict=False) if a == lab and b == lab)
        fp = sum(1 for a, b in zip(y_true, y_pred, strict=False) if a != lab and b == lab)
        fn = sum(1 for a, b in zip(y_true, y_pred, strict=False) if a == lab and b != lab)
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        scores.append(2 * p * r / (p + r) if p + r else 0.0)
    return sum(scores) / len(scores)


def entities(tags: Sequence[str]) -> set[tuple[str, int, int]]:
    """Entity spans ``(type, start, end)`` from BIO tags (a stray ``I-`` starts a span)."""
    out: set[tuple[str, int, int]] = set()
    start: int | None = None
    kind = ""
    for i, tag in enumerate([*tags, "O"]):
        prefix, _, ent = tag.partition("-")
        if start is not None and (prefix in ("O", "B") or ent != kind):
            out.add((kind, start, i))
            start = None
        if prefix in ("B", "I") and start is None:
            start, kind = i, ent
    return out


def entity_f1(true_seqs: Sequence[Sequence[str]], pred_seqs: Sequence[Sequence[str]]) -> dict[str, float]:
    tp = fp = fn = 0
    for t, p in zip(true_seqs, pred_seqs, strict=False):
        a, b = entities(t), entities(p)
        tp += len(a & b)
        fp += len(b - a)
        fn += len(a - b)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"precision": prec, "recall": rec, "f1": f1}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (text or "").lower())).strip()


def exact_match(refs: Sequence[str], preds: Sequence[str]) -> float:
    if not refs:
        return 0.0
    return sum(1 for r, p in zip(refs, preds, strict=False) if _norm(r) == _norm(p)) / len(refs)


def token_f1(ref: str, pred: str) -> float:
    a, b = _norm(ref).split(), _norm(pred).split()
    if not a or not b:
        return float(a == b)
    common = sum((Counter(a) & Counter(b)).values())
    if not common:
        return 0.0
    p, r = common / len(b), common / len(a)
    return 2 * p * r / (p + r)


def mean_token_f1(refs: Sequence[str], preds: Sequence[str]) -> float:
    if not refs:
        return 0.0
    return sum(token_f1(r, p) for r, p in zip(refs, preds, strict=False)) / len(refs)


def perplexity(mean_loss: float) -> float:
    return math.exp(min(mean_loss, 50.0))


#: Metric -> True when a higher value is better (used by the comparison).
HIGHER_IS_BETTER = {
    "accuracy": True, "macro_f1": True, "f1": True, "precision": True, "recall": True,
    "exact_match": True, "token_f1": True, "eval_loss": False, "perplexity": False,
}


def compare(base: dict[str, float], tuned: dict[str, float]) -> list[dict[str, object]]:
    """Side-by-side rows: metric, base, tuned, delta and whether tuned is better."""
    rows: list[dict[str, object]] = []
    for name in sorted(set(base) & set(tuned)):
        b, t = base[name], tuned[name]
        higher = HIGHER_IS_BETTER.get(name, True)
        delta = t - b
        rows.append({
            "metric": name, "base": b, "tuned": t, "delta": delta,
            "higher_is_better": higher,
            "improved": (delta > 0) if higher else (delta < 0),
        })
    return rows
