"""Explanations maths: KernelSHAP / permutation against brute-force Shapley values, budgets,
explanations of real fitted pipelines (classification and regression), PDP / ICE, importance."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from pycaret_server.xai import context as xc
from pycaret_server.xai import pdp as P
from pycaret_server.xai import shapley as S

# ───────────────────────────────────────────────────────────── brute force


def brute_shapley(f, x: np.ndarray, background: np.ndarray) -> np.ndarray:
    """Interventional Shapley values by enumerating every coalition."""
    m = len(x)

    def v(mask: tuple[int, ...]) -> float:
        hy = background.copy()
        for j in mask:
            hy[:, j] = x[j]
        return float(np.mean(f(hy)))

    phi = np.zeros(m)
    for j in range(m):
        others = [k for k in range(m) if k != j]
        for size in range(m):
            w = math.factorial(size) * math.factorial(m - size - 1) / math.factorial(m)
            for combo in itertools.combinations(others, size):
                phi[j] += w * (v((*combo, j)) - v(combo))
    return phi


def _nonlinear(z: np.ndarray) -> np.ndarray:
    z = np.asarray(z, dtype=float)
    return z[:, 0] * z[:, 1] + np.sin(z[:, 2]) + 0.5 * z[:, 3] ** 2 - z[:, 0]


@pytest.fixture
def toy() -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.RandomState(3)
    background = rng.normal(size=(12, 4)).astype(object)
    rows = rng.normal(size=(3, 4)).astype(object)
    return rows, background


def _big_budget() -> S.Budget:
    return S.Budget(max_evals=5_000_000, max_seconds=120)


def test_kernel_exact_enumeration_matches_brute_force(toy) -> None:
    rows, bg = toy
    res = S.explain_kernel(_nonlinear, rows, bg, _big_budget())
    for x, r in zip(rows, res, strict=True):
        assert r["exact"] and r["method"] == "kernel"
        want = brute_shapley(_nonlinear, np.asarray(x, dtype=float), np.asarray(bg, dtype=float))
        np.testing.assert_allclose(r["phi"], want, atol=1e-7)
        assert r["additivity_gap"] < 1e-9
        assert abs(r["base_value"] - float(np.mean(_nonlinear(bg)))) < 1e-12


def test_kernel_sampled_is_close_and_exactly_additive() -> None:
    rng = np.random.RandomState(0)
    m = 11
    weights = rng.normal(size=m)

    def f(z):
        z = np.asarray(z, dtype=float)
        return z @ weights + 0.3 * z[:, 0] * z[:, 1]

    bg = rng.normal(size=(8, m))
    x = rng.normal(size=(1, m))
    res = S.explain_kernel(f, x.astype(object), bg.astype(object), _big_budget(), n_samples=600)[0]
    assert not res["exact"]
    assert res["additivity_gap"] < 1e-8
    want = brute_shapley(f, x[0], bg)
    np.testing.assert_allclose(res["phi"], want, atol=0.05)


def test_kernel_linear_model_gives_weight_times_distance_from_mean() -> None:
    rng = np.random.RandomState(1)
    w = np.array([2.0, -1.0, 0.5])
    bg = rng.normal(size=(10, 3))
    x = np.array([[1.0, 2.0, -3.0]])

    def f(z):
        return np.asarray(z, dtype=float) @ w

    res = S.explain_kernel(f, x.astype(object), bg.astype(object), _big_budget())[0]
    np.testing.assert_allclose(res["phi"], w * (x[0] - bg.mean(axis=0)), atol=1e-9)


def test_permutation_is_additive_and_exact_for_additive_models(toy) -> None:
    rows, bg = toy

    def additive(z):
        z = np.asarray(z, dtype=float)
        return 3 * z[:, 0] - np.cos(z[:, 1]) + z[:, 2] + z[:, 3] ** 3

    res = S.explain_permutation(additive, rows, bg, _big_budget(), n_permutations=6)
    for x, r in zip(rows, res, strict=True):
        assert r["method"] == "permutation" and not r["exact"]
        assert r["additivity_gap"] < 1e-9
        want = brute_shapley(additive, np.asarray(x, dtype=float), np.asarray(bg, dtype=float))
        np.testing.assert_allclose(r["phi"], want, atol=1e-9)


def test_permutation_approximates_interactions(toy) -> None:
    rows, bg = toy
    r = S.explain_permutation(_nonlinear, rows[:1], bg, _big_budget(), n_permutations=40)[0]
    want = brute_shapley(_nonlinear, np.asarray(rows[0], dtype=float), np.asarray(bg, dtype=float))
    assert r["additivity_gap"] < 1e-9
    np.testing.assert_allclose(r["phi"], want, atol=0.35)


def test_kernel_coalitions_exact_and_sampled() -> None:
    masks, weights, exact = S.kernel_coalitions(4, 100, seed=0)
    assert exact and len(masks) == 2**4 - 2 and len(weights) == len(masks)
    assert not masks.all(axis=1).any() and masks.any(axis=1).all()
    sizes = masks.sum(axis=1)
    w1 = weights[sizes == 1][0]
    assert w1 == pytest.approx(3 / (4 * 1 * 3))
    m2, w2, ex2 = S.kernel_coalitions(12, 50, seed=0)
    assert not ex2 and len(m2) <= 50 and (w2 >= 1).all()
    # Paired sampling: every sampled coalition has its complement.
    keys = {z.tobytes() for z in m2}
    assert all((~z).tobytes() in keys for z in m2)
    again, _, _ = S.kernel_coalitions(12, 50, seed=0)
    np.testing.assert_array_equal(m2, again)


def test_budget_refuses_too_costly_and_slow_work(toy) -> None:
    rows, bg = toy
    with pytest.raises(S.ExplainError) as e:
        S.explain_kernel(_nonlinear, rows, bg, S.Budget(max_evals=50, max_seconds=60))
    assert e.value.code == "explain_too_costly" and e.value.params["max_evals"] == 50
    b = S.Budget(max_evals=10**9, max_seconds=0.0)
    b.started -= 1
    with pytest.raises(S.ExplainError) as e2:
        b.spend(1)
    assert e2.value.code == "explain_timeout"


def test_background_shrinks_to_fit_the_budget(toy) -> None:
    rows, bg = toy
    budget = S.Budget(max_evals=1500, max_seconds=60)
    res = S.explain_kernel(_nonlinear, rows[:1], bg, budget)[0]
    assert S.MIN_BACKGROUND <= res["background_rows"] < len(bg)
    assert budget.used <= 1500


def test_top_contributions_groups_the_rest() -> None:
    contrib = {"a": 0.5, "b": -2.0, "c": 0.1, "d": 0.05}
    out = S.top_contributions(contrib, {"a": 1, "b": "x", "c": None, "d": 2.5}, 2)
    assert [o["feature"] for o in out] == ["b", "a", "(other)"]
    assert out[0]["value"] == "x"
    assert out[-1]["contribution"] == pytest.approx(0.15) and out[-1]["features"] == 2
    assert sum(o["contribution"] for o in out) == pytest.approx(sum(contrib.values()))


# ───────────────────────────────────────────────────────────── fitted pipelines

NUM = ["income", "debt", "age", "customer_id"]


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 500
    income = rng.normal(50, 15, n)
    debt = rng.normal(20, 8, n)
    region = rng.choice(["north", "south", "east"], n)
    score = income - 1.5 * debt + np.where(region == "north", 8, 0) + rng.normal(0, 3, n)
    return pd.DataFrame(
        {
            "income": income.round(1),
            "debt": debt.round(1),
            "age": rng.integers(20, 70, n),
            "customer_id": np.arange(n),
            "region": region,
            "y": np.where(score > 25, "yes", "no"),
            "amount": (2 * income - debt + np.where(region == "north", 10, 0)).round(2),
        }
    )


def model_data(task: str = "classification") -> xc.ModelData:
    df = _frame()
    target = "y" if task == "classification" else "amount"
    df = df.drop(columns=["amount"] if task == "classification" else ["y"])
    X, y = df.drop(columns=[target]), df[target]
    pre = ColumnTransformer(
        [("n", StandardScaler(), NUM), ("c", OneHotEncoder(handle_unknown="ignore"), ["region"])]
    )
    est = LogisticRegression(max_iter=500) if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("m", est)]).fit(X, y)
    X_train, X_test, y_train, y_test = train_test_split(X, y, train_size=0.7, random_state=1)
    classes = [str(c) for c in pipe.classes_] if task == "classification" else None
    return xc.build_model_data(
        pipe=pipe,
        task=task,
        df=df,
        target=target,
        X_train=X_train,
        X_test=X_test,
        y_train=y_train,
        y_test=y_test,
        classes=classes,
        key=f"test:{task}",
    )


@pytest.fixture(scope="module")
def clf() -> xc.ModelData:
    return model_data("classification")


@pytest.fixture(scope="module")
def reg() -> xc.ModelData:
    return model_data("regression")


def test_model_data_holdout_and_background(clf) -> None:
    assert clf.task == "classification" and clf.features == list(clf.ctx.features)
    assert len(clf.X) == 150 and len(clf.y) == 150 and len(clf.X_train) == 350
    bg = clf.background(30, seed=0)
    assert bg.shape == (30, len(clf.features))
    np.testing.assert_array_equal(bg, clf.background(30, seed=0))


def test_output_fn_is_the_class_probability(clf) -> None:
    vals = clf.values()[:20]
    p_yes = xc.output_fn(clf.ctx, "yes")(vals)
    p_no = xc.output_fn(clf.ctx, "no")(vals)
    np.testing.assert_allclose(p_yes + p_no, 1.0, atol=1e-9)
    labels = xc.predict_labels(clf.ctx, vals)
    assert all((p > 0.5) == (lab == "yes") for p, lab in zip(p_yes, labels, strict=True))


def test_explain_classifier_rows_by_predicted_class(clf) -> None:
    rows = clf.values()[:6]
    res = S.explain(clf, rows, cls=None, method="kernel", budget=_big_budget())
    labels = [str(v) for v in xc.predict_labels(clf.ctx, rows)]
    assert [r["class"] for r in res] == labels
    for r in res:
        assert set(r["contributions"]) == set(clf.features)
        total = r["base_value"] + sum(r["contributions"].values())
        assert total == pytest.approx(r["value"], abs=1e-7)
        assert r["value"] >= 0.5 - 1e-9  # the predicted class has the larger probability


def test_explain_regression_linear_pipeline_matches_closed_form(reg) -> None:
    rows = reg.values()[:3]
    bg = reg.background(30, seed=0)
    res = S.explain(reg, rows, cls=None, method="kernel", budget=_big_budget(), background_rows=30)
    f = xc.output_fn(reg.ctx, None)
    j = reg.features.index("income")
    for x, r in zip(rows, res, strict=True):
        # A linear model in the raw income: phi = slope * (x - mean of the background).
        up = x.copy()
        up[j] = float(x[j]) + 1.0
        slope = float(f(np.array([up]))[0] - f(np.array([x]))[0])
        want = slope * (float(x[j]) - float(np.mean(bg[:, j].astype(float))))
        assert r["contributions"]["income"] == pytest.approx(want, abs=1e-6)
        assert r["base_value"] + sum(r["contributions"].values()) == pytest.approx(r["value"])


def test_explain_refuses_bad_class_and_method(clf) -> None:
    rows = clf.values()[:1]
    with pytest.raises(S.ExplainError) as e:
        S.explain(clf, rows, cls="maybe", budget=_big_budget())
    assert e.value.code == "explain_bad_class"
    with pytest.raises(S.ExplainError) as e2:
        S.explain(clf, rows, cls="yes", method="magic", budget=_big_budget())
    assert e2.value.code == "explain_bad_method"


def test_auto_without_tree_model_falls_back_to_kernel(clf) -> None:
    r = S.explain(clf, clf.values()[:1], cls="yes", method="auto", budget=_big_budget())[0]
    assert r["method"] == "kernel"


def test_tree_shap_matches_exact_kernel_when_available() -> None:
    pytest.importorskip("shap")
    from sklearn.ensemble import RandomForestRegressor

    rng = np.random.default_rng(1)
    n = 300
    df = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n), "c": rng.normal(size=n)})
    df["t"] = 2 * df.a - df.b * df.c + rng.normal(0, 0.1, n)
    X, y = df[["a", "b", "c"]], df["t"]
    pre = ColumnTransformer([("n", StandardScaler(), ["a", "b", "c"])])
    pipe = Pipeline([("pre", pre), ("m", RandomForestRegressor(n_estimators=10, random_state=0))])
    pipe.fit(X, y)
    Xtr, Xte, ytr, yte = train_test_split(X, y, random_state=0)
    md = xc.build_model_data(
        pipe=pipe, task="regression", df=df, target="t", X_train=Xtr, X_test=Xte,
        y_train=ytr, y_test=yte, classes=None,
    )  # fmt: skip
    rows = md.values()[:2]
    tree = S.explain(md, rows, cls=None, method="tree", budget=_big_budget(), background_rows=20)
    kern = S.explain(md, rows, cls=None, method="kernel", budget=_big_budget(), background_rows=20)
    if tree[0]["method"] != "tree":
        pytest.skip("this preprocessor's output names could not be mapped back")
    for t, k in zip(tree, kern, strict=True):
        for f in md.features:
            assert t["contributions"][f] == pytest.approx(k["contributions"][f], abs=1e-6)


# ───────────────────────────────────────────────────────────── PDP / ICE / importance


def test_pdp_of_a_linear_regression_is_a_straight_line(reg) -> None:
    out = P.partial_dependence(reg, "income", grid_points=10, ice_rows=5, budget=_big_budget())
    assert out["kind"] == "number" and len(out["grid"]) == 10 and len(out["pdp"]) == 10
    assert len(out["ice"]) == 5 and all(len(line) == 10 for line in out["ice"])
    g, y = np.array(out["grid"], dtype=float), np.array(out["pdp"], dtype=float)
    slopes = np.diff(y) / np.diff(g)
    assert np.allclose(slopes, slopes[0], rtol=1e-4) and slopes[0] > 0
    # Parallel ICE lines for an additive model.
    first = np.array(out["ice"][0], dtype=float)
    for line in out["ice"][1:]:
        assert np.allclose(np.diff(np.array(line, dtype=float)), np.diff(first), atol=1e-4)


def test_centered_ice_starts_at_zero_and_categories_use_choices(clf) -> None:
    out = P.partial_dependence(clf, "debt", cls="yes", centered=True, ice_rows=4, budget=_big_budget())
    assert out["class"] == "yes" and out["centered"]
    assert all(line[0] == 0 for line in out["ice"])
    cat = P.partial_dependence(clf, "region", budget=_big_budget())
    assert cat["kind"] == "choice" and set(cat["grid"]) == {"north", "south", "east"}
    assert cat["class"] == "yes"  # default: the last class


def test_pdp_two_way_and_errors(clf) -> None:
    out = P.partial_dependence_2d(clf, "income", "region", grid_points=5, budget=_big_budget())
    assert len(out["values"]) == len(out["grid"]) and len(out["values"][0]) == len(out["grid2"])
    with pytest.raises(S.ExplainError) as e:
        P.partial_dependence_2d(clf, "income", "income", budget=_big_budget())
    assert e.value.code == "explain_same_feature"
    with pytest.raises(S.ExplainError) as e2:
        P.partial_dependence(clf, "ghost", budget=_big_budget())
    assert e2.value.code == "explain_unknown_feature"
    with pytest.raises(S.ExplainError) as e3:
        P.partial_dependence(clf, "income", cls="maybe", budget=_big_budget())
    assert e3.value.code == "explain_bad_class"
    with pytest.raises(S.ExplainError) as e4:
        P.partial_dependence(clf, "income", budget=S.Budget(max_evals=10, max_seconds=10))
    assert e4.value.code == "explain_too_costly"


def test_grid_for_integer_and_flat_features() -> None:
    assert P.grid_for({"kind": "number", "min": 1, "max": 9, "p05": 1, "p95": 9, "integer": True}, 5) == [
        1, 3, 5, 7, 9,
    ]  # fmt: skip
    assert P.grid_for({"kind": "number", "min": 2, "max": 2, "p05": 2, "p95": 2}, 5) == [2.0]
    assert P.grid_for({"kind": "choice", "choices": ["a", "b", "c"]}, 2) == ["a", "b"]


def test_global_importance_ranks_the_drivers(reg) -> None:
    out = P.global_importance(reg, rows=20, budget=_big_budget(), method="kernel")
    names = [f["feature"] for f in out["features"]]
    assert names[0] == "income"  # 2 * income dominates the target
    assert sum(f["share"] for f in out["features"]) == pytest.approx(1.0, abs=1e-4)
    assert [f["mean_abs"] for f in out["features"]] == sorted(
        (f["mean_abs"] for f in out["features"]), reverse=True
    )
    assert out["rows"] == 20 and out["method"] == "kernel"
