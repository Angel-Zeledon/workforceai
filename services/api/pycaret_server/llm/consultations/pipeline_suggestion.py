"""Pipeline assistant -- suggests Pipeline Studio steps + algorithms.

Privacy contract: the prompt is built from the dataset *profile* only. It
carries column names (each capped at ``MAX_COLUMN_NAME_CHARS`` and made
unique, at most ``MAX_COLUMNS_IN_PROMPT`` columns), dtype kinds, missing %,
cardinality, the target column, the task and, only where they cannot reveal a
cell value, the aggregate ``mean`` / ``std`` / ``skew`` of numeric columns
(see ``_may_send_stats``). It never carries raw rows, sample values, top
values, histograms, quantiles or ``min`` / ``max``: an extreme is a single
real cell value (one person's salary, a literal account number). The
aggregates are withheld for constant and low-cardinality columns (their mean,
std and skew solve back to the exact values), for columns with few non-null
rows, and for ID-like integer columns -- including an integer column that a
missing value turned into ``float64`` (whole numbers, all non-null values
distinct; see ``_id_like``).

Prompt injection (audit LL-5): column names are untrusted. The system prompt
says so (``prompt_safety.UNTRUSTED_INPUT_RULE``), names go out JSON-quoted,
capped and stripped of control / bidi characters, and the model's free text
comes back with links removed.

Output contract: the standard ``LLMAdvice`` envelope whose
``suggested_config_json`` is ``{"steps": [...], "algorithms": [...]}``. The
model output is treated as untrusted: ``sanitize_suggestion`` re-validates it
against the real step and model catalogues and drops anything unknown,
recording a risk flag for each drop. Nothing here executes anything.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.api.catalogue import model_card, model_cards
from pycaret.api.describe import list_steps
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import StepValidationError, simulate_schema

from pycaret_server.api.model_selection import _check_value, validate_model_selection
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text, plain_text
from pycaret_server.llm.schemas import LLMAdvice

MAX_COLUMNS_IN_PROMPT = 200
MAX_COLUMN_NAME_CHARS = 120
# Aggregates of a column with this few distinct values (or rows) solve back to
# the exact cell values, so they are withheld.
MIN_DISTINCT_FOR_STATS = 6
MIN_NON_NULL_FOR_STATS = 20
# Aggregates only: no statistic that is itself one cell's value.
NUMERIC_STATS_IN_PROMPT = ("mean", "std", "skew")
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
) + UNTRUSTED_INPUT_RULE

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


def prompt_name_map(names: list[str]) -> dict[str, str]:
    """Real column name -> the unique name it carries in the prompt.

    Short, clean names are sent as-is. A name longer than
    ``MAX_COLUMN_NAME_CHARS``, or one holding control / format / bidi
    characters (``prompt_safety.clean_text``), is cleaned, cut and tagged with
    its position (``<prefix>...#<index>``), so two long names sharing a prefix
    stay distinct; a tag is extended until it collides
    with no real name and no other prompt name. The result is one-to-one,
    which ``sanitize_suggestion`` relies on to map the model's answer back.
    ``names`` must be in profile order. The suggest route computes the map
    once and hands the same dict to ``build_prompt`` and ``make_postprocess``,
    so the prompt side and the sanitizer side cannot drift apart.
    """
    real = set(names)
    used: set[str] = set()
    out: dict[str, str] = {}
    for i, name in enumerate(names):
        if name in out:
            continue
        clean = clean_text(name, len(name))
        if clean == name and len(name) <= MAX_COLUMN_NAME_CHARS:
            shown = name
        else:
            # Too long, or carrying control / bidi characters (LL-5): sent
            # cleaned, cut and tagged so it stays unique.
            shown = f"{clean[: MAX_COLUMN_NAME_CHARS - 10]}...#{i}"
            while shown in real or shown in used:
                shown += f"#{i}"
        used.add(shown)
        out[name] = shown
    return out


def _is_float_dtype(dtype: str) -> bool:
    return dtype.lower().startswith("float")


def _id_like(c: dict, rows: Any) -> bool:
    """Whether a column looks like an identifier.

    The profile's ``is_id_like`` (one distinct value per row), plus a
    whole-number column whose non-null values are all distinct: pandas turns
    an integer ID column with one missing value into ``float64`` and its
    distinct count drops below the row count, so the profile flag misses it.
    """
    if c.get("is_id_like"):
        return True
    if not c.get("integer_valued") or not isinstance(rows, int):
        return False
    unique = c.get("unique")
    non_null = rows - int(c.get("missing") or 0)
    return isinstance(unique, int) and non_null > 0 and unique == non_null


def _may_send_stats(c: dict, rows: Any) -> bool:
    """Whether a column's mean / std / skew can go out without revealing a cell.

    Not for: non-numeric columns; constant or low-cardinality columns (with
    k distinct values, mean / std / skew solve back to the values; with one
    they *are* the value); columns with few non-null rows (unknown row count
    counts as few); ID-like integer columns (identifiers), including integers
    stored as float because of a missing value. An all-distinct float column
    with fractional values is a normal continuous feature and is allowed.
    """
    if c.get("kind") != "numeric" or c.get("is_constant"):
        return False
    unique = c.get("unique")
    if not isinstance(unique, int) or unique < MIN_DISTINCT_FOR_STATS:
        return False
    if not isinstance(rows, int):
        return False
    non_null = rows - int(c.get("missing") or 0)
    if non_null < MIN_NON_NULL_FOR_STATS:
        return False
    if not _id_like(c, rows):
        return True
    # An identifier: withheld unless it is a genuinely fractional float.
    return _is_float_dtype(str(c.get("dtype"))) and not c.get("integer_valued")


def profile_names(profile: dict) -> list[str]:
    """Column names in profile order -- the list ``prompt_name_map`` takes."""
    return [str(c.get("name")) for c in profile.get("columns") or []]


def profile_columns(profile: dict, names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Profile columns reduced to the fields the prompt may carry."""
    all_columns = profile.get("columns") or []
    if names is None:
        names = prompt_name_map(profile_names(profile))
    rows = (profile.get("shape") or {}).get("rows")
    out: list[dict[str, Any]] = []
    for c in all_columns[:MAX_COLUMNS_IN_PROMPT]:
        item: dict[str, Any] = {
            "name": names[str(c.get("name"))],
            "dtype": str(c.get("dtype")),
            "kind": c.get("kind"),
            "missing_pct": round(float(c.get("missing_pct") or 0.0), 4),
            "unique": c.get("unique"),
            "cardinality_pct": round(float(c.get("cardinality_pct") or 0.0), 4),
            "is_constant": bool(c.get("is_constant")),
            "is_id_like": _id_like(c, rows),
        }
        if _may_send_stats(c, rows):
            item["stats"] = {k: _stat(c.get("stats"), k) for k in NUMERIC_STATS_IN_PROMPT}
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


def build_prompt(
    profile: dict,
    *,
    task: str,
    target: str | None,
    names: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Serialise the profile + catalogues into ``(system, user)`` prompts.

    ``names`` is the ``prompt_name_map`` of the profile's columns; pass the
    same dict to ``make_postprocess``. Computed here when omitted.
    """
    shape = profile.get("shape") or {}
    all_columns = profile.get("columns") or []
    if names is None:
        names = prompt_name_map(profile_names(profile))
    payload = {
        "task": task,
        "target": names.get(target, clean_text(target, MAX_COLUMN_NAME_CHARS)) if target else None,
        "rows": shape.get("rows"),
        "columns_total": len(all_columns),
        "columns": profile_columns(profile, names),
        "available_steps": _step_catalogue(),
        "available_algorithms": _model_catalogue(TaskType(task)),
    }
    return SYSTEM, json.dumps(payload, indent=1, default=str)


# ----------------------------------------------------------------- validation

_SCALARS = (str, int, float, bool)
MAX_FREE_STRING_CHARS = 200
MAX_FREE_LIST_ITEMS = 50


_INVALID = object()


def _free_param(
    p: ParameterCard, value: Any, resolve: Callable[[Any], str | None], target: str | None
) -> Any:
    """Shape-check a param kind ``_check_value`` accepts unchecked.

    ``_check_value`` validates ENUM / INT / FLOAT / BOOL only; the free-form
    kinds (``fill_value``, ``parts``, ``mapping``...) would otherwise take any
    JSON the model emits. Column references go through the same resolver as a
    step's ``columns`` (prompt names map back to real ones). Returns the value
    to keep, or ``_INVALID``.
    """
    kind = getattr(p.kind, "value", str(p.kind))
    if kind == ParameterKind.STRING:
        if isinstance(value, str):
            return value if len(value) <= MAX_FREE_STRING_CHARS else _INVALID
        return value if value is None or isinstance(value, _SCALARS) else _INVALID
    if kind == ParameterKind.LIST:
        if not isinstance(value, list) or len(value) > MAX_FREE_LIST_ITEMS:
            return _INVALID
        if not all(isinstance(v, _SCALARS) for v in value):
            return _INVALID
        if p.choices and not all(v in p.choices for v in value):
            return _INVALID
        return value
    if kind == ParameterKind.COLUMN:
        real = resolve(value)
        return real if real is not None and real != target else _INVALID
    if kind == ParameterKind.COLUMNS:
        if not isinstance(value, list):
            return _INVALID
        cols = [resolve(v) for v in value]
        if any(c is None or c == target for c in cols):
            return _INVALID
        return cols
    if kind == ParameterKind.UNKNOWN:
        if isinstance(p.default, dict):
            # A column mapping (``rename_columns.mapping``): known, non-target
            # keys to short non-empty names that do not collide with the target.
            if not isinstance(value, dict):
                return _INVALID
            mapping: dict[str, str] = {}
            for k, v in value.items():
                real = resolve(k)
                if (
                    real is None
                    or real == target
                    or not isinstance(v, str)
                    or not 0 < len(v) <= MAX_COLUMN_NAME_CHARS
                    or v == target
                ):
                    return _INVALID
                mapping[real] = v
            return mapping
        return value if value is None or isinstance(value, _SCALARS) else _INVALID
    return value


def sanitize_suggestion(
    raw: Any,
    *,
    task: str,
    column_kinds: dict[str, str],
    target: str | None,
    names: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate untrusted LLM output against the real catalogues.

    Returns ``({"steps": [...], "algorithms": [...]}, flags)``. Steps get fresh
    ids and ``enabled=True``. Never raises on bad input. ``names`` is the
    prompt-name map the prompt was built with (derived from ``column_kinds``
    order when omitted).
    """
    flags: list[str] = []

    def flag(msg: str) -> None:
        if len(flags) < MAX_FLAGS and msg not in flags:
            flags.append(msg)

    cfg = raw if isinstance(raw, dict) else {}
    if not isinstance(raw, dict):
        flag("suggestion_not_an_object")

    # Every name the model may use for a column: the real name and the
    # (unique) prompt name. A string that maps to more than one column is
    # ambiguous and dropped rather than guessed.
    lookup: dict[str, set[str]] = {}
    if names is None:
        names = prompt_name_map(list(column_kinds))
    for real, shown in names.items():
        lookup.setdefault(real, set()).add(real)
        lookup.setdefault(shown, set()).add(real)

    def resolve(name: Any) -> str | None:
        hits = lookup.get(name) if isinstance(name, str) else None
        if not hits:
            return None
        if len(hits) > 1:
            flag(f"ambiguous_column_dropped: {str(name)[:60]}")
            return None
        return next(iter(hits))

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
            real = resolve(c)
            if real is None:
                if not (isinstance(c, str) and len(lookup.get(c, ())) > 1):
                    flag(f"unknown_column_dropped: {str(c)[:60]}")
            elif real == target:
                flag(f"target_column_removed_from_step: {kind}")
            elif real not in cols:
                cols.append(real)
        if not raw_cols:
            # An empty scope compiles to a no-op transformer, not "all columns".
            flag(f"step_dropped_no_columns: {kind}")
            continue
        if not cols:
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
            value = _free_param(p, value, resolve, target)
            if value is _INVALID:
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


def make_postprocess(
    *,
    task: str,
    column_kinds: dict[str, str],
    target: str | None,
    names: dict[str, str] | None = None,
) -> Callable[[LLMAdvice], LLMAdvice]:
    """Return the router ``postprocess`` hook for one consultation."""

    def _post(advice: LLMAdvice) -> LLMAdvice:
        cfg, flags = sanitize_suggestion(
            advice.suggested_config_json,
            task=task,
            column_kinds=column_kinds,
            target=target,
            names=names,
        )
        llm_flags = [str(f)[:120] for f in advice.risk_flags[:MAX_FLAGS]]
        # Free text comes back as plain text: a crafted column name can steer
        # the prose but cannot plant a link in it (LL-5).
        action, a_changed = plain_text(advice.suggested_action[:500])
        summary, s_changed = plain_text(advice.reasoning_summary[:4000])
        if a_changed or s_changed:
            flags.append("links_removed")
        return LLMAdvice(
            suggested_config_json=cfg,
            suggested_action=action,
            reasoning_summary=summary,
            risk_flags=[*llm_flags, *flags],
        )

    return _post
