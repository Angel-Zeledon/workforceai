"""Cost management: unit prices of your own compute, usage and cost, budgets, idle resources.

  GET    /workspaces/{id}/costs/prices                 unit prices per compute target
  PUT    /workspaces/{id}/costs/prices/{target}        set the prices of a target (admin)
  DELETE /workspaces/{id}/costs/prices/{target}        remove them (admin)
  GET    /workspaces/{id}/costs/summary                cost over a period, grouped by project, user, ...
  GET    /workspaces/{id}/costs/export.csv             the same data, one row per usage slice
  GET    /workspaces/{id}/costs/idle                   deployments without traffic, idle notebooks
  GET    /workspaces/{id}/costs/budgets                budgets with this month's spending
  POST   /workspaces/{id}/costs/budgets                create a budget (admin)
  PATCH  /costs/budgets/{id}                           change it (admin)
  DELETE /costs/budgets/{id}                           remove it (admin)
  GET    /workspaces/{id}/costs/alerts                 budget alerts raised
  GET    /runs/{id}/cost                               what a run cost, per trial
  GET    /deployments/{id}/cost                        what a deployment costs to serve

The platform is licensed, not metered: prices are the customer's own infrastructure costs and start
at zero. Usage is measured from the workers, compute agents, notebook sessions and deployments;
LLM gateway spend is read alongside (USD, from the gateway's own price table).
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.deployments import _get_internal_deployment
from pycaret_server.api.project_access import require_run_role
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.costs import budgets as bud
from pycaret_server.costs import idle as idle_mod
from pycaret_server.costs import pricing, report
from pycaret_server.costs.limits import check_budget_quota
from pycaret_server.costs.usage import accrue_always_on
from pycaret_server.db import (
    ComputeAgent,
    CostBudget,
    CostBudgetAlert,
    CostPrice,
    Experiment,
    Project,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["costs"])

_ACCRUE_EVERY_S = 60.0
_last_accrual: dict[str, float] = {}
_CUR = re.compile(r"^[A-Z]{3}$")


def _fresh(db: Session, workspace_id: str) -> None:
    """Bring always-on usage (deployments, notebooks) and alerts up to date, at most once a minute."""
    now = time.monotonic()
    if now - _last_accrual.get(workspace_id, -1e9) < _ACCRUE_EVERY_S:
        return
    _last_accrual[workspace_id] = now
    accrue_always_on(db, workspace_id)
    bud.evaluate_budgets(db, workspace_id)


def _is_admin(user: Any, db: Session, workspace_id: str) -> bool:
    if user.is_superuser:
        return True
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    return bool(m and m.role in ADMIN_ROLES)


def _workspace_currency(db: Session, workspace_id: str) -> str:
    row = db.scalar(
        select(CostPrice).where(CostPrice.workspace_id == workspace_id, CostPrice.target == "default")
    ) or db.scalar(select(CostPrice).where(CostPrice.workspace_id == workspace_id))
    return row.currency if row else "USD"


# ------------------------------------------------------------------ prices


class PriceBody(BaseModel):
    cpu_hour: float = Field(default=0.0, ge=0, le=pricing.MAX_PRICE_UNITS, description="Per CPU core-hour.")
    gpu_hour: float = Field(default=0.0, ge=0, le=pricing.MAX_PRICE_UNITS, description="Per GPU-hour.")
    mem_gb_hour: float = Field(default=0.0, ge=0, le=pricing.MAX_PRICE_UNITS, description="Per GB-hour of memory.")
    default_cpu_cores: float = Field(default=1.0, gt=0, le=4096, description="Size of an always-on resource.")
    default_mem_gb: float = Field(default=1.0, ge=0, le=65536)
    currency: str = Field(default="USD", min_length=3, max_length=3)


@router.get("/workspaces/{workspace_id}/costs/prices")
def list_prices(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(CostPrice).where(CostPrice.workspace_id == workspace_id).order_by(CostPrice.target)
    ).all()
    return {
        "targets": list(pricing.FIXED_TARGETS),
        "prices": [pricing.price_dict(r) for r in rows],
        "currency": _workspace_currency(db, workspace_id),
    }


@router.put("/workspaces/{workspace_id}/costs/prices/{target}")
def put_price(
    workspace_id: str,
    target: str,
    body: PriceBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Set the unit prices of a target: ``default``, ``server``, ``agent``, ``agent:<id>``, ``notebook``, ``deployment``."""
    _require_admin(user, db, workspace_id)
    if not pricing.valid_target(target):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "cost_price_target_invalid",
            "target must be default, server, agent, agent:<agent id>, notebook or deployment",
        )
    if target.startswith("agent:"):
        agent = db.get(ComputeAgent, target.split(":", 1)[1])
        if agent is None or agent.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "cost_agent_not_found", "compute agent not found")
    currency = body.currency.upper()
    if not _CUR.match(currency):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "cost_currency_invalid",
            "currency must be a three-letter code such as USD or EUR",
        )
    row = db.scalar(
        select(CostPrice).where(CostPrice.workspace_id == workspace_id, CostPrice.target == target)
    )
    if row is None:
        row = CostPrice(workspace_id=workspace_id, target=target)
        db.add(row)
    row.cpu_hour_micro = pricing.to_micro(body.cpu_hour)
    row.gpu_hour_micro = pricing.to_micro(body.gpu_hour)
    row.mem_gb_hour_micro = pricing.to_micro(body.mem_gb_hour)
    row.default_cpu_cores = body.default_cpu_cores
    row.default_mem_gb = body.default_mem_gb
    row.currency = currency
    row.updated_by = user.id
    db.commit()
    db.refresh(row)
    return pricing.price_dict(row)


@router.delete("/workspaces/{workspace_id}/costs/prices/{target}", status_code=status.HTTP_204_NO_CONTENT)
def delete_price(
    workspace_id: str, target: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    _require_admin(user, db, workspace_id)
    row = db.scalar(
        select(CostPrice).where(CostPrice.workspace_id == workspace_id, CostPrice.target == target)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "cost_price_not_found", "no prices set for that target")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ usage views


def _range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    s, e = report.parse_range(start, end)
    if e <= s or (e - s).days > report.MAX_RANGE_DAYS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "cost_range_invalid",
            "the period must end after it starts and span at most 800 days",
        )
    return s, e


def _visible_user(user: Any, db: Session, workspace_id: str, requested: str | None) -> str | None:
    """Admins see everyone; a member sees only their own usage."""
    _require_access(user, db, workspace_id)
    if _is_admin(user, db, workspace_id):
        return requested
    if requested and requested != user.id:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "workspace_admin_required", "workspace admin required"
        )
    return user.id


@router.get("/workspaces/{workspace_id}/costs/summary")
def cost_summary(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    start: Annotated[datetime | None, Query(description="Start of the period (default: this month).")] = None,
    end: Annotated[datetime | None, Query()] = None,
    group_by: Annotated[Literal["kind", "project", "experiment", "user", "target", "day", "month"], Query()] = "kind",
    project_id: Annotated[str | None, Query(max_length=36)] = None,
    experiment_id: Annotated[str | None, Query(max_length=36)] = None,
    user_id: Annotated[str | None, Query(max_length=36)] = None,
    kind: Annotated[Literal["trial", "notebook", "deployment", "llm"] | None, Query()] = None,
) -> dict[str, Any]:
    """Cost over a period, grouped. Compute is priced with your unit prices; ``llm_cost`` is gateway spend."""
    uid = _visible_user(user, db, workspace_id, user_id)
    s, e = _range(start, end)
    _fresh(db, workspace_id)
    out = report.summary(
        db, workspace_id, start=s, end=e, group_by=group_by, project_id=project_id,
        experiment_id=experiment_id, user_id=uid, kind=None if kind == "llm" else kind,
        currency=_workspace_currency(db, workspace_id),
    )
    if kind == "llm":
        out["items"] = [i for i in out["items"] if i["llm_cost"] or i["llm_calls"]]
    return out


@router.get("/workspaces/{workspace_id}/costs/export.csv")
def cost_export(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    project_id: Annotated[str | None, Query(max_length=36)] = None,
    experiment_id: Annotated[str | None, Query(max_length=36)] = None,
    user_id: Annotated[str | None, Query(max_length=36)] = None,
    kind: Annotated[Literal["trial", "notebook", "deployment", "llm"] | None, Query()] = None,
) -> Response:
    """CSV with one row per usage slice (trial, notebook day, deployment day) plus LLM spend per day and user."""
    uid = _visible_user(user, db, workspace_id, user_id)
    s, e = _range(start, end)
    _fresh(db, workspace_id)
    if kind == "llm":
        text = report.export_csv(db, workspace_id, start=s, end=e, user_id=uid, kind="llm")
    else:
        text = report.export_csv(
            db, workspace_id, start=s, end=e, project_id=project_id,
            experiment_id=experiment_id, user_id=uid, kind=kind,
        )
    return Response(
        content=text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="costs.csv"'},
    )


@router.get("/workspaces/{workspace_id}/costs/idle")
def idle_resources(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    deployment_days: Annotated[int, Query(ge=1, le=365)] = idle_mod.DEFAULT_DEPLOYMENT_IDLE_DAYS,
    notebook_hours: Annotated[float, Query(gt=0, le=24 * 30)] = idle_mod.DEFAULT_NOTEBOOK_IDLE_HOURS,
) -> dict[str, Any]:
    """Deployments with no traffic and notebooks nobody uses, with what leaving them on costs."""
    _require_admin(user, db, workspace_id)
    _fresh(db, workspace_id)
    return idle_mod.idle_report(
        db, workspace_id, deployment_days=deployment_days, notebook_hours=notebook_hours
    )


@router.get("/runs/{run_id}/cost")
def run_cost(run_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """What a run cost: compute time of its trials priced with the workspace's unit prices."""
    require_run_role(db, user, run_id, "viewer")
    return report.run_cost(db, run_id)


@router.get("/deployments/{deployment_id}/cost")
def deployment_cost(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Serving cost of a deployment: this month, last 30 days, per day."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    _fresh(db, d.workspace_id)
    return report.deployment_cost(db, deployment_id)


# ------------------------------------------------------------------ budgets


class BudgetBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scope_kind: Literal["workspace", "project", "experiment", "user"] = "workspace"
    scope_id: str | None = Field(default=None, max_length=36)
    amount: float = Field(gt=0, le=1e12, description="Per month, in the workspace currency.")
    currency: str = Field(default="USD", min_length=3, max_length=3)
    warn_pct: int = Field(default=80, ge=1, le=100)
    block_new_jobs: bool = False
    include_llm: bool = True
    enabled: bool = True


class BudgetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    amount: float | None = Field(default=None, gt=0, le=1e12)
    warn_pct: int | None = Field(default=None, ge=1, le=100)
    block_new_jobs: bool | None = None
    include_llm: bool | None = None
    enabled: bool | None = None


def _check_scope(db: Session, workspace_id: str, kind: str, scope_id: str | None) -> None:
    ok = True
    if kind == "workspace":
        ok = scope_id in (None, workspace_id)
    elif not scope_id:
        ok = False
    elif kind == "project":
        p = db.get(Project, scope_id)
        ok = p is not None and p.workspace_id == workspace_id
    elif kind == "experiment":
        ex = db.get(Experiment, scope_id)
        p = db.get(Project, ex.project_id) if ex else None
        ok = p is not None and p.workspace_id == workspace_id
    elif kind == "user":
        ok = (
            db.scalar(
                select(WorkspaceMember.id).where(
                    WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == scope_id
                )
            )
            is not None
        )
    if not ok:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "cost_budget_scope_invalid",
            "the budget scope must be this workspace, or a project, experiment or member of it",
        )


def _budget(db: Session, budget_id: str) -> CostBudget:
    b = db.get(CostBudget, budget_id)
    if b is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "cost_budget_not_found", "budget not found")
    return b


@router.get("/workspaces/{workspace_id}/costs/budgets")
def list_budgets(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """Budgets with this month's spending, state (ok / warn / exceeded) and whether they block new jobs."""
    _require_admin(user, db, workspace_id)
    _fresh(db, workspace_id)
    rows = db.scalars(
        select(CostBudget).where(CostBudget.workspace_id == workspace_id).order_by(CostBudget.created_at)
    ).all()
    return [bud.budget_status(db, b) for b in rows]


@router.post("/workspaces/{workspace_id}/costs/budgets", status_code=status.HTTP_201_CREATED)
def create_budget(
    workspace_id: str,
    body: BudgetBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_admin(user, db, workspace_id)
    check_budget_quota(db, workspace_id)
    scope_id = workspace_id if body.scope_kind == "workspace" else body.scope_id
    _check_scope(db, workspace_id, body.scope_kind, scope_id)
    currency = body.currency.upper()
    if not _CUR.match(currency):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "cost_currency_invalid",
            "currency must be a three-letter code such as USD or EUR",
        )
    b = CostBudget(
        workspace_id=workspace_id, name=body.name.strip(), scope_kind=body.scope_kind,
        scope_id=scope_id, amount_micro=pricing.to_micro(body.amount), currency=currency,
        warn_pct=body.warn_pct, block_new_jobs=body.block_new_jobs, include_llm=body.include_llm,
        enabled=body.enabled, created_by=user.id,
    )
    db.add(b)
    db.commit()
    bud.evaluate_budgets(db, workspace_id)
    return bud.budget_status(db, b)


@router.patch("/costs/budgets/{budget_id}")
def update_budget(
    budget_id: str,
    body: BudgetPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    b = _budget(db, budget_id)
    _require_admin(user, db, b.workspace_id)
    if body.name is not None:
        b.name = body.name.strip()
    if body.amount is not None:
        b.amount_micro = pricing.to_micro(body.amount)
    for field in ("warn_pct", "block_new_jobs", "include_llm", "enabled"):
        val = getattr(body, field)
        if val is not None:
            setattr(b, field, val)
    db.commit()
    bud.evaluate_budgets(db, b.workspace_id)
    return bud.budget_status(db, b)


@router.delete("/costs/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(
    budget_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    b = _budget(db, budget_id)
    _require_admin(user, db, b.workspace_id)
    db.delete(b)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/workspaces/{workspace_id}/costs/alerts")
def list_alerts(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    """Budget alerts raised (``warn`` and ``exceeded``, once each per budget and month)."""
    _require_admin(user, db, workspace_id)
    rows = db.scalars(
        select(CostBudgetAlert)
        .where(CostBudgetAlert.workspace_id == workspace_id)
        .order_by(CostBudgetAlert.created_at.desc())
        .limit(limit)
    ).all()
    names = {
        b.id: b.name
        for b in db.scalars(select(CostBudget).where(CostBudget.workspace_id == workspace_id))
    }
    return [
        {
            "id": a.id, "budget_id": a.budget_id, "budget": names.get(a.budget_id),
            "period": a.period_key, "level": a.level, "spent": a.spent_micro / 1e6,
            "amount": a.amount_micro / 1e6, "created_at": a.created_at,
        }
        for a in rows
    ]


__all__ = ["router"]
