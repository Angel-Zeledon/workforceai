"""A small, safe expression language for computed columns.

Text goes through a hand-written tokenizer and a precedence parser into an AST
of plain dataclasses; the AST is evaluated with pandas. Nothing here uses
``eval``/``exec``/``compile``/``getattr`` on user text: the only things an
expression can reach are column values, literals, the operators below and the
functions in :data:`FUNCTIONS`. ``.`` is not a token (no attribute access),
names starting with ``__`` are refused, an unknown function is an error.

Caps: length, node count, nesting depth, exponent size, and a deadline checked
on every node during evaluation. Arithmetic is done in float64 so integers
never wrap or grow without bound.

Grammar (lowest to highest precedence)::

    or  <  and  <  not  <  comparison  <  + -  <  * / %  <  unary -  <  ^

``[column name]`` refers to a column whose name is not a plain word.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.dataprep.errors import DataPrepError, Deadline

MAX_LENGTH = 1000
MAX_NODES = 300
MAX_DEPTH = 40
MAX_EXPONENT = 64
MAX_STRING = 500
# Text growth: one formula may make a cell at most this many times longer (static
# bound), a literal added by concat/replace is at most MAX_TEXT_LITERAL long, and
# no result cell may pass MAX_CELL_CHARS.
MAX_GROWTH = 64
MAX_TEXT_LITERAL = 64
MAX_CELL_CHARS = 100_000

# ---------------------------------------------------------------- tokenizer

_NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPS = ("==", "!=", "<>", "<=", ">=", "**", "+", "-", "*", "/", "%", "^", "<", ">", "(", ")", ",")
KEYWORDS = {"and", "or", "not", "true", "false", "null"}


@dataclass(frozen=True)
class Token:
    kind: str  # num | str | ident | col | op | end
    value: Any
    pos: int


def _syntax(reason: str, pos: int) -> DataPrepError:
    return DataPrepError(
        "dataprep_expr_syntax",
        "The formula is not valid: {reason} (position {position}).",
        reason=reason,
        position=pos,
    )


_DIGITS = frozenset("0123456789")


def tokenize(text: str) -> list[Token]:
    if not isinstance(text, str) or not text.strip():
        raise _syntax("it is empty", 0)
    if len(text) > MAX_LENGTH:
        raise DataPrepError(
            "dataprep_expr_too_complex",
            "The formula is too long or too complex (limit {cap}).",
            cap=MAX_LENGTH,
        )
    out: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c in _DIGITS or (c == "." and i + 1 < n and text[i + 1] in _DIGITS):
            m = _NUMBER.match(text, i)
            if m is None:
                raise _syntax("bad number", i)
            try:
                value = float(m.group())
            except ValueError as exc:  # pragma: no cover - regex guarantees a float
                raise _syntax("bad number", i) from exc
            if not math.isfinite(value):
                raise _syntax("the number is too large", i)
            out.append(Token("num", value, i))
            i = m.end()
            continue
        if c in "'\"":
            j, buf = i + 1, []
            while j < n and text[j] != c:
                if text[j] == "\\" and j + 1 < n:
                    esc = text[j + 1]
                    buf.append({"n": "\n", "t": "\t"}.get(esc, esc))
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            if j >= n:
                raise _syntax("a text value is not closed", i)
            s = "".join(buf)
            if len(s) > MAX_STRING:
                raise DataPrepError(
                    "dataprep_expr_too_complex",
                    "The formula is too long or too complex (limit {cap}).",
                    cap=MAX_STRING,
                )
            out.append(Token("str", s, i))
            i = j + 1
            continue
        if c == "[":
            j = text.find("]", i + 1)
            if j < 0 or j == i + 1:
                raise _syntax("a column name in [ ] is not closed or is empty", i)
            out.append(Token("col", text[i + 1 : j].strip(), i))
            i = j + 1
            continue
        m = _IDENT.match(text, i)
        if m:
            out.append(Token("ident", m.group(), i))
            i = m.end()
            continue
        op = next((o for o in _OPS if text.startswith(o, i)), None)
        if op:
            out.append(Token("op", "^" if op == "**" else op, i))
            i += len(op)
            continue
        if c == ".":
            raise DataPrepError(
                "dataprep_expr_forbidden",
                "Formulas cannot use attributes or methods (the '.' sign).",
                position=i,
            )
        raise _syntax(f"unexpected character {c!r}", i)
    out.append(Token("end", None, n))
    return out


# --------------------------------------------------------------------- AST


@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Str:
    value: str


@dataclass(frozen=True)
class Bool:
    value: bool


@dataclass(frozen=True)
class Null:
    pass


@dataclass(frozen=True)
class Col:
    name: str


@dataclass(frozen=True)
class Unary:
    op: str
    x: Any


@dataclass(frozen=True)
class Binary:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple


# (min_args, max_args or None)
FUNCTIONS: dict[str, tuple[int, int | None]] = {
    "if": (3, 3),
    "coalesce": (2, 8),
    "isnull": (1, 1),
    "notnull": (1, 1),
    "isin": (2, 20),
    "abs": (1, 1),
    "round": (1, 2),
    "floor": (1, 1),
    "ceil": (1, 1),
    "sqrt": (1, 1),
    "log": (1, 1),
    "least": (2, 2),
    "greatest": (2, 2),
    "year": (1, 1),
    "month": (1, 1),
    "day": (1, 1),
    "dayofweek": (1, 1),
    "dayofyear": (1, 1),
    "quarter": (1, 1),
    "hour": (1, 1),
    "days_between": (2, 2),
    "lower": (1, 1),
    "upper": (1, 1),
    "trim": (1, 1),
    "len": (1, 1),
    "contains": (2, 2),
    "startswith": (2, 2),
    "endswith": (2, 2),
    "concat": (2, 8),
    "replace": (3, 3),
    "to_number": (1, 1),
    "to_text": (1, 1),
    "to_date": (1, 1),
}


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.t = tokens
        self.i = 0
        self.nodes = 0
        self.depth = 0

    def peek(self) -> Token:
        return self.t[self.i]

    def take(self) -> Token:
        tok = self.t[self.i]
        self.i += 1
        return tok

    def _node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise DataPrepError(
                "dataprep_expr_too_complex",
                "The formula is too long or too complex (limit {cap}).",
                cap=MAX_NODES,
            )

    def _enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise DataPrepError(
                "dataprep_expr_too_complex",
                "The formula is too long or too complex (limit {cap}).",
                cap=MAX_DEPTH,
            )

    def _leave(self) -> None:
        self.depth -= 1

    def is_op(self, *ops: str) -> bool:
        tok = self.peek()
        return tok.kind == "op" and tok.value in ops

    def is_word(self, word: str) -> bool:
        tok = self.peek()
        return tok.kind == "ident" and tok.value.lower() == word

    def parse(self) -> Any:
        node = self.parse_or()
        if self.peek().kind != "end":
            raise _syntax("unexpected text after the formula", self.peek().pos)
        return node

    def parse_or(self) -> Any:
        self._enter()
        left = self.parse_and()
        while self.is_word("or"):
            self.take()
            self._node()
            left = Binary("or", left, self.parse_and())
        self._leave()
        return left

    def parse_and(self) -> Any:
        left = self.parse_not()
        while self.is_word("and"):
            self.take()
            self._node()
            left = Binary("and", left, self.parse_not())
        return left

    def parse_not(self) -> Any:
        if self.is_word("not"):
            self.take()
            self._node()
            self._enter()
            try:
                return Unary("not", self.parse_not())
            finally:
                self._leave()
        return self.parse_cmp()

    def parse_cmp(self) -> Any:
        left = self.parse_add()
        if self.is_op("==", "!=", "<>", "<", "<=", ">", ">="):
            op = self.take().value
            self._node()
            right = self.parse_add()
            if self.is_op("==", "!=", "<>", "<", "<=", ">", ">="):
                raise _syntax("chained comparisons need 'and'", self.peek().pos)
            return Binary("!=" if op == "<>" else op, left, right)
        return left

    def parse_add(self) -> Any:
        left = self.parse_mul()
        while self.is_op("+", "-"):
            op = self.take().value
            self._node()
            left = Binary(op, left, self.parse_mul())
        return left

    def parse_mul(self) -> Any:
        left = self.parse_unary()
        while self.is_op("*", "/", "%"):
            op = self.take().value
            self._node()
            left = Binary(op, left, self.parse_unary())
        return left

    def parse_unary(self) -> Any:
        if self.is_op("-", "+"):
            op = self.take().value
            self._node()
            self._enter()
            try:
                x = self.parse_unary()
            finally:
                self._leave()
            return Unary("neg", x) if op == "-" else x
        return self.parse_power()

    def parse_power(self) -> Any:
        base = self.parse_atom()
        if self.is_op("^"):
            self.take()
            self._node()
            self._enter()
            try:
                exp = self.parse_unary()  # right associative, allows 2 ^ -1
            finally:
                self._leave()
            return Binary("^", base, exp)
        return base

    def parse_atom(self) -> Any:
        tok = self.take()
        self._node()
        if tok.kind == "num":
            return Num(tok.value)
        if tok.kind == "str":
            return Str(tok.value)
        if tok.kind == "col":
            return Col(tok.value)
        if tok.kind == "op" and tok.value == "(":
            self._enter()
            try:
                inner = self.parse_or()
            finally:
                self._leave()
            if not self.is_op(")"):
                raise _syntax("a ')' is missing", self.peek().pos)
            self.take()
            return inner
        if tok.kind == "ident":
            name = tok.value
            low = name.lower()
            if name.startswith("__"):
                raise DataPrepError(
                    "dataprep_expr_forbidden",
                    "Names that start with '__' are not allowed in formulas.",
                    position=tok.pos,
                )
            if self.is_op("("):
                return self.parse_call(name, tok.pos)
            if low == "true":
                return Bool(True)
            if low == "false":
                return Bool(False)
            if low == "null":
                return Null()
            if low in KEYWORDS:
                raise _syntax(f"'{name}' is not expected here", tok.pos)
            return Col(name)
        if tok.kind == "end":
            raise _syntax("the formula ends too soon", tok.pos)
        raise _syntax(f"unexpected {tok.value!r}", tok.pos)

    def parse_call(self, name: str, pos: int) -> Any:
        fn = name.lower()
        if fn not in FUNCTIONS:
            raise DataPrepError(
                "dataprep_expr_unknown_function",
                "The formula uses a function that does not exist: {name}.",
                name=name[:40],
                position=pos,
            )
        self.take()  # (
        args: list[Any] = []
        self._enter()
        if not self.is_op(")"):
            while True:
                args.append(self.parse_or())
                if self.is_op(","):
                    self.take()
                    continue
                break
        self._leave()
        if not self.is_op(")"):
            raise _syntax("a ')' is missing", self.peek().pos)
        self.take()
        lo, hi = FUNCTIONS[fn]
        if len(args) < lo or (hi is not None and len(args) > hi):
            raise DataPrepError(
                "dataprep_expr_arity",
                "The function {name} takes {expected} argument(s), got {got}.",
                name=fn,
                expected=str(lo) if lo == hi else f"{lo} to {hi or 'more'}",
                got=len(args),
            )
        return Call(fn, tuple(args))


def parse(text: str) -> Any:
    """Parse ``text`` into an AST or raise :class:`DataPrepError`."""
    ast = _Parser(tokenize(text)).parse()
    _check_constant_exponents(ast)
    _text_bound(ast)
    return ast


def _too_complex(cap: int) -> DataPrepError:
    return DataPrepError(
        "dataprep_expr_too_complex",
        "The formula is too long or too complex (limit {cap}).",
        cap=cap,
    )


def _add(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    return a[0] + b[0], a[1] + b[1]


def _text_bound(node: Any) -> tuple[int, int]:
    """Static bound ``(factor, const)``: a result cell is at most ``factor * C + const``
    characters when the longest input cell has ``C``. Refuses formulas that could make
    a cell more than ``MAX_GROWTH`` times longer (nested replace / concat)."""
    if isinstance(node, Str):
        return 0, len(node.value)
    if isinstance(node, Col):
        return 1, 0
    if isinstance(node, (Num, Bool, Null)):
        return 0, 32
    if isinstance(node, Unary):
        return _text_bound(node.x)
    if isinstance(node, Binary):
        return _add(_text_bound(node.left), _text_bound(node.right))
    if not isinstance(node, Call):  # pragma: no cover - the parser makes only these nodes
        return 1, 0
    bounds = [_text_bound(a) for a in node.args]
    fn = node.name
    if fn == "concat":
        for a in node.args:
            if isinstance(a, Str) and len(a.value) > MAX_TEXT_LITERAL:
                raise _too_complex(MAX_TEXT_LITERAL)
        out = (0, 0)
        for b in bounds:
            out = _add(out, b)
    elif fn == "replace":
        old, new = node.args[1], node.args[2]
        # Both must be written in the formula: a computed `new` has no static length.
        if not (isinstance(old, Str) and isinstance(new, Str) and old.value):
            raise _type_error("replace() needs fixed, non-empty text values")
        if len(new.value) > MAX_TEXT_LITERAL:
            raise _too_complex(MAX_TEXT_LITERAL)
        r = max(1, -(-len(new.value) // len(old.value)))
        out = (bounds[0][0] * r, bounds[0][1] * r)
    elif fn in ("lower", "upper", "trim"):
        out = bounds[0]
    elif fn == "to_text":
        out = _add(bounds[0], (0, 32))
    elif fn == "if":
        out = (max(bounds[1][0], bounds[2][0]), max(bounds[1][1], bounds[2][1]))
    elif fn == "coalesce":
        out = (max(b[0] for b in bounds), max(b[1] for b in bounds))
    else:  # numbers, dates, booleans: short
        out = (0, 32)
    if out[0] > MAX_GROWTH or out[1] > MAX_CELL_CHARS:
        raise _too_complex(MAX_GROWTH)
    return out


def _const(node: Any) -> float | None:
    if isinstance(node, Num):
        return node.value
    if isinstance(node, Unary) and node.op == "neg":
        v = _const(node.x)
        return None if v is None else -v
    return None


def _check_constant_exponents(node: Any) -> None:
    if isinstance(node, Binary):
        if node.op == "^":
            e = _const(node.right)
            if e is not None and abs(e) > MAX_EXPONENT:
                raise _exponent()
        _check_constant_exponents(node.left)
        _check_constant_exponents(node.right)
    elif isinstance(node, Unary):
        _check_constant_exponents(node.x)
    elif isinstance(node, Call):
        for a in node.args:
            _check_constant_exponents(a)


def _exponent() -> DataPrepError:
    return DataPrepError(
        "dataprep_expr_exponent",
        "An exponent in a formula cannot be bigger than {cap} (or smaller than -{cap}).",
        cap=MAX_EXPONENT,
    )


def columns_used(node: Any) -> set[str]:
    """Names of the columns a formula reads."""
    if isinstance(node, Col):
        return {node.name}
    if isinstance(node, Unary):
        return columns_used(node.x)
    if isinstance(node, Binary):
        return columns_used(node.left) | columns_used(node.right)
    if isinstance(node, Call):
        out: set[str] = set()
        for a in node.args:
            out |= columns_used(a)
        return out
    return set()


# ---------------------------------------------------------------- evaluation


def _type_error(reason: str) -> DataPrepError:
    return DataPrepError(
        "dataprep_expr_type",
        "The formula mixes types that do not go together: {reason}.",
        reason=reason,
    )


def _kind(v: Any) -> str:
    """num | text | bool | date | null for a scalar or a Series."""
    if isinstance(v, pd.Series):
        dt = v.dtype
        if pd.api.types.is_bool_dtype(dt):
            return "bool"
        if pd.api.types.is_numeric_dtype(dt):
            return "num"
        if pd.api.types.is_datetime64_any_dtype(dt):
            return "date"
        nn = v.dropna()
        if nn.empty:
            return "null"
        inferred = pd.api.types.infer_dtype(nn, skipna=True)
        if inferred in ("integer", "floating", "mixed-integer-float", "decimal"):
            return "num"
        if inferred == "boolean":
            return "bool"
        if inferred in ("datetime", "datetime64", "date"):
            return "date"
        return "text"
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float, np.number)):
        return "num"
    if isinstance(v, str):
        return "text"
    if isinstance(v, pd.Timestamp):
        return "date"
    return "text"


class Evaluator:
    """Evaluate an AST against a DataFrame."""

    def __init__(self, frame: pd.DataFrame, deadline: Deadline | None = None) -> None:
        self.df = frame
        self.deadline = deadline or Deadline(None)

    # -- helpers ---------------------------------------------------------
    def _series(self, v: Any) -> pd.Series:
        if isinstance(v, pd.Series):
            return v
        return pd.Series([v] * len(self.df), index=self.df.index)

    def _num(self, v: Any, what: str) -> Any:
        k = _kind(v)
        if k == "null":
            return (
                pd.Series(np.nan, index=self.df.index, dtype="float64")
                if isinstance(v, pd.Series)
                else np.nan
            )
        if k != "num":
            raise _type_error(f"{what} needs numbers, got {k}")
        if isinstance(v, pd.Series):
            return pd.to_numeric(v, errors="coerce").astype("float64")
        return float(v)

    def _bool(self, v: Any) -> pd.Series:
        s = self._series(v)
        k = _kind(s)
        if k not in ("bool", "null"):
            raise _type_error(f"a condition needs true/false, got {k}")
        return s.astype("object").where(s.notna(), False).astype(bool)

    def _text(self, v: Any, what: str) -> pd.Series:
        s = self._series(v)
        k = _kind(s)
        if k not in ("text", "null"):
            raise _type_error(f"{what} needs text, got {k}; use to_text()")
        return s.astype("object").where(s.notna(), None)

    def _date(self, v: Any) -> pd.Series:
        s = self._series(v)
        if pd.api.types.is_datetime64_any_dtype(s.dtype):
            return s
        k = _kind(s)
        if k not in ("text", "date", "null"):
            raise _type_error(f"a date function needs dates, got {k}")
        return to_datetime(s)

    # -- dispatch --------------------------------------------------------
    def eval(self, node: Any) -> Any:
        self.deadline.check()
        if isinstance(node, Num):
            return node.value
        if isinstance(node, Str):
            return node.value
        if isinstance(node, Bool):
            return node.value
        if isinstance(node, Null):
            return None
        if isinstance(node, Col):
            if node.name not in self.df.columns:
                raise DataPrepError(
                    "dataprep_expr_unknown_column",
                    "The formula uses a column that does not exist: {column}.",
                    column=node.name[:80],
                )
            return self.df[node.name]
        if isinstance(node, Unary):
            return self._unary(node)
        if isinstance(node, Binary):
            return self._binary(node)
        if isinstance(node, Call):
            return self._call(node)
        raise _syntax("unsupported element", 0)  # pragma: no cover

    def _unary(self, node: Unary) -> Any:
        x = self.eval(node.x)
        if node.op == "not":
            return ~self._bool(x)
        v = self._num(x, "minus")
        return -v

    def _binary(self, node: Binary) -> Any:
        op = node.op
        if op in ("and", "or"):
            a = self._bool(self.eval(node.left))
            b = self._bool(self.eval(node.right))
            return (a & b) if op == "and" else (a | b)
        left, right = self.eval(node.left), self.eval(node.right)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return self._compare(op, left, right)
        a, b = self._num(left, f"'{op}'"), self._num(right, f"'{op}'")
        with np.errstate(all="ignore"):
            if op == "+":
                res = a + b
            elif op == "-":
                res = a - b
            elif op == "*":
                res = a * b
            elif op == "/":
                res = a / b
            elif op == "%":
                res = a % b
            else:  # ^
                top = np.nanmax(np.abs(np.asarray(b, dtype="float64"))) if np.size(b) else 0
                if np.isfinite(top) and top > MAX_EXPONENT:
                    raise _exponent()
                res = np.power(np.asarray(a, dtype="float64"), b)
                if isinstance(a, pd.Series):
                    res = pd.Series(res, index=a.index)
                elif isinstance(b, pd.Series):
                    res = pd.Series(res, index=b.index)
        return _finite(res)

    def _compare(self, op: str, left: Any, right: Any) -> Any:
        if left is None or right is None:
            raise DataPrepError(
                "dataprep_expr_null_compare",
                "A formula cannot compare with null; use isnull(...) or notnull(...).",
            )
        kl, kr = _kind(left), _kind(right)
        if kl == "null" or kr == "null":
            return pd.Series(False, index=self.df.index)
        if "date" in (kl, kr):
            left, right = self._date(left), self._date(right)
            if not isinstance(left, pd.Series) and not isinstance(right, pd.Series):
                left, right = self._series(left), self._series(right)
        elif kl != kr:
            raise _type_error(f"cannot compare {kl} with {kr}")
        a = left
        b = right
        if op == "==":
            res = a == b
        elif op == "!=":
            res = a != b
        elif op == "<":
            res = a < b
        elif op == "<=":
            res = a <= b
        elif op == ">":
            res = a > b
        else:
            res = a >= b
        if not isinstance(res, pd.Series):
            res = pd.Series(bool(res), index=self.df.index)
        return res.fillna(False).astype(bool)

    def _call(self, node: Call) -> Any:
        fn = node.name
        if fn == "if":
            cond = self._bool(self.eval(node.args[0]))
            a, b = self.eval(node.args[1]), self.eval(node.args[2])
            sa, sb = self._series(a), self._series(b)
            ka, kb = _kind(sa), _kind(sb)
            if "null" not in (ka, kb) and ka != kb:
                raise _type_error(f"both branches of if() must be the same type, got {ka} and {kb}")
            return sa.where(cond, sb)
        args = [self.eval(a) for a in node.args]
        if fn == "coalesce":
            out = self._series(args[0])
            for a in args[1:]:
                out = out.where(out.notna(), self._series(a))
            return out
        if fn in ("isnull", "notnull"):
            s = self._series(args[0]).isna()
            return s if fn == "isnull" else ~s
        if fn == "isin":
            s = self._series(args[0])
            vals = []
            for a in args[1:]:
                if isinstance(a, pd.Series) or a is None:
                    raise _type_error("isin() compares with fixed values, not columns")
                vals.append(a)
            kind = _kind(s)
            if any(_kind(v) != kind for v in vals):
                raise _type_error("isin() values must be the same type as the column")
            return s.isin(vals)
        if fn in ("abs", "floor", "ceil", "sqrt", "log"):
            v = self._num(args[0], fn)
            with np.errstate(all="ignore"):
                if fn == "abs":
                    res = abs(v)
                elif fn == "floor":
                    res = np.floor(v)
                elif fn == "ceil":
                    res = np.ceil(v)
                elif fn == "sqrt":
                    res = np.sqrt(v)
                else:
                    res = np.log(v)
            return _finite(_wrap(res, self.df))
        if fn == "round":
            v = self._num(args[0], fn)
            digits = 0
            if len(args) == 2:
                d = args[1]
                if not isinstance(d, float) or d != int(d) or not 0 <= d <= 10:
                    raise _type_error("round() digits must be a whole number from 0 to 10")
                digits = int(d)
            return _finite(_wrap(np.round(v, digits), self.df))
        if fn in ("least", "greatest"):
            a = self._series(self._num(args[0], fn))
            b = self._series(self._num(args[1], fn))
            return np.fmin(a, b) if fn == "least" else np.fmax(a, b)
        if fn in ("year", "month", "day", "dayofweek", "dayofyear", "quarter", "hour"):
            d = self._date(args[0]).dt
            part = {
                "year": d.year,
                "month": d.month,
                "day": d.day,
                "dayofweek": d.dayofweek,
                "dayofyear": d.dayofyear,
                "quarter": d.quarter,
                "hour": d.hour,
            }[fn]
            return part.astype("float64")
        if fn == "days_between":
            a, b = self._date(args[0]), self._date(args[1])
            return (b - a).dt.total_seconds() / 86400.0
        if fn in ("lower", "upper", "trim", "len"):
            s = self._text(args[0], fn)
            if fn == "len":
                return s.str.len().astype("float64")
            return getattr(s.str, {"trim": "strip"}.get(fn, fn))()
        if fn in ("contains", "startswith", "endswith"):
            s = self._text(args[0], fn)
            sub = args[1]
            if not isinstance(sub, str):
                raise _type_error(f"{fn}() looks for a fixed piece of text")
            if fn == "contains":
                res = s.str.contains(sub, regex=False, na=False)
            elif fn == "startswith":
                res = s.str.startswith(sub, na=False)
            else:
                res = s.str.endswith(sub, na=False)
            return res.astype(bool)
        if fn == "concat":
            out = None
            for a in args:
                part = self._series(a)
                if _kind(part) not in ("text", "null"):
                    part = _to_text(part)
                part = part.astype("object")
                if out is None:
                    out = part
                    continue
                widths = out.str.len().max(), part.str.len().max()
                if pd.notna(widths[0]) and pd.notna(widths[1]) and sum(widths) > MAX_CELL_CHARS:
                    raise DataPrepError(
                        "dataprep_text_too_long",
                        "A text value is or would become longer than {cap} characters.",
                        status=413,
                        cap=MAX_CELL_CHARS,
                    )
                both = out.notna() & part.notna()
                joined = pd.Series([None] * len(part), index=part.index, dtype="object")
                joined[both] = out[both] + part[both]
                out = joined
            return _cap_text(out)
        if fn == "replace":
            s = self._text(args[0], fn)
            old, new = args[1], args[2]
            if not isinstance(old, str) or not isinstance(new, str) or not old:
                raise _type_error("replace() needs fixed, non-empty text values")
            # Before allocating: no cell can end up longer than its length x ceil(new / old).
            _cap_text(s, factor=max(1, -(-len(new) // len(old))))
            return _cap_text(s.str.replace(old, new, regex=False))
        if fn == "to_number":
            return pd.to_numeric(self._series(args[0]), errors="coerce").astype("float64")
        if fn == "to_text":
            return _to_text(self._series(args[0]))
        if fn == "to_date":
            return self._date(args[0])
        raise _syntax(f"unsupported function {fn}", 0)  # pragma: no cover


def _cap_text(s: pd.Series, factor: int = 1) -> pd.Series:
    """Refuse text with a cell over ``MAX_CELL_CHARS`` characters (after ``factor`` growth)."""
    if len(s):
        longest = s.str.len().max()
        if pd.notna(longest) and longest * factor > MAX_CELL_CHARS:
            raise DataPrepError(
                "dataprep_text_too_long",
                "A text value is or would become longer than {cap} characters.",
                status=413,
                cap=MAX_CELL_CHARS,
            )
    return s


def to_datetime(s: pd.Series) -> pd.Series:
    """Parse dates leniently: ISO dates and date-times (mixed), else each value alone."""
    if pd.api.types.is_datetime64_any_dtype(s.dtype):
        return s
    res = pd.to_datetime(s, errors="coerce", format="ISO8601")
    if int(res.isna().sum()) > int(s.isna().sum()):
        alt = pd.to_datetime(s, errors="coerce", format="mixed")
        if int(alt.isna().sum()) < int(res.isna().sum()):
            res = alt
    return res


def _wrap(res: Any, df: pd.DataFrame) -> Any:
    if isinstance(res, np.ndarray):
        return pd.Series(res, index=df.index)
    return res


def _finite(res: Any) -> Any:
    """Infinity (a division by zero, an overflow) becomes an empty value."""
    if isinstance(res, pd.Series):
        return res.replace([np.inf, -np.inf], np.nan)
    if isinstance(res, float) and not math.isfinite(res):
        return np.nan
    return res


def _to_text(s: pd.Series) -> pd.Series:
    if pd.api.types.is_float_dtype(s.dtype):
        whole = s.dropna()
        if len(whole) and (whole == whole.round()).all() and whole.abs().max() < 2**53:
            return s.map(lambda v: None if pd.isna(v) else str(int(v))).astype("object")
    return s.map(lambda v: None if pd.isna(v) else str(v)).astype("object")


def evaluate(text: str, frame: pd.DataFrame, deadline: Deadline | None = None) -> pd.Series:
    """Parse and evaluate ``text`` on ``frame``; always returns a Series aligned to it."""
    ast = parse(text)
    ev = Evaluator(frame, deadline)
    res = ev.eval(ast)
    if not isinstance(res, pd.Series):
        res = pd.Series([res] * len(frame), index=frame.index)
    return tidy(res)


def tidy(res: pd.Series) -> pd.Series:
    """Whole-number floats become integers (nullable) so ``2 * 3`` is ``6``, not ``6.0``."""
    if pd.api.types.is_float_dtype(res.dtype):
        nn = res.dropna()
        if (
            len(nn)
            and np.isfinite(nn).all()
            and (nn == nn.round()).all()
            and nn.abs().max() < 2**53
        ):
            return res.astype("Int64")
    return res
