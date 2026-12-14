"""Gallery entries of the AWS, Azure and Google connectors added by ``w1-connectors``.

Redshift, S3, Azure Blob, BigQuery and GCS keep their entries in ``catalog_core``. Redshift also
accepts the optional IAM keys ``iam_auth``, ``region``, ``cluster_identifier``, ``db_user`` and
``workgroup`` (see ``datasources/redshift_driver.py``).
"""

from __future__ import annotations

from pycaret_server.connectors.spec import ConnectorSpec, Field

_SQL = frozenset({"sql", "browse", "describe", "incremental"})
_DOC = frozenset({"browse", "describe", "incremental"})
_SSL = Field("ssl_mode", "select", options=("", "require", "verify"), advanced=True)
_REGION = Field("region", placeholder="us-east-1")
_ROLE = Field("role_arn", placeholder="arn:aws:iam::123456789012:role/reader", advanced=True)
_IAM = Field("iam_auth", "bool", advanced=True)
_AZ_AUTH_SQL = Field(
    "auth", "select", default="password",
    options=("password", "entra_password", "entra_service_principal", "entra_msi"),
)
_AZ_AUTH_DB = Field(
    "auth", "select", default="password",
    options=("password", "entra_service_principal", "entra_msi", "entra_token"),
)
_CLIENT_ID = Field("client_id", advanced=True)
_PG = {"module": "psycopg", "package": "psycopg[binary]", "extra": "postgres",
       "license": "LGPL-3.0 (pre-existing dependency)"}
_MY = {"module": "pymysql", "package": "pymysql", "extra": "mysql", "license": "MIT"}
_MS = {"module": "pyodbc", "package": "pyodbc", "extra": "sqlserver", "license": "MIT"}

SPECS: tuple[ConnectorSpec, ...] = (
    # ------------------------------------------------------------------ AWS
    ConnectorSpec(
        "rds_postgres", "Amazon RDS / Aurora PostgreSQL", "aws", "RDP", dialect="postgres",
        fields=(Field("host", required=True, placeholder="db.abc123.us-east-1.rds.amazonaws.com"),
                Field("port", "number", placeholder="5432"), Field("database", required=True),
                Field("user"), Field("schema", placeholder="public"), _SSL, _IAM, _REGION, _ROLE),
        secret="password", secret_optional=True, capabilities=_SQL, docs="aws",
        note="Aurora PostgreSQL works the same way. With IAM sign-in the secret holds AWS keys "
             "(or stays empty) and needs the aws extra.", **_PG,
    ),
    ConnectorSpec(
        "rds_mysql", "Amazon RDS / Aurora MySQL", "aws", "RDM", dialect="mysql",
        fields=(Field("host", required=True, placeholder="db.abc123.us-east-1.rds.amazonaws.com"),
                Field("port", "number", placeholder="3306"), Field("database", required=True),
                Field("user"), _SSL, _IAM, _REGION, _ROLE),
        secret="password", secret_optional=True, capabilities=_SQL, docs="aws",
        note="Aurora MySQL works the same way. IAM sign-in is partial: it depends on the "
             "MySQL cleartext plugin over TLS.", **_MY,
    ),
    ConnectorSpec(
        "athena", "Amazon Athena", "aws", "ATH", dialect="athena",
        module="pyathena", package="pyathena", extra="athena", license="MIT",
        fields=(Field("region", required=True, placeholder="us-east-1"),
                Field("workgroup", placeholder="primary"),
                Field("s3_staging_dir", placeholder="s3://my-bucket/athena-results/"),
                Field("catalog", placeholder="AwsDataCatalog", advanced=True),
                Field("schema", placeholder="default"), _ROLE),
        secret="aws_keys", secret_optional=True, capabilities=_SQL, docs="aws",
        note="Athena bills by data scanned: set a bytes-scanned cutoff on the workgroup.",
    ),
    ConnectorSpec(
        "dynamodb", "Amazon DynamoDB", "aws", "DDB", also_in=("nosql",),
        module="boto3", package="boto3", extra="aws", license="Apache-2.0",
        fields=(Field("region", required=True, placeholder="us-east-1"),
                Field("endpoint_url", placeholder="http://dynamodb.internal:8000", advanced=True),
                _ROLE),
        options=(Field("projection", placeholder="id, name, created_at"),),
        secret="aws_keys", secret_optional=True, capabilities=_DOC, docs="aws",
        note="Reads with Scan; the schema is inferred from a sample of items.",
    ),
    # ---------------------------------------------------------------- Azure
    ConnectorSpec(
        "azure_sql", "Azure SQL Database / Managed Instance", "azure", "ASQ", dialect="sqlserver",
        fields=(Field("host", required=True, placeholder="myserver.database.windows.net"),
                Field("port", "number", placeholder="1433"), Field("database", required=True),
                Field("user", placeholder="app_reader"), Field("schema", placeholder="dbo"),
                _AZ_AUTH_SQL, _CLIENT_ID, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="azure",
        note="Managed Instance uses its own host name. Needs ODBC Driver 18 on the server. "
             "Entra sign-in: the secret holds the password or a service principal JSON.", **_MS,
    ),
    ConnectorSpec(
        "synapse", "Azure Synapse Analytics", "azure", "SYN", dialect="sqlserver",
        fields=(Field("host", required=True, placeholder="myws-ondemand.sql.azuresynapse.net"),
                Field("port", "number", placeholder="1433"), Field("database", required=True),
                Field("user"), Field("schema", placeholder="dbo"), _AZ_AUTH_SQL, _CLIENT_ID, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="azure",
        note="Dedicated and serverless SQL pools. T-SQL rules apply: no WITH at the start of "
             "a query.", **_MS,
    ),
    ConnectorSpec(
        "azure_postgres", "Azure Database for PostgreSQL", "azure", "APG", dialect="postgres",
        fields=(Field("host", required=True, placeholder="myserver.postgres.database.azure.com"),
                Field("port", "number", placeholder="5432"), Field("database", required=True),
                Field("user", placeholder="app_reader (or app_reader@myserver on Single Server)"),
                Field("schema", placeholder="public"), _AZ_AUTH_DB, _CLIENT_ID, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="azure",
        note="Entra sign-in uses an access token as the password (needs the azure extra).", **_PG,
    ),
    ConnectorSpec(
        "azure_mysql", "Azure Database for MySQL", "azure", "AMY", dialect="mysql",
        fields=(Field("host", required=True, placeholder="myserver.mysql.database.azure.com"),
                Field("port", "number", placeholder="3306"), Field("database", required=True),
                Field("user"), _AZ_AUTH_DB, _CLIENT_ID, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="azure",
        note="Entra sign-in uses an access token as the password (needs the azure extra).", **_MY,
    ),
    ConnectorSpec(
        "cosmos_db", "Azure Cosmos DB", "azure", "COS", also_in=("nosql",),
        module="azure.cosmos", package="azure-cosmos", extra="cosmos", license="MIT",
        fields=(Field("account", required=True, placeholder="my-cosmos-account"),
                Field("database", required=True),
                Field("endpoint_url", placeholder="https://my-account.documents.azure.com:443/",
                      advanced=True)),
        secret="azure", secret_optional=True, capabilities=_DOC, docs="azure",
        note="NoSQL (SQL) API; a container becomes a table. For the MongoDB API use MongoDB.",
    ),
    ConnectorSpec(
        "adls_gen2", "Azure Data Lake Storage Gen2", "azure", "ADLS",
        module="azure.storage.blob", package="azure-storage-blob", extra="azure", license="MIT",
        fields=(Field("account", required=True, placeholder="mystorageaccount"),
                Field("bucket", required=True), Field("prefix"),
                Field("format", "select", options=("", "csv", "parquet", "json", "jsonl", "excel", "delta"), advanced=True),
                Field("allow_write", "select", options=("", "true"), advanced=True),
                Field("write_prefix", advanced=True)),
        secret="azure", secret_optional=True, capabilities=frozenset({"browse", "write"}),
        docs="azure", note="Read through the account's Blob endpoint (abfss:// paths accepted).",
    ),
    # --------------------------------------------------------------- Google
    ConnectorSpec(
        "cloudsql_postgres", "Cloud SQL for PostgreSQL", "google", "CSP", dialect="postgres",
        fields=(Field("mode", "select", options=("ip", "connector"), default="ip"),
                Field("host", placeholder="10.1.2.3 (mode ip)"), Field("port", "number", placeholder="5432"),
                Field("instance_connection_name", placeholder="project:region:instance"),
                Field("database", required=True), Field("user"), Field("schema", placeholder="public"),
                Field("ip_type", "select", options=("public", "private", "psc"), advanced=True),
                _IAM, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="google",
        note="Connector mode (cloudsql extra) is partial: not verified against the real service.", **_PG,
    ),
    ConnectorSpec(
        "cloudsql_mysql", "Cloud SQL for MySQL", "google", "CSM", dialect="mysql",
        fields=(Field("mode", "select", options=("ip", "connector"), default="ip"),
                Field("host", placeholder="10.1.2.3 (mode ip)"), Field("port", "number", placeholder="3306"),
                Field("instance_connection_name", placeholder="project:region:instance"),
                Field("database", required=True), Field("user"),
                Field("ip_type", "select", options=("public", "private", "psc"), advanced=True),
                _IAM, _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="google",
        note="Connector mode (cloudsql extra) is partial: not verified against the real service.", **_MY,
    ),
    ConnectorSpec(
        "cloudsql_sqlserver", "Cloud SQL for SQL Server", "google", "CSS", dialect="sqlserver",
        fields=(Field("mode", "select", options=("ip", "connector"), default="ip"),
                Field("host", placeholder="10.1.2.3 (mode ip)"), Field("port", "number", placeholder="1433"),
                Field("instance_connection_name", placeholder="project:region:instance"),
                Field("database", required=True), Field("user"), Field("schema", placeholder="dbo"),
                Field("ip_type", "select", options=("public", "private", "psc"), advanced=True), _SSL),
        secret="password", secret_optional=True, capabilities=_SQL, docs="google",
        note="Connector mode (cloudsql extra) is partial: not verified against the real service.", **_MS,
    ),
    ConnectorSpec(
        "spanner", "Google Cloud Spanner", "google", "SPN", dialect="spanner",
        module="google.cloud.spanner", package="google-cloud-spanner", extra="spanner",
        license="Apache-2.0",
        fields=(Field("project_id"), Field("instance_id", required=True),
                Field("database_id", required=True)),
        secret="service_account", secret_optional=True, capabilities=_SQL, docs="google",
        note="GoogleSQL dialect, read-only snapshots.",
    ),
    ConnectorSpec(
        "firestore", "Google Firestore", "google", "FS", also_in=("nosql",),
        module="google.cloud.firestore", package="google-cloud-firestore", extra="firestore",
        license="Apache-2.0",
        fields=(Field("project_id"), Field("database", placeholder="(default)", advanced=True)),
        options=(Field("filter", "textarea", placeholder='[{"field": "status", "op": "==", "value": "open"}]'),),
        secret="service_account", secret_optional=True, capabilities=_DOC, docs="google",
        note="The schema is inferred from a sample of documents.",
    ),
    ConnectorSpec(
        "bigtable", "Google Cloud Bigtable", "google", "BT", also_in=("nosql",),
        module="google.cloud.bigtable", package="google-cloud-bigtable", extra="bigtable",
        license="Apache-2.0",
        fields=(Field("project_id"), Field("instance_id", required=True)),
        options=(Field("row_prefix"), Field("start_key", advanced=True), Field("end_key", advanced=True),
                 Field("families", placeholder="cf1, cf2")),
        secret="service_account", secret_optional=True, capabilities=frozenset({"browse", "describe"}),
        docs="google", note="Read only; the latest cell of each column. No incremental key.",
    ),
    ConnectorSpec(
        "google_sheets", "Google Sheets", "google", "GSH",
        module="google.auth", package="google-auth", extra="sheets", license="Apache-2.0",
        fields=(Field("spreadsheet", required=True, placeholder="https://docs.google.com/spreadsheets/d/..."),),
        options=(Field("cell_range", placeholder="A1:F500"), Field("header_row", "number", placeholder="1"),
                 Field("value_render", "select", options=("formatted", "unformatted"), advanced=True)),
        secret="service_account", capabilities=frozenset({"browse", "describe"}), docs="google",
        note="Share the spreadsheet with the service account's e-mail address (viewer is enough).",
    ),
)
