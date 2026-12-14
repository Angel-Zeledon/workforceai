"""The few ONVO Pay calls billing needs, over plain ``httpx``.

ONVO (onvopay.com, Costa Rica) is JSON REST with a bearer secret key. It has
no hosted page that starts a subscription, so a sale goes (ported from the
owner's StockAI integration, verified there against ONVO's test API):

1. :func:`create_customer` once per workspace, then
   :func:`create_subscription` with ``paymentBehavior: allow_incomplete`` and
   the workspace id in ``metadata``. ONVO answers ``status: incomplete``,
   which grants nothing.
2. The browser renders ONVO's widget (an iframe from ``sdk.onvopay.com``)
   with the publishable key and that subscription id; the card is typed into
   ONVO's frame, never into this app.
3. ONVO charges and the subscription turns ``active``. The server learns it
   by READING the subscription back (:func:`get_subscription`), never from
   the browser's word or a webhook body.

Facts from StockAI's verification: ``POST /v1/subscriptions/{id}`` with
``{"cancelAtPeriodEnd": true}`` keeps it ``active`` with the flag set
(``false`` undoes it); ``cancelAtPeriodEnd`` is ``null`` on a new one.

Nothing here logs a request or response body (both can carry the secret key
or a customer's email). Failures raise :class:`OnvoError` with the operation
and status only. Tests replace :func:`_request`.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from pycaret_server.config import get_settings

_log = logging.getLogger(__name__)

API_BASE = "https://api.onvopay.com"
# ONVO's embedded payment widget. The only ONVO origin the browser loads.
SDK_URL = "https://sdk.onvopay.com/sdk.js"
HTTP_TIMEOUT_SECONDS = 15.0

# ONVO ids are cuid-like (``cmvzebck814xfk401w9msc7ea``). Anything else is
# never put into a URL path.
_ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class OnvoError(Exception):
    """ONVO could not be reached or refused / mangled the answer."""

    def __init__(self, operation: str, status: int | None = None, kind: str = "rejected"):
        self.operation = operation
        self.status = status
        self.kind = kind
        super().__init__(f"onvo {operation} {kind} (status={status})")


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def _secret() -> str:
    key = get_settings().onvo_secret_key
    value = key.get_secret_value().strip() if key else ""
    if not value:
        raise OnvoError("config", kind="unconfigured")
    return value


def _request(
    method: str, path: str, operation: str, *, json_body: dict[str, Any] | None = None
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {_secret()}", "Accept": "application/json"}
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
            resp = client.request(method, f"{API_BASE}{path}", json=json_body, headers=headers)
    except httpx.HTTPError as exc:
        _log.warning("onvo %s unreachable: %s", operation, type(exc).__name__)
        raise OnvoError(operation, kind="unreachable") from None
    if resp.status_code >= 400:
        # The stable error code only, never the message: ONVO echoes request
        # fields back in it.
        code = ""
        try:
            body = resp.json()
            if isinstance(body, dict):
                code = str(body.get("code") or body.get("error") or "")[:80]
        except ValueError:
            pass
        _log.warning("onvo %s rejected: status=%s code=%s", operation, resp.status_code, code)
        raise OnvoError(operation, resp.status_code)
    try:
        body = resp.json()
    except ValueError:
        raise OnvoError(operation, resp.status_code, kind="malformed") from None
    if not isinstance(body, dict):
        raise OnvoError(operation, resp.status_code, kind="malformed")
    return body


def create_customer(*, name: str, email: str | None, workspace_id: str) -> str:
    """Create the workspace's ONVO customer; return its id."""
    payload: dict[str, Any] = {
        "name": (name or "mymlflow workspace")[:120],
        "metadata": {"workspace_id": workspace_id},
    }
    if email:
        payload["email"] = email
    body = _request("POST", "/v1/customers", "customer", json_body=payload)
    if not valid_id(body.get("id")):
        raise OnvoError("customer", kind="malformed")
    return str(body["id"])


def create_subscription(*, workspace_id: str, customer_id: str, price_id: str) -> dict[str, Any]:
    """An ``incomplete`` subscription to ``price_id`` for the frame to pay."""
    if not valid_id(customer_id) or not valid_id(price_id):
        raise OnvoError("checkout", kind="malformed")
    payload = {
        "customerId": customer_id,
        "paymentBehavior": "allow_incomplete",
        "items": [{"priceId": price_id, "quantity": 1}],
        "description": "mymlflow",
        "metadata": {"workspace_id": workspace_id},
    }
    body = _request("POST", "/v1/subscriptions", "checkout", json_body=payload)
    if not valid_id(body.get("id")):
        raise OnvoError("checkout", kind="malformed")
    return body


def get_subscription(subscription_id: str) -> dict[str, Any]:
    """The subscription as ONVO holds it now: the authoritative state."""
    if not valid_id(subscription_id):
        raise OnvoError("subscription", kind="malformed")
    return _request("GET", f"/v1/subscriptions/{subscription_id}", "subscription")


def get_price(price_id: str) -> dict[str, Any]:
    """A price (amount in minor units + currency), for the receipts list."""
    if not valid_id(price_id):
        raise OnvoError("price", kind="malformed")
    return _request("GET", f"/v1/prices/{price_id}", "price")


def set_cancel_at_period_end(subscription_id: str, value: bool) -> dict[str, Any]:
    """Schedule (True) or undo (False) the end at the end of the paid period.

    Never an immediate cancellation: the period the customer paid is theirs.
    """
    if not valid_id(subscription_id):
        raise OnvoError("cancel", kind="malformed")
    return _request(
        "POST",
        f"/v1/subscriptions/{subscription_id}",
        "cancel",
        json_body={"cancelAtPeriodEnd": bool(value)},
    )


def parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _amount(item: dict[str, Any]) -> tuple[int | None, str | None]:
    price = item.get("price") if isinstance(item.get("price"), dict) else {}
    unit = price.get("unitAmount")
    currency = price.get("currency")
    qty = item.get("quantity") if isinstance(item.get("quantity"), int) else 1
    amount = unit * qty if isinstance(unit, int) and not isinstance(unit, bool) else None
    return amount, (str(currency).upper()[:8] if currency else None)


def normalize_subscription(obj: dict[str, Any]) -> dict[str, Any]:
    """ONVO's subscription object -> the fields billing stores.

    Statuses are Stripe's vocabulary (active, trialing, past_due, canceled,
    unpaid, incomplete, incomplete_expired); unknown ones are kept verbatim
    and grant nothing.
    """
    items = obj.get("items") or []
    first = items[0] if items and isinstance(items[0], dict) else {}
    customer = obj.get("customerId") or ((obj.get("customer") or {}).get("id") or "")
    amount, currency = _amount(first)
    return {
        "id": str(obj.get("id") or ""),
        "customer_id": str(customer or ""),
        "status": str(obj.get("status") or "").lower() or "unknown",
        "price_id": str(first.get("priceId") or (first.get("price") or {}).get("id") or ""),
        "amount_minor": amount,
        "currency": currency,
        "current_period_end": parse_ts(obj.get("currentPeriodEnd")),
        "cancel_at_period_end": bool(obj.get("cancelAtPeriodEnd")),
        "workspace_id": str((obj.get("metadata") or {}).get("workspace_id") or ""),
        "updated_at": parse_ts(obj.get("updatedAt")),
    }
