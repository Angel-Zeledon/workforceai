"""Personal view state of a project: where the caller was, unsaved drafts.

  GET     /projects/{project_id}/my-state[?prefix=]
  GET     /projects/{project_id}/my-state/{key}
  PUT     /projects/{project_id}/my-state/{key}     {value}
  DELETE  /projects/{project_id}/my-state/{key}

Keys used by the web app: ``pipelines`` (where each pipeline was left) and
``draft:<family>:<spec>`` (unsaved pipeline edits). Values are opaque JSON
objects to the server. They are the caller's own preferences, not a change to
the project, so ``viewer`` is enough to write them; nobody else can read them,
and losing access to the project hides them (404).
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.api.schemas import (
    PROJECT_STATE_KEY_PATTERN,
    ProjectStateItem,
    ProjectStateList,
    ProjectStateWrite,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.db import User, UserProjectState, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["project-state"])

#: Largest value stored under one key (a pipeline draft of hundreds of steps fits).
MAX_STATE_BYTES = 256 * 1024
#: Drafts kept per user and project; the oldest ones make room.
MAX_STATE_KEYS = 60
#: Values kept per user over every project; the oldest ones make room.
MAX_USER_KEYS = 120

StateKey = Annotated[str, Path(pattern=PROJECT_STATE_KEY_PATTERN)]


def _row(db: Session, user: User, project_id: str, key: str) -> UserProjectState | None:
    return db.scalar(
        select(UserProjectState).where(
            UserProjectState.user_id == user.id,
            UserProjectState.project_id == project_id,
            UserProjectState.key == key,
        )
    )


def _item(row: UserProjectState) -> ProjectStateItem:
    return ProjectStateItem(key=row.key, value=row.value, updated_at=row.updated_at)


@router.get("/projects/{project_id}/my-state", response_model=ProjectStateList)
def list_my_state(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    prefix: Annotated[str, Query(max_length=120)] = "",
) -> ProjectStateList:
    """The caller's values in this project, newest first."""
    require_project_role(db, user, project_id, "viewer")
    stmt = select(UserProjectState).where(
        UserProjectState.user_id == user.id, UserProjectState.project_id == project_id
    )
    if prefix:
        stmt = stmt.where(UserProjectState.key.startswith(prefix, autoescape=True))
    rows = db.scalars(stmt.order_by(UserProjectState.updated_at.desc())).all()
    return ProjectStateList(items=[_item(r) for r in rows])


@router.get("/projects/{project_id}/my-state/{key}", response_model=ProjectStateItem)
def get_my_state(
    project_id: str,
    key: StateKey,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectStateItem:
    """One value; ``value`` is ``null`` when nothing is stored."""
    require_project_role(db, user, project_id, "viewer")
    row = _row(db, user, project_id, key)
    return _item(row) if row is not None else ProjectStateItem(key=key)


@router.put("/projects/{project_id}/my-state/{key}", response_model=ProjectStateItem)
def put_my_state(
    project_id: str,
    key: StateKey,
    payload: ProjectStateWrite,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectStateItem:
    """Store (replace) one value."""
    require_project_role(db, user, project_id, "viewer")
    try:
        text = json.dumps(payload.value, separators=(",", ":"), allow_nan=False)
    except ValueError as exc:
        # NaN / Infinity are not JSON: Postgres would refuse them.
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_request", str(exc)) from exc
    size = len(text.encode("utf8"))
    if size > MAX_STATE_BYTES:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "project_state_too_large",
            f"state is larger than {MAX_STATE_BYTES // 1024} KB",
            limit_kb=MAX_STATE_BYTES // 1024,
        )
    row = _write(db, user, project_id, key, payload.value)
    _evict(db, user, project_id)
    return row


def _write(
    db: Session, user: User, project_id: str, key: str, value: dict[str, Any]
) -> ProjectStateItem:
    row = _row(db, user, project_id, key)
    if row is None:
        row = UserProjectState(user_id=user.id, project_id=project_id, key=key, value=value)
        db.add(row)
    else:
        row.value = value
    try:
        db.commit()
    except IntegrityError:
        # Another tab stored the same key first: overwrite its value.
        db.rollback()
        row = _row(db, user, project_id, key)
        if row is None:
            raise
        row.value = value
        db.commit()
    db.refresh(row)
    return _item(row)


def _evict(db: Session, user: User, project_id: str) -> None:
    """Old drafts (and, over every project, old values) make room for the newest."""
    stale = list(
        db.scalars(
            select(UserProjectState.id)
            .where(UserProjectState.user_id == user.id)
            .order_by(UserProjectState.updated_at.desc(), UserProjectState.id)
            .offset(MAX_USER_KEYS)
        ).all()
    )
    stale += db.scalars(
        select(UserProjectState.id)
        .where(
            UserProjectState.user_id == user.id,
            UserProjectState.project_id == project_id,
            UserProjectState.key.startswith("draft:"),
        )
        .order_by(UserProjectState.updated_at.desc(), UserProjectState.id)
        .offset(MAX_STATE_KEYS)
    ).all()
    if stale:
        db.execute(
            delete(UserProjectState)
            .where(UserProjectState.id.in_(stale))
            .execution_options(synchronize_session=False)
        )
        db.commit()


@router.delete("/projects/{project_id}/my-state/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_state(
    project_id: str,
    key: StateKey,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Forget one value. Idempotent."""
    require_project_role(db, user, project_id, "viewer")
    db.execute(
        delete(UserProjectState)
        .where(
            UserProjectState.user_id == user.id,
            UserProjectState.project_id == project_id,
            UserProjectState.key == key,
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
