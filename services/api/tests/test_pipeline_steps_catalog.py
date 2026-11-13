from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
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

    Base.metadata.create_all(sess_mod.engine)
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_catalog_lists_every_registered_step(client: TestClient):
    r = client.get("/api/v1/pipeline-steps/catalog")
    assert r.status_code == 200
    ids = {s["id"] for s in r.json()}
    assert "standard_scaler" in ids
    assert "one_hot_encoding" in ids
    assert len(ids) >= 24


def test_openapi_includes_pipeline_spec_routes(client: TestClient):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert any("/pipeline-specs" in p for p in paths)
    assert any("/pipeline-steps/catalog" in p for p in paths)


def test_catalog_shows_renamed_text_steps_and_extra_flags(client: TestClient):
    cards = {s["id"]: s for s in client.get("/api/v1/pipeline-steps/catalog").json()}
    assert "embeddings" not in cards
    svd = cards["svd_text_features"]
    assert svd["name"] == "SVD text features (LSA)"
    assert svd["requires_extra"] is None
    assert svd["available"] is True
    emb = cards["sentence_embeddings"]
    assert emb["name"] == "Sentence embeddings"
    assert emb["requires_extra"] == "text"
    assert isinstance(emb["available"], bool)
