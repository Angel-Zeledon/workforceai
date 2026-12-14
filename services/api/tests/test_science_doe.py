"""Pure tests of the design-of-experiments science tools (no DB, no app)."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from pycaret_server.science import runner
from pycaret_server.science.errors import ToolError
from pycaret_server.science.tools import doe as doe_mod

TOOLS = {t.id: t for t in doe_mod.TOOLS}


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


def scalars(res: dict) -> dict:
    out = {}
    for b in res["blocks"]:
        if b["type"] == "scalars":
            for it in b["items"]:
                lab = it["label"]["en"] if isinstance(it["label"], dict) else it["label"]
                out[lab] = it["value"]
    return out


def coded(res: dict) -> np.ndarray:
    rows = table(res, "Design (coded")["rows"]
    return np.array([r[3:] for r in rows], dtype=float)


def real(res: dict) -> np.ndarray:
    rows = table(res, "Design (real")["rows"]
    return np.array([r[3:] for r in rows], dtype=float)


def std_sorted(res: dict) -> np.ndarray:
    rows = table(res, "Design (coded")["rows"]
    rows = sorted(rows, key=lambda r: r[1])
    return np.array([r[3:] for r in rows], dtype=float)


def test_catalog_shape():
    ids = [t.id for t in doe_mod.TOOLS]
    assert len(ids) == len(set(ids)) and all(i.startswith("doe.") for i in ids)
    for t in doe_mod.TOOLS:
        assert t.area == "doe"
        for p in t.params:
            assert len(p.help["en"]) <= 320 and len(p.help["es"]) <= 320, (t.id, p.name)
            assert p.label["en"] and p.label["es"]


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_examples_run(tool):
    check_envelope(TOOLS[tool].run(TOOLS[tool].example))


def test_full_factorial_orthogonal_and_counts():
    res = run("doe.full_factorial", n_factors=3, randomize=False)
    X = coded(res)
    assert X.shape == (8, 3)
    assert np.allclose(X.T @ X, 8 * np.eye(3))
    assert res["metrics"]["n_runs"] == 8.0
    withc = run("doe.full_factorial", n_factors=3, replicates=2, n_center=3)
    assert withc["metrics"]["n_runs"] == 19.0
    three = run("doe.full_factorial", n_factors=2, levels_per_factor=3)
    assert three["metrics"]["n_runs"] == 9.0
    # real values from a table, with explicit levels
    t = {"columns": {"name": ["T", "P"], "low": [20, 1], "high": [40, 3], "levels": ["20 30 40", ""]}}
    r = run("doe.full_factorial", factors=t, randomize=False)
    assert r["metrics"]["n_runs"] == 6.0
    assert set(real(r)[:, 0]) == {20.0, 30.0, 40.0} and set(real(r)[:, 1]) == {1.0, 3.0}


def test_full_factorial_randomisation_is_seeded_permutation():
    a = run("doe.full_factorial", n_factors=3, seed=5)
    b = run("doe.full_factorial", n_factors=3, seed=5)
    c = run("doe.full_factorial", n_factors=3, seed=6)
    order = lambda r: [row[1] for row in table(r, "Design (real")["rows"]]  # noqa: E731
    assert order(a) == order(b) and sorted(order(a)) == list(range(1, 9)) and order(a) != order(c)


def test_fractional_2_4_1():
    res = run("doe.fractional_factorial", n_factors=4, generators="D=ABC", randomize=False)
    X = std_sorted(res)
    assert X.shape == (8, 4)
    assert np.allclose(X.T @ X, 8 * np.eye(4))
    assert np.allclose(X[:, 3], X[:, 0] * X[:, 1] * X[:, 2])
    s = scalars(res)
    assert s["Resolution"] == "IV" and s["Defining relation"] == "I = +ABCD"
    classes = [r[0] for r in table(res, "Alias structure")["rows"]]
    assert "A + BCD" in classes and "AB + CD" in classes and "AC + BD" in classes
    assert res["metrics"]["resolution"] == 4.0
    neg = run("doe.fractional_factorial", n_factors=4, generators="D=-ABC", randomize=False)
    assert "A − BCD" in [r[0] for r in table(neg, "Alias structure")["rows"]]


def test_fractional_defaults_and_resolutions():
    r5 = run("doe.fractional_factorial", n_factors=5, generators="D=AB, E=AC")
    assert r5["metrics"]["resolution"] == 3.0 and r5["metrics"]["n_runs"] == 8.0
    r6 = run("doe.fractional_factorial", n_factors=6, runs=16)
    assert r6["metrics"]["resolution"] == 4.0 and r6["metrics"]["n_runs"] == 16.0
    r7 = run("doe.fractional_factorial", n_factors=7, runs=8)
    assert r7["metrics"]["resolution"] == 3.0
    r5h = run("doe.fractional_factorial", n_factors=5)
    assert r5h["metrics"]["resolution"] == 5.0 and r5h["metrics"]["n_runs"] == 16.0
    for bad in ("D=ABD", "E=ABC", "D=AB, D=AC", "nonsense", "D=ABCD"):
        with pytest.raises(ToolError):
            run("doe.fractional_factorial", n_factors=4, generators=bad)


@pytest.mark.parametrize(("n", "k"), [(4, 3), (8, 7), (12, 11), (16, 15), (20, 19), (24, 23), (32, 31)])
def test_plackett_burman_orthogonal(n, k):
    res = run("doe.plackett_burman", n_factors=k, runs=n, randomize=False)
    X = coded(res)
    assert X.shape == (n, k)
    assert np.allclose(X.T @ X, n * np.eye(k))


def test_plackett_burman_errors_and_auto():
    assert run("doe.plackett_burman", n_factors=9)["metrics"]["screening_runs"] == 12.0
    with pytest.raises(ToolError):
        run("doe.plackett_burman", n_factors=11, runs=8)
    with pytest.raises(ToolError):
        run("doe.plackett_burman", n_factors=5, runs=10)


def test_box_behnken_counts():
    assert run("doe.box_behnken", n_factors=3, n_center=0)["metrics"]["n_runs"] == 12.0
    assert run("doe.box_behnken", n_factors=3, n_center=3)["metrics"]["n_runs"] == 15.0
    for k, runs in [(4, 24), (5, 40), (6, 48), (7, 56)]:
        assert run("doe.box_behnken", n_factors=k, n_center=0)["metrics"]["n_runs"] == float(runs)
    X = coded(run("doe.box_behnken", n_factors=3, n_center=0))
    assert set(np.unique(X)) == {-1.0, 0.0, 1.0}
    assert (np.count_nonzero(X, axis=1) == 2).all()
    assert (np.abs(X).sum(axis=0) == 8).all()
    X6 = coded(run("doe.box_behnken", n_factors=6, n_center=0))
    assert (np.count_nonzero(X6, axis=1) == 3).all()


def test_central_composite_alpha():
    rot2 = run("doe.central_composite", n_factors=2)
    assert rot2["metrics"]["alpha"] == pytest.approx(math.sqrt(2))
    rot3 = run("doe.central_composite", n_factors=3, n_center=6)
    assert rot3["metrics"]["alpha"] == pytest.approx(8 ** 0.25)
    assert rot3["metrics"]["n_runs"] == 8 + 6 + 6
    face = run("doe.central_composite", n_factors=3, design_type="face")
    assert face["metrics"]["alpha"] == 1.0
    assert np.abs(coded(face)).max() == 1.0
    circ = coded(run("doe.central_composite", n_factors=3, randomize=False))
    assert np.abs(circ).max() == pytest.approx(8 ** 0.25)
    ins = coded(run("doe.central_composite", n_factors=3, design_type="inscribed", randomize=False))
    assert np.abs(ins).max() == pytest.approx(1.0)
    orth = run("doe.central_composite", n_factors=3, alpha_mode="orthogonal", n_center=6)
    n_f, total = 8, 20
    assert orth["metrics"]["alpha"] == pytest.approx(math.sqrt((math.sqrt(n_f * total) - n_f) / 2))
    cus = run("doe.central_composite", n_factors=2, alpha_mode="custom", alpha=1.5)
    assert cus["metrics"]["alpha"] == 1.5
    half = run("doe.central_composite", n_factors=5, half_fraction=True, n_center=1)
    assert half["metrics"]["n_factorial"] == 16.0
    with pytest.raises(ToolError):
        run("doe.central_composite", n_factors=3, half_fraction=True)


def test_latin_hypercube_stratification():
    t = {"columns": {"name": ["a", "b", "c"], "low": [10, 0, -5], "high": [20, 1, 5]}}
    res = run("doe.latin_hypercube", factors=t, n_points=25, seed=3)
    assert res["metrics"]["stratified"] == 1.0
    X = real(res)
    assert X.shape == (25, 3)
    lows, highs = np.array([10, 0, -5.0]), np.array([20, 1, 5.0])
    assert (X >= lows).all() and (X <= highs).all()
    u = (X - lows) / (highs - lows)
    for j in range(3):
        assert sorted(np.floor(u[:, j] * 25).astype(int)) == list(range(25))
    opt = run("doe.latin_hypercube", n_factors=2, n_points=20, optimization="random-cd", seed=1)
    plain = run("doe.latin_hypercube", n_factors=2, n_points=20, seed=1)
    assert opt["metrics"]["stratified"] == 1.0
    assert opt["metrics"]["discrepancy"] <= plain["metrics"]["discrepancy"] * 1.5
    with pytest.raises(ToolError):
        run("doe.latin_hypercube", n_factors=2, n_points=10**6)


def test_sobol_bounds_and_balance():
    t = {"columns": {"name": ["a", "b"], "low": [100, -1], "high": [200, 1]}}
    res = run("doe.sobol_sequence", factors=t, n_points=32, seed=1)
    X = real(res)
    assert X.shape == (32, 2) and (X[:, 0] >= 100).all() and (X[:, 0] <= 200).all() and (X[:, 1] >= -1).all() and (X[:, 1] <= 1).all()
    assert abs(X[:, 0].mean() - 150) < 8
    assert not res["warnings"]
    assert run("doe.sobol_sequence", n_factors=2, n_points=20)["warnings"]


def test_d_optimal():
    lin = run("doe.d_optimal", n_factors=3, model="linear", n_runs=8, levels=2)
    assert lin["metrics"]["d_efficiency"] == pytest.approx(100.0, abs=1e-6)
    quad = run("doe.d_optimal", n_factors=2, model="quadratic", n_runs=9, levels=3, seed=2)
    assert quad["metrics"]["n_terms"] == 6.0 and quad["metrics"]["d_efficiency"] > 60
    with pytest.raises(ToolError):
        run("doe.d_optimal", n_factors=3, model="quadratic", n_runs=5)
    with pytest.raises(ToolError) as e:
        run("doe.d_optimal", n_factors=8, model="linear", levels=5, n_runs=20)
    assert e.value.code == "science_too_large"


def test_analyze_effects_example():
    t = TOOLS["doe.analyze_effects"]
    res = t.run(t.example)
    check_envelope(res)
    eff = {r[0]: r for r in table(res, "Coefficients")["rows"]}
    assert eff["A"][2] == pytest.approx(10.0, abs=0.4)
    assert eff["B"][2] == pytest.approx(6.0, abs=0.4)
    assert eff["C"][2] == pytest.approx(-4.0, abs=0.4)
    assert eff["A*B"][2] == pytest.approx(3.0, abs=0.4)
    assert abs(eff["A*C"][2]) < 0.6
    assert eff["A"][5] < 1e-6  # p value
    assert res["metrics"]["r2"] > 0.99
    anova = {r[0] if isinstance(r[0], str) else r[0]["en"]: r for r in table(res, "ANOVA")["rows"]}
    assert "Pure error" in anova and "Residual" in anova and "Total" in anova
    plots = [b["title"]["en"] for b in res["blocks"] if b["type"] == "plot"]
    assert "Pareto of effects" in plots and "Half-normal plot of effects" in plots


def test_analyze_effects_saturated_uses_lenth():
    # 2^3 with exact effects, saturated main+interactions plus ABC left out
    rows = [(a, b, c) for c in (-1, 1) for b in (-1, 1) for a in (-1, 1)]
    y = [20 + 4 * a + 2 * b + 0.1 * c + 1 * a * b + 0.05 * ((i * 7) % 5 - 2) for i, (a, b, c) in enumerate(rows)]
    d = {"columns": {"A": [r[0] for r in rows], "B": [r[1] for r in rows], "C": [r[2] for r in rows], "y": y}}
    res = run("doe.analyze_effects", data=d, factors=["A", "B", "C"], response="y", model="interactions")
    check_envelope(res)
    assert res["metrics"]["largest_abs_effect"] == pytest.approx(8.0, abs=0.2)


def test_analyze_quadratic_optimum():
    ccd = run("doe.central_composite", n_factors=2, design_type="face", n_center=4, randomize=False)
    X = real(ccd)
    y = 10 - (X[:, 0] - 0.3) ** 2 - 2 * (X[:, 1] + 0.2) ** 2 + 0.5 * X[:, 0]
    d = {"columns": {"a": X[:, 0].tolist(), "b": X[:, 1].tolist(), "y": y.tolist()}}
    res = run("doe.analyze_effects", data=d, factors="a, b", response="y", model="quadratic", goal="maximize")
    opt = [b for b in res["blocks"] if b["type"] == "table" and str(b["title"]["en"]).startswith("Predicted maximum")][0]
    # y = 10 - (a-0.3)^2 + 0.5a - 2(b+0.2)^2 -> a* = 0.3 + 0.25 = 0.55, b* = -0.2
    assert opt["rows"][0][2] == pytest.approx(0.55, abs=1e-6)
    assert opt["rows"][1][2] == pytest.approx(-0.2, abs=1e-6)
    stat = table(res, "Stationary point")
    assert stat["rows"][0][2] == pytest.approx(0.55, abs=1e-6)
    assert res["metrics"]["r2"] == pytest.approx(1.0)


def test_analyze_errors():
    d = {"columns": {"A": [1, 2, 1, 2], "B": [1, 1, 2, 2], "y": [1, 2, 3, 4]}}
    with pytest.raises(ToolError):
        run("doe.analyze_effects", data=d, factors="A, B", response="nope")
    with pytest.raises(ToolError):
        run("doe.analyze_effects", data=d, factors="A, B", response="y", model="quadratic")
    with pytest.raises(ToolError):
        run("doe.analyze_effects", data={"columns": {"A": [1, 1, 1], "y": [1, 2, 3]}}, factors="A", response="y")


def test_export_csv():
    res = run("doe.export", design={"columns": {"Run": [1, 2], "A": [-1, 1]}}, delimiter="semicolon")
    txt = [b for b in res["blocks"] if b["type"] == "text"][0]["text"]
    assert txt.splitlines()[0] == "Run;A" and txt.splitlines()[2] == "2;1"


def test_run_tool_in_child():
    res = runner.run_tool("doe.box_behnken", {"n_factors": 3}, seconds=30)
    assert res["metrics"]["n_runs"] == 15.0
