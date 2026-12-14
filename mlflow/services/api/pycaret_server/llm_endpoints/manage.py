"""Management API of LLM endpoints (``/api/v1``): providers, endpoints, prices, usage.

Members read; a workspace writer manages endpoints; only a workspace admin
manages providers (they hold the keys) and the price table. A provider's key
is sealed with the Fernet secrets key and never returned (``has_api_key``).
"""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import effective_plan
from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import upstream
from pycaret_server.llm_endpoints.core import period_now
from pycaret_server.llm_endpoints.models import LlmEndpoint, LlmPrice, LlmProvider, LlmUsage
from pycaret_server.llm_endpoints.prices import (
    DEFAULT_PRICES,
    micro_to_usd,
    price_for,
    usd_to_micro,
)
from pycaret_server.llm_endpoints.providers import PRESETS, validate_base_url
from pycaret_server.ratelimit import client_ip, enforce_limit
from pycaret_server.security.egress import EgressBlockedError, current_policy

router = APIRouter(tags=["llm-endpoints"])

_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")


def _enabled() -> None:
    if not get_settings().llm_endpoints_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_endpoints_disabled",
            "LLM endpoints are not enabled on this server",
        )


def _plan_caps(db: Session, workspace_id: str) -> dict[str, Any] | None:
    """Caps of the hosted free plan, or ``None`` (paid and self-hosted)."""
    ws = db.get(Workspace, workspace_id)
    if ws is None or effective_plan(ws) not in ("evaluation", "free"):
        return None
    s = get_settings()
    return {
        "max_endpoints": s.llm_ep_free_max_endpoints,
        "max_budget_usd": s.llm_ep_free_max_budget_usd,
        "max_output_tokens": s.llm_ep_free_max_output_tokens,
        "max_rate_per_min": s.llm_ep_free_max_rate_per_min,
    }


# ------------------------------------------------------------------ schemas


class ProviderWrite(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=2048)


class ProviderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=2048)
    clear_api_key: bool = False
    enabled: bool | None = None


class ProviderRead(BaseModel):
    id: str
    workspace_id: str
    name: str
    kind: str
    protocol: str
    base_url: str
    has_api_key: bool
    enabled: bool
    local: bool
    created_at: datetime


class ProviderTest(BaseModel):
    provider_id: str | None = None
    kind: str | None = None
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=2048)


class EndpointWrite(BaseModel):
    name: str
    primary_provider_id: str
    primary_model: str = Field(min_length=1, max_length=160)
    fallback_provider_id: str | None = None
    fallback_model: str | None = Field(default=None, max_length=160)
    monthly_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    max_output_tokens: int = Field(default=1024, ge=1)
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100_000)
    enabled: bool = True


class EndpointPatch(BaseModel):
    primary_provider_id: str | None = None
    primary_model: str | None = Field(default=None, min_length=1, max_length=160)
    fallback_provider_id: str | None = None
    fallback_model: str | None = Field(default=None, max_length=160)
    clear_fallback: bool = False
    monthly_budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)
    clear_budget: bool = False
    max_output_tokens: int | None = Field(default=None, ge=1)
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100_000)
    clear_rate_limit: bool = False
    enabled: bool | None = None


class PriceWrite(BaseModel):
    model: str = Field(min_length=1, max_length=160)
    input_per_mtok: float = Field(ge=0, le=100_000)
    output_per_mtok: float = Field(ge=0, le=100_000)


# ------------------------------------------------------------------- config


@router.get("/llm-endpoints/config", summary="LLM endpoints: switches, presets and plan caps")
def config(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """What the screen needs to know first: enabled, private hosts allowed, presets, caps."""
    s = get_settings()
    caps = None
    if workspace_id:
        _require_access(user, db, workspace_id)
        caps = _plan_caps(db, workspace_id)
    policy = current_policy()
    return {
        "enabled": s.llm_endpoints_enabled,
        "allow_private": bool(
            policy.allow_private or policy.allowed_hosts or policy.allowed_networks
        ),
        "plan_caps": caps,
        "max_output_tokens": s.llm_ep_max_output_tokens,
        "presets": [
            {
                "kind": p.kind,
                "label": p.label,
                "protocol": p.protocol,
                "base_url": p.base_url,
                "local": p.local,
                "needs_key": p.needs_key,
            }
            for p in PRESETS.values()
        ],
    }


# ---------------------------------------------------------------- providers


def _provider_read(p: LlmProvider) -> ProviderRead:
    preset = PRESETS.get(p.kind)
    return ProviderRead(
        id=p.id,
        workspace_id=p.workspace_id,
        name=p.name,
        kind=p.kind,
        protocol=p.protocol,
        base_url=p.base_url,
        has_api_key=bool(p.api_key_encrypted),
        enabled=p.enabled,
        local=bool(preset and preset.local),
        created_at=p.created_at,
    )


def _key_reentry() -> None:
    """The stored key is never sent to a new address unless the admin types it again."""
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "llm_provider_key_required",
        "enter the API key again when you change the base URL",
    )


def _check_url(kind: str, url: str) -> str:
    try:
        return validate_base_url(url)
    except EgressBlockedError as exc:
        preset = PRESETS.get(kind)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_base_url_blocked",
            "this address is not allowed from this server",
            local=bool(preset and preset.local),
            detail_en=str(exc),
        ) from exc


def _provider(db: Session, provider_id: str) -> LlmProvider:
    p = db.get(LlmProvider, provider_id)
    if p is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "llm_provider_not_found", "LLM provider not found"
        )
    return p


@router.get("/workspaces/{workspace_id}/llm-providers", response_model=list[ProviderRead])
def list_providers(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[ProviderRead]:
    _enabled()
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(LlmProvider)
        .where(LlmProvider.workspace_id == workspace_id)
        .order_by(LlmProvider.name)
    ).all()
    return [_provider_read(r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/llm-providers",
    response_model=ProviderRead,
    status_code=status.HTTP_201_CREATED,
)
def create_provider(
    workspace_id: str,
    payload: ProviderWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProviderRead:
    _enabled()
    _require_admin(user, db, workspace_id)
    preset = PRESETS.get(payload.kind)
    if preset is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_provider_kind_unknown",
            "unknown provider kind",
            kind=payload.kind[:24],
        )
    url = _check_url(payload.kind, payload.base_url or preset.base_url)
    row = LlmProvider(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        kind=preset.kind,
        protocol=preset.protocol,
        base_url=url,
        api_key_encrypted=encrypt(payload.api_key) if payload.api_key else None,
        created_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_provider_name_taken",
            "a provider with that name already exists",
        ) from exc
    return _provider_read(row)


@router.patch("/llm-providers/{provider_id}", response_model=ProviderRead)
def update_provider(
    provider_id: str,
    payload: ProviderPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProviderRead:
    _enabled()
    row = _provider(db, provider_id)
    _require_admin(user, db, row.workspace_id)
    if payload.name is not None:
        row.name = payload.name.strip()
    if payload.base_url is not None:
        new_url = _check_url(row.kind, payload.base_url)
        if new_url != row.base_url and row.api_key_encrypted and not payload.api_key:
            if not payload.clear_api_key:
                _key_reentry()
        row.base_url = new_url
    if payload.clear_api_key:
        row.api_key_encrypted = None
    elif payload.api_key:
        row.api_key_encrypted = encrypt(payload.api_key)
    if payload.enabled is not None:
        row.enabled = payload.enabled
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_provider_name_taken",
            "a provider with that name already exists",
        ) from exc
    return _provider_read(row)


@router.delete("/llm-providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(
    provider_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    _enabled()
    row = _provider(db, provider_id)
    _require_admin(user, db, row.workspace_id)
    used = db.scalar(
        select(func.count())
        .select_from(LlmEndpoint)
        .where(
            (LlmEndpoint.primary_provider_id == row.id)
            | (LlmEndpoint.fallback_provider_id == row.id)
        )
    )
    if used:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_provider_in_use",
            "an endpoint still uses this provider",
            endpoints=int(used),
        )
    db.delete(row)
    db.commit()


@router.post("/workspaces/{workspace_id}/llm-providers/test")
async def test_provider(
    workspace_id: str,
    payload: ProviderTest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Probe ``GET <base>/models`` and say what to fix. Admin only; saved or unsaved values."""
    from pycaret_server.auth.deps import _require_verified

    _enabled()
    await run_in_threadpool(_require_admin, user, db, workspace_id)
    # A session login does not go through the verified-email check on its own.
    _require_verified(user)
    # The probe dials a caller-chosen host: limit it per user, per client address and per
    # workspace, so a handful of free accounts cannot turn it into a scanner. The limiter is
    # synchronous (Redis when configured), so it runs off the event loop.
    cfg = get_settings()
    await run_in_threadpool(enforce_limit, request, "llm_ep_test", user.id, 20, 300)
    await run_in_threadpool(
        enforce_limit, request, "llm_ep_test_ip", client_ip(request), cfg.llm_ep_test_per_ip, 300
    )
    await run_in_threadpool(
        enforce_limit, request, "llm_ep_test_ws", workspace_id, cfg.llm_ep_test_per_workspace, 300
    )
    kind, url, key, protocol = payload.kind, payload.base_url, payload.api_key, None
    if payload.provider_id:
        # Database and decryption work, off the event loop.
        def _stored() -> tuple[str, str, str, str | None]:
            row = _provider(db, payload.provider_id or "")
            if row.workspace_id != workspace_id:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "llm_provider_not_found", "LLM provider not found"
                )
            stored = decrypt(row.api_key_encrypted) if row.api_key_encrypted else None
            return row.kind, row.base_url, row.protocol, stored

        s_kind, s_url, protocol, s_key = await run_in_threadpool(_stored)
        kind = kind or s_kind
        if url and url != s_url and not key and s_key:
            _key_reentry()  # the stored key never goes to a different address
        url = url or s_url
        key = key or s_key
    preset = PRESETS.get(kind or "")
    if preset is None or not (url or preset.base_url):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_provider_kind_unknown",
            "unknown provider kind",
            kind=(kind or "")[:24],
        )
    clean = _check_url(preset.kind, url or preset.base_url)
    rt = upstream.ProviderRT("test", "test", preset.kind, protocol or preset.protocol, clean, key)
    await run_in_threadpool(db.close)
    client = upstream.make_client()
    try:
        result = await upstream.probe(client, rt)
    finally:
        await client.aclose()
    result["local"] = preset.local
    return result


# ---------------------------------------------------------------- endpoints


def _endpoint_read(db: Session, e: LlmEndpoint) -> dict[str, Any]:
    names = {
        p.id: p.name
        for p in db.scalars(
            select(LlmProvider).where(
                LlmProvider.id.in_(
                    [x for x in (e.primary_provider_id, e.fallback_provider_id) if x]
                )
            )
        )
    }
    cur = e.period_key == period_now()
    spent = e.spent_micro if cur else 0
    reserved = e.reserved_micro if cur else 0
    pct = (
        round(100 * (spent + reserved) / e.monthly_budget_micro, 1)
        if e.monthly_budget_micro
        else None
    )
    return {
        "id": e.id,
        "workspace_id": e.workspace_id,
        "name": e.name,
        "primary_provider_id": e.primary_provider_id,
        "primary_provider_name": names.get(e.primary_provider_id),
        "primary_model": e.primary_model,
        "fallback_provider_id": e.fallback_provider_id,
        "fallback_provider_name": names.get(e.fallback_provider_id or ""),
        "fallback_model": e.fallback_model,
        "monthly_budget_usd": micro_to_usd(e.monthly_budget_micro)
        if e.monthly_budget_micro is not None
        else None,
        "max_output_tokens": e.max_output_tokens,
        "rate_limit_per_min": e.rate_limit_per_min,
        "enabled": e.enabled,
        "spent_usd": micro_to_usd(spent),
        "reserved_usd": micro_to_usd(reserved),
        "budget_used_pct": pct,
        "created_at": e.created_at,
    }


def _endpoint(db: Session, endpoint_id: str) -> LlmEndpoint:
    e = db.get(LlmEndpoint, endpoint_id)
    if e is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "llm_endpoint_not_found", "LLM endpoint not found"
        )
    return e


def _validate_endpoint(db: Session, e: LlmEndpoint) -> None:
    """Providers belong to the workspace; budget needs prices; free-plan caps."""
    s = get_settings()
    pairs = [(e.primary_provider_id, e.primary_model)]
    if bool(e.fallback_provider_id) != bool(e.fallback_model):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_fallback_incomplete",
            "a fallback needs both a provider and a model",
        )
    if e.fallback_provider_id and e.fallback_model:
        pairs.append((e.fallback_provider_id, e.fallback_model))
    overrides = {
        r.model: (r.input_per_mtok, r.output_per_mtok)
        for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == e.workspace_id))
    }
    for pid, model in pairs:
        prov = db.get(LlmProvider, pid)
        if prov is None or prov.workspace_id != e.workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "llm_provider_not_found", "LLM provider not found"
            )
        preset = PRESETS.get(prov.kind)
        if (
            e.monthly_budget_micro is not None
            and price_for(model, overrides, local=bool(preset and preset.local)) is None
        ):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "llm_price_required",
                "add a price for this model before setting a budget",
                model=model,
            )
    if e.max_output_tokens > s.llm_ep_max_output_tokens:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_plan_cap",
            "this value is above the allowed maximum",
            field="max_output_tokens",
            max=s.llm_ep_max_output_tokens,
        )
    caps = _plan_caps(db, e.workspace_id)
    if caps is None:
        return
    over: tuple[str, float] | None = None
    if e.max_output_tokens > caps["max_output_tokens"]:
        over = ("max_output_tokens", caps["max_output_tokens"])
    elif (
        e.monthly_budget_micro is None
        or micro_to_usd(e.monthly_budget_micro) > caps["max_budget_usd"]
    ):
        over = ("monthly_budget_usd", caps["max_budget_usd"])
    elif e.rate_limit_per_min is None or e.rate_limit_per_min > caps["max_rate_per_min"]:
        over = ("rate_limit_per_min", caps["max_rate_per_min"])
    if over:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "llm_plan_cap",
            "this value is above the allowed maximum",
            field=over[0],
            max=over[1],
        )


@router.get("/workspaces/{workspace_id}/llm-endpoints")
def list_endpoints(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    _enabled()
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(LlmEndpoint)
        .where(LlmEndpoint.workspace_id == workspace_id)
        .order_by(LlmEndpoint.name)
    ).all()
    return [_endpoint_read(db, r) for r in rows]


@router.post("/workspaces/{workspace_id}/llm-endpoints", status_code=status.HTTP_201_CREATED)
def create_endpoint(
    workspace_id: str,
    payload: EndpointWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _enabled()
    require_workspace_writer(user, db, workspace_id)
    name = payload.name.strip().lower()
    if not _NAME.match(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_endpoint_name_invalid",
            "use lowercase letters, digits, '.', '_' or '-' (max 63 characters)",
        )
    caps = _plan_caps(db, workspace_id)
    if caps is not None:
        count = db.scalar(
            select(func.count())
            .select_from(LlmEndpoint)
            .where(LlmEndpoint.workspace_id == workspace_id)
        )
        if int(count or 0) >= caps["max_endpoints"]:
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "llm_plan_cap",
                "this value is above the allowed maximum",
                field="endpoints",
                max=caps["max_endpoints"],
            )
    e = LlmEndpoint(
        workspace_id=workspace_id,
        name=name,
        primary_provider_id=payload.primary_provider_id,
        primary_model=payload.primary_model.strip(),
        fallback_provider_id=payload.fallback_provider_id or None,
        fallback_model=(payload.fallback_model or "").strip() or None,
        monthly_budget_micro=usd_to_micro(payload.monthly_budget_usd)
        if payload.monthly_budget_usd
        else None,
        max_output_tokens=payload.max_output_tokens,
        rate_limit_per_min=payload.rate_limit_per_min,
        enabled=payload.enabled,
        period_key=period_now(),
        created_by=user.id,
    )
    _validate_endpoint(db, e)
    db.add(e)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "llm_endpoint_name_taken",
            "an endpoint with that name already exists",
        ) from exc
    return _endpoint_read(db, e)


@router.get("/llm-endpoints/{endpoint_id}")
def get_endpoint(
    endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _enabled()
    e = _endpoint(db, endpoint_id)
    _require_access(user, db, e.workspace_id)
    return _endpoint_read(db, e)


@router.patch("/llm-endpoints/{endpoint_id}")
def update_endpoint(
    endpoint_id: str,
    payload: EndpointPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _enabled()
    e = _endpoint(db, endpoint_id)
    require_workspace_writer(user, db, e.workspace_id)
    if payload.primary_provider_id is not None:
        e.primary_provider_id = payload.primary_provider_id
    if payload.primary_model is not None:
        e.primary_model = payload.primary_model.strip()
    if payload.clear_fallback:
        e.fallback_provider_id, e.fallback_model = None, None
    else:
        if payload.fallback_provider_id is not None:
            e.fallback_provider_id = payload.fallback_provider_id or None
        if payload.fallback_model is not None:
            e.fallback_model = payload.fallback_model.strip() or None
    if payload.clear_budget:
        e.monthly_budget_micro = None
    elif payload.monthly_budget_usd is not None:
        e.monthly_budget_micro = usd_to_micro(payload.monthly_budget_usd)
    if payload.max_output_tokens is not None:
        e.max_output_tokens = payload.max_output_tokens
    if payload.clear_rate_limit:
        e.rate_limit_per_min = None
    elif payload.rate_limit_per_min is not None:
        e.rate_limit_per_min = payload.rate_limit_per_min
    if payload.enabled is not None:
        e.enabled = payload.enabled
    _validate_endpoint(db, e)
    db.commit()
    return _endpoint_read(db, e)


@router.delete("/llm-endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_endpoint(
    endpoint_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    _enabled()
    # Note: a writer can delete and recreate an endpoint, which restarts its budget counter;
    # the monthly budget limits honest writers, it is not a defence against a malicious one.
    e = _endpoint(db, endpoint_id)
    require_workspace_writer(user, db, e.workspace_id)
    db.delete(e)
    db.commit()


# -------------------------------------------------------------------- usage


def _day_expr(db: Session) -> Any:
    """``YYYY-MM-DD`` (UTC) of ``created_at`` in SQL, per dialect."""
    name = db.get_bind().dialect.name
    if name == "postgresql":
        return func.to_char(func.timezone("UTC", LlmUsage.created_at), "YYYY-MM-DD")
    if name == "sqlite":
        return func.strftime("%Y-%m-%d", LlmUsage.created_at)
    return func.date_format(LlmUsage.created_at, "%Y-%m-%d")


def _usage_row(u: LlmUsage) -> dict[str, Any]:
    return {
        "id": u.id,
        "created_at": u.created_at,
        "endpoint_name": u.endpoint_name,
        "request_id": u.request_id,
        "model": u.model,
        "kind": u.kind,
        "stream": u.stream,
        "status": u.status,
        "http_status": u.http_status,
        "error_code": u.error_code,
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "estimated": u.estimated,
        "cost_usd": micro_to_usd(u.cost_micro),
        "latency_ms": u.latency_ms,
        "fallback_used": u.fallback_used,
    }


@router.get("/workspaces/{workspace_id}/llm-usage")
def list_usage(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    endpoint_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[dict[str, Any]]:
    """Call metadata, newest first (no prompts or responses are stored)."""
    _enabled()
    _require_access(user, db, workspace_id)
    q = select(LlmUsage).where(LlmUsage.workspace_id == workspace_id)
    if endpoint_id:
        q = q.where(LlmUsage.endpoint_id == endpoint_id)
    rows = db.scalars(q.order_by(LlmUsage.created_at.desc()).limit(limit).offset(offset)).all()
    return [_usage_row(r) for r in rows]


#: Percentiles come from the newest rows only, never the whole window.
PCT_WINDOW_ROWS = 20_000
_PCT_TTL = 60.0
_PCT_CACHE: dict[tuple[str, int], tuple[float, tuple[int | None, int | None]]] = {}


def _latency_percentiles(
    db: Session, endpoint_id: str, days: int, cond: tuple[Any, ...]
) -> tuple[int | None, int | None]:
    """p50 / p95 of ok calls: one bounded query (newest rows), cached for a minute."""
    now = time.monotonic()
    hit = _PCT_CACHE.get((endpoint_id, days))
    if hit and now - hit[0] < _PCT_TTL:
        return hit[1]
    rows = sorted(
        int(v or 0)
        for v in db.scalars(
            select(LlmUsage.latency_ms)
            .where(*cond, LlmUsage.status == "ok")
            .order_by(LlmUsage.created_at.desc())
            .limit(PCT_WINDOW_ROWS)
        )
    )
    out: tuple[int | None, int | None] = (None, None)
    if rows:
        n = len(rows)
        out = (rows[min(int(n * 0.5), n - 1)], rows[min(int(n * 0.95), n - 1)])
    if len(_PCT_CACHE) > 512:
        _PCT_CACHE.clear()
    _PCT_CACHE[(endpoint_id, days)] = (now, out)
    return out


@router.get("/llm-endpoints/{endpoint_id}/usage")
def endpoint_usage(
    endpoint_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> dict[str, Any]:
    """Daily calls, tokens, cost and errors for the chart, plus totals."""
    _enabled()
    e = _endpoint(db, endpoint_id)
    _require_access(user, db, e.workspace_id)
    # Every member can read this and it scans a window: cap how often.
    enforce_limit(request, "llm_ep_usage", user.id, get_settings().llm_ep_usage_per_minute, 60)
    now = datetime.now(UTC)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    day = _day_expr(db)
    cond = (LlmUsage.endpoint_id == e.id, LlmUsage.created_at >= since)
    # Aggregated by the database: never one row per call in memory.
    agg = db.execute(
        select(
            day.label("d"),
            func.count().label("calls"),
            func.coalesce(func.sum(LlmUsage.input_tokens), 0).label("tin"),
            func.coalesce(func.sum(LlmUsage.output_tokens), 0).label("tout"),
            func.coalesce(func.sum(LlmUsage.cost_micro), 0).label("cost"),
            func.coalesce(
                func.sum(case((LlmUsage.status.in_(("ok", "cancelled")), 0), else_=1)), 0
            ).label("errors"),
        )
        .where(*cond)
        .group_by(day)
    ).all()
    daily: dict[str, dict[str, Any]] = {}
    for i in range(days):
        d = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        daily[d] = {
            "day": d,
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_micro": 0,
            "errors": 0,
        }
    totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_micro": 0, "errors": 0}
    for r in agg:
        slot = daily.get(str(r.d))
        if slot is None:
            continue
        slot.update(
            calls=int(r.calls),
            input_tokens=int(r.tin),
            output_tokens=int(r.tout),
            cost_micro=int(r.cost),
            errors=int(r.errors),
        )
        totals["calls"] += int(r.calls)
        totals["input_tokens"] += int(r.tin)
        totals["output_tokens"] += int(r.tout)
        totals["cost_micro"] += int(r.cost)
        totals["errors"] += int(r.errors)
    series = [
        {
            **{k: v for k, v in s.items() if k != "cost_micro"},
            "cost_usd": micro_to_usd(s["cost_micro"]),
        }
        for s in daily.values()
    ]
    p50, p95 = _latency_percentiles(db, e.id, days, cond)

    return {
        "days": days,
        "daily": series,
        "totals": {
            "calls": totals["calls"],
            "input_tokens": totals["input_tokens"],
            "output_tokens": totals["output_tokens"],
            "cost_usd": micro_to_usd(totals["cost_micro"]),
            "errors": totals["errors"],
            "p50_latency_ms": p50,
            "p95_latency_ms": p95,
        },
        "endpoint": _endpoint_read(db, e),
    }


# ------------------------------------------------------------------- prices


@router.get("/workspaces/{workspace_id}/llm-prices")
def list_prices(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """Built-in indicative prices overlaid with this workspace's own (USD per 1M tokens)."""
    _enabled()
    _require_access(user, db, workspace_id)
    out: dict[str, dict[str, Any]] = {
        m: {"model": m, "input_per_mtok": p[0], "output_per_mtok": p[1], "source": "default"}
        for m, p in DEFAULT_PRICES.items()
    }
    for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == workspace_id)):
        out[r.model] = {
            "model": r.model,
            "input_per_mtok": r.input_per_mtok,
            "output_per_mtok": r.output_per_mtok,
            "source": "custom",
        }
    return sorted(out.values(), key=lambda x: x["model"])


@router.put("/workspaces/{workspace_id}/llm-prices")
def put_price(
    workspace_id: str,
    payload: PriceWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _enabled()
    _require_admin(user, db, workspace_id)
    row = db.scalar(
        select(LlmPrice).where(
            LlmPrice.workspace_id == workspace_id, LlmPrice.model == payload.model.strip()
        )
    )
    if row is None:
        row = LlmPrice(
            workspace_id=workspace_id,
            model=payload.model.strip(),
            input_per_mtok=0,
            output_per_mtok=0,
        )
        db.add(row)
    row.input_per_mtok = payload.input_per_mtok
    row.output_per_mtok = payload.output_per_mtok
    db.commit()
    return {
        "model": row.model,
        "input_per_mtok": row.input_per_mtok,
        "output_per_mtok": row.output_per_mtok,
        "source": "custom",
    }


@router.delete("/workspaces/{workspace_id}/llm-prices", status_code=status.HTTP_204_NO_CONTENT)
def delete_price(
    workspace_id: str,
    model: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    _enabled()
    _require_admin(user, db, workspace_id)
    row = db.scalar(
        select(LlmPrice).where(LlmPrice.workspace_id == workspace_id, LlmPrice.model == model)
    )
    if row is None:
        return
    # A budget is enforced with the price of the model: without one every call costs 0.
    # Refuse while a budgeted endpoint still uses the model and nothing else would price it.
    remaining = {
        r.model: (r.input_per_mtok, r.output_per_mtok)
        for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == workspace_id))
        if r.id != row.id
    }
    for e in db.scalars(
        select(LlmEndpoint).where(
            LlmEndpoint.workspace_id == workspace_id, LlmEndpoint.monthly_budget_micro.is_not(None)
        )
    ):
        for pid, used in (
            (e.primary_provider_id, e.primary_model),
            (e.fallback_provider_id, e.fallback_model),
        ):
            if not pid or used != model:
                continue
            prov = db.get(LlmProvider, pid)
            preset = PRESETS.get(prov.kind) if prov is not None else None
            if price_for(used, remaining, local=bool(preset and preset.local)) is None:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "llm_price_in_use",
                    "a budgeted endpoint uses this price: remove its budget first",
                    model=model,
                    endpoint=e.name,
                )
    db.delete(row)
    db.commit()
