"""Symbolic math tools (``cas.*``): SymPy objects built by ``science.expr``, never from ``eval``.

Every formula, equation and bound is read with ``expr.parse`` / ``expr.parse_relation``; variable
and function names with ``expr.symbol``. SymPy is imported inside the helpers, not at import time.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import expr as E
from pycaret_server.science import params as pr
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import ToolError, bad_input, numeric_failure, unsupported
from pycaret_server.science.result import L

MAX_PLOT_POINTS = 2000
MAX_VARS = 8
MAX_MATRIX_DIM = 12


def _sp() -> Any:
    import sympy

    return sympy


# --------------------------------------------------------------------------- helpers
def _split_top(s: str, seps: str = ",;\n", cap: int = 60) -> list[str]:
    """Split ``s`` on separators that are outside brackets."""
    out: list[str] = []
    cur: list[str] = []
    depth = 0
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if depth == 0 and ch in seps:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    items = [t.strip() for t in out if t.strip()]
    if len(items) > cap:
        raise ToolError("science_too_large", f"More than {cap} items were given.", f"Se dieron más de {cap} elementos.", max=cap)
    return items


def _var(p: dict[str, Any], name: str = "variable", default: str = "x") -> Any:
    return E.symbol((pr.text(p, name, default, max_len=40) or default).strip())


def _names(p: dict[str, Any], name: str, default: str | None = None, *, cap: int = MAX_VARS) -> list[Any]:
    s = pr.text(p, name, default, max_len=400)
    if not s:
        return []
    items = _split_top(s, ",; \n", cap=cap)
    return [E.symbol(i) for i in items]


def _formula(p: dict[str, Any], name: str = "expr", *, exact: bool = True, **kw: Any) -> Any:
    s = pr.text(p, name, required=True, max_len=E.MAX_CHARS)
    assert s is not None
    return E.parse(s, exact=exact, **kw)


def _scalar_formula(p: dict[str, Any], name: str, default: str | None = None, *, required: bool = False) -> Any:
    s = pr.text(p, name, default, max_len=200, required=required)
    if s is None:
        return None
    v = E.parse(s, exact=True)
    if getattr(v, "is_Matrix", False) or isinstance(v, list):
        raise bad_input(f"'{name}' must be a single value.", f"'{name}' debe ser un solo valor.", name=name)
    return v


def _kv(s: str | None, *, exact: bool = True) -> dict[Any, Any]:
    """``"x=2, y=pi/4"`` into ``{Symbol: value}``."""
    out: dict[Any, Any] = {}
    for item in _split_top(s or "", ",;\n", cap=40):
        if "=" not in item:
            raise bad_input(f"Write values as name=value (got {item!r}).", f"Escribe los valores como nombre=valor (se leyó {item!r}).")
        k, v = item.split("=", 1)
        out[E.symbol(k.strip())] = E.parse(v, exact=exact)
    return out


def _eq_block(label: Any, e: Any) -> dict[str, Any]:
    r = E.render(e)
    return R.equation(label, r["latex"], r["mathml"])


def _as_float(e: Any) -> float | None:
    try:
        v = complex(_sp().N(e))
    except (TypeError, ValueError, ArithmeticError):
        return None
    if not (math.isfinite(v.real) and math.isfinite(v.imag)):
        return None
    if abs(v.imag) > 1e-12 * max(1.0, abs(v.real)):
        return None
    return v.real


def _num_str(e: Any, digits: int = 15) -> str:
    return str(_sp().N(e, digits))


def _cell(v: Any) -> Any:
    if getattr(v, "is_Integer", False):
        return int(v)
    if getattr(v, "is_Float", False):
        f = float(v)
        return f if math.isfinite(f) else str(v)
    return str(v)


def _fail_unevaluated(en: str, es: str) -> ToolError:
    return unsupported(en, es)


def _wrap(fn: Any) -> Any:
    """Turn SymPy failures into coded errors."""

    def run(p: dict[str, Any]) -> dict[str, Any]:
        try:
            return fn(p)
        except ToolError:
            raise
        except NotImplementedError as exc:
            raise unsupported(f"SymPy has no method for this problem: {str(exc)[:160]}",
                              f"SymPy no tiene un método para este problema: {str(exc)[:160]}") from None
        except RecursionError:
            raise numeric_failure("The expression is too complex to process.", "La expresión es demasiado compleja para procesarla.") from None
        except (TypeError, ValueError, ArithmeticError, AttributeError, IndexError, KeyError) as exc:
            msg = str(exc)[:200]
            raise bad_input(f"The input could not be processed: {msg}", f"No se pudo procesar la entrada: {msg}") from None

    run.__name__ = getattr(fn, "__name__", "run")
    return run


_EXPR_HELP_EN = "Type the formula with + - * / ^ and functions such as sin, cos, exp, log, sqrt. Example: (x^2 - 1)/(x - 1)."
_EXPR_HELP_ES = "Escribe la fórmula con + - * / ^ y funciones como sin, cos, exp, log, sqrt. Ejemplo: (x^2 - 1)/(x - 1)."


def _p_expr(name: str = "expr", en: str = "Expression", es: str = "Expresión", ex_en: str = "x^3 + 2*x", **kw: Any) -> Any:
    return P(name, "expression", en, es,
             f"A formula in the variable(s) you name. Use + - * / ^, sin, cos, exp, log, sqrt, pi, e, oo. Example: {ex_en}.",
             f"Una fórmula en las variables que indiques. Usa + - * / ^, sin, cos, exp, log, sqrt, pi, e, oo. Ejemplo: {ex_en}.", **kw)


def _p_var(name: str = "variable", default: str = "x", en: str = "Variable", es: str = "Variable") -> Any:
    return P(name, "text", en, es,
             "Name of the variable the operation is about (a letter or word, no spaces). Example: x or t.",
             "Nombre de la variable sobre la que actúa la operación (una letra o palabra, sin espacios). Ejemplo: x o t.",
             required=False, default=default)


def _p_digits() -> Any:
    return P("digits", "integer", "Digits", "Dígitos",
             "Significant digits of the numeric value (2 to 100). Example: 30 gives pi as 3.14159265358979323846264338328.",
             "Cifras significativas del valor numérico (de 2 a 100). Ejemplo: 30 da pi como 3.14159265358979323846264338328.",
             required=False, default=15, min=2, max=100)


# --------------------------------------------------------------------------- simplify / expand / factor
def _simplify(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    method = pr.choice(p, "method", ["auto", "trig", "rational", "radical", "power", "log"], "auto")
    fn = {
        "auto": sp.simplify, "trig": sp.trigsimp, "rational": sp.cancel, "radical": sp.radsimp,
        "power": sp.powsimp, "log": lambda e: sp.logcombine(e, force=True),
    }[method]
    res = fn(f)
    before, after = int(sp.count_ops(f)), int(sp.count_ops(res))
    blocks = [
        _eq_block(L("Input", "Entrada"), f),
        _eq_block(L("Simplified", "Simplificada"), res),
        R.scalars(L("Size", "Tamaño"), [(L("Operations before", "Operaciones antes"), before),
                                         (L("Operations after", "Operaciones después"), after),
                                         (L("Equal to the input", "Igual a la entrada"),
                                          L("yes", "sí") if sp.simplify(f - res) == 0 else L("not proven", "no demostrado"))]),
    ]
    return R.finish(blocks, {"ops_before": before, "ops_after": after})


def _expand(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    mode = pr.choice(p, "mode", ["algebraic", "trig", "log", "complex"], "algebraic")
    res = {
        "algebraic": lambda e: sp.expand(e), "trig": lambda e: sp.expand_trig(e),
        "log": lambda e: sp.expand_log(e, force=True), "complex": lambda e: sp.expand_complex(e),
    }[mode](f)
    terms = len(sp.Add.make_args(res))
    blocks = [_eq_block(L("Input", "Entrada"), f), _eq_block(L("Expanded", "Expandida"), res),
              R.scalars(L("Size", "Tamaño"), [(L("Terms", "Términos"), terms)])]
    return R.finish(blocks, {"terms": terms})


def _factor(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    method = pr.choice(p, "method", ["factor", "gaussian", "apart", "cancel", "together"], "factor")
    syms = sorted(f.free_symbols, key=str)
    if method == "factor":
        res = sp.factor(f)
    elif method == "gaussian":
        res = sp.factor(f, gaussian=True)
    elif method == "apart":
        res = sp.apart(f, syms[0]) if syms else f
    elif method == "cancel":
        res = sp.cancel(f)
    else:
        res = sp.together(f)
    blocks = [_eq_block(L("Input", "Entrada"), f), _eq_block(L("Result", "Resultado"), res)]
    metrics: dict[str, Any] = {}
    if method in ("factor", "gaussian") and syms:
        fl = sp.factor_list(f, gaussian=(method == "gaussian"))
        rows = [[str(b), int(m)] for b, m in fl[1]]
        blocks.append(R.table(L("Factors", "Factores"), [L("Factor", "Factor"), L("Multiplicity", "Multiplicidad")], rows,
                              note=L(f"Constant factor: {fl[0]}", f"Factor constante: {fl[0]}")))
        metrics["factors"] = len(rows)
    return R.finish(blocks, metrics)


# --------------------------------------------------------------------------- calculus
def _diff(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    vs = _names(p, "variables", "x")
    if not vs:
        raise bad_input("Name at least one variable.", "Indica al menos una variable.")
    order = pr.integer(p, "order", 1, lo=1, hi=10)
    assert order is not None
    flat: list[Any] = []
    for v in vs:
        flat += [v, order]
    res = sp.diff(f, *flat)
    if pr.boolean(p, "simplify", True):
        res = sp.simplify(res)
    blocks = [_eq_block(L("Derivative", "Derivada"), sp.Eq(sp.Derivative(f, *flat), res, evaluate=False))]
    metrics: dict[str, Any] = {}
    at = pr.text(p, "at", None, max_len=300)
    if at:
        sub = _kv(at)
        val = res.subs(sub)
        blocks.append(_eq_block(L("At the point", "En el punto"), val))
        fv = _as_float(val)
        if fv is not None:
            metrics["value_at_point"] = fv
            blocks.append(R.scalars(L("Numeric value", "Valor numérico"), [(L("Value", "Valor"), fv)]))
    return R.finish(blocks, metrics)


def _integrate(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    x = _var(p)
    lo = _scalar_formula(p, "lower")
    hi = _scalar_formula(p, "upper")
    if (lo is None) != (hi is None):
        raise bad_input("Give both limits for a definite integral, or neither for an indefinite one.",
                        "Da ambos límites para una integral definida, o ninguno para una indefinida.")
    warnings: list[Any] = []
    metrics: dict[str, Any] = {}
    if lo is None:
        res = sp.integrate(f, x)
        if res.has(sp.Integral):
            raise unsupported("No closed-form antiderivative was found.", "No se encontró una primitiva en forma cerrada.")
        blocks = [_eq_block(L("Antiderivative (+ C)", "Primitiva (+ C)"), sp.Eq(sp.Integral(f, x), res, evaluate=False))]
        return R.finish(blocks, metrics)
    res = sp.integrate(f, (x, lo, hi))
    if res.has(sp.nan, sp.zoo):
        raise numeric_failure("The integral is undefined or diverges.", "La integral no está definida o diverge.")
    integral = sp.Integral(f, (x, lo, hi))
    if res.has(sp.Integral):
        try:
            res = sp.N(integral, 15)
        except Exception:  # noqa: BLE001
            raise unsupported("No closed form was found and the numeric estimate failed.",
                              "No se encontró forma cerrada y falló la estimación numérica.") from None
        warnings.append(L("No closed form was found; the value is a numeric estimate.",
                          "No se encontró forma cerrada; el valor es una estimación numérica."))
    blocks = [_eq_block(L("Definite integral", "Integral definida"), sp.Eq(integral, res, evaluate=False))]
    fv = _as_float(res)
    if fv is not None:
        metrics["value"] = fv
        blocks.append(R.scalars(L("Numeric value", "Valor numérico"), [(L("Value", "Valor"), fv)]))
    elif res in (sp.oo, -sp.oo):
        warnings.append(L("The integral diverges.", "La integral diverge."))
    return R.finish(blocks, metrics, warnings)


def _limit(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    x = _var(p)
    pt = _scalar_formula(p, "point", "0")
    direction = pr.choice(p, "direction", ["both", "plus", "minus"], "both")
    d = {"both": "+-", "plus": "+", "minus": "-"}[direction]
    res = sp.limit(f, x, pt, d)
    if res.has(sp.Limit):
        raise unsupported("The limit could not be computed in closed form.", "No se pudo calcular el límite en forma cerrada.")
    blocks = [_eq_block(L("Limit", "Límite"), sp.Eq(sp.Limit(f, x, pt, d if d != "+-" else "+-"), res, evaluate=False))]
    metrics: dict[str, Any] = {}
    fv = _as_float(res)
    if fv is not None:
        metrics["value"] = fv
        blocks.append(R.scalars(L("Numeric value", "Valor numérico"), [(L("Value", "Valor"), fv)]))
    return R.finish(blocks, metrics)


def _series(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    x = _var(p)
    pt = _scalar_formula(p, "point", "0")
    n = pr.integer(p, "order", 6, lo=1, hi=50)
    direction = pr.choice(p, "direction", ["plus", "minus"], "plus")
    s = f.series(x, pt, n, dir="+" if direction == "plus" else "-")
    poly = s.removeO()
    blocks = [_eq_block(L("Series", "Serie"), sp.Eq(f, s, evaluate=False)),
              _eq_block(L("Polynomial part", "Parte polinómica"), poly)]
    return R.finish(blocks, {"order": float(n)})


# --------------------------------------------------------------------------- solve / ode
def _solve(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    txt = pr.text(p, "equations", required=True, max_len=2000)
    assert txt is not None
    lines = _split_top(txt, ";\n", cap=12)
    eqs: list[Any] = []
    ineqs: list[Any] = []
    for ln in lines:
        r = E.parse_relation(ln, exact=True)
        if isinstance(r, sp.logic.boolalg.BooleanAtom):
            raise bad_input(f"{ln!r} is always true or always false.", f"{ln!r} es siempre verdadera o siempre falsa.")
        if isinstance(r, (sp.Lt, sp.Le, sp.Gt, sp.Ge, sp.Ne)):
            ineqs.append(r)
        elif isinstance(r, sp.Eq):
            eqs.append(r)
        else:
            eqs.append(sp.Eq(r, 0))
    if ineqs and (len(lines) > 1):
        raise unsupported("An inequality can only be solved on its own (one line).",
                          "Una desigualdad solo se puede resolver sola (una línea).")
    domain = pr.choice(p, "domain", ["real", "complex"], "real")
    dom = sp.S.Reals if domain == "real" else sp.S.Complexes
    allrel = eqs + ineqs
    vs = _names(p, "variables", None)
    if not vs:
        vs = sorted(set().union(*[r.free_symbols for r in allrel]), key=str)
        if len(allrel) == 1 and len(vs) > 1:
            raise bad_input("The equation has several unknowns: name the variable to solve for.",
                            "La ecuación tiene varias incógnitas: indica la variable a resolver.", names=[str(v) for v in vs])
    if not vs:
        raise bad_input("There is no unknown to solve for.", "No hay incógnita que resolver.")
    blocks: list[dict[str, Any]] = [_eq_block(L("Equation", "Ecuación"), r) for r in allrel]
    warnings: list[Any] = []
    sols: list[dict[Any, Any]] = []
    set_result: Any = None
    if ineqs:
        if len(vs) != 1:
            raise bad_input("An inequality needs exactly one variable.", "Una desigualdad necesita exactamente una variable.")
        set_result = sp.solveset(ineqs[0], vs[0], sp.S.Reals)
        if domain == "complex":
            warnings.append(L("Inequalities are solved over the real numbers.", "Las desigualdades se resuelven en los reales."))
    elif len(eqs) == 1 and len(vs) == 1:
        set_result = sp.solveset(eqs[0], vs[0], dom)
        if isinstance(set_result, sp.ConditionSet):
            warnings.append(L("No closed form was found; try numeric.root_find.", "No se halló forma cerrada; prueba numeric.root_find."))
        elif isinstance(set_result, sp.FiniteSet):
            sols = [{vs[0]: v} for v in set_result]
            set_result = None
    else:
        raw = sp.solve(eqs, vs, dict=True)
        for s in raw:
            if domain == "real":
                ok = True
                for v in s.values():
                    if v.is_real is False:
                        ok = False
                    elif v.is_real is None and not v.free_symbols:
                        iv = complex(sp.N(v)).imag
                        ok = ok and abs(iv) < 1e-12
                if not ok:
                    continue
            sols.append(s)
    metrics: dict[str, Any] = {"n_solutions": float(len(sols))}
    if sols:
        rows = []
        for k, s in enumerate(sols, 1):
            for v in vs:
                if v in s:
                    rows.append([k, str(v), str(s[v]), _num_str(s[v])])
        blocks.append(R.table(L("Solutions", "Soluciones"), ["#", L("Variable", "Variable"), L("Exact", "Exacta"), L("Numeric", "Numérica")], rows))
        for k, s in enumerate(sols[:8], 1):
            blocks.append(_eq_block(L(f"Solution {k}", f"Solución {k}"),
                                    sp.Eq(sp.Tuple(*[v for v in vs if v in s]), sp.Tuple(*[s[v] for v in vs if v in s]), evaluate=False)))
        first = _as_float(next(iter(sols[0].values())))
        if first is not None:
            metrics["first_solution"] = first
    elif set_result is not None:
        blocks.append(_eq_block(L("Solution set", "Conjunto solución"), set_result))
        blocks.append(R.text(L(f"Solution set: {set_result}", f"Conjunto solución: {set_result}")))
    else:
        blocks.append(R.text(L("There is no solution in this domain.", "No hay solución en este dominio.")))
    return R.finish(blocks, metrics, warnings)


def _ode(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    fnames = [n.strip() for n in _split_top(pr.text(p, "functions", "y", max_len=100) or "y", ", ;", cap=4)]
    for n in fnames:
        E.symbol(n)
    xv = _var(p, "variable", "x")
    xn = str(xv)
    txt = pr.text(p, "equation", required=True, max_len=1500)
    assert txt is not None
    eqs = []
    for ln in _split_top(txt, ";\n", cap=4):
        r = E.parse_relation(ln, exact=True, functions=fnames, ivar=xn)
        eqs.append(r if isinstance(r, sp.Eq) else sp.Eq(r, 0))
    ics: dict[Any, Any] = {}
    ic_txt = pr.text(p, "conditions", None, max_len=800)
    for ln in _split_top(ic_txt or "", ";\n", cap=12):
        r = E.parse_relation(ln, exact=True, functions=fnames, ivar=xn)
        if not isinstance(r, sp.Eq):
            raise bad_input(f"A condition must look like y(0) = 1 (got {ln!r}).", f"Una condición debe verse como y(0) = 1 (se leyó {ln!r}).")
        ics[r.lhs] = r.rhs
    funcs = [sp.Function(n)(xv) for n in fnames]
    if len(eqs) != len(funcs):
        raise bad_input("Give one equation per unknown function.", "Da una ecuación por función incógnita.")
    try:
        sol = sp.dsolve(eqs if len(eqs) > 1 else eqs[0], funcs if len(funcs) > 1 else funcs[0], ics=ics or None)
    except NotImplementedError:
        raise unsupported("No closed-form solution was found; use numeric.ode_ivp instead.",
                          "No se halló solución en forma cerrada; usa numeric.ode_ivp.") from None
    sols: list[Any] = []
    if isinstance(sol, list):
        for s in sol:
            sols.extend(s if isinstance(s, list) else [s])
    else:
        sols.append(sol)
    blocks: list[dict[str, Any]] = [_eq_block(L("Equation", "Ecuación"), e) for e in eqs]
    if ics:
        blocks.append(_eq_block(L("Conditions", "Condiciones"), sp.Tuple(*[sp.Eq(k, v, evaluate=False) for k, v in ics.items()])))
    for k, s in enumerate(sols[:12], 1):
        blocks.append(_eq_block(L("Solution", "Solución") if len(sols) == 1 else L(f"Solution {k}", f"Solución {k}"), s))
    warnings: list[Any] = []
    metrics: dict[str, Any] = {"n_solutions": float(len(sols))}
    try:
        hints = sp.classify_ode(eqs[0], funcs[0]) if len(eqs) == 1 else ()
        if hints:
            blocks.append(R.text(L("Method(s): " + ", ".join(hints[:4]), "Método(s): " + ", ".join(hints[:4]))))
    except Exception:  # noqa: BLE001 - informational
        pass
    if len(eqs) == 1 and len(sols) == 1:
        try:
            ok = bool(sp.checkodesol(eqs[0], sols[0])[0])
            blocks.append(R.scalars(L("Check", "Verificación"), [(L("Solution verified in the equation", "Solución verificada en la ecuación"),
                                                                L("yes", "sí") if ok else L("not proven", "no demostrado"))]))
            metrics["verified"] = 1.0 if ok else 0.0
        except Exception:  # noqa: BLE001
            pass
    rng = pr.text(p, "x_range", "0, 10", max_len=60) or "0, 10"
    series = []
    try:
        a, b = (float(sp.N(E.parse(t, exact=True))) for t in _split_top(rng, ",;", cap=2)[:2])
        import numpy as np

        xs = np.linspace(a, b, 300)
        for s in sols[:6]:
            if not isinstance(s, sp.Eq):
                continue
            rhs = s.rhs
            if rhs.free_symbols - {xv}:
                continue
            f = E.to_callable(rhs, [xn])
            with np.errstate(all="ignore"):
                ys = np.asarray(f(xs), dtype=complex) * np.ones_like(xs)
            ys = np.where(np.abs(ys.imag) < 1e-9, ys.real, np.nan)
            series.append(R.series(str(s.lhs), xs.tolist(), ys.tolist()))
    except (ValueError, TypeError, ToolError):
        series = []
    if series:
        blocks.append(R.plot(L("Solution", "Solución"), series, x_label=xn, y_label=""))
    elif not ics:
        warnings.append(L("The solution has arbitrary constants (C1, C2...); give conditions to plot a particular one.",
                          "La solución tiene constantes arbitrarias (C1, C2...); da condiciones para graficar una particular."))
    return R.finish(blocks, metrics, warnings)


# --------------------------------------------------------------------------- matrices
def _to_matrix(v: Any, *, column: bool = False) -> Any:
    sp = _sp()
    if getattr(v, "is_Matrix", False):
        return v
    if isinstance(v, list):
        if not v:
            raise bad_input("The matrix is empty.", "La matriz está vacía.")
        return sp.Matrix(v) if column else sp.Matrix([v])
    raise bad_input("Write the matrix like [[1, 2], [3, 4]].", "Escribe la matriz como [[1, 2], [3, 4]].")


def _matrix(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    A = _to_matrix(_formula(p, "matrix"))
    op = pr.choice(p, "operation", ["det", "inverse", "rank", "trace", "transpose", "rref", "charpoly", "eigenvalues",
                                    "eigenvectors", "nullspace", "multiply", "solve"], "det")
    r, c = A.shape
    heavy = op in ("det", "inverse", "charpoly", "eigenvalues", "eigenvectors", "solve")
    if heavy and max(r, c) > MAX_MATRIX_DIM:
        raise ToolError("science_too_large", f"This operation is limited to matrices up to {MAX_MATRIX_DIM}x{MAX_MATRIX_DIM}.",
                        f"Esta operación está limitada a matrices de hasta {MAX_MATRIX_DIM}x{MAX_MATRIX_DIM}.", max=MAX_MATRIX_DIM)
    if op in ("det", "inverse", "trace", "charpoly", "eigenvalues", "eigenvectors") and r != c:
        raise bad_input("This operation needs a square matrix.", "Esta operación necesita una matriz cuadrada.")
    blocks: list[dict[str, Any]] = [_eq_block(L("Matrix A", "Matriz A"), sp.Eq(sp.Symbol("A"), A, evaluate=False))]
    metrics: dict[str, Any] = {}

    def show(label: Any, M: Any) -> None:
        blocks.append(_eq_block(label, M))
        if getattr(M, "is_Matrix", False) and M.rows * M.cols <= 400:
            blocks.append(R.table(label, [str(j + 1) for j in range(M.cols)], [[_cell(M[i, j]) for j in range(M.cols)] for i in range(M.rows)]))

    if op == "det":
        d = A.det()
        blocks.append(_eq_block(L("Determinant", "Determinante"), d))
        fv = _as_float(d)
        if fv is not None:
            metrics["det"] = fv
    elif op == "inverse":
        if sp.simplify(A.det()) == 0:
            raise numeric_failure("The matrix is singular (determinant 0): it has no inverse.", "La matriz es singular (determinante 0): no tiene inversa.")
        show(L("Inverse", "Inversa"), A.inv())
    elif op == "rank":
        k = A.rank()
        blocks.append(R.scalars(L("Rank", "Rango"), [(L("Rank", "Rango"), int(k)), (L("Size", "Tamaño"), f"{r}x{c}")]))
        metrics["rank"] = float(k)
    elif op == "trace":
        t = A.trace()
        blocks.append(_eq_block(L("Trace", "Traza"), t))
        fv = _as_float(t)
        if fv is not None:
            metrics["trace"] = fv
    elif op == "transpose":
        show(L("Transpose", "Transpuesta"), A.T)
    elif op == "rref":
        m, piv = A.rref()
        show(L("Reduced row echelon form", "Forma escalonada reducida"), m)
        metrics["rank"] = float(len(piv))
    elif op == "charpoly":
        lam = sp.Symbol("lambda")
        poly = A.charpoly(lam).as_expr()
        blocks.append(_eq_block(L("Characteristic polynomial", "Polinomio característico"), poly))
    elif op == "eigenvalues":
        ev = A.eigenvals()
        rows = [[str(k), int(m), _num_str(k)] for k, m in ev.items()]
        blocks.append(R.table(L("Eigenvalues", "Valores propios"), [L("Value", "Valor"), L("Multiplicity", "Multiplicidad"), L("Numeric", "Numérico")], rows))
        blocks.append(_eq_block(L("Eigenvalues", "Valores propios"), sp.Tuple(*ev.keys())))
        metrics["n_eigenvalues"] = float(sum(ev.values()))
        fvs = [x for x in (_as_float(k) for k in ev) if x is not None]
        if fvs:
            metrics["max_eigenvalue"] = max(fvs)
            metrics["min_eigenvalue"] = min(fvs)
    elif op == "eigenvectors":
        trips = A.eigenvects()
        rows = []
        for val, mult, vecs in trips:
            for v in vecs:
                rows.append([str(val), int(mult), str(list(v))])
        blocks.append(R.table(L("Eigenpairs", "Pares propios"), [L("Eigenvalue", "Valor propio"), L("Multiplicity", "Multiplicidad"), L("Eigenvector", "Vector propio")], rows))
        for val, _m, vecs in trips[:8]:
            for v in vecs[:2]:
                blocks.append(_eq_block(L(f"Eigenvector for {val}", f"Vector propio de {val}"), v))
        blocks.append(R.text(L("Diagonalizable: " + ("yes" if A.is_diagonalizable() else "no"),
                               "Diagonalizable: " + ("sí" if A.is_diagonalizable() else "no"))))
        metrics["n_eigenvectors"] = float(len(rows))
    elif op == "nullspace":
        ns = A.nullspace()
        if ns:
            for k, v in enumerate(ns[:10], 1):
                blocks.append(_eq_block(L(f"Null space vector {k}", f"Vector {k} del espacio nulo"), v))
        else:
            blocks.append(R.text(L("The null space is {0} (full column rank).", "El espacio nulo es {0} (rango columna completo).")))
        metrics["nullity"] = float(len(ns))
    elif op == "multiply":
        B = _to_matrix(_formula(p, "matrix2"))
        if A.cols != B.rows:
            raise bad_input(f"Cannot multiply {r}x{c} by {B.rows}x{B.cols}.", f"No se puede multiplicar {r}x{c} por {B.rows}x{B.cols}.")
        blocks.append(_eq_block(L("Matrix B", "Matriz B"), sp.Eq(sp.Symbol("B"), B, evaluate=False)))
        show(L("Product A B", "Producto A B"), A * B)
    elif op == "solve":
        b = _to_matrix(_formula(p, "vector"), column=True)
        if b.cols != 1 and b.rows == 1:
            b = b.T
        if b.rows != r or b.cols != 1:
            raise bad_input(f"The right-hand side needs {r} values.", f"El lado derecho necesita {r} valores.")
        xs = sp.symbols(f"x1:{c + 1}")
        sol = sp.linsolve((A, b), *xs)
        if sol == sp.S.EmptySet:
            raise numeric_failure("The system has no solution.", "El sistema no tiene solución.")
        tup = next(iter(sol))
        blocks.append(_eq_block(L("Solution x", "Solución x"), sp.Eq(sp.Tuple(*xs), sp.Tuple(*tup), evaluate=False)))
        blocks.append(R.table(L("Solution", "Solución"), [L("Unknown", "Incógnita"), L("Value", "Valor"), L("Numeric", "Numérico")],
                              [[str(a), str(v), _num_str(v)] for a, v in zip(xs, tup, strict=False)]))
        if not any(v.free_symbols for v in tup):
            metrics["x1"] = _as_float(tup[0]) or 0.0
        else:
            blocks.append(R.text(L("The system has infinitely many solutions (free parameters shown).", "El sistema tiene infinitas soluciones (se muestran parámetros libres).")))
    return R.finish(blocks, metrics)


# --------------------------------------------------------------------------- evaluate / latex / plot
def _evaluate(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    f = _formula(p)
    values = _kv(pr.text(p, "values", None, max_len=600))
    digits = pr.integer(p, "digits", 15, lo=2, hi=100)
    assert digits is not None
    mode = pr.choice(p, "mode", ["both", "exact", "numeric"], "both")
    sub = f.subs(values)
    blocks = [_eq_block(L("Input", "Entrada"), f)]
    warnings: list[Any] = []
    metrics: dict[str, Any] = {}
    if mode in ("both", "exact"):
        blocks.append(_eq_block(L("Exact value", "Valor exacto"), sp.simplify(sub) if sub.free_symbols == set() else sub))
    if sub.free_symbols:
        warnings.append(L("Some symbols have no value: " + ", ".join(sorted(map(str, sub.free_symbols))),
                          "Algunos símbolos no tienen valor: " + ", ".join(sorted(map(str, sub.free_symbols)))))
    if mode in ("both", "numeric"):
        num = sp.N(sub, digits)
        blocks.append(R.scalars(L("Numeric value", "Valor numérico"), [(L(f"Value ({digits} digits)", f"Valor ({digits} cifras)"), str(num))]))
        fv = _as_float(num)
        if fv is not None:
            metrics["value"] = fv
        elif not sub.free_symbols:
            warnings.append(L("The value is not a finite real number.", "El valor no es un número real finito."))
    return R.finish(blocks, metrics, warnings)


def _latex(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    s = pr.text(p, "formula", required=True, max_len=E.MAX_CHARS)
    assert s is not None
    ev = pr.boolean(p, "evaluate", False)
    f = E.parse_relation(s, exact=False, evaluate=ev)
    r = E.render(f)
    n = sum(1 for _ in sp.preorder_traversal(f)) if hasattr(f, "args") else 0
    blocks = [R.equation(L("Typeset formula", "Fórmula compuesta"), r["latex"], r["mathml"]),
              R.text(L("LaTeX: " + r["latex"], "LaTeX: " + r["latex"]))]
    return R.finish(blocks, {"nodes": float(n)})


def _plot_function(p: dict[str, Any]) -> dict[str, Any]:
    sp = _sp()
    import numpy as np

    x = _var(p)
    xn = str(x)
    txt = pr.text(p, "expr", required=True, max_len=2000)
    assert txt is not None
    lo = float(sp.N(_scalar_formula(p, "x_min", "-5")))
    hi = float(sp.N(_scalar_formula(p, "x_max", "5")))
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        raise bad_input("x_max must be greater than x_min.", "x_max debe ser mayor que x_min.")
    n = pr.integer(p, "points", 400, lo=10, hi=MAX_PLOT_POINTS)
    assert n is not None
    consts = _kv(pr.text(p, "parameters", None, max_len=400))
    xs = np.linspace(lo, hi, n)
    series = []
    blocks: list[dict[str, Any]] = []
    masked_total = 0
    ymin, ymax = math.inf, -math.inf
    for ln in _split_top(txt, ";\n", cap=6):
        f = E.parse_relation(ln, exact=True)
        if isinstance(f, sp.Eq):
            f = f.rhs
        if getattr(f, "is_Matrix", False) or isinstance(f, list):
            raise bad_input("Plot a formula, not a matrix.", "Grafica una fórmula, no una matriz.")
        f = f.subs(consts)
        fn = E.to_callable(f, [xn])
        with np.errstate(all="ignore"):
            y = np.asarray(fn(xs), dtype=complex) * np.ones_like(xs)
        y = np.where(np.abs(y.imag) < 1e-9 * np.maximum(1.0, np.abs(y.real)), y.real, np.nan)
        y = np.where(np.isfinite(y) & (np.abs(y) < 1e12), y, np.nan)
        fin = np.abs(y[np.isfinite(y)])
        if fin.size > 4:  # break the line at poles (huge values on both sides of a sign change)
            big = float(np.percentile(fin, 90)) * 50 + 1e-9
            sc = (np.sign(y[:-1]) * np.sign(y[1:]) < 0) & (np.abs(y[:-1]) > big) & (np.abs(y[1:]) > big)
            idx = np.where(sc)[0]
            y[idx] = np.nan
            y[idx + 1] = np.nan
        masked = int(np.sum(~np.isfinite(y)))
        masked_total += masked
        good = y[np.isfinite(y)]
        if good.size:
            ymin, ymax = min(ymin, float(good.min())), max(ymax, float(good.max()))
        series.append(R.series(ln if len(ln) < 60 else ln[:57] + "...", xs.tolist(), y.tolist()))
        blocks.append(_eq_block(L("Function", "Función"), f))
    blocks.insert(0, R.plot(L("Graph", "Gráfica"), series, x_label=xn, y_label=""))
    warnings: list[Any] = []
    if masked_total:
        warnings.append(L(f"{masked_total} points were undefined or singular and were left out of the line.",
                          f"{masked_total} puntos no estaban definidos o eran singulares y se omitieron de la línea."))
    items: list[Any] = [(L("Points", "Puntos"), n), (L("Masked points", "Puntos omitidos"), masked_total)]
    metrics: dict[str, Any] = {"masked": float(masked_total)}
    if math.isfinite(ymin):
        items += [(L("Minimum", "Mínimo"), ymin), (L("Maximum", "Máximo"), ymax)]
        metrics.update(y_min=ymin, y_max=ymax)
    blocks.append(R.scalars(L("Summary", "Resumen"), items))
    return R.finish(blocks, metrics, warnings)


# --------------------------------------------------------------------------- catalog
def _tool(name: str, en: str, es: str, sen: str, ses: str, params: tuple[Any, ...], fn: Any, example: dict[str, Any]) -> Tool:
    return Tool(f"cas.{name}", "cas", L(en, es), L(sen, ses), params, _wrap(fn), example, dependencies=("sympy",))


_SYM_FORMULA = _p_expr("expr", "Expression", "Expresión", "(x^2 - 1)/(x - 1)")

TOOLS: list[Tool] = [
    _tool("simplify", "Simplify", "Simplificar", "Reduce a formula to a simpler equivalent form.",
          "Reduce una fórmula a una forma equivalente más simple.",
          (_SYM_FORMULA,
           P("method", "choice", "Strategy", "Estrategia",
             "auto tries everything; trig uses trigonometric identities; rational cancels fractions; radical removes roots from denominators; power and log merge powers or logarithms.",
             "auto prueba todo; trig usa identidades trigonométricas; rational cancela fracciones; radical quita raíces de denominadores; power y log unen potencias o logaritmos.",
             required=False, default="auto",
             choices=opts(("auto", "Automatic", "Automática"), ("trig", "Trigonometric", "Trigonométrica"), ("rational", "Rational", "Racional"),
                          ("radical", "Radicals", "Radicales"), ("power", "Powers", "Potencias"), ("log", "Logarithms", "Logaritmos")))),
          _simplify, {"expr": "(x^2 - 1)/(x - 1) + sin(x)^2 + cos(x)^2", "method": "auto"}),
    _tool("expand", "Expand", "Expandir", "Multiply out products and powers.", "Desarrolla productos y potencias.",
          (_p_expr("expr", "Expression", "Expresión", "(x + 1)^3"),
           P("mode", "choice", "Kind", "Tipo",
             "algebraic multiplies out products and powers; trig expands sin(a+b) style terms; log expands log(a*b); complex splits into real and imaginary parts.",
             "algebraic desarrolla productos y potencias; trig expande términos como sin(a+b); log expande log(a*b); complex separa parte real e imaginaria.",
             required=False, default="algebraic",
             choices=opts(("algebraic", "Algebraic", "Algebraica"), ("trig", "Trigonometric", "Trigonométrica"), ("log", "Logarithmic", "Logarítmica"),
                          ("complex", "Complex", "Compleja")))),
          _expand, {"expr": "(x + 1)^3", "mode": "algebraic"}),
    _tool("factor", "Factor", "Factorizar", "Factor a polynomial or split a fraction.", "Factoriza un polinomio o descompone una fracción.",
          (_p_expr("expr", "Expression", "Expresión", "x^3 - x"),
           P("method", "choice", "Operation", "Operación",
             "factor splits into irreducible factors over the rationals; gaussian allows complex numbers; apart gives partial fractions; cancel and together tidy fractions.",
             "factor separa en factores irreducibles sobre racionales; gaussian admite complejos; apart da fracciones parciales; cancel y together ordenan fracciones.",
             required=False, default="factor",
             choices=opts(("factor", "Factor", "Factorizar"), ("gaussian", "Factor (complex)", "Factorizar (complejos)"), ("apart", "Partial fractions", "Fracciones parciales"),
                          ("cancel", "Cancel", "Cancelar"), ("together", "Together", "Juntar")))),
          _factor, {"expr": "x^3 - x", "method": "factor"}),
    _tool("diff", "Differentiate", "Derivar", "Derivative of any order, partial and mixed, optionally at a point.",
          "Derivada de cualquier orden, parcial y mixta, opcionalmente en un punto.",
          (_p_expr("expr", "Function", "Función", "x^3 * sin(y)"),
           P("variables", "text", "Variable(s)", "Variable(s)",
             "Variables to differentiate by, separated by commas. Each is derived 'order' times. Example: x gives d/dx; x, y gives the mixed partial.",
             "Variables por las que derivar, separadas por comas. Cada una se deriva 'orden' veces. Ejemplo: x da d/dx; x, y da la parcial mixta.",
             required=False, default="x"),
           P("order", "integer", "Order", "Orden", "How many times to differentiate with respect to each variable (1 to 10). Example: 2 for the second derivative.",
             "Cuántas veces derivar respecto de cada variable (1 a 10). Ejemplo: 2 para la segunda derivada.", required=False, default=1, min=1, max=10),
           P("simplify", "bool", "Simplify result", "Simplificar resultado", "Tick to simplify the derivative.", "Marca para simplificar la derivada.",
             required=False, default=True),
           P("at", "text", "Evaluate at", "Evaluar en", "Optional point as name=value pairs. Example: x=2, y=pi/4.",
             "Punto opcional como pares nombre=valor. Ejemplo: x=2, y=pi/4.", required=False)),
          _diff, {"expr": "x^3", "variables": "x", "order": 1, "at": "x=2"}),
    _tool("integrate", "Integrate", "Integrar", "Indefinite or definite integral (limits may be oo).",
          "Integral indefinida o definida (los límites pueden ser oo).",
          (_p_expr("expr", "Integrand", "Integrando", "sin(x)"), _p_var(),
           P("lower", "expression", "Lower limit", "Límite inferior",
             "Leave both limits empty for an antiderivative. Accepts numbers and constants. Example: 0, -oo or pi/2.",
             "Deja ambos límites vacíos para obtener la primitiva. Acepta números y constantes. Ejemplo: 0, -oo o pi/2.", required=False),
           P("upper", "expression", "Upper limit", "Límite superior",
             "Upper bound of a definite integral. Example: pi, oo or 2*sqrt(2).", "Cota superior de una integral definida. Ejemplo: pi, oo o 2*sqrt(2).", required=False)),
          _integrate, {"expr": "sin(x)", "variable": "x", "lower": "0", "upper": "pi"}),
    _tool("limit", "Limit", "Límite", "Limit of a function at a point or at infinity.", "Límite de una función en un punto o en el infinito.",
          (_p_expr("expr", "Expression", "Expresión", "sin(x)/x"), _p_var(),
           P("point", "expression", "Approaches", "Tiende a", "Value the variable approaches. Example: 0, 1, pi/2, oo or -oo.",
             "Valor al que tiende la variable. Ejemplo: 0, 1, pi/2, oo o -oo.", required=False, default="0"),
           P("direction", "choice", "Direction", "Dirección", "both is the two-sided limit; plus approaches from above (x to a+); minus from below (x to a-). Example: 1/x at 0 differs by side.",
             "both es el límite bilateral; plus se acerca desde arriba (x a a+); minus desde abajo (x a a-). Ejemplo: 1/x en 0 difiere según el lado.",
             required=False, default="both",
             choices=opts(("both", "Both sides", "Ambos lados"), ("plus", "From above (+)", "Por arriba (+)"), ("minus", "From below (-)", "Por abajo (-)")))),
          _limit, {"expr": "sin(x)/x", "variable": "x", "point": "0"}),
    _tool("series", "Series expansion", "Desarrollo en serie", "Taylor or Laurent series of a given order around a point.",
          "Serie de Taylor o de Laurent de un orden dado alrededor de un punto.",
          (_p_expr("expr", "Expression", "Expresión", "exp(x)"), _p_var(),
           P("point", "expression", "Around", "Alrededor de", "Expansion point. Example: 0 for a Maclaurin series, 1, or oo.",
             "Punto de expansión. Ejemplo: 0 para una serie de Maclaurin, 1 u oo.", required=False, default="0"),
           P("order", "integer", "Order n", "Orden n", "The series is kept up to (not including) the power n, followed by O(...). Example: 6 keeps terms up to x^5.",
             "La serie llega hasta la potencia n (sin incluirla) y termina con O(...). Ejemplo: 6 conserva términos hasta x^5.", required=False, default=6, min=1, max=50),
           P("direction", "choice", "Side", "Lado", "Side from which to expand (matters at singular points). Example: plus for x slightly above the point.",
             "Lado desde el que expandir (importa en puntos singulares). Ejemplo: plus para x un poco mayor que el punto.", required=False, default="plus",
             choices=opts(("plus", "Above (+)", "Por arriba (+)"), ("minus", "Below (-)", "Por abajo (-)")))),
          _series, {"expr": "sin(x)", "variable": "x", "point": "0", "order": 6}),
    _tool("solve", "Solve equations", "Resolver ecuaciones", "Solve an equation, a system or an inequality, with exact and numeric solutions.",
          "Resuelve una ecuación, un sistema o una desigualdad, con soluciones exactas y numéricas.",
          (P("equations", "textarea", "Equation(s)", "Ecuación(es)",
             "One equation per line (or separated by ;). Use =, or just an expression equal to 0. Example: x^2 - 4 = 0. A system: x + y = 3 and x - y = 1.",
             "Una ecuación por línea (o separadas por ;). Usa =, o una expresión igual a 0. Ejemplo: x^2 - 4 = 0. Un sistema: x + y = 3 y x - y = 1."),
           P("variables", "text", "Solve for", "Resolver para", "Unknowns separated by commas. Leave empty to use every symbol. Example: x, y.",
             "Incógnitas separadas por comas. Déjalo vacío para usar todos los símbolos. Ejemplo: x, y.", required=False),
           P("domain", "choice", "Domain", "Dominio", "real keeps only real solutions; complex also returns complex roots (x^2 + 1 = 0 has none in the reals).",
             "real conserva solo soluciones reales; complex devuelve también raíces complejas (x^2 + 1 = 0 no tiene reales).", required=False, default="real",
             choices=opts(("real", "Real", "Real"), ("complex", "Complex", "Compleja")))),
          _solve, {"equations": "x^2 - 4 = 0", "variables": "x", "domain": "real"}),
    _tool("ode", "Differential equation (exact)", "Ecuación diferencial (exacta)",
          "Closed-form solution of an ODE or ODE system, with optional initial conditions.",
          "Solución en forma cerrada de una EDO o de un sistema, con condiciones iniciales opcionales.",
          (P("equation", "textarea", "Equation(s)", "Ecuación(es)",
             "Use y' for dy/dx, y'' for the second derivative, or diff(y, x, 2). One line per unknown function. Example: y'' + y = 0.",
             "Usa y' para dy/dx, y'' para la segunda derivada, o diff(y, x, 2). Una línea por función incógnita. Ejemplo: y'' + y = 0."),
           P("functions", "text", "Unknown function(s)", "Función(es) incógnita", "Names of the unknown functions, comma separated. Example: y, or x, y for a system in t.",
             "Nombres de las funciones incógnitas, separados por comas. Ejemplo: y, o x, y para un sistema en t.", required=False, default="y"),
           _p_var("variable", "x", "Independent variable", "Variable independiente"),
           P("conditions", "textarea", "Initial conditions", "Condiciones iniciales",
             "One per line. Example: y(0) = 1 and y'(0) = 0. Leave empty for the general solution with constants C1, C2.",
             "Una por línea. Ejemplo: y(0) = 1 y y'(0) = 0. Déjalo vacío para la solución general con constantes C1, C2.", required=False),
           P("x_range", "text", "Plot range", "Rango del gráfico", "Two numbers 'start, end' for the plot of the particular solution. Example: 0, 10.",
             "Dos números 'inicio, fin' para graficar la solución particular. Ejemplo: 0, 10.", required=False, default="0, 10")),
          _ode, {"equation": "y'' + y = 0", "functions": "y", "variable": "x", "conditions": "y(0) = 1\ny'(0) = 0", "x_range": "0, 10"}),
    _tool("matrix", "Matrix operations", "Operaciones con matrices", "Determinant, inverse, rank, eigenvalues, null space, products and linear systems.",
          "Determinante, inversa, rango, valores propios, espacio nulo, productos y sistemas lineales.",
          (P("matrix", "textarea", "Matrix A", "Matriz A", "Rows in brackets. Example: [[2, 1], [1, 3]]. Entries may be symbols: [[a, b], [c, d]].",
             "Filas entre corchetes. Ejemplo: [[2, 1], [1, 3]]. Las entradas pueden ser símbolos: [[a, b], [c, d]]."),
           P("operation", "choice", "Operation", "Operación", "What to compute with A. multiply needs B; solve needs the vector b of A x = b.",
             "Qué calcular con A. multiply necesita B; solve necesita el vector b de A x = b.", required=False, default="det",
             choices=opts(("det", "Determinant", "Determinante"), ("inverse", "Inverse", "Inversa"), ("rank", "Rank", "Rango"), ("trace", "Trace", "Traza"),
                          ("transpose", "Transpose", "Transpuesta"), ("rref", "Row echelon (RREF)", "Forma escalonada (RREF)"),
                          ("charpoly", "Characteristic polynomial", "Polinomio característico"), ("eigenvalues", "Eigenvalues", "Valores propios"),
                          ("eigenvectors", "Eigenvectors", "Vectores propios"), ("nullspace", "Null space", "Espacio nulo"),
                          ("multiply", "Multiply A B", "Multiplicar A B"), ("solve", "Solve A x = b", "Resolver A x = b"))),
           P("matrix2", "textarea", "Matrix B", "Matriz B", "Only for multiply. Example: [[1, 0], [2, 1]].", "Solo para multiply. Ejemplo: [[1, 0], [2, 1]].", required=False),
           P("vector", "text", "Vector b", "Vector b", "Only for solve: the right-hand side. Example: [3, 5].", "Solo para solve: el lado derecho. Ejemplo: [3, 5].", required=False)),
          _matrix, {"matrix": "[[2, 1], [1, 3]]", "operation": "eigenvalues"}),
    _tool("evaluate", "Evaluate", "Evaluar", "Substitute values and get the exact and the numeric result to N digits.",
          "Sustituye valores y obtiene el resultado exacto y el numérico con N cifras.",
          (_p_expr("expr", "Expression", "Expresión", "sqrt(x^2 + y^2)"),
           P("values", "text", "Values", "Valores", "Name=value pairs separated by commas. Example: x=3, y=4. Constants like pi are accepted: x=pi/4.",
             "Pares nombre=valor separados por comas. Ejemplo: x=3, y=4. Se aceptan constantes como pi: x=pi/4.", required=False),
           _p_digits(),
           P("mode", "choice", "Show", "Mostrar", "exact keeps fractions and roots (sqrt(2)); numeric gives decimals; both shows both.",
             "exact conserva fracciones y raíces (sqrt(2)); numeric da decimales; both muestra ambos.", required=False, default="both",
             choices=opts(("both", "Both", "Ambos"), ("exact", "Exact", "Exacto"), ("numeric", "Numeric", "Numérico")))),
          _evaluate, {"expr": "sqrt(x^2 + y^2)", "values": "x=3, y=4", "digits": 20}),
    _tool("latex", "Typeset a formula", "Componer una fórmula", "Turn a typed formula into LaTeX and MathML.",
          "Convierte una fórmula escrita en LaTeX y MathML.",
          (P("formula", "expression", "Formula", "Fórmula", "Type it in plain text; = is allowed. Example: x^2/2 + sqrt(a+b) = exp(-t).",
             "Escríbela en texto plano; se admite =. Ejemplo: x^2/2 + sqrt(a+b) = exp(-t)."),
           P("evaluate", "bool", "Simplify as read", "Simplificar al leer", "Off keeps the formula as typed; on lets it combine like terms (x + x becomes 2x).",
             "Apagado conserva la fórmula como la escribiste; encendido combina términos semejantes (x + x pasa a 2x).", required=False, default=False)),
          _latex, {"formula": "x^2/2 + sqrt(a + b) = exp(-t)", "evaluate": False}),
    _tool("plot_function", "Plot a function", "Graficar una función", "Sample one or more functions on a grid, masking singularities.",
          "Muestrea una o más funciones en una malla, enmascarando singularidades.",
          (P("expr", "textarea", "Function(s)", "Función(es)", "One formula per line (up to 6), optionally y = formula. Example: sin(x)/x.",
             "Una fórmula por línea (hasta 6), opcionalmente y = fórmula. Ejemplo: sin(x)/x."),
           _p_var(),
           P("x_min", "expression", "x from", "x desde", "Left end of the range; constants allowed. Example: -2*pi.", "Extremo izquierdo del rango; admite constantes. Ejemplo: -2*pi.", required=False, default="-5"),
           P("x_max", "expression", "x to", "x hasta", "Right end of the range. Example: 2*pi.", "Extremo derecho del rango. Ejemplo: 2*pi.", required=False, default="5"),
           P("points", "integer", "Points", "Puntos", "Number of sample points (10 to 2000). Example: 500.", "Cantidad de puntos de muestreo (10 a 2000). Ejemplo: 500.",
             required=False, default=400, min=10, max=MAX_PLOT_POINTS),
           P("parameters", "text", "Parameters", "Parámetros", "Fixed values for other symbols as name=value. Example: a=2, b=0.5.",
             "Valores fijos para otros símbolos como nombre=valor. Ejemplo: a=2, b=0.5.", required=False)),
          _plot_function, {"expr": "sin(x)/x", "variable": "x", "x_min": "-10", "x_max": "10", "points": 400}),
]
