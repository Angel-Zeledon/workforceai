"""The two model calls of "Ask your data": a plan, then one sentence.

Call 1 sees the question and the schema (names, kinds, ranges, a few quoted
sample values of low-cardinality text columns) and returns a plan in the DSL.
Call 2 sees only the computed result table and returns one plain sentence.
Both go through ``LLMRouter`` (the workspace's key or local model, the egress
guard, the audit row). The model never writes code: its plan is validated by
``dsl.validate_plan`` and run by ``executor``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data.dsl import Column
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text, plain_text
from pycaret_server.llm.router import (
    ConsultationContext,
    ConsultationFailed,
    NoLLMConfigured,
    get_router,
)

MAX_QUESTION_CHARS = 500
SUMMARY_ROWS = 12
SUMMARY_COLUMNS = 8
MAX_SUMMARY_CHARS = 300
#: A bare domain ("evil.com/login", "evil dot com") is not a link to the UI, but is no use to the reader.
_DOMAIN = re.compile(
    r"\b(?:[a-z0-9-]+(?:\.| dot )){1,4}(?:com|net|org|io|co|es|ru|cn|xyz|info|app|dev|ai|me|biz|top|"
    r"site|online|link|click|tk|ly|gl|cc|ws|vip|shop|live|store|support)\b(?:/\S*)?",
    re.IGNORECASE,
)

PLAN_SYSTEM = (
    "You turn a question about a table into a query plan. You never write code. "
    "Return ONLY JSON matching the output schema; put the plan in suggested_config_json.\n"
    "Plan keys (all optional except one of select / aggregations): "
    '"select": [column], "filters": [{"column","part"?,"op","value"?}], '
    '"group_by": [{"column","part"?|"bins"?}], "aggregations": [{"fn","column"?,"as"?}], '
    '"sort": [{"by","direction":"asc|desc"}], "limit": 1..200, "chart": {"type","x"?,"y"?}.\n'
    "ops: eq ne gt gte lt lte in not_in between(value=[low,high]) contains starts_with is_null "
    "not_null. fn: count (column optional) sum mean median min max nunique. sum/mean/median need a "
    "numeric column. part (date columns only): year quarter month day weekday hour; a month filter is "
    '{"column":"<date>","part":"month","op":"eq","value":12}. bins (numeric only): 2..50. Dates '
    "are ISO strings. Use select for raw rows, aggregations (with group_by) for totals. sort.by is "
    "an output column (a group_by label such as 'region' or 'date (month)', or an aggregation 'as'). "
    "chart: bar/line need a numeric y; scatter needs two numeric outputs (use select of two "
    "columns to study a relationship); histogram needs a numeric x; box needs a numeric y. "
    "Use ONLY the column names listed. If the question cannot be answered with these columns, "
    "return an empty suggested_config_json and explain why in reasoning_summary (one short sentence).\n"
) + UNTRUSTED_INPUT_RULE

METRIC_RULES = (
    "The user's workspace has APPROVED METRIC DEFINITIONS (key 'metrics' of the input). They are the "
    "agreed way to compute those numbers. When the question asks for one of them (by its name or a "
    "synonym), answer with the aggregation {\"fn\": \"metric\", \"metric\": \"<slug>\"} (optionally "
    "with \"as\") instead of summing or averaging a column yourself; group_by, filters on dates or "
    "other columns, sort and chart work as usual. You cannot create, change or approve a definition: "
    "never invent a slug. If no definition fits, use the normal aggregations.\n"
)

SUMMARY_SYSTEM = (
    "You write ONE short plain sentence (at most 30 words) that answers the user's question using "
    "only the computed result given. Do not invent numbers or causes, do not give advice, no "
    "markdown, no links. Put the sentence in reasoning_summary and leave the other fields empty.\n"
) + UNTRUSTED_INPUT_RULE

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_config_json", "suggested_action", "reasoning_summary", "risk_flags"],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "description": "The query plan, or {} when the question cannot be answered.",
            "additionalProperties": True,
        },
        "suggested_action": {"type": "string"},
        "reasoning_summary": {"type": "string"},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
}


class AskLLMError(RuntimeError):
    """``kind``: ``unavailable`` (no model), ``failed`` (the call errored), ``unusable``
    (no valid plan after one retry), ``unanswerable`` (the model says it cannot)."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def plan_prompt(
    question: str, rows: int, facts: list[dict[str, Any]], metric_context: list[dict[str, Any]] | None = None
) -> str:
    payload: dict[str, Any] = {
        "question": clean_text(question, MAX_QUESTION_CHARS),
        "rows": rows,
        "columns": facts,
    }
    if metric_context:
        payload["metrics"] = [
            {k: (clean_text(v, 300) if isinstance(v, str) else v) for k, v in m.items()}
            for m in metric_context
        ]
    return json.dumps(payload, ensure_ascii=False, default=str)


def summary_prompt(question: str, plan: dict, result: dict[str, Any]) -> str:
    cols = result["columns"][:SUMMARY_COLUMNS]
    rows = [
        [clean_text(v, 60) if isinstance(v, str) else v for v in r[:SUMMARY_COLUMNS]]
        for r in result["rows"][:SUMMARY_ROWS]
    ]
    payload = {
        "question": clean_text(question, MAX_QUESTION_CHARS),
        "plan_in_words": dsl.describe_plan(plan),
        "matched_rows": result["matched_rows"],
        "result": {"columns": [clean_text(c, 60) for c in cols], "rows": rows},
        "rows_shown_of": len(result["rows"]),
        "correlation": result.get("correlation"),
    }
    return json.dumps(payload, ensure_ascii=False, default=str)


def clean_summary(text: str) -> str | None:
    """One line of plain text, links removed, capped; ``None`` when nothing is left."""
    out, _ = plain_text(clean_text(text or "", 1000))
    out = _DOMAIN.sub("[link removed]", out)
    out = re.sub(r"[`*_#>]+", "", out).strip()
    if not out:
        return None
    if len(out) > MAX_SUMMARY_CHARS:
        cut = out[:MAX_SUMMARY_CHARS]
        out = (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(",;:") + "..."
    return out


@dataclass
class PlanAnswer:
    plan: dict
    model: str
    #: Slugs of matched definitions the plan did not use after the retry (an ad-hoc fallback).
    missed: list[str] | None = None


def ask_for_plan(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    question: str,
    columns: list[Column],
    facts: list[dict[str, Any]],
    rows: int,
    language: str | None,
    charge: Callable[[], None] | None = None,
    metric_names: dict[str, str] | None = None,
    metric_context: list[dict[str, Any]] | None = None,
    required_metrics: list[str] | None = None,
) -> PlanAnswer:
    """The validated plan for ``question`` (one retry with the validator's message).

    ``metric_context`` (approved definitions, read-only text) lets the model use
    ``{"fn": "metric"}``; a definition the question named (``required_metrics``) that the plan
    left out triggers the same single retry, then the plan is accepted as an ad-hoc fallback.
    """
    router = get_router()
    user_msg = plan_prompt(question, rows, facts, metric_context)
    system = PLAN_SYSTEM + (METRIC_RULES if metric_context else "")
    feedback = ""
    for attempt in range(2):
        if attempt and charge is not None:
            charge()  # the retry is a second paid call
        ctx = ConsultationContext(
            workspace_id=workspace_id,
            user_id=user_id,
            consultation_type="data_question",
            system=system,
            user=user_msg + feedback,
            output_schema=OUTPUT_SCHEMA,
            language=language,
            redact=True,
        )
        try:
            advice, row = router.consult(db, ctx)
        except NoLLMConfigured as exc:
            raise AskLLMError("unavailable", str(exc)) from exc
        except ConsultationFailed as exc:
            raise AskLLMError("failed", str(exc)) from exc
        raw = advice.suggested_config_json
        if not raw:
            raise AskLLMError("unanswerable", clean_text(advice.reasoning_summary, 300))
        try:
            plan = dsl.validate_plan(raw, columns, metric_names)
            used = {a["metric"] for a in plan.get("aggregations", []) if a["fn"] == "metric"}
            missed = (
                [m for m in (required_metrics or []) if m not in used]
                if plan.get("aggregations")
                else []
            )
            if missed and attempt == 0:
                feedback = (
                    "\n\nThe question names an approved metric definition ("
                    + ", ".join(missed)
                    + ") that your plan did not use. Use {\"fn\": \"metric\", \"metric\": \"<slug>\"}."
                )
                continue
            return PlanAnswer(plan, row.model_name, missed or None)
        except dsl.PlanError as exc:
            feedback = (
                "\n\nYour previous plan was rejected: "
                + clean_text(str(exc), 200)
                + ". Return a corrected plan using only the listed columns."
            )
            if attempt == 1:
                raise AskLLMError("unusable", str(exc)) from exc
    raise AskLLMError("unusable")  # pragma: no cover


def ask_for_summary(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    question: str,
    plan: dict,
    result: dict[str, Any],
    language: str | None,
    charge: Callable[[], None] | None = None,
) -> str | None:
    """One sentence about the computed result; any failure gives ``None`` (the answer stands)."""
    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user_id,
        consultation_type="data_summary",
        system=SUMMARY_SYSTEM,
        user=summary_prompt(question, plan, result),
        output_schema=OUTPUT_SCHEMA,
        language=language,
        redact=True,
    )
    try:
        if charge is not None:
            charge()
        advice, _row = get_router().consult(db, ctx)
    except Exception:  # noqa: BLE001 — the table and chart are still a complete answer
        return None
    return clean_summary(advice.reasoning_summary)
