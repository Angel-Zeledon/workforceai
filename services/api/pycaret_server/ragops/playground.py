"""Playground: run a message through one to three candidates (endpoint + registry prompt version).

Each candidate is an endpoint alias plus, optionally, a registry prompt reference
(``name@3``, ``name:production`` or ``name``). The prompt is rendered with the variables, the call goes
through the gateway path (budget, caps, guardrails, usage rows) and the whole run is one trace whose
LLM spans carry the prompt reference, so traces and the registry's lineage line up. Nothing is saved
unless tracing is on.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.genai import prompts as prompt_reg
from pycaret_server.genai import tracer
from pycaret_server.genai.models import GenaiPrompt, GenaiPromptVersion, GenaiSpan, GenaiTrace
from pycaret_server.llm_endpoints import internal

MAX_CANDIDATES = 3
MAX_INPUT = 8000


def _candidate_messages(db: Session, workspace_id: str, c: dict[str, Any], convo: list[dict[str, str]]) -> tuple[list[dict[str, str]], str | None]:
    ref = c.get("prompt")
    vars_ = c.get("variables") or {}
    system = c.get("system")
    prompt_label = None
    msgs: list[dict[str, str]] = []
    if ref:
        p, ver = prompt_reg.resolve_ref(db, workspace_id, ref)
        rendered = prompt_reg.render(ver, {k: v for k, v in vars_.items() if isinstance(k, str)})
        if rendered["missing"]:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_playground_missing_variables",
                "the prompt needs values for: " + ", ".join(rendered["missing"][:10]), variables=rendered["missing"][:10],
            )  # fmt: skip
        prompt_label = f"{p.name}@{ver.version}"
        if rendered["kind"] == "chat":
            msgs = [{"role": m["role"], "content": m["content"]} for m in rendered["messages"]]
        else:
            msgs = [{"role": "system", "content": rendered["text"]}]
    elif system:
        msgs = [{"role": "system", "content": str(system)[:8000]}]
    return [*msgs, *convo], prompt_label


def run(db: Session, app: Any, user_id: str, workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    cands = body["candidates"]
    convo = body["messages"]
    max_tokens = int(body.get("max_tokens") or 500)
    temperature = float(body.get("temperature") if body.get("temperature") is not None else 0.2)
    prepared = []
    for i, c in enumerate(cands):
        msgs, label = _candidate_messages(db, workspace_id, c, convo)
        prepared.append((c.get("label") or f"candidate {i + 1}", c["endpoint"], msgs, label))
    db.close()
    results: list[dict[str, Any]] = []
    with tracer.platform_trace(workspace_id, "playground", "chain") as root:
        trace_id = root.raw.trace_id if root is not None else None
        if root is not None:
            root.set_input(convo[-1]["content"][:MAX_INPUT])
        for label, endpoint, msgs, prompt in prepared:
            t0 = time.perf_counter()
            with tracer.span(f"candidate: {label}"[:100], "llm") as sp:
                if sp is not None:
                    sp.set("gen_ai.request.model", endpoint)
                    sp.set("mymlflow.gateway.endpoint", endpoint)
                    if prompt:
                        sp.set("mymlflow.prompt", prompt)
                    sp.set_input(msgs[-1]["content"][:MAX_INPUT])
                try:
                    out = asyncio.run(
                        internal.chat_once(
                            app, user_id, workspace_id, endpoint, msgs, max_tokens=max_tokens, guard=True,
                            temperature=temperature, source="internal",
                        )
                    )
                    results.append(
                        {
                            "label": label, "endpoint": endpoint, "prompt": prompt, "answer": out.content,
                            "tokens_in": out.tokens_in, "tokens_out": out.tokens_out,
                            "cost_usd": round(out.cost_micro / 1_000_000, 6), "latency_ms": int(out.latency_ms),
                            "error": None,
                        }
                    )  # fmt: skip
                    if sp is not None:
                        sp.set_output(out.content[:MAX_INPUT])
                except ApiError as e:
                    results.append(
                        {
                            "label": label, "endpoint": endpoint, "prompt": prompt, "answer": None, "tokens_in": 0,
                            "tokens_out": 0, "cost_usd": 0.0, "latency_ms": int((time.perf_counter() - t0) * 1000),
                            "error": e.code, "params": e.params,
                        }
                    )  # fmt: skip
                    if sp is not None:
                        sp.fail(e.code)
    return {"results": results, "trace_id": trace_id}


def trace_pk(db: Session, workspace_id: str, trace_id: str | None) -> str | None:
    """The stored id of a trace written by :func:`run` (its 32-hex id is what the span carries)."""
    if not trace_id:
        return None
    return db.scalar(select(GenaiTrace.id).where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.trace_id == trace_id))


def seed_from_trace(db: Session, trace: GenaiTrace) -> dict[str, Any]:
    """What to load in the playground to replay a trace: its input, the prompt version and endpoint it used."""
    spans = list(db.scalars(select(GenaiSpan).where(GenaiSpan.trace_pk == trace.id).order_by(GenaiSpan.start_ns)))
    ids = {s.span_id for s in spans}
    root = next((s for s in spans if not s.parent_span_id or s.parent_span_id not in ids), None)
    llm = next((s for s in spans if s.kind == "llm" and s.prompt_version_id), None) or next((s for s in spans if s.kind == "llm"), None)
    ref = None
    if llm is not None and llm.prompt_version_id:
        row = db.execute(
            select(GenaiPrompt.name, GenaiPromptVersion.version)
            .join(GenaiPromptVersion, GenaiPromptVersion.prompt_id == GenaiPrompt.id)
            .where(GenaiPromptVersion.id == llm.prompt_version_id)
        ).first()
        ref = f"{row[0]}@{row[1]}" if row else None
    attrs = (llm.attributes or {}) if llm is not None else {}
    return {
        "trace_id": trace.id,
        "input": ((root.input if root else None) or (llm.input if llm else None) or trace.input_preview or "")[:MAX_INPUT],
        "prompt": ref,
        "endpoint": attrs.get("mymlflow.gateway.endpoint") or None,
        "model": llm.model if llm is not None else None,
        "output": ((root.output if root else None) or trace.output_preview or "")[:MAX_INPUT],
    }
