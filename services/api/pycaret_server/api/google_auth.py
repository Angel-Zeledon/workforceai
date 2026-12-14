"""Sign in with Google routes (``/auth/google/start`` and ``/callback``).

Browser navigations, not JSON calls: both answer redirects. All logic lives
in :mod:`pycaret_server.google_auth`. Errors go back to ``/login`` or
``/signup`` as ``?google_error=<code>``; success lands on
``/auth/google/callback#rt=<refresh token>``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from pycaret_server import google_auth as g
from pycaret_server import sso
from pycaret_server.auth import create_refresh_token
from pycaret_server.db import Session as UserSession
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import limit_by_ip

router = APIRouter(prefix="/auth/google", tags=["auth"])
_log = logging.getLogger(__name__)

_LIMIT = Depends(limit_by_ip("login", "rate_limit_login_ip", "rate_limit_login_window_seconds"))


def _not_configured() -> ApiError:
    return ApiError(
        status.HTTP_404_NOT_FOUND,
        "google_sign_in_is_not_configured",
        "Google sign-in is not configured",
    )


def _redirect(path: str) -> RedirectResponse:
    r = RedirectResponse(g.public_base() + path, status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


def _fail(code: str, intent: str) -> RedirectResponse:
    page = "/signup" if intent == "signup" else "/login"
    r = _redirect(f"{page}?{urlencode({'google_error': code})}")
    r.delete_cookie(g.COOKIE_NAME, path=g.COOKIE_PATH)
    return r


@router.get("/start", dependencies=[_LIMIT], include_in_schema=True)
def start(
    intent: Annotated[str, Query(pattern="^(login|signup)$")] = "login",
    terms: Annotated[bool, Query()] = False,
) -> RedirectResponse:
    """Redirect to Google. ``terms`` records that the page showed the terms notice."""
    if not g.is_enabled():
        raise _not_configured()
    flow = g.new_flow(intent, terms)
    r = RedirectResponse(g.authorization_url(flow), status_code=status.HTTP_302_FOUND)
    r.headers["Cache-Control"] = "no-store"
    r.set_cookie(
        g.COOKIE_NAME,
        g.encode_flow(flow),
        max_age=g.FLOW_TTL_SECONDS,
        path=g.COOKIE_PATH,
        httponly=True,
        secure=g.cookie_secure(),
        samesite="lax",  # the callback is a top-level GET from Google
    )
    return r


@router.get("/callback", dependencies=[_LIMIT])
def callback(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    if not g.is_enabled():
        raise _not_configured()
    cookie = request.cookies.get(g.COOKIE_NAME)
    intent = g.peek_intent(cookie)
    try:
        flow = g.decode_flow(cookie, state)
        if error or not code:
            # Most often the person pressed "Cancel" at Google.
            raise g.GoogleAuthError("cancelled", f"provider error: {error or 'no code'}")
        identity = g.exchange_code(code, flow)
        user = g.resolve_user(db, identity, terms_accepted=flow.terms)
        if sso.password_login_blocked(db, user):
            raise g.GoogleAuthError("sso_required", "workspace enforces single sign-on")
        from pycaret_server import mfa as mfa_core

        if mfa_core.has_factor(db, user.id):
            # The account has a second factor: the web app asks for it, then
            # exchanges this proof at POST /auth/login/mfa for the session.
            db.commit()  # a just-provisioned account keeps its row
            pending = mfa_core.issue_mfa_token(user.id, user.token_version or 0, "google")
            r = _redirect(
                "/auth/google/callback#"
                + urlencode({"mfa_token": pending, "methods": ",".join(mfa_core.methods(db, user.id))})
            )
            r.delete_cookie(g.COOKIE_NAME, path=g.COOKIE_PATH)
            return r
        now = datetime.now(UTC)
        user.last_login_at = now
        plain, token_hash, expires_at = create_refresh_token()
        db.add(
            UserSession(
                user_id=user.id,
                refresh_token_hash=token_hash,
                expires_at=expires_at,
                mfa=False,
                auth_method="google",
            )
        )
        db.commit()
    except g.GoogleAuthError as e:
        db.rollback()
        _log.info("google sign-in refused: %s (%s)", e.code, e.detail)
        return _fail(e.code, intent)
    r = _redirect(f"/auth/google/callback#{urlencode({'rt': plain})}")
    r.delete_cookie(g.COOKIE_NAME, path=g.COOKIE_PATH)
    return r
