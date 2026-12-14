"""PDE tools of the ``numeric`` area: 1-D heat / wave / advection-diffusion and 2-D Poisson.

Grids and step counts are capped; initial data and sources are formulas read by ``science.expr``.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.science import params as pr
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import ToolError, bad_input, numeric_failure
from pycaret_server.science.result import L
from pycaret_server.science.tools import _numeric_common as C

MAX_NX = 2000
MAX_STEPS = 20_000
MAX_STORED = 200
MAX_GRID_2D = 200


def _field(text: str, args: list[str], grids: list[Any]) -> Any:
    """Evaluate a formula over broadcast grids; the result has the grid's shape."""
    np = C.np()
    f = C.compile_expr(text, args)
    with np.errstate(all="ignore"):
        v = f(*grids)
    out = C.vector(v, grids[0] if len(grids) == 1 else np.broadcast_arrays(*grids)[0])
    if not np.all(np.isfinite(out)):
        raise numeric_failure(f"The formula {text!r} is not finite on the grid.", f"La fórmula {text!r} no es finita en la malla.")
    return out


def _stride(nsteps: int, nx: int) -> int:
    rows = max(20, min(MAX_STORED, 40_000 // (nx + 1)))
    return max(1, math.ceil(nsteps / rows))


def _bc_params(extra_help_en: str = "", extra_help_es: str = "") -> tuple[Any, ...]:
    return (
        P("left_bc", "choice", "Left boundary", "Borde izquierdo",
          "dirichlet fixes the value u at x = 0; neumann fixes the slope du/dx there (0 means insulated / no flux)." + extra_help_en,
          "dirichlet fija el valor de u en x = 0; neumann fija la pendiente du/dx ahí (0 significa aislado / sin flujo)." + extra_help_es,
          required=False, default="dirichlet", choices=opts(("dirichlet", "Fixed value", "Valor fijo"), ("neumann", "Fixed slope", "Pendiente fija"))),
        P("left_value", "number", "Left value", "Valor izquierdo", "Value of u (dirichlet) or of du/dx (neumann) at x = 0. Example: 0.",
          "Valor de u (dirichlet) o de du/dx (neumann) en x = 0. Ejemplo: 0.", required=False, default=0.0),
        P("right_bc", "choice", "Right boundary", "Borde derecho", "Same choice for x = L. Example: neumann with value 0 for an insulated end.",
          "La misma elección para x = L. Ejemplo: neumann con valor 0 para un extremo aislado.", required=False, default="dirichlet",
          choices=opts(("dirichlet", "Fixed value", "Valor fijo"), ("neumann", "Fixed slope", "Pendiente fija"))),
        P("right_value", "number", "Right value", "Valor derecho", "Value of u (dirichlet) or of du/dx (neumann) at x = L. Example: 0.",
          "Valor de u (dirichlet) o de du/dx (neumann) en x = L. Ejemplo: 0.", required=False, default=0.0),
    )


def _read_bc(p: dict[str, Any]) -> tuple[str, float, str, float]:
    return (pr.choice(p, "left_bc", ["dirichlet", "neumann"], "dirichlet"), pr.number(p, "left_value", 0.0) or 0.0,
            pr.choice(p, "right_bc", ["dirichlet", "neumann"], "dirichlet"), pr.number(p, "right_value", 0.0) or 0.0)


def _outputs(x: Any, times: list[float], rows: list[Any], xlabel: Any, ulabel: Any, snaps: int = 5) -> list[dict[str, Any]]:
    np = C.np()
    z = np.asarray(rows)
    idx = sorted({int(round(i)) for i in np.linspace(0, len(rows) - 1, snaps)})
    series = [R.series(f"t = {times[i]:.4g}", x.tolist(), z[i].tolist()) for i in idx]
    return [R.heatmap(L("u(x, t)", "u(x, t)"), z.tolist(), x.tolist(), times, x_label="x", y_label="t"),
            R.plot(L("Snapshots", "Instantáneas"), series, x_label="x", y_label=ulabel)]


def _domain(p: dict[str, Any]) -> tuple[float, float, int]:
    length = C.num_param(p, "length", 1.0, lo=1e-12, hi=1e12)
    t_end = C.num_param(p, "t_end", 1.0, lo=1e-12, hi=1e12)
    nx = pr.integer(p, "nx", 100, lo=4, hi=MAX_NX)
    assert length is not None and t_end is not None and nx is not None
    return length, t_end, nx


# ------------------------------------------------------------------ heat
def _heat(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    import scipy.sparse as sps
    import scipy.sparse.linalg as spl

    alpha = pr.number(p, "alpha", 0.1, lo=1e-12, hi=1e9)
    length, t_end, nx = _domain(p)
    nt = pr.integer(p, "nt", 200, lo=1, hi=MAX_STEPS)
    assert alpha is not None and nt is not None
    lt, lv, rt, rv = _read_bc(p)
    x = np.linspace(0.0, length, nx + 1)
    dx, dt = length / nx, t_end / nt
    u = _field(pr.text(p, "initial", required=True) or "0", ["x"], [x])
    src_txt = pr.text(p, "source", None)
    src = None
    if src_txt:
        sf = C.compile_expr(src_txt, ["x", "t"])
        src = lambda t: C.vector(sf(x, t), x)  # noqa: E731
    n = nx + 1
    M = sps.lil_matrix((n, n))
    for i in range(1, n - 1):
        M[i, i - 1], M[i, i], M[i, i + 1] = 1 / dx**2, -2 / dx**2, 1 / dx**2
    bvec = np.zeros(n)
    dir_mask = np.zeros(n, bool)
    if lt == "dirichlet":
        dir_mask[0] = True
        u[0] = lv
    else:
        M[0, 0], M[0, 1] = -2 / dx**2, 2 / dx**2
        bvec[0] = -2 * lv / dx
    if rt == "dirichlet":
        dir_mask[-1] = True
        u[-1] = rv
    else:
        M[n - 1, n - 1], M[n - 1, n - 2] = -2 / dx**2, 2 / dx**2
        bvec[-1] = 2 * rv / dx
    M = M.tocsc()
    I = sps.identity(n, format="csc")  # noqa: E741
    A = (I - 0.5 * dt * alpha * M).tocsc()
    B = (I + 0.5 * dt * alpha * M).tocsc()
    lu = spl.splu(A)
    stride = _stride(nt, nx)
    times, rows = [0.0], [u.copy()]
    s_old = src(0.0) if src else 0.0
    for k in range(1, nt + 1):
        t = k * dt
        s_new = src(t) if src else 0.0
        rhs = B @ u + dt * alpha * bvec
        if src:
            s_sum = 0.5 * dt * (s_old + s_new)
            s_sum[dir_mask] = 0.0
            rhs = rhs + s_sum
        u = lu.solve(rhs)
        s_old = s_new
        if k % stride == 0 or k == nt:
            times.append(t)
            rows.append(u.copy())
    if not np.all(np.isfinite(u)):
        raise numeric_failure("The solution became non-finite.", "La solución dejó de ser finita.")
    warnings: list[Any] = []
    r = alpha * dt / dx**2
    if r > 5:
        warnings.append(L(f"alpha*dt/dx^2 = {r:.3g} is large: Crank-Nicolson stays stable but may show wiggles for rough initial data; use more time steps.",
                          f"alpha*dt/dx^2 = {r:.3g} es grande: Crank-Nicolson sigue estable pero puede mostrar ondulaciones con datos iniciales rugosos; usa más pasos de tiempo."))
    blocks = _outputs(x, times, rows, "x", L("u", "u"))
    blocks.append(R.scalars(L("Summary", "Resumen"), [(L("Cells", "Celdas"), nx), (L("Time steps", "Pasos de tiempo"), nt),
                                                    (L("alpha dt / dx^2", "alpha dt / dx^2"), r), (L("Final maximum", "Máximo final"), float(u.max())),
                                                    (L("Final minimum", "Mínimo final"), float(u.min()))]))
    return R.finish(blocks, {"u_max_final": float(u.max()), "u_min_final": float(u.min()), "u_mean_final": C.trapezoid(u, x) / length,
                             "diffusion_number": r}, warnings)


# ------------------------------------------------------------------ wave
def _wave(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    c = pr.number(p, "c", 1.0, lo=1e-12, hi=1e12)
    length, t_end, nx = _domain(p)
    nt = pr.integer(p, "nt", 400, lo=1, hi=MAX_STEPS)
    assert c is not None and nt is not None
    lt, lv, rt, rv = _read_bc(p)
    x = np.linspace(0.0, length, nx + 1)
    dx, dt = length / nx, t_end / nt
    cfl = c * dt / dx
    if cfl > 1.0 + 1e-12:
        need = math.ceil(c * t_end / dx)
        raise numeric_failure(f"Unstable: the CFL number c*dt/dx is {cfl:.3g} (must be at most 1). Use at least {need} time steps or fewer cells.",
                              f"Inestable: el número CFL c*dt/dx es {cfl:.3g} (debe ser a lo más 1). Usa al menos {need} pasos de tiempo o menos celdas.",
                              cfl=cfl, min_steps=need)
    u0 = _field(pr.text(p, "initial", required=True) or "0", ["x"], [x])
    v0 = _field(pr.text(p, "velocity", "0") or "0", ["x"], [x])

    def fix(u: Any) -> Any:
        if lt == "dirichlet":
            u[0] = lv
        if rt == "dirichlet":
            u[-1] = rv
        return u

    def lap(u: Any) -> Any:
        d = np.zeros_like(u)
        d[1:-1] = u[2:] - 2 * u[1:-1] + u[:-2]
        if lt == "neumann":
            d[0] = 2 * u[1] - 2 * u[0] - 2 * dx * lv
        if rt == "neumann":
            d[-1] = 2 * u[-2] - 2 * u[-1] + 2 * dx * rv
        return d

    u_prev = fix(u0.copy())
    u = fix(u_prev + dt * v0 + 0.5 * cfl**2 * lap(u_prev))
    stride = _stride(nt, nx)

    def energy(a: Any, b: Any, cur: Any) -> float:
        v = (b - a) / (2 * dt)
        ux = np.gradient(cur, dx)
        return 0.5 * C.trapezoid(v**2 + c**2 * ux**2, x)

    times, rows, en = [0.0], [u_prev.copy()], []
    for k in range(1, nt):
        u_next = fix(2 * u - u_prev + cfl**2 * lap(u))
        if k % stride == 0:
            times.append(k * dt)
            rows.append(u.copy())
            en.append((k * dt, energy(u_prev, u_next, u)))
        u_prev, u = u, u_next
    times.append(t_end)
    rows.append(u.copy())
    if not np.all(np.isfinite(u)):
        raise numeric_failure("The solution became non-finite.", "La solución dejó de ser finita.")
    blocks = _outputs(x, times, rows, "x", L("u", "u"))
    metrics: dict[str, Any] = {"cfl": cfl, "u_max_final": float(u.max()), "u_min_final": float(u.min())}
    if len(en) > 1 and en[0][1] > 0:
        blocks.append(R.plot(L("Energy", "Energía"), [R.series(L("energy", "energía"), [a for a, _ in en], [b for _, b in en])], x_label="t", y_label=L("E", "E")))
        drift = (max(b for _, b in en) - min(b for _, b in en)) / en[0][1]
        metrics["energy_drift"] = drift
    blocks.append(R.scalars(L("Summary", "Resumen"), [(L("CFL number", "Número CFL"), cfl), (L("Cells", "Celdas"), nx), (L("Time steps", "Pasos de tiempo"), nt)]))
    return R.finish(blocks, metrics)


# ------------------------------------------------------------------ advection-diffusion
def _advdiff(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    a = pr.number(p, "velocity", 1.0, lo=-1e9, hi=1e9)
    D = pr.number(p, "diffusivity", 0.01, lo=0.0, hi=1e9)
    length, t_end, nx = _domain(p)
    scheme = pr.choice(p, "scheme", ["upwind", "central"], "upwind")
    assert a is not None and D is not None
    lt, lv, rt, rv = _read_bc(p)
    dx = length / nx
    if scheme == "upwind":
        den = abs(a) / dx + 2 * D / dx**2
        dt_max = 1.0 / den if den > 0 else math.inf
    else:
        if D <= 0:
            raise numeric_failure("The central scheme is unstable without diffusion; use upwind or a positive diffusivity.",
                                  "El esquema central es inestable sin difusión; usa upwind o una difusividad positiva.")
        dt_max = min(dx**2 / (2 * D), 2 * D / a**2 if a else math.inf)
    nt_in = pr.integer(p, "nt", None, lo=1, hi=MAX_STEPS)
    if nt_in is None:
        nt = max(1, math.ceil(t_end / (0.9 * dt_max))) if math.isfinite(dt_max) else 1
        if nt > MAX_STEPS:
            raise ToolError("science_too_large", f"Stability needs {nt} time steps (limit {MAX_STEPS}); use fewer cells, a shorter time or a larger diffusivity.",
                            f"La estabilidad exige {nt} pasos de tiempo (límite {MAX_STEPS}); usa menos celdas, menos tiempo o mayor difusividad.", steps=nt, max=MAX_STEPS)
    else:
        nt = nt_in
    dt = t_end / nt
    if dt > dt_max * (1 + 1e-12):
        need = math.ceil(t_end / dt_max)
        raise numeric_failure(f"Unstable: dt = {dt:.3g} exceeds the stability limit {dt_max:.3g}. Use at least {need} time steps (or leave 'time steps' empty).",
                              f"Inestable: dt = {dt:.3g} supera el límite de estabilidad {dt_max:.3g}. Usa al menos {need} pasos de tiempo (o deja 'pasos de tiempo' vacío).",
                              dt=dt, dt_max=dt_max, min_steps=need)
    x = np.linspace(0.0, length, nx + 1)
    u = _field(pr.text(p, "initial", required=True) or "0", ["x"], [x])
    warnings: list[Any] = []
    pe = abs(a) * dx / D if D > 0 else math.inf
    if scheme == "central" and pe > 2:
        warnings.append(L(f"Cell Peclet number {pe:.3g} > 2: the central scheme will oscillate; refine the grid or use upwind.",
                          f"Número de Peclet de celda {pe:.3g} > 2: el esquema central oscilará; refina la malla o usa upwind."))
    if scheme == "upwind" and D >= 0 and abs(a) * dx / 2 > max(D, 1e-300) * 0.5:
        warnings.append(L(f"Upwind adds numerical diffusion about {abs(a) * dx / 2:.3g}, comparable to or above the real one ({D:.3g}); refine the grid for accuracy.",
                          f"Upwind agrega difusión numérica de unos {abs(a) * dx / 2:.3g}, comparable o mayor a la real ({D:.3g}); refina la malla para más precisión."))
    cn, dn = a * dt / dx, D * dt / dx**2
    if lt == "dirichlet":
        u[0] = lv
    if rt == "dirichlet":
        u[-1] = rv
    stride = _stride(nt, nx)
    times, rows, mass = [0.0], [u.copy()], [(0.0, C.trapezoid(u, x))]
    for k in range(1, nt + 1):
        un = u.copy()
        lapl = u[2:] - 2 * u[1:-1] + u[:-2]
        if scheme == "central":
            adv = 0.5 * cn * (u[2:] - u[:-2])
        elif a >= 0:
            adv = cn * (u[1:-1] - u[:-2])
        else:
            adv = cn * (u[2:] - u[1:-1])
        un[1:-1] = u[1:-1] - adv + dn * lapl
        un[0] = lv if lt == "dirichlet" else un[1] - dx * lv
        un[-1] = rv if rt == "dirichlet" else un[-2] + dx * rv
        u = un
        if k % stride == 0 or k == nt:
            times.append(k * dt)
            rows.append(u.copy())
            mass.append((k * dt, C.trapezoid(u, x)))
    if not np.all(np.isfinite(u)):
        raise numeric_failure("The solution became non-finite.", "La solución dejó de ser finita.")
    blocks = _outputs(x, times, rows, "x", L("u", "u"))
    blocks.append(R.plot(L("Total amount", "Cantidad total"), [R.series(L("integral of u", "integral de u"), [m[0] for m in mass], [m[1] for m in mass])], x_label="t"))
    blocks.append(R.scalars(L("Summary", "Resumen"), [(L("Courant number", "Número de Courant"), cn), (L("Diffusion number", "Número de difusión"), dn),
                                                    (L("Cell Peclet", "Peclet de celda"), pe if math.isfinite(pe) else None), (L("Time steps", "Pasos de tiempo"), nt)]))
    return R.finish(blocks, {"courant": cn, "diffusion_number": dn, "u_max_final": float(u.max()), "mass_initial": mass[0][1], "mass_final": mass[-1][1]}, warnings)


# ------------------------------------------------------------------ poisson 2-D
def _poisson(p: dict[str, Any]) -> dict[str, Any]:
    np = C.np()
    import scipy.sparse as sps
    import scipy.sparse.linalg as spl

    lx = C.num_param(p, "length_x", 1.0, lo=1e-12, hi=1e12)
    ly = C.num_param(p, "length_y", 1.0, lo=1e-12, hi=1e12)
    nx = pr.integer(p, "nx", 50, lo=4, hi=MAX_GRID_2D)
    ny = pr.integer(p, "ny", 50, lo=4, hi=MAX_GRID_2D)
    assert lx is not None and ly is not None and nx is not None and ny is not None
    x, y = np.linspace(0, lx, nx), np.linspace(0, ly, ny)
    dx, dy = x[1] - x[0], y[1] - y[0]
    X, Y = np.meshgrid(x, y)  # shape (ny, nx)
    f = _field(pr.text(p, "source", "0") or "0", ["x", "y"], [X, Y])
    U = np.zeros((ny, nx))
    U[:, 0] = _field(pr.text(p, "bc_left", "0") or "0", ["x", "y"], [X[:, 0], Y[:, 0]])
    U[:, -1] = _field(pr.text(p, "bc_right", "0") or "0", ["x", "y"], [X[:, -1], Y[:, -1]])
    U[0, :] = _field(pr.text(p, "bc_bottom", "0") or "0", ["x", "y"], [X[0, :], Y[0, :]])
    U[-1, :] = _field(pr.text(p, "bc_top", "0") or "0", ["x", "y"], [X[-1, :], Y[-1, :]])
    mx, my = nx - 2, ny - 2
    Dx = sps.diags([1, -2, 1], [-1, 0, 1], shape=(mx, mx)) / dx**2
    Dy = sps.diags([1, -2, 1], [-1, 0, 1], shape=(my, my)) / dy**2
    A = (sps.kron(sps.identity(my), Dx) + sps.kron(Dy, sps.identity(mx))).tocsc()
    b = f[1:-1, 1:-1].copy()
    b[:, 0] -= U[1:-1, 0] / dx**2
    b[:, -1] -= U[1:-1, -1] / dx**2
    b[0, :] -= U[0, 1:-1] / dy**2
    b[-1, :] -= U[-1, 1:-1] / dy**2
    rhs = b.reshape(-1)
    sol = spl.spsolve(A, rhs)
    if not np.all(np.isfinite(sol)):
        raise numeric_failure("The linear system could not be solved.", "No se pudo resolver el sistema lineal.")
    U[1:-1, 1:-1] = sol.reshape(my, mx)
    res = float(np.max(np.abs(A @ sol - rhs)))
    blocks = [R.heatmap(L("u(x, y)", "u(x, y)"), U.tolist(), x.tolist(), y.tolist(), x_label="x", y_label="y"),
              R.scalars(L("Summary", "Resumen"), [(L("Grid", "Malla"), f"{nx} x {ny}"), (L("Maximum", "Máximo"), float(U.max())),
                                                   (L("Minimum", "Mínimo"), float(U.min())), (L("Linear residual", "Residuo lineal"), res)])]
    return R.finish(blocks, {"u_max": float(U.max()), "u_min": float(U.min()), "u_center": float(U[ny // 2, nx // 2]), "residual": res})


# ------------------------------------------------------------------ catalog
_LEN = P("length", "number", "Length L", "Longitud L", "The domain is 0 to L in x. Example: 1.", "El dominio va de 0 a L en x. Ejemplo: 1.", required=False, default=1.0, min=1e-12)
_TEND = P("t_end", "number", "End time", "Tiempo final", "Simulate from t = 0 to this time. Example: 0.5.", "Simula desde t = 0 hasta este tiempo. Ejemplo: 0.5.",
          required=False, default=1.0, min=1e-12)
_NX = P("nx", "integer", "Cells", "Celdas", "Number of cells in x (4 to 2000); more cells are sharper but slower. Example: 100.",
        "Número de celdas en x (4 a 2000); más celdas es más preciso pero más lento. Ejemplo: 100.", required=False, default=100, min=4, max=MAX_NX)


def _nt(default: int, auto: bool = False) -> Any:
    return P("nt", "integer", "Time steps", "Pasos de tiempo",
             "Number of time steps (1 to 20000)." + (" Leave empty to pick the largest stable step." if auto else " Example: 200."),
             "Número de pasos de tiempo (1 a 20000)." + (" Déjalo vacío para elegir el mayor paso estable." if auto else " Ejemplo: 200."),
             required=False, default=None if auto else default, min=1, max=MAX_STEPS)


def _initial(en_ex: str) -> Any:
    return P("initial", "expression", "Initial condition u(x, 0)", "Condición inicial u(x, 0)",
             f"Formula in x. Example: {en_ex}.", f"Fórmula en x. Ejemplo: {en_ex}.")


TOOLS: list[Tool] = [
    Tool("numeric.pde_heat_1d", "numeric", L("Heat equation 1-D", "Ecuación del calor 1-D"),
         L("u_t = alpha u_xx (+ source) with Crank-Nicolson; heatmap and snapshots.", "u_t = alpha u_xx (+ fuente) con Crank-Nicolson; mapa de calor e instantáneas."),
         (P("alpha", "number", "Diffusivity alpha", "Difusividad alpha", "Thermal diffusivity (greater than 0). Example: 0.1.", "Difusividad térmica (mayor que 0). Ejemplo: 0.1.",
            required=False, default=0.1, min=1e-12), _LEN, _TEND, _NX, _nt(200), _initial("sin(pi*x)")) + _bc_params() +
         (P("source", "expression", "Source f(x, t)", "Fuente f(x, t)", "Optional heat source added to u_t, a formula in x and t. Example: exp(-t)*x. Leave empty for none.",
            "Fuente opcional sumada a u_t, fórmula en x y t. Ejemplo: exp(-t)*x. Déjalo vacío si no hay.", required=False),),
         _heat, {"alpha": 0.1, "length": 1.0, "t_end": 0.5, "nx": 100, "nt": 200, "initial": "sin(pi*x)", "left_bc": "dirichlet", "left_value": 0,
                 "right_bc": "dirichlet", "right_value": 0}, dependencies=("numpy", "scipy", "sympy")),
    Tool("numeric.pde_wave_1d", "numeric", L("Wave equation 1-D", "Ecuación de onda 1-D"),
         L("u_tt = c^2 u_xx with leapfrog, a CFL check and energy tracking.", "u_tt = c^2 u_xx con leapfrog, control CFL y seguimiento de energía."),
         (P("c", "number", "Wave speed c", "Velocidad de onda c", "Speed of the wave (greater than 0). The scheme needs c*dt/dx <= 1. Example: 1.",
            "Velocidad de la onda (mayor que 0). El esquema exige c*dt/dx <= 1. Ejemplo: 1.", required=False, default=1.0, min=1e-12), _LEN, _TEND, _NX, _nt(400),
          _initial("sin(pi*x)"),
          P("velocity", "expression", "Initial velocity u_t(x, 0)", "Velocidad inicial u_t(x, 0)", "Formula in x. Example: 0 for a string released at rest.",
            "Fórmula en x. Ejemplo: 0 para una cuerda soltada en reposo.", required=False, default="0")) + _bc_params(),
         _wave, {"c": 1.0, "length": 1.0, "t_end": 0.25, "nx": 200, "nt": 400, "initial": "sin(pi*x)", "velocity": "0"}, dependencies=("numpy", "scipy", "sympy")),
    Tool("numeric.pde_advection_diffusion_1d", "numeric", L("Advection-diffusion 1-D", "Advección-difusión 1-D"),
         L("u_t + a u_x = D u_xx with upwind or central differences, Peclet and Courant warnings.",
           "u_t + a u_x = D u_xx con diferencias upwind o centrales, avisos de Peclet y Courant."),
         (P("velocity", "number", "Velocity a", "Velocidad a", "Transport speed; negative moves left. Example: 1.", "Velocidad de transporte; negativa va hacia la izquierda. Ejemplo: 1.",
            required=False, default=1.0),
          P("diffusivity", "number", "Diffusivity D", "Difusividad D", "Diffusion coefficient (0 or more). Example: 0.01.", "Coeficiente de difusión (0 o más). Ejemplo: 0.01.",
            required=False, default=0.01, min=0.0),
          P("scheme", "choice", "Scheme", "Esquema", "upwind is robust but smears sharp fronts; central is more accurate when the cell Peclet number a*dx/D is 2 or less.",
            "upwind es robusto pero difumina frentes; central es más preciso cuando el Peclet de celda a*dx/D es 2 o menos.", required=False, default="upwind",
            choices=opts(("upwind", "Upwind", "Upwind"), ("central", "Central", "Central"))),
          _LEN, _TEND, _NX, _nt(0, auto=True), _initial("exp(-(x - 1)^2/0.08)")) + _bc_params(" Outflow: neumann with 0.", " Salida libre: neumann con 0."),
         _advdiff, {"velocity": 1.0, "diffusivity": 0.01, "scheme": "central", "length": 4.0, "t_end": 1.0, "nx": 400, "initial": "exp(-(x - 1)^2/0.08)",
                    "left_bc": "dirichlet", "left_value": 0, "right_bc": "neumann", "right_value": 0}, dependencies=("numpy", "scipy", "sympy")),
    Tool("numeric.poisson_2d", "numeric", L("Poisson / Laplace 2-D", "Poisson / Laplace 2-D"),
         L("Solve u_xx + u_yy = f on a rectangle with Dirichlet edges (sparse solve, up to 200 x 200).",
           "Resuelve u_xx + u_yy = f en un rectángulo con bordes Dirichlet (solución dispersa, hasta 200 x 200)."),
         (P("length_x", "number", "Width Lx", "Ancho Lx", "The rectangle spans x from 0 to Lx. Example: 1.", "El rectángulo abarca x de 0 a Lx. Ejemplo: 1.", required=False, default=1.0, min=1e-12),
          P("length_y", "number", "Height Ly", "Alto Ly", "The rectangle spans y from 0 to Ly. Example: 1.", "El rectángulo abarca y de 0 a Ly. Ejemplo: 1.", required=False, default=1.0, min=1e-12),
          P("nx", "integer", "Points in x", "Puntos en x", "Grid points along x, edges included (4 to 200). Example: 50.", "Puntos de malla en x, bordes incluidos (4 a 200). Ejemplo: 50.",
            required=False, default=50, min=4, max=MAX_GRID_2D),
          P("ny", "integer", "Points in y", "Puntos en y", "Grid points along y, edges included (4 to 200). Example: 50.", "Puntos de malla en y, bordes incluidos (4 a 200). Ejemplo: 50.",
            required=False, default=50, min=4, max=MAX_GRID_2D),
          P("source", "expression", "Source f(x, y)", "Fuente f(x, y)", "Right-hand side of u_xx + u_yy = f, formula in x and y. 0 gives Laplace. Example: -2*pi^2*sin(pi*x)*sin(pi*y).",
            "Lado derecho de u_xx + u_yy = f, fórmula en x e y. 0 da Laplace. Ejemplo: -2*pi^2*sin(pi*x)*sin(pi*y).", required=False, default="0"),
          P("bc_left", "expression", "Left edge u(0, y)", "Borde izquierdo u(0, y)", "Value on the left edge, formula in y (x is 0). Example: y^2.", "Valor en el borde izquierdo, fórmula en y (x vale 0). Ejemplo: y^2.",
            required=False, default="0"),
          P("bc_right", "expression", "Right edge u(Lx, y)", "Borde derecho u(Lx, y)", "Value on the right edge, formula in y. Example: 1 + y^2.", "Valor en el borde derecho, fórmula en y. Ejemplo: 1 + y^2.",
            required=False, default="0"),
          P("bc_bottom", "expression", "Bottom edge u(x, 0)", "Borde inferior u(x, 0)", "Value on the bottom edge, formula in x. Example: x^2.", "Valor en el borde inferior, fórmula en x. Ejemplo: x^2.",
            required=False, default="0"),
          P("bc_top", "expression", "Top edge u(x, Ly)", "Borde superior u(x, Ly)", "Value on the top edge, formula in x. Example: x^2 + 1.", "Valor en el borde superior, fórmula en x. Ejemplo: x^2 + 1.",
            required=False, default="0")),
         _poisson, {"length_x": 1.0, "length_y": 1.0, "nx": 41, "ny": 41, "source": "4", "bc_left": "y^2", "bc_right": "1 + y^2", "bc_bottom": "x^2", "bc_top": "x^2 + 1"},
         dependencies=("numpy", "scipy", "sympy")),
]
