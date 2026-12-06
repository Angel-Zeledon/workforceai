"""Who a scheduled prediction may be mailed to.

Only people of the workspace, with a deliverable address that is verified (or
whose install does not enforce verification: accounts there are created by
admins). Never an arbitrary typed address: the feature cannot become a mail
relay. Re-checked at send time, so a member who left stops receiving.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import email_verification
from pycaret_server.config import get_settings
from pycaret_server.db import User, WorkspaceMember
from pycaret_server.errors import ApiError


def address_ok(user: User) -> bool:
    if not user.is_active or not user.email:
        return False
    if user.email.strip().lower().endswith((".invalid", "@invalid")):
        return False
    return user.email_verified_at is not None or not email_verification.verification_required()


def eligible(db: Session, workspace_id: str) -> list[User]:
    rows = db.scalars(
        select(User)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(User.email)
    ).all()
    return [u for u in rows if address_ok(u)]


def resolve(db: Session, workspace_id: str, user_ids: list[str]) -> list[User]:
    """The eligible users among ``user_ids`` (silently dropping the others)."""
    ok = {u.id: u for u in eligible(db, workspace_id)}
    return [ok[i] for i in user_ids if i in ok]


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def normalise_delivery(db: Session, workspace_id: str, delivery: Any) -> dict[str, Any]:
    """Validate the ``delivery`` block; 422 on a recipient that may not get mail."""
    if delivery is None:
        delivery = {}
    if not isinstance(delivery, dict):
        raise _bad("pred_delivery_invalid", "delivery must be an object")
    email = delivery.get("email") or {}
    if not isinstance(email, dict):
        raise _bad("pred_delivery_invalid", "delivery.email must be an object")
    ids = email.get("user_ids") or []
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise _bad("pred_delivery_invalid", "delivery.email.user_ids must be a list of member ids")
    ids = list(dict.fromkeys(ids))
    cap = get_settings().pred_max_recipients
    if len(ids) > cap:
        raise _bad(
            "pred_too_many_recipients",
            f"at most {cap} recipients per scheduled prediction",
            max=cap,
        )
    ok = {u.id for u in eligible(db, workspace_id)}
    bad = [i for i in ids if i not in ok]
    if bad:
        raise _bad(
            "pred_recipient_not_allowed",
            "only workspace members with a verified email can receive the results",
            count=len(bad),
        )
    enabled = bool(email.get("enabled", bool(ids)))
    if enabled and not ids:
        raise _bad("pred_recipient_required", "choose at least one workspace member to email")
    webhook = delivery.get("webhook")
    return {
        "email": {"enabled": enabled, "user_ids": ids},
        "webhook": {"enabled": isinstance(webhook, dict) and bool(webhook.get("enabled"))},
    }
