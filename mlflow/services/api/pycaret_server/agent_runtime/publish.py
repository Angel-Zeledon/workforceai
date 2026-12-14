"""Publishing an agent: a stable alias pinned to one immutable version.

One publication is served three ways, all running the pinned version through the same run
loop (policy, approvals, caps, traces):

* **OpenAI-compatible chat** (``POST /llm/v1/agents/{alias}/chat/completions``, or
  ``model="agent:{alias}"`` on ``/llm/v1/chat/completions``). The caller's API key needs the
  ``agent`` or ``llm`` scope. The last user message is the task; ``user`` (or the
  ``X-Thread-Id`` header) names the conversation thread; ``stream: true`` gets one SSE chunk.
  The call waits up to ``PYCARET_AGENTRT_PUBLISH_WAIT_SECONDS``; a run that needs a person's
  approval, or is still working, answers so with its run id (poll ``/agent-runs/{id}``).
* **Hosted chat page and embeddable widget**: anonymous visitors holding the publication's
  embed token (``/api/v1/public/agents/{token}``). Runs are filed under the publisher; every
  tool that is not read-only waits for an approver whatever the version says; a daily message
  cap and an IP rate limit apply; the allowed origins are enforced when the browser states one.
* **MCP tool**: the MCP server lists publications with ``mcp`` on (``ask_agent``).

Moving the alias to another version passes the **regression gate** when the publication has
one: the latest finished evaluation of that version on the gate set must reach the threshold
and not score below the version it replaces.

The embed token is this module's own (``age_<publication id>.<secret>``, only its sha256 is
kept; rotating revokes every copy). The bi-rls signed embed tokens cover dashboards and data
sources only; when they accept an ``agent`` kind this is the place to switch.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtEvalRun,
    AgentRtPublication,
    AgentRtRun,
    AgentRtVersion,
)
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

ALIAS = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_ORIGIN = re.compile(
    r"^(https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?|http://(localhost|127\.0\.0\.1)(:\d{1,5})?)$"
)
MAX_ORIGINS = 20
MAX_MESSAGE = 8000
MAX_CONVERSATION = 20


def _now() -> datetime:
    return datetime.now(UTC)



def _origins(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_ORIGINS:
        raise ApiError(422, "agent_publication_invalid", "allowed_origins must be a list of at most 20 origins",
                   field="allowed_origins")  # fmt: skip
    out = []
    for o in raw:
        o = str(o).strip().lower().rstrip("/")
        if not _ORIGIN.match(o):
            raise ApiError(422, "agent_publication_invalid", f"{o} is not an origin (https://host[:port])",
                       field="allowed_origins")  # fmt: skip
        out.append(o)
    return sorted(set(out)) or None


def version_row(db: Session, agent: AgentRtAgent, number: int) -> AgentRtVersion:
    v = db.scalar(select(AgentRtVersion).where(AgentRtVersion.agent_id == agent.id,
                                               AgentRtVersion.version == number))  # fmt: skip
    if v is None:
        raise ApiError(404, "agent_version_not_found", f"Version {number} of this agent does not exist.",
                   version=number)  # fmt: skip
    return v


# ------------------------------------------------------------------ the gate


def latest_eval(db: Session, eval_set_id: str, version: int) -> AgentRtEvalRun | None:
    return db.scalar(
        select(AgentRtEvalRun)
        .where(AgentRtEvalRun.eval_set_id == eval_set_id, AgentRtEvalRun.version == version,
               AgentRtEvalRun.status.in_(("passed", "failed")))
        .order_by(AgentRtEvalRun.created_at.desc())
        .limit(1)
    )  # fmt: skip


def gate(db: Session, pub: AgentRtPublication, new_version: int) -> dict[str, Any]:
    """``{passed, reason, version, eval_run_id, score, previous_score}`` for moving to ``new_version``."""
    out: dict[str, Any] = {"version": new_version, "passed": True, "reason": "no_gate",
                           "checked_at": _now().isoformat()}  # fmt: skip
    if not pub.gate_eval_set_id:
        return out
    from pycaret_server.agent_runtime.models import AgentRtEvalSet

    es = db.get(AgentRtEvalSet, pub.gate_eval_set_id)
    if es is None:
        return {**out, "passed": False, "reason": "gate_set_missing"}
    threshold = pub.gate_min_score if pub.gate_min_score is not None else es.pass_threshold
    ev = latest_eval(db, es.id, new_version)
    if ev is None:
        return {**out, "passed": False, "reason": "not_evaluated", "threshold": threshold}
    out.update(eval_run_id=ev.id, score=ev.score, threshold=threshold)
    if ev.score is None or ev.score < threshold:
        return {**out, "passed": False, "reason": "below_threshold"}
    prev = latest_eval(db, es.id, pub.version) if pub.version != new_version else None
    if prev is not None and prev.score is not None:
        out["previous_score"] = prev.score
        if ev.score + 1e-9 < prev.score:
            return {**out, "passed": False, "reason": "regression"}
    return {**out, "reason": "passed"}


def _gate_error(result: dict[str, Any]) -> ApiError:
    return ApiError(409, "agent_gate_failed",
                "The new version did not pass the regression gate of this publication.",
                reason=result.get("reason"), score=result.get("score"),
                threshold=result.get("threshold"), previous_score=result.get("previous_score"))  # fmt: skip


# ------------------------------------------------------------------ CRUD


def create(db: Session, agent: AgentRtAgent, user: Any, body: dict[str, Any]) -> AgentRtPublication:
    from pycaret_server.agent_runtime.limits import check_new_publication

    alias = str(body.get("alias") or "").strip().lower()
    if not ALIAS.match(alias):
        raise ApiError(422, "agent_publication_invalid",
                   "The alias uses lowercase letters, digits, - and _ (up to 80).", field="alias")  # fmt: skip
    if db.scalar(select(AgentRtPublication.id).where(AgentRtPublication.workspace_id == agent.workspace_id,
                                                     AgentRtPublication.alias == alias)):  # fmt: skip
        raise ApiError(409, "agent_alias_taken", f"The alias {alias} is already used.", alias=alias)
    check_new_publication(db, agent.workspace_id)
    number = int(body.get("version") or agent.latest_version)
    version_row(db, agent, number)
    pub = AgentRtPublication(
        workspace_id=agent.workspace_id, agent_id=agent.id, alias=alias, version=number,
        enabled=bool(body.get("enabled", True)), chat_page=bool(body.get("chat_page", False)),
        mcp=bool(body.get("mcp", False)), allowed_origins=_origins(body.get("allowed_origins")),
        public_daily_cap=_cap(body.get("public_daily_cap")), created_by=user.id,
    )  # fmt: skip
    _set_gate(db, agent, pub, body)
    if pub.gate_eval_set_id:
        result = gate(db, pub, number)
        pub.last_gate = result
        if not result["passed"]:
            raise _gate_error(result)
    db.add(pub)
    db.flush()
    _audit(db, pub, user, "agent_publication.created", {"alias": alias, "version": number})
    return pub


def _cap(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 1_000_000:
        raise ApiError(422, "agent_publication_invalid", "public_daily_cap must be 0..1000000",
                   field="public_daily_cap")  # fmt: skip
    return v


def _set_gate(
    db: Session, agent: AgentRtAgent, pub: AgentRtPublication, body: dict[str, Any]
) -> None:
    from pycaret_server.agent_runtime.models import AgentRtEvalSet

    if "gate_eval_set_id" in body:
        sid = body.get("gate_eval_set_id")
        if sid:
            es = db.get(AgentRtEvalSet, str(sid))
            if es is None or es.agent_id != agent.id:
                raise ApiError(422, "agent_publication_invalid", "The gate must be an evaluation set of this agent.",
                           field="gate_eval_set_id")  # fmt: skip
        pub.gate_eval_set_id = sid or None
    if "gate_min_score" in body:
        v = body.get("gate_min_score")
        if v is not None and (
            isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1
        ):
            raise ApiError(422, "agent_publication_invalid", "gate_min_score must be between 0 and 1",
                       field="gate_min_score")  # fmt: skip
        pub.gate_min_score = float(v) if v is not None else None


def update(
    db: Session, pub: AgentRtPublication, user: Any, body: dict[str, Any]
) -> AgentRtPublication:
    agent = db.get(AgentRtAgent, pub.agent_id)
    assert agent is not None
    _set_gate(db, agent, pub, body)
    for key in ("enabled", "chat_page", "mcp"):
        if key in body and body[key] is not None:
            setattr(pub, key, bool(body[key]))
    if "allowed_origins" in body:
        pub.allowed_origins = _origins(body["allowed_origins"])
    if "public_daily_cap" in body:
        pub.public_daily_cap = _cap(body["public_daily_cap"])
    if body.get("version") is not None and int(body["version"]) != pub.version:
        number = int(body["version"])
        version_row(db, agent, number)
        result = gate(db, pub, number)
        pub.last_gate = result
        if not result["passed"]:
            db.commit()  # keep the gate result for the UI
            raise _gate_error(result)
        old = pub.version
        pub.version = number
        _audit(
            db, pub, user, "agent_publication.moved", {"from": old, "to": number, "gate": result}
        )
    db.flush()
    return pub


def _audit(
    db: Session, pub: AgentRtPublication, user: Any, action: str, payload: dict[str, Any]
) -> None:
    from pycaret_server.db import AuditLog

    db.add(AuditLog(workspace_id=pub.workspace_id, user_id=getattr(user, "id", None), action=action,
                    method="EVENT", path=f"agent-publications/{pub.id}", target_type="agent_publication",
                    target_id=pub.id, status_code=200, payload=payload))  # fmt: skip


def rotate_embed(db: Session, pub: AgentRtPublication) -> str:
    token = f"age_{pub.id}.{secrets.token_urlsafe(24)}"
    pub.embed_hash = hashlib.sha256(token.encode()).hexdigest()
    pub.embed_prefix = token[:12]
    db.flush()
    return token


def as_dict(pub: AgentRtPublication, agent: AgentRtAgent | None = None) -> dict[str, Any]:
    base = "/llm/v1/agents/" + pub.alias
    return {
        "id": pub.id, "agent_id": pub.agent_id, "agent_name": agent.name if agent else None,
        "alias": pub.alias, "version": pub.version, "enabled": pub.enabled,
        "chat_page": pub.chat_page, "mcp": pub.mcp, "allowed_origins": pub.allowed_origins or [],
        "public_daily_cap": pub.public_daily_cap, "embed_prefix": pub.embed_prefix,
        "has_embed_token": bool(pub.embed_hash), "gate_eval_set_id": pub.gate_eval_set_id,
        "gate_min_score": pub.gate_min_score, "last_gate": pub.last_gate,
        "openai_base_url": base, "openai_model": f"agent:{pub.alias}",
        "created_by": pub.created_by, "created_at": pub.created_at, "updated_at": pub.updated_at,
    }  # fmt: skip


def by_alias(db: Session, workspace_id: str, alias: str) -> AgentRtPublication:
    pub = db.scalar(select(AgentRtPublication).where(AgentRtPublication.workspace_id == workspace_id,
                                                     AgentRtPublication.alias == alias.lower()))  # fmt: skip
    if pub is None or not pub.enabled:
        raise ApiError(
            404,
            "agent_publication_not_found",
            f"No published agent is called {alias}.",
            alias=alias,
        )
    return pub


def by_embed_token(db: Session, token: str) -> AgentRtPublication:
    bad = ApiError(404, "agent_publication_not_found", "This chat link is not valid any more.")
    m = re.match(r"^age_([0-9a-f-]{36})\.[A-Za-z0-9_-]{16,}$", token or "")
    if not m:
        raise bad
    pub = db.get(AgentRtPublication, m.group(1))
    if pub is None or not pub.enabled or not pub.chat_page or not pub.embed_hash:
        raise bad
    if not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), pub.embed_hash):
        raise bad
    return pub


def check_origin(pub: AgentRtPublication, origin: str | None) -> None:
    if not origin or not pub.allowed_origins:
        return
    if origin.strip().lower().rstrip("/") not in pub.allowed_origins:
        raise ApiError(403, "agent_origin_not_allowed", "This site may not use this chat.")


def embed_headers(pub: AgentRtPublication) -> dict[str, str]:
    """``frame-ancestors`` for the hosted page (bi-rls helper when installed)."""
    origins = list(pub.allowed_origins or [])
    try:
        from pycaret_server.bi_security.embed import embed_headers as _bi_headers

        return _bi_headers(origins)
    except Exception:  # noqa: BLE001 - not installed on this branch
        anc = " ".join(origins) if origins else "*"
        return {"Content-Security-Policy": f"frame-ancestors {anc}"}


# ------------------------------------------------------------------ chatting


def _public_today(db: Session, pub: AgentRtPublication) -> int:
    start = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = db.scalars(select(AgentRtRun.trigger).where(AgentRtRun.publication_id == pub.id,
                                                       AgentRtRun.created_at >= start)).all()  # fmt: skip
    return sum(1 for t in rows if (t or {}).get("channel") == "chat_page")


def _task(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, str]]]:
    """The last user message and the earlier turns (OpenAI ``messages``)."""
    clean: list[dict[str, str]] = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system"):
            continue
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        if not isinstance(content, str):
            continue
        clean.append({"role": m["role"], "content": content[:MAX_MESSAGE]})
    users = [i for i, m in enumerate(clean) if m["role"] == "user"]
    if not users:
        raise ApiError(400, "agent_message_missing", "Send at least one user message.")
    last = users[-1]
    return clean[last]["content"], [m for m in clean[:last] if m["role"] != "system"][
        -MAX_CONVERSATION:
    ]


def chat(
    db: Session, pub: AgentRtPublication, user: Any, messages: list[dict[str, Any]], *,
    thread_key: str | None, channel: str, wait_seconds: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Run the pinned version for one message and wait (bounded) for its answer."""
    from pycaret_server.agent_runtime import dispatch, limits, memory, ship

    agent = db.get(AgentRtAgent, pub.agent_id)
    if agent is None or agent.status != "active":
        raise ApiError(409, "agent_archived", "This agent is archived.")
    v = version_row(db, agent, pub.version)
    text, earlier = _task(messages)
    if channel == "chat_page":
        cap = (
            pub.public_daily_cap
            if pub.public_daily_cap is not None
            else get_settings().agentrt_public_daily_cap
        )
        if _public_today(db, pub) >= cap:
            raise ApiError(
                429, "agent_public_cap", "This chat has answered its maximum for today.", max=cap
            )
    limits.check_new_run(db, pub.workspace_id)
    ship.check_budget(db, agent)
    thread = None
    if thread_key:
        thread = memory.thread_for(db, agent, f"{channel}:{thread_key}", getattr(user, "id", None))
        memory.append(db, thread, "user", text, None)
        run_input: Any = text
    else:
        run_input = {"message": text, "conversation": earlier} if earlier else text
    run = dispatch.start_run(db, agent, v, user, run_input,
                             trigger={"kind": "publish", "alias": pub.alias, "channel": channel},
                             thread_id=thread.id if thread else None, publication_id=pub.id)  # fmt: skip
    run_id = run.id
    db.commit()
    db.close()  # no connection is held while the agent works
    from pycaret_server.db import get_session

    wait = get_settings().agentrt_publish_wait_seconds if wait_seconds is None else wait_seconds
    deadline = time.monotonic() + max(0.0, wait)
    final = ("succeeded", "failed", "cancelled", "waiting_approval")
    while True:
        with get_session() as s:
            r = s.get(AgentRtRun, run_id)
            if r is not None:
                s.expunge(r)
        if r is None or r.status in final or time.monotonic() >= deadline:
            break
        time.sleep(0.15)
    return result(r, pub, thread_key)


def result(r: AgentRtRun | None, pub: AgentRtPublication, thread_key: str | None) -> dict[str, Any]:
    status_ = r.status if r is not None else "failed"
    if status_ == "succeeded":
        ans = (r.output or {}).get("answer") if isinstance(r.output, dict) else r.output
        content = ans if isinstance(ans, str) else json.dumps(ans, default=str, ensure_ascii=False)
    elif status_ == "waiting_approval":
        content = "This request needs a person's approval before it can continue."
    elif status_ in ("queued", "running"):
        content = "Still working on it. Check the run later."
    else:
        content = "The agent could not finish this request."
    return {
        "run_id": r.id if r is not None else None,
        "status": status_,
        "content": content,
        "error_code": r.error_code if r is not None else None,
        "thread": thread_key,
        "tokens_in": r.tokens_in if r is not None else 0,
        "tokens_out": r.tokens_out if r is not None else 0,
        "alias": pub.alias,
    }


def openai_body(res: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": f"agentrun-{res['run_id'] or uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": f"agent:{res['alias']}",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": res["content"]},
                     "finish_reason": "stop" if res["status"] == "succeeded" else "length"}],
        "usage": {"prompt_tokens": res["tokens_in"], "completion_tokens": res["tokens_out"],
                  "total_tokens": res["tokens_in"] + res["tokens_out"]},
        "mymlflow": {"run_id": res["run_id"], "status": res["status"], "error_code": res["error_code"],
                     "thread": res["thread"]},
    }  # fmt: skip


def openai_sse(res: dict[str, Any]) -> bytes:
    body = openai_body(res)
    chunk = {**{k: body[k] for k in ("id", "created", "model")}, "object": "chat.completion.chunk",
             "choices": [{"index": 0, "delta": {"role": "assistant", "content": res["content"]},
                          "finish_reason": body["choices"][0]["finish_reason"]}],
             "mymlflow": body["mymlflow"]}  # fmt: skip
    return f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()


def count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(AgentRtPublication)
                         .where(AgentRtPublication.workspace_id == workspace_id)) or 0)  # fmt: skip
