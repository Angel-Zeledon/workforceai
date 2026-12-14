"""Schema browser: the columns of one table, collection or sheet.

``list_tables`` of a driver answers "what can I read"; this answers "what does it look like".
A driver may offer ``describe_table(config=, secret_value=, table=)`` (NoSQL drivers infer it
from a sample, DBAPI drivers read the catalogue). SQLAlchemy-backed SQL drivers are described
with the dialect's inspector (one catalogue query, no data). Everything else falls back to a
small preview.
"""

from __future__ import annotations

import sys
from typing import Any


def _url_builder(driver: Any) -> Any | None:
    """The callable that builds the SQLAlchemy URL of a SQL driver, if it has one."""
    own = getattr(driver, "_url", None)
    if callable(own):
        return own
    mod = sys.modules.get(type(driver).__module__)
    fn = getattr(mod, "_build_url", None)
    return fn if callable(fn) else None


def _split(table: str) -> tuple[str | None, str]:
    if "." in table:
        schema, name = table.split(".", 1)
        return schema, name
    return None, table


def _sqlalchemy_columns(driver: Any, config: dict[str, Any], secret: str | None, table: str) -> list[dict[str, Any]] | None:
    builder = _url_builder(driver)
    if builder is None:
        return None
    from sqlalchemy import inspect

    from pycaret_server.datasources._sql_common import make_engine

    schema, name = _split(table)
    try:
        eng = make_engine(builder(config, secret))
        insp = inspect(eng)
        cols = insp.get_columns(name, schema=schema)
    except Exception:  # noqa: BLE001 - fall back to a preview
        return None
    return [
        {
            "name": str(c["name"]),
            "dtype": str(c.get("type")),
            "nullable": bool(c.get("nullable", True)),
            "sample": None,
        }
        for c in cols
    ]


def describe_table(
    driver: Any, config: dict[str, Any], secret: str | None, table: str
) -> list[dict[str, Any]]:
    """Columns ``[{name, dtype, nullable, sample}]`` of ``table`` (raises on a driver failure)."""
    own = getattr(driver, "describe_table", None)
    if callable(own):
        return own(config=config, secret_value=secret, table=table)
    cols = _sqlalchemy_columns(driver, config, secret, table)
    if cols:
        return cols
    desc = driver.introspect(config={**config, "table": table}, secret_value=secret, sample_rows=3)
    return list(desc.columns)
