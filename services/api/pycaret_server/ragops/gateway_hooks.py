"""What the gateway does for a deployed RAG pipeline: answer ``model=<serve name>`` calls.

The caller sends a normal chat completion whose ``model`` is the pipeline's serve name. Before the
usual path (authorize, rate limit, budget, upstream call, usage row), :func:`maybe_rewrite` retrieves
passages for the last user message, puts them in the system message as quoted data and points the
request at the pipeline's generation endpoint. Everything after that is the generation endpoint's own
path, so its budget, caps, guardrails and usage rows apply; the answer gets a ``rag`` field with the
sources.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.ragops import generation, service
from pycaret_server.ragops.models import RagPipeline


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def deployed_names(db: Session, workspace_id: str) -> list[RagPipeline]:
    return list(
        db.scalars(
            select(RagPipeline)
            .where(RagPipeline.workspace_id == workspace_id, RagPipeline.deployed.is_(True))
            .order_by(RagPipeline.serve_name)
        )
    )


def maybe_rewrite(
    db: Session, app: Any, user: Any, api_key_id: str | None, workspace_header: str | None, req: dict[str, Any], alias: str
) -> dict[str, Any] | None:
    """``rag_meta`` when ``alias`` is a deployed pipeline (``req`` is rewritten in place), else ``None``."""
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.llm_endpoints import core

    try:
        ws = core.workspace_of(db, api_key_id, workspace_header)
    except ApiError:
        return None  # prepare() raises the same error with its own context
    p = db.scalar(
        select(RagPipeline).where(
            RagPipeline.workspace_id == ws, RagPipeline.serve_name == alias, RagPipeline.deployed.is_(True)
        )
    )
    if p is None:
        return None
    _require_access(user, db, ws)
    msgs = [m for m in req["messages"] if isinstance(m, dict)]
    last = next((i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None)
    question = _text(msgs[last].get("content")).strip() if last is not None else ""
    if not question:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "llm_invalid_request", "send a user message with the question")
    history = [
        {"role": m["role"], "content": _text(m.get("content"))}
        for m in msgs[:last]
        if m.get("role") in ("user", "assistant") and _text(m.get("content"))
    ]
    caller_system = "\n\n".join(_text(m.get("content")) for m in msgs if m.get("role") == "system").strip()
    res = service.retrieve(db, p, question, app=app, user_id=user.id)
    built, used, ref = generation.build_messages(db, p, question, res.passages, history)
    if caller_system:
        built[0]["content"] = caller_system[:4000] + "\n\n" + built[0]["content"]
    g = p.config["generation"]
    req["model"] = g["endpoint"]
    req["messages"] = built
    req.setdefault("max_tokens", int(g["max_tokens"]))
    sources = [
        {"n": u["n"], "document": u["document"], "page": u.get("page"), "chunk_id": u["chunk_id"], "score": u["score"]}
        for u in used
    ]
    return {
        "pipeline": p.serve_name,
        "pipeline_id": p.id,
        "chunk_ids": [u["chunk_id"] for u in used],
        "sources": sources,
        "prompt": ref,
        "allowed": [u["n"] for u in used],
    }
