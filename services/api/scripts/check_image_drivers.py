"""Build-time check: every database connector the image promises can be loaded.

Run by ``infra/docker/Dockerfile.api``. The Add data dialog offers the kinds
that ``datasource_availability`` reports as installed, so a missing client
library would silently remove a connector instead of failing the build.
"""

from __future__ import annotations

import importlib
import sys

# The connectors the image ships: PostgreSQL / Redshift, MySQL / MariaDB,
# SQL Server (pyodbc + the system ODBC driver manager) and Oracle (thin mode).
MODULES = ("psycopg", "pymysql", "pyodbc", "oracledb")
ODBC_DRIVER = "ODBC Driver 18 for SQL Server"


def main() -> int:
    problems: list[str] = []
    for name in MODULES:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - a missing system library counts too
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
    if "pyodbc" in sys.modules and "--no-mssql" not in sys.argv:
        drivers = sys.modules["pyodbc"].drivers()
        if ODBC_DRIVER not in drivers:
            problems.append(f"{ODBC_DRIVER!r} is not installed (found: {drivers})")
    for line in problems:
        print(f"ERROR {line}")
    print("connectors ok" if not problems else f"{len(problems)} connector problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
