"""Apply ONVO subscription state to workspace plans, idempotently and in order.

Trust rules (ported from StockAI's ONVO integration):

* ONVO webhooks carry only a static shared secret (``X-Webhook-Secret``), no
  signature over the body and no timestamp. So an ONVO event is never more
  than a hint of WHICH subscription to read: :func:`sync_subscription` reads
  it from ONVO's API with the secret key and applies THAT.
* The plan comes only from the subscription's ONVO price id, mapped through
  ``Settings.onvo_price_id_pro`` / ``_team``; a subscription to any other
  price (the ONVO account may sell other things) is ignored.
* A workspace only ever acts on the subscription it opened itself
  (``Workspace.onvo_subscription_id``) for the customer this server created
  (``Workspace.onvo_customer_id``); nothing is bound from a payload.
* States are ordered by ONVO's ``updatedAt``: an older read is skipped.
* Each delivery is recorded in ``billing_events`` (redeliveries are no-ops),
  and each paid period in ``billing_payments`` (unique ``provider_ref``), so
  the payer's return, a webhook and the periodic sync record — and email —
  a payment once.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.billing import onvo_api, payment_mode
from pycaret_server.billing.plans import PAID_PLANS, PLAN_LABELS
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AuditLog,
    BillingEvent,
    BillingPayment,
    User,
    Workspace,
    WorkspaceMember,
)

_log = logging.getLogger(__name__)

PROVIDER = "onvo"
# States that keep the paid plan (past_due: ONVO is retrying the renewal).
PAID_STATES = frozenset({"active", "trialing", "past_due"})
# A paid state, or one ONVO may still turn into one: a second checkout is
# refused while the workspace's subscription is in one of these.
LIVE_STATES = PAID_STATES | frozenset({"unpaid"})
# Webhook types that name a subscription or customer worth re-reading.
EVENTS = frozenset(
    {
        "subscription.renewal.succeeded",
        "subscription.renewal.failed",
        "payment-intent.succeeded",
        "payment-intent.failed",
    }
)
# A pending (``incomplete``) subscription is reused by a second click within
# this window instead of opening another one.
PENDING_REUSE = timedelta(minutes=30)
# Pending subscriptions older than this are no longer re-read by the sweep.
PENDING_SWEEP_MAX_AGE = timedelta(days=2)


class InvalidWebhook(Exception):
    """Wrong / missing shared secret or a body that is not an ONVO event."""


def plan_for_price(price_id: str | None) -> str | None:
    """Map a configured ONVO price id to its plan; unknown ids map to None."""
    if not price_id:
        return None
    s = get_settings()
    mapping = {s.onvo_price_id_pro: "pro", s.onvo_price_id_team: "team"}
    mapping.pop(None, None)
    mapping.pop("", None)
    return mapping.get(price_id)


def price_for_plan(plan: str) -> str | None:
    s = get_settings()
    value = {"pro": s.onvo_price_id_pro, "team": s.onvo_price_id_team}.get(plan)
    return (value or "").strip() or None


def has_live_subscription(ws: Workspace) -> bool:
    return bool(ws.onvo_subscription_id) and ws.onvo_subscription_status in LIVE_STATES


def aware(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; every stored one is UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# ----------------------------------------------------------------- side effects


def _audit(db: Session, ws: Workspace, action: str, trigger: str, payload: dict) -> None:
    """An audit row for a change no HTTP request of a person made directly."""
    db.add(
        AuditLog(
            workspace_id=ws.id,
            user_id=None,
            action=action,
            method="SYSTEM",
            path=f"billing/onvo/{trigger}"[:512],
            target_type="workspace",
            target_id=ws.id,
            status_code=200,
            payload=payload,
        )
    )


def _billing_recipients(db: Session, workspace_id: str) -> list[str]:
    rows = db.scalars(
        select(User.email)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.role.in_(("owner", "admin")),
        )
    ).all()
    return sorted({e for e in rows if e})


def format_amount(amount_minor: int | None, currency: str | None) -> str | None:
    if amount_minor is None or not currency:
        return None
    return f"{amount_minor / 100:,.2f} {currency}"


def payment_email(ws_name: str, payment: BillingPayment, link: str) -> tuple[str, str, str]:
    """``(subject, text, html)`` of the payment receipt email."""
    plan = PLAN_LABELS.get(payment.plan, payment.plan)
    subject = f"Payment received: {ws_name} is on the {plan} plan"
    lines = [f"We received the payment for the {plan} plan of the workspace {ws_name}."]
    amount = format_amount(payment.amount_minor, payment.currency)
    if amount:
        lines.append(f"Amount: {amount} (charged by ONVO Pay).")
    if payment.period_end:
        lines.append(f"Paid through {aware(payment.period_end).date().isoformat()}.")
    lines.append("Every payment is listed under Settings > Usage & plan.")
    text, page = mailer.notification_message(
        heading="Payment received", lines=lines, link=link, link_label="Open Usage & plan"
    )
    return subject, text, page


def _send_payment_email(db: Session, ws: Workspace, payment: BillingPayment) -> None:
    if not mailer.email_enabled():
        return
    link = f"{mailer.web_base_url()}/workspaces/{ws.id}/billing"
    subject, text, page = payment_email(ws.name, payment, link)
    for to in _billing_recipients(db, ws.id):
        mailer.send_async(to, subject, text, page)


# ----------------------------------------------------------------- the sync


@dataclass
class _Applied:
    outcome: str
    payment: BillingPayment | None = None


def _amount_for(fresh: dict[str, Any]) -> tuple[int | None, str | None]:
    if fresh.get("amount_minor") is not None:
        return fresh["amount_minor"], fresh.get("currency")
    try:
        price = onvo_api.get_price(fresh["price_id"])
    except onvo_api.OnvoError:
        return None, None
    unit = price.get("unitAmount")
    currency = price.get("currency")
    if not isinstance(unit, int) or isinstance(unit, bool):
        return None, None
    return unit, (str(currency).upper()[:8] if currency else None)


def _apply(db: Session, ws: Workspace, fresh: dict[str, Any], plan: str, trigger: str) -> _Applied:
    status = fresh["status"]
    before = (ws.plan, ws.plan_status, ws.onvo_subscription_status)
    ws.onvo_subscription_status = status
    ws.onvo_period_end = fresh["current_period_end"]
    ws.onvo_cancel_at_period_end = fresh["cancel_at_period_end"]
    if fresh["updated_at"] is not None:
        ws.onvo_subscription_updated_at = fresh["updated_at"]

    new_plan: str | None = None
    if status in PAID_STATES:
        new_plan = plan
    elif status != "incomplete" and not ws.stripe_subscription_id:
        # Ended, unpaid or unknown: back to free. ``incomplete`` (frame open,
        # nothing charged yet) never changes the plan.
        new_plan = "free"
    if new_plan is not None and (ws.plan, ws.plan_status) != (new_plan, status):
        ws.plan = new_plan
        ws.plan_status = status
        ws.plan_updated_at = datetime.now(UTC)
        _audit(
            db,
            ws,
            "billing.plan_changed",
            trigger,
            {"provider": PROVIDER, "from": before[0], "to": new_plan, "status": status},
        )

    payment: BillingPayment | None = None
    period_end = fresh["current_period_end"]
    if status == "active" and period_end is not None:
        ref = f"onvo:{fresh['id']}:{period_end.isoformat()}"
        exists = db.scalar(select(BillingPayment.id).where(BillingPayment.provider_ref == ref))
        if exists is None:
            amount, currency = _amount_for(fresh)
            payment = BillingPayment(
                workspace_id=ws.id,
                provider=PROVIDER,
                provider_ref=ref,
                subscription_id=fresh["id"],
                plan=plan,
                status="paid",
                amount_minor=amount,
                currency=currency,
                paid_at=datetime.now(UTC),
                period_end=period_end,
            )
            db.add(payment)
            _audit(
                db,
                ws,
                "billing.payment_received",
                trigger,
                {
                    "provider": PROVIDER,
                    "plan": plan,
                    "amount_minor": amount,
                    "currency": currency,
                    "period_end": period_end.isoformat(),
                },
            )
    after = (ws.plan, ws.plan_status, ws.onvo_subscription_status)
    changed = after != before or payment is not None
    return _Applied("applied" if changed else "unchanged", payment)


def _drop_test_plan(db: Session, ws: Workspace, trigger: str) -> None:
    """Take back a plan a test payment gave a workspace that may not have one.

    ``onvo_subscription_status`` says the plan came from this subscription;
    it becomes ``test_mode`` so the subscription is neither swept nor shown
    as live again.
    """
    if ws.onvo_subscription_status not in LIVE_STATES:
        return
    before = ws.plan
    if not ws.stripe_subscription_id and ws.plan in PAID_PLANS:
        ws.plan = "free"
        ws.plan_status = None
        ws.plan_updated_at = datetime.now(UTC)
        _audit(
            db,
            ws,
            "billing.plan_changed",
            trigger,
            {"provider": PROVIDER, "from": before, "to": "free", "status": "test_mode"},
        )
    ws.onvo_subscription_status = "test_mode"
    ws.onvo_cancel_at_period_end = False
    ws.onvo_period_end = None
    db.commit()
    _log.warning("billing: a test-mode payment does not grant a plan in production")


def sync_subscription(db: Session, ws: Workspace, subscription_id: str, trigger: str) -> str:
    """Read one ONVO subscription from ONVO and apply what it says to ``ws``.

    Returns the outcome (``applied`` / ``unchanged`` / ``stale`` /
    ``duplicate`` / ``ignored_*``). A test-mode payment in production is
    ``ignored_test_mode`` outside superusers' workspaces. Raises :class:`onvo_api.OnvoError` when
    ONVO cannot be read, so a webhook answers 5xx and ONVO retries.
    """
    if not onvo_api.valid_id(subscription_id) or subscription_id != ws.onvo_subscription_id:
        return "ignored_not_current"
    if not payment_mode.may_upgrade(db, ws, PROVIDER):
        _drop_test_plan(db, ws, trigger)
        return "ignored_test_mode"
    fresh = onvo_api.normalize_subscription(onvo_api.get_subscription(subscription_id))
    if fresh["id"] != subscription_id:
        return "ignored_not_current"
    if not ws.onvo_customer_id or fresh["customer_id"] != ws.onvo_customer_id:
        _log.warning("billing: onvo subscription does not belong to the workspace customer")
        return "ignored_foreign_customer"
    plan = plan_for_price(fresh["price_id"])
    if plan is None:
        _log.warning("billing: onvo subscription has no configured price")
        return "ignored_foreign_price"
    last = aware(ws.onvo_subscription_updated_at)
    if fresh["updated_at"] is not None and last is not None and fresh["updated_at"] < last:
        return "stale"
    workspace_id = ws.id
    result = _apply(db, ws, fresh, plan, trigger)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent sync of the same state recorded the payment first.
        db.rollback()
        return "duplicate"
    if result.payment is not None:
        ws = db.get(Workspace, workspace_id) or ws
        _send_payment_email(db, ws, result.payment)
    _log.info("billing: onvo %s -> %s (%s)", trigger, result.outcome, fresh["status"])
    return result.outcome


# ----------------------------------------------------------------- webhook


def verify_secret(header: str | None) -> None:
    """Constant-time check of ``X-Webhook-Secret`` against our secret."""
    secret = get_settings().onvo_webhook_secret
    expected = secret.get_secret_value().strip() if secret else ""
    if not expected:
        raise InvalidWebhook("webhook secret not configured")
    if not header or not hmac.compare_digest(
        header.strip().encode("utf-8"), expected.encode("utf-8")
    ):
        raise InvalidWebhook("invalid webhook secret")


def _event_id(event_type: str, data: dict[str, Any], body: bytes) -> str:
    """ONVO events carry no id of their own: the object's id, else the body hash."""
    obj_id = data.get("id")
    if isinstance(obj_id, str) and obj_id:
        return f"onvo:{event_type}:{obj_id}"[:255]
    return f"onvo:{event_type}:sha256:{hashlib.sha256(body).hexdigest()[:40]}"


def _workspace_for(db: Session, data: dict[str, Any]) -> Workspace | None:
    sub_id = data.get("subscriptionId")
    customer = data.get("customerId") or ((data.get("customer") or {}).get("id"))
    clauses = []
    if onvo_api.valid_id(sub_id):
        clauses.append(Workspace.onvo_subscription_id == sub_id)
    if onvo_api.valid_id(customer):
        clauses.append(Workspace.onvo_customer_id == customer)
    if not clauses:
        return None
    return db.scalars(select(Workspace).where(or_(*clauses))).first()


def handle_webhook(db: Session, body: bytes) -> tuple[bool, str]:
    """Apply one delivery whose shared secret was verified.

    Returns ``(processed, outcome)``; ``processed`` is False for a redelivery.
    """
    try:
        event = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InvalidWebhook("malformed payload") from exc
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise InvalidWebhook("malformed payload")
    event_type = event["type"][:100]
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    event_id = _event_id(event_type, data, body)
    if db.scalar(select(BillingEvent).where(BillingEvent.event_id == event_id)) is not None:
        return False, "duplicate"

    ws: Workspace | None = None
    if event_type not in EVENTS:
        outcome = "ignored_unhandled_type"
    else:
        ws = _workspace_for(db, data)
        if ws is None or not ws.onvo_subscription_id:
            outcome = "ignored_no_workspace"
        else:
            outcome = sync_subscription(db, ws, ws.onvo_subscription_id, event_type)
    db.add(
        BillingEvent(
            event_id=event_id,
            event_type=f"onvo:{event_type}"[:128],
            workspace_id=ws.id if ws is not None else None,
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False, "duplicate"
    return True, outcome


# ----------------------------------------------------------------- sweep


def sweep() -> int:
    """Re-read every ONVO subscription whose state can still change.

    Covers renewals, failed charges and cancellations made from ONVO's
    dashboard even when no webhook arrives. Returns how many changed; one
    unreadable subscription never stops the others.
    """
    if not get_settings().onvo_enabled:
        return 0
    from pycaret_server.db import session as sess_mod

    changed = 0
    cutoff = datetime.now(UTC) - PENDING_SWEEP_MAX_AGE
    with sess_mod.session_factory() as db:
        ids = db.scalars(
            select(Workspace.id).where(
                Workspace.onvo_subscription_id.is_not(None),
                or_(
                    Workspace.onvo_subscription_status.in_(tuple(LIVE_STATES)),
                    (Workspace.onvo_subscription_status == "incomplete")
                    & (Workspace.onvo_checkout_created_at >= cutoff),
                ),
            )
        ).all()
        for ws_id in ids:
            ws = db.get(Workspace, ws_id)
            if ws is None or not ws.onvo_subscription_id:
                continue
            try:
                if sync_subscription(db, ws, ws.onvo_subscription_id, "sweep") == "applied":
                    changed += 1
            except Exception as exc:  # noqa: BLE001 - one subscription must not stop the sweep
                db.rollback()
                _log.warning(
                    "billing: onvo sweep could not sync a workspace (%s)", type(exc).__name__
                )
    return changed
