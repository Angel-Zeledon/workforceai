"""Webhook delivery: retries, X-Mlflow-* headers, and the deployment/schedule events."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from _project_world import World, client, make_world  # noqa: F401


def _row(url: str = "https://hooks.example/x") -> SimpleNamespace:
    return SimpleNamespace(
        url=url,
        secret_encrypted=None,
        last_status_code=None,
        last_error=None,
        last_fired_at=None,
    )


class _Resp:
    def __init__(self, code: int) -> None:
        self.status_code = code
        self.ok = 200 <= code < 300


@pytest.fixture
def post_script(monkeypatch):
    """Script ``requests.post`` answers; record calls and skip the sleeps."""
    import pycaret_server.webhooks as wh

    calls: list[dict] = []
    answers: list[object] = []
    sleeps: list[float] = []

    def post(url, data=None, headers=None, timeout=None):  # noqa: ARG001
        calls.append({"url": url, "data": data, "headers": headers})
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return _Resp(a)

    monkeypatch.setattr(wh.requests, "post", post)
    monkeypatch.setattr(wh.time, "sleep", lambda s: sleeps.append(s))
    return SimpleNamespace(calls=calls, answers=answers, sleeps=sleeps)


def test_delivery_retries_up_to_three_attempts_then_succeeds(post_script):
    from pycaret_server.webhooks import _deliver

    post_script.answers += [503, ConnectionError("boom"), 200]
    row = _row()
    _deliver(None, row, "run.succeeded", {"workspace_id": "w"})
    assert len(post_script.calls) == 3
    assert len(post_script.sleeps) == 2
    assert row.last_status_code == 200
    assert row.last_error is None


def test_delivery_gives_up_after_three_attempts(post_script):
    from pycaret_server.webhooks import _deliver

    post_script.answers += [500, 500, 502]
    row = _row()
    _deliver(None, row, "run.failed", {"workspace_id": "w"})
    assert len(post_script.calls) == 3
    assert row.last_status_code == 502
    assert row.last_error == "HTTP 502"


def test_client_error_is_not_retried(post_script):
    from pycaret_server.webhooks import _deliver

    post_script.answers += [404]
    _deliver(None, _row(), "run.failed", {"workspace_id": "w"})
    assert len(post_script.calls) == 1


def test_headers_carry_both_prefixes_and_matching_delivery_id(post_script):
    from pycaret_server.webhooks import _deliver

    post_script.answers += [200]
    _deliver(None, _row(), "deployment.created", {"workspace_id": "w"})
    call = post_script.calls[0]
    h = call["headers"]
    assert h["X-Mlflow-Event"] == h["X-PyCaret-Event"] == "deployment.created"
    assert h["X-Mlflow-Delivery"] == h["X-PyCaret-Delivery"]
    assert json.loads(call["data"])["delivery_id"] == h["X-Mlflow-Delivery"]


def test_signature_headers_are_both_present(post_script):
    from pycaret_server.crypto import encrypt
    from pycaret_server.webhooks import _deliver

    post_script.answers += [200]
    row = _row()
    row.secret_encrypted = encrypt("s3cret")
    _deliver(None, row, "run.succeeded", {"workspace_id": "w"})
    h = post_script.calls[0]["headers"]
    assert h["X-Mlflow-Signature"] == h["X-PyCaret-Signature"]


# ------------------------------------------------------------------ emission


@pytest.fixture
def fired(monkeypatch):
    import pycaret_server.webhooks as wh

    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(wh, "fire_event_async", lambda e, p: calls.append((e, p)))
    return calls


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _pipelines(w: World, name: str, n: int) -> list[str]:
    from pycaret_server.db import Pipeline

    ids = []
    with _session() as db:
        for _ in range(n):
            p = Pipeline(
                workspace_id=w.ws,
                name=name,
                stored_path="file:///nonexistent.pkl",
                created_by=w.ids["admin"],
            )
            db.add(p)
            db.flush()
            ids.append(p.id)
        db.commit()
    return ids


def test_deployment_created_rollback_and_deleted_emit_events(world: World, fired):
    first, second = _pipelines(world, "churn", 2)
    r = world.client.post(
        f"/api/v1/pipelines/{first}/deployments",
        headers=world.h("admin"),
        json={"endpoint_slug": "churn-v1"},
    )
    assert r.status_code == 201, r.text
    dep = r.json()["id"]
    assert [e for e, _ in fired] == ["deployment.created"]
    assert fired[0][1]["workspace_id"] == world.ws
    assert fired[0][1]["endpoint_slug"] == "churn-v1"

    r = world.client.post(
        f"/api/v1/deployments/{dep}/rollback",
        headers=world.h("admin"),
        json={"pipeline_id": second},
    )
    assert r.status_code == 200, r.text
    assert fired[-1][0] == "deployment.rollback"
    assert fired[-1][1]["previous_pipeline_id"] == first
    assert fired[-1][1]["pipeline_id"] == second

    r = world.client.delete(f"/api/v1/deployments/{dep}", headers=world.h("admin"))
    assert r.status_code == 204
    assert fired[-1][0] == "deployment.deleted"
    assert fired[-1][1]["deployment_id"] == dep


def test_failed_schedule_tick_emits_schedule_failed(world: World, fired):
    from pycaret_server.db import ScheduledJob
    from pycaret_server.scheduler import run_retrain

    with _session() as db:
        job = ScheduledJob(
            workspace_id=world.ws,
            kind="retrain",
            target_id="00000000-0000-0000-0000-000000000000",
            schedule={"interval_seconds": 3600},
            spec={"plan": "compare"},
            enabled=True,
            created_by=world.ids["admin"],
        )
        db.add(job)
        db.commit()
        job_id = job.id

    run_retrain(job_id)
    assert [e for e, _ in fired] == ["schedule.failed"]
    payload = fired[0][1]
    assert payload["workspace_id"] == world.ws
    assert payload["schedule_id"] == job_id
    assert payload["error"] == "experiment not found"
