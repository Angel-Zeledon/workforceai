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
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from pycaret_server.api.connections import (
    _get_connection,
    _require_sql_role,
    _resolve_secret,
    _target_config,
    safe_driver_error,
    stamp_caps,
)
from pycaret_server.api.data_sources import (
    _staging_dir,
    _store_upload,
    _stream_upload_to_disk,
    clean_source_name,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access  # noqa: F401 - parity with siblings
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_upload
from pycaret_server.connectors import browse as connector_browse
from pycaret_server.connectors.catalog_gaps import GAPS
from pycaret_server.connectors.spec import GROUPS, all_specs
from pycaret_server.datasources import get_driver
from pycaret_server.datasources.factory import availability, list_kinds, maturity
from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError
from pycaret_server.datasources.uploads import upload_key
from pycaret_server.db import Connection, get_db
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


#: Database files a connection can read: the file is uploaded once and lives with the workspace.
_DB_FILES: dict[str, tuple[str, bytes, int]] = {
    # kind: (extension, magic bytes, offset of the magic)
    "sqlite": (".sqlite", b"SQLite format 3\x00", 0),
    "duckdb": (".duckdb", b"DUCK", 8),
}


@router.post(
    "/workspaces/{workspace_id}/connections/upload-database",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a SQLite or DuckDB file as a connection",
)
async def upload_database_file(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    kind: Annotated[str, Form()],
) -> dict[str, Any]:
    """Store a ``.sqlite`` / ``.duckdb`` file in this workspace and create its connection.

    SQLite and DuckDB have no server to dial, so the database *is* a file. It is checked by its
    header bytes, kept under the workspace's upload prefix and opened read-only on a private copy
    for every read; a raw server path is never accepted anywhere. Counts as one connection.
    """
    from pycaret_server.api.connections import _serialise_connection
    from pycaret_server.connectors import limits as connector_limits

    require_workspace_writer(user, db, workspace_id)
    if kind not in _DB_FILES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "database_file_kind_unsupported",
            "Only SQLite and DuckDB files can be uploaded as a connection.",
            kinds=sorted(_DB_FILES),
        )
    ext, magic, offset = _DB_FILES[kind]
    clean = clean_source_name(name)
    connector_limits.check_connection_quota(db, workspace_id)
    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        staged = staging / f"{file_id}{ext}"
        _sha, total = await _stream_upload_to_disk(file, staged)
        check_dataset_upload(db, workspace_id, total)
        with staged.open("rb") as fh:
            head = fh.read(offset + len(magic))
        if head[offset : offset + len(magic)] != magic:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "database_file_not_valid",
                f"The file is not a {kind} database.",
                kind=kind,
            )
        uri = _store_upload(upload_key(workspace_id, file_id, ext), staged)
    c = Connection(
        workspace_id=workspace_id,
        name=clean,
        kind=kind,
        config={"database_file": uri, "file_name": (file.filename or "")[:200], "size_bytes": total},
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return _serialise_connection(c)
