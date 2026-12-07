"""Index a document into the knowledge base, retrieve passages for a question."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import RagChunk, RagDocument
from pycaret_server.rag import embedder as emb
from pycaret_server.rag import parse, retrieval
from pycaret_server.rag.chunker import chunk_pages, clean
from pycaret_server.rag.errors import RagError

_log = logging.getLogger(__name__)
_BATCH = 32


def display_name(filename: str) -> str:
    """A safe display name: no path, no control characters, capped."""
    base = re.split(r"[\/]", filename or "")[-1]
    base = clean(base).replace("\n", " ").strip() or "document"
    return base[:200]


def usage(db: Session, workspace_id: str) -> dict[str, int]:
    docs = db.scalar(select(func.count()).select_from(RagDocument).where(RagDocument.workspace_id == workspace_id))
    chunks = db.scalar(select(func.count()).select_from(RagChunk).where(RagChunk.workspace_id == workspace_id))
    return {"documents": int(docs or 0), "chunks": int(chunks or 0)}


def index_document(db: Session, *, workspace_id: str, user_id: str | None, filename: str, raw: bytes) -> RagDocument:
    s = get_settings()
    if not raw:
        raise RagError("rag_file_empty", "the file is empty", 422)
    if len(raw) > s.rag_max_file_bytes:
        raise RagError(
            "rag_file_too_large",
            f"the file is larger than {s.rag_max_file_bytes // (1024 * 1024)} MB",
            413,
            max_mb=s.rag_max_file_bytes // (1024 * 1024),
        )
    kind = parse.kind_of(filename, raw)
    sha = hashlib.sha256(raw).hexdigest()
    if db.scalar(select(RagDocument.id).where(RagDocument.workspace_id == workspace_id, RagDocument.sha256 == sha)):
        raise RagError("rag_document_duplicate", "this document is already in the knowledge base", 409)
    use = usage(db, workspace_id)
    if use["documents"] >= s.rag_max_documents:
        raise RagError(
            "rag_quota_documents",
            f"the knowledge base is full ({s.rag_max_documents} documents): delete one first",
            409,
            max_documents=s.rag_max_documents,
        )
    pages = parse.extract(raw, kind)
    chunks = chunk_pages(pages, s.rag_chunk_chars, s.rag_chunk_overlap)
    if not chunks:
        raise RagError("rag_no_text", "no readable text was found (scanned pages are not supported)", 422)
    if use["chunks"] + len(chunks) > s.rag_max_chunks_workspace:
        raise RagError(
            "rag_quota_chunks",
            "this document does not fit in the space left in the knowledge base: delete another one first",
            409,
            max_chunks=s.rag_max_chunks_workspace,
        )
    vectors, model = _embed([c.text for c in chunks], workspace_id)
    doc = RagDocument(
        workspace_id=workspace_id,
        name=display_name(filename),
        kind=kind,
        size_bytes=len(raw),
        sha256=sha,
        pages=max((p for p, _t in pages if p), default=None),
        chunk_count=len(chunks),
        char_count=sum(len(t) for _p, t in pages),
        dense=vectors is not None,
        created_by=user_id,
    )
    db.add(doc)
    db.flush()
    for i, c in enumerate(chunks):
        db.add(
            RagChunk(
                workspace_id=workspace_id,
                document_id=doc.id,
                ordinal=c.ordinal,
                page=c.page,
                text=c.text,
                terms=c.terms,
                n_terms=sum(c.terms.values()),
                vector=emb.pack(vectors[i]) if vectors is not None else None,
                embed_model=model if vectors is not None else None,
            )
        )
    db.commit()
    db.refresh(doc)
    return doc


def _embed(texts: list[str], workspace_id: str) -> tuple[Any, str | None]:
    e = emb.get_embedder()
    if e is None:
        return None, None
    try:
        import numpy as np

        parts = [e.embed(texts[i : i + _BATCH], workspace_id) for i in range(0, len(texts), _BATCH)]
        return np.vstack(parts), e.name
    except Exception:  # noqa: BLE001 - keyword search still works
        _log.warning("rag: embedding failed, indexing keyword only")
        return None, None


def delete_document(db: Session, doc: RagDocument) -> None:
    """Really delete: chunks (text, terms, vectors) first, then the document row."""
    db.execute(delete(RagChunk).where(RagChunk.document_id == doc.id))
    db.delete(doc)
    db.commit()


@dataclass
class Retrieved:
    strong: bool
    dense: bool
    passages: list[dict[str, Any]]


def retrieve(db: Session, workspace_id: str, question: str, document_ids: list[str] | None = None) -> Retrieved:
    s = get_settings()
    stmt = select(RagChunk.id, RagChunk.terms, RagChunk.n_terms, RagChunk.vector, RagChunk.embed_model).where(
        RagChunk.workspace_id == workspace_id
    )
    if document_ids:
        stmt = stmt.where(RagChunk.document_id.in_(document_ids))
    rows = db.execute(stmt).all()
    e = emb.get_embedder()
    qvec = None
    if e is not None and any(r.vector is not None and r.embed_model == e.name for r in rows):
        try:
            qvec = e.embed([question], workspace_id)[0]
        except Exception:  # noqa: BLE001
            qvec = None
    cands = [
        retrieval.Candidate(
            r.id,
            r.terms,
            r.n_terms,
            emb.unpack(r.vector) if (qvec is not None and r.vector is not None and r.embed_model == e.name) else None,  # type: ignore[union-attr]
        )
        for r in rows
    ]
    hits, dense = retrieval.rank(question, cands, query_vec=qvec)
    strong = retrieval.is_strong(hits, s.rag_min_coverage, s.rag_min_cosine)
    top = hits[: s.rag_top_k]
    by_id = {
        c.id: (c, d)
        for c, d in db.execute(
            select(RagChunk, RagDocument)
            .join(RagDocument, RagDocument.id == RagChunk.document_id)
            .where(RagChunk.id.in_([h.id for h in top]))
        ).all()
    }
    passages = []
    for h in top:
        c, d = by_id[h.id]
        passages.append(
            {
                "chunk_id": c.id,
                "document_id": d.id,
                "document": d.name,
                "page": c.page,
                "ordinal": c.ordinal,
                "text": c.text,
                "score": round(h.score, 5),
                "coverage": round(h.coverage, 3),
            }
        )
    return Retrieved(strong, dense, passages)
