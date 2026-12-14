"""Batch predictions: upload a file against a deployment, download results."""

from __future__ import annotations

import io
import time
from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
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


def _make_deployment(
    ws: str, *, classifier: bool = True, model_obj=None, dep_status: str = "active"
) -> str:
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
    model = model_obj or Pipeline([("scale", StandardScaler()), ("est", est)]).fit(X, y)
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
            status=dep_status,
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
    deadline = time.time() + scaled(60)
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
    done = _wait(
        client,
        tok,
        _post(client, tok, dep, "bad.csv", _csv(bad), ignore_extra_columns="false").json()["id"],
    )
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
    strict = _wait(
        client,
        tok,
        _post(client, tok, dep, "e.csv", _csv(df), ignore_extra_columns="false").json()["id"],
    )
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


def test_extra_columns_ignored_by_default_and_reported(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    df = _frame(20)
    df["customer_id"] = range(20)
    ok = _wait(client, tok, _post(client, tok, dep, "e.csv", _csv(df)).json()["id"])
    assert ok["status"] == "succeeded", ok
    assert ok["ignored_columns"] == ["customer_id"]
    out = pd.read_csv(
        io.BytesIO(
            client.get(f"/api/v1/batch-jobs/{ok['id']}/download", headers=_auth(tok)).content
        )
    )
    assert "customer_id" in out.columns and len(out) == 20
    clean = _wait(client, tok, _post(client, tok, dep, "c.csv", _csv(_frame(5))).json()["id"])
    assert clean["status"] == "succeeded" and clean["ignored_columns"] == []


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


# ------------------------------------------------------------ fix round 1


def _second_user_token(client) -> dict:
    """A user who belongs to no workspace of the admin (other tenant)."""
    from pycaret_server.auth.passwords import hash_password
    from pycaret_server.db import User, get_session

    s = get_session()
    try:
        s.add(
            User(
                email="other@example.com",
                password_hash=hash_password("othersecret1"),
                display_name="O",
            )
        )
        s.commit()
    finally:
        s.close()
    r = client.post(
        "/api/v1/auth/login", json={"email": "other@example.com", "password": "othersecret1"}
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_non_ascii_filename_download(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    done = _wait(client, tok, _post(client, tok, dep, "数据.csv", _csv(_frame(5))).json()["id"])
    assert done["status"] == "succeeded", done
    dl = client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok))
    assert dl.status_code == 200
    cd = dl.headers["content-disposition"]
    assert "filename*=UTF-8''%E6%95%B0%E6%8D%AE_predictions.csv" in cd
    assert cd.isascii()


def test_content_disposition_strips_hostile_characters():
    from pycaret_server.api.batch_predictions import _content_disposition

    cd = _content_disposition('a"b\r\nX-Evil: 1\\../c.csv')
    assert "\r" not in cd and "\n" not in cd and "\\" not in cd
    assert cd.count('"') == 2
    assert _content_disposition(None).startswith("attachment; filename=")


def test_other_workspace_user_is_forbidden(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    done = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(_frame(5))).json()["id"])
    assert done["status"] == "succeeded"
    other = _second_user_token(client)
    assert _post(client, other, dep, "p.csv", _csv(_frame(5))).status_code == 403
    assert client.get(f"/api/v1/batch-jobs/{done['id']}", headers=_auth(other)).status_code == 403
    dl = client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(other))
    assert dl.status_code == 403
    lst = client.get(f"/api/v1/deployments/{dep}/batch-jobs", headers=_auth(other))
    assert lst.status_code == 403


def test_inactive_deployment_conflict(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, dep_status="stopped")
    assert _post(client, tok, dep, "p.csv", _csv(_frame(3))).status_code == 409


def test_corrupt_files_fail_with_clear_error_and_job_mirrors_it(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    for name in ("bad.parquet", "bad.xlsx"):
        done = _wait(client, tok, _post(client, tok, dep, name, b"not a real file").json()["id"])
        assert done["status"] == "failed"
        assert "could not parse the uploaded" in done["error"]
    ok = _wait(client, tok, _post(client, tok, dep, "ok.csv", _csv(_frame(3))).json()["id"])
    assert ok["status"] == "succeeded"

    from pycaret_server.db import Job, get_session

    s = get_session()
    try:
        jobs = s.query(Job).filter(Job.kind == "batch_predict_file").all()
        by_status = sorted(j.status for j in jobs)
        assert by_status == ["failed", "failed", "succeeded"]
        assert all(j.error for j in jobs if j.status == "failed")
    finally:
        s.close()


class _Exploding:
    feature_names_in_ = np.array(FEATURES)

    def predict(self, X):
        raise ValueError("boom")


class _NoSchemaModel:
    """Predicts but records no feature_names_in_."""

    def predict(self, X):
        return np.zeros(len(X))


def test_prediction_exception_is_reported(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, model_obj=_Exploding())
    done = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(_frame(5))).json()["id"])
    assert done["status"] == "failed"
    assert "prediction failed: ValueError: boom" in done["error"]


def test_no_schema_skips_validation_with_warning(client, monkeypatch, caplog):
    import pycaret_server.batch_predictions as svc

    monkeypatch.setattr(svc, "_fallback_columns", lambda db, d: None)
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, model_obj=_NoSchemaModel())
    with caplog.at_level("WARNING", logger="pycaret.batch"):
        done = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(_frame(4))).json()["id"])
    assert done["status"] == "succeeded", done
    assert len(done["warnings"]) == 1
    assert "column validation was skipped" in done["warnings"][0]
    assert "no training dataset schema is available" in done["warnings"][0]
    assert any("column validation was skipped" in r.getMessage() for r in caplog.records)


def test_fallback_schema_error_is_visible(client, monkeypatch):
    import pycaret_server.batch_predictions as svc

    def _boom(db, d):
        raise RuntimeError("dataset gone")

    monkeypatch.setattr(svc, "_fallback_columns", _boom)
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, model_obj=_NoSchemaModel())
    done = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(_frame(4))).json()["id"])
    assert done["status"] == "succeeded"
    assert "RuntimeError: dataset gone" in done["warnings"][0]


def test_fallback_schema_is_used_for_validation(client, monkeypatch):
    import pycaret_server.batch_predictions as svc

    monkeypatch.setattr(svc, "_fallback_columns", lambda db, d: list(FEATURES))
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, model_obj=_NoSchemaModel())
    bad = _frame(4).drop(columns=["income"])
    done = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(bad)).json()["id"])
    assert done["status"] == "failed"
    assert done["error_details"]["missing_columns"] == ["income"]
    assert done["warnings"] == []
    ok = _wait(client, tok, _post(client, tok, dep, "p.csv", _csv(_frame(4))).json()["id"])
    assert ok["status"] == "succeeded" and ok["warnings"] == []


def test_xls_is_rejected(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    assert _post(client, tok, dep, "old.xls", b"x").status_code == 415


def _opt_out(client, tok, ws, *values):
    r = client.post(f"/api/v1/workspaces/{ws}/opt-outs", headers=_auth(tok), json={"values": list(values)})
    assert r.status_code == 200, r.text


def test_batch_leaves_opted_out_people_out(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    _opt_out(client, tok, ws, "Gone@Shop.com")
    df = _frame(4)
    df["email"] = ["a@shop.com", "gone@shop.com", "b@shop.com", "c@shop.com"]
    done = _wait(client, tok, _post(client, tok, dep, "people.csv", _csv(df)).json()["id"])
    assert done["status"] == "succeeded", done
    dl = client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok))
    out = pd.read_csv(io.BytesIO(dl.content))
    assert len(out) == 3 and "gone@shop.com" not in set(out["email"])
    state = client.get(f"/api/v1/workspaces/{ws}/opt-outs", headers=_auth(tok)).json()
    assert state["excluded_rows"] == 1


def test_batch_without_identity_column_is_refused_not_sent(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    _opt_out(client, tok, ws, "gone@shop.com")
    done = _wait(client, tok, _post(client, tok, dep, "anon.csv", _csv(_frame(3))).json()["id"])
    assert done["status"] == "failed"
    assert done["error_details"]["code"] == "opt_out_no_identity_column"
    assert client.get(f"/api/v1/batch-jobs/{done['id']}/download", headers=_auth(tok)).status_code == 409
    # Mapping a column that exists fixes it; an unrelated mapping keeps refusing.
    put = lambda cols: client.put(  # noqa: E731
        f"/api/v1/workspaces/{ws}/opt-outs/columns", headers=_auth(tok), json={"columns": cols}
    )
    assert put(["nope"]).status_code == 200
    again = _wait(client, tok, _post(client, tok, dep, "anon.csv", _csv(_frame(3))).json()["id"])
    assert again["status"] == "failed"
    df = _frame(3)
    df["buyer"] = ["gone@shop.com", "x@shop.com", "y@shop.com"]
    assert put(["buyer"]).status_code == 200
    ok = _wait(client, tok, _post(client, tok, dep, "mapped.csv", _csv(df)).json()["id"])
    assert ok["status"] == "succeeded"
    out = pd.read_csv(io.BytesIO(client.get(f"/api/v1/batch-jobs/{ok['id']}/download", headers=_auth(tok)).content))
    assert len(out) == 2
