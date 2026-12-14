"""Classical tests of the stats area: summaries, t / ANOVA / rank tests, chi-square, correlation, power, bootstrap."""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import result as rs
from pycaret_server.science.catalog import Tool
from pycaret_server.science.tools._stats_common import (
    L, P, bad_input, caught, cat, complete, is_missing, names, np_, numeric_failure, opts, p_alpha, p_alt,
    p_col, p_data, p_seed, pr, sf, split_groups, st_, to_float,
)

DEPS = ("numpy", "scipy")
H = L  # table headers are bilingual too


def _yn(b: Any) -> str:
    return "yes" if bool(b) else "no"


def _values(p: dict[str, Any], num_key: str, col_key: str, *, min_len: int = 2) -> list[float]:
    """A sample from a table column when ``col_key`` is set, else from the ``num_key`` list."""
    if p.get(col_key) and p.get("data"):
        cols = pr.table(p, "data", min_rows=1)
        vals = pr.float_column(cols, str(p[col_key]))
        if len(vals) < min_len:
            raise bad_input(f"The column {p[col_key]!r} needs at least {min_len} numeric values.",
                            f"La columna {p[col_key]!r} necesita al menos {min_len} valores numéricos.")
        return vals
    return pr.numbers(p, num_key, min_len=min_len, required=True)


def _tbl_p(rows: list[list[Any]]) -> list[list[Any]]:
    return rows


# ---------------------------------------------------------------------------------------------------------------------
# describe
# ---------------------------------------------------------------------------------------------------------------------

def _describe(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=1)
    cn = names(p, "columns") or list(cols)
    for n in cn:
        pr.column(cols, n)
    qs = pr.numbers(p, "quantiles") or [0.25, 0.5, 0.75]
    if any(q < 0 or q > 1 for q in qs):
        raise bad_input("The quantiles must be between 0 and 1.", "Los cuantiles deben estar entre 0 y 1.")
    qs = sorted(set(qs))
    num_rows: list[list[Any]] = []
    cat_rows: list[list[Any]] = []
    first_hist: tuple[str, Any] | None = None
    miss_total = 0
    for n in cn:
        raw = cols[n]
        miss = sum(1 for x in raw if is_missing(x))
        miss_total += miss
        present = [x for x in raw if not is_missing(x)]
        vals = [to_float(x) for x in present]
        if present and all(v is not None for v in vals):
            a = np.asarray(vals, dtype=float)
            sd = float(a.std(ddof=1)) if a.size > 1 else float("nan")
            sk = float(st.skew(a, bias=False)) if a.size > 2 and a.std() > 0 else float("nan")
            ku = float(st.kurtosis(a, bias=False)) if a.size > 3 and a.std() > 0 else float("nan")
            num_rows.append([n, a.size, miss, float(a.mean()), sd, float(a.min()),
                             *[float(np.quantile(a, q)) for q in qs], float(a.max()), sk, ku])
            if first_hist is None:
                first_hist = (n, a)
        else:
            counts: dict[str, int] = {}
            for x in present:
                counts[cat(x)] = counts.get(cat(x), 0) + 1
            top = max(counts, key=lambda k: counts[k]) if counts else ""
            cat_rows.append([n, len(present), miss, len(counts), top, counts.get(top, 0)])
    blocks: list[dict[str, Any]] = []
    if num_rows:
        heads = [H("Column", "Columna"), "n", H("Missing", "Faltantes"), H("Mean", "Media"), H("Std. dev.", "Desv. est."),
                 H("Min", "Mín"), *[f"q{q * 100:g}" for q in qs], H("Max", "Máx"), H("Skewness", "Asimetría"),
                 H("Excess kurtosis", "Curtosis (exceso)")]
        blocks.append(rs.table(L("Numeric columns", "Columnas numéricas"), heads, num_rows))
    if cat_rows:
        heads = [H("Column", "Columna"), "n", H("Missing", "Faltantes"), H("Distinct", "Distintos"),
                 H("Most common", "Más frecuente"), H("Count", "Frecuencia")]
        blocks.append(rs.table(L("Text / category columns", "Columnas de texto / categoría"), heads, cat_rows))
    if first_hist is not None:
        name, a = first_hist
        bins = max(5, min(40, int(math.ceil(math.log2(a.size) + 1))))
        cnt, edges = np.histogram(a, bins=bins)
        mid = (edges[:-1] + edges[1:]) / 2
        blocks.append(rs.plot(L(f"Histogram of {name}", f"Histograma de {name}"),
                              [rs.series(name, mid, cnt, kind="bar")], x_label=name, y_label=L("Count", "Frecuencia")))
    warns = []
    if miss_total:
        warns.append(L(f"{miss_total} empty cells were found (counted per column, not imputed).",
                       f"Se encontraron {miss_total} celdas vacías (se cuentan por columna, no se imputan)."))
    return rs.finish(blocks, {"n_rows": len(next(iter(cols.values()))), "n_numeric": len(num_rows),
                              "n_missing": miss_total}, warns)


_DESCRIBE_EX = {"data": {"columns": {
    "age": [23, 31, 28, 45, 39, 52, 33, None, 41, 29, 36, 48],
    "score": [5.1, 6.2, 5.8, 7.9, 7.1, 8.4, 6.0, 6.6, 7.5, 5.5, 6.8, 8.0],
    "group": ["a", "a", "b", "b", "a", "b", "a", "b", "a", "b", "a", "b"]}}}


# ---------------------------------------------------------------------------------------------------------------------
# normality
# ---------------------------------------------------------------------------------------------------------------------

def _normality(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=3)
    name = p.get("column")
    x = np.asarray(pr.float_column(cols, name), dtype=float)
    if x.size < 3:
        raise bad_input("Normality tests need at least 3 values.", "Las pruebas de normalidad necesitan al menos 3 valores.")
    if float(x.std()) == 0.0:
        raise numeric_failure("All values are equal, so normality cannot be assessed.",
                              "Todos los valores son iguales, no se puede evaluar la normalidad.")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    rows: list[list[Any]] = []
    warns: list[Any] = []
    metrics: dict[str, Any] = {"n": x.size, "skew": float(st.skew(x)), "excess_kurtosis": float(st.kurtosis(x))}
    if x.size <= 5000:
        w, pv = st.shapiro(x)
        rows.append(["Shapiro-Wilk", float(w), float(pv), _yn(pv < alpha)])
        metrics["shapiro_p"] = float(pv)
    else:
        warns.append(L("Shapiro-Wilk is skipped above 5000 values (its p-value is unreliable there).",
                       "Shapiro-Wilk se omite con más de 5000 valores (su p-valor deja de ser fiable)."))
    if x.size >= 8:
        k2, pv = st.normaltest(x)
        rows.append(["D'Agostino K²", float(k2), float(pv), _yn(pv < alpha)])
        metrics["dagostino_p"] = float(pv)
    else:
        warns.append(L("D'Agostino K² needs at least 8 values and was skipped.",
                       "D'Agostino K² necesita al menos 8 valores y se omitió."))
    with caught():
        ad = st.anderson(x, dist="norm")
    crit = list(map(float, ad.critical_values))
    sigs = list(map(float, ad.significance_level))
    # Pick the critical value whose level is closest to alpha (levels are in percent).
    idx = min(range(len(sigs)), key=lambda i: abs(sigs[i] / 100.0 - alpha))
    rows.append([f"Anderson-Darling (≈{sigs[idx]:g}% critical {crit[idx]:.3f})", float(ad.statistic), None,
                 _yn(ad.statistic > crit[idx])])
    metrics["anderson_stat"] = float(ad.statistic)
    if x.size < 20:
        warns.append(L("With fewer than 20 values these tests have little power: a 'no' does not prove normality.",
                       "Con menos de 20 valores estas pruebas tienen poca potencia: un «no» no prueba normalidad."))
    (osm, osr), (slope, intercept, _r) = st.probplot(x, dist="norm")
    line = [float(slope * t + intercept) for t in (osm[0], osm[-1])]
    blocks = [
        rs.table(L("Normality tests", "Pruebas de normalidad"),
                 [H("Test", "Prueba"), H("Statistic", "Estadístico"), H("p-value", "p-valor"),
                  H("Reject normality", "Rechaza normalidad")], rows,
                 note=L(f"Decision at alpha = {alpha:g}.", f"Decisión con alfa = {alpha:g}.")),
        rs.plot(L("Normal Q-Q plot", "Gráfico Q-Q normal"),
                [rs.series(L("data", "datos"), osm, osr, kind="scatter"),
                 rs.series(L("normal line", "recta normal"), [float(osm[0]), float(osm[-1])], line)],
                x_label=L("Theoretical quantiles", "Cuantiles teóricos"), y_label=L("Ordered values", "Valores ordenados")),
    ]
    return rs.finish(blocks, metrics, warns)


_NORM_EX = {"data": {"columns": {"y": [4.9, 5.1, 5.3, 4.7, 5.0, 5.2, 4.8, 5.4, 5.1, 4.6, 5.0, 5.3, 4.9, 5.2, 5.1]}},
            "column": "y"}


# ---------------------------------------------------------------------------------------------------------------------
# t-test
# ---------------------------------------------------------------------------------------------------------------------

def _ttest(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=2)
    mode = pr.choice(p, "mode", ["one_sample", "two_sample", "paired"], "two_sample")
    alt = pr.choice(p, "alternative", ["two-sided", "greater", "less"], "two-sided")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    equal_var = pr.boolean(p, "equal_var", False)
    vc = p.get("value_column")
    desc: list[list[Any]] = []
    warns: list[Any] = []
    if mode == "one_sample":
        x = np.asarray(complete(cols, [vc])[vc], dtype=float)
        mu0 = pr.number(p, "mu0", 0.0)
        if x.size < 2:
            raise bad_input("A t-test needs at least 2 values.", "Una prueba t necesita al menos 2 valores.")
        res = st.ttest_1samp(x, mu0, alternative=alt)
        diff, sd = float(x.mean() - mu0), float(x.std(ddof=1))
        se, df, dval = sd / math.sqrt(x.size), x.size - 1.0, (float(x.mean() - mu0) / sd if sd > 0 else float("nan"))
        desc.append([str(vc), x.size, float(x.mean()), sd])
        tex = r"t = \frac{\bar{x} - \mu_0}{s / \sqrt{n}}"
        small = x.size
    elif mode == "paired":
        vc2 = p.get("value_column2")
        d = complete(cols, [vc, vc2])
        x, y = np.asarray(d[vc], dtype=float), np.asarray(d[vc2], dtype=float)
        if x.size < 2:
            raise bad_input("A t-test needs at least 2 pairs.", "Una prueba t necesita al menos 2 pares.")
        res = st.ttest_rel(x, y, alternative=alt)
        dd = x - y
        sd = float(dd.std(ddof=1))
        diff, se, df = float(dd.mean()), sd / math.sqrt(dd.size), dd.size - 1.0
        dval = diff / sd if sd > 0 else float("nan")
        desc += [[str(vc), x.size, float(x.mean()), float(x.std(ddof=1))],
                 [str(vc2), y.size, float(y.mean()), float(y.std(ddof=1))],
                 [L("difference", "diferencia"), dd.size, diff, sd]]
        tex = r"t = \frac{\bar{d}}{s_d / \sqrt{n}}"
        small = x.size
    else:
        gc = p.get("group_column")
        d = complete(cols, [vc], [gc])
        groups = split_groups(d[vc], d[gc], min_groups=2, min_n=2)
        ga, gb = p.get("group_a"), p.get("group_b")
        if ga or gb:
            ga, gb = cat(ga) if ga else None, cat(gb) if gb else None
            if ga not in groups or gb not in groups or ga == gb:
                raise bad_input("group_a and group_b must be two different groups present in the data.",
                                "group_a y group_b deben ser dos grupos distintos presentes en los datos.")
        else:
            if len(groups) != 2:
                raise bad_input(f"The grouping column has {len(groups)} groups: pick two with group_a and group_b "
                                "or use one-way ANOVA.",
                                f"La columna de grupos tiene {len(groups)} grupos: elige dos con group_a y group_b "
                                "o usa ANOVA de una vía.")
            ga, gb = list(groups)
        a, b = np.asarray(groups[ga], dtype=float), np.asarray(groups[gb], dtype=float)
        res = st.ttest_ind(a, b, equal_var=equal_var, alternative=alt)
        va, vb = float(a.var(ddof=1)), float(b.var(ddof=1))
        diff = float(a.mean() - b.mean())
        sp = math.sqrt(((a.size - 1) * va + (b.size - 1) * vb) / (a.size + b.size - 2))
        if equal_var:
            se, df = sp * math.sqrt(1 / a.size + 1 / b.size), a.size + b.size - 2.0
        else:
            sa, sb = va / a.size, vb / b.size
            se = math.sqrt(sa + sb)
            df = (sa + sb) ** 2 / ((sa ** 2 / (a.size - 1) if sa else 0) + (sb ** 2 / (b.size - 1) if sb else 0) or float("nan"))
        dval = diff / sp if sp > 0 else float("nan")
        desc += [[ga, a.size, float(a.mean()), math.sqrt(va)], [gb, b.size, float(b.mean()), math.sqrt(vb)]]
        tex = (r"t = \frac{\bar{x}_1 - \bar{x}_2}{s_p\sqrt{1/n_1 + 1/n_2}}" if equal_var
               else r"t = \frac{\bar{x}_1 - \bar{x}_2}{\sqrt{s_1^2/n_1 + s_2^2/n_2}}")
        small = min(a.size, b.size)
    if not se > 0 or not math.isfinite(se):
        raise numeric_failure("The standard error is zero (no variation), so the t statistic is undefined.",
                              "El error estándar es cero (sin variación), el estadístico t no está definido.")
    if small < 15:
        warns.append(L("Small sample (fewer than 15): the t-test assumes roughly normal data; check with the normality tool "
                       "or use the rank tests.",
                       "Muestra pequeña (menos de 15): la prueba t supone datos aproximadamente normales; revísalo con la "
                       "herramienta de normalidad o usa las pruebas de rangos."))
    if alt == "two-sided":
        tc = float(st.t.ppf(1 - alpha / 2, df))
        lo, hi = diff - tc * se, diff + tc * se
    elif alt == "greater":
        lo, hi = diff - float(st.t.ppf(1 - alpha, df)) * se, float("inf")
    else:
        lo, hi = float("-inf"), diff + float(st.t.ppf(1 - alpha, df)) * se
    hedges = dval * (1 - 3 / (4 * df - 1)) if math.isfinite(dval) and df > 1 else float("nan")
    tstat, pval = float(res.statistic), float(res.pvalue)
    blocks = [
        rs.scalars(L("t-test result", "Resultado de la prueba t"), [
            ("t", tstat), (L("Degrees of freedom", "Grados de libertad"), df), (L("p-value", "p-valor"), pval),
            (L("Mean difference", "Diferencia de medias"), diff),
            (L(f"{(1 - alpha) * 100:g}% CI low", f"IC {(1 - alpha) * 100:g}% inferior"), lo),
            (L(f"{(1 - alpha) * 100:g}% CI high", f"IC {(1 - alpha) * 100:g}% superior"), hi),
            ("Cohen d", dval), ("Hedges g", hedges),
            (L("Significant", "Significativo"), _yn(pval < alpha))]),
        rs.table(L("Groups", "Grupos"), [H("Sample", "Muestra"), "n", H("Mean", "Media"), H("Std. dev.", "Desv. est.")], desc),
        rs.equation(L("Statistic", "Estadístico"), tex),
        rs.plot(L("Means", "Medias"), [rs.series(L("mean", "media"), [str(r[0]) if not isinstance(r[0], dict) else r[0]["en"]
                                                                   for r in desc], [r[2] for r in desc], kind="bar")],
                y_label=L("Mean", "Media")),
    ]
    return rs.finish(blocks, {"t": tstat, "df": df, "p_value": pval, "mean_diff": diff, "ci_low": lo, "ci_high": hi,
                              "cohen_d": dval, "hedges_g": hedges}, warns)


_G2 = {"data": {"columns": {
    "g": ["A"] * 8 + ["B"] * 8,
    "y": [5.1, 4.9, 5.6, 5.3, 4.8, 5.5, 5.2, 5.0, 6.0, 5.8, 6.4, 5.9, 6.2, 6.6, 5.7, 6.1]}},
    "mode": "two_sample", "value_column": "y", "group_column": "g"}


# ---------------------------------------------------------------------------------------------------------------------
# one-way ANOVA + Tukey
# ---------------------------------------------------------------------------------------------------------------------

def _anova_oneway(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=3)
    vc, gc = p.get("value_column"), p.get("group_column")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    d = complete(cols, [vc], [gc])
    groups = split_groups(d[vc], d[gc], min_groups=2, min_n=2)
    arrs = [np.asarray(v, dtype=float) for v in groups.values()]
    k, n = len(arrs), sum(a.size for a in arrs)
    allv = np.concatenate(arrs)
    grand = float(allv.mean())
    ssb = float(sum(a.size * (a.mean() - grand) ** 2 for a in arrs))
    ssw = float(sum(((a - a.mean()) ** 2).sum() for a in arrs))
    dfb, dfw = k - 1, n - k
    if ssw <= 0:
        raise numeric_failure("Within-group variance is zero, so F is undefined.",
                              "La varianza dentro de los grupos es cero, F no está definido.")
    msb, msw = ssb / dfb, ssw / dfw
    fval = msb / msw
    pval = float(st.f.sf(fval, dfb, dfw))
    eta2 = ssb / (ssb + ssw)
    omega2 = max(0.0, (ssb - dfb * msw) / (ssb + ssw + msw))
    with caught():
        lev_p = float(st.levene(*arrs, center="median").pvalue)
    warns: list[Any] = []
    if lev_p < alpha:
        warns.append(L(f"Levene's test suggests unequal variances (p = {lev_p:.3g}); treat F with care or use Kruskal-Wallis.",
                       f"La prueba de Levene sugiere varianzas distintas (p = {lev_p:.3g}); usa F con cautela o Kruskal-Wallis."))
    if min(a.size for a in arrs) < 5:
        warns.append(L("Some groups have fewer than 5 values; the assumptions are hard to check.",
                       "Algunos grupos tienen menos de 5 valores; es difícil comprobar los supuestos."))
    means = [float(a.mean()) for a in arrs]
    labels = list(groups)
    tukey_rows: list[list[Any]] = []
    tk = st.tukey_hsd(*arrs)
    ci = tk.confidence_interval(confidence_level=1 - alpha)
    for i in range(k):
        for j in range(i + 1, k):
            tukey_rows.append([labels[i], labels[j], means[i] - means[j], float(ci.low[i, j]), float(ci.high[i, j]),
                               float(tk.pvalue[i, j]), _yn(tk.pvalue[i, j] < alpha)])
    blocks = [
        rs.table(L("One-way ANOVA", "ANOVA de una vía"),
                 [H("Source", "Fuente"), H("Sum of squares", "Suma de cuadrados"), "df", H("Mean square", "Cuadrado medio"),
                  "F", H("p-value", "p-valor")],
                 [[L("Between groups", "Entre grupos"), ssb, dfb, msb, fval, pval],
                  [L("Within groups", "Dentro de grupos"), ssw, dfw, msw, None, None]]),
        rs.scalars(L("Effect size and checks", "Tamaño del efecto y supuestos"),
                   [("η²", eta2), ("ω²", omega2), (L("Levene p-value", "p-valor de Levene"), lev_p)]),
        rs.table(L("Group summary", "Resumen por grupo"), [H("Group", "Grupo"), "n", H("Mean", "Media"), H("Std. dev.", "Desv. est.")],
                 [[lb, a.size, float(a.mean()), float(a.std(ddof=1))] for lb, a in zip(labels, arrs, strict=True)]),
        rs.table(L("Tukey HSD post-hoc", "Post-hoc de Tukey (HSD)"),
                 [H("Group A", "Grupo A"), H("Group B", "Grupo B"), H("Mean A - B", "Media A - B"),
                  H("CI low", "IC inferior"), H("CI high", "IC superior"), H("Adj. p-value", "p-valor ajustado"),
                  H("Significant", "Significativo")], tukey_rows),
        rs.equation(L("F statistic", "Estadístico F"), r"F = \frac{SS_B/(k-1)}{SS_W/(N-k)}"),
        rs.plot(L("Group means", "Medias por grupo"), [rs.series(L("mean", "media"), labels, means, kind="bar")],
                y_label=L("Mean", "Media")),
    ]
    return rs.finish(blocks, {"F": fval, "p_value": pval, "eta_squared": eta2, "omega_squared": omega2,
                              "levene_p": lev_p, "df_between": dfb, "df_within": dfw}, warns)


_G3 = {"data": {"columns": {
    "g": ["A"] * 6 + ["B"] * 6 + ["C"] * 6,
    "y": [5.1, 4.9, 5.6, 5.3, 4.8, 5.5, 6.0, 5.8, 6.4, 5.9, 6.2, 6.6, 7.1, 6.8, 7.4, 7.0, 6.9, 7.3]}},
    "value_column": "y", "group_column": "g"}


# ---------------------------------------------------------------------------------------------------------------------
# two-way ANOVA
# ---------------------------------------------------------------------------------------------------------------------

def _anova_twoway(p: dict[str, Any]) -> dict[str, Any]:
    np = np_()
    try:
        import pandas as pd
        from statsmodels.formula.api import ols
        from statsmodels.stats.anova import anova_lm
    except ImportError:  # pragma: no cover
        from pycaret_server.science.errors import missing_dependency
        raise missing_dependency("statsmodels") from None
    cols = pr.table(p, "data", min_rows=4)
    vc, fa, fb = p.get("value_column"), p.get("factor_a"), p.get("factor_b")
    if fa == fb:
        raise bad_input("Factor A and factor B must be different columns.", "El factor A y el factor B deben ser columnas distintas.")
    interaction = pr.boolean(p, "interaction", True)
    d = complete(cols, [vc], [fa, fb])
    df = pd.DataFrame({"y": d[vc], "A": d[fa], "B": d[fb]})
    if df["A"].nunique() < 2 or df["B"].nunique() < 2:
        raise bad_input("Each factor needs at least 2 levels.", "Cada factor necesita al menos 2 niveles.")
    cells = df.groupby(["A", "B"]).size()
    warns: list[Any] = []
    if interaction and (len(df) - df["A"].nunique() * df["B"].nunique()) <= 0:
        raise bad_input("There are no replicates per cell, so the interaction cannot be tested; turn the interaction off.",
                        "No hay réplicas por celda, no se puede probar la interacción; desactiva la interacción.")
    if cells.nunique() > 1:
        warns.append(L("The design is unbalanced; type II sums of squares are reported (main effects adjusted for each other).",
                       "El diseño no está balanceado; se reportan sumas de cuadrados tipo II (efectos principales ajustados entre sí)."))
    formula = "y ~ C(A) * C(B)" if interaction else "y ~ C(A) + C(B)"
    with caught() as w:
        model = ols(formula, df).fit()
        tab = anova_lm(model, typ=2)
    warns += [str(x) for x in w][:3]
    if model.df_resid <= 0:
        raise numeric_failure("No residual degrees of freedom left; add replicates.", "No quedan grados de libertad residuales; agrega réplicas.")
    ssr = float(tab.loc["Residual", "sum_sq"])
    label = {"C(A)": str(fa), "C(B)": str(fb), "C(A):C(B)": f"{fa} × {fb}", "Residual": L("Residual", "Residual")}
    rows, metrics = [], {}
    for key in tab.index:
        r = tab.loc[key]
        peta = float(r["sum_sq"]) / (float(r["sum_sq"]) + ssr) if key != "Residual" else None
        rows.append([label[key], float(r["sum_sq"]), float(r["df"]), float(r["sum_sq"]) / float(r["df"]),
                     None if key == "Residual" else float(r["F"]), None if key == "Residual" else float(r["PR(>F)"]), peta])
        if key != "Residual":
            tag = {"C(A)": "a", "C(B)": "b", "C(A):C(B)": "ab"}[key]
            metrics[f"p_{tag}"] = float(r["PR(>F)"])
            metrics[f"F_{tag}"] = float(r["F"])
    sets: dict[str, dict[str, list[float]]] = {}
    for a_, b_, y_ in zip(df["A"], df["B"], df["y"], strict=True):
        sets.setdefault(a_, {}).setdefault(b_, []).append(float(y_))
    b_levels = sorted(df["B"].unique())
    plots = [rs.series(f"{fa}={a_}", b_levels, [float(np.mean(sets[a_][b_])) if b_ in sets[a_] else None for b_ in b_levels])
             for a_ in sorted(sets)]
    blocks = [
        rs.table(L("Two-way ANOVA (type II)", "ANOVA de dos vías (tipo II)"),
                 [H("Source", "Fuente"), H("Sum of squares", "Suma de cuadrados"), "df", H("Mean square", "Cuadrado medio"),
                  "F", H("p-value", "p-valor"), H("Partial η²", "η² parcial")], rows),
        rs.plot(L("Interaction plot (cell means)", "Gráfico de interacción (medias por celda)"), plots,
                x_label=str(fb), y_label=L(f"Mean of {vc}", f"Media de {vc}")),
        rs.equation(L("Model", "Modelo"), r"y_{ijk} = \mu + \alpha_i + \beta_j" + (r" + (\alpha\beta)_{ij}" if interaction else "") + r" + \varepsilon_{ijk}"),
    ]
    metrics["r2"] = float(model.rsquared)
    return rs.finish(blocks, metrics, warns)


_G22 = {"data": {"columns": {
    "dose": ["low", "low", "low", "high", "high", "high"] * 2,
    "type": ["x"] * 6 + ["y"] * 6,
    "resp": [4.1, 4.4, 3.9, 6.0, 6.3, 5.8, 5.0, 5.3, 4.9, 6.8, 7.2, 6.9]}},
    "value_column": "resp", "factor_a": "dose", "factor_b": "type", "interaction": True}


# ---------------------------------------------------------------------------------------------------------------------
# non-parametric
# ---------------------------------------------------------------------------------------------------------------------

def _nonparametric(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=2)
    method = pr.choice(p, "method", ["mann_whitney", "wilcoxon", "kruskal"], "mann_whitney")
    alt = pr.choice(p, "alternative", ["two-sided", "greater", "less"], "two-sided")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    vc = p.get("value_column")
    warns: list[Any] = []
    summary: list[list[Any]] = []
    if method == "wilcoxon":
        vc2 = p.get("value_column2")
        d = complete(cols, [vc, vc2])
        x, y = np.asarray(d[vc], dtype=float), np.asarray(d[vc2], dtype=float)
        diffs = x - y
        nz = diffs[diffs != 0]
        if nz.size == 0:
            raise numeric_failure("All paired differences are zero.", "Todas las diferencias entre pares son cero.")
        if nz.size < diffs.size:
            warns.append(L(f"{diffs.size - nz.size} pairs with zero difference were dropped.",
                           f"Se descartaron {diffs.size - nz.size} pares con diferencia cero."))
        with caught() as w:
            res = st.wilcoxon(x, y, alternative=alt)
        warns += w[:2]
        ranks = st.rankdata(np.abs(nz))
        wp, wm = float(ranks[nz > 0].sum()), float(ranks[nz < 0].sum())
        eff = (wp - wm) / (wp + wm)
        stat_name, effect_name, effect = "W", L("Matched-pairs rank-biserial r", "r biserial de rangos (pares)"), eff
        summary = [[str(vc), x.size, float(np.median(x))], [str(vc2), y.size, float(np.median(y))]]
        tex = r"W = \sum_{d_i>0} R_i"
        ties = len(set(np.abs(nz).tolist())) < nz.size
    else:
        gc = p.get("group_column")
        d = complete(cols, [vc], [gc])
        groups = split_groups(d[vc], d[gc], min_groups=2, min_n=1)
        arrs = [np.asarray(v, dtype=float) for v in groups.values()]
        summary = [[lb, a.size, float(np.median(a))] for lb, a in zip(groups, arrs, strict=True)]
        ties = len(set(np.concatenate(arrs).tolist())) < sum(a.size for a in arrs)
        if method == "mann_whitney":
            if len(arrs) != 2:
                raise bad_input(f"Mann-Whitney compares exactly 2 groups (found {len(arrs)}); use Kruskal-Wallis.",
                                f"Mann-Whitney compara exactamente 2 grupos (hay {len(arrs)}); usa Kruskal-Wallis.")
            with caught() as w:
                res = st.mannwhitneyu(arrs[0], arrs[1], alternative=alt)
            warns += w[:2]
            u = float(res.statistic)
            n1, n2 = arrs[0].size, arrs[1].size
            stat_name, effect_name, effect = "U", L("Rank-biserial r", "r biserial de rangos"), 2 * u / (n1 * n2) - 1
            tex = r"U_1 = R_1 - \frac{n_1(n_1+1)}{2}"
        else:
            res = st.kruskal(*arrs)
            hval = float(res.statistic)
            stat_name, effect_name, effect = "H", "ε²", hval / (sum(a.size for a in arrs) - 1)
            tex = r"H = \frac{12}{N(N+1)}\sum_i \frac{R_i^2}{n_i} - 3(N+1)"
    if ties:
        warns.append(L("There are ties; p-values use a tie correction or a normal approximation.",
                       "Hay empates; los p-valores usan corrección por empates o aproximación normal."))
    stat, pval = float(res.statistic), float(res.pvalue)
    blocks = [
        rs.scalars(L("Rank test result", "Resultado de la prueba de rangos"),
                   [(stat_name, stat), (L("p-value", "p-valor"), pval), (effect_name, effect),
                    (L("Significant", "Significativo"), _yn(pval < alpha))]),
        rs.table(L("Samples", "Muestras"), [H("Sample", "Muestra"), "n", H("Median", "Mediana")], summary),
        rs.equation(L("Statistic", "Estadístico"), tex),
    ]
    return rs.finish(blocks, {"statistic": stat, "p_value": pval, "effect_size": effect}, warns)


_NP_EX = {"data": _G2["data"], "method": "mann_whitney", "value_column": "y", "group_column": "g"}


# ---------------------------------------------------------------------------------------------------------------------
# chi-square / Fisher
# ---------------------------------------------------------------------------------------------------------------------

def _chi_square(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=1)
    mode = pr.choice(p, "mode", ["raw", "counts"], "raw")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    correction = pr.boolean(p, "correction", True)
    warns: list[Any] = []
    if mode == "raw":
        rc, cc = p.get("row_column"), p.get("col_column")
        d = complete(cols, [], [rc, cc])
        rl = sorted(set(d[rc]))
        cl = sorted(set(d[cc]))
        obs = np.zeros((len(rl), len(cl)))
        for a, b in zip(d[rc], d[cc], strict=True):
            obs[rl.index(a), cl.index(b)] += 1
    else:
        cn = names(p, "count_columns")
        if len(cn) < 2:
            raise bad_input("Choose at least 2 count columns (one per category of the second variable).",
                            "Elige al menos 2 columnas de conteos (una por categoría de la segunda variable).")
        mat = []
        for n in cn:
            v = pr.float_column(cols, n, drop_missing=False)
            mat.append(v)
        obs = np.asarray(mat, dtype=float).T
        lab = p.get("row_column")
        rl = [cat(x) for x in pr.column(cols, lab)] if lab else [f"row {i + 1}" for i in range(obs.shape[0])]
        cl = cn
        if (obs < 0).any():
            raise bad_input("Counts cannot be negative.", "Los conteos no pueden ser negativos.")
    if obs.shape[0] < 2 or obs.shape[1] < 2:
        raise bad_input("A contingency table needs at least 2 rows and 2 columns of categories.",
                        "Una tabla de contingencia necesita al menos 2 filas y 2 columnas de categorías.")
    if (obs.sum(axis=0) == 0).any() or (obs.sum(axis=1) == 0).any():
        raise bad_input("A row or column of the table sums to zero.", "Una fila o columna de la tabla suma cero.")
    total = float(obs.sum())
    chi2_c, pv_c, dof, exp = st.chi2_contingency(obs, correction=correction)
    chi2_n = float(st.chi2_contingency(obs, correction=False)[0])
    pval, chi2 = float(pv_c), float(chi2_c)
    v = math.sqrt(chi2_n / (total * min(obs.shape[0] - 1, obs.shape[1] - 1)))
    if (exp < 5).any():
        warns.append(L(f"{int((exp < 5).sum())} of {exp.size} expected counts are below 5; the chi-square approximation is rough "
                       "(use Fisher for 2x2 or merge categories).",
                       f"{int((exp < 5).sum())} de {exp.size} conteos esperados son menores que 5; la aproximación chi-cuadrado es "
                       "pobre (usa Fisher en 2x2 o junta categorías)."))
    metrics = {"chi2": chi2, "p_value": pval, "dof": float(dof), "cramers_v": v, "n": total}
    blocks = [
        rs.scalars(L("Chi-square test of independence", "Prueba chi-cuadrado de independencia"),
                   [("χ²", chi2), ("df", int(dof)), (L("p-value", "p-valor"), pval), (L("Cramér's V", "V de Cramér"), v),
                    (L("Significant", "Significativo"), _yn(pval < alpha))]),
        rs.table(L("Observed counts", "Conteos observados"), [H("Category", "Categoría"), *[str(c) for c in cl]],
                 [[r, *obs[i].tolist()] for i, r in enumerate(rl)]),
        rs.table(L("Expected counts", "Conteos esperados"), [H("Category", "Categoría"), *[str(c) for c in cl]],
                 [[r, *exp[i].tolist()] for i, r in enumerate(rl)]),
        rs.table(L("Standardised residuals", "Residuos estandarizados"), [H("Category", "Categoría"), *[str(c) for c in cl]],
                 [[r, *((obs[i] - exp[i]) / np.sqrt(exp[i])).tolist()] for i, r in enumerate(rl)],
                 note=L("Values beyond ±2 mark the cells that drive the association.",
                        "Valores fuera de ±2 marcan las celdas que explican la asociación.")),
        rs.plot(L("Counts by category", "Conteos por categoría"),
                [rs.series(str(c), rl, obs[:, j].tolist(), kind="bar") for j, c in enumerate(cl)]),
        rs.equation(L("Statistic", "Estadístico"), r"\chi^2 = \sum \frac{(O - E)^2}{E}"),
    ]
    if obs.shape == (2, 2):
        if np.allclose(obs, np.round(obs)):
            alt = pr.choice(p, "alternative", ["two-sided", "greater", "less"], "two-sided")
            fr = st.fisher_exact(np.round(obs).astype(int), alternative=alt)
            orr, fp = float(fr.statistic if hasattr(fr, "statistic") else fr[0]), float(fr.pvalue if hasattr(fr, "pvalue") else fr[1])
            blocks.insert(1, rs.scalars(L("Fisher exact test (2x2)", "Prueba exacta de Fisher (2x2)"),
                                        [(L("Odds ratio", "Razón de momios"), orr), (L("p-value", "p-valor"), fp)]))
            metrics["fisher_p"] = fp
            metrics["odds_ratio"] = orr
        else:
            warns.append(L("Fisher exact needs whole counts and was skipped.", "Fisher exacto necesita conteos enteros y se omitió."))
    return rs.finish(blocks, metrics, warns)


_CHI_EX = {"data": {"columns": {"group": ["ctl", "trt"], "improved": [12, 28], "not_improved": [38, 22]}},
           "mode": "counts", "row_column": "group", "count_columns": ["improved", "not_improved"]}


# ---------------------------------------------------------------------------------------------------------------------
# correlation
# ---------------------------------------------------------------------------------------------------------------------

def _correlation(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    cols = pr.table(p, "data", min_rows=3)
    cn = names(p, "columns")
    if len(cn) < 2:
        raise bad_input("Choose at least 2 columns.", "Elige al menos 2 columnas.")
    if len(cn) > 30:
        raise bad_input("At most 30 columns.", "Máximo 30 columnas.")
    method = pr.choice(p, "method", ["pearson", "spearman", "kendall"], "pearson")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    series_: dict[str, list[float | None]] = {}
    for n in cn:
        out: list[float | None] = []
        for x in pr.column(cols, n):
            if is_missing(x):
                out.append(None)
                continue
            f = to_float(x)
            if f is None:
                raise bad_input(f"The column {n!r} has a value that is not a number: {x!r}.",
                                f"La columna {n!r} tiene un valor que no es un número: {x!r}.", column=n)
            out.append(f)
        series_[n] = out
    k = len(cn)
    r_m = [[float("nan")] * k for _ in range(k)]
    p_m = [[float("nan")] * k for _ in range(k)]
    pairs: list[list[Any]] = []
    warns: list[Any] = []
    fn = {"pearson": st.pearsonr, "spearman": st.spearmanr, "kendall": st.kendalltau}[method]
    for i in range(k):
        r_m[i][i], p_m[i][i] = 1.0, 0.0
        for j in range(i + 1, k):
            idx = [t for t, (a, b) in enumerate(zip(series_[cn[i]], series_[cn[j]], strict=True)) if a is not None and b is not None]
            if len(idx) < 3:
                warns.append(L(f"{cn[i]} vs {cn[j]}: fewer than 3 complete pairs.", f"{cn[i]} vs {cn[j]}: menos de 3 pares completos."))
                continue
            a = np.asarray([series_[cn[i]][t] for t in idx], dtype=float)
            b = np.asarray([series_[cn[j]][t] for t in idx], dtype=float)
            if a.std() == 0 or b.std() == 0:
                warns.append(L(f"{cn[i]} vs {cn[j]}: a column is constant, correlation undefined.",
                               f"{cn[i]} vs {cn[j]}: una columna es constante, la correlación no está definida."))
                continue
            res = fn(a, b)
            r, pv = float(res[0]), float(res[1])
            r_m[i][j] = r_m[j][i] = r
            p_m[i][j] = p_m[j][i] = pv
            lo = hi = None
            if method == "pearson" and len(idx) > 3 and abs(r) < 1:
                z, se = math.atanh(r), 1 / math.sqrt(len(idx) - 3)
                zc = float(st.norm.ppf(1 - alpha / 2))
                lo, hi = math.tanh(z - zc * se), math.tanh(z + zc * se)
            pairs.append([cn[i], cn[j], len(idx), r, pv, lo, hi, _yn(pv < alpha)])
    blocks = [
        rs.table(L("Pairs", "Pares"), [H("Variable 1", "Variable 1"), H("Variable 2", "Variable 2"), "n", "r", H("p-value", "p-valor"),
                                       H("CI low", "IC inferior"), H("CI high", "IC superior"), H("Significant", "Significativo")], pairs,
                 note=L("The confidence interval (Fisher z) is given for Pearson only; p-values are not adjusted for the number of pairs.",
                        "El intervalo de confianza (z de Fisher) es solo para Pearson; los p-valores no se ajustan por el número de pares.")),
        rs.table(L(f"{method.title()} matrix", f"Matriz {method}"), [H("Variable", "Variable"), *cn],
                 [[cn[i], *r_m[i]] for i in range(k)]),
        rs.table(L("p-value matrix", "Matriz de p-valores"), [H("Variable", "Variable"), *cn], [[cn[i], *p_m[i]] for i in range(k)]),
        rs.heatmap(L("Correlation heatmap", "Mapa de calor de correlaciones"), r_m, cn, cn),
    ]
    off = [abs(r_m[i][j]) for i in range(k) for j in range(i + 1, k) if r_m[i][j] == r_m[i][j]]
    pv = [p_m[i][j] for i in range(k) for j in range(i + 1, k) if p_m[i][j] == p_m[i][j]]
    metrics = {"max_abs_r": max(off) if off else None, "min_p": min(pv) if pv else None, "n_pairs": len(pairs)}
    if len(pairs) == 1:
        metrics["r"], metrics["p_value"] = pairs[0][3], pairs[0][4]
    return rs.finish(blocks, metrics, warns)


_CORR_EX = {"data": {"columns": {"x": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "y": [2.1, 3.9, 6.2, 7.8, 10.1, 12.2, 13.8, 16.1, 18.0, 20.3],
                                 "z": [5, 3, 6, 2, 7, 1, 8, 4, 9, 2]}}, "columns": ["x", "y", "z"], "method": "pearson"}


# ---------------------------------------------------------------------------------------------------------------------
# multiple testing
# ---------------------------------------------------------------------------------------------------------------------

def _multitest(p: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.science.tools._stats_common import sm_
    sm_()
    from statsmodels.stats.multitest import multipletests
    pv = pr.numbers(p, "pvalues", min_len=1, required=True)
    if any(x < 0 or x > 1 for x in pv):
        raise bad_input("p-values must be between 0 and 1.", "Los p-valores deben estar entre 0 y 1.")
    method = pr.choice(p, "method", ["bonferroni", "holm", "fdr_bh", "fdr_by", "sidak", "holm-sidak"], "holm")
    alpha = pr.number(p, "alpha", 0.05, lo=0.001, hi=0.5)
    reject, adj, _, _ = multipletests(pv, alpha=alpha, method=method)
    rows = [[i + 1, pv[i], float(adj[i]), _yn(reject[i])] for i in range(len(pv))]
    order = sorted(range(len(pv)), key=lambda i: pv[i])
    blocks = [
        rs.scalars(L("Correction summary", "Resumen de la corrección"),
                   [(L("Tests", "Pruebas"), len(pv)), (L("Rejected (raw)", "Rechazadas (crudo)"), int(sum(x < alpha for x in pv))),
                    (L("Rejected (adjusted)", "Rechazadas (ajustado)"), int(reject.sum()))]),
        rs.table(L("Adjusted p-values", "p-valores ajustados"),
                 [H("#", "#"), H("Raw p", "p crudo"), H("Adjusted p", "p ajustado"), H("Reject H0", "Rechaza H0")], rows),
        rs.plot(L("Raw vs adjusted p-values", "p-valores crudos vs ajustados"),
                [rs.series(L("raw", "crudo"), list(range(1, len(pv) + 1)), [pv[i] for i in order], kind="scatter"),
                 rs.series(L("adjusted", "ajustado"), list(range(1, len(pv) + 1)), [float(adj[i]) for i in order], kind="scatter")],
                x_label=L("Rank (smallest first)", "Posición (menor primero)"), y_label="p"),
    ]
    warns = []
    if method in ("fdr_bh", "fdr_by"):
        warns.append(L("FDR methods control the share of false discoveries, not the chance of any false positive.",
                       "Los métodos FDR controlan la proporción de falsos descubrimientos, no la probabilidad de algún falso positivo."))
    return rs.finish(blocks, {"n_tests": len(pv), "n_rejected": int(reject.sum()), "min_adjusted_p": float(min(adj))}, warns)


# ---------------------------------------------------------------------------------------------------------------------
# power
# ---------------------------------------------------------------------------------------------------------------------

def _power(p: dict[str, Any]) -> dict[str, Any]:
    np = np_()
    from pycaret_server.science.tools._stats_common import sm_
    sm_()
    from statsmodels.stats import power as pw
    from statsmodels.stats.proportion import proportion_effectsize
    test = pr.choice(p, "test", ["ttest_ind", "ttest_one", "two_proportions", "anova_oneway"], "ttest_ind")
    alt = pr.choice(p, "alternative", ["two-sided", "larger", "smaller"], "two-sided")
    alpha = pr.number(p, "alpha", 0.05, lo=0.0001, hi=0.5)
    ratio = pr.number(p, "ratio", 1.0, lo=0.1, hi=10)
    k = pr.integer(p, "k_groups", 3, lo=2, hi=20)
    eff = pr.number(p, "effect_size", None, lo=0.0001, hi=10)
    n = pr.number(p, "n", None, lo=2, hi=1e7)
    power = pr.number(p, "power", None, lo=0.01, hi=0.9999)
    p1, p2 = pr.number(p, "p1", None, lo=0.0001, hi=0.9999), pr.number(p, "p2", None, lo=0.0001, hi=0.9999)
    if test == "two_proportions" and eff is None and p1 is not None and p2 is not None:
        eff = abs(float(proportion_effectsize(p1, p2)))
    missing = [name for name, v in (("effect_size", eff), ("n", n), ("power", power)) if v is None]
    if len(missing) != 1:
        raise bad_input("Leave exactly one of effect size, n and power empty: that is the one the tool solves for.",
                        "Deja vacío exactamente uno entre tamaño del efecto, n y potencia: es el que la herramienta calcula.",
                        empty=len(missing))
    solve_for = missing[0]
    if test == "ttest_ind":
        obj = pw.TTestIndPower()

        def call(e: Any, nn: Any, pwr: Any) -> Any:
            return obj.solve_power(effect_size=e, nobs1=nn, alpha=alpha, power=pwr, ratio=ratio, alternative=alt)
        to_n, from_n = (lambda x: x), (lambda x: x)
        tex = r"n_1 \approx \frac{(1+1/r)\,(z_{1-\alpha/2}+z_{1-\beta})^2}{d^2}"
    elif test == "ttest_one":
        obj = pw.TTestPower()

        def call(e: Any, nn: Any, pwr: Any) -> Any:
            return obj.solve_power(effect_size=e, nobs=nn, alpha=alpha, power=pwr, alternative=alt)
        to_n, from_n = (lambda x: x), (lambda x: x)
        tex = r"n \approx \frac{(z_{1-\alpha/2}+z_{1-\beta})^2}{d^2}"
    elif test == "two_proportions":
        obj = pw.NormalIndPower()

        def call(e: Any, nn: Any, pwr: Any) -> Any:
            return obj.solve_power(effect_size=e, nobs1=nn, alpha=alpha, power=pwr, ratio=ratio, alternative=alt)
        to_n, from_n = (lambda x: x), (lambda x: x)
        tex = r"h = 2\arcsin\sqrt{p_1} - 2\arcsin\sqrt{p_2},\quad n_1 \approx \frac{(1+1/r)(z_{1-\alpha/2}+z_{1-\beta})^2}{h^2}"
    else:
        obj = pw.FTestAnovaPower()

        def call(e: Any, nn: Any, pwr: Any) -> Any:
            return obj.solve_power(effect_size=e, nobs=nn, alpha=alpha, power=pwr, k_groups=k)
        to_n, from_n = (lambda x: None if x is None else x * k), (lambda x: x / k)  # per group <-> total
        tex = r"f = \sigma_{means}/\sigma_{within},\quad \lambda = f^2 N"
    try:
        with caught():
            val = call(eff, to_n(n), power)
        val = sf(val)
    except Exception as exc:  # solver failures are numeric problems of the request
        raise numeric_failure(f"The power calculation did not converge ({str(exc)[:120]}).",
                              "El cálculo de potencia no convergió; revisa los valores.") from None
    if not math.isfinite(val):
        raise numeric_failure("The power calculation has no solution for these inputs.",
                              "El cálculo de potencia no tiene solución con estos datos.")
    if solve_for == "n":
        n_res = from_n(val)
        n_res_ceil = float(math.ceil(n_res - 1e-9))
        eff_res, pow_res = eff, power
    elif solve_for == "effect_size":
        n_res_ceil = n_res = n
        eff_res, pow_res = val, power
    else:
        n_res_ceil = n_res = n
        eff_res, pow_res = eff, val
    if solve_for == "n":  # achieved power with the whole-number n
        with caught():
            pow_ach = sf(call(eff_res, to_n(n_res_ceil), None))
    else:
        pow_ach = pow_res
    nmax = max(30.0, 2.5 * (n_res_ceil or 20))
    grid = np.unique(np.round(np.linspace(2, nmax, 60)))
    curve = []
    for nn in grid:
        with caught():
            curve.append(sf(call(eff_res, to_n(float(nn)), None)))
    k_tot = k if test == "anova_oneway" else (1 + ratio if test in ("ttest_ind", "two_proportions") else 1)
    scal: list[Any] = [(L("Effect size", "Tamaño del efecto"), eff_res), (L("n per group" if test != "ttest_one" else "n",
                                                                         "n por grupo" if test != "ttest_one" else "n"), n_res_ceil),
                       (L("Total n", "n total"), n_res_ceil * k_tot), (L("Power", "Potencia"), pow_ach), ("alpha", alpha),
                       (L("Solved for", "Calculado"), {"n": "n", "effect_size": L("effect size", "tamaño del efecto"),
                                                       "power": L("power", "potencia")}[solve_for])]
    series = [rs.series(L("power", "potencia"), grid.tolist(), curve)]
    if power is not None:
        series.append(rs.series(L("target", "objetivo"), [float(grid[0]), float(grid[-1])], [power, power]))
    blocks = [
        rs.scalars(L("Power analysis", "Análisis de potencia"), scal),
        rs.plot(L("Power curve", "Curva de potencia"), series, x_label=L("n per group" if test != "ttest_one" else "n",
                                                                       "n por grupo" if test != "ttest_one" else "n"),
                y_label=L("Power", "Potencia")),
        rs.equation(L("Large-sample approximation", "Aproximación para muestras grandes"), tex),
    ]
    warns = []
    if solve_for == "n":
        warns.append(L("n is rounded up to a whole number; the exact solution was " + f"{n_res:.2f}.",
                       "n se redondea hacia arriba; la solución exacta fue " + f"{n_res:.2f}."))
    return rs.finish(blocks, {"effect_size": eff_res, "n": n_res_ceil, "power": pow_ach, "alpha": alpha}, warns)


_POWER_EX = {"test": "ttest_ind", "effect_size": 0.5, "alpha": 0.05, "power": 0.8, "alternative": "two-sided"}


# ---------------------------------------------------------------------------------------------------------------------
# bootstrap
# ---------------------------------------------------------------------------------------------------------------------

def _corr_stat(x: Any, y: Any, axis: int = -1) -> Any:
    np = np_()
    xm = x - x.mean(axis=axis, keepdims=True)
    ym = y - y.mean(axis=axis, keepdims=True)
    return (xm * ym).sum(axis=axis) / np.sqrt((xm ** 2).sum(axis=axis) * (ym ** 2).sum(axis=axis))


def _bootstrap_ci(p: dict[str, Any]) -> dict[str, Any]:
    np, st = np_(), st_()
    stat = pr.choice(p, "statistic", ["mean", "median", "std", "correlation"], "mean")
    method = pr.choice(p, "method", ["BCa", "percentile", "basic"], "BCa")
    level = pr.number(p, "confidence_level", 0.95, lo=0.5, hi=0.999)
    nres = pr.integer(p, "n_resamples", 5000, lo=200, hi=50000)
    seed = pr.integer(p, "seed", 0, lo=0, hi=2**31 - 1)
    x = np.asarray(_values(p, "numbers", "column"), dtype=float)
    data: tuple[Any, ...] = (x,)
    if stat == "correlation":
        y = np.asarray(_values(p, "numbers2", "column2"), dtype=float)
        if y.size != x.size:
            raise bad_input("Both samples need the same number of values (paired).", "Ambas muestras necesitan la misma cantidad de valores (pareadas).")
        data = (x, y)
        fn = _corr_stat
        est = float(_corr_stat(x, y))
    else:
        fns = {"mean": lambda a, axis=-1: np.mean(a, axis=axis), "median": lambda a, axis=-1: np.median(a, axis=axis),
               "std": lambda a, axis=-1: np.std(a, axis=axis, ddof=1)}
        fn = fns[stat]
        est = float(fn(x))
    if x.size < 5:
        raise bad_input("The bootstrap needs at least 5 values.", "El bootstrap necesita al menos 5 valores.")
    warns: list[Any] = []
    if x.size < 20:
        warns.append(L("Small sample: bootstrap intervals are optimistic below ~20 values.",
                       "Muestra pequeña: los intervalos bootstrap son optimistas con menos de ~20 valores."))
    with caught():
        try:
            res = st.bootstrap(data, fn, vectorized=True, paired=len(data) > 1, n_resamples=nres, confidence_level=level,
                               method=method.lower() if method != "BCa" else "BCa", random_state=np.random.default_rng(seed))
        except Exception as exc:
            raise numeric_failure(f"The bootstrap failed ({str(exc)[:120]}); try the percentile method.",
                                  "El bootstrap falló; prueba con el método percentil.") from None
    lo, hi = float(res.confidence_interval.low), float(res.confidence_interval.high)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise numeric_failure("The interval is undefined (degenerate data); try the percentile method.",
                              "El intervalo no está definido (datos degenerados); prueba con el método percentil.")
    dist = np.asarray(res.bootstrap_distribution, dtype=float).ravel()
    cnt, edges = np.histogram(dist, bins=30)
    blocks = [
        rs.scalars(L("Bootstrap interval", "Intervalo bootstrap"),
                   [(L("Estimate", "Estimación"), est), (L("CI low", "IC inferior"), lo), (L("CI high", "IC superior"), hi),
                    (L("Bootstrap std. error", "Error estándar bootstrap"), float(res.standard_error)),
                    (L("Resamples", "Remuestreos"), nres), ("n", int(x.size))]),
        rs.plot(L("Bootstrap distribution", "Distribución bootstrap"),
                [rs.series(L("resamples", "remuestreos"), ((edges[:-1] + edges[1:]) / 2).tolist(), cnt.tolist(), kind="bar")],
                x_label=stat, y_label=L("Count", "Frecuencia")),
        rs.text(L(f"{method} interval at {level * 100:g}% from {nres} resamples with seed {seed}.",
                  f"Intervalo {method} al {level * 100:g}% con {nres} remuestreos y semilla {seed}.")),
    ]
    return rs.finish(blocks, {"estimate": est, "ci_low": lo, "ci_high": hi, "std_error": float(res.standard_error)}, warns)


_BOOT_EX = {"numbers": [4.9, 5.1, 5.3, 4.7, 5.0, 5.2, 4.8, 5.4, 5.1, 4.6, 5.0, 5.3, 4.9, 5.2, 5.1, 5.6, 4.5, 5.0, 5.2, 4.9],
            "statistic": "mean", "method": "BCa", "n_resamples": 2000, "seed": 0}


# ---------------------------------------------------------------------------------------------------------------------
# catalog entries
# ---------------------------------------------------------------------------------------------------------------------

def _vc(name: str = "value_column", en: str = "Value column", es: str = "Columna de valores", *, required: bool = True) -> Any:
    return p_col(name, en, es, "The numeric column to analyse (the measurement).",
                 "La columna numérica a analizar (la medición).", required=required)


def _gc(name: str = "group_column", en: str = "Group column", es: str = "Columna de grupos") -> Any:
    return p_col(name, en, es, "Column that says which group each row belongs to (text or numbers used as labels).",
                 "Columna que indica a qué grupo pertenece cada fila (texto o números usados como etiquetas).")


def _tool(tid: str, en: str, es: str, sen: str, ses: str, params: list[Any], run: Any, example: dict[str, Any],
          deps: tuple[str, ...] = DEPS) -> Tool:
    return Tool(f"stats.{tid}", "stats", L(en, es), L(sen, ses), tuple(params), run, example, dependencies=deps)


_MODEL_DEPS = ("numpy", "scipy", "statsmodels")

TOOLS: list[Tool] = [
    _tool("describe", "Descriptive summary", "Resumen descriptivo",
          "Count, mean, spread, quantiles, skewness, kurtosis and missing cells for each column.",
          "Conteo, media, dispersión, cuantiles, asimetría, curtosis y celdas vacías por columna.",
          [p_data(), p_col("columns", "Columns", "Columnas", "Columns to summarise. Leave empty to use all of them.",
                           "Columnas a resumir. Déjalo vacío para usar todas.", required=False, multi=True),
           P("quantiles", "numbers", "Quantiles", "Cuantiles", "Fractions between 0 and 1 to report, e.g. 0.05 0.5 0.95. Default: quartiles.",
             "Fracciones entre 0 y 1 a reportar, p. ej. 0.05 0.5 0.95. Por defecto: cuartiles.", required=False, default=[0.25, 0.5, 0.75])],
          _describe, _DESCRIBE_EX),
    _tool("normality", "Normality tests", "Pruebas de normalidad",
          "Shapiro-Wilk, D'Agostino K² and Anderson-Darling with a Q-Q plot.",
          "Shapiro-Wilk, D'Agostino K² y Anderson-Darling con un gráfico Q-Q.",
          [p_data(), _vc("column", "Column", "Columna"), p_alpha()], _normality, _NORM_EX),
    _tool("ttest", "t-test", "Prueba t",
          "One-sample, two-sample (Welch or pooled) and paired t-tests with confidence interval and Cohen d.",
          "Prueba t de una muestra, dos muestras (Welch o agrupada) y pareada, con intervalo de confianza y d de Cohen.",
          [p_data(),
           P("mode", "choice", "Test type", "Tipo de prueba",
             "One sample compares a mean to a value; two sample compares two groups; paired compares two measurements on the same rows.",
             "Una muestra compara una media con un valor; dos muestras compara dos grupos; pareada compara dos mediciones de las mismas filas.",
             required=False, default="two_sample",
             choices=opts(("one_sample", "One sample", "Una muestra"), ("two_sample", "Two samples", "Dos muestras"),
                          ("paired", "Paired", "Pareada"))),
           _vc(),
           p_col("group_column", "Group column (two samples)", "Columna de grupos (dos muestras)",
                 "Two-sample only: column with the group of each row; it must have exactly two groups unless you set A and B.",
                 "Solo dos muestras: columna con el grupo de cada fila; debe tener exactamente dos grupos salvo que fijes A y B.",
                 required=False),
           p_col("value_column2", "Second column (paired)", "Segunda columna (pareada)",
                 "Paired only: the second measurement of the same rows (difference = first - second).",
                 "Solo pareada: la segunda medición de las mismas filas (diferencia = primera - segunda).", required=False),
           P("group_a", "text", "Group A", "Grupo A", "Optional: first group label when the column has more than two groups.",
             "Opcional: etiqueta del primer grupo cuando la columna tiene más de dos grupos.", required=False),
           P("group_b", "text", "Group B", "Grupo B", "Optional: second group label (the difference is A - B).",
             "Opcional: etiqueta del segundo grupo (la diferencia es A - B).", required=False),
           P("mu0", "number", "Value to compare (one sample)", "Valor de comparación (una muestra)",
             "One sample only: the mean under the null hypothesis, e.g. a target or specification.",
             "Solo una muestra: la media bajo la hipótesis nula, p. ej. una meta o especificación.", required=False, default=0.0),
           P("equal_var", "bool", "Assume equal variances", "Suponer varianzas iguales",
             "Off uses Welch's test, which is safe when group spreads differ. On uses the pooled (Student) test.",
             "Apagado usa la prueba de Welch, segura cuando la dispersión difiere. Encendido usa la prueba agrupada (Student).",
             required=False, default=False),
           p_alt(), p_alpha()], _ttest, _G2),
    _tool("anova_oneway", "One-way ANOVA + Tukey", "ANOVA de una vía + Tukey",
          "Compare the means of several groups, with effect sizes, a Levene check and Tukey HSD pairs.",
          "Compara las medias de varios grupos, con tamaños de efecto, prueba de Levene y pares de Tukey HSD.",
          [p_data(), _vc(), _gc(), p_alpha()], _anova_oneway, _G3),
    _tool("anova_twoway", "Two-way ANOVA", "ANOVA de dos vías",
          "Two factors and optional interaction (type II sums of squares) plus an interaction plot.",
          "Dos factores e interacción opcional (sumas de cuadrados tipo II) con gráfico de interacción.",
          [p_data(), _vc(), p_col("factor_a", "Factor A", "Factor A", "First categorical column.", "Primera columna categórica."),
           p_col("factor_b", "Factor B", "Factor B", "Second categorical column.", "Segunda columna categórica."),
           P("interaction", "bool", "Include interaction", "Incluir interacción",
             "Tests whether the effect of A depends on B. Needs at least one replicate per cell; turn it off for designs without replicates.",
             "Prueba si el efecto de A depende de B. Requiere al menos una réplica por celda; apágalo en diseños sin réplicas.",
             required=False, default=True)],
          _anova_twoway, _G22, _MODEL_DEPS + ("pandas", "patsy")),
    _tool("nonparametric", "Rank tests", "Pruebas de rangos",
          "Mann-Whitney, Wilcoxon signed-rank or Kruskal-Wallis when data are not normal.",
          "Mann-Whitney, Wilcoxon de rangos con signo o Kruskal-Wallis cuando los datos no son normales.",
          [p_data(),
           P("method", "choice", "Test", "Prueba",
             "Mann-Whitney: two independent groups. Wilcoxon: two paired measurements. Kruskal-Wallis: three or more groups.",
             "Mann-Whitney: dos grupos independientes. Wilcoxon: dos mediciones pareadas. Kruskal-Wallis: tres o más grupos.",
             required=False, default="mann_whitney",
             choices=opts(("mann_whitney", "Mann-Whitney U", "U de Mann-Whitney"), ("wilcoxon", "Wilcoxon signed-rank", "Wilcoxon de rangos con signo"),
                          ("kruskal", "Kruskal-Wallis", "Kruskal-Wallis"))),
           _vc(),
           p_col("group_column", "Group column", "Columna de grupos", "Mann-Whitney and Kruskal-Wallis: the group of each row.",
                 "Mann-Whitney y Kruskal-Wallis: el grupo de cada fila.", required=False),
           p_col("value_column2", "Second column (Wilcoxon)", "Segunda columna (Wilcoxon)",
                 "Wilcoxon only: the paired second measurement.", "Solo Wilcoxon: la segunda medición pareada.", required=False),
           p_alt(), p_alpha()], _nonparametric, _NP_EX),
    _tool("chi_square", "Chi-square and Fisher", "Chi-cuadrado y Fisher",
          "Independence test of two categorical variables from raw rows or a counts table; Fisher exact for 2x2.",
          "Prueba de independencia de dos variables categóricas desde filas crudas o una tabla de conteos; Fisher exacto en 2x2.",
          [p_data(),
           P("mode", "choice", "Input format", "Formato de entrada",
             "Raw: one row per observation with two category columns. Counts: each chosen column holds counts for one category.",
             "Crudo: una fila por observación con dos columnas de categorías. Conteos: cada columna elegida trae los conteos de una categoría.",
             required=False, default="raw", choices=opts(("raw", "Raw rows", "Filas crudas"), ("counts", "Counts table", "Tabla de conteos"))),
           p_col("row_column", "Row variable / labels", "Variable de filas / etiquetas",
                 "Raw: the first categorical column. Counts: optional column with the row labels.",
                 "Crudo: la primera columna categórica. Conteos: columna opcional con las etiquetas de fila.", required=False),
           p_col("col_column", "Column variable (raw)", "Variable de columnas (crudo)", "Raw only: the second categorical column.",
                 "Solo crudo: la segunda columna categórica.", required=False),
           p_col("count_columns", "Count columns", "Columnas de conteos", "Counts only: one column of counts per category.",
                 "Solo conteos: una columna de conteos por categoría.", required=False, multi=True),
           P("correction", "bool", "Yates correction (2x2)", "Corrección de Yates (2x2)",
             "Slightly conservative continuity correction used only for 2x2 tables. Turn off to get the classic uncorrected statistic.",
             "Corrección de continuidad algo conservadora, solo para tablas 2x2. Apágala para el estadístico clásico sin corrección.",
             required=False, default=True),
           p_alt(), p_alpha()], _chi_square, _CHI_EX),
    _tool("correlation", "Correlation matrix", "Matriz de correlaciones",
          "Pearson, Spearman or Kendall correlations with p-values, intervals and a heatmap.",
          "Correlaciones de Pearson, Spearman o Kendall con p-valores, intervalos y mapa de calor.",
          [p_data(), p_col("columns", "Columns", "Columnas", "Two or more numeric columns (up to 30). Each pair uses the rows complete for both.",
                           "Dos o más columnas numéricas (hasta 30). Cada par usa las filas completas en ambas.", multi=True),
           P("method", "choice", "Method", "Método",
             "Pearson: linear relation. Spearman: monotonic, uses ranks. Kendall: ranks, robust for small samples with ties.",
             "Pearson: relación lineal. Spearman: monótona, usa rangos. Kendall: rangos, robusta en muestras pequeñas con empates.",
             required=False, default="pearson",
             choices=opts(("pearson", "Pearson", "Pearson"), ("spearman", "Spearman", "Spearman"), ("kendall", "Kendall", "Kendall"))),
           p_alpha()], _correlation, _CORR_EX),
    _tool("multitest", "Multiple-testing correction", "Corrección por pruebas múltiples",
          "Adjust a list of p-values with Bonferroni, Holm, Benjamini-Hochberg and others.",
          "Ajusta una lista de p-valores con Bonferroni, Holm, Benjamini-Hochberg y otros.",
          [P("pvalues", "numbers", "p-values", "p-valores", "The raw p-values, one per line or separated by commas.",
             "Los p-valores sin ajustar, uno por línea o separados por comas."),
           P("method", "choice", "Method", "Método",
             "Bonferroni / Holm / Sidak control the chance of any false positive; Benjamini-Hochberg (fdr_bh) controls the share of false discoveries and is more powerful.",
             "Bonferroni / Holm / Sidak controlan la probabilidad de algún falso positivo; Benjamini-Hochberg (fdr_bh) controla la proporción de falsos descubrimientos y es más potente.",
             required=False, default="holm",
             choices=opts(("bonferroni", "Bonferroni", "Bonferroni"), ("holm", "Holm", "Holm"), ("fdr_bh", "Benjamini-Hochberg (FDR)", "Benjamini-Hochberg (FDR)"),
                          ("fdr_by", "Benjamini-Yekutieli (FDR)", "Benjamini-Yekutieli (FDR)"), ("sidak", "Šidák", "Šidák"),
                          ("holm-sidak", "Holm-Šidák", "Holm-Šidák"))),
           p_alpha()], _multitest, {"pvalues": [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216], "method": "holm", "alpha": 0.05},
          _MODEL_DEPS),
    _tool("power", "Power and sample size", "Potencia y tamaño de muestra",
          "Solve for power, required sample size or detectable effect (t-test, two proportions, one-way ANOVA).",
          "Calcula potencia, tamaño de muestra requerido o efecto detectable (prueba t, dos proporciones, ANOVA de una vía).",
          [P("test", "choice", "Test", "Prueba", "The design you plan to analyse with.", "El diseño con el que planeas analizar.", required=False, default="ttest_ind",
             choices=opts(("ttest_ind", "Two-sample t-test", "Prueba t de dos muestras"), ("ttest_one", "One-sample / paired t-test", "Prueba t de una muestra / pareada"),
                          ("two_proportions", "Two proportions", "Dos proporciones"), ("anova_oneway", "One-way ANOVA", "ANOVA de una vía"))),
           P("effect_size", "number", "Effect size", "Tamaño del efecto",
             "Cohen d for t-tests (0.2 small, 0.5 medium, 0.8 large), Cohen h for proportions, Cohen f for ANOVA (0.1 / 0.25 / 0.4). Leave empty to solve for it.",
             "d de Cohen en pruebas t (0.2 pequeño, 0.5 medio, 0.8 grande), h de Cohen en proporciones, f de Cohen en ANOVA (0.1 / 0.25 / 0.4). Vacío para calcularlo.",
             required=False, min=0.0001, max=10),
           P("n", "number", "n per group", "n por grupo", "Observations per group (the whole sample for one-sample tests). Leave empty to solve for it.",
             "Observaciones por grupo (la muestra completa en pruebas de una muestra). Vacío para calcularlo.", required=False, min=2, max=1e7),
           P("power", "number", "Power", "Potencia", "Chance of detecting a real effect; 0.8 is the usual target. Leave empty to solve for it.",
             "Probabilidad de detectar un efecto real; 0.8 es la meta habitual. Vacío para calcularla.", required=False, min=0.01, max=0.9999),
           p_alpha(),
           P("ratio", "number", "Group size ratio (n2 / n1)", "Razón de tamaños (n2 / n1)", "Two-group tests only: size of group 2 relative to group 1. 1 means equal groups.",
             "Solo pruebas de dos grupos: tamaño del grupo 2 respecto al grupo 1. 1 significa grupos iguales.", required=False, default=1.0, min=0.1, max=10),
           P("alternative", "choice", "Alternative", "Alternativa", "Two-sided detects a change in either direction; larger / smaller needs fewer observations but ignores the other direction.",
             "Dos colas detecta cambios en cualquier dirección; mayor / menor necesita menos observaciones pero ignora la otra dirección.",
             required=False, default="two-sided", choices=opts(("two-sided", "Two-sided", "Dos colas"), ("larger", "Larger", "Mayor"), ("smaller", "Smaller", "Menor"))),
           P("k_groups", "integer", "Groups (ANOVA)", "Grupos (ANOVA)", "ANOVA only: number of groups compared.", "Solo ANOVA: número de grupos comparados.",
             required=False, default=3, min=2, max=20),
           P("p1", "number", "Proportion 1", "Proporción 1", "Two proportions only: expected proportion in group 1. With proportion 2 it replaces the effect size.",
             "Solo dos proporciones: proporción esperada en el grupo 1. Junto con la proporción 2 reemplaza al tamaño del efecto.", required=False, min=0.0001, max=0.9999),
           P("p2", "number", "Proportion 2", "Proporción 2", "Two proportions only: expected proportion in group 2.",
             "Solo dos proporciones: proporción esperada en el grupo 2.", required=False, min=0.0001, max=0.9999)],
          _power, _POWER_EX, _MODEL_DEPS),
    _tool("bootstrap_ci", "Bootstrap confidence interval", "Intervalo de confianza bootstrap",
          "Percentile, basic or BCa interval for the mean, median, standard deviation or a correlation.",
          "Intervalo percentil, básico o BCa para la media, mediana, desviación estándar o una correlación.",
          [P("numbers", "numbers", "Values", "Valores", "The sample, one number per line or separated by commas. Alternatively pick a table column below.",
             "La muestra, un número por línea o separados por comas. También puedes elegir una columna de tabla abajo.", required=False),
           P("numbers2", "numbers", "Second sample (correlation)", "Segunda muestra (correlación)", "Correlation only: the paired second sample, same length.",
             "Solo correlación: la segunda muestra pareada, misma longitud.", required=False),
           p_data(required=False),
           p_col("column", "Column", "Columna", "Use a table column instead of the list of values.", "Usa una columna de la tabla en vez de la lista de valores.", required=False),
           p_col("column2", "Second column (correlation)", "Segunda columna (correlación)", "Correlation only: the paired second column.",
                 "Solo correlación: la segunda columna pareada.", required=False),
           P("statistic", "choice", "Statistic", "Estadístico", "The quantity whose uncertainty you want.", "La cantidad cuya incertidumbre quieres conocer.", required=False,
             default="mean", choices=opts(("mean", "Mean", "Media"), ("median", "Median", "Mediana"), ("std", "Standard deviation", "Desviación estándar"),
                                          ("correlation", "Pearson correlation", "Correlación de Pearson"))),
           P("method", "choice", "Interval method", "Método del intervalo", "BCa corrects bias and skew and is the best default; percentile is simpler; basic reflects the percentiles.",
             "BCa corrige sesgo y asimetría y es el mejor por defecto; percentil es más simple; básico refleja los percentiles.", required=False, default="BCa",
             choices=opts(("BCa", "BCa", "BCa"), ("percentile", "Percentile", "Percentil"), ("basic", "Basic", "Básico"))),
           P("confidence_level", "number", "Confidence level", "Nivel de confianza", "Coverage of the interval, e.g. 0.95 for 95%.", "Cobertura del intervalo, p. ej. 0.95 para 95%.",
             required=False, default=0.95, min=0.5, max=0.999),
           P("n_resamples", "integer", "Resamples", "Remuestreos", "How many bootstrap samples to draw. More is smoother but slower; 5000 is plenty for most uses.",
             "Cuántas muestras bootstrap se generan. Más es más suave pero más lento; 5000 basta en la mayoría de los casos.", required=False, default=5000, min=200, max=50000),
           p_seed()], _bootstrap_ci, _BOOT_EX),
]
