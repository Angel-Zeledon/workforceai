"""Email verification for self-service accounts (tokens, mail, the gate rule).

Design (see ``task-everify-report.md``):

- A verification link carries a random token; only its SHA-256 is stored,
  together with the address it was sent to. It works once, for 24 hours by
  default, and only the newest link of a user works.
- Redeeming a link needs the account's own signed-in session as well as the
  token (``POST /auth/verify-email``). Inbox control alone is not enough, so
  somebody who registers a victim's address first cannot get it verified by
  the victim clicking a link: the victim never knows that password, and a
  password reset (inbox control + new password + every session revoked)
  verifies the address instead.
- Unverified users may sign in; every authenticated route except ``GET
  /auth/me``, verify and resend answers 403 ``email_unverified`` (enforced
  in :func:`pycaret_server.auth.deps.get_current_user`).

Tokens and links never reach the logs: failures log the exception type.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.config import get_settings
from pycaret_server.db import EmailVerificationToken, User, get_session

_log = logging.getLogger(__name__)

#: ``detail.code`` of the 403 an unverified user gets from gated routes.
UNVERIFIED_CODE = "email_unverified"


def verification_required() -> bool:
    """Whether unverified accounts are gated right now.

    Needs the setting on *and* working account email: without SMTP nobody
    could ever verify, so dev installs without mail are not gated (a startup
    warning says so, and prod refuses to boot in that state).
    """
    return get_settings().email_verification_enabled() and mailer.email_enabled()


def is_pending(user: User) -> bool:
    """True when ``user`` must verify before using the app."""
    return user.email_verified_at is None and verification_required()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _issue(db: Session, user: User) -> str:
    """Store a fresh token for ``user`` (older ones invalidated); return the plaintext."""
    now = datetime.now(UTC)
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(EmailVerificationToken)
        .where(EmailVerificationToken.expires_at < now - timedelta(days=1))
        .execution_options(synchronize_session=False)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            email=user.email.lower(),
            token_hash=hash_token(token),
            expires_at=now + timedelta(hours=get_settings().email_verification_ttl_hours),
        )
    )
    return token


def send_verification(user_id: str) -> None:
    """Background task: mint a link for an unverified user and mail it.

    Own DB session; every failure is logged (type only) and swallowed.
    """
    try:
        with get_session() as db:
            user = db.get(User, user_id)
            if user is None or not user.is_active or user.email_verified_at is not None:
                return
            token = _issue(db, user)
            db.commit()
            to = user.email
        link = f"{mailer.web_base_url()}/verify-email?token={token}"
        subject, text, page = mailer.verification_message(
            link, get_settings().email_verification_ttl_hours
        )
        mailer.send_email(to, subject, text, page)
    except Exception as exc:  # noqa: BLE001 - nothing here may reach the caller
        _log.error("verification email failed: %s", type(exc).__name__)


def notify_existing_signup(email: str) -> None:
    """Background task: tell the owner of ``email`` that someone tried to sign up.

    Sent for verified and unverified accounts alike, with sign-in and reset
    links but no verification token (verifying needs the password anyway).
    """
    try:
        with get_session() as db:
            user = db.scalar(select(User).where(func.lower(User.email) == email))
            if user is None or not user.is_active:
                return
            to = user.email
        subject, text, page = mailer.account_exists_message(mailer.web_base_url())
        mailer.send_email(to, subject, text, page)
    except Exception as exc:  # noqa: BLE001
        _log.error("sign-up notice failed: %s", type(exc).__name__)


def consume(db: Session, user: User, token: str) -> bool:
    """Redeem ``token`` for ``user``; True on success (caller commits).

    One conditional UPDATE claims the token (unused, unexpired, issued to
    this user for their current address), so a token works exactly once.
    """
    now = datetime.now(UTC)
    claimed = db.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.token_hash == hash_token(token),
            EmailVerificationToken.user_id == user.id,
            EmailVerificationToken.email == user.email.lower(),
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        return False
    mark_verified(db, user, now)
    return True


def mark_verified(db: Session, user: User, now: datetime | None = None) -> None:
    """Record ``user``'s address as verified and retire their open links."""
    now = now or datetime.now(UTC)
    if user.email_verified_at is None:
        user.email_verified_at = now
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )


def notify_password_changed(to: str, *, how: str) -> None:
    """Queue the "your password was changed" security notice (never raises)."""
    if not mailer.email_enabled():
        return
    try:
        when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        subject, text, page = mailer.password_changed_message(
            mailer.web_base_url(), how=how, when=when
        )
        mailer.send_async(to, subject, text, page)
    except Exception as exc:  # noqa: BLE001
        _log.error("password notice failed: %s", type(exc).__name__)
