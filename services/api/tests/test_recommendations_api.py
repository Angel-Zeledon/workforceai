"""Integration test for the recommendation-engine route (Sub-project C).

Exercises the full stack once: upload -> profile -> recommend -> JSON.
Fixture pattern (bootstrap, upload helper, isolated sqlite DB) mirrors
``test_session26.py``.
"""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()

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
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    event_broker.clear()

    with TestClient(create_app()) as c:
        yield c

    reset_orchestrator()
    reset_registry()
    event_broker.clear()
    reset_for_tests()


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


def _upload_csv(client: TestClient, headers: dict, ws_id: str, csv_bytes: bytes, name: str) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": (name, BytesIO(csv_bytes), "text/csv")},
        data={"name": name},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _build_csv() -> bytes:
    """A CSV engineered to trigger several rules at once:

    - ``region``: constant ("north" every row).
    - ``customer_id``: unique per row (ID-like).
    - ``income``: mostly ~50, with a handful of huge outliers (> 5% of
      rows) so RobustScaler should be recommended, not StandardScaler.
    - ``color``: 3 distinct values → low cardinality → One-Hot.
    - ``zip_code``: a distinct value per row minus a few repeats, kept
      under n_rows so it isn't ID-like, but with > 20 uniques → high
      cardinality → Frequency Encoding.
    """
    n = 40
    lines = ["region,customer_id,income,color,zip_code"]
    colors = ["red", "green", "blue"]
    for i in range(n):
        region = "north"
        customer_id = i
        # ~12% of rows are extreme outliers (>5% threshold).
        income = 5000 if i % 8 == 0 else 50 + (i % 5)
        color = colors[i % 3]
        # String-valued so pandas reads it as categorical (not numeric); 30
        # distinct values > HIGH_CARDINALITY_MIN_UNIQUE (20).
        zip_code = f"z{i % 30}"
        lines.append(f"{region},{customer_id},{income},{color},{zip_code}")
    return ("\n".join(lines) + "\n").encode()


def test_recommendations_endpoint_returns_expected_rules(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs.csv")

    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["data_source_id"] == ds_id
    recs = body["recommendations"]
    assert isinstance(recs, list) and recs

    by_rule = {rec["rule"]: rec for rec in recs}

    assert "drop_constant_columns" in by_rule
    assert by_rule["drop_constant_columns"]["step"]["columns"] == ["region"]
    assert "region" in by_rule["drop_constant_columns"]["reasoning"]

    assert "drop_id_like_columns" in by_rule
    assert by_rule["drop_id_like_columns"]["step"]["columns"] == ["customer_id"]

    assert "one_hot_low_cardinality" in by_rule
    assert by_rule["one_hot_low_cardinality"]["step"]["columns"] == ["color"]
    assert by_rule["one_hot_low_cardinality"]["step"]["type"] == "one_hot_encoding"

    assert "frequency_high_cardinality" in by_rule
    assert by_rule["frequency_high_cardinality"]["step"]["columns"] == ["zip_code"]
    assert by_rule["frequency_high_cardinality"]["step"]["type"] == "frequency_encoding"

    assert "robust_scaler_outliers" in by_rule
    assert by_rule["robust_scaler_outliers"]["step"]["columns"] == ["income"]
    assert by_rule["robust_scaler_outliers"]["step"]["type"] == "robust_scaler"
    assert "standard_scaler_normal" not in by_rule

    # Every recommendation has non-empty reasoning and the expected step shape.
    for rec in recs:
        assert rec["reasoning"]
        step = rec["step"]
        assert set(step) == {"id", "type", "columns", "params", "enabled"}
        assert step["enabled"] is True


def test_recommendations_endpoint_excludes_target_column(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs3.csv")

    # Without target_column: color (low-cardinality categorical) is
    # recommended for One-Hot Encoding as usual.
    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations", headers=headers)
    assert r.status_code == 200, r.text
    by_rule = {rec["rule"]: rec for rec in r.json()["recommendations"]}
    assert by_rule["one_hot_low_cardinality"]["step"]["columns"] == ["color"]

    # With target_column=color: it must be excluded from the encoding
    # recommendation entirely (it's the label, not a feature).
    r = client.get(
        f"/api/v1/data-sources/{ds_id}/recommendations",
        params={"target_column": "color"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    by_rule_target = {rec["rule"]: rec for rec in r.json()["recommendations"]}
    assert "one_hot_low_cardinality" not in by_rule_target
    # Everything else (unrelated to the target) is unaffected.
    assert by_rule_target["drop_constant_columns"]["step"]["columns"] == ["region"]
    assert by_rule_target["drop_id_like_columns"]["step"]["columns"] == ["customer_id"]


def test_recommendations_404_for_unknown_data_source(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    r = client.get(
        "/api/v1/data-sources/00000000-0000-0000-0000-000000000000/recommendations",
        headers=headers,
    )
    assert r.status_code == 404


def test_recommendations_requires_auth(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_id = _upload_csv(client, headers, ws_id, _build_csv(), "recs2.csv")

    # No Authorization header at all must be rejected before ever reaching
    # the recommendation logic — same auth dependency as every other
    # data-sources route.
    r = client.get(f"/api/v1/data-sources/{ds_id}/recommendations")
    assert r.status_code in (401, 403)
