"""Outbound account email (stdlib ``smtplib``), plain-text + HTML.

Enabled exactly when ``PYCARET_SMTP_HOST`` is set. Sending never raises and
never runs on the request thread: callers use :func:`send_async` (or FastAPI
``BackgroundTasks`` with :func:`send_email`). :func:`deliver` is the single
SMTP boundary, which tests replace with a fake.
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
import threading
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr

from pycaret_server.config import get_settings

_log = logging.getLogger(__name__)

# Created on first use and dropped by :func:`shutdown`, so an app that is
# started again in the same process (tests, embedded use) gets a fresh pool
# instead of a dead one that silently refuses every send.
_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()

_SMTP_TIMEOUT_SECONDS = 10


def email_enabled() -> bool:
    """Whether account email is on: SMTP host set AND a public web base URL."""
    settings = get_settings()
    return bool(settings.smtp_host and settings.public_base_url)


def web_base_url() -> str:
    """Base URL of the web app for links in emails (never the request Host)."""
    return (get_settings().public_base_url or "").rstrip("/")


def _get_executor() -> ThreadPoolExecutor:
    """Return the live worker pool, creating it if there is none."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pycaret-mail")
        return _executor


def shutdown() -> None:
    """Drop queued sends and stop the worker pool (app shutdown).

    The next :func:`send_async` starts a new pool, so a second app lifespan
    in the same process still sends mail.
    """
    global _executor
    with _executor_lock:
        executor, _executor = _executor, None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def deliver(msg: EmailMessage) -> None:
    """Send one message over SMTP. Raises on failure."""
    settings = get_settings()
    host = settings.smtp_host or ""
    # Always verify the server certificate and hostname.
    context = ssl.create_default_context()
    encrypted = settings.smtp_ssl or settings.smtp_use_tls
    has_login = bool(settings.smtp_username and settings.smtp_password)
    if has_login and not encrypted and host not in _LOOPBACK:
        raise RuntimeError("refusing SMTP login over an unencrypted connection")
    if settings.smtp_ssl:
        client: smtplib.SMTP = smtplib.SMTP_SSL(
            host, settings.smtp_port, timeout=_SMTP_TIMEOUT_SECONDS, context=context
        )
    else:
        client = smtplib.SMTP(host, settings.smtp_port, timeout=_SMTP_TIMEOUT_SECONDS)
    with client as s:
        if settings.smtp_use_tls and not settings.smtp_ssl:
            s.starttls(context=context)
        if has_login:
            s.login(settings.smtp_username, settings.smtp_password)
        s.send_message(msg)


def _from_header(address: str) -> str:
    """Add the ``PYCARET_SMTP_FROM_NAME`` display name to a bare From address."""
    name = (get_settings().smtp_from_name or "").strip()
    if not name or "<" in address:
        return address  # already "Name <addr>", or no name configured
    return formataddr((name, address))


def send_email(
    to: str,
    subject: str,
    text: str,
    html_body: str,
    *,
    reply_to: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
) -> bool:
    """Build and deliver a multipart message; return success, never raise."""
    settings = get_settings()
    if not settings.smtp_host:
        return False
    # ``.invalid`` is reserved and never deliverable (RFC 2606): demo and
    # deleted accounts live there, so never hand those to the relay.
    if to.strip().lower().rstrip(">").endswith(".invalid"):
        return False
    try:
        msg = EmailMessage()
        msg["Subject"] = " ".join(subject.split())[:200]
        msg["From"] = _from_header(
            settings.smtp_from or settings.smtp_username or "mlflow@localhost"
        )
        msg["To"] = to
        if reply_to:
            # Callers pass a validated bare address; refuse anything that
            # could smuggle a header (EmailMessage would also raise).
            if reply_to != "".join(reply_to.split()) or any(c in reply_to for c in ",;<>"):
                raise ValueError("invalid reply-to")
            msg["Reply-To"] = reply_to
        msg.set_content(text)
        msg.add_alternative(html_body, subtype="html")
        for filename, mime, data in attachments or []:
            maintype, _, subtype = mime.partition("/")
            msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
        deliver(msg)
        return True
    except Exception as exc:  # noqa: BLE001 - a mail outage must never surface to callers
        # Type only: recipient-refused errors would put addresses in the logs.
        _log.error("failed to send email %r: %s", subject[:80], type(exc).__name__)
        return False


def send_async(to: str, subject: str, text: str, html_body: str) -> None:
    """Queue :func:`send_email` on a small worker pool; never raises.

    A pool shut down between lookup and submit (a concurrent
    :func:`shutdown`) is replaced once; if the send still cannot be queued
    the mail is dropped with an error in the log, never silently.
    """
    for _attempt in range(2):
        try:
            _get_executor().submit(send_email, to, subject, text, html_body)
            return
        except RuntimeError:
            # "cannot schedule new futures after shutdown": the pool we got
            # was shut down under us; the next _get_executor() makes a new one.
            continue
        except Exception as exc:  # noqa: BLE001
            _log.error("could not queue email %r: %s", subject[:80], type(exc).__name__)
            return
    _log.error("could not queue email %r: the mail worker pool is shut down", subject[:80])


# ------------------------------------------------------------------ templates

_BLUE = "#2563eb"
_FONT = "'Geist Variable', Geist, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


_BRAND = "mymlflow"


def render_html(
    *,
    heading: str,
    paragraphs: list[str],
    cta: tuple[str, str] | None = None,
    brand: str = _BRAND,
    link_hint: str = "If the button does not work, paste this link into your browser:",
) -> str:
    """Studio v2 card layout: gradient bar, white card, blue primary button."""
    body = "".join(
        f'<p style="margin:0 0 16px;font-size:15px;line-height:1.55;color:#3f3f46;">'
        f"{html.escape(p)}</p>"
        for p in paragraphs
    )
    button = ""
    if cta is not None:
        label, url = cta
        button = (
            f'<p style="margin:24px 0;"><a href="{html.escape(url, quote=True)}" '
            f'style="display:inline-block;background:{_BLUE};color:#ffffff;text-decoration:none;'
            f'font-weight:600;font-size:15px;padding:10px 18px;border-radius:8px;">'
            f"{html.escape(label)}</a></p>"
            f'<p style="margin:0 0 16px;font-size:13px;line-height:1.5;color:#71717a;">'
            f"{html.escape(link_hint)}<br>"
            f'<span style="word-break:break-all;">{html.escape(url)}</span></p>'
        )
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f7f7f8;'
        f'font-family:{_FONT};">'
        '<div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #ececef;'
        'border-radius:12px;overflow:hidden;">'
        '<div style="height:6px;background:linear-gradient(135deg,#2563eb,#06b6d4);"></div>'
        '<div style="padding:28px;">'
        '<p style="margin:0 0 20px;font-size:13px;font-weight:600;color:#71717a;">'
        f"{html.escape(brand)}</p>"
        f'<h1 style="margin:0 0 16px;font-size:20px;line-height:1.3;color:#09090b;">'
        f"{html.escape(heading)}</h1>"
        f"{body}{button}"
        "</div></div></body></html>"
    )


def password_reset_message(link: str, ttl_minutes: int) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the reset email."""
    subject = "Reset your mymlflow password"
    intro = "We received a request to reset the password for your mymlflow account."
    expiry = f"This link works once and expires in {ttl_minutes} minutes."
    ignore = "If you did not ask for this, you can ignore this email; your password stays the same."
    text = f"{intro}\n\nReset your password: {link}\n\n{expiry}\n{ignore}\n"
    page = render_html(
        heading="Reset your password",
        paragraphs=[intro, expiry, ignore],
        cta=("Choose a new password", link),
    )
    return subject, text, page


def notification_message(
    *, heading: str, lines: list[str], link: str | None, link_label: str = "Open in mymlflow"
) -> tuple[str, str]:
    """Return ``(text, html)`` for a notification email."""
    footer = "You can change these emails under Account settings > Notifications."
    text = "\n".join(lines) + (f"\n\n{link_label}: {link}" if link else "") + f"\n\n{footer}\n"
    page = render_html(
        heading=heading,
        paragraphs=[*lines, footer],
        cta=(link_label, link) if link else None,
    )
    return text, page


def verification_message(link: str, ttl_hours: int) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the verify-your-email message."""
    subject = "Verify your email for mymlflow"
    intro = "Confirm that this is your email address to finish setting up your mymlflow account. You may be asked to sign in first."
    expiry = f"This link works once and expires in {ttl_hours} hours."
    ignore = "If you did not create an account, you can ignore this email."
    text = f"{intro}\n\nVerify your email: {link}\n\n{expiry}\n{ignore}\n"
    page = render_html(
        brand=_BRAND,
        heading="Verify your email",
        paragraphs=[intro, expiry, ignore],
        cta=("Verify email", link),
    )
    return subject, text, page


def account_exists_message(base_url: str) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` sent when someone signs up with a taken address.

    Sign-up answers the same for new and existing addresses, so this mail is
    how the owner of an existing account learns about the attempt.
    """
    subject = "Sign-up attempt for your mymlflow account"
    intro = (
        "Someone tried to create a mymlflow account with this email address, "
        "but an account already exists for it."
    )
    sign_in = f"{base_url}/login"
    reset = f"{base_url}/forgot-password"
    hint = f"If it was you, sign in instead. Forgot your password? Reset it at {reset}"
    ignore = "If it was not you, you can ignore this email; nothing was changed."
    text = f"{intro}\n\nSign in: {sign_in}\n\n{hint}\n{ignore}\n"
    page = render_html(
        brand=_BRAND,
        heading="You already have an account",
        paragraphs=[intro, hint, ignore],
        cta=("Sign in", sign_in),
    )
    return subject, text, page


def password_changed_message(base_url: str, *, how: str, when: str) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the password-changed security notice.

    ``how`` is ``"changed"`` (from Account settings) or ``"reset"`` (from a
    reset link); ``when`` is a human-readable UTC timestamp.
    """
    subject = "Your mymlflow password was changed"
    if how == "reset":
        intro = f"The password for your mymlflow account was reset with an email link on {when}."
    else:
        intro = f"The password for your mymlflow account was changed on {when}."
    sessions = "Other signed-in sessions were signed out. API keys keep working."
    reset = f"{base_url}/forgot-password"
    warn = f"If you did not do this, reset your password now and review your API keys: {reset}"
    text = f"{intro}\n\n{sessions}\n\n{warn}\n"
    page = render_html(
        brand=_BRAND,
        heading="Your password was changed",
        paragraphs=[
            intro,
            sessions,
            "If you did not do this, reset your password now and review your API keys.",
        ],
        cta=("Reset password", reset),
    )
    return subject, text, page
