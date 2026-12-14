"""Saved pivots: caps and serialisation. Specs only, so nothing stored can go stale."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import User
from pycaret_server.pivot.engine import PivotLimits
from pycaret_server.pivot.models import SavedPivot


def _limits(db: Session, workspace_id: str) -> Any:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return limits


def cell_cap(db: Session, workspace_id: str) -> int:
    """Cells one result may hold: the account cap, never above the hard ceiling."""
    ceiling = get_settings().pivot_max_cells_ceiling
    lim = _limits(db, workspace_id)
    cap = getattr(lim, "max_pivot_cells", None) if lim is not None else None
    return min(ceiling, cap) if cap else ceiling


def row_cap(db: Session, workspace_id: str) -> int | None:
    """Rows one pivot reads: the account cap (``None`` = the loader's own cap only)."""
    lim = _limits(db, workspace_id)
    return getattr(lim, "max_pivot_rows", None) if lim is not None else None


def saved_cap(db: Session, workspace_id: str) -> int | None:
    lim = _limits(db, workspace_id)
    return getattr(lim, "max_saved_pivots", None) if lim is not None else None


def saved_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(SavedPivot).where(SavedPivot.workspace_id == workspace_id)) or 0
    )


def run_limits(db: Session, workspace_id: str) -> PivotLimits:
    return PivotLimits(max_cells=cell_cap(db, workspace_id), time_limit_s=get_settings().ask_time_limit_seconds)


def serialise(db: Session, p: SavedPivot) -> dict[str, Any]:
    owner = db.get(User, p.owner_id) if p.owner_id else None
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "data_source_id": p.data_source_id,
        "name": p.name,
        "owner": {"id": owner.id, "name": owner.display_name or owner.email} if owner else None,
        "spec": p.spec,
        "kind": (p.spec or {}).get("kind", "pivot"),
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }
