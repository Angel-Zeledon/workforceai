"""Embedding policies of a pipeline: ``none``, ``hashing`` (built in), ``texts`` (local ONNX), ``endpoint``.

``hashing`` needs no model and no network: signed feature hashing of content words and word
pairs into a fixed number of dimensions. It captures shared vocabulary, not meaning, so it is
the zero-setup default and a deterministic baseline; point a pipeline at an embeddings
endpoint of the gateway for semantic vectors.
"""

from __future__ import annotations

import asyncio
import math
import zlib
from typing import Any

import numpy as np

from pycaret_server.errors import ApiError
from pycaret_server.rag import embedder as legacy
from pycaret_server.rag.chunker import tokenize

BATCH = 32


def hash_embed(text: str, dim: int) -> np.ndarray:
    v = np.zeros(dim, dtype=np.float32)
    toks = tokenize(text)
    grams = toks + [a + "_" + b for a, b in zip(toks, toks[1:], strict=False)]
    for g in grams:
        h = zlib.crc32(g.encode("utf-8"))
        sign = 1.0 if (h >> 31) & 1 else -1.0
        weight = 1.0 if "_" not in g else 0.5
        v[h % dim] += sign * weight
    n = float(np.linalg.norm(v))
    if n > 0:
        v /= n
    return v


class Embedder:
    """``embed(texts) -> (n, dim)`` unit rows; ``name`` identifies the vector space."""

    name = ""
    dim = 0

    def embed(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError


class HashingEmbedder(Embedder):
    def __init__(self, dim: int) -> None:
        self.dim, self.name = dim, f"hashing-{dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.vstack([hash_embed(t, self.dim) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)


class TextsEmbedder(Embedder):
    def __init__(self, inner: Any, workspace_id: str) -> None:
        self._inner, self._ws = inner, workspace_id
        self.name = f"texts-{inner.name}"[:80]
        self.dim = 0

    def embed(self, texts: list[str]) -> np.ndarray:
        parts = [self._inner.embed(texts[i : i + BATCH], self._ws) for i in range(0, len(texts), BATCH)]
        out = np.vstack(parts)
        self.dim = int(out.shape[1])
        return out


class EndpointEmbedder(Embedder):
    """Embeddings through a gateway endpoint alias (budgets, caps and usage rows apply)."""

    def __init__(self, app: Any, user_id: str, workspace_id: str, alias: str) -> None:
        self._app, self._user, self._ws, self._alias = app, user_id, workspace_id, alias
        self.name = f"endpoint-{alias}"[:80]
        self.dim = 0

    def embed(self, texts: list[str]) -> np.ndarray:
        from pycaret_server.llm_endpoints import internal

        out: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            chunk = texts[i : i + BATCH]
            rows = asyncio.run(internal.embed_once(self._app, self._user, self._ws, self._alias, chunk))
            if len(rows) != len(chunk) or any(not r for r in rows):
                raise ApiError(502, "ragops_embedding_failed", "the embeddings endpoint returned an unusable answer")
            out.extend(rows)
        arr = np.asarray(out, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        arr = arr / norms
        self.dim = int(arr.shape[1])
        return arr


def make_embedder(policy: dict[str, Any], *, app: Any, user_id: str | None, workspace_id: str) -> Embedder | None:
    kind = policy["kind"]
    if kind == "none":
        return None
    if kind == "hashing":
        return HashingEmbedder(int(policy["dim"]))
    if kind == "texts":
        inner = legacy.get_embedder()
        if inner is None:
            raise ApiError(409, "ragops_embedder_unavailable", "the local text embedder is not set up on this server")
        return TextsEmbedder(inner, workspace_id)
    if not user_id:
        raise ApiError(409, "ragops_embedder_unavailable", "the embeddings endpoint needs a signed-in user")
    return EndpointEmbedder(app, user_id, workspace_id, policy["endpoint"])


def embed_checked(e: Embedder, texts: list[str]) -> np.ndarray:
    """``e.embed`` with a coded error for any provider failure; rows are finite unit vectors."""
    try:
        arr = e.embed(texts)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - provider or model failure
        raise ApiError(502, "ragops_embedding_failed", "the embeddings could not be computed") from exc
    if arr.shape[0] != len(texts) or not np.isfinite(arr).all():
        raise ApiError(502, "ragops_embedding_failed", "the embeddings could not be computed")
    return arr


def cos_ok(x: float) -> bool:
    return not math.isnan(x)
