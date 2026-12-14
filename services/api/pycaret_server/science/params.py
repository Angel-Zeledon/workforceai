"""Parameter readers for tools: coerce, bound and report in both languages.

Tools receive a plain ``dict`` (JSON). Always read it through these helpers so a bad value
becomes a coded, translated ``ToolError`` and never a traceback.
"""

from __future__ import annotations

import math
import re
from typing import Any

from pycaret_server.science.errors import ToolError, bad_input

MAX_LIST = 200_000


def _name(label: str) -> str:
    return f"'{label}'"


def number(p: dict[str, Any], name: str, default: float | None = None, *, lo: float | None = None,
           hi: float | None = None, required: bool = False) -> float | None:
    v = p.get(name)
    if v is None or v == "":
        if required and default is None:
            raise bad_input(f"{_name(name)} is required.", f"{_name(name)} es obligatorio.", name=name)
        return default
    try:
        x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        raise bad_input(f"{_name(name)} must be a number.", f"{_name(name)} debe ser un número.", name=name) from None
    if not math.isfinite(x):
        raise bad_input(f"{_name(name)} must be finite.", f"{_name(name)} debe ser finito.", name=name)
    if lo is not None and x < lo or hi is not None and x > hi:
        raise bad_input(
            f"{_name(name)} must be between {lo} and {hi}.",
            f"{_name(name)} debe estar entre {lo} y {hi}.",
            name=name,
        )
    return x


def integer(p: dict[str, Any], name: str, default: int | None = None, *, lo: int | None = None,
            hi: int | None = None, required: bool = False) -> int | None:
    x = number(p, name, None if default is None else float(default), lo=lo, hi=hi, required=required)
    if x is None:
        return None
    if x != int(x):
        raise bad_input(f"{_name(name)} must be a whole number.", f"{_name(name)} debe ser un entero.", name=name)
    return int(x)


def text(p: dict[str, Any], name: str, default: str | None = None, *, max_len: int = 4000,
         required: bool = False) -> str | None:
    v = p.get(name)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required and default is None:
            raise bad_input(f"{_name(name)} is required.", f"{_name(name)} es obligatorio.", name=name)
        return default
    s = str(v)
    if len(s) > max_len:
        raise ToolError("science_too_large", f"{_name(name)} is longer than {max_len} characters.",
                        f"{_name(name)} supera los {max_len} caracteres.", name=name, max=max_len)
    return s


def choice(p: dict[str, Any], name: str, options: list[str], default: str | None = None) -> str:
    v = p.get(name)
    if v is None or v == "":
        if default is None:
            raise bad_input(f"{_name(name)} is required.", f"{_name(name)} es obligatorio.", name=name)
        return default
    s = str(v)
    if s not in options:
        raise bad_input(
            f"{_name(name)} must be one of: {', '.join(options)}.",
            f"{_name(name)} debe ser uno de: {', '.join(options)}.",
            name=name,
        )
    return s


def boolean(p: dict[str, Any], name: str, default: bool = False) -> bool:
    v = p.get(name)
    if v is None or v == "":
        return default
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y", "si", "sí", "on")
    return bool(v)


_SPLIT = re.compile(r"[\s,;]+")


def numbers(p: dict[str, Any], name: str, *, min_len: int = 0, max_len: int = MAX_LIST,
            required: bool = False) -> list[float]:
    """A list of finite numbers from a JSON list or a string like ``"1, 2.5; 3"``."""
    v = p.get(name)
    if v is None or v == "" or v == []:
        if required or min_len:
            raise bad_input(f"{_name(name)} needs numbers.", f"{_name(name)} necesita números.", name=name)
        return []
    items = _SPLIT.split(v.strip()) if isinstance(v, str) else list(v)
    items = [i for i in items if i != ""]
    if len(items) > max_len:
        raise ToolError("science_too_large", f"{_name(name)} has more than {max_len} values.",
                        f"{_name(name)} tiene más de {max_len} valores.", name=name, max=max_len)
    out: list[float] = []
    for i in items:
        try:
            x = float(str(i).replace(",", ".")) if isinstance(i, str) else float(i)
        except (TypeError, ValueError):
            raise bad_input(f"{_name(name)} has a value that is not a number: {i!r}.",
                            f"{_name(name)} tiene un valor que no es un número: {i!r}.", name=name) from None
        if not math.isfinite(x):
            raise bad_input(f"{_name(name)} has a value that is not finite.",
                            f"{_name(name)} tiene un valor no finito.", name=name)
        out.append(x)
    if len(out) < min_len:
        raise bad_input(f"{_name(name)} needs at least {min_len} values.",
                        f"{_name(name)} necesita al menos {min_len} valores.", name=name, min=min_len)
    return out


def table(p: dict[str, Any], name: str = "data", *, min_rows: int = 0, max_rows: int = 1_000_000) -> dict[str, list[Any]]:
    """The inline columns of a ``table`` parameter: ``{"columns": {col: [values]}}`` (the API
    resolves ``dataset_id`` references into this shape before the tool runs). Returns ``{col: list}``."""
    v = p.get(name)
    cols = v.get("columns") if isinstance(v, dict) else None
    if not isinstance(cols, dict) or not cols:
        raise bad_input(f"{_name(name)} needs data columns.", f"{_name(name)} necesita columnas de datos.", name=name)
    out = {str(k): list(vals) for k, vals in cols.items() if isinstance(vals, (list, tuple))}
    if not out:
        raise bad_input(f"{_name(name)} needs data columns.", f"{_name(name)} necesita columnas de datos.", name=name)
    n = {len(c) for c in out.values()}
    if len(n) != 1:
        raise bad_input("The columns have different lengths.", "Las columnas tienen longitudes distintas.", name=name)
    rows = n.pop()
    if rows > max_rows:
        raise ToolError("science_too_large", f"The data has more than {max_rows} rows.",
                        f"Los datos tienen más de {max_rows} filas.", name=name, max=max_rows)
    if rows < min_rows:
        raise bad_input(f"The data needs at least {min_rows} rows.", f"Los datos necesitan al menos {min_rows} filas.",
                        name=name, min=min_rows)
    return out


def column(cols: dict[str, list[Any]], name: str | None, *, label: str = "column") -> list[Any]:
    if not name or name not in cols:
        raise bad_input(f"The {label} {name!r} is not in the data.", f"La {label} {name!r} no está en los datos.",
                        column=str(name))
    return cols[name]


def float_column(cols: dict[str, list[Any]], name: str | None, *, drop_missing: bool = True) -> list[float]:
    """A column as floats; empty / null cells are dropped (or raise when ``drop_missing`` is false)."""
    raw = column(cols, name)
    out: list[float] = []
    for x in raw:
        if x is None or x == "" or (isinstance(x, float) and math.isnan(x)):
            if drop_missing:
                continue
            raise bad_input(f"The column {name!r} has empty cells.", f"La columna {name!r} tiene celdas vacías.")
        try:
            f = float(str(x).replace(",", ".")) if isinstance(x, str) else float(x)
        except (TypeError, ValueError):
            raise bad_input(f"The column {name!r} has a value that is not a number: {x!r}.",
                            f"La columna {name!r} tiene un valor que no es un número: {x!r}.", column=str(name)) from None
        if math.isfinite(f):
            out.append(f)
    return out
