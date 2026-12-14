"""The measure formula grammar (own parser, nothing is evaluated as code).

    expr   := term (("+" | "-") term)*
    term   := factor (("*" | "/") factor)*
    factor := "-" factor | NUMBER | KEY | "[" KEY "]" | FUNC "(" expr ("," expr)* ")" | "(" expr ")"

A KEY is the key of another measure. Trees are tuples:
``("num", v)``, ``("ref", key)``, ``("neg", a)``, ``("bin", op, a, b)``, ``("fn", name, args)``.
"""

from __future__ import annotations

import re
from typing import Any

MAX_CHARS = 400
MAX_NODES = 60
MAX_DEPTH = 10
MIN_WINDOW, MAX_WINDOW = 2, 366

#: name -> (min args, max args)
PLAIN_FUNCS = {
    "abs": (1, 1),
    "round": (1, 2),
    "coalesce": (2, 2),
    "min": (2, 2),
    "max": (2, 2),
    "safe_div": (2, 2),
}
#: Time helpers: they take one measure expression (and a window length for the two rolling ones).
TIME_FUNCS = {
    "prev_period": (1, 1),
    "yoy": (1, 1),
    "ytd": (1, 1),
    "qtd": (1, 1),
    "mtd": (1, 1),
    "rolling": (2, 2),
    "rolling_avg": (2, 2),
    "growth": (1, 1),
    "yoy_growth": (1, 1),
}
FUNCS = {**PLAIN_FUNCS, **TIME_FUNCS}

_TOKEN = re.compile(r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_]*)|(?P<op>[-+*/(),\[\]]))")


class MeasureFormulaError(ValueError):
    """``kind``: syntax | unknown_function | arguments | too_complex | window."""

    def __init__(self, kind: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.kind = kind
        self.params = params


def _tokens(text: str) -> list[tuple[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise MeasureFormulaError("syntax", "the formula is empty")
    if len(text) > MAX_CHARS:
        raise MeasureFormulaError("too_complex", "the formula is too long", max=MAX_CHARS)
    out: list[tuple[str, str]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise MeasureFormulaError("syntax", "unexpected character", position=pos)
        kind = m.lastgroup or ""
        out.append((kind, m.group(kind)))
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
            raise MeasureFormulaError("syntax", "the formula ends too early")
        self.i += 1
        return tok

    def eat(self, op: str) -> None:
        tok = self.take()
        if tok != ("op", op):
            raise MeasureFormulaError("syntax", f"expected {op!r}")

    def node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise MeasureFormulaError("too_complex", "the formula is too complex", max=MAX_NODES)

    def expr(self, depth: int) -> tuple:
        if depth > MAX_DEPTH:
            raise MeasureFormulaError("too_complex", "the formula is nested too deeply", max=MAX_DEPTH)
        left = self.term(depth)
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            self.node()
            left = ("bin", op, left, self.term(depth))
        return left

    def term(self, depth: int) -> tuple:
        left = self.factor(depth)
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            self.node()
            left = ("bin", op, left, self.factor(depth))
        return left

    def factor(self, depth: int) -> tuple:
        kind, val = self.take()
        self.node()
        if kind == "num":
            return ("num", float(val))
        if kind == "op" and val == "-":
            return ("neg", self.factor(depth + 1))
        if kind == "op" and val == "(":
            inner = self.expr(depth + 1)
            self.eat(")")
            return inner
        if kind == "op" and val == "[":
            tok = self.take()
            if tok[0] != "name":
                raise MeasureFormulaError("syntax", "a measure key goes between [ and ]")
            self.eat("]")
            return ("ref", tok[1])
        if kind == "name":
            if self.peek() == ("op", "("):
                return self.call(val, depth)
            return ("ref", val)
        raise MeasureFormulaError("syntax", "unexpected symbol")

    def call(self, name: str, depth: int) -> tuple:
        if name not in FUNCS:
            raise MeasureFormulaError("unknown_function", "unknown function", name=name[:30])
        self.eat("(")
        args: list[tuple] = []
        if self.peek() != ("op", ")"):
            args.append(self.expr(depth + 1))
            while self.peek() == ("op", ","):
                self.take()
                args.append(self.expr(depth + 1))
        self.eat(")")
        lo, hi = FUNCS[name]
        if not lo <= len(args) <= hi:
            raise MeasureFormulaError("arguments", "wrong number of arguments", name=name)
        if name in ("rolling", "rolling_avg"):
            n = args[1]
            if n[0] != "num" or n[1] != int(n[1]) or not MIN_WINDOW <= n[1] <= MAX_WINDOW:
                raise MeasureFormulaError("window", "the window is a whole number of periods", name=name, min=MIN_WINDOW, max=MAX_WINDOW)
            args[1] = ("num", float(int(n[1])))
        if name == "round" and len(args) == 2:
            n = args[1]
            if n[0] != "num" or n[1] != int(n[1]) or not 0 <= n[1] <= 6:
                raise MeasureFormulaError("arguments", "round takes 0 to 6 decimals", name=name)
        return ("fn", name, args)


def parse(text: str) -> tuple:
    p = _Parser(_tokens(text))
    tree = p.expr(0)
    if p.peek() is not None:
        raise MeasureFormulaError("syntax", "unexpected text after the formula")
    return tree


def refs_of(tree: tuple) -> list[str]:
    """Measure keys the formula names, in order of appearance, without repeats."""
    out: list[str] = []

    def walk(n: tuple) -> None:
        if n[0] == "ref":
            if n[1] not in out:
                out.append(n[1])
        elif n[0] == "neg":
            walk(n[1])
        elif n[0] == "bin":
            walk(n[2])
            walk(n[3])
        elif n[0] == "fn":
            for a in n[2]:
                walk(a)

    walk(tree)
    return out


def uses_time(tree: tuple) -> bool:
    if tree[0] == "fn":
        return tree[1] in TIME_FUNCS or any(uses_time(a) for a in tree[2])
    if tree[0] == "neg":
        return uses_time(tree[1])
    if tree[0] == "bin":
        return uses_time(tree[2]) or uses_time(tree[3])
    return False
