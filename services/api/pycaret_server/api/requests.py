"""Data-science requests: an analyst asks, the team triages, delivers and links the answer.

  GET    /workspaces/{ws}/requests                       list (status, mine, assignee, priority, search)
  POST   /workspaces/{ws}/requests                       ask (question, metric, context, priority, due)
  GET    /workspaces/{ws}/requests/triage-users          members who can take a request
  GET    /workspaces/{ws}/requests/{id}                  one request with its conversation
  PATCH  /workspaces/{ws}/requests/{id}                  edit (the requester, or the team)
  POST   /workspaces/{ws}/requests/{id}/accept           accept: draft project + dataset + brief
  POST   /workspaces/{ws}/requests/{id}/start            accepted -> in progress
  POST   /workspaces/{ws}/requests/{id}/decline          with a reason
  POST   /workspaces/{ws}/requests/{id}/deliver          link the run / model / deployment / dashboard
  POST   /workspaces/{ws}/requests/{id}/cancel           by the requester
  POST   /workspaces/{ws}/requests/{id}/reopen
  POST   /workspaces/{ws}/requests/{id}/assign
  POST   /workspaces/{ws}/requests/{id}/links            link more deliverables
  DELETE /workspaces/{ws}/requests/{id}/links/{kind}/{item_id}
  POST   /workspaces/{ws}/requests/{id}/comments         comment (``@name`` notifies)
  PUT    /workspaces/{ws}/requests/{id}/brief            save the brief
  POST   /llm/workspaces/{ws}/requests/{id}/brief-draft  an advisory draft of the brief

Who may do what: anyone who can run analyses may ask and cancel their own request; the team
(a role that can work on models) triages, delivers and links; a comment needs only the comment
permission. The language model only drafts text a person then saves.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.requests import brief_llm, limits, service
from pycaret_server.requests.models import DataRequest

router = APIRouter(tags=["requests"])

Priority = Literal["low", "normal", "high", "urgent"]


class RequestCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    question: str = Field(min_length=1, max_length=8000)
    target_metric: str | None = Field(default=None, max_length=200)
    priority: Priority = "normal"
    due_date: date | None = None
    assignee_id: str | None = Field(default=None, max_length=64)
    context_kind: Literal["question", "query", "pivot", "dashboard", "dataset", "none"] = "none"
    context_id: str | None = Field(default=None, max_length=64)
    context_name: str | None = Field(default=None, max_length=200)
    context: dict[str, Any] | None = None


class RequestPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    question: str | None = Field(default=None, min_length=1, max_length=8000)
    target_metric: str | None = Field(default=None, max_length=200)
    priority: Priority | None = None
    due_date: date | None = None
    clear_due_date: bool = False


class AcceptBody(BaseModel):
    assignee_id: str | None = Field(default=None, max_length=64)
    create_project: bool = True
    materialize: bool = True
    project_name: str | None = Field(default=None, max_length=128)
    brief: str | None = Field(default=None, max_length=8000)


class LinkItem(BaseModel):
    kind: str = Field(max_length=24)
    id: str = Field(max_length=64)


class DeliverBody(BaseModel):
    links: list[LinkItem] = Field(default_factory=list, max_length=service.MAX_DELIVERABLES)
    note: str | None = Field(default=None, max_length=2000)


class DeclineBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class AssignBody(BaseModel):
    assignee_id: str | None = Field(default=None, max_length=64)


class LinksBody(BaseModel):
    links: list[LinkItem] = Field(min_length=1, max_length=service.MAX_DELIVERABLES)


class CommentBody(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class BriefBody(BaseModel):
    brief: str = Field(min_length=1, max_length=8000)
    by: Literal["human", "assistant"] = "human"


# ------------------------------------------------------------------ helpers


def _is_admin(user: Any, db: Session, workspace_id: str) -> bool:
    if user.is_superuser:
        return True
    m = _require_access(user, db, workspace_id)
    return m is not None and m.role in ADMIN_ROLES


def _may_edit_own(user: Any, db: Session, r: DataRequest) -> bool:
    return r.requester_id == user.id or _is_admin(user, db, r.workspace_id)


def _require_owner_or_admin(user: Any, db: Session, r: DataRequest) -> None:
    if not _may_edit_own(user, db, r):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "request_not_yours",
            "only the person who asked, or a workspace admin, can do this",
        )


def _require_team(user: Any, db: Session, workspace_id: str) -> None:
    """The caller works on models here (the role has ``experiment.write``)."""
    m = _require_access(user, db, workspace_id)
    if user.is_superuser:
        return
    if m is None or not service.can_triage_role(m.role):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "request_team_only",
            "only members who work on models can triage requests",
        )


def _audit(
    db: Session, request: Request, user: Any, r: DataRequest, action: str, **payload: Any
) -> None:
    record_event(
        db,
        f"request.{action}",
        request=request,
        user_id=user.id,
        workspace_id=r.workspace_id,
        target_type="data_request",
        target_id=r.id,
        payload={"number": r.number, **payload},
    )


def _load(db: Session, user: Any, workspace_id: str, request_id: str) -> DataRequest:
    _require_access(user, db, workspace_id)
    return service.get_request(db, workspace_id, request_id)


# ------------------------------------------------------------------ routes


@router.get("/workspaces/{workspace_id}/requests")
def list_requests(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[str | None, Query(alias="status", max_length=40)] = None,
    mine: Annotated[Literal["asked", "assigned", "any"], Query()] = "any",
    priority: Annotated[Priority | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    """Requests of the workspace, newest first; ``status`` takes one or several comma-separated."""
    _require_access(user, db, workspace_id)
    base = select(DataRequest).where(DataRequest.workspace_id == workspace_id)
    if status_filter:
        wanted = [s for s in status_filter.split(",") if s in service.STATUSES]
        base = base.where(DataRequest.status.in_(wanted or ["__none__"]))
    if mine == "asked":
        base = base.where(DataRequest.requester_id == user.id)
    elif mine == "assigned":
        base = base.where(DataRequest.assignee_id == user.id)
    if priority:
        base = base.where(DataRequest.priority == priority)
    if q:
        like = f"%{q.strip().lower()}%"
        base = base.where(
            or_(
                func.lower(DataRequest.title).like(like),
                func.lower(DataRequest.question).like(like),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = db.scalars(
        base.order_by(DataRequest.created_at.desc(), DataRequest.number.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    counts = dict(
        db.execute(
            select(DataRequest.status, func.count())
            .where(DataRequest.workspace_id == workspace_id)
            .group_by(DataRequest.status)
        ).all()
    )
    from pycaret_server.billing import plans

    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return {
        "items": [service.serialise(db, r) for r in rows],
        "total": total,
        "counts": {s: int(counts.get(s, 0)) for s in service.STATUSES},
        "usage": {
            "open": limits.open_request_count(db, workspace_id),
            "max": getattr(lim, "max_open_requests", None) if lim is not None else None,
        },
    }


@router.post("/workspaces/{workspace_id}/requests", status_code=status.HTTP_201_CREATED)
def create_request(
    workspace_id: str,
    body: RequestCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Ask the data-science team. The team is told; the question keeps its context."""
    _require_access(user, db, workspace_id)
    r = service.create_request(db, user, workspace_id, body.model_dump())
    _audit(db, request, user, r, "create", context=r.context_kind, priority=r.priority)
    service.notify(db, r, "created", user, to_team=True, summary=r.title[:160])
    db.commit()
    return service.serialise(db, r, detail=True)


@router.get("/workspaces/{workspace_id}/requests/triage-users")
def triage_users(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """Members who can take a request (a role that works on models)."""
    _require_access(user, db, workspace_id)
    return service.triage_users(db, workspace_id)


@router.get("/workspaces/{workspace_id}/requests/{request_id}")
def get_request(
    workspace_id: str, request_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    return service.serialise(db, _load(db, user, workspace_id, request_id), detail=True)


@router.patch("/workspaces/{workspace_id}/requests/{request_id}")
def patch_request(
    workspace_id: str,
    request_id: str,
    body: RequestPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    r = _load(db, user, workspace_id, request_id)
    if not (_may_edit_own(user, db, r) or _is_team(user, db, workspace_id)):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "request_not_yours",
            "only the person who asked, or a workspace admin, can do this",
        )
    if r.status not in service.OPEN_STATES:
        raise ApiError(
            status.HTTP_409_CONFLICT, "request_closed", "this request is closed", current=r.status
        )
    data = body.model_dump(exclude_unset=True)
    for key in ("title", "question", "target_metric"):
        if key in data:
            value = service._clean(data[key], 8000 if key == "question" else 200)  # noqa: SLF001
            if key != "target_metric" and not value:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "request_text_required",
                    "a request needs a title and a question",
                )
            setattr(r, key, value[:160] if key == "title" and value else value)
    if "priority" in data and data["priority"]:
        r.priority = data["priority"]
    if body.clear_due_date:
        r.due_date = None
    elif "due_date" in data and data["due_date"]:
        r.due_date = data["due_date"]
    service.event(db, r, user.id, "status", None, {"edited": sorted(data)})
    _audit(db, request, user, r, "edit", fields=sorted(data))
    db.commit()
    return service.serialise(db, r, detail=True)


def _is_team(user: Any, db: Session, workspace_id: str) -> bool:
    m = _require_access(user, db, workspace_id)
    return bool(user.is_superuser or (m is not None and service.can_triage_role(m.role)))


@router.post("/workspaces/{workspace_id}/requests/{request_id}/accept")
def accept_request(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: AcceptBody | None = None,
) -> dict[str, Any]:
    """Take the request: opens a draft project, materialises the question's data and writes a brief."""
    body = body or AcceptBody()
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    out = service.accept_with_setup(
        db,
        user,
        r,
        assignee_id=body.assignee_id,
        create_project=body.create_project,
        materialize_data=body.materialize,
        project_name=body.project_name,
        brief=body.brief,
        lang=request_language(request),
        request=request,
    )
    r = service.get_request(db, workspace_id, request_id)
    _audit(db, request, user, r, "accept", project_id=r.project_id, data_source_id=r.data_source_id)
    db.commit()
    return {"request": service.serialise(db, r, detail=True), "setup": out}


@router.post("/workspaces/{workspace_id}/requests/{request_id}/start")
def start_request(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    service.start(db, user, r)
    service.notify(db, r, "started", user, summary=r.title[:160])
    _audit(db, request, user, r, "start")
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/decline")
def decline_request(
    workspace_id: str,
    request_id: str,
    body: DeclineBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    service.decline(db, user, r, body.reason)
    service.notify(db, r, "declined", user, summary=(r.decline_reason or "")[:160])
    _audit(db, request, user, r, "decline")
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/deliver")
def deliver_request(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: DeliverBody | None = None,
) -> dict[str, Any]:
    """Close the loop: link what answers the question (run, model, deployment, dashboard) and say so."""
    body = body or DeliverBody()
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    service.deliver(db, user, r, [i.model_dump() for i in body.links], body.note)
    service.notify(db, r, "delivered", user, summary=r.title[:160])
    _audit(db, request, user, r, "deliver", links=len(r.deliverables or []))
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/cancel")
def cancel_request(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    r = _load(db, user, workspace_id, request_id)
    _require_owner_or_admin(user, db, r)
    service.cancel(db, user, r)
    service.notify(db, r, "cancelled", user, summary=r.title[:160])
    _audit(db, request, user, r, "cancel")
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/reopen")
def reopen_request(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    r = _load(db, user, workspace_id, request_id)
    if not (_may_edit_own(user, db, r) or _is_team(user, db, workspace_id)):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "request_not_yours",
            "only the person who asked, or a workspace admin, can do this",
        )
    service.reopen(db, user, r)
    service.notify(db, r, "reopened", user, to_team=True, summary=r.title[:160])
    _audit(db, request, user, r, "reopen")
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/assign")
def assign_request(
    workspace_id: str,
    request_id: str,
    body: AssignBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    service.assign(db, user, r, body.assignee_id)
    service.notify(db, r, "assigned", user, summary=r.title[:160])
    _audit(db, request, user, r, "assign", assignee_id=body.assignee_id)
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post("/workspaces/{workspace_id}/requests/{request_id}/links")
def add_links(
    workspace_id: str,
    request_id: str,
    body: LinksBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Attach the run, model, deployment or dashboard that answers (or will answer) the request."""
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    added = service.add_deliverables(db, user, r, [i.model_dump() for i in body.links])
    _audit(db, request, user, r, "link", added=len(added))
    db.commit()
    return service.serialise(db, r, detail=True)


@router.delete("/workspaces/{workspace_id}/requests/{request_id}/links/{kind}/{item_id}")
def remove_link(
    workspace_id: str,
    request_id: str,
    kind: str,
    item_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    service.remove_deliverable(db, user, r, kind, item_id)
    _audit(db, request, user, r, "unlink", kind=kind)
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post(
    "/workspaces/{workspace_id}/requests/{request_id}/comments", status_code=status.HTTP_201_CREATED
)
def comment_request(
    workspace_id: str,
    request_id: str,
    body: CommentBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    r = _load(db, user, workspace_id, request_id)
    service.comment(db, user, r, body.body)
    db.commit()
    return service.serialise(db, r, detail=True)


@router.put("/workspaces/{workspace_id}/requests/{request_id}/brief")
def save_brief(
    workspace_id: str,
    request_id: str,
    body: BriefBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    r.brief = service._clean(body.brief, 8000)  # noqa: SLF001
    r.brief_by = body.by
    service.event(db, r, user.id, "brief", None, {"by": body.by})
    _audit(db, request, user, r, "brief", by=body.by)
    db.commit()
    return service.serialise(db, r, detail=True)


@router.post(
    "/llm/workspaces/{workspace_id}/requests/{request_id}/brief-draft",
    summary="Draft the brief of a request with your LLM (advisory)",
)
def draft_brief(
    workspace_id: str,
    request_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A proposed brief; nothing is saved. The team edits it and saves it with ``PUT .../brief``."""
    from pycaret_server.api.llm import _require_llm_caller

    _require_llm_caller(request, user, db, workspace_id)
    _require_team(user, db, workspace_id)
    r = service.get_request(db, workspace_id, request_id)
    return brief_llm.draft(db, r, user.id, request_language(request))
