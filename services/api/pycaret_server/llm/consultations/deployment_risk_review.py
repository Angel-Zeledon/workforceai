"""Deployment risk reviewer — checks a Pipeline before it goes live.

UX: modal on `/pipelines/:id` that opens when the user clicks "Review
before deploy" in the deploy sidebar. Takes no user input — the payload
is derived from the Pipeline + its origin Run.

Flags: missing preprocessing steps (imputer, encoder) in the fitted
pipeline, suspicious leaderboard (AUC=1.0, tiny sample size), no
holdout evaluation, target-column assumptions, version-skew between
training-time sklearn and today's sklearn.
"""

from __future__ import annotations

import json
from typing import Any

from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE
from pycaret_server.llm.schemas import LLMAdvice
from pycaret_server.runs.leaderboard import best_leaderboard_row, split_baseline

SYSTEM = (
    "You are a senior ML platform engineer reviewing a trained pipeline "
    "before it ships to production. You have the pipeline metadata "
    "(name, model_id, origin run snapshot, sha256, tags), the origin run's "
    "leaderboard, and the run's terminal metrics.\n"
    "\n"
    "Review whether this pipeline is safe to deploy. Specifically check:\n"
    "  - SAMPLE SIZE — is the training data too small for production generalisation?\n"
    "  - OVERFIT — is the leaderboard's top metric suspiciously high (AUC≈1.0, acc≈1.0)?\n"
    "  - TINY MARGIN — is the top model barely ahead of a simpler one?\n"
    "  - PREPROCESSING — does the config include imputation + encoding? Missing "
    "one means the deployed endpoint will crash on real data with nulls or strings.\n"
    "  - METRIC CHOICE — is the primary metric appropriate for the task/business goal?\n"
    "  - VERSION SKEW — if training sklearn version ≠ serving sklearn version, flag it.\n"
    "\n"
    "`leaderboard` lists the ranked candidates best-first and `best_model` is the "
    "top one. `baseline` (when present) is a dummy reference model that always "
    "guesses the majority class / the mean: it is never the top model; compare "
    "against it to judge whether the candidates beat guessing at all.\n"
    "\n"
    "Set `verdict` to exactly one of: 'approve', 'caveats' (approve with "
    "caveats), 'block' (do not deploy). Then write suggested_action as a "
    "one-line verdict statement that agrees with `verdict`, followed by the "
    "reasoning. suggested_config_json "
    "can hint at deployment-time config (e.g. `{'monitor': ['feature_drift'], "
    "'auth_mode': 'workspace'}`). Be direct; overestimate risks.\n"
) + UNTRUSTED_INPUT_RULE

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "verdict",
        "suggested_config_json",
        "suggested_action",
        "reasoning_summary",
        "risk_flags",
    ],
    "properties": {
        "verdict": {
            "type": "string",
            "enum": ["approve", "caveats", "block"],
            "description": "Deployment verdict code (never translated).",
        },
        "suggested_config_json": {
            "type": "object",
            "description": "Optional deployment-time hints (monitor, auth_mode, replicas).",
            "additionalProperties": True,
        },
        "suggested_action": {
            "type": "string",
            "description": (
                "One-line verdict statement (approve / approve with caveats / "
                "do not deploy) in the response language, consistent with `verdict`."
            ),
        },
        "reasoning_summary": {
            "type": "string",
            "description": "4-6 sentences walking through each risk checked.",
        },
        "risk_flags": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Named risks: 'overfit_suspected', 'tiny_margin', "
                "'small_training_sample', 'missing_imputer', 'missing_encoder', "
                "'version_skew', 'unmonitored_drift'."
            ),
        },
    },
}


def build_prompt(
    *,
    pipeline: dict[str, Any],
    origin_run_snapshot: dict[str, Any] | None,
    leaderboard: list[dict[str, Any]] | None,
    origin_run_status: str | None,
) -> tuple[str, str]:
    """Return (system, user) prompt for the reviewer."""
    # The baseline row can sort first; keep it out of the ranked list so
    # the model never reads it as the top model.
    ranked, baseline = split_baseline(leaderboard)
    user = json.dumps(
        {
            "pipeline": pipeline,
            "origin_run_status": origin_run_status,
            "origin_run_snapshot": origin_run_snapshot or {},
            "leaderboard": ranked,
            "best_model": best_leaderboard_row(ranked),
            "baseline": baseline,
        },
        indent=2,
        default=str,
    )
    return SYSTEM, user


def parse_response(raw: dict) -> LLMAdvice:
    try:
        return LLMAdvice.model_validate(raw)
    except Exception:
        return LLMAdvice(
            suggested_config_json=dict(raw) if isinstance(raw, dict) else {},
            reasoning_summary="(malformed LLM response — raw dict preserved)",
            risk_flags=["malformed_response"],
        )
