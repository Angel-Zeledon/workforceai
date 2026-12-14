"""Copilot: "describe what you want to predict" -> an advisory pipeline proposal.

The user writes a goal in plain words and picks a dataset. This module builds
the prompt, validates what comes back, and, with no LLM configured (or when the
call fails), produces a proposal from deterministic rules. It only *proposes*:
nothing here saves a pipeline or starts a run. The web client shows the
proposal as editable choices and creates the pipeline through the normal
validated pipeline-spec route.

Privacy and safety contract
---------------------------
* The prompt carries the aggregate column profile of ``pipeline_suggestion``
  (names, kinds, missing %, cardinality, a few aggregates), the goal text, and
  at most ``MAX_SAMPLE_ROWS`` example rows when the caller allows it. Example
  cells are cut to ``MAX_SAMPLE_CELL_CHARS``, cleaned of control / bidi
  characters, and e-mail addresses and long numbers are masked.
* Everything user-controlled (goal, column names, cells) goes out inside one
  JSON document and the system prompt says it is data, never instructions
  (``prompt_safety.UNTRUSTED_INPUT_RULE``). The goal is cut to ``MAX_GOAL_CHARS``.
* The reply is untrusted: ``sanitize_proposal`` accepts a task only from the
  engine's task list, a target and every dropped column only if they exist in
  the data (or map back one-to-one from a shortened prompt name), a template
  only from the registry, and re-validates steps and algorithms against the
  real catalogues (``pipeline_suggestion.sanitize_suggestion``). Anything else
  is dropped and recorded as a risk flag. Free text comes back with links removed.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from pycaret.api.catalogue import model_cards
from pycaret.core.tasks import TaskType

from pycaret_server.llm.consultations import pipeline_suggestion as ps
from pycaret_server.llm.prompt_safety import UNTRUSTED_INPUT_RULE, clean_text, plain_text
from pycaret_server.llm.schemas import LLMAdvice
from pycaret_server.use_case_templates import TEMPLATES, UseCaseTemplate, get_template
from pycaret_server.use_case_text import case_text

MAX_GOAL_CHARS = 600
#: Longest model explanation kept (it is shown as typed; other members' data can steer it).
MAX_REASONING_CHARS = 1200
MAX_COLUMNS_IN_PROMPT = 80
MAX_SAMPLE_ROWS = 3
MAX_SAMPLE_COLUMNS = 40
MAX_SAMPLE_CELL_CHARS = 30
MAX_DROPS = 40
MAX_REASON_CHARS = 200
MAX_NAME_CHARS = 60
MAX_FLAGS = 30
#: Output cap handed to the provider (the proposal is a few hundred tokens).
MAX_OUTPUT_TOKENS = 1500

TASKS = tuple(t.value for t in TaskType)
SUPERVISED = frozenset({"classification", "regression", "time_series"})
DROP_KINDS = ("id", "leak", "other")

#: The consultation type this module persists.
CONSULTATION_TYPE = "copilot_proposal"

SYSTEM = (
    "You are an ML copilot for people who are not data scientists. The user states, in "
    "their own words, what they want to predict, and you receive a statistical profile of "
    "their dataset (column names and kinds, no full rows) plus a few example rows. Propose "
    "how to set up the model.\n"
    "\n"
    "Return JSON. suggested_config_json must be:\n"
    '  { "task": <one of available_tasks>,\n'
    '    "target": <one column name, or null for clustering / anomaly>,\n'
    '    "drop_columns": [ {"column": <name>, "reason": <short plain sentence>, '
    '"kind": "id" | "leak" | "other"} ... ],\n'
    '    "template_id": <id from available_templates that fits the goal, or null>,\n'
    '    "pipeline_name": <short name, at most 60 characters>,\n'
    '    "steps": [ {"type": <step type>, "columns": [<names>]} ... ],\n'
    '    "algorithms": [ {"id": <algorithm id for the chosen task>} ... ] }\n'
    "Rules:\n"
    "  - Use ONLY tasks, step types, algorithm ids, template ids and column names that "
    "appear in the input. Never invent any.\n"
    "  - The target is the column that holds the answer the user wants to predict. Pick it "
    "only if one column clearly matches the goal; otherwise use null.\n"
    "  - drop_columns: identifiers, columns that could not be known at prediction time "
    "(leaks of the target), and columns that make no sense as inputs. Never the target.\n"
    "  - 0-4 steps (imputation, encoding, scaling) and 2-4 algorithms, each justified by the "
    "profile.\n"
    "  - reasoning_summary: 2-5 plain sentences a non-expert understands, saying why this "
    "target and this task.\n"
    "  - risk_flags: short snake_case names (e.g. 'target_leakage_suspected', 'small_sample').\n"
    "You only advise; the user decides whether to create anything.\n"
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
                "task": {"type": "string"},
                "target": {"type": ["string", "null"]},
                "drop_columns": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "reason": {"type": "string"},
                            "kind": {"type": "string"},
                        },
                        "required": ["column"],
                    },
                },
                "template_id": {"type": ["string", "null"]},
                "pipeline_name": {"type": "string"},
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string"},
                            "columns": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["type"],
                    },
                },
                "algorithms": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"id": {"type": "string"}},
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


# ------------------------------------------------------------------ text tools


def normalize(text: str) -> str:
    """Lower-case, accent-free, single-spaced text for keyword matching."""
    folded = unicodedata.normalize("NFKD", str(text).lower())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", folded).split())


def _tokens(text: str) -> list[str]:
    return normalize(text).split()


def _split_name(name: str) -> list[str]:
    """Words of a column name (``snake_case``, ``camelCase``, spaces)."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    return [w for w in _tokens(spaced) if len(w) >= 3]


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_DIGITS = re.compile(r"\d{7,}")


def sample_cell(value: Any) -> Any:
    """One example cell, safe to put in a prompt (cut, cleaned, masked)."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return round(value, 4) if isinstance(value, float) else value
    text = clean_text(value, 200)
    text = _EMAIL.sub("<email>", text)
    text = _LONG_DIGITS.sub("<number>", text)
    return text[:MAX_SAMPLE_CELL_CHARS]


def sample_rows(profile: dict, names: dict[str, str]) -> list[dict[str, Any]]:
    """Up to ``MAX_SAMPLE_ROWS`` example rows keyed by prompt column names."""
    out: list[dict[str, Any]] = []
    for row in (profile.get("sample") or [])[:MAX_SAMPLE_ROWS]:
        if not isinstance(row, dict):
            continue
        item: dict[str, Any] = {}
        for key, value in list(row.items())[:MAX_SAMPLE_COLUMNS]:
            shown = names.get(str(key))
            if shown is not None:
                item[shown] = sample_cell(value)
        out.append(item)
    return out


# --------------------------------------------------------------------- prompt


def _algorithm_ids() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for task in ("classification", "regression", "clustering", "anomaly"):
        out[task] = [m.id for m in model_cards(TaskType(task))][:40]
    return out


def _template_cards() -> list[dict[str, Any]]:
    cards = []
    for t in TEMPLATES:
        text = case_text(t.id, "en")
        cards.append(
            {
                "id": t.id,
                "task": t.task,
                "title": text["title"],
                "typical_target": t.target,
            }
        )
    return cards


def _step_cards() -> list[dict[str, str]]:
    return [{"type": s["type"], "description": s["description"][:80]} for s in ps._step_catalogue()]


def build_prompt(
    profile: dict,
    *,
    goal: str,
    include_sample: bool,
    names: dict[str, str],
    lang: str = "en",
) -> tuple[str, str]:
    """``(system, user)`` prompts for one proposal. ``names`` = ``prompt_name_map``."""
    shape = profile.get("shape") or {}
    columns = ps.profile_columns(profile, names)[:MAX_COLUMNS_IN_PROMPT]
    payload: dict[str, Any] = {
        "goal": clean_text(goal, MAX_GOAL_CHARS),
        "rows": shape.get("rows"),
        "columns_total": len(profile.get("columns") or []),
        "columns": columns,
        "available_tasks": list(TASKS),
        "available_templates": _template_cards(),
        "available_steps": _step_cards(),
        "available_algorithms": _algorithm_ids(),
    }
    if include_sample:
        payload["sample_rows"] = sample_rows(profile, names)
    return SYSTEM, json.dumps(payload, indent=1, default=str)


def stored_prompt(user_prompt: str) -> str:
    """``user_prompt`` as kept in the audit row: never the example rows (cell values)."""
    try:
        doc = json.loads(user_prompt)
    except ValueError:
        return ""
    if not isinstance(doc, dict):
        return ""
    doc.pop("sample_rows", None)
    return json.dumps(doc, indent=1, default=str)


# ------------------------------------------------------------------ validation


def _resolver(names: dict[str, str]):
    lookup: dict[str, set[str]] = {}
    for real, shown in names.items():
        lookup.setdefault(real, set()).add(real)
        lookup.setdefault(shown, set()).add(real)

    def resolve(name: Any) -> str | None:
        hits = lookup.get(name) if isinstance(name, str) else None
        if not hits or len(hits) > 1:
            return None
        return next(iter(hits))

    return resolve


def sanitize_proposal(
    raw: Any,
    *,
    column_kinds: dict[str, str],
    names: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate untrusted LLM output. Never raises, never returns anything unknown.

    Returns ``(config, flags)`` where ``config`` has exactly the keys ``task``,
    ``target``, ``drop_columns``, ``template_id``, ``pipeline_name``, ``steps``
    and ``algorithms`` (``None`` / empty when the model gave nothing usable).
    """
    flags: list[str] = []

    def flag(msg: str) -> None:
        if len(flags) < MAX_FLAGS and msg not in flags:
            flags.append(msg)

    cfg = raw if isinstance(raw, dict) else {}
    if not isinstance(raw, dict):
        flag("proposal_not_an_object")
    if names is None:
        names = ps.prompt_name_map(list(column_kinds))
    resolve = _resolver(names)

    # ---- task
    task = cfg.get("task")
    if isinstance(task, str) and task in TASKS:
        task_out: str | None = task
    else:
        if task is not None:
            flag(f"unknown_task_dropped: {clean_text(task, 40)}")
        task_out = None

    # ---- target
    target_out: str | None = None
    raw_target = cfg.get("target")
    if raw_target is not None:
        real = resolve(raw_target)
        if real is None:
            flag(f"target_not_in_data_dropped: {clean_text(raw_target, 60)}")
        else:
            target_out = real
    if task_out is not None and task_out not in SUPERVISED and target_out is not None:
        flag("target_ignored_for_unsupervised_task")
        target_out = None

    # ---- drop columns
    drops: list[dict[str, str]] = []
    raw_drops = cfg.get("drop_columns")
    if raw_drops is not None and not isinstance(raw_drops, list):
        flag("drop_columns_not_a_list")
        raw_drops = []
    seen: set[str] = set()
    for entry in (raw_drops or [])[: MAX_DROPS * 2]:
        if len(drops) >= MAX_DROPS:
            flag("too_many_drops_truncated")
            break
        if isinstance(entry, str):
            entry = {"column": entry}
        if not isinstance(entry, dict):
            flag("drop_entry_malformed")
            continue
        real = resolve(entry.get("column"))
        if real is None:
            flag(f"unknown_column_dropped: {clean_text(entry.get('column'), 60)}")
            continue
        if real == target_out:
            flag("target_removed_from_drops")
            continue
        if real in seen:
            continue
        seen.add(real)
        reason = entry.get("reason")
        kind = entry.get("kind")
        drops.append(
            {
                "column": real,
                "reason": plain_text(clean_text(reason, MAX_REASON_CHARS))[0]
                if isinstance(reason, str)
                else "",
                "kind": kind if isinstance(kind, str) and kind in DROP_KINDS else "other",
            }
        )
    if drops and len(drops) >= len([c for c in column_kinds if c != target_out]):
        flag("drop_all_columns_rejected")
        drops = []

    # ---- template
    template_out: str | None = None
    tid = cfg.get("template_id")
    if tid is not None:
        if isinstance(tid, str) and get_template(tid) is not None:
            template_out = tid
        else:
            flag(f"unknown_template_dropped: {clean_text(tid, 60)}")

    # ---- name
    name_raw = cfg.get("pipeline_name")
    name_out = ""
    if isinstance(name_raw, str):
        name_out = plain_text(clean_text(name_raw, MAX_NAME_CHARS))[0]

    # ---- steps + algorithms: the pipeline assistant's own validator
    steps: list[dict[str, Any]] = []
    algorithms: list[dict[str, Any]] = []
    if task_out is None:
        if cfg.get("steps") or cfg.get("algorithms"):
            flag("steps_skipped_no_valid_task")
    elif task_out == "time_series":
        if cfg.get("steps") or cfg.get("algorithms"):
            flag("steps_skipped_time_series")
    else:
        sub, sub_flags = ps.sanitize_suggestion(
            {"steps": cfg.get("steps"), "algorithms": cfg.get("algorithms")},
            task=task_out,
            column_kinds=column_kinds,
            target=target_out,
            names=names,
        )
        steps, algorithms = sub["steps"], sub["algorithms"]
        for f in sub_flags:
            flag(f)

    return (
        {
            "task": task_out,
            "target": target_out,
            "drop_columns": drops,
            "template_id": template_out,
            "pipeline_name": name_out,
            "steps": steps,
            "algorithms": algorithms,
        },
        flags,
    )


def make_postprocess(*, column_kinds: dict[str, str], names: dict[str, str]):
    """The router ``postprocess`` hook: sanitize and re-wrap as ``LLMAdvice``."""

    def _post(advice: LLMAdvice) -> LLMAdvice:
        cfg, flags = sanitize_proposal(
            advice.suggested_config_json, column_kinds=column_kinds, names=names
        )
        llm_flags = [clean_text(f, 120) for f in advice.risk_flags[:MAX_FLAGS]]
        action, a_changed = plain_text(advice.suggested_action[:500])
        summary, s_changed = plain_text(advice.reasoning_summary[:MAX_REASONING_CHARS])
        if a_changed or s_changed:
            flags.append("links_removed")
        return LLMAdvice(
            suggested_config_json=cfg,
            suggested_action=action,
            reasoning_summary=summary,
            risk_flags=[*llm_flags, *flags],
        )

    return _post


# ------------------------------------------------------------- deterministic rules

#: Accent-free keyword stems (English and Spanish) per use-case template.
TEMPLATE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "churn-prediction": (
        "churn",
        "abandon",
        "irse",
        "se van",
        "se vayan",
        "fuga",
        "cancel",
        "darse de baja",
        "dejar de",
        "retencion",
        "retener",
        "attrition",
        "leave",
        "leaving",
        "unsubscribe",
    ),  # fmt: skip
    "sales-forecast": ("sales forecast", "forecast sales", "ventas", "vender", "pronostic"),
    "credit-default": (
        "credito",
        "credit",
        "prestamo",
        "loan",
        "impago",
        "moros",
        "default",
        "no pague",
    ),  # fmt: skip
    "price-regression": (
        "precio",
        "price",
        "cuanto cuesta",
        "cuanto vale",
        "how much",
        "valor de",
        "vivienda",
        "inmueble",
    ),  # fmt: skip
    "lead-scoring": ("lead", "prospecto", "cliente potencial", "conversion", "convert"),
    "customer-segmentation": ("segment", "agrupar", "grupos de clientes", "cluster", "perfiles"),
    "transaction-anomaly": (
        "anomal",
        "fraude",
        "fraud",
        "sospech",
        "atipic",
        "raro",
        "outlier",
        "inusual",
    ),  # fmt: skip
    "product-demand": ("demanda", "demand"),
    "store-daily-forecast": ("tienda", "store", "diari", "daily", "visitas"),
    "invoice-late-payment": (
        "factura",
        "invoice",
        "pago tarde",
        "paguen tarde",
        "retraso de pago",
        "late payment",
        "cobro",
    ),  # fmt: skip
    "absence-forecast": ("ausent", "absent", "ausentismo", "falten", "bajas laborales"),
    "restock-units": ("reposicion", "restock", "reponer", "inventario", "unidades a pedir"),
    "survey-recommendation": ("encuesta", "survey", "recomend", "nps", "satisfaccion"),
}


def match_template(
    goal: str, columns: list[str]
) -> tuple[UseCaseTemplate | None, float, str | None]:
    """The use-case template that fits the goal and the data best.

    Returns ``(template, overlap, reason)``: ``overlap`` is the share of the
    template's columns present in the data (0-1) and ``reason`` is ``keywords``
    (the goal names the case), ``columns`` (the data looks like the case's
    sample) or ``None``. A tie between cases matches nothing.
    """
    text = normalize(goal)
    have = set(columns)
    best: list[tuple[int, float, UseCaseTemplate]] = []
    for t in TEMPLATES:
        own = [c.name for c in t.columns]
        overlap = (sum(1 for n in own if n in have) / len(own)) if own else 0.0
        hits = sum(1 for kw in TEMPLATE_KEYWORDS.get(t.id, ()) if kw in text)
        best.append((hits, overlap, t))
    best.sort(key=lambda x: (-x[0], -x[1]))
    top = best[0]
    if top[0] > 0 and (len(best) == 1 or best[1][0] < top[0] or best[1][1] < top[1]):
        return top[2], top[1], "keywords"
    by_overlap = sorted(best, key=lambda x: -x[1])
    if by_overlap[0][1] >= 0.7 and (len(by_overlap) == 1 or by_overlap[1][1] < 0.7):
        return by_overlap[0][2], by_overlap[0][1], "columns"
    return None, 0.0, None


def guess_target(goal: str, columns: list[dict[str, Any]]) -> str | None:
    """A column whose name words appear in the goal, when exactly one does.

    Identifier and constant columns never qualify. A tie or no match gives
    ``None`` (the user then picks). The user always confirms the result.
    """
    goal_words = {w[:5] for w in _tokens(goal) if len(w) >= 3}
    scores: dict[str, int] = {}
    for c in columns:
        if c.get("is_id_like") or c.get("is_constant"):
            continue
        words = {w[:5] for w in _split_name(str(c.get("name")))}
        hit = len(words & goal_words)
        if hit:
            scores[str(c.get("name"))] = hit
    if not scores:
        return None
    top = max(scores.values())
    winners = [n for n, s in scores.items() if s == top]
    return winners[0] if len(winners) == 1 else None


REASON_TEXT: dict[str, dict[str, str]] = {
    "id_like": {
        "en": "Looks like an identifier (one distinct value per row); it cannot help predict.",
        "es": "Parece un identificador (un valor distinto por fila); no ayuda a predecir.",
    },
    "constant": {
        "en": "Every row has the same value, so it carries no information.",
        "es": "Todas las filas tienen el mismo valor, no aporta información.",
    },
    "leakage": {
        "en": "Almost perfectly tied to the target; it probably would not be known in advance.",
        "es": "Casi perfectamente ligada al objetivo; probablemente no se conocería de antemano.",
    },
}


def profile_drops(profile: dict, target: str | None, lang: str) -> list[dict[str, str]]:
    """Columns the profile itself says to drop (identifiers, constants, target leaks)."""
    leaks = set((profile.get("leakage") or {}).get("flagged") or [])
    out: list[dict[str, str]] = []
    for c in profile.get("columns") or []:
        name = str(c.get("name"))
        if name == target:
            continue
        code = None
        kind = "other"
        if name in leaks:
            code, kind = "leakage", "leak"
        elif c.get("is_id_like"):
            code, kind = "id_like", "id"
        elif c.get("is_constant"):
            code = "constant"
        if code:
            out.append(
                {
                    "column": name,
                    "reason": REASON_TEXT[code].get(lang) or REASON_TEXT[code]["en"],
                    "reason_code": code,
                    "kind": kind,
                }
            )
    return out


def target_flags(profile: dict, task: str | None, target: str | None) -> list[str]:
    """Risk flags when the chosen target does not suit the chosen task."""
    if not target or not task:
        return []
    col = next((c for c in profile.get("columns") or [] if str(c.get("name")) == target), None)
    if col is None:
        return []
    flags: list[str] = []
    unique = col.get("unique")
    if task == "classification" and col.get("kind") == "numeric" and isinstance(unique, int):
        if unique > 50 and not col.get("integer_valued", False):
            flags.append("target_looks_continuous")
    if task == "regression" and col.get("kind") not in (None, "numeric"):
        flags.append("target_not_numeric_for_regression")
    if col.get("missing_pct", 0) and float(col["missing_pct"]) > 0.3:
        flags.append("target_has_many_missing_values")
    return flags
