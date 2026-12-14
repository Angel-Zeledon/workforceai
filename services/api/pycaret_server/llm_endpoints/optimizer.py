"""Cheaper gateway calls: a per-endpoint answer cache and cheap-first routing.

Both are opt-in per endpoint and run inside the gateway's own path (budgets, caps, guardrails and
usage rows still apply to every call).

**Cache.** An exact hit needs the same prompt and options; a semantic hit (``mode=semantic``) also
accepts a *last user message* whose hashed-word vector is close enough (cosine >= threshold) while the
system prompt, earlier turns and every option are identical, so a retrieved context or a different
persona can never be answered with another's text. Keys never hold a prompt: only hashes and a
small vector. A request whose text contains personal data (e-mail, phone, card, IBAN, id, secret)
bypasses the cache entirely, so one person's answer cannot be served to another. Calls with tools,
several choices, a high temperature or a stream are never cached. Entries expire, and every endpoint
and workspace has an entry cap.

**Routing.** Calls that look easy (short, no tools, no strict JSON schema) go to a cheaper model
first. The endpoint's own model is the next attempt: it takes over when the cheap one errors, answers
nothing or refuses, and the wasted cheap call is still billed to the call. The usage row says which
calls were routed and what they saved against the endpoint's own model.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.llm_endpoints.optimizer_models import LlmCacheEntry, LlmCacheSetting, LlmRouteSetting

_log = logging.getLogger(__name__)
DIM = 256
SCAN_LIMIT = 400
_WS = re.compile(r"\s+")
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_PII_KINDS = ["email", "phone", "card", "iban", "ssn", "ip", "id_es", "secret"]


# ----------------------------------------------------------------- settings


def cache_view(row: LlmCacheSetting | None) -> dict[str, Any]:
    if row is None:
        return {"enabled": False, "mode": "exact", "ttl_seconds": 3600, "threshold": 0.95, "max_entries": 1000, "scope": "endpoint", "max_temperature": 0.3}
    return {
        "enabled": row.enabled, "mode": row.mode, "ttl_seconds": row.ttl_seconds, "threshold": row.threshold,
        "max_entries": row.max_entries, "scope": row.scope, "max_temperature": row.max_temperature,
    }  # fmt: skip


def route_view(row: LlmRouteSetting | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "enabled": row.enabled, "cheap_provider_id": row.cheap_provider_id, "cheap_model": row.cheap_model,
        "max_input_tokens": row.max_input_tokens, "simple_only": row.simple_only, "percent": row.percent,
        "escalate_on": list(row.escalate_on or []),
    }  # fmt: skip


def load(db: Session, endpoint_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Active cache / route settings of an endpoint as plain dicts (``None`` when off)."""
    s = get_settings()
    cache = route = None
    if s.gateway_cache_enabled:
        c = db.scalar(select(LlmCacheSetting).where(LlmCacheSetting.endpoint_id == endpoint_id))
        if c is not None and c.enabled:
            cache = cache_view(c)
    r = db.scalar(select(LlmRouteSetting).where(LlmRouteSetting.endpoint_id == endpoint_id))
    if r is not None and r.enabled:
        route = route_view(r)
    return cache, route


# ------------------------------------------------------------------ routing


def route_eligible(route: dict[str, Any], req: dict[str, Any], est_input_tokens: int, request_id: str) -> bool:
    if est_input_tokens > int(route["max_input_tokens"]):
        return False
    if route.get("simple_only", True):
        if req.get("tools") or req.get("functions") or req.get("tool_choice"):
            return False
        rf = req.get("response_format")
        if isinstance(rf, dict) and rf.get("type") not in (None, "text"):
            return False
        for m in req.get("messages") or []:
            c = m.get("content") if isinstance(m, dict) else None
            if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") not in (None, "text") for x in c):
                return False
    pct = int(route.get("percent", 100))
    if pct >= 100:
        return True
    return (zlib.crc32(request_id.encode()) % 100) < pct


def escalation_reason(route: dict[str, Any] | None, flags: dict[str, Any]) -> str | None:
    """Why the cheap answer should not be used (``empty`` / ``refusal``), per the route's rules."""
    if not route:
        return None
    for name in route.get("escalate_on", []):
        if flags.get(name):
            return name
    return None


# -------------------------------------------------------------------- cache


@dataclass
class Hit:
    body: dict[str, Any]
    cost_micro: int
    similarity: float
    exact: bool


def _texts(req: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in req.get("messages") or []:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") in (None, "text"))
        out.append((str(m.get("role", "")), c if isinstance(c, str) else ""))
    return out


def _norm(text: str) -> str:
    return _WS.sub(" ", text.strip().lower())


def cacheable(cfg: dict[str, Any], req: dict[str, Any]) -> bool:
    if req.get("stream") or req.get("tools") or req.get("functions") or req.get("tool_choice"):
        return False
    if int(req.get("n") or 1) != 1:
        return False
    t = req.get("temperature")
    if isinstance(t, (int, float)) and not isinstance(t, bool) and t > float(cfg["max_temperature"]):
        return False
    msgs = _texts(req)
    if not msgs or not any(r == "user" for r, _ in msgs):
        return False
    for m in req.get("messages") or []:
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, list) and any(isinstance(x, dict) and x.get("type") not in (None, "text") for x in c):
            return False
    return True


def eligible(cfg: dict[str, Any] | None, req: dict[str, Any]) -> bool:
    """True when a call may be answered from / stored in the cache (the header says ``miss`` only then)."""
    return cfg is not None and cacheable(cfg, req) and not has_pii(req)


def has_pii(req: dict[str, Any]) -> bool:
    from pycaret_server.ragops import guardrails

    for _role, text in _texts(req):
        if text and guardrails.detect_pii(text, _PII_KINDS):
            return True
    return False


def _vec(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    toks = [w for w in _WORD.findall(text.lower()) if len(w) > 1]
    for g in toks + [a + "_" + b for a, b in zip(toks, toks[1:], strict=False)]:
        h = zlib.crc32(g.encode())
        v[h % DIM] += 1.0 if (h >> 31) & 1 else -1.0
    n = float(np.linalg.norm(v))
    return v / n if n else v


def keys(plan: Any, req: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    msgs = _texts(req)
    last = max(i for i, (r, _t) in enumerate(msgs) if r == "user")
    ctx = json.dumps([(r, _norm(t)) for i, (r, t) in enumerate(msgs) if i != last], ensure_ascii=False)
    opts = json.dumps(
        {"ep": plan.endpoint_id, "max": req.get("max_tokens") or req.get("max_completion_tokens"),
         "t": round(float(req.get("temperature") or 0.0), 1), "rf": req.get("response_format"), "stop": req.get("stop"),
         "top_p": req.get("top_p"), "seed": req.get("seed")},
        sort_keys=True, default=str,
    )  # fmt: skip
    shape = hashlib.sha256((opts + "\x00" + ctx).encode()).hexdigest()
    question = _norm(msgs[last][1])
    scope_key = (plan.user_id or "-")[:40] if cfg["scope"] == "user" else "-"
    return {
        "scope_key": scope_key,
        "shape": shape,
        "key": hashlib.sha256((shape + "\x00" + question).encode()).hexdigest(),
        "vector": _vec(question) if cfg["mode"] == "semantic" else None,
    }


def lookup(plan: Any, req: dict[str, Any]) -> Hit | None:
    """A stored answer for this call, or ``None``. Never raises (a cache problem is a miss)."""
    cfg = plan.cache
    if cfg is None or not cacheable(cfg, req) or has_pii(req):
        return None
    try:
        from pycaret_server.llm_endpoints.core import session_factory

        k = keys(plan, req, cfg)
        now = datetime.now(UTC)
        with session_factory()() as db:
            base = select(LlmCacheEntry).where(
                LlmCacheEntry.endpoint_id == plan.endpoint_id, LlmCacheEntry.scope_key == k["scope_key"], LlmCacheEntry.expires_at > now
            )
            row = db.scalar(base.where(LlmCacheEntry.key_hash == k["key"]).limit(1))
            sim, exact = 1.0, True
            if row is None and cfg["mode"] == "semantic" and k["vector"] is not None:
                cands = db.scalars(
                    base.where(LlmCacheEntry.shape_hash == k["shape"], LlmCacheEntry.vector.is_not(None))
                    .order_by(LlmCacheEntry.created_at.desc()).limit(SCAN_LIMIT)
                ).all()  # fmt: skip
                best, best_s = None, float(cfg["threshold"])
                for c in cands:
                    s = float(np.dot(k["vector"], np.frombuffer(c.vector, dtype="<f4")))
                    if s >= best_s:
                        best, best_s = c, s
                row, sim, exact = best, best_s, False
            if row is None:
                return None
            row.hits += 1
            row.last_hit_at = now
            body = dict(row.response)
            hit = Hit(body, int(row.cost_micro), sim, exact)
            db.commit()
            return hit
    except Exception:  # noqa: BLE001 - the cache must never fail a call
        _log.exception("gateway cache lookup failed (request %s)", getattr(plan, "request_id", "?"))
        return None


def store(plan: Any, req: dict[str, Any], body: dict[str, Any], cost_micro: int, tokens_in: int, tokens_out: int) -> None:
    """Keep a good answer. Never raises."""
    cfg = plan.cache
    if cfg is None or not cacheable(cfg, req) or has_pii(req) or plan.guard_flags:
        return
    try:
        choice = (body.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = msg.get("content")
        if not isinstance(text, str) or not text.strip() or msg.get("tool_calls") or choice.get("finish_reason") not in ("stop", "end_turn", None):
            return
        if len(json.dumps(body)) > 200_000:
            return
        from pycaret_server.llm_endpoints.core import session_factory
        from pycaret_server.llm_endpoints.optimizer_limits import cache_cap, cache_entry_count

        k = keys(plan, req, cfg)
        now = datetime.now(UTC)
        ttl = min(int(cfg["ttl_seconds"]), get_settings().gateway_cache_max_ttl_seconds)
        with session_factory()() as db:
            if db.scalar(select(LlmCacheEntry.id).where(
                LlmCacheEntry.endpoint_id == plan.endpoint_id, LlmCacheEntry.scope_key == k["scope_key"], LlmCacheEntry.key_hash == k["key"], LlmCacheEntry.expires_at > now,
            ).limit(1)):  # fmt: skip
                return
            db.execute(delete(LlmCacheEntry).where(LlmCacheEntry.endpoint_id == plan.endpoint_id, LlmCacheEntry.expires_at <= now))
            per_ep = min(int(cfg["max_entries"]), get_settings().gateway_cache_max_entries_endpoint)
            held = int(db.scalar(select(func.count()).select_from(LlmCacheEntry).where(LlmCacheEntry.endpoint_id == plan.endpoint_id)) or 0)
            if held >= per_ep:
                old = db.scalars(
                    select(LlmCacheEntry.id).where(LlmCacheEntry.endpoint_id == plan.endpoint_id).order_by(LlmCacheEntry.created_at).limit(held - per_ep + 1)
                ).all()
                db.execute(delete(LlmCacheEntry).where(LlmCacheEntry.id.in_(old)))
            cap = cache_cap(db, plan.workspace_id)
            if cap is not None and cache_entry_count(db, plan.workspace_id) >= cap:
                old = db.scalars(
                    select(LlmCacheEntry.id).where(LlmCacheEntry.workspace_id == plan.workspace_id).order_by(LlmCacheEntry.created_at).limit(1)
                ).all()
                if cap == 0:
                    db.commit()
                    return
                db.execute(delete(LlmCacheEntry).where(LlmCacheEntry.id.in_(old)))
            db.add(
                LlmCacheEntry(
                    workspace_id=plan.workspace_id, endpoint_id=plan.endpoint_id, scope_key=k["scope_key"], key_hash=k["key"],
                    shape_hash=k["shape"], vector=np.asarray(k["vector"], dtype="<f4").tobytes() if k["vector"] is not None else None,
                    response=body, input_tokens=tokens_in, output_tokens=tokens_out, cost_micro=cost_micro, created_at=now,
                    expires_at=now + timedelta(seconds=ttl),
                )
            )  # fmt: skip
            db.commit()
    except Exception:  # noqa: BLE001
        _log.exception("gateway cache store failed (request %s)", getattr(plan, "request_id", "?"))


def purge(db: Session, endpoint_id: str) -> int:
    n = db.execute(delete(LlmCacheEntry).where(LlmCacheEntry.endpoint_id == endpoint_id)).rowcount or 0
    db.commit()
    return int(n)


def purge_expired(batch: int = 5000) -> int:
    from pycaret_server.llm_endpoints.core import session_factory

    with session_factory()() as db:
        ids = db.scalars(select(LlmCacheEntry.id).where(LlmCacheEntry.expires_at <= datetime.now(UTC)).limit(batch)).all()
        if ids:
            db.execute(delete(LlmCacheEntry).where(LlmCacheEntry.id.in_(ids)))
            db.commit()
        return len(ids)
