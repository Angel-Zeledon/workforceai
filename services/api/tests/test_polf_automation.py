"""PKG-F: coded schedule/webhook/git errors, cron + URL validation, template names."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.git.service import classify_push_error, redact_credentials
from pycaret_server.scheduler import classify_last_error
from pycaret_server.use_case_text import case_text

ADMIN = {
    "email": "admin@example.com",
    "password": "supersecret",
    "display_name": "Admin",
    "workspace_name": "Default",
}


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    from cryptography.fernet import Fernet

    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-32-bytes-long-string!!")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()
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
    reset_for_tests()


def _bootstrap(client: TestClient) -> tuple[dict, str]:
    r = client.post("/api/v1/setup/bootstrap", json=ADMIN)
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return headers, client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]


def test_classify_last_error() -> None:
    assert classify_last_error("ok", None) == (None, {})
    assert classify_last_error("error", "experiment not found") == (
        "schedule_experiment_missing",
        {},
    )
    assert classify_last_error("error", "ValueError: boom") == (
        "schedule_run_failed",
        {"error_type": "ValueError"},
    )
    assert classify_last_error("error", "no prose type") == ("schedule_run_failed", {})
    assert classify_last_error("skipped", "too few rows") == ("schedule_skipped", {})


def test_schedule_rejects_a_bad_cron_and_reports_error_code(client: TestClient) -> None:
    from pycaret_server.db import ScheduledJob, get_session

    headers, ws = _bootstrap(client)
    url = f"/api/v1/workspaces/{ws}/schedules"
    bad = client.post(
        url,
        json={
            "kind": "drift_check",
            "target_id": ws,
            "schedule": {"cron": "every day please"},
        },
        headers=headers,
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "schedule_cron_is_not_a_valid_crontab_expression"
    good = client.post(
        url,
        json={"kind": "drift_check", "target_id": ws, "schedule": {"cron": "0 6 * * *"}},
        headers=headers,
    )
    assert good.status_code == 201, good.text
    sid = good.json()["id"]
    assert good.json()["last_error_code"] is None
    with get_session() as s:
        row = s.get(ScheduledJob, sid)
        row.last_status = "error"
        row.last_error = "RuntimeError: nope"
        s.commit()
    body = client.get(f"/api/v1/schedules/{sid}", headers=headers).json()
    assert body["last_error"] == "RuntimeError: nope"
    assert body["last_error_code"] == "schedule_run_failed"
    assert body["last_error_params"] == {"error_type": "RuntimeError"}


def test_webhook_url_must_be_http_and_failures_are_coded(client: TestClient) -> None:
    from pycaret_server.api.webhooks import classify_last_error as wh_classify
    from pycaret_server.db import WebhookSubscription, get_session

    headers, ws = _bootstrap(client)
    url = f"/api/v1/workspaces/{ws}/webhooks"
    for bad in ("ftp://example.com/x", "not a url", "https://"):
        r = client.post(url, json={"url": bad, "event_types": ["run.failed"]}, headers=headers)
        assert r.status_code == 400, bad
        assert r.json()["code"] == "webhook_url_must_be_an_http_or_https_url"
    ok = client.post(
        url,
        json={"url": " https://hooks.example/x ", "event_types": ["run.failed"]},
        headers=headers,
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["url"] == "https://hooks.example/x"
    wid = ok.json()["id"]
    patched = client.patch(f"/api/v1/webhooks/{wid}", json={"url": "gopher://x"}, headers=headers)
    assert patched.json()["code"] == "webhook_url_must_be_an_http_or_https_url"
    with get_session() as s:
        s.get(WebhookSubscription, wid).last_error = "HTTP 503"
        s.commit()
    body = client.get(f"/api/v1/webhooks/{wid}", headers=headers).json()
    assert (body["last_error_code"], body["last_error_params"]) == (
        "webhook_http_error",
        {"status": 503},
    )
    assert wh_classify("ConnectError: refused") == (
        "webhook_unreachable",
        {"error_type": "ConnectError"},
    )
    assert wh_classify(None) == (None, {})


def test_git_errors_are_coded_and_never_leak_the_token() -> None:
    assert classify_push_error(None) is None
    assert classify_push_error("no PAT secret configured for this repo") == "git_no_token"
    assert classify_push_error("commit failed: x") == "git_commit_failed"
    assert classify_push_error("push failed: x") == "git_push_failed"
    assert classify_push_error("weird") == "git_publish_failed"
    leaked = "push failed: fatal: unable to access 'https://x-access-token:ghp_SECRET@github.com/a/b.git/'"
    assert "ghp_SECRET" not in (redact_credentials(leaked) or "")
    assert "https://***@github.com/a/b.git" in (redact_credentials(leaked) or "")


def test_use_template_accepts_localised_names(client: TestClient) -> None:
    headers, ws = _bootstrap(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/churn-prediction/use",
        json={"project_name": "Predicción de abandono"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    projects = client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json()
    assert "Predicción de abandono" in [p["name"] for p in projects]


def test_use_template_default_names_follow_request_language(client: TestClient) -> None:
    headers, ws = _bootstrap(client)
    url = f"/api/v1/workspaces/{ws}/use-case-templates/churn-prediction/use"
    es_q = client.post(f"{url}?lang=es", headers=headers)
    assert es_q.status_code == 201, es_q.text
    es_h = client.post(url, headers={**headers, "Accept-Language": "es-ES,es;q=0.9"})
    en = client.post(url, headers=headers)
    assert es_h.status_code == 201 and en.status_code == 201
    projects = {
        p["id"]: p
        for p in client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json()
    }
    spanish = case_text("churn-prediction", "es")
    english = case_text("churn-prediction", "en")
    for r in (es_q, es_h):
        proj = projects[r.json()["project_id"]]
        assert proj["name"].startswith(spanish["title"])
        assert proj["description"].startswith("Creado a partir de la plantilla")
    proj = projects[en.json()["project_id"]]
    assert proj["name"].startswith(english["title"])
    assert proj["description"].startswith("Created from the")
