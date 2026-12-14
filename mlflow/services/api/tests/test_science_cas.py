"""Pure tests of the cas tools and the safe formula parser (no DB, no app)."""

from __future__ import annotations

import math
import time

import pytest

from pycaret_server.science import expr as E
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import cas

TOOLS = {t.id: t for t in cas.TOOLS}


def run(name: str, **params):
    return TOOLS[f"cas.{name}"].run(params)


def blocks(res, typ):
    return [b for b in res["blocks"] if b["type"] == typ]


def latex_all(res) -> str:
    return " ".join(b["latex"] for b in blocks(res, "equation"))


def sp():
    import sympy

    return sympy


# ---------------------------------------------------------------- catalog hygiene
def test_catalog_shape():
    ids = [t.id for t in cas.TOOLS]
    assert len(ids) == len(set(ids)) >= 12
    for t in cas.TOOLS:
        assert t.id.startswith("cas.") and t.area == "cas"
        for lang in ("en", "es"):
            assert t.title[lang] and t.summary[lang]
        for p in t.params:
            for lang in ("en", "es"):
                assert p.label[lang] and 0 < len(p.help[lang]) <= 320, (t.id, p.name, lang)


@pytest.mark.parametrize("tool", cas.TOOLS, ids=lambda t: t.id)
def test_examples_run(tool):
    res = tool.run(tool.example)
    assert isinstance(res["blocks"], list) and res["blocks"]
    for v in res["metrics"].values():
        assert isinstance(v, float) and math.isfinite(v)
    for b in res["blocks"]:
        if b["type"] == "equation":
            assert b["latex"] and "<math" in b["mathml"]


# ---------------------------------------------------------------- tools vs closed forms
def test_diff():
    s = sp()
    res = run("diff", expr="x^3", variables="x")
    assert s.simplify(s.sympify("3*x**2") - s.sympify(blocks(res, "equation")[0]["latex"].split("=")[-1].replace("^", "**").replace("{", "(").replace("}", ")").replace("\\", "x_") if False else "0")) == 0
    assert "3 x^{2}" in latex_all(res)
    res = run("diff", expr="x^3", variables="x", order=2)
    assert "6 x" in latex_all(res)
    res = run("diff", expr="x^2*y^3", variables="x, y", at="x=1, y=2")
    assert res["metrics"]["value_at_point"] == 2 * 1 * 3 * 4  # d2/dxdy = 6 x y^2


def test_integrate():
    res = run("integrate", expr="sin(x)", lower="0", upper="pi")
    assert res["metrics"]["value"] == pytest.approx(2.0)
    res = run("integrate", expr="exp(-x^2)", lower="-oo", upper="oo")
    assert res["metrics"]["value"] == pytest.approx(math.sqrt(math.pi))
    assert "x^{2}" in latex_all(run("integrate", expr="2*x"))
    with pytest.raises(ToolError) as ei:
        run("integrate", expr="x", lower="0")
    assert ei.value.code == "science_bad_input"


def test_limit_series():
    assert run("limit", expr="sin(x)/x", point="0")["metrics"]["value"] == 1.0
    assert run("limit", expr="1/x", point="0", direction="plus")["blocks"]
    assert "\\infty" in latex_all(run("limit", expr="1/x", point="0", direction="plus"))
    assert run("limit", expr="(1 + 1/x)^x", point="oo")["metrics"]["value"] == pytest.approx(math.e)
    res = run("series", expr="sin(x)", order=6)
    assert "\\frac{x^{5}}{120}" in latex_all(res)


def test_solve():
    res = run("solve", equations="x^2 - 4 = 0", variables="x")
    rows = blocks(res, "table")[0]["rows"]
    assert sorted(r[2] for r in rows) == ["-2", "2"]
    assert res["metrics"]["n_solutions"] == 2.0
    assert run("solve", equations="x^2 + 1 = 0")["metrics"]["n_solutions"] == 0.0
    assert run("solve", equations="x^2 + 1 = 0", domain="complex")["metrics"]["n_solutions"] == 2.0
    res = run("solve", equations="x + y = 3\nx - y = 1")
    vals = {r[1]: r[2] for r in blocks(res, "table")[0]["rows"]}
    assert vals == {"x": "2", "y": "1"}
    res = run("solve", equations="x^2 - 4 < 0")
    assert "(-2, 2)" in blocks(res, "text")[0]["text"]["en"]
    with pytest.raises(ToolError) as ei:
        run("solve", equations="a*x + b = 0 + c*y")
    assert ei.value.code == "science_bad_input"


def test_ode():
    res = run("ode", equation="y'' + y = 0", conditions="y(0) = 1\ny'(0) = 0", x_range="0, 6")
    assert "\\cos" in latex_all(res)
    plot = blocks(res, "plot")[0]
    xs, ys = plot["series"][0]["x"], plot["series"][0]["y"]
    assert all(abs(y - math.cos(x)) < 1e-9 for x, y in zip(xs, ys))
    res = run("ode", equation="diff(y(x), x) = -3*y(x)")
    assert "C_{1}" in latex_all(res)
    res = run("ode", equation="x' = -y\ny' = x", functions="x, y", variable="t", conditions="x(0)=1\ny(0)=0")
    assert "\\cos" in latex_all(res)
    with pytest.raises(ToolError):
        run("ode", equation="y' = ", conditions="")


def test_matrix():
    assert run("matrix", matrix="[[1,2],[3,4]]", operation="det")["metrics"]["det"] == -2.0
    inv = run("matrix", matrix="[[1,2],[3,4]]", operation="inverse")
    assert inv["blocks"][-1]["rows"] == [["-2", "1"], ["3/2", "-1/2"]]
    assert run("matrix", matrix="[[1,2],[2,4]]", operation="rank")["metrics"]["rank"] == 1.0
    ev = run("matrix", matrix="[[2,0],[0,3]]", operation="eigenvalues")
    assert sorted(r[0] for r in blocks(ev, "table")[0]["rows"]) == ["2", "3"]
    assert run("matrix", matrix="[[1,2],[2,4]]", operation="nullspace")["metrics"]["nullity"] == 1.0
    mul = run("matrix", matrix="[[1,2],[3,4]]", operation="multiply", matrix2="[[0,1],[1,0]]")
    assert mul["blocks"][-1]["rows"] == [[2, 1], [4, 3]]
    sol = run("matrix", matrix="[[2,1],[1,3]]", operation="solve", vector="[3,5]")
    assert [r[1] for r in blocks(sol, "table")[0]["rows"]] == ["4/5", "7/5"]
    run("matrix", matrix="[[1,2,3],[4,5,6]]", operation="transpose")
    with pytest.raises(ToolError) as ei:
        run("matrix", matrix="[[1,2],[2,4]]", operation="inverse")
    assert ei.value.code == "science_numeric_failure"
    with pytest.raises(ToolError) as ei:
        run("matrix", matrix="[[1,2,3],[4,5,6]]", operation="det")
    assert ei.value.code == "science_bad_input"


def test_evaluate_latex_simplify_factor_expand():
    res = run("evaluate", expr="sqrt(x^2 + y^2)", values="x=3, y=4", digits=10)
    assert res["metrics"]["value"] == 5.0
    res = run("evaluate", expr="pi", digits=30)
    assert "3.14159265358979323846264338328" in blocks(res, "scalars")[0]["items"][0]["value"]
    res = run("evaluate", expr="a + 1", values="b=2")
    assert res["warnings"]
    res = run("latex", formula="x + x", evaluate=False)
    assert "x + x" in res["blocks"][0]["latex"]
    assert "2 x" in run("latex", formula="x + x", evaluate=True)["blocks"][0]["latex"]
    assert "\\frac" in run("latex", formula="x^2/2 = a")["blocks"][0]["latex"]
    assert run("simplify", expr="sin(x)^2 + cos(x)^2")["blocks"][1]["latex"] == "1"
    assert run("simplify", expr="(x^2 - 1)/(x - 1)")["blocks"][1]["latex"] == "x + 1"
    assert "x^{3}" in latex_all(run("expand", expr="(x + 1)^3"))
    f = run("factor", expr="x^3 - x")
    assert f["blocks"][1]["latex"].count("x") >= 3
    assert blocks(f, "table")[0]["rows"]
    assert "\\frac" in latex_all(run("factor", expr="1/(x*(x+1))", method="apart"))


def test_plot_function():
    res = run("plot_function", expr="tan(x)\n1/x", x_min="-5", x_max="5", points=401)
    pl = blocks(res, "plot")[0]
    assert len(pl["series"]) == 2 and len(pl["series"][0]["x"]) == 401
    ys = pl["series"][1]["y"]
    assert None in ys or all(abs(v) < 1e12 for v in ys if v is not None)
    assert res["metrics"]["masked"] >= 1
    res = run("plot_function", expr="y = a*x^2", parameters="a=2", x_min="-1", x_max="1", points=11)
    assert blocks(res, "plot")[0]["series"][0]["y"][0] == pytest.approx(2.0)
    with pytest.raises(ToolError):
        run("plot_function", expr="x", points=5000)
    with pytest.raises(ToolError):
        run("plot_function", expr="x", x_min="3", x_max="1")


# ---------------------------------------------------------------- expr parser
def test_expr_basics():
    s = sp()
    x = s.Symbol("x")
    assert E.parse("2x^2 + 3(x+1)") == 2 * x**2 + 3 * (x + 1)
    assert E.parse("-x^2") == -(x**2)
    assert E.parse("2^3^2") == 512
    assert E.parse("0.1 + 0.2", exact=True) == s.Rational(3, 10)
    assert E.parse("5!") == 120
    assert E.parse("e") == s.E
    assert E.parse("e", symbols={"e": s.Symbol("e")}) == s.Symbol("e")
    assert E.parse("log(8, 2)") == 3
    assert E.parse("1/2x") == x / 2
    assert isinstance(E.parse("[[1,2],[3,4]]"), s.Matrix)
    assert E.parse_relation("x = 2") == s.Eq(x, 2)
    assert isinstance(E.parse_relation("x <= 2"), s.Le)
    assert E.parse("x", evaluate=False) == x
    assert str(E.parse("x + x", evaluate=False)) == "x + x"
    assert E.free_names(E.parse("a*b + sin(c)")) == ["a", "b", "c"]
    fn = E.to_callable(E.parse("x^2 + 1"), ["x"])
    assert fn(3.0) == 10.0
    with pytest.raises(ToolError):
        E.to_callable(E.parse("x + y"), ["x"])
    assert E.render(E.parse("x/2"))["latex"] == "\\frac{x}{2}"


def test_expr_undefined_functions_and_primes():
    s = sp()
    x = s.Symbol("x")
    y = s.Function("y")
    assert E.parse("y'' + y", functions=["y"], ivar="x") == y(x).diff(x, 2) + y(x)
    assert E.parse("y(0)", functions=["y"], ivar="x") == y(0)
    assert E.parse("y'(0)", functions=["y"], ivar="x") == y(x).diff(x).subs(x, 0)
    assert E.parse("diff(y(x), x, 2)", functions=["y"]) == y(x).diff(x, 2)
    assert E.parse("diff(x^3, x)") == 3 * x**2
    with pytest.raises(ToolError):
        E.parse("y'", functions=["y"])  # no independent variable
    with pytest.raises(ToolError):
        E.parse("y'")  # primes without a declared function
    with pytest.raises(ToolError):
        E.parse("y", functions=["sin"])  # invalid function name


HOSTILE = [
    "__import__('os').system('id')", "().__class__", "x.__class__.__bases__", "x.__class__", "[].__class__",
    "lambda: 1", "open('/etc/passwd')", "exec('1')", "x; y", "x@y", "$x", "`x`", "x{1}", "'a'", '"a"', "x if y else z",
    "9**9**9**9", "9^9^9^9", "(2^5000)^5000", "10^(10^10)", "10000!", "(2000!)!", "gamma(10^100)", "binomial(10^9, 5)",
    "[1,2]*100000000", "100000000*[1,2]", "[[1,2],[3,4]]^99999", "2^99999999", "x^99999", "1e999", "10^400000",
    "(" * 5000 + "x" + ")" * 5000, "-" * 5000 + "x", "+" * 5000 + "x", "x" + "!" * 5000 if False else "x" * 5000,
    "sin(" * 300 + "x" + ")" * 300, "diff(x, x, 99999)", "y'" , "x" + "+x" * 3000,
]


@pytest.mark.parametrize("text", HOSTILE, ids=lambda t: t[:30])
def test_expr_hostile_is_rejected_or_safe(text):
    t0 = time.time()
    try:
        E.parse(text)
    except ToolError as exc:
        assert exc.code == "science_expression_invalid"
    assert time.time() - t0 < 5


def test_expr_hostile_through_tools():
    t0 = time.time()
    for tool, key in (("simplify", "expr"), ("diff", "expr"), ("evaluate", "expr"), ("latex", "formula"), ("solve", "equations")):
        for bad in ("__import__('os')", "x.__class__", "9**9**9**9", "10000!"):
            with pytest.raises(ToolError) as ei:
                run(tool, **{key: bad})
            assert ei.value.code == "science_expression_invalid"
    with pytest.raises(ToolError) as ei:
        run("diff", expr="x", variables="__import__('os')")
    assert ei.value.code == "science_expression_invalid"
    with pytest.raises(ToolError):
        run("plot_function", expr="x.__class__")
    assert time.time() - t0 < 20


def test_symbol_validation():
    for ok in ("x", "k_1", "alpha", "α"):
        E.symbol(ok)
    for bad in ("", "1x", "x y", "x.y", "sin", "pi", "a" * 40, "x;"):
        with pytest.raises(ToolError):
            E.symbol(bad)


# ---------------------------------------------------------------- child path
def test_run_through_child():
    from pycaret_server.science import runner

    res = runner.run_tool("cas.diff", {"expr": "x^3", "variables": "x"}, seconds=30)
    assert "3 x^{2}" in latex_all(res)
    with pytest.raises(ToolError) as ei:
        runner.run_tool("cas.diff", {"expr": "__import__('os')"}, seconds=30)
    assert ei.value.code == "science_expression_invalid"
