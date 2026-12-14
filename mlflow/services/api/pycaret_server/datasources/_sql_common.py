"""Shared helpers for the SQL-flavoured datasource drivers.

Deduplicates the "sample-value JSON coercion" and "build the `columns`
list from a DataFrame" logic that ``csv_driver.py`` / ``postgres_driver.py``
each carry their own (working, untouched) inline copy of. Every *new*
SQL driver added after those two uses this module instead of growing a
fourth copy.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import quote_plus

from pycaret_server.datasources.sql_guard import InvalidNameError


def quote_userinfo(value: str | None) -> str | None:
    """URL-encode a username or password (kept for callers outside the
    SQL drivers; the drivers now build :class:`sqlalchemy.engine.URL`
    objects with :func:`build_sql_url`, which needs no manual quoting)."""
    if value is None:
        return None
    return quote_plus(value)


# Hostnames and IPv4 only (IPv6 is checked with ``ipaddress``): nothing that
# could carry a query string (``?charset=sjis``), a path or connection options.
_HOSTNAME_OK = re.compile(r"[A-Za-z0-9._-]+")
# Oracle service names / SIDs end up inside a TNS descriptor
# ``(CONNECT_DATA=(SERVICE_NAME=...))``: no descriptor syntax characters.
_NAME_OK = re.compile(r"[A-Za-z0-9_.$#-]+")
_ODBC_DRIVER_OK = re.compile(r"[A-Za-z0-9 ._()+-]+")
_HOST_ERROR = (
    "The host must be a plain hostname or an IPv4 / IPv6 address "
    "(IPv6 zone ids such as %eth0 are not supported)."
)


def checked_host(value: Any) -> str:
    """A hostname, IPv4 address or IPv6 address (brackets optional, stripped).

    IPv6 is returned bare (``::1``): every driver takes the address as its
    own argument, so URL brackets would reach it as part of the name. Zone
    ids (``fe80::1%eth0``) are rejected: the text after ``%`` is free-form.
    """
    host = str(value)
    if _HOSTNAME_OK.fullmatch(host):
        return host
    bare = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    if ":" not in bare or "%" in bare:
        raise InvalidNameError(_HOST_ERROR)
    try:
        return str(ipaddress.IPv6Address(bare))
    except ValueError as exc:
        raise InvalidNameError(_HOST_ERROR) from exc


def checked_name(value: Any, what: str) -> str:
    """Strict check for Oracle service names / SIDs (TNS descriptor text)."""
    name = str(value)
    if not _NAME_OK.fullmatch(name):
        raise InvalidNameError(f"The {what} may only contain letters, digits and _ . $ # -.")
    return name


def checked_database(value: Any) -> str:
    """A database name: anything printable.

    The name is passed to the driver as its own argument (``URL.create``):
    psycopg quotes it in the conninfo string, pyodbc wraps it in braces when
    it holds ``;`` and pymysql sends it in the handshake, so spaces, ``;``,
    ``=`` or non-ASCII letters cannot add options. Only NUL and control
    characters (which some drivers truncate at or mangle) are refused.
    """
    name = str(value)
    if not name.strip() or any(ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in name):
        raise InvalidNameError("The database name must not be blank or contain control characters.")
    return name


def checked_port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise InvalidNameError("The port must be a number.") from exc
    if not 0 < port < 65536:
        raise InvalidNameError("The port must be between 1 and 65535.")
    return port


def checked_odbc_driver(value: Any) -> str:
    name = str(value)
    if not _ODBC_DRIVER_OK.fullmatch(name):
        raise InvalidNameError("The ODBC driver name contains unsupported characters.")
    return name


SSL_MODES = ("default", "require", "verify")


def checked_ssl_mode(config: dict[str, Any]) -> str:
    """The connection's ``ssl_mode``: ``default`` (the driver's own behaviour),
    ``require`` (encrypted, certificate not checked) or ``verify`` (encrypted
    and the certificate is checked against the system's trusted roots)."""
    raw = config.get("ssl_mode")
    mode = "default" if raw in (None, "") else str(raw).strip().lower()
    if mode not in SSL_MODES:
        raise InvalidNameError("The SSL setting must be default, require or verify.")
    return mode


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
        database=checked_database(database) if database else None,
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

    from pycaret_server.security.egress import guard_sql_engine

    # The host is egress-checked on every connect (DC-3).
    return guard_sql_engine(create_engine(url, poolclass=NullPool))
