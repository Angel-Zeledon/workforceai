"""Model metrics written as a safe expression over a model's answers.

An expression is parsed with :mod:`ast` and evaluated by walking an allow-list of
node types over NumPy arrays. Nothing is ever passed to ``eval``/``exec`` and no
attribute, subscript, import or comprehension is accepted, so it is safe to run on
the API server.

Names (arrays of equal length)
    ``y_true``   the real answer (regression: number; classification: 0/1 for the
                 positive class of a yes/no model, else the class number)
    ``y_pred``   the model's answer, same encoding
    ``y_score``  probability of the positive class (regression: same as ``y_pred``)
Functions
    ``mean sum min max median std count`` (of an array), ``abs sqrt log exp``,
    ``clip(x, lo, hi)``, ``where(cond, a, b)``, ``tp() fp() fn() tn()`` (counts of a
    yes/no model), ``n()`` (rows).
Operators
    ``+ - * / %``, comparisons, ``and or not``, numbers and ``True False``.

The result must be one finite number; anything else gives ``None``.
"""

from __future__ import annotations

import ast
import math
from typing import Any

import numpy as np

MAX_LENGTH = 300
MAX_NODES = 120
NAMES = ("y_true", "y_pred", "y_score")
REDUCERS = {"mean", "sum", "min", "max", "median", "std", "count"}
ELEMENTWISE = {"abs", "sqrt", "log", "exp"}
COUNTS = {"tp", "fp", "fn", "tn", "n"}
FUNCTIONS = REDUCERS | ELEMENTWISE | COUNTS | {"clip", "where"}
_ARITY = {"clip": (3, 3), "where": (3, 3), **{f: (1, 1) for f in REDUCERS | ELEMENTWISE}, **{f: (0, 0) for f in COUNTS}}
_BIN = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)
_CMP = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_ALLOWED = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Call, ast.Name,
    ast.Constant, ast.Load, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, *_BIN, *_CMP,
)  # fmt: skip


class MetricExprError(ValueError):
    """An expression that cannot be used; ``code`` is the API error code."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


def parse(expression: Any) -> ast.Expression:
    """Parse and check an expression; raise :class:`MetricExprError` when it is not allowed."""
    if not isinstance(expression, str) or not expression.strip():
        raise MetricExprError("model_metric_expression_empty", "the expression is empty")
    if len(expression) > MAX_LENGTH:
        raise MetricExprError("model_metric_expression_too_long", "the expression is too long", max=MAX_LENGTH)
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise MetricExprError("model_metric_expression_syntax", "the expression is not valid", offset=exc.offset or 0) from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise MetricExprError("model_metric_expression_too_long", "the expression is too long", max=MAX_LENGTH)
    for node in nodes:
        if not isinstance(node, _ALLOWED):
            raise MetricExprError(
                "model_metric_expression_not_allowed", f"{type(node).__name__} is not allowed", element=type(node).__name__
            )
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, bool)):
            raise MetricExprError("model_metric_expression_not_allowed", "only numbers are allowed", element="constant")
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            raise MetricExprError("model_metric_expression_not_allowed", "assignment is not allowed", element="Name")
        if isinstance(node, ast.Name) and node.id not in NAMES and node.id not in {"True", "False"}:
            # function names are Name nodes under Call.func: checked below
            pass
    for node in nodes:
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise MetricExprError("model_metric_expression_unknown_function", "unknown function", name="call")
            fname = node.func.id
            if fname not in FUNCTIONS:
                raise MetricExprError("model_metric_expression_unknown_function", f"unknown function {fname}", name=fname)
            lo, hi = _ARITY[fname]
            if not lo <= len(node.args) <= hi:
                raise MetricExprError(
                    "model_metric_expression_arguments", f"{fname} takes {lo} argument(s)", name=fname, n=lo
                )
    func_names = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
    for node in nodes:
        if isinstance(node, ast.Name) and id(node) not in func_names and node.id not in NAMES:
            raise MetricExprError("model_metric_expression_unknown_name", f"unknown name {node.id}", name=node.id)
    return tree


def uses_scores(tree: ast.Expression) -> bool:
    return any(isinstance(n, ast.Name) and n.id == "y_score" for n in ast.walk(tree))


def evaluate(tree: ast.Expression, y_true: Any, y_pred: Any, y_score: Any = None) -> float | None:
    """The metric on these answers, or ``None`` when it cannot be computed (no rows, 0/0, not one number)."""
    t = np.asarray(y_true, dtype=float).ravel()
    p = np.asarray(y_pred, dtype=float).ravel()
    s = p if y_score is None else np.asarray(y_score, dtype=float).ravel()
    if len(t) == 0 or len(t) != len(p) or len(t) != len(s):
        return None
    env = {"y_true": t, "y_pred": p, "y_score": s}
    try:
        with np.errstate(all="ignore"):
            out = _eval(tree.body, env)
        arr = np.asarray(out)
        if arr.size != 1:
            return None
        value = float(arr.reshape(-1)[0])
    except (_Undefined, ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def make_score_func(expression: str, *, probabilities: bool = False):
    """A ``(y_true, y_pred) -> float`` callable for the engine's ``add_metric``.

    With ``probabilities`` the second argument is the model's score (``predict_proba`` of the
    positive class is taken when a matrix arrives) and ``y_pred`` is that score cut at 0.5.
    """
    tree = parse(expression)

    def score(y_true: Any, y_pred: Any, **_kw: Any) -> float:
        arr = np.asarray(y_pred, dtype=float)
        if probabilities:
            sc = arr[:, -1] if arr.ndim == 2 else arr
            pred = (sc >= 0.5).astype(float)
        else:
            sc, pred = None, arr
        v = evaluate(tree, _numeric(y_true), pred, sc)
        return float("nan") if v is None else v

    return score


def _numeric(y: Any) -> np.ndarray:
    a = np.asarray(y)
    if a.dtype.kind in "OUS":
        try:
            return a.astype(float)
        except (TypeError, ValueError):
            return np.unique(a, return_inverse=True)[1].astype(float)
    return a.astype(float)


class _Undefined(Exception):
    pass


def _counts(env: dict[str, Any], name: str) -> float:
    t, p = env["y_true"] == 1, env["y_pred"] == 1
    return float(
        {"tp": (t & p).sum(), "fp": (~t & p).sum(), "fn": (t & ~p).sum(), "tn": (~t & ~p).sum(), "n": len(t)}[name]
    )


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise _Undefined
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, env)
        if isinstance(node.op, ast.Not):
            return ~np.asarray(v).astype(bool)
        return -v if isinstance(node.op, ast.USub) else +v
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, env), _eval(node.right, env)
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if isinstance(node.op, ast.Div):
            return np.divide(a, b)
        return np.mod(a, b)
    if isinstance(node, ast.BoolOp):
        vals = [np.asarray(_eval(v, env)).astype(bool) for v in node.values]
        out = vals[0]
        for v in vals[1:]:
            out = (out & v) if isinstance(node.op, ast.And) else (out | v)
        return out
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        out: Any = True
        for op, comp in zip(node.ops, node.comparators, strict=True):
            right = _eval(comp, env)
            r = {
                ast.Eq: np.equal, ast.NotEq: np.not_equal, ast.Lt: np.less,
                ast.LtE: np.less_equal, ast.Gt: np.greater, ast.GtE: np.greater_equal,
            }[type(op)](left, right)  # fmt: skip
            out = np.logical_and(out, r)
            left = right
        return out
    if isinstance(node, ast.Call):
        name = node.func.id  # type: ignore[attr-defined]
        if name in COUNTS:
            return _counts(env, name)
        args = [_eval(a, env) for a in node.args]
        if name in REDUCERS:
            a = np.asarray(args[0], dtype=float)
            if name == "count":
                return float(np.asarray(args[0]).astype(bool).sum())
            if a.size == 0:
                raise _Undefined
            return float({"mean": np.mean, "sum": np.sum, "min": np.min, "max": np.max, "median": np.median, "std": np.std}[name](a))
        if name == "clip":
            return np.clip(args[0], args[1], args[2])
        if name == "where":
            return np.where(np.asarray(args[0]).astype(bool), args[1], args[2])
        return {"abs": np.abs, "sqrt": np.sqrt, "log": np.log, "exp": lambda x: np.exp(np.minimum(x, 700.0))}[name](args[0])
    raise _Undefined
