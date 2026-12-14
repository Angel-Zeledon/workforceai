"""An advisory brief for a request, written by the workspace's own language model.

The answer is a *draft*: it is returned to the person, who edits and saves it (or not). Nothing
is stored here and nothing runs. With no model configured, or when the call fails, the plain
template brief answers instead and ``source`` says so.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text, plain_text
from pycaret_server.requests import service
from pycaret_server.requests.models import DataRequest

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_config_json", "suggested_action", "reasoning_summary", "risk_flags"],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "description": "{'brief': str, 'questions': [str]}",
            "additionalProperties": True,
        },
        "suggested_action": {"type": "string", "description": "Leave empty."},
        "reasoning_summary": {"type": "string", "description": "Leave empty."},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
}

SYSTEM = (
    "You help a data-science team turn an analyst's request into a short work brief. Write the brief "
    "in plain prose: the business question, the metric, what data it likely needs, how success could be "
    "measured, and two or three clarifying questions for the analyst. Do not promise results and do not "
    "claim anything about the data you were not given."
    + UNTRUSTED_INPUT_RULE
    + 'Answer with suggested_config_json = {"brief": string, "questions": [string, ...]}.'
)


def draft(db: Session, r: DataRequest, user_id: str, lang: str) -> dict[str, Any]:
    """``{"brief", "questions", "source", "note"}`` for a request; never raises for a model failure."""
    from pycaret_server.llm.router import (
        ConsultationContext,
        ConsultationFailed,
        NoLLMConfigured,
        get_router,
    )

    fallback = {"brief": service.template_brief(db, r, lang), "questions": [], "source": "template"}
    payload = {
        "title": clean_text(r.title, 160),
        "question": clean_text(r.question, 2000),
        "target_metric": clean_text(r.target_metric or "", 200),
        "priority": r.priority,
        "context_kind": r.context_kind,
        "context_name": clean_text(r.context_name or "", 200),
        "sql": clean_text((r.context_json or {}).get("sql") or "", 1500),
    }
    import json

    ctx = ConsultationContext(
        workspace_id=r.workspace_id,
        user_id=user_id,
        consultation_type="request_brief",
        system=SYSTEM,
        user=json.dumps(payload, ensure_ascii=False),
        output_schema=OUTPUT_SCHEMA,
        language=lang,
        max_tokens=700,
        redact=True,
    )
    try:
        advice, _row = get_router().consult(db, ctx)
    except NoLLMConfigured:
        return {**fallback, "note": "no_llm"}
    except (ConsultationFailed, RuntimeError):
        return {**fallback, "note": "llm_failed"}
    cfg = advice.suggested_config_json or {}
    text = cfg.get("brief")
    if not isinstance(text, str) or not text.strip():
        return {**fallback, "note": "llm_failed"}
    text, _changed = plain_text(text.strip()[:6000])
    qs = [
        plain_text(str(q)[:300])[0] for q in (cfg.get("questions") or [])[:5] if isinstance(q, str)
    ]
    return {"brief": text, "questions": qs, "source": "llm", "note": None}
