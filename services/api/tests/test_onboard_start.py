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
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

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

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


@pytest.fixture
def agency(monkeypatch):
    """Agency mode on or off through the shared check, whatever decides it on this build."""
    from pycaret_server.agency import core

    state = {"on": True}
    monkeypatch.setattr(core, "agency_allowed", lambda db, workspace_id: state["on"])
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


def test_use_template_with_client_sets_the_project_client(client: TestClient, agency) -> None:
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


def test_use_template_without_client_keeps_no_client(client: TestClient, agency) -> None:
    headers, ws = _auth(client)
    r = client.post(f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use", headers=headers)
    assert r.status_code == 201, r.text
    project = client.get(f"/api/v1/workspaces/{ws}/projects/{r.json()['project_id']}", headers=headers)
    assert project.json()["client_id"] is None


def test_use_template_with_unknown_client_is_404_and_creates_nothing(client: TestClient, agency) -> None:
    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use",
        headers=headers,
        json={"client_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert r.status_code == 404
    assert r.json()["code"] == "client_not_found"
    assert client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json() == []


def test_use_template_with_client_without_agency_mode_uses_the_shared_refusal(client: TestClient, agency) -> None:
    """Refused exactly as the shared agency gate refuses (no message of our own), nothing created."""
    from pycaret_server.agency import core
    from pycaret_server.errors import ApiError

    headers, ws = _auth(client)
    cid = client.post(f"/api/v1/workspaces/{ws}/clients", headers=headers, json={"name": "Acme"}).json()["id"]
    agency["on"] = False
    with pytest.raises(ApiError) as gate:
        core.require_agency(None, ws)  # type: ignore[arg-type]
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use",
        headers=headers,
        json={"client_id": cid},
    )
    assert r.status_code == gate.value.status_code
    assert r.json()["code"] == gate.value.code
    assert client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json() == []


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


# ── "Who should get the discount?" on example data ───────────────────────


def test_campaign_sample_is_a_fair_experiment() -> None:
    """Example data, deterministic, with a random ~30% control group and enough outcomes."""
    from pycaret_server import use_case_data
    from pycaret_server.api.sample_data import _read_catalog

    frame, _ = use_case_data.generate("caso_campana")
    row = {s.name: s for s in _read_catalog()}["caso_campana"]
    assert row.available and row.instances == len(frame) and row.target_1 == "compro"
    assert set(frame["recibio_oferta"].unique()) == {0, 1}
    assert 0.2 < 1 - frame["recibio_oferta"].mean() < 0.4
    by_arm = frame.groupby("recibio_oferta")["compro"].agg(["sum", "count"])
    assert (by_arm["sum"] >= 100).all() and ((by_arm["count"] - by_arm["sum"]) >= 100).all()
    # The offer helps on average (so the example has something to find).
    rate = frame.groupby("recibio_oferta")["compro"].mean()
    assert rate[1] > rate[0]


def test_discount_question_runs_end_to_end_on_the_campaign_sample(client: TestClient) -> None:
    """Sample table -> yes/no model with the lead-scoring defaults -> Who it helps (uplift)."""
    from _timeouts import scaled

    from pycaret_server.runs.orchestrator import get_orchestrator

    headers, ws = _auth(client)
    src = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-sample",
        headers=headers,
        json={"sample_name": "caso_campana", "name": "Example campaign (sample data)"},
    )
    assert src.status_code == 201, src.text
    dataset = _dataset_id(client, headers, src.json()["id"])
    project = client.post(f"/api/v1/workspaces/{ws}/projects", headers=headers, json={"name": "Discount"})
    assert project.status_code == 201, project.text
    t = get_template("lead-scoring")
    assert t is not None
    spec = client.post(
        f"/api/v1/projects/{project.json()['id']}/pipeline-specs",
        headers=headers,
        json={
            "name": "Who the discount works for",
            "task": "classification",
            "target_column": "compro",
            "dataset_id": dataset,
            "steps": [
                {"id": "start-drop-ids", "type": "drop_columns", "columns": ["id_cliente"], "params": {}, "enabled": True}
            ],
            "model_selection": t.model_selection(),
        },
    )
    assert spec.status_code == 201, spec.text
    run = client.post(f"/api/v1/pipeline-specs/{spec.json()['id']}/execute", headers=headers, json={})
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    get_orchestrator().wait_for(run_id, timeout=scaled(300))
    assert client.get(f"/api/v1/runs/{run_id}", headers=headers).json()["status"] == "succeeded"

    opts = client.get(f"/api/v1/runs/{run_id}/uplift", headers=headers)
    assert opts.status_code == 200, opts.text
    first = opts.json()["candidates"][0]
    assert first["column"] == "recibio_oferta" and first["suggested_treated"] == "1"
    res = client.post(
        f"/api/v1/runs/{run_id}/uplift",
        headers=headers,
        json={"treatment": "recibio_oferta", "treated_value": "1"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["treatment"]["column"] == "recibio_oferta"
    assert body["balance"]["verdict"] in ("ok", "review")
    assert body["average_effect"] and body["targeting"]
