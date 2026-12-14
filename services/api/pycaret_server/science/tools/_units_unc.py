"""Uncertainty helpers: input reading, linear (GUM) propagation, Monte Carlo draws, significant figures."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pycaret_server.science import expr, params
from pycaret_server.science.errors import ToolError, bad_input, numeric_failure

MAX_VARS = 30
MAX_DRAWS = 200_000
DISTS = ("normal", "uniform", "triangular", "lognormal")


@dataclass
class Inputs:
    names: list[str]
    values: list[float]
    us: list[float]
    dists: list[str]
    expr: Any
    func: Any
    corr: list[list[float]]
    formula: str


def _fl(x: Any, what: str) -> float:
    try:
        v = float(str(x).replace(",", ".")) if isinstance(x, str) else float(x)
    except (TypeError, ValueError):
        raise bad_input(f"{what} must be a number.", f"{what} debe ser un número.") from None
    if not math.isfinite(v):
        raise bad_input(f"{what} must be finite.", f"{what} debe ser finito.")
    return v


def read_corr(p: dict[str, Any], n: int) -> list[list[float]]:
    rho = params.number(p, "correlation", 0.0, lo=-1.0, hi=1.0) or 0.0
    mat = p.get("correlation_matrix")
    if mat not in (None, "", []):
        if isinstance(mat, str):
            rows = [[_fl(c, "correlation_matrix") for c in r.replace(";", ",").split(",") if c.strip()]
                    for r in mat.strip().splitlines() if r.strip()]
        else:
            rows = [[_fl(c, "correlation_matrix") for c in r] for r in mat]
        if len(rows) != n or any(len(r) != n for r in rows):
            raise bad_input(f"The correlation matrix must be {n} x {n}.", f"La matriz de correlación debe ser {n} x {n}.")
        c = rows
    else:
        if n > 1 and rho < -1.0 / (n - 1) - 1e-12:
            raise bad_input("That common correlation is not possible for this many variables.",
                            "Esa correlación común no es posible con tantas variables.")
        c = [[1.0 if i == j else rho for j in range(n)] for i in range(n)]
    for i in range(n):
        if abs(c[i][i] - 1) > 1e-9:
            raise bad_input("The correlation matrix needs ones on its diagonal.", "La matriz de correlación necesita unos en la diagonal.")
        for j in range(n):
            if abs(c[i][j] - c[j][i]) > 1e-9 or abs(c[i][j]) > 1 + 1e-9:
                raise bad_input("The correlation matrix must be symmetric with entries in [-1, 1].",
                                "La matriz de correlación debe ser simétrica con valores en [-1, 1].")
    import numpy as np

    if n > 1 and np.linalg.eigvalsh(np.array(c)).min() < -1e-8:
        raise bad_input("The correlation matrix is not positive semi-definite.", "La matriz de correlación no es semidefinida positiva.")
    return c


def read_inputs(p: dict[str, Any], *, with_dist: bool = False) -> Inputs:
    import sympy as sp

    formula = params.text(p, "formula", required=True, max_len=1000) or ""
    cols = params.table(p, "variables", min_rows=1, max_rows=MAX_VARS)
    for need in ("name", "value", "u"):
        if need not in cols:
            raise bad_input(f"The variables table needs a '{need}' column.", f"La tabla de variables necesita la columna '{need}'.")
    names = [str(n).strip() for n in cols["name"]]
    if len(set(names)) != len(names):
        raise bad_input("Variable names must be unique.", "Los nombres de variable deben ser únicos.")
    for n in names:
        expr.symbol(n)
    values = [_fl(v, f"value of {n}") for n, v in zip(names, cols["value"], strict=True)]
    us = [_fl(u, f"u of {n}") for n, u in zip(names, cols["u"], strict=True)]
    if any(u < 0 for u in us):
        raise bad_input("A standard uncertainty cannot be negative.", "Una incertidumbre estándar no puede ser negativa.")
    dists = ["normal"] * len(names)
    if with_dist and "dist" in cols:
        dists = [str(d).strip().lower() or "normal" for d in cols["dist"]]
        for d in dists:
            if d not in DISTS:
                raise bad_input(f"Unknown distribution {d!r}; use normal, uniform, triangular or lognormal.",
                                f"Distribución desconocida {d!r}; usa normal, uniform, triangular o lognormal.")
    e = expr.parse(formula, symbols={n: sp.Symbol(n) for n in names})
    extra = [n for n in expr.free_names(e) if n not in names]
    if extra:
        raise bad_input("The formula uses variables that are not in the table: " + ", ".join(extra) + ".",
                        "La fórmula usa variables que no están en la tabla: " + ", ".join(extra) + ".")
    func = expr.to_callable(e, names)
    return Inputs(names, values, us, dists, e, func, read_corr(p, len(names)), formula)


def linear(inp: Inputs, k: float) -> dict[str, Any]:
    """GUM first-order propagation with optional correlation."""
    import numpy as np
    import sympy as sp

    def safe(fn: Any) -> float:
        try:
            with np.errstate(all="ignore"):
                return float(fn(*inp.values))
        except (ArithmeticError, ValueError, TypeError, OverflowError):
            return float("nan")

    f0 = safe(inp.func)
    if not math.isfinite(f0):
        raise numeric_failure("The formula is not defined at these values.", "La fórmula no está definida con esos valores.")
    syms = [sp.Symbol(n) for n in inp.names]
    sens = []
    for s in syms:
        d = sp.diff(inp.expr, s)
        v = safe(expr.to_callable(d, inp.names)) if d != 0 else 0.0
        if not math.isfinite(v):
            raise numeric_failure("A sensitivity coefficient is not finite at these values.",
                                  "Un coeficiente de sensibilidad no es finito con esos valores.")
        sens.append(v)
    su = np.array([s * u for s, u in zip(sens, inp.us, strict=True)])
    r = np.array(inp.corr)
    var = float(su @ r @ su)
    var = max(var, 0.0)
    uc = math.sqrt(var)
    contrib = su * (r @ su)  # sums to var
    pct = (contrib / var * 100.0) if var > 0 else np.zeros_like(contrib)
    return {"value": f0, "uc": uc, "U": k * uc, "k": k, "sens": sens, "su": [float(x) for x in su],
            "pct": [float(x) for x in pct]}


def draws(inp: Inputs, n: int, seed: int) -> Any:
    """``(n, nvars)`` samples; correlation through a Gaussian copula."""
    import numpy as np
    from scipy import stats

    rng = np.random.default_rng(seed)
    m = len(inp.names)
    z = rng.standard_normal((n, m))
    if m > 1:
        c = np.array(inp.corr)
        try:
            chol = np.linalg.cholesky(c + 1e-12 * np.eye(m))
        except np.linalg.LinAlgError:
            w, v = np.linalg.eigh(c)
            chol = v @ np.diag(np.sqrt(np.clip(w, 0, None)))
        z = z @ chol.T
    u01 = np.clip(stats.norm.cdf(z), 1e-12, 1 - 1e-12)
    out = np.empty((n, m))
    for j, (mu, u, d) in enumerate(zip(inp.values, inp.us, inp.dists, strict=True)):
        if u == 0:
            out[:, j] = mu
        elif d == "normal":
            out[:, j] = mu + u * z[:, j] if m == 1 else mu + u * stats.norm.ppf(u01[:, j])
        elif d == "uniform":
            a = u * math.sqrt(3)
            out[:, j] = mu - a + 2 * a * u01[:, j]
        elif d == "triangular":
            a = u * math.sqrt(6)
            out[:, j] = stats.triang.ppf(u01[:, j], 0.5, loc=mu - a, scale=2 * a)
        else:  # lognormal with the given mean and standard deviation
            if mu <= 0:
                raise bad_input("A lognormal variable needs a positive value.", "Una variable lognormal necesita un valor positivo.")
            s2 = math.log(1 + (u / mu) ** 2)
            out[:, j] = np.exp(math.log(mu) - s2 / 2 + math.sqrt(s2) * stats.norm.ppf(u01[:, j]))
    return out


def sig_round(value: float, u: float, digits: str) -> dict[str, Any]:
    """Round ``value`` and ``u`` to the proper decimal place and format them."""
    from decimal import ROUND_HALF_EVEN, Decimal

    if not (math.isfinite(value) and math.isfinite(u)) or u <= 0:
        raise bad_input("The uncertainty must be a positive number.", "La incertidumbre debe ser un número positivo.")
    e = math.floor(math.log10(u))
    nd = 2 if digits == "2" else 1
    if digits == "auto":
        lead = int(f"{u / 10 ** e:.6f}"[0])
        nd = 2 if lead == 1 else 1
    place = e - (nd - 1)
    q = Decimal(1).scaleb(place)
    ur = Decimal(repr(u)).quantize(q, rounding=ROUND_HALF_EVEN)
    if ur.adjusted() > e + 0 and nd == 1 and ur.adjusted() != e:  # 9.7 -> 10 changes the place
        place += 1
        q = Decimal(1).scaleb(place)
        ur = Decimal(repr(u)).quantize(q, rounding=ROUND_HALF_EVEN)
    vr = Decimal(repr(value)).quantize(q, rounding=ROUND_HALF_EVEN)
    dec = max(0, -place)
    vs = f"{vr:.{dec}f}"
    us = f"{ur:.{dec}f}"
    out: dict[str, Any] = {"value": float(vr), "u": float(ur), "plain": f"{vs} ± {us}", "decimals": dec, "place": place}
    if place <= 0:
        out["concise"] = f"{vs}({int(ur.scaleb(-place))})"
    else:
        out["concise"] = f"{vs}({int(ur)})"
    ex = int(math.floor(math.log10(abs(float(vr))))) if float(vr) != 0 else 0
    mant_dec = max(0, ex - place)
    scale = Decimal(1).scaleb(-ex)
    out["sci"] = f"({vr * scale:.{mant_dec}f} ± {ur * scale:.{mant_dec}f})e{ex:+d}".replace("e+", "e+")
    if place <= 0 or True:
        mu = int(round(float(ur) / 10 ** place))
        out["sci_concise"] = f"{vr * scale:.{mant_dec}f}({mu})e{ex:+d}"
    out["u_digits"] = nd
    return out


__all__ = ["DISTS", "MAX_DRAWS", "Inputs", "ToolError", "draws", "linear", "read_inputs", "sig_round"]
