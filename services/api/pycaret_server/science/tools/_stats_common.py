"""Shared helpers of the stats tools: lazy imports, tolerant column reading and parameter factories.

Heavy libraries are imported inside functions so the API can import the catalog cheaply.
"""

from __future__ import annotations

import math
import re
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pycaret_server.science import params as pr
from pycaret_server.science.catalog import P, Param, opts
from pycaret_server.science.errors import bad_input, missing_dependency, numeric_failure
from pycaret_server.science.result import L

__all__ = [
    "L", "P", "opts", "pr", "bad_input", "numeric_failure", "np_", "st_", "sm_", "is_missing", "to_float", "cat",
    "names", "complete", "split_groups", "Design", "design", "caught", "g", "latex_name", "sf",
    "p_data", "p_col", "p_alpha", "p_alt", "p_seed", "ALT_OPTS",
]

ALT_OPTS = opts(("two-sided", "Two-sided", "Dos colas"), ("greater", "Greater", "Mayor"), ("less", "Less", "Menor"))


def np_() -> Any:
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        raise missing_dependency("numpy") from None
    return np


def st_() -> Any:
    try:
        from scipy import stats
    except ImportError:  # pragma: no cover
        raise missing_dependency("scipy") from None
    return stats


def sm_() -> Any:
    try:
        import statsmodels.api as sm
    except ImportError:  # pragma: no cover
        raise missing_dependency("statsmodels") from None
    return sm


def g(x: Any, nd: int = 4) -> str:
    """Short number text for sentences."""
    try:
        return f"{float(x):.{nd}g}"
    except (TypeError, ValueError):
        return str(x)


def sf(x: Any) -> float:
    """First element of anything array-like as a float (statsmodels returns 0-d / 1-d arrays here and there)."""
    np = np_()
    try:
        return float(np.asarray(x, dtype=float).ravel()[0])
    except (TypeError, ValueError, IndexError):
        return float("nan")


_TEX_BAD = re.compile(r"[^A-Za-z0-9 ]")


def latex_name(name: str) -> str:
    return "\\text{" + (_TEX_BAD.sub(" ", name).strip() or "x") + "}"


@contextmanager
def caught() -> Iterator[list[str]]:
    """Collect library warnings (convergence, ties...) as plain strings instead of printing them."""
    msgs: list[str] = []
    with warnings.catch_warnings(record=True) as rec:
        warnings.simplefilter("always")
        try:
            yield msgs
        finally:
            for w in rec:
                s = str(w.message).strip().splitlines()[0][:200] if str(w.message).strip() else ""
                if s and s not in msgs:
                    msgs.append(s)


def is_missing(x: Any) -> bool:
    if x is None:
        return True
    if isinstance(x, str):
        return x.strip() == "" or x.strip().lower() in ("na", "nan", "null", "none")
    if isinstance(x, float):
        return x != x
    return False


def to_float(x: Any) -> float | None:
    if isinstance(x, bool):
        return float(x)
    try:
        f = float(x.replace(",", ".")) if isinstance(x, str) else float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def cat(x: Any) -> str:
    if isinstance(x, float) and math.isfinite(x) and x == int(x):
        return str(int(x))
    return str(x).strip()


def names(p: dict[str, Any], key: str) -> list[str]:
    v = p.get(key)
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [s.strip() for s in v.split(",") if s.strip()]
    return [str(s) for s in v]


def complete(cols: dict[str, list[Any]], numeric: list[str], cats: list[str] | None = None) -> dict[str, list[Any]]:
    """Rows where every used column has a value. Numeric columns come back as floats, categorical as text."""
    cats = cats or []
    used = [*numeric, *[c for c in cats if c not in numeric]]
    if not used:
        raise bad_input("Choose at least one column.", "Elige al menos una columna.")
    for n in used:
        pr.column(cols, n)
    out: dict[str, list[Any]] = {n: [] for n in used}
    for i in range(len(cols[used[0]])):
        row: dict[str, Any] = {}
        ok = True
        for n in numeric:
            raw = cols[n][i]
            if is_missing(raw):
                ok = False
                break
            f = to_float(raw)
            if f is None:
                raise bad_input(f"The column {n!r} has a value that is not a number: {raw!r}.",
                                f"La columna {n!r} tiene un valor que no es un número: {raw!r}.", column=n)
            row[n] = f
        if ok:
            for n in cats:
                if n in row:
                    continue
                raw = cols[n][i]
                if is_missing(raw):
                    ok = False
                    break
                row[n] = cat(raw)
        if ok:
            for n, v in row.items():
                out[n].append(v)
    if not out[used[0]]:
        raise bad_input("There are no complete rows (every used column needs a value).",
                        "No hay filas completas (cada columna usada necesita un valor).")
    return out


def _sortkey(k: str) -> tuple[int, float, str]:
    try:
        return (0, float(k), k)
    except ValueError:
        return (1, 0.0, k)


def split_groups(values: list[float], labels: list[str], *, min_groups: int = 2, min_n: int = 1) -> dict[str, list[float]]:
    groups: dict[str, list[float]] = {}
    for v, lab in zip(values, labels, strict=True):
        groups.setdefault(lab, []).append(v)
    if len(groups) < min_groups:
        raise bad_input(f"The grouping column needs at least {min_groups} different groups (found {len(groups)}).",
                        f"La columna de grupos necesita al menos {min_groups} grupos distintos (hay {len(groups)}).")
    small = [k for k, v in groups.items() if len(v) < min_n]
    if small:
        raise bad_input(f"Every group needs at least {min_n} values; too small: {', '.join(small[:5])}.",
                        f"Cada grupo necesita al menos {min_n} valores; muy pequeños: {', '.join(small[:5])}.")
    return {k: groups[k] for k in sorted(groups, key=_sortkey)}


class Design:
    """A design matrix built by hand from numeric and categorical (dummy-coded) predictors."""

    def __init__(self, y: Any, X: Any, terms: list[str], xs: dict[str, Any], dropped: int, weights: Any, groups: Any) -> None:
        self.y, self.X, self.terms, self.xs, self.dropped, self.weights, self.groups = y, X, terms, xs, dropped, weights, groups


def design(cols: dict[str, list[Any]], y: str | None, xs: list[str], cats: list[str], *,
           weights: str | None = None, groups: str | None = None) -> Design:
    """Intercept + numeric ``xs`` + dummy columns of ``cats`` (first level is the reference)."""
    np = np_()
    xs = [x for x in xs if x not in cats]
    if not y:
        raise bad_input("Choose the response column (y).", "Elige la columna de respuesta (y).")
    if not xs and not cats:
        raise bad_input("Choose at least one predictor column.", "Elige al menos una columna predictora.")
    if y in xs or y in cats:
        raise bad_input("The response column cannot also be a predictor.",
                        "La columna de respuesta no puede ser también predictora.")
    num = [y, *xs, *([weights] if weights else [])]
    n_total = len(next(iter(cols.values())))
    d = complete(cols, num, [*cats, *([groups] if groups else [])])
    n = len(d[y])
    columns = [np.ones(n)]
    terms = ["Intercept"]
    for x in xs:
        columns.append(np.asarray(d[x], dtype=float))
        terms.append(x)
    for c in cats:
        levels = sorted(set(d[c]), key=_sortkey)
        if len(levels) < 2:
            raise bad_input(f"The categorical column {c!r} has a single level.",
                            f"La columna categórica {c!r} tiene un solo nivel.", column=c)
        if len(levels) > 30:
            raise bad_input(f"The categorical column {c!r} has more than 30 levels.",
                            f"La columna categórica {c!r} tiene más de 30 niveles.", column=c)
        for lv in levels[1:]:
            columns.append(np.asarray([1.0 if v == lv else 0.0 for v in d[c]]))
            terms.append(f"{c}[{lv}]")
    X = np.column_stack(columns)
    w = np.asarray(d[weights], dtype=float) if weights else None
    if w is not None and (w <= 0).any():
        raise bad_input("The weights must be positive.", "Los pesos deben ser positivos.")
    return Design(np.asarray(d[y], dtype=float), X, terms, {x: np.asarray(d[x], dtype=float) for x in xs},
                  n_total - n, w, d[groups] if groups else None)


# ---- parameter factories -------------------------------------------------------------------------------------------

def p_data(required: bool = True) -> Param:
    return P("data", "table", "Data", "Datos",
             "Your table: paste columns or pick a dataset. Rows with an empty cell in a column the test uses are left out.",
             "Tu tabla: pega columnas o elige un dataset. Las filas con una celda vacía en una columna que usa la prueba se omiten.",
             required=required)


def p_col(name: str, en: str, es: str, help_en: str, help_es: str, *, required: bool = True, multi: bool = False) -> Param:
    return P(name, "column", en, es, help_en, help_es, required=required, table_param="data", multi=multi)


def p_alpha(default: float = 0.05) -> Param:
    return P("alpha", "number", "Significance level (alpha)", "Nivel de significancia (alfa)",
             "Probability of a false alarm you accept; 0.05 is the usual choice. The confidence level of the intervals is 1 - alpha. "
             "Lower it (0.01) when a wrong claim is costly.",
             "Probabilidad de falsa alarma que aceptas; 0.05 es lo habitual. El nivel de confianza de los intervalos es 1 - alfa. "
             "Bájalo (0.01) cuando afirmar algo falso sale caro.",
             required=False, default=default, min=0.001, max=0.5)


def p_alt() -> Param:
    return P("alternative", "choice", "Alternative", "Alternativa",
             "Two-sided looks for any difference. Pick greater / less only if you decided the direction before seeing the data.",
             "Dos colas busca cualquier diferencia. Elige mayor / menor solo si decidiste la dirección antes de ver los datos.",
             required=False, default="two-sided", choices=ALT_OPTS)


def p_seed() -> Param:
    return P("seed", "integer", "Random seed", "Semilla aleatoria",
             "Fixes the random numbers so the same input gives the same result. Change it to see how much the answer moves.",
             "Fija los números aleatorios para que la misma entrada dé el mismo resultado. Cámbiala para ver cuánto se mueve la respuesta.",
             required=False, default=0, min=0, max=2**31 - 1)
