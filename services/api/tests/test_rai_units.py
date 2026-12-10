"""Responsible AI building blocks on small fitted pipelines: error analysis, counterfactuals,
data balance, the uplift note, the scorecard PDF and the explanation service helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from pycaret_server.rai import balance as B
from pycaret_server.rai import counterfactuals as CF
from pycaret_server.rai import error_analysis as EA
from pycaret_server.rai import scorecard as SC
from pycaret_server.whatif import engine as wi
from pycaret_server.xai import context as xc
from pycaret_server.xai import service as XS
from pycaret_server.xai.shapley import Budget, ExplainError


def _frame(n: int = 800) -> pd.DataFrame:
    rng = np.random.default_rng(4)
    income = rng.normal(50, 15, n)
    debt = rng.normal(20, 8, n)
    region = rng.choice(["north", "south", "east"], n, p=[0.45, 0.45, 0.10])
    gender = rng.choice(["f", "m"], n, p=[0.97, 0.03])
    # The label is noisy in the east only: that is where a good model still fails.
    noise = np.where(region == "east", rng.normal(0, 25, n), rng.normal(0, 2, n))
    score = income - 1.5 * debt + noise
    return pd.DataFrame(
        {
            "income": income.round(1),
            "debt": debt.round(1),
            "age": rng.integers(20, 70, n),
            "region": region,
            "gender": gender,
            "y": np.where(score > 20, "yes", "no"),
            "amount": (2 * income - debt + noise).round(2),
        }
    )


def model_data(task: str = "classification") -> xc.ModelData:
    df = _frame()
    target = "y" if task == "classification" else "amount"
    df = df.drop(columns=["amount"] if task == "classification" else ["y"])
    X, y = df.drop(columns=[target]), df[target]
    pre = ColumnTransformer(
        [
            ("n", StandardScaler(), ["income", "debt", "age"]),
            ("c", OneHotEncoder(handle_unknown="ignore"), ["region", "gender"]),
        ]
    )
    est = LogisticRegression(max_iter=500) if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("m", est)]).fit(X, y)
    X_train, X_test, y_train, y_test = train_test_split(X, y, train_size=0.5, random_state=1)
    classes = [str(c) for c in pipe.classes_] if task == "classification" else None
    return xc.build_model_data(
        pipe=pipe, task=task, df=df, target=target, X_train=X_train, X_test=X_test,
        y_train=y_train, y_test=y_test, classes=classes, key=f"rai:{task}",
    )  # fmt: skip


@pytest.fixture(scope="module")
def clf() -> xc.ModelData:
    return model_data("classification")


@pytest.fixture(scope="module")
def reg() -> xc.ModelData:
    return model_data("regression")


def _budget() -> Budget:
    return Budget(max_evals=2_000_000, max_seconds=120)


# ───────────────────────────────────────────────────────────── error analysis


def test_error_analysis_finds_the_noisy_region(clf) -> None:
    out = EA.analyze(clf, budget=_budget(), max_depth=2, min_leaf_rows=20, heat_x="region", heat_y="income")
    assert out["task"] == "classification" and out["error_definition"] == {"kind": "misclassified"}
    assert 0 < out["errors"] < out["rows"] == len(clf.X)
    cohorts = out["cohorts"]
    assert cohorts and [c["error_rate"] for c in cohorts] == sorted((c["error_rate"] for c in cohorts), reverse=True)
    worst = cohorts[0]
    assert worst["error_rate"] > out["error_rate"] and worst["lift"] > 1
    assert any(c["feature"] == "region" and "east" in c.get("values", []) for c in worst["conditions"])
    assert sum(c["n"] for c in cohorts) == out["rows"]
    assert sum(c["errors"] for c in cohorts) == out["errors"]
    root = out["nodes"][0]
    assert root["parent"] is None and root["n"] == out["rows"] and root["condition"] is None
    heat = out["heatmap"]
    assert heat["x"] == "region" and "east" in heat["x_bins"]
    assert sum(c["n"] for c in heat["cells"]) == out["rows"]
    assert sum(c["errors"] for c in heat["cells"]) == out["errors"]


def test_error_analysis_regression_threshold_and_text(reg) -> None:
    out = EA.analyze(reg, budget=_budget(), max_depth=1)
    d = out["error_definition"]
    assert d["kind"] == "abs_error_above" and d["source"] == "p75"
    assert out["error_rate"] == pytest.approx(0.25, abs=0.02)
    given = EA.analyze(reg, budget=_budget(), max_depth=1, error_threshold=1e9)
    assert given["errors"] == 0 and given["cohorts"] == []
    c = {"feature": "income", "op": "le", "value": 31.5, "missing": True}
    assert EA.condition_text(c) == "income <= 31.5 (or missing)"
    assert EA.condition_text({"feature": "r", "op": "in", "values": ["a", "b"], "more": 2}, "es") == "r en {a, b +2}"


def test_error_analysis_refusals(clf) -> None:
    with pytest.raises(ExplainError) as e:
        EA.analyze(clf, budget=_budget(), features=["ghost"])
    assert e.value.code == "explain_unknown_feature"
    tiny = xc.ModelData(ctx=clf.ctx, X=clf.X.iloc[:10], y=clf.y.iloc[:10])
    with pytest.raises(ExplainError) as e2:
        EA.analyze(tiny, budget=_budget())
    assert e2.value.code == "rai_too_few_rows" and e2.value.params == {"rows": 10, "needed": 20}


# ───────────────────────────────────────────────────────────── counterfactuals


def _declined(md: xc.ModelData) -> dict:
    row = dict(md.ctx.reference)
    row.update(income=25.0, debt=35.0, region="south", age=40, gender="f")
    return wi.coerce_row(md.ctx, row)


def test_counterfactuals_reach_the_goal_and_respect_constraints(clf) -> None:
    row = _declined(clf)
    goal = wi.parse_goal(clf.ctx, {"class": "yes"})
    out = CF.search(clf, row, goal, immutable=["debt"], ranges={"income": {"min": 0, "max": 90}}, max_changes=2, count=3)
    assert out["current_prediction"] == "no" and not out["already"] and out["found"]
    assert "age" in out["immutable"] and "gender" in out["immutable"] and "debt" in out["immutable"]
    for cf in out["counterfactuals"]:
        assert cf["prediction"] == "yes" and 1 <= cf["n_changes"] <= 2
        changed = {c["feature"] for c in cf["changes"]}
        assert not changed & {"age", "gender", "debt"}
        for c in cf["changes"]:
            if c["feature"] == "income":
                assert 0 <= c["to"] <= 90 and c["to"] > row["income"]
        assert cf["text"]["en"].startswith("Change") and cf["text"]["es"].startswith("Cambia")
    costs = [cf["cost"] for cf in out["counterfactuals"]]
    assert costs == sorted(costs) or len({frozenset(c["feature"] for c in cf["changes"]) for cf in out["counterfactuals"]}) > 1
    again = CF.search(clf, row, goal, immutable=["debt"], ranges={"income": {"min": 0, "max": 90}}, max_changes=2, count=3)
    assert again["counterfactuals"] == out["counterfactuals"]


def test_counterfactuals_sparsify_to_the_smallest_change(clf) -> None:
    row = _declined(clf)
    goal = wi.parse_goal(clf.ctx, {"class": "yes"})
    out = CF.search(clf, row, goal, immutable=["debt", "region"], max_changes=1, count=1)
    assert out["found"]
    (cf,) = out["counterfactuals"]
    (change,) = cf["changes"]
    assert change["feature"] == "income"
    # Moving income a step less (back toward the original) no longer reaches the goal.
    less = dict(row, income=change["to"] - 2.0)
    assert wi.score_rows(clf.ctx, [less]).preds[0] == "no"


def test_counterfactuals_when_already_there_or_nothing_can_change(clf) -> None:
    row = _declined(clf)
    no = wi.parse_goal(clf.ctx, {"class": "no"})
    assert CF.search(clf, row, no)["already"]
    yes = wi.parse_goal(clf.ctx, {"class": "yes"})
    stuck = CF.search(clf, row, yes, immutable=["income", "debt", "region"])
    assert stuck["changeable"] == [] and not stuck["found"]


def test_counterfactuals_regression_goal_and_bad_constraints(reg) -> None:
    row = wi.coerce_row(reg.ctx, dict(reg.ctx.reference))
    goal = wi.parse_goal(reg.ctx, {"op": "at_least", "value": 120})
    out = CF.search(reg, row, goal, max_changes=2)
    assert out["found"] and all(cf["prediction"] >= 120 for cf in out["counterfactuals"])
    with pytest.raises(ExplainError) as e:
        CF.search(reg, row, goal, immutable="income")
    assert e.value.code == "cf_bad_constraints"
    with pytest.raises(ExplainError) as e2:
        CF.search(reg, row, goal, ranges={"income": {"min": 10, "max": 5}})
    assert e2.value.code == "cf_bad_range"
    with pytest.raises(ExplainError) as e3:
        CF.search(reg, row, goal, immutable=["ghost"])
    assert e3.value.code == "explain_unknown_feature"


def test_counterfactual_search_is_bounded(clf) -> None:
    row = _declined(clf)
    goal = wi.parse_goal(clf.ctx, {"class": "yes"})
    out = CF.search(clf, row, goal, max_evals=50)
    assert out["truncated"] and out["evaluated"] <= 50


# ───────────────────────────────────────────────────────────── data balance


def test_data_balance_flags_small_protected_groups(clf, reg) -> None:
    out = B.balance(clf)
    assert out["target"]["kind"] == "classes"
    shares = {c["value"]: c["share"] for c in out["target"]["classes"]}
    assert sum(shares.values()) == pytest.approx(1.0) and out["target"]["imbalance_ratio"] >= 1
    cols = {c["column"]: c for c in out["columns"]}
    assert "gender" in cols and "gender" in out["flags"]
    assert cols["gender"]["smallest_share"] < 0.05
    assert "age" in cols  # protected-looking number shown in bands
    assert "region" in cols and "region" not in out["flags"]  # not protected-looking
    r = B.balance(reg)
    assert r["target"]["kind"] == "number" and r["target"]["median"] is not None


# ───────────────────────────────────────────────────────────── uplift note


def test_uplift_note_only_for_action_columns(monkeypatch) -> None:
    from pycaret_server.rai import interfaces as I

    df = pd.DataFrame(
        {"got_discount": [0, 1] * 50, "is_member": [0, 1] * 50, "y": [0, 1] * 50, "x": range(100)}
    )
    run = SimpleNamespace(id="run1")
    out = I.uplift_note(run, df, "y")
    assert out["available"] and out["columns"] == ["got_discount"]
    assert out["route"] == "/runs/run1/uplift"
    none = I.uplift_note(run, df.drop(columns=["got_discount"]), "y")
    assert not none["available"] and none["columns"] == []


# ───────────────────────────────────────────────────────────── scorecard PDF


def _facts() -> dict:
    return {
        "generated_at": datetime(2026, 12, 9, tzinfo=UTC).isoformat(),
        "model": {"name": "Logistic regression", "model_id": "lr", "target": "y", "task": "classification"},
        "performance": {"rows": 400, "metrics": {"accuracy": 0.91, "auc": 0.95, "log_loss": None}},
        "fairness": {"status": "review", "source": "stored", "attributes": [{"column": "gender", "overall": "review"}]},
        "explanations": {
            "method": "kernel",
            "rows": 60,
            "features": [{"feature": "income", "mean_abs": 0.2}, {"feature": "debt", "mean_abs": 0.1}],
        },
        "error_analysis": {
            "rows": 400,
            "error_rate": 0.09,
            "error_definition": {"kind": "misclassified"},
            "cohorts": [
                {
                    "conditions": [{"feature": "region", "op": "in", "values": ["east"], "more": 0, "missing": False}],
                    "n": 40,
                    "error_rate": 0.4,
                    "coverage": 0.44,
                }
            ],
        },
        "data_balance": {"target": {"kind": "classes", "classes": [{"value": "yes", "share": 0.4}, {"value": "no", "share": 0.6}]}, "flags": ["gender"]},
        "monitoring": [{"endpoint_slug": "churn", "window": {"granularity": "day", "metrics": {"accuracy": 0.88}}, "open_alerts": [{}]}],
        "treatment_effect": {"available": True, "columns": ["got_discount"]},
        "not_assessed": ["fairness", "unknown_part"],
    }


@pytest.mark.parametrize("lang", ["en", "es"])
def test_scorecard_pdf_renders_in_both_languages(lang: str) -> None:
    pdf = SC.render(_facts(), lang, "mymlflow")
    assert pdf.startswith(b"%PDF") and len(pdf) > 1000


def test_scorecard_handles_missing_parts() -> None:
    facts = {"model": {"model_id": "x", "task": "regression", "target": "t"}, "error_analysis": {"skipped": "rai_too_few_rows"}}
    assert SC.render(facts, "en", "app").startswith(b"%PDF")
    assert SC._safe("a → b ✓") == "a ? b ?"  # noqa: SLF001


def test_scorecard_strings_match_between_languages() -> None:
    assert set(SC.T["en"]) == set(SC.T["es"])
    for lang in ("en", "es"):
        for text in SC.T[lang].values():
            text.encode("cp1252")


# ───────────────────────────────────────────────────────────── explanation service


def test_sampling_is_deterministic_and_proportional() -> None:
    ids = [f"req:{i}" for i in range(5000)]
    picked = [XS.chosen(i, 0.1) for i in ids]
    assert picked == [XS.chosen(i, 0.1) for i in ids]
    assert sum(picked) / len(ids) == pytest.approx(0.1, abs=0.02)
    assert not any(XS.chosen(i, 0.0) for i in ids[:100])


def test_explain_dicts_shape_and_lenient_rows(clf) -> None:
    raw = {"income": 30, "debt": "35", "region": "south", "unknown_col": 1}
    row = XS.lenient_row(clf.ctx, raw)
    assert row is not None and "unknown_col" not in row and row["debt"] == 35.0
    assert XS.lenient_row(clf.ctx, {"income": "abc"}) is None
    assert XS.lenient_row(clf.ctx, "nope") is None
    items = XS.explain_dicts(clf, [row], cls="yes", method="kernel", top=3, bud=_budget())
    (it,) = XS.public(items)
    assert set(it) == {"index", "class", "value", "base_value", "method", "exact", "additivity_gap", "contributions"}
    assert it["class"] == "yes" and len(it["contributions"]) == 4  # 3 + "(other)"
    total = it["base_value"] + sum(c["contribution"] for c in it["contributions"])
    assert total == pytest.approx(it["value"], abs=1e-7)


def test_as_api_error_keeps_code_and_params() -> None:
    err = XS.as_api_error(ExplainError("explain_timeout", "slow", seconds=8.0))
    assert err.status_code == 504 and err.code == "explain_timeout" and err.params == {"seconds": 8.0}
    err2 = XS.as_api_error(ExplainError("explain_too_costly", "big", max_evals=10))
    assert err2.status_code == 422
