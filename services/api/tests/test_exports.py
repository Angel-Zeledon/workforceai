"""Integration tests for the additional trial export formats (sub-project E).

Exercises:
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/python_script
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/notebook
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/joblib
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/onnx
- GET /api/v1/runs/{run_id}/trials/{trial_id}/export/mlflow

All five are exercised against a *real* fitted LogisticRegression trial
(iris, via the existing "create" run flow) — no mocking of the conversion
/ serialization logic, per the task brief, so a real skl2onnx or joblib
incompatibility would show up as a real test failure.

Uses the same per-test SQLite fixture + bootstrap/experiment helpers as
``test_runs.py`` (duplicated locally rather than imported cross-file,
matching this test suite's existing convention of self-contained files).
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app + orchestrator per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    app = create_app()
    with TestClient(app) as c:
        yield c

    reset_orchestrator()
    event_broker.clear()


# ---------------------------------------------------------------- helpers


def _bootstrap(client: TestClient) -> dict:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _make_classification_experiment(client: TestClient, headers: dict) -> str:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "Iris"},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "baseline",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_fitted_trial(
    client: TestClient, headers: dict, model_id: str = "lr"
) -> tuple[str, str]:
    """Submit + wait a 'create' run against iris. Returns (run_id, trial_id)."""
    exp_id = _make_classification_experiment(client, headers)
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "create",
            "model_id": model_id,
            "sklearn_dataset": "iris",
            "plan_params": {"verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]

    r = client.post(f"/api/v1/runs/{run_id}/wait?timeout_s=120", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "succeeded", body.get("error")

    r = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers)
    assert r.status_code == 200, r.text
    trials = r.json()["items"]
    assert len(trials) == 1, trials
    return run_id, trials[0]["id"]


# ---------------------------------------------------------------- tests


def test_export_unknown_format_is_400(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/carrier_pigeon",
        headers=headers,
    )
    assert r.status_code == 400
    assert "carrier_pigeon" in r.json()["detail"]


def test_export_unknown_trial_is_404(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, _trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/does-not-exist/export/joblib",
        headers=headers,
    )
    assert r.status_code == 404


def test_export_trial_without_stored_path_is_404(client: TestClient) -> None:
    """A Trial row that exists but never got an artifact (``stored_path`` is
    null -- e.g. a legacy row, or one whose artifact write failed) must 404
    like an unknown trial id, not 500.
    """
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, existing_trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    with sess_mod.session_factory() as db:
        existing = db.get(Trial, existing_trial_id)
        assert existing is not None
        orphan = Trial(
            run_id=run_id,
            experiment_id=existing.experiment_id,
            workspace_id=existing.workspace_id,
            model_id="lr",
            kind="compare",
            status="succeeded",
            stored_path=None,
        )
        db.add(orphan)
        db.commit()
        db.refresh(orphan)
        orphan_id = orphan.id

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{orphan_id}/export/joblib",
        headers=headers,
    )
    assert r.status_code == 404


def test_export_python_script(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/python_script",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/x-python")
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["content-disposition"].endswith('_export.py"')

    source = r.text
    # Must be valid, compilable Python.
    compile(source, "<export>", "exec")
    assert "joblib.load" in source
    assert "lr" in source
    # Design decision: never re-fit — no constructor-based rebuild.
    assert ".fit(" not in source


def test_export_notebook(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/notebook",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/x-ipynb+json")
    assert r.headers["content-disposition"].endswith('_export.ipynb"')

    import nbformat

    nb = nbformat.reads(r.text, as_version=4)
    nbformat.validate(nb)
    cell_types = {c.cell_type for c in nb.cells}
    assert "markdown" in cell_types
    assert "code" in cell_types
    joined_code = "\n".join(c.source for c in nb.cells if c.cell_type == "code")
    assert "joblib.load" in joined_code
    assert ".fit(" not in joined_code


def test_export_joblib_roundtrips(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/joblib",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('.joblib"')
    assert "_export" not in r.headers["content-disposition"]

    import joblib

    pipeline = joblib.load(io.BytesIO(r.content))

    # Round-trip: the reloaded pipeline predicts, matching a fresh predict
    # call against the trial via the existing /predict endpoint.
    detail = client.get(f"/api/v1/runs/{run_id}/trials/{trial_id}", headers=headers).json()
    sample_row = detail["input_schema"]["sample_row"]

    import pandas as pd

    frame = pd.DataFrame.from_records([sample_row])
    prediction = pipeline.predict(frame)
    assert len(prediction) == 1

    predict_resp = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/predict",
        json={"rows": [sample_row]},
        headers=headers,
    )
    assert predict_resp.status_code == 200, predict_resp.text
    assert str(prediction[0]) == str(predict_resp.json()["predictions"][0])


def test_export_onnx_real_logistic_regression(client: TestClient) -> None:
    """Real skl2onnx conversion (not mocked) against a real fitted LR.

    Needs the `export` extra (`pycaret-server[export]`) — ONNX is the one
    export format with an optional dependency, so this skips without it.
    The other four formats are exercised on a core-only install.
    """
    pytest.importorskip("skl2onnx")
    pytest.importorskip("onnx")

    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/onnx",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('.onnx"')
    assert "_export" not in r.headers["content-disposition"]

    import onnx

    onnx_model = onnx.load_model_from_string(r.content)
    onnx.checker.check_model(onnx_model)


def test_export_mlflow(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _headers(tokens)
    run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/export/mlflow",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    assert r.headers["content-disposition"].endswith('_mlflow_model.zip"')

    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "model/MLmodel" in names
    assert "model/model.pkl" in names
    assert "model/conda.yaml" in names
    assert "model/requirements.txt" in names

    import yaml

    mlmodel = yaml.safe_load(zf.read("model/MLmodel"))
    assert mlmodel["flavors"]["sklearn"]["pickled_model"] == "model.pkl"
    assert mlmodel["flavors"]["sklearn"]["serialization_format"] == "cloudpickle"
    assert mlmodel["flavors"]["python_function"]["loader_module"] == "mlflow.sklearn"
    assert mlmodel["flavors"]["python_function"]["model_path"] == "model.pkl"

    import cloudpickle

    pipeline = cloudpickle.loads(zf.read("model/model.pkl"))
    assert hasattr(pipeline, "predict")


def test_onnx_known_incompatible_family_reports_422() -> None:
    """Unit test of the family-detection guard, independent of conversion.

    A fake object whose module path looks like an XGBoost estimator should
    be rejected before skl2onnx is even invoked.
    """
    from pycaret_server.exports.onnx_export import (
        OnnxNotSupportedError,
        _check_known_incompatible,
    )

    class _FakeXGBClassifier:
        pass

    _FakeXGBClassifier.__module__ = "xgboost.sklearn"

    with pytest.raises(OnnxNotSupportedError, match="onnxmltools"):
        _check_known_incompatible(_FakeXGBClassifier())
