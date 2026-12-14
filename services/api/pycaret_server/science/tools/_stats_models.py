"""Model-based tools of the stats area: regression, GLM, mixed models, Bayesian estimates, survival, equivalence."""

from __future__ import annotations

import math
import random
from typing import Any

from pycaret_server.science import result as rs
from pycaret_server.science.catalog import Tool
from pycaret_server.science.tools._stats_common import (
    L, P, bad_input, caught, complete, design, latex_name, names, np_, numeric_failure, opts, p_alpha,
    p_col, p_data, p_seed, pr, sf, sm_, split_groups, st_,
)

H = L
MODEL_DEPS = ("numpy", "scipy", "statsmodels")


def _yn(b: Any) -> str:
    return "yes" if bool(b) else "no"


def _equation(lhs: str, terms: list[str], coefs: Any) -> str:
    parts = [f"{float(coefs[0]):.4g}"]
    for t, c in zip(terms[1:], coefs[1:], strict=True):
        parts.append(f"{'+' if float(c) >= 0 else '-'} {abs(float(c)):.4g}\\,{latex_name(t)}")
    return lhs + " = " + " ".join(parts)


def _predictors(label_en: str, label_es: str, req: bool = True) -> list[Any]:
    return [
        p_col("x", "Predictors (numeric)", "Predictores (numéricos)",
              "Numeric columns used to explain the response. Pick one or more." + label_en,
              "Columnas numéricas que explican la respuesta. Elige una o más." + label_es, required=req, multi=True),
        p_col("categorical", "Categorical predictors", "Predictores categóricos",
              "Optional text / category columns, turned into 0/1 dummy columns (the first level is the reference).",
              "Columnas de texto / categoría opcionales, convertidas en columnas 0/1 (el primer nivel es la referencia).",
              required=False, multi=True),
    ]


def _line_plot(dz: Any, fitted: Any, yname: str) -> dict[str, Any] | None:
    np = np_()
    if len(dz.xs) != 1 or dz.X.shape[1] != 2:
        return None
    (xn, xv), = dz.xs.items()
    order = np.argsort(xv)
    return rs.plot(L(f"{yname} vs {xn}", f"{yname} vs {xn}"),
                   [rs.series(L("data", "datos"), xv.tolist(), dz.y.tolist(), kind="scatter"),
                    rs.series(L("fit", "ajuste"), xv[order].tolist(), np.asarray(fitted)[order].tolist())],
                   x_label=xn, y_label=yname)


# ---------------------------------------------------------------------------------------------------------------------
# OLS / WLS
# ---------------------------------------------------------------------------------------------------------------------

def _regression(p: dict[str, Any]) -> dict[str, Any]:
    np, st, sm = np_(), st_(), sm_()
    cols = pr.table(p, "data", min_rows=3)
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    robust = pr.boolean(p, "robust", False)
    yname = str(p.get("y"))
    dz = design(cols, p.get("y"), names(p, "x"), names(p, "categorical"), weights=p.get("weights") or None)
    n, k = dz.X.shape
    if n <= k:
        raise bad_input(f"There are {n} complete rows for {k} coefficients; more rows are needed.",
                        f"Hay {n} filas completas para {k} coeficientes; se necesitan más filas.")
    if np.linalg.matrix_rank(dz.X) < k:
        raise numeric_failure("Some predictors are perfectly collinear (one is a combination of others); remove one.",
                              "Algunos predictores son perfectamente colineales (uno es combinación de otros); quita uno.")
    model = sm.WLS(dz.y, dz.X, weights=dz.weights) if dz.weights is not None else sm.OLS(dz.y, dz.X)
    with caught() as w:
        res = model.fit(cov_type="HC3") if robust else model.fit()
    ci = np.asarray(res.conf_int(alpha=alpha))
    rows = [[t, float(res.params[i]), float(res.bse[i]), float(res.tvalues[i]), float(res.pvalues[i]), float(ci[i, 0]), float(ci[i, 1])]
            for i, t in enumerate(dz.terms)]
    fitted, resid = np.asarray(res.fittedvalues), np.asarray(res.resid)
    rmse = math.sqrt(float(res.mse_resid))
    diag: list[Any] = []
    metrics: dict[str, Any] = {"n": n, "r2": float(res.rsquared), "r2_adj": float(res.rsquared_adj), "aic": float(res.aic),
                               "bic": float(res.bic), "rmse": rmse}
    try:
        from statsmodels.stats.diagnostic import het_breuschpagan
        from statsmodels.stats.stattools import durbin_watson
        bp = float(het_breuschpagan(resid, dz.X)[1])
        diag += [(L("Breusch-Pagan p (equal variance)", "Breusch-Pagan p (varianza constante)"), bp),
                 ("Durbin-Watson", float(durbin_watson(resid)))]
        metrics["breusch_pagan_p"] = bp
    except Exception:  # diagnostics are best effort
        pass
    if 3 <= n <= 5000:
        sp = float(st.shapiro(resid).pvalue)
        diag.append((L("Shapiro-Wilk p (residuals)", "Shapiro-Wilk p (residuos)"), sp))
        metrics["residual_shapiro_p"] = sp
    try:
        cook = np.asarray(res.get_influence().cooks_distance[0])
        diag.append((L("Max Cook distance", "Distancia de Cook máxima"), float(cook.max())))
        if cook.max() > 1:
            w.append(L("A point has Cook distance above 1: it pulls the fit strongly.",
                       "Un punto tiene distancia de Cook mayor que 1: arrastra el ajuste con fuerza."))
    except Exception:
        pass
    fv, fp = sf(res.fvalue), sf(res.f_pvalue)
    metrics["f_pvalue"] = fp
    for t, c in list(zip(dz.terms, res.params, strict=True))[:20]:
        metrics[f"coef_{t}"] = float(c)
    if n < 5 * k:
        w.append(L("Few rows per coefficient (under 5): estimates are unstable.", "Pocas filas por coeficiente (menos de 5): las estimaciones son inestables."))
    blocks = [
        rs.table(L("Coefficients", "Coeficientes"),
                 [H("Term", "Término"), H("Estimate", "Estimación"), H("Std. error", "Error estándar"), "t", H("p-value", "p-valor"),
                  H(f"CI low ({(1 - alpha) * 100:g}%)", f"IC inferior ({(1 - alpha) * 100:g}%)"), H("CI high", "IC superior")], rows,
                 note=L("Heteroskedasticity-robust (HC3) standard errors." if robust else "Classical standard errors.",
                        "Errores estándar robustos (HC3)." if robust else "Errores estándar clásicos.")),
        rs.scalars(L("Fit", "Ajuste"), [("R²", float(res.rsquared)), (L("Adjusted R²", "R² ajustado"), float(res.rsquared_adj)),
                                         ("F", fv), (L("F p-value", "p-valor de F"), fp), ("AIC", float(res.aic)), ("BIC", float(res.bic)),
                                         ("RMSE", rmse), ("n", n)]),
        rs.scalars(L("Residual diagnostics", "Diagnóstico de residuos"), diag) if diag else rs.text(""),
        rs.plot(L("Fitted vs residuals", "Ajustados vs residuos"),
                [rs.series(L("residuals", "residuos"), fitted.tolist(), resid.tolist(), kind="scatter"),
                 rs.series(L("zero", "cero"), [float(fitted.min()), float(fitted.max())], [0.0, 0.0])],
                x_label=L("Fitted values", "Valores ajustados"), y_label=L("Residuals", "Residuos")),
        rs.equation(L("Fitted equation", "Ecuación ajustada"), _equation(r"\hat{" + latex_name(yname) + "}", dz.terms, res.params)),
    ]
    lp = _line_plot(dz, fitted, yname)
    if lp:
        blocks.insert(3, lp)
    blocks = [b for b in blocks if not (b["type"] == "text" and not b["text"])]
    return rs.finish(blocks, metrics, w[:5])


def _reg_example() -> dict[str, Any]:
    r = random.Random(3)
    x = [float(i) for i in range(1, 21)]
    z = [r.uniform(0, 5) for _ in x]
    y = [2.0 + 1.5 * a - 0.8 * b + r.gauss(0, 1) for a, b in zip(x, z, strict=True)]
    return {"data": {"columns": {"y": [round(v, 3) for v in y], "x": x, "z": [round(v, 3) for v in z]}}, "y": "y", "x": ["x", "z"]}


# ---------------------------------------------------------------------------------------------------------------------
# GLM
# ---------------------------------------------------------------------------------------------------------------------

def _glm(p: dict[str, Any]) -> dict[str, Any]:
    np, sm = np_(), sm_()
    cols = pr.table(p, "data", min_rows=5)
    family = pr.choice(p, "family", ["binomial", "poisson", "gamma", "gaussian"], "binomial")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    yname = str(p.get("y"))
    dz = design(cols, p.get("y"), names(p, "x"), names(p, "categorical"))
    n, k = dz.X.shape
    y = dz.y
    if n <= k:
        raise bad_input(f"There are {n} complete rows for {k} coefficients.", f"Hay {n} filas completas para {k} coeficientes.")
    if family == "binomial" and not set(np.unique(y).tolist()) <= {0.0, 1.0}:
        raise bad_input("A binomial (logistic) response must contain only 0 and 1.", "Una respuesta binomial (logística) debe contener solo 0 y 1.")
    if family == "binomial" and len(set(y.tolist())) < 2:
        raise bad_input("The response has a single class.", "La respuesta tiene una sola clase.")
    if family == "poisson" and (y < 0).any():
        raise bad_input("A Poisson response must be a count (0 or more).", "Una respuesta Poisson debe ser un conteo (0 o más).")
    if family == "gamma" and (y <= 0).any():
        raise bad_input("A gamma response must be positive.", "Una respuesta gamma debe ser positiva.")
    if np.linalg.matrix_rank(dz.X) < k:
        raise numeric_failure("Some predictors are perfectly collinear; remove one.", "Algunos predictores son perfectamente colineales; quita uno.")
    fams = sm.families
    try:
        log_link = fams.links.Log()
    except AttributeError:  # pragma: no cover - old statsmodels
        log_link = fams.links.log()
    fam = {"binomial": fams.Binomial(), "poisson": fams.Poisson(), "gamma": fams.Gamma(link=log_link), "gaussian": fams.Gaussian()}[family]
    ratio_name = {"binomial": L("Odds ratio", "Razón de momios"), "poisson": L("Rate ratio", "Razón de tasas"),
                  "gamma": L("Ratio of means", "Razón de medias"), "gaussian": None}[family]
    try:
        with caught() as w:
            res = sm.GLM(y, dz.X, family=fam).fit()
    except Exception as exc:
        raise numeric_failure(f"The GLM could not be fitted ({str(exc)[:140]}).", "No se pudo ajustar el GLM; revisa los datos.") from None
    params, bse = np.asarray(res.params), np.asarray(res.bse)
    if not np.isfinite(params).all() or not np.isfinite(bse).all():
        raise numeric_failure("The fit diverged (perfect separation or extreme values).", "El ajuste divergió (separación perfecta o valores extremos).")
    if family == "binomial" and (np.abs(params) > 15).any():
        w.append(L("Some coefficients are huge: the classes may be (almost) perfectly separated.",
                   "Algunos coeficientes son enormes: las clases pueden estar (casi) perfectamente separadas."))
    if not res.converged:
        w.append(L("The fit did not fully converge.", "El ajuste no convergió del todo."))
    ci = np.asarray(res.conf_int(alpha=alpha))
    rows = []
    for i, t in enumerate(dz.terms):
        row = [t, float(params[i]), float(bse[i]), float(res.tvalues[i]), float(res.pvalues[i]), float(ci[i, 0]), float(ci[i, 1])]
        if ratio_name:
            row += [float(math.exp(min(params[i], 700))), float(math.exp(min(ci[i, 0], 700))), float(math.exp(min(ci[i, 1], 700)))]
        rows.append(row)
    heads = [H("Term", "Término"), H("Estimate (link scale)", "Estimación (escala del enlace)"), H("Std. error", "Error estándar"),
             "z", H("p-value", "p-valor"), H("CI low", "IC inferior"), H("CI high", "IC superior")]
    if ratio_name:
        heads += [ratio_name, H("Ratio CI low", "IC inferior de la razón"), H("Ratio CI high", "IC superior de la razón")]
    mu = np.asarray(res.fittedvalues)
    dev_res = np.asarray(res.resid_deviance)
    disp = float(res.pearson_chi2 / res.df_resid) if res.df_resid > 0 else float("nan")
    if family == "poisson" and disp > 1.5:
        w.append(L(f"Dispersion is {disp:.2f} (over 1.5): the counts are over-dispersed; standard errors are too small. Consider a negative binomial model.",
                   f"La dispersión es {disp:.2f} (mayor que 1.5): los conteos están sobredispersos; los errores estándar quedan cortos. Considera un modelo binomial negativo."))
    pseudo = 1 - float(res.deviance) / float(res.null_deviance) if res.null_deviance else float("nan")
    lhs = {"binomial": r"\log\frac{p}{1-p}", "poisson": r"\log\mu", "gamma": r"\log\mu", "gaussian": r"\mu"}[family]
    blocks = [
        rs.table(L("Coefficients", "Coeficientes"), heads, rows),
        rs.scalars(L("Fit", "Ajuste"), [(L("Deviance", "Devianza"), float(res.deviance)), (L("Null deviance", "Devianza nula"), float(res.null_deviance)),
                                         (L("Pseudo R² (deviance)", "Pseudo R² (devianza)"), pseudo), ("AIC", float(res.aic)),
                                         (L("Dispersion", "Dispersión"), disp), ("n", n), (L("Converged", "Convergió"), _yn(res.converged))]),
        rs.plot(L("Deviance residuals vs fitted", "Residuos de devianza vs ajustados"),
                [rs.series(L("residuals", "residuos"), mu.tolist(), dev_res.tolist(), kind="scatter")],
                x_label=L("Fitted mean", "Media ajustada"), y_label=L("Deviance residual", "Residuo de devianza")),
        rs.equation(L("Model", "Modelo"), _equation(lhs, dz.terms, params)),
    ]
    lp = _line_plot(dz, mu, yname)
    if lp:
        blocks.insert(2, lp)
    metrics = {"deviance": float(res.deviance), "null_deviance": float(res.null_deviance), "pseudo_r2": pseudo, "aic": float(res.aic),
               "dispersion": disp, "n": n}
    for t, c in list(zip(dz.terms, params, strict=True))[:20]:
        metrics[f"coef_{t}"] = float(c)
    return rs.finish(blocks, metrics, w[:5])


def _glm_example() -> dict[str, Any]:
    r = random.Random(5)
    x = [round(r.uniform(-2, 2), 3) for _ in range(60)]
    y = [1 if r.random() < 1 / (1 + math.exp(-(0.3 + 1.4 * v))) else 0 for v in x]
    return {"data": {"columns": {"y": y, "x": x}}, "y": "y", "x": ["x"], "family": "binomial"}


# ---------------------------------------------------------------------------------------------------------------------
# mixed model
# ---------------------------------------------------------------------------------------------------------------------

def _mixed(p: dict[str, Any]) -> dict[str, Any]:
    np, sm = np_(), sm_()
    cols = pr.table(p, "data", min_rows=6)
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    gname, slope = p.get("group_column"), p.get("random_slope") or None
    xs = names(p, "x")
    if slope and slope not in xs:
        raise bad_input("The random slope column must also be one of the fixed predictors.",
                        "La columna de pendiente aleatoria debe ser también uno de los predictores fijos.")
    dz = design(cols, p.get("y"), xs, names(p, "categorical"), groups=gname)
    labels = sorted(set(dz.groups))
    gid = np.asarray([labels.index(v) for v in dz.groups])
    n, k = dz.X.shape
    if len(labels) < 2:
        raise bad_input("A mixed model needs at least 2 groups.", "Un modelo mixto necesita al menos 2 grupos.")
    if n <= k + 1:
        raise bad_input("Too few rows for this model.", "Muy pocas filas para este modelo.")
    exog_re = np.column_stack([np.ones(n), dz.xs[slope]]) if slope else None
    warns: list[Any] = []
    if len(labels) < 5:
        warns.append(L("Fewer than 5 groups: the variance of the random effects is poorly estimated.",
                       "Menos de 5 grupos: la varianza de los efectos aleatorios se estima mal."))
    try:
        with caught() as w:
            res = sm.MixedLM(dz.y, dz.X, groups=gid, exog_re=exog_re).fit(reml=True)
    except Exception as exc:
        raise numeric_failure(f"The mixed model could not be fitted ({str(exc)[:140]}).", "No se pudo ajustar el modelo mixto; revisa los datos.") from None
    warns += w[:4]
    if not getattr(res, "converged", True):
        warns.append(L("The optimiser did not converge; treat the variances with care.", "El optimizador no convergió; usa las varianzas con cautela."))
    fe = np.asarray(res.fe_params)
    se = np.asarray(res.bse_fe)
    zc = float(__import__("scipy.stats", fromlist=["norm"]).norm.ppf(1 - alpha / 2))
    rows = [[t, float(fe[i]), float(se[i]), float(res.tvalues[i]), float(res.pvalues[i]), float(fe[i] - zc * se[i]), float(fe[i] + zc * se[i])]
            for i, t in enumerate(dz.terms)]
    cov_re = np.atleast_2d(np.asarray(res.cov_re, dtype=float))
    resid_var = float(res.scale)
    icc = float(cov_re[0, 0] / (cov_re[0, 0] + resid_var)) if (cov_re[0, 0] + resid_var) > 0 else float("nan")
    vc_rows = [[L("Group intercept variance", "Varianza del intercepto por grupo"), float(cov_re[0, 0])]]
    if slope:
        vc_rows += [[L(f"Slope variance ({slope})", f"Varianza de la pendiente ({slope})"), float(cov_re[1, 1])],
                    [L("Intercept-slope covariance", "Covarianza intercepto-pendiente"), float(cov_re[0, 1])]]
    vc_rows.append([L("Residual variance", "Varianza residual"), resid_var])
    if cov_re[0, 0] < 1e-8:
        warns.append(L("The group variance is estimated at zero: groups add no clustering beyond the fixed effects.",
                       "La varianza entre grupos se estima en cero: los grupos no agregan agrupamiento más allá de los efectos fijos."))
    re_map = res.random_effects
    blup = [float(np.asarray(re_map[i], dtype=float).ravel()[0]) for i in range(len(labels))]
    blocks = [
        rs.table(L("Fixed effects", "Efectos fijos"),
                 [H("Term", "Término"), H("Estimate", "Estimación"), H("Std. error", "Error estándar"), "z", H("p-value", "p-valor"),
                  H("CI low", "IC inferior"), H("CI high", "IC superior")], rows),
        rs.table(L("Variance components", "Componentes de varianza"), [H("Component", "Componente"), H("Estimate", "Estimación")], vc_rows),
        rs.scalars(L("Fit", "Ajuste"), [(L("Groups", "Grupos"), len(labels)), ("n", n), (L("ICC", "ICC"), icc),
                                         (L("REML log-likelihood", "Log-verosimilitud REML"), float(res.llf))]),
        rs.plot(L("Group intercept deviations (BLUPs)", "Desviaciones del intercepto por grupo (BLUP)"),
                [rs.series(L("deviation", "desviación"), labels, blup, kind="bar")], y_label=L("Deviation from the mean intercept", "Desviación del intercepto medio")),
        rs.equation(L("Model", "Modelo"), r"y_{ij} = \mathbf{x}_{ij}^{\top}\boldsymbol\beta + b_{0j}" + (r" + b_{1j} x_{ij}" if slope else "") + r" + \varepsilon_{ij}"),
    ]
    metrics = {"icc": icc, "loglik": float(res.llf), "group_var": float(cov_re[0, 0]), "resid_var": resid_var, "n_groups": len(labels), "n": n}
    for t, c in list(zip(dz.terms, fe, strict=True))[:20]:
        metrics[f"coef_{t}"] = float(c)
    return rs.finish(blocks, metrics, warns)


def _mixed_example() -> dict[str, Any]:
    r = random.Random(1)
    grp, x, y = [], [], []
    for gi in range(6):
        b = r.gauss(0, 1.5)
        for j in range(8):
            xv = round(r.uniform(0, 10), 3)
            grp.append(f"s{gi + 1}")
            x.append(xv)
            y.append(round(2 + 0.8 * xv + b + r.gauss(0, 0.7), 3))
    return {"data": {"columns": {"y": y, "x": x, "subject": grp}}, "y": "y", "x": ["x"], "group_column": "subject"}


# ---------------------------------------------------------------------------------------------------------------------
# Bayesian
# ---------------------------------------------------------------------------------------------------------------------

def _hdi(dist: Any, level: float) -> tuple[float, float]:
    np = np_()
    lows = np.linspace(0, 1 - level, 801)
    lo, hi = dist.ppf(lows), dist.ppf(lows + level)
    i = int(np.argmin(hi - lo))
    return float(lo[i]), float(hi[i])


def _bayes_proportion(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    k = pr.integer(p, "successes", None, lo=0, required=True)
    n = pr.integer(p, "trials", None, lo=1, required=True)
    if k > n:
        raise bad_input("Successes cannot exceed trials.", "Los éxitos no pueden superar los ensayos.")
    a0, b0 = pr.number(p, "prior_a", 1.0, lo=0.001, hi=1e6), pr.number(p, "prior_b", 1.0, lo=0.001, hi=1e6)
    thr = pr.number(p, "threshold", 0.5, lo=0, hi=1)
    level = pr.number(p, "credible_level", 0.95, lo=0.5, hi=0.999)
    a, b = a0 + k, b0 + n - k
    post, prior = st.beta(a, b), st.beta(a0, b0)
    lo, hi = (float(x) for x in post.interval(level))
    hlo, hhi = _hdi(post, level)
    prob = float(post.sf(thr))
    mode = (a - 1) / (a + b - 2) if a > 1 and b > 1 else (0.0 if a <= 1 else 1.0)
    grid = np.linspace(0.0005, 0.9995, 400)
    blocks = [
        rs.scalars(L("Posterior of the proportion", "Posterior de la proporción"),
                   [(L("Posterior mean", "Media posterior"), float(post.mean())), (L("Posterior median", "Mediana posterior"), float(post.median())),
                    (L("Posterior mode", "Moda posterior"), float(mode)),
                    (L("Credible interval low", "Intervalo creíble inferior"), lo), (L("Credible interval high", "Intervalo creíble superior"), hi),
                    (L("HDI low", "HDI inferior"), hlo), (L("HDI high", "HDI superior"), hhi),
                    (L(f"P(p > {thr:g})", f"P(p > {thr:g})"), prob), ("Beta(a, b)", f"({a:g}, {b:g})")]),
        rs.plot(L("Prior and posterior", "A priori y a posteriori"),
                [rs.series(L("prior", "a priori"), grid.tolist(), prior.pdf(grid).tolist()),
                 rs.series(L("posterior", "a posteriori"), grid.tolist(), post.pdf(grid).tolist())],
                x_label="p", y_label=L("Density", "Densidad")),
        rs.equation(L("Conjugate update", "Actualización conjugada"),
                    r"p \mid k,n \sim \mathrm{Beta}(a_0 + k,\; b_0 + n - k)"),
    ]
    warns = []
    if n < 10:
        warns.append(L("Very few trials: the prior dominates the answer.", "Muy pocos ensayos: la distribución a priori domina la respuesta."))
    return rs.finish(blocks, {"posterior_mean": float(post.mean()), "ci_low": lo, "ci_high": hi, "hdi_low": hlo, "hdi_high": hhi,
                              "prob_above": prob, "alpha_post": a, "beta_post": b}, warns)


def _bayes_ab(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    ka = pr.integer(p, "successes_a", None, lo=0, required=True)
    na = pr.integer(p, "trials_a", None, lo=1, required=True)
    kb = pr.integer(p, "successes_b", None, lo=0, required=True)
    nb = pr.integer(p, "trials_b", None, lo=1, required=True)
    if ka > na or kb > nb:
        raise bad_input("Successes cannot exceed trials.", "Los éxitos no pueden superar los ensayos.")
    a0, b0 = pr.number(p, "prior_a", 1.0, lo=0.001, hi=1e6), pr.number(p, "prior_b", 1.0, lo=0.001, hi=1e6)
    level = pr.number(p, "credible_level", 0.95, lo=0.5, hi=0.999)
    ns = pr.integer(p, "samples", 100000, lo=1000, hi=500000)
    seed = pr.integer(p, "seed", 0, lo=0, hi=2**31 - 1)
    rng = np.random.default_rng(seed)
    aa, ba, ab, bb = a0 + ka, b0 + na - ka, a0 + kb, b0 + nb - kb
    pa, pb = rng.beta(aa, ba, ns), rng.beta(ab, bb, ns)
    diff = pb - pa
    tail = (1 - level) / 2 * 100
    d_lo, d_hi = (float(x) for x in np.percentile(diff, [tail, 100 - tail]))
    rel = diff / np.maximum(pa, 1e-12)
    r_lo, r_hi = (float(x) for x in np.percentile(rel, [tail, 100 - tail]))
    p_b = float((diff > 0).mean())
    loss_b, loss_a = float(np.maximum(-diff, 0).mean()), float(np.maximum(diff, 0).mean())
    grid = np.linspace(0.0005, 0.9995, 500)
    da, db = st.beta(aa, ba), st.beta(ab, bb)
    cnt, edges = np.histogram(diff, bins=40)
    blocks = [
        rs.scalars(L("A/B result", "Resultado A/B"),
                   [(L("P(B > A)", "P(B > A)"), p_b), (L("Mean of A", "Media de A"), float(da.mean())), (L("Mean of B", "Media de B"), float(db.mean())),
                    (L("Expected uplift (B - A)", "Mejora esperada (B - A)"), float(diff.mean())),
                    (L("Expected relative uplift", "Mejora relativa esperada"), float(rel.mean())),
                    (L("Difference CI low", "IC de la diferencia inferior"), d_lo), (L("Difference CI high", "IC de la diferencia superior"), d_hi),
                    (L("Relative uplift CI low", "IC de la mejora relativa inferior"), r_lo), (L("Relative uplift CI high", "IC de la mejora relativa superior"), r_hi),
                    (L("Expected loss if you pick B", "Pérdida esperada si eliges B"), loss_b), (L("Expected loss if you pick A", "Pérdida esperada si eliges A"), loss_a)]),
        rs.plot(L("Posterior of each arm", "Posterior de cada brazo"),
                [rs.series("A", grid.tolist(), da.pdf(grid).tolist()), rs.series("B", grid.tolist(), db.pdf(grid).tolist())],
                x_label=L("Conversion rate", "Tasa de conversión"), y_label=L("Density", "Densidad")),
        rs.plot(L("Posterior of the difference (B - A)", "Posterior de la diferencia (B - A)"),
                [rs.series(L("draws", "simulaciones"), ((edges[:-1] + edges[1:]) / 2).tolist(), cnt.tolist(), kind="bar")],
                x_label="B - A", y_label=L("Count", "Frecuencia")),
        rs.text(L(f"Monte Carlo with {ns} draws and seed {seed}; each arm is Beta(a0 + successes, b0 + failures).",
                  f"Monte Carlo con {ns} simulaciones y semilla {seed}; cada brazo es Beta(a0 + éxitos, b0 + fracasos).")),
    ]
    warns = []
    if min(na, nb) < 30:
        warns.append(L("A small arm: the prior weighs heavily in the result.", "Un brazo pequeño: la distribución a priori pesa mucho en el resultado."))
    return rs.finish(blocks, {"prob_b_better": p_b, "expected_uplift": float(diff.mean()), "rel_uplift": float(rel.mean()),
                              "diff_ci_low": d_lo, "diff_ci_high": d_hi, "expected_loss_b": loss_b, "mean_a": float(da.mean()), "mean_b": float(db.mean())}, warns)


def _bayes_mean(p: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.science.tools._stats_tests import _values
    np, st = np_(), st_()
    x = np.asarray(_values(p, "numbers", "column"), dtype=float)
    n = x.size
    level = pr.number(p, "credible_level", 0.95, lo=0.5, hi=0.999)
    mu0 = pr.number(p, "prior_mean", 0.0)
    k0 = pr.number(p, "prior_kappa", 0.0, lo=0, hi=1e9)
    nu0 = pr.number(p, "prior_nu", 0.0, lo=0, hi=1e9)
    v0 = pr.number(p, "prior_var", 1.0, lo=1e-12, hi=1e18)
    thr = pr.number(p, "threshold", None)
    xb, s2 = float(x.mean()), float(x.var(ddof=1))
    if s2 <= 0:
        raise numeric_failure("All values are equal: the variance posterior is degenerate.", "Todos los valores son iguales: la posterior de la varianza es degenerada.")
    if k0 == 0 and nu0 == 0:  # reference prior p(mu, sigma^2) ∝ 1/sigma^2
        kn, mun, nun, sn2 = float(n), xb, n - 1.0, s2
    else:
        kn, nun = k0 + n, nu0 + n
        mun = (k0 * mu0 + n * xb) / kn
        sn2 = (nu0 * v0 + (n - 1) * s2 + k0 * n / kn * (xb - mu0) ** 2) / nun
    scale = math.sqrt(sn2 / kn)
    post = st.t(df=nun, loc=mun, scale=scale)
    lo, hi = (float(v) for v in post.interval(level))
    sig = st.invgamma(a=nun / 2, scale=nun * sn2 / 2)
    s_lo, s_hi = (math.sqrt(float(v)) for v in sig.interval(level))
    grid = np.linspace(float(post.ppf(0.0005)), float(post.ppf(0.9995)), 300)
    items: list[Any] = [(L("Posterior mean of μ", "Media posterior de μ"), mun), (L("Credible interval low", "Intervalo creíble inferior"), lo),
                        (L("Credible interval high", "Intervalo creíble superior"), hi), (L("Degrees of freedom", "Grados de libertad"), nun),
                        (L("Posterior scale", "Escala posterior"), scale), (L("σ credible low", "σ creíble inferior"), s_lo),
                        (L("σ credible high", "σ creíble superior"), s_hi)]
    metrics: dict[str, Any] = {"posterior_mean": mun, "ci_low": lo, "ci_high": hi, "df": nun, "sigma_low": s_lo, "sigma_high": s_hi}
    if thr is not None:
        pa = float(post.sf(thr))
        items.append((L(f"P(μ > {thr:g})", f"P(μ > {thr:g})"), pa))
        metrics["prob_above"] = pa
    blocks = [
        rs.scalars(L("Posterior of the mean", "Posterior de la media"), items),
        rs.plot(L("Posterior density of μ", "Densidad posterior de μ"), [rs.series("μ", grid.tolist(), post.pdf(grid).tolist())],
                x_label="μ", y_label=L("Density", "Densidad")),
        rs.equation(L("Marginal posterior", "Posterior marginal"), r"\mu \mid y \sim t_{\nu_n}\!\left(\mu_n,\; s_n^2/\kappa_n\right)"),
        rs.text(L("Reference prior p(μ, σ²) ∝ 1/σ² (the Bayesian interval then matches the classical t interval)."
                  if k0 == 0 and nu0 == 0 else "Normal-inverse-chi² conjugate prior from the values you gave.",
                  "A priori de referencia p(μ, σ²) ∝ 1/σ² (el intervalo bayesiano coincide con el intervalo t clásico)."
                  if k0 == 0 and nu0 == 0 else "A priori conjugada normal-inversa-chi² con los valores que diste.")),
    ]
    warns = [L("Very few values: the posterior is wide.", "Muy pocos valores: la posterior es ancha.")] if n < 5 else []
    return rs.finish(blocks, metrics, warns)


def _bayes_regression(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=3)
    level = pr.number(p, "credible_level", 0.95, lo=0.5, hi=0.999)
    tau = pr.number(p, "prior_scale", 100.0, lo=0.01, hi=1e6)
    a0, b0 = pr.number(p, "prior_a", 0.001, lo=1e-9, hi=1e6), pr.number(p, "prior_b", 0.001, lo=1e-9, hi=1e6)
    yname = str(p.get("y"))
    dz = design(cols, p.get("y"), names(p, "x"), names(p, "categorical"))
    X, y = dz.X, dz.y
    n, k = X.shape
    try:
        prec = np.eye(k) / tau ** 2 + X.T @ X
        Vn = np.linalg.inv(prec)
    except np.linalg.LinAlgError:
        raise numeric_failure("The design matrix is singular.", "La matriz de diseño es singular.") from None
    mn = Vn @ (X.T @ y)
    an = a0 + n / 2
    bn = b0 + 0.5 * float(y @ y - mn @ prec @ mn)
    if not bn > 0:
        raise numeric_failure("The posterior scale is not positive; check the data.", "La escala posterior no es positiva; revisa los datos.")
    df = 2 * an
    S = bn / an * Vn
    se = np.sqrt(np.diag(S))
    tc = float(st.t.ppf(1 - (1 - level) / 2, df))
    prob_pos = st.t.cdf(mn / se, df)
    rows = [[t, float(mn[i]), float(se[i]), float(mn[i] - tc * se[i]), float(mn[i] + tc * se[i]), float(prob_pos[i])] for i, t in enumerate(dz.terms)]
    sigma2 = bn / (an - 1) if an > 1 else float("nan")
    fitted = X @ mn
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(((y - fitted) ** 2).sum()) / ss_tot if ss_tot > 0 else float("nan")
    blocks = [
        rs.table(L("Posterior of the coefficients", "Posterior de los coeficientes"),
                 [H("Term", "Término"), H("Posterior mean", "Media posterior"), H("Posterior sd", "Desv. posterior"),
                  H(f"Credible low ({level * 100:g}%)", f"Creíble inferior ({level * 100:g}%)"), H("Credible high", "Creíble superior"), "P(β > 0)"], rows),
        rs.scalars(L("Noise and fit", "Ruido y ajuste"), [(L("Posterior mean of σ²", "Media posterior de σ²"), sigma2),
                                                         (L("σ (posterior mode of 1/σ² scale)", "σ (a partir de la media de σ²)"), math.sqrt(sigma2) if sigma2 == sigma2 else float("nan")),
                                                         (L("R² of the posterior-mean fit", "R² del ajuste con la media posterior"), r2), ("n", n)]),
        rs.equation(L("Conjugate model", "Modelo conjugado"),
                    r"\beta \mid \sigma^2 \sim N(0, \sigma^2\tau^2 I),\quad \sigma^2 \sim \mathrm{IG}(a_0, b_0),\quad \beta \mid y \sim t_{2a_n}(m_n, \tfrac{b_n}{a_n}V_n)"),
        rs.equation(L("Posterior mean equation", "Ecuación con la media posterior"), _equation(r"\hat{" + latex_name(yname) + "}", dz.terms, mn)),
    ]
    if dz.xs:
        xn = next(iter(dz.xs))
        xv = dz.xs[xn]
        gx = np.linspace(float(xv.min()), float(xv.max()), 60)
        base = np.zeros(k)
        base[0] = 1.0
        for i, t in enumerate(dz.terms):
            if t in dz.xs:
                base[i] = float(dz.xs[t].mean())
        ti = dz.terms.index(xn)
        grid_x = np.tile(base, (gx.size, 1))
        grid_x[:, ti] = gx
        m = grid_x @ mn
        q = np.einsum("ij,jk,ik->i", grid_x, Vn, grid_x)
        pred = tc * np.sqrt(bn / an * (1 + q))
        cred = tc * np.sqrt(bn / an * q)
        blocks.insert(2, rs.plot(L(f"Posterior predictive band for {xn}", f"Banda predictiva posterior para {xn}"),
                                 [rs.series(L("data", "datos"), xv.tolist(), y.tolist(), kind="scatter"),
                                  rs.series(L("predictive band", "banda predictiva"), gx.tolist(), m.tolist(), kind="band", y_lo=(m - pred).tolist(), y_hi=(m + pred).tolist()),
                                  rs.series(L("mean band", "banda de la media"), gx.tolist(), m.tolist(), kind="band", y_lo=(m - cred).tolist(), y_hi=(m + cred).tolist()),
                                  rs.series(L("posterior mean", "media posterior"), gx.tolist(), m.tolist())],
                                 x_label=xn, y_label=yname))
    metrics: dict[str, Any] = {"sigma2_mean": sigma2, "r2": r2, "n": n}
    for t, c in list(zip(dz.terms, mn, strict=True))[:20]:
        metrics[f"coef_{t}"] = float(c)
    warns = [L("Prior scale is on the raw units of the data; standardise very large or tiny scales first.",
               "La escala a priori está en las unidades originales; estandariza primero los datos de escala muy grande o muy pequeña.")] if (np.abs(X).max() > 1e4) else []
    return rs.finish(blocks, metrics, warns)


# ---------------------------------------------------------------------------------------------------------------------
# survival and equivalence
# ---------------------------------------------------------------------------------------------------------------------

def _survival(p: dict[str, Any]) -> dict[str, Any]:
    np = np_()
    sm_()
    from statsmodels.duration.survfunc import SurvfuncRight, survdiff
    cols = pr.table(p, "data", min_rows=3)
    tc, ec, gc = p.get("time_column"), p.get("event_column"), p.get("group_column") or None
    d = complete(cols, [tc, ec], [gc] if gc else [])
    t, e = np.asarray(d[tc], dtype=float), np.asarray(d[ec], dtype=float)
    if (t < 0).any():
        raise bad_input("Times cannot be negative.", "Los tiempos no pueden ser negativos.")
    if not set(np.unique(e).tolist()) <= {0.0, 1.0}:
        raise bad_input("The event column must be 1 (event) or 0 (censored).", "La columna de evento debe ser 1 (evento) o 0 (censurado).")
    labs = d[gc] if gc else ["all"] * t.size
    levels = list(split_groups(list(range(t.size)), labs, min_groups=1))
    rows, series_, metrics = [], [], {}
    for lv in levels:
        idx = np.asarray([i for i, v in enumerate(labs) if v == lv])
        if e[idx].sum() == 0:
            raise bad_input(f"Group {lv} has no events: the curve is flat.", f"El grupo {lv} no tiene eventos: la curva es plana.")
        sf_ = SurvfuncRight(t[idx], e[idx])
        med = float(sf_.quantile(0.5))
        rows.append([lv, int(idx.size), int(e[idx].sum()), med])
        times = [0.0, *map(float, sf_.surv_times)]
        probs = [1.0, *map(float, sf_.surv_prob)]
        series_.append(rs.series(str(lv), times, probs, kind="step"))
        if med == med:
            metrics[f"median_{lv}"] = med
    blocks = [rs.table(L("Groups", "Grupos"), [H("Group", "Grupo"), "n", H("Events", "Eventos"), H("Median survival", "Supervivencia mediana")], rows,
                       note=L("An empty median means the curve never fell to 50%.", "Una mediana vacía significa que la curva nunca bajó al 50%.")),
              rs.plot(L("Kaplan-Meier curves", "Curvas de Kaplan-Meier"), series_, x_label=L("Time", "Tiempo"), y_label=L("Survival probability", "Probabilidad de supervivencia"))]
    if len(levels) >= 2:
        gid = np.asarray([levels.index(v) for v in labs])
        chi, pv = survdiff(t, e, gid)
        blocks.insert(1, rs.scalars(L("Log-rank test", "Prueba log-rank"), [("χ²", float(chi)), ("df", len(levels) - 1), (L("p-value", "p-valor"), float(pv))]))
        metrics.update({"logrank_chi2": float(chi), "logrank_p": float(pv)})
    metrics["n"] = int(t.size)
    return rs.finish(blocks, metrics, [])


def _tost(p: dict[str, Any]) -> dict[str, Any]:
    np, st, _sm = np_(), st_(), sm_()
    from statsmodels.stats.weightstats import ttost_ind
    cols = pr.table(p, "data", min_rows=4)
    vc, gc = p.get("value_column"), p.get("group_column")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    low, upp = pr.number(p, "low", None, required=True), pr.number(p, "upp", None, required=True)
    if low >= upp:
        raise bad_input("The lower margin must be below the upper margin.", "El margen inferior debe ser menor que el superior.")
    d = complete(cols, [vc], [gc])
    groups = split_groups(d[vc], d[gc], min_groups=2, min_n=2)
    if len(groups) != 2:
        raise bad_input("TOST compares exactly 2 groups.", "TOST compara exactamente 2 grupos.")
    (la, a), (lb, b) = ((k, np.asarray(v, dtype=float)) for k, v in groups.items())
    pooled = pr.boolean(p, "equal_var", False)
    pval, (t1, p1, df1), (t2, p2, df2) = ttost_ind(a, b, low, upp, usevar="pooled" if pooled else "unequal")
    diff = float(a.mean() - b.mean())
    va, vb = float(a.var(ddof=1)), float(b.var(ddof=1))
    if pooled:
        sp2 = ((a.size - 1) * va + (b.size - 1) * vb) / (a.size + b.size - 2)
        se = math.sqrt(sp2 * (1 / a.size + 1 / b.size))
    else:
        se = math.sqrt(va / a.size + vb / b.size)
    tc = float(st.t.ppf(1 - alpha, df1))
    ci = (diff - tc * se, diff + tc * se)
    equiv = float(pval) < alpha
    blocks = [rs.scalars(L("Equivalence test (TOST)", "Prueba de equivalencia (TOST)"),
                         [(L(f"Mean difference ({la} - {lb})", f"Diferencia de medias ({la} - {lb})"), diff),
                          (L(f"{(1 - 2 * alpha) * 100:g}% CI low", f"IC {(1 - 2 * alpha) * 100:g}% inferior"), ci[0]),
                          (L("CI high", "IC superior"), ci[1]), (L("Lower test p", "p de la prueba inferior"), float(p1)),
                          (L("Upper test p", "p de la prueba superior"), float(p2)), (L("TOST p-value", "p-valor TOST"), float(pval)),
                          (L("Equivalent within the margins", "Equivalente dentro de los márgenes"), _yn(equiv))]),
              rs.equation(L("Hypotheses", "Hipótesis"), r"H_0:\ \Delta \le \Delta_L\ \text{or}\ \Delta \ge \Delta_U,\qquad H_1:\ \Delta_L < \Delta < \Delta_U"),
              rs.text(L("Equivalence is concluded when both one-sided tests reject, which is the same as the (1 - 2·alpha) interval lying inside the margins.",
                        "Se concluye equivalencia cuando ambas pruebas unilaterales rechazan, lo que equivale a que el intervalo (1 - 2·alfa) quede dentro de los márgenes."))]
    return rs.finish(blocks, {"p_value": float(pval), "mean_diff": diff, "ci_low": ci[0], "ci_high": ci[1], "equivalent": 1.0 if equiv else 0.0}, [])


# ---------------------------------------------------------------------------------------------------------------------
# catalog
# ---------------------------------------------------------------------------------------------------------------------

def _tool(tid: str, en: str, es: str, sen: str, ses: str, params: list[Any], run: Any, example: dict[str, Any],
          deps: tuple[str, ...] = MODEL_DEPS) -> Tool:
    return Tool(f"stats.{tid}", "stats", L(en, es), L(sen, ses), tuple(params), run, example, dependencies=deps)


def _y(en_h: str = "The numeric response you want to explain.", es_h: str = "La respuesta numérica que quieres explicar.") -> Any:
    return p_col("y", "Response (y)", "Respuesta (y)", en_h, es_h)


def _cred() -> Any:
    return P("credible_level", "number", "Credible level", "Nivel creíble",
             "Probability mass inside the credible interval, e.g. 0.95. Unlike a confidence interval it is a direct probability statement about the parameter.",
             "Masa de probabilidad dentro del intervalo creíble, p. ej. 0.95. A diferencia del intervalo de confianza, es una afirmación directa de probabilidad sobre el parámetro.",
             required=False, default=0.95, min=0.5, max=0.999)


def _prior(a: str = "prior_a", b: str = "prior_b") -> list[Any]:
    return [P(a, "number", "Prior a (successes)", "A priori a (éxitos)",
              "Beta prior pseudo-successes. 1 and 1 is a flat prior; use 0.5 and 0.5 for Jeffreys, or bigger values to encode earlier knowledge.",
              "Pseudo-éxitos de la beta a priori. 1 y 1 es plana; usa 0.5 y 0.5 para Jeffreys, o valores mayores para incluir conocimiento previo.",
              required=False, default=1.0, min=0.001, max=1e6),
            P(b, "number", "Prior b (failures)", "A priori b (fracasos)", "Beta prior pseudo-failures. Keep a + b small unless you truly have earlier data.",
              "Pseudo-fracasos de la beta a priori. Mantén a + b pequeño salvo que tengas datos previos reales.", required=False, default=1.0, min=0.001, max=1e6)]


def _int(name: str, en: str, es: str, hen: str, hes: str) -> Any:
    return P(name, "integer", en, es, hen, hes, min=0, max=10**9)


TOOLS: list[Tool] = [
    _tool("regression", "Linear regression (OLS / WLS)", "Regresión lineal (OLS / WLS)",
          "Coefficients with intervals, R², F, AIC, residual diagnostics and the fitted equation.",
          "Coeficientes con intervalos, R², F, AIC, diagnóstico de residuos y la ecuación ajustada.",
          [p_data(), _y(), *_predictors("", ""),
           p_col("weights", "Weights (optional)", "Pesos (opcional)", "Positive weights per row (for example 1/variance); turns OLS into weighted least squares.",
                 "Pesos positivos por fila (por ejemplo 1/varianza); convierte OLS en mínimos cuadrados ponderados.", required=False),
           P("robust", "bool", "Robust standard errors", "Errores estándar robustos",
             "Use HC3 standard errors that stay valid when the residual spread changes with the fitted value. Coefficients do not change.",
             "Usa errores estándar HC3, válidos aunque la dispersión de los residuos cambie con el valor ajustado. Los coeficientes no cambian.",
             required=False, default=False), p_alpha()],
          _regression, _reg_example()),
    _tool("glm", "Generalised linear model", "Modelo lineal generalizado (GLM)",
          "Logistic, Poisson, gamma or Gaussian regression with odds / rate ratios and deviance diagnostics.",
          "Regresión logística, Poisson, gamma o gaussiana con razones de momios / tasas y diagnóstico de devianza.",
          [p_data(), _y("The response: 0/1 for binomial, counts for Poisson, positive values for gamma.",
                        "La respuesta: 0/1 en binomial, conteos en Poisson, valores positivos en gamma."), *_predictors("", ""),
           P("family", "choice", "Family", "Familia",
             "Binomial (logit): yes/no outcomes. Poisson (log): counts. Gamma (log): positive skewed values. Gaussian: identity link, like OLS.",
             "Binomial (logit): resultados sí/no. Poisson (log): conteos. Gamma (log): valores positivos asimétricos. Gaussiana: enlace identidad, como OLS.",
             required=False, default="binomial",
             choices=opts(("binomial", "Binomial (logistic)", "Binomial (logística)"), ("poisson", "Poisson", "Poisson"), ("gamma", "Gamma", "Gamma"),
                          ("gaussian", "Gaussian", "Gaussiana"))), p_alpha()],
          _glm, _glm_example()),
    _tool("mixed_model", "Mixed-effects model", "Modelo de efectos mixtos",
          "Linear mixed model with a random intercept per group and an optional random slope.",
          "Modelo lineal mixto con intercepto aleatorio por grupo y pendiente aleatoria opcional.",
          [p_data(), _y(), *_predictors("", ""),
           p_col("group_column", "Group (random effect)", "Grupo (efecto aleatorio)", "The clustering unit, such as subject, batch or site. Rows of the same group share a random intercept.",
                 "La unidad de agrupamiento, como sujeto, lote o sitio. Las filas del mismo grupo comparten un intercepto aleatorio."),
           p_col("random_slope", "Random slope on", "Pendiente aleatoria en", "Optional: a numeric predictor whose slope also varies by group. Needs several rows per group.",
                 "Opcional: un predictor numérico cuya pendiente también varía por grupo. Requiere varias filas por grupo.", required=False), p_alpha()],
          _mixed, _mixed_example()),
    _tool("bayes_proportion", "Bayesian proportion", "Proporción bayesiana",
          "Beta-binomial posterior, credible and HDI intervals, and the probability of exceeding a threshold.",
          "Posterior beta-binomial, intervalos creíble y HDI, y probabilidad de superar un umbral.",
          [_int("successes", "Successes", "Éxitos", "Number of successes observed (for example conversions).", "Número de éxitos observados (por ejemplo conversiones)."),
           _int("trials", "Trials", "Ensayos", "Number of trials observed (visitors, patients, samples).", "Número de ensayos observados (visitantes, pacientes, muestras)."),
           *_prior(),
           P("threshold", "number", "Threshold", "Umbral", "Reports P(p > threshold), for example a target conversion rate.", "Reporta P(p > umbral), por ejemplo una tasa de conversión objetivo.",
             required=False, default=0.5, min=0, max=1), _cred()],
          _bayes_proportion, {"successes": 18, "trials": 60, "prior_a": 1, "prior_b": 1, "threshold": 0.25, "credible_level": 0.95}, ("numpy", "scipy")),
    _tool("bayes_ab", "Bayesian A/B test", "Prueba A/B bayesiana",
          "Two beta-binomial arms: P(B > A), expected uplift, credible interval and expected loss.",
          "Dos brazos beta-binomial: P(B > A), mejora esperada, intervalo creíble y pérdida esperada.",
          [_int("successes_a", "Successes A", "Éxitos A", "Conversions in arm A.", "Conversiones en el brazo A."),
           _int("trials_a", "Trials A", "Ensayos A", "Visitors / trials in arm A.", "Visitantes / ensayos en el brazo A."),
           _int("successes_b", "Successes B", "Éxitos B", "Conversions in arm B.", "Conversiones en el brazo B."),
           _int("trials_b", "Trials B", "Ensayos B", "Visitors / trials in arm B.", "Visitantes / ensayos en el brazo B."),
           *_prior(), _cred(),
           P("samples", "integer", "Monte Carlo draws", "Simulaciones Monte Carlo", "Posterior draws used for the difference. More draws reduce simulation noise; 100000 is plenty.",
             "Simulaciones de la posterior para la diferencia. Más simulaciones reducen el ruido; 100000 basta.", required=False, default=100000, min=1000, max=500000),
           p_seed()],
          _bayes_ab, {"successes_a": 120, "trials_a": 1000, "successes_b": 150, "trials_b": 1000, "samples": 50000, "seed": 0}, ("numpy", "scipy")),
    _tool("bayes_mean", "Bayesian mean", "Media bayesiana",
          "Normal model with unknown mean and variance: Student-t posterior and credible interval.",
          "Modelo normal con media y varianza desconocidas: posterior t de Student e intervalo creíble.",
          [P("numbers", "numbers", "Values", "Valores", "The sample, one number per line or separated by commas. Alternatively pick a table column.",
             "La muestra, un número por línea o separados por comas. También puedes elegir una columna de tabla.", required=False),
           p_data(required=False),
           p_col("column", "Column", "Columna", "Use a table column instead of the list of values.", "Usa una columna de la tabla en vez de la lista de valores.", required=False),
           _cred(),
           P("threshold", "number", "Threshold", "Umbral", "Optional value v: reports P(μ > v).", "Valor v opcional: reporta P(μ > v).", required=False),
           P("prior_mean", "number", "Prior mean", "Media a priori", "Center of the prior for the mean. Only used when the prior strength below is above 0.",
             "Centro de la a priori de la media. Solo se usa si la fuerza a priori de abajo es mayor que 0.", required=False, default=0.0),
           P("prior_kappa", "number", "Prior strength for the mean", "Fuerza a priori de la media", "Pseudo-observations behind the prior mean. 0 together with the next field 0 gives the reference prior.",
             "Pseudo-observaciones detrás de la media a priori. 0 junto con el siguiente campo en 0 da la a priori de referencia.", required=False, default=0.0, min=0, max=1e9),
           P("prior_nu", "number", "Prior strength for the variance", "Fuerza a priori de la varianza", "Pseudo-observations behind the prior variance.",
             "Pseudo-observaciones detrás de la varianza a priori.", required=False, default=0.0, min=0, max=1e9),
           P("prior_var", "number", "Prior variance", "Varianza a priori", "Guess of the variance when the prior strength for the variance is above 0.",
             "Estimación de la varianza cuando la fuerza a priori de la varianza es mayor que 0.", required=False, default=1.0, min=1e-12, max=1e18)],
          _bayes_mean, {"numbers": [4.9, 5.1, 5.3, 4.7, 5.0, 5.2, 4.8, 5.4, 5.1, 4.6, 5.0, 5.3], "credible_level": 0.95, "threshold": 5.0}, ("numpy", "scipy")),
    _tool("bayes_regression", "Bayesian linear regression", "Regresión lineal bayesiana",
          "Conjugate normal-inverse-gamma regression with credible intervals and a posterior predictive band.",
          "Regresión conjugada normal-gamma inversa con intervalos creíbles y banda predictiva posterior.",
          [p_data(), _y(), *_predictors("", ""), _cred(),
           P("prior_scale", "number", "Prior scale of coefficients", "Escala a priori de los coeficientes",
             "Standard deviation (in units of the noise) of the zero-centred prior on every coefficient. Large = weak prior; small shrinks coefficients toward 0 like ridge.",
             "Desviación estándar (en unidades del ruido) de la a priori centrada en cero de cada coeficiente. Grande = a priori débil; pequeña encoge hacia 0 como ridge.",
             required=False, default=100.0, min=0.01, max=1e6),
           P("prior_a", "number", "Noise prior a", "A priori del ruido a", "Shape of the inverse-gamma prior on the noise variance. Tiny values keep it vague.",
             "Forma de la a priori gamma inversa de la varianza del ruido. Valores diminutos la mantienen vaga.", required=False, default=0.001, min=1e-9, max=1e6),
           P("prior_b", "number", "Noise prior b", "A priori del ruido b", "Scale of the inverse-gamma prior on the noise variance. Tiny values keep it vague.",
             "Escala de la a priori gamma inversa de la varianza del ruido. Valores diminutos la mantienen vaga.", required=False, default=0.001, min=1e-9, max=1e6)],
          _bayes_regression, _reg_example(), ("numpy", "scipy")),
    _tool("survival", "Kaplan-Meier and log-rank", "Kaplan-Meier y log-rank",
          "Survival curves, median survival and a log-rank comparison of groups.",
          "Curvas de supervivencia, mediana de supervivencia y comparación log-rank entre grupos.",
          [p_data(), p_col("time_column", "Time column", "Columna de tiempo", "Time until the event or until the subject left the study.",
                           "Tiempo hasta el evento o hasta que el sujeto salió del estudio."),
           p_col("event_column", "Event column", "Columna de evento", "1 if the event happened, 0 if the time is censored (no event seen).",
                 "1 si el evento ocurrió, 0 si el tiempo es censurado (no se vio el evento)."),
           p_col("group_column", "Group column (optional)", "Columna de grupos (opcional)", "Compare curves of several groups with a log-rank test.",
                 "Compara las curvas de varios grupos con una prueba log-rank.", required=False)],
          _survival, {"data": {"columns": {"t": [5, 8, 12, 15, 20, 22, 30, 3, 6, 7, 9, 11, 14, 18], "e": [1, 1, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1, 1, 1],
                                           "arm": ["A"] * 7 + ["B"] * 7}}, "time_column": "t", "event_column": "e", "group_column": "arm"}),
    _tool("tost", "Equivalence test (TOST)", "Prueba de equivalencia (TOST)",
          "Show that two groups differ by less than a margin, with two one-sided t-tests.",
          "Demuestra que dos grupos difieren menos que un margen, con dos pruebas t unilaterales.",
          [p_data(), p_col("value_column", "Value column", "Columna de valores", "The numeric measurement.", "La medición numérica."),
           p_col("group_column", "Group column", "Columna de grupos", "Column with exactly two groups.", "Columna con exactamente dos grupos."),
           P("low", "number", "Lower margin", "Margen inferior", "Smallest difference (group A - B) you still call equivalent, in data units (usually negative).",
             "Menor diferencia (grupo A - B) que aún consideras equivalente, en unidades de los datos (normalmente negativa)."),
           P("upp", "number", "Upper margin", "Margen superior", "Largest difference (group A - B) you still call equivalent.", "Mayor diferencia (grupo A - B) que aún consideras equivalente."),
           P("equal_var", "bool", "Assume equal variances", "Suponer varianzas iguales", "Off uses unequal variances (Welch), the safer default.",
             "Apagado usa varianzas desiguales (Welch), la opción más segura.", required=False, default=False), p_alpha()],
          _tost, {"data": {"columns": {"g": ["A"] * 8 + ["B"] * 8, "y": [10.1, 9.8, 10.3, 10.0, 9.9, 10.2, 10.1, 9.7, 10.0, 10.2, 9.9, 10.1, 10.3, 9.8, 10.0, 10.1]}},
                  "value_column": "y", "group_column": "g", "low": -0.5, "upp": 0.5}),
]
