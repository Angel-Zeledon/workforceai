"""Agent memory: conversation threads and a long-term store with retention.

* **Threads.** A run that names a thread (``thread`` on the run, the ``user`` of an
  OpenAI-format call, a chat-page session) sees the last messages of that thread in its prompt
  and appends its question and final answer. A thread keeps at most
  ``PYCARET_AGENTRT_THREAD_MAX_MESSAGES`` messages (oldest dropped).
* **Long-term memory.** Plain-text items per agent (``agent`` scope, or ``thread:<key>``),
  written by the ``remember`` tool (a write tool: it follows the version's approval rules) or by
  a person, recalled by lexical relevance (a small BM25 written here; no vector dependency).
  Items expire after the spec's ``memory.retention_days``; an agent keeps at most
  ``PYCARET_AGENTRT_MEMORY_MAX_ITEMS`` (oldest dropped); an evaluation account caps the
  workspace with ``max_agent_memory_items``.

Memory text is untrusted content: it reaches the model inside a labelled data field.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtMemory,
    AgentRtMessage,
    AgentRtThread,
)
from pycaret_server.config import get_settings

MAX_TEXT = 4000
MAX_KEY = 120
_TOKEN = re.compile(r"[\w]+", re.UNICODE)


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ threads


def thread_for(db: Session, agent: AgentRtAgent, key: str, user_id: str | None) -> AgentRtThread:
    """The thread ``key`` of ``agent`` (created on first use)."""
    key = key.strip()[:MAX_KEY]
    row = db.scalar(
        select(AgentRtThread).where(AgentRtThread.agent_id == agent.id, AgentRtThread.key == key)
    )
    if row is None:
        row = AgentRtThread(
            workspace_id=agent.workspace_id,
            agent_id=agent.id,
            key=key,
            messages=0,
            created_by=user_id,
        )
        db.add(row)
        db.flush()
    return row


def append(db: Session, thread: AgentRtThread, role: str, content: Any, run_id: str | None) -> None:
    """Add one message and drop the oldest past the per-thread cap."""
    text = content if isinstance(content, str) else _json(content)
    text = text[: MAX_TEXT * 4]
    seq = (
        db.scalar(select(func.max(AgentRtMessage.seq)).where(AgentRtMessage.thread_id == thread.id))
        or 0
    ) + 1
    t = _now()
    db.add(AgentRtMessage(thread_id=thread.id, seq=seq, role=role, content=text, run_id=run_id,
                          created_at=t))  # fmt: skip
    if thread.title is None and role == "user":
        thread.title = text[:200]
    thread.last_message_at = t
    cap = get_settings().agentrt_thread_max_messages
    if seq > cap:
        db.execute(
            delete(AgentRtMessage).where(
                AgentRtMessage.thread_id == thread.id, AgentRtMessage.seq <= seq - cap
            )
        )
    thread.messages = min(seq, cap)
    db.flush()


def history(db: Session, thread_id: str, limit: int) -> list[dict[str, str]]:
    """The last ``limit`` messages, oldest first."""
    if limit <= 0:
        return []
    rows = db.scalars(
        select(AgentRtMessage)
        .where(AgentRtMessage.thread_id == thread_id)
        .order_by(AgentRtMessage.seq.desc())
        .limit(limit)
    ).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


def _json(value: Any) -> str:
    import json

    if isinstance(value, dict) and set(value) == {"answer"}:
        value = value["answer"]
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)


# ------------------------------------------------------------------ long-term


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if len(t) > 1]


def rank(query: str, texts: list[str], k: int) -> list[tuple[int, float]]:
    """BM25 (k1=1.2, b=0.75) of ``texts`` for ``query``: ``(index, score)`` best first, score > 0."""
    q = set(_tokens(query))
    if not q or not texts:
        return []
    docs = [_tokens(t) for t in texts]
    n = len(docs)
    avg = sum(len(d) for d in docs) / n or 1.0
    df: Counter[str] = Counter()
    for d in docs:
        df.update(set(d) & q)
    out: list[tuple[int, float]] = []
    for i, d in enumerate(docs):
        tf = Counter(d)
        score = 0.0
        for term in q:
            f = tf.get(term, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(d) / avg))
        if score > 0:
            out.append((i, score))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out[:k]


def purge_expired(db: Session, agent_id: str | None = None) -> int:
    q = delete(AgentRtMemory).where(
        AgentRtMemory.expires_at.is_not(None), AgentRtMemory.expires_at < _now()
    )
    if agent_id:
        q = q.where(AgentRtMemory.agent_id == agent_id)
    n = db.execute(q.execution_options(synchronize_session=False)).rowcount or 0
    db.flush()
    return int(n)


def check_cap(db: Session, workspace_id: str) -> None:
    """``plan_limit`` when an evaluation account already keeps its maximum of memory items."""
    from pycaret_server.agent_runtime.limits import check_count

    check_count(
        db,
        workspace_id,
        "max_agent_memory_items",
        "agent_memory_items",
        select(func.count())
        .select_from(AgentRtMemory)
        .where(AgentRtMemory.workspace_id == workspace_id),
    )


def remember(
    db: Session,
    agent: AgentRtAgent,
    text: str,
    *,
    scope: str = "agent",
    retention_days: int | None = None,
    run_id: str | None = None,
    user_id: str | None = None,
) -> AgentRtMemory:
    """Store one item (oldest items past the per-agent cap are dropped)."""
    text = (text or "").strip()[:MAX_TEXT]
    purge_expired(db, agent.id)
    check_cap(db, agent.workspace_id)
    days = retention_days or get_settings().agentrt_memory_retention_days
    t = _now()
    row = AgentRtMemory(
        workspace_id=agent.workspace_id,
        agent_id=agent.id,
        scope=scope[:140],
        text=text,
        run_id=run_id,
        created_by=user_id,
        created_at=t,
        expires_at=t + timedelta(days=days),
    )
    db.add(row)
    db.flush()
    cap = get_settings().agentrt_memory_max_items
    have = (
        db.scalar(
            select(func.count())
            .select_from(AgentRtMemory)
            .where(AgentRtMemory.agent_id == agent.id)
        )
        or 0
    )
    if have > cap:
        old = db.scalars(
            select(AgentRtMemory.id)
            .where(AgentRtMemory.agent_id == agent.id)
            .order_by(AgentRtMemory.created_at, AgentRtMemory.id)
            .limit(have - cap)
        ).all()
        db.execute(delete(AgentRtMemory).where(AgentRtMemory.id.in_(old)))
        db.flush()
    return row


def recall(
    db: Session, agent_id: str, query: str, k: int, scopes: tuple[str, ...] = ("agent",)
) -> list[dict[str, Any]]:
    """The ``k`` most relevant live items of ``scopes`` (bounded scan of the newest items)."""
    rows = db.scalars(
        select(AgentRtMemory)
        .where(
            AgentRtMemory.agent_id == agent_id,
            AgentRtMemory.scope.in_(scopes),
            (AgentRtMemory.expires_at.is_(None)) | (AgentRtMemory.expires_at >= _now()),
        )
        .order_by(AgentRtMemory.created_at.desc())
        .limit(get_settings().agentrt_memory_max_items)
    ).all()
    hits = rank(query, [r.text for r in rows], k)
    return [
        {
            "id": rows[i].id,
            "text": rows[i].text,
            "score": round(s, 4),
            "created_at": rows[i].created_at.isoformat(),
        }  # fmt: skip
        for i, s in hits
    ]
