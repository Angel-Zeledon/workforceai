"""Ask your documents: a workspace knowledge base answered with cited passages.

  GET    /workspaces/{ws}/knowledge                       counts, quotas, whether a model is set up
  GET    /workspaces/{ws}/knowledge/documents             the documents
  POST   /workspaces/{ws}/knowledge/documents             add a PDF, DOCX, TXT or MD file (writers)
  DELETE /workspaces/{ws}/knowledge/documents/{id}        delete it and all its passages (writers)
  POST   /llm/workspaces/{ws}/knowledge/ask               ask a question (any member; not demo)

Files are read in a bounded child process; only the extracted text is kept. Answers are
advisory: the model sees numbered passages as quoted data, has no tools, and its text is
validated (it must cite passages that exist) and shown as plain text.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import RagDocument, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.llm.router import get_router, setting_usable
from pycaret_server.rag import answer as rag_answer
from pycaret_server.rag import embedder as emb
from pycaret_server.rag import service
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["knowledge"])

_EXCERPT = 400


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000, description="Your question, in your own words.")
    document_ids: list[str] | None = Field(
        default=None, max_length=50, description="Search only these documents (default: all)."
    )


def _doc(d: RagDocument) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "kind": d.kind,
        "size_bytes": d.size_bytes,
        "pages": d.pages,
        "chunk_count": d.chunk_count,
        "char_count": d.char_count,
        "dense": d.dense,
        "created_at": d.created_at,
    }


def _own_doc(db: Session, workspace_id: str, doc_id: str) -> RagDocument:
    d = db.get(RagDocument, doc_id)
    if d is None or d.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rag_document_not_found", "document not found")
    return d


def llm_available(db: Session, workspace_id: str) -> bool:
    return setting_usable(get_router().get_active_setting(db, workspace_id))


def _excerpt(text: str) -> str:
    return text if len(text) <= _EXCERPT else text[:_EXCERPT].rsplit(" ", 1)[0] + "..."


@router.get("/workspaces/{workspace_id}/knowledge")
def knowledge_summary(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Document and passage counts, the limits, and whether a model is set up to answer."""
    member = _require_access(user, db, workspace_id)
    s = get_settings()
    writable = member is None or member.role not in ("viewer", "service_account")
    return {
        **service.usage(db, workspace_id),
        "limits": {
            "max_documents": s.rag_max_documents,
            "max_chunks": s.rag_max_chunks_workspace,
            "max_file_mb": s.rag_max_file_bytes // (1024 * 1024),
            "max_pages": s.rag_max_pages,
            "kinds": ["pdf", "docx", "html", "txt", "md"],
            "max_question_chars": s.rag_question_max_chars,
        },
        "llm_available": llm_available(db, workspace_id),
        "retrieval": "hybrid" if emb.get_embedder() is not None else "keyword",
        "can_write": bool(writable),
    }


@router.get("/workspaces/{workspace_id}/knowledge/documents")
def list_documents(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """The documents of the knowledge base, newest first."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(RagDocument)
        .where(RagDocument.workspace_id == workspace_id)
        .order_by(RagDocument.created_at.desc(), RagDocument.id)
    ).all()
    return [_doc(d) for d in rows]


@router.post("/workspaces/{workspace_id}/knowledge/documents", status_code=status.HTTP_201_CREATED)
def add_document(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(description="A PDF, DOCX, TXT or MD file.")],
) -> dict[str, Any]:
    """Read, split and index a file. Needs a workspace role that can write; not for demo accounts.

    PDFs with only scanned images, password-protected PDFs and documents with macros are refused.
    """
    require_workspace_writer(user, db, workspace_id)
    s = get_settings()
    enforce_limit(
        request, "rag_upload", user.id, s.rate_limit_rag_upload_user, s.rate_limit_rag_upload_window_seconds
    )
    raw = file.file.read(s.rag_max_file_bytes + 1)
    doc = service.index_document(
        db, workspace_id=workspace_id, user_id=user.id, filename=file.filename or "document", raw=raw
    )
    from pycaret_server.ragops import knowledge_bridge

    knowledge_bridge.mirror(db, workspace_id, doc.id, app=request.app, user_id=user.id)
    return _doc(doc)


@router.delete(
    "/workspaces/{workspace_id}/knowledge/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_document(
    workspace_id: str,
    document_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete a document with all its passages and vectors. Needs a workspace role that can write."""
    require_workspace_writer(user, db, workspace_id)
    doc = _own_doc(db, workspace_id, document_id)
    sha = doc.sha256
    service.delete_document(db, doc)
    from pycaret_server.ragops import knowledge_bridge

    knowledge_bridge.unmirror(db, workspace_id, sha)


@router.post("/llm/workspaces/{workspace_id}/knowledge/ask")
def ask(
    workspace_id: str,
    body: AskBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Answer a question from the documents, with numbered citations; advisory.

    Any workspace member may ask (viewers included); questions are rate limited per user and per
    workspace per day. When no passage is a good match the reply is ``no_answer`` and the model
    is not called.
    """
    _require_access(user, db, workspace_id)
    s = get_settings()
    question = " ".join(body.question.split())
    if not question:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "rag_question_empty", "ask something")
    if len(question) > s.rag_question_max_chars:
        question = question[: s.rag_question_max_chars]
    enforce_limit(request, "rag", user.id, s.rate_limit_rag_ask_user, s.rate_limit_rag_ask_window_seconds)
    if not llm_available(db, workspace_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "rag_llm_unavailable",
            "no AI model is set up for this workspace",
        )
    docs = body.document_ids
    if docs:
        own = set(db.scalars(select(RagDocument.id).where(RagDocument.workspace_id == workspace_id)).all())
        docs = [d for d in docs if d in own]
        if not docs:
            raise ApiError(status.HTTP_404_NOT_FOUND, "rag_document_not_found", "document not found")
    from pycaret_server.genai.tracer import platform_trace

    # Traced (genai): a "chain" trace with the retrieval step and the model call as children.
    # Like the audit row of this call, the trace keeps no question, passage or answer text
    # (any member may ask, every member reads traces): only steps, timings, document names,
    # scores and the outcome.
    with platform_trace(workspace_id, "Ask your documents", "chain") as tr:
        reply = _answer(request, db, user, workspace_id, question, docs, s)
        if tr is not None:
            tr.set("mymlflow.rag.status", reply["status"])
            tr.set("mymlflow.rag.reason", reply.get("reason") or "")
            tr.set("mymlflow.redacted", True)
        return reply


def _answer(
    request: Request, db: Session, user: Any, workspace_id: str, question: str,
    docs: list[str] | None, s: Any,
) -> dict[str, Any]:  # fmt: skip
    from pycaret_server.genai.tracer import span as trace_span

    with trace_span("Retrieve passages", "retrieval") as sp:
        got = service.retrieve(db, workspace_id, question, docs)
        if sp is not None:
            sp.set_output([
                {"document": p["document"], "page": p["page"], "score": p["score"]} for p in got.passages
            ])  # fmt: skip
            sp.set("retrieval.mode", "hybrid" if got.dense else "keyword")
            sp.set("retrieval.strong", bool(got.strong))
    retrieval = "hybrid" if got.dense else "keyword"
    if not got.passages:
        reason = "no_documents" if service.usage(db, workspace_id)["chunks"] == 0 else "weak_retrieval"
        return _reply("no_answer", reason, None, [], None, None, retrieval)
    if not got.strong:
        return _reply("no_answer", "weak_retrieval", None, got.passages, None, None, retrieval)

    def charge_workspace() -> None:
        enforce_limit(request, "rag_ws_day", workspace_id, s.rag_llm_daily_workspace, 86400)

    def charge_call() -> None:
        enforce_limit(request, "llm", user.id, s.rate_limit_llm_user, s.rate_limit_llm_window_seconds)
        charge_workspace()

    charge_workspace()
    passages = [
        rag_answer.Passage(i + 1, p["document"], p["page"], p["text"]) for i, p in enumerate(got.passages)
    ]
    try:
        ans = rag_answer.ask_model(
            db,
            workspace_id=workspace_id,
            user_id=user.id,
            question=question,
            passages=passages,
            max_chars=s.rag_context_chars,
            language=request_language(request),
            charge=charge_call,
        )
    except rag_answer.AnswerError as exc:
        if exc.kind == "unavailable":
            raise ApiError(
                status.HTTP_409_CONFLICT, "rag_llm_unavailable", "no AI model is set up for this workspace"
            ) from exc
        if exc.kind == "unusable":
            raise ApiError(
                status.HTTP_502_BAD_GATEWAY,
                "rag_llm_unusable",
                "the AI model did not return a usable answer; try rephrasing",
            ) from exc
        raise ApiError(status.HTTP_502_BAD_GATEWAY, "rag_llm_failed", "the AI model call failed") from exc
    if not ans.can_answer:
        return _reply("no_answer", "model_declined", None, got.passages, None, ans.model, retrieval)
    return _reply("answered", None, ans, got.passages, ans.citations, ans.model, retrieval)


def _reply(
    state: str,
    reason: str | None,
    ans: rag_answer.Answer | None,
    passages: list[dict[str, Any]],
    cited: list[int] | None,
    model: str | None,
    retrieval: str,
) -> dict[str, Any]:
    cited = cited or []
    return {
        "status": state,
        "reason": reason,
        "answer": ans.text if ans else None,
        "note": ans.note if ans else None,
        "risk_flags": ans.flags if ans else [],
        "sources": [
            {
                "n": i + 1,
                "document_id": p["document_id"],
                "document": p["document"],
                "page": p["page"],
                "ordinal": p["ordinal"],
                "excerpt": _excerpt(p["text"]),
                "cited": (i + 1) in cited,
            }
            for i, p in enumerate(passages)
        ],
        "model": model,
        "retrieval": retrieval,
        "advisory": True,
    }
