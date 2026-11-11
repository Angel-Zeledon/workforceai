"""Batch predictions: upload a file against a deployment, download results."""

from __future__ import annotations

import io
import time
from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FEATURES = ["age", "income", "score"]


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "batch.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    with TestClient(create_app()) as c:
        yield c
    reset_registry()
    reset_orchestrator()


def _auth(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _bootstrap(client: TestClient) -> tuple[dict, str]:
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
    tok = r.json()
    ws = client.get("/api/v1/workspaces", headers=_auth(tok)).json()[0]["id"]
    return tok, ws


def _make_deployment(ws: str, *, classifier: bool = True) -> str:
    import cloudpickle
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from pycaret_server.db import Deployment, get_session
    from pycaret_server.db import Pipeline as PipelineRow
    from pycaret_server.storage import get_object_store

    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(200, 3)), columns=FEATURES)
    if classifier:
        y = (X["age"] + X["income"] > 0).astype(int)
        est = LogisticRegression()
    else:
        y = X["age"] * 2 + X["income"]
        est = LinearRegression()
    model = Pipeline([("scale", StandardScaler()), ("est", est)]).fit(X, y)
    uri = get_object_store().put_bytes("pipelines/test.pkl", cloudpickle.dumps(model))

    s = get_session()
    try:
        admin = s.execute(
            __import__("sqlalchemy").text("SELECT id FROM users WHERE email = 'admin@example.com'")
        ).scalar_one()
        pipe = PipelineRow(
            workspace_id=ws,
            name="batch-model",
            model_id="lr",
            sha256="a" * 64,
            stored_path=uri,
            tags=[],
            created_by=admin,
        )
        s.add(pipe)
        s.flush()
        dep = Deployment(
            workspace_id=ws,
            pipeline_id=pipe.id,
            endpoint_slug="batch-model-v1",
            status="active",
            auth_mode="workspace",
            created_by=admin,
        )
        s.add(dep)
        s.commit()
        return dep.id
    finally:
        s.close()


def _frame(n: int) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    return pd.DataFrame(rng.normal(size=(n, 3)), columns=FEATURES)


def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode()


def _post(client, tok, dep, name, blob, **params):
    return client.post(
        f"/api/v1/deployments/{dep}/batch",
        headers=_auth(tok),
        files={"file": (name, blob, "application/octet-stream")},
        params=params,
    )


def _wait(client, tok, batch_id) -> dict:
    deadline = time.time() + 60
    while time.time() < deadline:
        body = client.get(f"/api/v1/batch-jobs/{batch_id}", headers=_auth(tok)).json()
        if body["status"] in ("succeeded", "failed"):
            return body
        time.sleep(0.1)
    raise AssertionError("batch job did not finish")


def test_csv_batch_10000_rows(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    df = _frame(10_000)
    r = _post(client, tok, dep, "people.csv", _csv(df))
    assert r.status_code == 202, r.text
    assert r.json()["status"] in ("queued", "running", "succeeded")
    done = _wait(client, tok, r.json()["id"])
    assert done["status"] == "succeeded", done
    assert done["n_rows"] == 10_000
    assert done["output_filename"] == "people_predictions.csv"

    dl = client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok))
    assert dl.status_code == 200
    assert "people_predictions.csv" in dl.headers["content-disposition"]
    out = pd.read_csv(io.BytesIO(dl.content))
    assert len(out) == 10_000
    assert list(out.columns[:3]) == FEATURES
    assert {"prediction", "probability_0", "probability_1"} <= set(out.columns)
    np.testing.assert_allclose(out["probability_0"] + out["probability_1"], 1.0, atol=1e-6)

    listed = client.get(f"/api/v1/deployments/{dep}/batch-jobs", headers=_auth(tok)).json()
    assert [b["id"] for b in listed] == [done["id"]]


def test_parquet_and_excel_roundtrip_regressor(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, classifier=False)
    df = _frame(50)

    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    done = _wait(client, tok, _post(client, tok, dep, "x.parquet", buf.getvalue()).json()["id"])
    assert done["status"] == "succeeded", done
    out = pd.read_parquet(
        io.BytesIO(
            client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok)).content
        )
    )
    assert "prediction" in out.columns and not any(c.startswith("probability_") for c in out)

    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    done = _wait(client, tok, _post(client, tok, dep, "x.xlsx", buf.getvalue()).json()["id"])
    assert done["status"] == "succeeded", done
    out = pd.read_excel(
        io.BytesIO(
            client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok)).content
        )
    )
    assert len(out) == 50 and "prediction" in out.columns


def test_missing_and_extra_columns_are_reported(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    bad = _frame(5).drop(columns=["score"])
    bad["bogus"] = 1
    done = _wait(client, tok, _post(client, tok, dep, "bad.csv", _csv(bad)).json()["id"])
    assert done["status"] == "failed"
    assert "missing required columns: score" in done["error"]
    assert "unexpected columns: bogus" in done["error"]
    assert done["error_details"]["missing_columns"] == ["score"]
    assert done["error_details"]["extra_columns"] == ["bogus"]
    dl = client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok))
    assert dl.status_code == 409


def test_extra_columns_allowed_with_flag_and_passed_through(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    df = _frame(20)
    df["customer_id"] = range(20)
    strict = _wait(client, tok, _post(client, tok, dep, "e.csv", _csv(df)).json()["id"])
    assert strict["status"] == "failed"
    ok = _wait(
        client,
        tok,
        _post(client, tok, dep, "e.csv", _csv(df), ignore_extra_columns="true").json()["id"],
    )
    assert ok["status"] == "succeeded", ok
    out = pd.read_csv(
        io.BytesIO(
            client.get(f"/api/v1/batch-jobs/{ok['id']}/download", headers=_auth(tok)).content
        )
    )
    assert "customer_id" in out.columns and len(out) == 20


def test_upload_validation_and_limits(client, monkeypatch):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    assert _post(client, tok, dep, "x.txt", b"a,b").status_code == 415
    assert _post(client, tok, dep, "x.csv", b"").status_code == 400
    assert (
        client.post(
            "/api/v1/deployments/nope/batch", headers=_auth(tok), files={"file": ("x.csv", b"a")}
        ).status_code
        == 404
    )
    assert client.get("/api/v1/batch-jobs/nope", headers=_auth(tok)).status_code == 404

    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_BATCH_MAX_UPLOAD_BYTES", "100")
    get_settings.cache_clear()
    assert _post(client, tok, dep, "big.csv", _csv(_frame(50))).status_code == 413
    get_settings.cache_clear()


def test_requires_auth(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    r = client.post(f"/api/v1/deployments/{dep}/batch", files={"file": ("x.csv", b"a")})
    assert r.status_code in (401, 403)
