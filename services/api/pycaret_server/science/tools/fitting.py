"""fitting tools: curve fitting with a model library and custom formulas, model comparison, global and peak fits,
prediction and calibration curves. SciPy / NumPy are imported inside the functions.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import params
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import bad_input, numeric_failure
from pycaret_server.science.result import L
from pycaret_server.science.tools import _fit_core as fc

_ML = [(m, m.replace("_", " "), m.replace("_", " ")) for m in fc.MODEL_IDS]
_MODEL_CHOICES = opts(("linear", "Straight line", "Recta"), ("polynomial", "Polynomial (degree n)", "Polinomio (grado n)"),
                      ("exp_decay", "Exponential decay", "Decaimiento exponencial"), ("exp_rise", "Exponential rise", "Crecimiento exponencial"),
                      ("exp_offset", "Exponential + offset", "Exponencial + desplazamiento"), ("biexponential", "Bi-exponential", "Bi-exponencial"),
                      ("power", "Power law", "Ley de potencia"), ("logarithmic", "Logarithmic", "Logarítmico"), ("gaussian", "Gaussian", "Gaussiana"),
                      ("lorentzian", "Lorentzian", "Lorentziana"), ("pseudo_voigt", "Pseudo-Voigt", "Pseudo-Voigt"),
                      ("gaussian_baseline", "Gaussian + baseline", "Gaussiana + línea base"), ("sigmoid", "Sigmoid (logistic)", "Sigmoide (logística)"),
                      ("hill", "Hill", "Hill"), ("michaelis_menten", "Michaelis-Menten", "Michaelis-Menten"),
                      ("arrhenius", "Arrhenius (T in K)", "Arrhenius (T en K)"), ("langmuir", "Langmuir", "Langmuir"), ("boltzmann", "Boltzmann", "Boltzmann"),
                      ("sine_offset", "Sine + offset", "Seno + desplazamiento"), ("custom", "Custom formula", "Fórmula personalizada"))


def _data_params(sigma: bool = True) -> tuple[Any, ...]:
    out = [P("data", "table", "Data", "Datos", "Table with your measurements, one row per point.", "Tabla con tus mediciones, una fila por punto."),
           P("x", "column", "x column", "Columna x", "Column with the independent variable.", "Columna con la variable independiente.", table_param="data"),
           P("y", "column", "y column", "Columna y", "Column with the measured response.", "Columna con la respuesta medida.", table_param="data")]
    if sigma:
        out.append(P("sigma", "column", "Uncertainty column (optional)", "Columna de incertidumbre (opcional)",
                     "Standard uncertainty of each y. With it the fit is weighted and chi-square is reported.",
                     "Incertidumbre estándar de cada y. Con ella el ajuste se pondera y se informa chi cuadrado.", table_param="data", required=False))
    return tuple(out)


def _model_params() -> tuple[Any, ...]:
    return (
        P("model", "choice", "Model", "Modelo", "Function to fit. 'Custom' lets you type a formula in x with named parameters.",
          "Función a ajustar. 'Personalizado' permite escribir una fórmula en x con parámetros con nombre.", required=False, default="linear", choices=_MODEL_CHOICES),
        P("degree", "integer", "Polynomial degree", "Grado del polinomio", "Degree n when the model is a polynomial (1 to 9).", "Grado n cuando el modelo es un polinomio (1 a 9).",
          required=False, default=2, min=1, max=9),
        P("expression", "expression", "Custom formula", "Fórmula personalizada",
          "Formula in x with any other names as parameters, e.g. a*exp(-b*x)+c. Parameters are detected automatically.",
          "Fórmula en x donde los demás nombres son parámetros, p. ej. a*exp(-b*x)+c. Los parámetros se detectan solos.", required=False),
    )


def _fit_options() -> tuple[Any, ...]:
    return (
        P("p0", "text", "Initial guesses", "Valores iniciales", "Optional starting values as 'A=10, k=0.4'. Empty uses automatic guesses for the model.",
          "Valores de partida opcionales como 'A=10, k=0.4'. Vacío usa estimaciones automáticas del modelo.", required=False, default=""),
        P("bounds", "textarea", "Bounds", "Límites", "Optional limits, one parameter per line as 'k: 0, 10'. Use inf or -inf for no limit.",
          "Límites opcionales, un parámetro por línea como 'k: 0, 10'. Usa inf o -inf para no limitar.", required=False, default=""),
        P("fixed", "text", "Fixed parameters", "Parámetros fijos", "Parameters held constant, e.g. 'C=0'. They are not fitted and have no uncertainty.",
          "Parámetros que se mantienen constantes, p. ej. 'C=0'. No se ajustan y no tienen incertidumbre.", required=False, default=""),
        P("absolute_sigma", "bool", "Sigma is absolute", "Sigma es absoluta", "Treat the uncertainty column as true standard deviations (recommended). Off scales them to match the scatter.",
          "Trata la columna de incertidumbre como desviaciones estándar reales (recomendado). Apagado las reescala al dispersión observada.", required=False, default=True),
        P("confidence", "number", "Confidence level", "Nivel de confianza", "Level of the intervals and bands, e.g. 0.95.", "Nivel de los intervalos y bandas, p. ej. 0.95.",
          required=False, default=0.95, min=0.5, max=0.999),
    )


def _opts(p: dict[str, Any], model: fc.Model) -> tuple[dict[str, float], dict[str, tuple[float, float]], dict[str, float]]:
    nm = model.names
    return (fc.parse_assign(params.text(p, "p0", "", max_len=500), nm, "p0"), fc.parse_bounds(params.text(p, "bounds", "", max_len=1000), nm),
            fc.parse_assign(params.text(p, "fixed", "", max_len=500), nm, "fixed"))


def _fmt_p(fit: fc.Fit) -> str:
    return ", ".join(f"{n}={v:.4g}" for n, v in zip(fit.names, fit.values, strict=True))


def _goodness_scalars(fit: fc.Fit) -> Any:
    items = [(L("Points", "Puntos"), fit.n), (L("Free parameters", "Parámetros libres"), fit.k), (L("Degrees of freedom", "Grados de libertad"), fit.dof),
             (L("R²", "R²"), fit.r2), (L("Adjusted R²", "R² ajustado"), fit.adj_r2), (L("RMSE", "RMSE"), fit.rmse)]
    if fit.chi2 is not None:
        items += [(L("Chi-square", "Chi cuadrado"), fit.chi2), (L("Reduced chi-square", "Chi cuadrado reducido"), fit.chi2 / fit.dof if fit.dof > 0 else None)]
    items += [("AIC", fit.aic), ("AICc", fit.aicc), ("BIC", fit.bic)]
    return R.scalars(L("Goodness of fit", "Bondad del ajuste"), items)


def _curve_fit(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    model = fc.get_model(p)
    x, y, sig = fc.read_xy(p)
    conf = params.number(p, "confidence", 0.95, lo=0.5, hi=0.999) or 0.95
    ab = params.boolean(p, "absolute_sigma", True)
    nb = params.integer(p, "bootstrap", 0, lo=0, hi=500) or 0
    seed = params.integer(p, "seed", 1, lo=0, hi=2 ** 31 - 1) or 0
    if nb and len(x) > 5000:
        from pycaret_server.science.errors import ToolError

        raise ToolError("science_too_large", "Bootstrap is limited to 5000 points.", "El bootstrap se limita a 5000 puntos.", max=5000)
    p0, bnd, fixed = _opts(p, model)
    fit = fc.fit_model(model, x, y, sig, p0=p0, bounds=bnd, fixed=fixed, absolute_sigma=ab, seed=seed)
    t = fc.t_crit(conf, fit.dof)
    boot = None
    warns = list(fit.warnings)
    if nb:
        boot, fails = fc.bootstrap(fit, x, y, sig, nb, seed, conf, ab, bnd, fixed)
        if fails:
            warns.append(L(f"{fails} of {nb} bootstrap resamples did not converge and were skipped.", f"{fails} de {nb} remuestras bootstrap no convergieron y se omitieron."))
    rows = []
    for i, nme in enumerate(fit.names):
        v, se = float(fit.values[i]), float(fit.se[i])
        isf = nme in fixed
        ci = (v - t * se, v + t * se) if (t is not None and math.isfinite(se)) else (None, None)
        row = [nme, v, None if isf or not math.isfinite(se) else se, ci[0], ci[1], abs(se / v) * 100 if v and math.isfinite(se) else None]
        if boot is not None:
            j = fit.free.index(i) if i in fit.free else None
            row += [float(boot[0][j]), float(boot[1][j])] if j is not None else [None, None]
        row.append(L("fixed", "fijo") if isf else "")
        rows.append(row)
    cols = [L("Parameter", "Parámetro"), L("Value", "Valor"), L("Std. error", "Error estándar"), L(f"CI low ({conf:.0%})", f"IC inferior ({conf:.0%})"),
            L(f"CI high ({conf:.0%})", f"IC superior ({conf:.0%})"), L("Relative error %", "Error relativo %")]
    if boot is not None:
        cols += [L("Bootstrap low", "Bootstrap inferior"), L("Bootstrap high", "Bootstrap superior")]
    cols.append("")
    xg = fc.grid(x)
    yg = fit.call(xg)
    bd = fc.band(fit, xg, conf)
    series = [R.series(L("Data", "Datos"), x, y, kind="scatter"), R.series(L("Fit", "Ajuste"), xg, yg, kind="line")]
    if bd is not None:
        series.append(R.series(L(f"{conf:.0%} confidence band", f"Banda de confianza {conf:.0%}"), xg, yg, kind="band", y_lo=bd[0], y_hi=bd[1]))
    vals = {n: float(v) for n, v in zip(fit.names, fit.values, strict=True)}
    blocks = [
        R.equation(L("Fitted equation", "Ecuación ajustada"), fc.equation_latex(model, vals)),
        R.table(L("Parameters", "Parámetros"), cols, rows),
        _goodness_scalars(fit),
        R.plot(L("Fit", "Ajuste"), series, x_label=params.text(p, "x", "x"), y_label=params.text(p, "y", "y")),
        R.plot(L("Residuals", "Residuos"), [R.series(L("Residual", "Residuo"), x, fit.resid, kind="scatter"), R.series(L("Zero", "Cero"), [x[0], x[-1]], [0, 0], kind="line")],
               x_label=params.text(p, "x", "x"), y_label=L("y - fit", "y - ajuste")),
    ]
    if np.all(np.isfinite(fit.cov)):
        fn = [fit.names[i] for i in fit.free]
        d = np.sqrt(np.diag(fit.cov))
        corr = fit.cov / np.outer(d, d) if np.all(d > 0) else np.full_like(fit.cov, np.nan)
        blocks.append(R.table(L("Covariance matrix", "Matriz de covarianza"), [""] + fn, [[fn[i], *fit.cov[i].tolist()] for i in range(len(fn))]))
        blocks.append(R.table(L("Correlation matrix", "Matriz de correlación"), [""] + fn, [[fn[i], *corr[i].tolist()] for i in range(len(fn))]))
    m: dict[str, Any] = {"r2": fit.r2, "adj_r2": fit.adj_r2, "rmse": fit.rmse, "aic": fit.aic, "bic": fit.bic}
    if fit.chi2 is not None and fit.dof > 0:
        m["reduced_chi2"] = fit.chi2 / fit.dof
    for i, nme in enumerate(fit.names):
        m[f"param_{nme}"] = fit.values[i]
        if math.isfinite(float(fit.se[i])):
            m[f"se_{nme}"] = fit.se[i]
    return R.finish(blocks, m, warns)


def _split_models(text: str) -> list[str]:
    import re

    out = [s for s in re.split(r"[\s,;]+", text.strip()) if s]
    if not out:
        raise bad_input("List at least one model.", "Indica al menos un modelo.")
    if len(out) > 12:
        raise bad_input("At most 12 models.", "Máximo 12 modelos.")
    return out


def _compare(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    x, y, sig = fc.read_xy(p, max_rows=5000)
    ids = _split_models(params.text(p, "models", required=True, max_len=400) or "")
    rows, ok = [], []
    for mid in ids:
        mdl = fc.resolve(mid.replace("polynomial", "polynomial:") if mid.startswith("polynomial") and mid[10:].isdigit() else mid, p)
        try:
            ok.append((mid, fc.fit_model(mdl, x, y, sig)))
        except Exception as exc:  # noqa: BLE001 - a failing candidate is reported, not fatal
            from pycaret_server.science.errors import ToolError

            if isinstance(exc, ToolError) and exc.code == "science_bad_input" and "points" in exc.en:
                rows.append([mid, None, None, None, None, None, None, None, None, L("too few points", "pocos puntos"), ""])
            elif isinstance(exc, ToolError):
                rows.append([mid, None, None, None, None, None, None, None, None, L("did not converge", "no convergió"), ""])
            else:
                raise
    if not ok:
        raise numeric_failure("None of the models could be fitted to these data.", "Ningún modelo pudo ajustarse a estos datos.")
    aics = np.array([f.aic for _, f in ok])
    d = aics - aics.min()
    w = np.exp(-d / 2)
    w /= w.sum()
    table = []
    for (mid, f), dd, ww in zip(ok, d, w, strict=True):
        table.append([mid, f.k, f.rss if f.chi2 is None else f.chi2, f.adj_r2, f.aic, f.aicc, f.bic, float(dd), float(ww), "", _fmt_p(f)])
    table.sort(key=lambda r: r[4])
    for i, r in enumerate(table):
        r[9] = L("best", "mejor") if i == 0 else ""
    table += rows
    xg = fc.grid(x)
    series = [R.series(L("Data", "Datos"), x, y, kind="scatter")]
    for mid, f in ok:
        series.append(R.series(mid, xg, f.call(xg), kind="line"))
    best = table[0]
    blocks = [
        R.table(L("Model ranking (lower AIC is better)", "Ranking de modelos (menor AIC es mejor)"),
                [L("Model", "Modelo"), "k", L("RSS / chi²", "SCR / chi²"), L("Adj. R²", "R² aj."), "AIC", "AICc", "BIC", "ΔAIC", L("Akaike weight", "Peso de Akaike"), "", L("Parameters", "Parámetros")], table),
        R.plot(L("Models overlaid on the data", "Modelos sobre los datos"), series, x_label=params.text(p, "x", "x"), y_label=params.text(p, "y", "y")),
        R.text(L(f"Best by AIC: {best[0]} (weight {best[8]:.2f}). A difference of AIC under 2 means the models are about equally supported.",
                 f"Mejor por AIC: {best[0]} (peso {best[8]:.2f}). Una diferencia de AIC menor que 2 significa que los modelos tienen apoyo similar.")),
    ]
    return R.finish(blocks, {"n_models_fitted": float(len(ok)), "best_aic": best[4], "best_weight": best[8]},
                    [L("Some models failed to converge.", "Algunos modelos no convergieron.")] if rows else None)


def _global(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy import stats
    from scipy.optimize import least_squares

    model = fc.get_model(p, default="exp_decay")
    cols = params.table(p, "data", min_rows=3, max_rows=20000)
    xn = params.text(p, "x", required=True, max_len=100)
    yn = p.get("y_columns")
    ys = [s.strip() for s in (yn.replace(";", ",").split(",") if isinstance(yn, str) else [str(s) for s in (yn or [])]) if s.strip()]
    if len(ys) < 2 or len(ys) > 10:
        raise bad_input("Give 2 to 10 y columns.", "Indica de 2 a 10 columnas y.")
    shared = [s.strip() for s in (params.text(p, "shared", "", max_len=200) or "").replace(";", ",").split(",") if s.strip()]
    for s in shared:
        if s not in model.names:
            raise bad_input(f"Shared parameter {s!r} is not in the model ({', '.join(model.names)}).", f"El parámetro compartido {s!r} no está en el modelo ({', '.join(model.names)}).")
    xr = params.column(cols, xn)
    data = []
    for yc in ys:
        yr = params.column(cols, yc)
        xs_, ys_ = [], []
        for a, b in zip(xr, yr, strict=True):
            try:
                fa, fb = float(str(a).replace(",", ".")), float(str(b).replace(",", "."))
            except (TypeError, ValueError):
                continue
            if math.isfinite(fa) and math.isfinite(fb):
                xs_.append(fa)
                ys_.append(fb)
        if len(xs_) < 3:
            raise bad_input(f"Column {yc!r} has fewer than 3 usable points.", f"La columna {yc!r} tiene menos de 3 puntos útiles.")
        data.append((np.array(xs_), np.array(ys_)))
    names = model.names
    guesses = [np.array(model.guess(*d), dtype=float) for d in data]
    p0u = fc.parse_assign(params.text(p, "p0", "", max_len=500), names, "p0")
    idx: list[tuple[str, int]] = []  # (parameter, dataset or -1)
    v0: list[float] = []
    lo: list[float] = []
    hi: list[float] = []
    for i, n in enumerate(names):
        if n in shared:
            idx.append((n, -1))
            v0.append(p0u.get(n, float(np.mean([g[i] for g in guesses]))))
            lo.append(model.lower[i])
            hi.append(model.upper[i])
        else:
            for j in range(len(data)):
                idx.append((n, j))
                v0.append(p0u.get(n, float(guesses[j][i])))
                lo.append(model.lower[i])
                hi.append(model.upper[i])
    pos = {k: c for c, k in enumerate(idx)}
    n_total = sum(len(d[0]) for d in data)
    if n_total <= len(idx):
        raise bad_input("Not enough points for that many parameters.", "No hay suficientes puntos para tantos parámetros.")

    def pars(v: Any, j: int) -> list[float]:
        return [v[pos[(n, -1 if n in shared else j)]] for n in names]

    def resid(v: Any) -> Any:
        return np.concatenate([d[1] - np.asarray(model.func(d[0], *pars(v, j)), dtype=float) for j, d in enumerate(data)])

    x0 = np.clip(np.array(v0, dtype=float), np.array(lo) + 1e-9, np.array(hi) - 1e-9)
    try:
        sol = least_squares(resid, x0, bounds=(np.array(lo), np.array(hi)), method="trf", max_nfev=4000)
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        raise numeric_failure(fc.NO_CONVERGE_EN, fc.NO_CONVERGE_ES) from None
    if not np.all(np.isfinite(sol.x)):
        raise numeric_failure(fc.NO_CONVERGE_EN, fc.NO_CONVERGE_ES)
    r = resid(sol.x)
    rss = float(r @ r)
    dof = n_total - len(idx)
    s2 = rss / dof if dof > 0 else float("nan")
    cov = np.linalg.pinv(sol.jac.T @ sol.jac) * s2
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    tc = float(stats.t.ppf(0.975, dof)) if dof > 0 else float("nan")
    ptab = []
    for c, (n, j) in enumerate(idx):
        ptab.append([n, L("shared", "compartido") if j < 0 else ys[j], float(sol.x[c]), float(se[c]), float(sol.x[c] - tc * se[c]), float(sol.x[c] + tc * se[c])])
    per = []
    sst_all = 0.0
    series = []
    for j, (xx, yy) in enumerate(data):
        fit_j = np.asarray(model.func(xx, *pars(sol.x, j)), dtype=float)
        rj = yy - fit_j
        sst = float(((yy - yy.mean()) ** 2).sum())
        sst_all += sst
        per.append([ys[j], len(xx), 1 - float(rj @ rj) / sst if sst > 0 else None, math.sqrt(float(rj @ rj) / len(xx))])
        order = np.argsort(xx)
        series.append(R.series(ys[j], xx, yy, kind="scatter"))
        series.append(R.series(f"{ys[j]} fit", xx[order], fit_j[order], kind="line"))
    r2 = 1 - rss / sst_all if sst_all > 0 else 1.0
    k = len(idx)
    aic = n_total * math.log(max(rss, 1e-300) / n_total) + 2 * k
    bic = n_total * math.log(max(rss, 1e-300) / n_total) + k * math.log(n_total)
    blocks = [
        R.table(L("Parameters (shared and per dataset)", "Parámetros (compartidos y por conjunto)"),
                [L("Parameter", "Parámetro"), L("Dataset", "Conjunto"), L("Value", "Valor"), L("Std. error", "Error estándar"), L("CI low (95%)", "IC inferior (95%)"), L("CI high (95%)", "IC superior (95%)")], ptab),
        R.scalars(L("Global goodness of fit", "Bondad de ajuste global"), [(L("Points", "Puntos"), n_total), (L("Parameters", "Parámetros"), k), (L("R²", "R²"), r2),
                                                                            (L("RMSE", "RMSE"), math.sqrt(rss / n_total)), ("AIC", aic), ("BIC", bic)]),
        R.table(L("Per dataset", "Por conjunto"), [L("Dataset", "Conjunto"), L("Points", "Puntos"), "R²", "RMSE"], per),
        R.plot(L("Global fit", "Ajuste global"), series, x_label=xn, y_label=L("response", "respuesta")),
    ]
    m = {"r2": r2, "rmse": math.sqrt(rss / n_total), "aic": aic, "bic": bic}
    for c, (n, j) in enumerate(idx):
        if j < 0:
            m[f"shared_{n}"] = float(sol.x[c])
    return R.finish(blocks, m, [] if shared else [L("No parameter is shared, so each dataset was fitted on its own.", "No se comparte ningún parámetro, así que cada conjunto se ajustó por separado.")])


# ----------------------------------------------------------------- peaks


def _peaks(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy.optimize import curve_fit
    from scipy.signal import find_peaks, peak_widths

    x, y, _ = fc.read_xy(p, sigma=False)
    if len(x) < 8:
        raise bad_input("Peak fitting needs at least 8 points.", "El ajuste de picos necesita al menos 8 puntos.")
    shape = params.choice(p, "shape", ["gaussian", "lorentzian", "pseudo_voigt"], "gaussian")
    base = params.choice(p, "baseline", ["none", "constant", "linear"], "linear")
    frac = params.number(p, "prominence", 0.1, lo=0.005, hi=0.9) or 0.1
    want = params.integer(p, "n_peaks", 0, lo=0, hi=8) or 0
    span_y = float(y.max() - y.min())
    if span_y <= 0:
        raise bad_input("The signal is flat.", "La señal es plana.")
    c0 = float(np.percentile(y, 5)) if base != "none" else 0.0
    idxs, props = find_peaks(y - c0, prominence=frac * span_y)
    if len(idxs) == 0:
        raise numeric_failure("No peaks found; lower the prominence threshold or check the columns.", "No se encontraron picos; baja el umbral de prominencia o revisa las columnas.")
    order = np.argsort(-props["prominences"])[: (want or 8)]
    idxs = np.sort(idxs[order])
    warns = []
    if want and len(idxs) < want:
        warns.append(L(f"Only {len(idxs)} peaks found (asked for {want}).", f"Solo se encontraron {len(idxs)} picos (se pidieron {want})."))
    widths = peak_widths(y - c0, idxs, rel_height=0.5)[0] * float(np.median(np.diff(x)))
    npk = len(idxs)
    per = 4 if shape == "pseudo_voigt" else 3
    ln2_4 = 4 * math.log(2)

    def comp(xx: Any, A: float, c: float, w: float, eta: float = 0.0) -> Any:
        g = np.exp(-ln2_4 * ((xx - c) / w) ** 2)
        lz = 1 / (1 + 4 * ((xx - c) / w) ** 2)
        return A * (g if shape == "gaussian" else lz if shape == "lorentzian" else eta * lz + (1 - eta) * g)

    nb = {"none": 0, "constant": 1, "linear": 2}[base]

    def total(xx: Any, *q: float) -> Any:
        out = np.zeros_like(xx, dtype=float)
        if nb >= 1:
            out = out + q[0]
        if nb == 2:
            out = out + q[1] * xx
        for i in range(npk):
            out = out + comp(xx, *q[nb + per * i: nb + per * (i + 1)])
        return out

    p0, lo, hi = [], [], []
    if nb >= 1:
        p0.append(c0)
        lo.append(-np.inf)
        hi.append(np.inf)
    if nb == 2:
        p0.append(0.0)
        lo.append(-np.inf)
        hi.append(np.inf)
    dx = float(np.median(np.diff(x)))
    for i, ix in enumerate(idxs):
        h = float(y[ix] - c0) or span_y
        p0 += [h, float(x[ix]), max(float(widths[i]), 2 * dx)] + ([0.5] if per == 4 else [])
        lo += [0.0, float(x.min()), dx / 2] + ([0.0] if per == 4 else [])
        hi += [3 * span_y, float(x.max()), float(x.max() - x.min())] + ([1.0] if per == 4 else [])
    p0 = list(np.clip(p0, np.array(lo) + 1e-12, np.array(hi) - 1e-12))
    try:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            popt, pcov = curve_fit(total, x, y, p0=p0, bounds=(lo, hi), maxfev=20000)
    except (RuntimeError, ValueError):
        raise numeric_failure(fc.NO_CONVERGE_EN, fc.NO_CONVERGE_ES) from None
    se = np.sqrt(np.clip(np.diag(pcov), 0, None)) if np.all(np.isfinite(pcov)) else np.full(len(popt), np.nan)
    yfit = total(x, *popt)
    res = y - yfit
    rss = float(res @ res)
    r2 = 1 - rss / float(((y - y.mean()) ** 2).sum())
    area_c = {"gaussian": lambda A, w, e: A * w * math.sqrt(math.pi / ln2_4), "lorentzian": lambda A, w, e: A * w * math.pi / 2,
              "pseudo_voigt": lambda A, w, e: e * A * w * math.pi / 2 + (1 - e) * A * w * math.sqrt(math.pi / ln2_4)}[shape]
    rows = []
    areas = []
    for i in range(npk):
        q = popt[nb + per * i: nb + per * (i + 1)]
        areas.append(area_c(q[0], q[2], q[3] if per == 4 else 0.0))
    tot = sum(areas) or 1.0
    for i in range(npk):
        s = nb + per * i
        rows.append([i + 1, float(popt[s + 1]), float(popt[s]), float(popt[s + 2]), float(areas[i]), areas[i] / tot * 100,
                     None if not math.isfinite(se[s + 1]) else float(se[s + 1]), None if not math.isfinite(se[s]) else float(se[s]),
                     None if not math.isfinite(se[s + 2]) else float(se[s + 2])] + ([float(popt[s + 3])] if per == 4 else []))
    cols = ["#", L("Centre", "Centro"), L("Height", "Altura"), L("FWHM", "FWHM"), L("Area", "Área"), L("Area %", "Área %"), L("SE centre", "EE centro"), L("SE height", "EE altura"), L("SE FWHM", "EE FWHM")]
    if per == 4:
        cols.append("eta")
    series = [R.series(L("Data", "Datos"), x, y, kind="scatter"), R.series(L("Total fit", "Ajuste total"), x, yfit, kind="line")]
    bl = (popt[0] if nb >= 1 else 0.0) + (popt[1] * x if nb == 2 else 0.0)
    for i in range(npk):
        s = nb + per * i
        series.append(R.series(L(f"Peak {i + 1}", f"Pico {i + 1}"), x, comp(x, *popt[s: s + per]) + bl, kind="line"))
    blocks = [
        R.table(L("Fitted peaks", "Picos ajustados"), cols, rows),
        R.scalars(L("Goodness of fit", "Bondad del ajuste"), [(L("Peaks", "Picos"), npk), (L("R²", "R²"), r2), (L("RMSE", "RMSE"), math.sqrt(rss / len(x))), (L("Baseline", "Línea base"), base)]),
        R.plot(L("Peak fit", "Ajuste de picos"), series, x_label=params.text(p, "x", "x"), y_label=params.text(p, "y", "y")),
        R.plot(L("Residuals", "Residuos"), [R.series(L("Residual", "Residuo"), x, res, kind="scatter")], x_label=params.text(p, "x", "x"), y_label=L("y - fit", "y - ajuste")),
    ]
    return R.finish(blocks, {"n_peaks": float(npk), "r2": r2, "rmse": math.sqrt(rss / len(x)), "peak1_center": float(popt[nb + 1]), "peak1_height": float(popt[nb])}, warns)


# --------------------------------------------------------------- predict


def _predict(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    model = fc.get_model(p)
    vals = fc.parse_assign(params.text(p, "parameters", required=True, max_len=500), model.names, "parameters")
    miss = [n for n in model.names if n not in vals]
    if miss:
        raise bad_input("Missing values for: " + ", ".join(miss) + ".", "Faltan valores para: " + ", ".join(miss) + ".")
    pts = params.numbers(p, "x_values", max_len=5000)
    if pts:
        xs = np.array(pts)
    else:
        a = params.number(p, "x_min", 0.0) or 0.0
        b = params.number(p, "x_max", 1.0) or 1.0
        n = params.integer(p, "n_points", 50, lo=2, hi=5000) or 50
        if b <= a:
            raise bad_input("x max must be above x min.", "x máx. debe ser mayor que x mín.")
        xs = np.linspace(a, b, n)
    with np.errstate(all="ignore"):
        ys = np.asarray(model.func(xs, *[vals[n] for n in model.names]), dtype=float)
    ok = np.isfinite(ys)
    ws = [] if ok.all() else [L("Some points are not defined for this model and were left empty.", "Algunos puntos no están definidos para este modelo y se dejaron vacíos.")]
    blocks = [R.equation(L("Model", "Modelo"), fc.equation_latex(model, vals)),
              R.table(L("Predictions", "Predicciones"), ["x", "y"], [[float(a), float(b) if math.isfinite(b) else None] for a, b in zip(xs, ys, strict=True)]),
              R.plot(L("Model curve", "Curva del modelo"), [R.series(L("Model", "Modelo"), xs[ok], ys[ok], kind="line" if not pts else "scatter")], x_label="x", y_label="y")]
    return R.finish(blocks, {"n_points": float(len(xs)), "y_first": float(ys[0]) if ok[0] else None, "y_max": float(np.nanmax(ys)) if ok.any() else None,
                             "y_min": float(np.nanmin(ys)) if ok.any() else None}, ws)


# ----------------------------------------------------------- calibration


def _calibration(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy import stats

    x, y, _ = fc.read_xy(p, sigma=False, max_rows=5000)
    kind = params.choice(p, "kind", ["linear", "quadratic"], "linear")
    wmode = params.choice(p, "weighting", ["none", "1/x", "1/x2"], "none")
    conf = params.number(p, "confidence", 0.95, lo=0.5, hi=0.999) or 0.95
    m_rep = params.integer(p, "replicates", 1, lo=1, hi=100) or 1
    unk = params.numbers(p, "unknowns", max_len=500)
    deg = 1 if kind == "linear" else 2
    n = len(x)
    if n < deg + 2:
        raise bad_input(f"A {kind} calibration needs at least {deg + 2} standards.", f"Una calibración {'lineal' if deg == 1 else 'cuadrática'} necesita al menos {deg + 2} patrones.")
    if wmode != "none" and (x <= 0).any():
        raise bad_input("Weights 1/x and 1/x² need every standard concentration above zero.", "Los pesos 1/x y 1/x² necesitan todas las concentraciones de los patrones mayores que cero.")
    xmin_pos = float(x[x > 0].min()) if (x > 0).any() else 1.0

    def wfun(v: Any) -> Any:
        v = np.maximum(np.asarray(v, dtype=float), xmin_pos * 1e-3)
        return np.ones_like(v) if wmode == "none" else 1 / v if wmode == "1/x" else 1 / v ** 2

    X = np.stack([x ** i for i in range(deg + 1)], axis=1)
    w = wfun(x)
    A = X.T @ (w[:, None] * X)
    try:
        Ainv = np.linalg.inv(A)
    except np.linalg.LinAlgError:
        raise numeric_failure("The standards are degenerate (repeated concentrations only?).", "Los patrones son degenerados (¿solo concentraciones repetidas?).") from None
    beta = Ainv @ X.T @ (w * y)
    res = y - X @ beta
    dof = n - (deg + 1)
    s2w = float((w * res ** 2).sum() / dof)
    cov = s2w * Ainv
    s_yx = math.sqrt(float(res @ res) / dof)
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(res @ res) / sst if sst > 0 else 1.0
    t = float(stats.t.ppf(0.5 + conf / 2, dof))
    slope = float(beta[1])
    if slope == 0:
        raise numeric_failure("The calibration slope is zero.", "La pendiente de la calibración es cero.")
    lod, loq = 3.3 * s_yx / abs(slope), 10 * s_yx / abs(slope)
    se = np.sqrt(np.diag(cov))
    ptab = [[n_, float(b), float(s), float(b - t * s), float(b + t * s)] for n_, b, s in zip(["intercept", "slope", "quadratic"][: deg + 1], beta, se, strict=True)]
    blocks: list[dict[str, Any]] = []
    letters = ["a", "b", "c"][: deg + 1]
    eq = "y = " + " + ".join(f"{fc.fmt_num(float(b))}" + ("" if i == 0 else "\\,x" if i == 1 else "\\,x^{2}") for i, b in enumerate(beta))
    blocks.append(R.equation(L("Calibration function", "Función de calibración"), eq))
    blocks.append(R.table(L("Calibration parameters", "Parámetros de la calibración"), [L("Term", "Término"), L("Value", "Valor"), L("Std. error", "Error estándar"),
                                                                                     L(f"CI low ({conf:.0%})", f"IC inferior ({conf:.0%})"), L(f"CI high ({conf:.0%})", f"IC superior ({conf:.0%})")], ptab))
    blocks.append(R.scalars(L("Quality and limits", "Calidad y límites"), [("R²", r2), (L("Residual std. dev. s(y/x)", "Desv. estándar residual s(y/x)"), s_yx), (L("LOD = 3.3 s / slope", "LOD = 3.3 s / pendiente"), lod),
                                                                          (L("LOQ = 10 s / slope", "LOQ = 10 s / pendiente"), loq), (L("Degrees of freedom", "Grados de libertad"), dof)]))
    unk_rows = []
    ux, uy = [], []
    warns: list[Any] = []
    for y0 in unk:
        if deg == 1:
            x0 = (y0 - beta[0]) / beta[1]
        else:
            roots = np.roots([beta[2], beta[1], beta[0] - y0]) if beta[2] != 0 else np.array([(y0 - beta[0]) / beta[1]])
            real = [float(r.real) for r in np.atleast_1d(roots) if abs(np.imag(r)) < 1e-9]
            if not real:
                unk_rows.append([y0, None, None, None, None, None, L("no real solution", "sin solución real")])
                continue
            mid = (x.min() + x.max()) / 2
            inside = [r for r in real if x.min() <= r <= x.max()]
            x0 = min(inside or real, key=lambda r: abs(r - mid))
        gx = float(beta[1] + (2 * beta[2] * x0 if deg == 2 else 0))
        if gx == 0:
            unk_rows.append([y0, float(x0), None, None, None, None, L("flat curve here", "curva plana aquí")])
            continue
        dg = np.array([x0 ** i for i in range(deg + 1)])
        var = (float(dg @ cov @ dg) + s2w / (m_rep * float(wfun(np.array([max(x0, xmin_pos * 1e-3)]))[0]))) / gx ** 2
        u = math.sqrt(max(var, 0.0))
        inr = bool(x.min() <= x0 <= x.max())
        unk_rows.append([y0, float(x0), u, float(x0 - t * u), float(x0 + t * u), abs(u / x0) * 100 if x0 else None, L("in range", "en el rango") if inr else L("EXTRAPOLATED", "EXTRAPOLADO")])
        ux.append(float(x0))
        uy.append(float(y0))
        if not inr:
            warns.append(L(f"The unknown with signal {y0:g} lies outside the calibrated range.", f"La incógnita con señal {y0:g} está fuera del rango calibrado."))
    if unk:
        blocks.append(R.table(L("Unknowns (inverse prediction)", "Incógnitas (predicción inversa)"),
                              [L("Signal", "Señal"), L("Concentration", "Concentración"), L("Std. uncertainty", "Incert. estándar"), L(f"CI low ({conf:.0%})", f"IC inferior ({conf:.0%})"),
                               L(f"CI high ({conf:.0%})", f"IC superior ({conf:.0%})"), L("Relative %", "Relativa %"), L("Status", "Estado")], unk_rows))
    xg = np.linspace(float(x.min()), float(x.max()), 200)
    Xg = np.stack([xg ** i for i in range(deg + 1)], axis=1)
    yg = Xg @ beta
    hw = t * np.sqrt(np.clip(np.einsum("ij,jk,ik->i", Xg, cov, Xg), 0, None))
    series = [R.series(L("Standards", "Patrones"), x, y, kind="scatter"), R.series(L("Calibration", "Calibración"), xg, yg, kind="line"),
              R.series(L(f"{conf:.0%} band of the mean", f"Banda {conf:.0%} de la media"), xg, yg, kind="band", y_lo=yg - hw, y_hi=yg + hw)]
    if ux:
        series.append(R.series(L("Unknowns", "Incógnitas"), ux, uy, kind="scatter"))
    blocks.append(R.plot(L("Calibration curve", "Curva de calibración"), series, x_label=params.text(p, "x", "x"), y_label=params.text(p, "y", "y")))
    if deg == 2:
        warns.append(L("For a quadratic calibration the LOD/LOQ use the linear coefficient (slope at zero).", "En una calibración cuadrática el LOD/LOQ usan el coeficiente lineal (pendiente en cero)."))
    del letters
    return R.finish(blocks, {"slope": slope, "intercept": float(beta[0]), "r2": r2, "s_yx": s_yx, "lod": lod, "loq": loq}, warns)


# ------------------------------------------------------------- examples


def _ex_decay() -> dict[str, Any]:
    noise = [0.12, -0.08, 0.05, -0.1, 0.07, -0.03, 0.04, -0.06, 0.02, 0.03, -0.02, 0.01]
    xs = [0.5 * i for i in range(12)]
    return {"data": {"columns": {"t": xs, "signal": [10 * math.exp(-0.4 * x) + e for x, e in zip(xs, noise, strict=True)]}}, "x": "t", "y": "signal", "model": "exp_decay"}


def _ex_peaks() -> dict[str, Any]:
    xs = [i * 0.05 for i in range(201)]
    ys = [0.1 * x + 5 * math.exp(-4 * math.log(2) * ((x - 3) / 0.8) ** 2) + 3 * math.exp(-4 * math.log(2) * ((x - 6.5) / 1.0) ** 2) + 0.03 * math.sin(37 * i)
          for i, x in enumerate(xs)]
    return {"data": {"columns": {"x": xs, "y": ys}}, "x": "x", "y": "y", "shape": "gaussian", "baseline": "linear"}


def _ex_global() -> dict[str, Any]:
    xs = [0.5 * i for i in range(12)]
    a = [8 * math.exp(-0.5 * x) + 0.03 * math.sin(5 * i) for i, x in enumerate(xs)]
    b = [4 * math.exp(-0.5 * x) + 0.03 * math.cos(3 * i) for i, x in enumerate(xs)]
    return {"data": {"columns": {"t": xs, "A": a, "B": b}}, "x": "t", "y_columns": "A, B", "model": "exp_decay", "shared": "k"}


def _ex_cal() -> dict[str, Any]:
    xs = [0.0, 1.0, 2.0, 4.0, 8.0, 16.0]
    noise = [0.01, -0.02, 0.015, -0.01, 0.02, -0.015]
    return {"data": {"columns": {"conc": xs, "signal": [0.02 + 0.5 * x + e for x, e in zip(xs, noise, strict=True)]}}, "x": "conc", "y": "signal",
            "kind": "linear", "unknowns": "2.5, 5.0"}


_BOOT = P("bootstrap", "integer", "Bootstrap resamples", "Remuestras bootstrap", "0 = off. Otherwise refit on this many resampled datasets (up to 500) to get percentile intervals of the parameters.",
          "0 = apagado. Si no, reajusta con tantos conjuntos remuestreados (hasta 500) para obtener intervalos por percentiles de los parámetros.", required=False, default=0, min=0, max=500)
_SEED = P("seed", "integer", "Seed", "Semilla", "Fixes the random numbers (bootstrap, restarts) so the result is repeatable.", "Fija los números aleatorios (bootstrap, reinicios) para repetir el resultado.",
          required=False, default=1, min=0, max=2147483647)

TOOLS: list[Tool] = [
    Tool("fitting.curve_fit", "fitting", L("Curve fit", "Ajuste de curva"),
         L("Fit a library model or your own formula, with parameter uncertainties, confidence band, residuals and goodness of fit.",
           "Ajusta un modelo de la biblioteca o tu propia fórmula, con incertidumbres de parámetros, banda de confianza, residuos y bondad de ajuste."),
         (*_data_params(), *_model_params(), *_fit_options(), _BOOT, _SEED), _curve_fit, _ex_decay()),
    Tool("fitting.compare_models", "fitting", L("Compare models", "Comparar modelos"),
         L("Fit several models to the same data and rank them by AIC, BIC and adjusted R² with Akaike weights.",
           "Ajusta varios modelos a los mismos datos y los ordena por AIC, BIC y R² ajustado con pesos de Akaike."),
         (*_data_params(), P("models", "text", "Models", "Modelos", "Model ids separated by commas, e.g. linear, polynomial:2, exp_decay, michaelis_menten. Add 'custom' to include the formula below.",
                              "Ids de modelos separados por comas, p. ej. linear, polynomial:2, exp_decay, michaelis_menten. Agrega 'custom' para incluir la fórmula de abajo."),
          _model_params()[2]),
         _compare, {**_ex_decay(), "models": "linear, polynomial:2, exp_decay"}),
    Tool("fitting.global_fit", "fitting", L("Global fit", "Ajuste global"),
         L("Fit one model to several datasets at once, sharing some parameters between them.",
           "Ajusta un modelo a varios conjuntos de datos a la vez, compartiendo algunos parámetros entre ellos."),
         (P("data", "table", "Data", "Datos", "Table with a shared x column and one y column per dataset.", "Tabla con una columna x común y una columna y por conjunto."),
          P("x", "column", "x column", "Columna x", "Column with the independent variable.", "Columna con la variable independiente.", table_param="data"),
          P("y_columns", "column", "y columns", "Columnas y", "Two to ten columns, one per dataset.", "De dos a diez columnas, una por conjunto.", table_param="data", multi=True),
          *_model_params(),
          P("shared", "text", "Shared parameters", "Parámetros compartidos", "Names of parameters with a single value for all datasets, e.g. 'k'. The others are fitted per dataset.",
            "Nombres de parámetros con un único valor para todos los conjuntos, p. ej. 'k'. Los demás se ajustan por conjunto.", required=False, default=""),
          P("p0", "text", "Initial guesses", "Valores iniciales", "Optional starting values as 'k=0.4'.", "Valores de partida opcionales como 'k=0.4'.", required=False, default="")),
         _global, _ex_global()),
    Tool("fitting.fit_peaks", "fitting", L("Fit peaks", "Ajustar picos"),
         L("Find peaks automatically and refine a sum of Gaussian, Lorentzian or pseudo-Voigt peaks with a baseline.",
           "Encuentra picos automáticamente y refina una suma de picos gaussianos, lorentzianos o pseudo-Voigt con línea base."),
         (*_data_params(sigma=False),
          P("shape", "choice", "Peak shape", "Forma del pico", "Gaussian, Lorentzian or pseudo-Voigt (a mix of both).", "Gaussiana, lorentziana o pseudo-Voigt (mezcla de ambas).", required=False, default="gaussian",
            choices=opts(("gaussian", "Gaussian", "Gaussiana"), ("lorentzian", "Lorentzian", "Lorentziana"), ("pseudo_voigt", "Pseudo-Voigt", "Pseudo-Voigt"))),
          P("baseline", "choice", "Baseline", "Línea base", "Background under the peaks: none, a constant or a straight line.", "Fondo bajo los picos: ninguno, constante o recta.", required=False, default="linear",
            choices=opts(("none", "None", "Ninguna"), ("constant", "Constant", "Constante"), ("linear", "Linear", "Lineal"))),
          P("n_peaks", "integer", "Number of peaks (0 = auto)", "Número de picos (0 = auto)", "Keep this many most prominent peaks. 0 keeps every peak above the prominence threshold (max 8).",
            "Conserva este número de picos más prominentes. 0 conserva todos los que superan el umbral de prominencia (máx. 8).", required=False, default=0, min=0, max=8),
          P("prominence", "number", "Prominence threshold", "Umbral de prominencia", "Minimum peak prominence as a fraction of the signal range (0.1 = 10 %).",
            "Prominencia mínima del pico como fracción del rango de la señal (0.1 = 10 %).", required=False, default=0.1, min=0.005, max=0.9)),
         _peaks, _ex_peaks()),
    Tool("fitting.predict", "fitting", L("Predict with a model", "Predecir con un modelo"),
         L("Evaluate a model with given parameters on a grid or at chosen points.", "Evalúa un modelo con parámetros dados en una malla o en puntos elegidos."),
         (*_model_params(),
          P("parameters", "text", "Parameter values", "Valores de los parámetros", "All parameters as 'Vmax=2, Km=0.5' (polynomials: c0, c1, ...).",
            "Todos los parámetros como 'Vmax=2, Km=0.5' (polinomios: c0, c1, ...)."),
          P("x_values", "numbers", "x values", "Valores de x", "Points to evaluate. If empty, a grid from x min to x max is used.", "Puntos a evaluar. Si está vacío se usa una malla de x mín. a x máx.", required=False),
          P("x_min", "number", "x min", "x mín.", "Start of the grid.", "Inicio de la malla.", required=False, default=0.0),
          P("x_max", "number", "x max", "x máx.", "End of the grid.", "Fin de la malla.", required=False, default=1.0),
          P("n_points", "integer", "Grid points", "Puntos de la malla", "Number of points in the grid.", "Número de puntos de la malla.", required=False, default=50, min=2, max=5000)),
         _predict, {"model": "michaelis_menten", "parameters": "Vmax=2, Km=0.5", "x_values": "0.1 0.5 1 2 5"}),
    Tool("fitting.calibration_curve", "fitting", L("Calibration curve", "Curva de calibración"),
         L("Linear or quadratic calibration with inverse prediction and its uncertainty, LOD and LOQ.",
           "Calibración lineal o cuadrática con predicción inversa y su incertidumbre, LOD y LOQ."),
         (*_data_params(sigma=False),
          P("kind", "choice", "Calibration", "Calibración", "Linear or quadratic function of the standards.", "Función lineal o cuadrática de los patrones.", required=False, default="linear",
            choices=opts(("linear", "Linear", "Lineal"), ("quadratic", "Quadratic", "Cuadrática"))),
          P("weighting", "choice", "Weighting", "Ponderación", "Use 1/x or 1/x² when the scatter grows with concentration. Needs every concentration above zero.",
            "Usa 1/x o 1/x² cuando la dispersión crece con la concentración. Necesita todas las concentraciones mayores que cero.", required=False, default="none",
            choices=opts(("none", "None", "Ninguna"), ("1/x", "1/x", "1/x"), ("1/x2", "1/x²", "1/x²"))),
          P("unknowns", "numbers", "Unknown signals", "Señales de incógnitas", "Measured signals of the samples to quantify, separated by commas or spaces.", "Señales medidas de las muestras a cuantificar, separadas por comas o espacios.", required=False),
          P("replicates", "integer", "Replicates per unknown", "Réplicas por incógnita", "How many measurements were averaged for each unknown signal; more replicates give a smaller uncertainty.",
            "Cuántas mediciones se promediaron para cada señal incógnita; más réplicas dan menor incertidumbre.", required=False, default=1, min=1, max=100),
          P("confidence", "number", "Confidence level", "Nivel de confianza", "Level of the intervals, e.g. 0.95.", "Nivel de los intervalos, p. ej. 0.95.", required=False, default=0.95, min=0.5, max=0.999)),
         _calibration, _ex_cal()),
]
