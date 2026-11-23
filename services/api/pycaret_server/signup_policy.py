"""Who may open a free account on a hosted server (abuse protection).

Plan limits are per person, so one mailbox should not become many people:

- **Aliases.** ``name+anything@host`` is the same mailbox as ``name@host``,
  and Gmail also ignores dots. A sign-up whose mailbox already has an account
  is handled exactly like a taken address (same 202 answer; the owner gets
  the "someone tried to sign up" notice).
- **Throwaway domains.** A short built-in list plus
  ``PYCARET_SIGNUP_BLOCKED_EMAIL_DOMAINS``; refused with a coded 422 that
  says nothing about existing accounts.

Both apply only while billing is on (hosted); a self-hosted server with open
sign-up is untouched. Google sign-up is exempt: Google vouches for the
mailbox and one Google account is one identity.
"""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import User
from pycaret_server.errors import ApiError

_GMAIL = ("gmail.com", "googlemail.com")

#: Well-known throwaway mailbox providers (their subdomains included).
DISPOSABLE_DOMAINS = frozenset(
    """
    10minutemail.com 10minutemail.net 20minutemail.com 33mail.com anonaddy.me
    burnermail.io byom.de cock.li deadaddress.com discard.email discardmail.com
    dispostable.com dropmail.me easytrashmail.com emailfake.com emailondeck.com
    fakeinbox.com fakemail.net fakemailgenerator.com fexbox.org getairmail.com
    getnada.com grr.la guerrillamail.biz guerrillamail.com guerrillamail.de
    guerrillamail.info guerrillamail.net guerrillamail.org guerrillamailblock.com
    harakirimail.com inboxkitten.com incognitomail.org jetable.org linshiyouxiang.net
    mail-temp.com mail-temporaire.fr mail.tm mailcatch.com maildrop.cc mailinator.com
    mailinator.net mailnesia.com mailnull.com mailpoof.com mailsac.com mailtemp.net
    mailto.plus minuteinbox.com mintemail.com mohmal.com moakt.com mytemp.email
    mytrashmail.com nada.email owlymail.com sharklasers.com smailpro.com spam4.me
    spambox.us spamgourmet.com temp-mail.io temp-mail.org tempail.com tempinbox.com
    tempm.com tempmail.com tempmail.dev tempmail.net tempmailo.com tempr.email
    throwawaymail.com tmpmail.net tmpmail.org trash-mail.com trashmail.com
    trashmail.de trashmail.net yopmail.com yopmail.fr yopmail.net wegwerfmail.de
    zetmail.com 1secmail.com 1secmail.net 1secmail.org
    """.split()
)


def enabled() -> bool:
    return get_settings().billing_enabled


def _split(email: str) -> tuple[str, str]:
    local, _, domain = email.strip().lower().rpartition("@")
    return local, domain


def canonical_email(email: str) -> str:
    """The mailbox behind ``email``: no ``+tag``, and no dots on Gmail."""
    local, domain = _split(email)
    local = local.split("+", 1)[0] or local
    if domain in _GMAIL:
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def mail_key(email: str) -> str:
    """Rate-limit subject of account mail to ``email`` (one per mailbox when hosted)."""
    return canonical_email(email) if enabled() else email.strip().lower()


def check_domain(email: str) -> None:
    """422 for a throwaway mail domain (hosted only)."""
    if not enabled():
        return
    _, domain = _split(email)
    extra = {
        d.strip().lower().lstrip("@.")
        for d in get_settings().signup_blocked_email_domains.replace(";", ",").split(",")
        if d.strip()
    }
    parts = domain.split(".")
    suffixes = {".".join(parts[i:]) for i in range(len(parts) - 1)}
    if suffixes & (DISPOSABLE_DOMAINS | extra):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "email_domain_not_allowed",
            "Temporary email addresses cannot be used. Sign up with a permanent address.",
        )


def existing_account(db: Session, email: str) -> str | None:
    """Address of the account that already owns this mailbox, or ``None``."""
    email = email.strip().lower()
    column = func.lower(User.email)
    exact = db.scalar(select(User.email).where(column == email))
    if exact is not None or not enabled():
        return exact
    local, domain = _split(canonical_email(email))

    def like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    if domain == "gmail.com":
        # Compare without dots on both sides ("a.b+x@gmail.com" -> "ab+x@gmailcom").
        column = func.replace(column, ".", "")
        hosts = [h.replace(".", "") for h in _GMAIL]
    else:
        hosts = [domain]
    clauses = []
    for host in hosts:
        clauses.append(column == f"{local}@{host}")
        clauses.append(column.like(f"{like(local)}+%@{like(host)}", escape="\\"))
    candidates = db.scalars(select(User.email).where(or_(*clauses)).limit(20)).all()
    wanted = canonical_email(email)
    return next((c for c in candidates if canonical_email(c) == wanted), None)
