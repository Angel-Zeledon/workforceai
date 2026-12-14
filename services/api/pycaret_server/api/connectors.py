"""Connectors: the gallery catalogue and the schema browser.

Connections themselves (create, test, list, preview, register) are the existing
``/connections`` routes; this module adds what the extra sources need on top:

- ``GET /connectors/catalog``: every source grouped for the gallery (Files, Databases,
  Cloud: AWS / Azure / Google, NoSQL, Warehouses, APIs) with its form fields, capabilities,
  licence, whether its client is installed here, and the sources that are license gaps.
- ``GET /workspaces/{ws}/connections/{id}/describe``: the columns of one table or collection
  (a catalogue query for SQL, a sample for NoSQL).

Failures are coded like the connection test; vendor text never reaches the client.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from pycaret_server.api.connections import (
    _get_connection,
    _require_sql_role,
    _resolve_secret,
    _target_config,
    safe_driver_error,
    stamp_caps,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.connectors import browse as connector_browse
from pycaret_server.connectors.catalog_gaps import GAPS
from pycaret_server.connectors.spec import GROUPS, all_specs
from pycaret_server.datasources import get_driver
from pycaret_server.datasources.factory import availability, list_kinds, maturity
from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit

_log = logging.getLogger(__name__)

router = APIRouter(tags=["connectors"])


@router.get("/connectors/catalog", summary="Every source you can connect to")
def connector_catalog() -> dict[str, Any]:
    """The gallery: groups in display order, each source with its fields and capabilities.

    ``available`` is ``false`` when the source's client library is not installed on this
    server (``missing_package`` names the pip package); ``registered`` is ``false`` for
    entries that are upload formats rather than connections. ``gaps`` lists sources that
    cannot be offered for licence reasons, each with what to use instead.
    """
    registered = set(list_kinds())
    rows: list[dict[str, Any]] = []
    for kind, spec in all_specs().items():
        ok, missing = availability(kind) if kind in registered else (True, None)
        rows.append(
            {
                **spec.as_dict(),
                "registered": kind in registered,
                "available": ok,
                "missing_package": missing,
                "maturity": maturity(kind) if kind in registered else spec.maturity,
            }
        )
    return {"groups": list(GROUPS), "connectors": rows, "gaps": list(GAPS)}


@router.get(
    "/workspaces/{workspace_id}/connections/{connection_id}/describe",
    summary="Columns of one table or collection",
)
def describe_connection_table(
    workspace_id: str,
    connection_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    table: Annotated[str, Query(min_length=1, max_length=512)],
) -> dict[str, Any]:
    """Names, types and nullability of the columns of ``table`` (a sample for NoSQL kinds).

    Needs the role that may run SQL. No rows are returned; use ``preview`` for those.
    """
    _require_sql_role(user, db, workspace_id)
    enforce_limit(request, "connectors:describe", str(user.id), 120, 60)
    c = _get_connection(db, workspace_id, connection_id)
    driver = get_driver(c.kind)
    config = stamp_caps(db, workspace_id, c.kind, _target_config(c, table, None))
    try:
        columns = connector_browse.describe_table(
            driver, config, _resolve_secret(db, c), config.get("table") or table
        )
    except (QueryRejectedError, RowCapExceededError) as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", safe_driver_error(exc, "describe the table")
        ) from exc
    return {"connection_id": c.id, "kind": c.kind, "table": table, "columns": columns}
