"""Optional neighbours, reached through ``try``-imports so merge order does not matter.

* ``activity.emit`` (inbox-activity): feed and inbox events.
* ``write_frame`` (pred-to-data): the driver method
  ``write_frame(conn, table, frame, mode="append" | "merge", keys=None)``.
* ``entities.link`` (entity-graph): edges between entities; we insert ``Lineage`` rows directly.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from pycaret_server.transforms.errors import TransformError

_log = logging.getLogger(__name__)


def emit_activity(db: Session, workspace_id: str, kind: str, **fields: Any) -> None:
    """Announce an event to the activity feed (inbox-activity); never fails the caller.

    ``kind`` is the verb (``transform.run_failed``); a ``data_source_id`` or ``model_id`` field
    names the entity the event is about, and every field travels in the payload.
    """
    del db  # emit opens its own session, so a rollback of the caller does not lose the event
    try:
        from pycaret_server.activity import emit
    except Exception:  # noqa: BLE001 - activity package absent from this build
        return
    entity_kind = entity_id = None
    if fields.get("data_source_id"):
        entity_kind, entity_id = "data_source", str(fields["data_source_id"])
    elif fields.get("model_id"):
        entity_kind, entity_id = "transform_model", str(fields["model_id"])
    try:
        emit(
            kind,
            workspace_id=workspace_id,
            entity_kind=entity_kind,
            entity_id=entity_id,
            payload={k: (v if isinstance(v, (int, float, bool)) or v is None else str(v)) for k, v in fields.items()},
        )
    except Exception:  # noqa: BLE001
        _log.warning("activity emit %s failed", kind, exc_info=True)


def write_frame(
    conn: Any, table: str, frame: pd.DataFrame, *, mode: str = "append", keys: list[str] | None = None
) -> int:
    """Write ``frame`` to ``table`` of connection ``conn`` through its driver."""
    if mode not in ("append", "merge"):
        raise TransformError("transform_write_invalid", "the write mode is append or merge", mode=str(mode)[:20])
    fn = None
    try:
        from pycaret_server.datasources import get_driver

        fn = getattr(get_driver(conn.kind), "write_frame", None)
    except Exception:  # noqa: BLE001
        fn = None
    if fn is None:
        try:
            from pycaret_server.pred_sink import write_frame as fn  # type: ignore[import-not-found,no-redef]
        except Exception:  # noqa: BLE001
            fn = None
    if fn is None:
        raise TransformError(
            "transform_write_unavailable",
            "this kind of connection cannot be written to yet",
            kind=str(getattr(conn, "kind", ""))[:30],
        )
    try:
        wrote = fn(conn, table, frame, mode=mode, keys=keys)
    except TransformError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TransformError(
            "transform_write_failed",
            "the table could not be written",
            retryable=True,
            reason=type(exc).__name__,
        ) from exc
    return int(wrote) if isinstance(wrote, int) else int(len(frame))
