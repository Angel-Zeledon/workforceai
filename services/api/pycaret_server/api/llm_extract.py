"""Zero-shot labeling and field extraction on a text column of a data source.

  GET    /data-sources/{id}/extract/options      columns, limits, is a model available, privacy facts
  GET    /data-sources/{id}/extract/jobs         my jobs on this data source (admins: everyone's)
  POST   /llm/data-sources/{id}/extract/preview  try the task on up to 20 rows: results, cost estimate, accuracy
  POST   /llm/extract-jobs/{id}/start            approve: run it on every row (budget cap, privacy confirmed)
  POST   /llm/extract-jobs/{id}/cancel           stop it; the work done is kept
  POST   /llm/extract-jobs/{id}/resume           continue a paused, failed or cancelled job
  GET    /extract-jobs/{id}                      progress and, when done, the new dataset version
  DELETE /extract-jobs/{id}                      remove a finished job

The model only proposes a label or field values for each row. Our code validates them
strictly (allowed labels, coerced types, plain text) and writes the result as a new dataset
version after the user approved the preview; the model never acts on its own. Rows are sent
to the workspace's own AI provider, which the preview and start routes say plainly. Write
routes live under ``/llm/`` so demo accounts are refused.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.ask_data import _data_source, _schema
from pycaret_server.api.llm import READ_ONLY_WORKSPACE_ROLES, _require_llm_caller
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, LLMExtractJob, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.router import get_router, setting_usable
from pycaret_server.llm_extract import core, runner
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["llm-extract"])

_MAX_PREVIEWED_PER_SOURCE = 10


class FieldBody(BaseModel):
    name: str = Field(max_length=80)
    type: str = "text"
    description: str | None = Field(default=None, max_length=400)
    options: list[str] | None = Field(default=None, max_length=60)


class ExampleBody(BaseModel):
    text: str = Field(max_length=2000)
    label: str | None = Field(default=None, max_length=200)
    fields: dict[str, Any] | None = None


class PreviewBody(BaseModel):
    mode: str = Field(description="classify | extract")
    text_column: str = Field(max_length=256)
    labels: list[str] | None = Field(default=None, max_length=80)
    fields: list[FieldBody] | None = Field(default=None, max_length=30)
    examples: list[ExampleBody] | None = Field(default=None, max_length=30)
    instruction: str | None = Field(default=None, max_length=1000)
    mask_pii: bool = True
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    true_label_column: str | None = Field(default=None, max_length=256)
    output_prefix: str | None = Field(default=None, max_length=80)


class StartBody(BaseModel):
    budget_tokens: int = Field(ge=1, le=100_000_000)
    confirm_privacy: bool = False
    agreement_fraction: float | None = Field(
        default=None,
        ge=0,
        le=1,
        description=(
            "Share of the rows that get a second, independent reading (0 = none, 1 = all). "
            "Default: every row when the data is small, otherwise a share. Its cost is "
            "counted in the budget."
        ),
    )


class ReviewBody(BaseModel):
    row: int = Field(ge=1, description="Row number as the queue shows it (first data row = 1)")
    verdict: str = Field(description="correct | incorrect")
    values: dict[str, Any] | None = Field(
        default=None, description="The right answer when incorrect: {label} or {field: value}"
    )


class ResumeBody(BaseModel):
    budget_tokens: int | None = Field(default=None, ge=1, le=100_000_000)
    confirm_privacy: bool = False


# ------------------------------------------------------------------ helpers


def _llm_ready(db: Session, ds: DataSource) -> None:
    if not setting_usable(get_router().get_active_setting(db, ds.workspace_id)):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_llm_unavailable",
            "no AI model is set up for this workspace",
        )
    allowed, _provider = runner.provider_allows_rows(db, ds.workspace_id)
    if not allowed:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "extract_sharing_disabled",
            "this workspace does not allow sending rows to the AI provider",
        )


def _get_job(db: Session, user: Any, job_id: str) -> LLMExtractJob:
    job = db.get(LLMExtractJob, job_id)
    not_found = ApiError(status.HTTP_404_NOT_FOUND, "extract_job_not_found", "job not found")
    if job is None:
        raise not_found
    member = _require_access(user, db, job.workspace_id)
    admin = user.is_superuser or (member is not None and member.role in ADMIN_ROLES)
    if job.user_id != user.id and not admin:
        raise not_found
    return job


def _serialise(job: LLMExtractJob) -> dict[str, Any]:
    spec = job.spec or {}
    return {
        "id": job.id,
        "data_source_id": job.data_source_id,
        "created_at": job.created_at,
        "status": job.status,
        "stale": runner.is_stale(job),
        "stop_reason": job.stop_reason,
        "error_code": job.error_code,
        "mode": job.mode,
        "text_column": job.text_column,
        "labels": spec.get("labels") or [],
        "fields": spec.get("fields") or [],
        "mask_pii": spec.get("mask_pii", True),
        "true_label_column": spec.get("true_label_column"),
        "provider": job.provider,
        "total_rows": job.total_rows,
        "done_rows": job.done_rows,
        "undetermined_rows": job.undetermined_rows,
        "tokens_used": job.tokens_used,
        "budget_tokens": job.budget_tokens,
        "agreement_fraction": spec.get("agreement_fraction"),
        "calibration": runner.calibration_of(job) if job.results else None,
        "preview": job.preview,
        "output_dataset_id": job.output_dataset_id,
        "output_columns": job.output_columns,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def _prune_previews(db: Session, ds_id: str, user_id: str) -> None:
    ids = db.scalars(
        select(LLMExtractJob.id)
        .where(
            LLMExtractJob.data_source_id == ds_id,
            LLMExtractJob.user_id == user_id,
            LLMExtractJob.status == "previewed",
        )
        .order_by(LLMExtractJob.created_at.desc(), LLMExtractJob.id.desc())
        .offset(_MAX_PREVIEWED_PER_SOURCE)
    ).all()
    if ids:
        db.execute(delete(LLMExtractJob).where(LLMExtractJob.id.in_(ids)))
        db.commit()


def _daily_check(db: Session, job: LLMExtractJob) -> None:
    cap = get_settings().extract_daily_tokens_workspace
    if cap and runner._workspace_tokens_today(db, job.workspace_id) >= cap:  # noqa: SLF001
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "extract_daily_cap",
            "this workspace reached its daily limit for this feature, try again tomorrow",
            headers={"Retry-After": "3600"},
        )


def _require_job_slot(db: Session, job: LLMExtractJob) -> None:
    if runner.other_active_job(db, job.workspace_id, job.id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_job_busy",
            "another labeling job of this workspace is running; wait for it to finish",
        )


def _state_error(job: LLMExtractJob) -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "extract_job_state",
        f"the job is {job.status}, so this action does not apply",
        status_=job.status,
    )


# ------------------------------------------------------------------- routes


@router.get("/data-sources/{data_source_id}/extract/options")
def extract_options(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Columns that can hold text, the limits of one job and what the AI provider will see."""
    ds = _data_source(db, user, data_source_id)
    facts = _schema(ds, user, db)
    s = get_settings()
    allowed, provider = runner.provider_allows_rows(db, ds.workspace_id)
    usable = setting_usable(get_router().get_active_setting(db, ds.workspace_id))
    return {
        "rows": facts["rows"],
        "columns": [
            {"name": c["name"], "kind": c["kind"], "text_candidate": c["kind"] not in ("numeric", "datetime")}
            for c in facts["columns"]
        ],
        "limits": {
            "max_rows": s.extract_max_rows,
            "preview_rows": core.PREVIEW_ROWS,
            "min_labels": core.MIN_LABELS,
            "max_labels": core.MAX_LABELS,
            "max_fields": core.MAX_FIELDS,
            "max_examples": core.MAX_EXAMPLES,
            "cell_chars": s.extract_cell_chars,
            "min_budget_tokens": core.MIN_BUDGET_TOKENS,
            "agreement_auto_rows": s.extract_agreement_auto_rows,
            "agreement_sample": s.extract_agreement_sample,
            "review_sample": s.extract_review_sample,
        },
        "field_types": list(core.FIELD_TYPES),
        "llm_available": usable and allowed and not demo.is_demo(user),
        "sharing_allowed": allowed,
        "provider": provider,
    }


@router.post("/llm/data-sources/{data_source_id}/extract/preview", status_code=status.HTTP_201_CREATED)
def extract_preview(
    data_source_id: str,
    body: PreviewBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Try the task on up to 20 rows. Rows are sent to the workspace's AI provider."""
    ds = _data_source(db, user, data_source_id)
    _require_llm_caller(request, user, db, ds.workspace_id)
    from pycaret_server import bi_security

    # The preview shows raw rows (and sends them to the model): closed under row security.
    bi_security.guard_user_raw(db, user, ds.workspace_id, ds.id)
    s = get_settings()
    enforce_limit(request, "extract_preview", user.id, s.rate_limit_extract_preview,
                  s.rate_limit_extract_window_seconds)
    enforce_limit(request, "extract_preview_ws", ds.workspace_id, s.extract_preview_daily_workspace, 86400)
    _llm_ready(db, ds)
    raw = body.model_dump(exclude_none=True)
    job = runner.preview(db, ds, user.id, raw)
    _prune_previews(db, ds.id, user.id)
    return _serialise(job)


@router.post("/llm/extract-jobs/{job_id}/start")
def extract_start(
    job_id: str,
    body: StartBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Approve a previewed task: label or extract every row, within ``budget_tokens``."""
    job = _get_job(db, user, job_id)
    _require_llm_caller(request, user, db, job.workspace_id)
    if job.status != "previewed":
        raise _state_error(job)
    if not body.confirm_privacy:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_privacy_not_confirmed",
            "confirm that the rows will be sent to your AI provider",
        )
    if body.budget_tokens < core.MIN_BUDGET_TOKENS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_budget_too_low",
            f"the budget must be at least {core.MIN_BUDGET_TOKENS} tokens",
            min=core.MIN_BUDGET_TOKENS,
        )
    ds = db.get(DataSource, job.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _llm_ready(db, ds)
    _require_job_slot(db, job)
    _daily_check(db, job)
    fraction = body.agreement_fraction
    if fraction is None:
        fraction = ((job.preview or {}).get("estimate") or {}).get("agreement_default_fraction", 0.0)
    job.spec = {**job.spec, "agreement_fraction": float(fraction)}
    job.budget_tokens = body.budget_tokens
    job.started_at = datetime.now(UTC)
    runner.enqueue(db, job)
    db.refresh(job)
    return _serialise(job)


@router.post("/llm/extract-jobs/{job_id}/cancel")
def extract_cancel(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    job = _get_job(db, user, job_id)
    if job.status not in ("queued", "running", "paused"):
        raise _state_error(job)
    job.status = "cancelled"
    job.stop_reason = "cancelled"
    job.finished_at = datetime.now(UTC)
    db.commit()
    db.refresh(job)
    return _serialise(job)


@router.post("/llm/extract-jobs/{job_id}/resume")
def extract_resume(
    job_id: str,
    body: ResumeBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Continue from the rows already done (optionally with a larger budget)."""
    job = _get_job(db, user, job_id)
    _require_llm_caller(request, user, db, job.workspace_id)
    resumable = job.status in ("paused", "failed", "cancelled") or runner.is_stale(job)
    if not resumable:
        raise _state_error(job)
    if not body.confirm_privacy:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_privacy_not_confirmed",
            "confirm that the rows will be sent to your AI provider",
        )
    if body.budget_tokens is not None:
        if body.budget_tokens < max(core.MIN_BUDGET_TOKENS, job.tokens_used + 1):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "extract_budget_too_low",
                f"the budget must be at least {max(core.MIN_BUDGET_TOKENS, job.tokens_used + 1)} tokens",
                min=max(core.MIN_BUDGET_TOKENS, job.tokens_used + 1),
            )
        job.budget_tokens = body.budget_tokens
    elif job.stop_reason == "budget":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_budget_too_low",
            f"the budget must be at least {job.tokens_used + 1} tokens",
            min=job.tokens_used + 1,
        )
    ds = db.get(DataSource, job.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _llm_ready(db, ds)
    _require_job_slot(db, job)
    _daily_check(db, job)
    runner.enqueue(db, job)
    db.refresh(job)
    return _serialise(job)


@router.get("/extract-jobs/{job_id}")
def get_extract_job(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    return _serialise(_get_job(db, user, job_id))


@router.get("/data-sources/{data_source_id}/extract/jobs")
def list_extract_jobs(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 20,
) -> list[dict[str, Any]]:
    ds = _data_source(db, user, data_source_id)
    member = _require_access(user, db, ds.workspace_id)
    admin = user.is_superuser or (member is not None and member.role in ADMIN_ROLES)
    stmt = select(LLMExtractJob).where(LLMExtractJob.data_source_id == ds.id)
    if not admin:
        stmt = stmt.where(LLMExtractJob.user_id == user.id)
    rows = db.scalars(
        stmt.order_by(LLMExtractJob.created_at.desc(), LLMExtractJob.id.desc()).limit(
            max(1, min(limit, 50))
        )
    ).all()
    return [_serialise(j) for j in rows]


@router.delete("/extract-jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_extract_job(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    job = _get_job(db, user, job_id)
    if job.status in runner.ACTIVE and not runner.is_stale(job):
        raise _state_error(job)
    db.delete(job)
    db.commit()


# ------------------------------------------------------------------- review


def _reviewable(db: Session, user: Any, job_id: str, *, write: bool) -> LLMExtractJob:
    job = _get_job(db, user, job_id)
    if write:
        member = _require_access(user, db, job.workspace_id)
        if not user.is_superuser and member is not None and member.role in READ_ONLY_WORKSPACE_ROLES:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "extract_review_read_only",
                "your workspace role cannot review results",
            )
    if job.status in runner.ACTIVE or not job.results:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_review_not_ready",
            "there are no finished rows to review yet",
        )
    return job


def _progress(job: LLMExtractJob) -> dict[str, Any]:
    pool = core.review_pool(job.id, runner.parse_results(job), get_settings().extract_review_sample)
    reviews = runner.parse_reviews(job)
    return {
        "pool_total": len(pool),
        "pool_low": sum(1 for v in pool.values() if v == "low"),
        "pool_reviewed": sum(1 for i in pool if i in reviews),
        "reviewed_total": len(reviews),
        "calibration": runner.calibration_of(job),
    }


@router.get("/extract-jobs/{job_id}/review")
def review_queue(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int | None = None,
) -> dict[str, Any]:
    """Next rows to check: every low-confidence row plus a random sample of the others."""
    job = _reviewable(db, user, job_id, write=False)
    s = get_settings()
    results = runner.parse_results(job)
    reviews = runner.parse_reviews(job)
    pool = core.review_pool(job.id, results, s.extract_review_sample)
    page = max(1, min(limit or s.extract_review_page, 50))
    todo = [i for i in pool if i not in reviews][:page]
    texts = runner.row_texts(db, job, todo)
    items = [
        {
            "row": i + 1,
            "kind": pool[i],
            "text": texts.get(i),
            "band": results[i].band,
            "reasons": results[i].reasons,
            "values": results[i].values,
            "undetermined": results[i].undetermined,
        }
        for i in todo
    ]
    return {
        "mode": job.mode,
        "labels": (job.spec or {}).get("labels") or [],
        "fields": (job.spec or {}).get("fields") or [],
        "items": items,
        **_progress(job),
    }


@router.post("/llm/extract-jobs/{job_id}/review")
def review_row(
    job_id: str,
    body: ReviewBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Confirm or correct the answer of one row of the queue. Nothing else changes."""
    job = _reviewable(db, user, job_id, write=True)
    results = runner.parse_results(job)
    index = body.row - 1
    pool = core.review_pool(job.id, results, get_settings().extract_review_sample)
    if index not in pool:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_review_row_invalid",
            "that row is not in the review queue",
        )
    try:
        verdict, values = core.check_review(job.spec, body.verdict, body.values)
    except core.SpecError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_review_invalid",
            "the review is not valid",
        ) from exc
    reviews = dict(job.reviews or {})
    reviews[str(index)] = {
        "verdict": verdict,
        "values": values,
        "by": user.id,
        "at": datetime.now(UTC).isoformat(),
    }
    job.reviews = reviews
    db.commit()
    db.refresh(job)
    return _progress(job)


@router.delete("/llm/extract-jobs/{job_id}/review/{row}")
def undo_review(
    job_id: str,
    row: int,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Take back the review of one row."""
    job = _reviewable(db, user, job_id, write=True)
    reviews = dict(job.reviews or {})
    reviews.pop(str(row - 1), None)
    job.reviews = reviews
    db.commit()
    db.refresh(job)
    return _progress(job)


@router.get("/extract-jobs/{job_id}/export.csv")
def export_job(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """The data with the answers, confidence band, reasons and reviewed flag (corrections applied)."""
    job = _reviewable(db, user, job_id, write=False)
    return Response(
        runner.export_csv(db, job),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="labeled.csv"'},
    )
