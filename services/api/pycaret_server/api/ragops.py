"""RAG pipeline builder: policies, documents, index, retrieval, answers, evaluation and deployment.

  GET    /workspaces/{ws}/ragops/summary                       caps, index backends available, embedders
  GET    /workspaces/{ws}/ragops/pipelines                     the pipelines
  POST   /workspaces/{ws}/ragops/pipelines                     create one (writers)
  GET    /ragops/pipelines/{id}                                one pipeline with its index state
  PATCH  /ragops/pipelines/{id}                                change description or policies (writers)
  DELETE /ragops/pipelines/{id}                                delete it with its documents and passages
  GET    /ragops/pipelines/{id}/documents                      its documents
  POST   /ragops/pipelines/{id}/documents                      add a PDF, DOCX, TXT or MD file
  POST   /ragops/pipelines/{id}/documents/text                 add pasted text
  POST   /ragops/pipelines/{id}/documents/from-knowledge       copy knowledge-base documents
  DELETE /ragops/pipelines/{id}/documents/{doc}                remove one
  POST   /ragops/pipelines/{id}/rebuild                        re-cut, re-embed and re-index
  POST   /ragops/pipelines/{id}/query                          retrieve passages (no model call)
  POST   /ragops/pipelines/{id}/ask                            retrieve and answer through the gateway
  POST   /ragops/pipelines/{id}/deploy | DELETE                serve it on the LLM gateway as ``model=<name>``
  GET|POST /workspaces/{ws}/ragops/eval-sets, GET|PUT|DELETE /ragops/eval-sets/{id}
  POST   /ragops/pipelines/{id}/evaluate                       recall@k, MRR, nDCG and judges over an eval set
  GET    /workspaces/{ws}/ragops/runs, GET /ragops/runs/{id}, POST /ragops/runs/{id}/cancel

Answers are advisory: passages are quoted data, the model has no tools and its text is cleaned.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import RagDocument, get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import tracer
from pycaret_server.ragops import evaluation, generation, judges, policies, runs, service, vindex
from pycaret_server.ragops.limits import caps_for
from pycaret_server.ragops.models import RagEvalSet, RagOpsRun, RagPipelineDocument
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["rag-pipelines"])


def _enabled() -> None:
    if not get_settings().ragops_enabled:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_disabled", "RAG pipelines are not enabled on this server")


def reader(user: Any, db: Session, workspace_id: str) -> None:
    _enabled()
    _require_access(user, db, workspace_id)


def writer(user: Any, db: Session, workspace_id: str) -> None:
    _enabled()
    require_workspace_writer(user, db, workspace_id)
    if demo.is_demo(user):
        raise ApiError(status.HTTP_403_FORBIDDEN, "ragops_demo_blocked", "demo accounts cannot change RAG pipelines")


class PipelineCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64, description="Lowercase letters, digits, dots, dashes, underscores.")
    description: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] | None = Field(
        default=None,
        description="Sections chunking, embedding, index, retrieval and generation; missing keys take the defaults.",
    )


class PipelinePatch(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    config: dict[str, Any] | None = Field(default=None, description="Sections to change; the rest stays as it is.")


class TextBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=2_000_000)


class KnowledgeBody(BaseModel):
    document_ids: list[str] | None = Field(default=None, max_length=100, description="Default: every knowledge-base document.")


class QueryBody(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    mode: str | None = Field(default=None, description="hybrid, dense or keyword; default: the pipeline's.")
    filters: dict[str, Any] | None = Field(
        default=None, description="Metadata filters: {key: value | [values]}; keys are document fields (name, kind, source) or metadata keys."
    )
    rerank: dict[str, Any] | None = Field(default=None, description="Override the pipeline's rerank policy for this query.")


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[dict[str, str]] | None = Field(default=None, max_length=20, description="Earlier user / assistant messages.")
    session_id: str | None = Field(default=None, max_length=120, description="Groups the turns of one conversation in traces.")
    filters: dict[str, Any] | None = Field(default=None, description="Metadata filters, as in `query`.")


class DeployBody(BaseModel):
    serve_name: str | None = Field(default=None, max_length=64, description="Name callers use as `model` (default: the pipeline name).")


class EvalSetBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    # list[Any]: a malformed item gets the coded `ragops_eval_items_invalid` from the service, not pydantic's.
    items: list[Any] = Field(
        description="[{question, expected: [{document?, contains?}], reference_answer?}]"
    )


class EvaluateBody(BaseModel):
    eval_set_id: str
    k_values: list[int] = Field(default_factory=lambda: [1, 3, 5], max_length=6)
    judges: list[str] = Field(default_factory=list, max_length=3, description="groundedness, relevance, correctness.")
    judge_endpoint: str | None = Field(default=None, max_length=64)
    budget_usd: float | None = Field(default=None, gt=0, le=50)


def _pipeline(db: Session, pipeline_id: str, user: Any, *, write: bool = False) -> Any:
    p = service.get_pipeline(db, pipeline_id)
    (writer if write else reader)(user, db, p.workspace_id)
    return p


def _doc_view(d: RagPipelineDocument) -> dict[str, Any]:
    return {
        "id": d.id, "name": d.name, "kind": d.kind, "source": d.source, "chars": d.char_count,
        "chunk_count": d.chunk_count, "created_at": d.created_at, "meta": d.meta or {},
    }  # fmt: skip


# ------------------------------------------------------------------ summary


@router.get("/workspaces/{workspace_id}/ragops/summary", summary="What RAG pipelines can use here")
def summary(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Caps, the vector index backends available on this server, embedding kinds and chunking strategies."""
    reader(user, db, workspace_id)
    from pycaret_server.rag import embedder as legacy
    from pycaret_server.llm.router import get_router, setting_usable

    s = get_settings()
    return {
        "enabled": True,
        "llm_endpoints_enabled": s.llm_endpoints_enabled,
        "caps": caps_for(db, workspace_id).as_dict(),
        "index_backends": vindex.capabilities(db),
        "embedding_kinds": {
            "none": True, "hashing": True, "texts": legacy.get_embedder() is not None, "endpoint": s.llm_endpoints_enabled,
        },
        "chunk_strategies": list(policies.CHUNK_STRATEGIES),
        "retrieval_modes": list(policies.RETRIEVAL_MODES),
        "rerank_kinds": list(policies.RERANK_KINDS),
        "document_kinds": list(__import__("pycaret_server.rag.parse", fromlist=["KINDS"]).KINDS),
        "defaults": policies.DEFAULT_CONFIG,
        "judges": {"answer": list(judges.ANSWER_RUBRICS), "session": list(judges.SESSION_RUBRICS)},
        "llm_available": setting_usable(get_router().get_active_setting(db, workspace_id)),
        "can_write": _can_write(user, db, workspace_id),
        "default_pipeline": _default_pipeline(db, workspace_id),
    }


def _default_pipeline(db: Session, workspace_id: str) -> dict[str, str] | None:
    from pycaret_server.ragops import knowledge_bridge

    p = knowledge_bridge.default_pipeline(db, workspace_id)
    return {"id": p.id, "name": p.name} if p is not None else None


def _can_write(user: Any, db: Session, workspace_id: str) -> bool:
    try:
        require_workspace_writer(user, db, workspace_id)
        return not demo.is_demo(user)
    except ApiError:
        return False


# ---------------------------------------------------------------- pipelines


@router.get("/workspaces/{workspace_id}/ragops/pipelines", summary="List the pipelines of a workspace")
def list_pipelines(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    rows = db.scalars(
        select(service.RagPipeline).where(service.RagPipeline.workspace_id == workspace_id).order_by(service.RagPipeline.name)
    ).all()
    return [service.view(db, p) for p in rows]


@router.post("/workspaces/{workspace_id}/ragops/pipelines", status_code=status.HTTP_201_CREATED, summary="Create a pipeline")
def create_pipeline(workspace_id: str, body: PipelineCreate, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """A pipeline starts empty: add documents, then query or ask. Policies are checked here."""
    writer(user, db, workspace_id)
    p = service.create_pipeline(db, workspace_id, user.id, body.name, body.description, body.config)
    return service.view(db, p)


@router.get("/ragops/pipelines/{pipeline_id}", summary="One pipeline")
def get_pipeline(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return service.view(db, _pipeline(db, pipeline_id, user))


@router.patch("/ragops/pipelines/{pipeline_id}", summary="Change a pipeline")
def patch_pipeline(pipeline_id: str, body: PipelinePatch, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Retrieval and generation changes apply at once; chunking, embedding or index changes mark the pipeline `stale` until rebuilt."""
    p = _pipeline(db, pipeline_id, user, write=True)
    p = service.update_pipeline(db, p, body.description, body.config, set_desc="description" in body.model_fields_set)
    return service.view(db, p)


@router.delete("/ragops/pipelines/{pipeline_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a pipeline")
def delete_pipeline(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    service.delete_pipeline(db, _pipeline(db, pipeline_id, user, write=True))


# ---------------------------------------------------------------- documents


@router.get("/ragops/pipelines/{pipeline_id}/documents", summary="Documents of a pipeline")
def list_documents(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    p = _pipeline(db, pipeline_id, user)
    rows = db.scalars(
        select(RagPipelineDocument).where(RagPipelineDocument.pipeline_id == p.id).order_by(RagPipelineDocument.created_at.desc(), RagPipelineDocument.id)
    ).all()
    return [_doc_view(d) for d in rows]


@router.post("/ragops/pipelines/{pipeline_id}/documents", status_code=status.HTTP_201_CREATED, summary="Add a file")
def add_document(
    pipeline_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(description="A PDF, DOCX, TXT or MD file.")],
) -> dict[str, Any]:  # fmt: skip
    """Read, cut with the pipeline's chunking policy, embed and index a file (read in a bounded child process)."""
    p = _pipeline(db, pipeline_id, user, write=True)
    s = get_settings()
    enforce_limit(request, "rag_upload", user.id, s.rate_limit_rag_upload_user, s.rate_limit_rag_upload_window_seconds)
    raw = file.file.read(s.rag_max_file_bytes + 1)
    d = service.add_upload(db, p, user_id=user.id, app=request.app, filename=file.filename or "document", raw=raw)
    return _doc_view(d)


@router.post("/ragops/pipelines/{pipeline_id}/documents/text", status_code=status.HTTP_201_CREATED, summary="Add pasted text")
def add_text(pipeline_id: str, body: TextBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    p = _pipeline(db, pipeline_id, user, write=True)
    return _doc_view(service.add_text(db, p, user_id=user.id, app=request.app, name=body.name, text=body.text))


@router.post("/ragops/pipelines/{pipeline_id}/documents/from-knowledge", status_code=status.HTTP_201_CREATED, summary="Copy knowledge-base documents")
def add_from_knowledge(pipeline_id: str, body: KnowledgeBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    """Copy documents of the workspace knowledge base (Settings > Knowledge); documents already here are skipped."""
    p = _pipeline(db, pipeline_id, user, write=True)
    own = db.scalars(select(RagDocument.id).where(RagDocument.workspace_id == p.workspace_id)).all()
    ids = [i for i in (body.document_ids or []) if i in set(own)] if body.document_ids else None
    if body.document_ids and not ids:
        raise ApiError(status.HTTP_404_NOT_FOUND, "rag_document_not_found", "document not found")
    return [_doc_view(d) for d in service.add_from_knowledge(db, p, user_id=user.id, app=request.app, document_ids=ids)]


@router.delete("/ragops/pipelines/{pipeline_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a document")
def remove_document(pipeline_id: str, document_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    service.remove_document(db, _pipeline(db, pipeline_id, user, write=True), document_id)


@router.post("/ragops/pipelines/{pipeline_id}/rebuild", summary="Rebuild the index")
def rebuild(pipeline_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Re-cut every document with the current chunking policy, re-embed it and rebuild the vector index."""
    p = _pipeline(db, pipeline_id, user, write=True)
    return service.view(db, service.rebuild(db, p, app=request.app, user_id=user.id))


# --------------------------------------------------------- query and answers


def _limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(request, "rag_ask", user.id, s.rate_limit_rag_ask_user, s.rate_limit_rag_ask_window_seconds)


@router.post("/ragops/pipelines/{pipeline_id}/query", summary="Retrieve passages")
def query(pipeline_id: str, body: QueryBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """The best passages for a query with their scores, and which index served them. No model call."""
    p = _pipeline(db, pipeline_id, user)
    _limit(request, user)
    res = service.retrieve(
        db, p, body.query, app=request.app, user_id=user.id, top_k=body.top_k, mode=body.mode, filters=body.filters, rerank=body.rerank
    )
    return {
        "passages": res.passages, "backend": res.backend, "mode": res.mode, "took_ms": res.took_ms,
        "rerank": res.rerank, "filtered_chunks": res.filtered,
    }  # fmt: skip


@router.post("/ragops/pipelines/{pipeline_id}/ask", summary="Retrieve and answer")
def ask(pipeline_id: str, body: AskBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Answer from the retrieved passages through the pipeline's generation endpoint (its budget, caps and
    guardrails apply). The answer is advisory text with `[n]` markers that point at `sources`."""
    p = _pipeline(db, pipeline_id, user)
    if demo.is_demo(user):
        raise ApiError(status.HTTP_403_FORBIDDEN, "ragops_demo_blocked", "demo accounts cannot change RAG pipelines")
    _limit(request, user)
    t0 = time.perf_counter()
    ws, name, uid = p.workspace_id, p.name, user.id
    with tracer.platform_trace(ws, f"rag {name}", "chain") as root:
        if root is not None:
            root.set_input(body.question)
            root.set("mymlflow.tag.rag_pipeline", name)
            if body.session_id:
                root.set("session.id", body.session_id)
        with tracer.span("retrieve", "retrieval") as sp:
            res = service.retrieve(db, p, body.question, app=request.app, user_id=uid, filters=body.filters)
            if sp is not None:
                sp.set_input(body.question)
                sp.set_output([{"chunk": x["chunk_id"], "document": x["document"], "score": x["score"]} for x in res.passages])
        msgs, used, ref = generation.build_messages(db, p, body.question, res.passages, body.history)
        db.close()
        with tracer.span("generate", "llm") as sp:
            if sp is not None and ref:
                sp.set("mymlflow.prompt", ref)
            gen = generation.generate(request.app, uid, p, msgs, used, guard=True)
            if sp is not None:
                sp.set("gen_ai.request.model", p.config["generation"]["endpoint"])
                sp.set_output(gen["answer"])
        if root is not None:
            root.set_output(gen["answer"])
        trace_id = root.raw.trace_id if root is not None else None
    from pycaret_server.ragops.playground import trace_pk

    return {
        "answer": gen["answer"],
        "sources": [
            {"n": u["n"], "document": u["document"], "page": u.get("page"), "chunk_id": u["chunk_id"],
             "score": u["score"], "text": u["text"][:400], "cited": u["n"] in gen["citations"]}
            for u in used
        ],  # fmt: skip
        "citations": gen["citations"],
        "retrieval": {"backend": res.backend, "mode": res.mode, "took_ms": res.took_ms, "rerank": res.rerank},
        "usage": {"tokens_in": gen["tokens_in"], "tokens_out": gen["tokens_out"], "cost_usd": gen["cost_usd"]},
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "prompt": ref,
        "trace_id": trace_pk(db, ws, trace_id),
    }


# ------------------------------------------------------------------- deploy


@router.post("/ragops/pipelines/{pipeline_id}/deploy", summary="Serve a pipeline on the LLM gateway")
def deploy(pipeline_id: str, body: DeployBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """After this, `POST /llm/v1/chat/completions` with `model=<serve name>` retrieves, then answers through the
    pipeline's generation endpoint; the reply has a `rag` field with the sources. Budgets, caps and guardrails
    are the generation endpoint's."""
    p = _pipeline(db, pipeline_id, user, write=True)
    return service.view(db, service.deploy(db, p, body.serve_name))


@router.delete("/ragops/pipelines/{pipeline_id}/deploy", summary="Stop serving a pipeline")
def undeploy(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return service.view(db, service.undeploy(db, _pipeline(db, pipeline_id, user, write=True)))


# ---------------------------------------------------------------- eval sets


def _set_view(e: RagEvalSet, *, items: bool = True) -> dict[str, Any]:
    out = {"id": e.id, "workspace_id": e.workspace_id, "name": e.name, "description": e.description,
           "count": len(e.items), "created_at": e.created_at, "updated_at": e.updated_at}  # fmt: skip
    if items:
        out["items"] = e.items
    return out


def _own_set(db: Session, set_id: str, user: Any, *, write: bool = False) -> RagEvalSet:
    e = db.get(RagEvalSet, set_id)
    if e is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_eval_set_not_found", "evaluation set not found")
    (writer if write else reader)(user, db, e.workspace_id)
    return e


@router.get("/workspaces/{workspace_id}/ragops/eval-sets", summary="List evaluation sets")
def list_eval_sets(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    rows = db.scalars(select(RagEvalSet).where(RagEvalSet.workspace_id == workspace_id).order_by(RagEvalSet.name)).all()
    return [_set_view(e, items=False) for e in rows]


@router.post("/workspaces/{workspace_id}/ragops/eval-sets", status_code=status.HTTP_201_CREATED, summary="Create an evaluation set")
def create_eval_set(workspace_id: str, body: EvalSetBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Questions with the passages that should be found (`expected`: a document name and / or a text it contains)."""
    writer(user, db, workspace_id)
    items = evaluation.validate_items(body.items, caps_for(db, workspace_id).eval_items)
    if db.scalar(select(RagEvalSet.id).where(RagEvalSet.workspace_id == workspace_id, RagEvalSet.name == body.name.strip())):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_eval_set_exists", "an evaluation set with this name already exists")
    e = RagEvalSet(workspace_id=workspace_id, name=body.name.strip(), description=(body.description or None), items=items, created_by=user.id)
    db.add(e)
    db.commit()
    db.refresh(e)
    return _set_view(e)


@router.get("/ragops/eval-sets/{set_id}", summary="One evaluation set")
def get_eval_set(set_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return _set_view(_own_set(db, set_id, user))


@router.put("/ragops/eval-sets/{set_id}", summary="Replace an evaluation set")
def put_eval_set(set_id: str, body: EvalSetBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    e = _own_set(db, set_id, user, write=True)
    e.items = evaluation.validate_items(body.items, caps_for(db, e.workspace_id).eval_items)
    e.name, e.description = body.name.strip(), body.description or None
    db.commit()
    db.refresh(e)
    return _set_view(e)


@router.delete("/ragops/eval-sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an evaluation set")
def delete_eval_set(set_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    e = _own_set(db, set_id, user, write=True)
    db.delete(e)
    db.commit()


# --------------------------------------------------------------- evaluation


@router.post("/ragops/pipelines/{pipeline_id}/evaluate", status_code=status.HTTP_202_ACCEPTED, summary="Evaluate retrieval")
def evaluate(pipeline_id: str, body: EvaluateBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """recall@k, precision@k, hit rate, MRR and nDCG@k of the pipeline over an evaluation set. With `judges`
    the pipeline also answers every question and a judge endpoint scores the answers (groundedness, relevance,
    correctness against a reference answer); judge scores are advisory and cost what the endpoints charge,
    within `budget_usd`. A run without judges finishes before this call returns."""
    p = _pipeline(db, pipeline_id, user, write=True)
    es = _own_set(db, body.eval_set_id, user)
    if es.workspace_id != p.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_eval_set_not_found", "evaluation set not found")
    ks = sorted({k for k in body.k_values if 1 <= k <= 20}) or [1, 3, 5]
    if len(ks) != len(set(body.k_values)):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_config_invalid", "k values must be from 1 to 20")
    bad = [j for j in body.judges if j not in judges.ANSWER_RUBRICS]
    if bad:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_rubrics_invalid", "choose from the judges the server lists")
    if body.judges:
        if not body.judge_endpoint:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_judge_endpoint_required", "choose the endpoint that judges the answers")
        judges.check_endpoint(db, p.workspace_id, body.judge_endpoint)
        if not p.config["generation"].get("endpoint"):
            raise ApiError(status.HTTP_409_CONFLICT, "ragops_generation_endpoint_missing", "choose the gateway endpoint that writes the answers first")
    if p.status != "ready":
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_pipeline_not_ready", "the pipeline has no documents yet, or its policy changed and it needs a rebuild")
    cap = caps_for(db, p.workspace_id).eval_items
    items = es.items[:cap]
    run = runs.create(
        db, workspace_id=p.workspace_id, user_id=user.id, kind="retrieval_eval", pipeline_id=p.id, total=len(items),
        budget_micro=runs.budget_micro(db, p.workspace_id, body.budget_usd) if body.judges else 0,
        config={"eval_set_id": es.id, "eval_set": es.name, "k_values": ks, "judges": body.judges, "judge_endpoint": body.judge_endpoint},
    )  # fmt: skip
    inline = not body.judges and p.config["embedding"]["kind"] != "endpoint"
    if inline:
        runs.execute(request.app, run.id)
    else:
        runs.submit(request.app, run.id)
    db.expire_all()
    return runs.view(db.get(RagOpsRun, run.id))  # type: ignore[arg-type]


@router.get("/ragops/pipelines/{pipeline_id}/runs", summary="Evaluation runs of a pipeline")
def pipeline_runs(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], limit: int = 20) -> list[dict[str, Any]]:
    p = _pipeline(db, pipeline_id, user)
    rows = db.scalars(
        select(RagOpsRun).where(RagOpsRun.pipeline_id == p.id).order_by(RagOpsRun.created_at.desc()).limit(max(1, min(limit, 100)))
    ).all()
    return [runs.view(r, detail=False) for r in rows]


@router.get("/workspaces/{workspace_id}/ragops/runs", summary="Background runs of a workspace")
def list_runs(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], kind: str | None = None, limit: int = 30
) -> list[dict[str, Any]]:
    """Retrieval evaluations, session judge runs and simulations, newest first."""
    reader(user, db, workspace_id)
    q = select(RagOpsRun).where(RagOpsRun.workspace_id == workspace_id)
    if kind:
        q = q.where(RagOpsRun.kind == kind)
    return [runs.view(r, detail=False) for r in db.scalars(q.order_by(RagOpsRun.created_at.desc()).limit(max(1, min(limit, 100))))]


def _run(db: Session, run_id: str, user: Any, *, write: bool = False) -> RagOpsRun:
    r = db.get(RagOpsRun, run_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_run_not_found", "run not found")
    (writer if write else reader)(user, db, r.workspace_id)
    return r


@router.get("/ragops/runs/{run_id}", summary="One run with its result")
def get_run(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return runs.view(_run(db, run_id, user))


@router.post("/ragops/runs/{run_id}/cancel", summary="Cancel a run")
def cancel_run(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    from datetime import UTC, datetime

    r = _run(db, run_id, user, write=True)
    if r.status in runs.ACTIVE:
        r.status, r.finished_at = "cancelled", datetime.now(UTC)
        db.commit()
    return runs.view(r)

