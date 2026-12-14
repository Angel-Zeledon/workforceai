"""Calls into packages that may not be on this branch yet: ``try``-import seams.

* ``activity.emit`` (inbox-activity) - a no-op until that package lands, then every call records
  the event and fills the inbox of the people named.
* ``entities.link`` (entity-graph) - until it lands the same edge is written straight into the
  ``lineage`` table (same columns), idempotently, so the graph shows it the day the package arrives.
* ``bi_security`` (row security) - viewer and frame filter; when the module is missing nothing is
  protected, so nothing needs filtering.

Nothing here raises: a missing inbox or graph must never break the request flow.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)

try:  # inbox-activity
    from pycaret_server.activity import emit as _emit
except ImportError:  # the package is not on this branch yet

    def _emit(*args: Any, **kwargs: Any) -> None:
        return None


def emit(verb: str, *, workspace_id: str, **kwargs: Any) -> None:
    """Record an activity event; never raises."""
    try:
        _emit(verb, workspace_id=workspace_id, **kwargs)
    except Exception:  # noqa: BLE001 - an inbox problem must not fail the action
        _log.warning("activity event %s was not recorded", verb, exc_info=True)


# --------------------------------------------------------------------- entity graph

#: Kinds this package adds to the graph's registry when the registry exists.
REQUEST_KIND = "data_request"
_registered = False


def register_kinds() -> None:
    """Teach the entity graph about requests (idempotent; a no-op without the graph)."""
    global _registered
    if _registered:
        return
    _registered = True
    try:
        from pycaret_server.entities import registry

        if registry.get(REQUEST_KIND) is None:
            registry.register(
                registry.EntityKind(
                    REQUEST_KIND,
                    "work",
                    "pycaret_server.requests.models:DataRequest",
                    name_attr="title",
                    url="/workspaces/{ws}/requests?request={id}",
                    optional=True,
                )
            )
    except Exception:  # noqa: BLE001 - the graph is optional here
        _log.debug("entity graph not available: request kind not registered", exc_info=True)


def link(
    db: Session,
    src: tuple[str, str],
    dst: tuple[str, str],
    relation: str,
    *,
    workspace_id: str,
    meta: dict[str, Any] | None = None,
) -> None:
    """Record ``src --relation--> dst``; uses ``entities.link`` when present, else the table."""
    register_kinds()
    try:
        from pycaret_server.entities import link as entity_link
    except ImportError:
        entity_link = None
    if entity_link is not None:
        try:
            entity_link(db, src, dst, relation, workspace_id=workspace_id, meta=meta, strict=False)
            return
        except Exception:  # noqa: BLE001 - fall through to the direct write
            _log.warning("entities.link failed; writing the edge directly", exc_info=True)
    _direct_link(db, src, dst, relation, workspace_id, meta)


def _direct_link(
    db: Session,
    src: tuple[str, str],
    dst: tuple[str, str],
    relation: str,
    workspace_id: str,
    meta: dict[str, Any] | None,
) -> None:
    from pycaret_server.db import Lineage

    key = (workspace_id, src[0], src[1], dst[0], dst[1], relation)
    for obj in db.new:
        if (
            isinstance(obj, Lineage)
            and (
                obj.workspace_id,
                obj.source_kind,
                obj.source_id,
                obj.target_kind,
                obj.target_id,
                obj.relation,
            )
            == key
        ):
            return
    exists = db.scalar(
        select(Lineage.id).where(
            Lineage.workspace_id == workspace_id,
            Lineage.source_kind == src[0],
            Lineage.source_id == src[1],
            Lineage.target_kind == dst[0],
            Lineage.target_id == dst[1],
            Lineage.relation == relation,
        )
    )
    if exists:
        return
    db.add(
        Lineage(
            workspace_id=workspace_id,
            source_kind=src[0],
            source_id=src[1],
            target_kind=dst[0],
            target_id=dst[1],
            relation=relation,
            metadata_json=meta,
        )
    )


# ----------------------------------------------------------------------- row security


def policies_on(db: Session, workspace_id: str, data_source_id: str) -> list[Any]:
    """Row-security policies on a data source (empty without the row-security package)."""
    try:
        from pycaret_server.bi_security import rowsec
    except ImportError:
        return []
    return list(rowsec.policies_for(db, workspace_id, "data_source", data_source_id))


def secure_frame(db: Session, user: Any, workspace_id: str, data_source_id: str, frame: Any) -> Any:
    """``frame`` limited to the rows ``user`` may see on that data source (a no-op when unprotected)."""
    try:
        from pycaret_server.bi_security import rowsec
    except ImportError:
        return frame
    viewer = rowsec.viewer_for(db, user, workspace_id)
    return rowsec.secure_frame(db, viewer, "data_source", data_source_id, frame)


def names(items: Iterable[Any]) -> list[str]:
    return [str(i) for i in items]
