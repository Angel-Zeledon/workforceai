"""Optional dense layer. Keyword (BM25) retrieval works without it.

``get_embedder()`` returns an object with ``name`` and ``embed(texts) -> ndarray (n, dim)``
(unit-norm rows) or ``None``. The real adapter uses the text-classification embedder (the
bounded ONNX child) when that module exists in this build and ``rag_embedder == "texts"``.
"""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np

from pycaret_server.config import get_settings


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str], workspace_id: str | None = None) -> np.ndarray: ...


_override: Embedder | None = None


def set_embedder_for_tests(e: Embedder | None) -> None:
    global _override
    _override = e


class _TextsEmbedder:
    def __init__(self, service: Any) -> None:
        self._svc = service
        self.name = str(service.model_info().sha256)[:16]

    def embed(self, texts: list[str], workspace_id: str | None = None) -> np.ndarray:
        with self._svc.predict_service.admission(workspace_id):
            vecs, _cut = self._svc.predict_service.embed(texts)
        return np.asarray(vecs, dtype=np.float32)


def get_embedder() -> Embedder | None:
    if _override is not None:
        return _override
    if get_settings().rag_embedder != "texts":
        return None
    try:
        from pycaret_server.texts import service  # type: ignore[import-not-found]

        return _TextsEmbedder(service) if service.model_available() else None
    except Exception:  # noqa: BLE001 - not installed or not ready: keyword only
        return None


def pack(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype="<f4").tobytes()


def unpack(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype="<f4")
