"""Data doctor routes: what is wrong with a dataset before training, in plain words.

    GET    /data-sources/{id}/doctor?target_column=&task=
    POST   /data-sources/{id}/doctor/dismissals   {key, reason}
    DELETE /data-sources/{id}/doctor/dismissals?key=

The report is deterministic (no LLM) and capped: rows are sampled, columns are
capped and checks stop when the time budget is spent (see
:mod:`pycaret_server.data_doctor`). It is cached per dataset version. Reading
needs the same access as ``/profile``; a dismissal (a personal "I know, ignore
this", with a reason) needs a writer role. Nothing here changes a pipeline or a
dataset: fixes are proposals the web applies on the user's click.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import data_doctor
from pycaret_server.api.data_sources import _require_profile_access, read_source_frame
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.data_doctor import cache, checks
from pycaret_server.datasources.uploads import upload_stamp
from pycaret_server.db import DataDoctorDismissal, DataSource, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["data-doctor"])


class DoctorFix(BaseModel):
    action: str = Field(description="What to change: drop_columns, add_step, set_class_weight, drop_rare_classes or set_folds.")
    params: dict[str, Any] = Field(default_factory=dict)


class DoctorDismissal(BaseModel):
    reason: str
    at: datetime


class DoctorFinding(BaseModel):
    key: str = Field(description="Stable identity (`code:columns`); what a dismissal refers to.")
    code: str = Field(description="Stable finding code, e.g. `target_leak`, `id_like`, `class_imbalance`.")
    severity: str = Field(description="`blocker`, `warning` or `info`.")
    columns: list[str] = Field(description="Affected columns (first 50).")
    columns_total: int
    params: dict[str, Any] = Field(description="Numbers behind the finding, for rendering it in another language.")
    message: str = Field(description="One plain-English sentence.")
    why: str = Field(description="Why it matters, in plain English.")
    fixes: list[DoctorFix] = Field(description="One-click proposals that map to existing pipeline settings. Nothing is applied by the API.")
    dismissed: DoctorDismissal | None = None


class DoctorReport(BaseModel):
    data_source_id: str
    target: str | None
    task: str | None = Field(description="`classification` or `regression` when a target is set (inferred when not given).")
    rows: int
    rows_used: int = Field(description="Rows the checks ran on (sampled above 100 000).")
    columns: int
    columns_used: int = Field(description="Columns checked (capped at 200).")
    sampled: bool
    truncated: bool = Field(description="True when the time budget ran out; `skipped` names the checks not run.")
    skipped: list[str]
    elapsed_ms: int
    cached: bool
    version: int
    counts: dict[str, int] = Field(description="Open findings per severity (dismissed ones are not counted).")
    findings: list[DoctorFinding]


class DismissBody(BaseModel):
    key: str = Field(min_length=1, max_length=160)
    reason: str = Field(max_length=300, description="Why the finding can be ignored (3 to 300 characters).")


def _get_source(db: Session, data_source_id: str) -> DataSource:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _dismissals(db: Session, user_id: str, data_source_id: str) -> dict[str, DataDoctorDismissal]:
    rows = db.scalars(
        select(DataDoctorDismissal).where(
            DataDoctorDismissal.user_id == user_id,
            DataDoctorDismissal.data_source_id == data_source_id,
        )
    ).all()
    return {r.key: r for r in rows}


def _merge(report: dict[str, Any], dismissed: dict[str, DataDoctorDismissal]) -> dict[str, Any]:
    findings = []
    counts = {"blocker": 0, "warning": 0, "info": 0}
    for f in report["findings"]:
        d = dismissed.get(f["key"])
        findings.append(
            {**f, "dismissed": {"reason": d.reason, "at": d.created_at} if d else None}
        )
        if d is None:
            counts[f["severity"]] += 1
    return {**report, "findings": findings, "counts": counts}


@router.get(
    "/data-sources/{data_source_id}/doctor",
    response_model=DoctorReport,
    summary="Check a dataset before training",
    response_description="Findings with severity, a plain explanation, affected columns and one-click fixes.",
)
def dataset_doctor(
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    target_column: Annotated[
        str | None,
        Query(description="Column to predict. Without it only the checks that need no target run."),
    ] = None,
    task: Annotated[
        str | None,
        Query(description="`classification`, `regression`, `time_series`, `clustering` or `anomaly`. Inferred from the target when omitted."),
    ] = None,
) -> dict[str, Any]:
    """Find what would hurt a model before you train it.

    Checks: information leaking from the answer (including columns only known
    after the outcome), ID-like and constant columns, many empty cells, class
    imbalance and classes with too few rows, duplicate rows, dates and numbers
    stored as text, very high-cardinality categories, a missing target and
    time-ordering problems. Deterministic, no LLM; sampled to 100 000 rows,
    200 columns and about 2.5 seconds. Cached per dataset version.
    """
    ds = _get_source(db, data_source_id)
    _require_profile_access(user, db, ds)
    if task is not None and task not in checks.TASKS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "data_doctor_unknown_task",
            f"unknown task {task!r}",
            task=task,
        )
    settings = get_settings()
    enforce_limit(
        request,
        "doctor",
        user.id,
        settings.rate_limit_doctor_user,
        settings.rate_limit_doctor_window_seconds,
    )
    if target_column is None:
        from pycaret_server.api.recommendations import _resolve_target_column

        target_column = _resolve_target_column(db, user, data_source_id)
    target = target_column or None

    stamp: Any = "remote"
    if ds.kind == "csv_upload":
        stamp = upload_stamp(ds.config or {}, workspace_id=ds.workspace_id, db=db)
        if stamp is None:
            raise ApiError(
                status.HTTP_410_GONE,
                "uploaded_file_no_longer_exists_in_storage",
                "uploaded file no longer exists in storage",
            )
    key = (stamp, target, task, data_doctor.DOCTOR_VERSION)
    base = cache.get(data_source_id, key)
    cached = base is not None
    if base is None:
        df = read_source_frame(db, ds)
        if target is not None and target not in {str(c) for c in df.columns}:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "data_doctor_target_not_in_dataset",
                f"the column {target!r} is not in this dataset",
                target=target,
            )
        base = data_doctor.diagnose(df, target, task)
        cache.put(data_source_id, key, base)
    out = _merge(base, _dismissals(db, user.id, data_source_id))
    try:
        require_workspace_writer(user, db, ds.workspace_id)
    except ApiError:
        # Raw cell values are shown to writers only.
        for f in out["findings"]:
            f["params"] = {k: v for k, v in (f.get("params") or {}).items() if k != "examples"}
    return {**out, "data_source_id": data_source_id, "cached": cached}


@router.post(
    "/data-sources/{data_source_id}/doctor/dismissals",
    summary="Ignore a data doctor finding, with a reason",
    status_code=status.HTTP_200_OK,
)
def dismiss_finding(
    data_source_id: str,
    payload: DismissBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Hide one finding for yourself. It never blocks or changes training; the reason is kept."""
    ds = _get_source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "data_doctor_dismissal_needs_a_reason",
            "say why this finding can be ignored (at least 3 characters)",
        )
    row = _dismissals(db, user.id, data_source_id).get(payload.key)
    if row is None:
        row = DataDoctorDismissal(
            user_id=user.id, data_source_id=data_source_id, key=payload.key, reason=reason
        )
        db.add(row)
    else:
        row.reason = reason
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return {"key": payload.key, "reason": reason, "at": datetime.now(UTC)}


@router.delete(
    "/data-sources/{data_source_id}/doctor/dismissals",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Bring a dismissed finding back",
)
def restore_finding(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    key: Annotated[str | None, Query(max_length=160, description="Finding key; omit to restore all.")] = None,
) -> None:
    ds = _get_source(db, data_source_id)
    _require_profile_access(user, db, ds)
    stmt = delete(DataDoctorDismissal).where(
        DataDoctorDismissal.user_id == user.id,
        DataDoctorDismissal.data_source_id == data_source_id,
    )
    if key is not None:
        stmt = stmt.where(DataDoctorDismissal.key == key)
    db.execute(stmt.execution_options(synchronize_session=False))
    db.commit()
