"""The visual query spec and its compiler.

Spec (JSON)::

    {"table": "public.orders",
     "columns": [{"name": "region"}],                       # empty and no grouping = every column
     "aggregates": [{"fn": "sum", "column": "amount", "as": "total"}],
     "filters": [{"column": "status", "op": "eq", "value": "paid"},
                 {"column": "day", "op": "between", "value": [{"param": "from"}, "2024-12-31"]}],
     "group_by": ["region"],
     "order_by": [{"by": "total", "direction": "desc"}],
     "limit": 100}

Names are checked against a strict pattern and always quoted for the dialect; values go
through :func:`pycaret_server.queries.params.coerce`, so the compiled SQL only ever holds
literals of a known type or ``:param`` placeholders. The compiled text still goes through
``sql_guard`` like hand-written SQL.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.queries import params as qp

AGG_FUNCS = {"count": "COUNT", "sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX", "count_distinct": "COUNT"}
OPS = (
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
    "between",
    "contains",
    "starts_with",
    "ends_with",
    "is_null",
    "not_null",
)
_COMPARE = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
# Real column names: "año fiscal", "Precio (€)", "a/b". What stays out is what could close
# the quoted name or be read as something else: quotes, brackets, backslash, ";", ":" (a
# parameter), "%" and "?" (driver placeholders), control characters and comment marks.
_NAME = re.compile(r"(?! )[^\"'`\[\]\\;:%?\x00-\x1f\x7f]{1,128}(?<! )")


def _is_name(value: str) -> bool:
    return bool(_NAME.fullmatch(value)) and value.isprintable() and "--" not in value and "/*" not in value


_ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
_BACKTICK = frozenset({"mysql", "bigquery", "spark", "databricks"})
_NO_ESCAPE_LIKE = frozenset({"bigquery", "spark", "databricks"})
MAX_LIMIT = 100_000
DEFAULT_LIMIT = 1000


def _invalid(field: str, problem: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "query_spec_invalid",
        f"the query design is not valid at {field} ({problem})",
        field=field[:80],
        problem=problem,
    )


def quote(name: str, dialect: str) -> str:
    if dialect in _BACKTICK:
        return f"`{name}`"
    if dialect == "sqlserver":
        return f"[{name}]"
    return f'"{name}"'


def _column(value: Any, field: str, dialect: str) -> str:
    if not isinstance(value, str) or not _is_name(value):
        raise _invalid(field, "bad_name")
    return quote(value, dialect)


def _table(value: Any, dialect: str) -> str:
    if not isinstance(value, str) or not value:
        raise _invalid("table", "required")
    parts = value.split(".")
    if len(parts) > 3:
        raise _invalid("table", "bad_name")
    return ".".join(_column(p, "table", dialect) for p in parts)


def _alias(value: Any, field: str, dialect: str) -> str:
    if not isinstance(value, str) or not _ALIAS.fullmatch(value):
        raise _invalid(field, "bad_name")
    return quote(value, dialect)


def _value(v: Any, field: str, defs: dict[str, str], dialect: str) -> str:
    """One filter operand: a typed literal or a ``:param`` reference."""
    if isinstance(v, dict):
        name = v.get("param")
        if set(v) != {"param"} or not isinstance(name, str) or name not in defs:
            raise _invalid(field, "bad_param")
        return f":{name}"
    if isinstance(v, bool):
        return qp._literal(v, dialect)  # noqa: SLF001
    if isinstance(v, (int, float)):
        return qp._literal(qp.coerce("value", "number" if isinstance(v, float) else "integer", v), dialect)  # noqa: SLF001
    if isinstance(v, str):
        return qp._literal(qp.coerce("value", "text", v), dialect)  # noqa: SLF001
    raise _invalid(field, "bad_value")


def _like(column: str, op: str, text: Any, field: str, dialect: str) -> str:
    if not isinstance(text, str):
        raise _invalid(field, "bad_value")
    qp.coerce("value", "text", text)
    if dialect in _NO_ESCAPE_LIKE:
        lit = qp._literal(text, dialect)  # noqa: SLF001
        if dialect == "bigquery":
            fn = {"contains": "STRPOS({c}, {v}) > 0", "starts_with": "STARTS_WITH({c}, {v})", "ends_with": "ENDS_WITH({c}, {v})"}[op]
        else:
            fn = {"contains": "INSTR({c}, {v}) > 0", "starts_with": "STARTSWITH({c}, {v})", "ends_with": "ENDSWITH({c}, {v})"}[op]
        return fn.format(c=column, v=lit)
    esc = text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    pattern = {"contains": f"%{esc}%", "starts_with": f"{esc}%", "ends_with": f"%{esc}"}[op]
    return f"{column} LIKE {qp._literal(pattern, dialect)} ESCAPE '!'"  # noqa: SLF001


def _filter(f: Any, i: int, defs: dict[str, str], dialect: str) -> str:
    field = f"filters[{i}]"
    if not isinstance(f, dict):
        raise _invalid(field, "bad_type")
    unknown = set(f) - {"column", "op", "value"}
    if unknown:
        raise _invalid(field, "unknown_key")
    col = _column(f.get("column"), f"{field}.column", dialect)
    op = f.get("op")
    if op not in OPS:
        raise _invalid(f"{field}.op", "bad_operator")
    if op == "is_null":
        return f"{col} IS NULL"
    if op == "not_null":
        return f"{col} IS NOT NULL"
    if "value" not in f:
        raise _invalid(f"{field}.value", "required")
    v = f["value"]
    if op in _COMPARE:
        return f"{col} {_COMPARE[op]} {_value(v, f'{field}.value', defs, dialect)}"
    if op in ("in", "not_in"):
        if isinstance(v, dict):  # a list parameter
            return f"{col} {'IN' if op == 'in' else 'NOT IN'} ({_value(v, f'{field}.value', defs, dialect)})"
        if not isinstance(v, list) or not 1 <= len(v) <= qp.MAX_LIST:
            raise _invalid(f"{field}.value", "bad_value")
        items = ", ".join(_value(x, f"{field}.value", defs, dialect) for x in v)
        return f"{col} {'IN' if op == 'in' else 'NOT IN'} ({items})"
    if op == "between":
        if not isinstance(v, list) or len(v) != 2:
            raise _invalid(f"{field}.value", "bad_value")
        lo, hi = (_value(x, f"{field}.value", defs, dialect) for x in v)
        return f"{col} BETWEEN {lo} AND {hi}"
    return _like(col, op, v, f"{field}.value", dialect)


def compile_spec(spec: Any, dialect: str, parameters: list[dict[str, Any]] | None = None) -> str:
    """The SQL text of a visual spec for ``dialect`` (``:param`` placeholders kept)."""
    if not isinstance(spec, dict):
        raise _invalid("spec", "bad_type")
    unknown = set(spec) - {"table", "columns", "aggregates", "filters", "group_by", "order_by", "limit"}
    if unknown:
        raise _invalid("spec", "unknown_key")
    defs = {d["name"]: d["type"] for d in (parameters or [])}
    table = _table(spec.get("table"), dialect)

    columns = spec.get("columns") or []
    aggs = spec.get("aggregates") or []
    group = spec.get("group_by") or []
    filters = spec.get("filters") or []
    order = spec.get("order_by") or []
    for key, seq, cap in (
        ("columns", columns, 100),
        ("aggregates", aggs, 10),
        ("group_by", group, 10),
        ("filters", filters, 20),
        ("order_by", order, 5),
    ):
        if not isinstance(seq, list):
            raise _invalid(key, "bad_type")
        if len(seq) > cap:
            raise _invalid(key, "too_many")

    outputs: list[str] = []  # names the result will have (for ORDER BY)
    select: list[str] = []
    plain: list[str] = []
    for i, c in enumerate(columns):
        if not isinstance(c, dict) or set(c) - {"name", "as"}:
            raise _invalid(f"columns[{i}]", "bad_type")
        q = _column(c.get("name"), f"columns[{i}].name", dialect)
        plain.append(c["name"])
        if c.get("as"):
            select.append(f"{q} AS {_alias(c['as'], f'columns[{i}].as', dialect)}")
            outputs.append(c["as"])
        else:
            select.append(q)
            outputs.append(c["name"])
    grouping = bool(aggs or group)
    group_sql = [_column(g, f"group_by[{i}]", dialect) for i, g in enumerate(group)]
    if grouping:
        if any(p not in group for p in plain):
            raise _invalid("columns", "not_grouped")
        if not columns:
            select = list(group_sql)
            outputs = list(group)
    agg_sql: list[str] = []
    for i, a in enumerate(aggs):
        field = f"aggregates[{i}]"
        if not isinstance(a, dict) or set(a) - {"fn", "column", "as"}:
            raise _invalid(field, "bad_type")
        fn = a.get("fn")
        if fn not in AGG_FUNCS:
            raise _invalid(f"{field}.fn", "bad_operator")
        col = a.get("column")
        if col in (None, "*"):
            if fn != "count":
                raise _invalid(f"{field}.column", "required")
            arg, base = "*", "count_all"
        else:
            arg, base = _column(col, f"{field}.column", dialect), f"{fn}_{re.sub(r'[^A-Za-z0-9]+', '_', col).strip('_')}"
            if fn == "count_distinct":
                arg = f"DISTINCT {arg}"
        name = a.get("as") or base[:62]
        expr = f"{AGG_FUNCS[fn]}({arg}) AS {_alias(name, f'{field}.as', dialect)}"
        agg_sql.append(expr)
        outputs.append(name)
    select += agg_sql
    if len(set(outputs)) != len(outputs):
        raise _invalid("columns", "duplicate_name")

    where = " AND ".join(_filter(f, i, defs, dialect) for i, f in enumerate(filters))

    limit = spec.get("limit", DEFAULT_LIMIT)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise _invalid("limit", "bad_value")

    order_sql = []
    for i, o in enumerate(order):
        field = f"order_by[{i}]"
        if not isinstance(o, dict) or set(o) - {"by", "direction"}:
            raise _invalid(field, "bad_type")
        by = o.get("by")
        direction = str(o.get("direction", "asc")).lower()
        if direction not in ("asc", "desc"):
            raise _invalid(f"{field}.direction", "bad_operator")
        if by not in outputs and (grouping or not _is_name(str(by))):
            raise _invalid(f"{field}.by", "unknown_column")
        order_sql.append(f"{_column(by, f'{field}.by', dialect)} {direction.upper()}")

    head = "SELECT " + (f"TOP ({limit}) " if dialect == "sqlserver" else "")
    sql = head + (", ".join(select) if select else "*") + f" FROM {table}"
    if where:
        sql += f" WHERE {where}"
    if group_sql:
        sql += " GROUP BY " + ", ".join(group_sql)
    if order_sql:
        sql += " ORDER BY " + ", ".join(order_sql)
    if dialect == "oracle":
        sql += f" FETCH FIRST {limit} ROWS ONLY"
    elif dialect != "sqlserver":
        sql += f" LIMIT {limit}"
    return sql
