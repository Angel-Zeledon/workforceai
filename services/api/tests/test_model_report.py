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
    assert "Secciones no incluidas" in txt and "preparación de los datos" in txt


def test_classification_en(world: World) -> None:
    _setup(world, "classification")
    txt = _pdf_text(_get(world, lang="en").content)
    assert "Model report: Regresion lineal" in txt
    assert "Out of every 100 cases it gets about 83 right." in txt
    assert "would get 61 right" in txt
    assert "It beats the simple rule by 22 points." in txt
    assert "What weighs most in its answers" in txt
    assert "not legal or financial advice" in txt
    assert "Sections not included" in txt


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
    assert "what weighs most" in txt  # listed as not included


def test_missing_explainability_is_said(world: World) -> None:
    _setup(world, "classification", explain=False)
    txt = _pdf_text(_get(world, lang="en").content)
    assert "What weighs most in its answers" not in txt
    assert "Sections not included" in txt and "what weighs most" in txt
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
    txt = _pdf_text(build(facts, "en", "mlflow").render())
    assert "Few rows: there are only 40" in txt
    assert 'column "leaky" is suspiciously tied' in txt
    assert "practically the same as the simple rule" in txt
    assert 'First review column "leaky"' in txt
    assert "November 23, 2026" in txt
    assert len(build(facts, "es", "mlflow").pages) <= 6
