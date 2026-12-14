"""AI agents as a product (agents-ship): triggers, publishing, memory, evaluations, identity, costs.

Workspace routes (``/api/v1``, tag ``agent-runtime``)::

  GET    /workspaces/{ws}/agents/{agent}/triggers            triggers of an agent
  POST   /workspaces/{ws}/agents/{agent}/triggers            new trigger (webhook secret once)
  PATCH  /workspaces/{ws}/agent-triggers/{trigger}           change / pause
  DELETE /workspaces/{ws}/agent-triggers/{trigger}
  POST   /workspaces/{ws}/agent-triggers/{trigger}/fire      fire it now (a test)
  POST   /workspaces/{ws}/agent-triggers/{trigger}/rotate-secret
  GET    /workspaces/{ws}/agent-trigger-events               events an event trigger may use
  GET    /workspaces/{ws}/agent-publications                 published aliases
  POST   /workspaces/{ws}/agents/{agent}/publications        publish a version under an alias
  PATCH  /workspaces/{ws}/agent-publications/{pub}           move the version (gate), options
  DELETE /workspaces/{ws}/agent-publications/{pub}
  GET    /workspaces/{ws}/agent-publications/{pub}/gate      would this version pass the gate?
  POST   /workspaces/{ws}/agent-publications/{pub}/embed-token   new chat-page token (once)
  GET    /workspaces/{ws}/agents/{agent}/threads             conversations
  GET    /workspaces/{ws}/agent-threads/{thread}/messages
  DELETE /workspaces/{ws}/agent-threads/{thread}
  GET    /workspaces/{ws}/agents/{agent}/memories?q=         long-term memory (search)
  POST   /workspaces/{ws}/agents/{agent}/memories            add an item by hand
  DELETE /workspaces/{ws}/agent-memories/{memory}
  GET    /workspaces/{ws}/agents/{agent}/eval-sets           task sets
  POST   /workspaces/{ws}/agents/{agent}/eval-sets
  PATCH  /workspaces/{ws}/agent-eval-sets/{set}
  DELETE /workspaces/{ws}/agent-eval-sets/{set}
  POST   /workspaces/{ws}/agent-eval-sets/{set}/runs         evaluate a version
  GET    /workspaces/{ws}/agents/{agent}/eval-runs
  GET    /workspaces/{ws}/agent-eval-runs/{eval}
  GET    /workspaces/{ws}/agents/{agent}/identity            the agent's own identity
  PUT    /workspaces/{ws}/agents/{agent}/identity            create / change it (admins)
  DELETE /workspaces/{ws}/agents/{agent}/identity
  GET    /workspaces/{ws}/agent-costs?days=30                cost per agent + budgets

Outside a workspace path::

  POST /api/v1/agent-hooks/{trigger}                         inbound webhook (trigger secret)
  POST /llm/v1/agents/{alias}/chat/completions               OpenAI-compatible (``agent``/``llm`` key)
  GET  /llm/v1/agents/{alias}/models
  GET  /api/v1/public/agents/{token}                         hosted chat page: what it is
  POST /api/v1/public/agents/{token}/chat                    hosted chat page / widget message

LLM output stays advisory: every path runs the version through the same policy, and nothing
that changes the platform runs without the approvals the version (or the channel) requires.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime import evals, identity, memory, publish, triggers
from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtEvalRun,
    AgentRtEvalSet,
    AgentRtMemory,
    AgentRtMessage,
    AgentRtPublication,
    AgentRtRun,
    AgentRtThread,
    AgentRtTrigger,
)
from pycaret_server.api.agent_runtime import _agent, reader, writer
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.safe_json import SafeJSONResponse

router = APIRouter(tags=["agent-runtime"])
hooks_router = APIRouter(tags=["agent-hooks"])
gateway_router = APIRouter(prefix="/llm/v1", tags=["agent-gateway"])
public_router = APIRouter(tags=["agent-public"])
Db = Annotated[Session, Depends(get_db)]
P = "/workspaces/{workspace_id}"


_NOT_FOUND = {
    "trigger": lambda: ApiError(status.HTTP_404_NOT_FOUND, "agent_trigger_not_found", "Trigger not found."),
    "publication": lambda: ApiError(
        status.HTTP_404_NOT_FOUND, "agent_publication_not_found", "Publication not found."
    ),
    "thread": lambda: ApiError(status.HTTP_404_NOT_FOUND, "agent_thread_not_found", "Conversation not found."),
    "memory": lambda: ApiError(status.HTTP_404_NOT_FOUND, "agent_memory_not_found", "Memory item not found."),
    "eval_set": lambda: ApiError(status.HTTP_404_NOT_FOUND, "agent_eval_set_not_found", "Task set not found."),
    "eval_run": lambda: ApiError(status.HTTP_404_NOT_FOUND, "agent_eval_run_not_found", "Evaluation not found."),
}


def _one(db: Session, model: Any, workspace_id: str, obj_id: str, what: str) -> Any:
    row = db.get(model, obj_id)
    if row is None or row.workspace_id != workspace_id:
        raise _NOT_FOUND[what]()
    return row


def _admin(user: Any, db: Session, workspace_id: str) -> str | None:
    from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access

    m = _require_access(user, db, workspace_id)
    if not user.is_superuser and (m is None or m.role not in ADMIN_ROLES):
        raise ApiError(status.HTTP_403_FORBIDDEN, "agent_identity_admin_only",
                       "Only workspace admins manage an agent's identity.")  # fmt: skip
    return m.role if m is not None else "owner"


# ================================================================== triggers


class TriggerCreate(BaseModel):
    kind: Literal["schedule", "webhook", "event"]
    config: dict[str, Any] | None = None
    input: Any = None
    version: int | None = Field(default=None, ge=1)
    enabled: bool = True
    min_interval_seconds: int = Field(default=60, ge=0, le=86400)


class TriggerPatch(BaseModel):
    config: dict[str, Any] | None = None
    input: Any = None
    version: int | None = None
    enabled: bool | None = None
    min_interval_seconds: int | None = Field(default=None, ge=0, le=86400)


@router.get(f"{P}/agents/{{agent_id}}/triggers", summary="Triggers of an agent")
def list_triggers(
    workspace_id: str, agent_id: str, user: CurrentUser, db: Db
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    rows = db.scalars(select(AgentRtTrigger).where(AgentRtTrigger.agent_id == a.id)
                      .order_by(AgentRtTrigger.created_at)).all()  # fmt: skip
    return [triggers.as_dict(t) for t in rows]


@router.post(f"{P}/agents/{{agent_id}}/triggers", status_code=status.HTTP_201_CREATED,
             summary="Add a trigger (schedule, webhook or event)")  # fmt: skip
def create_trigger(workspace_id: str, agent_id: str, body: TriggerCreate, request: Request,
                   user: CurrentUser, db: Db) -> dict[str, Any]:  # fmt: skip
    """A webhook trigger's secret is in the answer once (``secret``); only its hash is kept."""
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    row, token = triggers.create(db, a, user.id, body.model_dump(exclude_unset=True))
    out = triggers.as_dict(row)
    if token:
        out["secret"] = token
    return out


@router.patch(f"{P}/agent-triggers/{{trigger_id}}", summary="Change or pause a trigger")
def patch_trigger(workspace_id: str, trigger_id: str, body: TriggerPatch, user: CurrentUser,
                  db: Db) -> dict[str, Any]:  # fmt: skip
    writer(user, db, workspace_id)
    row = _one(db, AgentRtTrigger, workspace_id, trigger_id, "trigger")
    return triggers.as_dict(triggers.update(db, row, body.model_dump(exclude_unset=True)))


@router.delete(f"{P}/agent-triggers/{{trigger_id}}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete a trigger")  # fmt: skip
def delete_trigger(workspace_id: str, trigger_id: str, user: CurrentUser, db: Db) -> Response:
    writer(user, db, workspace_id)
    triggers.delete(
        db, _one(db, AgentRtTrigger, workspace_id, trigger_id, "trigger")
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(f"{P}/agent-triggers/{{trigger_id}}/fire", summary="Fire a trigger now (test)")
def fire_trigger(workspace_id: str, trigger_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Same rules as the real thing (de-bounce, caps, budget); the outcome is kept on the trigger."""
    writer(user, db, workspace_id)
    row = _one(db, AgentRtTrigger, workspace_id, trigger_id, "trigger")
    return triggers.fire(
        db, row, ref=f"test:{user.id}", payload={"test": True} if row.kind != "schedule" else None
    )


@router.post(f"{P}/agent-triggers/{{trigger_id}}/rotate-secret", summary="New webhook secret")
def rotate_trigger_secret(
    workspace_id: str, trigger_id: str, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    row = _one(db, AgentRtTrigger, workspace_id, trigger_id, "trigger")
    token = triggers.rotate_secret(db, row)
    return {**triggers.as_dict(row), "secret": token}


@router.get(f"{P}/agent-trigger-events", summary="Events an event trigger may listen to")
def trigger_events(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    reader(user, db, workspace_id)
    return {"events": triggers.event_names()}


@hooks_router.post("/agent-hooks/{trigger_id}", summary="Inbound webhook of an agent trigger")
async def agent_hook(trigger_id: str, request: Request, db: Db) -> dict[str, Any]:
    """Authenticated by the trigger's own secret (``X-Agent-Token`` or ``Authorization: Bearer``)."""
    from fastapi.concurrency import run_in_threadpool

    enforce_limit(request, "agent_hook", trigger_id, 60, 60)
    body = await request.body()
    return await run_in_threadpool(
        triggers.handle_hook, db, trigger_id, dict(request.headers), body
    )


# ================================================================== publications


class PublicationCreate(BaseModel):
    alias: str = Field(min_length=1, max_length=80)
    version: int | None = Field(default=None, ge=1)
    enabled: bool = True
    chat_page: bool = False
    mcp: bool = False
    allowed_origins: list[str] | None = None
    public_daily_cap: int | None = Field(default=None, ge=0)
    gate_eval_set_id: str | None = None
    gate_min_score: float | None = Field(default=None, ge=0, le=1)


class PublicationPatch(BaseModel):
    version: int | None = Field(default=None, ge=1)
    enabled: bool | None = None
    chat_page: bool | None = None
    mcp: bool | None = None
    allowed_origins: list[str] | None = None
    public_daily_cap: int | None = Field(default=None, ge=0)
    gate_eval_set_id: str | None = None
    gate_min_score: float | None = Field(default=None, ge=0, le=1)


def _pub_out(db: Session, pub: AgentRtPublication) -> dict[str, Any]:
    return publish.as_dict(pub, db.get(AgentRtAgent, pub.agent_id))


@router.get(f"{P}/agent-publications", summary="Published agents")
def list_publications(workspace_id: str, user: CurrentUser, db: Db,
                      agent_id: str | None = None) -> list[dict[str, Any]]:  # fmt: skip
    reader(user, db, workspace_id)
    q = select(AgentRtPublication).where(AgentRtPublication.workspace_id == workspace_id)
    if agent_id:
        q = q.where(AgentRtPublication.agent_id == agent_id)
    return [_pub_out(db, p) for p in db.scalars(q.order_by(AgentRtPublication.alias))]


@router.post(f"{P}/agents/{{agent_id}}/publications", status_code=status.HTTP_201_CREATED,
             summary="Publish a version under an alias")  # fmt: skip
def create_publication(workspace_id: str, agent_id: str, body: PublicationCreate, user: CurrentUser,
                       db: Db) -> dict[str, Any]:  # fmt: skip
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    pub = publish.create(db, a, user, body.model_dump(exclude_unset=True))
    token = publish.rotate_embed(db, pub) if pub.chat_page else None
    db.commit()
    _published_event(pub, user)
    out = _pub_out(db, pub)
    if token:
        out["embed_token"] = token
    return out


def _published_event(pub: AgentRtPublication, user: Any) -> None:
    from pycaret_server.agent_runtime.ship import emit_activity

    emit_activity("agent.published", workspace_id=pub.workspace_id, entity_kind="agent",
                  entity_id=pub.agent_id, entity_name=pub.alias, actor_id=user.id,
                  summary=f"Agent published as {pub.alias} (version {pub.version})",
                  payload={"alias": pub.alias, "version": pub.version},
                  link=f"/workspaces/{pub.workspace_id}/agents/{pub.agent_id}?tab=publish")  # fmt: skip
    try:
        from pycaret_server import webhooks

        webhooks.fire_event_async("agent.published", {"workspace_id": pub.workspace_id, "agent_id": pub.agent_id,
                                                      "alias": pub.alias, "version": pub.version})  # fmt: skip
    except Exception:  # noqa: BLE001
        pass


@router.patch(
    f"{P}/agent-publications/{{publication_id}}", summary="Move the version or change options"
)
def patch_publication(workspace_id: str, publication_id: str, body: PublicationPatch, user: CurrentUser,
                      db: Db) -> dict[str, Any]:  # fmt: skip
    """Moving ``version`` passes the regression gate when the publication has one (409 otherwise)."""
    writer(user, db, workspace_id)
    pub = _one(db, AgentRtPublication, workspace_id, publication_id, "publication")
    old = pub.version
    publish.update(db, pub, user, body.model_dump(exclude_unset=True))
    token = publish.rotate_embed(db, pub) if pub.chat_page and not pub.embed_hash else None
    db.commit()
    if pub.version != old:
        _published_event(pub, user)
    out = _pub_out(db, pub)
    if token:
        out["embed_token"] = token
    return out


@router.delete(f"{P}/agent-publications/{{publication_id}}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Unpublish")  # fmt: skip
def delete_publication(
    workspace_id: str, publication_id: str, user: CurrentUser, db: Db
) -> Response:
    writer(user, db, workspace_id)
    db.delete(
        _one(db, AgentRtPublication, workspace_id, publication_id, "publication")
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(f"{P}/agent-publications/{{publication_id}}/gate", summary="Check the regression gate")
def check_gate(workspace_id: str, publication_id: str, user: CurrentUser, db: Db,
               version: Annotated[int, Query(ge=1)]) -> dict[str, Any]:  # fmt: skip
    reader(user, db, workspace_id)
    pub = _one(db, AgentRtPublication, workspace_id, publication_id, "publication")
    return publish.gate(db, pub, version)


@router.post(f"{P}/agent-publications/{{publication_id}}/embed-token",
             summary="New chat-page token (the old one stops working)")  # fmt: skip
def rotate_embed_token(
    workspace_id: str, publication_id: str, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    pub = _one(db, AgentRtPublication, workspace_id, publication_id, "publication")
    if not pub.chat_page:
        raise ApiError(
            status.HTTP_409_CONFLICT, "agent_chat_page_off", "Turn the chat page on first."
        )
    token = publish.rotate_embed(db, pub)
    db.commit()
    return {**_pub_out(db, pub), "embed_token": token}


# ---------------------------------------------------------------- OpenAI-compatible


def _gateway_workspace(request: Request, db: Session, user: Any, header_ws: str | None) -> str:
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.db import ApiKey

    key_id = getattr(request.state, "api_key_id", None)
    key = db.get(ApiKey, key_id) if key_id else None
    ws = key.workspace_id if key is not None and key.workspace_id else header_ws
    if not ws:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "llm_workspace_required",
                       "send the workspace id in the X-Workspace-Id header (or use a key bound to a workspace)")  # fmt: skip
    _require_access(user, db, ws)
    return ws


def chat_completion(request: Request, db: Session, user: Any, ws: str, alias: str, req: dict[str, Any],
                    thread_header: str | None) -> Any:  # fmt: skip
    """Shared by the alias route and ``model="agent:<alias>"`` on the gateway."""
    from fastapi.responses import StreamingResponse

    from pycaret_server.demo import is_demo

    if is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "agent_demo_blocked", "Demo accounts cannot run agents."
        )
    enforce_limit(request, "agent_chat", user.id, 60, 60)
    pub = publish.by_alias(db, ws, alias)
    messages = req.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > 200:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "agent_message_missing", "Send at least one user message."
        )
    thread = thread_header or (req.get("user") if isinstance(req.get("user"), str) else None)
    res = publish.chat(
        db, pub, user, messages, thread_key=(thread or "")[:100] or None, channel="openai"
    )
    if req.get("stream"):
        return StreamingResponse(iter([publish.openai_sse(res)]), media_type="text/event-stream")
    return SafeJSONResponse(publish.openai_body(res))


@gateway_router.post(
    "/agents/{alias}/chat/completions", summary="Chat with a published agent (OpenAI format)"
)
async def agent_chat_completions(
    alias: str, request: Request, user: CurrentUser, db: Db,
    x_workspace_id: Annotated[str | None, Header()] = None,
    x_thread_id: Annotated[str | None, Header()] = None,
) -> Any:  # fmt: skip
    """Point an OpenAI client at ``base_url=<server>/llm/v1/agents/<alias>``. The answer is the agent's
    final answer; ``mymlflow.run_id`` / ``status`` tell whether it waits for an approval."""
    from fastapi.concurrency import run_in_threadpool

    from pycaret_server.llm_endpoints.gateway import _read_json

    req = await _read_json(request)
    ws = await run_in_threadpool(_gateway_workspace, request, db, user, x_workspace_id)
    return await run_in_threadpool(chat_completion, request, db, user, ws, alias, req, x_thread_id)


@gateway_router.get("/agents/{alias}/models", summary="The model list of a published agent")
def agent_models(alias: str, request: Request, user: CurrentUser, db: Db,
                 x_workspace_id: Annotated[str | None, Header()] = None) -> dict[str, Any]:  # fmt: skip
    ws = _gateway_workspace(request, db, user, x_workspace_id)
    pub = publish.by_alias(db, ws, alias)
    return {"object": "list", "data": [{"id": f"agent:{pub.alias}", "object": "model",
                                        "created": int(pub.created_at.timestamp()),
                                        "owned_by": "mymlflow-agent"}]}  # fmt: skip


class AliasChat(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    thread: str | None = Field(default=None, min_length=1, max_length=100)
    wait_seconds: float | None = Field(default=None, ge=0, le=600)


@router.post(
    f"{P}/agent-chat/{{alias}}", summary="Ask a published agent (workspace members, SDK, MCP)"
)
def alias_chat(workspace_id: str, alias: str, body: AliasChat, request: Request, user: CurrentUser,
               db: Db) -> dict[str, Any]:  # fmt: skip
    """Same run as the OpenAI-format route; answers ``{status, content, run_id, thread}``."""
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.demo import is_demo

    _require_access(user, db, workspace_id)
    if is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "agent_demo_blocked", "Demo accounts cannot run agents."
        )
    enforce_limit(request, "agent_chat", user.id, 60, 60)
    pub = publish.by_alias(db, workspace_id, alias)
    wait = body.wait_seconds
    if wait is not None:
        from pycaret_server.config import get_settings

        wait = min(wait, get_settings().agentrt_publish_wait_seconds)
    res = publish.chat(db, pub, user, [{"role": "user", "content": body.message}],
                       thread_key=body.thread, channel="api", wait_seconds=wait)  # fmt: skip
    return {k: res[k] for k in ("status", "content", "run_id", "error_code", "thread", "alias")}


# ---------------------------------------------------------------- hosted chat page


class PublicMessage(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session: str | None = Field(
        default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )


@public_router.get("/public/agents/{token}", summary="Hosted chat page of a published agent")
def public_agent(token: str, request: Request, db: Db) -> Any:
    pub = publish.by_embed_token(db, token)
    publish.check_origin(pub, request.headers.get("origin"))
    agent = db.get(AgentRtAgent, pub.agent_id)
    body = {"alias": pub.alias, "name": agent.name if agent else pub.alias,
            "description": agent.description if agent else None}  # fmt: skip
    return SafeJSONResponse(body, headers=publish.embed_headers(pub))


@public_router.post("/public/agents/{token}/chat", summary="Send a message to a hosted chat page")
def public_chat(token: str, body: PublicMessage, request: Request, db: Db) -> Any:
    """Anonymous: runs are filed under the publisher, every non-read tool waits for an approver."""
    from pycaret_server.db import User

    enforce_limit(request, "agent_public", client_ip(request) or "anon", 20, 60)
    pub = publish.by_embed_token(db, token)
    publish.check_origin(pub, request.headers.get("origin"))
    owner = db.get(User, pub.created_by) if pub.created_by else None
    if owner is None or not owner.is_active:
        raise ApiError(status.HTTP_409_CONFLICT, "agent_publisher_unavailable",
                       "The person who published this agent no longer has an active account.")  # fmt: skip
    res = publish.chat(db, pub, owner, [{"role": "user", "content": body.message}],
                       thread_key=body.session, channel="chat_page")  # fmt: skip
    out = {"status": res["status"], "content": res["content"], "run_id": res["run_id"]}
    return SafeJSONResponse(out, headers=publish.embed_headers(pub))


# ================================================================== memory


class MemoryCreate(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    retention_days: int | None = Field(default=None, ge=1, le=3650)


@router.get(f"{P}/agents/{{agent_id}}/threads", summary="Conversation threads of an agent")
def list_threads(workspace_id: str, agent_id: str, user: CurrentUser, db: Db,
                 limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, Any]]:  # fmt: skip
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    rows = db.scalars(select(AgentRtThread).where(AgentRtThread.agent_id == a.id)
                      .order_by(AgentRtThread.updated_at.desc()).limit(limit)).all()  # fmt: skip
    return [{"id": t.id, "key": t.key, "title": t.title, "messages": t.messages,
             "last_message_at": t.last_message_at, "created_at": t.created_at} for t in rows]  # fmt: skip


@router.get(f"{P}/agent-threads/{{thread_id}}/messages", summary="Messages of a thread")
def thread_messages(
    workspace_id: str, thread_id: str, user: CurrentUser, db: Db
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    t = _one(db, AgentRtThread, workspace_id, thread_id, "thread")
    rows = db.scalars(select(AgentRtMessage).where(AgentRtMessage.thread_id == t.id)
                      .order_by(AgentRtMessage.seq)).all()  # fmt: skip
    return [{"seq": m.seq, "role": m.role, "content": m.content, "run_id": m.run_id,
             "created_at": m.created_at} for m in rows]  # fmt: skip


@router.delete(f"{P}/agent-threads/{{thread_id}}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Forget a conversation")  # fmt: skip
def delete_thread(workspace_id: str, thread_id: str, user: CurrentUser, db: Db) -> Response:
    writer(user, db, workspace_id)
    db.delete(_one(db, AgentRtThread, workspace_id, thread_id, "thread"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _memory_out(m: AgentRtMemory, score: float | None = None) -> dict[str, Any]:
    out = {"id": m.id, "scope": m.scope, "text": m.text, "run_id": m.run_id, "created_by": m.created_by,
           "created_at": m.created_at, "expires_at": m.expires_at}  # fmt: skip
    if score is not None:
        out["score"] = score
    return out


@router.get(f"{P}/agents/{{agent_id}}/memories", summary="Long-term memory of an agent")
def list_memories(workspace_id: str, agent_id: str, user: CurrentUser, db: Db, q: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, Any]]:  # fmt: skip
    """Newest first, or the most relevant to ``q``. Expired items are dropped first."""
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    memory.purge_expired(db, a.id)
    db.commit()
    if q and q.strip():
        hits = memory.recall(db, a.id, q, limit, scopes=("agent",))
        rows = {
            m.id: m
            for m in db.scalars(
                select(AgentRtMemory).where(AgentRtMemory.id.in_([h["id"] for h in hits]))
            )
        }
        return [_memory_out(rows[h["id"]], h["score"]) for h in hits if h["id"] in rows]
    rows = db.scalars(select(AgentRtMemory).where(AgentRtMemory.agent_id == a.id)
                      .order_by(AgentRtMemory.created_at.desc()).limit(limit)).all()  # fmt: skip
    return [_memory_out(m) for m in rows]


@router.post(f"{P}/agents/{{agent_id}}/memories", status_code=status.HTTP_201_CREATED,
             summary="Add a memory item")  # fmt: skip
def add_memory(
    workspace_id: str, agent_id: str, body: MemoryCreate, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    row = memory.remember(db, a, body.text, retention_days=body.retention_days, user_id=user.id)
    db.commit()
    return _memory_out(row)


@router.delete(f"{P}/agent-memories/{{memory_id}}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Forget a memory item")  # fmt: skip
def delete_memory(workspace_id: str, memory_id: str, user: CurrentUser, db: Db) -> Response:
    writer(user, db, workspace_id)
    db.delete(_one(db, AgentRtMemory, workspace_id, memory_id, "memory"))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ================================================================== evaluations


class EvalSetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    cases: list[dict[str, Any]]
    pass_threshold: float = Field(default=0.8, ge=0, le=1)
    judge_endpoint: str | None = Field(default=None, max_length=100)


class EvalSetPatch(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    cases: list[dict[str, Any]] | None = None
    pass_threshold: float | None = Field(default=None, ge=0, le=1)
    judge_endpoint: str | None = Field(default=None, max_length=100)


class EvalStart(BaseModel):
    version: int | None = Field(default=None, ge=1)


@router.get(f"{P}/agents/{{agent_id}}/eval-sets", summary="Evaluation task sets of an agent")
def list_eval_sets(
    workspace_id: str, agent_id: str, user: CurrentUser, db: Db
) -> list[dict[str, Any]]:
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    rows = db.scalars(select(AgentRtEvalSet).where(AgentRtEvalSet.agent_id == a.id)
                      .order_by(AgentRtEvalSet.name)).all()  # fmt: skip
    return [evals.as_dict(e) for e in rows]


@router.post(f"{P}/agents/{{agent_id}}/eval-sets", status_code=status.HTTP_201_CREATED,
             summary="New evaluation task set")  # fmt: skip
def create_eval_set(
    workspace_id: str, agent_id: str, body: EvalSetCreate, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    cases = evals.normalize_cases(body.cases)
    evals.check_set(db, workspace_id, body.model_dump(), cases)
    if db.scalar(
        select(AgentRtEvalSet.id).where(
            AgentRtEvalSet.agent_id == a.id, AgentRtEvalSet.name == body.name
        )
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT, "agent_eval_name_taken", "A task set with that name exists."
        )
    es = AgentRtEvalSet(workspace_id=workspace_id, agent_id=a.id, name=body.name.strip(),
                        description=body.description, cases=cases, pass_threshold=body.pass_threshold,
                        judge_endpoint=body.judge_endpoint or None, created_by=user.id)  # fmt: skip
    db.add(es)
    db.commit()
    return evals.as_dict(es)


@router.patch(f"{P}/agent-eval-sets/{{set_id}}", summary="Change an evaluation task set")
def patch_eval_set(
    workspace_id: str, set_id: str, body: EvalSetPatch, user: CurrentUser, db: Db
) -> dict[str, Any]:
    writer(user, db, workspace_id)
    es = _one(db, AgentRtEvalSet, workspace_id, set_id, "eval_set")
    data = body.model_dump(exclude_unset=True)
    cases = evals.normalize_cases(data["cases"]) if data.get("cases") is not None else es.cases
    merged = {"pass_threshold": data.get("pass_threshold", es.pass_threshold),
              "judge_endpoint": data.get("judge_endpoint", es.judge_endpoint)}  # fmt: skip
    evals.check_set(db, workspace_id, merged, cases)
    es.cases = cases
    if "description" in data:
        es.description = data["description"]
    es.pass_threshold = merged["pass_threshold"]
    es.judge_endpoint = merged["judge_endpoint"] or None
    db.commit()
    return evals.as_dict(es)


@router.delete(f"{P}/agent-eval-sets/{{set_id}}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete an evaluation task set")  # fmt: skip
def delete_eval_set(workspace_id: str, set_id: str, user: CurrentUser, db: Db) -> Response:
    writer(user, db, workspace_id)
    es = _one(db, AgentRtEvalSet, workspace_id, set_id, "eval_set")
    if db.scalar(select(AgentRtPublication.id).where(AgentRtPublication.gate_eval_set_id == es.id)):
        raise ApiError(status.HTTP_409_CONFLICT, "agent_eval_set_in_use",
                       "A publication uses this task set as its gate. Remove the gate first.")  # fmt: skip
    db.delete(es)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(f"{P}/agent-eval-sets/{{set_id}}/runs", status_code=status.HTTP_202_ACCEPTED,
             summary="Evaluate a version on a task set")  # fmt: skip
def start_eval(
    workspace_id: str, set_id: str, body: EvalStart, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """One run per task; tools that change anything are simulated, never executed."""
    writer(user, db, workspace_id)
    es = _one(db, AgentRtEvalSet, workspace_id, set_id, "eval_set")
    a = _agent(db, workspace_id, es.agent_id)
    v = publish.version_row(db, a, body.version or a.latest_version)
    from pycaret_server.agent_runtime import ship

    ship.check_budget(db, a)
    ev = evals.start(db, a, es, v, user)
    return evals.run_as_dict(ev)


@router.get(f"{P}/agents/{{agent_id}}/eval-runs", summary="Evaluations of an agent")
def list_eval_runs(workspace_id: str, agent_id: str, user: CurrentUser, db: Db,
                   set_id: str | None = None) -> list[dict[str, Any]]:  # fmt: skip
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    q = select(AgentRtEvalRun).where(AgentRtEvalRun.agent_id == a.id)
    if set_id:
        q = q.where(AgentRtEvalRun.eval_set_id == set_id)
    rows = db.scalars(q.order_by(AgentRtEvalRun.created_at.desc()).limit(100)).all()
    return [evals.run_as_dict(e) for e in rows]


@router.get(f"{P}/agent-eval-runs/{{eval_run_id}}", summary="One evaluation with its task results")
def get_eval_run(workspace_id: str, eval_run_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    reader(user, db, workspace_id)
    return evals.run_as_dict(
        _one(db, AgentRtEvalRun, workspace_id, eval_run_id, "eval_run")
    )


# ================================================================== identity


class IdentityPut(BaseModel):
    role: Literal["service_account", "viewer", "member"] = "service_account"
    scopes: list[Literal["read", "predict", "write"]] = Field(
        default_factory=lambda: ["read"], min_length=1
    )


@router.get(f"{P}/agents/{{agent_id}}/identity", summary="The agent's own identity")
def get_identity(workspace_id: str, agent_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    reader(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    return {"identity": identity.as_dict(identity.get(db, a.id))}


@router.put(f"{P}/agents/{{agent_id}}/identity", summary="Create or change the agent's identity")
def put_identity(
    workspace_id: str, agent_id: str, body: IdentityPut, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Workspace admins only: mints a workspace-bound key with these scopes (never shown)."""
    role = _admin(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    ident = identity.create_or_update(db, a, user, role, role=body.role, scopes=list(body.scopes))
    from pycaret_server.db import AuditLog

    db.add(AuditLog(workspace_id=workspace_id, user_id=user.id, action="agent_identity.set", method="EVENT",
                    path=f"agents/{a.id}/identity", target_type="agent", target_id=a.id, status_code=200,
                    payload={"role": body.role, "scopes": list(body.scopes)}))  # fmt: skip
    db.commit()
    return {"identity": identity.as_dict(ident)}


@router.delete(f"{P}/agents/{{agent_id}}/identity", status_code=status.HTTP_204_NO_CONTENT,
               summary="Remove the agent's identity (revokes its key)")  # fmt: skip
def delete_identity(workspace_id: str, agent_id: str, user: CurrentUser, db: Db) -> Response:
    _admin(user, db, workspace_id)
    a = _agent(db, workspace_id, agent_id)
    ident = identity.get(db, a.id)
    if ident is not None:
        identity.remove(db, ident)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ================================================================== costs


@router.get(f"{P}/agent-costs", summary="Cost and tokens per agent, with budgets")
def agent_costs(workspace_id: str, user: CurrentUser, db: Db,
                days: Annotated[int, Query(ge=1, le=366)] = 30) -> dict[str, Any]:  # fmt: skip
    """Model spend of agent runs (endpoint backends at gateway prices; the workspace provider
    is counted in tokens), per agent, over ``days``, plus this month's spend against budgets."""
    from pycaret_server.agent_runtime.ship import month_spent

    reader(user, db, workspace_id)
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.execute(
        select(AgentRtRun.agent_id, func.count(), func.coalesce(func.sum(AgentRtRun.tokens_in), 0),
               func.coalesce(func.sum(AgentRtRun.tokens_out), 0), func.coalesce(func.sum(AgentRtRun.cost_micro), 0),
               func.coalesce(func.sum(AgentRtRun.tool_calls), 0))
        .where(AgentRtRun.workspace_id == workspace_id, AgentRtRun.created_at >= since)
        .group_by(AgentRtRun.agent_id)
    ).all()  # fmt: skip
    by = {r[0]: r for r in rows}
    agents = db.scalars(select(AgentRtAgent).where(AgentRtAgent.workspace_id == workspace_id)
                        .order_by(AgentRtAgent.name)).all()  # fmt: skip
    items = []
    for a in agents:
        r = by.get(a.id)
        spent = month_spent(db, a.id)
        budget = a.monthly_budget_micro
        items.append({
            "agent_id": a.id, "name": a.name, "status": a.status,
            "runs": int(r[1]) if r else 0, "tokens_in": int(r[2]) if r else 0,
            "tokens_out": int(r[3]) if r else 0, "cost_usd": round((r[4] if r else 0) / 1e6, 6),
            "tool_calls": int(r[5]) if r else 0, "month_spent_usd": round(spent / 1e6, 6),
            "monthly_budget_usd": round(budget / 1e6, 6) if budget is not None else None,
            "budget_used": round(spent / budget, 4) if budget else None,
        })  # fmt: skip
    total = sum(i["cost_usd"] for i in items)
    return {"days": days, "since": since, "total_usd": round(total, 6), "items": items}
