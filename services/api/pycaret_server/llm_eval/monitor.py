"""Quality flags and optional sampling of live (non-stream) gateway calls.

Runs inside the gateway after a successful chat call and must never break it: every
failure here is swallowed by the caller. Nothing is stored unless the endpoint's
monitoring settings turn sampling on (``sample_rate`` > 0, off by default); a sample
keeps a redacted, truncated prompt and answer until ``expires_at``.
"""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from pycaret_server.llm_eval import scoring
from pycaret_server.redaction import redact_text

SAMPLE_CHARS = 4000

#: Phrases a model uses to decline (en + es). An estimate, not a classifier: only the start
#: of a short answer is looked at, so a long answer that quotes "I cannot" is not a refusal.
_REFUSAL = re.compile(
    r"(?is)^\W*(?:"
    r"i\s*(?:'m|am)\s+(?:sorry|unable|not able)|"
    r"i\s+(?:can(?:no|')t|cannot|won't|will not|am not allowed)|"
    r"sorry,?\s+(?:but\s+)?i|"
    r"as an ai(?: language model)?,?\s+i\s+(?:can(?:no|')t|cannot|am not able)|"
    r"lo siento|"
    r"no puedo (?:ayudar|ayudarte|hacer|cumplir|proporcionar|responder|asistir)|"
    r"no (?:me es posible|estoy en condiciones)|"
    r"disculpa,?\s+pero\s+no"
    r")"
)
_SHORT = 600


def is_refusal(answer: str, finish_reason: str | None = None, refusal_field: Any = None) -> bool:
    if finish_reason == "content_filter" or (isinstance(refusal_field, str) and refusal_field.strip()):
        return True
    text = answer.strip()
    return bool(text) and len(text) <= _SHORT and _REFUSAL.match(text) is not None


def answer_of(body: dict[str, Any]) -> tuple[str, str | None, Any]:
    """``(text, finish_reason, refusal)`` of an OpenAI-format chat body."""
    choice = (body.get("choices") or [{}])[0] or {}
    msg = choice.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):  # content parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    text = content if isinstance(content, str) else ""
    return text, choice.get("finish_reason"), msg.get("refusal")


def _tool_calls(body: dict[str, Any]) -> Any:
    choice = (body.get("choices") or [{}])[0] or {}
    return (choice.get("message") or {}).get("tool_calls")


def prompt_text(req: dict[str, Any]) -> str:
    parts: list[str] = []
    for m in req.get("messages") or []:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
        if isinstance(c, str):
            parts.append(f"[{str(m.get('role', ''))[:12]}] {c}")
    return "\n".join(parts)


def inspect(
    cfg: dict[str, Any] | None,
    req: dict[str, Any],
    body: dict[str, Any],
    request_id: str,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Flags (and maybe a sample) of one finished chat call; ``cfg`` is ``Plan.monitor``."""
    cfg = cfg or {}
    text, finish, refusal_field = answer_of(body)
    flags: dict[str, Any] = {
        "empty": not text.strip() and not _tool_calls(body),
        "refusal": is_refusal(text, finish, refusal_field),
        "schema_failed": None,
        "sample": None,
    }
    schema = cfg.get("json_schema")
    if schema and not flags["empty"]:
        ok, value = scoring.parse_json(text)
        flags["schema_failed"] = (not ok) or bool(scoring.schema_errors(value, schema, limit=1))
    elif schema:
        flags["schema_failed"] = True
    rate = float(cfg.get("sample_rate") or 0.0)
    if rate > 0 and (rng or random).random() < rate:
        names = [k for k in ("empty", "refusal", "schema_failed") if flags[k]]
        days = int(cfg.get("sample_retention_days") or 7)
        now = datetime.now(UTC)
        flags["sample"] = {
            "request_id": request_id,
            "prompt": redact_text(prompt_text(req))[:SAMPLE_CHARS],
            "answer": redact_text(text)[:SAMPLE_CHARS],
            "flags": names,
            "created_at": now,
            "expires_at": now + timedelta(days=days),
        }
    return flags
