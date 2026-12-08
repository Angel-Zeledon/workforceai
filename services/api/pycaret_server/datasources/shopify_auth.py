"""Shopify credentials under the app model Shopify uses since 2026.

Since 1 January 2026 nobody can create a custom app inside the Shopify admin any more: apps are
created in the Dev Dashboard. A Shopify connection therefore authenticates in one of three ways.
They are told apart by the saved secret, which stays encrypted text, so secrets saved before this
change keep working untouched:

``client_id:client_secret`` (default, ``config.auth`` empty or ``"app"``)
    A Dev Dashboard app of the merchant's own organisation, installed on the store. We exchange
    the pair for an access token with the *client credentials grant* (valid 24 hours) and ask for
    a new one before it runs out. Nothing is written back. Shopify refuses this grant for a store
    of another organisation (``shop_not_permitted``): that is the agency case below.

JSON written by the authorization step (``config.auth = "oauth"``)
    An agency's app with custom distribution, installed on its client's store through the
    *authorization code grant* with an expiring offline token: the access token lasts 1 hour, its
    refresh token 90 days. Every refresh returns a new pair, which is written back to the same
    encrypted secret (compare-and-swap, see :func:`persist_rotation`).

Any other text (``shpat_...``)
    The Admin API access token of an app created in the admin before 2026. It does not expire.

Orders older than 60 days are only readable with the ``read_all_orders`` scope; without it
Shopify answers without them and without an error, so :func:`granted_scopes` lets the connection
test say so.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlencode

from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import StoreApiError, StoreClient, json_body

_log = logging.getLogger(__name__)

TOKEN_PATH = "/admin/oauth/access_token"
AUTHORIZE_PATH = "/admin/oauth/authorize"
SCOPES_PATH = "/admin/oauth/access_scopes.json"
CALLBACK_PATH = "/api/v1/connectors/shopify/callback"
#: What the connector reads; ``read_all_orders`` lifts the 60-day window on orders.
READ_SCOPES = ("read_orders", "read_all_orders", "read_customers", "read_products")
ALL_ORDERS_SCOPE = "read_all_orders"
#: Renew a token this many seconds before it runs out.
EARLY_SECONDS = 300

MODE_TOKEN = "token"
MODE_APP = "client_credentials"
MODE_OAUTH = "oauth"

# Patched by the tests.
_now = time.time


class ShopifyAuthError(StoreApiError):
    """A Shopify sign-in problem with a stable ``code`` the connection test reports."""

    def __init__(self, code: str, message: str, *, status: int | None = None) -> None:
        super().__init__(message, status=status)
        self.code = code


@dataclass
class Credential:
    mode: str
    access_token: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    refresh_token: str | None = None
    expires_at: float | None = None
    refresh_expires_at: float | None = None
    scope: str | None = None
    shop: str | None = None

    def to_secret(self) -> str:
        data = {k: v for k, v in asdict(self).items() if v is not None}
        return json.dumps({"v": 1, **data}, separators=(",", ":"), sort_keys=True)


def wants_oauth(config: dict[str, Any]) -> bool:
    return str(config.get("auth") or "").strip().lower() == MODE_OAUTH


def _client_pair(text: str) -> tuple[str, str] | None:
    cid, sep, secret = text.partition(":")
    if sep and cid.strip() and secret.strip() and not cid.startswith("shp"):
        return cid.strip(), secret.strip()
    return None


def parse_credential(secret_value: str | None, config: dict[str, Any]) -> Credential:
    """What the saved secret is; raises with a clear message when it cannot be used."""
    text = (secret_value or "").strip()
    if not text:
        raise InvalidNameError(
            "Add the app's client ID and client secret (or an existing Admin API access "
            "token): no credentials are saved."
        )
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise InvalidNameError("The saved Shopify credentials are not readable.") from exc
        if not isinstance(data, dict) or data.get("mode") != MODE_OAUTH:
            raise InvalidNameError("The saved Shopify credentials are not readable.")
        fields = {k: data.get(k) for k in Credential.__dataclass_fields__}
        return Credential(**fields)
    pair = _client_pair(text)
    if wants_oauth(config):
        if pair is None:
            raise InvalidNameError(
                "For a client's store, save the agency app's client ID and client secret "
                "joined by a colon, then press Authorize in Shopify."
            )
        return Credential(mode=MODE_OAUTH, client_id=pair[0], client_secret=pair[1])
    if pair is not None:
        return Credential(mode=MODE_APP, client_id=pair[0], client_secret=pair[1])
    return Credential(mode=MODE_TOKEN, access_token=text)


# ------------------------------------------------------------------ token caches

_LOCK = threading.Lock()
#: Client credentials tokens: key -> (token, expires_at, scope).
_APP_TOKENS: dict[str, tuple[str, float, str | None]] = {}
#: Newest OAuth credential seen in this process per (shop, client_id).
_LATEST: dict[tuple[str, str], Credential] = {}
#: sha256 of a decrypted OAuth secret -> id of the Secret row it came from (bounded).
_ORIGINS: OrderedDict[str, str] = OrderedDict()
_MAX_ORIGINS = 1024


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def clear_caches() -> None:
    with _LOCK:
        _APP_TOKENS.clear()
        _LATEST.clear()
        _ORIGINS.clear()


def note_secret(plaintext: str | None, secret_id: str) -> None:
    """Remember which Secret row an OAuth credential came from, so a refresh can save back."""
    if not plaintext or not plaintext.lstrip().startswith("{") or MODE_OAUTH not in plaintext:
        return
    with _LOCK:
        _ORIGINS[_digest(plaintext.strip())] = secret_id
        _ORIGINS.move_to_end(_digest(plaintext.strip()))
        while len(_ORIGINS) > _MAX_ORIGINS:
            _ORIGINS.popitem(last=False)


def persist_rotation(old_plaintext: str, new_plaintext: str) -> bool:
    """Write a rotated OAuth credential over the Secret it came from (only if unchanged)."""
    with _LOCK:
        secret_id = _ORIGINS.get(_digest(old_plaintext.strip()))
    if not secret_id:
        _log.warning("shopify token refreshed but its secret is unknown; not saved back")
        return False
    from pycaret_server.crypto import decrypt, encrypt
    from pycaret_server.db import Secret
    from pycaret_server.db.session import get_session

    db = get_session()
    try:
        row = db.get(Secret, secret_id)
        if row is None:
            return False
        try:
            current = decrypt(row.value_encrypted)
        except Exception:  # noqa: BLE001
            return False
        if current.strip() != old_plaintext.strip():
            return False  # someone else saved a newer pair first
        row.value_encrypted = encrypt(new_plaintext)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.exception("could not save a refreshed shopify token")
        return False
    finally:
        db.close()
    note_secret(new_plaintext, secret_id)
    return True


# ------------------------------------------------------------------ token endpoint


def _token_request(client: StoreClient, shop: str, form: dict[str, str]) -> dict[str, Any]:
    resp = client.request(
        "POST", f"https://{shop}{TOKEN_PATH}", None, form=form, raw=True
    )
    body: Any
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        err = str((body or {}).get("error") or "") if isinstance(body, dict) else ""
        if err == "shop_not_permitted":
            raise ShopifyAuthError(
                "shopify_shop_not_permitted",
                "Shopify only gives this app a token for stores of its own organisation. For a "
                "client's store choose 'A client's store' and authorize in Shopify.",
                status=resp.status_code,
            )
        if err in ("invalid_client", "unauthorized_client") or resp.status_code == 401:
            raise ShopifyAuthError(
                "auth_failed",
                "Shopify rejected the client ID or client secret.",
                status=401,
            )
        if err == "invalid_grant":
            raise ShopifyAuthError(
                "shopify_not_authorized",
                "Shopify no longer accepts the saved authorization. Press Authorize in Shopify "
                "again.",
                status=resp.status_code,
            )
        raise ShopifyAuthError(
            "auth_failed",
            f"Shopify refused to issue a token (HTTP {resp.status_code}).",
            status=resp.status_code,
        )
    if not isinstance(body, dict) or not body.get("access_token"):
        raise StoreApiError("Shopify answered the token request in an unexpected shape.")
    return body


def _app_token(client: StoreClient, shop: str, cred: Credential) -> str:
    key = _digest(f"{shop}|{cred.client_id}|{cred.client_secret}")
    now = _now()
    with _LOCK:
        hit = _APP_TOKENS.get(key)
    if hit and hit[1] - EARLY_SECONDS > now:
        return hit[0]
    body = _token_request(
        client,
        shop,
        {
            "grant_type": "client_credentials",
            "client_id": cred.client_id or "",
            "client_secret": cred.client_secret or "",
        },
    )
    token = str(body["access_token"])
    expires = now + float(body.get("expires_in") or 86399)
    with _LOCK:
        _APP_TOKENS[key] = (token, expires, body.get("scope"))
    return token


def _oauth_token(client: StoreClient, shop: str, cred: Credential, raw_secret: str) -> str:
    if not cred.access_token and not cred.refresh_token:
        raise ShopifyAuthError(
            "shopify_not_authorized",
            "This connection is waiting for authorization: press Authorize in Shopify.",
        )
    if cred.shop and cred.shop != shop:
        raise ShopifyAuthError(
            "shopify_not_authorized",
            "The saved authorization belongs to another shop. Press Authorize in Shopify again.",
        )
    key = (shop, cred.client_id or "")
    with _LOCK:
        latest = _LATEST.get(key)
    if latest and (latest.expires_at or 0) > (cred.expires_at or 0):
        cred = latest
    now = _now()
    if cred.access_token and (cred.expires_at is None or cred.expires_at - EARLY_SECONDS > now):
        return cred.access_token
    if not cred.refresh_token or (cred.refresh_expires_at and cred.refresh_expires_at <= now):
        raise ShopifyAuthError(
            "shopify_not_authorized",
            "The Shopify authorization has expired. Press Authorize in Shopify again.",
        )
    body = _token_request(
        client,
        shop,
        {
            "grant_type": "refresh_token",
            "client_id": cred.client_id or "",
            "client_secret": cred.client_secret or "",
            "refresh_token": cred.refresh_token,
        },
    )
    fresh = credential_from_token_response(body, cred.client_id, cred.client_secret, shop)
    if not fresh.refresh_token:
        fresh.refresh_token = cred.refresh_token
        fresh.refresh_expires_at = cred.refresh_expires_at
    with _LOCK:
        _LATEST[key] = fresh
    persist_rotation(raw_secret, fresh.to_secret())
    return str(fresh.access_token)


def credential_from_token_response(
    body: dict[str, Any], client_id: str | None, client_secret: str | None, shop: str
) -> Credential:
    now = _now()
    expires_in = body.get("expires_in")
    refresh_in = body.get("refresh_token_expires_in")
    return Credential(
        mode=MODE_OAUTH,
        access_token=str(body["access_token"]),
        client_id=client_id,
        client_secret=client_secret,
        refresh_token=str(body["refresh_token"]) if body.get("refresh_token") else None,
        expires_at=now + float(expires_in) if expires_in else None,
        refresh_expires_at=now + float(refresh_in) if refresh_in else None,
        scope=str(body.get("scope") or "") or None,
        shop=shop,
    )


def access_token(
    client: StoreClient, shop: str, secret_value: str | None, config: dict[str, Any]
) -> str:
    """A valid Admin API token for ``shop``, asking Shopify for a new one when needed."""
    cred = parse_credential(secret_value, config)
    if cred.mode == MODE_TOKEN:
        return str(cred.access_token)
    if cred.mode == MODE_APP:
        return _app_token(client, shop, cred)
    return _oauth_token(client, shop, cred, (secret_value or "").strip())


def granted_scopes(client: StoreClient, shop: str) -> set[str]:
    """Scopes the current token carries (``GET /admin/oauth/access_scopes.json``)."""
    body = json_body(client.request("GET", f"https://{shop}{SCOPES_PATH}"))
    items = body.get("access_scopes") if isinstance(body, dict) else None
    if not isinstance(items, list):
        return set()
    return {str(i.get("handle")) for i in items if isinstance(i, dict) and i.get("handle")}


# ------------------------------------------------------------------ authorization step


def state_token(*, workspace_id: str, connection_id: str, user_id: str, shop: str) -> str:
    import secrets as _secrets

    import jwt

    from pycaret_server.config import get_settings

    s = get_settings()
    now = int(_now())
    return jwt.encode(
        {
            "purpose": "shopify_oauth",
            "ws": workspace_id,
            "cid": connection_id,
            "uid": user_id,
            "shop": shop,
            "nonce": _secrets.token_urlsafe(12),
            "iat": now,
            "exp": now + 600,
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )


def read_state(state: str | None) -> dict[str, Any]:
    import jwt

    from pycaret_server.config import get_settings

    s = get_settings()
    try:
        claims = jwt.decode(state or "", s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.InvalidTokenError as exc:
        raise ShopifyAuthError("shopify_oauth_state", "The authorization link expired.") from exc
    if claims.get("purpose") != "shopify_oauth":
        raise ShopifyAuthError("shopify_oauth_state", "The authorization link is not valid.")
    return claims


def authorize_url(*, shop: str, client_id: str, redirect_uri: str, state: str) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "scope": ",".join(READ_SCOPES),
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    return f"https://{shop}{AUTHORIZE_PATH}?{query}"


def valid_hmac(params: list[tuple[str, str]], client_secret: str) -> bool:
    """Shopify signs the redirect: HMAC-SHA256 of the sorted other parameters."""
    given = next((v for k, v in params if k == "hmac"), "")
    message = "&".join(
        f"{k}={v}" for k, v in sorted((k, v) for k, v in params if k not in ("hmac", "signature"))
    )
    want = hmac.new(client_secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return bool(given) and hmac.compare_digest(want, given)


def exchange_code(shop: str, code: str, cred: Credential) -> Credential:
    """Authorization code -> expiring offline token + refresh token (``expiring=1``)."""
    from pycaret_server.datasources.shopify_driver import ShopifyDriver

    with StoreClient(
        f"https://{shop}/admin", {"Accept": "application/json"}, min_interval=ShopifyDriver.min_interval
    ) as client:
        body = _token_request(
            client,
            shop,
            {
                "client_id": cred.client_id or "",
                "client_secret": cred.client_secret or "",
                "code": code,
                "expiring": "1",
            },
        )
    return credential_from_token_response(body, cred.client_id, cred.client_secret, shop)
