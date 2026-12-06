"""What-if maths on a small fitted pipeline: reasons, ICE line, bounded search, protected columns."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from pycaret_server.errors import ApiError
from pycaret_server.whatif import columns as cols
from pycaret_server.whatif import engine

NUM = ["income", "debt", "age", "customer_id"]


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 600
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


def _context(task: str = "classification") -> engine.Context:
    df = _frame()
    target = "y" if task == "classification" else "amount"
    drop = ["amount"] if task == "classification" else ["y"]
    df = df.drop(columns=drop)
    X, y = df.drop(columns=[target]), df[target]
    pre = ColumnTransformer(
        [("n", StandardScaler(), NUM), ("c", OneHotEncoder(handle_unknown="ignore"), ["region"])]
    )
    model = LogisticRegression(max_iter=500) if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("m", model)]).fit(X, y)
    _, X_test, _, y_test = train_test_split(X, y, train_size=0.7, random_state=1)
    classes = [str(c) for c in pipe.classes_] if task == "classification" else None
    return engine.build_context(
        pipe=pipe, task=task, df=df, target=target, X_test=X_test, y_test=y_test, classes=classes
    )


@pytest.fixture(scope="module")
def clf() -> engine.Context:
    return _context("classification")


@pytest.fixture(scope="module")
def reg() -> engine.Context:
    return _context("regression")


def _declined_row(ctx: engine.Context) -> dict:
    row = dict(ctx.reference)
    row.update(income=30.0, debt=30.0, region="south", age=40, customer_id=5)
    return engine.coerce_row(ctx, row)


# ------------------------------------------------------------------ protected / id columns


@pytest.mark.parametrize(
    "name", ["age", "Age", "sex", "gender", "Genero", "edad", "marital_status", "raza", "birthDate"]
)
def test_protected_names(name):
    assert cols.is_protected_name(name)


@pytest.mark.parametrize("name", ["page", "image", "usage", "average", "income", "message_count"])
def test_ordinary_names_are_not_protected(name):
    assert not cols.is_protected_name(name)


@pytest.mark.parametrize("name", ["id", "customer_id", "CustomerID", "uuid", "row_index", "dni"])
def test_id_names(name):
    assert cols.is_id_name(name)
    assert not cols.is_id_name("paid")


def test_id_like_data():
    assert cols.looks_like_id(pd.Series(range(100)))
    assert not cols.looks_like_id(pd.Series(np.random.default_rng(1).normal(size=100)))
    assert cols.looks_like_id(pd.Series([f"u{i}" for i in range(100)]))
    assert not cols.looks_like_id(pd.Series(["a", "b"] * 50))


def test_profiles_flag_blocked_columns(clf):
    flags = {f: clf.profiles[f]["blocked"] for f in clf.features}
    assert flags == {"income": None, "debt": None, "age": "protected", "customer_id": "id", "region": None}
    assert clf.profiles["region"]["choices"] == ["east", "north", "south"] or set(
        clf.profiles["region"]["choices"]
    ) == {"east", "north", "south"}
    assert len(clf.samples) == engine.SAMPLE_ROWS


# ------------------------------------------------------------------ rows


def test_coerce_row_fills_and_validates(clf):
    row = engine.coerce_row(clf, {"income": "42.5"})
    assert row["income"] == 42.5 and row["region"] == clf.reference["region"]
    with pytest.raises(ApiError) as e:
        engine.coerce_row(clf, {"income": "lots"})
    assert e.value.code == "whatif_bad_value"
    with pytest.raises(ApiError) as e:
        engine.coerce_row(clf, {"nope": 1})
    assert e.value.code == "whatif_unknown_feature"
    with pytest.raises(ApiError) as e:
        engine.coerce_row(clf, {f"k{i}": 1 for i in range(engine.MAX_ROW_KEYS + 1)})
    assert e.value.code == "whatif_row_too_large"
    with pytest.raises(ApiError):
        engine.coerce_row(clf, [1, 2])
    # The target in the row is ignored, not an error.
    assert "y" not in engine.coerce_row(clf, {"y": "yes"})


# ------------------------------------------------------------------ predict + reasons


def test_predict_gives_reasons_that_make_sense(clf):
    out = engine.predict_row(clf, _declined_row(clf))
    assert out["prediction"] == "no"
    assert abs(sum(out["probabilities"].values()) - 1) < 1e-6
    names = [r["feature"] for r in out["reasons"]]
    assert len(names) <= engine.N_REASONS
    assert names[0] in ("income", "debt")
    assert all(abs(a["effect"]) >= abs(b["effect"]) for a, b in zip(out["reasons"], out["reasons"][1:], strict=False))
    # Low income pushes toward "no": the model's prediction for the typical income is less sure.
    income = next(r for r in out["reasons"] if r["feature"] == "income")
    assert income["effect"] > 0


def test_regression_prediction_and_reasons(reg):
    row = engine.coerce_row(reg, {"income": 80, "debt": 5, "region": "north"})
    out = engine.predict_row(reg, row)
    assert out["probabilities"] is None
    assert out["prediction"] == pytest.approx(2 * 80 - 5 + 10, abs=1.5)
    assert out["reasons"][0]["feature"] == "income" and out["reasons"][0]["effect"] > 0


# ------------------------------------------------------------------ sensitivity


def test_sensitivity_line(clf):
    row = _declined_row(clf)
    out = engine.sensitivity(clf, row, "income", "yes")
    xs = [p["x"] for p in out["points"]]
    assert xs == sorted(xs) and 30.0 in xs and len(xs) <= engine.SENSITIVITY_POINTS + 1
    scores = [p["score"] for p in out["points"]]
    assert scores[-1] > scores[0]  # more income, more likely "yes"
    # others fixed: only the income varies
    cat = engine.sensitivity(clf, row, "region", None)
    assert {p["x"] for p in cat["points"]} >= {"north", "south", "east"}
    assert cat["class"] == "no"
    with pytest.raises(ApiError) as e:
        engine.sensitivity(clf, row, "ghost", None)
    assert e.value.code == "whatif_unknown_feature"
    with pytest.raises(ApiError) as e:
        engine.sensitivity(clf, row, "income", "maybe")
    assert e.value.code == "whatif_bad_goal"


# ------------------------------------------------------------------ the search


def _search(ctx, row, features, goal, **kw):
    kw.setdefault("max_seconds", 30)
    kw.setdefault("max_evals", 50_000)
    return engine.find_changes(ctx, row, features, engine.parse_goal(ctx, goal), **kw)


def test_search_flips_the_outcome_with_changes_only_on_marked_features(clf):
    row = _declined_row(clf)
    res = _search(clf, row, ["income", "debt"], {"class": "yes"})
    assert res["found"] and not res["already"]
    assert 1 <= len(res["suggestions"]) <= engine.N_SUGGESTIONS
    for sug in res["suggestions"]:
        assert {c["feature"] for c in sug["changes"]} <= {"income", "debt"}
        changed = {**row, **{c["feature"]: c["to"] for c in sug["changes"]}}
        assert engine.score_rows(clf, [changed]).preds[0] == "yes"
        assert sug["prediction"] == "yes"
        assert "Change" in sug["text"]["en"] and "Cambia" in sug["text"]["es"]
    costs = [s["cost"] for s in res["suggestions"]]
    assert costs == sorted(costs)


def test_search_is_minimal_for_one_feature(clf):
    row = _declined_row(clf)
    res = _search(clf, row, ["income"], {"class": "yes"})
    best = res["suggestions"][0]["changes"][0]
    assert best["feature"] == "income" and best["to"] > row["income"]
    # Moving a little less than the suggestion no longer flips it (refined to the boundary).
    step = (best["to"] - row["income"]) * 0.2
    below = {**row, "income": best["to"] - step}
    assert engine.score_rows(clf, [below]).preds[0] == "no"


def test_search_is_deterministic(clf):
    row = _declined_row(clf)
    a = _search(clf, row, ["income", "debt", "region"], {"class": "yes"})
    b = _search(clf, row, ["income", "debt", "region"], {"class": "yes"})
    assert a["suggestions"] == b["suggestions"] and a["evaluated"] == b["evaluated"]


def test_search_never_touches_protected_or_id_columns(clf):
    row = _declined_row(clf)
    for bad, reason in (("age", "protected"), ("customer_id", "id")):
        with pytest.raises(ApiError) as e:
            engine.validate_features(clf, ["income", bad])
        assert e.value.code == "whatif_feature_not_changeable"
        assert e.value.params["reason"] == reason
    res = _search(clf, row, ["income", "debt", "region"], {"class": "yes"})
    for sug in res["suggestions"]:
        assert not {c["feature"] for c in sug["changes"]} & {"age", "customer_id"}


def test_feature_count_and_goal_validation(clf, reg):
    for bad in ([], ["income", "debt", "region", "income"], ["income", "income"], "income", None):
        with pytest.raises(ApiError) as e:
            engine.validate_features(clf, bad)
        assert e.value.code == "whatif_changes_features_count"
    with pytest.raises(ApiError) as e:
        engine.validate_features(clf, ["ghost"])
    assert e.value.code == "whatif_unknown_feature"
    for goal in (None, {}, {"class": "maybe"}, {"class": 3}):
        with pytest.raises(ApiError) as e:
            engine.parse_goal(clf, goal)
        assert e.value.code == "whatif_bad_goal"
    for goal in ({"op": "near", "value": 1}, {"op": "at_least"}, {"op": "at_least", "value": "x"}):
        with pytest.raises(ApiError) as e:
            engine.parse_goal(reg, goal)
        assert e.value.code == "whatif_bad_goal"


def test_already_met_and_unreachable(clf):
    row = _declined_row(clf)
    res = _search(clf, row, ["income"], {"class": "no"})
    assert res["already"] and not res["found"] and res["suggestions"] == []
    # Region alone cannot rescue a very poor row: nothing within the observed values works.
    poor = engine.coerce_row(clf, {**row, "income": 5.0, "debt": 40.0})
    res = _search(clf, poor, ["region"], {"class": "yes"})
    assert not res["found"] and not res["already"]


def test_regression_goals(reg):
    row = engine.coerce_row(reg, {"income": 40, "debt": 20, "region": "south"})
    now = engine.predict_row(reg, row)["prediction"]
    res = _search(reg, row, ["income"], {"op": "at_least", "value": now + 40})
    assert res["found"]
    for sug in res["suggestions"]:
        assert sug["prediction"] >= now + 40
    low = _search(reg, row, ["debt"], {"op": "at_most", "value": now - 10})
    assert low["found"] and low["suggestions"][0]["changes"][0]["to"] > row["debt"]
    near = _search(reg, row, ["income"], {"op": "about", "value": now + 20, "tolerance": 3})
    assert near["found"]
    assert abs(near["suggestions"][0]["prediction"] - (now + 20)) <= 3
    assert "predicts about" in near["suggestions"][0]["text"]["en"]
    assert "predice cerca de" in near["suggestions"][0]["text"]["es"]


def test_caps_are_respected_and_reported(clf):
    row = _declined_row(clf)
    res = _search(clf, row, ["income", "debt", "region"], {"class": "yes"}, max_evals=300)
    assert res["evaluated"] <= 300 and res["truncated"]
    res = _search(clf, row, ["income", "debt", "region"], {"class": "yes"}, max_seconds=0.0)
    assert res["truncated"] and res["evaluated"] == 0 and not res["found"]
    full = _search(clf, row, ["income", "debt", "region"], {"class": "yes"})
    assert not full["truncated"]
    # three numeric/choice features stay far below the default row cap
    assert full["evaluated"] < 20_000
