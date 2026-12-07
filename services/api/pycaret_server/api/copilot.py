"""Copilot route: describe what you want to predict, get an advisory proposal.

``POST /api/v1/llm/copilot-propose {workspace_id, data_source_id, goal}``

The proposal (task, target, columns to drop with reasons, a matching use-case
template, steps, algorithms and a plain explanation) is advisory: nothing is
saved and nothing runs. The client shows it as editable choices and creates the
pipeline through the normal validated ``POST /projects/{id}/pipeline-specs``.

With the workspace's own LLM provider configured, the model proposes and the
server validates every field against the real data and catalogues
(``llm.consultations.copilot``). With no provider, or when the provider call
fails, deterministic rules answer instead (``source: "rules"`` plus a
``note``), so the box always does something useful. The workspace's own key or
local model is the only one ever used.

Same gates as the other paid LLM routes: workspace membership, a writing role
(viewer / service accounts get 403), the shared per-user LLM rate limit, and
demo accounts blocked (``/llm/`` prefix).
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pycaret.steps.compiler import StepValidationError, simulate_schema
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.api.llm import _require_llm_caller, _serialise_consultation  # noqa: F401
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, LLMConsultation, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.consultations import copilot as cp
from pycaret_server.llm.consultations import pipeline_suggestion as ps
from pycaret_server.llm.language import request_language
from pycaret_server.llm.prompt_safety import clean_text
from pycaret_server.llm.router import (
    ConsultationContext,
    ConsultationFailed,
    NoLLMConfigured,
    get_router,
)
from pycaret_server.llm.schemas import LLMAdvice
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.use_case_templates import get_template
from pycaret_server.use_case_text import case_text

router = APIRouter(tags=["llm"])

Source = Literal["llm", "rules"]


class CopilotRequest(BaseModel):
    workspace_id: str
    data_source_id: str
    goal: str = Field(
        min_length=3,
        max_length=cp.MAX_GOAL_CHARS,
        description="What the user wants to predict, in their own words.",
    )
    include_sample: bool = Field(
        default=False,
        description=(
            "Also send up to 3 example rows (cells cut, e-mails masked) to the workspace's "
            "assistant provider. Off by default; the rows are never stored."
        ),
    )


class CopilotDrop(BaseModel):
    column: str
    reason: str
    reason_code: str | None = Field(
        default=None, description="id_like | constant | leakage when the data itself says so."
    )
    kind: str = Field(description="id | leak | other")
    source: Literal["llm", "rules", "both"]


class CopilotTemplate(BaseModel):
    id: str
    title: str
    task: str
    overlap_pct: float = Field(description="Share (0-100) of the case's columns found in the data.")
    reason: str | None = Field(description="keywords | columns | llm")


class CopilotProposal(BaseModel):
    task: str | None
    target: str | None
    drop_columns: list[CopilotDrop]
    template: CopilotTemplate | None
    pipeline_name: str
    steps: list[dict[str, Any]] = Field(
        description="Validated steps, without the drop step (the client adds the columns it keeps)."
    )
    model_selection: dict[str, Any]


class CopilotProposalResponse(BaseModel):
    consultation_id: str | None = Field(
        description="The audit row to accept or reject; null when the model failed (nothing to decide)."
    )
    source: Source
    note: Literal["no_llm", "llm_failed"] | None = Field(
        description="Why rules answered instead of the model."
    )
    field_sources: dict[str, Source | None]
    columns: list[str] = Field(description="Every column of the data, for the target picker.")
    proposal: CopilotProposal
    suggested_action: str
    reasoning_summary: str
    risk_flags: list[str]


# ----------------------------------------------------------------- helpers

_EXPLAIN = {
    "en": {
        "target": "The goal mentions the column {col}, so it is proposed as the answer to predict.",
        "template": "It matches the {title} case.",
        "drops": "{n} column(s) look useless or too revealing as inputs and are proposed to be dropped.",
        "nothing": "Pick the column to predict and the type of problem; nothing could be inferred.",
        "action": "Review the choices, then create the pipeline.",
    },
    "es": {
        "target": "El objetivo menciona la columna {col}, por eso se propone como la respuesta a predecir.",
        "template": "Coincide con el caso {title}.",
        "drops": "{n} columna(s) parecen inútiles o demasiado reveladoras como entradas y se propone quitarlas.",
        "nothing": "Elige la columna a predecir y el tipo de problema; no se pudo deducir nada.",
        "action": "Revisa las opciones y crea el pipeline.",
    },
}


def _final_steps(
    drops: list[str], steps: list[dict[str, Any]], column_kinds: dict[str, str], flags: list[str]
) -> list[dict[str, Any]]:
    """Remove from ``steps`` any column that is dropped, then any step the schema rejects."""
    gone = set(drops)
    kept: list[dict[str, Any]] = []
    for s in steps:
        cols = [c for c in s.get("columns") or [] if c not in gone]
        if s.get("columns") and not cols:
            continue
        kept.append({**s, "columns": cols})
    probe = (
        [
            {
                "id": "copilot-drop",
                "type": "drop_columns",
                "columns": list(drops),
                "params": {},
                "enabled": True,
            }
        ]
        if drops
        else []
    )
    names = list(column_kinds)
    for _ in range(len(kept) + 1):
        try:
            simulate_schema([*probe, *kept], names, column_dtypes=dict(column_kinds))
            break
        except StepValidationError as e:
            if e.step_id == "copilot-drop":
                break
            flags.append(f"step_dropped_invalid_for_dataset: {e.message[:120]}")
            kept = [s for s in kept if s["id"] != e.step_id]
        except Exception:  # noqa: BLE001
            flags.append("steps_dropped_unvalidatable")
            kept = []
            break
    return kept


def _template_card(tid: str | None, columns: list[str], reason: str | None, lang: str):
    t = get_template(tid) if tid else None
    if t is None:
        return None
    own = [c.name for c in t.columns]
    have = set(columns)
    overlap = (sum(1 for n in own if n in have) / len(own)) if own else 0.0
    return t, CopilotTemplate(
        id=t.id,
        title=case_text(t.id, lang)["title"],
        task=t.task,
        overlap_pct=round(overlap * 100, 1),
        reason=reason,
    )


def _model_selection(algorithms: list[dict[str, Any]]) -> dict[str, Any]:
    return {"models": algorithms} if algorithms else {"mode": "single"}


def _persist_rules_row(
    db: Session,
    *,
    ws_id: str,
    user_id: str,
    goal: str,
    advice: LLMAdvice,
    started: float,
    error: str | None = None,
) -> LLMConsultation:
    row = LLMConsultation(
        id=str(uuid.uuid4()),
        workspace_id=ws_id,
        type=cp.CONSULTATION_TYPE,
        provider="rules",
        model_name="deterministic",
        prompt=clean_text(goal, cp.MAX_GOAL_CHARS),
        response_json=advice.model_dump(),
        generated_config_json=advice.suggested_config_json or None,
        latency_ms=(time.perf_counter() - started) * 1000,
        error=error,
        created_by=user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------- route


@router.post("/llm/copilot-propose", response_model=CopilotProposalResponse)
def copilot_propose(
    payload: CopilotRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CopilotProposalResponse:
    """Propose a pipeline from a plain-words goal and a dataset (advisory only).

    Persists one ``copilot_proposal`` consultation (the model's validated answer,
    or the rules' answer with provider ``rules``). A provider failure or missing
    provider still returns 200 with ``source: "rules"`` and a ``note``.
    """
    from pycaret_server.api import data_sources

    if db.get(Workspace, payload.workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_llm_caller(request, user, db, payload.workspace_id)
    ds = db.get(DataSource, payload.data_source_id)
    # Unknown and foreign ids look the same, so an id cannot be probed across workspaces.
    if ds is None or ds.workspace_id != payload.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    settings = get_settings()
    enforce_limit(
        request,
        "llm_ws",
        payload.workspace_id,
        settings.rate_limit_llm_workspace,
        settings.rate_limit_llm_window_seconds,
    )
    if ds.kind != "csv_upload":
        # A database source re-runs its query on every profile (no cache): count the
        # extra work as three proposals against the workspace cap.
        for _ in range(2):
            enforce_limit(
                request,
                "llm_ws",
                payload.workspace_id,
                settings.rate_limit_llm_workspace,
                settings.rate_limit_llm_window_seconds,
            )

    lang = request_language(request)
    started = time.perf_counter()
    goal = clean_text(payload.goal, cp.MAX_GOAL_CHARS)
    # An explicit empty target: this is the profile *before* a target is chosen.
    profile = data_sources.dataset_profile(
        payload.data_source_id, user, db, sample_rows=cp.MAX_SAMPLE_ROWS, target_column=""
    )
    pcols = profile.get("columns") or []
    col_names = ps.profile_names(profile)
    column_kinds = {str(c.get("name")): str(c.get("kind") or "") for c in pcols}
    names = ps.prompt_name_map(col_names)

    # ---- deterministic answer first: it is also the cross-check and the fallback
    r_tpl, _overlap, r_reason = cp.match_template(goal, col_names)
    r_target = cp.guess_target(goal, pcols)
    if r_tpl is not None and r_tpl.target and r_tpl.target in column_kinds:
        r_target = r_tpl.target
    if r_tpl is not None and r_tpl.task not in cp.SUPERVISED:
        r_target = None

    # ---- the model, when the workspace has one
    note: Literal["no_llm", "llm_failed"] | None = None
    llm_cfg: dict[str, Any] = {}
    llm_advice: LLMAdvice | None = None
    row: LLMConsultation | None = None
    system, user_prompt = cp.build_prompt(
        profile, goal=goal, include_sample=payload.include_sample, names=names, lang=lang
    )
    ctx = ConsultationContext(
        workspace_id=payload.workspace_id,
        user_id=user.id,
        language=lang,
        consultation_type=cp.CONSULTATION_TYPE,
        system=system,
        user=user_prompt,
        output_schema=cp.OUTPUT_SCHEMA,
        postprocess=cp.make_postprocess(column_kinds=column_kinds, names=names),
        max_tokens=cp.MAX_OUTPUT_TOKENS,
        stored_prompt=cp.stored_prompt(user_prompt),
    )
    try:
        llm_advice, row = get_router().consult(db, ctx)
        llm_cfg = dict(llm_advice.suggested_config_json or {})
    except NoLLMConfigured:
        note = "no_llm"
    except ConsultationFailed as exc:
        note = "llm_failed"
        row = exc.row

    # ---- merge: validated model fields win, rules fill the gaps
    sources: dict[str, Source | None] = {"task": None, "target": None, "template": None}
    flags: list[str] = list(llm_advice.risk_flags) if llm_advice else []

    target = llm_cfg.get("target")
    if target:
        sources["target"] = "llm"
    elif r_target:
        target, sources["target"] = r_target, "rules"
        if llm_advice is not None:
            flags.append("target_chosen_by_rules")

    tpl_id = llm_cfg.get("template_id")
    tpl_reason: str | None = "llm" if tpl_id else None
    if tpl_id:
        sources["template"] = "llm"
    elif r_tpl is not None:
        tpl_id, tpl_reason, sources["template"] = r_tpl.id, r_reason, "rules"
    tpl = get_template(tpl_id) if tpl_id else None

    task = llm_cfg.get("task")
    if task:
        sources["task"] = "llm"
    elif tpl is not None and (tpl.task not in cp.SUPERVISED or (target and tpl.target == target)):
        task, sources["task"] = tpl.task, "rules"
    if task in (None, *cp.SUPERVISED) and target:
        # The profile with the target chosen: leaks, and a task when none is known yet.
        try:
            tprofile = data_sources.dataset_profile(
                payload.data_source_id,
                user,
                db,
                sample_rows=cp.MAX_SAMPLE_ROWS,
                target_column=target,
            )
        except Exception:  # noqa: BLE001 — the first profile still answers
            tprofile = profile
        if task is None:
            suggested = (tprofile.get("suggested_task") or {}).get("task")
            if suggested in cp.TASKS:
                task, sources["task"] = suggested, "rules"
    else:
        tprofile = profile
    if task is not None and task not in cp.SUPERVISED:
        target, sources["target"] = None, None
    if task in cp.SUPERVISED and not target:
        flags.append("no_target_found")
    if task is None:
        flags.append("no_task_found")
    flags.extend(cp.target_flags(tprofile, task, target))

    # ---- columns to drop: the data's own findings plus the model's, never the target
    merged: dict[str, dict[str, Any]] = {}
    for d in cp.profile_drops(tprofile, target, lang):
        merged[d["column"]] = {**d, "source": "rules"}
    for d in llm_cfg.get("drop_columns") or []:
        col = d["column"]
        if col == target:
            continue
        if col in merged:
            merged[col]["source"] = "both"
            if d.get("reason"):
                merged[col]["reason"] = d["reason"]
        else:
            merged[col] = {
                "column": col,
                "reason": d.get("reason") or "",
                "reason_code": None,
                "kind": d.get("kind") or "other",
                "source": "llm",
            }
    if len(merged) >= len([c for c in column_kinds if c != target]):
        flags.append("drop_all_columns_rejected")
        merged = {}
    drops = [CopilotDrop(**d) for d in merged.values()][: cp.MAX_DROPS]

    # ---- steps and algorithms
    steps = _final_steps(list(merged), list(llm_cfg.get("steps") or []), column_kinds, flags)
    algorithms = list(llm_cfg.get("algorithms") or [])
    if not algorithms and tpl is not None and task == tpl.task:
        algorithms = [{"id": m, "mode": "auto", "params": {}} for m in tpl.algorithms]

    card = _template_card(tpl.id if tpl else None, col_names, tpl_reason, lang)
    name = llm_cfg.get("pipeline_name") or (card[1].title if card else "")

    proposal = CopilotProposal(
        task=task,
        target=target,
        drop_columns=drops,
        template=card[1] if card else None,
        pipeline_name=name,
        steps=steps,
        model_selection=_model_selection(algorithms),
    )

    ex = _EXPLAIN.get(lang) or _EXPLAIN["en"]
    if llm_advice is not None:
        action, summary = llm_advice.suggested_action, llm_advice.reasoning_summary
    else:
        parts = []
        if sources["target"] == "rules" and target:
            parts.append(ex["target"].format(col=target))
        if card:
            parts.append(ex["template"].format(title=card[1].title))
        if drops:
            parts.append(ex["drops"].format(n=len(drops)))
        action = ex["action"]
        summary = " ".join(parts) or ex["nothing"]

    flags = list(dict.fromkeys(f for f in flags if f))[: cp.MAX_FLAGS]
    if row is None or note == "no_llm":
        advice = LLMAdvice(
            suggested_config_json={
                "task": task,
                "target": target,
                "drop_columns": [d.model_dump() for d in drops],
                "template_id": tpl.id if tpl else None,
                "pipeline_name": name,
                "steps": steps,
                "algorithms": algorithms,
            },
            suggested_action=action,
            reasoning_summary=summary,
            risk_flags=flags,
        )
        row = _persist_rules_row(
            db,
            ws_id=payload.workspace_id,
            user_id=user.id,
            goal=goal,
            advice=advice,
            started=started,
        )
    return CopilotProposalResponse(
        consultation_id=None if note == "llm_failed" else row.id,
        source="llm" if llm_advice is not None else "rules",
        note=note,
        field_sources=sources,
        columns=col_names[:500],
        proposal=proposal,
        suggested_action=action,
        reasoning_summary=summary,
        risk_flags=flags,
    )
