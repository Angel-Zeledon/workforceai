"""LLM vs classic models on the same holdout.

  POST /pipeline-specs/{id}/llm-vs/preview   is it offered here, the fixed prompt, cost estimates
  GET  /runs/{id}/llm-vs                     one ranking: classic trials and LLM candidates
  POST /runs/{id}/llm-vs/cancel              stop the LLM candidates of a run

LLM candidates are started by ``POST /pipeline-specs/{id}/execute`` (the ``llm`` block of the
model selection plus ``llm_confirm_usd``). Every call goes through the LLM endpoints gateway,
so budgets, caps, the egress guard and usage rows apply. No text and no prediction is stored.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_run_role, require_spec_role
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Trial, get_db
from pycaret_server.llm_vs import runner, service
from pycaret_server.llm_vs.models import LlmVsCandidate, LlmVsClassic
from pycaret_server.llm_vs.prompt import DEFAULT_ROWS, MAX_ROWS, template_preview

router = APIRouter(tags=["llm-vs"])

_ACTIVE = ("queued", "running")


class LlmVsPreviewRequest(BaseModel):
    """Which data to look at (default: the pipeline's own) and what to price."""

    sklearn_dataset: str | None = None
    data_inline: list[dict[str, Any]] | None = Field(default=None, max_length=5000)
    data_source_id: str | None = None
    #: The ``llm`` block of the model selection (unsaved edits); default: the saved one.
    llm: dict[str, Any] | None = None
    text_column: str | None = Field(default=None, max_length=200)
    max_rows: int = Field(default=DEFAULT_ROWS, ge=1, le=MAX_ROWS)


@router.post("/pipeline-specs/{spec_id}/llm-vs/preview")
def preview_llm_candidates(
    spec_id: str,
    payload: LlmVsPreviewRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Whether LLM candidates are offered for this pipeline, with the read-only prompt template.

    ``available`` is false (with a short ``reason``: ``flag_off``, ``demo``, ``no_endpoint``,
    ``not_classification``, ``no_text_column``, ``no_data``, ``group_split``) instead of an
    error, so the UI can hide the section. With candidates in ``llm`` it also returns the cost
    estimate of each one, from the endpoint prices and the real prompts, for confirmation.
    """
    from pycaret_server.api.cv_settings import validation_setup_params
    from pycaret_server.api.pipeline_specs import _data_source_ids, _execute_frame
    from pycaret_server.api.schemas import PipelineSpecExecuteRequest

    spec, exp, proj = require_spec_role(db, user, spec_id, "viewer", include_deleted=True)
    selection = dict(spec.model_selection_json or {})
    if payload.llm is not None:
        selection["llm"] = payload.llm
    data = PipelineSpecExecuteRequest(
        sklearn_dataset=payload.sklearn_dataset,
        data_inline=payload.data_inline,
        data_source_id=payload.data_source_id,
    )
    if not (data.sklearn_dataset or data.data_inline or data.data_source_id):
        data.data_source_id = _data_source_ids(db, [spec]).get(spec.dataset_id or "")
    df = _execute_frame(db, exp, data)
    setup = {**(exp.setup_params or {}), **validation_setup_params(exp.task, selection)}
    llm = service.normalize(exp.task, selection)
    return service.preview(
        db,
        user,
        workspace_id=proj.workspace_id,
        task=exp.task,
        df=df,
        target=exp.target,
        setup_params=setup,
        steps=list(spec.steps_json or []),
        llm=llm,
        text_column=payload.text_column,
        max_rows=int((llm or {}).get("max_rows") or payload.max_rows),
    )


# ---------------------------------------------------------------- comparison


def _usd(micro: int | None) -> float | None:
    return None if micro is None else round(micro / 1_000_000, 6)


def _candidate_row(c: LlmVsCandidate) -> dict[str, Any]:
    res = c.result or {}
    counts = res.get("counts") or {}
    cost = res.get("cost") or {}
    sample = res.get("sample") or {}
    metrics = res.get("metrics") or {}
    return {
        "kind": "llm",
        "id": c.id,
        "name": c.alias,
        "model": c.model,
        "mode": c.mode,
        "k": c.k_shots,
        "status": c.status,
        "error_code": c.error_code,
        "error_params": c.error_params or {},
        "rows_planned": c.rows_planned,
        "rows_done": c.rows_done,
        "accuracy": metrics.get("accuracy"),
        "f1_macro": metrics.get("f1_macro"),
        "f1_weighted": metrics.get("f1_weighted"),
        "latency_ms": (res.get("latency_ms") or {}).get("mean"),
        "latency_p95_ms": (res.get("latency_ms") or {}).get("p95"),
        "cost_per_1k_usd": cost.get("per_1k_usd"),
        "cost_kind": "usage",
        "spent_usd": cost.get("total_usd"),
        "estimate_usd": _usd(c.estimate_micro),
        "invalid": counts.get("invalid"),
        "failed": counts.get("failed"),
        "timeouts": counts.get("timeouts"),
        "not_run": counts.get("not_run"),
        "stopped_by_budget": bool(res.get("stopped_by_budget")),
        "labels": sample.get("labels") or [],
        "deployable": False,
        "text_column": c.text_column,
    }


def _classic_row(t: Trial, s: LlmVsClassic | None) -> dict[str, Any]:
    res = (s.result if s is not None and s.status == "ok" else None) or {}
    metrics = res.get("metrics") or {}
    return {
        "kind": "classic",
        "id": t.id,
        "name": t.name or t.model_id,
        "model": t.model_id,
        "status": ("scored" if res else ("failed" if s is not None else "pending")),
        "error_code": s.error_code if s is not None else None,
        "accuracy": metrics.get("accuracy"),
        "f1_macro": metrics.get("f1_macro"),
        "f1_weighted": metrics.get("f1_weighted"),
        "latency_ms": (res.get("latency_ms") or {}).get("mean"),
        "latency_p95_ms": (res.get("latency_ms") or {}).get("p95"),
        "cost_per_1k_usd": 0.0,
        "cost_kind": "self_hosted",
        "baseline": bool(t.is_baseline),
        "deployable": True,
    }


def _rank(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scored = [r for r in rows if r.get("f1_macro") is not None]
    scored.sort(key=lambda r: (-(r["f1_macro"] or 0), -(r["accuracy"] or 0), r["name"]))
    rest = [r for r in rows if r.get("f1_macro") is None]
    for i, r in enumerate(scored, 1):
        r["rank"] = i
    for r in rest:
        r["rank"] = None
    return scored + rest


@router.get("/runs/{run_id}/llm-vs")
def get_llm_vs(
    run_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """One ranking of the run: classic trials and LLM candidates, scored on the same holdout rows.

    Every row has the task metrics (accuracy, F1), ``latency_ms`` per prediction (measured)
    and ``cost_per_1k_usd`` (LLM: from usage; classic: 0, ``cost_kind`` ``self_hosted``).
    LLM rows also report invalid answers, failed calls and timeouts. LLM candidates are not
    deployable as a model file (``deployable`` false): call their endpoint alias instead.
    """
    run, _exp, _proj = require_run_role(db, user, run_id, "viewer")
    cands = list(
        db.scalars(
            select(LlmVsCandidate)
            .where(LlmVsCandidate.run_id == run_id)
            .order_by(LlmVsCandidate.created_at, LlmVsCandidate.id)
        )
    )
    if not cands:
        return {
            "has_candidates": False,
            "status": "none",
            "classic_status": "none",
            "rows": [],
            "template": template_preview(),
        }
    scores = {s.trial_id: s for s in db.scalars(select(LlmVsClassic).where(LlmVsClassic.run_id == run_id))}
    trials = list(
        db.scalars(
            select(Trial).where(Trial.run_id == run_id, Trial.status == "succeeded").order_by(Trial.created_at)
        )
    )
    scorable = [t for t in trials if t.stored_path]
    classic_status = "done"
    if run.status not in ("succeeded", "failed", "cancelled"):
        classic_status = "waiting"
    elif any(t.id not in scores for t in scorable):
        classic_status = "scoring"
        runner.ensure_classic(request.app, run_id)
    rows = [_candidate_row(c) for c in cands] + [_classic_row(t, scores.get(t.id)) for t in scorable]
    status = "running" if any(c.status in _ACTIVE for c in cands) else "done"
    first = cands[0]
    return {
        "has_candidates": True,
        "status": status,
        "classic_status": classic_status,
        "rows": _rank(rows),
        "text_column": first.text_column,
        "max_rows": first.max_rows,
        "estimate_usd": _usd(first.confirmed_micro),
        "template": template_preview(),
    }


@router.post("/runs/{run_id}/llm-vs/cancel")
def cancel_llm_vs(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Stop the LLM candidates of a run that are still queued or running (calls in flight finish)."""
    require_run_role(db, user, run_id, "editor")
    res = db.execute(
        update(LlmVsCandidate)
        .where(LlmVsCandidate.run_id == run_id, LlmVsCandidate.status.in_(_ACTIVE))
        .values(status="cancelled", finished_at=datetime.now(UTC))
    )
    db.commit()
    left = db.scalar(
        select(func.count()).select_from(LlmVsCandidate).where(LlmVsCandidate.run_id == run_id)
    )
    return {"cancelled": int(res.rowcount or 0), "candidates": int(left or 0)}
