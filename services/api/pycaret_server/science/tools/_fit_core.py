"""Curve-fitting engine: model library, initial guesses, bounded fit with fixed parameters, statistics, bands.

SciPy / NumPy are imported inside the functions so importing this module stays cheap.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.science import expr, params
from pycaret_server.science.errors import ToolError, bad_input, numeric_failure

MAX_POINTS = 20_000
R_GAS = 8.314462618  # J/(mol K), CODATA exact since 2019
INF = float("inf")


@dataclass
class Model:
    id: str
    names: list[str]
    func: Callable[..., Any]
    latex: Any  # template with @name tokens, or a callable(values dict) -> str
    guess: Callable[[Any, Any], list[float]]
    lower: list[float] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)
    title: tuple[str, str] = ("", "")

    def __post_init__(self) -> None:
        if not self.lower:
            self.lower = [-INF] * len(self.names)
        if not self.upper:
            self.upper = [INF] * len(self.names)


NO_CONVERGE_EN = "The fit did not converge. Try better initial guesses (p0), tighter bounds, fewer parameters or a simpler model."
NO_CONVERGE_ES = "El ajuste no convergió. Prueba mejores valores iniciales (p0), límites más estrechos, menos parámetros o un modelo más simple."


def _loglin(x: Any, y: Any) -> tuple[float, float] | None:
    import numpy as np

    m = y > 0
    if m.sum() < 2:
        return None
    s, i = np.polyfit(x[m], np.log(y[m]), 1)
    return float(s), float(i)


def _half_width(x: Any, y: Any, base: float = 0.0) -> float:
    import numpy as np

    top = float(y.max())
    half = base + (top - base) / 2
    above = x[y >= half]
    w = float(above.max() - above.min()) if len(above) > 1 else 0.0
    return w if w > 0 else float((x.max() - x.min()) / 6) or 1.0


def _build() -> dict[str, Model]:
    import numpy as np

    def g_lin(x, y):
        s, i = np.polyfit(x, y, 1)
        return [float(s), float(i)]

    def g_expdec(x, y):
        ll = _loglin(x, y)
        span = float(x.max() - x.min()) or 1.0
        if ll and ll[0] < 0:
            return [math.exp(ll[1]), -ll[0]]
        return [float(y[0]) or 1.0, 3 / span]

    def g_exprise(x, y):
        span = float(x.max() - x.min()) or 1.0
        a = float(y.max() * 1.05) if y.max() > 0 else float(y.min() * 1.05)
        a = a or 1.0
        z = 1 - y / a
        m = z > 0.05
        if m.sum() >= 2:
            s, _ = np.polyfit(x[m], np.log(z[m]), 1)
            if s < 0:
                return [a, -float(s)]
        return [a, 3 / span]

    def g_expoff(x, y):
        c = float(y[-1])
        yy = y - c
        ll = _loglin(x, np.abs(yy) * np.sign(yy[0] or 1) * 1.0) if abs(yy[0]) > 0 else None
        span = float(x.max() - x.min()) or 1.0
        if ll and ll[0] < 0:
            return [float(yy[0]) or 1.0, -ll[0], c]
        return [float(yy[0]) or 1.0, 3 / span, c]

    def g_bi(x, y):
        span = float(x.max() - x.min()) or 1.0
        a = float(y[0]) / 2 or 1.0
        return [a, 8 / span, a, 0.5 / span]

    def g_pow(x, y):
        m = (x > 0) & (y > 0)
        if m.sum() >= 2:
            b, la = np.polyfit(np.log(x[m]), np.log(y[m]), 1)
            return [math.exp(la), float(b)]
        return [1.0, 1.0]

    def g_log(x, y):
        m = x > 0
        if m.sum() >= 2:
            b, a = np.polyfit(np.log(x[m]), y[m], 1)
            return [float(a), float(b)]
        return [float(y.mean()), 1.0]

    def peak_guess(x, y):
        i = int(np.argmax(y))
        return float(y[i]), float(x[i])

    def g_gauss(x, y):
        a, mu = peak_guess(x, y)
        return [a, mu, _half_width(x, y) / 2.355]

    def g_lor(x, y):
        a, mu = peak_guess(x, y)
        return [a, mu, _half_width(x, y) / 2]

    def g_pv(x, y):
        a, mu = peak_guess(x, y)
        return [a, mu, _half_width(x, y), 0.5]

    def g_gbase(x, y):
        c = float(np.percentile(y, 10))
        yy = y - c
        a, mu = peak_guess(x, yy)
        return [a, mu, _half_width(x, yy) / 2.355, c]

    def g_sig(x, y):
        b = float(y.min())
        top = float(y.max()) - b or 1.0
        inc = float(np.corrcoef(x, y)[0, 1]) >= 0 if len(x) > 2 else True
        mid = b + top / 2
        x0 = float(x[int(np.argmin(np.abs(y - mid)))])
        span = float(x.max() - x.min()) or 1.0
        return [top, (4 / span) * (1 if inc else -1), x0, b]

    def g_hill(x, y):
        vm = float(y.max()) * 1.05 or 1.0
        k = float(x[int(np.argmin(np.abs(y - vm / 2)))]) or float(np.median(x)) or 1.0
        return [vm, abs(k), 1.0]

    def g_mm(x, y):
        m = (x > 0) & (y > 0)
        if m.sum() >= 3:
            s, i = np.polyfit(1 / x[m], 1 / y[m], 1)
            if i > 0 and s > 0:
                return [1 / float(i), float(s / i)]
        return [float(y.max()) * 1.2 or 1.0, float(np.median(x)) or 1.0]

    def g_arr(x, y):
        m = (x > 0) & (y > 0)
        if m.sum() >= 2:
            s, i = np.polyfit(1 / x[m], np.log(y[m]), 1)
            return [math.exp(i), float(-s * R_GAS)]
        return [1.0, 5e4]

    def g_lang(x, y):
        m = (x > 0) & (y > 0)
        if m.sum() >= 3:
            s, i = np.polyfit(x[m], x[m] / y[m], 1)
            if s > 0 and i > 0:
                return [1 / float(s), float(s / i)]
        return [float(y.max()) * 1.1 or 1.0, 1 / (float(np.median(x)) or 1.0)]

    def g_boltz(x, y):
        span = float(x.max() - x.min()) or 1.0
        return [float(y[0]), float(y[-1]), float((x.max() + x.min()) / 2), span / 10]

    def g_sine(x, y):
        span = float(x.max() - x.min()) or 1.0
        c = float(y.mean())
        yy = y - c
        best = (INF, 1 / span)
        for f in np.linspace(0.5 / span, min(0.5 * len(x) / span, 50 / span), 600):
            B = np.stack([np.sin(2 * np.pi * f * x), np.cos(2 * np.pi * f * x)], axis=1)
            co, *_ = np.linalg.lstsq(B, yy, rcond=None)
            sse = float(((yy - B @ co) ** 2).sum())
            if sse < best[0]:
                best = (sse, float(f), co)  # type: ignore[assignment]
        f = best[1]
        co = best[2] if len(best) > 2 else [1.0, 0.0]  # type: ignore[misc]
        return [float(math.hypot(co[0], co[1])) or 1.0, float(f), float(math.atan2(co[1], co[0])), c]

    ln2_4 = 4 * math.log(2)
    lib = [
        Model("linear", ["m", "b"], lambda x, m, b: m * x + b, "y = @m\\,x + @b", g_lin, title=("Straight line", "Recta")),
        Model("exp_decay", ["A", "k"], lambda x, A, k: A * np.exp(-k * x), "y = @A\\,e^{-@k\\,x}", g_expdec, title=("Exponential decay", "Decaimiento exponencial")),
        Model("exp_rise", ["A", "k"], lambda x, A, k: A * (1 - np.exp(-k * x)), "y = @A\\,(1-e^{-@k\\,x})", g_exprise, title=("Exponential rise", "Crecimiento exponencial")),
        Model("exp_offset", ["A", "k", "C"], lambda x, A, k, C: A * np.exp(-k * x) + C, "y = @A\\,e^{-@k\\,x} + @C", g_expoff, title=("Exponential + offset", "Exponencial + desplazamiento")),
        Model("biexponential", ["A1", "k1", "A2", "k2"], lambda x, A1, k1, A2, k2: A1 * np.exp(-k1 * x) + A2 * np.exp(-k2 * x),
              "y = @A1\\,e^{-@k1\\,x} + @A2\\,e^{-@k2\\,x}", g_bi, title=("Bi-exponential", "Bi-exponencial")),
        Model("power", ["a", "b"], lambda x, a, b: a * np.power(x, b), "y = @a\\,x^{@b}", g_pow, title=("Power law", "Ley de potencia")),
        Model("logarithmic", ["a", "b"], lambda x, a, b: a + b * np.log(x), "y = @a + @b\\,\\ln x", g_log, title=("Logarithmic", "Logarítmico")),
        Model("gaussian", ["A", "mu", "sigma"], lambda x, A, mu, s: A * np.exp(-((x - mu) ** 2) / (2 * s ** 2)),
              "y = @A\\,\\exp\\left(-\\frac{(x-@mu)^2}{2\\,(@sigma)^2}\\right)", g_gauss, [-INF, -INF, 1e-12], [INF, INF, INF], ("Gaussian", "Gaussiana")),
        Model("lorentzian", ["A", "x0", "gamma"], lambda x, A, x0, g: A * g ** 2 / ((x - x0) ** 2 + g ** 2),
              "y = \\frac{@A\\,(@gamma)^2}{(x-@x0)^2 + (@gamma)^2}", g_lor, [-INF, -INF, 1e-12], [INF, INF, INF], ("Lorentzian", "Lorentziana")),
        Model("pseudo_voigt", ["A", "x0", "w", "eta"],
              lambda x, A, x0, w, eta: A * (eta / (1 + ((x - x0) / (w / 2)) ** 2) + (1 - eta) * np.exp(-ln2_4 * ((x - x0) / w) ** 2)),
              "y = @A\\left[@eta\\,L(x) + (1-@eta)\\,G(x)\\right],\\; w=@w,\\; x_0=@x0", g_pv, [-INF, -INF, 1e-12, 0.0], [INF, INF, INF, 1.0],
              ("Pseudo-Voigt", "Pseudo-Voigt")),
        Model("gaussian_baseline", ["A", "mu", "sigma", "C"], lambda x, A, mu, s, C: A * np.exp(-((x - mu) ** 2) / (2 * s ** 2)) + C,
              "y = @A\\,\\exp\\left(-\\frac{(x-@mu)^2}{2\\,(@sigma)^2}\\right) + @C", g_gbase, [-INF, -INF, 1e-12, -INF], [INF] * 4,
              ("Gaussian + baseline", "Gaussiana + línea base")),
        Model("sigmoid", ["L", "k", "x0", "b"], lambda x, L_, k, x0, b: b + L_ / (1 + np.exp(-np.clip(k * (x - x0), -700, 700))),
              "y = @b + \\frac{@L}{1+e^{-@k\\,(x-@x0)}}", g_sig, title=("Sigmoid (logistic)", "Sigmoide (logística)")),
        Model("hill", ["Vmax", "K", "n"], lambda x, V, K, n: V * np.power(x, n) / (K ** n + np.power(x, n)),
              "y = \\frac{@Vmax\\,x^{@n}}{(@K)^{@n} + x^{@n}}", g_hill, [-INF, 1e-12, 1e-6], [INF, INF, 50.0], ("Hill equation", "Ecuación de Hill")),
        Model("michaelis_menten", ["Vmax", "Km"], lambda x, V, K: V * x / (K + x), "y = \\frac{@Vmax\\,x}{@Km + x}", g_mm, title=("Michaelis-Menten", "Michaelis-Menten")),
        Model("arrhenius", ["A", "Ea"], lambda x, A, Ea: A * np.exp(-Ea / (R_GAS * x)), "k = @A\\,\\exp\\left(-\\frac{@Ea}{R\\,T}\\right)", g_arr,
              [-INF, -INF], [INF, INF], ("Arrhenius (T in K, Ea in J/mol)", "Arrhenius (T en K, Ea en J/mol)")),
        Model("langmuir", ["qmax", "K"], lambda x, q, K: q * K * x / (1 + K * x), "q = \\frac{@qmax\\,@K\\,x}{1 + @K\\,x}", g_lang, title=("Langmuir isotherm", "Isoterma de Langmuir")),
        Model("boltzmann", ["A1", "A2", "x0", "dx"], lambda x, A1, A2, x0, dx: A2 + (A1 - A2) / (1 + np.exp(np.clip((x - x0) / dx, -700, 700))),
              "y = @A2 + \\frac{@A1 - @A2}{1+e^{(x-@x0)/@dx}}", g_boltz, [-INF, -INF, -INF, 1e-12], [INF] * 4, ("Boltzmann", "Boltzmann")),
        Model("sine_offset", ["A", "f", "phi", "C"], lambda x, A, f, phi, C: A * np.sin(2 * np.pi * f * x + phi) + C,
              "y = @A\\,\\sin(2\\pi\\,@f\\,x + @phi) + @C", g_sine, [-INF, 1e-12, -INF, -INF], [INF] * 4, ("Sine + offset", "Seno + desplazamiento")),
    ]
    return {m.id: m for m in lib}


_LIB: dict[str, Model] | None = None


def library() -> dict[str, Model]:
    global _LIB  # noqa: PLW0603
    if _LIB is None:
        _LIB = _build()
    return _LIB


MODEL_IDS = ["linear", "polynomial", "exp_decay", "exp_rise", "exp_offset", "biexponential", "power", "logarithmic", "gaussian", "lorentzian",
             "pseudo_voigt", "gaussian_baseline", "sigmoid", "hill", "michaelis_menten", "arrhenius", "langmuir", "boltzmann", "sine_offset", "custom"]


def polynomial(deg: int) -> Model:
    import numpy as np

    names = [f"c{i}" for i in range(deg + 1)]

    def f(x: Any, *c: float) -> Any:
        return sum(ci * x ** i for i, ci in enumerate(c)) + 0 * x

    def g(x: Any, y: Any) -> list[float]:
        return [float(v) for v in np.polyfit(x, y, deg)[::-1]]

    tpl = "y = " + " + ".join(f"@c{i}" + ("" if i == 0 else "\\,x" if i == 1 else f"\\,x^{{{i}}}") for i in range(deg + 1))
    return Model(f"polynomial:{deg}", names, f, tpl, g, title=(f"Polynomial (degree {deg})", f"Polinomio (grado {deg})"))


def custom_model(text: str) -> Model:
    import sympy as sp

    e = expr.parse(text)
    free = expr.free_names(e)
    if "x" not in free:
        raise bad_input("A custom formula must use the variable x.", "Una fórmula personalizada debe usar la variable x.")
    names = [n for n in free if n != "x"]
    if not names:
        raise bad_input("A custom formula needs at least one parameter besides x.", "Una fórmula personalizada necesita al menos un parámetro además de x.")
    if len(names) > 12:
        raise bad_input("At most 12 parameters.", "Máximo 12 parámetros.")
    for n in ["x", *names]:
        expr.symbol(n)
    fn = expr.to_callable(e, ["x", *names])

    def latex(vals: dict[str, float]) -> str:
        sub = {sp.Symbol(n): sp.Float(f"{vals[n]:.4g}") for n in names}
        return "y = " + sp.latex(e.subs(sub))

    return Model("custom", names, lambda x, *p: fn(x, *p) + 0 * x, latex, lambda x, y: [1.0] * len(names), title=("Custom formula", "Fórmula personalizada"))


def get_model(p: dict[str, Any], key: str = "model", default: str = "linear") -> Model:
    mid = params.choice(p, key, MODEL_IDS, default)
    return resolve(mid, p)


def resolve(mid: str, p: dict[str, Any]) -> Model:
    if mid == "custom":
        return custom_model(params.text(p, "expression", required=True, max_len=1000) or "")
    if mid == "polynomial" or mid.startswith("polynomial:"):
        deg = int(mid.split(":")[1]) if ":" in mid else (params.integer(p, "degree", 2, lo=1, hi=9) or 2)
        if not 1 <= deg <= 9:
            raise bad_input("Polynomial degree must be 1 to 9.", "El grado del polinomio debe ser de 1 a 9.")
        return polynomial(deg)
    lib = library()
    if mid not in lib:
        raise bad_input(f"Unknown model {mid!r}.", f"Modelo desconocido {mid!r}.")
    return lib[mid]


# ---------------------------------------------------------------- data


def read_xy(p: dict[str, Any], *, sigma: bool = True, max_rows: int = MAX_POINTS) -> tuple[Any, Any, Any]:
    import numpy as np

    cols = params.table(p, "data", min_rows=3, max_rows=max_rows)
    xn, yn = params.text(p, "x", required=True, max_len=100), params.text(p, "y", required=True, max_len=100)
    sn = params.text(p, "sigma", None, max_len=100) if sigma else None
    xr, yr = params.column(cols, xn), params.column(cols, yn)
    sr = params.column(cols, sn, label="sigma column") if sn else None
    xs, ys, ss = [], [], []
    for i in range(len(xr)):
        try:
            a, b = (float(str(v).replace(",", ".")) for v in (xr[i], yr[i]))
            s = float(str(sr[i]).replace(",", ".")) if sr is not None else 1.0
        except (TypeError, ValueError):
            continue
        if math.isfinite(a) and math.isfinite(b) and math.isfinite(s):
            if sr is not None and s <= 0:
                raise bad_input("Sigma values must be positive.", "Los valores de sigma deben ser positivos.")
            xs.append(a)
            ys.append(b)
            ss.append(s)
    if len(xs) < 3:
        raise bad_input("At least 3 complete (x, y) rows are needed.", "Se necesitan al menos 3 filas (x, y) completas.")
    order = np.argsort(np.array(xs), kind="stable")
    x, y, s = np.array(xs)[order], np.array(ys)[order], np.array(ss)[order]
    return x, y, (s if sr is not None else None)


_ASSIGN = re.compile(r"\s*([A-Za-z_]\w*)\s*[=:]\s*([^,;\n]+)")


def _val(s: str, what: str) -> float:
    t = s.strip().lower()
    if t in ("inf", "+inf", "infinity", "none", ""):
        return INF
    if t in ("-inf", "-infinity"):
        return -INF
    try:
        return float(t.replace(",", "."))
    except ValueError:
        raise bad_input(f"{what}: {s.strip()!r} is not a number.", f"{what}: {s.strip()!r} no es un número.") from None


def parse_assign(text: str | None, names: list[str], what: str) -> dict[str, float]:
    out: dict[str, float] = {}
    if not text:
        return out
    rest = _ASSIGN.sub("", text)
    if re.sub(r"[\s,;]", "", rest):
        raise bad_input(f"{what} must look like 'A=1, k=0.5'.", f"{what} debe verse como 'A=1, k=0.5'.")
    for m in _ASSIGN.finditer(text):
        n = m.group(1)
        if n not in names:
            raise bad_input(f"{what}: {n!r} is not a parameter of the model ({', '.join(names)}).", f"{what}: {n!r} no es un parámetro del modelo ({', '.join(names)}).")
        v = _val(m.group(2), what)
        if not math.isfinite(v):
            raise bad_input(f"{what}: {n} must be finite.", f"{what}: {n} debe ser finito.")
        out[n] = v
    return out


def parse_bounds(text: str | None, names: list[str]) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for line in (text or "").replace(";", "\n").splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.fullmatch(r"([A-Za-z_]\w*)\s*[:=]\s*([^,]*),\s*(.*)", line)
        if not m:
            raise bad_input(f"Bounds look like 'k: 0, 10' (one parameter per line); got {line!r}.", f"Los límites se escriben 'k: 0, 10' (un parámetro por línea); recibí {line!r}.")
        n = m.group(1)
        if n not in names:
            raise bad_input(f"Bounds: {n!r} is not a parameter of the model ({', '.join(names)}).", f"Límites: {n!r} no es un parámetro del modelo ({', '.join(names)}).")
        lo = -INF if m.group(2).strip() == "" else _val(m.group(2), "Bounds")
        hi = _val(m.group(3), "Bounds")
        lo = -INF if lo == INF else lo
        if lo >= hi:
            raise bad_input(f"Bounds of {n}: the lower limit must be below the upper limit.", f"Límites de {n}: el inferior debe ser menor que el superior.")
        out[n] = (lo, hi)
    return out


# ------------------------------------------------------------------ fit


@dataclass
class Fit:
    model: Model
    names: list[str]
    values: Any
    se: Any  # NaN for fixed or undetermined
    free: list[int]
    cov: Any  # free x free (may contain inf)
    n: int
    k: int
    dof: int
    rss: float
    chi2: float | None
    r2: float
    adj_r2: float | None
    rmse: float
    aic: float
    aicc: float | None
    bic: float
    resid: Any
    yfit: Any
    weighted: bool
    warnings: list[Any]

    def call(self, x: Any, vals: Any = None) -> Any:
        import numpy as np

        return np.asarray(self.model.func(x, *(self.values if vals is None else vals)), dtype=float)


def _stats(model: Model, x: Any, y: Any, sig: Any, vals: Any, k: int) -> dict[str, Any]:
    import numpy as np

    n = len(y)
    yfit = np.asarray(model.func(x, *vals), dtype=float)
    res = y - yfit
    rss = float(res @ res)
    chi2 = float(((res / sig) ** 2).sum()) if sig is not None else None
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - rss / sst if sst > 0 else 1.0
    dof = n - k
    adj = 1 - (1 - r2) * (n - 1) / dof if dof > 0 else None
    ll = chi2 if chi2 is not None else n * math.log(max(rss, 1e-300) / n)
    aic = ll + 2 * k
    aicc = aic + 2 * k * (k + 1) / (n - k - 1) if n - k - 1 > 0 else None
    bic = ll + k * math.log(n)
    return {"yfit": yfit, "res": res, "rss": rss, "chi2": chi2, "r2": r2, "adj": adj, "rmse": math.sqrt(rss / n), "aic": aic, "aicc": aicc, "bic": bic, "dof": dof}


def fit_model(model: Model, x: Any, y: Any, sig: Any = None, *, p0: dict[str, float] | None = None, bounds: dict[str, tuple[float, float]] | None = None,
              fixed: dict[str, float] | None = None, absolute_sigma: bool = True, seed: int = 1) -> Fit:
    import warnings

    import numpy as np
    from scipy.optimize import OptimizeWarning, curve_fit

    names = model.names
    fixed = fixed or {}
    free = [i for i, nme in enumerate(names) if nme not in fixed]
    if not free:
        raise bad_input("Every parameter is fixed; leave at least one free.", "Todos los parámetros están fijos; deja al menos uno libre.")
    if len(x) <= len(free):
        raise bad_input(f"Need more points ({len(x)}) than free parameters ({len(free)}).", f"Se necesitan más puntos ({len(x)}) que parámetros libres ({len(free)}).")
    guess = [float(v) for v in model.guess(x, y)]
    start = np.array([(p0 or {}).get(nme, guess[i]) for i, nme in enumerate(names)], dtype=float)
    lo = np.array(model.lower, dtype=float)
    hi = np.array(model.upper, dtype=float)
    for nme, (a, b) in (bounds or {}).items():
        i = names.index(nme)
        lo[i], hi[i] = a, b
    base = np.array([fixed.get(nme, 0.0) for nme in names])
    fixed_mask = np.array([nme in fixed for nme in names])

    def wrap(xx: Any, *q: float) -> Any:
        full = base.copy()
        full[free] = q
        return np.asarray(model.func(xx, *full), dtype=float)

    fl, fh = lo[free], hi[free]
    bounded = bool(np.isfinite(fl).any() or np.isfinite(fh).any())
    rng = np.random.default_rng(seed)
    last: Exception | None = None
    popt = pcov = None
    for attempt in range(4):
        s0 = start[free].copy()
        if attempt:
            s0 = s0 * rng.uniform(0.5, 2.0, size=len(s0)) + rng.normal(0, 1e-3, size=len(s0))
        if bounded:
            eps = 1e-9
            s0 = np.minimum(np.maximum(s0, np.where(np.isfinite(fl), fl + eps * (1 + np.abs(fl)), -INF)), np.where(np.isfinite(fh), fh - eps * (1 + np.abs(fh)), INF))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", OptimizeWarning)
                warnings.simplefilter("ignore", RuntimeWarning)
                popt, pcov = curve_fit(wrap, x, y, p0=s0, sigma=sig, absolute_sigma=absolute_sigma and sig is not None,
                                       bounds=(fl, fh) if bounded else (-INF, INF), maxfev=20000)
            if np.all(np.isfinite(popt)):
                break
            popt = None
        except (RuntimeError, ValueError, np.linalg.LinAlgError, FloatingPointError, TypeError) as exc:
            last = exc
    if popt is None:
        raise numeric_failure(NO_CONVERGE_EN, NO_CONVERGE_ES)
    full = base.copy()
    full[free] = popt
    se = np.full(len(names), np.nan)
    warns: list[Any] = []
    d = np.diag(pcov)
    if np.all(np.isfinite(pcov)) and np.all(d >= 0):
        se[free] = np.sqrt(d)
    else:
        warns.append({"en": "The uncertainties of the parameters could not be estimated (the parameters are not independent enough or the data are too few); simplify the model.",
                      "es": "No se pudieron estimar las incertidumbres de los parámetros (los parámetros no son suficientemente independientes o hay pocos datos); simplifica el modelo."})
    st = _stats(model, x, y, sig, full, len(free))
    del last, fixed_mask
    return Fit(model, names, full, se, free, pcov, len(y), len(free), st["dof"], st["rss"], st["chi2"], st["r2"], st["adj"], st["rmse"], st["aic"], st["aicc"], st["bic"],
               st["res"], st["yfit"], sig is not None, warns)


def t_crit(conf: float, dof: int) -> float | None:
    from scipy import stats

    return float(stats.t.ppf(0.5 + conf / 2, dof)) if dof > 0 else None


def band(fit: Fit, xg: Any, conf: float) -> tuple[Any, Any] | None:
    """Delta-method confidence band of the fitted curve on ``xg`` (None when the covariance is unusable)."""
    import numpy as np

    t = t_crit(conf, fit.dof)
    if t is None or not np.all(np.isfinite(fit.cov)):
        return None
    free = fit.free
    J = np.zeros((len(xg), len(free)))
    for c, i in enumerate(free):
        h = 1e-6 * max(abs(float(fit.values[i])), 1e-3)
        a, b = fit.values.copy(), fit.values.copy()
        a[i] += h
        b[i] -= h
        J[:, c] = (fit.call(xg, a) - fit.call(xg, b)) / (2 * h)
    var = np.einsum("ij,jk,ik->i", J, fit.cov, J)
    half = t * np.sqrt(np.clip(var, 0, None))
    yg = fit.call(xg)
    return yg - half, yg + half


def bootstrap(fit: Fit, x: Any, y: Any, sig: Any, n_boot: int, seed: int, conf: float, absolute_sigma: bool,
              bounds: dict[str, tuple[float, float]] | None, fixed: dict[str, float] | None) -> tuple[Any, int]:
    """Case-resampling bootstrap; returns ``(percentile intervals per parameter, failures)``."""
    import warnings

    import numpy as np
    from scipy.optimize import curve_fit

    rng = np.random.default_rng(seed)
    names = fit.names
    free = fit.free
    lo = np.array(fit.model.lower, dtype=float)
    hi = np.array(fit.model.upper, dtype=float)
    for nme, (a, b) in (bounds or {}).items():
        lo[names.index(nme)], hi[names.index(nme)] = a, b
    base = fit.values.copy()

    def wrap(xx: Any, *q: float) -> Any:
        full = base.copy()
        full[free] = q
        return np.asarray(fit.model.func(xx, *full), dtype=float)

    draws = []
    fails = 0
    for _ in range(n_boot):
        idx = rng.integers(0, len(x), len(x))
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                q, _c = curve_fit(wrap, x[idx], y[idx], p0=fit.values[free], sigma=None if sig is None else sig[idx],
                                  absolute_sigma=absolute_sigma and sig is not None, bounds=(lo[free], hi[free]) if np.isfinite(lo[free]).any() or np.isfinite(hi[free]).any() else (-INF, INF),
                                  maxfev=2000)
            if np.all(np.isfinite(q)):
                draws.append(q)
            else:
                fails += 1
        except Exception:  # noqa: BLE001 - a failed resample is only counted
            fails += 1
    if len(draws) < max(10, n_boot // 5):
        raise numeric_failure("Most bootstrap resamples failed to converge; try a simpler model or better initial guesses.",
                              "La mayoría de las remuestras bootstrap no convergió; prueba un modelo más simple o mejores valores iniciales.")
    arr = np.array(draws)
    q = np.percentile(arr, [(1 - conf) * 50, 100 - (1 - conf) * 50], axis=0)
    return q, fails


def fmt_num(v: float) -> str:
    if v == 0:
        return "0"
    a = abs(v)
    s = f"{v:.4g}" if 1e-3 <= a < 1e5 else None
    if s is None:
        m, e = f"{v:.3e}".split("e")
        s = f"{m}\\times 10^{{{int(e)}}}"
    return f"({s})" if v < 0 else s


def equation_latex(model: Model, values: dict[str, float]) -> str:
    if callable(model.latex):
        return str(model.latex(values))
    out = str(model.latex)
    for n in sorted(values, key=len, reverse=True):
        out = out.replace("@" + n, fmt_num(values[n]))
    return out


def grid(x: Any, n: int = 300) -> Any:
    import numpy as np

    lo, hi = float(x.min()), float(x.max())
    pad = 0.0
    return np.linspace(lo - pad, hi + pad, n)


__all__ = ["Fit", "MAX_POINTS", "Model", "ToolError", "fit_model", "get_model", "library", "read_xy"]
