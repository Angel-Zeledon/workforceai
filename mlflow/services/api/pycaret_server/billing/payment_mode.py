"""Test-mode payments on a production server never grant a plan to the public.

A provider in *test* mode accepts published test cards, so anybody could
"pay" for a plan with one. While the server runs with ``environment=prod``
and the provider is in test mode:

- only a superuser may open or confirm a checkout, and only for a workspace
  a superuser owns (created);
- no path (checkout, payer return, webhook, periodic sync) raises the plan
  of any other workspace, and a plan a test payment gave one before this
  rule is taken back by the next sync.

Every other environment, and live mode, is unaffected.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import User, Workspace
from pycaret_server.errors import ApiError


def is_test_provider(provider: str) -> bool:
    """True when ``provider`` takes test payments on this production server."""
    s = get_settings()
    if s.environment != "prod":
        return False
    if provider == "onvo":
        return s.onvo_enabled and s.onvo_mode == "test"
    if provider == "stripe":
        key = s.stripe_secret_key.get_secret_value().strip() if s.stripe_secret_key else ""
        return s.stripe_enabled and key.startswith(("sk_test_", "rk_test_"))
    return False


def may_purchase(user: Any, provider: str) -> bool:
    """Whether ``user`` may start a purchase through ``provider`` at all."""
    return not is_test_provider(provider) or bool(getattr(user, "is_superuser", False))


def may_upgrade(db: Session, ws: Workspace, provider: str) -> bool:
    """Whether a payment through ``provider`` may raise the plan of ``ws``."""
    if not is_test_provider(provider):
        return True
    owner = db.get(User, ws.created_by)
    return owner is not None and bool(owner.is_superuser) and bool(owner.is_active)


def require_purchase(db: Session, user: Any, ws: Workspace, provider: str) -> None:
    """403 unless ``user`` may pay for ``ws`` through ``provider`` right now."""
    if not may_purchase(user, provider):
        sales = get_settings().sales_email
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "payments_open_soon",
            f"Payments open soon. Write to {sales} to change your plan today.",
            sales=sales,
        )
    if not may_upgrade(db, ws, provider):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "test_payment_workspace_not_allowed",
            "Test payments only work in a workspace created by an administrator of this server.",
        )
