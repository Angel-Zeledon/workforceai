"""Authenticate and size-check body-carrying requests BEFORE any body byte is read.

FastAPI parses multipart / form bodies (``UploadFile``, ``File``, ``Form``)
before it resolves dependencies such as ``CurrentUser``, and the audit log
middleware buffers every mutating body. So an anonymous client could make the
server spool a whole upload (up to the proxy cap) to disk or memory and only
then be told 401. Many parallel requests would fill the temp disk.

This pure ASGI middleware (no ``BaseHTTPMiddleware``, which buffers) sits in
front of both. For ``POST`` / ``PUT`` / ``PATCH`` under ``/api/v1/`` whose
content type is multipart, urlencoded form or raw bytes, it:

1. checks the credentials in the headers (a valid access token or a valid API
   key, with the same checks as the auth dependency); otherwise answers the
   dependency's coded 401 without reading the body and with
   ``Connection: close`` so the server drops the unread rest;
2. refuses a declared ``Content-Length`` over the route's cap with a coded 413,
   again before reading.

Routes that take such bodies without a user credential are listed in
:data:`PUBLIC_BODY_ROUTES` (an explicit allowlist, checked by a test that
walks every route taking ``File`` / ``Form`` parameters). The route
dependencies still run afterwards (defence in depth: roles, scopes, workspace).
Nothing is cached: every request re-checks the token or key against the DB.
"""

from __future__ import annotations

import re

import anyio
import jwt
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

GATED_METHODS = frozenset({"POST", "PUT", "PATCH"})
GATED_CONTENT_TYPES = frozenset(
    {"multipart/form-data", "application/x-www-form-urlencoded", "application/octet-stream"}
)
API_PREFIX = "/api/v1/"
#: Tracking bodies are gated whatever their content type (a raw file can claim to be JSON),
#: on the native routes and on the MLflow-protocol routes.
TRACKING_PREFIXES = (
    "/api/v1/tracking/",
    "/api/2.0/mlflow/",
    "/api/3.0/mlflow/",
    "/api/2.0/mlflow-artifacts/",
    "/v1/",
)

#: Routes that accept such bodies WITHOUT a user credential (they have their own
#: gate: none, a deployment key, a payment signature or a learner account).
#: Anything not listed here must carry a valid credential before its body is read.
PUBLIC_BODY_ROUTES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"^/api/v1/auth/",  # login, signup, refresh, password reset: no session yet
        r"^/api/v1/setup/",  # first-run bootstrap
        r"^/api/v1/public/",  # sales contact form, public share data
        r"^/api/v1/academy/",  # learner accounts have their own tokens
        r"^/api/v1/billing/(stripe|onvo)/webhook/?$",  # signed by the provider
        r"^/api/v1/external-deployments/[^/]+/(predictions|actuals)/?$",  # ingest key
        r"^/api/v1/deployments/[^/]+/predict/?$",  # public / api-key deployments
        r"^/api/v1/inference/[^/]+/[^/]+/predict/?$",
        r"^/api/v1/deployments/[^/]+/predict-image/?$",  # photos to a public / api-key deployment
        r"^/api/v1/inference/[^/]+/[^/]+/predict-image/?$",
    )
)

_MIB = 1024 * 1024
#: Slack over a file cap for multipart framing and the other form fields.
_ENVELOPE = _MIB
#: Cap for anything not listed below; same as the proxy's default.
DEFAULT_CAP = 8 * _MIB

_DATA_UPLOAD = re.compile(
    r"^/api/v1/workspaces/[^/]+/data-sources/(upload|upload-[a-z]+|inspect-excel)/?$"
)
_KNOWLEDGE_UPLOAD = re.compile(r"^/api/v1/workspaces/[^/]+/knowledge/documents/?$")
_BATCH = re.compile(r"^/api/v1/deployments/[^/]+/batch/?$")
_RESTORE = re.compile(r"^/api/v1/admin/restore/?$")
_IMAGE_UPLOAD = re.compile(r"^/api/v1/workspaces/[^/]+/image-sources/?$")
_IMAGE_PREDICT = re.compile(r"^/api/v1/(deployments/[^/]+|inference/[^/]+/[^/]+)/predict-image/?$")
_MODEL_UPLOAD = re.compile(r"^/api/v1/workspaces/[^/]+/model-uploads/?$")
_TRACKING_FILE = re.compile(r"^/api/v1/tracking/runs/[^/]+/files/.+$")
#: A file put through the protocol's artifact service (a run's or a logged model's file).
_COMPAT_ARTIFACT = re.compile(r"^/api/2\.0/mlflow-artifacts/artifacts/.+$")
#: Cap of a tracking JSON body (a log-batch of 1000 points is about 100 KB).
_TRACKING_JSON_CAP = 2 * _MIB
#: A compute agent's result upload: raw bytes, authenticated by the AGENT token (not a
#: user credential), capped per kind. Gated like every other upload: it is not public.
_AGENT_ARTIFACT = re.compile(r"^/api/v1/agent/jobs/[^/]+/artifacts/(model|onnx)/?$")
_AGENT_ROUTE = re.compile(r"^/api/v1/agent/")


def is_public_body_route(path: str) -> bool:
    return any(p.match(path) for p in PUBLIC_BODY_ROUTES)


def body_cap(path: str) -> int:
    """Largest request body (bytes) the route at ``path`` may receive."""
    settings = get_settings()
    if _TRACKING_FILE.match(path) or _COMPAT_ARTIFACT.match(path):
        return settings.tracking_max_file_bytes
    if path.startswith(TRACKING_PREFIXES):
        return _TRACKING_JSON_CAP
    if _DATA_UPLOAD.match(path):
        from pycaret_server.api.data_sources import _MAX_UPLOAD_BYTES

        return _MAX_UPLOAD_BYTES + _ENVELOPE
    if _MODEL_UPLOAD.match(path):
        # the largest file any plan allows (the route checks the workspace's own cap) + sample
        return settings.model_upload_max_bytes + settings.model_upload_max_sample_bytes + _ENVELOPE
    if _KNOWLEDGE_UPLOAD.match(path):
        return settings.rag_max_file_bytes + _ENVELOPE
    if _BATCH.match(path):
        return settings.batch_max_upload_bytes + _ENVELOPE
    if _RESTORE.match(path):
        return settings.restore_max_bytes + _ENVELOPE
    m = _AGENT_ARTIFACT.match(path)
    if m:
        return settings.agent_max_artifact_bytes if m.group(1) == "model" else settings.agent_max_onnx_bytes
    if _IMAGE_UPLOAD.match(path):
        from pycaret_server.images.upload import BODY_OVERHEAD

        # The largest ZIP any plan allows (the route checks the caller's own plan).
        plan_max = max(
            [settings.images_max_zip_bytes]
            + [lim.max_image_zip_bytes or 0 for lim in settings.plan_limits.values()]
        )
        return plan_max + BODY_OVERHEAD
    if _IMAGE_PREDICT.match(path):
        return settings.images_predict_max_body_bytes + _ENVELOPE
    return DEFAULT_CAP


def is_gated(method: str, path: str, content_type: str) -> bool:
    """True when the request must be authenticated before its body is read."""
    if method not in GATED_METHODS:
        return False
    if path.startswith(TRACKING_PREFIXES):
        return True
    return (
        path.startswith(API_PREFIX)
        and content_type in GATED_CONTENT_TYPES
        and not is_public_body_route(path)
    )


def _check_credentials(authorization: str, api_key: str) -> None:
    """Raise the dependency's coded 401 unless a valid credential is given."""
    from pycaret_server.auth import deps
    from pycaret_server.auth.tokens import decode_token
    from pycaret_server.db import User
    from pycaret_server.db import session as session_mod

    scheme, _, token = authorization.partition(" ")
    bearer = token.strip() if scheme.lower() == "bearer" and token.strip() else None
    if bearer is not None and bearer.startswith("pck_"):
        # The MLflow-protocol layer sends an API key as the bearer token.
        api_key, bearer = bearer, None
    if bearer is None and not api_key:
        raise deps._auth_error("missing_credentials", "missing Authorization or X-API-Key header")

    # The session factory is read at call time (tests rebind it).
    with session_mod.session_factory() as db:
        if bearer is not None:
            try:
                payload = decode_token(bearer)
            except jwt.ExpiredSignatureError as e:
                raise deps._auth_error("access_token_expired", "access token expired") from e
            except jwt.InvalidTokenError as e:
                raise deps._auth_error("invalid_access_token", "invalid access token") from e
            if payload.typ != "access":
                raise deps._auth_error("wrong_token_type", "wrong token type (expected access)")
            user = db.get(User, payload.sub)
            if user is None or not user.is_active:
                raise deps._auth_error("user_inactive", "user not found or inactive")
            if not deps.token_is_current(user, payload):
                raise deps._auth_error("access_token_revoked", "access token revoked")
        else:
            user, _key = deps._resolve_api_key(db, api_key, touch=False)
        deps._require_verified(user)


def _check_agent_credentials(scope: Scope, authorization: str) -> None:
    """Raise the agent route's coded 401 (or 429) unless the bearer is a live agent token."""
    from sqlalchemy import select

    from pycaret_server.agents.auth import TOKEN_PREFIX, hash_token
    from pycaret_server.db import ComputeAgent
    from pycaret_server.db import session as session_mod
    from pycaret_server.ratelimit import check_limit, client_ip, record_hit

    scheme, _, token = authorization.partition(" ")
    token = token.strip()
    if scheme.lower() == "bearer" and token.startswith(TOKEN_PREFIX) and len(token) < 200:
        with session_mod.session_factory() as db:
            agent = db.scalar(select(ComputeAgent).where(ComputeAgent.token_hash == hash_token(token)))
            if agent is not None and agent.revoked_at is None:
                return
    settings = get_settings()
    request = Request(scope)
    ip = client_ip(request)
    limit, window = settings.agent_auth_fail_limit, settings.agent_auth_fail_window_seconds
    check_limit(request, "agent-auth-fail", ip, limit, window)
    record_hit(request, "agent-auth-fail", ip, limit, window)
    from pycaret_server.agents.auth import audit_auth_failure

    audit_auth_failure(ip)
    raise ApiError(
        401, "agent_token_invalid", "the agent token is not valid", headers={"WWW-Authenticate": "Bearer"}
    )


class UploadGateMiddleware:
    """See the module docstring."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in GATED_METHODS:
            await self.app(scope, receive, send)
            return
        headers = {k: v for k, v in scope["headers"]}
        content_type = headers.get(b"content-type", b"").decode("latin-1")
        content_type = content_type.split(";", 1)[0].strip().lower()
        path = scope["path"]
        if not is_gated(scope["method"], path, content_type):
            await self.app(scope, receive, send)
            return

        authorization = headers.get(b"authorization", b"").decode("latin-1")
        api_key = (headers.get(b"x-api-key", b"") or headers.get(b"x-pycaret-key", b"")).decode(
            "latin-1"
        )

        error: ApiError | None = None
        try:
            if _AGENT_ROUTE.match(path):
                await anyio.to_thread.run_sync(_check_agent_credentials, scope, authorization)
            else:
                await anyio.to_thread.run_sync(_check_credentials, authorization, api_key)
        except ApiError as exc:
            error = exc
        if error is None:
            error = self._oversize(headers, path)
        if error is not None:
            await self._refuse(scope, receive, send, error)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _oversize(headers: dict[bytes, bytes], path: str) -> ApiError | None:
        raw = headers.get(b"content-length", b"")
        if not raw.isdigit():
            return None
        cap = body_cap(path)
        if int(raw) <= cap:
            return None
        mb = cap // _MIB
        return ApiError(
            413,
            "upload_exceeds_value_mb_cap",
            f"upload exceeds {mb} MB cap",
            value=mb,
        )

    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, exc: ApiError) -> None:
        from pycaret_server.errors import api_error_handler

        exc.headers = {**(exc.headers or {}), "Connection": "close"}
        if scope["path"].startswith(("/api/2.0/mlflow/", "/api/3.0/mlflow/", "/api/2.0/mlflow-artifacts/")):
            # The protocol's own error body for the clients that speak it.
            from pycaret_server.api.tracking_compat import _error

            response = _error(exc.status_code, exc.detail, exc.headers, getattr(exc, "code", None))
        else:
            response = await api_error_handler(Request(scope), exc)
        await response(scope, receive, send)
