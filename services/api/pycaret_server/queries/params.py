"""Typed query parameters and the single-statement pre-checks.

A query text may hold ``:name`` placeholders (outside quotes; ``::`` casts are not
placeholders). Every value is coerced to its declared type first; nothing else ever
reaches the SQL text:

* uploaded files (our SQLite) get real bound parameters (:func:`bind_named`);
* connections go through the guarded driver path, which has no parameter channel, so
  the typed value is rendered as a literal that cannot leave its quotes (:func:`render_literals`)
  and the *rendered* text is validated again by ``sql_guard``.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

PARAM_TYPES = (
    "text",
    "integer",
    "number",
    "boolean",
    "date",
    "datetime",
    "list_text",
    "list_integer",
    "list_number",
)
MAX_PARAMS = 20
MAX_LIST = 200
MAX_TEXT = 500
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,47}")
_INT = re.compile(r"-?[0-9]{1,15}")
_NUM = re.compile(r"-?[0-9]{1,30}(?:\.[0-9]{1,30})?(?:[eE][+-]?[0-9]{1,3})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATETIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?")
_QUOTED = re.compile(r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]""")
_PLACEHOLDER = re.compile(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)")
_MAX_INT = 2**53


def _param_invalid(name: str, ptype: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "query_param_invalid",
        f"the value of parameter {name!r} is not a valid {ptype}",
        name=name,
        type=ptype,
    )


# ------------------------------------------------------------------ coercion


def _scalar(name: str, ptype: str, value: Any) -> Any:
    if ptype == "text":
        if not isinstance(value, str) or len(value) > MAX_TEXT:
            raise _param_invalid(name, ptype)
        # Control characters, NUL and backslashes never belong in a parameter value
        # (backslash escapes differ per engine; the SQL guard refuses them anyway).
        if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
            raise _param_invalid(name, ptype)
        return value
    if ptype == "integer":
        if isinstance(value, bool):
            raise _param_invalid(name, ptype)
        if isinstance(value, int):
            n = value
        elif isinstance(value, str) and _INT.fullmatch(value.strip()):
            n = int(value.strip())
        else:
            raise _param_invalid(name, ptype)
        if abs(n) > _MAX_INT:
            raise _param_invalid(name, ptype)
        return n
    if ptype == "number":
        if isinstance(value, bool):
            raise _param_invalid(name, ptype)
        if isinstance(value, (int, float)):
            x = float(value) if isinstance(value, float) else value
        elif isinstance(value, str) and _NUM.fullmatch(value.strip()):
            x = float(value.strip())
        else:
            raise _param_invalid(name, ptype)
        if isinstance(x, float) and not math.isfinite(x):
            raise _param_invalid(name, ptype)
        if isinstance(x, int) and abs(x) > _MAX_INT:
            raise _param_invalid(name, ptype)
        return x
    if ptype == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise _param_invalid(name, ptype)
    if ptype == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value.strip()):
            raise _param_invalid(name, ptype)
        try:
            return date.fromisoformat(value.strip()).isoformat()
        except ValueError as exc:
            raise _param_invalid(name, ptype) from exc
    if ptype == "datetime":
        if not isinstance(value, str) or not _DATETIME.fullmatch(value.strip()):
            raise _param_invalid(name, ptype)
        try:
            datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise _param_invalid(name, ptype) from exc
        return value.strip().replace("T", " ")
    raise _param_invalid(name, ptype)


def coerce(name: str, ptype: str, value: Any) -> Any:
    """``value`` as the declared type (a list for ``list_*``), or a coded 422."""
    if ptype.startswith("list_"):
        if not isinstance(value, list) or not 1 <= len(value) <= MAX_LIST:
            raise _param_invalid(name, ptype)
        return [_scalar(name, ptype[5:], v) for v in value]
    return _scalar(name, ptype, value)


def normalise_definitions(defs: Any) -> list[dict[str, Any]]:
    """Validated parameter definitions ``[{name, type, default, label}]`` (defaults coerced)."""
    if defs in (None, ""):
        return []
    if not isinstance(defs, list) or len(defs) > MAX_PARAMS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_param_name_invalid",
            "parameter names must start with a letter or _ and use only letters, digits and _ (48 at most)",
            name="parameters",
        )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in defs:
        name = d.get("name") if isinstance(d, dict) else None
        if not isinstance(name, str) or not _NAME.fullmatch(name) or name in seen:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_param_name_invalid",
                "parameter names must start with a letter or _ and use only letters, digits and _ (48 at most)",
                name=str(name)[:60],
            )
        seen.add(name)
        ptype = d.get("type", "text")
        if ptype not in PARAM_TYPES:
            raise _param_invalid(name, str(ptype)[:20])
        default = d.get("default")
        if default is not None:
            default = coerce(name, ptype, default)
        label = d.get("label")
        out.append(
            {
                "name": name,
                "type": ptype,
                "default": default,
                "label": str(label)[:80] if isinstance(label, str) and label.strip() else None,
            }
        )
    return out


def bind_values(defs: list[dict[str, Any]], supplied: dict[str, Any] | None) -> dict[str, Any]:
    """Typed values for every declared parameter: supplied ones coerced, else the default."""
    supplied = dict(supplied or {})
    declared = {d["name"] for d in defs}
    for key in supplied:
        if key not in declared:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_param_unknown",
                f"{str(key)[:60]!r} is not a parameter of this query",
                name=str(key)[:60],
            )
    values: dict[str, Any] = {}
    for d in defs:
        if d["name"] in supplied and supplied[d["name"]] is not None:
            values[d["name"]] = coerce(d["name"], d["type"], supplied[d["name"]])
        elif d["default"] is not None:
            values[d["name"]] = d["default"]
        else:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_param_missing",
                f"parameter {d['name']!r} needs a value",
                name=d["name"],
            )
    return values


def sample_values(defs: list[dict[str, Any]]) -> dict[str, Any]:
    """A harmless value per parameter (its default, else one of its type) to validate a text."""
    sample = {
        "text": "x",
        "integer": 1,
        "number": 1.5,
        "boolean": True,
        "date": "2024-01-01",
        "datetime": "2024-01-01 00:00:00",
    }
    out: dict[str, Any] = {}
    for d in defs:
        if d["default"] is not None:
            out[d["name"]] = d["default"]
        else:
            t = d["type"]
            out[d["name"]] = [sample[t[5:]]] if t.startswith("list_") else sample[t]
    return out


# ---------------------------------------------------------------- the text


def _segments(sql: str) -> list[tuple[bool, str]]:
    """``[(is_quoted, text)]``: quoted strings / identifiers apart from the code between them."""
    out: list[tuple[bool, str]] = []
    pos = 0
    for m in _QUOTED.finditer(sql):
        if m.start() > pos:
            out.append((False, sql[pos : m.start()]))
        out.append((True, m.group(0)))
        pos = m.end()
    if pos < len(sql):
        out.append((False, sql[pos:]))
    return out


def placeholders(sql: str) -> list[str]:
    """Placeholder names used in the code of ``sql`` (not inside quotes), in order of use."""
    found: list[str] = []
    for quoted, text in _segments(sql):
        if not quoted:
            found.extend(_PLACEHOLDER.findall(text))
    return found


def check_declared(sql: str, defs: list[dict[str, Any]]) -> None:
    """Every placeholder of the text must be a declared parameter."""
    declared = {d["name"] for d in defs}
    for name in placeholders(sql):
        if name not in declared:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_param_undeclared",
                f"the query uses :{name} but it is not declared as a parameter",
                name=name,
            )


_FIRST_WORD = re.compile(r"[\s(]*([A-Za-z]+)")


def single_select(sql: str) -> str:
    """``sql`` without one trailing ``;``; a coded 422 unless it is one SELECT / WITH statement.

    This runs *before* ``sql_guard`` so the common mistakes get their own plain-language
    code; the guard still re-checks everything (and the driver refuses a second statement).
    """
    text = (sql or "").strip()
    if not text:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "sql_query_empty",
            "the query is empty",
        )
    if text.endswith(";"):
        text = text[:-1].rstrip()
    for quoted, seg in _segments(text):
        if not quoted and ";" in seg:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_multiple_statements",
                "only one statement can run at a time: remove the extra ; and what follows it",
            )
    m = _FIRST_WORD.match(text)
    word = m.group(1).upper() if m else ""
    if word not in ("SELECT", "WITH"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_not_select",
            "only read-only queries are allowed: start the statement with SELECT or WITH",
        )
    return text


# -------------------------------------------------------- literals and binds

_NO_BOOL_LITERAL = frozenset({"sqlserver", "oracle"})
_NO_DOUBLED_QUOTES = frozenset({"bigquery", "spark"})


def _literal(value: Any, dialect: str) -> str:
    if isinstance(value, bool):
        if dialect in _NO_BOOL_LITERAL:
            return "1" if value else "0"
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return f"({value})" if value < 0 else str(value)
    if isinstance(value, float):
        r = repr(value)
        return f"({r})" if value < 0 else r
    text = str(value)
    if dialect in _NO_DOUBLED_QUOTES and "'" in text:
        # These engines read a doubled quote as two literals, so the guard refuses it:
        # quote the value with the other character, or refuse a value holding both.
        if '"' in text:
            raise _param_invalid("value", "text")
        return '"' + text + '"'
    return "'" + text.replace("'", "''") + "'"


def render_literals(sql: str, values: dict[str, Any], dialect: str) -> str:
    """``sql`` with each ``:name`` replaced by its typed value as a safe literal."""

    def sub(m: re.Match[str]) -> str:
        v = values[m.group(1)]
        if isinstance(v, list):
            return ", ".join(_literal(x, dialect) for x in v)
        return _literal(v, dialect)

    out: list[str] = []
    for quoted, text in _segments(sql):
        out.append(text if quoted else _PLACEHOLDER.sub(sub, text))
    return "".join(out)


def bind_named(sql: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """``(sql, bindings)`` with SQLite named parameters (``:b0``, ``:b1`` ...); lists expand."""
    bindings: dict[str, Any] = {}

    def sub(m: re.Match[str]) -> str:
        v = values[m.group(1)]
        items = v if isinstance(v, list) else [v]
        names = []
        for x in items:
            key = f"b{len(bindings)}"
            bindings[key] = int(x) if isinstance(x, bool) else x
            names.append(f":{key}")
        return ", ".join(names)

    out: list[str] = []
    for quoted, text in _segments(sql):
        out.append(text if quoted else _PLACEHOLDER.sub(sub, text))
    return "".join(out), bindings
