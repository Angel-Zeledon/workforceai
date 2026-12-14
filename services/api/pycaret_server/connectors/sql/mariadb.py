"""MariaDB: the MySQL driver with MariaDB's own session guards.

MariaDB speaks the MySQL wire protocol (PyMySQL) but names the statement time limit
``max_statement_time`` (seconds) instead of ``max_execution_time``; ``sql_guard`` picks the right
session statements from the ``mariadb`` dialect.
"""

from __future__ import annotations

from pycaret_server.datasources.mysql_driver import MySQLDriver


class MariaDBDriver(MySQLDriver):
    kind = "mariadb"
    dialect = "mariadb"
