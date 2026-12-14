"""Phase 4: Connection + Secret + Dataset + Lineage routes.

These are the new "data catalog" endpoints. Existing
``/workspaces/{ws}/data-sources`` keeps working — DataSource is now
optionally backed by a Connection for richer types, but CSV uploads
still operate without one.

Auth: every route is workspace-scoped and runs through
``_require_access``.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.data_sources import (
    _check_name_available,
    clean_source_name,
    invalidate_profile_cache,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.datasources import catalogue, get_driver, list_kinds
from pycaret_server.datasources.factory import NON_TABLE_KINDS, OBJECT_KINDS
from pycaret_server.datasources.connect_errors import (
    UNKNOWN,
    ConnectFailure,
    classify_connect_error,
    classify_text,
    code_for_message,
    scrubbed_detail,
)
from pycaret_server.datasources.connect_errors import failure as connect_failure
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.datasources.redaction import redact_config, redact_urls_in_text
from pycaret_server.datasources.sql_guard import (
    MAX_QUERY_CHARS,
    QueryRejectedError,
    RowCapExceededError,
    validate_readonly_query,
)
from pycaret_server.datasources.uploads import (
    UPLOAD_KINDS,
    UPLOAD_WORKSPACE_KEY,
    strip_server_only_keys,
)
from pycaret_server.db import (
    Connection,
    Dataset,
    DataSource,
    Lineage,
    Secret,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit, limit_by_ip

_log = logging.getLogger(__name__)

router = APIRouter(tags=["data-catalog"])


# ──────────────────────────────────────────────── secrets


# --------------------------------------------------------------- guards

# Workspace roles that may run SQL against a connection (test, browse,
# preview, register). Connections were previously usable by any member;
# running arbitrary SQL is stricter: workspace admins plus the roles that
# build datasets. ``viewer`` and ``service_account`` are read-only.
SQL_RUN_ROLES = ADMIN_ROLES | frozenset({"ml_engineer", "data_scientist", "member"})


def _require_sql_role(user: Any, db: Session, workspace_id: str) -> None:
    """403 unless the caller may run queries against workspace connections."""
    m = _require_access(user, db, workspace_id)
    if user.is_superuser:
        return
    if m is None or m.role not in SQL_RUN_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_run_queries_against",
            "your workspace role cannot run queries against connections",
        )


def _can_run_sql(user: Any, membership: Any) -> bool:
    """Same rule as :func:`_require_sql_role`, as a boolean (no DB lookup)."""
    return bool(user.is_superuser) or (membership is not None and membership.role in SQL_RUN_ROLES)


def check_secret_binding(
    db: Session, user: Any, workspace_id: str, secret_id: Any, membership: Any
) -> str | None:
    """Validate a ``secret_id`` a caller wants to bind; return it (or None).

    A secret may only be bound inside its own workspace, and only by a
    workspace admin or the secret's creator (audit DC-2): binding decides
    where the plaintext is sent, so a member who can list secret ids must
    not be able to pair someone else's credential with an endpoint they
    control.
    """
    if secret_id in (None, ""):
        return None
    s = db.get(Secret, str(secret_id))
    if s is None or s.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "secret_not_found_in_this_workspace",
            "secret not found in this workspace",
        )
    is_admin = bool(user.is_superuser) or (
        membership is not None and membership.role in ADMIN_ROLES
    )
    if not is_admin and s.created_by != user.id:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "only_a_workspace_admin_or_the_secret",
            "only a workspace admin or the secret's creator can use this secret",
        )
    return s.id


def decrypt_workspace_secret(db: Session, secret_id: str | None, workspace_id: str) -> str | None:
    """Plaintext of ``secret_id`` if it belongs to ``workspace_id``, else None.

    Every resolver goes through here, so a row bound to another tenant's
    secret before the binding checks existed still never decrypts it.
    """
    if not secret_id:
        return None
    s = db.get(Secret, secret_id)
    if s is None or s.workspace_id != workspace_id:
        if s is not None:
            _log.warning(
                "refused to resolve secret %s of workspace %s for workspace %s",
                secret_id,
                s.workspace_id,
                workspace_id,
            )
        return None
    try:
        plain = decrypt(s.value_encrypted)
    except Exception:  # noqa: BLE001
        return None
    # A Shopify OAuth credential rotates on refresh; remember where to save the new pair.
    from pycaret_server.datasources.shopify_auth import note_secret

    note_secret(plain, s.id)
    return plain


def _get_connection(db: Session, workspace_id: str, connection_id: str) -> Connection:
    """The workspace's connection, 404 otherwise; upload kinds are refused.

    Upload kinds read a file named in the config, so a connection of that
    kind (only creatable before DC-1 was fixed) must never reach a driver.
    """
    c = db.get(Connection, connection_id)
    if c is None or c.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "connection_not_found", "connection not found")
    if c.kind in UPLOAD_KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "file_uploads_are_not_connections_upload_the",
            "file uploads are not connections; upload the file as a data source",
        )
    return c


_ERROR_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"password|authenticat|login failed|access denied|invalid user", re.I),
        "Authentication failed. Check the user and password.",
    ),
    (
        re.compile(r"timeout|timed out|cancel", re.I),
        "The database took too long to respond.",
    ),
    (
        re.compile(
            r"refused|unreachable|could not translate|name or service|getaddrinfo|"
            r"no route|could not connect|connection (?:reset|closed)|network",
            re.I,
        ),
        "Could not reach the database server. Check the host and port.",
    ),
    (
        re.compile(r"permission|privilege|not authorized|forbidden", re.I),
        "The database user does not have permission to do that.",
    ),
    (
        re.compile(
            r"does not exist|unknown (?:database|table)|not found|no such|invalid object", re.I
        ),
        "The database, table or column was not found.",
    ),
    (
        re.compile(
            r"duplicate column|specified multiple times|column names in each|"
            r"duplicate column names",
            re.I,
        ),
        "The query returns two columns with the same name. Give each column a unique "
        "alias (AS name), for example when joining tables that share a column.",
    ),
    (
        re.compile(r"no column name was specified|must have a name|needs an alias", re.I),
        "Every computed column needs a name. Add an alias (AS name) to each expression.",
    ),
    (
        re.compile(r"order by clause is invalid", re.I),
        "SQL Server does not allow ORDER BY here without TOP. Remove the ORDER BY.",
    ),
    (
        re.compile(r"bytes billed|bytesBilledLimitExceeded", re.I),
        "The query would scan more data than the server allows "
        "(sql_bigquery_max_bytes_billed). Filter it or select fewer columns.",
    ),
    (
        re.compile(r"syntax|invalid sql|parse|mismatched|ambiguous", re.I),
        "The database rejected the query. Check the SQL syntax and column names.",
    ),
)


_SERVER_WRITTEN = re.compile(
    r"^(?:EgressBlockedError|BigQueryCredentialError|StoreApiError|ShopifyAuthError): (.+)$",
    re.S,
)


def safe_driver_error(exc: BaseException | str, action: str) -> str:
    """Client-safe message for a driver failure; the detail is logged.

    Driver errors embed hosts, users and DSN fragments, so they never go
    to the client verbatim. Messages written by this server
    (:class:`QueryRejectedError`, :class:`RowCapExceededError`) are safe.
    """
    if isinstance(exc, (QueryRejectedError, RowCapExceededError, IntegrationError)):
        return str(exc)
    raw = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
    # Driver errors quote the URL they hit, query token included.
    _log.warning("connection %s failed: %s", action, redact_urls_in_text(raw))
    # Egress-policy and BigQuery-credential refusals are written by this
    # server and tell the operator which setting to change.
    safe = _SERVER_WRITTEN.match(raw)
    if safe:
        return safe.group(1)
    for pattern, message in _ERROR_PATTERNS:
        if pattern.search(raw):
            return message
    return f"Could not {action}. See the server log for details."


_safe_error = safe_driver_error

# Connector kinds whose sources run SQL against a customer database.
SQL_SOURCE_KINDS = frozenset(
    {
        "postgres",
        "redshift",
        "mysql",
        "sqlserver",
        "oracle",
        "snowflake",
        "bigquery",
        "spark",
        "databricks",
        # Buckets are read with the workspace's own cloud credentials.
        "s3",
        "gcs",
        "azure_blob",
        # Store / CRM connectors read customer data with the workspace's own API keys and
        # spend its API quota, so they need the same role as running SQL.
        "shopify",
        "woocommerce",
        "hubspot",
        "klaviyo",
        "holded",
        # A Google Sheet is read with the person's own sharing or service account.
        "google_sheets",
    }
)
# w1-connectors: every connector of the gallery that reads customer data with the workspace's own
# credentials (databases, NoSQL, cloud services, spreadsheets, APIs) needs the same role.
from pycaret_server.connectors.spec import role_gated_kinds as _role_gated_kinds  # noqa: E402

SQL_SOURCE_KINDS = SQL_SOURCE_KINDS | _role_gated_kinds()


def _check_query(query: str, kind: str) -> str:
    """Validate user SQL; a bad query is a 422 with a plain-language reason."""
    try:
        return validate_readonly_query(query, dialect=kind)
    except QueryRejectedError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc


class _TargetPayload(BaseModel):
    """A table or a SQL query (never both) on a connection."""

    table: str | None = Field(default=None, max_length=512)
    query: str | None = Field(default=None, max_length=MAX_QUERY_CHARS)
    # w1-connectors: per-import choices (filter, projection, limit, incremental key, sheet ...).
    options: dict[str, Any] | None = Field(default=None)

    def check_exclusive(self) -> None:
        has_table = bool((self.table or "").strip())
        has_query = bool((self.query or "").strip())
        if has_table and has_query:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "send_either_a_table_or_a_query",
                "send either a table or a query, not both",
            )
        if not has_table and not has_query:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "a_table_or_a_query_is_required",
                "a table or a query is required",
            )


class PreviewPayload(_TargetPayload):
    limit: int = Field(default=10, ge=1, le=50)


class FromConnectionPayload(_TargetPayload):
    connection_id: str
    name: str | None = Field(default=None, max_length=255)
    description: str | None = None
    snapshot: bool = Field(
        default=False,
        description="Copy the data right away so the new source can be trained on at once "
        "and a query that is too big is refused now, not at the first training. Nothing is "
        "saved when the copy fails.",
    )


def _target_config(
    c: Connection,
    table: str | None,
    query: str | None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Connection config plus the chosen target; never both table and query."""
    from pycaret_server.connectors import options as connector_options

    config = strip_server_only_keys(c.config)
    config.pop("query", None)
    config.pop("table", None)
    config.update(connector_options.clean(c.kind, options))
    if c.kind in NON_TABLE_KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connection_holds_a_token_only",
            "this connection holds an access token; it has no data to read",
        )
    if c.kind in OBJECT_KINDS:
        if query:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "query_not_supported_for_this_kind",
                "this kind of connection reads files, not SQL queries; pick a file or a folder",
            )
        # The table of a bucket is the file or folder path (it may hold dots).
        config["target_path"] = str(table)
        return config
    if query:
        config["query"] = _check_query(query, c.kind)
    else:
        tbl = str(table)
        if connector_options.is_collection_kind(c.kind):
            # Collections, indexes and key patterns may hold dots: never split them.
            config["table"] = tbl
        elif c.kind == "databricks":
            # The browser lists ``catalog.schema.table`` (or ``schema.table``); the driver
            # splits the dotted name itself, so it must reach it whole.
            config["table"] = tbl
        elif "." in tbl:
            # BigQuery lists tables as ``dataset.table`` and its driver reads
            # ``dataset``, so a connection without a default dataset still works.
            prefix_key = "dataset" if c.kind == "bigquery" else "schema"
            config[prefix_key], config["table"] = tbl.split(".", 1)
        else:
            config["table"] = tbl
    return config


#: Connectors whose database is a file uploaded to the workspace (see ``api/connectors.py``).
DB_FILE_KINDS = frozenset({"sqlite", "duckdb"})


def import_byte_cap(db: Session, workspace_id: str) -> int | None:
    """The account's cap on bytes one bucket read / hub import may bring in (``None``: none)."""
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)
    return None if limits is None else limits.max_integration_import_bytes


def stamp_caps(db: Session, workspace_id: str, kind: str, config: dict[str, Any]) -> dict[str, Any]:
    """``config`` with the server-only ``_byte_cap`` set for kinds that read bucket files."""
    if kind in OBJECT_KINDS:
        cap = import_byte_cap(db, workspace_id)
        if cap:
            config["_byte_cap"] = int(cap)
    from pycaret_server.connectors import limits as connector_limits

    if kind in DB_FILE_KINDS:
        # SQLite / DuckDB read an uploaded file: whose upload may be read is decided by the
        # server (this workspace), never by a value in a stored config.
        config[UPLOAD_WORKSPACE_KEY] = workspace_id
    return connector_limits.stamp_row_cap(db, workspace_id, config)


#: Kinds counted against the account's ``max_integration_connections``.
INTEGRATION_KINDS = OBJECT_KINDS | NON_TABLE_KINDS | {"databricks"}


def _check_integration_limit(db: Session, workspace_id: str, kind: str) -> None:
    if kind not in INTEGRATION_KINDS:
        return
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)
    cap = None if limits is None else limits.max_integration_connections
    if cap is None:
        return
    used = len(
        db.scalars(
            select(Connection.id).where(
                Connection.workspace_id == workspace_id, Connection.kind.in_(INTEGRATION_KINDS)
            )
        ).all()
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "integration_connection_limit",
            f"This workspace already has {used} of the {cap} cloud connections the evaluation "
            "allows. Delete one you no longer use, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def _serialise_secret(s: Secret) -> dict:
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "name": s.name,
        "kind": s.kind,
        "last4": s.last4,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "created_by": s.created_by,
    }


@router.get("/workspaces/{workspace_id}/secrets")
def list_secrets(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(Secret).where(Secret.workspace_id == workspace_id).order_by(Secret.created_at.desc())
    ).all()
    return [_serialise_secret(s) for s in rows]


@router.post(
    "/workspaces/{workspace_id}/secrets",
    status_code=status.HTTP_201_CREATED,
)
def create_secret(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create a workspace secret. Body: ``{name, kind?, value}``.

    The plaintext value is encrypted at rest via Fernet (same key as
    LLM provider settings); the response never echoes the plaintext.
    """
    require_workspace_writer(user, db, workspace_id)
    name = body_fields.text(payload, "name")
    value = payload.get("value")
    name = clean_source_name(name)
    if not value or not isinstance(value, str):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "value_is_required", "value is required")
    s = Secret(
        workspace_id=workspace_id,
        name=name,
        kind=body_fields.text(payload, "kind", max_length=32) or "opaque",
        value_encrypted=encrypt(value),
        last4=value[-4:] if len(value) > 4 else None,
        created_by=user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _serialise_secret(s)


@router.delete(
    "/workspaces/{workspace_id}/secrets/{secret_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_secret(
    workspace_id: str,
    secret_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    require_workspace_writer(user, db, workspace_id)
    s = db.get(Secret, secret_id)
    if s is None or s.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "secret_not_found", "secret not found")
    db.delete(s)
    db.commit()
    return None


# ──────────────────────────────────────────────── connections


def _serialise_connection(c: Connection, *, reveal_headers: bool = False) -> dict:
    return {
        "id": c.id,
        "workspace_id": c.workspace_id,
        "name": c.name,
        "kind": c.kind,
        # Inline credentials and URL secrets are masked for everyone; static
        # auth headers are masked for read-only roles (audit DC-6).
        "config": redact_config(c.config, reveal_headers=reveal_headers),
        "secret_id": c.secret_id,
        "last_tested_at": c.last_tested_at.isoformat() if c.last_tested_at else None,
        "last_test_status": c.last_test_status,
        "last_test_error": c.last_test_error,
        # Code of a classified failure (see ``test_connection``), so the web
        # app can show it in the reader's language; None for other text.
        "last_test_error_code": code_for_message(c.last_test_error),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "created_by": c.created_by,
    }


@router.get("/workspaces/{workspace_id}/connections")
def list_connections(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    membership = _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(Connection)
        .where(Connection.workspace_id == workspace_id)
        .order_by(Connection.created_at.desc())
    ).all()
    reveal = _can_run_sql(user, membership)
    return [_serialise_connection(c, reveal_headers=reveal) for c in rows]


@router.post(
    "/workspaces/{workspace_id}/connections",
    status_code=status.HTTP_201_CREATED,
)
def create_connection(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{name, kind, config, secret_id?}``.

    Upload kinds are refused (their driver reads the file the config names,
    audit DC-1) and server-only config keys are dropped. ``secret_id`` must
    be a secret of this workspace that the caller may bind (DC-2).
    """
    membership = require_workspace_writer(user, db, workspace_id)
    name = body_fields.text(payload, "name")
    kind = body_fields.text(payload, "kind")
    if not name or not name.strip() or not kind:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "name_kind_required", "name + kind required")
    name = clean_source_name(name)
    # ``parquet_dataset`` rows are written by the server only (``scale/``).
    connector_kinds = [
        k for k in list_kinds() if k not in UPLOAD_KINDS and k != "parquet_dataset"
    ]
    if kind not in connector_kinds:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_kind_kind_available_connector_kinds",
            f"unknown kind {kind!r}; available: {connector_kinds}",
            kind=kind,
            connector_kinds=connector_kinds,
        )
    raw_config = payload.get("config")
    secret_id = check_secret_binding(db, user, workspace_id, payload.get("secret_id"), membership)
    _check_integration_limit(db, workspace_id, str(kind))
    from pycaret_server.connectors import limits as connector_limits

    connector_limits.check_connection_quota(db, workspace_id)
    c = Connection(
        workspace_id=workspace_id,
        name=str(name),
        kind=str(kind),
        config=strip_server_only_keys(raw_config if isinstance(raw_config, dict) else None),
        secret_id=secret_id,
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return _serialise_connection(c, reveal_headers=_can_run_sql(user, membership))


@router.get("/workspaces/{workspace_id}/connections/{connection_id}/tables")
def list_connection_tables(
    workspace_id: str,
    connection_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """List the tables / objects exposed by a Connection's backend.

    Used by the "Register as DataSource" flow: the UI shows this list,
    user picks a table, we create a DataSource pointing at it. Failure
    surfaces as 400 so the UI can show the driver's actual error
    message (e.g. "FATAL: password authentication failed").
    """
    _require_sql_role(user, db, workspace_id)
    c = _get_connection(db, workspace_id, connection_id)
    driver = get_driver(c.kind)
    try:
        tables = driver.list_tables(
            config=stamp_caps(db, workspace_id, c.kind, strip_server_only_keys(c.config)),
            secret_value=_resolve_secret(db, c),
        )
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", _safe_error(exc, "list tables")
        ) from exc
    return {"connection_id": connection_id, "kind": c.kind, "tables": tables}


@router.post(
    "/workspaces/{workspace_id}/data-sources/from-connection",
    status_code=status.HTTP_201_CREATED,
)
def register_datasource_from_connection(
    workspace_id: str,
    payload: FromConnectionPayload,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Register a Connection table or SQL query as a DataSource.

    Body: ``{connection_id, table | query, name?, description?}`` -- send
    exactly one of ``table`` and ``query``. ``name`` defaults to
    ``"<connection_name>:<table>"``.

    A ``query`` must be a single read-only SELECT (see
    :func:`~pycaret_server.datasources.sql_guard.validate_readonly_query`);
    anything else is a 422. The DataSource ``kind`` is taken from the
    Connection and its ``config`` carries the Connection's params plus the
    chosen table or query. Credentials stay on the Connection's linked
    Secret -- never copied here.
    """
    _require_sql_role(user, db, workspace_id)
    payload.check_exclusive()
    c = _get_connection(db, workspace_id, payload.connection_id)
    config = _target_config(c, payload.table, payload.query, payload.options)
    # The only place ``connection_id`` is ever written (DC-2).
    config["connection_id"] = c.id  # back-link so we can rotate creds
    from pycaret_server.billing.plans import check_dataset_count
    from pycaret_server.db import DataSource

    # Registering the same table twice would collide on the default name: a
    # coded 409 (never a database error) tells the user to pick another name.
    name = _check_name_available(
        db,
        workspace_id,
        (payload.name or "").strip() or f"{c.name}:{payload.table or 'query'}",
    )
    check_dataset_count(db, workspace_id)
    ds = DataSource(
        workspace_id=workspace_id,
        name=name,
        kind=c.kind,
        description=payload.description,
        config=config,
        created_by=user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    if payload.snapshot:
        from pycaret_server import data_refresh

        try:
            data_refresh.refresh_data_source(db, ds, user_id=user.id, trigger="create")
        except data_refresh.RefreshFailed as exc:
            # The first copy is part of creating it: do not leave a source that cannot refresh.
            db.rollback()
            for d in db.scalars(select(Dataset).where(Dataset.data_source_id == ds.id)):
                db.delete(d)
            db.delete(db.get(DataSource, ds.id))
            db.commit()
            raise data_refresh.to_api_error(exc) from exc
        db.refresh(ds)
    return {
        "id": ds.id,
        "workspace_id": ds.workspace_id,
        "name": ds.name,
        "kind": ds.kind,
        "config": redact_config(ds.config),
        "created_at": ds.created_at.isoformat() if ds.created_at else None,
        "created_by": ds.created_by,
    }


def _resolve_secret(db: Session, c: Connection) -> str | None:
    """The connection's secret, only when it belongs to the same workspace."""
    return decrypt_workspace_secret(db, c.secret_id, c.workspace_id)


@router.post("/workspaces/{workspace_id}/connections/{connection_id}/preview")
def preview_connection(
    workspace_id: str,
    connection_id: str,
    payload: PreviewPayload,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Read the first rows of a table / SQL query without registering it.

    Body: exactly one of ``table`` / ``query`` plus optional ``limit``
    (1-50, default 10). A query is validated as read-only SELECT (422
    otherwise) and runs wrapped in a row limit inside a read-only,
    time-bounded session. Driver failures are 400 with a sanitised message.
    """
    _require_sql_role(user, db, workspace_id)
    payload.check_exclusive()
    c = _get_connection(db, workspace_id, connection_id)
    config = stamp_caps(
        db, workspace_id, c.kind, _target_config(c, payload.table, payload.query, payload.options)
    )
    driver = get_driver(c.kind)
    try:
        desc = driver.introspect(
            config=config, secret_value=_resolve_secret(db, c), sample_rows=payload.limit
        )
    except (QueryRejectedError, RowCapExceededError) as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", _safe_error(exc, "preview")
        ) from exc
    return {
        "columns": desc.columns,
        "row_count": desc.row_count,
        "sample_rows": (desc.sample_rows or [])[: payload.limit],
    }


@router.post("/workspaces/{workspace_id}/connections/{connection_id}/test")
def test_connection(
    workspace_id: str,
    connection_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run the driver's connection test and stamp the result on the row.

    A failure is reported as a stable ``error_code`` (``auth_failed``,
    ``host_unreachable``, ``timeout``, ``database_not_found``,
    ``permission_denied``, ``invalid_config`` or ``unknown``) plus a message
    written by this server; the driver's own text, which can hold hosts,
    users and DSN fragments, only goes to the log (secret masked).
    """
    _require_sql_role(user, db, workspace_id)
    c = _get_connection(db, workspace_id, connection_id)
    driver = get_driver(c.kind)
    config = stamp_caps(db, workspace_id, c.kind, strip_server_only_keys(c.config) or {})
    secret = _resolve_secret(db, c)
    failure = _run_connection_test(driver, config, secret)
    ok = failure is None
    warnings = _connection_warnings(driver, config, secret) if ok else []
    c.last_tested_at = datetime.now(UTC)
    c.last_test_status = "ok" if ok else "error"
    # A warning (the test passed, but not everything is visible) is kept as the row's message
    # so the list keeps showing it; its code comes back through ``last_test_error_code``.
    c.last_test_error = (
        failure.message if failure is not None else (warnings[0]["message"] if warnings else None)
    )
    db.commit()
    return {
        "ok": ok,
        "error": None if failure is None else failure.message,
        "error_code": None if failure is None else failure.code,
        "warnings": warnings,
    }


def record_connection_warnings(
    db: Session, connection_id: Any, driver: Any, config: dict[str, Any], secret: str | None
) -> None:
    """Re-check what a connection can see after a successful read (a refresh, also scheduled).

    The result replaces a stored warning on the connection (or clears it), so the data sources
    reading through it show it too. A failed test message is left for the next test to replace.
    The caller commits.
    """
    from pycaret_server.datasources.connect_errors import WARNING_CODES

    if not callable(getattr(driver, "connection_notices", None)) or not connection_id:
        return
    c = db.get(Connection, str(connection_id))
    if c is None or c.last_test_status == "error":
        return
    warnings = _connection_warnings(driver, config, secret)
    if warnings:
        c.last_test_error = warnings[0]["message"]
    elif code_for_message(c.last_test_error) in WARNING_CODES:
        c.last_test_error = None


def connection_warnings_for_sources(db: Session, sources: list[Any]) -> dict[str, list[dict]]:
    """``{data_source_id: [{code, message}]}`` from the stored warning of each linked connection."""
    from pycaret_server.datasources.connect_errors import MESSAGES, WARNING_CODES

    ids = {
        str((ds.config or {}).get("connection_id"))
        for ds in sources
        if (ds.config or {}).get("connection_id")
    }
    if not ids:
        return {}
    conns = {c.id: c for c in db.scalars(select(Connection).where(Connection.id.in_(ids)))}
    out: dict[str, list[dict]] = {}
    for ds in sources:
        c = conns.get(str((ds.config or {}).get("connection_id") or ""))
        if c is None or c.workspace_id != ds.workspace_id:
            continue
        code = code_for_message(c.last_test_error)
        if code in WARNING_CODES:
            out[ds.id] = [{"code": code, "message": MESSAGES[code]}]
    return out


@router.get("/connectors/shopify/setup")
def shopify_setup(user: CurrentUser) -> dict:  # noqa: ARG001 - signed-in users only
    """What an agency enters in its Shopify app: the redirect URL of *this* install.

    Derived from ``PYCARET_PUBLIC_BASE_URL`` (never hard-coded); ``null`` when it is not set,
    in which case authorizing a client's store is not available.
    """
    from pycaret_server.config import get_settings
    from pycaret_server.datasources.shopify_auth import CALLBACK_PATH, READ_SCOPES

    base = (get_settings().public_base_url or "").rstrip("/")
    return {
        "redirect_uri": base + CALLBACK_PATH if base else None,
        "scopes": list(READ_SCOPES),
    }


def _connection_warnings(
    driver: Any, config: dict[str, Any], secret: str | None
) -> list[dict[str, str]]:
    """``[{code, message}]`` of a passing connection that cannot see everything.

    Shopify: without ``read_all_orders`` only the last 60 days of orders are returned, without
    an error (``shopify_orders_limited_60d``).
    """
    from pycaret_server.datasources.connect_errors import MESSAGES

    notices = getattr(driver, "connection_notices", None)
    if not callable(notices):
        return []
    try:
        codes = notices(config=config, secret_value=secret)
    except Exception:  # noqa: BLE001
        _log.warning("connection notices failed", exc_info=True)
        return []
    return [{"code": code, "message": MESSAGES[code]} for code in codes if code in MESSAGES]


# Write-back may only touch fields we own: never HubSpot core properties or foreign meta keys.
PUSH_FIELD_PREFIX = "mymlflow_"


class PushRecord(BaseModel):
    id: str = Field(min_length=1, max_length=128, description="Id of the customer or contact.")
    value: str | int | float = Field(description="The value to write (text or number).")


class PushPayload(BaseModel):
    """Write one value per customer back to a store or CRM (for example a score)."""

    target: str = Field(max_length=32, description="What to update: contacts or customers.")
    field: str = Field(
        max_length=64,
        description="HubSpot property, WooCommerce meta key or Shopify tag prefix to write.",
    )
    records: list[PushRecord] = Field(max_length=5000)
    id_property: str | None = Field(
        default=None, max_length=32, description='HubSpot only: "email" to identify by email.'
    )
    dry_run: bool = Field(
        default=True,
        description="Only check the values and count what would be sent; nothing is written.",
    )


@router.post("/workspaces/{workspace_id}/connections/{connection_id}/push")
def push_to_connection(
    workspace_id: str,
    connection_id: str,
    payload: PushPayload,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Write one value per record back to a store or CRM connection.

    Supported: HubSpot ``contacts`` (sets a property), Shopify ``customers`` (adds the tag
    ``field:value``), WooCommerce ``customers`` (sets a meta field). ``dry_run`` is on by default:
    it validates every value and counts what would be sent without touching the service.
    People on the workspace opt-out list are left out and counted in ``opted_out``. To write what a
    model says (score, yes/no, control group, logged run) use ``POST /deployments/{id}/crm-push``.
    A real run needs write access on the saved key, is capped per call
    (``PYCARET_STORE_CONNECTOR_PUSH_MAX_RECORDS``) and rate limited per person. Failures of single
    records are listed (up to 20); a rejected key or a rate limit stops the run with an error.
    """
    from pycaret_server.config import get_settings
    from pycaret_server.datasources.sql_guard import InvalidNameError
    from pycaret_server.datasources.store_common import check_field, clean_value

    require_workspace_writer(user, db, workspace_id)
    _require_sql_role(user, db, workspace_id)
    c = _get_connection(db, workspace_id, connection_id)
    driver = get_driver(c.kind)
    targets = tuple(getattr(driver, "push_tables", ()))
    if payload.target not in targets:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connector_push_unsupported",
            f"{c.kind} cannot write {payload.target!r} back; allowed: {list(targets)}",
            kind=c.kind,
            target=payload.target,
        )
    s = get_settings()
    if not payload.records:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "connector_push_no_records",
            "send at least one record to write",
        )
    if len(payload.records) > s.store_connector_push_max_records:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "connector_push_too_many_records",
            f"at most {s.store_connector_push_max_records} records per call",
            max=s.store_connector_push_max_records,
        )
    try:
        field_name = check_field(payload.field)
    except InvalidNameError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "connector_push_invalid_field",
            "the field name must start with a letter and use only letters, digits and _",
        ) from exc
    if not field_name.startswith(PUSH_FIELD_PREFIX):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connector_push_field_not_allowed",
            f"the field name must start with {PUSH_FIELD_PREFIX!r} so core properties stay untouched",
            prefix=PUSH_FIELD_PREFIX,
        )
    records = [{"id": r.id, "value": r.value} for r in payload.records]
    # People who opted out are never written (GDPR Art. 21); the ids are checked as emails/ids.
    from pycaret_server.compliance import suppression

    listed = suppression.hashes(db, workspace_id)
    opted_out = 0
    if listed:
        kept = [
            r
            for r in records
            if (h := suppression.hash_key(workspace_id, r["id"])) is None or h not in listed
        ]
        opted_out = len(records) - len(kept)
        records = kept
        if opted_out and not payload.dry_run:
            suppression.record(workspace_id, "crm", opted_out)
    if not records:
        return {
            "dry_run": payload.dry_run,
            "total": 0,
            "valid": 0,
            "updated": 0,
            "failed": 0,
            "errors": [],
            "opted_out": opted_out,
        }
    if payload.dry_run:
        errors: list[dict[str, str]] = []
        for rec in records:
            try:
                clean_value(rec["value"])
            except InvalidNameError as exc:
                errors.append({"id": rec["id"], "error": str(exc)})
        return {
            "dry_run": True,
            "total": len(records),
            "valid": len(records) - len(errors),
            "updated": 0,
            "failed": len(errors),
            "errors": errors[:20],
            "opted_out": opted_out,
        }
    enforce_limit(
        request,
        "connector-push:user",
        str(user.id),
        s.rate_limit_connector_push_user,
        s.rate_limit_connector_push_window_seconds,
    )
    try:
        result = driver.push(
            config=strip_server_only_keys(c.config),
            secret_value=_resolve_secret(db, c),
            table=payload.target,
            field_name=field_name,
            records=[{"id": r["id"], "value": str(r["value"])} for r in records],
            id_property=payload.id_property,
        )
    except InvalidNameError as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", _safe_error(exc, "write back")
        ) from exc
    return {
        "dry_run": False,
        "total": result.total,
        "valid": result.total - result.failed,
        "updated": result.updated,
        "failed": result.failed,
        "errors": result.errors,
        "opted_out": opted_out,
    }


# ──────────────────────────────────────────────── Shopify authorization (agency apps)


def _shopify_public_base() -> str:
    from pycaret_server.config import get_settings

    base = (get_settings().public_base_url or "").rstrip("/")
    if not base:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "shopify_oauth_not_configured",
            "authorizing in Shopify needs the server's public address (PYCARET_PUBLIC_BASE_URL)",
        )
    return base


@router.post("/workspaces/{workspace_id}/connections/{connection_id}/shopify/authorize")
def shopify_authorize(
    workspace_id: str,
    connection_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Start the Shopify authorization of a client's store (agency app, custom distribution).

    The connection must be ``kind=shopify`` with ``config.auth = "oauth"`` and its secret the
    agency app's ``client_id:client_secret``. Returns ``authorize_url``: the browser opens it,
    the store owner (or a staff member with the rights) approves the app, and Shopify comes back
    to ``/api/v1/connectors/shopify/callback``, which saves an expiring offline token and its
    refresh token in the connection's encrypted secret. In the app's settings the redirect URL
    must be ``<public address>/api/v1/connectors/shopify/callback``.
    """
    from pycaret_server.datasources import shopify_auth
    from pycaret_server.datasources.shopify_driver import shop_host
    from pycaret_server.datasources.sql_guard import InvalidNameError

    require_workspace_writer(user, db, workspace_id)
    _require_sql_role(user, db, workspace_id)
    c = _get_connection(db, workspace_id, connection_id)
    config = strip_server_only_keys(c.config) or {}
    if c.kind != "shopify" or not shopify_auth.wants_oauth(config):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "shopify_oauth_wrong_mode",
            "only a Shopify connection set to a client's store (auth = oauth) is authorized here",
        )
    base = _shopify_public_base()
    try:
        shop = shop_host(config.get("shop"))
        cred = shopify_auth.parse_credential(_resolve_secret(db, c), config)
    except InvalidNameError as exc:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    state = shopify_auth.state_token(
        workspace_id=workspace_id, connection_id=c.id, user_id=user.id, shop=shop
    )
    url = shopify_auth.authorize_url(
        shop=shop,
        client_id=str(cred.client_id),
        redirect_uri=base + shopify_auth.CALLBACK_PATH,
        state=state,
    )
    return {"authorize_url": url, "redirect_uri": base + shopify_auth.CALLBACK_PATH}


_OAUTH_LIMIT = Depends(
    limit_by_ip("shopify-oauth", "rate_limit_login_ip", "rate_limit_login_window_seconds")
)


@router.get("/connectors/shopify/callback", dependencies=[_OAUTH_LIMIT])
def shopify_callback(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> RedirectResponse:
    """Where Shopify sends the browser back after the store approved the app.

    Checks the signed ``state`` (10 minutes, names the connection), Shopify's ``hmac`` (with the
    app's client secret) and that ``shop`` is the connection's own shop, then exchanges the code
    for an expiring offline token (``expiring=1``). Always answers with a redirect to the
    connections page: ``?shopify=connected`` or ``?shopify_error=<code>``.
    """
    from urllib.parse import urlencode

    from pycaret_server.datasources import shopify_auth
    from pycaret_server.datasources.shopify_driver import shop_host

    base = _shopify_public_base()
    params = list(request.query_params.multi_items())
    query = dict(params)
    claims: dict[str, Any] = {}

    def done(outcome: dict[str, str]) -> RedirectResponse:
        ws = claims.get("ws")
        page = f"/workspaces/{ws}/settings/connections" if ws else "/"
        r = RedirectResponse(f"{base}{page}?{urlencode(outcome)}", status_code=302)
        r.headers["Cache-Control"] = "no-store"
        r.headers["Referrer-Policy"] = "no-referrer"
        return r

    try:
        claims = shopify_auth.read_state(query.get("state"))
        c = db.get(Connection, str(claims.get("cid")))
        if c is None or c.workspace_id != claims.get("ws") or c.kind != "shopify":
            raise shopify_auth.ShopifyAuthError("shopify_oauth_state", "connection not found")
        config = strip_server_only_keys(c.config) or {}
        shop = shop_host(config.get("shop"))
        if query.get("error"):
            raise shopify_auth.ShopifyAuthError("shopify_oauth_denied", "the store declined")
        if shop_host(query.get("shop")) != shop or claims.get("shop") != shop:
            raise shopify_auth.ShopifyAuthError("shopify_oauth_state", "another shop answered")
        raw = _resolve_secret(db, c)
        cred = shopify_auth.parse_credential(raw, config)
        if not cred.client_secret or not shopify_auth.valid_hmac(params, cred.client_secret):
            raise shopify_auth.ShopifyAuthError("shopify_oauth_state", "bad signature")
        code = query.get("code") or ""
        if not code:
            raise shopify_auth.ShopifyAuthError("shopify_oauth_denied", "no code")
        fresh = shopify_auth.exchange_code(shop, code, cred)
    except shopify_auth.ShopifyAuthError as exc:
        _log.info("shopify authorization refused: %s (%s)", exc.code, exc)
        return done({"shopify_error": exc.code})
    except Exception as exc:  # noqa: BLE001 - store, network or config errors: never a 500
        _log.warning("shopify authorization failed: %s", type(exc).__name__)
        return done({"shopify_error": "shopify_oauth_failed"})
    _save_shopify_credential(db, c, fresh.to_secret())
    return done({"shopify": "connected"})


def _save_shopify_credential(db: Session, c: Connection, plaintext: str) -> None:
    """Store the authorized credential in the connection's own secret.

    When other connections share the secret (the same agency app used for several client
    stores), a new secret is created for this connection instead, so the others keep theirs.
    """
    shared = db.scalars(
        select(Connection.id).where(
            Connection.secret_id == c.secret_id, Connection.id != c.id
        )
    ).first()
    s = db.get(Secret, c.secret_id) if c.secret_id else None
    if s is None or shared is not None:
        s = Secret(
            workspace_id=c.workspace_id,
            name=f"{c.name[:90]} shopify {uuid.uuid4().hex[:8]}",
            kind="api_key",
            value_encrypted=encrypt(plaintext),
            last4=None,
            created_by=c.created_by,
        )
        db.add(s)
        db.flush()
        c.secret_id = s.id
    else:
        s.value_encrypted = encrypt(plaintext)
        s.last4 = None
    c.last_test_status = None
    c.last_test_error = None
    db.commit()


def _run_connection_test(
    driver: Any, config: dict[str, Any], secret: str | None
) -> ConnectFailure | None:
    """``None`` on success, else the classified, client-safe failure."""
    user_values = [v for v in config.values() if isinstance(v, str | int)]
    if secret:
        user_values.append(secret)
    check = getattr(driver, "check_connection", None)
    if callable(check):
        try:
            check(config=config, secret_value=secret)
        except Exception as exc:  # noqa: BLE001
            result = classify_connect_error(exc, user_values)
            _log.warning(
                "connection test failed (%s): %s",
                result.code,
                redact_urls_in_text(scrubbed_detail(exc, [secret])),
            )
            return result
        return None
    # File / HTTP drivers report text only.
    ok, err = driver.test_connection(config=config, secret_value=secret)
    if ok:
        return None
    raw = scrubbed_detail(err or "unknown error", [secret])
    code = classify_text(raw, user_values)
    if code != UNKNOWN:
        _log.warning("connection test failed (%s): %s", code, redact_urls_in_text(raw))
        return connect_failure(code)
    return ConnectFailure(UNKNOWN, _safe_error(raw, "connect"))


@router.delete(
    "/workspaces/{workspace_id}/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_connection(
    workspace_id: str,
    connection_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    require_workspace_writer(user, db, workspace_id)
    c = db.get(Connection, connection_id)
    if c is None or c.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "connection_not_found", "connection not found")
    # Profiles of sources that authenticate through this connection are stale now.
    for ds in db.scalars(select(DataSource).where(DataSource.workspace_id == workspace_id)):
        if (ds.config or {}).get("connection_id") == connection_id:
            invalidate_profile_cache(ds.id)
    db_file = (c.config or {}).get("database_file") if c.kind in DB_FILE_KINDS else None
    db.delete(c)
    db.commit()
    if db_file:
        # The uploaded database file goes with its connection (only the owner workspace's own file).
        from pycaret_server.datasources.uploads import delete_upload

        delete_upload({"path": db_file}, workspace_id=workspace_id, db=db)
    return None


@router.get("/datasource-kinds")
def datasource_kinds() -> dict:
    """Return the registered driver kinds plus a per-kind maturity label
    (``stable`` | ``beta`` | ``experimental``); the UI's New-Connection wizard
    populates its kind picker from this."""
    return {"kinds": list_kinds(), "catalogue": catalogue()}


# ──────────────────────────────────────────────── datasets (versioned snapshots)


def _serialise_dataset(d: Dataset, *, include_samples: bool = True) -> dict:
    """``include_samples=False`` drops the real sample rows (DC-6): roles that
    may not run SQL against the source must not read its rows here either."""
    schema_json = d.schema_json
    if not include_samples and isinstance(schema_json, dict):
        schema_json = {k: v for k, v in schema_json.items() if k != "sample_rows"}
    return {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "data_source_id": d.data_source_id,
        "version": d.version,
        "name": d.name,
        "schema_json": schema_json,
        "row_count": d.row_count,
        "byte_count": d.byte_count,
        "snapshot_uri": d.snapshot_uri,
        "sample_uri": d.sample_uri,
        "content_hash": d.content_hash,
        "schema_changes": d.schema_changes or [],
        "trigger": d.trigger,
        "status": d.status,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@router.get("/data-sources/{data_source_id}/datasets")
def list_datasets(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    """Version history for a DataSource."""
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    membership = _require_access(user, db, ds.workspace_id)
    include_samples = _can_run_sql(user, membership)
    rows = db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == data_source_id)
        .order_by(Dataset.version.desc())
    ).all()
    return [_serialise_dataset(d, include_samples=include_samples) for d in rows]


@router.post(
    "/data-sources/{data_source_id}/refresh",
    status_code=status.HTTP_201_CREATED,
)
def refresh_dataset(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    full: bool = False,
) -> dict:
    """Copy the data source's current data now and record it as a new version.

    A database or HTTP source is read in full (read-only, row cap); a data source
    created from a link is downloaded again; a plain upload registers its stored file.
    Data that did not change creates no new version (the response says
    ``refresh.status = "unchanged"``). A refresh pressed by a person always accepts changed
    columns; the ``refresh`` object lists them (added / removed / renamed / type changed).
    The same function runs on a schedule (see ``PUT /data-sources/{id}/auto-refresh``).
    ``full=true`` ignores the cursor of an incremental sync and reads everything.
    Product recommenders set to update automatically are rebuilt when the data changed.
    """
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    if ds.kind in SQL_SOURCE_KINDS:
        # Refreshing re-runs the source's SQL against the customer database.
        _require_sql_role(user, db, ds.workspace_id)
    # Writes a new Dataset row: read-only roles are refused (AZ-1).
    membership = require_workspace_writer(user, db, ds.workspace_id)
    from pycaret_server import data_refresh

    try:
        result = data_refresh.refresh_data_source(db, ds, user_id=user.id, trigger="manual", full=full)
    except data_refresh.RefreshFailed as exc:
        raise data_refresh.to_api_error(exc) from exc
    body = _serialise_dataset(result.dataset, include_samples=_can_run_sql(user, membership))
    body["refresh"] = result.summary()
    # Prepared datasets built from this one that asked to follow it are rebuilt.
    try:
        from pycaret_server.dataprep.service import queue_dependents

        queue_dependents(db, data_source_id, only_auto=True)
    except Exception:  # noqa: BLE001 - never fail a refresh because of a dependent
        _log.warning("could not queue dependents of %s", data_source_id, exc_info=True)
    if result.changed and not result.held:
        # "Refresh data" also refreshes the product recommenders set to follow this source.
        body["refresh"]["recommenders"] = data_refresh.refresh_recommenders_after_change(db, ds)
    return body


# ──────────────────────────────────────────────── lineage graph


@router.get("/workspaces/{workspace_id}/lineage")
def list_lineage(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    node_kind: str | None = None,
    node_id: str | None = None,
    depth: int = 2,
) -> dict:
    """Return lineage edges, optionally rooted at a node.

    Without filters: every edge in the workspace.
    With ``node_kind`` + ``node_id``: BFS up to ``depth`` hops (in both
    directions) so the viewer can render a focused subgraph.
    """
    _require_access(user, db, workspace_id)

    if not (node_kind and node_id):
        rows = db.scalars(
            select(Lineage)
            .where(Lineage.workspace_id == workspace_id)
            .order_by(Lineage.created_at.desc())
            .limit(1000)
        ).all()
        return {"edges": [_serialise_edge(e) for e in rows]}

    bounded = max(0, min(int(depth), 6))
    seen_nodes: set[tuple[str, str]] = {(node_kind, node_id)}
    frontier: set[tuple[str, str]] = {(node_kind, node_id)}
    edges: list[Lineage] = []
    for _ in range(bounded):
        if not frontier:
            break
        next_frontier: set[tuple[str, str]] = set()
        for kind, ident in frontier:
            out_edges = db.scalars(
                select(Lineage).where(
                    Lineage.workspace_id == workspace_id,
                    Lineage.source_kind == kind,
                    Lineage.source_id == ident,
                )
            ).all()
            in_edges = db.scalars(
                select(Lineage).where(
                    Lineage.workspace_id == workspace_id,
                    Lineage.target_kind == kind,
                    Lineage.target_id == ident,
                )
            ).all()
            for e in (*out_edges, *in_edges):
                edges.append(e)
                t = (e.target_kind, e.target_id)
                s = (e.source_kind, e.source_id)
                for n in (t, s):
                    if n not in seen_nodes:
                        seen_nodes.add(n)
                        next_frontier.add(n)
        frontier = next_frontier

    # Dedupe edges by id.
    by_id = {e.id: e for e in edges}
    return {
        "edges": [_serialise_edge(e) for e in by_id.values()],
        "nodes": [{"kind": kind, "id": ident} for kind, ident in sorted(seen_nodes)],
    }


def _serialise_edge(e: Lineage) -> dict:
    return {
        "id": e.id,
        "source": {"kind": e.source_kind, "id": e.source_id},
        "target": {"kind": e.target_kind, "id": e.target_id},
        "relation": e.relation,
        "metadata": e.metadata_json,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


# DataSource config keys that pick *what* to read on a connection. Everything
# else (host, port, url, headers, account, project, ...) says *where*, and is
# taken from the Connection at read time.
_TARGET_KEYS = (
    "table",
    "query",
    "schema",
    "dataset",
    # w1-connectors: per-import options (see ``connectors.options``).
    "collection",
    "index",
    "key_pattern",
    "filter",
    "projection",
    "limit",
    "sample_size",
    "sheet_name",
    "cell_range",
    "header_row",
    "value_render",
    "row_prefix",
    "start_key",
    "end_key",
    "families",
    "incremental_key",
    "incremental_unique_key",
    "incremental_full",
)
#: What a bucket source may choose for itself on top of its connection.
_OBJECT_TARGET_KEYS = ("target_path", "format", "sheet_name", "version", "delimiter", "hive_partitioning")


def resolve_datasource_read(db: Session, ds: DataSource) -> tuple[dict[str, Any], str | None]:
    """The ``(config, secret_value)`` a driver should read ``ds`` with.

    Sources without a ``connection_id`` (uploads, hand-registered configs)
    carry no credential: their own config and ``None``. For a
    connection-backed source (``Register as DataSource`` stamps
    ``config.connection_id``) the endpoint comes from the Connection *as it
    is now*, only the target keys (table / query / schema / dataset) come
    from the DataSource, and the secret is the Connection's own (audit
    DC-2). A credential therefore only travels to its own connection's
    endpoint, never to a host or URL edited into a DataSource config, and a
    link to a connection of another workspace or kind yields no secret.

    Best-effort: if the Connection has been deleted the source's own config
    is returned without a secret and the driver surfaces a connection
    error, which is the right user-visible state.
    """
    config = dict(ds.config or {})
    if ds.kind == "images":
        config[UPLOAD_WORKSPACE_KEY] = ds.workspace_id
        config["_image_source_id"] = ds.id
        return config, None
    if ds.kind in UPLOAD_KINDS or ds.kind == "parquet_dataset":
        # The upload drivers read for this row's workspace only (sdc2); the
        # stamp always comes from the row, never from the stored config.
        # A partitioned dataset (``scale/``) is read the same way.
        config[UPLOAD_WORKSPACE_KEY] = ds.workspace_id
        return config, None
    connection_id = config.get("connection_id")
    if not connection_id:
        return config, None
    c = db.get(Connection, str(connection_id))
    if c is None or c.workspace_id != ds.workspace_id or c.kind != ds.kind:
        if c is not None:
            _log.warning(
                "data source %s links connection %s of another workspace or kind; "
                "reading without its secret",
                ds.id,
                c.id,
            )
        return strip_server_only_keys(config), None
    merged = strip_server_only_keys(c.config)
    for key in ("table", "query"):
        merged.pop(key, None)
    for key in _TARGET_KEYS:
        if key in config:
            merged[key] = config[key]
    if ds.kind in OBJECT_KINDS:
        for key in _OBJECT_TARGET_KEYS:
            if key in config:
                merged[key] = config[key]
        stamp_caps(db, ds.workspace_id, ds.kind, merged)
    merged["connection_id"] = c.id
    from pycaret_server.connectors import limits as connector_limits

    if ds.kind in DB_FILE_KINDS:
        merged[UPLOAD_WORKSPACE_KEY] = ds.workspace_id
    connector_limits.stamp_row_cap(db, ds.workspace_id, merged)
    return merged, _resolve_secret(db, c)


def record_lineage(
    db: Session,
    *,
    workspace_id: str | None,
    source_kind: str,
    source_id: str,
    target_kind: str,
    target_id: str,
    relation: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Helper for backend code to drop a lineage edge.

    Best-effort: failures are logged at WARNING but do not propagate, so a
    downstream write never breaks the user-facing action. The graph going
    silently stale was a hidden-rot risk flagged in the session-55 audit —
    `_log.warning` makes regressions visible in `services/api/logs.log`
    instead.
    """
    try:
        db.add(
            Lineage(
                id=str(uuid.uuid4()),
                workspace_id=workspace_id,
                source_kind=source_kind,
                source_id=source_id,
                target_kind=target_kind,
                target_id=target_id,
                relation=relation,
                metadata_json=metadata,
            )
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        _log.warning(
            "lineage write failed (swallowed): workspace_id=%s edge=%s:%s -[%s]-> %s:%s err=%s: %s",
            workspace_id,
            source_kind,
            source_id,
            relation,
            target_kind,
            target_id,
            type(exc).__name__,
            exc,
        )
