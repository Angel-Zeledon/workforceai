"""End to end against the real FastAPI app, in process (no network, no mocks).

The SDK is handed a Starlette ``TestClient`` (an ``httpx.Client``) as its
transport, so every call goes through the real routers, auth dependency
(API-key header + scopes) and orchestrator. Skipped when ``pycaret-server`` is
not installed, so the SDK suite stays runnable on its own.
"""

from __future__ import annotations

import os
import warnings
from collections.abc import Generator

import pytest

pytest.importorskip("pycaret_server")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from mlflow_es import Client, PermissionDeniedError  # noqa: E402

_FACTOR = float(os.environ.get("PYCARET_TEST_TIMEOUT_FACTOR", "1") or 1)
# The server in this tree reads keys from the legacy header; the SDK default
# (X-API-Key) needs the public-API branch. Both are accepted after it lands.
_KEY_HEADER = "X-PyCaret-Key"


@pytest.fixture
def app_client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "sdk.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "sdk-test-secret")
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
    from pycaret_server.storage import reset_for_tests

    Base.metadata.create_all(sess_mod.engine)
    reset_for_tests()
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()
    reset_for_tests()


def _csv() -> bytes:
    # Deterministic, separable binary target: 60 rows is enough for 3-fold CV.
    lines = ["x1,x2,label"]
    for i in range(60):
        lines.append(f"{i % 10},{(i * 7) % 13},{1 if i % 10 >= 5 else 0}")
    return ("\n".join(lines) + "\n").encode()


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_full_flow_with_api_key(app_client: TestClient, tmp_path):
    boot = app_client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "owner@example.com",
            "password": "supersecret",
            "display_name": "Owner",
            "workspace_name": "Default",
        },
    )
    assert boot.status_code == 201, boot.text

    session = Client("http://testserver", token=boot.json()["access_token"], http_client=app_client)
    key = session.auth.create_api_key("sdk-test", scopes=["read", "write", "predict"])
    assert key.token and key.token.startswith("pck_")
    read_key = session.auth.create_api_key("read-only", scopes=["read"])

    client = Client(
        "http://testserver", api_key=key.token, api_key_header=_KEY_HEADER, http_client=app_client
    )
    assert client.auth.me().email == "owner@example.com"

    ws = client.workspaces.list()[0]
    project = client.projects.create(ws.id, "SDK")
    assert project.id in [p.id for p in client.projects.list(ws.id)]

    ds = client.datasets.upload(ws.id, _csv(), name="toy", filename="toy.csv")
    assert ds.kind == "csv_upload" and ds.rows == 60
    assert [d.id for d in client.datasets.list(ws.id)] == [ds.id]
    profile = client.datasets.profile(ds.id, target_column="label")
    assert profile.shape == {"rows": 60, "cols": 3}

    run = client.train(
        project.id,
        ds.id,
        "label",
        task="classification",
        plan="create",
        model_id="lr",
        fold_strategy="stratifiedkfold",
        fold=3,
        session_id=7,
    )
    run = client.runs.wait(run.id, timeout=180 * _FACTOR, poll_interval=0.5)
    assert run.succeeded, run.error
    assert run.snapshot["setup_params"]["fold_strategy"] == "stratifiedkfold"

    best = client.runs.best_trial(run.id)
    assert best is not None and best.model_id == "lr" and best.has_artifact
    blob = client.runs.download_trial(run.id, best.id)
    assert isinstance(blob, bytes) and len(blob) > 100
    saved = client.runs.download_trial(run.id, best.id, tmp_path / "model.pkl")
    assert saved.read_bytes() == blob

    model = client.models.register(run.id, best.id, "toy-model")
    assert model.version == 1 and model.registered_model_id

    dep = client.deployments.create(model.pipeline_id, "toy-model-v1")
    assert client.deployments.status(dep.id).status == "active"

    one = client.deployments.predict(dep.endpoint_slug, {"x1": 9, "x2": 3})
    many = client.deployments.predict(dep.endpoint_slug, [{"x1": 1, "x2": 3}, {"x1": 8, "x2": 1}])
    assert len(one.values) == 1 and len(many.values) == 2

    assert client.drift.list(dep.id) == []
    assert client.drift.latest(dep.id) is None

    # The SDK obeys the API's authz: a read-scoped key cannot write.
    reader = Client(
        "http://testserver",
        api_key=read_key.token,
        api_key_header=_KEY_HEADER,
        http_client=app_client,
    )
    assert reader.workspaces.list()[0].id == ws.id
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(PermissionDeniedError):
            reader.projects.create(ws.id, "nope")
