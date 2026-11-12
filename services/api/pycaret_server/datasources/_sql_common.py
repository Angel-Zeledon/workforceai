"""Shared helpers for the SQL-flavoured datasource drivers.

Deduplicates the "sample-value JSON coercion" and "build the `columns`
list from a DataFrame" logic that ``csv_driver.py`` / ``postgres_driver.py``
each carry their own (working, untouched) inline copy of. Every *new*
SQL driver added after those two uses this module instead of growing a
fourth copy.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote_plus

from pycaret_server.datasources.base import DatasourceDriverError


def quote_userinfo(value: str | None) -> str | None:
    """URL-encode a username or password (kept for callers outside the
    SQL drivers; the drivers now build :class:`sqlalchemy.engine.URL`
    objects with :func:`build_sql_url`, which needs no manual quoting)."""
    if value is None:
        return None
    return quote_plus(value)


# Hostnames, IPv4 and bracketed IPv6 only: nothing that could carry a query
# string (``?charset=sjis``), a path or extra connection options.
_HOST_OK = re.compile(r"[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\]")
# Database / service / SID names: no URL, conninfo (``options=``, spaces) or
# ODBC (``;``, ``{}``) syntax characters.
_NAME_OK = re.compile(r"[A-Za-z0-9_.$#-]+")
_ODBC_DRIVER_OK = re.compile(r"[A-Za-z0-9 ._()+-]+")


def checked_host(value: Any) -> str:
    host = str(value)
    if not _HOST_OK.fullmatch(host):
        raise DatasourceDriverError(
            "The host must be a plain hostname or IP address (letters, digits, '.', '-')."
        )
    return host


def checked_name(value: Any, what: str) -> str:
    name = str(value)
    if not _NAME_OK.fullmatch(name):
        raise DatasourceDriverError(f"The {what} may only contain letters, digits and _ . $ # -.")
    return name


def checked_port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise DatasourceDriverError("The port must be a number.") from exc
    if not 0 < port < 65536:
        raise DatasourceDriverError("The port must be between 1 and 65535.")
    return port


def checked_odbc_driver(value: Any) -> str:
    name = str(value)
    if not _ODBC_DRIVER_OK.fullmatch(name):
        raise DatasourceDriverError("The ODBC driver name contains unsupported characters.")
    return name


def build_sql_url(
    drivername: str,
    *,
    user: str | None,
    password: str | None,
    host: Any,
    port: Any,
    database: Any = None,
    query: dict[str, str] | None = None,
) -> Any:
    """A :class:`sqlalchemy.engine.URL` built from parts, never from a string.

    ``URL.create`` keeps every part separate (no re-parsing), so a user or
    password needs no escaping, and host / database / port are validated so
    they cannot smuggle a query string or connection options
    (``?charset=sjis``, ``options=-c ...``) into the DBAPI ``connect`` call.
    """
    from sqlalchemy.engine import URL

    return URL.create(
        drivername,
        username=user or None,
        password=password or None,
        host=checked_host(host),
        port=checked_port(port),
        database=checked_name(database, "database name") if database else None,
        query=query or {},
    )


def render_url(url: Any) -> str:
    """Full URL text (password included), for tests and debugging only."""
    return url.render_as_string(hide_password=False)


def jsonable(v: Any) -> Any:
    """Coerce a pandas/numpy scalar into something ``json.dumps`` accepts."""
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except Exception:  # noqa: BLE001
        pass
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def columns_from_dataframe(df: Any, *, nullable: bool = True) -> list[dict[str, Any]]:
    """Build the ``SchemaDescription.columns`` list from a sampled DataFrame.

    ``nullable=True`` matches the Postgres driver's behaviour (a LIMITed
    sample can't prove a column is non-nullable); drivers reading a fully
    materialised local file (CSV/Excel/Parquet) pass ``nullable=False``
    default reasoning-per-column instead — see those drivers.
    """
    columns: list[dict[str, Any]] = []
    for col in df.columns:
        s = df[col]
        non_null = s.dropna()
        sample = non_null.iloc[0] if non_null.shape[0] else None
        columns.append(
            {
                "name": str(col),
                "dtype": str(s.dtype),
                "nullable": nullable,
                "sample": jsonable(sample),
            }
        )
    return columns


def sample_rows_from_dataframe(df: Any) -> list[dict[str, Any]]:
    """JSON-safe ``list[dict]`` for ``SchemaDescription.sample_rows``."""
    return [{k: jsonable(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def make_engine(url: str) -> Any:
    """Per-call SQLAlchemy engine without a connection pool.

    Drivers build an engine per request; ``NullPool`` closes the DBAPI
    connection as soon as it is released, so nothing lingers between calls.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    return create_engine(url, poolclass=NullPool)
