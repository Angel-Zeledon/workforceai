"""Calculated fields of a dashboard: a formula over the columns of a panel's result, row by row.

The grammar is the one of semantic measures (``semantic.formula``: numbers, ``+ - * /``, ``abs round
coalesce min max safe_div``); the time helpers are refused because a panel result has no calendar.
A name in a formula is a *column slug*: the column name in lower case with every run of other
characters turned into ``_`` (``Net sales`` is ``net_sales``). Nothing is evaluated as code, a
division by zero is an empty cell, and a formula that names a column the panel does not have fails
that panel only (``dashboard_calc_unknown_column``).
"""

from __future__ import annotations

import math
import re
from typing import Any

from pycaret_server.semantic import formula as fm

MAX_CHARS = fm.MAX_CHARS
_SLUG = re.compile(r"[^a-z0-9]+")


class CalcError(ValueError):
    """The formula is refused (``check``) or cannot run on this panel (``run``)."""

    def __init__(self, message: str, kind: str = "formula", **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def slug(name: str) -> str:
    s = _SLUG.sub("_", str(name).lower()).strip("_")
    return s if s[:1].isalpha() else f"c_{s}"


def check(text: str) -> tuple:
    """The parsed tree, or :class:`CalcError` (syntax, unknown function, a time helper)."""
    try:
        tree = fm.parse(text)
    except fm.MeasureFormulaError as exc:
        raise CalcError(str(exc)) from None
    if fm.uses_time(tree):
        raise CalcError("time functions are not available in a dashboard calculation")
    return tree


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _eval(node: tuple, env: dict[str, float | None]) -> float | None:
    k = node[0]
    if k == "num":
        return float(node[1])
    if k == "ref":
        return env[node[1]]
    if k == "neg":
        v = _eval(node[1], env)
        return None if v is None else -v
    if k == "bin":
        a, b = _eval(node[2], env), _eval(node[3], env)
        if a is None or b is None:
            return None
        op = node[1]
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        return a / b if b != 0 else None
    name, args = node[1], [_eval(a, env) for a in node[2]]
    if name == "coalesce":
        return args[0] if args[0] is not None else args[1]
    if any(a is None for a in args):
        return None
    if name == "abs":
        return abs(args[0])  # type: ignore[arg-type]
    if name == "round":
        return float(round(args[0], int(args[1]) if len(args) > 1 else 0))  # type: ignore[arg-type]
    if name == "min":
        return min(args)  # type: ignore[type-var]
    if name == "max":
        return max(args)  # type: ignore[type-var]
    return args[0] / args[1] if args[1] else None  # type: ignore[operator]  # safe_div


def add_columns(
    calcs: list[dict[str, Any]], columns: list[str], kinds: dict[str, str], rows: list[list[Any]]
) -> tuple[list[str], dict[str, str], list[list[Any]], list[dict[str, Any]]]:
    """Append one numeric column per calculation; returns the new columns, kinds, rows and column facts."""
    by_slug = {slug(c): i for i, c in enumerate(columns) if kinds.get(c) == "numeric"}
    out_cols, out_kinds, out_rows = list(columns), dict(kinds), [list(r) for r in rows]
    facts: list[dict[str, Any]] = []
    for c in calcs:
        tree = check(c["formula"])
        refs = fm.refs_of(tree)
        missing = [r for r in refs if r not in by_slug]
        if missing:
            raise CalcError("unknown column", kind="unknown_column", calc=c["id"], column=missing[0][:60])
        name = c["label"]
        while name in out_cols:
            name += " *"
        decimals = c.get("decimals", 2)
        for r in out_rows:
            env = {ref: _num(r[by_slug[ref]]) for ref in refs}
            v = _eval(tree, env)
            r.append(None if v is None else (int(round(v)) if decimals == 0 else round(v, decimals)))
        out_cols.append(name)
        out_kinds[name] = "numeric"
        facts.append({"id": c["id"], "column": name, "unit": c.get("unit")})
    return out_cols, out_kinds, out_rows, facts
