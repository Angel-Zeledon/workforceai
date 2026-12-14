"""units tools: conversion, dimensional analysis, constants, uncertainty propagation.

Own unit engine (``_units_engine``), no ``eval``. Formulas go through ``science.expr`` only.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from typing import Any

from pycaret_server.science import expr, params
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import bad_input, numeric_failure
from pycaret_server.science.result import L

# ---------------------------------------------------------------- convert


def _convert(p: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.science.tools import _units_engine as ue

    vals = params.numbers(p, "values", min_len=1, max_len=5000, required=True)
    a = params.text(p, "from_unit", required=True, max_len=200) or ""
    b = params.text(p, "to_unit", required=True, max_len=200) or ""
    ua, ub = ue.parse_unit(a), ue.parse_unit(b)
    out = ue.convert(vals, ua, ub, a, b)
    items: list[tuple[Any, Any] | tuple[Any, Any, str]] = [
        (L("Dimension", "Dimensión"), L(ue.dim_name(ua.dim), ue.dim_name(ua.dim, "es")))]
    if ua.offset is None and ub.offset is None:
        items.append((L("Factor (1 from-unit in to-units)", "Factor (1 unidad de origen en unidades de destino)"), ua.factor / ub.factor))
    blocks = [
        R.scalars(L("Conversion", "Conversión"), items),
        R.table(L("Converted values", "Valores convertidos"), [f"[{a}]", f"[{b}]"],
                [[v, o] for v, o in zip(vals, out, strict=True)]),
    ]
    return R.finish(blocks, {"first_result": out[0], "n_values": len(vals)})


# ------------------------------------------------------------- dimensions


def _read_decls(p: dict[str, Any]) -> dict[str, str]:
    raw = p.get("variables")
    pairs: list[tuple[str, str]] = []
    if isinstance(raw, dict):
        pairs = [(str(k), str(v)) for k, v in raw.items()]
    else:
        for line in str(raw or "").replace(";", "\n").splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.fullmatch(r"([^=:\s]+)\s*[=:]\s*(.*)", line)
            if not m:
                raise bad_input(f"Cannot read the line {line!r}; use 'name = unit'.", f"No se entiende la línea {line!r}; usa 'nombre = unidad'.")
            pairs.append((m.group(1), m.group(2).strip()))
    if len(pairs) > 40:
        raise bad_input("Too many variables (max 40).", "Demasiadas variables (máx. 40).")
    return dict(pairs)


def _dimensions(p: dict[str, Any]) -> dict[str, Any]:
    import sympy as sp

    from pycaret_server.science.tools import _units_engine as ue

    text = params.text(p, "expression", required=True, max_len=1000) or ""
    decl = _read_decls(p)
    syms = {}
    dims: dict[str, ue.Dim] = {}
    for n, u in decl.items():
        expr.symbol(n)
        syms[n] = sp.Symbol(n)
        dims[n] = ue.parse_unit(u).dim
    e = expr.parse_relation(text, symbols=syms)
    missing = [n for n in expr.free_names(e) if n not in dims]
    if missing:
        raise bad_input("These names have no unit declared: " + ", ".join(missing) + ".",
                        "Estos nombres no tienen unidad declarada: " + ", ".join(missing) + ".")
    issues: list[tuple[str, str]] = []

    def say(en: str, es: str) -> None:
        issues.append((en, es))

    def frac(x: Any) -> Fraction | None:
        return Fraction(int(x.p), int(x.q)) if getattr(x, "is_Rational", False) else None

    def walk(n: Any) -> Any:
        if isinstance(n, sp.Symbol):
            return dims[str(n)]
        if getattr(n, "is_Number", False) or n in (sp.pi, sp.E):
            return ue.ZERO
        if isinstance(n, sp.Add):
            ds = [walk(a) for a in n.args]
            if len({d for d in ds}) > 1:
                names = ", ".join(sorted({ue.dim_text(d) for d in ds}))
                say(f"Dimensionally inconsistent sum '{n}': its terms have dimensions {names}.",
                    f"Suma dimensionalmente inconsistente '{n}': sus términos tienen dimensiones {names}.")
            return ds[0]
        if isinstance(n, sp.Mul):
            d = ue.ZERO
            for a in n.args:
                d = ue.dim_mul(d, walk(a))
            return d
        if isinstance(n, sp.Pow):
            b, ex = n.args
            db, de = walk(b), walk(ex)
            if de != ue.ZERO:
                say(f"The exponent in '{n}' must be dimensionless.", f"El exponente en '{n}' debe ser adimensional.")
            f = frac(ex)
            if f is None:
                if db != ue.ZERO:
                    say(f"'{n}' raises a dimensional quantity to a non-numeric power.", f"'{n}' eleva una cantidad con dimensión a una potencia no numérica.")
                return ue.ZERO
            return ue.dim_pow(db, f)
        if isinstance(n, sp.core.relational.Relational):
            dl, dr = walk(n.lhs), walk(n.rhs)
            if dl != dr:
                say(f"The two sides differ: {ue.dim_text(dl)} vs {ue.dim_text(dr)}.",
                    f"Los dos lados difieren: {ue.dim_text(dl)} vs {ue.dim_text(dr)}.")
            return dl
        name = type(n).__name__
        if name in ("Abs", "Max", "Min", "sign", "floor", "ceiling", "re", "im"):
            ds = [walk(a) for a in n.args]
            if len(set(ds)) > 1:
                say(f"The arguments of {name} have different dimensions.", f"Los argumentos de {name} tienen dimensiones distintas.")
            return ue.ZERO if name in ("sign",) else ds[0]
        if hasattr(n, "args") and n.args:
            for a in n.args:
                if walk(a) != ue.ZERO:
                    say(f"The argument of {name}() must be dimensionless.", f"El argumento de {name}() debe ser adimensional.")
            return ue.ZERO
        raise bad_input(f"Cannot analyse {n!r}.", f"No se puede analizar {n!r}.")

    if getattr(e, "is_Boolean", False) and not getattr(e, "free_symbols", None):
        raise bad_input("The relation has no variables.", "La relación no tiene variables.")
    d = walk(e)
    ok = not issues
    named = ue.named_si(d)
    blocks: list[dict[str, Any]] = [
        R.equation(L("Expression", "Expresión"), expr.render(e)["latex"], expr.render(e)["mathml"]),
        R.scalars(L("Result", "Resultado"), [
            (L("Consistent", "Consistente"), L("yes", "sí") if ok else L("NO", "NO")),
            (L("Dimension", "Dimensión"), ue.dim_text(d)),
            (L("Quantity", "Magnitud"), L(ue.dim_name(d), ue.dim_name(d, "es"))),
            (L("SI base units", "Unidades base SI"), ue.si_text(d)),
            (L("Named SI unit", "Unidad SI con nombre"), named or "-"),
        ]),
        R.table(L("Declared variables", "Variables declaradas"), [L("Name", "Nombre"), L("Unit", "Unidad"), L("Dimension", "Dimensión")],
                [[n, decl[n] or "1", ue.dim_text(dims[n])] for n in decl]),
    ]
    if issues:
        blocks.append(R.table(L("Problems found", "Problemas encontrados"), ["#", L("Problem", "Problema")],
                              [[i + 1, L(en, es)] for i, (en, es) in enumerate(issues)]))
    return R.finish(blocks, {"consistent": 1.0 if ok else 0.0, "n_issues": float(len(issues))},
                    [L(en, es) for en, es in issues[:5]])


# -------------------------------------------------------------- constants

_CONSTS = [
    ("c", ["speed of light in vacuum"], "Speed of light in vacuum", "Velocidad de la luz en el vacío"),
    ("h", ["Planck constant"], "Planck constant", "Constante de Planck"),
    ("hbar", ["reduced Planck constant"], "Reduced Planck constant", "Constante de Planck reducida"),
    ("k_B", ["Boltzmann constant"], "Boltzmann constant", "Constante de Boltzmann"),
    ("N_A", ["Avogadro constant"], "Avogadro constant", "Constante de Avogadro"),
    ("R", ["molar gas constant"], "Molar gas constant", "Constante molar de los gases"),
    ("e", ["elementary charge"], "Elementary charge", "Carga elemental"),
    ("m_e", ["electron mass"], "Electron mass", "Masa del electrón"),
    ("m_p", ["proton mass"], "Proton mass", "Masa del protón"),
    ("m_n", ["neutron mass"], "Neutron mass", "Masa del neutrón"),
    ("G", ["Newtonian constant of gravitation"], "Gravitational constant", "Constante de gravitación"),
    ("g_n", ["standard acceleration of gravity"], "Standard gravity", "Gravedad estándar"),
    ("epsilon_0", ["vacuum electric permittivity", "electric constant"], "Vacuum permittivity", "Permitividad del vacío"),
    ("mu_0", ["vacuum mag. permeability", "magnetic constant"], "Vacuum permeability", "Permeabilidad del vacío"),
    ("sigma_SB", ["Stefan-Boltzmann constant"], "Stefan-Boltzmann constant", "Constante de Stefan-Boltzmann"),
    ("F", ["Faraday constant"], "Faraday constant", "Constante de Faraday"),
    ("R_inf", ["Rydberg constant"], "Rydberg constant", "Constante de Rydberg"),
    ("alpha", ["fine-structure constant"], "Fine-structure constant", "Constante de estructura fina"),
    ("a_0", ["Bohr radius"], "Bohr radius", "Radio de Bohr"),
    ("u", ["atomic mass constant"], "Atomic mass constant", "Constante de masa atómica"),
    ("mu_B", ["Bohr magneton"], "Bohr magneton", "Magnetón de Bohr"),
    ("E_h", ["Hartree energy"], "Hartree energy", "Energía de Hartree"),
    ("b_Wien", ["Wien wavelength displacement law constant"], "Wien displacement constant", "Constante de desplazamiento de Wien"),
    ("V_m", ["molar volume of ideal gas (273.15 K, 101.325 kPa)"], "Molar volume of ideal gas (0 degC, 1 atm)", "Volumen molar de gas ideal (0 °C, 1 atm)"),
    ("atm", ["standard atmosphere"], "Standard atmosphere", "Atmósfera estándar"),
]


def _constants(p: dict[str, Any]) -> dict[str, Any]:
    try:
        import scipy
        from scipy import constants as sc
    except ImportError:
        from pycaret_server.science.errors import missing_dependency

        raise missing_dependency("scipy") from None
    q = (params.text(p, "query", "", max_len=80) or "").strip().lower()
    rows = []
    for sym, keys, en, es in _CONSTS:
        key = next((k for k in keys if k in sc.physical_constants), None)
        if key is None:
            continue
        if q and q not in sym.lower() and q not in en.lower() and q not in es.lower() and q not in key.lower():
            continue
        val, unit, unc = sc.physical_constants[key]
        rel = unc / abs(val) if val else 0.0
        rows.append([sym, L(en, es), val, unit, unc, rel, L("exact", "exacta") if unc == 0 else L("measured", "medida")])
    if not rows:
        raise bad_input("No constant matches that text.", "Ninguna constante coincide con ese texto.")
    blocks = [R.table(L("Physical constants", "Constantes físicas"),
                      [L("Symbol", "Símbolo"), L("Name", "Nombre"), L("Value", "Valor"), L("Unit", "Unidad"),
                       L("Std. uncertainty", "Incert. estándar"), L("Relative u", "u relativa"), L("Kind", "Tipo")],
                      rows, note=L(f"CODATA values as shipped in SciPy {scipy.__version__} (scipy.constants).",
                                   f"Valores CODATA tal como los incluye SciPy {scipy.__version__} (scipy.constants)."))]
    return R.finish(blocks, {"n_constants": float(len(rows))})


# ------------------------------------------------------ uncertainty tools

_VARS_HELP_EN = "One row per variable: name (a valid identifier), value and standard uncertainty u. For Monte Carlo add an optional 'dist' column (normal, uniform, triangular, lognormal)."
_VARS_HELP_ES = "Una fila por variable: nombre (identificador válido), valor e incertidumbre estándar u. Para Monte Carlo agrega una columna 'dist' opcional (normal, uniform, triangular, lognormal)."

_CORR_PARAMS = (
    P("correlation", "number", "Common correlation", "Correlación común",
      "Correlation coefficient assumed between every pair of inputs (0 = independent). Ignored if a full matrix is given.",
      "Coeficiente de correlación supuesto entre cada par de entradas (0 = independientes). Se ignora si das una matriz completa.",
      required=False, default=0.0, min=-1, max=1),
    P("correlation_matrix", "textarea", "Correlation matrix (optional)", "Matriz de correlación (opcional)",
      "Full correlation matrix, one row per line with values separated by commas, in the order of the variables table. Must be symmetric, ones on the diagonal.",
      "Matriz de correlación completa, una fila por línea con valores separados por comas, en el orden de la tabla de variables. Simétrica, con unos en la diagonal.",
      required=False),
)

_UNC_EXAMPLE: dict[str, Any] = {
    "formula": "x*y",
    "variables": {"columns": {"name": ["x", "y"], "value": [10.0, 5.0], "u": [0.1, 0.2]}},
    "coverage_factor": 2,
}


def _propagate(p: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.science.tools import _units_unc as uu

    inp = uu.read_inputs(p)
    k = params.number(p, "coverage_factor", 2.0, lo=0.1, hi=10) or 2.0
    r = uu.linear(inp, k)
    n = len(inp.names)
    rows = [[inp.names[i], inp.values[i], inp.us[i], r["sens"][i], abs(r["su"][i]), r["pct"][i]] for i in range(n)]
    rel = abs(r["uc"] / r["value"]) * 100 if r["value"] else None
    rend = expr.render(inp.expr)
    blocks = [
        R.equation(L("Measurand model", "Modelo del mensurando"), "y = " + rend["latex"], rend["mathml"]),
        R.scalars(L("Result (GUM, first order)", "Resultado (GUM, primer orden)"), [
            (L("Value", "Valor"), r["value"]),
            (L("Combined standard uncertainty u_c", "Incertidumbre estándar combinada u_c"), r["uc"]),
            (L("Expanded uncertainty U = k u_c", "Incertidumbre expandida U = k u_c"), r["U"]),
            (L("Coverage factor k", "Factor de cobertura k"), k),
            (L("Relative u_c (%)", "u_c relativa (%)"), rel),
        ]),
        R.table(L("Uncertainty budget", "Presupuesto de incertidumbre"),
                [L("Variable", "Variable"), L("Value", "Valor"), L("u", "u"), L("Sensitivity ∂f/∂x", "Sensibilidad ∂f/∂x"),
                 L("|c·u|", "|c·u|"), L("Contribution %", "Contribución %")], rows),
        R.plot(L("Uncertainty budget", "Presupuesto de incertidumbre"),
               [R.series(L("|c·u|", "|c·u|"), inp.names, [abs(x) for x in r["su"]], kind="bar")],
               x_label=L("Variable", "Variable"), y_label=L("Contribution to u_c", "Contribución a u_c")),
    ]
    return R.finish(blocks, {"value": r["value"], "u_combined": r["uc"], "u_expanded": r["U"], "relative_u_percent": rel})


def _montecarlo(p: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    from pycaret_server.science.tools import _units_unc as uu

    inp = uu.read_inputs(p, with_dist=True)
    n = params.integer(p, "draws", 20000, lo=100, hi=uu.MAX_DRAWS) or 20000
    seed = params.integer(p, "seed", 1, lo=0, hi=2**31 - 1) or 0
    level = params.number(p, "interval", 0.95, lo=0.5, hi=0.9999) or 0.95
    k = params.number(p, "coverage_factor", 2.0, lo=0.1, hi=10) or 2.0
    lin = uu.linear(inp, k)
    x = uu.draws(inp, n, seed)
    with np.errstate(all="ignore"):
        y = np.asarray(inp.func(*[x[:, j] for j in range(x.shape[1])]), dtype=float)
    if y.ndim == 0:
        y = np.full(n, float(y))
    good = np.isfinite(y)
    bad = int((~good).sum())
    if good.sum() < max(10, n // 2):
        raise numeric_failure("The formula is undefined for most draws (check divisions, logs and roots).",
                              "La fórmula no está definida para la mayoría de las muestras (revisa divisiones, logaritmos y raíces).")
    y = y[good]
    lo, hi = np.percentile(y, [(1 - level) * 50, 100 - (1 - level) * 50])
    mean, sd, med = float(y.mean()), float(y.std(ddof=1)), float(np.median(y))
    cnt, edges = np.histogram(y, bins=50)
    cen = (edges[:-1] + edges[1:]) / 2
    plots = [R.series(L("Draws", "Muestras"), cen, cnt, kind="bar")]
    if lin["uc"] > 0:
        pdf = np.exp(-0.5 * ((cen - lin["value"]) / lin["uc"]) ** 2) / (lin["uc"] * math.sqrt(2 * math.pi))
        plots.append(R.series(L("Linear (GUM) normal", "Normal lineal (GUM)"), cen, pdf * len(y) * (edges[1] - edges[0]), kind="line"))
    blocks = [
        R.scalars(L("Monte Carlo result", "Resultado de Monte Carlo"), [
            (L("Draws used", "Muestras usadas"), int(good.sum())), (L("Mean", "Media"), mean),
            (L("Standard deviation", "Desviación estándar"), sd), (L("Median", "Mediana"), med),
            (L(f"{level:.1%} interval low", f"Límite inferior {level:.1%}"), float(lo)),
            (L(f"{level:.1%} interval high", f"Límite superior {level:.1%}"), float(hi)),
        ]),
        R.table(L("Comparison with the linear result", "Comparación con el resultado lineal"),
                [L("Method", "Método"), L("Value", "Valor"), L("Std. uncertainty", "Incert. estándar")],
                [[L("Linear (GUM)", "Lineal (GUM)"), lin["value"], lin["uc"]], [L("Monte Carlo", "Monte Carlo"), mean, sd]]),
        R.plot(L("Distribution of the result", "Distribución del resultado"), plots,
               x_label=L("Result", "Resultado"), y_label=L("Count", "Cuenta")),
    ]
    warns = [L(f"{bad} draws were not finite and were dropped.", f"{bad} muestras no eran finitas y se descartaron.")] if bad else []
    return R.finish(blocks, {"mc_mean": mean, "mc_std": sd, "linear_value": lin["value"], "linear_u": lin["uc"],
                             "interval_low": float(lo), "interval_high": float(hi)}, warns)


def _sigfigs(p: dict[str, Any]) -> dict[str, Any]:
    from pycaret_server.science.tools import _units_unc as uu

    v = params.number(p, "value", required=True)
    u = params.number(p, "uncertainty", required=True)
    if u is None or v is None:
        raise bad_input("Value and uncertainty are required.", "Valor e incertidumbre son obligatorios.")
    if u < 0:
        raise bad_input("The uncertainty cannot be negative.", "La incertidumbre no puede ser negativa.")
    d = params.choice(p, "digits", ["auto", "1", "2"], "auto")
    r = uu.sig_round(v, u, d)
    blocks = [R.scalars(L("Rounded result", "Resultado redondeado"), [
        (L("Concise form", "Forma concisa"), r["concise"]), (L("Value ± uncertainty", "Valor ± incertidumbre"), r["plain"]),
        (L("Scientific notation", "Notación científica"), r["sci"]), (L("Scientific, concise", "Científica, concisa"), r["sci_concise"]),
        (L("Rounded value", "Valor redondeado"), r["value"]), (L("Rounded uncertainty", "Incertidumbre redondeada"), r["u"]),
        (L("Digits kept in u", "Cifras de u"), r["u_digits"])])]
    return R.finish(blocks, {"rounded_value": r["value"], "rounded_u": r["u"], "decimals": r["decimals"]})


def _digits_param() -> Any:
    return P("digits", "choice", "Digits in the uncertainty", "Cifras de la incertidumbre",
             "Auto keeps one digit, or two when the first digit of u is 1. The value is rounded to the same decimal place.",
             "Auto conserva una cifra, o dos si la primera cifra de u es 1. El valor se redondea al mismo lugar decimal.",
             required=False, default="auto", choices=opts(("auto", "Auto", "Auto"), ("1", "1", "1"), ("2", "2", "2")))


TOOLS: list[Tool] = [
    Tool(
        "units.convert", "units", L("Convert units", "Convertir unidades"),
        L("Convert numbers between units of the same dimension (SI, lab and imperial, degC/degF included).",
          "Convierte números entre unidades de la misma dimensión (SI, laboratorio e imperiales, incluye degC/degF)."),
        (P("values", "numbers", "Values", "Valores", "Numbers to convert, separated by commas, spaces or lines.",
           "Números a convertir, separados por comas, espacios o líneas.", min=None),
         P("from_unit", "text", "From unit", "Unidad de origen",
           "A unit or expression such as atm, mol/L, kg*m/s^2 or W/(m^2*K). Prefixes (k, m, u, n...) are understood; degC and degF are supported alone.",
           "Una unidad o expresión como atm, mol/L, kg*m/s^2 o W/(m^2*K). Se entienden prefijos (k, m, u, n...); degC y degF solo funcionan solas."),
         P("to_unit", "text", "To unit", "Unidad de destino", "The target unit; it must have the same dimension as the source unit.",
           "La unidad de destino; debe tener la misma dimensión que la de origen.")),
        _convert, {"values": "1, 2.5", "from_unit": "atm", "to_unit": "Pa"},
    ),
    Tool(
        "units.dimensions", "units", L("Dimensional analysis", "Análisis dimensional"),
        L("Find the dimension and SI unit of a formula and flag dimensionally inconsistent sums.",
          "Halla la dimensión y la unidad SI de una fórmula y marca sumas dimensionalmente inconsistentes."),
        (P("expression", "expression", "Expression", "Expresión",
           "A formula in the variables below, e.g. 0.5*m*v^2 + m*g*h. An equation (a = b) checks that both sides share a dimension.",
           "Una fórmula en las variables de abajo, p. ej. 0.5*m*v^2 + m*g*h. Una ecuación (a = b) revisa que ambos lados tengan la misma dimensión."),
         P("variables", "textarea", "Variables and units", "Variables y unidades",
           "One per line as 'name = unit', e.g. 'v = m/s'. Every name used in the expression needs a unit; use an empty unit for dimensionless.",
           "Una por línea como 'nombre = unidad', p. ej. 'v = m/s'. Cada nombre de la expresión necesita unidad; deja vacía la unidad si es adimensional.")),
        _dimensions, {"expression": "0.5*m*v^2 + m*g*h", "variables": "m = kg\nv = m/s\ng = m/s^2\nh = m"},
    ),
    Tool(
        "units.constants", "units", L("Physical constants", "Constantes físicas"),
        L("CODATA constants with value, unit and standard uncertainty.", "Constantes CODATA con valor, unidad e incertidumbre estándar."),
        (P("query", "text", "Filter", "Filtro", "Optional text to filter by symbol or name (for example boltzmann or mass). Empty lists all.",
           "Texto opcional para filtrar por símbolo o nombre (por ejemplo boltzmann o masa). Vacío lista todas.", required=False, default=""),),
        _constants, {"query": ""}, dependencies=("scipy",),
    ),
    Tool(
        "units.uncertainty_propagate", "units", L("Uncertainty propagation (GUM)", "Propagación de incertidumbre (GUM)"),
        L("First-order propagation of standard uncertainties through a formula, with an uncertainty budget.",
          "Propagación de primer orden de incertidumbres estándar por una fórmula, con presupuesto de incertidumbre."),
        (P("formula", "expression", "Formula", "Fórmula", "The measurand as a formula in the variables of the table, e.g. x*y or m/(V*rho).",
           "El mensurando como fórmula de las variables de la tabla, p. ej. x*y o m/(V*rho)."),
         P("variables", "table", "Variables", "Variables", _VARS_HELP_EN, _VARS_HELP_ES),
         *_CORR_PARAMS,
         P("coverage_factor", "number", "Coverage factor k", "Factor de cobertura k",
           "Multiplier for the expanded uncertainty U = k u_c. k = 2 gives about 95 % for a normal result.",
           "Multiplicador de la incertidumbre expandida U = k u_c. k = 2 da cerca de 95 % para un resultado normal.",
           required=False, default=2.0, min=0.1, max=10)),
        _propagate, _UNC_EXAMPLE,
    ),
    Tool(
        "units.uncertainty_montecarlo", "units", L("Uncertainty by Monte Carlo", "Incertidumbre por Monte Carlo"),
        L("Propagate input distributions through a formula by simulation and compare with the linear result.",
          "Propaga distribuciones de entrada por una fórmula mediante simulación y compara con el resultado lineal."),
        (P("formula", "expression", "Formula", "Fórmula", "The measurand as a formula in the variables of the table.",
           "El mensurando como fórmula de las variables de la tabla."),
         P("variables", "table", "Variables", "Variables", _VARS_HELP_EN, _VARS_HELP_ES),
         *_CORR_PARAMS,
         P("draws", "integer", "Draws", "Muestras", "Number of random draws (100 to 200000). More draws give a smoother, more precise result.",
           "Número de muestras aleatorias (100 a 200000). Más muestras dan un resultado más suave y preciso.",
           required=False, default=20000, min=100, max=200000),
         P("seed", "integer", "Seed", "Semilla", "Fixes the random numbers so the run can be repeated.",
           "Fija los números aleatorios para poder repetir la corrida.", required=False, default=1, min=0, max=2147483647),
         P("interval", "number", "Interval level", "Nivel del intervalo", "Probability of the percentile interval of the result, e.g. 0.95.",
           "Probabilidad del intervalo por percentiles del resultado, p. ej. 0.95.", required=False, default=0.95, min=0.5, max=0.9999),
         P("coverage_factor", "number", "Coverage factor k (linear)", "Factor de cobertura k (lineal)",
           "Coverage factor used for the linear comparison.", "Factor de cobertura usado en la comparación lineal.",
           required=False, default=2.0, min=0.1, max=10)),
        _montecarlo,
        {"formula": "x*y", "variables": {"columns": {"name": ["x", "y"], "value": [10.0, 5.0], "u": [0.1, 0.2],
                                                       "dist": ["normal", "uniform"]}}, "draws": 20000, "seed": 7},
    ),
    Tool(
        "units.significant_figures", "units", L("Significant figures", "Cifras significativas"),
        L("Round a value with its uncertainty and format it as 1.234(5) or in scientific notation.",
          "Redondea un valor con su incertidumbre y lo da como 1.234(5) o en notación científica."),
        (P("value", "number", "Value", "Valor", "The measured or computed value.", "El valor medido o calculado."),
         P("uncertainty", "number", "Standard uncertainty", "Incertidumbre estándar", "A positive standard uncertainty of the value.",
           "Una incertidumbre estándar positiva del valor."),
         _digits_param()),
        _sigfigs, {"value": 1.23456, "uncertainty": 0.0052, "digits": "auto"},
    ),
]
