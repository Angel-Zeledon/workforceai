"""Apply verified Stripe events to workspace plans, idempotently.

Trust rules:

* The plan comes only from the subscription's Stripe Price id, mapped
  through ``Settings.stripe_price_id_pro`` / ``_team``. Plan names in
  metadata or anywhere else in the payload are ignored.
* A workspace is found by the Stripe customer id we stored when creating the
  checkout session; ``checkout.session.completed`` is the only event that
  links a customer, through the ``client_reference_id`` our server set.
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

from pycaret_server.config import get_settings
from pycaret_server.db import BillingEvent, Workspace

_log = logging.getLogger(__name__)

# Subscription states that keep the paid plan (past_due is Stripe's retry
# grace period). Anything else drops the workspace back to ``free``.
_PAID_STATES = frozenset({"active", "trialing", "past_due"})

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


def _on_checkout_completed(db: Session, obj: dict[str, Any]) -> str | None:
    workspace_id = obj.get("client_reference_id")
    customer_id = obj.get("customer")
    if not workspace_id or not customer_id:
        return None
    ws = db.get(Workspace, str(workspace_id))
    if ws is None:
        return None
    if ws.stripe_customer_id and ws.stripe_customer_id != customer_id:
        # The session's customer is not the one we created for this workspace.
        _log.warning("billing: checkout customer mismatch for workspace %s", ws.id)
        return ws.id
    ws.stripe_customer_id = str(customer_id)
    if obj.get("subscription"):
        ws.stripe_subscription_id = str(obj["subscription"])
    return ws.id


def _on_subscription(db: Session, event_type: str, sub: dict[str, Any]) -> str | None:
    customer_id = sub.get("customer")
    if not customer_id:
        return None
    ws = db.scalar(select(Workspace).where(Workspace.stripe_customer_id == str(customer_id)))
    if ws is None:
        return None
    sub_id = sub.get("id")
    sub_status = sub.get("status")
    if event_type == "customer.subscription.deleted":
        if ws.stripe_subscription_id in (None, sub_id):
            ws.stripe_subscription_id = None
            _set_plan(ws, "free", "canceled")
        return ws.id
    plan = _subscription_plan(sub)
    if plan is None:
        _log.warning("billing: subscription %s has no configured price", sub_id)
        return ws.id
    ws.stripe_subscription_id = str(sub_id) if sub_id else ws.stripe_subscription_id
    _set_plan(ws, plan if sub_status in _PAID_STATES else "free", sub_status)
    return ws.id


def apply_event(db: Session, event: dict[str, Any]) -> bool:
    """Apply one verified event. Returns False when it was already processed."""
    event_id = event.get("id")
    event_type = str(event.get("type") or "")
    if not event_id:
        raise ValueError("event has no id")
    if db.scalar(select(BillingEvent).where(BillingEvent.event_id == event_id)) is not None:
        return False
    obj = ((event.get("data") or {}).get("object")) or {}
    workspace_id: str | None = None
    if event_type == "checkout.session.completed":
        workspace_id = _on_checkout_completed(db, obj)
    elif event_type in _SUBSCRIPTION_EVENTS:
        workspace_id = _on_subscription(db, event_type, obj)
    db.add(BillingEvent(event_id=str(event_id), event_type=event_type, workspace_id=workspace_id))
    try:
        db.commit()
    except IntegrityError:
        # A concurrent delivery of the same event committed first.
        db.rollback()
        return False
    _log.info("billing: processed %s %s", event_type, event_id)
    return True
