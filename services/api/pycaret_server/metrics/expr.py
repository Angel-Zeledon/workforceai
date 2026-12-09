"""A tiny safe expression grammar for metric formulas (no eval, no SQL).

    expr    := term (("+" | "-") term)*
    term    := factor (("*" | "/") factor)*
    factor  := "-" factor | NUMBER | COLUMN | FUNC "(" expr ("," expr)* ")" | "(" expr ")"
    COLUMN  := a bare name (letters, digits, _ . -) or a "double quoted" name
    FUNC    := abs | coalesce | max | min

The text is parsed into a tuple tree by our own parser and evaluated with
vectorised pandas / numpy operations on numeric columns. Division by zero
gives a missing value, never an exception or an infinity.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

MAX_CHARS = 300
MAX_COLUMNS = 12
MAX_DEPTH = 8
MAX_NODES = 60
FUNCS = {"abs": (1, 1), "coalesce": (2, 2), "max": (2, 2), "min": (2, 2)}
_TOKEN = re.compile(
    r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<quoted>\"[^\"\x00-\x1f]{1,100}\")|(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|(?P<op>[-+*/(),]))"
)


class ExprError(ValueError):
    """``kind``: syntax | unknown_column | not_numeric | too_complex | unknown_function."""

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def _tokens(text: str) -> list[tuple[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise ExprError("syntax", "the formula is empty")
    if len(text) > MAX_CHARS:
        raise ExprError("too_complex", "the formula is too long", max=MAX_CHARS)
    out: list[tuple[str, str]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ExprError("syntax", "unexpected character", position=pos)
        kind = m.lastgroup or ""
        val = m.group(kind)
        if kind == "quoted":
            val = val[1:-1]
        out.append((kind, val))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.t = tokens
        self.i = 0
        self.nodes = 0

    def peek(self) -> tuple[str, str] | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise ExprError("syntax", "the formula ends too early")
        self.i += 1
        return tok

    def node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ExprError("too_complex", "the formula is too complex", max=MAX_NODES)

    def expr(self, depth: int) -> tuple:
        if depth > MAX_DEPTH:
            raise ExprError("too_complex", "the formula nests too deeply", max=MAX_DEPTH)
        left = self.term(depth)
        while (p := self.peek()) and p[0] == "op" and p[1] in "+-":
            self.i += 1
            self.node()
            left = (p[1], left, self.term(depth))
        return left

    def term(self, depth: int) -> tuple:
        left = self.factor(depth)
        while (p := self.peek()) and p[0] == "op" and p[1] in "*/":
            self.i += 1
            self.node()
            left = (p[1], left, self.factor(depth))
        return left

    def factor(self, depth: int) -> tuple:
        if depth > MAX_DEPTH:
            raise ExprError("too_complex", "the formula nests too deeply", max=MAX_DEPTH)
        kind, val = self.take()
        self.node()
        if kind == "num":
            return ("num", float(val))
        if kind == "quoted":
            return ("col", val)
        if kind == "op" and val == "-":
            return ("neg", self.factor(depth + 1))
        if kind == "op" and val == "(":
            inner = self.expr(depth + 1)
            close = self.take()
            if close != ("op", ")"):
                raise ExprError("syntax", "a closing parenthesis is missing")
            return inner
        if kind == "name":
            nxt = self.peek()
            if nxt == ("op", "("):
                fn = val.lower()
                if fn not in FUNCS:
                    raise ExprError("unknown_function", "unknown function", function=val[:30])
                self.i += 1
                args = [self.expr(depth + 1)]
                while self.peek() == ("op", ","):
                    self.i += 1
                    args.append(self.expr(depth + 1))
                if self.take() != ("op", ")"):
                    raise ExprError("syntax", "a closing parenthesis is missing")
                lo, hi = FUNCS[fn]
                if not lo <= len(args) <= hi:
                    raise ExprError("syntax", "wrong number of arguments", function=fn)
                return (fn, *args)
            return ("col", val)
        raise ExprError("syntax", "unexpected symbol")


def parse(text: str) -> tuple:
    p = _Parser(_tokens(text))
    tree = p.expr(0)
    if p.peek() is not None:
        raise ExprError("syntax", "unexpected symbol after the formula")
    if len(columns_of(tree)) > MAX_COLUMNS:
        raise ExprError("too_complex", "too many columns", max=MAX_COLUMNS)
    return tree


def columns_of(tree: tuple) -> list[str]:
    out: list[str] = []

    def walk(n: tuple) -> None:
        if n[0] == "col":
            if n[1] not in out:
                out.append(n[1])
        elif n[0] != "num":
            for c in n[1:]:
                walk(c)

    walk(tree)
    return out


def check(text: str, kinds: dict[str, str]) -> tuple:
    """Parse and check every column exists and is numeric; returns the tree."""
    tree = parse(text)
    for c in columns_of(tree):
        if c not in kinds:
            raise ExprError("unknown_column", "unknown column", column=c[:60])
        if kinds[c] != "numeric":
            raise ExprError("not_numeric", "the column is not a number", column=c[:60])
    return tree


def evaluate(tree: tuple, df: pd.DataFrame) -> pd.Series:
    """The formula as a float Series aligned with ``df``."""

    def ev(n: tuple) -> pd.Series | float:
        op = n[0]
        if op == "num":
            return n[1]
        if op == "col":
            return pd.to_numeric(df[n[1]], errors="coerce").astype(float)
        if op == "neg":
            return -ev(n[1])
        if op == "abs":
            return abs(ev(n[1]))
        a = ev(n[1])
        b = ev(n[2])
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            den = b.where(b != 0) if isinstance(b, pd.Series) else (b if b != 0 else np.nan)
            return a / den
        if op == "coalesce":
            return a.fillna(b) if isinstance(a, pd.Series) else a
        if op == "max":
            return _pair(a, b, np.fmax)
        if op == "min":
            return _pair(a, b, np.fmin)
        raise ExprError("syntax", "unsupported")  # unreachable

    def _pair(a: Any, b: Any, fn: Any) -> Any:
        return fn(a, b)

    res = ev(tree)
    if not isinstance(res, pd.Series):
        res = pd.Series(float(res), index=df.index)
    return pd.Series(res, dtype=float).replace([np.inf, -np.inf], np.nan)


def to_text(tree: tuple) -> str:
    """The formula back as canonical text (columns quoted when needed)."""
    op = tree[0]
    if op == "num":
        v = tree[1]
        return str(int(v)) if v == int(v) else repr(v)
    if op == "col":
        c = tree[1]
        return c if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", c) else f'"{c}"'
    if op == "neg":
        return f"-{_paren(tree[1])}"
    if op in FUNCS:
        return f"{op}(" + ", ".join(to_text(a) for a in tree[1:]) + ")"
    return f"{_paren(tree[1], op)} {op} {_paren(tree[2], op, right=True)}"


def _paren(n: tuple, parent: str | None = None, right: bool = False) -> str:
    s = to_text(n)
    if n[0] in "+-*/" and len(n) == 3 and n[0] in ("+", "-", "*", "/"):
        low = parent in ("*", "/") and n[0] in ("+", "-")
        same = right and parent in ("-", "/")
        if parent is None or low or same:
            return f"({s})"
    return s
