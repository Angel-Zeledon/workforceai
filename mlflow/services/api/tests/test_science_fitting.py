"""Pure tests of the curve-fitting science tools (no DB, no app)."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from pycaret_server.science import runner
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import fitting as fit_mod

TOOLS = {t.id: t for t in fit_mod.TOOLS}


def run(tool_id: str, **params):
    return TOOLS[tool_id].run(params)


def check_envelope(res: dict) -> None:
    assert isinstance(res["blocks"], list) and res["blocks"]
    json.dumps(res, allow_nan=False)
    for k, v in res["metrics"].items():
        assert isinstance(v, float) and math.isfinite(v), k


def table(res: dict, start: str) -> dict:
    for b in res["blocks"]:
        if b["type"] == "table" and str(b["title"]["en"]).startswith(start):
            return b
    raise AssertionError(start)


def data(x, y, sigma=None):
    cols = {"x": list(map(float, x)), "y": list(map(float, y))}
    if sigma is not None:
        cols["s"] = list(map(float, sigma))
    return {"columns": cols}


def params_of(res: dict) -> dict:
    return {r[0]: r for r in table(res, "Parameters")["rows"]}


def test_catalog_shape():
    ids = [t.id for t in fit_mod.TOOLS]
    assert len(ids) == len(set(ids)) and all(i.startswith("fitting.") for i in ids)
    for t in fit_mod.TOOLS:
        assert t.area == "fitting"
        for p in t.params:
            assert len(p.help["en"]) <= 320 and len(p.help["es"]) <= 320, (t.id, p.name)
            assert p.label["en"] and p.label["es"]


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_examples_run(tool):
    check_envelope(TOOLS[tool].run(TOOLS[tool].example))


def test_exp_decay_recovers_truth_inside_ci():
    rng = np.random.default_rng(11)
    x = np.linspace(0, 8, 40)
    y = 5.0 * np.exp(-0.7 * x) + rng.normal(0, 0.03, x.size)
    res = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="exp_decay")
    pr = params_of(res)
    for name, truth in (("A", 5.0), ("k", 0.7)):
        _, val, se, lo, hi, rel = pr[name][:6]
        assert abs(val - truth) < 4 * se
        assert lo < val < hi and se > 0 and rel > 0
    assert res["metrics"]["r2"] > 0.99 and res["metrics"]["param_k"] == pytest.approx(0.7, rel=0.05)
    titles = [b["title"]["en"] for b in res["blocks"] if b["type"] == "plot"]
    assert "Fit" in titles and "Residuals" in titles
    plot = [b for b in res["blocks"] if b["type"] == "plot" and b["title"]["en"] == "Fit"][0]
    assert any(s["kind"] == "band" for s in plot["series"])
    assert [b for b in res["blocks"] if b["type"] == "equation"][0]["latex"]
    assert table(res, "Covariance")["rows"] and table(res, "Correlation")["rows"]


def test_michaelis_menten_and_arrhenius():
    rng = np.random.default_rng(5)
    s = np.array([0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32], dtype=float)
    v = 10 * s / (2 + s) + rng.normal(0, 0.05, s.size)
    mm = run("fitting.curve_fit", data=data(s, v), x="x", y="y", model="michaelis_menten")
    pr = params_of(mm)
    assert pr["Vmax"][1] == pytest.approx(10, abs=4 * pr["Vmax"][2]) and pr["Km"][1] == pytest.approx(2, abs=4 * pr["Km"][2])
    T = np.linspace(300, 400, 11)
    k = 1e6 * np.exp(-5e4 / (8.314462618 * T)) * (1 + rng.normal(0, 0.005, T.size))
    ar = run("fitting.curve_fit", data=data(T, k), x="x", y="y", model="arrhenius")
    pa = params_of(ar)
    assert pa["Ea"][1] == pytest.approx(5e4, rel=0.02)
    assert pa["A"][1] == pytest.approx(1e6, rel=0.3)


@pytest.mark.parametrize(("model", "truth", "xs"), [
    ("gaussian", {"A": 3.0, "mu": 2.0, "sigma": 0.6}, np.linspace(0, 4, 60)),
    ("lorentzian", {"A": 3.0, "x0": 2.0, "gamma": 0.4}, np.linspace(0, 4, 80)),
    ("sigmoid", {"L": 4.0, "k": 3.0, "x0": 2.0, "b": 1.0}, np.linspace(0, 4, 50)),
    ("hill", {"Vmax": 5.0, "K": 2.0, "n": 2.0}, np.linspace(0.2, 8, 40)),
    ("langmuir", {"qmax": 4.0, "K": 0.8}, np.linspace(0.1, 10, 30)),
    ("exp_offset", {"A": 3.0, "k": 1.2, "C": 0.5}, np.linspace(0, 4, 40)),
    ("power", {"a": 2.0, "b": 1.5}, np.linspace(0.5, 5, 30)),
    ("sine_offset", {"A": 2.0, "f": 0.5, "phi": 0.3, "C": 1.0}, np.linspace(0, 6, 120)),
])
def test_library_models_recover(model, truth, xs):
    lib = fit_mod.fc.library()
    m = lib[model]
    y = np.asarray(m.func(xs, *[truth[n] for n in m.names]), dtype=float) + np.random.default_rng(2).normal(0, 0.01, xs.size)
    res = run("fitting.curve_fit", data=data(xs, y), x="x", y="y", model=model)
    pr = params_of(res)
    for n, t in truth.items():
        assert pr[n][1] == pytest.approx(t, rel=0.08, abs=0.05), (model, n)


def test_polynomial_and_linear():
    x = np.linspace(-2, 2, 25)
    y = 1 + 2 * x - 0.5 * x ** 2
    res = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="polynomial", degree=2)
    pr = params_of(res)
    assert pr["c0"][1] == pytest.approx(1, abs=1e-6) and pr["c1"][1] == pytest.approx(2, abs=1e-6) and pr["c2"][1] == pytest.approx(-0.5, abs=1e-6)
    lin = run("fitting.curve_fit", data=data(x, 3 * x + 1 + 0.01 * np.sin(5 * x)), x="x", y="y", model="linear")
    assert params_of(lin)["m"][1] == pytest.approx(3, abs=0.01)


def test_custom_formula_and_fixed_and_bounds():
    rng = np.random.default_rng(4)
    x = np.linspace(0, 5, 40)
    y = 2.5 * np.exp(-1.1 * x) + 0.4 + rng.normal(0, 0.01, x.size)
    res = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="custom", expression="a*exp(-b*x)+c")
    pr = params_of(res)
    assert set(pr) == {"a", "b", "c"}
    assert pr["a"][1] == pytest.approx(2.5, abs=4 * pr["a"][2]) and pr["b"][1] == pytest.approx(1.1, abs=4 * pr["b"][2])
    fx = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="custom", expression="a*exp(-b*x)+c", fixed="c=0.4", p0="a=2, b=1", bounds="b: 0, 5")
    pf = params_of(fx)
    assert pf["c"][1] == 0.4 and pf["c"][2] is None
    assert pf["b"][1] == pytest.approx(1.1, rel=0.03)
    assert fx["metrics"]["param_c"] == 0.4


def test_weighted_fit_reports_chi2():
    rng = np.random.default_rng(8)
    x = np.linspace(1, 10, 30)
    sig = 0.1 + 0.02 * x
    y = 2 * x + 1 + rng.normal(0, sig)
    res = run("fitting.curve_fit", data=data(x, y, sig), x="x", y="y", sigma="s", model="linear")
    assert 0.4 < res["metrics"]["reduced_chi2"] < 1.8
    assert params_of(res)["m"][1] == pytest.approx(2, abs=0.05)


def test_bootstrap_interval():
    rng = np.random.default_rng(3)
    x = np.linspace(0, 6, 40)
    y = 4 * np.exp(-0.5 * x) + rng.normal(0, 0.05, x.size)
    res = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="exp_decay", bootstrap=100, seed=9)
    t = table(res, "Parameters")
    assert len(t["columns"]) == 9
    row = [r for r in t["rows"] if r[0] == "k"][0]
    assert row[6] < 0.5 < row[7]
    again = run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="exp_decay", bootstrap=100, seed=9)
    assert table(again, "Parameters")["rows"] == t["rows"]
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=data(x, y), x="x", y="y", model="exp_decay", bootstrap=501)


def test_fit_errors_and_hostile_inputs():
    x = np.linspace(0, 5, 20)
    y = np.exp(-x)
    d = data(x, y)
    for expr in ("__import__('os').system('id')", "a*b*", "open('/etc/passwd')", "a**b**99999999"):
        with pytest.raises(ToolError) as e:
            run("fitting.curve_fit", data=d, x="x", y="y", model="custom", expression=expr)
        assert e.value.code in ("science_expression_invalid", "science_bad_input", "science_too_large")
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=d, x="x", y="y", model="custom", expression="a+b")  # no x
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=d, x="x", y="y", model="exp_decay", p0="zzz=1")
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=d, x="x", y="y", model="exp_decay", p0="A=__import__('os')")
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=d, x="x", y="y", model="exp_decay", bounds="k: 5, 1")
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=d, x="nope", y="y", model="exp_decay")
    with pytest.raises(ToolError):
        run("fitting.curve_fit", data=data([1, 2], [1, 2]), x="x", y="y", model="linear")
    with pytest.raises(ToolError) as e:
        run("fitting.curve_fit", data=data([1, 2, 3, 4], [1, 2, 3, 4]), x="x", y="y", model="polynomial", degree=5)
    assert e.value.code == "science_bad_input"
    with pytest.raises(ToolError) as e:
        run("fitting.curve_fit", data=data(-np.linspace(1, 5, 12), np.linspace(1, 3, 12)), x="x", y="y", model="custom", expression="a*log(x)+b")
    assert e.value.code == "science_numeric_failure" and "initial" in e.value.en.lower() and "iniciales" in e.value.es
    big = {"columns": {"x": list(range(25000)), "y": list(range(25000))}}
    with pytest.raises(ToolError) as e:
        run("fitting.curve_fit", data=big, x="x", y="y", model="linear")
    assert e.value.code == "science_too_large"


def test_compare_models_ranks_truth_first():
    rng = np.random.default_rng(6)
    s = np.array([0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32], dtype=float)
    v = 10 * s / (2 + s) + rng.normal(0, 0.03, s.size)
    res = run("fitting.compare_models", data=data(s, v), x="x", y="y", models="linear, polynomial:2, michaelis_menten, hill")
    rows = table(res, "Model ranking")["rows"]
    assert rows[0][0] in ("michaelis_menten", "hill")
    assert sum(r[8] for r in rows if r[8] is not None) == pytest.approx(1.0)
    assert [r[0] for r in rows].index("linear") > 0
    assert res["metrics"]["best_weight"] > 0.3
    with pytest.raises(ToolError):
        run("fitting.compare_models", data=data(s, v), x="x", y="y", models="")
    with pytest.raises(ToolError):
        run("fitting.compare_models", data=data(s, v), x="x", y="y", models="nonsense")


def test_global_fit_shares_rate():
    xs = np.linspace(0, 6, 30)
    rng = np.random.default_rng(1)
    a = 8 * np.exp(-0.5 * xs) + rng.normal(0, 0.02, xs.size)
    b = 3 * np.exp(-0.5 * xs) + rng.normal(0, 0.02, xs.size)
    d = {"columns": {"t": xs.tolist(), "A": a.tolist(), "B": b.tolist()}}
    res = run("fitting.global_fit", data=d, x="t", y_columns=["A", "B"], model="exp_decay", shared="k")
    rows = table(res, "Parameters")["rows"]
    k = [r for r in rows if r[0] == "k"]
    assert len(k) == 1 and k[0][2] == pytest.approx(0.5, abs=4 * k[0][3])
    amps = {r[1]: r[2] for r in rows if r[0] == "A"}
    assert amps["A"] == pytest.approx(8, rel=0.03) and amps["B"] == pytest.approx(3, rel=0.03)
    with pytest.raises(ToolError):
        run("fitting.global_fit", data=d, x="t", y_columns="A", model="exp_decay", shared="k")
    with pytest.raises(ToolError):
        run("fitting.global_fit", data=d, x="t", y_columns="A, B", model="exp_decay", shared="zzz")


def test_fit_peaks_example_values():
    t = TOOLS["fitting.fit_peaks"]
    res = t.run(t.example)
    rows = table(res, "Fitted peaks")["rows"]
    assert len(rows) == 2
    assert rows[0][1] == pytest.approx(3.0, abs=0.05) and rows[1][1] == pytest.approx(6.5, abs=0.05)
    assert rows[0][2] == pytest.approx(5.0, rel=0.05) and rows[1][2] == pytest.approx(3.0, rel=0.05)
    assert rows[0][3] == pytest.approx(0.8, rel=0.05) and rows[1][3] == pytest.approx(1.0, rel=0.05)
    assert rows[0][4] == pytest.approx(5 * 0.8 * math.sqrt(math.pi / (4 * math.log(2))), rel=0.05)
    assert sum(r[5] for r in rows) == pytest.approx(100.0)
    lor = run("fitting.fit_peaks", **{**t.example, "shape": "lorentzian"})
    assert len(table(lor, "Fitted peaks")["rows"]) == 2
    pv = run("fitting.fit_peaks", **{**t.example, "shape": "pseudo_voigt", "baseline": "constant"})
    assert len(table(pv, "Fitted peaks")["rows"]) == 2
    flat = {"columns": {"x": list(range(20)), "y": [1.0] * 20}}
    with pytest.raises(ToolError):
        run("fitting.fit_peaks", data=flat, x="x", y="y")


def test_predict():
    res = run("fitting.predict", model="michaelis_menten", parameters="Vmax=2, Km=0.5", x_values="0.5 1 2")
    ys = [r[1] for r in table(res, "Predictions")["rows"]]
    assert ys == pytest.approx([1.0, 4 / 3, 1.6])
    grid = run("fitting.predict", model="exp_decay", parameters="A=1, k=1", x_min=0, x_max=2, n_points=5)
    assert len(table(grid, "Predictions")["rows"]) == 5
    poly = run("fitting.predict", model="polynomial", degree=2, parameters="c0=1, c1=0, c2=2", x_values="3")
    assert table(poly, "Predictions")["rows"][0][1] == pytest.approx(19.0)
    with pytest.raises(ToolError):
        run("fitting.predict", model="michaelis_menten", parameters="Vmax=2", x_values="1")
    with pytest.raises(ToolError):
        run("fitting.predict", model="custom", expression="a*x", parameters="a=__import__('os')", x_values="1")


def test_calibration_inverse_prediction_matches_textbook():
    rng = np.random.default_rng(12)
    x = np.array([0, 1, 2, 4, 8, 16, 0, 1, 2, 4, 8, 16], dtype=float)
    y = 0.05 + 0.4 * x + rng.normal(0, 0.03, x.size)
    res = run("fitting.calibration_curve", data=data(x, y), x="x", y="y", unknowns="1.5, 3.0", replicates=2)
    n = x.size
    b, a = np.polyfit(x, y, 1)
    s = math.sqrt(((y - (a + b * x)) ** 2).sum() / (n - 2))
    sxx = ((x - x.mean()) ** 2).sum()
    rows = table(res, "Unknowns")["rows"]
    for row, y0 in zip(rows, (1.5, 3.0), strict=True):
        x0 = (y0 - a) / b
        u = s / abs(b) * math.sqrt(1 / 2 + 1 / n + (y0 - y.mean()) ** 2 / (b ** 2 * sxx))
        assert row[1] == pytest.approx(x0, rel=1e-9) and row[2] == pytest.approx(u, rel=1e-6)
    assert res["metrics"]["lod"] == pytest.approx(3.3 * s / b, rel=1e-9)
    assert res["metrics"]["loq"] == pytest.approx(10 * s / b, rel=1e-9)
    out = run("fitting.calibration_curve", data=data(x, y), x="x", y="y", unknowns="50")
    assert "EXTRAPOLATED" in str(table(out, "Unknowns")["rows"][0][6])
    assert out["warnings"]


def test_calibration_quadratic_and_weighting():
    x = np.array([0.5, 1, 2, 4, 8, 16, 32], dtype=float)
    y = 0.1 + 0.5 * x - 0.004 * x ** 2 + np.array([0.01, -0.01, 0.005, -0.004, 0.01, -0.02, 0.02])
    q = run("fitting.calibration_curve", data=data(x, y), x="x", y="y", kind="quadratic", weighting="1/x2", unknowns="5")
    row = table(q, "Unknowns")["rows"][0]
    assert 5 / 0.5 > row[1] > 5 and row[2] > 0
    with pytest.raises(ToolError):
        run("fitting.calibration_curve", data=data([0, 1, 2, 3], [0, 1, 2, 3]), x="x", y="y", weighting="1/x")
    with pytest.raises(ToolError):
        run("fitting.calibration_curve", data=data([1, 2, 3], [1, 2, 3]), x="x", y="y", kind="quadratic")


def test_run_tool_in_child():
    t = TOOLS["fitting.curve_fit"]
    res = runner.run_tool("fitting.curve_fit", t.example, seconds=30)
    assert res["metrics"]["r2"] > 0.99
    with pytest.raises(ToolError) as e:
        runner.run_tool("fitting.curve_fit", {**t.example, "model": "custom", "expression": "__import__('os')"}, seconds=30)
    assert e.value.code in ("science_expression_invalid", "science_bad_input")
