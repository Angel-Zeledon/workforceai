"""The only module that touches the optional ``stripe`` SDK.

Installed by ``pycaret-server[billing]`` and imported lazily so a self-hosted
install never needs it. The secret key is passed per call (``api_key=``)
instead of being set on the ``stripe`` module, and is never logged or
returned. Tests replace these functions; the webhook signature check is
exercised for real against payloads signed in the test.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException, status

from pycaret_server.config import get_settings


class BillingUnavailable(HTTPException):
    """503 when billing is on but cannot run (SDK missing, price unset)."""

    def __init__(self, message: str) -> None:
        super().__init__(status.HTTP_503_SERVICE_UNAVAILABLE, message)


class InvalidSignature(Exception):
    """The webhook payload is not signed by Stripe with our secret."""


def _sdk() -> Any:
    try:
        import stripe
    except ImportError as exc:
        raise BillingUnavailable(
            "billing is configured but the Stripe SDK is missing; install pycaret-server[billing]"
        ) from exc
    return stripe


def _api_key() -> str:
    key = get_settings().stripe_secret_key
    if key is None or not key.get_secret_value().strip():
        raise BillingUnavailable("billing is not configured")
    return key.get_secret_value()


def customer_idempotency_key(workspace_id: str) -> str:
    """One Stripe customer per workspace, even under concurrent checkouts."""
    return f"workspace-{workspace_id}-customer"


def create_customer(*, workspace_id: str, workspace_name: str) -> str:
    """Create (or, on a repeated call, get back) the workspace's customer.

    The idempotency key makes concurrent first checkouts resolve to the same
    customer. The request parameters must not vary between those calls or
    Stripe rejects the replay, so only workspace-derived values are sent;
    Checkout collects the billing email itself.
    """
    stripe = _sdk()
    customer = stripe.Customer.create(
        api_key=_api_key(),
        idempotency_key=customer_idempotency_key(workspace_id),
        name=workspace_name,
        metadata={"workspace_id": workspace_id},
    )
    return str(customer["id"])


def retrieve_subscription(subscription_id: str) -> dict[str, Any]:
    """Current state of a subscription, fetched from Stripe.

    Webhook payloads are snapshots and may arrive late or out of order, so
    plan changes are applied from this live copy instead.
    """
    stripe = _sdk()
    sub = stripe.Subscription.retrieve(subscription_id, api_key=_api_key())
    return sub.to_dict() if hasattr(sub, "to_dict") else dict(sub)


def create_checkout_session(
    *,
    customer_id: str,
    price_id: str,
    workspace_id: str,
    success_url: str,
    cancel_url: str,
) -> str:
    """Start a subscription Checkout session; return its hosted URL."""
    stripe = _sdk()
    session = stripe.checkout.Session.create(
        api_key=_api_key(),
        mode="subscription",
        customer=customer_id,
        client_reference_id=workspace_id,
        line_items=[{"price": price_id, "quantity": 1}],
        metadata={"workspace_id": workspace_id},
        subscription_data={"metadata": {"workspace_id": workspace_id}},
        success_url=success_url,
        cancel_url=cancel_url,
    )
    return str(session["url"])


def create_portal_session(*, customer_id: str, return_url: str) -> str:
    """Open the Stripe Customer Portal for a customer; return its URL."""
    stripe = _sdk()
    session = stripe.billing_portal.Session.create(
        api_key=_api_key(), customer=customer_id, return_url=return_url
    )
    return str(session["url"])


def verify_event(payload: bytes, signature: str | None) -> dict[str, Any]:
    """Verify a webhook delivery with ``stripe.Webhook.construct_event``.

    Returns the event as plain JSON (parsed from the verified bytes, so the
    shape does not depend on the SDK's object model). Raises
    :class:`InvalidSignature` for a missing, wrong or stale signature.
    """
    stripe = _sdk()
    secret = get_settings().stripe_webhook_secret
    if secret is None or not secret.get_secret_value().strip():
        raise BillingUnavailable("billing is not configured")
    if not signature:
        raise InvalidSignature("missing Stripe-Signature header")
    try:
        stripe.Webhook.construct_event(payload, signature, secret.get_secret_value())
    except stripe.SignatureVerificationError as exc:
        raise InvalidSignature("signature verification failed") from exc
    except ValueError as exc:
        raise InvalidSignature("malformed payload") from exc
    try:
        event = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise InvalidSignature("malformed payload") from exc
    if not isinstance(event, dict):
        raise InvalidSignature("malformed payload")
    return event
