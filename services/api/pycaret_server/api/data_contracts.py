"""Dataset contract check: ``POST /data-contracts/check``.

Loads a data source the same way the data doctor does (same access rule, same
row cap: sampled to :data:`pycaret_server.data_doctor.MAX_ROWS`) and returns the
violations of a JSON data contract. Nothing is stored and nothing is changed.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server import data_doctor
from pycaret_server.api.data_doctor import _get_source
from pycaret_server.api.data_sources import _require_profile_access, read_source_frame
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.data_doctor import contract as contract_mod
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["data-contracts"])


class ContractCheckBody(BaseModel):
    data_source_id: str = Field(description="The dataset to check.")
    contract: dict[str, Any] = Field(
        description="`{columns: [{name, dtype (int|float|str|bool|datetime), nullable, min, max, "
        "allowed_values, regex}], min_rows, max_age_hours, date_column}`."
    )


class ContractViolation(BaseModel):
    code: str = Field(description="Stable code, e.g. `contract_column_missing`.")
    column: str | None
    severity: str = Field(description="`error` or `warn`.")
    count: int = Field(description="Offending rows in the checked sample (0 when not row based).")
    message: str = Field(description="Short actionable sentence in English.")
    message_es: str = Field(description="The same in Spanish.")


class ContractCheckResult(BaseModel):
    data_source_id: str
    ok: bool = Field(description="True when there is no `error` violation.")
    rows: int = Field(description="Rows in the dataset.")
    rows_checked: int = Field(description="Rows the value checks ran on (sampled above 100 000).")
    sampled: bool
    violations: list[ContractViolation]


@router.post(
    "/data-contracts/check",
    response_model=ContractCheckResult,
    summary="Check a dataset against a data contract",
    response_description="The violations, each with a stable code, column, severity, count and a short message (en/es).",
)
def check_data_contract(
    body: ContractCheckBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Compare a dataset with an expected shape: columns, types, empty cells, ranges,
    allowed values, minimum rows and freshness (newest value of `date_column`).
    Read-only; values are checked on at most 100 000 sampled rows."""
    problems = contract_mod.validate_contract(body.contract)
    if problems:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "contract_invalid",
            "the data contract is not valid",
            problems=problems,
        )
    ds = _get_source(db, body.data_source_id)
    _require_profile_access(user, db, ds)
    settings = get_settings()
    enforce_limit(
        request,
        "doctor",
        user.id,
        settings.rate_limit_doctor_user,
        settings.rate_limit_doctor_window_seconds,
    )
    df = read_source_frame(db, ds)
    total = len(df)
    sampled = total > data_doctor.MAX_ROWS
    if sampled:
        df = df.sample(n=data_doctor.MAX_ROWS, random_state=0)
    violations = contract_mod.check_contract(df, body.contract, datetime.now(UTC), total_rows=total)
    return {
        "data_source_id": ds.id,
        "ok": not any(v["severity"] == "error" for v in violations),
        "rows": total,
        "rows_checked": len(df),
        "sampled": sampled,
        "violations": violations,
    }


# ---------------------------------------------------------------------------
# Stored contracts (w1-de-transforms): one per dataset, checked on refresh and on a schedule,
# with a freshness SLA, volume bounds and alerts. The rules are the ones of the check above.
# ---------------------------------------------------------------------------

from typing import Literal  # noqa: E402

from sqlalchemy import select  # noqa: E402

from pycaret_server.api.data_refresh import AutoRefreshBody, schedule_for  # noqa: E402
from pycaret_server.api.project_access import require_workspace_writer  # noqa: E402
from pycaret_server.api.workspaces import _require_access  # noqa: E402
from pycaret_server.billing.account_limits import check_schedule  # noqa: E402
from pycaret_server.contracts import service as contracts  # noqa: E402
from pycaret_server.contracts.models import DataContract, DataContractCheck  # noqa: E402
from pycaret_server.db import DataSource, ScheduledJob  # noqa: E402
from pycaret_server.scheduler import schedule_job, unschedule_job  # noqa: E402
from pycaret_server.transforms.errors import TransformError, to_api  # noqa: E402

stored_router = APIRouter(tags=["contracts"])


class StoredContractBody(BaseModel):
    spec: dict[str, Any] = Field(
        description="`{columns: [{name, dtype, nullable, min, max, allowed_values, regex}], min_rows, max_rows, "
        "max_row_change_pct, max_age_hours, date_column, freshness_sla_hours}`."
    )
    enabled: bool | None = None
    check_on_refresh: bool | None = Field(default=None, description="Check after every refresh or model run (default yes).")
    alerts: dict[str, bool] | None = Field(default=None, description="`{webhook, email}`: where a breach is announced.")


class ContractScheduleBody(BaseModel):
    frequency: Literal["hourly", "daily", "weekly", "off"]
    hour: int | None = Field(default=None, ge=0, le=23)
    weekday: int | None = Field(default=None, ge=0, le=6)


def _source(db: Session, ds_id: str) -> DataSource:
    ds = db.get(DataSource, ds_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds


def _contract(db: Session, ds: DataSource) -> DataContract:
    c = contracts.get(db, ds.id)
    if c is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "contract_not_found", "this dataset has no data contract")
    return c


@stored_router.get("/data-sources/{data_source_id}/contract", summary="The stored data contract of a dataset (null when it has none)")
def get_contract(data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    c = contracts.get(db, ds.id)
    return {"contract": contracts.contract_json(db, c, ds) if c is not None else None, "freshness": contracts.freshness_of(db, ds, c)}


@stored_router.put("/data-sources/{data_source_id}/contract", summary="Store (or replace) the data contract of a dataset")
def put_contract(data_source_id: str, body: StoredContractBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    try:
        c = contracts.upsert(db, ds, user.id, body.model_dump(exclude_unset=True))
    except TransformError as exc:
        raise to_api(exc, status.HTTP_402_PAYMENT_REQUIRED if exc.code == "contract_limit_reached" else status.HTTP_422_UNPROCESSABLE_ENTITY) from exc
    return contracts.contract_json(db, c, ds)


@stored_router.delete("/data-sources/{data_source_id}/contract", status_code=status.HTTP_204_NO_CONTENT, summary="Remove the data contract of a dataset")
def delete_contract(data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    c = _contract(db, ds)
    job = contracts.schedule_job_of(db, c)
    if job is not None:
        unschedule_job(job.id)
        db.delete(job)
    db.delete(c)
    db.commit()


@stored_router.post("/data-sources/{data_source_id}/contract/check", summary="Check the dataset against its stored contract now")
def check_stored(data_source_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    s = get_settings()
    enforce_limit(request, "doctor", user.id, s.rate_limit_doctor_user, s.rate_limit_doctor_window_seconds)
    c = _contract(db, ds)
    row = contracts.check(db, c, ds, trigger="manual")
    return {**contracts.check_json(row), "contract": contracts.contract_json(db, c, ds)}


@stored_router.get("/data-sources/{data_source_id}/contract/checks", summary="History of the checks of a contract")
def contract_checks(data_source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    c = _contract(db, ds)
    rows = db.scalars(select(DataContractCheck).where(DataContractCheck.contract_id == c.id).order_by(DataContractCheck.created_at.desc()).limit(50)).all()
    return {"total": len(rows), "items": [contracts.check_json(r) for r in rows]}


@stored_router.put("/data-sources/{data_source_id}/contract/schedule", summary="Check the contract every hour, day or week (UTC), or stop")
def put_contract_schedule(data_source_id: str, body: ContractScheduleBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    require_workspace_writer(user, db, ds.workspace_id)
    c = _contract(db, ds)
    job = contracts.schedule_job_of(db, c)
    spec = {"frequency": body.frequency, "hour": 3 if body.hour is None else body.hour, "weekday": 0 if body.weekday is None else body.weekday}
    if body.frequency == "off":
        if job is not None:
            job.enabled, job.spec = False, spec
            db.commit()
            unschedule_job(job.id)
        return contracts.contract_json(db, c, ds)
    schedule = schedule_for(c.id, AutoRefreshBody(frequency=body.frequency, hour=body.hour, weekday=body.weekday))
    check_schedule(db, ds.workspace_id, schedule)
    if job is None:
        job = ScheduledJob(workspace_id=ds.workspace_id, kind="data_contract_check", target_id=c.id, schedule=schedule, spec=spec, enabled=True, created_by=user.id)
        db.add(job)
    else:
        job.schedule, job.spec, job.enabled = schedule, spec, True
    db.commit()
    db.refresh(job)
    schedule_job(job)
    return contracts.contract_json(db, c, ds)


@stored_router.post("/data-sources/{data_source_id}/contract/suggest", summary="Propose a contract from the data as it is now (nothing is stored)")
def suggest_contract(data_source_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    ds = _source(db, data_source_id)
    _require_access(user, db, ds.workspace_id)
    s = get_settings()
    enforce_limit(request, "doctor", user.id, s.rate_limit_doctor_user, s.rate_limit_doctor_window_seconds)
    df = read_source_frame(db, ds)
    rows = int(len(df))
    cols: list[dict[str, Any]] = []
    for name in df.columns[:200]:
        ser = df[name]
        kind = "int" if str(ser.dtype).startswith(("int", "Int")) else "float" if str(ser.dtype).startswith(("float", "Float")) else "bool" if str(ser.dtype) == "bool" else "datetime" if "datetime" in str(ser.dtype) else "str"
        cols.append({"name": str(name), "dtype": kind, "nullable": bool(ser.isna().any())})
    spec: dict[str, Any] = {"columns": cols, "min_rows": max(1, rows // 2), "max_row_change_pct": 50, "freshness_sla_hours": 24}
    return {"advisory": True, "spec": spec, "rows": rows}


@stored_router.get("/workspaces/{workspace_id}/data-contracts", summary="Every stored contract of a workspace with its last status")
def list_contracts(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(select(DataContract).where(DataContract.workspace_id == workspace_id)).all()
    return {"total": len(rows), "items": [contracts.contract_json(db, c) for c in rows]}


@stored_router.get("/workspaces/{workspace_id}/data-freshness", summary="How fresh every dataset is, against its freshness limit")
def data_freshness(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    items = contracts.overview(db, workspace_id)
    return {"total": len(items), "items": items}
