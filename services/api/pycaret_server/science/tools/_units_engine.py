"""A small unit engine: dimension vectors, a unit table with SI prefixes and a tokenizer-based parser.

No ``eval``: unit text is split by our own tokenizer. A unit expression becomes a :class:`UnitVal`
(``factor`` to the coherent SI unit, a dimension vector over the 7 SI base dimensions and an optional
``offset`` for affine units such as degC). Pint (optional) is only consulted for a bare unknown name.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from pycaret_server.science.errors import bad_input

Dim = tuple[Fraction, ...]
BASE_SYMBOLS = ("m", "kg", "s", "A", "K", "mol", "cd")
BASE_DIM_NAMES = ("L", "M", "T", "I", "Θ", "N", "J")
MAX_UNIT_CHARS = 200
MAX_EXP = 40


def dv(L: int = 0, M: int = 0, T: int = 0, I: int = 0, Th: int = 0, N: int = 0, J: int = 0) -> Dim:  # noqa: E741
    return tuple(Fraction(x) for x in (L, M, T, I, Th, N, J))


ZERO: Dim = dv()


def dim_mul(a: Dim, b: Dim) -> Dim:
    return tuple(x + y for x, y in zip(a, b, strict=True))


def dim_pow(a: Dim, e: Fraction) -> Dim:
    return tuple(x * e for x in a)


@dataclass(frozen=True)
class UnitVal:
    factor: float
    dim: Dim
    offset: float | None = None  # SI value = value * factor + offset (affine units only)


_FORCE = dv(1, 1, -2)
_ENERGY = dv(2, 1, -2)
_POWER = dv(2, 1, -3)
_PRESS = dv(-1, 1, -2)
_VOLT = dv(2, 1, -3, -1)
_CHARGE = dv(0, 0, 1, 1)

# name -> (factor, dim, prefixable)
_T: dict[str, tuple[float, Dim, bool]] = {
    "m": (1.0, dv(L=1), True), "g": (1e-3, dv(M=1), True), "s": (1.0, dv(T=1), True),
    "A": (1.0, dv(I=1), True), "K": (1.0, dv(Th=1), True), "mol": (1.0, dv(N=1), True),
    "cd": (1.0, dv(J=1), True),
    "rad": (1.0, ZERO, True), "deg": (math.pi / 180, ZERO, False), "sr": (1.0, ZERO, False),
    "N": (1.0, _FORCE, True), "dyn": (1e-5, _FORCE, True), "lbf": (4.4482216152605, _FORCE, False),
    "kgf": (9.80665, _FORCE, False),
    "Pa": (1.0, _PRESS, True), "bar": (1e5, _PRESS, True), "atm": (101325.0, _PRESS, False),
    "mmHg": (133.322387415, _PRESS, False), "torr": (101325.0 / 760.0, _PRESS, True),
    "Torr": (101325.0 / 760.0, _PRESS, True), "psi": (6894.757293168, _PRESS, False),
    "J": (1.0, _ENERGY, True), "erg": (1e-7, _ENERGY, True), "cal": (4.184, _ENERGY, True),
    "eV": (1.602176634e-19, _ENERGY, True), "Wh": (3600.0, _ENERGY, True), "BTU": (1055.05585262, _ENERGY, False),
    "W": (1.0, _POWER, True), "hp": (745.69987158227, _POWER, False),
    "Hz": (1.0, dv(T=-1), True), "Bq": (1.0, dv(T=-1), True), "rpm": (1 / 60.0, dv(T=-1), False),
    "V": (1.0, _VOLT, True), "ohm": (1.0, dv(2, 1, -3, -2), True), "S": (1.0, dv(-2, -1, 3, 2), True),
    "C": (1.0, _CHARGE, True), "F": (1.0, dv(-2, -1, 4, 2), True), "T": (1.0, dv(0, 1, -2, -1), True),
    "Wb": (1.0, dv(2, 1, -2, -1), True), "H": (1.0, dv(2, 1, -2, -2), True), "G": (1e-4, dv(0, 1, -2, -1), False),
    "Gy": (1.0, dv(2, 0, -2), True), "Sv": (1.0, dv(2, 0, -2), True),
    "L": (1e-3, dv(L=3), True), "l": (1e-3, dv(L=3), True), "M": (1000.0, dv(-3, 0, 0, 0, 0, 1), False),
    "min": (60.0, dv(T=1), False), "h": (3600.0, dv(T=1), False), "d": (86400.0, dv(T=1), False),
    "day": (86400.0, dv(T=1), False), "week": (604800.0, dv(T=1), False), "yr": (31557600.0, dv(T=1), False),
    "angstrom": (1e-10, dv(L=1), False), "micron": (1e-6, dv(L=1), False),
    "amu": (1.66053906660e-27, dv(M=1), False), "u": (1.66053906660e-27, dv(M=1), False),
    "Da": (1.66053906660e-27, dv(M=1), True),
    "in": (0.0254, dv(L=1), False), "ft": (0.3048, dv(L=1), False), "yd": (0.9144, dv(L=1), False),
    "mi": (1609.344, dv(L=1), False), "lb": (0.45359237, dv(M=1), False), "oz": (0.028349523125, dv(M=1), False),
    "gal": (3.785411784e-3, dv(L=3), False), "qt": (9.46352946e-4, dv(L=3), False), "t": (1000.0, dv(M=1), False),
    "P": (0.1, dv(-1, 1, -1), True), "St": (1e-4, dv(2, 0, -1), True), "Ci": (3.7e10, dv(T=-1), True),
    "%": (0.01, ZERO, False), "ppm": (1e-6, ZERO, False), "ppb": (1e-9, ZERO, False),
}
# affine temperature scales: SI = value * factor + offset
_AFFINE: dict[str, tuple[float, float]] = {"degC": (1.0, 273.15), "degF": (5.0 / 9.0, 459.67 * 5.0 / 9.0)}
_ALIASES = {
    "meter": "m", "metre": "m", "second": "s", "sec": "s", "gram": "g", "kilogram": "kg", "liter": "L",
    "litre": "L", "kelvin": "K", "mole": "mol", "hour": "h", "hr": "h", "minute": "min", "ampere": "A",
    "amp": "A", "joule": "J", "newton": "N", "pascal": "Pa", "hertz": "Hz", "watt": "W", "volt": "V",
    "coulomb": "C", "farad": "F", "tesla": "T", "ohm": "ohm", "inch": "in", "foot": "ft", "mile": "mi",
    "pound": "lb", "ounce": "oz", "gallon": "gal", "percent": "%", "celsius": "degC", "fahrenheit": "degF",
    "year": "yr", "dalton": "Da", "molar": "M", "radian": "rad", "degree": "deg", "calorie": "cal",
    "electronvolt": "eV", "angstroms": "angstrom", "Å": "angstrom", "Ω": "ohm",
}
_PREFIXES = {
    "Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3, "h": 1e2, "da": 10.0,
    "d": 0.1, "c": 0.01, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18, "z": 1e-21, "y": 1e-24,
}

_NAMES: dict[Dim, tuple[str, str]] = {
    ZERO: ("dimensionless", "adimensional"), dv(L=1): ("length", "longitud"), dv(M=1): ("mass", "masa"),
    dv(T=1): ("time", "tiempo"), dv(I=1): ("electric current", "corriente eléctrica"),
    dv(Th=1): ("temperature", "temperatura"), dv(N=1): ("amount of substance", "cantidad de sustancia"),
    dv(J=1): ("luminous intensity", "intensidad luminosa"), dv(L=2): ("area", "área"),
    dv(L=3): ("volume", "volumen"), dv(L=1, T=-1): ("velocity", "velocidad"),
    dv(L=1, T=-2): ("acceleration", "aceleración"), _FORCE: ("force", "fuerza"),
    _PRESS: ("pressure", "presión"), _ENERGY: ("energy", "energía"), _POWER: ("power", "potencia"),
    dv(T=-1): ("frequency", "frecuencia"), _VOLT: ("voltage", "tensión eléctrica"),
    dv(2, 1, -3, -2): ("electric resistance", "resistencia eléctrica"), _CHARGE: ("electric charge", "carga eléctrica"),
    dv(-2, -1, 4, 2): ("capacitance", "capacitancia"), dv(0, 1, -2, -1): ("magnetic flux density", "densidad de flujo magnético"),
    dv(-3, 0, 0, 0, 0, 1): ("amount concentration", "concentración molar"), dv(-3, 1): ("mass density", "densidad"),
    dv(-1, 1, -1): ("dynamic viscosity", "viscosidad dinámica"), dv(2, 0, -2): ("absorbed dose", "dosis absorbida"),
    dv(2, 1, -2, 0, -1): ("heat capacity", "capacidad calorífica"), dv(2, 1, -2, 0, 0, -1): ("molar energy", "energía molar"),
    dv(2, 1, -2, 0, -1, -1): ("molar heat capacity", "capacidad calorífica molar"),
    dv(0, 1, -3): ("irradiance", "irradiancia"),
}
_DERIVED = [  # (symbol, dim) preferred names when a result dimension matches exactly
    ("N", _FORCE), ("Pa", _PRESS), ("J", _ENERGY), ("W", _POWER), ("Hz", dv(T=-1)), ("V", _VOLT),
    ("ohm", dv(2, 1, -3, -2)), ("C", _CHARGE), ("F", dv(-2, -1, 4, 2)), ("T", dv(0, 1, -2, -1)),
    ("H", dv(2, 1, -2, -2)), ("Wb", dv(2, 1, -2, -1)), ("S", dv(-2, -1, 3, 2)),
]


def dim_name(d: Dim, lang: str = "en") -> str:
    hit = _NAMES.get(d)
    if hit:
        return hit[0] if lang == "en" else hit[1]
    return dim_text(d)


def _exp_text(e: Fraction) -> str:
    return str(e.numerator) if e.denominator == 1 else f"({e.numerator}/{e.denominator})"


def dim_text(d: Dim) -> str:
    """``L·M·T^-2`` style text."""
    parts = [f"{n}" if e == 1 else f"{n}^{_exp_text(e)}" for n, e in zip(BASE_DIM_NAMES, d, strict=True) if e != 0]
    return "·".join(parts) if parts else "1"


def si_text(d: Dim) -> str:
    """The coherent SI base-unit text of a dimension, e.g. ``kg*m^2/s^2``."""
    num = [(s, e) for s, e in zip(BASE_SYMBOLS, d, strict=True) if e > 0]
    den = [(s, -e) for s, e in zip(BASE_SYMBOLS, d, strict=True) if e < 0]

    def part(items: list[tuple[str, Fraction]]) -> str:
        return "*".join(s if e == 1 else f"{s}^{_exp_text(e)}" for s, e in items)

    if not num and not den:
        return "1"
    top = part(num) or "1"
    if not den:
        return top
    bottom = part(den)
    return f"{top}/{bottom}" if len(den) == 1 and den[0][1] == 1 else f"{top}/({bottom})"


def named_si(d: Dim) -> str | None:
    for sym, dim in _DERIVED:
        if dim == d:
            return sym
    return None


_PINT: Any = False


def _pint_lookup(name: str) -> UnitVal | None:
    """Pint (optional) for a bare unit name absent from our table; None when unavailable."""
    global _PINT  # noqa: PLW0603
    if _PINT is False:
        try:
            import pint

            _PINT = pint.UnitRegistry()
        except Exception:  # noqa: BLE001
            _PINT = None
    if _PINT is None or not re.fullmatch(r"[A-Za-z_]\w{0,30}", name):
        return None
    try:
        q = _PINT.Quantity(1.0, name).to_base_units()
        dims = q.dimensionality
        keys = ("[length]", "[mass]", "[time]", "[current]", "[temperature]", "[substance]", "[luminosity]")
        vec = tuple(Fraction(str(dims.get(k, 0))).limit_denominator(12) for k in keys)
        if set(map(str, dims)) - set(keys):
            return None
        return UnitVal(float(q.magnitude), vec)
    except Exception:  # noqa: BLE001
        return None


def lookup(name: str) -> UnitVal | None:
    name = _ALIASES.get(name, name)
    if name in _AFFINE:
        f, o = _AFFINE[name]
        return UnitVal(f, dv(Th=1), o)
    if name in _T:
        f, d, _ = _T[name]
        return UnitVal(f, d)
    for pre in sorted(_PREFIXES, key=len, reverse=True):
        if name.startswith(pre) and len(name) > len(pre):
            rest = _ALIASES.get(name[len(pre):], name[len(pre):])
            hit = _T.get(rest)
            if hit and hit[2]:
                return UnitVal(_PREFIXES[pre] * hit[0], hit[1])
    return None


def _unknown(name: str) -> Any:
    return bad_input(f"Unknown unit {name!r}.", f"Unidad desconocida {name!r}.", unit=name)


def _resolve(name: str) -> UnitVal:
    u = lookup(name)
    if u is not None:
        return u
    m = re.fullmatch(r"([A-Za-z]+?)(-?\d)", name)  # "m2", "cm3": a unit followed by an exponent
    if m and (base := lookup(m.group(1))) is not None and base.offset is None:
        e = Fraction(int(m.group(2)))
        return UnitVal(base.factor ** int(e), dim_pow(base.dim, e))
    u = _pint_lookup(name)
    if u is not None:
        return u
    raise _unknown(name)


_TOK = re.compile(r"\s*(?:(?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?)|(?P<id>[A-Za-z_%][\w%]*)|(?P<op>\*\*|[*/^()+-]))")
_NORM = {"°C": "degC", "ºC": "degC", "℃": "degC", "°F": "degF", "ºF": "degF", "℉": "degF", "Ω": "ohm", "Å": "angstrom",
         "µ": "u", "μ": "u", "·": "*", "×": "*", "²": "^2", "³": "^3", "⁻¹": "^-1", "⁻²": "^-2", "⁻³": "^-3"}


class _UP:
    def __init__(self, text: str) -> None:
        for k, v in _NORM.items():
            text = text.replace(k, v)
        self.src = text
        self.toks: list[tuple[str, str]] = []
        pos = 0
        while pos < len(text):
            if not text[pos:].strip():
                break
            m = _TOK.match(text, pos)
            if not m:
                raise bad_input(f"Cannot read the unit text near {text[pos:pos + 8]!r}.",
                                f"No se puede leer el texto de la unidad cerca de {text[pos:pos + 8]!r}.")
            kind = "num" if m.group("num") else "id" if m.group("id") else "op"
            self.toks.append((kind, m.group(kind)))
            pos = m.end()
        self.i = 0

    def peek(self) -> tuple[str, str] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, str]:
        t = self.peek()
        if t is None:
            raise bad_input("The unit text ends unexpectedly.", "El texto de la unidad termina de forma inesperada.")
        self.i += 1
        return t

    def parse(self) -> UnitVal:
        if not self.toks:
            return UnitVal(1.0, ZERO)
        v = self.expr()
        if self.peek() is not None:
            raise bad_input(f"Unexpected {self.peek()[1]!r} in the unit text.",
                            f"Aparece {self.peek()[1]!r} inesperado en el texto de la unidad.")
        return v

    def expr(self) -> UnitVal:
        v = self.term()
        while (t := self.peek()) is not None:
            if t == ("op", "*"):
                self.take()
                v = _mul(v, self.term())
            elif t == ("op", "/"):
                self.take()
                v = _div(v, self.term())
            elif t[0] in ("id", "num") or t == ("op", "("):  # implicit product: "kg m"
                v = _mul(v, self.term())
            else:
                break
        return v

    def term(self) -> UnitVal:
        v = self.atom()
        t = self.peek()
        if t is not None and t[1] in ("^", "**"):
            self.take()
            v = _pow(v, self.exponent())
        return v

    def exponent(self) -> Fraction:
        t = self.take()
        sign = 1
        paren = False
        if t == ("op", "("):
            paren = True
            t = self.take()
        if t[1] in ("-", "+"):
            sign = -1 if t[1] == "-" else 1
            t = self.take()
        if t[0] != "num":
            raise bad_input("An exponent must be a number.", "Un exponente debe ser un número.")
        e = Fraction(t[1]).limit_denominator(100) * sign
        if paren:
            n = self.peek()
            if n == ("op", "/"):
                self.take()
                d = self.take()
                if d[0] != "num" or float(d[1]) == 0:
                    raise bad_input("Bad exponent.", "Exponente no válido.")
                e = e / Fraction(d[1])
            if self.take() != ("op", ")"):
                raise bad_input("Missing ')' in an exponent.", "Falta ')' en un exponente.")
        if abs(e) > MAX_EXP:
            raise bad_input("The exponent is too large.", "El exponente es demasiado grande.")
        return e

    def atom(self) -> UnitVal:
        t = self.take()
        if t == ("op", "("):
            v = self.expr()
            if self.take() != ("op", ")"):
                raise bad_input("Missing ')' in the unit text.", "Falta ')' en el texto de la unidad.")
            return v
        if t[0] == "num":
            return UnitVal(float(t[1]), ZERO)
        if t[0] == "id":
            return _resolve(t[1])
        raise bad_input(f"Unexpected {t[1]!r} in the unit text.", f"Aparece {t[1]!r} inesperado en el texto de la unidad.")


def _no_affine(*vs: UnitVal) -> None:
    if any(v.offset is not None for v in vs):
        raise bad_input("Temperature scales with an offset (degC, degF) cannot be combined with other units; use K for differences.",
                        "Las escalas de temperatura con desplazamiento (degC, degF) no se combinan con otras unidades; usa K para diferencias.")


def _mul(a: UnitVal, b: UnitVal) -> UnitVal:
    _no_affine(a, b)
    return UnitVal(a.factor * b.factor, dim_mul(a.dim, b.dim))


def _div(a: UnitVal, b: UnitVal) -> UnitVal:
    _no_affine(a, b)
    return UnitVal(a.factor / b.factor, dim_mul(a.dim, dim_pow(b.dim, Fraction(-1))))


def _pow(a: UnitVal, e: Fraction) -> UnitVal:
    if e != 1:
        _no_affine(a)
    return UnitVal(a.factor ** float(e), dim_pow(a.dim, e), a.offset if e == 1 else None)


def parse_unit(text: str) -> UnitVal:
    """Read a unit expression such as ``kg*m/s^2`` or ``W/(m^2*K)``."""
    if not isinstance(text, str) or len(text) > MAX_UNIT_CHARS:
        raise bad_input("The unit text is empty or too long.", "El texto de la unidad está vacío o es demasiado largo.")
    return _UP(text.strip()).parse()


def convert(values: list[float], src: UnitVal, dst: UnitVal, src_text: str, dst_text: str) -> list[float]:
    if src.dim != dst.dim:
        raise bad_input(
            f"Cannot convert {src_text!r} ({dim_name(src.dim)}) to {dst_text!r} ({dim_name(dst.dim)}): the dimensions differ.",
            f"No se puede convertir {src_text!r} ({dim_name(src.dim, 'es')}) a {dst_text!r} ({dim_name(dst.dim, 'es')}): las dimensiones son distintas.",
            from_dim=dim_text(src.dim), to_dim=dim_text(dst.dim))
    so, do = src.offset or 0.0, dst.offset or 0.0
    return [((v * src.factor + so) - do) / dst.factor for v in values]
