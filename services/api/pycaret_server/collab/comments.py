"""Comments on notebook cells: threads (a comment plus its replies) that follow the cell by id.

Reading needs access to the notebook; writing needs edit access; the author edits their own text;
the author, whoever may edit the notebook, or a workspace admin resolves a thread; the author or a
workspace admin deletes. ``@handle`` mentions resolve exactly like comments elsewhere: only to
people who can read the notebook's project, and they get an inbox notice.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.comments import Scope, resolve_mentions
from pycaret_server.api.project_access import is_workspace_admin
from pycaret_server.api.project_members import mention_handles
from pycaret_server.collab import limits
from pycaret_server.collab.models import CollabComment
from pycaret_server.db import Notebook, Project, User
from pycaret_server.errors import ApiError

MAX_BODY_CHARS = 5_000
MAX_CELL_ID = 64


def _scope(db: Session, nb: Notebook) -> Scope:
    project = db.get(Project, nb.project_id)
    return Scope(nb.workspace_id, project)


def _clean(body: Any) -> str:
    text = body.strip() if isinstance(body, str) else ""
    if not text:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "comment_cannot_be_empty", "comment cannot be empty"
        )
    if len(text) > MAX_BODY_CHARS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "collab_comment_too_long",
            f"A comment can have {MAX_BODY_CHARS} characters at most. Shorten it and try again.",
            max=MAX_BODY_CHARS,
        )
    return text


def _view(db: Session, rows: list[CollabComment], user: Any, nb: Notebook, can_write: bool) -> list[dict[str, Any]]:
    ids = {r.author_id for r in rows if r.author_id} | {u for r in rows for u in (r.mentions or [])}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    scope = _scope(db, nb)
    handles = mention_handles(scope.users(db)) if rows else {}
    admin = is_workspace_admin(db, user, nb.workspace_id)
    out = []
    for r in rows:
        author = people.get(r.author_id) if r.author_id else None
        mine = r.author_id == user.id
        out.append(
            {
                "id": r.id,
                "notebook_id": r.notebook_id,
                "cell_id": r.cell_id,
                "parent_id": r.parent_id,
                "body": r.body,
                "quote": r.quote,
                "author": (
                    {"id": author.id, "display_name": author.display_name, "email": author.email}
                    if author is not None
                    else None
                ),
                "mentions": [
                    {
                        "user_id": uid,
                        "display_name": people[uid].display_name,
                        "handle": handles.get(uid, people[uid].email.lower()),
                    }
                    for uid in (r.mentions or [])
                    if uid in people
                ],
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "edited_at": r.edited_at.isoformat() if r.edited_at else None,
                "resolved": r.resolved_at is not None,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                "resolved_by": r.resolved_by,
                "can_edit": mine and can_write,
                "can_resolve": can_write or mine,
                "can_delete": mine or admin,
            }
        )
    return out


def list_threads(
    db: Session, user: Any, nb: Notebook, *, can_write: bool, cell_id: str | None = None, resolved: bool | None = None
) -> list[dict[str, Any]]:
    """Every comment of the notebook (oldest first), grouped by the client into threads via ``parent_id``.

    ``resolved`` filters by the thread: replies follow their root.
    """
    q = select(CollabComment).where(CollabComment.notebook_id == nb.id)
    if cell_id:
        q = q.where(CollabComment.cell_id == cell_id)
    rows = list(db.scalars(q.order_by(CollabComment.created_at.asc(), CollabComment.id.asc()).limit(2000)))
    if resolved is not None:
        roots = {r.id: r.resolved_at is not None for r in rows if r.parent_id is None}
        rows = [r for r in rows if roots.get(r.parent_id or r.id, False) == resolved]
    return _view(db, rows, user, nb, can_write)


def create(
    db: Session,
    user: Any,
    nb: Notebook,
    *,
    cell_id: str,
    body: Any,
    parent_id: str | None = None,
    quote: str | None = None,
) -> dict[str, Any]:
    text = _clean(body)
    if not isinstance(cell_id, str) or not cell_id or len(cell_id) > MAX_CELL_ID:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "collab_cell_invalid", "that cell id is not valid")
    if parent_id is not None:
        parent = db.get(CollabComment, parent_id)
        if parent is None or parent.notebook_id != nb.id or parent.parent_id is not None:
            raise ApiError(status.HTTP_404_NOT_FOUND, "collab_comment_not_found", "that comment was not found")
        cell_id = parent.cell_id
        quote = parent.quote
    limits.check_new_comment(db, nb.workspace_id)
    scope = _scope(db, nb)
    row = CollabComment(
        notebook_id=nb.id,
        workspace_id=nb.workspace_id,
        cell_id=cell_id,
        parent_id=parent_id,
        body=text,
        quote=(quote or "").strip().splitlines()[0][:200] if quote and quote.strip() else None,
        mentions=resolve_mentions(db, scope, text),
        author_id=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _announce(db, user, nb, row)
    return _view(db, [row], user, nb, True)[0]


def _announce(db: Session, user: Any, nb: Notebook, row: CollabComment) -> None:
    """Best effort: mentioned people get a notice (``activity.emit`` never raises into the caller)."""
    try:
        from pycaret_server.activity import emit

        who = getattr(user, "display_name", None) or getattr(user, "email", None) or "Someone"
        emit(
            "comment.created",
            workspace_id=nb.workspace_id,
            project_id=nb.project_id,
            entity_kind="notebook",
            entity_id=nb.id,
            actor_id=user.id,
            summary=f"{who} on {nb.name}: {row.body[:160]}",
            category="mention" if row.mentions else "watch",
            payload={"comment_id": row.id, "cell_id": row.cell_id},
            notify=list(row.mentions or []),
            notify_category="mention",
        )
    except Exception:  # noqa: BLE001
        pass


def _get(db: Session, nb: Notebook, comment_id: str) -> CollabComment:
    row = db.get(CollabComment, comment_id)
    if row is None or row.notebook_id != nb.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "collab_comment_not_found", "that comment was not found")
    return row


def edit(db: Session, user: Any, nb: Notebook, comment_id: str, body: Any) -> dict[str, Any]:
    row = _get(db, nb, comment_id)
    if row.author_id != user.id:
        raise ApiError(status.HTTP_403_FORBIDDEN, "collab_comment_not_yours", "only the author can edit a comment")
    row.body = _clean(body)
    row.mentions = resolve_mentions(db, _scope(db, nb), row.body)
    row.edited_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return _view(db, [row], user, nb, True)[0]


def set_resolved(db: Session, user: Any, nb: Notebook, comment_id: str, resolved: bool) -> dict[str, Any]:
    row = _get(db, nb, comment_id)
    if row.parent_id is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "collab_resolve_root_only", "resolve the first comment of the thread, not a reply"
        )
    row.resolved_at = datetime.now(UTC) if resolved else None
    row.resolved_by = user.id if resolved else None
    db.commit()
    db.refresh(row)
    return _view(db, [row], user, nb, True)[0]


def delete(db: Session, user: Any, nb: Notebook, comment_id: str) -> None:
    row = _get(db, nb, comment_id)
    if row.author_id != user.id and not is_workspace_admin(db, user, nb.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "collab_comment_not_yours", "only the author or a workspace admin can delete a comment"
        )
    # Replies go with their thread (the FK cascades on a real database; SQLite tests need the explicit pass).
    for child in db.scalars(select(CollabComment).where(CollabComment.parent_id == row.id)):
        db.delete(child)
    db.delete(row)
    db.commit()
