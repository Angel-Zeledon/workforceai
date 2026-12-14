"""A safe formula reader: text in, SymPy object out, no ``eval`` / ``exec`` / ``sympify``.

User formulas go through our own tokenizer and precedence parser. Only whitelisted functions
and constants exist, sizes and depths are capped, and huge integer powers / factorials are
refused before SymPy evaluates them. Identifiers that are not functions or constants are
plain symbols (``x``, ``k_1``, ``T``, Greek letters).

Syntax: ``+ - * / ^ **`` (``^`` is power), ``!`` factorial, implicit multiplication (``2x``,
``2(x+1)``, ``x y`` with a space), calls ``f(a, b)``, lists ``[1, 2]`` and matrices
``[[1, 2], [3, 4]]``. ``e`` is Euler's number unless listed in ``symbols``; ``pi``, ``oo`` /
``inf`` are constants. Relations (``=``, ``==``, ``<``, ``<=``, ``>``, ``>=``) are read by
:func:`parse_relation`.

SymPy is imported lazily so importing this module stays cheap.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from pycaret_server.science.errors import ToolError

MAX_CHARS = 4000
MAX_TOKENS = 1500
MAX_DEPTH = 60
MAX_ARGS = 12
MAX_INT_DIGITS = 60
MAX_POWER = 5000
MAX_FACTORIAL = 2000


def _err(en: str, es: str, **params: Any) -> ToolError:
    return ToolError("science_expression_invalid", en, es, **params)


_TOKEN = re.compile(
    r"""\s*(?:
    (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
   |(?P<id>[^\W\d]\w*)
   |(?P<op>\*\*|<=|>=|==|!=|[-+*/^(),\[\]!=<>])
    )""",
    re.VERBOSE | re.UNICODE,
)

_FUNCS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh",
    "asinh", "acosh", "atanh", "exp", "log", "ln", "log10", "log2", "sqrt", "cbrt", "root", "abs",
    "sign", "floor", "ceil", "ceiling", "factorial", "gamma", "erf", "erfc", "min", "max",
    "heaviside", "binomial", "besselj", "bessely", "sinc", "re", "im", "conjugate", "arg", "mod",
    "gcd", "lcm", "dirac", "pow",
}
_CONSTS = {"pi": "pi", "oo": "oo", "inf": "oo", "infinity": "oo"}


class _Tok:
    __slots__ = ("kind", "val", "pos")

    def __init__(self, kind: str, val: str, pos: int) -> None:
        self.kind, self.val, self.pos = kind, val, pos


def _tokenize(src: str) -> list[_Tok]:
    if len(src) > MAX_CHARS:
        raise _err(f"The formula is longer than {MAX_CHARS} characters.",
                   f"La fórmula supera los {MAX_CHARS} caracteres.", max=MAX_CHARS)
    src = src.replace("−", "-").replace("×", "*").replace("·", "*").replace("÷", "/").replace("²", "^2").replace("³", "^3")
    out: list[_Tok] = []
    pos = 0
    while pos < len(src):
        if src[pos:].strip() == "":
            break
        m = _TOKEN.match(src, pos)
        if not m or m.end() == pos:
            bad = src[pos:].lstrip()[:1]
            raise _err(f"Unexpected character {bad!r} in the formula.",
                       f"Carácter inesperado {bad!r} en la fórmula.", char=bad)
        kind = m.lastgroup or ""
        out.append(_Tok(kind, m.group(kind), m.start(kind)))
        pos = m.end()
        if len(out) > MAX_TOKENS:
            raise _err("The formula is too long.", "La fórmula es demasiado larga.", max=MAX_TOKENS)
    return out


def _sp() -> Any:
    import sympy

    return sympy


class _Parser:
    def __init__(self, toks: list[_Tok], *, exact: bool, symbols: dict[str, Any]) -> None:
        self.t, self.i, self.exact, self.syms = toks, 0, exact, symbols
        self.depth = 0
        self.sp = _sp()

    # -- helpers
    def peek(self) -> _Tok | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self) -> _Tok:
        tok = self.t[self.i]
        self.i += 1
        return tok

    def is_op(self, *ops: str) -> bool:
        tk = self.peek()
        return tk is not None and tk.kind == "op" and tk.val in ops

    def expect(self, op: str) -> None:
        if not self.is_op(op):
            tk = self.peek()
            at = f"'{tk.val}'" if tk else "the end"
            at_es = f"'{tk.val}'" if tk else "el final"
            raise _err(f"Expected '{op}' but found {at}.", f"Se esperaba '{op}' y se encontró {at_es}.", expected=op)
        self.i += 1

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise _err("The formula is nested too deeply.", "La fórmula está anidada en exceso.", max=MAX_DEPTH)

    def leave(self) -> None:
        self.depth -= 1

    # -- grammar
    def parse_all(self) -> Any:
        if not self.t:
            raise _err("The formula is empty.", "La fórmula está vacía.")
        v = self.expr()
        if self.peek() is not None:
            tk = self.peek()
            assert tk is not None
            raise _err(f"Unexpected '{tk.val}' in the formula.", f"'{tk.val}' inesperado en la fórmula.", token=tk.val)
        return v

    def expr(self) -> Any:
        self.enter()
        v = self.term()
        while self.is_op("+", "-"):
            op = self.take().val
            r = self.term()
            v = v + r if op == "+" else v - r
        self.leave()
        return v

    def _starts_atom(self) -> bool:
        tk = self.peek()
        if tk is None:
            return False
        return tk.kind in ("num", "id") or (tk.kind == "op" and tk.val in ("(", "["))

    def term(self) -> Any:
        v = self.unary()
        while True:
            if self.is_op("*", "/"):
                op = self.take().val
                r = self.unary()
                v = v * r if op == "*" else v / r
            elif self._starts_atom():  # implicit multiplication
                v = v * self.unary()
            else:
                return v

    def unary(self) -> Any:
        if self.is_op("-"):
            self.take()
            self.enter()
            v = -self.unary()
            self.leave()
            return v
        if self.is_op("+"):
            self.take()
            return self.unary()
        return self.power()

    def power(self) -> Any:
        base = self.postfix()
        if self.is_op("^", "**"):
            self.take()
            self.enter()
            exp = self.unary()  # right associative, allows 2^-3
            self.leave()
            return self._pow(base, exp)
        return base

    def _pow(self, base: Any, exp: Any) -> Any:
        sp = self.sp
        if getattr(exp, "is_Number", False) and getattr(base, "is_Number", False):
            try:
                if exp.is_Integer and abs(int(exp)) > MAX_POWER and abs(base) > 1:
                    raise _err("That power is too large to compute.", "Esa potencia es demasiado grande para calcular.")
                if not exp.is_Integer and abs(float(exp)) > 1e6:
                    raise _err("That power is too large to compute.", "Esa potencia es demasiado grande para calcular.")
            except OverflowError:
                raise _err("That power is too large to compute.", "Esa potencia es demasiado grande para calcular.") from None
        return sp.Pow(base, exp)

    def postfix(self) -> Any:
        v = self.atom()
        while self.is_op("!"):
            self.take()
            if getattr(v, "is_Number", False) and v > MAX_FACTORIAL:
                raise _err("That factorial is too large to compute.", "Ese factorial es demasiado grande para calcular.")
            v = self.sp.factorial(v)
        return v

    def _number(self, text: str) -> Any:
        sp = self.sp
        digits = len(re.sub(r"\D", "", text.split("e")[0].split("E")[0]))
        if digits > MAX_INT_DIGITS:
            raise _err("A number in the formula has too many digits.", "Un número de la fórmula tiene demasiados dígitos.")
        if re.fullmatch(r"\d+", text):
            return sp.Integer(int(text))
        if self.exact:
            try:
                return sp.Rational(text)
            except (ValueError, TypeError):
                raise _err(f"Cannot read the number {text!r}.", f"No se puede leer el número {text!r}.") from None
        exp = re.search(r"[eE]([+-]?\d+)", text)
        if exp and abs(int(exp.group(1))) > 300:
            raise _err("A number in the formula is out of range.", "Un número de la fórmula está fuera de rango.")
        return sp.Float(text)

    def atom(self) -> Any:
        tk = self.peek()
        if tk is None:
            raise _err("The formula ends unexpectedly.", "La fórmula termina de forma inesperada.")
        sp = self.sp
        if tk.kind == "num":
            self.take()
            return self._number(tk.val)
        if tk.kind == "id":
            self.take()
            name = tk.val
            if self.is_op("(") and name in _FUNCS and name not in self.syms:
                return self.call(name)
            if name in self.syms:
                return self.syms[name]
            if name == "e":
                return sp.E
            if name in _CONSTS:
                return getattr(sp, _CONSTS[name])
            if name in _FUNCS:
                raise _err(f"The function {name!r} needs arguments: {name}(...).",
                           f"La función {name!r} necesita argumentos: {name}(...).", name=name)
            return sp.Symbol(name)
        if tk.val == "(":
            self.take()
            v = self.expr()
            self.expect(")")
            return v
        if tk.val == "[":
            return self.list_()
        raise _err(f"Unexpected '{tk.val}' in the formula.", f"'{tk.val}' inesperado en la fórmula.", token=tk.val)

    def list_(self) -> Any:
        self.expect("[")
        items: list[Any] = []
        self.enter()
        if not self.is_op("]"):
            while True:
                items.append(self.expr())
                if len(items) > 400:
                    raise _err("The list is too long.", "La lista es demasiado larga.")
                if self.is_op(","):
                    self.take()
                    continue
                break
        self.expect("]")
        self.leave()
        if items and all(isinstance(it, list) for it in items):
            if len({len(it) for it in items}) != 1:
                raise _err("The matrix rows have different lengths.", "Las filas de la matriz tienen longitudes distintas.")
            return self.sp.Matrix(items)
        return items

    def call(self, name: str) -> Any:
        self.expect("(")
        args: list[Any] = []
        self.enter()
        if not self.is_op(")"):
            while True:
                args.append(self.expr())
                if len(args) > MAX_ARGS:
                    raise _err("Too many arguments in a call.", "Demasiados argumentos en una llamada.")
                if self.is_op(","):
                    self.take()
                    continue
                break
        self.expect(")")
        self.leave()
        return self._apply(name, args)

    def _apply(self, name: str, a: list[Any]) -> Any:
        sp = self.sp

        def need(n: int | tuple[int, ...]) -> None:
            ok = (len(a) == n) if isinstance(n, int) else (len(a) in n)
            if not ok:
                raise _err(f"{name}() takes {n if isinstance(n, int) else ' or '.join(map(str, n))} argument(s).",
                           f"{name}() recibe {n if isinstance(n, int) else ' o '.join(map(str, n))} argumento(s).", name=name)

        one = {
            "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "cot": sp.cot, "sec": sp.sec, "csc": sp.csc,
            "asin": sp.asin, "acos": sp.acos, "atan": sp.atan, "sinh": sp.sinh, "cosh": sp.cosh,
            "tanh": sp.tanh, "asinh": sp.asinh, "acosh": sp.acosh, "atanh": sp.atanh, "exp": sp.exp,
            "ln": sp.log, "sqrt": sp.sqrt, "abs": sp.Abs, "sign": sp.sign, "floor": sp.floor,
            "ceil": sp.ceiling, "ceiling": sp.ceiling, "gamma": sp.gamma, "erf": sp.erf, "erfc": sp.erfc,
            "heaviside": sp.Heaviside, "sinc": sp.sinc, "re": sp.re, "im": sp.im, "conjugate": sp.conjugate,
            "arg": sp.arg, "dirac": sp.DiracDelta,
        }
        if name in one:
            need(1)
            return one[name](a[0])
        if name == "factorial":
            need(1)
            if getattr(a[0], "is_Number", False) and a[0] > MAX_FACTORIAL:
                raise _err("That factorial is too large to compute.", "Ese factorial es demasiado grande para calcular.")
            return sp.factorial(a[0])
        if name == "log":
            need((1, 2))
            return sp.log(a[0]) if len(a) == 1 else sp.log(a[0], a[1])
        if name == "log10":
            need(1)
            return sp.log(a[0], 10)
        if name == "log2":
            need(1)
            return sp.log(a[0], 2)
        if name == "cbrt":
            need(1)
            return sp.cbrt(a[0])
        if name == "root":
            need(2)
            return sp.root(a[0], a[1])
        if name == "atan2":
            need(2)
            return sp.atan2(a[0], a[1])
        if name == "pow":
            need(2)
            return self._pow(a[0], a[1])
        if name in ("min", "max"):
            if not a:
                need(2)
            return (sp.Min if name == "min" else sp.Max)(*a)
        if name == "binomial":
            need(2)
            if all(getattr(v, "is_Number", False) for v in a) and max(abs(float(v)) for v in a) > MAX_FACTORIAL:
                raise _err("That binomial is too large to compute.", "Ese binomial es demasiado grande para calcular.")
            return sp.binomial(a[0], a[1])
        if name in ("besselj", "bessely"):
            need(2)
            return (sp.besselj if name == "besselj" else sp.bessely)(a[0], a[1])
        if name == "mod":
            need(2)
            return sp.Mod(a[0], a[1])
        if name == "gcd":
            need(2)
            return sp.gcd(a[0], a[1])
        if name == "lcm":
            need(2)
            return sp.lcm(a[0], a[1])
        raise _err(f"Unknown function {name!r}.", f"Función desconocida {name!r}.", name=name)


def parse(text: str, *, exact: bool = False, symbols: dict[str, Any] | None = None) -> Any:
    """Read ``text`` as a SymPy expression (or a list / ``Matrix``). Raises ``ToolError`` (``science_expression_invalid``).

    ``exact=True`` reads decimals as exact rationals (``0.1`` becomes ``1/10``); ``symbols`` maps names
    to ready-made SymPy objects (so ``e`` can be a variable: ``symbols={"e": Symbol("e")}``).
    """
    if not isinstance(text, str):
        raise _err("The formula must be text.", "La fórmula debe ser texto.")
    try:
        return _Parser(_tokenize(text), exact=exact, symbols=dict(symbols or {})).parse_all()
    except RecursionError:
        raise _err("The formula is nested too deeply.", "La fórmula está anidada en exceso.") from None
    except ToolError:
        raise
    except (TypeError, ValueError, ZeroDivisionError, ArithmeticError) as exc:
        raise _err(f"The formula cannot be evaluated: {exc}", f"La fórmula no se puede evaluar: {exc}") from None


def parse_relation(text: str, *, exact: bool = False, symbols: dict[str, Any] | None = None) -> Any:
    """``lhs = rhs`` (or ``==``) becomes ``Eq``; ``<``, ``<=``, ``>``, ``>=`` the inequality; no relation: the expression itself."""
    sp = _sp()
    toks = _tokenize(text)
    for idx, tk in enumerate(toks):
        if tk.kind == "op" and tk.val in ("=", "==", "<", "<=", ">", ">=", "!="):
            left = _Parser(toks[:idx], exact=exact, symbols=dict(symbols or {})).parse_all()
            right = _Parser(toks[idx + 1:], exact=exact, symbols=dict(symbols or {})).parse_all()
            rel = {"=": sp.Eq, "==": sp.Eq, "<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge, "!=": sp.Ne}[tk.val]
            return rel(left, right)
    return parse(text, exact=exact, symbols=symbols)


def symbol(name: str) -> Any:
    """A validated SymPy symbol for a variable name given as a parameter."""
    if not re.fullmatch(r"[^\W\d]\w{0,30}", name or "", re.UNICODE) or name in _FUNCS or name in _CONSTS:
        raise _err(f"{name!r} is not a valid variable name.", f"{name!r} no es un nombre de variable válido.", name=name)
    return _sp().Symbol(name)


def free_names(expr: Any) -> list[str]:
    return sorted(str(s) for s in getattr(expr, "free_symbols", set()))


def to_callable(expr: Any, args: Iterable[str]) -> Callable[..., Any]:
    """A NumPy-vectorised function ``f(*args)`` of a parsed expression (the code is generated from the
    expression tree, never from user text). Raises if the expression has other free symbols."""
    sp = _sp()
    names = list(args)
    syms = [sp.Symbol(n) for n in names]
    extra = [s for s in getattr(expr, "free_symbols", set()) if s not in syms]
    if extra:
        raise _err("The formula uses unknown names: " + ", ".join(sorted(map(str, extra))) + ".",
                   "La fórmula usa nombres desconocidos: " + ", ".join(sorted(map(str, extra))) + ".",
                   names=sorted(map(str, extra)))
    try:
        from scipy import special as _special

        modules: list[Any] = [{"erf": _special.erf, "erfc": _special.erfc, "gamma": _special.gamma,
                               "besselj": _special.jv, "bessely": _special.yv}, "numpy"]
    except ImportError:  # pragma: no cover
        modules = ["numpy"]
    return sp.lambdify(syms, expr, modules=modules)


def render(expr: Any) -> dict[str, str]:
    """``{"latex": ..., "mathml": ...}`` of a SymPy object (MathML is presentation MathML, built by SymPy)."""
    sp = _sp()
    latex = sp.latex(expr)
    try:
        from sympy.printing.mathml import mathml

        ml = mathml(expr, printer="presentation")
        ml = f'<math xmlns="http://www.w3.org/1998/Math/MathML">{ml}</math>'
    except Exception:  # noqa: BLE001 - MathML is a nicety
        ml = ""
    return {"latex": latex, "mathml": ml}
