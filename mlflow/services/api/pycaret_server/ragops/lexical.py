"""BM25 over a pipeline's chunks with an inverted index (only chunks that share a term are scored).

Same weights as ``rag.retrieval.rank`` (idf, a quarter weight for question words found nowhere,
coverage = idf share of the question the chunk contains), so the knowledge base and the pipelines
agree on what "keyword" means.
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

from pycaret_server.rag.chunker import tokenize


@dataclass
class LexIndex:
    ids: list[str]
    n_terms: list[int]
    postings: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    avg: float = 1.0

    @classmethod
    def build(cls, ids: list[str], terms: list[dict[str, int]], n_terms: list[int]) -> LexIndex:
        idx = cls(list(ids), list(n_terms))
        for i, t in enumerate(terms):
            for term, tf in t.items():
                idx.postings.setdefault(term, []).append((i, int(tf)))
        idx.avg = (sum(n_terms) / len(n_terms)) if n_terms else 1.0
        return idx

    def search(self, question: str, k: int, k1: float = 1.2, b: float = 0.75) -> list[tuple[str, float, float]]:
        """``[(chunk_id, bm25, coverage)]`` best first, only chunks with bm25 > 0."""
        q = sorted(set(tokenize(question)))
        n = len(self.ids)
        if not q or n == 0:
            return []

        def idf(term: str) -> float:
            d = len(self.postings.get(term, ()))
            return math.log(1.0 + (n - d + 0.5) / (d + 0.5))

        weights = {t: (idf(t) if t in self.postings else 0.25 * idf(t)) for t in q}
        total = sum(weights.values()) or 1.0
        score: dict[int, float] = {}
        found: dict[int, float] = {}
        avg = self.avg or 1.0
        for t in q:
            if t not in self.postings:
                continue
            w = idf(t)
            for i, tf in self.postings[t]:
                score[i] = score.get(i, 0.0) + w * tf * (k1 + 1) / (tf + k1 * (1 - b + b * self.n_terms[i] / avg))
                found[i] = found.get(i, 0.0) + w
        ranked = sorted(score, key=lambda i: -score[i])[:k]
        return [(self.ids[i], score[i], found[i] / total) for i in ranked]


_lock = threading.Lock()
_cache: OrderedDict[tuple[str, int], LexIndex] = OrderedDict()


def cached(pipeline_id: str, version: int) -> LexIndex | None:
    with _lock:
        v = _cache.get((pipeline_id, version))
        if v is not None:
            _cache.move_to_end((pipeline_id, version))
        return v


def put(pipeline_id: str, version: int, idx: LexIndex) -> None:
    with _lock:
        for key in [k for k in _cache if k[0] == pipeline_id and k[1] != version]:
            _cache.pop(key, None)
        _cache[(pipeline_id, version)] = idx
        while len(_cache) > 8:
            _cache.popitem(last=False)


def forget(pipeline_id: str) -> None:
    with _lock:
        for key in [k for k in _cache if k[0] == pipeline_id]:
            _cache.pop(key, None)
