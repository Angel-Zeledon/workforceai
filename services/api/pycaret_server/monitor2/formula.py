"""Custom monitoring metrics: a small, safe formula language over one window of logged rows.

Parsed with :mod:`ast` and evaluated by walking an allow-list of node types (never ``eval``).

- Outside an aggregate, a name is a window metric (``accuracy``, ``prediction_psi``...).
- Aggregates read the window's rows: ``count()``, ``mean(x)``, ``sum(x)``, ``min(x)``,
  ``max(x)``, ``median(x)``, ``std(x)``, ``quantile(x, q)``, ``rate(condition)``,
  ``missing(column)``. Inside them a name is a row column: any model input, ``prediction``,
  ``score`` (probability of the positive class) or ``label`` (the real answer; rows without
  one are left out of aggregates that use it).
- ``+ - * / %``, comparisons, ``and or not``, numbers, text, ``True False None``.

A value that cannot be computed (no rows, division by zero, a missing metric) is ``None``.
"""

from __future__ import annotations

import ast
import math
import statistics
from typing import Any

MAX_LENGTH = 300
MAX_NODES = 120
AGGREGATES = {"count", "mean", "sum", "min", "max", "median", "std", "quantile", "rate", "missing"}
_BIN = {ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod}
_CMP = {ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE}
_ALLOWED = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Call, ast.Name,
    ast.Constant, ast.Load, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd,
    *_BIN, *_CMP,
)  # fmt: skip


class FormulaError(ValueError):
    """A formula that cannot be used; ``code`` is the API error code."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


def parse(formula: Any) -> ast.Expression:
    """Parse and check a formula; raise :class:`FormulaError` when it is not allowed."""
    if not isinstance(formula, str) or not formula.strip():
        raise FormulaError("monitor_formula_empty", "the formula is empty")
    if len(formula) > MAX_LENGTH:
        raise FormulaError("monitor_formula_too_long", "the formula is too long", max=MAX_LENGTH)
    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(
            "monitor_formula_syntax", "the formula is not valid", offset=exc.offset or 0
        ) from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise FormulaError("monitor_formula_too_long", "the formula is too long", max=MAX_LENGTH)
    for node in nodes:
        if not isinstance(node, _ALLOWED):
            raise FormulaError(
                "monitor_formula_not_allowed",
                f"{type(node).__name__} is not allowed in a formula",
                element=type(node).__name__,
            )
        if isinstance(node, ast.Constant) and not isinstance(
            node.value, (int, float, str, bool, type(None))
        ):
            raise FormulaError(
                "monitor_formula_not_allowed", "this value is not allowed", element="constant"
            )
        if isinstance(node, ast.Call):
            if (
                not isinstance(node.func, ast.Name)
                or node.func.id not in AGGREGATES
                or node.keywords
            ):
                name = node.func.id if isinstance(node.func, ast.Name) else "call"
                raise FormulaError(
                    "monitor_formula_unknown_function", f"unknown function {name}", name=name
                )
            _check_arity(node)
    _check_nesting(tree.body, inside=False)
    return tree


def _check_arity(node: ast.Call) -> None:
    name = node.func.id  # type: ignore[attr-defined]
    want = {"count": (0, 0), "quantile": (2, 2)}.get(name, (1, 1))
    if not want[0] <= len(node.args) <= want[1]:
        raise FormulaError(
            "monitor_formula_arguments", f"{name} takes {want[0]} argument(s)", name=name, n=want[0]
        )
    if name == "quantile":
        q = node.args[1]
        if not (
            isinstance(q, ast.Constant) and isinstance(q.value, (int, float)) and 0 <= q.value <= 1
        ):
            raise FormulaError(
                "monitor_formula_arguments",
                "quantile takes a column and a number from 0 to 1",
                name=name,
                n=2,
            )
    if name == "missing" and not isinstance(node.args[0], ast.Name):
        raise FormulaError(
            "monitor_formula_arguments", "missing takes a column name", name=name, n=1
        )


def _check_nesting(node: ast.AST, *, inside: bool) -> None:
    if isinstance(node, ast.Call):
        if inside:
            raise FormulaError(
                "monitor_formula_nested", "an aggregate cannot be inside another one"
            )
        for a in node.args:
            _check_nesting(a, inside=True)
        return
    for child in ast.iter_child_nodes(node):
        _check_nesting(child, inside=inside)


def names(tree: ast.Expression) -> tuple[set[str], set[str]]:
    """(window metric names used outside aggregates, row columns used inside aggregates)."""
    metrics: set[str] = set()
    columns: set[str] = set()

    def walk(node: ast.AST, inside: bool) -> None:
        if isinstance(node, ast.Call):
            for a in node.args:
                walk(a, True)
            return
        if isinstance(node, ast.Name):
            (columns if inside else metrics).add(node.id)
        for child in ast.iter_child_nodes(node):
            walk(child, inside)

    walk(tree.body, False)
    return metrics, columns


def uses_labels(tree: ast.Expression, perf_metrics: set[str]) -> bool:
    metrics, columns = names(tree)
    return "label" in columns or bool(metrics & perf_metrics)


# ───────────────────────────────────────────────────────────── evaluation


class _Undefined(Exception):
    pass


def _num(v: Any) -> float:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    raise _Undefined


def _arith(op: ast.operator, a: Any, b: Any) -> Any:
    a, b = _num(a), _num(b)
    if isinstance(op, ast.Add):
        return a + b
    if isinstance(op, ast.Sub):
        return a - b
    if isinstance(op, ast.Mult):
        return a * b
    if b == 0:
        raise _Undefined
    return a / b if isinstance(op, ast.Div) else a % b


def _compare(op: ast.cmpop, a: Any, b: Any) -> bool:
    if isinstance(op, ast.Eq):
        return _eq(a, b)
    if isinstance(op, ast.NotEq):
        return not _eq(a, b)
    try:
        x, y = _num(a), _num(b)
    except _Undefined:
        x, y = str(a), str(b)  # type: ignore[assignment]
    if isinstance(op, ast.Lt):
        return x < y
    if isinstance(op, ast.LtE):
        return x <= y
    if isinstance(op, ast.Gt):
        return x > y
    return x >= y


def _eq(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return _num(a) == _num(b)
    except _Undefined:
        return str(a) == str(b)


def _eval(node: ast.AST, env: dict[str, Any], rows: list[dict[str, Any]] | None) -> Any:
    if isinstance(node, ast.Expression):
        return _eval(node.body, env, rows)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            v = env[node.id]
            if v is _MISSING_ROW_VALUE:
                raise _Undefined
            return v
        if node.id in ("True", "False", "None"):
            return {"True": True, "False": False, "None": None}[node.id]
        raise _Undefined
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env, rows)
        if isinstance(node.op, ast.Not):
            return not bool(v)
        return -_num(v) if isinstance(node.op, ast.USub) else _num(v)
    if isinstance(node, ast.BinOp):
        return _arith(node.op, _eval(node.left, env, rows), _eval(node.right, env, rows))
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(bool(_eval(v, env, rows)) for v in node.values)
        return any(bool(_eval(v, env, rows)) for v in node.values)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env, rows)
        for op, comp in zip(node.ops, node.comparators, strict=True):
            right = _eval(comp, env, rows)
            if not _compare(op, left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        return _aggregate(node, rows or [])
    raise _Undefined


_MISSING_ROW_VALUE = object()


def _row_values(expr: ast.AST, rows: list[dict[str, Any]]) -> list[Any]:
    out = []
    for r in rows:
        try:
            out.append(_eval(expr, r, None))
        except _Undefined:
            continue
    return out


def _aggregate(node: ast.Call, rows: list[dict[str, Any]]) -> Any:
    name = node.func.id  # type: ignore[attr-defined]
    if name == "count":
        return float(len(rows))
    if name == "missing":
        col = node.args[0].id  # type: ignore[attr-defined]
        if not rows:
            raise _Undefined
        return sum(1 for r in rows if r.get(col) is None or r.get(col) is _MISSING_ROW_VALUE) / len(
            rows
        )
    vals = _row_values(node.args[0], rows)
    if name == "rate":
        if not vals:
            raise _Undefined
        return sum(1 for v in vals if bool(v)) / len(vals)
    nums = []
    for v in vals:
        try:
            nums.append(_num(v))
        except _Undefined:
            continue
    if not nums:
        raise _Undefined
    if name == "mean":
        return sum(nums) / len(nums)
    if name == "sum":
        return sum(nums)
    if name == "min":
        return min(nums)
    if name == "max":
        return max(nums)
    if name == "median":
        return statistics.median(nums)
    if name == "std":
        return statistics.pstdev(nums) if len(nums) > 1 else 0.0
    q = float(node.args[1].value)  # type: ignore[attr-defined]
    s = sorted(nums)
    pos = q * (len(s) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def evaluate(
    tree: ast.Expression, metrics: dict[str, Any], rows: list[dict[str, Any]]
) -> float | None:
    """Value of a parsed formula for one window; ``None`` when it cannot be computed."""
    env = {k: v for k, v in metrics.items() if v is not None}
    try:
        v = _eval(tree, env, rows)
    except (_Undefined, OverflowError, ValueError, TypeError):
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return round(float(v), 6)
    return None


def row_env(row: dict[str, Any]) -> dict[str, Any]:
    """Row values with the label marked missing when absent (aggregates then skip the row)."""
    out = dict(row)
    if out.get("label") is None:
        out["label"] = _MISSING_ROW_VALUE
    return out
