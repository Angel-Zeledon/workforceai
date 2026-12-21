"""Audit-log middleware — records every mutating API call.

Spec § 17.4. One append-only row per POST / PATCH / PUT / DELETE against
``/api/v1/*``. Read requests + heartbeats are skipped — they're noisy and
rarely forensically interesting.

Design:

- Middleware runs *after* auth resolution so it can read ``request.state.user``
  (populated by ``get_current_user``). That dependency runs per-route, so
  the middleware falls back to re-resolving the bearer / key header itself
  for best-effort user attribution when a route doesn't require auth.
- Request body is captured + the payload is scrubbed before persistence.
  Secret-bearing routes keep only field names; everywhere else, fields that
  look like credentials (``value``, ``secret``, ``headers``, ``*password*``,
  ``*token*``, ``*secret*``, ``*credential*`` …) are redacted and URL
  userinfo is masked. Rules: ``pycaret_server.redaction`` (audit AU-1).
- Path-template matching: we store the literal URL path (``/api/v1/runs/abc-…``)
  + derive an ``action`` like ``runs.create`` / ``deployments.delete`` by
  folding path segments + HTTP method.
- Errors inside the middleware never break the request — we log and continue.
  Audit logs are best-effort, not a critical path.

Routes live in ``pycaret_server.api.audit`` — the middleware stays here so
``app.py`` can add it without importing the API module.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

import anyio
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pycaret_server.db import AuditLog
from pycaret_server.db import session as _session_mod
from pycaret_server.ingest_limit import is_ingest_path
from pycaret_server.redaction import (
    REDACTED,
    SECRET_FIELDS,
    is_secret_field,
    is_secret_route,
    route_summary,
    scrub,
)

log = logging.getLogger("pycaret_server.audit")

# Only audit these methods — reads go unlogged (too noisy).
AUDITED_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})

# Don't log these even if POST — token exchange is already tracked by
# `sessions` table + login attempts, and heartbeats are just noise.
SKIP_PATH_PREFIXES = (
    # Compute agents: polling, heartbeats and result uploads. The calls that
    # matter (claim, upload, finish, requeue, loss) write their own rows.
    "/api/v1/agent/",
    "/api/v1/auth/refresh",
    # Stripe deliveries: signed customer data, recorded in billing_events.
    "/api/v1/billing/stripe/webhook",
    # ONVO deliveries: recorded in billing_events; plan changes and payments
    # they cause get their own SYSTEM audit rows (billing/onvo.py).
    "/api/v1/billing/onvo/webhook",
    # Sales leads live in sales_leads; never copy message bodies into the log.
    "/api/v1/public/contact",
    # Public prediction forms: the token is in the path, answers are strangers' data.
    "/api/v1/public/forms",
    # Embed tokens are bearer secrets in the path; plans are the viewer's own query.
    "/api/v1/public/embed",
    "/f/",
    # Learning-site accounts are not app users, and exam answers stay out of the log.
    "/api/v1/academy",
    # MCP envelopes (uploaded CSV text, prediction rows, unauthenticated
    # probes). The REST call each tool makes gets its own attributed row.
    "/mcp",
    # LLM gateway: bodies are prompts (up to the request cap). Prompts are
    # never logged or stored; each call gets a metadata-only llm_usage row.
    "/llm/v1",
    "/healthz",
    "/openapi.json",
    "/docs",
    "/redoc",
)

# Field names whose values are redacted in persisted payloads. Kept as a
# public name for callers/tests; the full rule set (exact names, substrings,
# URL userinfo, secret-bearing routes) lives in ``pycaret_server.redaction``.
SCRUB_FIELDS = frozenset(
    {
        "password",
        "password_hash",
        "api_key",
        "token",
        "refresh_token",
        "access_token",
        "api_key_encrypted",
        "plaintext_token",
        "current_password",
        "new_password",
        "confirm_email",
    }
    | SECRET_FIELDS
)

# Matches the typical UUID-v4 string + common slug segments so we can
# derive an {entity}.{verb} action name without those.
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _scrub(obj: Any) -> Any:
    """Redact sensitive fields in a nested dict / list. Returns a new object.

    String values also lose URL credentials (``user:pass@`` and token-like
    query parameters), e.g. a connector ``url`` in a request body.
    """
    if isinstance(obj, dict):
        return {
            k: (
                REDACTED
                if isinstance(k, str) and (k.lower() in SCRUB_FIELDS or is_secret_field(k))
                else _scrub(v)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_scrub(item) for item in obj]
    if isinstance(obj, str):
        from pycaret_server.datasources.redaction import redact_urls_in_text

        obj = redact_urls_in_text(obj)
    return scrub(obj)


def _derive_action(path: str, method: str) -> tuple[str, str | None, str | None, str | None]:
    """Derive (action, target_type, target_id, workspace_id) from a URL + method.

    Examples:
      POST    /api/v1/workspaces                      → ('workspaces.create', 'workspace', None, None)
      PATCH   /api/v1/workspaces/{id}                 → ('workspaces.update', 'workspace', id, id)
      DELETE  /api/v1/deployments/{id}                → ('deployments.delete', 'deployment', id, None)
      POST    /api/v1/workspaces/{id}/members         → ('members.create', 'member', None, id)
      PATCH   /api/v1/workspaces/{wsId}/members/{uid} → ('members.update', 'member', uid, wsId)
      POST    /api/v1/llm/analyze-drift               → ('llm.analyze-drift', None, None, None)
    """
    # Strip /api/v1 prefix if present.
    raw = path.removeprefix("/api/v1").strip("/")
    if not raw:
        return (f"root.{method.lower()}", None, None, None)

    segments = raw.split("/")
    # Walk segments + classify UUID vs noun vs verb.
    nouns: list[str] = []
    ids: list[str] = []
    verb: str | None = None
    workspace_id: str | None = None
    for i, seg in enumerate(segments):
        if _UUID_RE.match(seg):
            ids.append(seg)
            # First UUID directly after /workspaces is the workspace_id.
            if workspace_id is None and i > 0 and segments[i - 1] == "workspaces":
                workspace_id = seg
        elif (
            seg
            in {
                "promote",
                "cancel",
                "predict",
                "deployments",
                "members",
                "drift-reports",
                "analyze-dataset",
                "analyze-drift",
                "design-experiment",
                "explain-run",
                "debug-run",
                "review-deployment",
                "test-connection",
                "bootstrap",
                "status",
                "refresh",
                "logout",
                "me",
                "api-keys",
                "consultations",
            }
            and nouns
        ):
            # These look like sub-verb / sub-entity segments; if a non-UUID
            # segment follows the last noun, it's a verb on that noun.
            verb = seg
        else:
            nouns.append(seg)

    # Method → default verb when none extracted.
    method_verb = {
        "POST": "create",
        "PATCH": "update",
        "PUT": "update",
        "DELETE": "delete",
        "GET": "read",
    }.get(method.upper(), method.lower())

    if verb is None:
        verb = method_verb
    else:
        # If the URL has a sub-verb segment (e.g. /runs/{id}/cancel), the
        # method is usually POST and the sub-verb is the real action.
        pass

    target_type = nouns[-1].rstrip("s") if nouns else None
    target_id = ids[-1] if ids else None
    namespace = nouns[-1] if nouns else "root"
    action = f"{namespace}.{verb}"
    return action, target_type, target_id, workspace_id


# Largest JSON body the audit log will read to record a payload. Bigger
# bodies (and every non-JSON body) are never read: only content type + size.
AUDIT_BODY_CAP = 16 * 1024

# Inference routes carry customer rows (often from anonymous callers): their
# bodies are never read nor stored by the audit log.
_NO_BODY_RE = re.compile(
    r"predict|inference|/public(/|$)|/score(/|$)|/reason-codes/(preview|notice)", re.IGNORECASE
)


def _is_no_body_path(path: str) -> bool:
    return _NO_BODY_RE.search(path) is not None


def build_payload(path: str, body: bytes) -> dict | None:
    """Audit payload for a fully read JSON body (<= AUDIT_BODY_CAP).

    Secret-bearing routes keep only top-level field names (security audit AU-1);
    elsewhere credential-looking fields are redacted.
    """
    if not body:
        return None
    try:
        loaded = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return {"_unparseable_body": True, "_body_bytes": len(body)}
    if is_secret_route(path):
        return route_summary(loaded)
    return _scrub(loaded) if isinstance(loaded, (dict, list)) else {"_value": REDACTED}


def _user_id_of(user: object) -> str | None:
    """Id of the request's user, also when a route rolled back and expired the object.

    Reading an expired attribute of an object whose session is closed raises; the primary
    key survives in the identity, so it is read from there.
    """
    if user is None:
        return None
    try:
        return getattr(user, "id", None)
    except Exception:  # noqa: BLE001 - detached and expired
        from sqlalchemy import inspect as sa_inspect

        ident = sa_inspect(user).identity
        return str(ident[0]) if ident else None


class AuditLogMiddleware:
    """Records one AuditLog row per mutating /api/v1/* request (pure ASGI).

    Never blocks or fails the request, and never buffers a body: uploads and
    inference bodies are not read at all, a JSON body is read at most
    ``AUDIT_BODY_CAP`` bytes and replayed untouched to the app.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = scope["method"].upper()
        path = scope["path"]

        # Ingestion bodies (customer features, up to MBs, key-authenticated)
        # must not be duplicated into audit_logs.
        should_audit = (
            method in AUDITED_METHODS
            and not any(path.startswith(p) for p in SKIP_PATH_PREFIXES)
            and not is_ingest_path(path)
        )
        if not should_audit:
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        ctype = headers.get(b"content-type", b"").decode("latin-1")
        try:
            declared: int | None = int(headers.get(b"content-length", b""))
        except ValueError:
            declared = None

        buffered: list[Message] = []
        read_bytes = 0  # bytes this middleware itself pulled to build the payload
        passed = 0  # bytes the app received in total
        payload: dict | None = None
        body_ok = (
            "application/json" in ctype.lower()
            and not _is_no_body_path(path)
            and (declared is None or declared <= AUDIT_BODY_CAP)
        )
        if body_ok:
            try:
                while True:
                    message = await receive()
                    buffered.append(message)
                    if message["type"] != "http.request":
                        break
                    read_bytes += len(message.get("body", b""))
                    if not message.get("more_body", False):
                        break
                    if read_bytes > AUDIT_BODY_CAP:
                        break
            except Exception as exc:  # noqa: BLE001 - best-effort
                log.warning("audit: failed to read body for %s %s: %s", method, path, exc)
                body_ok = False
        scope["audit_bytes_read"] = read_bytes

        complete = bool(
            body_ok
            and buffered
            and buffered[-1]["type"] == "http.request"
            and not buffered[-1].get("more_body", False)
            and read_bytes <= AUDIT_BODY_CAP
        )
        if complete:
            body = b"".join(m.get("body", b"") for m in buffered)
            try:
                payload = build_payload(path, body)
            except Exception as exc:  # noqa: BLE001
                log.warning("audit: failed to build payload for %s %s: %s", method, path, exc)
                payload = {"_extract_error": type(exc).__name__}
        pending = list(buffered)

        async def replay() -> Message:
            nonlocal passed
            message = pending.pop(0) if pending else await receive()
            if message["type"] == "http.request":
                passed += len(message.get("body", b""))
            return message

        status: list[int] = []

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status.append(int(message["status"]))
            await send(message)

        scope.setdefault("state", {})
        try:
            await self.app(scope, replay, send_wrapper)
        finally:
            if not complete:
                payload = {
                    "_content_type": ctype[:128],
                    "_body_bytes": passed or declared or 0,
                    "_body_stored": False,
                }
            try:
                # In a thread: waiting for a connection here would freeze every request.
                # Shielded: a client that hung up is still audited.
                with anyio.CancelScope(shield=True):
                    await run_in_threadpool(
                        self._persist, scope, status[0] if status else None, path, method, payload
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("audit: failed to persist log row for %s %s: %s", method, path, exc)

    # --------------------------------------------------------------- helpers

    def _persist(
        self,
        scope: Scope,
        status_code: int | None,
        path: str,
        method: str,
        payload: dict | None,
    ) -> None:
        request = Request(scope)
        action, target_type, target_id, derived_ws = _derive_action(path, method)

        # Resolve user + workspace from request state if the route's auth
        # dependency already populated them. Otherwise leave null — unauth /
        # failed-auth calls are still audit-worthy (intrusion forensics).
        user = getattr(request.state, "audit_user", None)
        workspace_id = getattr(request.state, "audit_workspace_id", None) or derived_ws
        user_id = _user_id_of(user)

        key_id = getattr(request.state, "audit_api_key_id", None)
        if key_id and payload is not None:
            payload = {**payload, "_api_key_id": str(key_id)[:36]}
        client_host = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent")

        row = AuditLog(
            workspace_id=workspace_id,
            user_id=user_id,
            action=action[:64],
            method=method[:8],
            path=path[:512],
            target_type=target_type[:32] if target_type else None,
            target_id=target_id[:36] if target_id else None,
            status_code=status_code,
            payload=payload,
            ip_address=client_host[:64] if client_host else None,
            user_agent=user_agent[:256] if user_agent else None,
            created_at=datetime.now(UTC),
        )

        # Resolve factory at call-time so tests that rebind
        # `pycaret_server.db.session.session_factory` are honoured.
        factory = _session_mod.session_factory
        with factory() as db:
            try:
                db.add(row)
                db.commit()
            except SQLAlchemyError as exc:
                log.warning("audit: DB error persisting log row: %s", exc)
                db.rollback()


# --------------------------------------------------------------- security events


def record_event(
    db,
    action: str,
    *,
    request: Request | None = None,
    user_id: str | None = None,
    workspace_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    status_code: int | None = 200,
    payload: dict | None = None,
) -> None:
    """Add a semantic security event row (``method="EVENT"``) to ``db``.

    The middleware only sees HTTP calls (``auth.api-keys`` for both create and
    revoke, ``login.create`` with no user). These rows carry the real action
    name and subject. The caller commits with its own change, so an event and
    the change it describes stand or fall together; payloads are scrubbed.
    """
    host = request.client.host if request is not None and request.client else None
    agent = request.headers.get("user-agent") if request is not None else None
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            user_id=user_id,
            action=action[:64],
            method="EVENT",
            path=f"event/{action}"[:512],
            target_type=target_type[:32] if target_type else None,
            target_id=target_id[:36] if target_id else None,
            status_code=status_code,
            payload=_scrub(payload) if payload else None,
            ip_address=host[:64] if host else None,
            user_agent=agent[:256] if agent else None,
            created_at=datetime.now(UTC),
        )
    )


def record_event_detached(action: str, **kwargs: Any) -> None:
    """:func:`record_event` in its own short session (failures never raise).

    For events with no surrounding transaction, such as a refused login.
    """
    try:
        factory = _session_mod.session_factory
        with factory() as db:
            record_event(db, action, **kwargs)
            db.commit()
    except Exception as exc:  # noqa: BLE001 - best effort, like the middleware
        log.warning("audit: failed to record event %s: %s", action, exc)
