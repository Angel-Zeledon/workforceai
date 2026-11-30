"""Plain-language PDF report of a trial: content, languages, access and gaps."""

from __future__ import annotations

import io
import re

import joblib
import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401

from pycaret_server.model_report.text import build


def _pdf_text(data: bytes) -> str:
    """Every drawn string of the PDF, decoded from its WinAnsi octal escapes."""
    out = []
    for m in re.finditer(rb"\((.*?)\) Tj", data):
        raw = re.sub(
            rb"\\([0-7]{3}|.)",
            lambda g: bytes([int(g.group(1), 8)]) if len(g.group(1)) == 3 else g.group(1),
            m.group(1),
        )
        out.append(raw.decode("cp1252"))
    return " ".join(out)


def _frame(task: str, n: int = 300) -> pd.DataFrame:
    rng = np.random.RandomState(0)
    a = rng.normal(size=n)
    b = rng.normal(size=n)
    seg = rng.choice(["north", "south", "east"], size=n)
    if task == "classification":
        y = np.where(a + 0.3 * b + rng.normal(scale=0.8, size=n) > 0, "yes", "no")
    else:
        y = 10 * a + 2 * b + rng.normal(scale=2, size=n)
    return pd.DataFrame({"a": a, "b": b, "seg": seg, "y": y})


def _fit(df: pd.DataFrame, task: str):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder

    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), ["seg"])], remainder="passthrough"
    )
    est = LogisticRegression() if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("model", est)])
    pipe.fit(df[["a", "b", "seg"]], df["y"])
    return pipe


def _setup(w: World, task: str, *, explain=True, baseline=True, metrics=None):
    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    df = _frame(task)
    buf = io.BytesIO()
    joblib.dump(_fit(df, task), buf)
    stored = get_object_store().put_bytes("t/report.pkl", buf.getvalue())
    if metrics is None:
        metrics = (
            {"Accuracy": 0.83, "AUC": 0.9, "F1": 0.8}
            if task == "classification"
            else {"MAE": 1.6, "RMSE": 2.1, "R2": 0.97}
        )
    base = {"Accuracy": 0.61} if task == "classification" else {"MAE": 8.0, "R2": 0.0}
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
        t.stored_path, t.metrics, t.name = stored, metrics, "Regresion lineal"
        t.explain = (
            {
                "status": "ok",
                "importance": [
                    {"column": "a", "mean": 0.3, "std": 0.01},
                    {"column": "seg", "mean": 0.05, "std": 0.01},
                    {"column": "b", "mean": 0.0, "std": 0.0},
                ],
                "overfit": {"metric": "Accuracy", "train": 0.9, "holdout": 0.8, "flagged": False},
            }
            if explain
            else None
        )
        if baseline:
            db.add(
                Trial(
                    run_id=w.run,
                    experiment_id=w.experiment,
                    workspace_id=w.ws,
                    model_id="dummy",
                    status="succeeded",
                    is_baseline=True,
                    metrics=base,
                )
            )
        db.commit()


def _get(w: World, who="editor", lang="es"):
    return w.client.get(
        f"/api/v1/runs/{w.run}/trials/{w.trial}/report.pdf", params={"lang": lang}, headers=w.h(who)
    )


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def test_classification_es(world: World) -> None:
    _setup(world, "classification")
    r = _get(world)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-1.4")
    txt = _pdf_text(r.content)
    assert "Informe del modelo: Regresion lineal" in txt
    assert "De cada 100 casos acierta unos 83." in txt
    assert "acertaría 61." in txt
    assert "Mejora a la regla simple en 22 puntos." in txt
    assert "Qué pesa más en sus respuestas" in txt
    assert "entrenó con el 70 %" in txt and "validación cruzada de 5 partes" in txt
    assert "De cada 100 casos reales" in txt  # confusion in words
    assert "Valores más altos de «a»" in txt  # direction
    assert "300 filas" in txt
    assert "revisarlas" in txt  # decisions about people
    assert "No es asesoría legal ni financiera" in txt


def test_classification_en(world: World) -> None:
    _setup(world, "classification")
    txt = _pdf_text(_get(world, lang="en").content)
    assert "Model report: Regresion lineal" in txt
    assert "Out of every 100 cases it gets about 83 right." in txt
    assert "would get 61 right" in txt
    assert "It beats the simple rule by 22 points." in txt
    assert "What weighs most in its answers" in txt
    assert "not legal or financial advice" in txt


def test_regression_units_and_baseline(world: World) -> None:
    _setup(world, "regression")
    txt = _pdf_text(_get(world, lang="en").content)
    assert 'typical error is about 1.60 (in the same units as "y")' in txt
    assert "off by about 8.00" in txt
    assert "80% less error" in txt
    assert "explains roughly 97%" in txt
    es = _pdf_text(_get(world).content)
    assert "El error típico es de unos 1,60" in es


def test_clustering_without_baseline_or_explain(world: World) -> None:
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    _setup(world, "classification", explain=False, baseline=False, metrics={"Silhouette": 0.42})
    with sess_mod.session_factory() as db:
        run = db.get(Run, world.run)
        run.snapshot = {**run.snapshot, "task": "clustering", "target": None}
        db.commit()
    txt = _pdf_text(_get(world, lang="en").content)
    assert "Quality of the grouping (silhouette): 0.42" in txt
    assert "simple rule" not in txt
    assert "What weighs most in its answers" not in txt
    assert "Gather more rows" in txt  # only 300 rows


def test_missing_explainability_is_said(world: World) -> None:
    _setup(world, "classification", explain=False)
    txt = _pdf_text(_get(world, lang="en").content)
    assert "What weighs most in its answers" not in txt
    assert "Not included for lack of stored data" in txt and "what weighs most" in txt
    assert "Out of every 100 cases it gets about 83 right." in txt


def test_no_metrics_says_so(world: World) -> None:
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Trial, world.trial).metrics = None
        db.commit()
    txt = _pdf_text(_get(world, lang="en").content)
    assert "No quality measures are stored for this model." in txt


def test_permissions_and_validation(world: World) -> None:
    _setup(world, "classification")
    assert _get(world, "viewer").status_code == 200
    assert _get(world, "outsider").status_code in (403, 404)
    anon = world.client.get(f"/api/v1/runs/{world.run}/trials/{world.trial}/report.pdf")
    assert anon.status_code == 401
    assert _get(world, lang="fr").status_code == 422
    r = world.client.get(
        f"/api/v1/runs/{world.run}/trials/nope/report.pdf", headers=world.h("editor")
    )
    assert r.status_code == 404


def test_rate_limit(world: World, monkeypatch) -> None:
    _setup(world, "classification")
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_MODEL_REPORT", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    codes = [_get(world).status_code for _ in range(4)]
    get_settings.cache_clear()
    assert codes[:2] == [200, 200] and 429 in codes


def test_few_rows_leak_and_page_bound() -> None:
    facts = {
        "task": "classification",
        "target": "y",
        "model_id": "lr",
        "model_name": "x" * 400,
        "trial_id": "t",
        "run_id": "r",
        "kind": "compare",
        "is_baseline": False,
        "promoted": False,
        "date": "2026-11-23",
        "metrics": {"Accuracy": 0.9},
        "baseline_metrics": {"Accuracy": 0.89},
        "n_rows": 40,
        "warnings": [{"kind": "possible_leakage", "column": "leaky", "params": {}}],
        "explain": None,
        "steps": ["standard_scaler"] * 400,
    }
    txt = _pdf_text(build(facts, "en", "mymlflow").render())
    assert "Few rows: there are only 40" in txt
    assert 'column "leaky" is suspiciously tied' in txt
    assert "practically the same as the simple rule" in txt
    assert 'First review column "leaky"' in txt
    assert "November 23, 2026" in txt
    assert len(build(facts, "es", "mymlflow").pages) <= 6


# ---------------------------------------------------------------- new sections
import math  # noqa: E402

INTERNAL = (
    "time_series", "log_transform", "drop_columns", "imputation", "iforest", "kmeans",
    "Columna objetivo: -", "Target column: -", "comparación de modelos", "model comparison ",
)  # fmt: skip
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _head(txt: str) -> str:
    """Everything before the small technical block (the only place ids may appear)."""
    for marker in ("Datos técnicos", "Technical data"):
        if marker in txt:
            return txt.split(marker)[0]
    raise AssertionError("no technical block")


def _no_internal(txt: str) -> None:
    head = _head(txt)
    assert not UUID.search(head)
    assert UUID.search(txt)  # ... but they are in the technical block
    for word in INTERNAL:
        assert word not in head, word
    assert not re.search(r"\bets\b", head)


_BASE = {
    "trial_id": "b2d55dc2-275f-4435-a857-f0bbad9af31e",
    "run_id": "cee8caab-3887-498e-9e93-fcbd58ac0930",
    "kind": "compare",
    "is_baseline": False,
    "promoted": False,
    "date": "2026-11-24",
    "baseline_metrics": None,
    "explain": None,
    "notes": [],
}


def _ts_facts(**over) -> dict:
    hist = [100 + 10 * math.sin(i / 2) + i for i in range(60)]
    act = [160 + 5 * math.sin(i / 2) for i in range(12)]
    f = {
        **_BASE,
        "task": "time_series",
        "target": "ventas",
        "model_id": "ets",
        "model_name": "ets",
        "metrics": {"MASE": 0.7, "MAE": 5838.0, "MAPE": 0.07, "COVERAGE": 1.0, "R2": 0.5},
        "folds": 3,
        "steps": ["log_transform", "imputation", "standard_scaler"],
        "n_rows": 72,
        "n_features": 4,
        "forecast": {
            "n_obs": 72, "unit": "month", "first": "2019-01-01", "last": "2024-12-01",
            "horizon": 12, "test_first": "2024-01-01", "season": 12,
            "refs": {"naive": 8000.0, "snaive": 4000.0},
            "chart": {"history": hist, "actual": act, "forecast": [a * 1.05 for a in act]},
        },
    }  # fmt: skip
    f.update(over)
    return f


def test_forecast_es_words_and_chart() -> None:
    data = build(_ts_facts(), "es", "mymlflow").render()
    txt = _pdf_text(data)
    _no_internal(txt)
    assert "Informe del modelo: Suavizado exponencial" in txt
    assert "Pronostica «ventas» mes a mes." in txt
    assert "72 meses de historia, del 1 de enero de 2019 al 1 de diciembre de 2024" in txt
    assert "Mira hacia adelante 12 meses." in txt
    # The error is the cross-validation average, not the error of the last months.
    assert "pruebas con datos pasados, en promedio se equivoca en 5.838" in txt
    assert "se comparó" not in txt
    assert "se equivoca en 5.838" in txt and "un 7 % de error" in txt
    assert "repetir el último valor conocido se equivoca un 27 % menos" in txt
    assert "es peor que esa regla simple" in txt  # 5838 vs 4000 seasonal naive
    assert "MASE (0,70)" in txt and "por debajo de 1" in txt
    assert "100 de cada 100 puntos" in txt
    assert "Historia, realidad y pronóstico" in txt
    assert "Logaritmo" in txt
    assert b" l S" in data  # the chart was drawn


def test_forecast_en_and_few_cycles() -> None:
    f = _ts_facts()
    f["forecast"] = {**f["forecast"], "n_obs": 20, "chart": None, "refs": {}}
    txt = _pdf_text(build(f, "en", "mymlflow").render())
    _no_internal(txt)
    assert 'It forecasts "ventas" month by month.' in txt
    assert "Little history: there are only 1 full cycles of 12 months" in txt
    assert "Exponential smoothing (ETS)" in txt
    assert "Compared with" not in txt  # no stored simple rule, no comparison
    assert "History, reality and forecast" not in txt


def test_forecast_without_stored_parts_leaves_sentences_out() -> None:
    f = _ts_facts(metrics={}, forecast=None)
    txt = _pdf_text(build(f, "es", "mymlflow").render())
    assert "se equivoca" not in txt and "MASE" not in txt and "meses de historia" not in txt


def _anomaly_facts(**over) -> dict:
    f = {
        **_BASE, "task": "anomaly", "target": None, "model_id": "iforest", "model_name": "iforest",
        "metrics": {}, "steps": ["drop_columns", "date_extraction"], "n_rows": 2000, "n_features": 10,
        "anomaly": {
            "n_checked": 2000, "n_total": 2000, "n_flagged": 100, "score_min": 0.31,
            "score_max": 0.82, "threshold": 0.62, "expected_fraction": 0.05,
            "traits": [{"column": "importe", "flagged": 9500.0, "typical": 120.0}],
            "examples": [[{"column": "importe", "value": 9500.0, "typical": 120.0}]],
        },
    }  # fmt: skip
    f.update(over)
    return f


def test_anomaly_both_languages() -> None:
    es = _pdf_text(build(_anomaly_facts(), "es", "mymlflow").render())
    _no_internal(es)
    assert "Marca 100 de 2000 filas como inusuales (5,0 %)." in es
    assert "Se marcan las que superan 0,62" in es
    assert "No se puede dar un porcentaje de acierto" in es
    assert "«importe» vale 9.500 (lo habitual: 120)" in es
    assert "Isolation forest" in es and "Qué hacer con las filas marcadas" in es
    en = _pdf_text(build(_anomaly_facts(), "en", "mymlflow").render())
    _no_internal(en)
    assert "It marks 100 of 2000 rows as unusual (5.0%)." in en
    assert "No accuracy percentage can be given" in en
    assert "Remove columns" in en and "Split into date parts" in en


def test_clustering_both_languages() -> None:
    groups = [
        {"id": 0, "size": 600, "pct": 0.5, "traits": [
            {"kind": "num", "column": "ingresos", "group": 5200.0, "overall": 3100.0, "higher": True},
            {"kind": "cat", "column": "canal", "value": "web", "group": 0.8, "overall": 0.4},
        ]},
        {"id": 1, "size": 600, "pct": 0.5, "traits": []},
    ]  # fmt: skip
    f = {
        **_BASE, "task": "clustering", "target": None, "model_id": "kmeans", "model_name": "kmeans",
        "metrics": {"Silhouette": 0.42}, "steps": ["one_hot_encoding"], "n_rows": 1200,
        "n_features": 8,
        "clusters": {"n_groups": 2, "n_rows": 1200, "groups": groups, "noise": None},
    }  # fmt: skip
    es = _pdf_text(build(f, "es", "mymlflow").render())
    _no_internal(es)
    assert "Encontró 2 grupos entre 1200 filas" in es
    assert "Grupo 1 (600 filas, 50 %): «ingresos» más alto (media 5.200 frente a 3.100)" in es
    assert "el 80 % tiene «canal» = «web» (en total, 40 %)" in es
    assert "Calidad de la agrupación (silueta): 0,42" in es
    en = _pdf_text(build(f, "en", "mymlflow").render())
    _no_internal(en)
    assert "K-means" in en and "silhouette" in en


def test_classification_measures_are_explained() -> None:
    f = {
        **_BASE, "task": "classification", "target": "y", "model_id": "rf", "model_name": "rf",
        "metrics": {"Accuracy": 0.9, "AUC": 0.95, "Recall": 0.8, "F1": 0.7},
        "steps": [], "n_rows": 900,
    }  # fmt: skip
    txt = _pdf_text(build(f, "en", "mymlflow").render())
    assert "Separation between categories: 0.95. 1 is perfect" in txt
    assert "Real cases it finds: 80%" in txt
    assert "Recall" not in txt and "F1" not in txt


def test_model_card_not_split_and_no_tiny_last_page() -> None:
    for facts in (_ts_facts(), _anomaly_facts()):
        for lang in ("es", "en"):
            doc = build(facts, lang, "mymlflow")
            card = "Ficha del modelo" if lang == "es" else "Model card"
            tech = "Datos técnicos" if lang == "es" else "Technical data"
            where = {}
            for i, page in enumerate(doc.pages):
                text = _pdf_text("\n".join(page.canvas.ops).encode("latin-1") + b"")
                for key in (card, tech):
                    if key in text:
                        where[key] = i
            assert where[card] == where[tech]
            assert len(doc.pages) == 1 or doc.fill_of_last_page() >= 0.2


def _unsup_setup(w: World, kind: str) -> None:
    from sklearn.cluster import KMeans
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import IsolationForest
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    rng = np.random.RandomState(1)
    n = 400
    df = pd.DataFrame(
        {"a": rng.normal(size=n), "b": rng.normal(size=n), "customer_id": np.arange(n)}
    )
    df.loc[:9, "a"] += 12
    pre = ColumnTransformer([("n", StandardScaler(), ["a", "b"])])
    if kind == "anomaly":
        est = IsolationForest(contamination=0.03, random_state=0)
    else:
        est = KMeans(3, n_init=3)
    pipe = Pipeline([("pre", pre), ("model", est)]).fit(df)
    buf = io.BytesIO()
    joblib.dump(pipe, buf)
    stored = get_object_store().put_bytes("t/unsup.pkl", buf.getvalue())
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": kind,
            "target": None,
            "setup_params": {},
            "data_inline": df.to_dict(orient="records"),
            "data_inline_rows": n,
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.metrics, t.explain = stored, {}, None
        t.model_id, t.name = ("iforest" if kind == "anomaly" else "kmeans"), None
        db.commit()


def test_anomaly_end_to_end(world: World) -> None:
    _unsup_setup(world, "anomaly")
    txt = _pdf_text(_get(world, lang="en").content)
    _no_internal(txt)
    assert re.search(r"It marks \d+ of 400 rows as unusual", txt)
    assert "customer_id" not in txt
    assert "No accuracy percentage can be given" in txt


def test_clustering_end_to_end(world: World) -> None:
    _unsup_setup(world, "clustering")
    txt = _pdf_text(_get(world, lang="es").content)
    _no_internal(txt)
    assert "Encontró 3 grupos entre 400 filas" in txt
    assert "customer_id" not in txt


def test_forecast_chart_only_when_the_forecast_covers_the_test_window() -> None:
    import numpy as np
    import pandas as pd

    from pycaret_server.model_report.facts_other import forecast_facts

    df = pd.DataFrame(
        {
            "month": pd.date_range("2021-01-01", periods=36, freq="MS"),
            "sales": np.arange(36, dtype=float) + 10,
        }
    )
    snap = {"setup_params": {"fh": 6, "_date_column": "month"}}

    class Fake:
        def __init__(self, last: str) -> None:
            self.last = pd.Period(last, "M")

        def predict(self, fh=None, X=None):  # noqa: N803 - sktime's name
            ix = pd.period_range(self.last + 1, periods=6, freq="M")
            return pd.Series(np.arange(6, dtype=float), index=ix)

    trained_before_test = forecast_facts(Fake("2023-06"), df, "sales", snap, {})
    assert trained_before_test is not None
    assert len(trained_before_test["chart"]["forecast"]) == 6
    assert trained_before_test["chart"]["actual"] == [40.0, 41.0, 42.0, 43.0, 44.0, 45.0]
    trained_on_everything = forecast_facts(Fake("2023-12"), df, "sales", snap, {})
    assert trained_on_everything is not None and "chart" not in trained_on_everything
