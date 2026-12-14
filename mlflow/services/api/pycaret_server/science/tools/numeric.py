"""Numerical solver tools (``numeric.*``): SciPy on formulas read by ``science.expr``.

Heavy libraries are imported inside the functions. Every loop is bounded (grid caps, step caps and
a counted budget of function evaluations); a non-converged solve returns its best result with a
warning, a hard failure raises ``science_numeric_failure``.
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
from pycaret_server.science.tools import _numeric_common as C
from pycaret_server.science.tools import _numeric_pde as PDE

MAX_STATES = 12
MAX_POINTS = 1000
DEPS = ("numpy", "scipy", "sympy")


def _sample(n: int, k: int) -> list[int]:
    """At most ``k`` evenly spread indices of ``range(n)``."""
    if n <= k:
        return list(range(n))
    return sorted({int(round(i * (n - 1) / (k - 1))) for i in range(k)})


# ------------------------------------------------------------------ ode_ivp
def _ode_ivp(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    from scipy.integrate import solve_ivp

    tn = (pr.text(p, "time_var", "t", max_len=40) or "t").strip()
    E.symbol(tn)
    states = C.names(p, "states", cap=MAX_STATES)
    consts = C.kv_floats(pr.text(p, "parameters", None, max_len=800))
    allnames = [tn, *states, *consts]
    if len(set(allnames)) != len(allnames):
        raise bad_input("The time variable, states and parameters need different names.", "La variable de tiempo, los estados y los parámetros necesitan nombres distintos.")
    lines = C.split_top(pr.text(p, "equations", required=True, max_len=3000), ";\n", MAX_STATES)
    rhs_txt = C.ordered_rhs(lines, states)
    fns = [C.compile_expr(t, allnames) for t in rhs_txt]
    y0 = pr.numbers(p, "initial", required=True)
    if len(y0) != len(states):
        raise bad_input(f"Give {len(states)} initial value(s), one per state.", f"Da {len(states)} valor(es) inicial(es), uno por estado.")
    t0 = C.num_param(p, "t_start", 0.0)
    t1 = C.num_param(p, "t_end", required=True)
    assert t0 is not None and t1 is not None
    if t1 == t0:
        raise bad_input("The end time must differ from the start time.", "El tiempo final debe ser distinto del inicial.")
    method = pr.choice(p, "method", ["RK45", "RK23", "DOP853", "Radau", "BDF", "LSODA"], "RK45")
    rtol = pr.number(p, "rtol", 1e-6, lo=1e-13, hi=1e-1)
    atol = pr.number(p, "atol", 1e-9, lo=1e-14, hi=1.0)
    npts = pr.integer(p, "points", 200, lo=2, hi=MAX_POINTS)
    assert npts is not None
    span = abs(t1 - t0)
    max_step = C.num_param(p, "max_step", span / 20, lo=span * 1e-9, hi=span)
    pv = list(consts.values())
    budget = C.Budget()

    def rhs(t: float, y: Any) -> Any:
        budget.tick()
        return np.array([C.scalar(f(t, *y, *pv)) for f in fns])

    events = None
    ev_txt = pr.text(p, "event", None, max_len=400)
    if ev_txt:
        ef = C.compile_expr(ev_txt, allnames)

        def event(t: float, y: Any) -> float:
            return C.scalar(ef(t, *y, *pv))

        event.terminal = True  # type: ignore[attr-defined]
        event.direction = 0  # type: ignore[attr-defined]
        events = event
    t_eval = np.linspace(t0, t1, npts)
    with np.errstate(all="ignore"):
        sol = solve_ivp(rhs, (t0, t1), y0, method=method, t_eval=t_eval, rtol=rtol, atol=atol, max_step=max_step, events=events)
    if sol.t.size < 2 or not np.all(np.isfinite(sol.y)):
        raise numeric_failure(f"The integration failed: {sol.message}", f"La integración falló: {sol.message}", message=str(sol.message))
    warnings: list[Any] = []
    if not sol.success:
        warnings.append(L(f"The solver stopped early ({sol.message}); the result is the part computed so far. Try a stiff method (Radau, BDF) or looser tolerances.",
                          f"El solver se detuvo antes ({sol.message}); el resultado es lo calculado hasta ahí. Prueba un método rígido (Radau, BDF) o tolerancias más laxas."))
    ts = sol.t
    blocks: list[dict[str, Any]] = [R.plot(L("States over time", "Estados en el tiempo"),
                                           [R.series(s, ts.tolist(), sol.y[i].tolist()) for i, s in enumerate(states)], x_label=tn, y_label="")]
    if pr.boolean(p, "phase", False) and len(states) >= 2:
        blocks.append(R.plot(L("Phase plot", "Diagrama de fases"), [R.series(f"{states[1]} vs {states[0]}", sol.y[0].tolist(), sol.y[1].tolist())],
                             x_label=states[0], y_label=states[1]))
    idx = _sample(ts.size, 200)
    blocks.append(R.table(L("Solution", "Solución"), [tn, *states], [[float(ts[i]), *[float(sol.y[k, i]) for k in range(len(states))]] for i in idx]))
    items: list[Any] = [(L("Method", "Método"), method), (L("Function evaluations", "Evaluaciones de la función"), int(sol.nfev)), (L("Points", "Puntos"), int(ts.size)),
                        (L("Status", "Estado"), str(sol.message))]
    items += [(L(f"Final {s}", f"{s} final"), float(sol.y[i, -1])) for i, s in enumerate(states)]
    metrics: dict[str, Any] = {f"final_{s}": float(sol.y[i, -1]) for i, s in enumerate(states)}
    metrics["nfev"] = float(sol.nfev)
    if events is not None:
        te = sol.t_events[0] if sol.t_events else []
        if len(te):
            items.append((L("Event time", "Tiempo del evento"), float(te[0])))
            metrics["event_time"] = float(te[0])
        else:
            items.append((L("Event time", "Tiempo del evento"), L("did not happen", "no ocurrió")))
    blocks.append(R.scalars(L("Summary", "Resumen"), items))
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ ode_bvp
def _ode_bvp(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    from scipy.integrate import solve_bvp

    xn = (pr.text(p, "variable", "x", max_len=40) or "x").strip()
    E.symbol(xn)
    states = C.names(p, "states", cap=MAX_STATES)
    consts = C.kv_floats(pr.text(p, "parameters", None, max_len=800))
    allnames = [xn, *states, *consts]
    if len(set(allnames)) != len(allnames):
        raise bad_input("The variable, states and parameters need different names.", "La variable, los estados y los parámetros necesitan nombres distintos.")
    rhs_txt = C.ordered_rhs(C.split_top(pr.text(p, "equations", required=True, max_len=3000), ";\n", MAX_STATES), states)
    fns = [C.compile_expr(t, allnames) for t in rhs_txt]
    bc_names = [f"{s}_a" for s in states] + [f"{s}_b" for s in states]
    bc_lines = C.split_top(pr.text(p, "boundary", required=True, max_len=1500), ";\n", MAX_STATES * 2)
    if len(bc_lines) != len(states):
        raise bad_input(f"A first-order system with {len(states)} state(s) needs {len(states)} boundary condition(s); got {len(bc_lines)}.",
                        f"Un sistema de primer orden con {len(states)} estado(s) necesita {len(states)} condición(es) de borde; se dieron {len(bc_lines)}.")
    bc_fns = [C.compile_expr(t, [*bc_names, *consts], relation=True) for t in bc_lines]
    pv = list(consts.values())
    a = C.num_param(p, "x_start", 0.0)
    b = C.num_param(p, "x_end", required=True)
    assert a is not None and b is not None
    if b <= a:
        raise bad_input("x_end must be greater than x_start.", "x_end debe ser mayor que x_start.")
    nodes = pr.integer(p, "nodes", 50, lo=5, hi=2000)
    tol = pr.number(p, "tol", 1e-6, lo=1e-12, hi=1e-1)
    max_nodes = pr.integer(p, "max_nodes", 5000, lo=100, hi=20000)
    assert nodes is not None
    guess = pr.numbers(p, "guess")
    if guess and len(guess) not in (1, len(states)):
        raise bad_input("The guess needs one value per state (or a single value).", "La estimación necesita un valor por estado (o uno solo).")
    g = np.array(guess * len(states) if len(guess) == 1 else guess or [0.0] * len(states), float)
    budget = C.Budget()
    mesh = np.linspace(a, b, nodes)

    def fun(x: Any, y: Any) -> Any:
        budget.tick(int(x.size))
        with np.errstate(all="ignore"):
            return np.vstack([C.vector(f(x, *y, *pv), x) for f in fns])

    def bc(ya: Any, yb: Any) -> Any:
        return np.array([C.scalar(f(*ya, *yb, *pv)) for f in bc_fns])

    y0 = np.tile(g[:, None], (1, nodes))
    sol = solve_bvp(fun, bc, mesh, y0, tol=tol, max_nodes=max_nodes)
    if not np.all(np.isfinite(sol.y)):
        raise numeric_failure(f"The boundary value problem failed: {sol.message}", f"El problema de valores de borde falló: {sol.message}")
    warnings: list[Any] = []
    if not sol.success:
        warnings.append(L(f"The solver did not converge ({sol.message}); showing the best iterate. Try a better guess or more nodes.",
                          f"El solver no convergió ({sol.message}); se muestra la mejor iteración. Prueba una mejor estimación o más nodos."))
    xs = np.linspace(a, b, 400)
    ys = sol.sol(xs)
    blocks = [R.plot(L("Solution", "Solución"), [R.series(s, xs.tolist(), ys[i].tolist()) for i, s in enumerate(states)], x_label=xn, y_label=""),
              R.table(L("Solution", "Solución"), [xn, *states], [[float(xs[i]), *[float(ys[k, i]) for k in range(len(states))]] for i in _sample(400, 100)]),
              R.scalars(L("Summary", "Resumen"), [(L("Converged", "Convergió"), L("yes", "sí") if sol.success else L("no", "no")), (L("Mesh nodes", "Nodos de la malla"), int(sol.x.size)),
                                                 (L("Max residual", "Residuo máximo"), float(np.max(sol.rms_residuals))), (L("Status", "Estado"), str(sol.message))])]
    metrics: dict[str, Any] = {"converged": 1.0 if sol.success else 0.0, "nodes": float(sol.x.size), "max_residual": float(np.max(sol.rms_residuals))}
    for i, s in enumerate(states):
        metrics[f"{s}_at_start"], metrics[f"{s}_at_end"] = float(ys[i, 0]), float(ys[i, -1])
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ optimize
class _Stop(Exception):  # noqa: N818
    pass


def _bounds_from_text(txt: str | None, names: list[str]) -> tuple[Any, Any]:
    np = C.np()
    lo, hi = np.full(len(names), -np.inf), np.full(len(names), np.inf)
    for ln in C.split_top(txt, ";\n", 40):
        if ":" not in ln:
            raise bad_input(f"Write bounds as name: low, high (got {ln!r}).", f"Escribe los límites como nombre: bajo, alto (se leyó {ln!r}).")
        k, v = ln.split(":", 1)
        k = k.strip()
        if k not in names:
            raise bad_input(f"{k!r} is not one of the variables.", f"{k!r} no es una de las variables.", name=k)
        parts = [t.strip() for t in v.split(",")]
        if len(parts) != 2:
            raise bad_input(f"Bounds need two values 'low, high' (got {v!r}).", f"Los límites necesitan dos valores 'bajo, alto' (se leyó {v!r}).")
        i = names.index(k)
        if parts[0]:
            lo[i] = C.const_value(parts[0], k, allow_inf=True)
        if parts[1]:
            hi[i] = C.const_value(parts[1], k, allow_inf=True)
        if lo[i] > hi[i]:
            raise bad_input(f"The bounds of {k} are reversed.", f"Los límites de {k} están invertidos.")
    return lo, hi


def _optimize(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    s = C.sp()
    from scipy import optimize as so

    names = C.names(p, "variables", cap=20)
    fexpr, f = C.compile_with_expr(pr.text(p, "objective", required=True, max_len=2000) or "0", names)
    sense = pr.choice(p, "sense", ["minimize", "maximize"], "minimize")
    sgn = -1.0 if sense == "maximize" else 1.0
    start = pr.numbers(p, "start")
    n = len(names)
    if start and len(start) != n:
        raise bad_input(f"Give {n} starting value(s), one per variable.", f"Da {n} valor(es) de partida, uno por variable.")
    x0 = np.array(start or [0.0] * n, float)
    lo, hi = _bounds_from_text(pr.text(p, "bounds", None, max_len=800), names)
    has_bounds = bool(np.any(np.isfinite(lo)) or np.any(np.isfinite(hi)))
    cons = []
    for ln in C.split_top(pr.text(p, "constraints", None, max_len=1500), ";\n", 20):
        r = E.parse_relation(ln, symbols={q: s.Symbol(q) for q in names})
        if isinstance(r, (s.Lt, s.Le)):
            g, kind = r.rhs - r.lhs, "ineq"
        elif isinstance(r, (s.Gt, s.Ge)):
            g, kind = r.lhs - r.rhs, "ineq"
        elif isinstance(r, s.Eq):
            g, kind = r.lhs - r.rhs, "eq"
        else:
            raise bad_input(f"{ln!r} is not a constraint; write it like x + y <= 1.", f"{ln!r} no es una restricción; escríbela como x + y <= 1.")
        gf = E.to_callable(g, names)
        cons.append({"type": kind, "fun": (lambda x, gf=gf: C.scalar(gf(*x)))})
    method = pr.choice(p, "method", ["auto", "L-BFGS-B", "SLSQP", "Nelder-Mead", "differential_evolution"], "auto")
    warnings: list[Any] = []
    if method == "auto":
        method = "SLSQP" if cons else "L-BFGS-B"
    if cons and method in ("L-BFGS-B", "Nelder-Mead"):
        warnings.append(L(f"{method} does not handle constraints; SLSQP was used instead.", f"{method} no admite restricciones; se usó SLSQP."))
        method = "SLSQP"
    if method == "differential_evolution":
        if cons:
            raise unsupported("differential_evolution does not support constraints here; use SLSQP.", "differential_evolution no admite restricciones aquí; usa SLSQP.")
        if not (np.all(np.isfinite(lo)) and np.all(np.isfinite(hi))):
            raise bad_input("differential_evolution needs finite bounds for every variable.", "differential_evolution necesita límites finitos para cada variable.")
    maxiter = pr.integer(p, "max_iter", 500, lo=1, hi=5000)
    tol = pr.number(p, "tol", 1e-10, lo=1e-14, hi=1e-1)
    assert maxiter is not None
    budget = C.Budget(200_000)
    best: dict[str, Any] = {"x": x0.copy(), "f": math.inf}

    def obj(x: Any) -> float:
        try:
            budget.tick()
        except ToolError:
            raise _Stop from None
        with np.errstate(all="ignore"):
            v = sgn * C.scalar(f(*x))
        if math.isfinite(v) and v < best["f"]:
            best["x"], best["f"] = np.array(x, float), v
        return v if math.isfinite(v) else 1e300

    grad = None
    gfns: list[Any] = []
    if method in ("L-BFGS-B", "SLSQP"):
        try:
            gfns = [E.to_callable(s.diff(fexpr, s.Symbol(q)), names) for q in names]

            def grad(x: Any) -> Any:  # noqa: F811
                with np.errstate(all="ignore"):
                    g = sgn * np.array([C.scalar(gf(*x)) for gf in gfns])
                return np.where(np.isfinite(g), g, 0.0)
        except Exception:  # noqa: BLE001 - fall back to finite differences
            grad, gfns = None, []
    bnds = [(None if not math.isfinite(a) else a, None if not math.isfinite(b) else b) for a, b in zip(lo, hi, strict=True)]
    res = None
    try:
        if method == "differential_evolution":
            res = so.differential_evolution(obj, bnds, seed=0, maxiter=min(maxiter, 1000), tol=tol, polish=True, popsize=15)
        elif method == "Nelder-Mead":
            res = so.minimize(obj, x0, method="Nelder-Mead", bounds=bnds if has_bounds else None, tol=tol, options={"maxiter": maxiter * n * 20, "maxfev": 100_000})
        elif method == "SLSQP":
            res = so.minimize(obj, x0, jac=grad, method="SLSQP", bounds=bnds if has_bounds else None, constraints=cons, tol=tol, options={"maxiter": maxiter})
        else:
            res = so.minimize(obj, x0, jac=grad, method="L-BFGS-B", bounds=bnds if has_bounds else None, tol=tol, options={"maxiter": maxiter})
    except _Stop:
        warnings.append(L("The evaluation budget ran out; showing the best point found.", "Se agotó el presupuesto de evaluaciones; se muestra el mejor punto hallado."))
    if res is not None:
        xopt = np.asarray(res.x, float)
        fval = sgn * float(res.fun)
        if best["f"] < float(res.fun) - 1e-15 * max(1.0, abs(float(res.fun))):  # the solver ended on a worse point
            xopt, fval = best["x"], sgn * best["f"]
        success, msg, nit = bool(res.success), str(res.message), int(getattr(res, "nit", 0) or 0)
        nfev = int(getattr(res, "nfev", budget.n))
    else:
        xopt, fval, success, msg, nit, nfev = best["x"], sgn * best["f"], False, "budget exhausted", 0, budget.n
    if not np.all(np.isfinite(xopt)) or not math.isfinite(fval):
        raise numeric_failure("The optimization produced a non-finite result.", "La optimización produjo un resultado no finito.")
    if not success:
        warnings.append(L(f"The solver reports it did not fully converge: {msg}.", f"El solver indica que no convergió del todo: {msg}."))
    if gfns:
        gn = float(np.linalg.norm([C.scalar(gf(*xopt)) for gf in gfns]))
    else:
        eps = np.sqrt(np.finfo(float).eps)
        gn = float(np.linalg.norm(so.approx_fprime(xopt, lambda z: C.scalar(f(*z)), eps)))
    viol = 0.0
    for c in cons:
        v = c["fun"](xopt)
        viol = max(viol, -v if c["type"] == "ineq" else abs(v))
    blocks: list[dict[str, Any]] = [
        R.table(L("Optimum", "Óptimo"), [L("Variable", "Variable"), L("Value", "Valor"), L("Start", "Partida")],
                [[names[i], float(xopt[i]), float(x0[i])] for i in range(n)]),
        R.scalars(L("Result", "Resultado"), [(L("Objective value", "Valor del objetivo"), fval), (L("Iterations", "Iteraciones"), nit), (L("Evaluations", "Evaluaciones"), nfev),
                                             (L("Gradient norm", "Norma del gradiente"), gn), (L("Converged", "Convergió"), L("yes", "sí") if success else L("no", "no")),
                                             (L("Constraint violation", "Violación de restricciones"), viol), (L("Method", "Método"), method)]),
    ]
    if n in (1, 2):
        span = np.maximum(1.0, 2.0 * np.maximum(np.abs(x0 - xopt), 0.5 * np.abs(xopt)))
        a = np.where(np.isfinite(lo), lo, xopt - span)
        b = np.where(np.isfinite(hi), hi, xopt + span)
        if n == 1:
            xs = np.linspace(a[0], b[0], 300)
            with np.errstate(all="ignore"):
                ys = C.vector(f(xs), xs)
            blocks.append(R.plot(L("Objective", "Objetivo"), [R.series("f", xs.tolist(), ys.tolist()), R.series(L("optimum", "óptimo"), [float(xopt[0])], [fval], kind="scatter")],
                                 x_label=names[0], y_label="f"))
        else:
            gx, gy = np.linspace(a[0], b[0], 60), np.linspace(a[1], b[1], 60)
            X, Y = np.meshgrid(gx, gy)
            with np.errstate(all="ignore"):
                Z = C.vector(f(X, Y), X)
            Z = np.where(np.isfinite(Z), Z, np.nan)
            title = L("Objective (contour)", "Objetivo (contornos)")
            if np.nanmax(Z) - np.nanmin(Z) > 1e3:
                Z = np.log10(1 + Z - np.nanmin(Z))
                title = L("log10(1 + f - f_min) (contour)", "log10(1 + f - f_min) (contornos)")
            blocks.append(R.heatmap(title, Z.tolist(), gx.tolist(), gy.tolist(), x_label=names[0], y_label=names[1]))
            blocks.append(R.plot(L("Optimum location", "Ubicación del óptimo"), [R.series(L("start", "partida"), [float(x0[0])], [float(x0[1])], kind="scatter"),
                                                                                 R.series(L("optimum", "óptimo"), [float(xopt[0])], [float(xopt[1])], kind="scatter")],
                                 x_label=names[0], y_label=names[1]))
    metrics = {"objective": fval, "iterations": float(nit), "evaluations": float(nfev), "gradient_norm": gn, "converged": 1.0 if success else 0.0}
    metrics.update({f"x_{names[i]}": float(xopt[i]) for i in range(n)})
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ linprog
def _matrix(p: dict[str, Any], name: str, ncols: int | None) -> Any:
    np = C.np()
    v = p.get(name)
    if v is None or (isinstance(v, str) and not v.strip()) or v == []:
        return None
    if isinstance(v, str):
        m = E.parse(v, exact=True)
        rows = m.tolist() if getattr(m, "is_Matrix", False) else [m] if not isinstance(m, list) else [m]
    else:
        rows = v if v and isinstance(v[0], (list, tuple)) else [v]
    try:
        a = np.array([[float(C.sp().N(x)) for x in r] for r in rows], float)
    except (TypeError, ValueError):
        raise bad_input(f"'{name}' must be a matrix of numbers like [[1, 2], [3, 4]].", f"'{name}' debe ser una matriz de números como [[1, 2], [3, 4]].", name=name) from None
    if ncols is not None and a.shape[1] != ncols:
        raise bad_input(f"'{name}' needs {ncols} columns (one per variable); it has {a.shape[1]}.", f"'{name}' necesita {ncols} columnas (una por variable); tiene {a.shape[1]}.", name=name)
    if a.shape[0] > 1000:
        raise ToolError("science_too_large", "At most 1000 constraints are allowed.", "Se permiten como máximo 1000 restricciones.", max=1000)
    return a


def _linprog(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    from scipy.optimize import linprog

    c = np.array(pr.numbers(p, "c", min_len=1, max_len=500, required=True), float)
    n = c.size
    sense = pr.choice(p, "sense", ["minimize", "maximize"], "minimize")
    sgn = -1.0 if sense == "maximize" else 1.0
    A_ub, A_eq = _matrix(p, "A_ub", n), _matrix(p, "A_eq", n)
    b_ub = np.array(pr.numbers(p, "b_ub"), float) if A_ub is not None else None
    b_eq = np.array(pr.numbers(p, "b_eq"), float) if A_eq is not None else None
    if A_ub is not None and (b_ub is None or b_ub.size != A_ub.shape[0]):
        raise bad_input("b_ub needs one value per row of A_ub.", "b_ub necesita un valor por fila de A_ub.")
    if A_eq is not None and (b_eq is None or b_eq.size != A_eq.shape[0]):
        raise bad_input("b_eq needs one value per row of A_eq.", "b_eq necesita un valor por fila de A_eq.")
    if A_ub is None and A_eq is None:
        raise bad_input("Give at least one constraint (A_ub/b_ub or A_eq/b_eq).", "Da al menos una restricción (A_ub/b_ub o A_eq/b_eq).")
    pairs = C.split_top(pr.text(p, "bounds", "0, oo", max_len=800) or "0, oo", ";\n", 500)
    bl: list[tuple[float | None, float | None]] = []
    for t in pairs:
        parts = [q.strip() for q in t.split(",")]
        if len(parts) != 2:
            raise bad_input(f"Bounds are 'low, high' pairs separated by ; (got {t!r}).", f"Los límites son pares 'bajo, alto' separados por ; (se leyó {t!r}).")
        lo_ = C.const_value(parts[0], "bounds", allow_inf=True) if parts[0] else -math.inf
        hi_ = C.const_value(parts[1], "bounds", allow_inf=True) if parts[1] else math.inf
        bl.append((None if math.isinf(lo_) else lo_, None if math.isinf(hi_) else hi_))
    if len(bl) == 1:
        bl = bl * n
    if len(bl) != n:
        raise bad_input(f"Give one bounds pair for all variables or {n} pairs.", f"Da un par de límites para todas las variables o {n} pares.")
    vn = C.names(p, "names", None, cap=500, required=False) or [f"x{i + 1}" for i in range(n)]
    if len(vn) != n:
        raise bad_input(f"Give {n} variable names or leave empty.", f"Da {n} nombres de variable o déjalo vacío.")
    res = linprog(sgn * c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bl, method="highs")
    if res.status == 2:
        raise numeric_failure("The problem is infeasible: no point satisfies all the constraints.", "El problema es infactible: ningún punto cumple todas las restricciones.", status=2)
    if res.status == 3:
        raise numeric_failure("The problem is unbounded: the objective can improve without limit.", "El problema no está acotado: el objetivo puede mejorar sin límite.", status=3)
    if res.x is None:
        raise numeric_failure(f"The solver failed: {res.message}", f"El solver falló: {res.message}", status=int(res.status))
    warnings: list[Any] = []
    if res.status != 0:
        warnings.append(L(f"The solver stopped before proving optimality: {res.message}", f"El solver se detuvo antes de probar optimalidad: {res.message}"))
    obj = sgn * float(res.fun)
    red = np.asarray(res.lower.marginals) + np.asarray(res.upper.marginals)
    blocks: list[dict[str, Any]] = [R.table(L("Variables", "Variables"), [L("Variable", "Variable"), L("Value", "Valor"), L("Reduced cost", "Costo reducido")],
                                            [[vn[i], float(res.x[i]), float(sgn * red[i])] for i in range(n)])]
    rows: list[list[Any]] = []
    shadow_all: list[float] = []
    if A_ub is not None:
        for i in range(A_ub.shape[0]):
            lhs = float(A_ub[i] @ res.x)
            sp_ = float(sgn * res.ineqlin.marginals[i])
            shadow_all.append(sp_)
            rows.append([f"A_ub[{i + 1}]", "<=", lhs, float(b_ub[i]), float(res.slack[i]), sp_])
    if A_eq is not None:
        for i in range(A_eq.shape[0]):
            sp_ = float(sgn * res.eqlin.marginals[i])
            shadow_all.append(sp_)
            rows.append([f"A_eq[{i + 1}]", "=", float(A_eq[i] @ res.x), float(b_eq[i]), 0.0, sp_])
    blocks.append(R.table(L("Constraints and shadow prices", "Restricciones y precios sombra"),
                          [L("Constraint", "Restricción"), L("Type", "Tipo"), L("Value", "Valor"), L("Limit", "Límite"), L("Slack", "Holgura"), L("Shadow price", "Precio sombra")], rows,
                          note=L("Shadow price: change of the objective per unit increase of the limit.", "Precio sombra: cambio del objetivo por unidad que aumenta el límite.")))
    blocks.append(R.scalars(L("Result", "Resultado"), [(L("Objective", "Objetivo"), obj), (L("Status", "Estado"), str(res.message)), (L("Iterations", "Iteraciones"), int(res.nit))]))
    if shadow_all:
        blocks.append(R.plot(L("Shadow prices", "Precios sombra"), [R.series(L("shadow price", "precio sombra"), [r[0] for r in rows], shadow_all, kind="bar")], y_label=""))
    metrics = {"objective": obj, "iterations": float(res.nit), "active_constraints": float(sum(1 for r in rows if abs(r[4]) < 1e-9))}
    metrics.update({f"x_{vn[i]}": float(res.x[i]) for i in range(min(n, 50))})
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ root_find
def _root_find(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    from scipy import optimize as so

    s = C.sp()
    vs = C.names(p, "variables", "x", cap=10)
    lines = C.split_top(pr.text(p, "equations", required=True, max_len=2000), ";\n", 10)
    consts = C.kv_floats(pr.text(p, "parameters", None, max_len=600))
    args = [*vs, *consts]
    if len(set(args)) != len(args):
        raise bad_input("Variables and parameters need different names.", "Las variables y los parámetros necesitan nombres distintos.")
    pv = list(consts.values())
    exprs = []
    for ln in lines:
        r = E.parse_relation(ln, symbols={q: s.Symbol(q) for q in args})
        exprs.append(r.lhs - r.rhs if isinstance(r, s.Eq) else r)
    fns = [E.to_callable(e, args) for e in exprs]
    method = pr.choice(p, "method", ["auto", "brentq", "bisect", "newton", "fsolve", "hybr", "lm"], "auto")
    tol = pr.number(p, "tol", 1e-12, lo=1e-15, hi=1e-2)
    max_iter = pr.integer(p, "max_iter", 200, lo=5, hi=5000)
    start = pr.numbers(p, "start")
    budget = C.Budget(100_000)
    warnings: list[Any] = []
    scalar_case = len(vs) == 1 and len(fns) == 1
    if scalar_case:
        f0 = fns[0]

        def f(x: float) -> float:
            budget.tick()
            with np.errstate(all="ignore"):
                return C.scalar(f0(x, *pv))

        br = pr.numbers(p, "bracket")
        roots: list[tuple[float, bool, int]] = []
        if pr.boolean(p, "all_roots", False):
            if len(br) != 2:
                raise bad_input("Finding all roots needs a bracket 'a, b'.", "Hallar todas las raíces necesita un intervalo 'a, b'.")
            xs = np.linspace(br[0], br[1], 2001)
            with np.errstate(all="ignore"):
                ys = np.array([f(float(v)) for v in xs])
            for i in range(len(xs) - 1):
                if len(roots) >= 50:
                    warnings.append(L("Only the first 50 roots are listed.", "Solo se listan las primeras 50 raíces."))
                    break
                if ys[i] == 0.0:
                    roots.append((float(xs[i]), True, 0))
                elif np.isfinite(ys[i]) and np.isfinite(ys[i + 1]) and ys[i] * ys[i + 1] < 0:
                    r, info = so.brentq(f, xs[i], xs[i + 1], xtol=tol, maxiter=max_iter, full_output=True, disp=False)
                    roots.append((float(r), bool(info.converged), int(info.iterations)))
            if ys[-1] == 0.0:
                roots.append((float(xs[-1]), True, 0))
            if not roots:
                raise numeric_failure("No sign change was found in the interval.", "No se halló cambio de signo en el intervalo.")
        else:
            use = method
            if use in ("auto",):
                use = "brentq" if len(br) == 2 and f(br[0]) * f(br[1]) < 0 else "newton"
            if use in ("brentq", "bisect"):
                if len(br) != 2:
                    raise bad_input(f"{use} needs a bracket 'a, b' where the function changes sign.", f"{use} necesita un intervalo 'a, b' donde la función cambie de signo.")
                if not f(br[0]) * f(br[1]) < 0:
                    raise numeric_failure("The function does not change sign over the bracket: widen it or move it.", "La función no cambia de signo en el intervalo: ensánchalo o muévelo.")
                fn = so.brentq if use == "brentq" else so.bisect
                r, info = fn(f, br[0], br[1], xtol=tol, maxiter=max_iter, full_output=True, disp=False)
                roots.append((float(r), bool(info.converged), int(info.iterations)))
            elif use in ("newton", "fsolve", "hybr", "lm"):
                x0 = start[0] if start else (0.5 * (br[0] + br[1]) if len(br) == 2 else 1.0)
                fp = None
                try:
                    dfn = E.to_callable(s.diff(exprs[0], s.Symbol(vs[0])), args)
                    fp = lambda x: C.scalar(dfn(x, *pv))  # noqa: E731
                except Exception:  # noqa: BLE001
                    fp = None
                try:
                    r, info = so.newton(f, x0, fprime=fp, tol=tol, maxiter=max_iter, full_output=True, disp=False)
                except (RuntimeError, ValueError, ZeroDivisionError) as exc:
                    if isinstance(exc, ToolError):
                        raise
                    raise numeric_failure(f"Newton's method failed: {str(exc)[:120]}. Try a bracket with brentq.", f"El método de Newton falló: {str(exc)[:120]}. Prueba un intervalo con brentq.") from None
                roots.append((float(r), bool(info.converged), int(info.iterations)))
        table_rows = [[i + 1, r, f(r), "yes" if ok else "no"] for i, (r, ok, _) in enumerate(roots)]
        for r, ok, _ in roots:
            if not ok:
                warnings.append(L("A root did not converge within the iteration limit.", "Una raíz no convergió dentro del límite de iteraciones."))
                break
        blocks = [R.table(L("Roots", "Raíces"), ["#", vs[0], L("Residual", "Residuo"), L("Converged", "Convergió")], table_rows)]
        xs_plot = np.linspace(min(r for r, *_ in roots) - 1, max(r for r, *_ in roots) + 1, 200)
        if len(br) == 2:
            xs_plot = np.linspace(br[0], br[1], 200)
        with np.errstate(all="ignore"):
            blocks.append(R.plot(L("Function", "Función"), [R.series("f", xs_plot.tolist(), C.vector(f0(xs_plot, *pv), xs_plot).tolist()),
                                                           R.series(L("roots", "raíces"), [r for r, *_ in roots], [0.0] * len(roots), kind="scatter")], x_label=vs[0], y_label="f"))
        metrics: dict[str, Any] = {"root": roots[0][0], "n_roots": float(len(roots)), "residual": abs(f(roots[0][0])), "iterations": float(roots[0][2])}
        return R.finish(blocks, metrics, warnings)
    if len(fns) < len(vs) and method != "lm":
        raise bad_input("A system needs as many equations as unknowns.", "Un sistema necesita tantas ecuaciones como incógnitas.")
    x0 = np.array(start or [1.0] * len(vs), float)
    if x0.size != len(vs):
        raise bad_input(f"Give {len(vs)} starting value(s).", f"Da {len(vs)} valor(es) de partida.")

    def F(x: Any) -> Any:
        budget.tick()
        with np.errstate(all="ignore"):
            return np.array([C.scalar(fn(*x, *pv)) for fn in fns])

    if method in ("auto", "fsolve", "brentq", "bisect", "newton"):
        x, info, ier, msg = so.fsolve(F, x0, xtol=max(tol, 1e-14), maxfev=max_iter * 50, full_output=True)
        ok, nfev, msg = ier == 1, int(info["nfev"]), str(msg)
    else:
        rr = so.root(F, x0, method=method, tol=tol)
        x, ok, nfev, msg = rr.x, bool(rr.success), int(getattr(rr, "nfev", 0)), str(rr.message)
    resid = F(x)
    if not np.all(np.isfinite(x)):
        raise numeric_failure("The solver produced a non-finite result.", "El solver produjo un resultado no finito.")
    if not ok:
        warnings.append(L(f"Not converged: {msg} Showing the best point.", f"No convergió: {msg} Se muestra el mejor punto."))
    blocks = [R.table(L("Solution", "Solución"), [L("Variable", "Variable"), L("Value", "Valor")], [[vs[i], float(x[i])] for i in range(len(vs))]),
              R.table(L("Residuals", "Residuos"), ["#", L("Residual", "Residuo")], [[i + 1, float(r)] for i, r in enumerate(resid)]),
              R.scalars(L("Result", "Resultado"), [(L("Converged", "Convergió"), L("yes", "sí") if ok else L("no", "no")), (L("Function evaluations", "Evaluaciones"), nfev),
                                                   (L("Residual norm", "Norma del residuo"), float(np.linalg.norm(resid)))])]
    metrics = {f"x_{vs[i]}": float(x[i]) for i in range(len(vs))}
    metrics.update(residual=float(np.linalg.norm(resid)), converged=1.0 if ok else 0.0, nfev=float(nfev))
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ integrate_numeric
def _integrate_numeric(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    mode = pr.choice(p, "mode", ["formula", "table"], "formula")
    if mode == "table":
        from scipy.integrate import simpson

        x = np.array(pr.numbers(p, "x", min_len=3, required=True), float)
        y = np.array(pr.numbers(p, "y", min_len=3, required=True), float)
        if x.size != y.size:
            raise bad_input("x and y need the same number of values.", "x e y necesitan la misma cantidad de valores.")
        order = np.argsort(x)
        x, y = x[order], y[order]
        if np.any(np.diff(x) <= 0):
            raise bad_input("x values must be distinct.", "Los valores de x deben ser distintos.")
        trap = C.trapezoid(y, x)
        simp = float(simpson(y, x=x))
        blocks = [R.scalars(L("Integral of the data", "Integral de los datos"), [(L("Trapezoid", "Trapecio"), trap), (L("Simpson", "Simpson"), simp),
                                                                               (L("Difference", "Diferencia"), abs(trap - simp)), (L("Points", "Puntos"), int(x.size))]),
                  R.plot(L("Data", "Datos"), [R.series(L("data", "datos"), x.tolist(), y.tolist(), kind="scatter"), R.series(L("polyline", "poligonal"), x.tolist(), y.tolist())], x_label="x")]
        return R.finish(blocks, {"trapezoid": trap, "simpson": simp, "difference": abs(trap - simp)})
    from scipy.integrate import quad

    vn = (pr.text(p, "variable", "x", max_len=40) or "x").strip()
    E.symbol(vn)
    consts = C.kv_floats(pr.text(p, "parameters", None, max_len=600))
    if vn in consts:
        raise bad_input("The variable cannot also be a parameter.", "La variable no puede ser también un parámetro.")
    fn = C.compile_expr(pr.text(p, "expr", required=True, max_len=2000) or "0", [vn, *consts])
    pv = list(consts.values())
    a = C.num_param(p, "lower", required=True, allow_inf=True)
    b = C.num_param(p, "upper", required=True, allow_inf=True)
    assert a is not None and b is not None
    pts = pr.numbers(p, "breakpoints", max_len=50)
    limit = pr.integer(p, "limit", 100, lo=10, hi=1000)
    budget = C.Budget(200_000)

    def f(x: float) -> float:
        budget.tick()
        with np.errstate(all="ignore"):
            return C.scalar(fn(x, *pv))

    kw: dict[str, Any] = {"epsabs": pr.number(p, "epsabs", 1.49e-8, lo=1e-15), "epsrel": pr.number(p, "epsrel", 1.49e-8, lo=1e-15), "limit": limit}
    if pts and math.isfinite(a) and math.isfinite(b):
        kw["points"] = [q for q in pts if min(a, b) < q < max(a, b)] or None
    out = quad(f, a, b, full_output=1, **{k: v for k, v in kw.items() if v is not None})
    val, err, info = out[0], out[1], out[2]
    if not math.isfinite(val):
        raise numeric_failure("The integral is not finite (divergent or singular integrand).", "La integral no es finita (integrando divergente o singular).")
    warnings: list[Any] = []
    if len(out) > 3:
        warnings.append(L(f"quad warning: {out[3]}", f"aviso de quad: {out[3]}"))
    lo_p, hi_p = (a if math.isfinite(a) else (b - 10 if math.isfinite(b) else -10.0)), (b if math.isfinite(b) else (a + 10 if math.isfinite(a) else 10.0))
    xs = np.linspace(min(lo_p, hi_p), max(lo_p, hi_p), 300)
    with np.errstate(all="ignore"):
        ys = C.vector(fn(xs, *pv), xs)
    blocks = [R.scalars(L("Integral", "Integral"), [(L("Value", "Valor"), float(val)), (L("Error estimate", "Estimación del error"), float(err)), (L("Evaluations", "Evaluaciones"), int(info["neval"]))]),
              R.plot(L("Integrand", "Integrando"), [R.series("f", xs.tolist(), ys.tolist())], x_label=vn, y_label="f")]
    return R.finish(blocks, {"value": float(val), "error_estimate": float(err), "evaluations": float(info["neval"])}, warnings)


# ------------------------------------------------------------------ sensitivity
def _sensitivity(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    vals = C.kv_floats(pr.text(p, "values", required=True, max_len=800))
    if not vals:
        raise bad_input("Give the nominal values as name=value pairs.", "Da los valores nominales como pares nombre=valor.")
    names = list(vals)
    _, fn = C.compile_with_expr(pr.text(p, "expr", required=True, max_len=2000) or "0", names)
    chosen = C.names(p, "parameters", None, cap=40, required=False) or names
    for q in chosen:
        if q not in vals:
            raise bad_input(f"{q!r} has no nominal value.", f"{q!r} no tiene valor nominal.", name=q)
    rel = pr.number(p, "rel_step", 1e-4, lo=1e-8, hi=0.1)
    delta = pr.number(p, "delta_pct", 10.0, lo=0.01, hi=100.0)
    assert rel is not None and delta is not None

    def ev(v: dict[str, float]) -> float:
        with np.errstate(all="ignore"):
            r = C.scalar(fn(*[v[k] for k in names]))
        if not math.isfinite(r):
            raise numeric_failure("The expression is not finite at these values.", "La expresión no es finita con estos valores.")
        return r

    f0 = ev(vals)
    rows, snorm, lows, highs = [], [], [], []
    warnings: list[Any] = []
    for q in chosen:
        v0 = vals[q]
        h = rel * abs(v0) if v0 != 0 else rel
        up, dn = dict(vals), dict(vals)
        up[q], dn[q] = v0 + h, v0 - h
        d = (ev(up) - ev(dn)) / (2 * h)
        nrm = d * v0 / f0 if f0 != 0 else float("nan")
        lo_v, hi_v = dict(vals), dict(vals)
        lo_v[q], hi_v[q] = v0 * (1 - delta / 100), v0 * (1 + delta / 100)
        dl, dh = ev(lo_v) - f0, ev(hi_v) - f0
        rows.append([q, v0, d, nrm if math.isfinite(nrm) else None, dl, dh])
        snorm.append(nrm if math.isfinite(nrm) else 0.0)
        lows.append(dl)
        highs.append(dh)
    if f0 == 0:
        warnings.append(L("The output is 0 at the nominal point, so normalized sensitivities are undefined.", "La salida es 0 en el punto nominal, así que las sensibilidades normalizadas no están definidas."))
    order = sorted(range(len(rows)), key=lambda i: -abs(snorm[i]) if f0 != 0 else -max(abs(lows[i]), abs(highs[i])))
    rows = [rows[i] for i in order]
    names_o = [chosen[i] for i in order]
    blocks = [R.scalars(L("Nominal output", "Salida nominal"), [(L("f at nominal values", "f en los valores nominales"), f0)]),
              R.table(L("Local sensitivities", "Sensibilidades locales"),
                      [L("Parameter", "Parámetro"), L("Nominal", "Nominal"), L("df/dp", "df/dp"), L("Normalized (p/f)(df/dp)", "Normalizada (p/f)(df/dp)"),
                       L(f"Change at -{delta:g}%", f"Cambio a -{delta:g}%"), L(f"Change at +{delta:g}%", f"Cambio a +{delta:g}%")], rows),
              R.plot(L("Normalized sensitivity", "Sensibilidad normalizada"), [R.series(L("normalized", "normalizada"), names_o, [snorm[i] for i in order], kind="bar")], y_label=""),
              R.plot(L("Effect of varying each parameter", "Efecto de variar cada parámetro"),
                     [R.series(f"-{delta:g}%", names_o, [lows[i] for i in order], kind="bar"), R.series(f"+{delta:g}%", names_o, [highs[i] for i in order], kind="bar")], y_label="")]
    metrics: dict[str, Any] = {"output": f0}
    for r in rows:
        metrics[f"S_{r[0]}"] = r[3] if r[3] is not None else float("nan")
        metrics[f"d_{r[0]}"] = r[2]
    return R.finish(blocks, metrics, warnings)


# ------------------------------------------------------------------ interpolate
def _interpolate(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    from scipy import interpolate as si

    x = np.array(pr.numbers(p, "x", min_len=2, max_len=5000, required=True), float)
    y = np.array(pr.numbers(p, "y", min_len=2, max_len=5000, required=True), float)
    if x.size != y.size:
        raise bad_input("x and y need the same number of values.", "x e y necesitan la misma cantidad de valores.")
    order = np.argsort(x)
    x, y = x[order], y[order]
    if np.any(np.diff(x) <= 0):
        raise bad_input("x values must be distinct.", "Los valores de x deben ser distintos.")
    method = pr.choice(p, "method", ["linear", "cubic", "natural", "pchip", "akima"], "cubic")
    if method in ("cubic", "natural", "akima") and x.size < 3:
        raise bad_input(f"{method} needs at least 3 points.", f"{method} necesita al menos 3 puntos.")
    extrap = pr.boolean(p, "extrapolate", False)
    xq = np.array(pr.numbers(p, "xq", max_len=2000), float)
    if xq.size == 0:
        xq = np.linspace(x[0], x[-1], pr.integer(p, "points", 200, lo=2, hi=2000) or 200)
    elif not extrap and (xq.min() < x[0] or xq.max() > x[-1]):
        raise bad_input("Some query points are outside the data range (tick 'extrapolate' to allow it).", "Algunos puntos a evaluar están fuera del rango de datos (marca 'extrapolar' para permitirlo).")
    if method == "linear":
        fn: Any = si.interp1d(x, y, kind="linear", fill_value="extrapolate", assume_sorted=True)
    elif method == "cubic":
        fn = si.CubicSpline(x, y, bc_type="not-a-knot")
    elif method == "natural":
        fn = si.CubicSpline(x, y, bc_type="natural")
    elif method == "pchip":
        fn = si.PchipInterpolator(x, y)
    else:
        fn = si.Akima1DInterpolator(x, y)
    yq = np.asarray(fn(xq), float)
    integral = C.trapezoid(y, x) if method == "linear" else float(fn.integrate(x[0], x[-1]))
    resid = float(np.max(np.abs(np.asarray(fn(x), float) - y)))
    blocks = [R.plot(L("Interpolation", "Interpolación"), [R.series(L("data", "datos"), x.tolist(), y.tolist(), kind="scatter"), R.series(method, xq.tolist(), yq.tolist())], x_label="x", y_label="y"),
              R.table(L("Values", "Valores"), ["x", "y"], [[float(xq[i]), float(yq[i])] for i in _sample(xq.size, 200)]),
              R.scalars(L("Summary", "Resumen"), [(L("Data points", "Puntos de datos"), int(x.size)), (L("Integral over the data range", "Integral en el rango de datos"), integral),
                                                   (L("Max error at the data points", "Error máximo en los datos"), resid)])]
    warnings = [L("Values outside the data range are extrapolated and unreliable.", "Los valores fuera del rango de datos son extrapolados y poco fiables.")] if extrap and (xq.min() < x[0] or xq.max() > x[-1]) else []
    return R.finish(blocks, {"integral": integral, "max_data_error": resid}, warnings)


# ------------------------------------------------------------------ catalog
def _states_param() -> Any:
    return P("states", "text", "State variables", "Variables de estado", "Names of the unknowns, comma separated, in the order of the equations. Example: x, y.",
             "Nombres de las incógnitas, separados por comas, en el orden de las ecuaciones. Ejemplo: x, y.")


def _params_param() -> Any:
    return P("parameters", "text", "Parameters", "Parámetros", "Constants used in the formulas as name=value, comma separated. Example: k=0.5, a=2*pi.",
             "Constantes usadas en las fórmulas como nombre=valor, separadas por comas. Ejemplo: k=0.5, a=2*pi.", required=False)


TOOLS: list[Tool] = [
    Tool("numeric.ode_ivp", "numeric", L("ODE initial value problem", "EDO con valores iniciales"),
         L("Integrate a system of first-order ODEs with RK45, Radau, BDF or LSODA; plots, phase portrait, optional stop event.",
           "Integra un sistema de EDO de primer orden con RK45, Radau, BDF o LSODA; gráficos, plano de fases y evento de parada opcional."),
         (_states_param(),
          P("equations", "textarea", "Equations", "Ecuaciones", "One right-hand side per state, one per line, in the same order. You may write x' = ... Example for decay: -k*y. Lotka-Volterra: a*x - b*x*y and -c*y + d*x*y.",
            "Un lado derecho por estado, uno por línea, en el mismo orden. Puedes escribir x' = ... Ejemplo de decaimiento: -k*y. Lotka-Volterra: a*x - b*x*y y -c*y + d*x*y."),
          P("initial", "numbers", "Initial values", "Valores iniciales", "One number per state at the start time, in order. Example: 10, 5.", "Un número por estado en el tiempo inicial, en orden. Ejemplo: 10, 5."),
          _params_param(),
          P("time_var", "text", "Time variable", "Variable de tiempo", "Name of the independent variable used in the formulas. Example: t.", "Nombre de la variable independiente usada en las fórmulas. Ejemplo: t.",
            required=False, default="t"),
          P("t_start", "expression", "Start time", "Tiempo inicial", "Where the integration starts. Example: 0.", "Dónde empieza la integración. Ejemplo: 0.", required=False, default="0"),
          P("t_end", "expression", "End time", "Tiempo final", "Where it ends (constants like 2*pi allowed; smaller than the start integrates backwards). Example: 20.",
            "Dónde termina (admite constantes como 2*pi; menor que el inicio integra hacia atrás). Ejemplo: 20."),
          P("method", "choice", "Method", "Método", "RK45 and DOP853 suit smooth problems; Radau, BDF and LSODA suit stiff ones (very different time scales).",
            "RK45 y DOP853 sirven para problemas suaves; Radau, BDF y LSODA para rígidos (escalas de tiempo muy distintas).", required=False, default="RK45",
            choices=opts(("RK45", "RK45", "RK45"), ("RK23", "RK23", "RK23"), ("DOP853", "DOP853", "DOP853"), ("Radau", "Radau (stiff)", "Radau (rígido)"),
                         ("BDF", "BDF (stiff)", "BDF (rígido)"), ("LSODA", "LSODA (auto)", "LSODA (auto)"))),
          P("rtol", "number", "Relative tolerance", "Tolerancia relativa", "Relative error per step. Example: 1e-6.", "Error relativo por paso. Ejemplo: 1e-6.", required=False, default=1e-6, min=1e-13, max=0.1),
          P("atol", "number", "Absolute tolerance", "Tolerancia absoluta", "Absolute error per step. Example: 1e-9.", "Error absoluto por paso. Ejemplo: 1e-9.", required=False, default=1e-9, min=1e-14, max=1.0),
          P("points", "integer", "Output points", "Puntos de salida", "How many evenly spaced points to report (2 to 1000). Example: 200.", "Cuántos puntos equiespaciados informar (2 a 1000). Ejemplo: 200.",
            required=False, default=200, min=2, max=MAX_POINTS),
          P("max_step", "expression", "Largest step", "Paso máximo", "Optional cap on the step size; default is a twentieth of the interval. Example: 0.1.",
            "Tope opcional del tamaño de paso; por defecto una veinteava parte del intervalo. Ejemplo: 0.1.", required=False),
          P("event", "expression", "Stop when this crosses 0", "Detener cuando esto cruce 0", "Optional formula of time, states and parameters; integration stops when it crosses zero. Example: y - 0.5.",
            "Fórmula opcional del tiempo, estados y parámetros; la integración se detiene cuando cruza cero. Ejemplo: y - 0.5.", required=False),
          P("phase", "bool", "Phase plot", "Diagrama de fases", "Also plot the second state against the first. Example: tick it for predator-prey.", "Grafica además el segundo estado contra el primero. Ejemplo: márcalo para presa-depredador.",
            required=False, default=False)),
         _ode_ivp, {"states": "x, y", "equations": "a*x - b*x*y\n-c*y + d*x*y", "initial": [10, 5], "parameters": "a=1.1, b=0.4, c=0.4, d=0.1", "t_end": 20, "points": 200, "phase": True},
         dependencies=DEPS),
    Tool("numeric.ode_bvp", "numeric", L("ODE boundary value problem", "EDO con valores de borde"),
         L("Two-point boundary value problems as a first-order system with boundary-condition formulas (scipy solve_bvp).",
           "Problemas de valores de borde en dos puntos como sistema de primer orden con fórmulas de condiciones de borde (scipy solve_bvp)."),
         (_states_param(),
          P("equations", "textarea", "Equations", "Ecuaciones", "Right-hand sides of dy/dx, one per state, one per line. For y'' = -y use states y, v and the lines: v and -y.",
            "Lados derechos de dy/dx, uno por estado, uno por línea. Para y'' = -y usa estados y, v y las líneas: v y -y."),
          P("boundary", "textarea", "Boundary conditions", "Condiciones de borde", "One per line, as many as states. Use name_a for the value at the start and name_b at the end. Example: y_a = 0 and y_b = 1.",
            "Una por línea, tantas como estados. Usa nombre_a para el valor al inicio y nombre_b al final. Ejemplo: y_a = 0 y y_b = 1."),
          _params_param(),
          P("variable", "text", "Independent variable", "Variable independiente", "Name of x in the formulas. Example: x.", "Nombre de x en las fórmulas. Ejemplo: x.", required=False, default="x"),
          P("x_start", "expression", "Start", "Inicio", "Left end of the interval. Example: 0.", "Extremo izquierdo del intervalo. Ejemplo: 0.", required=False, default="0"),
          P("x_end", "expression", "End", "Fin", "Right end of the interval (constants allowed). Example: pi/2.", "Extremo derecho del intervalo (admite constantes). Ejemplo: pi/2."),
          P("guess", "numbers", "Initial guess", "Estimación inicial", "Optional constant guess per state (or one value for all) to start the solver. Example: 0, 1.",
            "Estimación constante opcional por estado (o un valor para todos) para arrancar el solver. Ejemplo: 0, 1.", required=False),
          P("nodes", "integer", "Initial nodes", "Nodos iniciales", "Starting mesh size (5 to 2000); the solver refines it. Example: 50.", "Tamaño de la malla inicial (5 a 2000); el solver la refina. Ejemplo: 50.",
            required=False, default=50, min=5, max=2000),
          P("tol", "number", "Tolerance", "Tolerancia", "Relative residual tolerance. Example: 1e-6.", "Tolerancia relativa del residuo. Ejemplo: 1e-6.", required=False, default=1e-6, min=1e-12, max=0.1),
          P("max_nodes", "integer", "Maximum nodes", "Nodos máximos", "Upper limit of mesh refinement (100 to 20000). Example: 5000.", "Límite superior del refinamiento de malla (100 a 20000). Ejemplo: 5000.",
            required=False, default=5000, min=100, max=20000)),
         _ode_bvp, {"states": "y, v", "equations": "v\n-y", "boundary": "y_a = 0\ny_b = 1", "x_start": "0", "x_end": "pi/2"}, dependencies=DEPS),
    *[t for t in PDE.TOOLS],
    Tool("numeric.optimize", "numeric", L("Optimization", "Optimización"),
         L("Minimize or maximize a formula with optional bounds and constraints; local or global (differential evolution).",
           "Minimiza o maximiza una fórmula con límites y restricciones opcionales; local o global (evolución diferencial)."),
         (P("objective", "expression", "Objective", "Objetivo", "Formula of the variables to optimize. Example (Rosenbrock): (1 - x)^2 + 100*(y - x^2)^2.",
            "Fórmula de las variables a optimizar. Ejemplo (Rosenbrock): (1 - x)^2 + 100*(y - x^2)^2."),
          P("variables", "text", "Variables", "Variables", "Names of the unknowns, comma separated. Example: x, y.", "Nombres de las incógnitas, separados por comas. Ejemplo: x, y."),
          P("sense", "choice", "Goal", "Meta", "minimize finds the lowest value; maximize the highest. Example: maximize profit.", "minimize busca el menor valor; maximize el mayor. Ejemplo: maximizar una ganancia.",
            required=False, default="minimize", choices=opts(("minimize", "Minimize", "Minimizar"), ("maximize", "Maximize", "Maximizar"))),
          P("start", "numbers", "Starting point", "Punto de partida", "One number per variable (default 0). Example: -1.2, 1.", "Un número por variable (por defecto 0). Ejemplo: -1.2, 1.", required=False),
          P("bounds", "textarea", "Bounds", "Límites", "One per line as name: low, high; leave one side empty or use oo for none. Example: x: -2, 2 and y: 0, oo.",
            "Uno por línea como nombre: bajo, alto; deja un lado vacío o usa oo para ninguno. Ejemplo: x: -2, 2 e y: 0, oo.", required=False),
          P("constraints", "textarea", "Constraints", "Restricciones", "One per line with <=, >= or =. Example: x + y >= 1 and x^2 + y^2 <= 4. Forces SLSQP.",
            "Una por línea con <=, >= o =. Ejemplo: x + y >= 1 y x^2 + y^2 <= 4. Fuerza SLSQP.", required=False),
          P("method", "choice", "Method", "Método", "auto picks L-BFGS-B (SLSQP with constraints). Nelder-Mead needs no gradients; differential_evolution is global and needs finite bounds.",
            "auto elige L-BFGS-B (SLSQP con restricciones). Nelder-Mead no usa gradientes; differential_evolution es global y exige límites finitos.", required=False, default="auto",
            choices=opts(("auto", "Automatic", "Automático"), ("L-BFGS-B", "L-BFGS-B", "L-BFGS-B"), ("SLSQP", "SLSQP", "SLSQP"), ("Nelder-Mead", "Nelder-Mead", "Nelder-Mead"),
                         ("differential_evolution", "Differential evolution (global)", "Evolución diferencial (global)"))),
          P("max_iter", "integer", "Maximum iterations", "Iteraciones máximas", "Upper limit of solver iterations (1 to 5000). Example: 500.", "Límite de iteraciones del solver (1 a 5000). Ejemplo: 500.",
            required=False, default=500, min=1, max=5000),
          P("tol", "number", "Tolerance", "Tolerancia", "Convergence tolerance. Example: 1e-10.", "Tolerancia de convergencia. Ejemplo: 1e-10.", required=False, default=1e-10, min=1e-14, max=0.1)),
         _optimize, {"objective": "(1 - x)^2 + 100*(y - x^2)^2", "variables": "x, y", "start": [-1.2, 1], "method": "L-BFGS-B"}, dependencies=DEPS),
    Tool("numeric.linprog", "numeric", L("Linear programming", "Programación lineal"),
         L("Minimize or maximize c.x under linear constraints with HiGHS; shadow prices and slacks.",
           "Minimiza o maximiza c.x bajo restricciones lineales con HiGHS; precios sombra y holguras."),
         (P("c", "numbers", "Objective coefficients c", "Coeficientes del objetivo c", "One coefficient per variable. Example: 5, 4 for 5x + 4y.", "Un coeficiente por variable. Ejemplo: 5, 4 para 5x + 4y."),
          P("sense", "choice", "Goal", "Meta", "maximize or minimize c.x. Example: maximize profit.", "Maximizar o minimizar c.x. Ejemplo: maximizar una ganancia.", required=False, default="minimize",
            choices=opts(("minimize", "Minimize", "Minimizar"), ("maximize", "Maximize", "Maximizar"))),
          P("A_ub", "textarea", "A (<= constraints)", "A (restricciones <=)", "Matrix of the constraints A x <= b, rows in brackets. Example: [[6, 4], [1, 2]].", "Matriz de las restricciones A x <= b, filas entre corchetes. Ejemplo: [[6, 4], [1, 2]].", required=False),
          P("b_ub", "numbers", "b (<= limits)", "b (límites <=)", "One limit per row of A. Example: 24, 6.", "Un límite por fila de A. Ejemplo: 24, 6.", required=False),
          P("A_eq", "textarea", "A (= constraints)", "A (restricciones =)", "Matrix of equality constraints A x = b. Example: [[1, 1]].", "Matriz de restricciones de igualdad A x = b. Ejemplo: [[1, 1]].", required=False),
          P("b_eq", "numbers", "b (= values)", "b (valores =)", "One value per row of the equality matrix. Example: 10.", "Un valor por fila de la matriz de igualdad. Ejemplo: 10.", required=False),
          P("bounds", "text", "Variable bounds", "Límites de las variables", "'low, high' pairs separated by ;, one per variable or a single pair for all; oo means none. Default 0, oo. Example: 0, 10; 0, oo.",
            "Pares 'bajo, alto' separados por ;, uno por variable o un solo par para todas; oo significa sin límite. Por defecto 0, oo. Ejemplo: 0, 10; 0, oo.", required=False, default="0, oo"),
          P("names", "text", "Variable names", "Nombres de variables", "Optional names for the report, comma separated. Example: tables, chairs.", "Nombres opcionales para el informe, separados por comas. Ejemplo: mesas, sillas.", required=False)),
         _linprog, {"c": [5, 4], "sense": "maximize", "A_ub": "[[6, 4], [1, 2]]", "b_ub": [24, 6], "bounds": "0, oo", "names": "x, y"}, dependencies=DEPS),
    Tool("numeric.root_find", "numeric", L("Root finding", "Búsqueda de raíces"),
         L("Solve f(x) = 0 (bracketing or Newton, or all roots in an interval) and nonlinear systems.", "Resuelve f(x) = 0 (por intervalo o Newton, o todas las raíces de un intervalo) y sistemas no lineales."),
         (P("equations", "textarea", "Equation(s)", "Ecuación(es)", "One per line, as f = g or f (meaning f = 0). Example: cos(x) = x. System: x^2 + y^2 = 4 and x = y.",
            "Una por línea, como f = g o f (que significa f = 0). Ejemplo: cos(x) = x. Sistema: x^2 + y^2 = 4 y x = y."),
          P("variables", "text", "Unknowns", "Incógnitas", "Names, comma separated. Example: x, or x, y for a system.", "Nombres separados por comas. Ejemplo: x, o x, y para un sistema.", required=False, default="x"),
          P("method", "choice", "Method", "Método", "auto uses brentq with a bracket or Newton otherwise; systems use fsolve (hybr) or lm for least squares.",
            "auto usa brentq con intervalo o Newton si no; los sistemas usan fsolve (hybr) o lm para mínimos cuadrados.", required=False, default="auto",
            choices=opts(("auto", "Automatic", "Automático"), ("brentq", "Brent (bracket)", "Brent (intervalo)"), ("bisect", "Bisection (bracket)", "Bisección (intervalo)"),
                         ("newton", "Newton / secant", "Newton / secante"), ("fsolve", "fsolve (system)", "fsolve (sistema)"), ("hybr", "hybr (system)", "hybr (sistema)"), ("lm", "Levenberg-Marquardt", "Levenberg-Marquardt"))),
          P("bracket", "numbers", "Bracket a, b", "Intervalo a, b", "Two numbers where the function changes sign (scalar case). Example: 0, 1.", "Dos números donde la función cambia de signo (caso escalar). Ejemplo: 0, 1.", required=False),
          P("all_roots", "bool", "All roots in the bracket", "Todas las raíces del intervalo", "Scan the bracket for every sign change and refine each root (up to 50). Example: sin(x) on 0, 10.",
            "Recorre el intervalo buscando cada cambio de signo y refina cada raíz (hasta 50). Ejemplo: sin(x) en 0, 10.", required=False, default=False),
          P("start", "numbers", "Starting point", "Punto de partida", "One number per unknown for Newton and systems (default 1). Example: 1, 1.", "Un número por incógnita para Newton y sistemas (por defecto 1). Ejemplo: 1, 1.", required=False),
          _params_param(),
          P("tol", "number", "Tolerance", "Tolerancia", "Accuracy of the root. Example: 1e-12.", "Precisión de la raíz. Ejemplo: 1e-12.", required=False, default=1e-12, min=1e-15, max=1e-2),
          P("max_iter", "integer", "Maximum iterations", "Iteraciones máximas", "Iteration limit (5 to 5000). Example: 200.", "Límite de iteraciones (5 a 5000). Ejemplo: 200.", required=False, default=200, min=5, max=5000)),
         _root_find, {"equations": "cos(x) = x", "variables": "x", "bracket": [0, 1], "method": "brentq"}, dependencies=DEPS),
    Tool("numeric.integrate_numeric", "numeric", L("Numerical integration", "Integración numérica"),
         L("Definite integral of a formula with an error estimate (improper limits allowed), or trapezoid and Simpson on tabulated data.",
           "Integral definida de una fórmula con estimación del error (límites impropios permitidos), o trapecio y Simpson sobre datos tabulados."),
         (P("mode", "choice", "Input", "Entrada", "formula integrates an expression with adaptive quadrature; table integrates measured x, y values.", "formula integra una expresión con cuadratura adaptativa; table integra valores medidos x, y.",
            required=False, default="formula", choices=opts(("formula", "Formula", "Fórmula"), ("table", "Data points", "Puntos de datos"))),
          P("expr", "expression", "Integrand", "Integrando", "Formula of the variable (formula mode). Example: exp(-x^2) or sin(x)/x.", "Fórmula de la variable (modo fórmula). Ejemplo: exp(-x^2) o sin(x)/x.", required=False),
          P("variable", "text", "Variable", "Variable", "Integration variable name. Example: x.", "Nombre de la variable de integración. Ejemplo: x.", required=False, default="x"),
          P("lower", "expression", "Lower limit", "Límite inferior", "Constants allowed, -oo for minus infinity. Example: 0.", "Admite constantes, -oo para menos infinito. Ejemplo: 0.", required=False),
          P("upper", "expression", "Upper limit", "Límite superior", "Constants allowed, oo for infinity. Example: pi or oo.", "Admite constantes, oo para infinito. Ejemplo: pi u oo.", required=False),
          _params_param(),
          P("breakpoints", "numbers", "Difficult points", "Puntos difíciles", "Optional interior points where the integrand has a kink or peak (finite limits). Example: 1, 2.5.", "Puntos interiores opcionales donde el integrando tiene un quiebre o pico (límites finitos). Ejemplo: 1, 2.5.", required=False),
          P("epsabs", "number", "Absolute tolerance", "Tolerancia absoluta", "Target absolute error. Example: 1e-10.", "Error absoluto buscado. Ejemplo: 1e-10.", required=False, default=1.49e-8, min=1e-15),
          P("epsrel", "number", "Relative tolerance", "Tolerancia relativa", "Target relative error. Example: 1e-10.", "Error relativo buscado. Ejemplo: 1e-10.", required=False, default=1.49e-8, min=1e-15),
          P("limit", "integer", "Subdivisions", "Subdivisiones", "Maximum interval subdivisions (10 to 1000). Example: 100.", "Máximo de subdivisiones del intervalo (10 a 1000). Ejemplo: 100.", required=False, default=100, min=10, max=1000),
          P("x", "numbers", "Data x", "Datos x", "Table mode: the x values. Example: 0, 0.5, 1, 1.5, 2.", "Modo tabla: los valores de x. Ejemplo: 0, 0.5, 1, 1.5, 2.", required=False),
          P("y", "numbers", "Data y", "Datos y", "Table mode: the y values, same count as x. Example: 0, 0.25, 1, 2.25, 4.", "Modo tabla: los valores de y, misma cantidad que x. Ejemplo: 0, 0.25, 1, 2.25, 4.", required=False)),
         _integrate_numeric, {"mode": "formula", "expr": "sin(x)", "variable": "x", "lower": "0", "upper": "pi"}, dependencies=DEPS),
    Tool("numeric.sensitivity", "numeric", L("Local sensitivity", "Sensibilidad local"),
         L("Finite-difference sensitivity of a formula to each parameter, normalized, with a bar plot and +/- variation effects.",
           "Sensibilidad por diferencias finitas de una fórmula a cada parámetro, normalizada, con gráfico de barras y efectos de variar +/-."),
         (P("expr", "expression", "Output formula", "Fórmula de salida", "The quantity to analyse as a formula of the parameters. Example: a*b^2/(1 + c).", "La cantidad a analizar como fórmula de los parámetros. Ejemplo: a*b^2/(1 + c)."),
          P("values", "text", "Nominal values", "Valores nominales", "Value of every symbol in the formula, name=value, comma separated. Example: a=2, b=3, c=0.5.", "Valor de cada símbolo de la fórmula, nombre=valor, separados por comas. Ejemplo: a=2, b=3, c=0.5."),
          P("parameters", "text", "Parameters to vary", "Parámetros a variar", "Subset of the names to analyse; empty means all. Example: a, b.", "Subconjunto de nombres a analizar; vacío significa todos. Ejemplo: a, b.", required=False),
          P("rel_step", "number", "Relative step", "Paso relativo", "Size of the finite-difference step as a fraction of each value. Example: 1e-4.", "Tamaño del paso de diferencias finitas como fracción de cada valor. Ejemplo: 1e-4.", required=False, default=1e-4, min=1e-8, max=0.1),
          P("delta_pct", "number", "Variation (%)", "Variación (%)", "Percent change used for the +/- effect columns. Example: 10.", "Cambio porcentual usado en las columnas de efecto +/-. Ejemplo: 10.", required=False, default=10.0, min=0.01, max=100.0)),
         _sensitivity, {"expr": "a*b^2/(1 + c)", "values": "a=2, b=3, c=0.5", "delta_pct": 10}, dependencies=DEPS),
    Tool("numeric.interpolate", "numeric", L("Interpolation", "Interpolación"),
         L("Pass a linear, cubic spline, PCHIP or Akima curve through points and evaluate it on a grid.", "Pasa una curva lineal, spline cúbico, PCHIP o Akima por puntos y la evalúa en una malla."),
         (P("x", "numbers", "x values", "Valores de x", "Data abscissas (at least 2, distinct). Example: 0, 1, 2, 3, 4.", "Abscisas de los datos (al menos 2, distintas). Ejemplo: 0, 1, 2, 3, 4."),
          P("y", "numbers", "y values", "Valores de y", "Data ordinates, same count as x. Example: 0, 1, 4, 9, 16.", "Ordenadas de los datos, misma cantidad que x. Ejemplo: 0, 1, 4, 9, 16."),
          P("method", "choice", "Method", "Método", "linear joins points with lines; cubic and natural are smooth splines; pchip and akima avoid overshoot near jumps.", "linear une puntos con rectas; cubic y natural son splines suaves; pchip y akima evitan sobreoscilaciones cerca de saltos.",
            required=False, default="cubic", choices=opts(("linear", "Linear", "Lineal"), ("cubic", "Cubic spline", "Spline cúbico"), ("natural", "Natural spline", "Spline natural"), ("pchip", "PCHIP", "PCHIP"), ("akima", "Akima", "Akima"))),
          P("points", "integer", "Grid points", "Puntos de la malla", "Evaluation points over the data range (2 to 2000). Example: 200.", "Puntos de evaluación sobre el rango de datos (2 a 2000). Ejemplo: 200.", required=False, default=200, min=2, max=2000),
          P("xq", "numbers", "Query points", "Puntos a evaluar", "Optional explicit x values to evaluate instead of the grid. Example: 0.5, 1.5, 2.5.", "Valores de x opcionales a evaluar en lugar de la malla. Ejemplo: 0.5, 1.5, 2.5.", required=False),
          P("extrapolate", "bool", "Extrapolate", "Extrapolar", "Allow query points outside the data range (less reliable). Example: leave off.", "Permite puntos fuera del rango de datos (menos fiable). Ejemplo: déjalo apagado.", required=False, default=False)),
         _interpolate, {"x": [0, 1, 2, 3, 4], "y": [0, 1, 4, 9, 16], "method": "cubic", "points": 100}, dependencies=DEPS),
]
