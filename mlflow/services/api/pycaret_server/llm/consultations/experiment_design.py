"""Experiment designer — takes a dataset + a user goal and returns a full
RunConfig-shaped proposal.

Input contract:
  - CSV-upload DataSource (we read its column profile with
    ``dataset_analysis.csv_column_profile``: names, dtypes, cardinality and
    null fraction only, never cell values; audit LL-4).
  - A free-text "goal" from the user ("predict churn", "build a
    high-recall model for fraud screening", "baseline regression on prices").

Output contract: the standard `LLMAdvice` envelope. `suggested_config_json`
is a partial RunConfig hint — keys that align with the canonical
`CONTROL_PLANE_SPEC § 6.1` schema. We don't ship a one-click-apply button
in the UI for v1; the user reads + copies into the New Experiment wizard.
"""

from __future__ import annotations

import json

from pycaret_server.llm.consultations.dataset_analysis import csv_column_profile
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE
from pycaret_server.llm.schemas import LLMAdvice

SYSTEM = (
    "You are a senior ML consultant designing a PyCaret experiment end-to-end. "
    "Given a dataset profile + a user goal in plain English, propose a full "
    "RunConfig-shaped setup. Ground every choice in the profile provided.\n"
    "\n"
    "Your JSON output must include, under suggested_config_json:\n"
    "  - task_type:         'classification' | 'regression' | 'clustering' | 'anomaly'\n"
    "  - target:            target column name (null for unsupervised)\n"
    "  - train_size:        fraction (0.5 – 0.95)\n"
    "  - fold:              int (3 – 10)\n"
    "  - primary_metric:    metric name appropriate for the task\n"
    "  - preprocessing:     { normalize: bool, transformation: bool, "
    "remove_outliers: bool, feature_selection: bool }\n"
    "  - model_shortlist:   ['lr', 'rf', 'xgb', …] — 3-6 task-appropriate models\n"
    "  - class_imbalance_strategy: 'none' | 'smote' | 'undersample' (classification only)\n"
    "\n"
    "Be conservative: prefer interpretable simple models first, turn off any "
    "preprocessing that the profile doesn't need. Flag risks explicitly in "
    "risk_flags (e.g. 'target_leakage_suspected', 'class_imbalance', "
    "'small_sample', 'high_cardinality_categorical'). Never invent columns.\n"
) + UNTRUSTED_INPUT_RULE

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
            "description": "Partial RunConfig. See CONTROL_PLANE_SPEC § 6.1 for the canonical shape.",
            "additionalProperties": True,
        },
        "suggested_action": {
            "type": "string",
            "description": "One-line instruction the user can follow (e.g. 'Start a compare run with fold=5 targeting auc').",
        },
        "reasoning_summary": {
            "type": "string",
            "description": "Plain-prose rationale (2-5 sentences) — why this task, why these models, why this metric.",
        },
        "risk_flags": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
}


def build_prompt(csv_bytes: bytes, goal: str) -> tuple[str, str]:
    """Serialise the dataset profile + user goal into (system, user) prompts.

    Takes bytes rather than a path so the caller can resolve the DataSource
    through the object store — an upload on a MinIO deploy has no local path.
    """
    payload = {"user_goal": goal.strip(), **csv_column_profile(csv_bytes)}
    return SYSTEM, json.dumps(payload, indent=2, default=str)


def parse_response(raw: dict) -> LLMAdvice:
    """Defensive parse: fall back to a best-effort `LLMAdvice` if the response
    is malformed so the audit row is still meaningful."""
    try:
        return LLMAdvice.model_validate(raw)
    except Exception:
        return LLMAdvice(
            suggested_config_json=dict(raw) if isinstance(raw, dict) else {},
            suggested_action="",
            reasoning_summary="(malformed LLM response — raw dict preserved in suggested_config_json)",
            risk_flags=["malformed_response"],
        )
