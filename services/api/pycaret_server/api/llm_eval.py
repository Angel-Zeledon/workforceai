"""Evaluate and monitor LLM endpoints.

Evaluation (test sets and runs):
  GET    /workspaces/{ws}/llm-eval/config
  GET    /workspaces/{ws}/llm-eval/sets          POST same path
  GET    /llm-eval/sets/{id}                     PATCH, DELETE same path
  GET    /llm-eval/sets/{id}/rows                PUT same path (replace all rows: JSON or CSV text)
  POST   /llm-eval/sets/{id}/runs                start a run (writer)
  GET    /workspaces/{ws}/llm-eval/runs          GET /llm-eval/runs/{id}, DELETE same path
  POST   /llm-eval/runs/{id}/cancel
  GET    /llm-eval/runs/{id}/results             one candidate's rows, paged
  GET    /llm-eval/runs/{id}/compare             rows side by side, paged
Monitoring of live traffic:
  GET    /llm-endpoints/{id}/monitor             daily calls, errors, latency, tokens, quality rates
  GET    /llm-endpoints/{id}/monitor/settings    PUT same path (admin)
  GET    /llm-endpoints/{id}/monitor/samples     DELETE same path (admin; prompts, sampling is off by default)
  GET    /workspaces/{ws}/llm-alerts             POST /llm-alerts/{id}/acknowledge (writer)

Viewers read results and monitoring; a workspace writer creates sets and starts runs (a run
is its own gateway usage: endpoint budgets and caps apply); only an admin changes monitoring
settings and reads samples. Demo accounts cannot write.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints.manage import _endpoint
from pycaret_server.llm_endpoints.prices import micro_to_usd
from pycaret_server.llm_eval import scoring, service, stats
from pycaret_server.llm_eval.models import (
    LlmAlert,
    LlmCallSample,
    LlmEvalCandidate,
    LlmEvalResult,
    LlmEvalRow,
    LlmEvalRun,
    LlmEvalSet,
    LlmMonitorSetting,
)
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["llm-eval"])


# ------------------------------------------------------------------ schemas


class SetWrite(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class SetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class RowIn(BaseModel):
    input: str = Field(max_length=100_000)
    expected: str | None = Field(default=None, max_length=100_000)


class RowsWrite(BaseModel):
    """Either ``rows`` or ``csv`` (header with ``input`` and optionally ``expected``)."""

    rows: list[RowIn] | None = Field(default=None, max_length=5000)
    csv: str | None = Field(default=None, max_length=4_000_000)


class CandidateIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=64, description="Endpoint alias to test.")
    label: str | None = Field(default=None, max_length=80)
    system_prompt: str | None = Field(
        default=None, max_length=service.MAX_SYSTEM_PROMPT, description="A prompt version."
    )
    prompt: str | None = Field(
        default=None,
        max_length=130,
        description="A registered prompt instead of system_prompt: 'name' (latest), 'name@3' "
        "(version 3) or 'name:production' (an alias). Recorded in the prompt's lineage.",
    )


class JudgeIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=64)
    rubric: str = Field(min_length=1, max_length=service.MAX_RUBRIC)
    pass_score: float = Field(default=0.7, ge=0, le=1)


class RunWrite(BaseModel):
    candidates: list[CandidateIn] = Field(min_length=1, max_length=20)
    checks: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    judge: JudgeIn | None = None
    budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    max_tokens: int = Field(default=512, ge=16, le=100_000)


class MonitorSettingsWrite(BaseModel):
    json_schema: dict[str, Any] | None = None
    sample_rate: float = Field(default=0.0, ge=0, le=1, description="0 = off (default).")
    sample_retention_days: int = Field(default=7, ge=1, le=365)
    error_pct: float | None = Field(default=None, gt=0, le=100)
    p95_ms: int | None = Field(default=None, gt=0, le=600_000)
    refusal_pct: float | None = Field(default=None, gt=0, le=100)
    empty_pct: float | None = Field(default=None, gt=0, le=100)
    schema_fail_pct: float | None = Field(default=None, gt=0, le=100)
    min_calls: int = Field(default=20, ge=1, le=1_000_000)


# ------------------------------------------------------------------ helpers


def _set(db: Session, set_id: str) -> LlmEvalSet:
    s = db.get(LlmEvalSet, set_id)
    if s is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_eval_set_not_found", "test set not found")
    return s


def _run(db: Session, run_id: str) -> LlmEvalRun:
    r = db.get(LlmEvalRun, run_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_eval_run_not_found", "evaluation not found")
    return r


def _set_read(s: LlmEvalSet) -> dict[str, Any]:
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "name": s.name,
        "description": s.description,
        "row_count": s.row_count,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def _cand_read(c: LlmEvalCandidate) -> dict[str, Any]:
    return {
        "id": c.id,
        "position": c.position,
        "label": c.label,
        "endpoint": c.alias,
        "model": c.model,
        "system_prompt": c.system_prompt,
        "status": c.status,
        "rows_done": c.rows_done,
        "error_code": c.error_code,
        "summary": c.summary,
    }


def _candidates(db: Session, run_id: str) -> list[LlmEvalCandidate]:
    return list(
        db.scalars(
            select(LlmEvalCandidate)
            .where(LlmEvalCandidate.run_id == run_id)
            .order_by(LlmEvalCandidate.position)
        )
    )


def _run_read(db: Session, r: LlmEvalRun, *, detail: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": r.id,
        "set_id": r.set_id,
        "set_name": r.set_name,
        "workspace_id": r.workspace_id,
        "status": r.status,
        "rows_planned": r.rows_planned,
        "budget_usd": micro_to_usd(r.budget_micro),
        "spent_usd": micro_to_usd(r.spent_micro),
        "error_code": r.error_code,
        "created_at": r.created_at,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
        "candidates": [_cand_read(c) for c in _candidates(db, r.id)],
    }
    if detail:
        cfg = r.config or {}
        out["checks"] = cfg.get("checks") or []
        out["judge"] = cfg.get("judge")
        out["max_tokens"] = cfg.get("max_tokens")
    return out


def _result_read(x: LlmEvalResult) -> dict[str, Any]:
    return {
        "row_id": x.row_id,
        "position": x.position,
        "status": x.status,
        "answer": x.answer,
        "checks": x.checks or [],
        "passed": x.passed,
        "judge_score": x.judge_score,
        "judge_reason": x.judge_reason,
        "judge_error": x.judge_error,
        "error_code": x.error_code,
        "latency_ms": x.latency_ms,
        "tokens_in": x.tokens_in,
        "tokens_out": x.tokens_out,
        "cost_usd": micro_to_usd(x.cost_micro),
    }


def _writer(user: Any, db: Session, workspace_id: str) -> None:
    service.require_enabled()
    require_workspace_writer(user, db, workspace_id)
    service.block_demo(user)


def _reader(user: Any, db: Session, workspace_id: str) -> None:
    service.require_enabled()
    _require_access(user, db, workspace_id)


# ------------------------------------------------------------------- config


@router.get("/workspaces/{workspace_id}/llm-eval/config", summary="LLM evaluation: caps and checks")
def eval_config(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """The caps that apply to this workspace and the kinds of check, for the screen."""
    _reader(user, db, workspace_id)
    return service.limits(db, workspace_id)


# --------------------------------------------------------------------- sets


@router.get("/workspaces/{workspace_id}/llm-eval/sets", summary="List test sets")
def list_sets(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    _reader(user, db, workspace_id)
    rows = db.scalars(
        select(LlmEvalSet)
        .where(LlmEvalSet.workspace_id == workspace_id)
        .order_by(LlmEvalSet.updated_at.desc())
        .limit(200)
    )
    return [_set_read(s) for s in rows]


def _name_taken() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "llm_eval_set_name_taken",
        "a test set with that name already exists",
    )


@router.post(
    "/workspaces/{workspace_id}/llm-eval/sets",
    status_code=status.HTTP_201_CREATED,
    summary="Create a test set",
)
def create_set(
    workspace_id: str,
    payload: SetWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _writer(user, db, workspace_id)
    n = db.scalar(
        select(func.count()).select_from(LlmEvalSet).where(LlmEvalSet.workspace_id == workspace_id)
    )
    if int(n or 0) >= get_settings().llm_eval_max_sets:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_eval_too_many_sets",
            "this workspace has reached the maximum number of test sets",
            max=get_settings().llm_eval_max_sets,
        )
    s = LlmEvalSet(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        description=(payload.description or "").strip() or None,
        created_by=user.id,
    )
    db.add(s)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    return _set_read(s)


@router.get("/llm-eval/sets/{set_id}", summary="One test set")
def get_set(
    set_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    s = _set(db, set_id)
    _reader(user, db, s.workspace_id)
    return _set_read(s)


@router.patch("/llm-eval/sets/{set_id}", summary="Rename a test set")
def patch_set(
    set_id: str,
    payload: SetPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    s = _set(db, set_id)
    _writer(user, db, s.workspace_id)
    if payload.name is not None:
        s.name = payload.name.strip()
    if payload.description is not None:
        s.description = payload.description.strip() or None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    return _set_read(s)


def _run_active() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "llm_eval_run_active",
        "an evaluation is already running in this workspace, wait for it to finish",
    )


@router.delete(
    "/llm-eval/sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a test set"
)
def delete_set(set_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    s = _set(db, set_id)
    _writer(user, db, s.workspace_id)
    active = db.scalar(
        select(func.count())
        .select_from(LlmEvalRun)
        .where(LlmEvalRun.set_id == s.id, LlmEvalRun.status.in_(service.ACTIVE))
    )
    if int(active or 0):
        raise _run_active()
    db.delete(s)
    db.commit()


@router.get("/llm-eval/sets/{set_id}/rows", summary="Rows of a test set")
def get_rows(
    set_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[dict[str, Any]]:
    s = _set(db, set_id)
    _reader(user, db, s.workspace_id)
    rows = db.scalars(
        select(LlmEvalRow)
        .where(LlmEvalRow.set_id == s.id)
        .order_by(LlmEvalRow.position)
        .limit(limit)
        .offset(offset)
    )
    return [
        {"id": r.id, "position": r.position, "input": r.input, "expected": r.expected} for r in rows
    ]


@router.put("/llm-eval/sets/{set_id}/rows", summary="Replace the rows of a test set")
def put_rows(
    set_id: str,
    payload: RowsWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Replace every row, from JSON ``rows`` or CSV text with an ``input`` column."""
    s = _set(db, set_id)
    _writer(user, db, s.workspace_id)
    caps = service.limits(db, s.workspace_id)
    if (payload.rows is None) == (payload.csv is None):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_csv_invalid",
            "the CSV is not valid: send_rows_or_csv",
            reason="send_rows_or_csv",
        )
    raw = (
        [r.model_dump() for r in payload.rows]
        if payload.rows is not None
        else service.parse_csv(payload.csv or "", caps["max_rows"])
    )
    rows = service.normalize_rows(raw, caps)
    service.replace_rows(db, s, rows)
    db.commit()
    return _set_read(s)


# --------------------------------------------------------------------- runs


@router.post(
    "/llm-eval/sets/{set_id}/runs",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a test set against one or more endpoints",
)
def start_run(
    set_id: str,
    payload: RunWrite,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Queue an evaluation. Each candidate is an endpoint alias and an optional system prompt
    (a prompt version). Checks score every answer; the optional judge adds an advisory score.
    The run stops when its USD budget cap (``budget_usd``) is reached."""
    s = _set(db, set_id)
    _writer(user, db, s.workspace_id)
    enforce_limit(request, "llm_eval_start", user.id, get_settings().llm_eval_start_per_minute, 60)
    max_tokens = min(payload.max_tokens, get_settings().llm_eval_max_tokens)
    run = service.create_run(
        db,
        user,
        s,
        candidates=[c.model_dump() for c in payload.candidates],
        checks=payload.checks,
        judge=payload.judge.model_dump() if payload.judge else None,
        budget_usd=payload.budget_usd,
        max_tokens=max_tokens,
        app=request.app,
    )
    return _run_read(db, run, detail=True)


@router.get("/workspaces/{workspace_id}/llm-eval/runs", summary="List evaluations")
def list_runs(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    set_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[dict[str, Any]]:
    _reader(user, db, workspace_id)
    q = select(LlmEvalRun).where(LlmEvalRun.workspace_id == workspace_id)
    if set_id:
        q = q.where(LlmEvalRun.set_id == set_id)
    return [
        _run_read(db, r) for r in db.scalars(q.order_by(LlmEvalRun.created_at.desc()).limit(limit))
    ]


@router.get("/llm-eval/runs/{run_id}", summary="One evaluation with its candidates")
def get_run(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    r = _run(db, run_id)
    _reader(user, db, r.workspace_id)
    return _run_read(db, r, detail=True)


@router.post("/llm-eval/runs/{run_id}/cancel", summary="Stop an evaluation")
def cancel_run(
    run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Stop a queued or running evaluation (calls already in flight finish)."""
    r = _run(db, run_id)
    _writer(user, db, r.workspace_id)
    if r.status in service.ACTIVE:
        r.status = "cancelled"
        r.finished_at = datetime.now(UTC)
        db.commit()
    return _run_read(db, r, detail=True)


@router.delete(
    "/llm-eval/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an evaluation"
)
def delete_run(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    r = _run(db, run_id)
    _writer(user, db, r.workspace_id)
    if r.status in service.ACTIVE:
        raise _run_active()
    db.delete(r)
    db.commit()


@router.get("/llm-eval/runs/{run_id}/results", summary="Per-row results of one candidate")
def run_results(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    candidate_id: str | None = None,
    only_failed: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    r = _run(db, run_id)
    _reader(user, db, r.workspace_id)
    cands = _candidates(db, r.id)
    cand = next((c for c in cands if c.id == candidate_id), cands[0] if cands and not candidate_id else None)
    if cand is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_eval_run_not_found", "evaluation not found")
    q = select(LlmEvalResult).where(LlmEvalResult.candidate_id == cand.id)
    if only_failed:
        q = q.where((LlmEvalResult.passed.is_(False)) | (LlmEvalResult.status == "error"))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(LlmEvalResult.position).limit(limit).offset(offset))
    return {
        "candidate_id": cand.id,
        "total": int(total or 0),
        "results": [_result_read(x) for x in rows],
    }


@router.get("/llm-eval/runs/{run_id}/compare", summary="Rows side by side across candidates")
def run_compare(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    only_differences: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict[str, Any]:
    """Each test row with the answer, verdict, latency and cost of every candidate."""
    r = _run(db, run_id)
    _reader(user, db, r.workspace_id)
    cands = _candidates(db, r.id)
    ids = [c.id for c in cands]
    rows = (
        list(
            db.scalars(
                select(LlmEvalRow).where(LlmEvalRow.set_id == r.set_id).order_by(LlmEvalRow.position)
            )
        )
        if r.set_id
        else []
    )
    found: dict[tuple[str, str | None], LlmEvalResult] = {}
    if ids:
        for x in db.scalars(select(LlmEvalResult).where(LlmEvalResult.candidate_id.in_(ids))):
            found[(x.candidate_id, x.row_id)] = x
    out = []
    for row in rows:
        per = {c.id: found.get((c.id, row.id)) for c in cands}
        verdicts = {x.passed for x in per.values() if x is not None and x.passed is not None}
        if only_differences and len(verdicts) < 2:
            continue
        out.append(
            {
                "row_id": row.id,
                "position": row.position,
                "input": row.input,
                "expected": row.expected,
                "results": {cid: (_result_read(x) if x else None) for cid, x in per.items()},
            }
        )
    return {
        "candidates": [_cand_read(c) for c in cands],
        "total": len(out),
        "rows": out[offset : offset + limit],
    }


# --------------------------------------------------------------- monitoring


def _settings_read(m: LlmMonitorSetting | None) -> dict[str, Any]:
    cfg = get_settings()
    alerts = (m.alerts if m else None) or {}
    return {
        "json_schema": m.json_schema if m else None,
        "sample_rate": m.sample_rate if m else 0.0,
        "sample_retention_days": m.sample_retention_days if m else 7,
        "error_pct": alerts.get("error_pct"),
        "p95_ms": alerts.get("p95_ms"),
        "refusal_pct": alerts.get("refusal_pct"),
        "empty_pct": alerts.get("empty_pct"),
        "schema_fail_pct": alerts.get("schema_fail_pct"),
        "min_calls": alerts.get("min_calls", 20),
        "max_sample_rate": cfg.llm_monitor_max_sample_rate,
        "max_retention_days": cfg.llm_monitor_max_retention_days,
        "max_samples": cfg.llm_monitor_max_samples,
    }


def _monitor_setting(db: Session, endpoint_id: str) -> LlmMonitorSetting | None:
    return db.scalar(select(LlmMonitorSetting).where(LlmMonitorSetting.endpoint_id == endpoint_id))


@router.get("/llm-endpoints/{endpoint_id}/monitor", summary="Live traffic quality of an endpoint")
def endpoint_monitor(
    endpoint_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=90)] = 14,
) -> dict[str, Any]:
    """Daily calls, errors, latency p50/p95, tokens, cost and the empty, refusal and
    schema-failure rates of live gateway traffic. Rates cover non-stream chat calls;
    evaluation runs are not counted."""
    e = _endpoint(db, endpoint_id)
    _reader(user, db, e.workspace_id)
    enforce_limit(request, "llm_monitor", user.id, get_settings().llm_monitor_per_minute, 60)
    return {
        **stats.monitor_series(db, e.id, days),
        "settings": _settings_read(_monitor_setting(db, e.id)),
    }


@router.get("/llm-endpoints/{endpoint_id}/monitor/settings", summary="Monitoring settings")
def get_monitor_settings(
    endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    e = _endpoint(db, endpoint_id)
    _reader(user, db, e.workspace_id)
    return _settings_read(_monitor_setting(db, e.id))


def _bad_setting(field: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "llm_monitor_settings_invalid",
        f"{field} is not valid: {reason}",
        field=field,
        reason=reason,
    )


@router.put("/llm-endpoints/{endpoint_id}/monitor/settings", summary="Change monitoring settings")
def put_monitor_settings(
    endpoint_id: str,
    payload: MonitorSettingsWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Alert thresholds, the JSON schema answers should follow, and sampling of prompts and
    answers (OFF unless ``sample_rate`` is above 0; kept redacted and deleted after
    ``sample_retention_days``). Workspace admins only."""
    service.require_enabled()
    e = _endpoint(db, endpoint_id)
    _require_admin(user, db, e.workspace_id)
    service.block_demo(user)
    cfg = get_settings()
    if payload.sample_rate > cfg.llm_monitor_max_sample_rate:
        raise _bad_setting("sample_rate", "too_high")
    if payload.sample_retention_days > cfg.llm_monitor_max_retention_days:
        raise _bad_setting("sample_retention_days", "too_high")
    if payload.json_schema is not None:
        try:
            scoring.validate_schema(payload.json_schema)
        except scoring.CheckInvalid as exc:
            raise _bad_setting("json_schema", exc.reason) from exc
    if payload.schema_fail_pct is not None and payload.json_schema is None:
        raise _bad_setting("schema_fail_pct", "needs_schema")
    keys = ("error_pct", "p95_ms", "refusal_pct", "empty_pct", "schema_fail_pct")
    data = payload.model_dump()
    alerts = {k: data[k] for k in keys if data[k] is not None}
    if alerts:
        alerts["min_calls"] = payload.min_calls
    m = _monitor_setting(db, e.id)
    if m is None:
        m = LlmMonitorSetting(endpoint_id=e.id, workspace_id=e.workspace_id)
        db.add(m)
    m.json_schema = payload.json_schema
    m.sample_rate = payload.sample_rate
    m.sample_retention_days = payload.sample_retention_days
    m.alerts = alerts or None
    m.updated_by = user.id
    if payload.sample_rate == 0:
        db.execute(delete(LlmCallSample).where(LlmCallSample.endpoint_id == e.id))
    db.commit()
    return _settings_read(m)


@router.get(
    "/llm-endpoints/{endpoint_id}/monitor/samples", summary="Sampled prompts and answers (admin)"
)
def list_samples(
    endpoint_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[dict[str, Any]]:
    service.require_enabled()
    e = _endpoint(db, endpoint_id)
    _require_admin(user, db, e.workspace_id)
    rows = db.scalars(
        select(LlmCallSample)
        .where(LlmCallSample.endpoint_id == e.id, LlmCallSample.expires_at > datetime.now(UTC))
        .order_by(LlmCallSample.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        {
            "id": s.id,
            "request_id": s.request_id,
            "created_at": s.created_at,
            "expires_at": s.expires_at,
            "prompt": s.prompt,
            "answer": s.answer,
            "flags": s.flags or [],
        }
        for s in rows
    ]


@router.delete(
    "/llm-endpoints/{endpoint_id}/monitor/samples",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete every sample of an endpoint (admin)",
)
def delete_samples(
    endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    service.require_enabled()
    e = _endpoint(db, endpoint_id)
    _require_admin(user, db, e.workspace_id)
    service.block_demo(user)
    db.execute(delete(LlmCallSample).where(LlmCallSample.endpoint_id == e.id))
    db.commit()


def _alert_read(a: LlmAlert) -> dict[str, Any]:
    return {
        "id": a.id,
        "endpoint_id": a.endpoint_id,
        "endpoint": a.endpoint_name,
        "day": a.day,
        "kind": a.kind,
        "value": a.value,
        "threshold": a.threshold,
        "calls": a.calls,
        "status": a.status,
        "created_at": a.created_at,
    }


@router.get("/workspaces/{workspace_id}/llm-alerts", summary="Quality alerts of LLM endpoints")
def list_alerts(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    endpoint_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    _reader(user, db, workspace_id)
    q = select(LlmAlert).where(LlmAlert.workspace_id == workspace_id)
    if endpoint_id:
        q = q.where(LlmAlert.endpoint_id == endpoint_id)
    return [_alert_read(a) for a in db.scalars(q.order_by(LlmAlert.created_at.desc()).limit(limit))]


@router.post("/llm-alerts/{alert_id}/acknowledge", summary="Mark a quality alert as seen")
def acknowledge_alert(
    alert_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    a = db.get(LlmAlert, alert_id)
    if a is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_alert_not_found", "alert not found")
    _writer(user, db, a.workspace_id)
    a.status = "acknowledged"
    db.commit()
    return _alert_read(a)
