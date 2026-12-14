"""Comments on experiments, pipeline specs, runs, registered models and deployments.

Routes:

  GET/POST  /experiments/{experiment_id}/comments
  GET/POST  /pipeline-specs/{spec_id}/comments   (thread per spec family)
  GET/POST  /runs/{run_id}/comments
  GET/POST  /registered-models/{model_id}/comments   (workspace-level: no project)
  GET/POST  /deployments/{deployment_id}/comments    (workspace-level: no project)
  GET/POST  /dashboards/{dashboard_id}/comments      (workspace-level; ``anchor`` points at a panel: annotations)
  PATCH     /comments/{comment_id}               author only
  DELETE    /comments/{comment_id}               author or workspace admin

Reading needs ``viewer`` on the owning project, posting and editing
``COMMENT_MIN_ROLE``. Models and deployments belong to the workspace, not to a
project: any member reads, members who can write post, and ``@handle``
mentions resolve to the workspace's members. Bodies are markdown stored raw; the web renders them
without HTML. ``@handle`` mentions resolve only to workspace members with
access to the project (handles come from ``GET /projects/{id}/members``).
Deletes are hard deletes: a removed comment is gone, not tombstoned.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import (
    READ_ONLY_WORKSPACE_ROLES,
    effective_role,
    is_workspace_admin,
    member_roles,
    require_experiment_role,
    require_project_role,
    require_run_role,
    require_spec_role,
    require_workspace_writer,
    role_at_least,
)
from pycaret_server.api.project_members import mention_handles
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Comment,
    Dashboard,
    Deployment,
    Experiment,
    PipelineSpec,
    Project,
    RegisteredModel,
    Run,
    User,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["comments"])

TargetType = Literal["experiment", "pipeline_spec", "run", "registered_model", "deployment", "dashboard"]
WORKSPACE_TARGETS = ("registered_model", "deployment", "dashboard")
#: A dashboard comment may point at a panel (``panel:<id>``) and at a spot on its axis (``panel:<id>@2026-03``).
_ANCHOR_RE = re.compile(r"panel:[a-z0-9][a-z0-9_-]{0,31}(@[^\x00-\x1f]{1,40})?")

# Posting is a write on the project, like any other: viewers read the thread.
COMMENT_MIN_ROLE = "editor"
MAX_BODY_CHARS = 10_000

# ``@alice``, ``@alice.smith`` or ``@alice@example.com``; not the middle of an
# email address (``bob@example.com`` mentions nobody).
_MENTION_RE = re.compile(r"(?<![\w@.])@([A-Za-z0-9][\w.+-]*(?:@[\w-]+(?:\.[\w-]+)+)?)")


class CommentWrite(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_BODY_CHARS)
    anchor: str | None = Field(
        default=None,
        max_length=96,
        description="Dashboard comments only: ``panel:<panel id>`` or ``panel:<panel id>@<x label>`` (an annotation).",
    )


class CommentAuthor(BaseModel):
    id: str
    display_name: str | None
    email: str


class CommentMention(BaseModel):
    user_id: str
    display_name: str | None
    handle: str


class CommentRead(BaseModel):
    id: str
    project_id: str | None
    workspace_id: str | None = None
    target_type: TargetType
    target_id: str
    author: CommentAuthor | None
    body: str
    anchor: str | None = None
    mentions: list[CommentMention]
    created_at: datetime
    edited_at: datetime | None
    can_edit: bool
    can_delete: bool


class CommentList(BaseModel):
    items: list[CommentRead]
    total: int


# ---------------------------------------------------------------- helpers


def _clean_body(body: str) -> str:
    text = body.strip()
    if not text:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "comment_cannot_be_empty",
            "comment cannot be empty",
        )
    return text


class Scope:
    """Where a thread lives: a project (access follows the project role) or a whole workspace."""

    def __init__(self, workspace_id: str, project: Project | None = None) -> None:
        self.workspace_id = workspace_id
        self.project = project

    @property
    def project_id(self) -> str | None:
        return self.project.id if self.project is not None else None

    def users(self, db: Session) -> list[User]:
        """Everyone who may be named (all members) in a stable order."""
        if self.project is not None:
            return [u for u, *_ in member_roles(db, self.project)]
        return [
            u
            for u in db.scalars(
                select(User)
                .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
                .where(WorkspaceMember.workspace_id == self.workspace_id)
                .order_by(WorkspaceMember.created_at.asc())
            )
        ]

    def readers(self, db: Session) -> list[User]:
        """Active members who can read the thread."""
        if self.project is not None:
            return [u for u, _m, _e, role, _s in member_roles(db, self.project) if role is not None and u.is_active]
        return [
            u
            for u, m in db.execute(
                select(User, WorkspaceMember)
                .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
                .where(WorkspaceMember.workspace_id == self.workspace_id)
            ).all()
            if u.is_active and m.role != "annotator"
        ]

    def role(self, db: Session, user: Any) -> str | None:
        if self.project is not None:
            return effective_role(db, user, self.project)
        if user.is_superuser or is_workspace_admin(db, user, self.workspace_id):
            return "owner"
        m = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == self.workspace_id, WorkspaceMember.user_id == user.id
            )
        )
        if m is None or m.role == "annotator":
            return None
        return "viewer" if m.role in READ_ONLY_WORKSPACE_ROLES else "editor"


def _scope_of(db: Session, c: Comment) -> Scope:
    if c.project_id:
        p = db.get(Project, c.project_id)
        if p is not None:
            return Scope(p.workspace_id, p)
    return Scope(c.workspace_id or "", None)


def resolve_mentions(db: Session, project: Project | Scope, body: str) -> list[str]:
    """User ids mentioned in ``body`` who can read ``project``, in order of first mention.

    A token matches a member's handle (email local part, or the full email
    when the local part is shared) or their full email, case-insensitively.
    """
    tokens = [t.rstrip(".").lower() for t in _MENTION_RE.findall(body)]
    if not tokens:
        return []
    scope = project if isinstance(project, Scope) else Scope(project.workspace_id, project)
    handles = mention_handles(scope.users(db))
    users = scope.readers(db)
    lookup: dict[str, str] = {}
    for u in users:
        lookup[u.email.lower()] = u.id
        lookup.setdefault(handles[u.id], u.id)
    out: list[str] = []
    for token in tokens:
        uid = lookup.get(token)
        if uid is not None and uid not in out:
            out.append(uid)
    return out


def _serialise(db: Session, rows: list[Comment], user: Any, project: Project | Scope) -> list[CommentRead]:
    ids = {r.author_id for r in rows if r.author_id} | {u for r in rows for u in r.mentions or []}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    scope = project if isinstance(project, Scope) else Scope(project.workspace_id, project)
    handles = mention_handles(scope.users(db))
    role = scope.role(db, user)
    can_comment = role_at_least(role, COMMENT_MIN_ROLE)
    admin = is_workspace_admin(db, user, scope.workspace_id)
    out: list[CommentRead] = []
    for r in rows:
        author = people.get(r.author_id) if r.author_id else None
        mine = r.author_id == user.id
        out.append(
            CommentRead(
                id=r.id,
                project_id=r.project_id,
                workspace_id=r.workspace_id,
                target_type=r.target_type,  # type: ignore[arg-type]
                target_id=r.target_id,
                author=(
                    CommentAuthor(
                        id=author.id, display_name=author.display_name, email=author.email
                    )
                    if author is not None
                    else None
                ),
                body=r.body,
                anchor=r.anchor,
                mentions=[
                    CommentMention(
                        user_id=uid,
                        display_name=people[uid].display_name,
                        handle=handles.get(uid, people[uid].email.lower()),
                    )
                    for uid in (r.mentions or [])
                    if uid in people
                ],
                created_at=r.created_at,
                edited_at=r.edited_at,
                can_edit=mine and can_comment,
                can_delete=(mine and role is not None) or admin,
            )
        )
    return out


def _list(
    db: Session,
    user: Any,
    project: Project | Scope,
    target_type: str,
    target_id: str,
    limit: int,
    offset: int,
    anchor: str | None = None,
) -> CommentList:
    where: tuple[Any, ...] = (Comment.target_type == target_type, Comment.target_id == target_id)
    if anchor is not None:
        where = (*where, Comment.anchor == anchor)
    total = db.scalar(select(func.count()).select_from(Comment).where(*where)) or 0
    rows = db.scalars(
        select(Comment)
        .where(*where)
        .order_by(Comment.created_at.asc(), Comment.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    return CommentList(items=_serialise(db, list(rows), user, project), total=total)


def _create(
    db: Session, user: Any, project: Project | Scope, target_type: str, target_id: str, body: str,
    anchor: str | None = None,
) -> CommentRead:
    text = _clean_body(body)
    if anchor is not None and (target_type != "dashboard" or not _ANCHOR_RE.fullmatch(anchor)):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "comment_anchor_invalid",
            "a comment can only point at a panel of a dashboard (panel:<id>)",
        )
    scope = project if isinstance(project, Scope) else Scope(project.workspace_id, project)
    row = Comment(
        project_id=scope.project_id,
        workspace_id=scope.workspace_id,
        target_type=target_type,
        target_id=target_id,
        author_id=user.id,
        body=text,
        anchor=anchor,
        mentions=resolve_mentions(db, project, text),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _announce(db, user, scope, row, edited=False)
    return _serialise(db, [row], user, project)[0]


def _announce(db: Session, user: Any, scope: Scope, row: Comment, *, edited: bool, before: list[str] | None = None) -> None:
    """Tell the inbox: mentions land in the mentioned people's bell, watchers see the comment.

    Best effort (``activity.emit`` never raises). On an edit only the people newly mentioned hear about it.
    """
    try:
        from pycaret_server.activity import emit

        mentioned = [m for m in (row.mentions or []) if m not in (before or [])]
        who = getattr(user, "display_name", None) or getattr(user, "email", None) or "Someone"
        emit(
            "comment.mentioned" if edited and mentioned else "comment.created",
            workspace_id=scope.workspace_id,
            project_id=scope.project_id,
            entity_kind=row.target_type,
            entity_id=row.target_id,
            actor_id=user.id,
            summary=f"{who}: {row.body[:160]}",
            category="mention" if mentioned and edited else "watch",
            payload={"comment_id": row.id},
            notify=mentioned,
            notify_category="mention",
        )
    except Exception:  # noqa: BLE001
        pass


def delete_comments_for_experiment(db: Session, experiment: Experiment) -> None:
    """Remove the threads of an experiment, its runs and its spec families.

    Comments point at their target by id (no FK), so the experiment delete
    route calls this before deleting. Does not commit.
    """
    run_ids = select(Run.id).where(Run.experiment_id == experiment.id)
    family_ids = select(PipelineSpec.family_id).where(PipelineSpec.experiment_id == experiment.id)
    db.execute(
        delete(Comment)
        .where(
            or_(
                (Comment.target_type == "experiment") & (Comment.target_id == experiment.id),
                (Comment.target_type == "run") & Comment.target_id.in_(run_ids),
                (Comment.target_type == "pipeline_spec") & Comment.target_id.in_(family_ids),
            )
        )
        .execution_options(synchronize_session=False)
    )


Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


# ---------------------------------------------------------------- targets


@router.get("/experiments/{experiment_id}/comments", response_model=CommentList)
def list_experiment_comments(
    experiment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
) -> CommentList:
    e, p = require_experiment_role(db, user, experiment_id, "viewer")
    return _list(db, user, p, "experiment", e.id, limit, offset)


@router.post(
    "/experiments/{experiment_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_experiment_comment(
    experiment_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    e, p = require_experiment_role(db, user, experiment_id, COMMENT_MIN_ROLE)
    return _create(db, user, p, "experiment", e.id, payload.body)


@router.get("/pipeline-specs/{spec_id}/comments", response_model=CommentList)
def list_spec_comments(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
) -> CommentList:
    spec, _e, p = require_spec_role(db, user, spec_id, "viewer")
    return _list(db, user, p, "pipeline_spec", spec.family_id, limit, offset)


@router.post(
    "/pipeline-specs/{spec_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_spec_comment(
    spec_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    spec, _e, p = require_spec_role(db, user, spec_id, COMMENT_MIN_ROLE)
    return _create(db, user, p, "pipeline_spec", spec.family_id, payload.body)


@router.get("/runs/{run_id}/comments", response_model=CommentList)
def list_run_comments(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
) -> CommentList:
    r, _e, p = require_run_role(db, user, run_id, "viewer")
    return _list(db, user, p, "run", r.id, limit, offset)


@router.post(
    "/runs/{run_id}/comments", response_model=CommentRead, status_code=status.HTTP_201_CREATED
)
def create_run_comment(
    run_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    r, _e, p = require_run_role(db, user, run_id, COMMENT_MIN_ROLE)
    return _create(db, user, p, "run", r.id, payload.body)


@router.get("/registered-models/{model_id}/comments", response_model=CommentList)
def list_model_comments(
    model_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
) -> CommentList:
    m = _workspace_target(db, user, RegisteredModel, model_id, "registered_model_not_found", "registered model not found")
    return _list(db, user, Scope(m.workspace_id), "registered_model", m.id, limit, offset)


@router.post(
    "/registered-models/{model_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_model_comment(
    model_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    m = _workspace_target(db, user, RegisteredModel, model_id, "registered_model_not_found", "registered model not found", write=True)
    return _create(db, user, Scope(m.workspace_id), "registered_model", m.id, payload.body)


@router.get("/deployments/{deployment_id}/comments", response_model=CommentList)
def list_deployment_comments(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
) -> CommentList:
    d = _workspace_target(db, user, Deployment, deployment_id, "deployment_not_found", "deployment not found")
    return _list(db, user, Scope(d.workspace_id), "deployment", d.id, limit, offset)


@router.post(
    "/deployments/{deployment_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_deployment_comment(
    deployment_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    d = _workspace_target(db, user, Deployment, deployment_id, "deployment_not_found", "deployment not found", write=True)
    return _create(db, user, Scope(d.workspace_id), "deployment", d.id, payload.body)


@router.get("/dashboards/{dashboard_id}/comments", response_model=CommentList)
def list_dashboard_comments(
    dashboard_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Limit = 100,
    offset: Offset = 0,
    anchor: Annotated[str | None, Query(max_length=96, description="Only the comments of one panel.")] = None,
) -> CommentList:
    d = _workspace_target(db, user, Dashboard, dashboard_id, "dashboard_not_found", "dashboard not found")
    return _list(db, user, Scope(d.workspace_id), "dashboard", d.id, limit, offset, anchor)


@router.post(
    "/dashboards/{dashboard_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_dashboard_comment(
    dashboard_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    """Notes on a dashboard or on one of its panels; ``anchor`` ``panel:<id>[@<x label>]`` makes an annotation."""
    d = _workspace_target(db, user, Dashboard, dashboard_id, "dashboard_not_found", "dashboard not found", write=True)
    return _create(db, user, Scope(d.workspace_id), "dashboard", d.id, payload.body, payload.anchor)


def _workspace_target(db: Session, user: Any, model: Any, ident: str, code: str, message: str, *, write: bool = False) -> Any:
    from pycaret_server.api.workspaces import _require_access

    row = db.get(model, ident)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, code, message)
    if write:
        require_workspace_writer(user, db, row.workspace_id)
    else:
        _require_access(user, db, row.workspace_id)
    return row


def delete_comments_for(db: Session, target_type: str, target_id: str) -> None:
    """Remove the thread of a registered model or deployment (no FK: the caller deletes first)."""
    db.execute(
        delete(Comment)
        .where(Comment.target_type == target_type, Comment.target_id == target_id)
        .execution_options(synchronize_session=False)
    )


# ---------------------------------------------------------------- edit / delete


def _comment(db: Session, user: Any, comment_id: str) -> tuple[Comment, Project | Scope]:
    c = db.get(Comment, comment_id)
    if c is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "comment_not_found", "comment not found")
    if c.project_id is None:
        from pycaret_server.api.workspaces import _require_access

        _require_access(user, db, c.workspace_id or "")
        return c, Scope(c.workspace_id or "", None)
    p = require_project_role(db, user, c.project_id, "viewer", not_found="comment not found")
    return c, p


@router.patch("/comments/{comment_id}", response_model=CommentRead)
def edit_comment(
    comment_id: str,
    payload: CommentWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> CommentRead:
    """Only the author may edit, and only while they can still comment."""
    c, p = _comment(db, user, comment_id)
    if c.author_id != user.id:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_the_author_can_edit_a_comment",
            "only the author can edit a comment",
        )
    if isinstance(p, Scope):
        if not role_at_least(p.role(db, user), COMMENT_MIN_ROLE):
            raise ApiError(status.HTTP_403_FORBIDDEN, "your_workspace_role_is_read_only", "your workspace role is read-only")
    else:
        require_project_role(db, user, p, COMMENT_MIN_ROLE, not_found="comment not found")
    text = _clean_body(payload.body)
    c.body = text
    before = list(c.mentions or [])
    c.mentions = resolve_mentions(db, p, text)
    c.edited_at = datetime.now(UTC)
    db.commit()
    db.refresh(c)
    if set(c.mentions or []) - set(before):
        _announce(db, user, p if isinstance(p, Scope) else Scope(p.workspace_id, p), c, edited=True, before=before)
    return _serialise(db, [c], user, p)[0]


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    comment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """The author, or a workspace admin (moderation), may delete."""
    c, p = _comment(db, user, comment_id)
    ws_id = p.workspace_id
    if c.author_id != user.id and not is_workspace_admin(db, user, ws_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_the_author_or_a_workspace_admin",
            "only the author or a workspace admin can delete a comment",
        )
    db.delete(c)
    db.commit()
