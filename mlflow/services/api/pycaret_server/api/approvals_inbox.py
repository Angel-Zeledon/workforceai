"""One list of every approval waiting in a workspace, whatever its kind.

  GET /workspaces/{ws}/approvals-inbox          pending items of every kind (``?kind=a,b``)

(``GET /workspaces/{ws}/approvals`` already lists the registry promotion workflow, so this lives
beside it.) Each item names the existing route that decides it (``actions``), so authorization
stays where it always was. ``to_decide`` counts what the caller can decide now; ``mine`` marks
what they asked for.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from pycaret_server.activity import approvals
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["approvals-inbox"])


@router.get("/workspaces/{workspace_id}/approvals-inbox", summary="Everything waiting for a decision")
def approvals_inbox(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    kind: str | None = None,
) -> dict[str, Any]:
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)
    wanted = {k.strip() for k in (kind or "").split(",") if k.strip()} or None
    out = approvals.collect(db, user, workspace_id, kinds_filter=wanted)
    out["kinds"] = approvals.kinds()
    return out
