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
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from pycaret_server.config import get_settings

_log = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pycaret-mail")

_SMTP_TIMEOUT_SECONDS = 10


def email_enabled() -> bool:
    """Whether SMTP is configured (account email features are on)."""
    return bool(get_settings().smtp_host)


def web_base_url() -> str:
    """Base URL of the web app for links in emails (never the request Host)."""
    settings = get_settings()
    base = settings.public_base_url or (settings.cors_origins[0] if settings.cors_origins else "")
    return base.rstrip("/")


def deliver(msg: EmailMessage) -> None:
    """Send one message over SMTP. Raises on failure."""
    settings = get_settings()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=_SMTP_TIMEOUT_SECONDS) as s:
        if settings.smtp_use_tls:
            s.starttls()
        if settings.smtp_username and settings.smtp_password:
            s.login(settings.smtp_username, settings.smtp_password)
        s.send_message(msg)


def send_email(to: str, subject: str, text: str, html_body: str) -> bool:
    """Build and deliver a multipart message; return success, never raise."""
    settings = get_settings()
    if not settings.smtp_host:
        return False
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from or settings.smtp_username or "pycaret@localhost"
        msg["To"] = to
        msg.set_content(text)
        msg.add_alternative(html_body, subtype="html")
        deliver(msg)
        return True
    except Exception:  # noqa: BLE001 - a mail outage must never surface to callers
        _log.exception("failed to send email %r", subject)
        return False


def send_async(to: str, subject: str, text: str, html_body: str) -> None:
    """Queue :func:`send_email` on a small worker pool; never raises."""
    try:
        _executor.submit(send_email, to, subject, text, html_body)
    except Exception:  # noqa: BLE001
        _log.exception("could not queue email %r", subject)


# ------------------------------------------------------------------ templates

_BLUE = "#2563eb"
_FONT = "'Geist Variable', Geist, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


def render_html(*, heading: str, paragraphs: list[str], cta: tuple[str, str] | None = None) -> str:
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
            f"If the button does not work, paste this link into your browser:<br>"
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
        "PyCaret Studio</p>"
        f'<h1 style="margin:0 0 16px;font-size:20px;line-height:1.3;color:#09090b;">'
        f"{html.escape(heading)}</h1>"
        f"{body}{button}"
        "</div></div></body></html>"
    )


def password_reset_message(link: str, ttl_minutes: int) -> tuple[str, str, str]:
    """Return ``(subject, text, html)`` for the reset email."""
    subject = "Reset your PyCaret Studio password"
    intro = "We received a request to reset the password for your PyCaret Studio account."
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
    *, heading: str, lines: list[str], link: str | None, link_label: str = "Open in Studio"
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
