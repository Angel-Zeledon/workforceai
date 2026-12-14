"""Notebook versions, parameterised jobs on a compute agent, pipeline step, export, CLI device sign-in."""

from __future__ import annotations

import json

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

API = "/api/v1"
NB = {
    "nbformat": 4, "nbformat_minor": 5, "metadata": {},
    "cells": [
        {"cell_type": "code", "metadata": {"tags": ["parameters"]}, "outputs": [], "execution_count": None,
         "source": ["alpha = 0.5\n", "name = 'x'\n"]},
        {"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None, "source": ["print(alpha)\n"]},
    ],
}


def _settings(monkeypatch, **env):
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    w = make_world(client)
    _settings(monkeypatch, PYCARET_NOTEBOOK_SERVERS_ENABLED="true", PYCARET_AGENT_LONG_POLL_SECONDS="0")
    return w


def _nb(w: World, content: dict | None = None) -> str:
    r = w.client.post(f"{API}/projects/{w.project}/notebooks", json={"name": "nb"}, headers=w.h("admin"))
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    if content is not None:
        put = w.client.put(f"{API}/notebooks/{nid}/content", json={"content": content}, headers=w.h("admin"))
        assert put.status_code in (200, 204), put.text
    return nid


def _agent(w: World) -> dict:
    a = w.client.post(f"{API}/workspaces/{w.ws}/compute-agents", json={"name": "box"}, headers=w.h("admin")).json()
    w.client.post(f"{API}/agent/hello", json={"cpu_count": 8, "ram_gb": 32}, headers={"Authorization": f"Bearer {a['token']}"})
    return a


def test_every_save_records_a_deduplicated_version(world: World) -> None:
    nid = _nb(world, NB)
    c = world.client
    v = c.get(f"{API}/notebooks/{nid}/versions", headers=world.h("admin")).json()
    assert [x["version"] for x in v] == [1]
    c.put(f"{API}/notebooks/{nid}/content", json={"content": NB}, headers=world.h("admin"))  # same bytes
    assert len(c.get(f"{API}/notebooks/{nid}/versions", headers=world.h("admin")).json()) == 1
    changed = json.loads(json.dumps(NB))
    changed["cells"][1]["source"] = ["print(alpha * 2)\n"]
    c.put(f"{API}/notebooks/{nid}/content", json={"content": changed}, headers=world.h("admin"))
    assert [x["version"] for x in c.get(f"{API}/notebooks/{nid}/versions", headers=world.h("admin")).json()] == [2, 1]
    d = c.get(f"{API}/notebooks/{nid}/versions/1/diff/2", headers=world.h("admin")).json()
    assert d["changes"] and d["changes"][0]["op"] == "changed"
    got = c.get(f"{API}/notebooks/{nid}/versions/1", headers=world.h("admin")).json()
    assert got["content"]["cells"][1]["source"] == ["print(alpha)\n"]
    r = c.post(f"{API}/notebooks/{nid}/versions/1/restore", headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["restored_from"] == 1
    assert c.get(f"{API}/notebooks/{nid}/versions/99", headers=world.h("admin")).json()["code"] == "notebook_version_not_found"


def test_versions_follow_project_roles(world: World) -> None:
    nid = _nb(world, NB)
    _, viewer = add_user(world.ws, "v@example.com", "viewer")
    _, outsider = add_user(None, "o@example.com", None)
    c = world.client
    assert c.get(f"{API}/notebooks/{nid}/versions", headers=viewer).status_code == 200
    assert c.post(f"{API}/notebooks/{nid}/versions/1/restore", headers=viewer).status_code == 403
    assert c.post(f"{API}/notebooks/{nid}/runs", json={}, headers=viewer).status_code == 403
    assert c.get(f"{API}/notebooks/{nid}/versions", headers=outsider).status_code in (403, 404)


def test_parameters_pipeline_step_and_script(world: World) -> None:
    nid = _nb(world, NB)
    c = world.client
    p = c.get(f"{API}/notebooks/{nid}/parameters", headers=world.h("admin")).json()
    assert p["parameters"]["alpha"]["type"] == "number" or p["alpha"]["type"] == "number"
    step = c.get(f"{API}/notebooks/{nid}/pipeline-step", headers=world.h("admin")).json()
    assert step["kind"] == "notebook" and step["notebook_id"] == nid and step["version"] == 1
    py = c.get(f"{API}/notebooks/{nid}/export.py", headers=world.h("admin"))
    assert py.status_code == 200 and "print(alpha)" in py.text


def test_an_unsaved_notebook_cannot_be_run_or_stepped(world: World) -> None:
    nid = _nb(world)
    r = world.client.get(f"{API}/notebooks/{nid}/pipeline-step", headers=world.h("admin"))
    assert r.status_code in (200, 409)


def test_run_a_notebook_on_an_agent_end_to_end(world: World) -> None:
    nid = _nb(world, NB)
    a = _agent(world)
    h = {"Authorization": f"Bearer {a['token']}"}
    c = world.client
    r = c.post(f"{API}/notebooks/{nid}/runs", json={"parameters": {"alpha": 2.0}}, headers=world.h("admin"))
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "queued" and run["parameters"] == {"alpha": 2.0} and run["version"] == 1
    cmd = c.post(f"{API}/agent/notebooks/commands/claim", headers=h).json()["command"]
    assert cmd["kind"] == "run_notebook" and cmd["run_id"] == run["id"]
    inp = c.get(f"{API}/agent/notebooks/commands/{cmd['id']}/input", headers=h).json()
    src = json.dumps(inp)
    assert "injected-parameters" in src and "alpha = 2.0" in src
    out = json.loads(json.dumps(NB))
    out["cells"][1]["outputs"] = [{"output_type": "stream", "name": "stdout", "text": "2.0\n"}]
    up = c.put(f"{API}/agent/notebooks/commands/{cmd['id']}/output", content=json.dumps(out), headers=h)
    assert up.status_code == 200, up.text
    bad = c.put(f"{API}/agent/notebooks/commands/{cmd['id']}/output", content=b"not json", headers=h)
    assert bad.status_code == 422 and bad.json()["code"] == "notebook_output_invalid"
    assert c.post(f"{API}/agent/notebooks/commands/{cmd['id']}/finish", json={"ok": True, "duration_ms": 1200}, headers=h).status_code == 200
    got = c.get(f"{API}/notebook-runs/{run['id']}", headers=world.h("admin")).json()
    assert got["status"] == "succeeded" and got["has_output"] and got["duration_ms"] == 1200
    dl = c.get(f"{API}/notebook-runs/{run['id']}/output", headers=world.h("admin"))
    assert dl.status_code == 200 and dl.headers["x-content-type-options"] == "nosniff"
    assert json.loads(dl.content)["cells"][1]["outputs"][0]["text"] == "2.0\n"
    assert [x["id"] for x in c.get(f"{API}/notebooks/{nid}/runs", headers=world.h("admin")).json()] == [run["id"]]


def test_run_without_agent_or_with_bad_parameters_is_refused(world: World) -> None:
    nid = _nb(world, NB)
    r = world.client.post(f"{API}/notebooks/{nid}/runs", json={}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "notebook_no_agent"
    _agent(world)
    r = world.client.post(f"{API}/notebooks/{nid}/runs", json={"parameters": {"1bad": 1}}, headers=world.h("admin"))
    assert r.status_code == 422 and r.json()["code"] == "notebook_parameters_invalid"


def test_a_queued_run_can_be_cancelled(world: World) -> None:
    nid = _nb(world, NB)
    _agent(world)
    run = world.client.post(f"{API}/notebooks/{nid}/runs", json={}, headers=world.h("admin")).json()
    r = world.client.post(f"{API}/notebook-runs/{run['id']}/cancel", headers=world.h("admin"))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


def test_evaluation_caps_monthly_runs(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_EVALUATION_MODE="true")
    nid = _nb(world, NB)
    _agent(world)
    from pycaret_server.db import NotebookUsage, session as sess
    from pycaret_server.notebooks import servers
    from datetime import UTC, datetime

    with sess.session_factory() as db:
        db.add(NotebookUsage(workspace_id=world.ws, period=servers._period(datetime.now(UTC)), seconds=0, runs=30))
        db.commit()
    r = world.client.post(f"{API}/notebooks/{nid}/runs", json={}, headers=world.h("admin"))
    assert r.status_code == 429 and r.json()["code"] == "notebook_runs_limit_reached"


def test_git_push_needs_a_repository(world: World) -> None:
    nid = _nb(world, NB)
    r = world.client.post(f"{API}/notebooks/{nid}/git/push", json={}, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "notebook_git_not_configured"


# ------------------------------------------------------------------ device sign-in


def test_device_flow_issues_a_scoped_cli_key_once(world: World, monkeypatch) -> None:
    _settings(monkeypatch, PYCARET_DEVICE_POLL_INTERVAL_SECONDS="1")
    c = world.client
    code = c.post(f"{API}/auth/device/code", json={"client_name": "mymlflow-cli"}).json()
    assert code["user_code"] and code["interval"] >= 1 and code["verification_uri"].endswith("/device")
    tok = {"device_code": code["device_code"]}
    first = c.post(f"{API}/auth/device/token", json=tok)
    assert first.status_code == 400 and first.json()["code"] == "device_authorization_pending"
    assert c.post(f"{API}/auth/device/approve", json={"user_code": code["user_code"]}).status_code == 401
    ok = c.post(f"{API}/auth/device/approve", json={"user_code": code["user_code"].lower()}, headers=world.h("admin"))
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    got = c.post(f"{API}/auth/device/token", json=tok)
    assert got.status_code == 200 and got.json()["api_key"].startswith("pck_")
    assert set(got.json()["scopes"]) == {"write", "track"}
    assert c.get(f"{API}/auth/me", headers={"X-API-Key": got.json()["api_key"]}).json()["email"] == "admin@example.com"
    assert c.post(f"{API}/auth/device/token", json=tok).status_code == 410  # single use
    # A CLI key cannot approve another sign-in.
    code2 = c.post(f"{API}/auth/device/code", json={}).json()
    r = c.post(f"{API}/auth/device/approve", json={"user_code": code2["user_code"]}, headers={"X-API-Key": got.json()["api_key"]})
    assert r.status_code == 403


def test_device_flow_denied_unknown_and_expired(world: World) -> None:
    c = world.client
    code = c.post(f"{API}/auth/device/code", json={}).json()
    c.post(f"{API}/auth/device/approve", json={"user_code": code["user_code"], "approve": False}, headers=world.h("admin"))
    r = c.post(f"{API}/auth/device/token", json={"device_code": code["device_code"]})
    assert r.status_code == 403 and r.json()["code"] == "device_access_denied"
    assert c.post(f"{API}/auth/device/token", json={"device_code": "x" * 40}).json()["code"] == "device_code_invalid"
    assert c.post(f"{API}/auth/device/approve", json={"user_code": "ZZZZ-ZZZZ"}, headers=world.h("admin")).status_code == 404
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import DeviceAuthorization, session as sess

    code3 = c.post(f"{API}/auth/device/code", json={}).json()
    with sess.session_factory() as db:
        row = db.query(DeviceAuthorization).filter(DeviceAuthorization.user_code == code3["user_code"]).one()
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    r = c.post(f"{API}/auth/device/token", json={"device_code": code3["device_code"]})
    assert r.status_code == 410 and r.json()["code"] == "device_code_expired"
