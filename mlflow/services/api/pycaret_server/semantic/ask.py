"""Ask your data, over a semantic model: a question becomes a model request, our code runs it.

The model sees the vocabulary of the semantic model (entities, visible columns with roles, measures with
units, hierarchies), never rows. Its answer is a request in the same grammar the guided builder and the
dashboard panels use (``measures``, ``dimensions``, ``filters``, ``order``, ``limit``); it is validated and run by
``semantic.service.run_query`` (our code, row security included) and checked once more with the validator's
message when the first answer is refused. One more call words the result. Advisory only: nothing is saved.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.ask_data import dsl
from pycaret_server.ask_data import llm as ask_llm
from pycaret_server.ask_data.llm import OUTPUT_SCHEMA, AskLLMError, clean_summary
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text
from pycaret_server.llm.router import ConsultationContext, ConsultationFailed, NoLLMConfigured, get_router
from pycaret_server.semantic.spec import SemanticError

REQUEST_SYSTEM = (
    "You turn a question about a business model into a query request. You never write code or SQL. "
    "Return ONLY JSON matching the output schema; put the request in suggested_config_json.\n"
    'Request keys: "measures": [measure key] (1 to 6, required), "dimensions": [{"entity","column","level"?} or '
    '{"hierarchy","level"}] (at most 4), "filters": [{"entity","column","op","value"?}], '
    '"order": [{"by": measure key or "entity.column", "direction": "asc|desc"}], "limit": 1..500.\n'
    "ops: eq ne gt gte lt lte in not_in between(value=[low,high]) contains starts_with is_null not_null. "
    "A date column used as a dimension needs a level: year, quarter, month or day. Measures whose "
    "description mentions a period (growth, year to date, previous period, rolling) need exactly one date "
    "dimension with a level. Dates in filters are ISO strings. Use ONLY the measure keys and the entity / column "
    "names listed; the measures already know how to join and calculate. If the question cannot be answered with "
    "them, return an empty suggested_config_json and explain why in reasoning_summary (one short sentence).\n"
) + UNTRUSTED_INPUT_RULE


def vocabulary(spec: dict[str, Any]) -> dict[str, Any]:
    """What the model may use, as plain data (also what the UI shows next to the question box)."""
    return {
        "entities": [
            {
                "key": e["key"],
                "label": e["label"],
                "columns": [
                    {"name": c["name"], "role": c["role"], "label": c.get("label")}
                    for c in e["columns"]
                    if not c.get("hidden")
                ],
            }
            for e in spec["entities"]
        ],
        "measures": [
            {
                "key": m["key"],
                "label": m["label"],
                "unit": m["unit"],
                "description": m.get("description"),
                "formula": m.get("formula") if m["kind"] == "formula" else None,
            }
            for m in spec["measures"]
        ],
        "hierarchies": [
            {"key": h["key"], "label": h["label"], "levels": h["levels"]} for h in spec.get("hierarchies", [])
        ],
    }


def request_prompt(question: str, spec: dict[str, Any]) -> str:
    vocab = vocabulary(spec)
    return json.dumps(
        {
            "question": clean_text(question, ask_llm.MAX_QUESTION_CHARS),
            **{k: _clean(v) for k, v in vocab.items()},
        },
        ensure_ascii=False,
        default=str,
    )


def _clean(node: Any) -> Any:
    if isinstance(node, str):
        return clean_text(node, 300)
    if isinstance(node, list):
        return [_clean(x) for x in node]
    if isinstance(node, dict):
        return {k: _clean(v) for k, v in node.items()}
    return node


def summary_prompt(question: str, result: dict[str, Any]) -> str:
    cols = [c["label"] for c in result["columns"]][: ask_llm.SUMMARY_COLUMNS]
    rows = [
        [clean_text(v, 60) if isinstance(v, str) else v for v in r[: ask_llm.SUMMARY_COLUMNS]]
        for r in result["rows"][: ask_llm.SUMMARY_ROWS]
    ]
    return json.dumps(
        {
            "question": clean_text(question, ask_llm.MAX_QUESTION_CHARS),
            "rows_in_result": result["row_count"],
            "result": {"columns": [clean_text(c, 60) for c in cols], "rows": rows},
        },
        ensure_ascii=False,
        default=str,
    )


@dataclass
class Answer:
    request: dict[str, Any]
    result: dict[str, Any]
    model: str


def _consult(db: Session, ctx: ConsultationContext) -> tuple[Any, Any]:
    try:
        return get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise AskLLMError("unavailable", str(exc)) from exc
    except ConsultationFailed as exc:
        raise AskLLMError("failed", str(exc)) from exc


def ask_for_answer(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    question: str,
    spec: dict[str, Any],
    run: Callable[[dict[str, Any]], dict[str, Any]],
    language: str | None,
    charge: Callable[[], None] | None = None,
) -> Answer:
    """The request for ``question`` and its result. ``run`` raises :class:`SemanticError` for a refused request.

    One retry with the refusal message; then ``AskLLMError("unusable")``.
    """
    user_msg = request_prompt(question, spec)
    feedback = ""
    for attempt in range(2):
        if attempt and charge is not None:
            charge()
        ctx = ConsultationContext(
            workspace_id=workspace_id,
            user_id=user_id,
            consultation_type="data_question",
            system=REQUEST_SYSTEM,
            user=user_msg + feedback,
            output_schema=OUTPUT_SCHEMA,
            language=language,
            redact=True,
        )
        advice, row = _consult(db, ctx)
        raw = advice.suggested_config_json
        if not raw:
            raise AskLLMError("unanswerable", clean_text(advice.reasoning_summary, 300))
        if not isinstance(raw, dict):
            raise AskLLMError("unusable", "not an object")
        try:
            return Answer(raw, run(raw), row.model_name)
        except (SemanticError, dsl.PlanError) as exc:
            feedback = (
                "\n\nYour previous request was rejected: "
                + clean_text(str(exc), 200)
                + ". Return a corrected request using only the listed measures, entities and columns."
            )
            if attempt == 1:
                raise AskLLMError("unusable", str(exc)) from exc
    raise AskLLMError("unusable")  # pragma: no cover


def summarise(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    question: str,
    result: dict[str, Any],
    language: str | None,
    charge: Callable[[], None] | None = None,
) -> str | None:
    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user_id,
        consultation_type="data_summary",
        system=ask_llm.SUMMARY_SYSTEM,
        user=summary_prompt(question, result),
        output_schema=OUTPUT_SCHEMA,
        language=language,
        redact=True,
    )
    try:
        if charge is not None:
            charge()
        advice, _row = get_router().consult(db, ctx)
    except Exception:  # noqa: BLE001 - the table is a complete answer without the sentence
        return None
    return clean_summary(advice.reasoning_summary)
