"""Start from a business question: the API pieces the web flow relies on.

The flow reuses existing routes; these tests pin the two additions (template
``model_selection`` and ``client_id`` on "use") and that a template's defaults,
renamed onto a user's own columns, are accepted by pipeline creation.
"""

from __future__ import annotations

from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.use_case_templates import TEMPLATES, get_template


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RATE_LIMIT_AGENCY_MANAGE", "10000")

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


@pytest.fixture
def plan(monkeypatch):
    """Agency mode on (``team``) or off (``free``) for every workspace."""
    from pycaret_server.agency import core
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits

    state = {"v": "team"}

    def limits(db, workspace_id):
        return state["v"], PlanLimits(**DEFAULT_PLAN_LIMITS[state["v"]])

    monkeypatch.setattr(core.plans, "_workspace_limits", limits)
    return state


def _auth(client: TestClient) -> tuple[dict, str]:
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
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return headers, ws


def _upload(client: TestClient, headers: dict, ws: str, df: pd.DataFrame, name: str) -> str:
    up = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        headers=headers,
        files={"file": (f"{name}.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": name},
    )
    assert up.status_code in (200, 201), up.text
    return up.json()["id"]


def _dataset_id(client: TestClient, headers: dict, ds: str) -> str:
    """Latest snapshot of a source, taking one first if there is none (as the web does)."""
    rows = client.get(f"/api/v1/data-sources/{ds}/datasets", headers=headers).json()
    if not rows:
        assert client.post(f"/api/v1/data-sources/{ds}/refresh", headers=headers).status_code < 300
        rows = client.get(f"/api/v1/data-sources/{ds}/datasets", headers=headers).json()
    return max(rows, key=lambda d: d["version"])["id"]


def test_templates_expose_their_model_selection(client: TestClient) -> None:
    headers, _ = _auth(client)
    body = client.get("/api/v1/use-case-templates", headers=headers).json()
    by_id = {t["id"]: t for t in body}
    for t in TEMPLATES:
        assert by_id[t.id]["model_selection"] == t.model_selection()
    daily = by_id["store-daily-forecast"]["model_selection"]
    assert daily["forecast"]["date_column"] == "fecha" and daily["sort"] == "MASE"


def test_use_template_with_client_sets_the_project_client(client: TestClient, plan) -> None:
    headers, ws = _auth(client)
    c = client.post(f"/api/v1/workspaces/{ws}/clients", headers=headers, json={"name": "Panaderia Sol"})
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use",
        headers=headers,
        json={"client_id": cid},
    )
    assert r.status_code == 201, r.text
    project = client.get(f"/api/v1/workspaces/{ws}/projects/{r.json()['project_id']}", headers=headers)
    assert project.json()["client_id"] == cid
    listed = client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers, params={"client_id": cid})
    assert [p["id"] for p in listed.json()] == [r.json()["project_id"]]


def test_use_template_without_client_keeps_no_client(client: TestClient, plan) -> None:
    headers, ws = _auth(client)
    r = client.post(f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use", headers=headers)
    assert r.status_code == 201, r.text
    project = client.get(f"/api/v1/workspaces/{ws}/projects/{r.json()['project_id']}", headers=headers)
    assert project.json()["client_id"] is None


def test_use_template_with_unknown_client_is_404_and_creates_nothing(client: TestClient, plan) -> None:
    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use",
        headers=headers,
        json={"client_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert r.status_code == 404
    assert r.json()["code"] == "client_not_found"
    assert client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json() == []


def test_use_template_with_client_without_agency_mode_is_402(client: TestClient, plan) -> None:
    headers, ws = _auth(client)
    cid = client.post(f"/api/v1/workspaces/{ws}/clients", headers=headers, json={"name": "Acme"}).json()["id"]
    plan["v"] = "free"
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use",
        headers=headers,
        json={"client_id": cid},
    )
    assert r.status_code == 402
    assert r.json()["code"] == "agency_requires_team"


def _own_spec(client, headers, ws, df, name, template_id, *, target, steps, selection):
    ds = _upload(client, headers, ws, df, name)
    dataset = _dataset_id(client, headers, ds)
    project = client.post(f"/api/v1/workspaces/{ws}/projects", headers=headers, json={"name": name})
    assert project.status_code == 201, project.text
    t = get_template(template_id)
    assert t is not None
    return client.post(
        f"/api/v1/projects/{project.json()['id']}/pipeline-specs",
        headers=headers,
        json={
            "name": name,
            "task": t.task,
            "target_column": target,
            "dataset_id": dataset,
            "steps": steps,
            "model_selection": selection,
        },
    )


def test_forecast_defaults_on_own_columns_with_a_holiday_calendar(client: TestClient) -> None:
    """Daily sales with other column names: the template's selection, date column renamed."""
    headers, ws = _auth(client)
    days = pd.date_range("2025-01-01", periods=120, freq="D")
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"day": days.strftime("%Y-%m-%d"), "revenue": rng.uniform(100, 200, 120).round(2)})
    t = get_template("store-daily-forecast")
    assert t is not None
    selection = t.model_selection()
    selection["forecast"] = {
        **selection["forecast"],
        "date_column": "day",
        "calendar": {"country": "MX", "events": True},
    }
    r = _own_spec(
        client,
        headers,
        ws,
        df,
        "my-daily-sales",
        "store-daily-forecast",
        target="revenue",
        steps=[{"id": "log-target", "type": "log_transform", "columns": ["revenue"], "params": {}, "enabled": True}],
        selection=selection,
    )
    assert r.status_code == 201, r.text
    saved = r.json()["model_selection"]
    assert saved["forecast"]["date_column"] == "day"
    assert saved["forecast"]["calendar"]["country"] == "MX"


def test_yes_no_defaults_on_own_columns_drop_the_id(client: TestClient) -> None:
    """Late invoices with other column names: the template's models, the id column left out."""
    headers, ws = _auth(client)
    rng = np.random.default_rng(2)
    n = 200
    amount = rng.uniform(100, 5000, n).round(2)
    df = pd.DataFrame(
        {
            "invoice_no": [f"F-{i}" for i in range(n)],
            "amount": amount,
            "terms_days": rng.choice([30, 60, 90], n),
            "paid_late": (amount + rng.normal(0, 1500, n) > 2500).astype(int),
        }
    )
    t = get_template("invoice-late-payment")
    assert t is not None
    r = _own_spec(
        client,
        headers,
        ws,
        df,
        "my-invoices",
        "invoice-late-payment",
        target="paid_late",
        steps=[{"id": "drop-ids", "type": "drop_columns", "columns": ["invoice_no"], "params": {}, "enabled": True}],
        selection=t.model_selection(),
    )
    assert r.status_code == 201, r.text
    spec = r.json()
    assert [s["type"] for s in spec["steps"]] == ["drop_columns"]
    assert [m["id"] for m in spec["model_selection"]["models"]] == list(t.algorithms)
    assert spec["model_selection"]["sort"] == "AUC"
