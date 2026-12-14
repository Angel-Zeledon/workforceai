"""Public sales contact form: ``POST /api/v1/public/contact`` (no auth).

Posted by the marketing landing. Layers against abuse: a honeypot field, a
minimum fill time, per-IP and global rate limits, and an acknowledgement that
only goes to the address typed in. The lead is stored first so it survives an
SMTP outage; message bodies are never logged and the audit middleware skips
this route.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy.orm import Session
from starlette.responses import PlainTextResponse

from pycaret_server import mailer
from pycaret_server.config import get_settings
from pycaret_server.db import SalesLead, get_db, get_session
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, enforce_limit

log = logging.getLogger(__name__)

router = APIRouter(prefix="/public", tags=["Public"])

CONTACT_PATH = "/api/v1/public/contact"
TeamSize = Literal["1-5", "6-20", "21-100", "101-500", "500+"]


def _clean(value: str | None) -> str | None:
    """Collapse whitespace (also strips CR/LF) and drop control characters."""
    if value is None:
        return None
    out = " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())
    return out or None


class ContactRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=120)
    company: str = Field(min_length=1, max_length=160)
    email: EmailStr
    role: str | None = Field(default=None, max_length=120)
    team_size: TeamSize
    country: str | None = Field(default=None, max_length=80)
    message: str = Field(min_length=1, max_length=2000)
    # Must be the JSON literal ``true``.
    consent: Literal[True]
    # Honeypot: real visitors never see or fill it.
    website: str | None = Field(default=None, max_length=500)
    # Client clock, epoch milliseconds: when the form was shown / submitted.
    # Their difference (skew-free) must be at least the minimum fill time.
    started_at: int = Field(ge=0)
    submitted_at: int = Field(ge=0)

    @field_validator("consent", mode="before")
    @classmethod
    def _consent_is_json_true(cls, v: object) -> object:
        if v is not True:
            raise ValueError("consent must be the boolean true")
        return v

    @field_validator("name", "company", "role", "country")
    @classmethod
    def _single_line(cls, v: str | None) -> str | None:
        return _clean(v)

    @field_validator("name", "company")
    @classmethod
    def _not_blank(cls, v: str | None) -> str | None:
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("message")
    @classmethod
    def _message(cls, v: str) -> str:
        v = "".join(c for c in v if c.isprintable() or c in "\n\t").strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ContactResponse(BaseModel):
    status: Literal["received"] = "received"


def _sales_message(lead: SalesLead) -> tuple[str, str, str]:
    subject = f"New sales lead: {lead.company} ({lead.team_size})"
    rows = [
        ("Name", lead.name),
        ("Company", lead.company),
        ("Email", lead.email),
        ("Role", lead.role or "-"),
        ("Team size", lead.team_size),
        ("Country", lead.country or "-"),
    ]
    text = "\n".join(f"{k}: {v}" for k, v in rows) + f"\n\nMessage:\n{lead.message}\n"
    page = mailer.render_html(
        heading="New sales lead",
        paragraphs=[f"{k}: {v}" for k, v in rows] + ["Message:", *lead.message.split("\n")],
    )
    return subject, text, page


def _ack_message(name: str) -> tuple[str, str, str]:
    subject = "We received your message to mymlflow"
    first = name.split(" ")[0]
    line = "Thanks - our sales team will reply within one business day."
    text = f"Hi {first},\n\n{line}\n\nmlflow\n"
    page = mailer.render_html(heading="Thanks for getting in touch", paragraphs=[line])
    return subject, text, page


def notify(lead_id: str) -> None:
    """Send the sales email and the acknowledgement for a stored lead."""
    db = get_session()
    try:
        lead = db.get(SalesLead, lead_id)
        if lead is None:
            return
        subject, text, page = _sales_message(lead)
        sent = mailer.send_email(
            get_settings().sales_email, subject, text, page, reply_to=lead.email
        )
        if sent:
            lead.notified_at = datetime.now(UTC)
            db.commit()
        ack_subject, ack_text, ack_page = _ack_message(lead.name)
        mailer.send_email(lead.email, ack_subject, ack_text, ack_page)
    except Exception as exc:  # noqa: BLE001 - never surface mail trouble; the lead is stored
        log.error("contact notification failed: %s", type(exc).__name__)
    finally:
        db.close()


@router.post(
    "/contact",
    response_model=ContactResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Contact sales",
    responses={429: {"description": "Too many requests from this address."}},
)
def contact_sales(
    body: ContactRequest,
    request: Request,
    background: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
) -> ContactResponse:
    """Send a sales enquiry. No authentication; used by the marketing site."""
    settings = get_settings()
    ip = client_ip(request, settings)
    enforce_limit(request, "contact:hour", ip, settings.rate_limit_contact_ip_hour, 3600)
    enforce_limit(request, "contact:day", ip, settings.rate_limit_contact_ip_day, 86400)
    enforce_limit(request, "contact:global", "all", settings.rate_limit_contact_global_day, 86400)

    if body.website:
        # Bot: look like success, store and send nothing.
        return ContactResponse()
    if body.submitted_at - body.started_at < settings.contact_min_fill_seconds * 1000:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "that_was_too_fast_please_check_the",
            "that was too fast; please check the form and try again",
        )

    lead = SalesLead(
        name=body.name,
        company=body.company,
        email=str(body.email).strip().lower(),
        role=body.role,
        team_size=body.team_size,
        country=body.country,
        message=body.message,
        consent_at=datetime.now(UTC),
        ip_hash=hashlib.sha256(ip.encode()).hexdigest(),
    )
    db.add(lead)
    db.commit()
    background.add_task(notify, lead.id)
    return ContactResponse()


class ContactCorsMiddleware:
    """CORS for :data:`CONTACT_PATH` only, for ``contact_cors_origins``.

    Pure ASGI. Answers the preflight itself and adds the allow-origin header
    to the real response. No credentials: the form sends no cookies.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") != CONTACT_PATH:
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin")
        allowed = origin is not None and origin in get_settings().contact_cors_origins
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            if allowed:
                resp = PlainTextResponse(
                    "OK",
                    headers={
                        "Access-Control-Allow-Origin": origin or "",
                        "Access-Control-Allow-Methods": "POST, OPTIONS",
                        "Access-Control-Allow-Headers": "content-type",
                        "Access-Control-Max-Age": "600",
                        "Vary": "Origin",
                    },
                )
            else:
                resp = PlainTextResponse("Disallowed CORS origin", status_code=400)
            await resp(scope, receive, send)
            return

        async def send_with_cors(message: Any) -> None:
            if message["type"] == "http.response.start" and allowed:
                hdrs = list(message.get("headers", []))
                hdrs.append((b"access-control-allow-origin", (origin or "").encode()))
                hdrs.append((b"vary", b"Origin"))
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_with_cors)
