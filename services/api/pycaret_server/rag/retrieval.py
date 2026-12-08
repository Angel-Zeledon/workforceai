"""BM25 ranking with an idf-weighted coverage score, optionally fused with cosine rank."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from pycaret_server.rag.chunker import tokenize


@dataclass
class Candidate:
    id: str
    terms: dict[str, int]
    n_terms: int
    vector: np.ndarray | None = None


@dataclass
class Hit:
    id: str
    bm25: float
    coverage: float
    cosine: float | None
    score: float


def _idf(df: dict[str, int], n: int, term: str) -> float:
    d = df.get(term, 0)
    return math.log(1.0 + (n - d + 0.5) / (d + 0.5))


def rank(
    question: str,
    cands: list[Candidate],
    *,
    query_vec: np.ndarray | None = None,
    k1: float = 1.2,
    b: float = 0.75,
) -> tuple[list[Hit], bool]:
    """Hits best first (only chunks that share a term or are dense-near), and whether any dense score was used."""
    q = sorted(set(tokenize(question)))
    n = len(cands)
    if n == 0 or (not q and query_vec is None):
        return [], False
    df: dict[str, int] = {}
    for c in cands:
        for t in c.terms:
            df[t] = df.get(t, 0) + 1
    avg = sum(c.n_terms for c in cands) / n or 1.0
    idf = {t: _idf(df, n, t) for t in q}
    # A question word found nowhere in the corpus ("many", a typo) counts for a quarter, so filler
    # does not sink a good match, while a question of only unknown words stays at zero.
    wt = {t: (idf[t] if df.get(t) else 0.25 * idf[t]) for t in q}
    total_idf = sum(wt.values()) or 1.0
    bm: dict[str, float] = {}
    cov: dict[str, float] = {}
    for c in cands:
        s = 0.0
        found = 0.0
        for t in q:
            tf = c.terms.get(t, 0)
            if not tf:
                continue
            s += idf[t] * tf * (k1 + 1) / (tf + k1 * (1 - b + b * c.n_terms / avg))
            found += idf[t]
        bm[c.id] = s
        cov[c.id] = found / total_idf
    cos: dict[str, float] = {}
    if query_vec is not None:
        for c in cands:
            if c.vector is not None and c.vector.shape == query_vec.shape:
                cos[c.id] = float(np.dot(c.vector, query_vec))
    ids = [c.id for c in cands]
    r_bm = {i: r for r, i in enumerate(sorted(ids, key=lambda i: -bm[i]))}
    r_cos = {i: r for r, i in enumerate(sorted(cos, key=lambda i: -cos[i]))}
    hits = []
    for i in ids:
        if bm[i] <= 0 and cos.get(i, 0.0) < 0.5:
            continue
        score = (1.0 / (60 + r_bm[i]) if bm[i] > 0 else 0.0) + (1.0 / (60 + r_cos[i]) if i in r_cos else 0.0)
        hits.append(Hit(i, bm[i], cov[i], cos.get(i), score))
    hits.sort(key=lambda h: (-h.score, -h.bm25))
    return hits, bool(cos)


def is_strong(hits: list[Hit], min_coverage: float, min_cosine: float) -> bool:
    """Is there a passage that plausibly answers the question?"""
    return any(h.coverage >= min_coverage or (h.cosine is not None and h.cosine >= min_cosine) for h in hits)
