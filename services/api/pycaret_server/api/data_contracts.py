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
