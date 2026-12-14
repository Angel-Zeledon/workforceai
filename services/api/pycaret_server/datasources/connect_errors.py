"""Classify a failed connection test into a clear, client-safe reason.

A connection test fails for a handful of reasons a user can act on: wrong
credentials, a host that cannot be reached, a timeout, a database that does
not exist, or a user without access. Driver messages say which, but they
also carry hosts, user names and DSN fragments, so they never reach the
client. Instead :func:`classify_connect_error` maps the exception to a
:class:`ConnectFailure` whose ``message`` is written by this server.

The mapping prefers structured signals (exception classes, SQLSTATE codes,
MySQL / Oracle / Snowflake error numbers) over message text. The text
fallback runs only after every value the user typed (host, user, database,
...) has been blanked out of it, so a database called ``network`` or a user
called ``timeout`` cannot steer the result.
"""

from __future__ import annotations

import errno
import re
import socket
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from pycaret_server.datasources.sql_guard import QueryRejectedError

AUTH_FAILED = "auth_failed"
HOST_UNREACHABLE = "host_unreachable"
TIMEOUT = "timeout"
DATABASE_NOT_FOUND = "database_not_found"
PERMISSION_DENIED = "permission_denied"
INVALID_CONFIG = "invalid_config"
SSL_FAILED = "ssl_failed"
HOST_BLOCKED = "host_blocked"
DRIVER_UNAVAILABLE = "driver_unavailable"
UNKNOWN = "unknown"
# Object storage / Databricks (integrations).
BUCKET_NOT_FOUND = "bucket_not_found"
OBJECT_NOT_FOUND = "object_not_found"
CREDENTIALS_MISSING = "credentials_missing"
AMBIENT_CREDENTIALS_DISABLED = "ambient_credentials_disabled"
WAREHOUSE_UNAVAILABLE = "warehouse_unavailable"
# Shopify (2026 app model): the connection needs the authorization step, the app belongs to
# another organisation than the store, or the token reads only part of the orders.
SHOPIFY_NOT_AUTHORIZED = "shopify_not_authorized"
SHOPIFY_SHOP_NOT_PERMITTED = "shopify_shop_not_permitted"
#: Warnings: the test passes, but the reader must know (stored as the test message).
SHOPIFY_ORDERS_LIMITED_60D = "shopify_orders_limited_60d"
SHOPIFY_MISSING_SCOPES = "shopify_missing_scopes"
WARNING_CODES = frozenset({SHOPIFY_ORDERS_LIMITED_60D, SHOPIFY_MISSING_SCOPES})

MESSAGES: dict[str, str] = {
    AUTH_FAILED: "Authentication failed. Check the user name and the password or key.",
    HOST_UNREACHABLE: (
        "Could not reach the database server. Check the host and port, and that "
        "this server is allowed to connect to it."
    ),
    TIMEOUT: (
        "The connection timed out. Check the host and port, and any firewall "
        "between this server and the database."
    ),
    DATABASE_NOT_FOUND: "The database was not found. Check the database name.",
    PERMISSION_DENIED: "Signed in, but this user is not allowed to use the database.",
    SSL_FAILED: (
        "The secure (SSL/TLS) connection failed. Check that the database accepts encrypted "
        "connections, or change the SSL setting."
    ),
    HOST_BLOCKED: (
        "This address is not allowed. This service connects only to public addresses; "
        "the operator can allow private ones (PYCARET_ALLOW_PRIVATE_EGRESS)."
    ),
    DRIVER_UNAVAILABLE: (
        "This database type is not installed on this server. Use another type, "
        "or ask the operator to install it."
    ),
    UNKNOWN: "Could not connect. See the server log for details.",
    BUCKET_NOT_FOUND: (
        "The bucket or container was not found. Check its name, the region and the endpoint."
    ),
    OBJECT_NOT_FOUND: "The file or folder was not found in the bucket. Check the path.",
    CREDENTIALS_MISSING: (
        "This connection needs credentials. Link a secret with the access keys or the key file."
    ),
    AMBIENT_CREDENTIALS_DISABLED: (
        "Using the server's own cloud identity is turned off. Link a secret with credentials, "
        "or ask the operator to allow it (PYCARET_OBJECT_ALLOW_AMBIENT_CREDENTIALS)."
    ),
    WAREHOUSE_UNAVAILABLE: (
        "The SQL warehouse could not be used. Check the HTTP path, that the warehouse exists "
        "and is running, and that this identity may use it."
    ),
    SHOPIFY_NOT_AUTHORIZED: (
        "This connection is not authorized in Shopify yet, or the authorization expired. "
        "Press Authorize in Shopify."
    ),
    SHOPIFY_SHOP_NOT_PERMITTED: (
        "Shopify only gives this app a token for stores of its own organisation. For a "
        "client's store, edit the connection to 'A client's store' and authorize in Shopify."
    ),
    SHOPIFY_ORDERS_LIMITED_60D: (
        "Connected, but you will only see orders from the last 60 days: the app lacks the "
        "Read all orders permission (read_all_orders). Add it to the app and test again."
    ),
    SHOPIFY_MISSING_SCOPES: (
        "Connected, but the app cannot read orders, customers or products. Give it read "
        "access to orders (with all orders), customers and products, and test again."
    ),
}

_MESSAGE_CODES = {message: code for code, message in MESSAGES.items()}


@dataclass(frozen=True)
class ConnectFailure:
    """Why a connection test failed: a stable ``code`` and a safe ``message``."""

    code: str
    message: str


def failure(code: str) -> ConnectFailure:
    return ConnectFailure(code, MESSAGES[code])


def code_for_message(message: str | None) -> str | None:
    """The code of a stored failure message (``None`` for other text).

    ``connections.last_test_error`` stores only the message; the web app
    uses the code to show it in the reader's language.
    """
    return _MESSAGE_CODES.get(message or "")


# ------------------------------------------------------------ structured

# SQLSTATE (Postgres / Redshift via psycopg, SQL Server via pyodbc).
_SQLSTATE: dict[str, str] = {
    "28000": AUTH_FAILED,  # invalid authorization specification / login failed
    "28P01": AUTH_FAILED,  # invalid password
    "3D000": DATABASE_NOT_FOUND,  # invalid catalog name
    "42501": PERMISSION_DENIED,  # insufficient privilege
    "08001": HOST_UNREACHABLE,  # unable to establish connection
    "08S01": HOST_UNREACHABLE,  # communication link failure
    "HYT00": TIMEOUT,  # timeout expired
    "HYT01": TIMEOUT,  # connection timeout expired
    "IM002": DRIVER_UNAVAILABLE,  # ODBC driver / data source name not found
}

# MySQL client / server error numbers (pymysql ``args[0]``).
_MYSQL: dict[int, str] = {
    1044: PERMISSION_DENIED,  # access denied for user to database
    1045: AUTH_FAILED,  # access denied (bad user / password)
    1049: DATABASE_NOT_FOUND,  # unknown database
    1698: AUTH_FAILED,  # access denied (auth plugin)
    2003: HOST_UNREACHABLE,  # can't connect to server
    2005: HOST_UNREACHABLE,  # unknown server host
    2026: SSL_FAILED,  # SSL connection error
    3159: SSL_FAILED,  # connections using insecure transport are prohibited
}

# Oracle (oracledb / cx_Oracle ``ORA-`` and thin-mode ``DPY-`` codes).
_ORACLE: dict[str, str] = {
    "ORA-01017": AUTH_FAILED,  # invalid username/password
    "ORA-28000": AUTH_FAILED,  # account locked
    "ORA-01045": PERMISSION_DENIED,  # lacks CREATE SESSION
    "ORA-12154": HOST_UNREACHABLE,  # could not resolve connect identifier
    "ORA-12541": HOST_UNREACHABLE,  # no listener
    "ORA-12543": HOST_UNREACHABLE,  # destination host unreachable
    "ORA-12545": HOST_UNREACHABLE,  # target host does not exist
    "DPY-6005": HOST_UNREACHABLE,  # cannot connect to database
    "ORA-12170": TIMEOUT,  # connect timeout
    "DPY-4011": TIMEOUT,  # connection closed / timed out
    "ORA-12514": DATABASE_NOT_FOUND,  # listener does not know the service
    "ORA-12505": DATABASE_NOT_FOUND,  # listener does not know the SID
    "DPY-6001": DATABASE_NOT_FOUND,  # service name not registered
}
_ORACLE_CODE = re.compile(r"\b(?:ORA|DPY)-\d{4,5}\b")

# Snowflake connector ``errno``.
_SNOWFLAKE: dict[int, str] = {
    390100: AUTH_FAILED,  # incorrect username or password
    390144: AUTH_FAILED,  # JWT token invalid
    390102: PERMISSION_DENIED,  # user temporarily locked / no access
    250003: HOST_UNREACHABLE,  # failed to get a response (bad account URL)
}

# google.api_core / google.auth exception class names (BigQuery).
_GOOGLE: dict[str, str] = {
    "Unauthenticated": AUTH_FAILED,
    "Unauthorized": AUTH_FAILED,
    "RefreshError": AUTH_FAILED,
    "DefaultCredentialsError": AUTH_FAILED,
    "Forbidden": PERMISSION_DENIED,
    "PermissionDenied": PERMISSION_DENIED,
    "NotFound": DATABASE_NOT_FOUND,
    "DeadlineExceeded": TIMEOUT,
    "ServiceUnavailable": HOST_UNREACHABLE,
}

_UNREACHABLE_ERRNOS = {
    getattr(errno, name)
    for name in ("ECONNREFUSED", "EHOSTUNREACH", "ENETUNREACH", "EADDRNOTAVAIL", "EHOSTDOWN")
    if hasattr(errno, name)
} | {10061, 10065, 10051}  # WSAECONNREFUSED, WSAEHOSTUNREACH, WSAENETUNREACH


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """The exception, the DBAPI error SQLAlchemy wraps, and their causes."""
    seen: set[int] = set()
    todo: list[BaseException] = [exc]
    while todo and len(seen) < 16:
        e = todo.pop(0)
        if id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        for nxt in (getattr(e, "orig", None), e.__cause__, e.__context__):
            if isinstance(nxt, BaseException):
                todo.append(nxt)


def _structured(e: BaseException) -> str | None:
    """A reason from the exception's type or error code, if it has one."""
    if isinstance(e, socket.gaierror | ConnectionRefusedError):
        return HOST_UNREACHABLE
    if isinstance(e, TimeoutError):
        return TIMEOUT
    if isinstance(e, OSError) and e.errno in _UNREACHABLE_ERRNOS:
        return HOST_UNREACHABLE

    for attr in ("sqlstate", "pgcode"):
        state = getattr(e, attr, None)
        if isinstance(state, str) and state.upper() in _SQLSTATE:
            return _SQLSTATE[state.upper()]

    names = {cls.__name__ for cls in type(e).__mro__}
    module = type(e).__module__ or ""
    if module.startswith(("google.", "google_")):
        for name, code in _GOOGLE.items():
            if name in names:
                return code

    # Connector libraries added by ``pycaret_server.connectors`` (MongoDB, Redis, ...).
    from pycaret_server.connectors.errors import extra_code

    extra = extra_code(e)
    if extra is not None:
        return extra

    sf_errno = getattr(e, "errno", None)
    if module.startswith("snowflake") and isinstance(sf_errno, int):
        return _SNOWFLAKE.get(sf_errno)

    args = getattr(e, "args", ())
    if args:
        first = args[0]
        if module.startswith(("pymysql", "MySQLdb")) and isinstance(first, int):
            # 2003 covers both "refused" and "(timed out)"; the host in the
            # text is a validated hostname, so it cannot contain the phrase.
            if first == 2003 and "timed out" in str(e).lower():
                return TIMEOUT
            return _MYSQL.get(first)
        if module.startswith("pyodbc") and isinstance(first, str):
            state = first.strip().upper()
            if state in _SQLSTATE:
                return _SQLSTATE[state]
        if module.startswith(("oracledb", "cx_Oracle")):
            code = getattr(first, "full_code", None)
            if isinstance(code, str) and code in _ORACLE:
                return _ORACLE[code]
    return None


# ------------------------------------------------------------ text fallback

# Checked in order. Each pattern is driver wording, matched only after the
# user's own values have been blanked out of the text.
_TEXT: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"invalid access token|token is invalid|invalid_token|unauthorized|http 401|"
            r"status code 401|invalid client secret|invalid_client",
            re.I,
        ),
        AUTH_FAILED,
    ),
    (
        re.compile(
            r"warehouse.{0,40}(?:not found|does not exist|stopped|not running)|"
            r"no such warehouse|invalid http path|resource_does_not_exist",
            re.I,
        ),
        WAREHOUSE_UNAVAILABLE,
    ),
    (
        re.compile(
            r"password authentication failed|authentication failed|access denied for user|"
            r"login failed|invalid username(?:/| or )password|incorrect username or password|"
            r"invalid credentials|invalid authorization specification|"
            r"no password supplied|password is required",
            re.I,
        ),
        AUTH_FAILED,
    ),
    (
        re.compile(
            r"\bssl\b|\btls\b|certificate verify failed|server does not support ssl|"
            r"self[- ]signed certificate|sslv3 alert|handshake failure|no encryption",
            re.I,
        ),
        SSL_FAILED,
    ),
    (
        re.compile(
            r"database \S* ?does not exist|unknown database|cannot open database|"
            r"database \S* ?not found",
            re.I,
        ),
        DATABASE_NOT_FOUND,
    ),
    (
        re.compile(r"timeout expired|timed out|timeout", re.I),
        TIMEOUT,
    ),
    (
        re.compile(
            r"connection refused|could not translate host name|name or service not known|"
            r"getaddrinfo failed|nodename nor servname|no route to host|network is unreachable|"
            r"can't connect to (?:mysql )?server|could not connect to server|"
            r"unknown (?:mysql )?server host|host is unreachable|no such host",
            re.I,
        ),
        HOST_UNREACHABLE,
    ),
    (
        re.compile(r"permission denied|not authorized|insufficient privilege", re.I),
        PERMISSION_DENIED,
    ),
)

_BLANK = "…"


def _scrub(text: str, values: Iterable[Any]) -> str:
    """``text`` with every user-supplied value replaced by a placeholder."""
    for value in sorted({str(v) for v in values if v not in (None, "")}, key=len, reverse=True):
        if len(value) >= 2:
            text = text.replace(value, _BLANK)
    return text


def scrubbed_detail(exc: BaseException | str, secrets: Iterable[str | None]) -> str:
    """Driver text for the server log, with any secret value masked."""
    raw = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    for secret in secrets:
        if secret and len(secret) >= 4:
            raw = raw.replace(secret, "***")
    return raw


def classify_text(text: str, user_values: Iterable[Any] = ()) -> str:
    """A reason code from driver message text alone (user values blanked)."""
    clean = _scrub(text, user_values)
    for pattern, code in _TEXT:
        if pattern.search(clean):
            return code
    for match in _ORACLE_CODE.findall(clean):
        if match in _ORACLE:
            return _ORACLE[match]
    return UNKNOWN


def classify_connect_error(exc: BaseException, user_values: Iterable[Any] = ()) -> ConnectFailure:
    """Map a connection-test exception to a :class:`ConnectFailure`.

    ``user_values`` are the connection's config values (host, user,
    database, ...); they are removed from the driver text before any text
    matching. A name the server itself rejected (:class:`InvalidNameError`
    and other :class:`QueryRejectedError`), and an egress-policy or BigQuery
    credential refusal, keeps its own, server-written message under the
    ``invalid_config`` code.
    """
    if isinstance(exc, QueryRejectedError):
        return ConnectFailure(INVALID_CONFIG, str(exc))
    # Egress-policy and BigQuery-credential refusals are written by this
    # server and name the setting the operator can change.
    from pycaret_server.datasources.bigquery_driver import BigQueryCredentialError
    from pycaret_server.datasources.object_errors import IntegrationError
    from pycaret_server.security.egress import EgressBlockedError

    for e in _chain(exc):
        if isinstance(e, IntegrationError):
            # Written by this server: a stable code and, for config problems, its own text.
            if e.code in MESSAGES and not e.detail:
                return failure(e.code)
            return ConnectFailure(e.code if e.code in MESSAGES else INVALID_CONFIG, str(e))
        if isinstance(e, EgressBlockedError):
            return failure(HOST_BLOCKED)
        if isinstance(e, BigQueryCredentialError):
            return ConnectFailure(INVALID_CONFIG, str(e))
        if isinstance(e, ModuleNotFoundError | ImportError) and not isinstance(
            e, QueryRejectedError
        ):
            return failure(DRIVER_UNAVAILABLE)
    for e in _chain(exc):
        code = _structured(e)
        if code is not None:
            return failure(code)
        # Shopify sign-in problems carry their own code (see shopify_auth.ShopifyAuthError).
        own = getattr(e, "code", None)
        if type(e).__name__ == "ShopifyAuthError" and isinstance(own, str) and own in MESSAGES:
            return failure(own)
    values = list(user_values)
    for e in _chain(exc):
        code = classify_text(f"{type(e).__name__}: {e}", values)
        if code != UNKNOWN:
            return failure(code)
    # A store / CRM API answer worded by this server (rate limit, bad reply, redirect).
    for e in _chain(exc):
        if type(e).__name__ in ("StoreApiError", "ShopifyAuthError"):
            return ConnectFailure(INVALID_CONFIG, str(e))
    return failure(UNKNOWN)
