"""doe tools: factorial, fractional, screening, response-surface, space-filling and optimal designs; effects analysis.

Own implementations on NumPy / SciPy (no pyDOE). NumPy / SciPy are imported inside the functions.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import params
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import bad_input, numeric_failure, unsupported
from pycaret_server.science.result import L
from pycaret_server.science.tools import _doe_core as core

_FACTORS_EN = "Optional table with columns name, low and high (full factorial also reads 'levels', e.g. '10 20 30'). Without it the factors are A, B, C... coded -1 to +1."
_FACTORS_ES = "Tabla opcional con columnas name, low y high (el factorial completo también lee 'levels', p. ej. '10 20 30'). Sin ella los factores son A, B, C... codificados de -1 a +1."


def _factors() -> Any:
    return P("factors", "table", "Factors", "Factores", _FACTORS_EN, _FACTORS_ES, required=False)


def _nfac(default: int, lo: int, hi: int) -> Any:
    return P("n_factors", "integer", "Number of factors", "Número de factores",
             "Used only when no factors table is given: the factors are named A, B, C... and coded from -1 to +1.",
             "Se usa solo si no das tabla de factores: los factores se llaman A, B, C... y van de -1 a +1.",
             required=False, default=default, min=lo, max=hi)


_RAND = P("randomize", "bool", "Randomise run order", "Aleatorizar el orden de corridas",
          "Shuffles the order in which runs should be performed, to protect against drift. The standard order column keeps the original order.",
          "Mezcla el orden en que deben hacerse las corridas, para protegerte de derivas. La columna de orden estándar conserva el original.",
          required=False, default=True)
_SEED = P("seed", "integer", "Seed", "Semilla", "Fixes the random numbers so the design can be reproduced exactly.",
          "Fija los números aleatorios para reproducir el diseño exactamente.", required=False, default=1, min=0, max=2147483647)


def _reps() -> Any:
    return P("replicates", "integer", "Replicates", "Réplicas", "How many times each non-centre run is repeated (1 = no replication).",
             "Cuántas veces se repite cada corrida que no es central (1 = sin réplicas).", required=False, default=1, min=1, max=20)


def _center(default: int = 0) -> Any:
    return P("n_center", "integer", "Centre points", "Puntos centrales", "Extra runs at the middle of every factor; they estimate pure error and curvature.",
             "Corridas extra en el centro de todos los factores; estiman el error puro y la curvatura.", required=False, default=default, min=0, max=50)


def _levels_of(extra: dict[str, list[Any]], i: int, lo: float, hi: float, nl: int) -> list[float]:
    cell = extra.get("levels", [None] * (i + 1))[i] if "levels" in extra else None
    if cell not in (None, ""):
        vals = [core._f(x) for x in str(cell).replace(",", " ").replace(";", " ").split()]
        if len(vals) < 2:
            raise bad_input("Each factor needs at least two levels.", "Cada factor necesita al menos dos niveles.")
        return vals
    if nl == 2:
        return [lo, hi]
    return [lo + (hi - lo) * j / (nl - 1) for j in range(nl)]


# ------------------------------------------------------------ factorial


def _full(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, extra = core.read_factors(p, 3, 1, 12)
    nl = params.integer(p, "levels_per_factor", 2, lo=2, hi=9) or 2
    levels = [_levels_of(extra, i, lows[i], highs[i], nl) for i in range(len(names))]
    reps = params.integer(p, "replicates", 1, lo=1, hi=20) or 1
    nc = params.integer(p, "n_center", 0, lo=0, hi=50) or 0
    total = reps
    for lv in levels:
        total *= len(lv)
        if total > core.MAX_RUNS:
            raise core.too_large()
    grids = np.meshgrid(*[np.array(lv) for lv in levels], indexing="ij")
    real = np.stack([g.ravel(order="F") for g in grids], axis=1)
    mids = np.array([(min(lv) + max(lv)) / 2 for lv in levels])
    half = np.array([(max(lv) - min(lv)) / 2 for lv in levels])
    half[half == 0] = 1.0
    coded = (real - mids) / half
    types = ["factorial"] * len(real)
    coded_all, tt = core.expand(coded, types, reps, nc)
    real_all = np.vstack([real] * reps + ([np.tile(mids, (nc, 1))] if nc else []))
    nruns = int(np.prod([len(lv) for lv in levels]))
    ex = [(L("Levels per factor", "Niveles por factor"), " x ".join(str(len(lv)) for lv in levels)),
          (L("Factorial points", "Puntos factoriales"), nruns)]
    return core.build(L("Full factorial design", "Diseño factorial completo"), coded_all, names, [0.0] * len(names), [0.0] * len(names), tt, p,
                      ex, {"n_factorial": float(nruns)}, real=real_all)


def _fractional(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, _ = core.read_factors(p, 4, 3, 15)
    k = len(names)
    gtxt = params.text(p, "generators", "", max_len=300) or ""
    if not gtxt.strip():
        runs = params.integer(p, "runs", 0, lo=0, hi=2 ** 14) or 0
        if runs:
            pp = k - int(round(math.log2(runs)))
            if 2 ** int(round(math.log2(runs))) != runs or pp < 1:
                raise bad_input("Runs must be a power of two below 2^k.", "Las corridas deben ser una potencia de dos menor que 2^k.")
        else:
            pp = next((q for q in (1,) if (k, q) in core.STANDARD), 0)
        if (k, pp) not in core.STANDARD:
            raise bad_input(f"No standard generators are stored for {k} factors in {2 ** (k - pp)} runs; type them (e.g. D=ABC).",
                            f"No hay generadores estándar guardados para {k} factores en {2 ** (k - pp)} corridas; escríbelos (p. ej. D=ABC).")
        gtxt = core.STANDARD[(k, pp)]
    gens = core.parse_generators(gtxt, k)
    pg = len(gens)
    nb = k - pg
    if nb > 12:
        raise core.too_large()
    base = core.two_level(nb)
    cols = [base[:, i] for i in range(nb)]
    for g, w, s in gens:
        c = np.full(base.shape[0], float(s))
        for ch in w:
            c = c * base[:, core.LETTERS.index(ch)]
        cols.append(c)
    coded0 = np.stack(cols, axis=1)
    words = core.defining_words(gens)
    res = min(len(w) for w, _ in words)
    roman = {3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}.get(res, str(res))
    rel = "I = " + " = ".join(("+" if s > 0 else "-") + "".join(sorted(w)) for w, s in words)
    reps = params.integer(p, "replicates", 1, lo=1, hi=20) or 1
    nc = params.integer(p, "n_center", 0, lo=0, hi=50) or 0
    coded, tt = core.expand(coded0, ["factorial"] * len(coded0), reps, nc)
    order = params.integer(p, "alias_order", 2, lo=1, hi=3) or 2
    alias = core.alias_classes(words, k, order)
    letter_map = [[core.LETTERS[i], names[i]] for i in range(k)]
    blocks = [
        R.table(L("Alias structure", "Estructura de alias"), [L("Alias class (effects estimated together)", "Clase de alias (efectos estimados juntos)"), L("Effects in class", "Efectos en la clase")],
                [[a, n] for a, n in alias], note=L("Effects up to the chosen order; higher interactions beyond the order are listed only as aliases.",
                                                  "Efectos hasta el orden elegido; las interacciones mayores aparecen solo como alias.")),
        R.table(L("Factor letters", "Letras de los factores"), [L("Letter", "Letra"), L("Factor", "Factor")], letter_map),
    ]
    ex = [(L("Design", "Diseño"), f"2^({k}-{pg})"), (L("Resolution", "Resolución"), roman),
          (L("Defining relation", "Relación definitoria"), rel), (L("Generators", "Generadores"), gtxt)]
    return core.build(L("Fractional factorial design", "Diseño factorial fraccionado"), coded, names, lows, highs, tt, p, ex,
                      {"resolution": float(res), "n_generators": float(pg), "n_alias_classes": float(len(alias))}, blocks_after=blocks)


def _pb(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, _ = core.read_factors(p, 7, 2, 63)
    k = len(names)
    runs = params.integer(p, "runs", 0, lo=0, hi=64) or 0
    sizes = [4, 8, 12, 16, 20, 24, 32, 64]
    if not runs:
        runs = next((s for s in sizes if s >= k + 1), 0)
    if runs not in sizes or k > runs - 1:
        raise bad_input(f"{k} factors need a size from {sizes} with at least {k + 1} runs.",
                        f"{k} factores necesitan un tamaño de {sizes} con al menos {k + 1} corridas.")
    m = core.hadamard_design(runs, k)
    reps = params.integer(p, "replicates", 1, lo=1, hi=20) or 1
    nc = params.integer(p, "n_center", 0, lo=0, hi=50) or 0
    coded, tt = core.expand(np.asarray(m), ["screening"] * runs, reps, nc)
    ex = [(L("Screening size", "Tamaño de cribado"), runs), (L("Spare columns (dummies)", "Columnas libres (ficticias)"), runs - 1 - k)]
    return core.build(L("Plackett-Burman screening design", "Diseño de cribado Plackett-Burman"), coded, names, lows, highs, tt, p, ex,
                      {"screening_runs": float(runs)})


def _bbd(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, _ = core.read_factors(p, 3, 3, 7)
    k = len(names)
    if k <= 5:
        blocks = [(a, b) for a in range(k) for b in range(a + 1, k)]
    elif k == 6:
        blocks = [tuple(sorted(((i + d) % 6) for d in (0, 1, 3))) for i in range(6)]
    else:
        blocks = [tuple(sorted(((i + d) % 7) for d in (0, 1, 3))) for i in range(7)]
    rows = []
    for b in blocks:
        for signs in core.two_level(len(b)):
            r = [0.0] * k
            for j, s in zip(b, signs, strict=True):
                r[j] = float(s)
            rows.append(r)
    coded0 = np.array(rows)
    nc = params.integer(p, "n_center", 3, lo=0, hi=50) or 0
    reps = params.integer(p, "replicates", 1, lo=1, hi=20) or 1
    coded, tt = core.expand(coded0, ["edge"] * len(coded0), reps, nc)
    ex = [(L("Edge-midpoint runs", "Corridas en puntos medios de aristas"), len(coded0))]
    return core.build(L("Box-Behnken design", "Diseño Box-Behnken"), coded, names, lows, highs, tt, p, ex, {"n_edge_runs": float(len(coded0))})


def _ccd(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, _ = core.read_factors(p, 3, 2, 6)
    k = len(names)
    kind = params.choice(p, "design_type", ["circumscribed", "inscribed", "face"], "circumscribed")
    amode = params.choice(p, "alpha_mode", ["rotatable", "orthogonal", "face", "custom"], "rotatable")
    nc = params.integer(p, "n_center", 5, lo=1, hi=50) or 5
    half = params.boolean(p, "half_fraction", False)
    if half and k >= 5:
        g = np.array(core.two_level(k - 1))
        last = np.prod(g, axis=1, keepdims=True)
        fact = np.hstack([g, last])
    else:
        if half:
            raise bad_input("A half fraction needs 5 or 6 factors.", "Una media fracción necesita 5 o 6 factores.")
        fact = core.two_level(k)
    nf = len(fact)
    total = nf + 2 * k + nc
    if kind == "face" or amode == "face":
        alpha = 1.0
    elif amode == "rotatable":
        alpha = nf ** 0.25
    elif amode == "orthogonal":
        alpha = math.sqrt((math.sqrt(nf * total) - nf) / 2)
    else:
        alpha = params.number(p, "alpha", 1.414, lo=0.1, hi=5.0) or 1.414
    ax = np.zeros((2 * k, k))
    for i in range(k):
        ax[2 * i, i], ax[2 * i + 1, i] = -alpha, alpha
    if kind == "inscribed":
        fact, ax = fact / alpha, ax / alpha
    coded = np.vstack([fact, ax, np.zeros((nc, k))])
    tt = ["factorial"] * nf + ["axial"] * (2 * k) + ["center"] * nc
    reps = params.integer(p, "replicates", 1, lo=1, hi=1) or 1
    if len(coded) > core.MAX_RUNS:
        raise core.too_large()
    ex = [(L("Alpha (axial distance)", "Alfa (distancia axial)"), alpha), (L("Factorial points", "Puntos factoriales"), nf),
          (L("Axial points", "Puntos axiales"), 2 * k), (L("Centre points", "Puntos centrales"), nc), (L("Type", "Tipo"), kind)]
    warn = [L("In a circumscribed design the axial points lie outside the low/high range you gave.",
              "En un diseño circunscrito los puntos axiales quedan fuera del rango bajo/alto que diste.")] if kind == "circumscribed" and alpha > 1 else []
    del reps
    return core.build(L("Central composite design", "Diseño central compuesto"), coded, names, lows, highs, tt, p, ex,
                      {"alpha": alpha, "n_factorial": float(nf), "n_axial": float(2 * k), "n_center_points": float(nc)}, warn)


def _qmc_common(p: dict[str, Any], default_k: int) -> tuple[list[str], list[float], list[float], int]:
    names, lows, highs, _ = core.read_factors(p, default_k, 1, 30)
    n = params.integer(p, "n_points", 20, lo=2, hi=core.MAX_RUNS) or 20
    return names, lows, highs, n


def _lhs(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy.stats import qmc

    names, lows, highs, n = _qmc_common(p, 3)
    k = len(names)
    opt = params.choice(p, "optimization", ["none", "random-cd", "lloyd"], "none")
    seed = params.integer(p, "seed", 1, lo=0, hi=2 ** 31 - 1) or 0
    warns: list[Any] = []
    try:
        s = qmc.LatinHypercube(d=k, optimization=None if opt == "none" else opt, seed=seed)
    except TypeError:  # SciPy older than 1.10
        s = qmc.LatinHypercube(d=k, seed=seed)
        warns.append(L("This SciPy cannot optimise the design; plain Latin hypercube used.", "Este SciPy no puede optimizar el diseño; se usó un hipercubo latino simple."))
    u = s.random(n)
    strata = bool(all(sorted(np.floor(u[:, j] * n).astype(int).tolist()) == list(range(n)) for j in range(k)))
    disc = float(qmc.discrepancy(u))
    coded = 2 * u - 1
    ex = [(L("Optimisation", "Optimización"), opt), (L("Centred discrepancy", "Discrepancia centrada"), disc),
          (L("One point per stratum in every column", "Un punto por estrato en cada columna"), L("yes", "sí") if strata else L("no", "no"))]
    return core.build(L("Latin hypercube sample", "Muestra de hipercubo latino"), coded, names, lows, highs, ["lhs"] * n, p, ex,
                      {"discrepancy": disc, "stratified": 1.0 if strata else 0.0}, warns)


def _sobol(p: dict[str, Any]) -> dict[str, Any]:
    import warnings

    from scipy.stats import qmc

    names, lows, highs, n = _qmc_common(p, 3)
    seed = params.integer(p, "seed", 1, lo=0, hi=2 ** 31 - 1) or 0
    scr = params.boolean(p, "scramble", True)
    s = qmc.Sobol(d=len(names), scramble=scr, seed=seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        u = s.random(n)
    pow2 = n & (n - 1) == 0
    ws = [] if pow2 else [L("Sobol sequences balance best when the number of points is a power of two.",
                           "Las secuencias de Sobol se equilibran mejor cuando el número de puntos es potencia de dos.")]
    disc = float(qmc.discrepancy(u))
    return core.build(L("Sobol sequence", "Secuencia de Sobol"), 2 * u - 1, names, lows, highs, ["sobol"] * n, p,
                      [(L("Scrambled", "Aleatorizada"), L("yes", "sí") if scr else L("no", "no")), (L("Centred discrepancy", "Discrepancia centrada"), disc)],
                      {"discrepancy": disc}, ws)


# ------------------------------------------------------------ d-optimal


def model_matrix(coded: Any, order: str) -> tuple[Any, list[str]]:
    import numpy as np

    n, k = coded.shape
    cols = [np.ones(n)]
    nm = ["1"]
    for i in range(k):
        cols.append(coded[:, i])
        nm.append(f"x{i + 1}")
    if order in ("interaction", "quadratic"):
        for i in range(k):
            for j in range(i + 1, k):
                cols.append(coded[:, i] * coded[:, j])
                nm.append(f"x{i + 1}*x{j + 1}")
    if order == "quadratic":
        for i in range(k):
            cols.append(coded[:, i] ** 2)
            nm.append(f"x{i + 1}^2")
    return np.stack(cols, axis=1), nm


def _dopt(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    names, lows, highs, _ = core.read_factors(p, 3, 1, 8)
    k = len(names)
    order = params.choice(p, "model", ["linear", "interaction", "quadratic"], "quadratic")
    levels = params.integer(p, "levels", 3 if order == "quadratic" else 2, lo=2, hi=5) or 2
    if order == "quadratic" and levels < 3:
        raise bad_input("A quadratic model needs at least 3 candidate levels.", "Un modelo cuadrático necesita al menos 3 niveles candidatos.")
    ncand = levels ** k
    if ncand > 4000:
        raise ToolErrorLarge()
    _, terms = model_matrix(np.zeros((1, k)), order)
    pcount = len(terms)
    n = params.integer(p, "n_runs", max(pcount + 2, 8), lo=2, hi=200) or 8
    if n < pcount:
        raise bad_input(f"The model has {pcount} terms; ask for at least {pcount} runs.", f"El modelo tiene {pcount} términos; pide al menos {pcount} corridas.")
    seed = params.integer(p, "seed", 1, lo=0, hi=2 ** 31 - 1) or 0
    g = np.linspace(-1, 1, levels)
    cand = np.stack([m.ravel(order="F") for m in np.meshgrid(*[g] * k, indexing="ij")], axis=1)
    F, _ = model_matrix(cand, order)
    rng = np.random.default_rng(seed)
    best: tuple[float, Any] | None = None
    for _r in range(5):
        sel = None
        for _t in range(200):
            idx = rng.integers(0, len(F), size=n)
            if np.linalg.matrix_rank(F[idx]) == pcount:
                sel = idx
                break
        if sel is None:
            raise numeric_failure("Could not start a full-rank design; ask for more runs or use more levels.",
                                  "No se pudo iniciar un diseño de rango completo; pide más corridas o usa más niveles.")
        for _it in range(300):
            X = F[sel]
            Minv = np.linalg.inv(X.T @ X)
            dc = np.einsum("ij,jk,ik->i", F, Minv, F)
            dd = dc[sel]
            C = F @ Minv @ X.T
            delta = dc[:, None] - dd[None, :] + C ** 2 - dd[None, :] * dc[:, None]
            j, i = np.unravel_index(np.argmax(delta), delta.shape)
            if delta[j, i] <= 1e-9:
                break
            sel = sel.copy()
            sel[i] = j
        X = F[sel]
        sign, logdet = np.linalg.slogdet(X.T @ X)
        if sign > 0 and (best is None or logdet > best[0]):
            best = (float(logdet), sel)
    assert best is not None
    logdet, sel = best
    deff = 100.0 * math.exp(logdet / pcount) / n
    coded = cand[np.sort(sel)]
    ex = [(L("Model", "Modelo"), order), (L("Model terms", "Términos del modelo"), pcount), (L("Candidate points", "Puntos candidatos"), len(cand)),
          (L("D-efficiency (%)", "Eficiencia D (%)"), deff), (L("log det(X'X)", "log det(X'X)"), logdet)]
    return core.build(L("D-optimal design", "Diseño D-óptimo"), coded, names, lows, highs, ["d-optimal"] * n, p, ex,
                      {"d_efficiency": deff, "log_det": logdet, "n_terms": float(pcount)})


def ToolErrorLarge() -> Exception:
    from pycaret_server.science.errors import ToolError

    return ToolError("science_too_large", "The candidate grid has more than 4000 points; use fewer levels or factors.",
                     "La malla de candidatos tiene más de 4000 puntos; usa menos niveles o factores.", max=4000)


# -------------------------------------------------------------- analysis


def _names_list(p: dict[str, Any], key: str) -> list[str]:
    v = p.get(key)
    if isinstance(v, str):
        out = [s.strip() for s in v.replace(";", ",").split(",") if s.strip()]
    else:
        out = [str(s).strip() for s in (v or [])]
    if not out:
        raise bad_input(f"'{key}' needs at least one column name.", f"'{key}' necesita al menos un nombre de columna.")
    return out


def _analyze(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    from scipy import stats

    cols = params.table(p, "data", min_rows=3, max_rows=5000)
    fnames = _names_list(p, "factors")
    rname = params.text(p, "response", required=True, max_len=100) or ""
    if len(fnames) > 12:
        raise bad_input("At most 12 factors.", "Máximo 12 factores.")
    model = params.choice(p, "model", ["main", "interactions", "quadratic"], "interactions")
    goal = params.choice(p, "goal", ["none", "maximize", "minimize"], "none")
    for c in (*fnames, rname):
        params.column(cols, c)
    ok = []
    n0 = len(cols[rname])
    for i in range(n0):
        try:
            row = [float(str(cols[c][i]).replace(",", ".")) for c in (*fnames, rname)]
        except (TypeError, ValueError):
            continue
        if all(math.isfinite(v) for v in row):
            ok.append(row)
    arr = np.array(ok)
    if len(arr) < 3:
        raise bad_input("Not enough complete rows.", "No hay suficientes filas completas.")
    Xf, y = arr[:, :-1], arr[:, -1]
    k = len(fnames)
    mid, half = (Xf.max(0) + Xf.min(0)) / 2, (Xf.max(0) - Xf.min(0)) / 2
    if (half == 0).any():
        raise bad_input("A factor column is constant.", "Una columna de factor es constante.")
    coded = (Xf - mid) / half
    if model == "quadratic":
        for j in range(k):
            if len(np.unique(np.round(coded[:, j], 9))) < 3:
                raise bad_input(f"Factor {fnames[j]} needs three or more levels for a quadratic model.", f"El factor {fnames[j]} necesita tres o más niveles para un modelo cuadrático.")
    order = {"main": "linear", "interactions": "interaction", "quadratic": "quadratic"}[model]
    X, _ = model_matrix(coded, order)
    tn = ["Intercept", *fnames]
    if order != "linear":
        tn += [f"{fnames[i]}*{fnames[j]}" for i in range(k) for j in range(i + 1, k)]
    if order == "quadratic":
        tn += [f"{fnames[i]}^2" for i in range(k)]
    n, pc = X.shape
    rank = int(np.linalg.matrix_rank(X))
    warns: list[Any] = []
    if rank < pc:
        warns.append(L("Some model terms are aliased (confounded) in this design; estimates are shared between them.",
                       "Algunos términos del modelo están confundidos (alias) en este diseño; las estimaciones se comparten entre ellos."))
    XtXi = np.linalg.pinv(X.T @ X)
    b = XtXi @ X.T @ y
    res = y - X @ b
    ssr = float(res @ res)
    dfr = n - rank
    sst = float(((y - y.mean()) ** 2).sum())
    ssm = max(sst - ssr, 0.0)
    s2 = ssr / dfr if dfr > 0 else None
    se = np.sqrt(np.diag(XtXi) * s2) if s2 is not None else None
    r2 = 1 - ssr / sst if sst > 0 else 1.0
    adj = 1 - (1 - r2) * (n - 1) / dfr if dfr > 0 else None
    rmse = math.sqrt(ssr / dfr) if dfr > 0 else None
    # effects (two-level change from -1 to +1) for linear and interaction terms
    eff_idx = [i for i in range(1, pc) if "^" not in tn[i]]
    effects = np.array([2 * b[i] for i in eff_idx])
    pse = None
    lenth_t: dict[int, float] = {}
    if len(eff_idx) >= 4:
        absn = np.abs(effects)
        s0 = 1.5 * np.median(absn)
        pse = 1.5 * np.median(absn[absn < 2.5 * s0]) if (absn < 2.5 * s0).any() else s0
        if pse and pse > 0:
            lenth_t = {i: float(2 * b[i] / pse) for i in eff_idx}
    rows, ss_terms = [], {}
    tot_ss = 0.0
    for i in range(1, pc):
        diag = XtXi[i, i]
        ss_i = float(b[i] ** 2 / diag) if diag > 1e-14 else 0.0
        ss_terms[i] = ss_i
        tot_ss += ss_i
    for i in range(pc):
        eff = 2 * float(b[i]) if i in eff_idx else None
        t = float(b[i] / se[i]) if se is not None and se[i] > 1e-14 else None
        pv = float(2 * stats.t.sf(abs(t), dfr)) if t is not None else None
        pct = ss_terms[i] / tot_ss * 100 if i > 0 and tot_ss > 0 else None
        rows.append([tn[i], float(b[i]), eff, float(se[i]) if se is not None else None, t, pv, lenth_t.get(i), pct])
    anova = [[L("Model", "Modelo"), ssm, rank - 1, ssm / (rank - 1) if rank > 1 else None,
              (ssm / (rank - 1)) / s2 if s2 and rank > 1 else None,
              float(stats.f.sf((ssm / (rank - 1)) / s2, rank - 1, dfr)) if s2 and rank > 1 and s2 > 0 else None]]
    for i in range(1, pc):
        f = ss_terms[i] / s2 if s2 else None
        anova.append([tn[i], ss_terms[i], 1, ss_terms[i], f, float(stats.f.sf(f, 1, dfr)) if f is not None and s2 and s2 > 0 else None])
    anova.append([L("Residual", "Residual"), ssr, dfr, s2, None, None])
    # pure error / lack of fit from repeated rows
    key = {}
    for i, r in enumerate(np.round(coded, 9).tolist()):
        key.setdefault(tuple(r), []).append(i)
    sspe = sum(float(((y[ix] - y[ix].mean()) ** 2).sum()) for ix in key.values() if len(ix) > 1)
    dfpe = sum(len(ix) - 1 for ix in key.values())
    if dfpe > 0:
        anova.append([L("Pure error", "Error puro"), sspe, dfpe, sspe / dfpe, None, None])
        dfl = dfr - dfpe
        if dfl > 0 and sspe > 0:
            ssl = max(ssr - sspe, 0.0)
            fl = (ssl / dfl) / (sspe / dfpe)
            anova.append([L("Lack of fit", "Falta de ajuste"), ssl, dfl, ssl / dfl, fl, float(stats.f.sf(fl, dfl, dfpe))])
    anova.append([L("Total", "Total"), sst, n - 1, None, None, None])
    # plots
    m = len(eff_idx)
    ordr = np.argsort(np.abs(effects))
    q = stats.norm.ppf(0.5 + 0.5 * (np.arange(1, m + 1) - 0.5) / m)
    labels = [tn[eff_idx[j]] for j in np.argsort(-np.abs(effects))]
    pareto = R.series(L("|effect|", "|efecto|"), labels, np.sort(np.abs(effects))[::-1], kind="bar")
    plots = [R.plot(L("Pareto of effects", "Pareto de efectos"), [pareto], x_label=L("Term", "Término"), y_label=L("|Effect|", "|Efecto|")),
             R.plot(L("Half-normal plot of effects", "Gráfico seminormal de efectos"),
                    [R.series(L("Effects", "Efectos"), q, np.abs(effects)[ordr], kind="scatter")],
                    x_label=L("Half-normal quantile", "Cuantil seminormal"), y_label=L("|Effect|", "|Efecto|"))]
    blocks = [
        R.scalars(L("Model summary", "Resumen del modelo"), [(L("Runs", "Corridas"), n), (L("Parameters", "Parámetros"), pc),
                                                              (L("Residual df", "gl residual"), dfr), (L("R²", "R²"), r2),
                                                              (L("Adjusted R²", "R² ajustado"), adj), (L("Root MSE", "Raíz del CME"), rmse),
                                                              (L("Lenth PSE", "PSE de Lenth"), pse)]),
        R.table(L("Coefficients and effects (coded factors)", "Coeficientes y efectos (factores codificados)"),
                [L("Term", "Término"), L("Coefficient", "Coeficiente"), L("Effect (-1 to +1)", "Efecto (-1 a +1)"), L("Std. error", "Error estándar"),
                 "t", "p", L("Lenth t", "t de Lenth"), L("% of SS", "% de SC")], rows),
        R.table(L("ANOVA", "ANOVA"), [L("Source", "Fuente"), L("Sum of squares", "Suma de cuadrados"), L("df", "gl"), L("Mean square", "Cuadrado medio"), "F", "p"], anova),
        *plots,
    ]
    metrics: dict[str, Any] = {"r2": r2, "adj_r2": adj, "rmse": rmse, "largest_abs_effect": float(np.abs(effects).max()) if m else 0.0}
    if model == "quadratic":
        blocks += _rsm(b, k, fnames, mid, half, goal, X, y)
        metrics["intercept"] = float(b[0])
    return R.finish(blocks, metrics, warns)


def _rsm(b: Any, k: int, fnames: list[str], mid: Any, half: Any, goal: str, X: Any, y: Any) -> list[dict[str, Any]]:
    import numpy as np
    from scipy.optimize import minimize

    b1 = b[1:1 + k]
    nint = k * (k - 1) // 2
    B = np.zeros((k, k))
    pos = 1 + k
    for i in range(k):
        for j in range(i + 1, k):
            B[i, j] = B[j, i] = b[pos] / 2
            pos += 1
    for i in range(k):
        B[i, i] = b[1 + k + nint + i]

    def f(x: Any) -> float:
        x = np.asarray(x)
        return float(b[0] + b1 @ x + x @ B @ x)

    out: list[dict[str, Any]] = []
    ev = np.linalg.eigvalsh(B)
    nature = L("maximum", "máximo") if (ev < 0).all() else L("minimum", "mínimo") if (ev > 0).all() else L("saddle point", "punto de silla")
    try:
        xs = -0.5 * np.linalg.solve(B, b1)
        stat = [[fnames[i], float(xs[i]), float(mid[i] + xs[i] * half[i])] for i in range(k)]
        inside = bool((np.abs(xs) <= 1.0 + 1e-9).all())
        out.append(R.table(L("Stationary point", "Punto estacionario"), [L("Factor", "Factor"), L("Coded", "Codificado"), L("Real", "Real")], stat,
                           note=L(f"Nature: {'maximum' if (ev < 0).all() else 'minimum' if (ev > 0).all() else 'saddle point'}; predicted response {f(xs):.6g}; "
                                  f"{'inside' if inside else 'outside'} the studied region.",
                                  f"Naturaleza: {'máximo' if (ev < 0).all() else 'mínimo' if (ev > 0).all() else 'punto de silla'}; respuesta predicha {f(xs):.6g}; "
                                  f"{'dentro' if inside else 'fuera'} de la región estudiada.")))
    except np.linalg.LinAlgError:
        out.append(R.text(L("The quadratic surface has no unique stationary point (singular curvature matrix).",
                            "La superficie cuadrática no tiene un punto estacionario único (matriz de curvatura singular).")))
    out.append(R.table(L("Curvature (eigenvalues)", "Curvatura (autovalores)"), [L("Eigenvalue", "Autovalor")], [[float(v)] for v in ev],
                       note=L(f"Surface type: {nature['en']}.", f"Tipo de superficie: {nature['es']}.")))
    if goal != "none":
        sgn = -1.0 if goal == "maximize" else 1.0
        best = None
        rng = np.random.default_rng(0)
        for x0 in [np.zeros(k), *[rng.uniform(-1, 1, k) for _ in range(8)]]:
            r = minimize(lambda x: sgn * f(x), x0, bounds=[(-1, 1)] * k, method="L-BFGS-B")
            if best is None or r.fun < best.fun:
                best = r
        xo = best.x
        out.append(R.table(L(f"Predicted {'maximum' if goal == 'maximize' else 'minimum'} within the studied region", f"{'Máximo' if goal == 'maximize' else 'Mínimo'} predicho en la región estudiada"),
                           [L("Factor", "Factor"), L("Coded", "Codificado"), L("Real", "Real")],
                           [[fnames[i], float(xo[i]), float(mid[i] + xo[i] * half[i])] for i in range(k)] + [[L("Predicted response", "Respuesta predicha"), None, f(xo)]]))
    return out


# ---------------------------------------------------------------- export


def _export(p: dict[str, Any]) -> dict[str, Any]:
    import csv
    import io

    cols = params.table(p, "design", min_rows=1, max_rows=core.MAX_RUNS)
    sep = {"comma": ",", "semicolon": ";", "tab": "\t"}[params.choice(p, "delimiter", ["comma", "semicolon", "tab"], "comma")]
    names = list(cols)
    n = len(cols[names[0]])
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep, lineterminator="\n")
    w.writerow(names)
    rows = []
    for i in range(n):
        row = [cols[c][i] for c in names]
        w.writerow(row)
        rows.append(row)
    return R.finish([R.table(L("Design table", "Tabla del diseño"), names, rows),
                     R.text(buf.getvalue())], {"n_rows": float(n), "n_columns": float(len(names))})


# ---------------------------------------------------------------- tools


def _effects_example() -> dict[str, Any]:
    noise = [0.3, -0.2, 0.1, -0.4, 0.2, 0.0, -0.3, 0.25, -0.1, 0.35, -0.25, 0.05, 0.15, -0.35, 0.2, -0.05]
    a, b, c, y = [], [], [], []
    for rep in range(2):
        for i in range(8):
            ca, cb, cc = (1 if i & 1 else -1), (1 if i & 2 else -1), (1 if i & 4 else -1)
            a.append(15 + 5 * ca)
            b.append(150 + 50 * cb)
            c.append(2 + cc)
            y.append(50 + 5 * ca + 3 * cb - 2 * cc + 1.5 * ca * cb + noise[rep * 8 + i])
    return {"data": {"columns": {"A": a, "B": b, "C": c, "y": y}}, "factors": "A, B, C", "response": "y", "model": "interactions"}


_GEN_PARAMS = (_RAND, _SEED)

TOOLS: list[Tool] = [
    Tool("doe.full_factorial", "doe", L("Full factorial design", "Diseño factorial completo"),
         L("Every combination of the factor levels, coded and real, with replicates and centre points.",
           "Todas las combinaciones de niveles de los factores, codificadas y reales, con réplicas y puntos centrales."),
         (_factors(), _nfac(3, 1, 12),
          P("levels_per_factor", "integer", "Levels per factor", "Niveles por factor", "Number of equally spaced levels between low and high when the table has no 'levels' column.",
            "Número de niveles equiespaciados entre bajo y alto cuando la tabla no tiene columna 'levels'.", required=False, default=2, min=2, max=9),
          _reps(), _center(), *_GEN_PARAMS),
         _full, {"factors": {"columns": {"name": ["Temperature", "Time"], "low": [20, 10], "high": [40, 30]}}, "n_center": 2, "seed": 3}),
    Tool("doe.fractional_factorial", "doe", L("Fractional factorial 2^(k-p)", "Factorial fraccionado 2^(k-p)"),
         L("Two-level fraction from generators such as D=ABC, with resolution and alias structure.",
           "Fracción de dos niveles a partir de generadores como D=ABC, con resolución y estructura de alias."),
         (_factors(), _nfac(4, 3, 15),
          P("generators", "text", "Generators", "Generadores",
            "Generated factors as letter=word, comma separated: D=ABC or E=-BCD. Empty uses a standard half fraction (or set 'runs' for a smaller one).",
            "Factores generados como letra=palabra, separados por comas: D=ABC o E=-BCD. Vacío usa una media fracción estándar (o fija 'runs' para una menor).",
            required=False, default=""),
          P("runs", "integer", "Runs (optional)", "Corridas (opcional)", "Power of two used to pick standard generators when none are typed (8, 16, 32...). 0 = half fraction.",
            "Potencia de dos para elegir generadores estándar si no escribes ninguno (8, 16, 32...). 0 = media fracción.", required=False, default=0, min=0, max=16384),
          P("alias_order", "integer", "Alias table order", "Orden de la tabla de alias", "Show alias classes of effects up to this order (1 = main effects, 2 = plus two-factor interactions).",
            "Muestra clases de alias de efectos hasta este orden (1 = efectos principales, 2 = más interacciones de dos factores).", required=False, default=2, min=1, max=3),
          _reps(), _center(), *_GEN_PARAMS),
         _fractional, {"n_factors": 4, "generators": "D=ABC", "seed": 5}),
    Tool("doe.plackett_burman", "doe", L("Plackett-Burman screening", "Cribado Plackett-Burman"),
         L("Screen up to N-1 factors in N runs (N = 4, 8, 12, 16, 20, 24, 32, 64).",
           "Criba hasta N-1 factores en N corridas (N = 4, 8, 12, 16, 20, 24, 32, 64)."),
         (_factors(), _nfac(7, 2, 63),
          P("runs", "integer", "Runs", "Corridas", "One of 4, 8, 12, 16, 20, 24, 32, 64 with at least factors+1 runs. 0 picks the smallest.",
            "Una de 4, 8, 12, 16, 20, 24, 32, 64 con al menos factores+1 corridas. 0 elige la menor.", required=False, default=0, min=0, max=64),
          _reps(), _center(), *_GEN_PARAMS),
         _pb, {"n_factors": 7, "runs": 8}),
    Tool("doe.box_behnken", "doe", L("Box-Behnken design", "Diseño Box-Behnken"),
         L("Three-level response-surface design without corner runs (3 to 7 factors).",
           "Diseño de superficie de respuesta de tres niveles sin corridas en esquinas (3 a 7 factores)."),
         (_factors(), _nfac(3, 3, 7), _reps(), _center(3), *_GEN_PARAMS),
         _bbd, {"n_factors": 3, "n_center": 3}),
    Tool("doe.central_composite", "doe", L("Central composite design", "Diseño central compuesto"),
         L("Factorial plus axial and centre points for quadratic response surfaces (circumscribed, inscribed, face-centred).",
           "Factorial más puntos axiales y centrales para superficies cuadráticas (circunscrito, inscrito, de cara centrada)."),
         (_factors(), _nfac(3, 2, 6),
          P("design_type", "choice", "Type", "Tipo", "Circumscribed: axial points outside the cube. Inscribed: the cube is shrunk so axial points reach ±1. Face-centred: axial points on the faces (alpha = 1).",
            "Circunscrito: axiales fuera del cubo. Inscrito: el cubo se reduce y los axiales llegan a ±1. De cara centrada: axiales en las caras (alfa = 1).",
            required=False, default="circumscribed", choices=opts(("circumscribed", "Circumscribed", "Circunscrito"), ("inscribed", "Inscribed", "Inscrito"), ("face", "Face-centred", "De cara centrada"))),
          P("alpha_mode", "choice", "Alpha", "Alfa", "Rotatable: alpha = nf^(1/4), equal prediction variance at equal distance. Orthogonal: uncorrelated quadratic terms. Face: 1. Custom: your value.",
            "Rotable: alfa = nf^(1/4), igual varianza de predicción a igual distancia. Ortogonal: términos cuadráticos no correlacionados. Cara: 1. Personalizado: tu valor.",
            required=False, default="rotatable", choices=opts(("rotatable", "Rotatable", "Rotable"), ("orthogonal", "Orthogonal", "Ortogonal"), ("face", "Face (1)", "Cara (1)"), ("custom", "Custom", "Personalizado"))),
          P("alpha", "number", "Custom alpha", "Alfa personalizado", "Axial distance used when Alpha is Custom.", "Distancia axial usada cuando Alfa es Personalizado.",
            required=False, default=1.414, min=0.1, max=5),
          P("half_fraction", "bool", "Half-fraction cube (5-6 factors)", "Cubo en media fracción (5-6 factores)", "Use a half fraction of the factorial part for 5 or 6 factors to save runs.",
            "Usa media fracción de la parte factorial con 5 o 6 factores para ahorrar corridas.", required=False, default=False),
          _center(5), *_GEN_PARAMS),
         _ccd, {"n_factors": 3, "design_type": "circumscribed", "alpha_mode": "rotatable", "n_center": 5}),
    Tool("doe.latin_hypercube", "doe", L("Latin hypercube sample", "Muestra de hipercubo latino"),
         L("Space-filling sample with one point per stratum in every factor, scaled to your bounds.",
           "Muestra que llena el espacio con un punto por estrato en cada factor, escalada a tus límites."),
         (_factors(), _nfac(3, 1, 30),
          P("n_points", "integer", "Points", "Puntos", "Number of sample points (2 to 5000).", "Número de puntos de la muestra (2 a 5000).", required=False, default=20, min=2, max=5000),
          P("optimization", "choice", "Optimisation", "Optimización", "Improves uniformity of the sample: random-cd lowers the discrepancy, lloyd spreads the points. None is the plain sample.",
            "Mejora la uniformidad de la muestra: random-cd reduce la discrepancia, lloyd reparte los puntos. Ninguna es la muestra simple.",
            required=False, default="none", choices=opts(("none", "None", "Ninguna"), ("random-cd", "random-cd", "random-cd"), ("lloyd", "lloyd", "lloyd"))),
          *_GEN_PARAMS),
         _lhs, {"factors": {"columns": {"name": ["x", "y"], "low": [0, 10], "high": [1, 20]}}, "n_points": 10, "seed": 2}),
    Tool("doe.sobol_sequence", "doe", L("Sobol sequence", "Secuencia de Sobol"),
         L("Low-discrepancy quasi-random points scaled to your bounds.", "Puntos cuasialeatorios de baja discrepancia escalados a tus límites."),
         (_factors(), _nfac(3, 1, 30),
          P("n_points", "integer", "Points", "Puntos", "Number of points; a power of two (16, 32, 64...) keeps the balance properties.",
            "Número de puntos; una potencia de dos (16, 32, 64...) conserva las propiedades de balance.", required=False, default=16, min=2, max=5000),
          P("scramble", "bool", "Scramble", "Aleatorizar", "Owen scrambling gives a randomised sequence with better error behaviour.",
            "El aleatorizado de Owen da una secuencia aleatoria con mejor comportamiento del error.", required=False, default=True),
          *_GEN_PARAMS),
         _sobol, {"n_factors": 3, "n_points": 16}),
    Tool("doe.d_optimal", "doe", L("D-optimal design", "Diseño D-óptimo"),
         L("Choose the best n runs from a candidate grid for a linear, interaction or quadratic model (Fedorov exchange).",
           "Elige las mejores n corridas de una malla de candidatos para un modelo lineal, con interacciones o cuadrático (intercambio de Fedorov)."),
         (_factors(), _nfac(3, 1, 8),
          P("model", "choice", "Model", "Modelo", "Terms the design must estimate: linear, plus interactions, or full quadratic.",
            "Términos que el diseño debe estimar: lineal, con interacciones o cuadrático completo.", required=False, default="quadratic",
            choices=opts(("linear", "Linear", "Lineal"), ("interaction", "Interactions", "Interacciones"), ("quadratic", "Quadratic", "Cuadrático"))),
          P("n_runs", "integer", "Runs", "Corridas", "Number of runs to select (at least the number of model terms; at most 200).",
            "Número de corridas a elegir (al menos el número de términos del modelo; máximo 200).", required=False, default=12, min=2, max=200),
          P("levels", "integer", "Candidate levels", "Niveles candidatos", "Levels per factor of the candidate grid (3 for quadratic models).",
            "Niveles por factor de la malla de candidatos (3 para modelos cuadráticos).", required=False, default=3, min=2, max=5),
          *_GEN_PARAMS),
         _dopt, {"n_factors": 2, "model": "quadratic", "n_runs": 8, "levels": 3, "seed": 4}),
    Tool("doe.analyze_effects", "doe", L("Analyse effects and response surface", "Analizar efectos y superficie de respuesta"),
         L("Estimate main effects and interactions by least squares, with ANOVA, Pareto and half-normal plots and an optional quadratic optimum.",
           "Estima efectos principales e interacciones por mínimos cuadrados, con ANOVA, gráficos de Pareto y seminormal y un óptimo cuadrático opcional."),
         (P("data", "table", "Results table", "Tabla de resultados", "The runs: one column per factor (coded or real values) and one for the response.",
            "Las corridas: una columna por factor (valores codificados o reales) y una para la respuesta."),
          P("factors", "column", "Factor columns", "Columnas de factores", "Columns holding the factor settings. They are recoded to -1..+1 automatically.",
            "Columnas con los ajustes de los factores. Se recodifican a -1..+1 automáticamente.", table_param="data", multi=True),
          P("response", "column", "Response column", "Columna de respuesta", "The measured result to model.", "El resultado medido que se modela.", table_param="data"),
          P("model", "choice", "Model", "Modelo", "Main effects only, plus two-factor interactions, or quadratic (needs three or more levels).",
            "Solo efectos principales, con interacciones de dos factores o cuadrático (necesita tres o más niveles).", required=False, default="interactions",
            choices=opts(("main", "Main effects", "Efectos principales"), ("interactions", "Interactions", "Interacciones"), ("quadratic", "Quadratic", "Cuadrático"))),
          P("goal", "choice", "Optimum", "Óptimo", "For a quadratic model, find the best predicted setting inside the studied region.",
            "En un modelo cuadrático, halla el mejor ajuste predicho dentro de la región estudiada.", required=False, default="none",
            choices=opts(("none", "None", "Ninguno"), ("maximize", "Maximise", "Maximizar"), ("minimize", "Minimise", "Minimizar")))),
         _analyze, _effects_example()),
    Tool("doe.export", "doe", L("Export a design", "Exportar un diseño"),
         L("Return a design table as a table block and CSV text.", "Devuelve una tabla de diseño como bloque de tabla y texto CSV."),
         (P("design", "table", "Design table", "Tabla del diseño", "The design columns to export, for example pasted from another doe tool.",
            "Las columnas del diseño a exportar, por ejemplo pegadas desde otra herramienta doe."),
          P("delimiter", "choice", "Delimiter", "Separador", "Field separator of the CSV text.", "Separador de campos del texto CSV.", required=False, default="comma",
            choices=opts(("comma", "Comma", "Coma"), ("semicolon", "Semicolon", "Punto y coma"), ("tab", "Tab", "Tabulador")))),
         _export, {"design": {"columns": {"Run": [1, 2, 3, 4], "A": [-1, 1, -1, 1], "B": [-1, -1, 1, 1]}}, "delimiter": "comma"}),
]

__all__ = ["TOOLS", "model_matrix", "unsupported"]
