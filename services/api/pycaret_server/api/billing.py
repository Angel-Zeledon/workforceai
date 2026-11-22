"""Usage & plan, Stripe Checkout / Customer Portal, and the Stripe webhook.

Routes:

  GET  /workspaces/{id}/billing            plan, limits and real usage (members)
  POST /workspaces/{id}/billing/checkout   start an upgrade (owners / admins)
  POST /workspaces/{id}/billing/portal     manage the subscription (owners / admins)
  POST /billing/stripe/webhook             signed Stripe events (no auth)

With billing off (no Stripe secrets) the workspace reports the unlimited
``self_hosted`` plan, ``plans`` is empty and the write routes answer 404.
Stripe keys and webhook secrets are never returned or logged.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing import plans as plan_mod
from pycaret_server.billing import stripe_gateway as gateway
from pycaret_server.billing.webhook import apply_event
from pycaret_server.config import get_settings
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

router = APIRouter(tags=["billing"])

# Workspace roles that may change the plan. Narrower than ADMIN_ROLES on
# purpose: a ``project_admin`` runs projects, not the subscription.
BILLING_ROLES = frozenset({"owner", "admin"})


class UsageItem(BaseModel):
    key: Literal["datasets", "storage", "concurrent_trials", "members"]
    label: str
    current: int
    max: int | None
    unit: Literal["count", "bytes"]


class PlanLimitsRead(BaseModel):
    max_dataset_bytes: int | None
    max_datasets: int | None
    max_concurrent_trials: int | None
    max_storage_bytes: int | None
    max_members: int | None
    gpu: bool


class PlanOption(BaseModel):
    id: Literal["free", "pro", "team"]
    label: str
    price_label: str | None
    limits: PlanLimitsRead
    is_current: bool
    purchasable: bool


class BillingOverview(BaseModel):
    workspace_id: str
    plan: str
    plan_label: str
    plan_status: str | None
    billing_enabled: bool
    can_manage: bool
    has_subscription: bool
    limits: PlanLimitsRead | None
    usage: list[UsageItem]
    artifact_bytes: int
    dataset_bytes: int
    plans: list[PlanOption]


class CheckoutRequest(BaseModel):
    plan: Literal["pro", "team"]


class RedirectResponse(BaseModel):
    url: str


def _can_manage(user, db: Session, workspace_id: str) -> bool:
    if user.is_superuser:
        return True
    m = _require_access(user, db, workspace_id)
    return m is not None and m.role in BILLING_ROLES


def _workspace(db: Session, user, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, ws.id)
    return ws


def _require_billing_manager(db: Session, user, workspace_id: str) -> Workspace:
    ws = _workspace(db, user, workspace_id)
    if not get_settings().billing_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "billing_is_not_enabled_on_this_server",
            "billing is not enabled on this server",
        )
    if not _can_manage(user, db, ws.id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "workspace_owner_or_admin_required",
            "workspace owner or admin required",
        )
    return ws


def _limits_read(plan: str) -> PlanLimitsRead | None:
    limits = plan_mod.limits_for(plan)
    return None if limits is None else PlanLimitsRead(**limits.model_dump())


def _price_label(plan: str) -> str | None:
    s = get_settings()
    return {"pro": s.plan_price_label_pro, "team": s.plan_price_label_team}.get(plan)


def _price_id(plan: str) -> str | None:
    s = get_settings()
    return {"pro": s.stripe_price_id_pro, "team": s.stripe_price_id_team}.get(plan)


def _web_base_url() -> str:
    s = get_settings()
    if s.public_base_url:
        return s.public_base_url
    if s.cors_origins:
        return s.cors_origins[0].rstrip("/")
    raise gateway.BillingUnavailable("set PYCARET_PUBLIC_BASE_URL to enable checkout")


def _billing_page_url(workspace_id: str, query: str = "") -> str:
    return f"{_web_base_url()}/workspaces/{workspace_id}/billing{query}"


@router.get("/workspaces/{workspace_id}/billing", response_model=BillingOverview)
def get_billing(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> BillingOverview:
    """Plan, limits and real usage counts. Any workspace member can read it."""
    ws = _workspace(db, user, workspace_id)
    settings = get_settings()
    plan = plan_mod.effective_plan(ws)
    limits = plan_mod.limits_for(plan)
    usage = plan_mod.workspace_usage(db, ws.id)

    def cap(attr: str) -> int | None:
        return None if limits is None else getattr(limits, attr)

    items = [
        UsageItem(
            key="datasets",
            label="Datasets",
            current=usage.datasets,
            max=cap("max_datasets"),
            unit="count",
        ),
        UsageItem(
            key="storage",
            label="Storage",
            current=usage.storage_bytes,
            max=cap("max_storage_bytes"),
            unit="bytes",
        ),
        UsageItem(
            key="concurrent_trials",
            label="Concurrent trials",
            current=usage.active_trials,
            max=cap("max_concurrent_trials"),
            unit="count",
        ),
        UsageItem(
            key="members",
            label="Members",
            current=usage.members,
            max=cap("max_members"),
            unit="count",
        ),
    ]
    options: list[PlanOption] = []
    if settings.billing_enabled:
        for pid in plan_mod.HOSTED_PLANS:
            options.append(
                PlanOption(
                    id=pid,  # type: ignore[arg-type]
                    label=plan_mod.PLAN_LABELS[pid],
                    price_label=_price_label(pid),
                    limits=_limits_read(pid),  # type: ignore[arg-type]
                    is_current=pid == plan,
                    purchasable=pid in plan_mod.PAID_PLANS and bool(_price_id(pid)),
                )
            )
    return BillingOverview(
        workspace_id=ws.id,
        plan=plan,
        plan_label=plan_mod.PLAN_LABELS.get(plan, plan),
        plan_status=ws.plan_status if settings.billing_enabled else None,
        billing_enabled=settings.billing_enabled,
        can_manage=settings.billing_enabled and _can_manage(user, db, ws.id),
        has_subscription=settings.billing_enabled and bool(ws.stripe_subscription_id),
        limits=_limits_read(plan),
        usage=items,
        artifact_bytes=usage.artifact_bytes,
        dataset_bytes=usage.dataset_bytes,
        plans=options,
    )


def _ensure_customer(db: Session, ws: Workspace) -> str:
    """Create the workspace's Stripe customer once, even under races.

    Concurrent first checkouts send the same idempotency key, so Stripe hands
    both the same customer. The row is then re-read under a lock and only
    filled if still empty, so a customer stored meanwhile always wins.
    """
    customer_id = gateway.create_customer(workspace_id=ws.id, workspace_name=ws.name)
    locked = db.scalar(
        select(Workspace)
        .where(Workspace.id == ws.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    if not locked.stripe_customer_id:
        locked.stripe_customer_id = customer_id
    stored = locked.stripe_customer_id
    db.commit()
    return stored


@router.post("/workspaces/{workspace_id}/billing/checkout", response_model=RedirectResponse)
def start_checkout(
    workspace_id: str,
    payload: CheckoutRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RedirectResponse:
    """Create a Stripe Checkout session for ``pro`` or ``team``.

    The plan only picks which configured Price to sell; the workspace's plan
    changes when Stripe's signed webhook reports the paid subscription.
    """
    ws = _require_billing_manager(db, user, workspace_id)
    if ws.stripe_subscription_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_workspace_already_has_a_subscription_change",
            "this workspace already has a subscription; change it from Manage billing",
        )
    price_id = _price_id(payload.plan)
    if not price_id:
        raise gateway.BillingUnavailable(f"no Stripe price configured for the {payload.plan} plan")
    customer_id = ws.stripe_customer_id or _ensure_customer(db, ws)
    url = gateway.create_checkout_session(
        customer_id=customer_id,
        price_id=price_id,
        workspace_id=ws.id,
        success_url=_billing_page_url(ws.id, "?checkout=success"),
        cancel_url=_billing_page_url(ws.id, "?checkout=cancelled"),
    )
    return RedirectResponse(url=url)


@router.post("/workspaces/{workspace_id}/billing/portal", response_model=RedirectResponse)
def open_portal(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RedirectResponse:
    """Open the Stripe Customer Portal (invoices, payment method, cancel)."""
    ws = _require_billing_manager(db, user, workspace_id)
    if not ws.stripe_customer_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_workspace_has_no_billing_account_yet",
            "this workspace has no billing account yet",
        )
    url = gateway.create_portal_session(
        customer_id=ws.stripe_customer_id, return_url=_billing_page_url(ws.id)
    )
    return RedirectResponse(url=url)


@router.post("/billing/stripe/webhook")
async def stripe_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Receive a Stripe event. Unauthenticated: the signature is the auth."""
    if not get_settings().billing_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "billing_is_not_enabled_on_this_server",
            "billing is not enabled on this server",
        )
    payload = await _read_capped_body(request, get_settings().billing_webhook_max_body_bytes)
    try:
        event = gateway.verify_event(payload, request.headers.get("stripe-signature"))
    except gateway.InvalidSignature as exc:
        _log.warning("billing: rejected webhook delivery (%s)", exc)
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "invalid_signature", "invalid signature"
        ) from exc
    try:
        # Sync DB work and the Stripe re-fetch stay off the event loop.
        applied = await run_in_threadpool(apply_event, db, event)
    except ValueError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    except Exception as exc:
        # 500 makes Stripe retry; a permanent cause (missing subscription,
        # key without Subscriptions read access) would retry for days, so
        # make it visible. Only the event id and error type are logged.
        _log.error(
            "billing: could not apply Stripe event %s (%s)", event.get("id"), type(exc).__name__
        )
        raise
    return {"received": True, "duplicate": not applied}


async def _read_capped_body(request: Request, limit: int) -> bytes:
    """Read the body, refusing anything over ``limit`` bytes with 413."""
    too_large = ApiError(
        413, "body_exceeds_limit_bytes", f"body exceeds {limit} bytes", limit=limit
    )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_large
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise too_large
        chunks.append(chunk)
    return b"".join(chunks)
