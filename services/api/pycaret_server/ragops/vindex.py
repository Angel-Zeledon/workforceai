"""Vector index of a pipeline: pgvector when the PostgreSQL server has it, else hnswlib, else exact.

* ``pgvector`` (PostgreSQL license) is used only as a server extension: an optional ``embedding``
  column of ``ragops_chunks`` and one partial HNSW expression index per pipeline, created at
  build time and only when the extension is installed (or can be created by the app's role).
  Nothing from it is imported or linked; the SQL below is all there is.
* ``hnswlib`` (Apache-2.0) is optional: imported lazily, one in-process graph per
  ``(pipeline, index_version)``.
* ``exact`` is a numpy matrix product over the pipeline's vectors (always available).

The portable copy of every vector stays in ``ragops_chunks.vector``, so any backend can be rebuilt
from the database and a pipeline moves between backends with a rebuild.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy import text as sql
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings

_log = logging.getLogger(__name__)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: pgvector's HNSW index handles up to 2000 dimensions.
PG_MAX_DIM = 2000
_CACHE_SIZE = 8


def hnswlib_available() -> bool:
    try:
        import hnswlib  # type: ignore[import-not-found]  # noqa: F401

        return True
    except Exception:  # noqa: BLE001 - optional dependency
        return False


def is_postgres(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def pgvector_state(db: Session) -> dict[str, bool]:
    """``{"postgres", "installed", "available"}``: installed = extension present in this database,
    available = it can be used (installed, or installable by this role)."""
    if not is_postgres(db):
        return {"postgres": False, "installed": False, "available": False}
    try:
        installed = bool(db.execute(sql("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first())
        if installed:
            return {"postgres": True, "installed": True, "available": True}
        offered = bool(db.execute(sql("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")).first())
        return {"postgres": True, "installed": False, "available": offered}
    except Exception:  # noqa: BLE001 - detection never fails a request
        db.rollback()
        return {"postgres": True, "installed": False, "available": False}


def capabilities(db: Session) -> dict[str, Any]:
    pg = pgvector_state(db)
    return {
        "pgvector": pg["available"],
        "pgvector_installed": pg["installed"],
        "postgres": pg["postgres"],
        "hnswlib": hnswlib_available(),
        "exact": True,
        "configured": get_settings().ragops_index_backend,
    }


def choose_backend(db: Session, wanted: str, dim: int | None) -> str:
    """The backend a build will use. An explicit choice that is not available falls back (and the
    result says which one ran), it never fails the build."""
    cfg = get_settings().ragops_index_backend
    pick = wanted if wanted != "auto" else cfg
    pg_ok = pgvector_state(db)["available"] and (dim or 0) <= PG_MAX_DIM
    if pick == "pgvector" and pg_ok:
        return "pgvector"
    if pick == "hnswlib" and hnswlib_available():
        return "hnswlib"
    if pick == "exact":
        return "exact"
    if pick == "auto":
        if pg_ok:
            return "pgvector"
        if hnswlib_available():
            return "hnswlib"
    elif pick in ("pgvector", "hnswlib"):
        # asked for one that is missing: next best
        if pg_ok:
            return "pgvector"
        if hnswlib_available():
            return "hnswlib"
    return "exact"


# ------------------------------------------------------------------ pgvector


def _lit(vec: np.ndarray) -> str:
    return "[" + ",".join(f"{float(x):.7g}" for x in vec) + "]"


def _index_name(pipeline_id: str) -> str:
    if not _UUID.match(pipeline_id):
        raise ValueError("bad pipeline id")
    return "ragops_chunks_hnsw_" + pipeline_id.replace("-", "")


def pg_build(db: Session, pipeline_id: str, ids: list[str], vecs: np.ndarray) -> None:
    """Store the vectors in the extension column and (re)create the pipeline's HNSW index."""
    dim = int(vecs.shape[1])
    if not _UUID.match(pipeline_id) or not 2 <= dim <= PG_MAX_DIM:
        raise ValueError("bad pipeline or dimension")
    db.execute(sql("CREATE EXTENSION IF NOT EXISTS vector"))
    db.execute(sql("ALTER TABLE ragops_chunks ADD COLUMN IF NOT EXISTS embedding vector"))
    db.execute(sql(f"DROP INDEX IF EXISTS {_index_name(pipeline_id)}"))
    db.execute(
        sql("UPDATE ragops_chunks SET embedding = CAST(:v AS vector) WHERE id = :id"),
        [{"v": _lit(vecs[i]), "id": ids[i]} for i in range(len(ids))],
    )
    db.execute(
        sql(
            f"CREATE INDEX {_index_name(pipeline_id)} ON ragops_chunks "
            f"USING hnsw ((embedding::vector({dim})) vector_cosine_ops) "
            f"WHERE pipeline_id = '{pipeline_id}'"
        )
    )


def pg_drop(db: Session, pipeline_id: str) -> None:
    if not is_postgres(db) or not _UUID.match(pipeline_id):
        return
    try:
        db.execute(sql(f"DROP INDEX IF EXISTS {_index_name(pipeline_id)}"))
    except Exception:  # noqa: BLE001 - best effort; a stale index is harmless
        db.rollback()
        _log.warning("could not drop the pgvector index of %s", pipeline_id)


def pg_search(db: Session, pipeline_id: str, q: np.ndarray, k: int) -> list[tuple[str, float]]:
    dim = int(q.shape[0])
    if not _UUID.match(pipeline_id) or not 2 <= dim <= PG_MAX_DIM:
        raise ValueError("bad pipeline or dimension")
    rows = db.execute(
        sql(
            "SELECT id, 1 - (embedding::vector({d}) <=> CAST(:q AS vector({d}))) AS sim "
            "FROM ragops_chunks WHERE pipeline_id = '{p}' "
            "ORDER BY embedding::vector({d}) <=> CAST(:q AS vector({d})) LIMIT :k".format(d=dim, p=pipeline_id)
        ),
        {"q": _lit(q), "k": int(k)},
    ).all()
    return [(r[0], float(r[1])) for r in rows]


# ------------------------------------------------------- in-process backends


@dataclass
class LocalIndex:
    ids: list[str]
    matrix: np.ndarray
    graph: Any | None = None

    def search(self, q: np.ndarray, k: int) -> list[tuple[str, float]]:
        n = len(self.ids)
        if n == 0:
            return []
        k = min(k, n)
        if self.graph is not None:
            try:
                self.graph.set_ef(max(50, k * 4))
                labels, dist = self.graph.knn_query(q.reshape(1, -1), k=k)
                return [(self.ids[int(i)], float(1.0 - d)) for i, d in zip(labels[0], dist[0], strict=False)]
            except Exception:  # noqa: BLE001 - fall back to the exact scan
                _log.warning("hnswlib query failed, scanning exactly", exc_info=True)
        sims = self.matrix @ q
        top = np.argpartition(-sims, k - 1)[:k] if k < n else np.arange(n)
        top = top[np.argsort(-sims[top])]
        return [(self.ids[int(i)], float(sims[int(i)])) for i in top]


def build_local(ids: list[str], vecs: np.ndarray, backend: str) -> LocalIndex:
    mat = np.ascontiguousarray(vecs, dtype=np.float32)
    graph = None
    if backend == "hnswlib" and len(ids) > 0:
        try:
            import hnswlib  # type: ignore[import-not-found]

            graph = hnswlib.Index(space="ip", dim=int(mat.shape[1]))
            graph.init_index(max_elements=len(ids), ef_construction=200, M=16)
            graph.add_items(mat, np.arange(len(ids)))
        except Exception:  # noqa: BLE001 - optional dependency misbehaves: exact scan still works
            _log.warning("hnswlib build failed, using the exact scan", exc_info=True)
            graph = None
    return LocalIndex(list(ids), mat, graph)


_lock = threading.Lock()
_cache: OrderedDict[tuple[str, int], LocalIndex] = OrderedDict()


def cached(pipeline_id: str, version: int) -> LocalIndex | None:
    with _lock:
        idx = _cache.get((pipeline_id, version))
        if idx is not None:
            _cache.move_to_end((pipeline_id, version))
        return idx


def put(pipeline_id: str, version: int, idx: LocalIndex) -> None:
    with _lock:
        for key in [k for k in _cache if k[0] == pipeline_id and k[1] != version]:
            _cache.pop(key, None)
        _cache[(pipeline_id, version)] = idx
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)


def forget(pipeline_id: str) -> None:
    with _lock:
        for key in [k for k in _cache if k[0] == pipeline_id]:
            _cache.pop(key, None)


def reset_for_tests() -> None:
    with _lock:
        _cache.clear()
