"""The data doctor routes: auth, caps, cache, dismissals, errors."""

from __future__ import annotations

from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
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
    with TestClient(create_app()) as c:
        yield c


def _setup(client: TestClient) -> tuple[dict, str, str]:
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
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    rng = np.random.default_rng(0)
    n = 300
    x = rng.normal(size=n)
    df = pd.DataFrame({"x": x, "row_id": [f"u{i}" for i in range(n)], "y": (x > 0).astype(int)})
    df["leak"] = df["y"] * 2
    up = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": ("f.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": "doc"},
    )
    assert up.status_code in (200, 201), up.text
    return headers, ws, up.json()["id"]


def test_report_has_findings_fixes_and_caps(client: TestClient) -> None:
    headers, _ws, ds = _setup(client)
    r = client.get(f"/api/v1/data-sources/{ds}/doctor", headers=headers, params={"target_column": "y"})
    assert r.status_code == 200, r.text
    body = r.json()
    codes = {f["code"]: f for f in body["findings"]}
    assert codes["target_leak"]["severity"] == "blocker"
    assert "leak" in codes["target_leak"]["columns"]
    assert "id_like" in codes
    assert body["task"] == "classification" and body["rows"] == 300
    assert body["counts"]["blocker"] >= 1 and body["cached"] is False
    assert all(f["dismissed"] is None for f in body["findings"])


def test_second_call_is_cached_and_a_refresh_clears_it(client: TestClient) -> None:
    from pycaret_server.api.data_sources import invalidate_profile_cache

    headers, _ws, ds = _setup(client)
    url = f"/api/v1/data-sources/{ds}/doctor"
    client.get(url, headers=headers, params={"target_column": "y"})
    assert client.get(url, headers=headers, params={"target_column": "y"}).json()["cached"] is True
    invalidate_profile_cache(ds)
    assert client.get(url, headers=headers, params={"target_column": "y"}).json()["cached"] is False


def test_errors_are_coded(client: TestClient) -> None:
    headers, _ws, ds = _setup(client)
    url = f"/api/v1/data-sources/{ds}/doctor"
    r = client.get(url, headers=headers, params={"target_column": "nope"})
    assert r.status_code == 422 and r.json()["code"] == "data_doctor_target_not_in_dataset"
    r = client.get(url, headers=headers, params={"task": "magic"})
    assert r.status_code == 422 and r.json()["code"] == "data_doctor_unknown_task"
    assert client.get("/api/v1/data-sources/missing/doctor", headers=headers).status_code == 404
    assert client.get(url).status_code in (401, 403)


def test_dismiss_needs_a_reason_and_is_listed_then_restored(client: TestClient) -> None:
    headers, _ws, ds = _setup(client)
    url = f"/api/v1/data-sources/{ds}/doctor"
    first = client.get(url, headers=headers, params={"target_column": "y"}).json()
    leak = next(f for f in first["findings"] if f["code"] == "target_leak")
    d = f"{url}/dismissals"
    bad = client.post(d, headers=headers, json={"key": leak["key"], "reason": "  "})
    assert bad.status_code == 422 and bad.json()["code"] == "data_doctor_dismissal_needs_a_reason"
    ok = client.post(d, headers=headers, json={"key": leak["key"], "reason": "known after the call"})
    assert ok.status_code == 200
    after = client.get(url, headers=headers, params={"target_column": "y"}).json()
    f = next(f for f in after["findings"] if f["key"] == leak["key"])
    assert f["dismissed"]["reason"] == "known after the call"
    assert after["counts"]["blocker"] == first["counts"]["blocker"] - 1
    assert client.delete(d, headers=headers, params={"key": leak["key"]}).status_code == 204
    again = client.get(url, headers=headers, params={"target_column": "y"}).json()
    assert again["counts"] == first["counts"]


def test_rate_limit(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_RATE_LIMIT_DOCTOR_USER", "2")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    headers, _ws, ds = _setup(client)
    url = f"/api/v1/data-sources/{ds}/doctor"
    codes = [client.get(url, headers=headers).status_code for _ in range(4)]
    assert codes[:2] == [200, 200] and 429 in codes[2:]
