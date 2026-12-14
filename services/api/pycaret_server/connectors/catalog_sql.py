"""Gallery entries of the SQL engines added by ``w1-connectors``.

IBM Db2 has no entry of its own: its Python client installs IBM's proprietary driver, so it is
reached through the generic ODBC connector (see ``catalog_gaps``).
"""

from __future__ import annotations

from pycaret_server.connectors.spec import ConnectorSpec, Field

_CAPS = frozenset({"sql", "browse", "describe", "incremental"})
_SSL = Field("ssl_mode", "select", options=("", "require", "verify"), advanced=True)

SPECS: tuple[ConnectorSpec, ...] = (
    ConnectorSpec(
        "mariadb", "MariaDB", "databases", "MDB", module="pymysql", package="pymysql",
        extra="mariadb", license="MIT", dialect="mariadb", capabilities=_CAPS, docs="databases",
        fields=(
            Field("host", required=True, placeholder="mariadb.example.com"),
            Field("port", "number", placeholder="3306"),
            Field("database", required=True),
            Field("user", placeholder="reader"),
            _SSL,
        ),
    ),
    ConnectorSpec(
        "sqlite", "SQLite", "databases", "SQL", dialect="sqlite", capabilities=_CAPS,
        docs="databases", secret="none", secret_optional=True,
        fields=(Field("database_file", required=True, placeholder="data-sources/<workspace>/<file>.sqlite"),),
        note="Reads a database file uploaded to this workspace, never a server path.",
    ),
    ConnectorSpec(
        "duckdb", "DuckDB", "databases", "DDB", module="duckdb", package="duckdb", extra="duckdb",
        license="MIT", dialect="duckdb", capabilities=_CAPS, docs="databases", secret="none",
        secret_optional=True,
        fields=(Field("database_file", required=True, placeholder="data-sources/<workspace>/<file>.duckdb"),),
        note="Reads a .duckdb file uploaded to this workspace; files and network are disabled.",
    ),
    ConnectorSpec(
        "clickhouse", "ClickHouse", "databases", "CH", module="clickhouse_connect",
        package="clickhouse-connect", extra="clickhouse", license="Apache-2.0",
        dialect="clickhouse", capabilities=_CAPS, docs="databases",
        fields=(
            Field("host", required=True, placeholder="clickhouse.example.com"),
            Field("port", "number", placeholder="8123"),
            Field("database", placeholder="default"),
            Field("user", placeholder="default"),
            Field("secure", "bool", advanced=True),
        ),
    ),
    ConnectorSpec(
        "trino", "Trino", "databases", "TRN", module="trino", package="trino", extra="trino",
        license="Apache-2.0", dialect="trino", capabilities=_CAPS, docs="databases",
        secret_optional=True,
        fields=(
            Field("host", required=True, placeholder="trino.example.com"),
            Field("port", "number", placeholder="443"),
            Field("catalog", required=True, placeholder="hive"),
            Field("schema", placeholder="default"),
            Field("user", placeholder="analyst"),
            Field("http_scheme", "select", options=("https", "http"), default="https", advanced=True),
        ),
        note="Use a login with read rights only: Trino has no read-only session to force.",
    ),
    ConnectorSpec(
        "presto", "Presto", "databases", "PRS", module="prestodb", package="presto-python-client",
        extra="presto", license="Apache-2.0", dialect="presto", capabilities=_CAPS,
        docs="databases", secret_optional=True,
        fields=(
            Field("host", required=True, placeholder="presto.example.com"),
            Field("port", "number", placeholder="443"),
            Field("catalog", required=True, placeholder="hive"),
            Field("schema", placeholder="default"),
            Field("user", placeholder="analyst"),
            Field("http_scheme", "select", options=("https", "http"), default="https", advanced=True),
        ),
        note="Use a login with read rights only: Presto has no read-only session to force.",
    ),
    ConnectorSpec(
        "odbc", "Generic ODBC", "databases", "ODBC", module="pyodbc", package="pyodbc",
        extra="odbc", license="MIT", dialect="odbc", capabilities=_CAPS, docs="databases",
        secret_optional=True,
        fields=(
            Field("driver", placeholder="IBM DB2 ODBC DRIVER"),
            Field("dsn", advanced=True),
            Field("host", placeholder="db.example.com"),
            Field("port", "number"),
            Field("database"),
            Field("user"),
        ),
        note="Any database with an ODBC driver installed on the server, IBM Db2 included.",
    ),
)
