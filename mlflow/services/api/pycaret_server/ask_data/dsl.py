"""The query-plan DSL (version 1) and its strict validation.

A plan is a plain JSON object::

    {"select": [col], "filters": [{"column", "part"?, "op", "value"?}],
     "group_by": [{"column", "part"? | "bins"?}],
     "aggregations": [{"fn", "column"?, "as"?}],
     "sort": [{"by", "direction"}], "limit": 1..200, "chart": {"type", "x"?, "y"?}}

``validate_plan`` checks the *whole* plan against the real column names and
kinds of the dataset and returns a normalised copy (defaults filled, values
typed). Anything unknown, oversized or mistyped raises :class:`PlanError`.
No value in a plan is ever evaluated, formatted into code or used as a regex.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

# --------------------------------------------------------------------- limits

MAX_SELECT = 20
MAX_FILTERS = 8
MAX_GROUP_BY = 3
MAX_AGGREGATIONS = 6
MAX_SORT = 2
MAX_LIMIT = 200
DEFAULT_LIMIT = 50
MAX_IN_VALUES = 50
MAX_TEXT_VALUE = 100
MAX_ALIAS = 40
MIN_BINS, MAX_BINS = 2, 50
MIN_YEAR, MAX_YEAR = 1700, 2250

KINDS = ("numeric", "categorical", "boolean", "datetime")
FUNCTIONS = ("count", "sum", "mean", "median", "min", "max", "nunique")
CHART_TYPES = ("bar", "line", "scatter", "histogram", "box")
DATE_PARTS = ("year", "quarter", "month", "day", "weekday", "hour")
PART_RANGE = {
    "year": (1, 9999),
    "quarter": (1, 4),
    "month": (1, 12),
    "day": (1, 31),
    "weekday": (0, 6),
    "hour": (0, 23),
}
OPERATORS = (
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
    "is_null",
    "not_null",
)
#: Operators each column kind accepts.
OPS_BY_KIND = {
    "numeric": ("eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "between", "is_null", "not_null"),
    "categorical": ("eq", "ne", "in", "not_in", "contains", "starts_with", "is_null", "not_null"),
    "boolean": ("eq", "ne", "is_null", "not_null"),
    "datetime": ("eq", "ne", "gt", "gte", "lt", "lte", "between", "is_null", "not_null"),
}
_NO_VALUE = ("is_null", "not_null")
_ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_ ]{0,39}")
_TOP_KEYS = {"select", "filters", "group_by", "aggregations", "sort", "limit", "chart"}


class PlanError(ValueError):
    """A plan the validator refuses.

    ``kind`` is one of ``malformed`` (shape, unknown key, bad operator or
    function), ``unknown_column``, ``type_mismatch``, ``too_large`` and
    ``bad_chart``; ``params`` feed the translated message.
    """

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


@dataclass(frozen=True)
class Column:
    """One column of the dataset as the plan sees it."""

    name: str  # cleaned label: the only name a plan may use
    kind: str  # numeric | categorical | boolean | datetime


def _malformed(path: str, why: str) -> PlanError:
    return PlanError("malformed", f"{path}: {why}", path=path)


def _obj(value: Any, path: str, allowed: set[str], required: set[str] | frozenset = frozenset()) -> dict:
    if not isinstance(value, dict):
        raise _malformed(path, "must be an object")
    extra = sorted(str(k) for k in value if k not in allowed)
    if extra:
        raise _malformed(path, f"unknown key {extra[0][:40]!r}")
    for key in required:
        if key not in value:
            raise _malformed(path, f"missing {key!r}")
    return value


def _list(value: Any, path: str, maximum: int) -> list:
    if not isinstance(value, list):
        raise _malformed(path, "must be a list")
    if len(value) > maximum:
        raise PlanError("too_large", f"{path}: at most {maximum} items", path=path, max=maximum)
    return value


def _col(value: Any, path: str, cols: dict[str, Column]) -> Column:
    if not isinstance(value, str):
        raise _malformed(path, "must be a column name")
    col = cols.get(value)
    if col is None:
        raise PlanError(
            "unknown_column", f"{path}: unknown column {value[:60]!r}", column=value[:60], path=path
        )
    return col


def _number(value: Any, path: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanError("type_mismatch", f"{path}: must be a number", path=path, expected="number")
    if isinstance(value, float) and not math.isfinite(value):
        raise PlanError("type_mismatch", f"{path}: must be finite", path=path, expected="number")
    if abs(value) > 1e18:
        raise PlanError("type_mismatch", f"{path}: out of range", path=path, expected="number")
    return value


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str):
        raise PlanError("type_mismatch", f"{path}: must be text", path=path, expected="text")
    if len(value) > MAX_TEXT_VALUE:
        raise PlanError(
            "too_large", f"{path}: text longer than {MAX_TEXT_VALUE}", path=path, max=MAX_TEXT_VALUE
        )
    return value


def _date(value: Any, path: str) -> str:
    """An ISO date or datetime string, returned in ISO form."""
    text = _text(value, path)
    try:
        if len(text) == 10:
            parsed = datetime.combine(date.fromisoformat(text), datetime.min.time())
        else:
            parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is not None:  # data columns are naive UTC: compare like with like
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
        if not MIN_YEAR <= parsed.year <= MAX_YEAR:  # outside what pandas can hold
            raise ValueError("year")
    except (ValueError, OverflowError):
        raise PlanError(
            "type_mismatch", f"{path}: not an ISO date (YYYY-MM-DD)", path=path, expected="date"
        ) from None
    return parsed.date().isoformat() if len(text) == 10 else parsed.isoformat()


def _scalar(kind: str, value: Any, path: str, part: str | None) -> Any:
    if part is not None:
        number = _number(value, path)
        if isinstance(number, float) and not number.is_integer():
            raise PlanError(
                "type_mismatch", f"{path}: must be a whole number", path=path, expected="number"
            )
        lo, hi = PART_RANGE[part]
        if not lo <= number <= hi:
            raise PlanError(
                "type_mismatch", f"{path}: {part} is {lo}..{hi}", path=path, expected="number"
            )
        return int(number)
    if kind == "numeric":
        return _number(value, path)
    if kind == "boolean":
        if not isinstance(value, bool):
            raise PlanError(
                "type_mismatch", f"{path}: must be true or false", path=path, expected="boolean"
            )
        return value
    if kind == "datetime":
        return _date(value, path)
    return _text(value, path)


def _part(raw: Any, col: Column, path: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or raw not in DATE_PARTS:
        raise _malformed(path, f"part must be one of {', '.join(DATE_PARTS)}")
    if col.kind != "datetime":
        raise PlanError(
            "type_mismatch", f"{path}: only a date column has parts", path=path, expected="date"
        )
    return raw


def _filter(raw: Any, path: str, cols: dict[str, Column]) -> dict:
    f = _obj(raw, path, {"column", "part", "op", "value"}, {"column", "op"})
    col = _col(f["column"], f"{path}.column", cols)
    part = _part(f.get("part"), col, f"{path}.part")
    op = f["op"]
    if not isinstance(op, str) or op not in OPERATORS:
        raise _malformed(f"{path}.op", f"unknown operator {str(op)[:30]!r}")
    kind = "numeric" if part else col.kind
    if op not in OPS_BY_KIND[kind]:
        raise PlanError(
            "type_mismatch",
            f"{path}.op: {op} does not apply to a {kind} column",
            path=f"{path}.op",
            expected=kind,
        )
    out: dict[str, Any] = {"column": col.name, "op": op}
    if part:
        out["part"] = part
    if op in _NO_VALUE:
        if f.get("value") is not None:
            raise _malformed(f"{path}.value", f"{op} takes no value")
        return out
    if f.get("value") is None:
        raise _malformed(f"{path}.value", "a value is required")
    value = f["value"]
    vpath = f"{path}.value"
    if op in ("in", "not_in"):
        items = _list(value, vpath, MAX_IN_VALUES)
        if not items:
            raise _malformed(vpath, "at least one value")
        out["value"] = [_scalar(kind, v, f"{vpath}[{i}]", part) for i, v in enumerate(items)]
    elif op == "between":
        items = _list(value, vpath, 2)
        if len(items) != 2:
            raise _malformed(vpath, "between takes [low, high]")
        lo, hi = (_scalar(kind, v, f"{vpath}[{i}]", part) for i, v in enumerate(items))
        if lo > hi:
            lo, hi = hi, lo
        out["value"] = [lo, hi]
    elif op in ("contains", "starts_with"):
        text = _text(value, vpath)
        if not text:
            raise _malformed(vpath, "empty text")
        out["value"] = text
    else:
        out["value"] = _scalar(kind, value, vpath, part)
    return out


def validate_filters(raw: Any, columns: list[Column], path: str = "filters") -> list[dict]:
    """Validate a list of filters (the same grammar as a plan's) and return the normalised copy.

    Public so the pivot spec (``pycaret_server.pivot``) shares one filter grammar with Ask.
    """
    cols = {c.name: c for c in columns}
    return [
        _filter(f, f"{path}[{i}]", cols) for i, f in enumerate(_list(raw or [], path, MAX_FILTERS))
    ]


def _group(raw: Any, path: str, cols: dict[str, Column]) -> dict:
    g = _obj(raw, path, {"column", "part", "bins"}, {"column"})
    col = _col(g["column"], f"{path}.column", cols)
    part = _part(g.get("part"), col, f"{path}.part")
    out: dict[str, Any] = {"column": col.name}
    if part:
        out["part"] = part
    if g.get("bins") is not None:
        if col.kind != "numeric":
            raise PlanError(
                "type_mismatch",
                f"{path}.bins: only a numeric column has bins",
                path=path,
                expected="numeric",
            )
        bins = g["bins"]
        if isinstance(bins, bool) or not isinstance(bins, int):
            raise _malformed(f"{path}.bins", "must be a whole number")
        if not MIN_BINS <= bins <= MAX_BINS:
            raise PlanError(
                "too_large", f"{path}.bins: {MIN_BINS}..{MAX_BINS}", path=path, max=MAX_BINS
            )
        out["bins"] = bins
    return out


def group_label(g: dict) -> str:
    """The output column name of a group-by entry."""
    if g.get("part"):
        return f"{g['column']} ({g['part']})"
    if g.get("bins"):
        return f"{g['column']} (bins)"
    return g["column"]


def _metric_alias(name: str, slug: str, cols: dict[str, Column]) -> str:
    alias = " ".join(re.sub(r"[^A-Za-z0-9_ ]", " ", name).split())[:MAX_ALIAS].strip() or slug
    if alias[0].isdigit():
        alias = f"m {alias}"[:MAX_ALIAS]
    return f"{alias[: MAX_ALIAS - 7]} metric".strip() if alias in cols else alias


def _aggregation(
    raw: Any, path: str, cols: dict[str, Column], metrics: dict[str, str] | None = None
) -> dict:
    a = _obj(raw, path, {"fn", "column", "as", "metric"}, {"fn"})
    fn = a["fn"]
    if fn == "metric":
        slug = a.get("metric")
        if not isinstance(slug, str) or slug not in (metrics or {}):
            raise PlanError(
                "unknown_metric",
                f"{path}.metric: not an approved metric",
                metric=str(slug)[:48],
                path=f"{path}.metric",
            )
        if a.get("column") is not None:
            raise _malformed(f"{path}.column", "a metric takes no column")
        alias = a.get("as")
        if alias is None:
            alias = _metric_alias((metrics or {})[slug], slug, cols)
        elif not isinstance(alias, str) or not _ALIAS.fullmatch(alias):
            raise _malformed(f"{path}.as", f"a short name of letters, digits, spaces and _ (max {MAX_ALIAS})")
        return {"fn": "metric", "metric": slug, "as": alias.strip()}
    if "metric" in a:
        raise _malformed(f"{path}.metric", "only for fn metric")
    if not isinstance(fn, str) or fn not in FUNCTIONS:
        raise _malformed(f"{path}.fn", f"unknown function {str(fn)[:30]!r}")
    out: dict[str, Any] = {"fn": fn}
    column = a.get("column")
    if column is None:
        if fn != "count":
            raise _malformed(f"{path}.column", f"{fn} needs a column")
    else:
        col = _col(column, f"{path}.column", cols)
        if fn in ("sum", "mean", "median") and col.kind != "numeric":
            raise PlanError(
                "type_mismatch",
                f"{path}: {fn} needs a numeric column",
                path=path,
                expected="numeric",
                column=col.name,
            )
        if fn in ("min", "max") and col.kind not in ("numeric", "datetime"):
            raise PlanError(
                "type_mismatch",
                f"{path}: {fn} needs a number or date column",
                path=path,
                expected="numeric",
                column=col.name,
            )
        out["column"] = col.name
    alias = a.get("as")
    if alias is None:
        alias = fn if "column" not in out else f"{fn} of {out['column']}"
        alias = alias[:MAX_ALIAS].rstrip()
    elif not isinstance(alias, str) or not _ALIAS.fullmatch(alias):
        raise _malformed(f"{path}.as", f"a short name of letters, digits, spaces and _ (max {MAX_ALIAS})")
    out["as"] = alias.strip()
    return out


def validate_plan(raw: Any, columns: list[Column], metrics: dict[str, str] | None = None) -> dict:
    """Return the normalised plan, or raise :class:`PlanError`."""
    cols = {c.name: c for c in columns}
    top = _obj(raw, "plan", _TOP_KEYS)

    filters = [
        _filter(f, f"filters[{i}]", cols)
        for i, f in enumerate(_list(top.get("filters") or [], "filters", MAX_FILTERS))
    ]
    groups = [
        _group(g, f"group_by[{i}]", cols)
        for i, g in enumerate(_list(top.get("group_by") or [], "group_by", MAX_GROUP_BY))
    ]
    aggs = [
        _aggregation(a, f"aggregations[{i}]", cols, metrics)
        for i, a in enumerate(_list(top.get("aggregations") or [], "aggregations", MAX_AGGREGATIONS))
    ]
    select_raw = _list(top.get("select") or [], "select", MAX_SELECT)
    select = [_col(s, f"select[{i}]", cols).name for i, s in enumerate(select_raw)]
    if len(set(select)) != len(select):
        raise _malformed("select", "a column twice")

    if groups and not aggs:
        raise _malformed("aggregations", "group_by needs at least one aggregation")
    if aggs and select:
        raise _malformed("select", "use select or aggregations, not both")
    if not aggs and not select:
        raise _malformed("select", "choose columns to show or something to calculate")

    outputs = [group_label(g) for g in groups] + [a["as"] for a in aggs] if aggs else list(select)
    if len(set(outputs)) != len(outputs):
        raise _malformed("aggregations", "two output columns share a name")
    if aggs:
        clash = [a["as"] for a in aggs if a["as"] in cols]
        if clash:
            raise _malformed("aggregations", f"name {clash[0]!r} is a column of the data")

    sort = []
    for i, s in enumerate(_list(top.get("sort") or [], "sort", MAX_SORT)):
        s = _obj(s, f"sort[{i}]", {"by", "direction"}, {"by"})
        if not isinstance(s["by"], str) or s["by"] not in outputs:
            raise PlanError(
                "unknown_column",
                f"sort[{i}].by: not an output column",
                column=str(s["by"])[:60],
                path=f"sort[{i}].by",
            )
        direction = s.get("direction", "desc")
        if direction not in ("asc", "desc"):
            raise _malformed(f"sort[{i}].direction", "asc or desc")
        sort.append({"by": s["by"], "direction": direction})

    limit = top.get("limit", DEFAULT_LIMIT)
    if limit is None:
        limit = DEFAULT_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise _malformed("limit", "must be a whole number")
    if not 1 <= limit <= MAX_LIMIT:
        raise PlanError("too_large", f"limit: 1..{MAX_LIMIT}", path="limit", max=MAX_LIMIT)

    plan: dict[str, Any] = {"filters": filters, "sort": sort, "limit": limit}
    if aggs:
        plan["group_by"] = groups
        plan["aggregations"] = aggs
    else:
        plan["select"] = select
    chart = top.get("chart")
    if chart is not None:
        plan["chart"] = _chart(chart, outputs, plan, cols)
    return plan


def output_kinds(plan: dict, cols: dict[str, Column]) -> dict[str, str]:
    """Kind of every output column of a validated plan."""
    kinds: dict[str, str] = {}
    if "aggregations" in plan:
        for g in plan["group_by"]:
            if g.get("part") or g.get("bins"):
                kinds[group_label(g)] = "categorical"
            else:
                kinds[g["column"]] = cols[g["column"]].kind
        for a in plan["aggregations"]:
            if a["fn"] in ("count", "nunique", "sum", "mean", "median", "metric"):
                kinds[a["as"]] = "numeric"
            else:
                kinds[a["as"]] = cols[a["column"]].kind
    else:
        for name in plan["select"]:
            kinds[name] = cols[name].kind
    return kinds


def _chart(raw: Any, outputs: list[str], plan: dict, cols: dict[str, Column]) -> dict:
    c = _obj(raw, "chart", {"type", "x", "y"}, {"type"})
    ctype = c["type"]
    if not isinstance(ctype, str) or ctype not in CHART_TYPES:
        raise _malformed("chart.type", f"one of {', '.join(CHART_TYPES)}")
    kinds = output_kinds(plan, cols)
    out: dict[str, Any] = {"type": ctype}
    for axis in ("x", "y"):
        value = c.get(axis)
        if value is None:
            continue
        if not isinstance(value, str) or value not in outputs:
            raise PlanError(
                "bad_chart", f"chart.{axis}: not an output column", reason="axis_unknown", axis=axis
            )
        out[axis] = value
    numeric = [n for n in outputs if kinds[n] == "numeric"]

    def need_numeric(axis: str) -> None:
        if out.get(axis) is None or kinds[out[axis]] != "numeric":
            raise PlanError(
                "bad_chart",
                f"chart.{axis} must be a numeric output",
                reason=f"{axis}_numeric",
                axis=axis,
            )

    if ctype in ("bar", "line"):
        out.setdefault("x", outputs[0])
        out.setdefault("y", next((n for n in numeric if n != out["x"]), None))
        need_numeric("y")
    elif ctype == "scatter":
        out.setdefault("x", numeric[0] if numeric else None)
        out.setdefault("y", next((n for n in numeric if n != out["x"]), None))
        need_numeric("x")
        need_numeric("y")
    elif ctype == "histogram":
        out.setdefault("x", numeric[0] if numeric else None)
        out.pop("y", None)
        need_numeric("x")
    else:  # box
        out.setdefault("y", numeric[0] if numeric else None)
        need_numeric("y")
    return out


# --------------------------------------------------------------- plain words

_FN_WORD = {
    "count": "number of",
    "sum": "total of",
    "mean": "average of",
    "median": "median of",
    "min": "lowest",
    "max": "highest",
    "nunique": "distinct values of",
}


def describe_plan(plan: dict) -> list[str]:
    """The plan as short English steps (for the prompt and logs; the UI words its own)."""
    steps: list[str] = []
    for f in plan.get("filters", []):
        target = f"{f['part']} of {f['column']}" if f.get("part") else f["column"]
        steps.append(f"keep rows where {target} {f['op']} {f.get('value', '')}".rstrip())
    if "aggregations" in plan:
        for a in plan["aggregations"]:
            if a["fn"] == "metric":
                steps.append(f"approved metric {a['metric']}")
            else:
                steps.append(f"{_FN_WORD[a['fn']]} {a.get('column') or 'rows'}")
        if plan["group_by"]:
            steps.append("by " + ", ".join(group_label(g) for g in plan["group_by"]))
    else:
        steps.append("show " + ", ".join(plan["select"]))
    for s in plan.get("sort", []):
        steps.append(f"sort by {s['by']} {s['direction']}")
    steps.append(f"first {plan['limit']} rows")
    return steps
