"""Cache, routing and cost dashboard of the gateway (``/api/v1``).

  GET    /llm-endpoints/{id}/optimizer            cache + routing settings and cache statistics
  PUT    /llm-endpoints/{id}/cache                turn the answer cache on / change it (managers)
  DELETE /llm-endpoints/{id}/cache                turn it off and drop its entries
  POST   /llm-endpoints/{id}/cache/purge          drop the cached answers, keep the settings
  PUT    /llm-endpoints/{id}/routing              cheap-first routing (managers)
  DELETE /llm-endpoints/{id}/routing              turn it off
  GET    /workspaces/{ws}/llm/costs               spend by day / endpoint / model with the savings of both
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import optimizer
from pycaret_server.llm_endpoints.manage import _day_expr, _enabled, _endpoint
from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmProvider, LlmUsage
from pycaret_server.llm_endpoints.optimizer_limits import cache_cap, cache_entry_count
from pycaret_server.llm_endpoints.optimizer_models import LlmCacheEntry, LlmCacheSetting, LlmRouteSetting
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["llm-optimizer"])


class CacheBody(BaseModel):
    enabled: bool = True
    mode: str = Field(default="exact", description="exact or semantic.")
    ttl_seconds: int = Field(default=3600, ge=60, le=30 * 86400)
    threshold: float = Field(default=0.95, ge=0.8, le=0.999)
    max_entries: int = Field(default=1000, ge=10, le=100_000)
    scope: str = Field(default="endpoint", description="endpoint (shared) or user (private to each caller).")
    max_temperature: float = Field(default=0.3, ge=0, le=2)


class RouteBody(BaseModel):
    enabled: bool = True
    cheap_provider_id: str
    cheap_model: str = Field(min_length=1, max_length=160)
    max_input_tokens: int = Field(default=1500, ge=50, le=200_000)
    simple_only: bool = True
    percent: int = Field(default=100, ge=1, le=100)
    escalate_on: list[str] = Field(default_factory=lambda: ["empty", "refusal"], max_length=2)


def _writer(user: Any, db: Session, e: LlmEndpoint) -> None:
    _enabled()
    require_workspace_writer(user, db, e.workspace_id)


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def _stats(db: Session, endpoint_id: str) -> dict[str, Any]:
    now = datetime.now(UTC)
    rows = db.execute(
        select(func.count(), func.coalesce(func.sum(LlmCacheEntry.hits), 0), func.coalesce(func.sum(LlmCacheEntry.cost_micro * LlmCacheEntry.hits), 0))
        .where(LlmCacheEntry.endpoint_id == endpoint_id, LlmCacheEntry.expires_at > now)
    ).one()  # fmt: skip
    return {"entries": int(rows[0]), "hits": int(rows[1]), "saved_micro": int(rows[2])}


@router.get("/llm-endpoints/{endpoint_id}/optimizer", summary="Cache and routing settings of an endpoint")
def get_optimizer(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    _enabled()
    e = _endpoint(db, endpoint_id)
    _require_access(user, db, e.workspace_id)
    c = db.scalar(select(LlmCacheSetting).where(LlmCacheSetting.endpoint_id == e.id))
    r = db.scalar(select(LlmRouteSetting).where(LlmRouteSetting.endpoint_id == e.id))
    s = get_settings()
    return {
        "cache": optimizer.cache_view(c),
        "routing": optimizer.route_view(r),
        "stats": _stats(db, e.id),
        "limits": {
            "cache_enabled": s.gateway_cache_enabled,
            "max_ttl_seconds": s.gateway_cache_max_ttl_seconds,
            "max_entries": min(s.gateway_cache_max_entries_endpoint, cache_cap(db, e.workspace_id) or s.gateway_cache_max_entries_endpoint),
            "workspace_entries": cache_entry_count(db, e.workspace_id),
            "workspace_cap": cache_cap(db, e.workspace_id),
        },
    }


@router.put("/llm-endpoints/{endpoint_id}/cache", summary="Turn the answer cache on or change it")
def put_cache(endpoint_id: str, body: CacheBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Answers are reused for the same (``exact``) or a very similar (``semantic``) last question with identical
    instructions and options. Requests that contain personal data, tools, a stream or a high temperature are never cached."""
    e = _endpoint(db, endpoint_id)
    _writer(user, db, e)
    s = get_settings()
    if not s.gateway_cache_enabled:
        raise ApiError(status.HTTP_409_CONFLICT, "llm_cache_disabled", "the answer cache is turned off on this server")
    if body.mode not in ("exact", "semantic"):
        raise _bad("llm_cache_invalid", "mode must be exact or semantic", field="mode")
    if body.scope not in ("endpoint", "user"):
        raise _bad("llm_cache_invalid", "scope must be endpoint or user", field="scope")
    row = db.scalar(select(LlmCacheSetting).where(LlmCacheSetting.endpoint_id == e.id))
    if row is None:
        row = LlmCacheSetting(workspace_id=e.workspace_id, endpoint_id=e.id)
        db.add(row)
    changed_shape = row.id is not None and (row.mode, row.scope) != (body.mode, body.scope)
    row.enabled, row.mode, row.scope = body.enabled, body.mode, body.scope
    row.ttl_seconds = min(body.ttl_seconds, s.gateway_cache_max_ttl_seconds)
    row.threshold, row.max_entries, row.max_temperature = body.threshold, min(body.max_entries, s.gateway_cache_max_entries_endpoint), body.max_temperature
    row.updated_by = user.id
    if changed_shape:  # entries keyed for another mode / scope would never match, or match wrongly
        optimizer.purge(db, e.id)
    db.commit()
    return {"cache": optimizer.cache_view(row), "stats": _stats(db, e.id)}


@router.delete("/llm-endpoints/{endpoint_id}/cache", status_code=status.HTTP_204_NO_CONTENT, summary="Turn the answer cache off")
def delete_cache(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    e = _endpoint(db, endpoint_id)
    _writer(user, db, e)
    row = db.scalar(select(LlmCacheSetting).where(LlmCacheSetting.endpoint_id == e.id))
    if row is not None:
        db.delete(row)
    optimizer.purge(db, e.id)


@router.post("/llm-endpoints/{endpoint_id}/cache/purge", summary="Drop the cached answers")
def purge_cache(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    e = _endpoint(db, endpoint_id)
    _writer(user, db, e)
    return {"removed": optimizer.purge(db, e.id)}


@router.put("/llm-endpoints/{endpoint_id}/routing", summary="Cheap-first routing")
def put_routing(endpoint_id: str, body: RouteBody, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Short, simple calls go to the cheaper model first; the endpoint's own model answers when that one errors,
    returns nothing or refuses. A budget needs a price for the cheap model too."""
    e = _endpoint(db, endpoint_id)
    _writer(user, db, e)
    prov = db.get(LlmProvider, body.cheap_provider_id)
    if prov is None or prov.workspace_id != e.workspace_id:
        raise _bad("llm_route_invalid", "the cheap model's provider is not in this workspace", field="cheap_provider_id")
    if not prov.enabled:
        raise _bad("llm_route_invalid", "the cheap model's provider is turned off", field="cheap_provider_id")
    if any(x not in ("empty", "refusal") for x in body.escalate_on):
        raise _bad("llm_route_invalid", "escalate_on can list empty and refusal", field="escalate_on")
    if body.cheap_provider_id == e.primary_provider_id and body.cheap_model == e.primary_model:
        raise _bad("llm_route_invalid", "the cheap model is the endpoint's own model: choose a cheaper one", field="cheap_model")
    if e.monthly_budget_micro is not None:
        from pycaret_server.llm_endpoints.models import LlmPrice
        from pycaret_server.llm_endpoints.prices import price_for
        from pycaret_server.llm_endpoints.providers import PRESETS

        preset = PRESETS.get(prov.kind)
        overrides = {
            r.model: (r.input_per_mtok, r.output_per_mtok) for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == e.workspace_id))
        }
        if price_for(body.cheap_model, overrides, local=bool(preset and preset.local)) is None:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "llm_price_required", "add a price for this model before setting a budget", model=body.cheap_model)
    row = db.scalar(select(LlmRouteSetting).where(LlmRouteSetting.endpoint_id == e.id))
    if row is None:
        row = LlmRouteSetting(workspace_id=e.workspace_id, endpoint_id=e.id, cheap_provider_id=body.cheap_provider_id, cheap_model=body.cheap_model, escalate_on=[])
        db.add(row)
    row.enabled, row.cheap_provider_id, row.cheap_model = body.enabled, body.cheap_provider_id, body.cheap_model.strip()
    row.max_input_tokens, row.simple_only, row.percent = body.max_input_tokens, body.simple_only, body.percent
    row.escalate_on, row.updated_by = list(dict.fromkeys(body.escalate_on)), user.id
    db.commit()
    return {"routing": optimizer.route_view(row)}


@router.delete("/llm-endpoints/{endpoint_id}/routing", status_code=status.HTTP_204_NO_CONTENT, summary="Turn cheap-first routing off")
def delete_routing(endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    e = _endpoint(db, endpoint_id)
    _writer(user, db, e)
    row = db.scalar(select(LlmRouteSetting).where(LlmRouteSetting.endpoint_id == e.id))
    if row is not None:
        db.delete(row)
        db.commit()


@router.get("/workspaces/{workspace_id}/llm/costs", summary="Cost dashboard of the gateway")
def costs(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=90)] = 30,
    endpoint_id: str | None = None,
) -> dict[str, Any]:
    """Spend, tokens, cache hits, routed calls, savings and fallbacks by day, endpoint and model (metadata only)."""
    _enabled()
    _require_access(user, db, workspace_id)
    enforce_limit(request, "llm_ep_costs", user.id, get_settings().llm_ep_usage_per_minute, 60)
    now = datetime.now(UTC)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    cond = [LlmUsage.workspace_id == workspace_id, LlmUsage.created_at >= since, LlmUsage.source == "api"]
    if endpoint_id:
        cond.append(LlmUsage.endpoint_id == endpoint_id)

    def cols() -> list[Any]:
        ok = LlmUsage.status == "ok"
        return [
            func.count().label("calls"),
            func.coalesce(func.sum(LlmUsage.input_tokens), 0).label("tin"),
            func.coalesce(func.sum(LlmUsage.output_tokens), 0).label("tout"),
            func.coalesce(func.sum(LlmUsage.cost_micro), 0).label("cost"),
            func.coalesce(func.sum(case((LlmUsage.cache_hit.is_(True), 1), else_=0)), 0).label("hits"),
            func.coalesce(func.sum(case((LlmUsage.routed.is_(True), 1), else_=0)), 0).label("routed"),
            func.coalesce(func.sum(case((LlmUsage.fallback_used.is_(True), 1), else_=0)), 0).label("fallbacks"),
            func.coalesce(func.sum(LlmUsage.saved_micro), 0).label("saved"),
            func.coalesce(func.sum(case((ok, 0), else_=1)), 0).label("errors"),
        ]

    def row(r: Any) -> dict[str, int]:
        return {
            "calls": int(r.calls), "input_tokens": int(r.tin), "output_tokens": int(r.tout), "cost_micro": int(r.cost),
            "cache_hits": int(r.hits), "routed": int(r.routed), "fallbacks": int(r.fallbacks), "saved_micro": int(r.saved),
            "errors": int(r.errors),
        }  # fmt: skip

    day = _day_expr(db)
    by_day = {str(r.d): row(r) for r in db.execute(select(day.label("d"), *cols()).where(*cond).group_by(day))}
    series = []
    for i in range(days):
        d = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        series.append({"day": d, **by_day.get(d, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_micro": 0, "cache_hits": 0, "routed": 0, "fallbacks": 0, "saved_micro": 0, "errors": 0})})
    by_ep = db.execute(select(LlmUsage.endpoint_name.label("n"), *cols()).where(*cond).group_by(LlmUsage.endpoint_name).order_by(func.sum(LlmUsage.cost_micro).desc()).limit(50)).all()
    by_model = db.execute(select(LlmUsage.model.label("n"), *cols()).where(*cond).group_by(LlmUsage.model).order_by(func.sum(LlmUsage.cost_micro).desc()).limit(50)).all()
    total = db.execute(select(*cols()).where(*cond)).one()
    t = row(total)
    t["spend_without_optimizer_micro"] = t["cost_micro"] + t["saved_micro"]
    t["cache_hit_rate"] = round(t["cache_hits"] / t["calls"], 4) if t["calls"] else 0.0
    t["fallback_rate"] = round(t["fallbacks"] / t["calls"], 4) if t["calls"] else 0.0
    eps = db.execute(
        select(LlmEndpoint.id, LlmEndpoint.name, LlmEndpoint.monthly_budget_micro, LlmEndpoint.spent_micro, LlmEndpoint.reserved_micro).where(LlmEndpoint.workspace_id == workspace_id)
    ).all()
    budgets = [
        {"endpoint_id": r.id, "endpoint": r.name, "budget_micro": int(r.monthly_budget_micro), "spent_micro": int(r.spent_micro), "reserved_micro": int(r.reserved_micro)}
        for r in eps if r.monthly_budget_micro is not None
    ]  # fmt: skip
    return {
        "days": days,
        "totals": t,
        "daily": series,
        "by_endpoint": [{"endpoint": r.n, **row(r)} for r in by_ep],
        "by_model": [{"model": r.n, **row(r)} for r in by_model],
        "budgets": budgets,
    }
