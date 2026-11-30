"""Academy API for learning.mymlflow.com: ``/api/v1/academy``.

Learners (name + email proved with a 6-digit emailed code, no password),
optional course progress, a server-graded certification exam and verifiable
certificates (PDF, emailed on pass). Learners are not
app users: their opaque ``lrn_`` tokens are checked only here, and app
tokens are never accepted here. Design and format:
``docs/superpowers/specs/2026-11-22-academy-design.md``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse, PlainTextResponse

from pycaret_server import mailer
from pycaret_server.academy import exams
from pycaret_server.academy.catalog import Course, courses, get_course
from pycaret_server.academy.mail import certificate_message, code_message
from pycaret_server.academy.pdf import certificate_text, render_certificate_pdf
from pycaret_server.config import Settings, get_settings
from pycaret_server.db import (
    AcademyCertificate,
    AcademyExamAttempt,
    AcademyExamStart,
    AcademyLearner,
    AcademyLoginToken,
    AcademyProgress,
    AcademySession,
    get_db,
)
from pycaret_server.ratelimit import client_ip, enforce_limit, normalize_email

log = logging.getLogger(__name__)

ACADEMY_PREFIX = "/api/v1/academy"
TOKEN_PREFIX = "lrn_"
#: Seconds a submit is still accepted after the exam timer ran out (network lag).
SUBMIT_GRACE_SECONDS = 60
_CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32

Locale = Literal["en", "es"]
DB = Annotated[Session, Depends(get_db)]


def _require_enabled() -> None:
    if not get_settings().academy_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(prefix="/academy", tags=["Academy"], dependencies=[Depends(_require_enabled)])


# ------------------------------------------------------------------ helpers


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes; every stored time is UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _error(code: int, slug: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(code, {"code": slug, "message": message, **extra})


def _clean_name(value: str) -> str:
    """One printable line: no control, format (bidi, zero-width) or surrogate
    characters, single spaces."""
    kept = "".join(c for c in value if unicodedata.category(c)[0] != "C")
    return " ".join(kept.split())


def _window(settings: Settings) -> int:
    return settings.rate_limit_academy_auth_window_seconds


def _verify_url(settings: Settings, locale: str, code: str) -> str:
    # Public page in the StockAI format: /training/certificate/<ID> (en) or
    # /capacitacion/certificado/<ID> (es), not under the /es prefix.
    base = settings.academy_site_url.rstrip("/")
    if locale == "es":
        return f"{base}/capacitacion/certificado/{code}"
    return f"{base}/training/certificate/{code}"


def _course_or_404(course_id: str) -> Course:
    course = get_course(course_id)
    if course is None:
        raise _error(status.HTTP_404_NOT_FOUND, "course_not_found", "No such course.")
    return course


def _limit_write(request: Request, learner: AcademyLearner) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "academy-write",
        learner.id,
        s.rate_limit_academy_write,
        s.rate_limit_academy_write_window_seconds,
    )


# ------------------------------------------------------------------ schemas


class CodeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    locale: Locale = "en"

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = _clean_name(v)
        if not v:
            raise ValueError("must not be blank")
        return v


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: EmailStr
    code: str = Field(min_length=4, max_length=12)


class CheckInbox(BaseModel):
    status: Literal["check_inbox"] = "check_inbox"
    expires_in_minutes: int


class LearnerOut(BaseModel):
    name: str
    email: str
    locale: str
    created_at: datetime


class SessionOut(BaseModel):
    token: str
    expires_at: datetime
    learner: LearnerOut


class PatchMe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    locale: Locale | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = _clean_name(v)
        if not v:
            raise ValueError("must not be blank")
        return v


class StartAttempt(BaseModel):
    model_config = ConfigDict(extra="ignore")

    locale: Locale | None = None


class SubmitAttempt(BaseModel):
    answers: dict[Annotated[str, Field(max_length=8)], list[Annotated[str, Field(max_length=2)]]]

    @field_validator("answers")
    @classmethod
    def _bounded(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        if len(v) > 200 or any(len(x) > 10 for x in v.values()):
            raise ValueError("too many answers")
        return v


def _learner_out(learner: AcademyLearner) -> LearnerOut:
    return LearnerOut(
        name=learner.name,
        email=learner.email,
        locale=learner.locale,
        created_at=_aware(learner.created_at),
    )


# ------------------------------------------------------------------ learner auth


def current_learner(request: Request, db: DB) -> AcademyLearner:
    """The learner of a valid ``Authorization: Bearer lrn_...`` session; 401 otherwise."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "sign in to the learning site again",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        raise unauthorized
    session = db.scalar(select(AcademySession).where(AcademySession.token_hash == _hash(token)))
    if session is None or session.revoked_at is not None or _aware(session.expires_at) <= _now():
        raise unauthorized
    learner = db.get(AcademyLearner, session.learner_id)
    if learner is None or learner.email_verified_at is None:
        raise unauthorized
    request.state.academy_session_id = session.id
    return learner


Learner = Annotated[AcademyLearner, Depends(current_learner)]


def _require_mail(settings: Settings) -> None:
    if not settings.smtp_host:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "email_unavailable",
            "Email is temporarily unavailable, so codes and certificates cannot be sent.",
        )


def _code_hash(email: str, code: str) -> str:
    """Keyed hash of an email code (a 6-digit code alone would be trivial to reverse)."""
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"academy-code:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _email_hash(email: str) -> str:
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, f"academy-start:{email}".encode(), hashlib.sha256).hexdigest()


def _issue_code(db: Session, learner: AcademyLearner, pending_name: str | None) -> str:
    """A fresh 6-digit code for ``learner``; earlier codes stop working."""
    db.execute(
        delete(AcademyLoginToken)
        .where(AcademyLoginToken.learner_id == learner.id)
        .execution_options(synchronize_session=False)
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        AcademyLoginToken(
            learner_id=learner.id,
            token_hash=_code_hash(learner.email, code),
            pending_name=pending_name,
            expires_at=_now() + timedelta(minutes=get_settings().academy_code_ttl_minutes),
        )
    )
    return code


def _send_code(email: str, name: str, locale: str, code: str) -> bool:
    subject, text, page = code_message(
        locale=locale,
        name=name,
        code=code,
        ttl_minutes=get_settings().academy_code_ttl_minutes,
    )
    return mailer.send_email(email, subject, text, page)


def _limit_auth(request: Request, settings: Settings, email: str) -> None:
    ip = client_ip(request, settings)
    window = _window(settings)
    enforce_limit(request, "academy-auth", ip, settings.rate_limit_academy_auth_ip, window)
    enforce_limit(
        request,
        "academy-mail",
        email,
        settings.rate_limit_academy_mail_email,
        settings.rate_limit_academy_mail_email_window_seconds,
    )
    enforce_limit(
        request, "academy-mail-global", "all", settings.rate_limit_academy_mail_global, window
    )


_LIMITED = {429: {"description": "Too many requests; see Retry-After."}}


@router.post(
    "/auth/code",
    response_model=CheckInbox,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a 6-digit code (name + email)",
    responses={
        502: {"description": "The code could not be sent to that address."},
        503: {"description": "No mail transport configured."},
        **_LIMITED,
    },
)
def request_code(body: CodeRequest, request: Request, db: DB) -> CheckInbox:
    """Same answer for new and existing addresses (both get a code mailed). The
    name rides on the code and is applied only once the code is entered right.
    The mail is sent here, not in the background: a learner waiting for a code
    that was never sent is told so (502)."""
    settings = get_settings()
    _require_mail(settings)
    email = normalize_email(str(body.email))
    _limit_auth(request, settings, email)
    learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
    if learner is None:
        learner = AcademyLearner(email=email, name=body.name, locale=body.locale)
        db.add(learner)
        try:
            db.flush()
        except IntegrityError:  # the same address asked concurrently
            db.rollback()
            learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
            if learner is None:  # pragma: no cover - deleted in between
                return CheckInbox(expires_in_minutes=settings.academy_code_ttl_minutes)
    code = _issue_code(db, learner, body.name)
    db.commit()
    if not _send_code(email, body.name, body.locale, code):
        raise _error(
            status.HTTP_502_BAD_GATEWAY,
            "email_failed",
            "The code could not be sent to that address.",
        )
    return CheckInbox(expires_in_minutes=settings.academy_code_ttl_minutes)


@router.post(
    "/auth/verify",
    response_model=SessionOut,
    summary="Exchange the emailed code for a session",
    responses={400: {"description": "Invalid or expired code."}, **_LIMITED},
)
def verify(body: VerifyRequest, request: Request, db: DB) -> SessionOut:
    settings = get_settings()
    enforce_limit(
        request,
        "academy-verify",
        client_ip(request, settings),
        settings.rate_limit_academy_verify_ip,
        _window(settings),
    )
    now = _now()
    email = normalize_email(str(body.email))
    enforce_limit(
        request,
        "academy-verify-email",
        email,
        settings.rate_limit_academy_verify_email,
        _window(settings),
    )
    invalid = _error(
        status.HTTP_400_BAD_REQUEST,
        "invalid_code",
        "This code is invalid or expired. Ask for a new one.",
    )
    learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
    row = (
        db.scalar(
            select(AcademyLoginToken)
            .where(
                AcademyLoginToken.learner_id == learner.id,
                AcademyLoginToken.used_at.is_(None),
                AcademyLoginToken.expires_at > now,
                AcademyLoginToken.attempts < settings.academy_code_max_attempts,
            )
            .order_by(AcademyLoginToken.created_at.desc())
        )
        if learner is not None
        else None
    )
    if row is None:
        raise invalid
    # Spend a guess BEFORE comparing, in one conditional UPDATE: parallel guesses
    # cannot all pass a stale "attempts < max" read, so at most max_attempts
    # comparisons ever happen per code.
    spent = db.execute(
        update(AcademyLoginToken)
        .where(
            AcademyLoginToken.id == row.id,
            AcademyLoginToken.used_at.is_(None),
            AcademyLoginToken.expires_at > now,
            AcademyLoginToken.attempts < settings.academy_code_max_attempts,
        )
        .values(attempts=AcademyLoginToken.attempts + 1)
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    if spent != 1 or not hmac.compare_digest(row.token_hash, _code_hash(email, body.code.strip())):
        raise invalid
    # Burn the code once, so two racing verifies cannot both win.
    claimed = db.execute(
        update(AcademyLoginToken)
        .where(AcademyLoginToken.id == row.id, AcademyLoginToken.used_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise invalid
    if learner.email_verified_at is None:
        learner.email_verified_at = now
    if row.pending_name:
        learner.name = _clean_name(row.pending_name) or learner.name
    learner.last_login_at = now
    # One live session per learner: a new sign-in revokes the older tokens.
    db.execute(
        delete(AcademySession)
        .where(AcademySession.learner_id == learner.id)
        .execution_options(synchronize_session=False)
    )
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires = now + timedelta(days=settings.academy_session_ttl_days)
    db.add(AcademySession(learner_id=learner.id, token_hash=_hash(token), expires_at=expires))
    db.commit()
    return SessionOut(token=token, expires_at=expires, learner=_learner_out(learner))


@router.post("/auth/signout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out")
def signout(request: Request, learner: Learner, db: DB) -> Response:
    db.execute(
        update(AcademySession)
        .where(AcademySession.id == request.state.academy_session_id)
        .values(revoked_at=_now())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ profile


@router.get("/me", response_model=LearnerOut, summary="The signed-in learner")
def me(learner: Learner) -> LearnerOut:
    return _learner_out(learner)


@router.patch("/me", response_model=LearnerOut, summary="Change name or language")
def patch_me(body: PatchMe, learner: Learner, db: DB) -> LearnerOut:
    """Certificates already issued keep the name they were issued with."""
    if body.name is not None:
        learner.name = body.name
    if body.locale is not None:
        learner.locale = body.locale
    db.commit()
    return _learner_out(learner)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, summary="Delete the learner account")
def delete_me(learner: Learner, db: DB) -> Response:
    """Deletes progress, attempts and certificates too; their codes stop verifying."""
    for model in (
        AcademyCertificate,
        AcademyExamAttempt,
        AcademyProgress,
        AcademySession,
        AcademyLoginToken,
    ):
        db.execute(
            delete(model)
            .where(model.learner_id == learner.id)
            .execution_options(synchronize_session=False)
        )
    db.delete(learner)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ catalog + progress


def _rules(course: Course) -> dict[str, Any]:
    r = course.exam
    return {
        "questions": r.questions,
        "pass_score": r.pass_score,
        "time_limit_minutes": r.time_limit_minutes,
        "max_attempts": r.max_attempts,
        "attempt_window_hours": r.attempt_window_hours,
    }


@router.get("/courses", summary="Published courses (structure and exam rules)")
def list_courses() -> dict[str, Any]:
    return {
        "courses": [
            {
                "id": c.id,
                "version": c.version,
                "title": c.title,
                "modules": [{"id": m.id, "steps": list(m.steps)} for m in c.modules],
                "exam": _rules(c),
            }
            for c in courses().values()
        ]
    }


@router.get("/me/progress", summary="Completed steps")
def get_progress(
    learner: Learner, db: DB, course: Annotated[str | None, Query(max_length=64)] = None
) -> dict[str, Any]:
    q = select(AcademyProgress).where(AcademyProgress.learner_id == learner.id)
    if course is not None:
        q = q.where(AcademyProgress.course_id == course)
    out: dict[str, list[str]] = {}
    if course is not None:
        out[course] = []
    for row in db.scalars(q.order_by(AcademyProgress.completed_at)):
        out.setdefault(row.course_id, []).append(row.step)
    return {"courses": out}


def _step_key(course_id: str, module: str, step: str) -> str:
    course = _course_or_404(course_id)
    key = f"{module}/{step}"
    if key not in course.step_keys:
        raise _error(status.HTTP_404_NOT_FOUND, "step_not_found", "No such step in this course.")
    return key


@router.put("/me/progress/{course_id}/{module}/{step}", summary="Mark a step as done")
def put_progress(
    course_id: str, module: str, step: str, request: Request, learner: Learner, db: DB
) -> dict[str, Any]:
    key = _step_key(course_id, module, step)
    _limit_write(request, learner)
    row = db.scalar(
        select(AcademyProgress).where(
            AcademyProgress.learner_id == learner.id,
            AcademyProgress.course_id == course_id,
            AcademyProgress.step == key,
        )
    )
    if row is None:
        row = AcademyProgress(
            learner_id=learner.id, course_id=course_id, step=key, completed_at=_now()
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:  # marked twice at once: keep the first
            db.rollback()
            row = db.scalar(
                select(AcademyProgress).where(
                    AcademyProgress.learner_id == learner.id,
                    AcademyProgress.course_id == course_id,
                    AcademyProgress.step == key,
                )
            )
    assert row is not None
    return {"step": key, "completed_at": _aware(row.completed_at)}


@router.delete(
    "/me/progress/{course_id}/{module}/{step}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Unmark a step",
)
def delete_progress(
    course_id: str, module: str, step: str, request: Request, learner: Learner, db: DB
) -> Response:
    key = _step_key(course_id, module, step)
    _limit_write(request, learner)
    db.execute(
        delete(AcademyProgress)
        .where(
            AcademyProgress.learner_id == learner.id,
            AcademyProgress.course_id == course_id,
            AcademyProgress.step == key,
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ exams
#
# Modules and practice are only for studying: any signed-in learner (an email
# proved with a code, no progress needed) may sit the exam. The wait between
# exams is kept per HASHED email in ``academy_exam_starts``, outside the
# learner's delete cascade, and reserved atomically.


def _certificate_out(
    cert: AcademyCertificate, email: str | None = None, *, public: bool = False
) -> dict[str, Any]:
    course = get_course(cert.course_id)
    out: dict[str, Any] = {
        "code": cert.code,
        "course_id": cert.course_id,
        "course_title": course.title if course else {"en": cert.course_id, "es": cert.course_id},
        "name": cert.learner_name,
        "email": email,
        "issued_at": _aware(cert.issued_at),
        "score": cert.score,
    }
    if public:
        out["status"] = "revoked" if cert.revoked_at is not None else "valid"
    return out


def _certificate_for(db: Session, learner_id: str, course_id: str) -> AcademyCertificate | None:
    return db.scalar(
        select(AcademyCertificate).where(
            AcademyCertificate.learner_id == learner_id,
            AcademyCertificate.course_id == course_id,
        )
    )


def _finish(
    attempt: AcademyExamAttempt,
    course: Course,
    answers: dict[str, list[str]],
    status_: str,
) -> None:
    """Grade and close ``attempt`` (caller commits). An expired attempt is graded
    with what was saved, so a closed tab never burns the exam for nothing."""
    graded = exams.grade(course, attempt.plan, answers)
    attempt.status = status_
    attempt.submitted_at = attempt.submitted_at or _now()
    attempt.score = graded["score"]
    attempt.passed = graded["passed"]
    attempt.result = graded


def _grace_over(attempt: AcademyExamAttempt) -> bool:
    return _aware(attempt.expires_at) + timedelta(seconds=SUBMIT_GRACE_SECONDS) < _now()


def _close_stale(
    db: Session,
    learner: AcademyLearner,
    course: Course,
    background: BackgroundTasks | None = None,
) -> None:
    """Grade, with the saved answers, open attempts whose time (plus grace) ran out.

    Grading and certificate issuance happen here, in the request; the "you passed"
    mail goes out afterwards as a background task so a slow SMTP never holds the
    response."""
    stale = db.scalars(
        select(AcademyExamAttempt).where(
            AcademyExamAttempt.learner_id == learner.id,
            AcademyExamAttempt.course_id == course.id,
            AcademyExamAttempt.status == "open",
            AcademyExamAttempt.expires_at < _now() - timedelta(seconds=SUBMIT_GRACE_SECONDS),
        )
    ).all()
    for attempt in stale:
        claimed = db.execute(
            update(AcademyExamAttempt)
            .where(AcademyExamAttempt.id == attempt.id, AcademyExamAttempt.status == "open")
            .values(status="grading")
            .execution_options(synchronize_session=False)
        ).rowcount
        if claimed != 1:
            continue  # closed by a racing request
        db.refresh(attempt)
        _finish(attempt, course, attempt.answers or {}, "expired")
        cert = _issue_certificate(db, learner, course, attempt) if attempt.passed else None
        db.commit()
        if cert is not None:
            _queue_certificate_mail(background, learner, cert, attempt.locale)


def _queue_certificate_mail(
    background: BackgroundTasks | None,
    learner: AcademyLearner,
    cert: AcademyCertificate,
    locale: str,
) -> None:
    if background is None:
        _mail_certificate(learner, cert, locale)
    else:
        background.add_task(_mail_certificate, learner, cert, locale)


def _error_with_mail(
    background: BackgroundTasks, slug: str, message: str, code: int = status.HTTP_410_GONE
) -> JSONResponse:
    """An error answered as a response (not an ``HTTPException``) so the certificate
    mail queued on ``background`` still runs: Starlette drops background tasks when
    an exception handler builds the reply."""
    return JSONResponse(
        {"detail": {"code": slug, "message": message}},
        status_code=code,
        background=background,
    )


def _attempt_out(course: Course, attempt: AcademyExamAttempt) -> dict[str, Any]:
    return {
        "id": attempt.id,
        "course_id": course.id,
        "locale": attempt.locale,
        "started_at": _aware(attempt.started_at),
        "expires_at": _aware(attempt.expires_at),
        "server_now": _now(),
        "time_limit_minutes": course.exam.time_limit_minutes,
        "questions": exams.public_questions(course, attempt.plan, attempt.locale),
        # Saved answers so far (resume after a reload), positional ids only.
        "answers": attempt.answers or {},
    }


def _result_out(
    db: Session, learner: AcademyLearner, attempt: AcademyExamAttempt
) -> dict[str, Any]:
    result = dict(attempt.result or {})
    cert = _certificate_for(db, attempt.learner_id, attempt.course_id) if attempt.passed else None
    return {
        "attempt_id": attempt.id,
        "course_id": attempt.course_id,
        "status": attempt.status,
        "submitted_at": _aware(attempt.submitted_at) if attempt.submitted_at else None,
        "score": result.get("score", 0.0),
        "correct": result.get("correct", 0),
        "total": result.get("total", 0),
        "pass_score": result.get("pass_score"),
        "passed": bool(attempt.passed),
        "by_module": result.get("by_module", []),
        "by_kind": result.get("by_kind", []),
        "review": result.get("review", {"steps": [], "lessons": []}),
        "certificate": _certificate_out(cert, learner.email) if cert else None,
    }


def _next_attempt_at(db: Session, learner: AcademyLearner, course: Course) -> datetime | None:
    row = db.get(AcademyExamStart, (_email_hash(learner.email), course.id))
    if row is None:
        return None
    nxt = _aware(row.started_at) + timedelta(hours=course.exam.attempt_window_hours)
    return nxt if nxt > _now() else None


def _open_attempt(db: Session, learner_id: str, course_id: str) -> AcademyExamAttempt | None:
    return db.scalar(
        select(AcademyExamAttempt)
        .where(
            AcademyExamAttempt.learner_id == learner_id,
            AcademyExamAttempt.course_id == course_id,
            AcademyExamAttempt.status == "open",
        )
        .order_by(AcademyExamAttempt.started_at.desc())
    )


@router.get("/me/exams/{course_id}", summary="Exam status for a course")
def exam_status(
    course_id: str, learner: Learner, db: DB, background: BackgroundTasks
) -> dict[str, Any]:
    course = _course_or_404(course_id)
    _close_stale(db, learner, course, background)
    open_ = _open_attempt(db, learner.id, course.id)
    last = db.scalar(
        select(AcademyExamAttempt)
        .where(
            AcademyExamAttempt.learner_id == learner.id,
            AcademyExamAttempt.course_id == course.id,
            AcademyExamAttempt.status != "open",
        )
        .order_by(AcademyExamAttempt.submitted_at.desc())
    )
    cert = _certificate_for(db, learner.id, course.id)
    next_at = None if (cert or open_) else _next_attempt_at(db, learner, course)
    return {
        "course_id": course.id,
        "rules": _rules(course),
        "attempts_left": 0 if (cert or next_at) else 1,
        "next_attempt_at": next_at,
        "open_attempt": (
            {"id": open_.id, "expires_at": _aware(open_.expires_at)} if open_ else None
        ),
        "last_result": _result_out(db, learner, last) if last else None,
        "certificate": _certificate_out(cert, learner.email) if cert else None,
    }


@router.post(
    "/me/exams/{course_id}/attempts",
    status_code=status.HTTP_201_CREATED,
    summary="Start (or resume) the exam; starting spends the attempt",
    responses={
        409: {"description": "Already certified for this course."},
        429: {"description": "Wait for the next attempt (one per window)."},
        503: {"description": "No mail transport: the certificate could not be delivered."},
    },
)
def start_attempt(
    course_id: str,
    request: Request,
    response: Response,
    learner: Learner,
    db: DB,
    background: BackgroundTasks,
    body: StartAttempt | None = None,
) -> dict[str, Any]:
    course = _course_or_404(course_id)
    _limit_write(request, learner)
    # An exam left open past its time is graded first: it may be the pass.
    _close_stale(db, learner, course, background)
    if _certificate_for(db, learner.id, course.id) is not None:
        return _error_with_mail(  # type: ignore[return-value]
            background,
            "already_certified",
            "You already hold this certificate.",
            status.HTTP_409_CONFLICT,
        )
    open_ = _open_attempt(db, learner.id, course.id)
    if open_ is not None:
        response.status_code = status.HTTP_200_OK
        return _attempt_out(course, open_)
    _require_mail(get_settings())
    now = _now()
    key = _email_hash(learner.email)
    # Reserve the attempt atomically: one row per (email, course), replaced only
    # once the wait is over. Racing starts: one wins the row, the rest get nothing.
    reserved = False
    db.add(AcademyExamStart(email_hash=key, course_id=course.id, started_at=now))
    try:
        db.flush()
        reserved = True
    except IntegrityError:
        db.rollback()
        reserved = (
            db.execute(
                update(AcademyExamStart)
                .where(
                    AcademyExamStart.email_hash == key,
                    AcademyExamStart.course_id == course.id,
                    AcademyExamStart.started_at
                    < now - timedelta(hours=course.exam.attempt_window_hours),
                )
                .values(started_at=now)
                .execution_options(synchronize_session=False)
            ).rowcount
            == 1
        )
    if not reserved:
        db.rollback()
        open_ = _open_attempt(db, learner.id, course.id)
        if open_ is not None:  # a racing start of the same learner won
            response.status_code = status.HTTP_200_OK
            return _attempt_out(course, open_)
        next_at = _next_attempt_at(db, learner, course) or now
        retry = max(1, int((next_at - now).total_seconds()))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "code": "attempts_exhausted",
                "message": "You can take the exam again later.",
                "next_attempt_at": next_at.isoformat(),
            },
            headers={"Retry-After": str(retry)},
        )
    locale = (body.locale if body else None) or (
        learner.locale if learner.locale in ("en", "es") else "en"
    )
    attempt = AcademyExamAttempt(
        learner_id=learner.id,
        course_id=course.id,
        course_version=course.version,
        locale=locale,
        plan=exams.draw_plan(course),
        status="open",
        started_at=now,
        expires_at=now + timedelta(minutes=course.exam.time_limit_minutes),
    )
    db.add(attempt)
    db.commit()
    return _attempt_out(course, attempt)


def _own_attempt(db: Session, learner: AcademyLearner, attempt_id: str) -> AcademyExamAttempt:
    attempt = db.get(AcademyExamAttempt, attempt_id[:36])
    if attempt is None or attempt.learner_id != learner.id:
        raise _error(status.HTTP_404_NOT_FOUND, "attempt_not_found", "No such attempt.")
    return attempt


@router.get("/me/exams/attempts/{attempt_id}", summary="An attempt: questions or result")
def get_attempt(
    attempt_id: str, learner: Learner, db: DB, background: BackgroundTasks
) -> dict[str, Any]:
    attempt = _own_attempt(db, learner, attempt_id)
    course = _course_or_404(attempt.course_id)
    _close_stale(db, learner, course, background)
    db.refresh(attempt)
    if attempt.status == "open":
        return {"status": "open", "attempt": _attempt_out(course, attempt)}
    return {"status": attempt.status, "result": _result_out(db, learner, attempt)}


@router.put(
    "/me/exams/attempts/{attempt_id}/answers",
    summary="Save the answers so far",
    responses={
        409: {"description": "Already submitted."},
        410: {"description": "The time limit passed; the saved answers were graded."},
    },
)
def save_answers(
    attempt_id: str,
    body: SubmitAttempt,
    request: Request,
    learner: Learner,
    db: DB,
    background: BackgroundTasks,
) -> dict[str, Any]:
    attempt = _own_attempt(db, learner, attempt_id)
    course = _course_or_404(attempt.course_id)
    _limit_write(request, learner)
    if attempt.status != "open":
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    if _grace_over(attempt):
        _close_stale(db, learner, course, background)
        return _error_with_mail(  # type: ignore[return-value]
            background, "attempt_expired", "The time limit passed for this exam."
        )
    saved = db.execute(
        update(AcademyExamAttempt)
        .where(AcademyExamAttempt.id == attempt.id, AcademyExamAttempt.status == "open")
        .values(answers=body.answers)
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    if saved != 1:
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    return {"saved": True}


def _new_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    return f"MLF-{raw[:4]}-{raw[4:]}"


def normalize_code(code: str) -> str | None:
    """Canonical code for user input, or None if it cannot be one.

    New codes are ``MLF-XXXX-XXXX`` (8 characters). Certificates issued before
    that format are ``MLF-XXXX-XXXX-XXXX`` (12) and keep resolving.
    """
    raw = re.sub(r"[^0-9A-Za-z]", "", code or "").upper()
    if raw.startswith("MLF"):
        raw = raw[3:]
    raw = raw.translate(str.maketrans({"O": "0", "I": "1", "L": "1"}))
    if len(raw) not in (8, 12) or any(c not in _CODE_ALPHABET for c in raw):
        return None
    return "MLF-" + "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def _issue_certificate(
    db: Session, learner: AcademyLearner, course: Course, attempt: AcademyExamAttempt
) -> AcademyCertificate | None:
    """Create the course certificate once (a concurrent pass keeps the first).

    Returns the certificate only when this call issued it, so the mail goes out once.
    """
    if _certificate_for(db, learner.id, course.id) is not None:
        return None
    for _ in range(5):
        cert = AcademyCertificate(
            code=_new_code(),
            learner_id=learner.id,
            course_id=course.id,
            course_version=attempt.course_version,
            learner_name=learner.name,
            score=attempt.score or 0.0,
            issued_at=_now(),
            attempt_id=attempt.id,
        )
        try:
            with db.begin_nested():
                db.add(cert)
            return cert
        except IntegrityError:
            if _certificate_for(db, learner.id, course.id) is not None:
                return None  # another request issued it
            # code collision (2^-40 odds): draw again
    return None


def _render_pdf(cert: AcademyCertificate, email: str, locale: str) -> bytes:
    course = get_course(cert.course_id)
    title = course.title[locale] if course else cert.course_id
    return render_certificate_pdf(
        certificate_text(
            locale=locale,
            name=cert.learner_name,
            course_title=title,
            score=cert.score,
            issued_at=_aware(cert.issued_at),
            code=cert.code,
            verify_url=_verify_url(get_settings(), locale, cert.code),
            email=email,
        )
    )


def _mail_certificate(learner: AcademyLearner, cert: AcademyCertificate, locale: str) -> None:
    """The "you passed" mail with the PDF attached. Never fails the exam: the
    certificate exists whatever the mail does; a failure is logged."""
    try:
        loc = locale if locale in ("en", "es") else "en"
        course = get_course(cert.course_id)
        title = course.title[loc] if course else cert.course_id
        url = _verify_url(get_settings(), loc, cert.code)
        subject, text, page = certificate_message(
            locale=loc,
            name=cert.learner_name,
            course_title=title,
            code=cert.code,
            verify_url=url,
            score=cert.score,
        )
        pdf = _render_pdf(cert, learner.email, loc)
        sent = mailer.send_email(
            learner.email,
            subject,
            text,
            page,
            attachments=[(f"mlflow-certificate-{cert.code}.pdf", "application/pdf", pdf)],
        )
        if not sent:
            log.error("certificate %s issued but its mail was not sent", cert.code)
    except Exception:  # noqa: BLE001 - the mail is a courtesy; the certificate stands
        log.exception("certificate mail failed for %s", cert.code)


@router.post(
    "/me/exams/attempts/{attempt_id}/submit",
    summary="Submit answers; returns the graded result",
    responses={
        409: {"description": "Already submitted."},
        410: {"description": "The time limit passed; the saved answers were graded."},
    },
)
def submit_attempt(
    attempt_id: str,
    body: SubmitAttempt,
    request: Request,
    learner: Learner,
    db: DB,
    background: BackgroundTasks,
) -> dict[str, Any]:
    attempt = _own_attempt(db, learner, attempt_id)
    course = _course_or_404(attempt.course_id)
    _limit_write(request, learner)
    if attempt.status != "open":
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    late = _grace_over(attempt)
    # Claim the attempt once, so two submits cannot both be graded.
    claimed = db.execute(
        update(AcademyExamAttempt)
        .where(AcademyExamAttempt.id == attempt.id, AcademyExamAttempt.status == "open")
        .values(status="grading", submitted_at=_now())
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    db.refresh(attempt)
    # Too late to take these answers: what was saved in time is graded instead.
    answers = (attempt.answers or {}) if late else body.answers
    _finish(attempt, course, answers, "expired" if late else "submitted")
    cert = _issue_certificate(db, learner, course, attempt) if attempt.passed else None
    db.commit()
    if cert is not None:
        _queue_certificate_mail(background, learner, cert, attempt.locale)
    if late:
        return _error_with_mail(  # type: ignore[return-value]
            background,
            "attempt_expired",
            "The time limit passed; the answers saved in time were graded.",
        )
    return _result_out(db, learner, attempt)


# ------------------------------------------------------------------ certificates


@router.get("/me/certificates", summary="The learner's certificates")
def my_certificates(learner: Learner, db: DB) -> dict[str, Any]:
    rows = db.scalars(
        select(AcademyCertificate)
        .where(AcademyCertificate.learner_id == learner.id)
        .order_by(AcademyCertificate.issued_at.desc())
    ).all()
    return {"certificates": [_certificate_out(c, learner.email) for c in rows]}


def _public_cert(code: str, request: Request, db: Session) -> tuple[AcademyCertificate, str]:
    settings = get_settings()
    enforce_limit(
        request,
        "academy-public",
        client_ip(request, settings),
        settings.rate_limit_academy_public_ip,
        settings.rate_limit_academy_public_window_seconds,
    )
    canonical = normalize_code(code)
    cert = (
        db.scalar(select(AcademyCertificate).where(AcademyCertificate.code == canonical))
        if canonical
        else None
    )
    learner = db.get(AcademyLearner, cert.learner_id) if cert is not None else None
    if cert is None or learner is None:
        raise _error(status.HTTP_404_NOT_FOUND, "certificate_not_found", "No such certificate.")
    return cert, learner.email


@router.get(
    "/certificates/{code}/pdf",
    summary="Download a certificate as PDF (public, by its ID)",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}, 404: {"description": "Unknown ID."}},
)
def certificate_pdf(
    code: str,
    request: Request,
    db: DB,
    locale: Annotated[Locale, Query()] = "en",
) -> Response:
    cert, email = _public_cert(code, request, db)
    return Response(
        _render_pdf(cert, email, locale),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="mlflow-certificate-{cert.code}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get(
    "/certificates/{code}",
    summary="Verify a certificate (public)",
    responses={404: {"description": "Unknown code."}, **_LIMITED},
)
def verify_certificate(code: str, request: Request, db: DB) -> dict[str, Any]:
    """Holder name and email, course, date and status. The email is shown on
    purpose (it identifies who certified), as on the StockAI certificate."""
    cert, email = _public_cert(code, request, db)
    return _certificate_out(cert, email, public=True)


# ------------------------------------------------------------------ CORS


class AcademyCorsMiddleware:
    """CORS for ``/api/v1/academy/*`` only, for ``academy_cors_origins``.

    Pure ASGI. Answers the preflight itself and adds the allow-origin header
    to real responses. No credentials: the site sends a bearer header, never
    cookies.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not (path == ACADEMY_PREFIX or path.startswith(ACADEMY_PREFIX + "/")):
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin")
        allowed = origin is not None and origin in get_settings().academy_cors_origins
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            if allowed:
                resp = PlainTextResponse(
                    "OK",
                    headers={
                        "Access-Control-Allow-Origin": origin or "",
                        "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                        "Access-Control-Allow-Headers": "authorization, content-type",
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
                hdrs = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if not k.lower().startswith(b"access-control-")
                ]
                hdrs.append((b"access-control-allow-origin", (origin or "").encode()))
                hdrs.append((b"access-control-expose-headers", b"Retry-After, Content-Disposition"))
                hdrs.append((b"vary", b"Origin"))
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_with_cors)
