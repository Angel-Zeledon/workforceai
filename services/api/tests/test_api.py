"""Integration tests for the PyCaret server API.

Uses FastAPI's TestClient + an in-memory SQLite to exercise every route.
Fresh DB per test — no state leakage.
"""

from __future__ import annotations

import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    # settings is cached; re-read by clearing the lru_cache
    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    # Rebind the engine to the test DB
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

    Base.metadata.create_all(sess_mod.engine)

    app = create_app()
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------- meta


def test_root(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["app"]
    assert r.json()["version"]


def test_healthz(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_healthz_stays_dependency_free(client: TestClient, monkeypatch) -> None:
    """Liveness must not start asserting on the database.

    nginx.ui.conf proxies /healthz, so it is a published surface — and a
    liveness probe that fails on a database blip restarts a process that
    was serving fine. /readyz is where dependency checks belong.
    """
    from pycaret_server.db import session as sess_mod

    monkeypatch.setattr(sess_mod, "engine", _broken_engine())
    assert client.get("/healthz").status_code == 200


def _broken_engine() -> Engine:
    """An engine whose ``connect()`` raises, standing in for a dead Postgres.

    Deliberately SQLite. What these tests need is a ``connect()`` that fails
    at the driver — the shape of the failure ``/readyz`` exists to catch —
    not Postgres specifically. Spelling it ``postgresql+psycopg://`` pulled
    ``psycopg`` (the optional ``postgres`` extra) into the *core* test run,
    where it errored; CI syncs ``--all-extras`` and so never saw it. Only
    the stdlib ``sqlite3`` driver is involved now.
    """
    from sqlalchemy import create_engine

    # The temp *directory* itself as the database file: sqlite3 raises
    # "unable to open database file" on every platform, with no reliance on
    # a path happening not to exist.
    unopenable = Path(tempfile.gettempdir()).as_posix()
    return create_engine(f"sqlite:///{unopenable}")


def test_readyz_reports_ok_when_the_database_answers(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "database": "ok"}


def test_readyz_returns_503_when_the_database_is_unreachable(
    client: TestClient, monkeypatch
) -> None:
    """The whole point: the api healthcheck must fail when Postgres is gone.

    web gates on `api: service_healthy` and caddy gates on web, so before
    /readyz existed the ingress came up green over an API that could not
    reach its database.
    """
    from pycaret_server.db import session as sess_mod

    monkeypatch.setattr(sess_mod, "engine", _broken_engine())

    r = client.get("/readyz")
    assert r.status_code == 503
    body = r.json()
    assert body["ok"] is False
    assert body["database"] == "unavailable"
    assert body["detail"]


def test_openapi_schema(client: TestClient) -> None:
    r = client.get("/openapi.json")
    assert r.status_code == 200
    schema = r.json()
    assert schema["info"]["title"]
    # All the expected route prefixes are present
    paths = schema["paths"]
    assert any(p.startswith("/api/v1/setup/") for p in paths)
    assert any(p.startswith("/api/v1/auth/") for p in paths)
    assert any(p.startswith("/api/v1/describe/") for p in paths)
    assert any(p.startswith("/api/v1/workspaces") for p in paths)


# ---------------------------------------------------------------- setup


def test_setup_status_before_bootstrap(client: TestClient) -> None:
    r = client.get("/api/v1/setup/status")
    assert r.status_code == 200
    body = r.json()
    assert body["is_bootstrapped"] is False
    assert body["user_count"] == 0


def test_bootstrap_rejects_weak_or_overlong_password(client: TestClient) -> None:
    for pw in ("short9999", "é" * 40):  # 9 chars; 80 UTF-8 bytes
        r = client.post(
            "/api/v1/setup/bootstrap",
            json={"email": "a@example.com", "password": pw, "workspace_name": "W"},
        )
        assert r.status_code == 422, pw


def test_bootstrap_creates_admin_and_workspace(client: TestClient) -> None:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Test Workspace",
        },
    )
    assert r.status_code == 201, r.text
    tokens = r.json()
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] > 0

    # Second attempt is rejected
    r2 = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "other@example.com",
            "password": "anotherone",
            "workspace_name": "Second Try",
        },
    )
    assert r2.status_code == 409

    # Status flipped
    r3 = client.get("/api/v1/setup/status")
    assert r3.json()["is_bootstrapped"] is True
    assert r3.json()["user_count"] == 1


# ---------------------------------------------------------------- auth + workspaces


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
    assert r.status_code == 201
    return r.json()


def _auth(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def test_auth_me(client: TestClient) -> None:
    tokens = _bootstrap(client)
    r = client.get("/api/v1/auth/me", headers=_auth(tokens))
    assert r.status_code == 200
    me = r.json()
    assert me["email"] == "admin@example.com"
    assert me["is_superuser"] is True


def test_login_and_refresh(client: TestClient) -> None:
    _bootstrap(client)
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "supersecret"},
    )
    assert r.status_code == 200
    tokens = r.json()

    # Refresh returns a new pair
    r2 = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert r2.status_code == 200
    new_tokens = r2.json()
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    # Old refresh token is now revoked
    r3 = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert r3.status_code == 401


def test_workspace_crud(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)

    r = client.get("/api/v1/workspaces", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1  # the bootstrap workspace
    first = r.json()[0]
    assert first["name"] == "Default"

    # Create a second
    r = client.post(
        "/api/v1/workspaces",
        json={"name": "Another", "description": "second"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    second_id = r.json()["id"]

    # Dup fails
    r = client.post(
        "/api/v1/workspaces",
        json={"name": "Another"},
        headers=headers,
    )
    assert r.status_code == 409

    # Delete
    r = client.delete(f"/api/v1/workspaces/{second_id}", headers=headers)
    assert r.status_code == 204
    r = client.get("/api/v1/workspaces", headers=headers)
    assert len(r.json()) == 1


def test_project_crud(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]

    # Empty list first
    r = client.get(f"/api/v1/workspaces/{ws_id}/projects", headers=headers)
    assert r.json() == []

    # Create
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "Churn", "description": "predict churn", "tags": ["v1"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    p_id = r.json()["id"]

    # Fetch
    r = client.get(f"/api/v1/workspaces/{ws_id}/projects/{p_id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["name"] == "Churn"
    assert r.json()["tags"] == ["v1"]


def test_experiment_crud(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "Churn"},
        headers=headers,
    ).json()["id"]

    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "baseline",
            "task": "classification",
            "target": "churn",
            "setup_params": {"session_id": 42, "fold": 5},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    exp = r.json()
    assert exp["task"] == "classification"
    assert exp["setup_params"]["fold"] == 5

    # Bad task
    r_bad = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={"name": "bad", "task": "elephant"},
        headers=headers,
    )
    assert r_bad.status_code == 400


# ---------------------------------------------------------------- describe (engine proxy)


def test_describe_models(client: TestClient) -> None:
    r = client.get("/api/v1/describe/models?task=classification")
    assert r.status_code == 200
    cards = r.json()
    assert len(cards) >= 15
    assert any(c["id"] == "lr" for c in cards)


def test_describe_model_not_found(client: TestClient) -> None:
    r = client.get("/api/v1/describe/models/nope?task=classification")
    assert r.status_code == 404


def test_describe_setup_params_roundtrip(client: TestClient) -> None:
    r = client.get("/api/v1/describe/setup-params?task=classification")
    assert r.status_code == 200
    schema = r.json()
    assert schema["task"] == "classification"
    assert len(schema["parameters"]) >= 10
    assert "Preprocessing" in schema["groups"]


def test_unauthenticated_routes_reject(client: TestClient) -> None:
    r = client.get("/api/v1/workspaces")
    assert r.status_code == 401
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401


def test_describe_models_list_has_family(client: TestClient) -> None:
    r = client.get("/api/v1/describe/models?task=classification")
    assert r.status_code == 200
    assert all(c["family"] for c in r.json())


def test_describe_model_returns_hyperparameters(client: TestClient) -> None:
    r = client.get("/api/v1/describe/models/rf?task=classification")
    assert r.status_code == 200
    card = r.json()
    assert card["family"] == "Trees & ensembles"
    names = {p["name"] for p in card["hyperparameters"]}
    assert {"n_estimators", "criterion"} <= names


@pytest.mark.parametrize("installed", [True, False])
def test_describe_models_neural_networks_follow_the_deep_extra(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, installed: bool
) -> None:
    """The torch / keras MLPs are listed only when their extra is importable.

    The availability probes are forced either way so the route is exercised
    without installing a framework; the containers never import one at
    catalogue time.
    """
    from pycaret.api import catalogue
    from pycaret.deep import _availability

    monkeypatch.setattr(_availability, "torch_available", lambda: installed)
    monkeypatch.setattr(_availability, "keras_available", lambda: installed)
    catalogue.model_containers.cache_clear()
    try:
        r = client.get("/api/v1/describe/models?task=regression")
        assert r.status_code == 200
        by_id = {c["id"]: c for c in r.json()}
        detail = client.get("/api/v1/describe/models/torch_mlp?task=regression")
    finally:
        catalogue.model_containers.cache_clear()

    assert by_id["mlp"]["family"] == "Neural networks"
    if installed:
        assert by_id["torch_mlp"]["family"] == "Neural networks"
        assert by_id["keras_mlp"]["family"] == "Neural networks"
        assert detail.status_code == 200
        names = {p["name"] for p in detail.json()["hyperparameters"]}
        assert {"hidden_layers", "learning_rate", "epochs", "dropout"} <= names
    else:
        assert "torch_mlp" not in by_id and "keras_mlp" not in by_id
        assert detail.status_code == 404
