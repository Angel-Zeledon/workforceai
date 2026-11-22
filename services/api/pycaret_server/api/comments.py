"""Comments on experiments, pipeline specs and runs.

Routes:

  GET/POST  /experiments/{experiment_id}/comments
  GET/POST  /pipeline-specs/{spec_id}/comments   (thread per spec family)
  GET/POST  /runs/{run_id}/comments
  PATCH     /comments/{comment_id}               author only
  DELETE    /comments/{comment_id}               author or workspace admin

Reading needs ``viewer`` on the owning project, posting and editing
``COMMENT_MIN_ROLE``. Bodies are markdown stored raw; the web renders them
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
    effective_role,
    is_workspace_admin,
    member_roles,
    require_experiment_role,
    require_project_role,
    require_run_role,
    require_spec_role,
    role_at_least,
)
from pycaret_server.api.project_members import mention_handles
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Comment,
    Experiment,
    PipelineSpec,
    Project,
    Run,
    User,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["comments"])

TargetType = Literal["experiment", "pipeline_spec", "run"]

# Posting is a write on the project, like any other: viewers read the thread.
COMMENT_MIN_ROLE = "editor"
MAX_BODY_CHARS = 10_000

# ``@alice``, ``@alice.smith`` or ``@alice@example.com``; not the middle of an
# email address (``bob@example.com`` mentions nobody).
_MENTION_RE = re.compile(r"(?<![\w@.])@([A-Za-z0-9][\w.+-]*(?:@[\w-]+(?:\.[\w-]+)+)?)")


class CommentWrite(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_BODY_CHARS)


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
    project_id: str
    target_type: TargetType
    target_id: str
    author: CommentAuthor | None
    body: str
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


def resolve_mentions(db: Session, project: Project, body: str) -> list[str]:
    """User ids mentioned in ``body`` who can read ``project``, in order of first mention.

    A token matches a member's handle (email local part, or the full email
    when the local part is shared) or their full email, case-insensitively.
    """
    tokens = [t.rstrip(".").lower() for t in _MENTION_RE.findall(body)]
    if not tokens:
        return []
    rows = member_roles(db, project)
    handles = mention_handles([u for u, *_ in rows])
    users = [u for u, _m, _e, role, _s in rows if role is not None and u.is_active]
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


def _serialise(db: Session, rows: list[Comment], user: Any, project: Project) -> list[CommentRead]:
    ids = {r.author_id for r in rows if r.author_id} | {u for r in rows for u in r.mentions or []}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    workspace_users = [u for u, *_ in member_roles(db, project)]
    handles = mention_handles(workspace_users)
    role = effective_role(db, user, project)
    can_comment = role_at_least(role, COMMENT_MIN_ROLE)
    admin = is_workspace_admin(db, user, project.workspace_id)
    out: list[CommentRead] = []
    for r in rows:
        author = people.get(r.author_id) if r.author_id else None
        mine = r.author_id == user.id
        out.append(
            CommentRead(
                id=r.id,
                project_id=r.project_id,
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
    project: Project,
    target_type: str,
    target_id: str,
    limit: int,
    offset: int,
) -> CommentList:
    where = (Comment.target_type == target_type, Comment.target_id == target_id)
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
    db: Session, user: Any, project: Project, target_type: str, target_id: str, body: str
) -> CommentRead:
    text = _clean_body(body)
    row = Comment(
        project_id=project.id,
        target_type=target_type,
        target_id=target_id,
        author_id=user.id,
        body=text,
        mentions=resolve_mentions(db, project, text),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialise(db, [row], user, project)[0]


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


# ---------------------------------------------------------------- edit / delete


def _comment(db: Session, user: Any, comment_id: str) -> tuple[Comment, Project]:
    c = db.get(Comment, comment_id)
    if c is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "comment_not_found", "comment not found")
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
    require_project_role(db, user, p, COMMENT_MIN_ROLE, not_found="comment not found")
    text = _clean_body(payload.body)
    c.body = text
    c.mentions = resolve_mentions(db, p, text)
    c.edited_at = datetime.now(UTC)
    db.commit()
    db.refresh(c)
    return _serialise(db, [c], user, p)[0]


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    comment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """The author, or a workspace admin (moderation), may delete."""
    c, p = _comment(db, user, comment_id)
    if c.author_id != user.id and not is_workspace_admin(db, user, p.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_the_author_or_a_workspace_admin",
            "only the author or a workspace admin can delete a comment",
        )
    db.delete(c)
    db.commit()
