"""Period arithmetic for the time helpers: integer period ordinals and windows over them.

A period of a level (year, quarter, month, day) is an integer ordinal, consecutive across the
calendar (day: days since 1970-01-01). A window is ``[lo, hi]`` in ordinals for each output
period; helpers compose from the outermost to the innermost (see ``windows``).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.semantic.spec import SemanticError

EPOCH = date(1970, 1, 1)


def ordinals(s: pd.Series, level: str) -> pd.Series:
    """Float ordinals (NaN where the date is missing)."""
    y, m = s.dt.year, s.dt.month
    if level == "year":
        o = y
    elif level == "quarter":
        o = y * 4 + (m - 1) // 3
    elif level == "month":
        o = y * 12 + m - 1
    else:
        o = (s.dt.normalize() - pd.Timestamp(EPOCH)).dt.days
    return o.astype("float64").where(s.notna())


def to_date(level: str, o: int) -> date:
    """First day of the period."""
    if level == "year":
        return date(int(o), 1, 1)
    if level == "quarter":
        y, q = divmod(int(o), 4)
        return date(y, q * 3 + 1, 1)
    if level == "month":
        y, m = divmod(int(o), 12)
        return date(y, m + 1, 1)
    return EPOCH + timedelta(days=int(o))


def from_date(level: str, d: date) -> int:
    if level == "year":
        return d.year
    if level == "quarter":
        return d.year * 4 + (d.month - 1) // 3
    if level == "month":
        return d.year * 12 + d.month - 1
    return (d - EPOCH).days


def label(level: str, o: int) -> str:
    if level == "year":
        return str(int(o))
    if level == "quarter":
        y, q = divmod(int(o), 4)
        return f"{y}-Q{q + 1}"
    if level == "month":
        y, m = divmod(int(o), 12)
        return f"{y}-{m + 1:02d}"
    return to_date("day", o).isoformat()


def period_start(level: str, o: int) -> pd.Timestamp:
    return pd.Timestamp(to_date(level, o))


def _year_back(level: str, arr: np.ndarray) -> np.ndarray:
    out = []
    for o in arr:
        try:
            d = to_date(level, int(o))
            try:
                nd = d.replace(year=d.year - 1)
            except ValueError:  # 29 February
                nd = d.replace(year=d.year - 1, day=28)
            out.append(from_date(level, nd))
        except (ValueError, OverflowError):
            out.append(int(o))
    return np.asarray(out, dtype="int64")


def _start_of(target: str, level: str, arr: np.ndarray) -> np.ndarray:
    if target == level:
        return arr.copy()
    out = []
    for o in arr:
        try:
            d = to_date(level, int(o))
            if target == "year":
                sd = date(d.year, 1, 1)
            elif target == "quarter":
                sd = date(d.year, ((d.month - 1) // 3) * 3 + 1, 1)
            else:
                sd = date(d.year, d.month, 1)
            out.append(from_date(level, sd))
        except (ValueError, OverflowError):
            out.append(int(o))
    return np.asarray(out, dtype="int64")


def windows(level: str, chain: tuple[tuple, ...], grid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """``(lo, hi)`` ordinals of the window of every output period in ``grid``.

    ``chain`` lists the helpers outermost first. Composing them over a contiguous interval
    stays an interval: ``lo`` comes from the first period's window, ``hi`` from the last's.
    """
    lo = grid.astype("int64").copy()
    hi = lo.copy()
    for op in chain:
        kind = op[0]
        if kind == "shift":
            lo, hi = lo - op[1], hi - op[1]
        elif kind == "yoy":
            lo, hi = _year_back(level, lo), _year_back(level, hi)
        elif kind == "roll":
            lo = lo - (op[1] - 1)
        elif kind == "ytd":
            lo = _start_of("year", level, lo)
        elif kind == "qtd":
            if level == "year":
                raise SemanticError("grain_unsupported", "needs a finer period", function="qtd", level=level)
            lo = _start_of("quarter", level, lo)
        elif kind == "mtd":
            if level != "day":
                raise SemanticError("grain_unsupported", "needs daily periods", function="mtd", level=level)
            lo = _start_of("month", level, lo)
    return lo, hi


def describe_chain(chain: tuple[tuple, ...]) -> list[Any]:
    return [list(c) for c in chain]
