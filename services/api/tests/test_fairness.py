"""Fairness analysis: metric math by hand, small groups, proxies, API, PDF text."""

from __future__ import annotations

import io

import joblib
import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_model_report import _pdf_text

from pycaret_server.fairness import metrics as M
from pycaret_server.fairness import proxies as P


def _arrays():
    """Group A: 20 real positives (15 hit) and 20 negatives (5 false alarms).
    Group B: 20 real positives (10 hit) and 20 negatives (1 false alarm)."""
    g = np.array(["A"] * 40 + ["B"] * 40, dtype=object)
    y = np.array(([True] * 20 + [False] * 20) * 2)
    pred = np.concatenate(
        [
            [True] * 15 + [False] * 5 + [True] * 5 + [False] * 15,
            [True] * 10 + [False] * 10 + [True] * 1 + [False] * 19,
        ]
    )
    return g, y, pred


def test_group_metrics_by_hand():
    g, y, pred = _arrays()
    rows = {r["value"]: r for r in M.classification_groups(g, y, pred, pred == y)}
    a, b = rows["A"], rows["B"]
    assert (a["n"], a["selection_rate"], a["tpr"], a["fpr"], a["precision"]) == (40, 0.5, 0.75, 0.25, 0.75)
    assert a["accuracy"] == 0.75 and a["positive_rate"] == 0.5
    assert b["selection_rate"] == pytest.approx(11 / 40)
    assert b["tpr"] == 0.5 and b["fpr"] == 0.05 and b["precision"] == pytest.approx(10 / 11)
    assert b["accuracy"] == pytest.approx(29 / 40)


def test_disparities_by_hand():
    g, y, pred = _arrays()
    d = M.classification_disparities(M.classification_groups(g, y, pred, pred == y))
    assert d["demographic_parity_difference"]["value"] == pytest.approx(0.5 - 11 / 40)
    assert d["demographic_parity_difference"]["verdict"] == "risk"
    ratio = d["demographic_parity_ratio"]
    assert ratio["value"] == pytest.approx((11 / 40) / 0.5) and ratio["four_fifths_pass"] is False
    assert ratio["highest"] == "A" and ratio["lowest"] == "B"
    assert d["equal_opportunity_difference"]["value"] == pytest.approx(0.25)
    assert d["equalized_odds_difference"]["value"] == pytest.approx(0.25)  # TPR gap .25 > FPR gap .20
    assert d["equalized_odds_difference"]["driven_by"] == "tpr"
    assert d["error_rate_gap"]["value"] == pytest.approx(0.025)
    assert d["error_rate_gap"]["verdict"] == "ok"
    assert M.overall_verdict(d) == "risk"


def test_verdict_thresholds():
    assert [M.verdict("demographic_parity_difference", v) for v in (0.05, 0.10, 0.15, 0.30)] == [
        "ok",
        "ok",
        "review",
        "risk",
    ]
    assert [M.verdict("demographic_parity_ratio", v) for v in (0.95, 0.8, 0.7, 0.5)] == [
        "ok",
        "ok",
        "review",
        "risk",
    ]
    assert M.verdict("error_ratio", None) == "unknown"
    assert M.verdict("error_ratio", 1.4) == "review"


def test_small_groups_are_listed_but_not_compared():
    g, y, pred = _arrays()
    # a third group of 10 rows that is selected every time
    g = np.concatenate([g, np.array(["C"] * 10, dtype=object)])
    y = np.concatenate([y, np.zeros(10, dtype=bool)])
    pred = np.concatenate([pred, np.ones(10, dtype=bool)])
    rows = M.classification_groups(g, y, pred, pred == y)
    c = next(r for r in rows if r["value"] == "C")
    assert c["small"] is True and c["selection_rate"] == 1.0
    d = M.classification_disparities(rows)
    assert d["demographic_parity_difference"]["groups_compared"] == 2
    assert d["demographic_parity_difference"]["highest"] == "A"  # not C

    only_small = M.classification_groups(g[-10:], y[-10:], pred[-10:], pred[-10:] == y[-10:])
    assert M.classification_disparities(only_small) == {}
    assert M.overall_verdict({}) == "unknown"


def test_tpr_needs_enough_real_positives():
    g = np.array(["A"] * 40 + ["B"] * 40, dtype=object)
    y = np.array([True] * 20 + [False] * 20 + [True] * 5 + [False] * 35)  # B has 5 positives
    pred = y.copy()
    d = M.classification_disparities(M.classification_groups(g, y, pred, pred == y))
    assert "equal_opportunity_difference" not in d  # only one group has 10+ positives
    assert "equalized_odds_difference" in d  # FPR can still be compared


def test_regression_disparities_by_hand():
    g = np.array(["A"] * 40 + ["B"] * 40, dtype=object)
    truth = np.zeros(80)
    pred = np.concatenate([np.full(40, 1.0), np.full(40, -3.0)])
    rows = M.regression_groups(g, truth, pred)
    a = next(r for r in rows if r["value"] == "A")
    assert a["mean_error"] == 1.0 and a["mae"] == 1.0
    overall_mae = 2.0
    d = M.regression_disparities(rows, overall_mae)
    assert d["mean_error_gap"]["value"] == pytest.approx(4.0 / 2.0)
    assert d["mean_error_gap"]["verdict"] == "risk"
    assert d["error_ratio"]["value"] == pytest.approx(3.0)
    assert d["error_ratio"]["highest"] == "B"


def test_grouping_age_bands_bins_quartiles_and_other():
    age = pd.Series([10, 18, 24, 25, 40, 70, np.nan])
    labels, info = M.assign_groups(age, "customer_age")
    assert info["kind"] == "age_bands" and info["bands"][0] == "<18" and info["bands"][-1] == "65+"
    assert list(labels) == ["<18", "18-24", "18-24", "25-34", "35-44", "65+", "(missing)"]
    labels, info = M.assign_groups(pd.Series([1, 5, 9]), "x", bins=[4, 8])
    assert info["kind"] == "custom_bins" and list(labels) == ["<4", "4-7", "8+"]
    labels, info = M.assign_groups(pd.Series(np.arange(100.0)), "income")
    assert info["kind"] == "quartiles" and labels.nunique() == 4
    many = pd.Series([f"c{i % 20}" for i in range(200)])
    labels, info = M.assign_groups(many, "city")
    assert info["kind"] == "top_groups" and labels.nunique() == M.MAX_GROUPS and "(other)" in set(labels)
    assert M.looks_like_age("Edad") and M.looks_like_age("age_years") and not M.looks_like_age("page")


def test_per_group_threshold_whatif_is_only_a_simulation():
    rng = np.random.RandomState(0)
    g = np.array(["A"] * 100 + ["B"] * 100, dtype=object)
    proba = np.concatenate([rng.uniform(0.3, 1.0, 100), rng.uniform(0.0, 0.7, 100)])
    y = proba > 0.5
    pred = proba >= 0.5
    out = M.per_group_threshold_whatif(g, y, proba, pred)
    assert out["applied"] is False
    assert out["demographic_parity_difference_after"] < out["demographic_parity_difference_before"]
    assert out["demographic_parity_difference_after"] < 0.05
    cuts = {r["value"]: r["threshold"] for r in out["groups"]}
    assert cuts["A"] > cuts["B"]


def test_proxy_measures_by_hand():
    # a category that fully separates two groups: V near 1 (bias-corrected, so a bit under)
    grp = pd.Series(["x"] * 100 + ["y"] * 100)
    feat = pd.Series(["p"] * 100 + ["q"] * 100)
    assert P.cramers_v(feat, grp) > 0.97
    # exactly independent table: 25/25/25/25
    grp2 = pd.Series(["x", "x", "y", "y"] * 25)
    feat2 = pd.Series(["p", "q", "p", "q"] * 25)
    assert P.cramers_v(feat2, grp2) == 0.0
    # eta: groups with means 1 and 3 and no spread inside => 1; same spread everywhere => 0
    assert P.correlation_ratio(pd.Series(["a", "a", "b", "b"]), pd.Series([1, 1, 3, 3])) == pytest.approx(1.0)
    assert P.correlation_ratio(pd.Series(["a", "a", "b", "b"]), pd.Series([1, 3, 1, 3])) == pytest.approx(0.0)
    assert P.correlation_ratio(pd.Series(["a", "b"]), pd.Series([2, 2])) is None


def test_scan_finds_proxies_and_skips_ids():
    rng = np.random.RandomState(1)
    n = 400
    sex = pd.Series(rng.choice(["F", "M"], n))
    X = pd.DataFrame(
        {
            "height": np.where(sex == "M", 178, 165) + rng.normal(0, 3, n),
            "shoe": np.where(sex == "M", "big", "small"),
            "noise": rng.normal(size=n),
            "ticket": [f"id{i}" for i in range(n)],
        }
    )
    found = P.scan(X, sex, {"sex"}, {"height": 0.4})
    cols = [f["column"] for f in found]
    assert cols[:2] == ["shoe", "height"] or set(cols[:2]) == {"shoe", "height"}
    assert "noise" not in cols and "ticket" not in cols
    assert found[0]["level"] == "strong"
    assert next(f for f in found if f["column"] == "height")["importance"] == 0.4


# ─────────────────────────────────────────────────────────────── API


def _frame(n: int = 1200) -> pd.DataFrame:
    rng = np.random.RandomState(3)
    sex = rng.choice(["F", "M"], n)
    age = rng.randint(18, 80, n)
    a = rng.normal(size=n) + 1.5 * (sex == "M")  # a leans on sex: a proxy
    b = rng.normal(size=n)
    seg = rng.choice(["north", "south", "east"], n)
    y_cls = np.where(a + 0.3 * b + rng.normal(scale=0.8, size=n) > 0.7, "yes", "no")
    y_reg = 10 * a + 2 * b + rng.normal(scale=2, size=n)
    return pd.DataFrame(
        {"a": a, "b": b, "seg": seg, "sex": sex, "age": age, "y": y_cls, "yr": y_reg}
    )


def _fit(df: pd.DataFrame, task: str):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder

    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), ["seg"]), ("num", "passthrough", ["a", "b"])],
        remainder="drop",
    )
    est = LogisticRegression() if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("model", est)])
    pipe.fit(df[["a", "b", "seg"]], df["y"])
    return pipe


def _setup(w: World, task: str = "classification", n: int = 1200) -> None:
    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    df = _frame(n)
    if task == "classification":
        df = df.drop(columns=["yr"])
    else:
        df = df.drop(columns=["y"]).rename(columns={"yr": "y"})
    buf = io.BytesIO()
    joblib.dump(_fit(df, task), buf)
    stored = get_object_store().put_bytes("t/fair.pkl", buf.getvalue())
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": task,
            "target": "y",
            "setup_params": {"fold": 5, "train_size": 0.7, "session_id": 1},
            "data_inline": df.to_dict(orient="records"),
            "data_inline_rows": len(df),
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.name = stored, "Modelo"
        t.metrics = {"Accuracy": 0.8} if task == "classification" else {"MAE": 1.6, "R2": 0.9}
        t.explain = {"status": "ok", "importance": [{"column": "a", "mean": 0.3, "std": 0.01}]}
        db.commit()


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _url(w: World) -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/fairness"


def _post(w: World, body: dict, who: str = "editor"):
    return w.client.post(_url(w), json=body, headers=w.h(who))


def test_api_classification_stores_and_reads_back(world: World) -> None:
    _setup(world)
    r = _post(world, {"columns": [{"column": "sex"}, {"column": "age"}], "positive_class": "yes"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["positive_class"] == "yes" and body["rows_scored"] == 360
    sex = next(a for a in body["attributes"] if a["column"] == "sex")
    assert {g["value"] for g in sex["groups"]} == {"F", "M"}
    assert sum(g["n"] for g in sex["groups"]) == 360
    assert sex["is_model_input"] is False  # the pipeline never saw it
    assert sex["disparities"]["demographic_parity_difference"]["value"] > 0.1
    assert sex["overall"] in ("review", "risk")
    assert "a" in [p["column"] for p in sex["proxies"]]  # a leans on sex
    kinds = {m["kind"] for m in sex["mitigations"]}
    assert "remove_proxies" in kinds and "per_group_thresholds" in kinds and "human_review" in kinds
    assert sex["what_if"]["applied"] is False
    age = next(a for a in body["attributes"] if a["column"] == "age")
    assert age["grouping"]["kind"] == "age_bands"
    seg = _post(world, {"columns": [{"column": "seg"}]}).json()["attributes"][0]
    assert seg["is_model_input"] is True

    got = world.client.get(_url(world), headers=world.h("viewer"))
    assert got.status_code == 200
    j = got.json()
    assert j["analysis"]["attributes"][0]["column"] == "seg"  # the last analysis replaced the first
    cands = {c["column"]: c for c in j["candidates"]}
    assert cands["sex"]["suggested"] is True and cands["age"]["is_age"] is True and "y" not in cands
    assert j["classes"] == ["no", "yes"] and j["min_group_rows"] == 30
    assert "demographic_parity_ratio" in j["thresholds"]


def test_api_regression(world: World) -> None:
    _setup(world, "regression")
    r = _post(world, {"columns": [{"column": "sex"}]})
    assert r.status_code == 200, r.text
    a = r.json()["attributes"][0]
    assert r.json()["positive_class"] is None and a["what_if"] is None
    assert {"mean_error", "mae", "mean_predicted"} <= set(a["groups"][0])
    assert set(a["disparities"]) == {"mean_error_gap", "error_ratio"}


def test_api_small_groups_give_no_conclusion(world: World) -> None:
    _setup(world, n=200)  # 60 holdout rows: 2 groups of ~30 or fewer
    r = _post(world, {"columns": [{"column": "seg"}, {"column": "age", "bins": [30, 40, 50, 60, 70]}]})
    assert r.status_code == 200, r.text
    for a in r.json()["attributes"]:
        small = [g for g in a["groups"] if g["small"]]
        if small:
            assert any(w["kind"] == "small_groups" for w in a["warnings"])
            assert "collect_more_data" in {m["kind"] for m in a["mitigations"]}
        for d in a["disparities"].values():
            assert d["groups_compared"] <= sum(1 for g in a["groups"] if not g["small"])


def test_api_errors_and_permissions(world: World) -> None:
    _setup(world)
    assert _post(world, {"columns": [{"column": "y"}]}).json()["code"] == "fairness_column_cannot_be_the_target"
    r = _post(world, {"columns": [{"column": "nope"}]})
    assert r.status_code == 400 and r.json()["code"] == "unknown_column_column"
    r = _post(world, {"columns": [{"column": "sex"}], "positive_class": "maybe"})
    assert r.status_code == 422 and r.json()["code"] == "fairness_unknown_class"
    assert _post(world, {"columns": []}).status_code == 422
    assert _post(world, {"columns": [{"column": f"c{i}"} for i in range(6)]}).status_code == 422
    assert _post(world, {"columns": [{"column": "sex"}]}, "viewer").status_code == 403
    assert world.client.get(_url(world), headers=world.h("viewer")).json()["analysis"] is None
    assert world.client.get(_url(world)).status_code == 401
    assert world.client.get(_url(world), headers=world.h("outsider")).status_code in (403, 404)


def test_api_rate_limit(world: World, monkeypatch) -> None:
    _setup(world)
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_FAIRNESS", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    codes = [_post(world, {"columns": [{"column": "sex"}]}).status_code for _ in range(4)]
    get_settings.cache_clear()
    assert codes[:2] == [200, 200] and 429 in codes


# ──────────────────────────────────────────────────────────────── PDF


def _pdf(w: World, lang: str) -> str:
    r = w.client.get(
        f"/api/v1/runs/{w.run}/trials/{w.trial}/report.pdf", params={"lang": lang}, headers=w.h("editor")
    )
    assert r.status_code == 200, r.text
    return _pdf_text(r.content)


def test_pdf_has_fairness_section_from_stored_numbers_only(world: World) -> None:
    _setup(world)
    assert "Equidad entre grupos" not in _pdf(world, "es")  # nothing stored, nothing written
    stored = _post(world, {"columns": [{"column": "sex"}], "positive_class": "yes"}).json()
    sex = stored["attributes"][0]
    f = next(g for g in sex["groups"] if g["value"] == "F")
    es = _pdf(world, "es")
    assert "Equidad entre grupos" in es and "AI Act" in es and "alto riesgo" in es
    assert f"«F»: {f['n']} filas; seleccionados {round(f['selection_rate'] * 100)} %" in es
    assert "Diferencia de selección entre grupos" in es and "Bien hasta 10 puntos" in es
    assert "sustituto" in es and "ilegal" in es  # proxies and the legal warning
    en = _pdf(world, "en")
    assert "Fairness between groups" in en and "high risk under the AI Act" in en
    assert f'"F": {f["n"]} rows; selected {round(f["selection_rate"] * 100)} %' in en
