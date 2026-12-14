"""Retrieval metrics: recall@k, precision@k, hit rate, MRR and nDCG@k over expected passages.

An expectation is ``{"document"?: name, "contains"?: text}``; a retrieved passage satisfies it when
every key given matches (document names compare accent- and case-insensitively, ``contains`` is a
folded substring). Relevance is binary.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.rag.chunker import fold

DEFAULT_KS = (1, 3, 5)


def _norm(s: str) -> str:
    return " ".join(fold(s).split())


def satisfies(expected: dict[str, Any], passage: dict[str, Any]) -> bool:
    doc, contains = expected.get("document"), expected.get("contains")
    if not doc and not contains:
        return False
    if doc and _norm(str(doc)) != _norm(str(passage.get("document", ""))):
        return False
    return not (contains and _norm(str(contains)) not in _norm(str(passage.get("text", ""))))


def item_metrics(expected: list[dict[str, Any]], passages: list[dict[str, Any]], ks: tuple[int, ...]) -> dict[str, Any]:
    rel_flags = [any(satisfies(e, p) for e in expected) for p in passages]
    first = next((i + 1 for i, f in enumerate(rel_flags) if f), None)
    out: dict[str, Any] = {"first_rank": first, "rr": (1.0 / first) if first else 0.0}
    for k in ks:
        top = passages[:k]
        found = sum(1 for e in expected if any(satisfies(e, p) for p in top))
        out[f"recall@{k}"] = found / len(expected)
        out[f"hit@{k}"] = 1.0 if any(rel_flags[:k]) else 0.0
        out[f"precision@{k}"] = sum(rel_flags[:k]) / k
        dcg = sum(1.0 / math.log2(i + 2) for i, f in enumerate(rel_flags[:k]) if f)
        ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(expected), k)))
        out[f"ndcg@{k}"] = (dcg / ideal) if ideal else 0.0
    return out


def aggregate(rows: list[dict[str, Any]], ks: tuple[int, ...]) -> dict[str, float | int]:
    if not rows:
        return {"n": 0}
    keys = ["mrr"] + [f"{m}@{k}" for k in ks for m in ("recall", "hit", "precision", "ndcg")]
    out: dict[str, float | int] = {"n": len(rows)}
    for key in keys:
        src = "rr" if key == "mrr" else key
        out[key] = round(sum(float(r[src]) for r in rows) / len(rows), 4)
    return out
