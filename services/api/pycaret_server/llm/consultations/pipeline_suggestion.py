"""Pipeline assistant -- suggests Pipeline Studio steps + algorithms.

Privacy contract: the prompt is built from the dataset *profile* only. It
carries column names, dtype kinds, missing %, cardinality, numeric summary
statistics, the target column and the task. It never carries raw rows, sample
values, top values or histograms (string cells can hold personal data).

Output contract: the standard ``LLMAdvice`` envelope whose
``suggested_config_json`` is ``{"steps": [...], "algorithms": [...]}``. The
model output is treated as untrusted: ``sanitize_suggestion`` re-validates it
against the real step and model catalogues and drops anything unknown,
recording a risk flag for each drop. Nothing here executes anything.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import HTTPException
from pycaret.api.catalogue import model_card, model_cards
from pycaret.api.describe import list_steps
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import StepValidationError, simulate_schema

from pycaret_server.api.model_selection import _check_value, validate_model_selection
from pycaret_server.llm.schemas import LLMAdvice

MAX_COLUMNS_IN_PROMPT = 200
MAX_STEPS = 20
MAX_ALGORITHMS = 8
MAX_FLAGS = 30

SYSTEM = (
    "You are a senior ML engineer helping a user build a preprocessing pipeline and "
    "pick algorithms in PyCaret Studio. You receive ONLY a statistical profile of the "
    "dataset (no rows) plus the catalogue of step kinds and algorithm ids you may use.\n"
    "\n"
    "Return JSON. suggested_config_json must be:\n"
    '  { "steps": [ {"type": <step kind id>, "columns": [<column names>], '
    '"params": {...}} ... ],\n'
    '    "algorithms": [ {"id": <algorithm id>} ... ] }\n'
    "Rules:\n"
    "  - Use ONLY step kinds, algorithm ids, parameters and column names that appear "
    "in the input. Never invent any.\n"
    "  - Never put the target column in a step's columns.\n"
    "  - Steps run in order: structural drops, imputation, encoding, scaling, "
    "dimensionality reduction.\n"
    "  - Prefer few, justified steps and 2-5 algorithms; leave algorithm params empty "
    "unless the profile clearly justifies them.\n"
    "  - reasoning_summary: 2-5 plain sentences grounded in the profile.\n"
    "  - risk_flags: short snake_case names (e.g. 'target_leakage_suspected', "
    "'class_imbalance', 'small_sample').\n"
    "You only advise; the user decides whether to apply anything.\n"
)

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_config_json", "suggested_action", "reasoning_summary", "risk_flags"],
    "properties": {
        "suggested_config_json": {
            "type": "object",
            "additionalProperties": True,
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "columns": {"type": "array", "items": {"type": "string"}},
                            "params": {"type": "object", "additionalProperties": True},
                        },
                        "required": ["type"],
                    },
                },
                "algorithms": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "params": {"type": "object", "additionalProperties": True},
                        },
                        "required": ["id"],
                    },
                },
            },
        },
        "suggested_action": {"type": "string"},
        "reasoning_summary": {"type": "string"},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
    },
}


# --------------------------------------------------------------------- prompt


def _stat(stats: dict | None, key: str) -> Any:
    v = (stats or {}).get(key)
    return round(v, 4) if isinstance(v, float) else v


def profile_columns(profile: dict) -> list[dict[str, Any]]:
    """Profile columns reduced to the fields the prompt may carry."""
    out: list[dict[str, Any]] = []
    for c in (profile.get("columns") or [])[:MAX_COLUMNS_IN_PROMPT]:
        item: dict[str, Any] = {
            "name": str(c.get("name")),
            "dtype": str(c.get("dtype")),
            "kind": c.get("kind"),
            "missing_pct": round(float(c.get("missing_pct") or 0.0), 4),
            "unique": c.get("unique"),
            "cardinality_pct": round(float(c.get("cardinality_pct") or 0.0), 4),
            "is_constant": bool(c.get("is_constant")),
            "is_id_like": bool(c.get("is_id_like")),
        }
        if c.get("kind") == "numeric":
            item["stats"] = {
                k: _stat(c.get("stats"), k) for k in ("min", "max", "mean", "std", "skew")
            }
        out.append(item)
    return out


def _step_catalogue() -> list[dict[str, Any]]:
    cards = []
    for card in list_steps():
        cards.append(
            {
                "type": card.id,
                "description": (card.description or "")[:160],
                "applicable_dtypes": card.applicable_dtypes,
                "params": [
                    {
                        "name": p.name,
                        "kind": getattr(p.kind, "value", str(p.kind)),
                        "choices": p.choices,
                        "default": p.default,
                    }
                    for p in card.param_schema
                ],
            }
        )
    return cards


def _model_catalogue(task: TaskType) -> list[dict[str, str]]:
    return [{"id": m.id, "name": m.name} for m in model_cards(task)]


def build_prompt(profile: dict, *, task: str, target: str | None) -> tuple[str, str]:
    """Serialise the profile + catalogues into ``(system, user)`` prompts."""
    shape = profile.get("shape") or {}
    payload = {
        "task": task,
        "target": target,
        "rows": shape.get("rows"),
        "columns": profile_columns(profile),
        "available_steps": _step_catalogue(),
        "available_algorithms": _model_catalogue(TaskType(task)),
    }
    return SYSTEM, json.dumps(payload, indent=1, default=str)


# ----------------------------------------------------------------- validation


def sanitize_suggestion(
    raw: Any,
    *,
    task: str,
    column_kinds: dict[str, str],
    target: str | None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate untrusted LLM output against the real catalogues.

    Returns ``({"steps": [...], "algorithms": [...]}, flags)``. Steps get fresh
    ids and ``enabled=True``. Never raises on bad input.
    """
    flags: list[str] = []

    def flag(msg: str) -> None:
        if len(flags) < MAX_FLAGS and msg not in flags:
            flags.append(msg)

    cfg = raw if isinstance(raw, dict) else {}
    if not isinstance(raw, dict):
        flag("suggestion_not_an_object")

    # ---- steps
    cards = {c.id: c for c in list_steps()}
    steps: list[dict[str, Any]] = []
    raw_steps = cfg.get("steps")
    if raw_steps is not None and not isinstance(raw_steps, list):
        flag("steps_not_a_list")
        raw_steps = []
    for entry in (raw_steps or [])[: MAX_STEPS * 2]:
        if len(steps) >= MAX_STEPS:
            flag("too_many_steps_truncated")
            break
        if not isinstance(entry, dict):
            flag("step_dropped_malformed")
            continue
        kind = entry.get("type")
        card = cards.get(kind) if isinstance(kind, str) else None
        if card is None:
            flag(f"unknown_step_kind_dropped: {str(kind)[:60]}")
            continue
        raw_cols = entry.get("columns") or []
        if not isinstance(raw_cols, list):
            flag(f"step_columns_malformed_dropped: {kind}")
            continue
        cols: list[str] = []
        for c in raw_cols:
            if c == target:
                flag(f"target_column_removed_from_step: {kind}")
            elif isinstance(c, str) and c in column_kinds:
                if c not in cols:
                    cols.append(c)
            else:
                flag(f"unknown_column_dropped: {str(c)[:60]}")
        if raw_cols and not cols:
            flag(f"step_dropped_no_valid_columns: {kind}")
            continue
        params: dict[str, Any] = {}
        by_name = {p.name: p for p in card.param_schema}
        raw_params = entry.get("params") or {}
        if not isinstance(raw_params, dict):
            flag(f"step_params_malformed_dropped: {kind}")
            raw_params = {}
        for name, value in raw_params.items():
            p = by_name.get(name)
            if p is None:
                flag(f"unknown_param_dropped: {kind}.{str(name)[:40]}")
                continue
            try:
                _check_value(kind, p, value)
            except HTTPException:
                flag(f"invalid_param_dropped: {kind}.{name}")
                continue
            params[name] = value
        steps.append(
            {
                "id": str(uuid.uuid4()),
                "type": kind,
                "columns": cols,
                "params": params,
                "enabled": True,
            }
        )

    # Drop steps the schema simulation rejects (wrong dtype, column already gone).
    names = list(column_kinds)
    for _ in range(len(steps) + 1):
        try:
            simulate_schema(steps, names, column_dtypes=dict(column_kinds))
            break
        except StepValidationError as e:
            flag(f"step_dropped_invalid_for_dataset: {e.message[:120]}")
            steps = [s for s in steps if s["id"] != e.step_id]
        except Exception:  # noqa: BLE001
            flag("steps_dropped_unvalidatable")
            steps = []
            break

    # ---- algorithms
    algorithms: list[dict[str, Any]] = []
    raw_algos = cfg.get("algorithms")
    if raw_algos is not None and not isinstance(raw_algos, list):
        flag("algorithms_not_a_list")
        raw_algos = []
    seen: set[str] = set()
    for entry in (raw_algos or [])[: MAX_ALGORITHMS * 2]:
        if len(algorithms) >= MAX_ALGORITHMS:
            flag("too_many_algorithms_truncated")
            break
        if isinstance(entry, str):
            entry = {"id": entry}
        mid = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(mid, str) or model_card(TaskType(task), mid) is None:
            flag(f"unknown_algorithm_dropped: {str(mid)[:60]}")
            continue
        if mid in seen:
            continue
        seen.add(mid)
        params = {}
        raw_params = entry.get("params") or {}
        if not isinstance(raw_params, dict):
            flag(f"algorithm_params_malformed_dropped: {mid}")
            raw_params = {}
        for name, value in raw_params.items():
            probe = {"models": [{"id": mid, "mode": "manual", "params": {name: value}}]}
            try:
                validate_model_selection(task, probe)
            except HTTPException:
                flag(f"invalid_algorithm_param_dropped: {mid}.{str(name)[:40]}")
                continue
            params[name] = value
        item: dict[str, Any] = {"id": mid, "mode": "manual" if params else "auto", "params": params}
        tuning = entry.get("tuning")
        if tuning is not None:
            try:
                validate_model_selection(task, {"models": [{**item, "tuning": tuning}]})
                item["tuning"] = tuning
            except HTTPException:
                flag(f"invalid_tuning_dropped: {mid}")
        algorithms.append(item)

    return {"steps": steps, "algorithms": algorithms}, flags


def make_postprocess(*, task: str, column_kinds: dict[str, str], target: str | None):
    """Return the router ``postprocess`` hook for one consultation."""

    def _post(advice: LLMAdvice) -> LLMAdvice:
        cfg, flags = sanitize_suggestion(
            advice.suggested_config_json, task=task, column_kinds=column_kinds, target=target
        )
        llm_flags = [str(f)[:120] for f in advice.risk_flags[:MAX_FLAGS]]
        return LLMAdvice(
            suggested_config_json=cfg,
            suggested_action=advice.suggested_action[:500],
            reasoning_summary=advice.reasoning_summary[:4000],
            risk_flags=[*llm_flags, *flags],
        )

    return _post
