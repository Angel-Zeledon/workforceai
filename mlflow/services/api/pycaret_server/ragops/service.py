"""Pipelines: create, add documents, (re)build, retrieve, answer, deploy."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import RagChunk, RagDocument
from pycaret_server.errors import ApiError
from pycaret_server.ragops import embedders, lexical, policies, vindex
from pycaret_server.ragops.limits import caps_for
from pycaret_server.ragops.models import RagPipeline, RagPipelineChunk, RagPipelineDocument
from pycaret_server.rag import parse
from pycaret_server.rag.chunker import clean

_log = logging.getLogger(__name__)
_BAD_SERVE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


# ---------------------------------------------------------------- lookups


def get_pipeline(db: Session, pipeline_id: str) -> RagPipeline:
    p = db.get(RagPipeline, pipeline_id)
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_pipeline_not_found", "pipeline not found")
    return p


def pipeline_by_name(db: Session, workspace_id: str, name: str) -> RagPipeline:
    p = db.scalar(select(RagPipeline).where(RagPipeline.workspace_id == workspace_id, RagPipeline.name == name))
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_pipeline_not_found", "pipeline not found")
    return p


def counts(db: Session, pipeline_id: str) -> dict[str, int]:
    docs = db.scalar(select(func.count()).select_from(RagPipelineDocument).where(RagPipelineDocument.pipeline_id == pipeline_id))
    chunks = db.scalar(select(func.count()).select_from(RagPipelineChunk).where(RagPipelineChunk.pipeline_id == pipeline_id))
    return {"documents": int(docs or 0), "chunks": int(chunks or 0)}


def view(db: Session, p: RagPipeline) -> dict[str, Any]:
    c = counts(db, p.id)
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "description": p.description,
        "status": p.status,
        "config": p.config,
        "index": {
            "backend": p.index_backend,
            "version": p.index_version,
            "built_at": p.built_at,
            "embed_model": p.embed_model,
            "dim": p.dim,
            "documents": c["documents"],
            "chunks": c["chunks"],
        },
        "deployed": p.deployed,
        "serve_name": p.serve_name,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


# ------------------------------------------------------------------- CRUD


def create_pipeline(
    db: Session, workspace_id: str, user_id: str | None, name: str, description: str | None, config: dict[str, Any] | None
) -> RagPipeline:
    name = policies.check_name(name)
    caps = caps_for(db, workspace_id)
    n = db.scalar(select(func.count()).select_from(RagPipeline).where(RagPipeline.workspace_id == workspace_id))
    if int(n or 0) >= caps.pipelines:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ragops_quota_pipelines",
            f"this workspace has {caps.pipelines} pipelines, the most it can have: delete one first",
            max_pipelines=caps.pipelines,
        )
    if db.scalar(select(RagPipeline.id).where(RagPipeline.workspace_id == workspace_id, RagPipeline.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_pipeline_exists", "a pipeline with this name already exists")
    p = RagPipeline(
        workspace_id=workspace_id,
        name=name,
        description=(description or "").strip()[:500] or None,
        config=policies.normalize_config(config),
        status="empty",
        created_by=user_id,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def update_pipeline(db: Session, p: RagPipeline, description: str | None, config: dict[str, Any] | None, *, set_desc: bool) -> RagPipeline:
    if set_desc:
        p.description = (description or "").strip()[:500] or None
    if config is not None:
        new = policies.normalize_config(config, base=p.config)
        if p.deployed and not new["generation"].get("endpoint"):
            raise ApiError(
                status.HTTP_409_CONFLICT, "ragops_generation_endpoint_missing", "a deployed pipeline needs a generation endpoint"
            )
        had_chunks = counts(db, p.id)["chunks"] > 0
        if policies.needs_rebuild(p.config, new) and had_chunks:
            p.status = "stale"
        p.config = new
    db.commit()
    db.refresh(p)
    return p


def delete_pipeline(db: Session, p: RagPipeline) -> None:
    from pycaret_server.ragops.models import RagOpsRun

    pid = p.id
    vindex.pg_drop(db, pid)
    db.execute(delete(RagOpsRun).where(RagOpsRun.pipeline_id == pid))
    db.execute(delete(RagPipelineChunk).where(RagPipelineChunk.pipeline_id == pid))
    db.execute(delete(RagPipelineDocument).where(RagPipelineDocument.pipeline_id == pid))
    db.delete(p)
    db.commit()
    vindex.forget(pid)
    lexical.forget(pid)


# --------------------------------------------------------------- documents


def _make_embedder(db: Session, p: RagPipeline, app: Any, user_id: str | None) -> embedders.Embedder | None:
    return embedders.make_embedder(p.config["embedding"], app=app, user_id=user_id, workspace_id=p.workspace_id)


def _text_sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()  # noqa: S324 - cache key, not security


def _vector_cache(db: Session, p: RagPipeline, emb: embedders.Embedder | None) -> dict[str, bytes]:
    """Vectors of the pipeline's current chunks by text hash, when they live in the embedder's own space.

    An unchanged passage is never embedded twice: a re-sync or a rebuild only pays for text that changed.
    """
    if emb is None or not p.dim or p.embed_model != emb.name:
        return {}
    rows = db.execute(
        select(RagPipelineChunk.text, RagPipelineChunk.vector)
        .where(RagPipelineChunk.pipeline_id == p.id, RagPipelineChunk.vector.is_not(None))
        .limit(30000)
    ).all()
    return {_text_sha(t): v for t, v in rows}


def _store_chunks(
    db: Session,
    p: RagPipeline,
    doc: RagPipelineDocument,
    pages: list[tuple[int | None, str]],
    emb: embedders.Embedder | None,
    *,
    reuse: dict[str, bytes] | None = None,
    stats: dict[str, int] | None = None,
) -> int:
    chunks = policies.chunk(pages, p.config["chunking"])
    if not chunks:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_no_text", "no readable text was found in this document")
    packed: list[bytes | None] = [None] * len(chunks)
    if emb is not None:
        reuse = reuse or {}
        shas = [_text_sha(c.text) for c in chunks]
        todo = [i for i, h in enumerate(shas) if h not in reuse]
        for i, h in enumerate(shas):
            if h in reuse:
                packed[i] = reuse[h]
        if todo:
            vecs = embedders.embed_checked(emb, [chunks[i].text for i in todo])
            if p.dim is not None and p.dim != int(vecs.shape[1]) and counts(db, p.id)["chunks"] > 0:
                raise ApiError(
                    status.HTTP_409_CONFLICT, "ragops_embedding_dim_changed", "the embedding size changed: rebuild the pipeline first"
                )
            p.dim, p.embed_model = int(vecs.shape[1]), emb.name
            for j, i in enumerate(todo):
                packed[i] = embedders_pack(vecs[j])
                reuse[shas[i]] = packed[i]  # type: ignore[assignment]
        elif not p.dim and packed[0] is not None:
            p.dim, p.embed_model = len(packed[0]) // 4, emb.name
        if stats is not None:
            stats["embedded"] = stats.get("embedded", 0) + len(todo)
            stats["reused"] = stats.get("reused", 0) + len(chunks) - len(todo)
    for i, c in enumerate(chunks):
        db.add(
            RagPipelineChunk(
                pipeline_id=p.id,
                document_id=doc.id,
                ordinal=c.ordinal,
                page=c.page,
                text=c.text,
                terms=c.terms,
                n_terms=sum(c.terms.values()),
                vector=packed[i],
            )
        )
    return len(chunks)


def embedders_pack(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype="<f4").tobytes()


def add_document(
    db: Session,
    p: RagPipeline,
    *,
    user_id: str | None,
    app: Any,
    name: str,
    source: str,
    kind: str,
    pages: list[tuple[int | None, str]],
    sha: str,
    meta: dict[str, Any] | None = None,
    reindex_now: bool = True,
    reuse: dict[str, bytes] | None = None,
    stats: dict[str, int] | None = None,
) -> RagPipelineDocument:
    caps = caps_for(db, p.workspace_id)
    use = counts(db, p.id)
    if use["documents"] >= caps.documents_per_pipeline:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ragops_quota_documents",
            f"this pipeline has {caps.documents_per_pipeline} documents, the most it can have: remove one first",
            max_documents=caps.documents_per_pipeline,
        )
    if db.scalar(select(RagPipelineDocument.id).where(RagPipelineDocument.pipeline_id == p.id, RagPipelineDocument.sha256 == sha)):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_document_duplicate", "this document is already in the pipeline")
    emb = _make_embedder(db, p, app, user_id)
    doc = RagPipelineDocument(
        pipeline_id=p.id,
        name=_display(name),
        source=source,
        kind=kind,
        sha256=sha,
        pages=[[pg, t] for pg, t in pages],
        char_count=sum(len(t) for _pg, t in pages),
        chunk_count=0,
        meta=policies.check_meta(meta),
        created_by=user_id,
    )
    db.add(doc)
    db.flush()
    n = _store_chunks(db, p, doc, pages, emb, reuse=reuse, stats=stats)
    if use["chunks"] + n > caps.chunks_per_pipeline:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ragops_quota_chunks",
            f"this document does not fit: a pipeline holds {caps.chunks_per_pipeline} passages at most",
            max_chunks=caps.chunks_per_pipeline,
        )
    doc.chunk_count = n
    db.commit()
    if reindex_now:
        reindex(db, p)
    db.refresh(doc)
    return doc


def replace_document(
    db: Session,
    p: RagPipeline,
    doc: RagPipelineDocument,
    *,
    user_id: str | None,
    app: Any,
    pages: list[tuple[int | None, str]],
    sha: str,
    meta: dict[str, Any] | None = None,
    reindex_now: bool = True,
    reuse: dict[str, bytes] | None = None,
    stats: dict[str, int] | None = None,
) -> RagPipelineDocument:
    """Swap the text of one document (a source's page changed): only changed passages are embedded again."""
    caps = caps_for(db, p.workspace_id)
    emb = _make_embedder(db, p, app, user_id)
    others = counts(db, p.id)["chunks"] - int(doc.chunk_count or 0)
    db.execute(delete(RagPipelineChunk).where(RagPipelineChunk.document_id == doc.id))
    db.flush()
    doc.pages, doc.sha256 = [[pg, t] for pg, t in pages], sha
    doc.char_count = sum(len(t) for _pg, t in pages)
    if meta is not None:
        doc.meta = policies.check_meta(meta)
    try:
        n = _store_chunks(db, p, doc, pages, emb, reuse=reuse, stats=stats)
        if others + n > caps.chunks_per_pipeline:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "ragops_quota_chunks",
                f"this document does not fit: a pipeline holds {caps.chunks_per_pipeline} passages at most",
                max_chunks=caps.chunks_per_pipeline,
            )
    except Exception:
        db.rollback()
        raise
    doc.chunk_count = n
    db.commit()
    if reindex_now:
        reindex(db, p)
    db.refresh(doc)
    return doc


def _display(filename: str) -> str:
    base = re.split(r"[\/]", filename or "")[-1]
    return (clean(base).replace("\n", " ").strip() or "document")[:200]


def add_upload(db: Session, p: RagPipeline, *, user_id: str | None, app: Any, filename: str, raw: bytes) -> RagPipelineDocument:
    from pycaret_server.rag.errors import RagError

    s = get_settings()
    if not raw:
        raise RagError("rag_file_empty", "the file is empty", 422)
    if len(raw) > s.rag_max_file_bytes:
        raise RagError("rag_file_too_large", f"the file is larger than {s.rag_max_file_bytes // (1024 * 1024)} MB", 413,
                       max_mb=s.rag_max_file_bytes // (1024 * 1024))  # fmt: skip
    kind = parse.kind_of(filename, raw)
    pages = parse.extract(raw, kind)
    return add_document(
        db, p, user_id=user_id, app=app, name=filename, source="upload", kind=kind, pages=pages,
        sha=hashlib.sha256(raw).hexdigest(),
    )  # fmt: skip


def add_text(db: Session, p: RagPipeline, *, user_id: str | None, app: Any, name: str, text: str) -> RagPipelineDocument:
    s = get_settings()
    body = clean(text or "")
    if not body:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_no_text", "no readable text was found in this document")
    if len(body) > s.rag_max_chars:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "rag_too_much_text",
            f"the document has more text than allowed ({s.rag_max_chars} characters)", max_chars=s.rag_max_chars,
        )  # fmt: skip
    return add_document(
        db, p, user_id=user_id, app=app, name=name, source="text", kind="txt", pages=[(None, body)],
        sha=hashlib.sha256(body.encode("utf-8")).hexdigest(),
    )  # fmt: skip


def add_from_knowledge(
    db: Session, p: RagPipeline, *, user_id: str | None, app: Any, document_ids: list[str] | None
) -> list[RagPipelineDocument]:
    """Copy documents of the workspace knowledge base into the pipeline (their stored passages become its text)."""
    stmt = select(RagDocument).where(RagDocument.workspace_id == p.workspace_id)
    if document_ids:
        stmt = stmt.where(RagDocument.id.in_(document_ids))
    docs = list(db.scalars(stmt.order_by(RagDocument.name)))
    if not docs:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rag_document_not_found", "document not found")
    out: list[RagPipelineDocument] = []
    for d in docs:
        rows = db.execute(
            select(RagChunk.page, RagChunk.text).where(RagChunk.document_id == d.id).order_by(RagChunk.ordinal)
        ).all()
        by_page: dict[int | None, list[str]] = {}
        for pg, tx in rows:
            by_page.setdefault(pg, []).append(tx)
        pages = [(pg, "\n\n".join(txs)) for pg, txs in by_page.items()]
        if not pages:
            continue
        try:
            out.append(
                add_document(db, p, user_id=user_id, app=app, name=d.name, source="knowledge", kind=d.kind, pages=pages, sha=d.sha256)
            )
        except ApiError as exc:
            if exc.code != "ragops_document_duplicate":
                raise
    return out


def remove_document(db: Session, p: RagPipeline, doc_id: str, *, reindex_now: bool = True) -> None:
    doc = db.get(RagPipelineDocument, doc_id)
    if doc is None or doc.pipeline_id != p.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_document_not_found", "document not found")
    db.execute(delete(RagPipelineChunk).where(RagPipelineChunk.document_id == doc.id))
    db.delete(doc)
    db.commit()
    if reindex_now:
        reindex(db, p)


# ----------------------------------------------------------------- indexes


def reindex(db: Session, p: RagPipeline) -> RagPipeline:
    """Refresh the index after chunks changed (no re-embedding): bump the version, rebuild pgvector."""
    c = counts(db, p.id)
    p.index_version = (p.index_version or 0) + 1
    vindex.forget(p.id)
    lexical.forget(p.id)
    if c["chunks"] == 0:
        vindex.pg_drop(db, p.id)
        p.status, p.index_backend, p.built_at = "empty", None, None
        db.commit()
        return p
    backend = "exact"
    if p.config["embedding"]["kind"] != "none" and p.dim:
        backend = vindex.choose_backend(db, p.config["index"]["backend"], p.dim)
        if backend == "pgvector":
            rows = db.execute(
                select(RagPipelineChunk.id, RagPipelineChunk.vector).where(
                    RagPipelineChunk.pipeline_id == p.id, RagPipelineChunk.vector.is_not(None)
                )
            ).all()
            try:
                vindex.pg_build(
                    db, p.id, [r[0] for r in rows], np.vstack([np.frombuffer(r[1], dtype="<f4") for r in rows])
                )
            except Exception:  # noqa: BLE001 - the extension is optional: any failure means a local index
                db.rollback()
                _log.warning("pgvector build failed for pipeline %s; using a local index", p.id, exc_info=True)
                backend = "hnswlib" if vindex.hnswlib_available() else "exact"
                db.refresh(p)
    if p.config["embedding"]["kind"] == "none":
        backend = "keyword"
    p.index_backend, p.status, p.built_at = backend, "ready", datetime.now(UTC)
    db.commit()
    return p


def rebuild(db: Session, p: RagPipeline, *, app: Any, user_id: str | None) -> RagPipeline:
    """Re-cut every document with the current chunking policy, re-embed, and rebuild the index."""
    docs = list(db.scalars(select(RagPipelineDocument).where(RagPipelineDocument.pipeline_id == p.id).order_by(RagPipelineDocument.created_at)))
    emb = _make_embedder(db, p, app, user_id)
    caps = caps_for(db, p.workspace_id)
    reuse = _vector_cache(db, p, emb)  # unchanged passages keep their vectors (same embedder, same text)
    stats: dict[str, int] = {}
    db.execute(delete(RagPipelineChunk).where(RagPipelineChunk.pipeline_id == p.id))
    keep_dim, keep_model = p.dim, p.embed_model
    p.dim = p.embed_model = None  # type: ignore[assignment]
    if reuse:
        p.dim, p.embed_model = keep_dim, keep_model
    total = 0
    try:
        for d in docs:
            pages = [(pg, tx) for pg, tx in d.pages]
            d.chunk_count = _store_chunks(db, p, d, pages, emb, reuse=reuse, stats=stats)
            total += d.chunk_count
            if total > caps.chunks_per_pipeline:
                raise ApiError(
                    status.HTTP_409_CONFLICT, "ragops_quota_chunks",
                    f"this document does not fit: a pipeline holds {caps.chunks_per_pipeline} passages at most",
                    max_chunks=caps.chunks_per_pipeline,
                )  # fmt: skip
        db.commit()
    except Exception:
        db.rollback()
        p = get_pipeline(db, p.id)
        p.status = "failed"
        db.commit()
        raise
    p = reindex(db, p)
    _log.info("pipeline %s rebuilt: %s", p.id, stats)
    return p


# --------------------------------------------------------------- retrieval


@dataclass
class Retrieval:
    passages: list[dict[str, Any]]
    backend: str
    mode: str
    took_ms: int
    rerank: dict[str, Any] | None = None
    filtered: int | None = None


def _lex(db: Session, p: RagPipeline) -> lexical.LexIndex:
    idx = lexical.cached(p.id, p.index_version)
    if idx is None:
        rows = db.execute(
            select(RagPipelineChunk.id, RagPipelineChunk.terms, RagPipelineChunk.n_terms)
            .where(RagPipelineChunk.pipeline_id == p.id)
            .order_by(RagPipelineChunk.id)
        ).all()
        idx = lexical.LexIndex.build([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows])
        lexical.put(p.id, p.index_version, idx)
    return idx


def _local(db: Session, p: RagPipeline, backend: str) -> vindex.LocalIndex:
    idx = vindex.cached(p.id, p.index_version)
    if idx is None:
        rows = db.execute(
            select(RagPipelineChunk.id, RagPipelineChunk.vector)
            .where(RagPipelineChunk.pipeline_id == p.id, RagPipelineChunk.vector.is_not(None))
            .order_by(RagPipelineChunk.id)
        ).all()
        ids = [r[0] for r in rows]
        mat = np.vstack([np.frombuffer(r[1], dtype="<f4") for r in rows]) if rows else np.zeros((0, p.dim or 2), np.float32)
        idx = vindex.build_local(ids, mat, backend)
        vindex.put(p.id, p.index_version, idx)
    return idx


def _dense(db: Session, p: RagPipeline, qvec: np.ndarray, k: int) -> list[tuple[str, float]]:
    backend = p.index_backend or "exact"
    if backend == "pgvector":
        try:
            return vindex.pg_search(db, p.id, qvec, k)
        except Exception:  # noqa: BLE001 - e.g. restored on a server without the extension
            db.rollback()
            backend = "exact"
    return _local(db, p, backend).search(qvec, k)


def retrieve(
    db: Session,
    p: RagPipeline,
    query: str,
    *,
    app: Any,
    user_id: str | None,
    top_k: int | None = None,
    mode: str | None = None,
    filters: dict[str, Any] | None = None,
    rerank: dict[str, Any] | None = None,
) -> Retrieval:
    t0 = time.perf_counter()
    if p.status not in ("ready",):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ragops_pipeline_not_ready",
            "the pipeline has no documents yet, or its policy changed and it needs a rebuild",
        )
    cfg = p.config
    r = cfg["retrieval"]
    k = int(top_k or r["top_k"])
    mode = mode or r["mode"]
    if mode not in policies.RETRIEVAL_MODES:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_config_invalid", "retrieval.mode is not valid")
    if mode != "keyword" and cfg["embedding"]["kind"] == "none":
        mode = "keyword"
    filters = policies.check_filters(filters)
    rr = policies.normalize_config({"retrieval": {"rerank": rerank}}, base=cfg)["retrieval"]["rerank"] if rerank is not None else r.get("rerank") or {"kind": "none"}
    allowed: set[str] | None = None
    over = max(k * 4, 20, int(rr.get("top_n") or 0) * 2 if rr.get("kind", "none") != "none" else 0)
    if filters:
        docs = db.execute(
            select(RagPipelineDocument.id, RagPipelineDocument.name, RagPipelineDocument.kind, RagPipelineDocument.source, RagPipelineDocument.meta)
            .where(RagPipelineDocument.pipeline_id == p.id)
        ).all()
        keep = [d[0] for d in docs if policies.doc_matches(filters, name=d[1], kind=d[2], source=d[3], meta=d[4])]
        allowed = set(db.scalars(select(RagPipelineChunk.id).where(RagPipelineChunk.document_id.in_(keep)))) if keep else set()
        over = max(over, min(max(len(allowed) * 2, 20), 5000)) if allowed else over
    lex_hits: list[tuple[str, float, float]] = []
    if mode in ("keyword", "hybrid"):
        lex_hits = _lex(db, p).search(query, over)
    dense_hits: list[tuple[str, float]] = []
    if mode in ("dense", "hybrid"):
        emb = _make_embedder(db, p, app, user_id)
        assert emb is not None  # noqa: S101 - mode was downgraded above when there is no embedder
        qvec = embedders.embed_checked(emb, [query])[0]
        if p.dim and qvec.shape[0] == p.dim:
            dense_hits = _dense(db, p, qvec, over)
    if allowed is not None:
        lex_hits = [h for h in lex_hits if h[0] in allowed]
        dense_hits = [h for h in dense_hits if h[0] in allowed]
    cos = dict(dense_hits)
    bm = {i: (b, c) for i, b, c in lex_hits}
    r_lex = {i: n for n, (i, _b, _c) in enumerate(lex_hits)}
    r_den = {i: n for n, (i, _s) in enumerate(dense_hits)}
    ids = list(dict.fromkeys([*r_lex, *r_den]))
    min_score = r.get("min_score")
    scored: list[tuple[str, float]] = []
    for i in ids:
        b, c = bm.get(i, (0.0, 0.0))
        s = cos.get(i)
        if min_score is not None:
            ok = (c >= min_score) if mode == "keyword" else (s is not None and s >= min_score) if mode == "dense" else (c >= min_score or (s is not None and s >= min_score))
            if not ok:
                continue
        if mode == "keyword":
            score = b
        elif mode == "dense":
            score = float(s or 0.0)
        else:
            score = (1.0 / (60 + r_lex[i]) if i in r_lex else 0.0) + (1.0 / (60 + r_den[i]) if i in r_den else 0.0)
        scored.append((i, score))
    scored.sort(key=lambda x: -x[1])
    n_take = max(k, int(rr.get("top_n") or k)) if rr.get("kind", "none") != "none" else k
    top = scored[:n_take]
    rows = {
        c.id: (c, d)
        for c, d in db.execute(
            select(RagPipelineChunk, RagPipelineDocument)
            .join(RagPipelineDocument, RagPipelineDocument.id == RagPipelineChunk.document_id)
            .where(RagPipelineChunk.id.in_([i for i, _ in top]))
        ).all()
    }
    passages = []
    for i, score in top:
        c, d = rows[i]
        b, cov = bm.get(i, (0.0, 0.0))
        passages.append(
            {
                "chunk_id": c.id,
                "document_id": d.id,
                "document": d.name,
                "meta": d.meta or None,
                "page": c.page,
                "ordinal": c.ordinal,
                "text": c.text,
                "score": round(score, 5),
                "bm25": round(b, 4) if i in bm else None,
                "coverage": round(cov, 3) if i in bm else None,
                "cosine": round(cos[i], 4) if i in cos else None,
            }
        )
    info = None
    if rr.get("kind", "none") != "none" and passages:
        from pycaret_server.ragops import rerank as rerank_mod

        passages, info = rerank_mod.rerank(rr, query, passages, app=app, user_id=user_id, workspace_id=p.workspace_id)
    passages = passages[:k]
    return Retrieval(
        passages, p.index_backend or "exact", mode, int((time.perf_counter() - t0) * 1000),
        rerank=info, filtered=None if allowed is None else len(allowed),
    )  # fmt: skip


# ------------------------------------------------------------------ deploy


def deploy(db: Session, p: RagPipeline, serve_name: str | None) -> RagPipeline:
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    if p.status != "ready":
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_pipeline_not_ready", "the pipeline has no documents yet, or its policy changed and it needs a rebuild")
    if not p.config["generation"].get("endpoint"):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_generation_endpoint_missing", "choose the gateway endpoint that writes the answers first")
    name = (serve_name or p.name).strip().lower()
    if not _BAD_SERVE.match(name):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_name_invalid", "use lowercase letters, digits, dots, dashes and underscores (1 to 64 characters)")
    if db.scalar(select(LlmEndpoint.id).where(LlmEndpoint.workspace_id == p.workspace_id, LlmEndpoint.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_serve_name_taken", "an LLM endpoint already uses this name")
    other = db.scalar(
        select(RagPipeline.id).where(
            RagPipeline.workspace_id == p.workspace_id, RagPipeline.serve_name == name, RagPipeline.deployed.is_(True), RagPipeline.id != p.id
        )
    )
    if other:
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_serve_name_taken", "an LLM endpoint already uses this name")
    p.deployed, p.serve_name = True, name
    db.commit()
    db.refresh(p)
    return p


def undeploy(db: Session, p: RagPipeline) -> RagPipeline:
    p.deployed = False
    db.commit()
    db.refresh(p)
    return p
