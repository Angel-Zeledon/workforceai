"""Pure tests of the numeric tools (no DB, no app): closed forms, guards and error codes."""

from __future__ import annotations

import math

import pytest

from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import numeric

TOOLS = {t.id: t for t in numeric.TOOLS}


def run(name: str, **params):
    return TOOLS[f"numeric.{name}"].run(params)


def blocks(res, typ):
    return [b for b in res["blocks"] if b["type"] == typ]


def scalars(res):
    out = {}
    for b in blocks(res, "scalars"):
        for it in b["items"]:
            out[it["label"]["en"] if isinstance(it["label"], dict) else it["label"]] = it["value"]
    return out


def code(exc_info) -> str:
    return exc_info.value.code


# ---------------------------------------------------------------- catalog
def test_catalog_shape():
    ids = [t.id for t in numeric.TOOLS]
    assert len(ids) == len(set(ids)) >= 12
    for t in numeric.TOOLS:
        assert t.id.startswith("numeric.") and t.area == "numeric"
        for lang in ("en", "es"):
            assert t.title[lang] and t.summary[lang]
        for p in t.params:
            for lang in ("en", "es"):
                assert p.label[lang] and 0 < len(p.help[lang]) <= 320, (t.id, p.name, lang)
        names = [p.name for p in t.params]
        assert len(names) == len(set(names))
        assert set(t.example) <= set(names), (t.id, set(t.example) - set(names))


def test_importing_is_light():
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-c", "import sys; import pycaret_server.science.tools.numeric, pycaret_server.science.tools.cas; "
                          "print([m for m in ('numpy', 'scipy', 'sympy') if m in sys.modules])"], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def finite_tree(v):
    if isinstance(v, float):
        assert math.isfinite(v)
    elif isinstance(v, dict):
        for x in v.values():
            finite_tree(x)
    elif isinstance(v, list):
        for x in v:
            finite_tree(x)


@pytest.mark.parametrize("tool", numeric.TOOLS, ids=lambda t: t.id)
def test_examples_run(tool):
    res = tool.run(tool.example)
    assert isinstance(res["blocks"], list) and res["blocks"]
    for v in res["metrics"].values():
        assert isinstance(v, float) and math.isfinite(v)
    finite_tree(res["blocks"])


# ---------------------------------------------------------------- ODE
def test_ode_ivp_decay_matches_exp():
    res = run("ode_ivp", states="y", equations="-k*y", initial=[1], parameters="k=2", t_end=2, rtol=1e-9, atol=1e-12, points=21)
    plot = blocks(res, "plot")[0]
    ts, ys = plot["series"][0]["x"], plot["series"][0]["y"]
    assert all(abs(y - math.exp(-2 * t)) < 1e-6 for t, y in zip(ts, ys))
    assert res["metrics"]["final_y"] == pytest.approx(math.exp(-4), rel=1e-6)


def test_ode_ivp_named_lines_stiff_and_event():
    res = run("ode_ivp", states="x, v", equations="v' = -x\nx' = v", initial="1, 0", t_end="2*pi", method="DOP853", rtol=1e-10, atol=1e-12)
    assert res["metrics"]["final_x"] == pytest.approx(1.0, abs=1e-6)
    stiff = run("ode_ivp", states="y", equations="-1000*(y - cos(t))", initial=[0], t_end=1, method="Radau")
    assert stiff["metrics"]["final_y"] == pytest.approx(math.cos(1), abs=2e-3)
    ev = run("ode_ivp", states="y", equations="-y", initial=[1], t_end=10, event="y - 0.5")
    assert ev["metrics"]["event_time"] == pytest.approx(math.log(2), abs=1e-4)


def test_ode_ivp_errors_and_budget():
    with pytest.raises(ToolError) as ei:
        run("ode_ivp", states="x, y", equations="x", initial=[1, 2], t_end=1)
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("ode_ivp", states="y", equations="__import__('os')", initial=[1], t_end=1)
    assert code(ei) == "science_expression_invalid"
    with pytest.raises(ToolError) as ei:
        run("ode_ivp", states="y", equations="-y + z", initial=[1], t_end=1)
    assert code(ei) == "science_expression_invalid"
    with pytest.raises(ToolError) as ei:
        run("ode_ivp", states="y", equations="-y", initial=[1, 2], t_end=1)
    assert code(ei) == "science_bad_input"
    # finite-time blow-up: partial result plus a warning, or a coded failure; never a traceback
    try:
        res = run("ode_ivp", states="y", equations="y^2", initial=[1], t_end=5)
        assert res["warnings"] or res["metrics"]["final_y"] > 1e6
    except ToolError as exc:
        assert exc.code == "science_numeric_failure"


def test_ode_bvp_sine():
    res = run("ode_bvp", states="y, v", equations="v\n-y", boundary="y_a = 0\ny_b = 1", x_end="pi/2", tol=1e-8)
    series = blocks(res, "plot")[0]["series"][0]
    assert max(abs(y - math.sin(x)) for x, y in zip(series["x"], series["y"])) < 1e-5
    assert res["metrics"]["converged"] == 1.0
    with pytest.raises(ToolError) as ei:
        run("ode_bvp", states="y, v", equations="v\n-y", boundary="y_a = 0", x_end=1)
    assert code(ei) == "science_bad_input"


# ---------------------------------------------------------------- PDE
def test_heat_matches_analytic_decay():
    res = run("pde_heat_1d", alpha=0.1, length=1, t_end=0.5, nx=100, nt=200, initial="sin(pi*x)")
    hm = blocks(res, "heatmap")[0]
    x, t, z = hm["x"], hm["y"], hm["z"]
    decay = math.exp(-0.1 * math.pi**2 * t[-1])
    assert t[-1] == pytest.approx(0.5)
    assert max(abs(z[-1][i] - decay * math.sin(math.pi * x[i])) for i in range(len(x))) < 5e-4


def test_heat_neumann_conserves_mean_and_source_and_errors():
    res = run("pde_heat_1d", alpha=0.05, length=2, t_end=1, nx=80, nt=100, initial="1 + cos(pi*x)", left_bc="neumann", right_bc="neumann")
    assert res["metrics"]["u_mean_final"] == pytest.approx(1.0, abs=1e-3)
    res = run("pde_heat_1d", alpha=0.1, length=1, t_end=1, nx=50, nt=100, initial="0", source="sin(pi*x)")
    assert res["metrics"]["u_max_final"] > 0.05
    with pytest.raises(ToolError) as ei:
        run("pde_heat_1d", nx=100000, initial="x")
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("pde_heat_1d", initial="x.__class__")
    assert code(ei) == "science_expression_invalid"


def test_wave_standing_wave_and_cfl_error():
    res = run("pde_wave_1d", c=1, length=1, t_end=0.25, nx=200, nt=400, initial="sin(pi*x)")
    hm = blocks(res, "heatmap")[0]
    exact = math.cos(math.pi * 0.25)
    assert max(abs(hm["z"][-1][i] - exact * math.sin(math.pi * hm["x"][i])) for i in range(len(hm["x"]))) < 2e-3
    assert res["metrics"]["energy_drift"] < 0.02
    with pytest.raises(ToolError) as ei:
        run("pde_wave_1d", c=1, length=1, t_end=1, nx=200, nt=10, initial="sin(pi*x)")
    assert code(ei) == "science_numeric_failure"
    assert "CFL" in ei.value.en and ei.value.params["min_steps"] >= 200


def test_advection_diffusion_gaussian():
    res = run("pde_advection_diffusion_1d", velocity=1, diffusivity=0.01, scheme="central", length=4, t_end=1, nx=400,
              initial="exp(-(x - 1)^2/0.08)", right_bc="neumann")
    hm = blocks(res, "heatmap")[0]
    s0, s2 = 0.04, 0.04 + 2 * 0.01 * 1.0
    err = max(abs(hm["z"][-1][i] - math.sqrt(s0 / s2) * math.exp(-((hm["x"][i] - 2) ** 2) / (2 * s2))) for i in range(len(hm["x"])))
    assert err < 5e-3
    up = run("pde_advection_diffusion_1d", velocity=1, diffusivity=0.001, scheme="upwind", length=4, t_end=1, nx=200, initial="exp(-(x - 1)^2/0.08)", right_bc="neumann")
    assert up["warnings"]  # numerical diffusion
    assert up["metrics"]["mass_final"] == pytest.approx(up["metrics"]["mass_initial"], rel=2e-2)
    cen = run("pde_advection_diffusion_1d", velocity=1, diffusivity=0.001, scheme="central", length=4, t_end=1, nx=100, initial="x")
    assert any("Peclet" in w["en"] for w in cen["warnings"])
    with pytest.raises(ToolError) as ei:
        run("pde_advection_diffusion_1d", velocity=1, diffusivity=0.01, scheme="upwind", length=4, t_end=1, nx=200, nt=5, initial="x")
    assert code(ei) == "science_numeric_failure"
    with pytest.raises(ToolError) as ei:
        run("pde_advection_diffusion_1d", velocity=1, diffusivity=0.0, scheme="central", initial="x")
    assert code(ei) == "science_numeric_failure"
    with pytest.raises(ToolError) as ei:
        run("pde_advection_diffusion_1d", velocity=1, diffusivity=1000, scheme="upwind", length=10, t_end=1000, nx=2000, initial="x")
    assert code(ei) == "science_too_large"


def test_poisson_known_solutions():
    res = run("poisson_2d", nx=21, ny=21, source="4", bc_left="y^2", bc_right="1 + y^2", bc_bottom="x^2", bc_top="x^2 + 1")
    hm = blocks(res, "heatmap")[0]
    assert max(abs(hm["z"][j][i] - (hm["x"][i] ** 2 + hm["y"][j] ** 2)) for j in range(21) for i in range(21)) < 1e-8
    res = run("poisson_2d", nx=60, ny=60, source="-2*pi^2*sin(pi*x)*sin(pi*y)")
    hm = blocks(res, "heatmap")[0]
    assert res["metrics"]["u_center"] == pytest.approx(math.sin(math.pi * hm["x"][30]) * math.sin(math.pi * hm["y"][30]), abs=2e-3)
    big = run("poisson_2d", nx=200, ny=200, source="1")
    assert big["metrics"]["u_min"] < 0
    with pytest.raises(ToolError) as ei:
        run("poisson_2d", nx=201, ny=10)
    assert code(ei) == "science_bad_input"


# ---------------------------------------------------------------- optimisation
def test_optimize_rosenbrock_all_methods():
    for method in ("L-BFGS-B", "SLSQP", "Nelder-Mead"):
        res = run("optimize", objective="(1 - x)^2 + 100*(y - x^2)^2", variables="x, y", start=[-1.2, 1], method=method, max_iter=2000, tol=1e-12)
        assert res["metrics"]["x_x"] == pytest.approx(1.0, abs=2e-3), method
        assert res["metrics"]["x_y"] == pytest.approx(1.0, abs=4e-3), method
    res = run("optimize", objective="(1 - x)^2 + 100*(y - x^2)^2", variables="x, y", bounds="x: -2, 2\ny: -2, 2", method="differential_evolution")
    assert res["metrics"]["x_x"] == pytest.approx(1.0, abs=1e-3)
    assert blocks(res, "heatmap")


def test_optimize_constraints_bounds_maximize_and_errors():
    res = run("optimize", objective="x^2 + y^2", variables="x, y", start=[2, 2], constraints="x + y >= 1")
    assert res["metrics"]["x_x"] == pytest.approx(0.5, abs=1e-5) and res["metrics"]["x_y"] == pytest.approx(0.5, abs=1e-5)
    res = run("optimize", objective="(x - 3)^2", variables="x", bounds="x: 0, 2")
    assert res["metrics"]["x_x"] == pytest.approx(2.0, abs=1e-6)
    assert blocks(res, "plot")
    res = run("optimize", objective="-(x - 1)^2 + 5", variables="x", sense="maximize", start=[0])
    assert res["metrics"]["objective"] == pytest.approx(5.0) and res["metrics"]["x_x"] == pytest.approx(1.0, abs=1e-5)
    res = run("optimize", objective="x^2 + y^2", variables="x, y", start=[2, 2], constraints="x + y >= 1", method="L-BFGS-B")
    assert res["warnings"]
    with pytest.raises(ToolError) as ei:
        run("optimize", objective="x^2", variables="x", method="differential_evolution")
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("optimize", objective="x^2 + z", variables="x")
    assert code(ei) == "science_expression_invalid"
    with pytest.raises(ToolError) as ei:
        run("optimize", objective="x", variables="x", start=[1, 2])
    assert code(ei) == "science_bad_input"


def test_linprog_textbook_and_failures():
    res = run("linprog", c=[5, 4], sense="maximize", A_ub="[[6, 4], [1, 2]]", b_ub=[24, 6], names="x, y")
    assert res["metrics"]["objective"] == pytest.approx(21.0)
    assert res["metrics"]["x_x"] == pytest.approx(3.0) and res["metrics"]["x_y"] == pytest.approx(1.5)
    rows = blocks(res, "table")[1]["rows"]
    assert [round(r[5], 6) for r in rows] == [0.75, 0.5]
    assert all(abs(r[4]) < 1e-9 for r in rows)
    res = run("linprog", c=[1, 1], A_eq="[[1, 2]]", b_eq=[4], bounds="0, oo")
    assert res["metrics"]["objective"] == pytest.approx(2.0)
    with pytest.raises(ToolError) as ei:
        run("linprog", c=[1, 1], A_ub=[[1, 1]], b_ub=[-1])
    assert code(ei) == "science_numeric_failure" and "infeasible" in ei.value.en
    with pytest.raises(ToolError) as ei:
        run("linprog", c=[-1, 0], A_ub=[[0, 1]], b_ub=[1])
    assert code(ei) == "science_numeric_failure" and "unbounded" in ei.value.en
    with pytest.raises(ToolError) as ei:
        run("linprog", c=[1, 1], A_ub=[[1, 1, 1]], b_ub=[1])
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("linprog", c=[1, 1])
    assert code(ei) == "science_bad_input"


def test_root_find():
    for kw in ({"method": "brentq", "bracket": [0, 1]}, {"method": "newton", "start": [0.5]}, {"method": "bisect", "bracket": "0, 1"}, {}):
        res = run("root_find", equations="cos(x) = x", variables="x", **kw)
        assert res["metrics"]["root"] == pytest.approx(0.7390851332151607, abs=1e-9), kw
    res = run("root_find", equations="sin(x)", bracket=[0.5, 10], all_roots=True)
    assert [round(r[1], 6) for r in blocks(res, "table")[0]["rows"]] == [round(k * math.pi, 6) for k in (1, 2, 3)]
    res = run("root_find", equations="x^2 + y^2 = 4\nx = y", variables="x, y", start=[1, 1])
    assert res["metrics"]["x_x"] == pytest.approx(math.sqrt(2)) and res["metrics"]["converged"] == 1.0
    res = run("root_find", equations="a*x - 6", variables="x", parameters="a=3", start=[1])
    assert res["metrics"]["root"] == pytest.approx(2.0)
    with pytest.raises(ToolError) as ei:
        run("root_find", equations="x^2 + 1", method="brentq", bracket=[0, 1])
    assert code(ei) == "science_numeric_failure"
    with pytest.raises(ToolError) as ei:
        run("root_find", equations="x^2 - 2", method="brentq")
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("root_find", equations="x + y", variables="x, y")
    assert code(ei) == "science_bad_input"


def test_integrate_numeric():
    res = run("integrate_numeric", expr="sin(x)", lower="0", upper="pi")
    assert res["metrics"]["value"] == pytest.approx(2.0) and res["metrics"]["error_estimate"] < 1e-8
    res = run("integrate_numeric", expr="exp(-x^2)", lower="-oo", upper="oo")
    assert res["metrics"]["value"] == pytest.approx(math.sqrt(math.pi))
    res = run("integrate_numeric", expr="a*x", lower=0, upper=2, parameters="a=3")
    assert res["metrics"]["value"] == pytest.approx(6.0)
    res = run("integrate_numeric", expr="abs(x - 1)", lower=0, upper=3, breakpoints=[1])
    assert res["metrics"]["value"] == pytest.approx(2.5)
    res = run("integrate_numeric", mode="table", x=[0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0], y=[v * v for v in (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)])
    assert res["metrics"]["simpson"] == pytest.approx(1 / 3, abs=1e-12) and res["metrics"]["trapezoid"] == pytest.approx(1 / 3, abs=2e-3)
    with pytest.raises(ToolError) as ei:
        run("integrate_numeric", expr="1/x", lower=-1, upper=1)
    assert code(ei) in ("science_numeric_failure",)
    with pytest.raises(ToolError) as ei:
        run("integrate_numeric", mode="table", x=[0, 1, 2], y=[1, 2])
    assert code(ei) == "science_bad_input"
    with pytest.raises(ToolError) as ei:
        run("integrate_numeric", expr="x", lower="__import__('os')", upper=1)
    assert code(ei) == "science_expression_invalid"


def test_sensitivity():
    res = run("sensitivity", expr="a*b^2", values="a=2, b=3", delta_pct=10)
    rows = {r[0]: r for r in blocks(res, "table")[0]["rows"]}
    assert rows["a"][3] == pytest.approx(1.0, abs=1e-6) and rows["b"][3] == pytest.approx(2.0, abs=1e-6)
    assert rows["b"][2] == pytest.approx(12.0, abs=1e-4)
    assert rows["a"][5] == pytest.approx(2 * 9 * 0.1)
    assert [r[0] for r in blocks(res, "table")[0]["rows"]][0] == "b"
    assert blocks(res, "plot")[0]["series"][0]["kind"] == "bar"
    res = run("sensitivity", expr="a*b^2", values="a=2, b=3", parameters="a")
    assert len(blocks(res, "table")[0]["rows"]) == 1
    with pytest.raises(ToolError) as ei:
        run("sensitivity", expr="a*b", values="a=2")
    assert code(ei) == "science_expression_invalid"
    with pytest.raises(ToolError) as ei:
        run("sensitivity", expr="a", values="a=2", parameters="z")
    assert code(ei) == "science_bad_input"


def test_interpolate():
    xs = [0, 0.5, 1, 1.5, 2, 2.5, 3]
    ys = [math.sin(v) for v in xs]
    res = run("interpolate", x=xs, y=ys, method="cubic", xq=[0.25, 1.75])
    vals = blocks(res, "table")[0]["rows"]
    assert vals[0][1] == pytest.approx(math.sin(0.25), abs=2e-3) and vals[1][1] == pytest.approx(math.sin(1.75), abs=2e-3)
    assert res["metrics"]["max_data_error"] < 1e-12
    assert res["metrics"]["integral"] == pytest.approx(1 - math.cos(3), abs=2e-3)
    for m in ("linear", "natural", "pchip", "akima"):
        assert run("interpolate", x=xs, y=ys, method=m)["metrics"]["max_data_error"] < 1e-12
    with pytest.raises(ToolError) as ei:
        run("interpolate", x=xs, y=ys, xq=[5])
    assert code(ei) == "science_bad_input"
    assert run("interpolate", x=xs, y=ys, xq=[5], extrapolate=True)["warnings"]
    with pytest.raises(ToolError) as ei:
        run("interpolate", x=[0, 0, 1], y=[1, 2, 3])
    assert code(ei) == "science_bad_input"


# ---------------------------------------------------------------- child path
def test_run_through_child():
    from pycaret_server.science import runner

    res = runner.run_tool("numeric.root_find", {"equations": "cos(x) = x", "bracket": [0, 1]}, seconds=30)
    assert res["metrics"]["root"] == pytest.approx(0.7390851332151607, abs=1e-9)
    with pytest.raises(ToolError) as ei:
        runner.run_tool("numeric.root_find", {"equations": "x.__class__"}, seconds=30)
    assert ei.value.code == "science_expression_invalid"
