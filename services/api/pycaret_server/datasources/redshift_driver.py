"""Redshift datasource driver.

Amazon Redshift speaks the Postgres wire protocol for ordinary SQL
(``SELECT``, ``information_schema`` introspection, etc.) — it forked
from Postgres 8 and kept client-protocol compatibility even though its
storage engine and some types (``SUPER``, distribution/sort keys, …)
diverge. For the read-only "pull a table or query result into a
DataFrame" use case this driver package exists for, that divergence
doesn't matter: this is a complete driver via inheritance, reusing
``PostgresDriver`` end-to-end and overriding only ``kind`` and the
default port (5439 vs Postgres' 5432).

No new dependency: this reuses the existing optional ``postgres`` extra
(``psycopg[binary]``), already declared in ``pyproject.toml``.
"""

from __future__ import annotations

from pycaret_server.datasources.postgres_driver import PostgresDriver


class RedshiftDriver(PostgresDriver):
    kind = "redshift"
    DEFAULT_PORT = 5439
