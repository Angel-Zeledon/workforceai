"""Apply verified Stripe events to workspace plans, idempotently and in order.

Trust rules:

* The plan comes only from the subscription's Stripe Price id, mapped
  through ``Settings.stripe_price_id_pro`` / ``_team``. Plan names in
  metadata or anywhere else in the payload are ignored.
* Event payloads are snapshots and Stripe does not deliver them in order,
  so subscription state is re-fetched from Stripe and the live copy is
  applied. An event older than the last one applied to the workspace
  (``Workspace.billing_event_created``) is skipped.
* A workspace is found by the Stripe customer id the server stored when it
  created the customer, never bound from a webhook. Subscription events only
  act on the workspace's *current* subscription; ``checkout.session.completed``
  is what makes a subscription current.
* Every processed event id is stored in ``billing_events``; a redelivery is
  acknowledged without being applied again.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.billing import payment_mode
from pycaret_server.billing import stripe_gateway as gateway
from pycaret_server.config import get_settings
from pycaret_server.db import BillingEvent, Workspace

_log = logging.getLogger(__name__)

# Subscription states that keep the paid plan (past_due is Stripe's retry
# grace period). Anything else drops the workspace back to ``free``.
_PAID_STATES = frozenset({"active", "trialing", "past_due"})
# States after which the subscription can never become active again.
_ENDED_STATES = frozenset({"canceled", "incomplete_expired"})

_SUBSCRIPTION_EVENTS = frozenset(
    {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
    }
)


def plan_for_price(price_id: str | None) -> str | None:
    """Map a configured Stripe Price id to its plan; unknown ids map to None."""
    if not price_id:
        return None
    s = get_settings()
    mapping = {s.stripe_price_id_pro: "pro", s.stripe_price_id_team: "team"}
    mapping.pop(None, None)
    return mapping.get(price_id)


def _subscription_plan(sub: dict[str, Any]) -> str | None:
    items = ((sub.get("items") or {}).get("data")) or []
    plans = {plan_for_price(((item or {}).get("price") or {}).get("id")) for item in items}
    plans.discard(None)
    # Highest tier wins when a subscription carries several known prices.
    for plan in ("team", "pro"):
        if plan in plans:
            return plan
    return None


def _set_plan(ws: Workspace, plan: str, plan_status: str | None) -> None:
    ws.plan = plan
    ws.plan_status = plan_status
    ws.plan_updated_at = datetime.now(UTC)


def _apply_subscription(db: Session, ws: Workspace, sub_id: str) -> None:
    """Fetch ``sub_id`` from Stripe and apply its current state to ``ws``."""
    sub = gateway.retrieve_subscription(sub_id)
    if str(sub.get("customer") or "") != ws.stripe_customer_id:
        _log.warning("billing: subscription %s belongs to another customer", sub_id)
        return
    sub_status = sub.get("status")
    if sub_status in _ENDED_STATES:
        ws.stripe_subscription_id = None
        _set_plan(ws, "free", sub_status)
        return
    plan = _subscription_plan(sub)
    if plan is None:
        _log.warning("billing: subscription %s has no configured price", sub_id)
        return
    if not payment_mode.may_upgrade(db, ws, "stripe"):
        _log.warning("billing: a test-mode payment does not grant a plan in production")
        _set_plan(ws, "free", None)
        return
    _set_plan(ws, plan if sub_status in _PAID_STATES else "free", sub_status)


def _workspace_for_customer(db: Session, customer_id: Any) -> Workspace | None:
    if not customer_id:
        return None
    return db.scalar(select(Workspace).where(Workspace.stripe_customer_id == str(customer_id)))


def _is_stale(ws: Workspace, created: int | None) -> bool:
    return (
        created is not None
        and ws.billing_event_created is not None
        and (created < ws.billing_event_created)
    )


def _on_checkout_completed(db: Session, obj: dict[str, Any], created: int | None) -> str | None:
    if obj.get("mode") not in (None, "subscription"):
        return None
    ws = _workspace_for_customer(db, obj.get("customer"))
    if ws is None or ws.id != obj.get("client_reference_id"):
        # Only sessions this server created (its customer, its workspace).
        _log.warning("billing: checkout session does not match a workspace customer")
        return ws.id if ws is not None else None
    if _is_stale(ws, created) or not obj.get("subscription"):
        return ws.id
    ws.stripe_subscription_id = str(obj["subscription"])
    _apply_subscription(db, ws, ws.stripe_subscription_id)
    ws.billing_event_created = created if created is not None else ws.billing_event_created
    return ws.id


def _on_subscription(db: Session, obj: dict[str, Any], created: int | None) -> str | None:
    ws = _workspace_for_customer(db, obj.get("customer"))
    if ws is None:
        return None
    sub_id = obj.get("id")
    if not sub_id or sub_id != ws.stripe_subscription_id:
        # Not the current subscription: an old one, or one whose checkout
        # has not completed yet (checkout completion applies it then).
        return ws.id
    if _is_stale(ws, created):
        return ws.id
    _apply_subscription(db, ws, str(sub_id))
    ws.billing_event_created = created if created is not None else ws.billing_event_created
    return ws.id


def apply_event(db: Session, event: dict[str, Any]) -> bool:
    """Apply one verified event. Returns False when it was already processed."""
    event_id = event.get("id")
    event_type = str(event.get("type") or "")
    if not event_id:
        raise ValueError("event has no id")
    if db.scalar(select(BillingEvent).where(BillingEvent.event_id == event_id)) is not None:
        return False
    created = event.get("created")
    created = int(created) if isinstance(created, (int, float)) else None
    obj = ((event.get("data") or {}).get("object")) or {}
    workspace_id: str | None = None
    if event_type == "checkout.session.completed":
        workspace_id = _on_checkout_completed(db, obj, created)
    elif event_type in _SUBSCRIPTION_EVENTS:
        workspace_id = _on_subscription(db, obj, created)
    db.add(BillingEvent(event_id=str(event_id), event_type=event_type, workspace_id=workspace_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        exists = db.scalar(select(BillingEvent).where(BillingEvent.event_id == event_id))
        if exists is not None:
            return False  # a concurrent delivery of the same event committed first
        raise
    _log.info("billing: processed %s %s", event_type, event_id)
    return True
