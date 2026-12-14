"""Small helpers shared by the SQL engine connectors."""

from __future__ import annotations

import os
import tempfile
import threading
from typing import Any

from pycaret_server.connectors import common
from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.datasources.sql_guard import InvalidNameError

_TRUE = {"1", "true", "yes", "on", "y"}


def truthy(value: Any, default: bool = False) -> bool:
    """A form value (``"true"``, ``True``, ``1``) as a boolean."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE


def literal(value: Any) -> str:
    """A string as an SQL literal for catalogue lookups (quotes doubled, no control characters)."""
    text = str(value)
    if any(ord(c) < 32 or ord(c) == 127 for c in text) or "\\" in text:
        raise InvalidNameError("The name contains a control character or a backslash.")
    return "'" + text.replace("'", "''") + "'"


def split_table(table: str) -> tuple[str | None, str]:
    """``schema.name`` -> ``(schema, name)``; a bare name has no schema."""
    if "." in table:
        schema, name = table.split(".", 1)
        return schema, name
    return None, table


def bad_config(message: str) -> IntegrationError:
    return IntegrationError(ce.INVALID_CONFIG, message, detail=True)


def db_file_cap() -> int:
    """Largest database file copied for a read (bytes)."""
    s = common.settings()
    return int(getattr(s, "upload_max_decompressed_bytes", 0) or 512 * 1024 * 1024)


class TempFileConn:
    """A DBAPI connection that owns a temporary copy of the database file.

    The copy is deleted (and an optional watchdog timer cancelled) when the connection closes,
    so nothing of a customer's database stays on disk between calls.
    """

    def __init__(self, conn: Any, path: str, timer: threading.Timer | None = None) -> None:
        self._conn = conn
        self._path = path
        self._timer = timer

    def cursor(self) -> Any:
        return self._conn.cursor()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        try:
            self._conn.close()
        finally:
            try:
                os.unlink(self._path)
            except OSError:
                pass

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


def materialize_upload(config: dict[str, Any], suffix: str) -> str:
    """Copy the uploaded database file named by ``database_file`` to a private temp file.

    Only a server-issued upload location of the reading workspace is accepted: the location is
    checked by ``uploads.read_upload_bytes`` (under ``data-sources/<workspace>/``), and the
    workspace is the server-stamped one, never a value from the config. A raw filesystem path is
    refused.
    """
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import driver_workspace, read_upload_bytes

    location = str(config.get("database_file") or "").strip()
    if not location:
        raise bad_config("Choose the database file: it must be a file uploaded to this workspace.")
    workspace = driver_workspace(config)
    try:
        blob = read_upload_bytes({"path": location}, workspace_id=workspace)
    except DatasourceDriverError as exc:
        raise bad_config(
            "The database file was not found among this workspace's uploads."
        ) from exc
    if len(blob) > db_file_cap():
        raise bad_config("The database file is larger than the server accepts.")
    fd, path = tempfile.mkstemp(prefix="pc-db-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
    except Exception:
        os.unlink(path)
        raise
    return path
