"""Dataset consultant — reads a CSV's profile and suggests a task + target +
preprocessing strategy + risk flags.

Privacy contract (audit LL-4, same rule as the T34 pipeline assistant): the
prompt carries column names, dtypes, cardinality and null fraction of a
200-row sample, plus the row count. It never carries rows or cell values
(no sample values, top values, min / max): column types + cardinality are
what task inference needs, and cell values are personal data that must not
reach a third-party provider. Column names are untrusted input; they go out
cleaned and capped (``prompt_safety``), at most ``MAX_COLUMNS`` of them.
"""

from __future__ import annotations

import io
import json

import pandas as pd

from pycaret_server.llm.prompt_safety import (
    MAX_COLUMNS,
    MAX_NAME_CHARS,
    UNTRUSTED_INPUT_RULE,
    clean_text,
)
from pycaret_server.llm.schemas import LLMAdvice


def _count_data_rows(csv_bytes: bytes) -> int:
    """Count data rows (lines minus the header) without parsing the whole CSV.

    Line-counting, not ``len(pd.read_csv(...))``: the point is to report the
    real dataset size to the LLM while only ever materialising the 200-row
    sample. Embedded newlines inside quoted fields inflate the count — the
    same approximation the file-based version made.
    """
    if not csv_bytes:
        return 0
    lines = csv_bytes.count(b"\n") + (0 if csv_bytes.endswith(b"\n") else 1)
    return max(0, lines - 1)


# System prompt — keeps the LLM inside its lane.
SYSTEM = (
    "You are a senior data-science consultant reviewing a new dataset for a "
    "PyCaret experiment. Your job is to suggest the task type, target column, "
    "preprocessing strategy, and primary metric. You must:\n"
    "- Base every recommendation on the profile provided; do not invent columns.\n"
    "- Flag target-leakage risks, class-imbalance, small samples, or high-cardinality "
    "categorical features that could break downstream AutoML.\n"
    "- Return ONLY structured JSON matching the tool / output schema — no prose outside it.\n"
    "- Be conservative: recommend the simplest preprocessing that makes sense; "
    "the user will override if needed.\n"
) + UNTRUSTED_INPUT_RULE

# JSON-schema mirror of `LLMAdvice`. Every provider is called with this.
# `additionalProperties` stays false so the model can't invent top-level fields.
OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "suggested_config_json",
        "suggested_action",
        "reasoning_summary",
        "risk_flags",
    ],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "description": (
                "Partial RunConfig hint. Common keys: task_type, target, "
                "primary_metric, preprocessing.{normalize,encoding,imputation}, "
                "class_imbalance_strategy."
            ),
            "additionalProperties": True,
        },
        "suggested_action": {
            "type": "string",
            "description": "One-line user-facing action (e.g. 'Start a classification run with fold=5').",
        },
        "reasoning_summary": {
            "type": "string",
            "description": "Plain-prose explanation (2-5 sentences).",
        },
        "risk_flags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Named signals (e.g. 'target_leakage_suspected', 'small_sample', 'high_cardinality_features').",
        },
    },
}


def csv_column_profile(csv_bytes: bytes) -> dict:
    """Aggregate, value-free profile of a CSV for the LLM prompts.

    Shared by the dataset consultant and the experiment designer. Reads the
    header + a 200-row sample for types and cardinality only.
    """
    head = pd.read_csv(io.BytesIO(csv_bytes), nrows=200)
    columns = []
    seen: set[str] = set()
    for idx, c in enumerate(list(head.columns)[:MAX_COLUMNS]):
        series = head[c]
        name = clean_text(c)
        if name in seen:  # names cut at the cap can collide: tag the later ones
            name = f"{name[: MAX_NAME_CHARS - 8]}#{idx}"
        seen.add(name)
        columns.append(
            {
                "name": name,
                "dtype": str(series.dtype),
                "n_unique_in_sample": int(series.nunique(dropna=True)),
                "null_fraction_in_sample": round(float(series.isna().mean()), 4),
            }
        )
    return {
        "total_rows": _count_data_rows(csv_bytes),
        "sample_rows_inspected": len(head),
        "columns_total": len(head.columns),
        "columns": columns,
    }


def build_prompt(csv_bytes: bytes, task_type_hint: str | None = None) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for the LLM.

    Takes the CSV *bytes* rather than a path: the caller resolves the
    DataSource through the object store, so this works identically whether
    the upload lives on local disk or in a MinIO bucket. Everything the LLM
    sees is captured in the `prompt` column of the `llm_consultations` row
    for auditability.
    """
    payload = csv_column_profile(csv_bytes)
    payload["task_type_hint"] = clean_text(task_type_hint, 40) if task_type_hint else None
    return SYSTEM, json.dumps(payload, indent=2, default=str)


def parse_response(raw: dict) -> LLMAdvice:
    """Normalise a provider's raw dict response into `LLMAdvice`.

    Providers that produce the right shape pass straight through; malformed
    outputs are coerced into a best-effort `LLMAdvice` so the audit row
    still persists something useful.
    """
    try:
        return LLMAdvice.model_validate(raw)
    except Exception:
        # Defensive: don't let a malformed response lose the audit trail.
        return LLMAdvice(
            suggested_config_json=dict(raw) if isinstance(raw, dict) else {},
            suggested_action="",
            reasoning_summary="(malformed LLM response — raw dict preserved in suggested_config_json)",
            risk_flags=["malformed_response"],
        )
