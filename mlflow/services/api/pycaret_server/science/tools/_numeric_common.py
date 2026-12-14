"""Shared helpers of the ``numeric`` tools: constants, named values, compiled formulas, evaluation budgets."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

from pycaret_server.science import expr as E
from pycaret_server.science import params as pr
from pycaret_server.science.errors import ToolError, bad_input, numeric_failure

MAX_EVALS = 300_000  # right-hand-side / objective calls one run may make


def sp() -> Any:
    import sympy

    return sympy


def np() -> Any:
    import numpy

    return numpy


def trapezoid(y: Any, x: Any) -> float:
    n = np()
    return float((getattr(n, "trapezoid", None) or n.trapz)(y, x))


def split_top(s: str | None, seps: str = ",;\n", cap: int = 60) -> list[str]:
    out: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in s or "":
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if depth == 0 and ch in seps:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    items = [t.strip() for t in out if t.strip()]
    if len(items) > cap:
        raise ToolError("science_too_large", f"More than {cap} items were given.", f"Se dieron más de {cap} elementos.", max=cap)
    return items


def const_value(text: str, name: str = "value", *, allow_inf: bool = False) -> float:
    """A constant such as ``2*pi`` or ``oo`` read by ``expr`` and turned into a float."""
    v = E.parse(str(text), exact=True)
    if getattr(v, "is_Matrix", False) or isinstance(v, list) or getattr(v, "free_symbols", None):
        raise bad_input(f"'{name}' must be a constant number (got {text!r}).", f"'{name}' debe ser un número constante (se leyó {text!r}).", name=name)
    try:
        x = float(sp().N(v))
    except (TypeError, ValueError):
        raise bad_input(f"'{name}' is not a real number: {text!r}.", f"'{name}' no es un número real: {text!r}.", name=name) from None
    if math.isnan(x) or (math.isinf(x) and not allow_inf):
        raise bad_input(f"'{name}' must be finite.", f"'{name}' debe ser finito.", name=name)
    return x


def num_param(p: dict[str, Any], name: str, default: float | None = None, *, lo: float | None = None, hi: float | None = None,
              required: bool = False, allow_inf: bool = False) -> float | None:
    """A number that may also be typed as a constant formula (``pi/2``)."""
    v = p.get(name)
    if isinstance(v, str) and v.strip():
        x = const_value(v, name, allow_inf=allow_inf)
        if (lo is not None and x < lo) or (hi is not None and x > hi):
            raise bad_input(f"'{name}' must be between {lo} and {hi}.", f"'{name}' debe estar entre {lo} y {hi}.", name=name)
        return x
    return pr.number(p, name, default, lo=lo, hi=hi, required=required)


def kv_floats(s: str | None, *, cap: int = 40) -> dict[str, float]:
    """``"k=0.5, a=2*pi"`` into ``{"k": 0.5, "a": 6.28}``."""
    out: dict[str, float] = {}
    for item in split_top(s, ",;\n", cap):
        if "=" not in item:
            raise bad_input(f"Write values as name=value (got {item!r}).", f"Escribe los valores como nombre=valor (se leyó {item!r}).")
        k, v = item.split("=", 1)
        E.symbol(k.strip())
        out[k.strip()] = const_value(v, k.strip())
    return out


def names(p: dict[str, Any], name: str, default: str | None = None, *, cap: int = 12, required: bool = True) -> list[str]:
    s = pr.text(p, name, default, max_len=600, required=required)
    items = split_top(s, ", ;\n", cap) if s else []
    for i in items:
        E.symbol(i)
    if len(set(items)) != len(items):
        raise bad_input("Names must be different from each other.", "Los nombres deben ser distintos entre sí.", name=name)
    return items


def compile_expr(text: str, args: list[str], *, relation: bool = False) -> Callable[..., Any]:
    """A NumPy callable of ``text`` over the named ``args`` (``lhs = rhs`` becomes ``lhs - rhs`` when ``relation``)."""
    s = sp()
    syms = {n: s.Symbol(n) for n in args}
    e = E.parse_relation(text, symbols=syms) if relation else E.parse(text, symbols=syms)
    if isinstance(e, s.Eq):
        e = e.lhs - e.rhs
    if getattr(e, "is_Matrix", False) or isinstance(e, list):
        raise bad_input(f"{text!r} must be a single formula.", f"{text!r} debe ser una sola fórmula.")
    if isinstance(e, (s.Lt, s.Le, s.Gt, s.Ge, s.Ne)) and not relation:
        raise bad_input(f"{text!r} must be a formula, not an inequality.", f"{text!r} debe ser una fórmula, no una desigualdad.")
    return E.to_callable(e, args)


def compile_with_expr(text: str, args: list[str]) -> tuple[Any, Callable[..., Any]]:
    s = sp()
    e = E.parse(text, symbols={n: s.Symbol(n) for n in args})
    if getattr(e, "is_Matrix", False) or isinstance(e, list):
        raise bad_input(f"{text!r} must be a single formula.", f"{text!r} debe ser una sola fórmula.")
    return e, E.to_callable(e, args)


class Budget:
    """Counts calls and aborts with a coded error past ``limit``."""

    def __init__(self, limit: int = MAX_EVALS) -> None:
        self.n = 0
        self.limit = limit

    def tick(self, k: int = 1) -> None:
        self.n += k
        if self.n > self.limit:
            raise ToolError("science_too_large", f"The calculation needs more than {self.limit} function evaluations; loosen the tolerances or shorten the interval.",
                            f"El cálculo necesita más de {self.limit} evaluaciones de la función; relaja las tolerancias o acorta el intervalo.", max=self.limit)


def scalar(v: Any) -> float:
    n = np()
    try:
        return float(n.asarray(v, dtype=float).reshape(-1)[0]) if n.size(v) else float("nan")
    except (TypeError, ValueError):
        raise numeric_failure("The formula returned a value that is not a real number.", "La fórmula devolvió un valor que no es un número real.") from None


def vector(v: Any, like: Any) -> Any:
    """``v`` (scalar or array) as a float array broadcast to the shape of ``like``."""
    n = np()
    try:
        return n.broadcast_to(n.asarray(v, dtype=float), n.shape(like)).copy()
    except (TypeError, ValueError):
        raise numeric_failure("The formula returned a value that is not a real number.", "La fórmula devolvió un valor que no es un número real.") from None


_STATE_LHS = re.compile(r"^\s*(?:d\s*([^\W\d]\w*)\s*/\s*d\s*[^\W\d]\w*|([^\W\d]\w*)\s*')\s*=(?!=)\s*(.+)$", re.UNICODE | re.DOTALL)


def ordered_rhs(lines: list[str], states: list[str]) -> list[str]:
    """Right-hand sides in the order of ``states``; lines may be ``x' = ...`` / ``dx/dt = ...`` or bare."""
    if len(lines) != len(states):
        raise bad_input(f"Give {len(states)} equation(s), one per state ({', '.join(states)}); got {len(lines)}.",
                        f"Da {len(states)} ecuación(es), una por estado ({', '.join(states)}); se dieron {len(lines)}.")
    parsed = [_STATE_LHS.match(ln) for ln in lines]
    if not any(parsed):
        if any("=" in ln.replace("<=", "").replace(">=", "") for ln in lines):
            raise bad_input("Write each line as the right-hand side only, or as x' = ... / dx/dt = ...",
                            "Escribe cada línea solo como lado derecho, o como x' = ... / dx/dt = ...")
        return list(lines)
    if not all(parsed):
        raise bad_input("Either every line names its state (x' = ...) or none does.", "O todas las líneas nombran su estado (x' = ...) o ninguna.")
    out: list[str | None] = [None] * len(states)
    for m in parsed:
        assert m is not None
        nm = m.group(1) or m.group(2)
        if nm not in states or out[states.index(nm)] is not None:
            raise bad_input(f"{nm!r} is not a state or is repeated.", f"{nm!r} no es un estado o está repetido.", name=nm)
        out[states.index(nm)] = m.group(3).strip()
    return [str(o) for o in out]
