"""Safe expressions and ``{{ }}`` templates for pipeline definitions.

An expression is a small subset of Python parsed with ``ast`` and walked by a
whitelist: literals, names, attribute / subscript access, comparisons,
boolean and arithmetic operators and a handful of pure functions. Nothing is
ever passed to ``eval``; an attribute that starts with an underscore, a call to
anything outside :data:`FUNCTIONS`, a comprehension or a lambda is refused when
the definition is validated, before any run exists.

Names an expression may use: ``params``, ``steps`` (``steps.<id>.output.<key>``,
``steps.<id>.status``), ``item`` / ``index`` (inside a ``foreach`` step) and
``run`` (``run.id``). Missing keys read as ``None`` so ``when`` conditions on an
optional output do not crash.
"""

from __future__ import annotations

import ast
import json
import math
import operator
import re
from collections.abc import Callable
from typing import Any

MAX_EXPR_CHARS = 500
MAX_NODES = 120
MAX_STRING_CHARS = 20_000
#: Pure helpers an expression may call.
FUNCTIONS: dict[str, Callable[..., Any]] = {
    "len": len,
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
}
ROOT_NAMES = frozenset({"params", "steps", "item", "index", "run"})
_CONSTANT_NAMES = {"true": True, "false": False, "null": None, "none": None}

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_CMP = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}
_TEMPLATE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)


class ExpressionError(ValueError):
    """A definition error (bad syntax, forbidden construct) or a failed evaluation."""

    def __init__(self, message: str, *, code: str = "pipeline_bad_expression") -> None:
        super().__init__(message)
        self.code = code


def _check(node: ast.AST, count: list[int]) -> None:
    count[0] += 1
    if count[0] > MAX_NODES:
        raise ExpressionError("expression is too long")
    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ExpressionError(f"name {node.id!r} is not allowed")
        if (
            node.id not in ROOT_NAMES
            and node.id.lower() not in _CONSTANT_NAMES
            and node.id not in FUNCTIONS
        ):
            raise ExpressionError(f"unknown name {node.id!r}")
    elif isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise ExpressionError(f"attribute {node.attr!r} is not allowed")
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise ExpressionError("only len, abs, min, max, round, int, float, str, bool can be called")
        if node.keywords:
            raise ExpressionError("keyword arguments are not allowed")
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, (bytes, complex)) or node.value is Ellipsis:
            raise ExpressionError("this literal is not allowed")
        if isinstance(node.value, str) and len(node.value) > MAX_STRING_CHARS:
            raise ExpressionError("string literal is too long")
    elif isinstance(
        node,
        (
            ast.Expression,
            ast.BoolOp,
            ast.BinOp,
            ast.UnaryOp,
            ast.Compare,
            ast.Subscript,
            ast.List,
            ast.Tuple,
            ast.Dict,
            ast.IfExp,
            ast.Load,
            ast.And,
            ast.Or,
            ast.Not,
            ast.USub,
            ast.UAdd,
            *_BIN,
            *_CMP,
        ),
    ):
        pass
    else:
        raise ExpressionError(f"{type(node).__name__} is not allowed in an expression")
    for child in ast.iter_child_nodes(node):
        _check(child, count)


def parse(expr: str) -> ast.Expression:
    """Parse and vet ``expr``; raises :class:`ExpressionError` when not allowed."""
    text = (expr or "").strip()
    if not text:
        raise ExpressionError("empty expression")
    if len(text) > MAX_EXPR_CHARS:
        raise ExpressionError("expression is too long")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"syntax error: {exc.msg}") from None
    _check(tree, [0])
    return tree


def step_references(expr: str) -> set[str]:
    """Ids of the steps ``steps.<id>`` / ``steps['<id>']`` read by ``expr``."""
    found: set[str] = set()
    for node in ast.walk(parse(expr)):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "steps"
        ):
            found.add(node.attr)
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "steps"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            found.add(node.slice.value)
    return found


def uses_name(expr: str, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(parse(expr)))


def _get(obj: Any, key: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    if isinstance(obj, (list, tuple)):
        if isinstance(key, int) and -len(obj) <= key < len(obj):
            return obj[key]
        return None
    return None


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:  # noqa: C901, PLR0911, PLR0912
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        low = node.id.lower()
        if low in _CONSTANT_NAMES and node.id not in env:
            return _CONSTANT_NAMES[low]
        if node.id in FUNCTIONS:
            return FUNCTIONS[node.id]
        return env.get(node.id)
    if isinstance(node, ast.Attribute):
        return _get(_eval(node.value, env), node.attr)
    if isinstance(node, ast.Subscript):
        return _get(_eval(node.value, env), _eval(node.slice, env))
    if isinstance(node, ast.List):
        return [_eval(e, env) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return [_eval(e, env) for e in node.elts]
    if isinstance(node, ast.Dict):
        return {_eval(k, env): _eval(v, env) for k, v in zip(node.keys, node.values, strict=True) if k}
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            value: Any = True
            for v in node.values:
                value = _eval(v, env)
                if not value:
                    return value
            return value
        value = False
        for v in node.values:
            value = _eval(v, env)
            if value:
                return value
        return value
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env)
        if isinstance(node.op, ast.Not):
            return not v
        if v is None:
            return None
        return -v if isinstance(node.op, ast.USub) else +v
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, env), _eval(node.right, env)
        try:
            if isinstance(node.op, ast.Add) and isinstance(left, list) and isinstance(right, list):
                return left + right
            if left is None or right is None:
                return None
            return _BIN[type(node.op)](left, right)
        except ZeroDivisionError:
            return None
        except TypeError as exc:
            raise ExpressionError(f"cannot compute: {exc}", code="pipeline_bad_expression") from None
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators, strict=True):
            right = _eval(comp, env)
            try:
                if isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) and (
                    left is None or right is None
                ):
                    return False
                if isinstance(op, (ast.In, ast.NotIn)) and right is None:
                    ok = isinstance(op, ast.NotIn)
                else:
                    ok = _CMP[type(op)](left, right)
            except TypeError:
                return False
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval(node.body if _eval(node.test, env) else node.orelse, env)
    if isinstance(node, ast.Call):
        fn = _eval(node.func, env)
        args = [_eval(a, env) for a in node.args]
        try:
            return fn(*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ExpressionError(f"cannot compute: {exc}") from None
    raise ExpressionError(f"{type(node).__name__} is not allowed in an expression")


def evaluate(expr: str, env: dict[str, Any]) -> Any:
    """Value of ``expr`` over ``env`` (a failed computation raises :class:`ExpressionError`)."""
    out = _eval(parse(expr), env)
    if isinstance(out, float) and not math.isfinite(out):
        return None
    return out


def truthy(value: Any) -> bool:
    return bool(value)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def template_expressions(value: Any) -> list[str]:
    """Every ``{{ expr }}`` found anywhere inside ``value`` (strings, lists, dicts)."""
    out: list[str] = []
    if isinstance(value, str):
        out.extend(m.group(1).strip() for m in _TEMPLATE.finditer(value))
    elif isinstance(value, list):
        for v in value:
            out.extend(template_expressions(v))
    elif isinstance(value, dict):
        for v in value.values():
            out.extend(template_expressions(v))
    return out


def render(value: Any, env: dict[str, Any]) -> Any:
    """Resolve ``{{ }}`` inside ``value``; a string that is one template keeps its type."""
    if isinstance(value, str):
        whole = _TEMPLATE.fullmatch(value.strip())
        if whole and value.strip().count("{{") == 1:
            return evaluate(whole.group(1), env)
        if "{{" not in value:
            return value
        return _TEMPLATE.sub(lambda m: _as_text(evaluate(m.group(1), env)), value)
    if isinstance(value, list):
        return [render(v, env) for v in value]
    if isinstance(value, dict):
        return {k: render(v, env) for k, v in value.items()}
    return value
