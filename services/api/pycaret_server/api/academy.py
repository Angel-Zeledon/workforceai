"""Academy API for learning.mlflow.es: ``/api/v1/academy``.

Learner accounts (name + email, magic-link sign-in, no password), course
progress, server-graded exams and verifiable certificates. Learners are not
app users: their opaque ``lrn_`` tokens are checked only here, and app
tokens are never accepted here. Design and format:
``docs/superpowers/specs/2026-11-22-academy-design.md``.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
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
from starlette.responses import PlainTextResponse

from pycaret_server import mailer
from pycaret_server.academy import exams
from pycaret_server.academy.catalog import Course, courses, get_course
from pycaret_server.academy.mail import magic_link_message
from pycaret_server.academy.pdf import certificate_text, render_certificate_pdf
from pycaret_server.config import Settings, get_settings
from pycaret_server.db import (
    AcademyCertificate,
    AcademyExamAttempt,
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
    """One line, no control characters, collapsed spaces."""
    return " ".join("".join(c for c in value if c.isprintable()).split())


def _window(settings: Settings) -> int:
    return settings.rate_limit_academy_auth_window_seconds


def _site_path(settings: Settings, locale: str, path: str) -> str:
    prefix = "/es" if locale == "es" else ""
    return f"{settings.academy_site_url.rstrip('/')}{prefix}{path}"


def _verify_url(settings: Settings, locale: str, code: str) -> str:
    return _site_path(settings, locale, f"/verify/?code={code}")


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


class SignupRequest(BaseModel):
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


class SigninRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: EmailStr
    locale: Locale = "en"


class VerifyRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class CheckInbox(BaseModel):
    status: Literal["check_inbox"] = "check_inbox"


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
            "Sign-in email is temporarily unavailable.",
        )


def _issue_link(db: Session, learner: AcademyLearner, pending_name: str | None) -> str:
    """New magic link for ``learner``; older links stop working."""
    db.execute(
        delete(AcademyLoginToken)
        .where(AcademyLoginToken.learner_id == learner.id)
        .execution_options(synchronize_session=False)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        AcademyLoginToken(
            learner_id=learner.id,
            token_hash=_hash(token),
            pending_name=pending_name,
            expires_at=_now() + timedelta(minutes=get_settings().academy_login_ttl_minutes),
        )
    )
    return token


def _send_link(
    email: str, name: str, locale: str, token: str, new_account: bool
) -> None:  # pragma: no cover - thin wrapper, exercised through the routes
    settings = get_settings()
    link = _site_path(settings, locale, f"/courses/signin/#token={token}")
    subject, text, page = magic_link_message(
        locale=locale,
        name=name,
        link=link,
        ttl_minutes=settings.academy_login_ttl_minutes,
        new_account=new_account,
    )
    mailer.send_email(email, subject, text, page)


def _limit_auth(request: Request, settings: Settings, email: str) -> None:
    ip = client_ip(request, settings)
    window = _window(settings)
    enforce_limit(request, "academy-auth", ip, settings.rate_limit_academy_auth_ip, window)
    enforce_limit(request, "academy-mail", email, settings.rate_limit_academy_mail_email, window)


_LIMITED = {429: {"description": "Too many requests; see Retry-After."}}


@router.post(
    "/auth/signup",
    response_model=CheckInbox,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create a learner account (sends a magic link)",
    responses=_LIMITED,
)
def signup(
    body: SignupRequest, request: Request, background: BackgroundTasks, db: DB
) -> CheckInbox:
    """Same answer for new and existing addresses; the email says which it was."""
    settings = get_settings()
    _require_mail(settings)
    email = normalize_email(str(body.email))
    _limit_auth(request, settings, email)
    learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
    pending_name: str | None = None
    if learner is None:
        learner = AcademyLearner(email=email, name=body.name, locale=body.locale)
        db.add(learner)
        try:
            db.flush()
        except IntegrityError:  # the same address signed up concurrently
            db.rollback()
            learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
            if learner is None:  # pragma: no cover - deleted in between
                return CheckInbox()
            pending_name = body.name if learner.email_verified_at is None else None
    elif learner.email_verified_at is None:
        pending_name = body.name
    new_account = learner.email_verified_at is None
    token = _issue_link(db, learner, pending_name)
    mail_name = pending_name or learner.name
    db.commit()
    background.add_task(_send_link, email, mail_name, body.locale, token, new_account)
    return CheckInbox()


@router.post(
    "/auth/signin",
    response_model=CheckInbox,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a sign-in link",
    responses=_LIMITED,
)
def signin(
    body: SigninRequest, request: Request, background: BackgroundTasks, db: DB
) -> CheckInbox:
    """Unknown addresses get the same answer and no email."""
    settings = get_settings()
    _require_mail(settings)
    email = normalize_email(str(body.email))
    _limit_auth(request, settings, email)
    learner = db.scalar(select(AcademyLearner).where(AcademyLearner.email == email))
    if learner is None:
        return CheckInbox()
    token = _issue_link(db, learner, None)
    db.commit()
    background.add_task(
        _send_link, email, learner.name, body.locale, token, learner.email_verified_at is None
    )
    return CheckInbox()


@router.post(
    "/auth/verify",
    response_model=SessionOut,
    summary="Exchange a magic-link token for a session",
    responses={400: {"description": "Invalid, used or expired link."}, **_LIMITED},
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
    row = db.scalar(
        select(AcademyLoginToken).where(AcademyLoginToken.token_hash == _hash(body.token))
    )
    claimed = 0
    if row is not None:
        claimed = db.execute(
            update(AcademyLoginToken)
            .where(
                AcademyLoginToken.id == row.id,
                AcademyLoginToken.used_at.is_(None),
                AcademyLoginToken.expires_at > now,
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        ).rowcount
    learner = db.get(AcademyLearner, row.learner_id) if row is not None and claimed == 1 else None
    if learner is None:
        db.rollback()
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "invalid_link",
            "This sign-in link is invalid, already used or expired. Ask for a new one.",
        )
    if learner.email_verified_at is None:
        learner.email_verified_at = now
        if row.pending_name:
            learner.name = row.pending_name
    learner.last_login_at = now
    db.execute(
        delete(AcademySession)
        .where(AcademySession.learner_id == learner.id, AcademySession.expires_at < now)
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


def _certificate_out(cert: AcademyCertificate) -> dict[str, Any]:
    course = get_course(cert.course_id)
    return {
        "code": cert.code,
        "course_id": cert.course_id,
        "course_title": course.title if course else {"en": cert.course_id, "es": cert.course_id},
        "name": cert.learner_name,
        "issued_at": _aware(cert.issued_at),
        "score": cert.score,
    }


def _certificate_for(db: Session, learner_id: str, course_id: str) -> AcademyCertificate | None:
    return db.scalar(
        select(AcademyCertificate).where(
            AcademyCertificate.learner_id == learner_id,
            AcademyCertificate.course_id == course_id,
        )
    )


def _finish(
    db: Session,
    attempt: AcademyExamAttempt,
    course: Course,
    answers: dict[str, list[str]],
    status_: str,
) -> None:
    """Grade and close ``attempt`` (caller commits)."""
    graded = exams.grade(course, attempt.plan, answers)
    if status_ == "expired":
        graded["passed"] = False
    attempt.status = status_
    attempt.submitted_at = attempt.submitted_at or _now()
    attempt.score = graded["score"]
    attempt.passed = graded["passed"]
    attempt.result = graded


def _expire_stale(db: Session, learner_id: str, course: Course) -> None:
    """Close open attempts whose time (plus grace) ran out, as failed."""
    cutoff = _now() - timedelta(seconds=SUBMIT_GRACE_SECONDS)
    stale = db.scalars(
        select(AcademyExamAttempt).where(
            AcademyExamAttempt.learner_id == learner_id,
            AcademyExamAttempt.course_id == course.id,
            AcademyExamAttempt.status == "open",
            AcademyExamAttempt.expires_at < cutoff,
        )
    ).all()
    for attempt in stale:
        _finish(db, attempt, course, {}, "expired")
    if stale:
        db.commit()


def _attempt_out(course: Course, attempt: AcademyExamAttempt) -> dict[str, Any]:
    return {
        "id": attempt.id,
        "course_id": course.id,
        "locale": attempt.locale,
        "started_at": _aware(attempt.started_at),
        "expires_at": _aware(attempt.expires_at),
        "time_limit_minutes": course.exam.time_limit_minutes,
        "questions": exams.public_questions(course, attempt.plan, attempt.locale),
    }


def _result_out(db: Session, attempt: AcademyExamAttempt) -> dict[str, Any]:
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
        "certificate": _certificate_out(cert) if cert else None,
    }


def _window_attempts(db: Session, learner_id: str, course: Course) -> tuple[int, datetime | None]:
    """Attempts started in the rolling window, and when the next one frees up."""
    since = _now() - timedelta(hours=course.exam.attempt_window_hours)
    rows = db.scalars(
        select(AcademyExamAttempt.started_at)
        .where(
            AcademyExamAttempt.learner_id == learner_id,
            AcademyExamAttempt.course_id == course.id,
            AcademyExamAttempt.started_at > since,
        )
        .order_by(AcademyExamAttempt.started_at)
    ).all()
    used = len(rows)
    next_at = None
    if used >= course.exam.max_attempts:
        oldest = _aware(rows[used - course.exam.max_attempts])
        next_at = oldest + timedelta(hours=course.exam.attempt_window_hours)
    return used, next_at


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
def exam_status(course_id: str, learner: Learner, db: DB) -> dict[str, Any]:
    course = _course_or_404(course_id)
    _expire_stale(db, learner.id, course)
    used, next_at = _window_attempts(db, learner.id, course)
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
    return {
        "course_id": course.id,
        "rules": _rules(course),
        "attempts_used": used,
        "attempts_left": max(0, course.exam.max_attempts - used),
        "next_attempt_at": next_at,
        "open_attempt": (
            {"id": open_.id, "expires_at": _aware(open_.expires_at)} if open_ else None
        ),
        "last_result": _result_out(db, last) if last else None,
        "certificate": _certificate_out(cert) if cert else None,
    }


@router.post(
    "/me/exams/{course_id}/attempts",
    status_code=status.HTTP_201_CREATED,
    summary="Start (or resume) an exam attempt",
    responses={
        200: {"description": "An attempt was already open; it is returned unchanged."},
        409: {"description": "Already certified for this course."},
        429: {"description": "No attempts left in the window; see next_attempt_at."},
    },
)
def start_attempt(
    course_id: str,
    request: Request,
    response: Response,
    learner: Learner,
    db: DB,
    body: StartAttempt | None = None,
) -> dict[str, Any]:
    course = _course_or_404(course_id)
    _limit_write(request, learner)
    if _certificate_for(db, learner.id, course.id) is not None:
        raise _error(
            status.HTTP_409_CONFLICT, "already_certified", "You already passed this course."
        )
    _expire_stale(db, learner.id, course)
    open_ = _open_attempt(db, learner.id, course.id)
    if open_ is not None:
        response.status_code = status.HTTP_200_OK
        return _attempt_out(course, open_)
    used, next_at = _window_attempts(db, learner.id, course)
    if next_at is not None:
        retry = max(1, int((next_at - _now()).total_seconds()))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "code": "attempts_exhausted",
                "message": "No attempts left for now.",
                "next_attempt_at": next_at.isoformat(),
            },
            headers={"Retry-After": str(retry)},
        )
    now = _now()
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
def get_attempt(attempt_id: str, learner: Learner, db: DB) -> dict[str, Any]:
    attempt = _own_attempt(db, learner, attempt_id)
    course = _course_or_404(attempt.course_id)
    _expire_stale(db, learner.id, course)
    db.refresh(attempt)
    if attempt.status == "open":
        return {"status": "open", "attempt": _attempt_out(course, attempt)}
    return {"status": attempt.status, "result": _result_out(db, attempt)}


def _new_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(12))
    return f"MLF-{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def normalize_code(code: str) -> str | None:
    """Canonical ``MLF-XXXX-XXXX-XXXX`` for user input, or None if it cannot be one."""
    raw = re.sub(r"[^0-9A-Za-z]", "", code or "").upper()
    if raw.startswith("MLF"):
        raw = raw[3:]
    raw = raw.translate(str.maketrans({"O": "0", "I": "1", "L": "1"}))
    if len(raw) != 12 or any(c not in _CODE_ALPHABET for c in raw):
        return None
    return f"MLF-{raw[:4]}-{raw[4:8]}-{raw[8:]}"


def _issue_certificate(
    db: Session, learner: AcademyLearner, course: Course, attempt: AcademyExamAttempt
) -> None:
    """Create the course certificate once (a concurrent pass keeps the first)."""
    if _certificate_for(db, learner.id, course.id) is not None:
        return
    for _ in range(5):
        try:
            with db.begin_nested():
                db.add(
                    AcademyCertificate(
                        code=_new_code(),
                        learner_id=learner.id,
                        course_id=course.id,
                        course_version=attempt.course_version,
                        learner_name=learner.name,
                        score=attempt.score or 0.0,
                        issued_at=_now(),
                        attempt_id=attempt.id,
                    )
                )
            return
        except IntegrityError:
            if _certificate_for(db, learner.id, course.id) is not None:
                return  # another request issued it
            # code collision (2^-60 odds): draw again


@router.post(
    "/me/exams/attempts/{attempt_id}/submit",
    summary="Submit answers; returns the graded result",
    responses={
        409: {"description": "Already submitted."},
        410: {"description": "The time limit passed; the attempt counts as failed."},
    },
)
def submit_attempt(
    attempt_id: str, body: SubmitAttempt, request: Request, learner: Learner, db: DB
) -> dict[str, Any]:
    attempt = _own_attempt(db, learner, attempt_id)
    course = _course_or_404(attempt.course_id)
    _limit_write(request, learner)
    if attempt.status != "open":
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    now = _now()
    late = _aware(attempt.expires_at) + timedelta(seconds=SUBMIT_GRACE_SECONDS) < now
    # Claim the attempt once, so two submits cannot both be graded.
    claimed = db.execute(
        update(AcademyExamAttempt)
        .where(AcademyExamAttempt.id == attempt.id, AcademyExamAttempt.status == "open")
        .values(status="grading", submitted_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise _error(status.HTTP_409_CONFLICT, "already_submitted", "This attempt is closed.")
    db.refresh(attempt)
    if late:
        _finish(db, attempt, course, {}, "expired")
        db.commit()
        raise _error(
            status.HTTP_410_GONE,
            "attempt_expired",
            "The time limit passed, so this attempt counts as failed.",
        )
    _finish(db, attempt, course, body.answers, "submitted")
    if attempt.passed:
        _issue_certificate(db, learner, course, attempt)
    db.commit()
    return _result_out(db, attempt)


# ------------------------------------------------------------------ certificates


@router.get("/me/certificates", summary="The learner's certificates")
def my_certificates(learner: Learner, db: DB) -> dict[str, Any]:
    rows = db.scalars(
        select(AcademyCertificate)
        .where(AcademyCertificate.learner_id == learner.id)
        .order_by(AcademyCertificate.issued_at.desc())
    ).all()
    return {"certificates": [_certificate_out(c) for c in rows]}


@router.get(
    "/me/certificates/{code}/pdf",
    summary="Download a certificate as PDF",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
def certificate_pdf(
    code: str,
    learner: Learner,
    db: DB,
    locale: Annotated[Locale | None, Query()] = None,
) -> Response:
    canonical = normalize_code(code)
    cert = (
        db.scalar(select(AcademyCertificate).where(AcademyCertificate.code == canonical))
        if canonical
        else None
    )
    if cert is None or cert.learner_id != learner.id:
        raise _error(status.HTTP_404_NOT_FOUND, "certificate_not_found", "No such certificate.")
    loc = locale or (learner.locale if learner.locale in ("en", "es") else "en")
    course = get_course(cert.course_id)
    title = course.title[loc] if course else cert.course_id
    settings = get_settings()
    pdf = render_certificate_pdf(
        certificate_text(
            locale=loc,
            name=cert.learner_name,
            course_title=title,
            score=cert.score,
            issued_at=_aware(cert.issued_at),
            code=cert.code,
            verify_url=_verify_url(settings, loc, cert.code),
        )
    )
    return Response(
        pdf,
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
    """Name, course, date and status; never the learner's email."""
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
    if cert is None:
        raise _error(status.HTTP_404_NOT_FOUND, "certificate_not_found", "No such certificate.")
    out = _certificate_out(cert)
    out.pop("score")
    out["status"] = "revoked" if cert.revoked_at is not None else "valid"
    return out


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
