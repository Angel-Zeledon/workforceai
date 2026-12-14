"""Numerical helpers of the signal tools (NumPy/SciPy imported lazily by the callers)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pycaret_server.science import params as prm
from pycaret_server.science.errors import bad_input
from pycaret_server.science.result import L

MAX_POINTS = 2_000_000
PLOT_POINTS = 6000
TABLE_ROWS = 5000


@dataclass
class Sig:
    x: Any
    y: Any
    dx: float  # median step of x (positive: x is sorted ascending)
    fs: float  # samples per x unit
    n: int
    warnings: list[Any] = field(default_factory=list)
    has_x: bool = True


def to_array(np: Any, raw: list[Any], name: str) -> Any:
    try:
        return np.asarray(raw, dtype=float)
    except (TypeError, ValueError):
        out = []
        for v in raw:
            if v is None or v == "":
                out.append(float("nan"))
                continue
            try:
                out.append(float(str(v).replace(",", ".")) if isinstance(v, str) else float(v))
            except (TypeError, ValueError):
                raise bad_input(f"The column {name!r} has a value that is not a number: {v!r}.",
                                f"La columna {name!r} tiene un valor que no es un número: {v!r}.", column=name) from None
        return np.asarray(out, dtype=float)


def load_xy(p: dict[str, Any], *, need_x: bool = True, y_name: str = "y", min_n: int = 5, max_n: int = MAX_POINTS,
            data: str = "data") -> Sig:
    import numpy as np

    cols = prm.table(p, data, min_rows=min_n, max_rows=max_n)
    yname = prm.text(p, y_name, required=True, max_len=200)
    y = to_array(np, prm.column(cols, yname), str(yname))
    xname = prm.text(p, "x", max_len=200)
    warns: list[Any] = []
    if xname:
        x = to_array(np, prm.column(cols, xname), str(xname))
        ok = np.isfinite(x) & np.isfinite(y)
        if not ok.all():
            warns.append(L(f"{int((~ok).sum())} rows with empty or non-numeric cells were dropped.",
                           f"Se descartaron {int((~ok).sum())} filas con celdas vacías o no numéricas."))
        x, y = x[ok], y[ok]
        if len(x) < min_n:
            raise bad_input(f"At least {min_n} valid points are needed.", f"Se necesitan al menos {min_n} puntos válidos.")
        if len(x) > 1 and np.any(np.diff(x) < 0):
            o = np.argsort(x, kind="stable")
            x, y = x[o], y[o]
            warns.append(L("x was not ascending: the data were sorted by x.", "x no era ascendente: los datos se ordenaron por x."))
        d = np.diff(x)
        dx = float(np.median(d))
        if not dx > 0:
            raise bad_input("x has repeated values: it needs distinct, increasing values.", "x tiene valores repetidos: necesita valores distintos y crecientes.")
        fs_user = prm.number(p, "sample_rate", lo=1e-300)
        fs = fs_user if fs_user else 1.0 / dx
        if float(np.std(d)) > 0.01 * dx and not fs_user:
            warns.append(L("x is not evenly spaced: methods that assume a uniform step are approximate (resample first for best results).",
                           "x no está igualmente espaciado: los métodos que suponen paso uniforme son aproximados (remuestrea antes para mejor resultado)."))
        return Sig(x, y, dx, fs, len(x), warns, True)
    if need_x:
        raise bad_input("Choose the x column.", "Elige la columna x.", name="x")
    ok = np.isfinite(y)
    if not ok.all():
        warns.append(L(f"{int((~ok).sum())} empty or non-numeric values were dropped.",
                       f"Se descartaron {int((~ok).sum())} valores vacíos o no numéricos."))
        y = y[ok]
    fs = prm.number(p, "sample_rate", 1.0, lo=1e-300) or 1.0
    if prm.number(p, "sample_rate") is None:
        warns.append(L("No x column or sample rate: a rate of 1 per sample was assumed.",
                       "Sin columna x ni frecuencia de muestreo: se supuso una tasa de 1 por muestra."))
    n = len(y)
    if n < min_n:
        raise bad_input(f"At least {min_n} valid points are needed.", f"Se necesitan al menos {min_n} puntos válidos.")
    return Sig(np.arange(n) / fs, y, 1.0 / fs, fs, n, warns, False)


def plot_idx(np: Any, y0: Any, limit: int = PLOT_POINTS) -> Any:
    """Indices that thin ``y0`` to about ``limit`` points keeping each bucket's min and max (peaks survive)."""
    n = len(y0)
    if n <= limit:
        return np.arange(n)
    nb = max(1, limit // 2)
    edges = np.linspace(0, n, nb + 1).astype(int)
    idx: list[int] = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        if b <= a:
            continue
        seg = y0[a:b]
        i1, i2 = a + int(np.argmin(seg)), a + int(np.argmax(seg))
        idx.extend((i1,) if i1 == i2 else sorted((i1, i2)))
    return np.asarray(idx, dtype=int)


def thin_rows(np: Any, n: int, limit: int = TABLE_ROWS) -> Any:
    if n <= limit:
        return np.arange(n)
    return np.unique(np.linspace(0, n - 1, limit).astype(int))


def thin_note(n: int, kept: int) -> Any:
    if kept >= n:
        return None
    return L(f"Evenly thinned from {n} to {kept} rows for display.", f"Reducida de {n} a {kept} filas para mostrarla, con paso uniforme.")


def als_baseline(np: Any, y: Any, lam: float, p: float, niter: int) -> Any:
    """Asymmetric least squares baseline (Eilers and Boelens, 2005) with a sparse pentadiagonal solve."""
    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    n = len(y)
    d = sparse.diags([1.0, -2.0, 1.0], [0, -1, -2], shape=(n, n - 2))
    dd = lam * d.dot(d.transpose())
    w = np.ones(n)
    z = y
    for _ in range(niter):
        z = spsolve((sparse.spdiags(w, 0, n, n) + dd).tocsc(), w * y)
        w_new = p * (y > z) + (1 - p) * (y < z)
        if np.array_equal(w_new, w):
            break
        w = w_new
    return np.asarray(z)


def poly_baseline(np: Any, x: Any, y: Any, degree: int, iterations: int) -> Any:
    """Polynomial baseline by iterative clipping: the signal is clipped to the fit until it settles."""
    xs = (x - x.mean()) / (np.ptp(x) / 2 or 1.0)
    work = y.astype(float).copy()
    fit = work
    scale = float(np.std(y)) or 1.0
    for _ in range(iterations):
        coef = np.polynomial.polynomial.polyfit(xs, work, degree)
        fit = np.polynomial.polynomial.polyval(xs, coef)
        new = np.minimum(work, fit)
        if float(np.max(np.abs(new - work))) < 1e-4 * scale:
            break
        work = new
    return fit


def rolling_min_baseline(np: Any, y: Any, window: int) -> Any:
    from scipy.ndimage import minimum_filter1d, uniform_filter1d

    w = max(3, min(window, len(y)))
    return uniform_filter1d(minimum_filter1d(y, w, mode="nearest"), w, mode="nearest")


def range_mask(np: Any, x: Any, lo: float | None, hi: float | None) -> Any:
    m = np.ones(len(x), dtype=bool)
    if lo is not None:
        m &= x >= lo
    if hi is not None:
        m &= x <= hi
    return m


def trapezoid(np: Any, y: Any, x: Any) -> float:
    if len(x) < 2:
        return 0.0
    return float(np.sum((x[1:] - x[:-1]) * (y[1:] + y[:-1]) / 2.0))
