"""Compute agents (bring-your-own compute): management, protocol, security, safety policy.

The protocol is exercised through the real routes with job rows seeded directly
(no training); ``test_compute_agent_e2e.py`` runs the real agent loop.
"""

from __future__ import annotations

import hashlib
import io
import time
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

API = "/api/v1"
CSV = "x1,x2,y\n" + "\n".join(f"{i % 7},{(i * 3) % 5},{i % 2}" for i in range(60)) + "\n"


def _sess():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _new_agent(w: World, name: str = "box", ws: str | None = None, who: str = "admin") -> dict:
    r = w.client.post(
        f"{API}/workspaces/{ws or w.ws}/compute-agents", json={"name": name}, headers=w.h(who)
    )
    assert r.status_code == 201, r.text
    return r.json()


def _hello(w: World, token: str, **info) -> dict:
    r = w.client.post(f"{API}/agent/hello", json=info or {"cpu_count": 4}, headers=_bearer(token))
    assert r.status_code == 200, r.text
    return r.json()


def _other_workspace(w: World) -> tuple[str, str]:
    """A second workspace with a project and experiment. Returns ``(ws, experiment)``."""
    ws = w.client.post(f"{API}/workspaces", json={"name": "Other"}, headers=w.h("admin")).json()["id"]
    p = w.client.post(f"{API}/workspaces/{ws}/projects", json={"name": "P2"}, headers=w.h("admin")).json()["id"]
    e = w.client.post(
        f"{API}/projects/{p}/experiments",
        json={"name": "E2", "task": "classification", "target": "y"},
        headers=w.h("admin"),
    ).json()["id"]
    return ws, e


def _seed_job(experiment: str, agent_id: str, ws: str, *, data_path: str | None = None, model: str = "lr") -> dict:
    """A queued run + trial + job assigned to ``agent_id`` (what dispatch would create)."""
    from pycaret_server.db import Job, Run, Trial, User

    with _sess() as db:
        admin = db.query(User).filter(User.email == "admin@example.com").one().id
        run = Run(
            experiment_id=experiment,
            status="queued",
            created_by=admin,
            snapshot={"task": "classification", "target": "y", "plan_params": {}},
        )
        db.add(run)
        db.flush()
        trial = Trial(
            run_id=run.id, experiment_id=experiment, workspace_id=ws, model_id=model,
            name=model, kind="manual", status="queued", origin="agent", agent_id=agent_id,
        )
        db.add(trial)
        db.flush()
        payload = {
            "task": "classification", "target": "y", "setup_params": {}, "plan_params": {},
            "run_id": run.id, "trial_id": trial.id, "experiment_id": experiment, "model_id": model,
        }
        if data_path:
            payload["data_source_path"] = data_path
        job = Job(
            kind="trial", status="queued", run_id=run.id, payload=payload, queue="agent",
            agent_id=agent_id, correlation_id=trial.id,
        )
        db.add(job)
        db.commit()
        return {"run": run.id, "trial": trial.id, "job": job.id}


def _claim(w: World, token: str, wait: int = 0):
    return w.client.post(f"{API}/agent/claim?wait={wait}", headers=_bearer(token))


def _upload_csv(w: World, ws: str, name: str = "data") -> tuple[str, str]:
    r = w.client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=w.h("admin"),
        data={"name": name},
        files={"file": (f"{name}.csv", io.BytesIO(CSV.encode()), "text/csv")},
    )
    assert r.status_code == 201, r.text
    ds = r.json()["id"]
    from pycaret_server.db import DataSource

    with _sess() as db:
        return ds, db.get(DataSource, ds).config["path"]


# ------------------------------------------------------------- management


def test_create_shows_token_once_and_stores_only_its_hash(world: World) -> None:
    a = _new_agent(world)
    token = a["token"]
    assert token.startswith("mlfa_") and len(token) > 40
    assert token in a["command"] and "agent" in a["command"].split()[-1]
    assert "MLFLOW_AGENT_URL=" in a["command"]
    listed = world.client.get(f"{API}/workspaces/{world.ws}/compute-agents", headers=world.h("admin")).json()
    assert [x["id"] for x in listed] == [a["id"]]
    assert "token" not in listed[0] and "command" not in listed[0]
    assert listed[0]["status"] == "offline"
    from pycaret_server.db import ComputeAgent

    with _sess() as db:
        row = db.get(ComputeAgent, a["id"])
        assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in {str(v) for v in vars(row).values()}


def test_only_workspace_admins_register_agents(world: World) -> None:
    url = f"{API}/workspaces/{world.ws}/compute-agents"
    for who in ("editor", "viewer", "wsviewer", "outsider"):
        r = world.client.post(url, json={"name": "x"}, headers=world.h(who))
        assert r.status_code == 403, (who, r.text)
    assert world.client.post(url, json={"name": "x"}, headers=world.h("wsadmin")).status_code == 201
    # any member may look, an outsider may not
    assert world.client.get(url, headers=world.h("editor")).status_code == 200
    assert world.client.get(url, headers=world.h("outsider")).status_code == 403
    # a blank name is refused
    assert world.client.post(url, json={"name": "  "}, headers=world.h("admin")).status_code == 422


def test_an_api_key_cannot_mint_or_rekey_an_agent(world: World) -> None:
    r = world.client.post(
        f"{API}/auth/api-keys", json={"name": "k", "scopes": ["read", "write"]}, headers=world.h("admin")
    )
    assert r.status_code == 201, r.text
    key = {"X-API-Key": r.json()["token"]}
    url = f"{API}/workspaces/{world.ws}/compute-agents"
    assert world.client.post(url, json={"name": "x"}, headers=key).status_code == 403
    a = _new_agent(world)
    assert world.client.post(f"{url}/{a['id']}/rotate-token", headers=key).status_code == 403


def test_demo_accounts_cannot_connect_compute() -> None:
    from pycaret_server import demo

    assert demo.route_restriction("POST", "/api/v1/workspaces/{workspace_id}/compute-agents")
    assert demo.route_restriction(
        "POST", "/api/v1/workspaces/{workspace_id}/compute-agents/{agent_id}/rotate-token"
    )


def test_plan_limit_on_the_number_of_agents(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENT_MAX_PER_WORKSPACE", "2")
    get_settings.cache_clear()
    _new_agent(world, "a")
    _new_agent(world, "b")
    r = world.client.post(f"{API}/workspaces/{world.ws}/compute-agents", json={"name": "c"}, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["code"] == "plan_limit"
    assert r.json()["params"]["limit"] == "agents"


def test_a_hosted_plan_limits_agents_by_plan(world: World, monkeypatch) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENT_MAX_PER_WORKSPACE", "50")
    get_settings.cache_clear()
    monkeypatch.setattr(plans, "_workspace_limits", lambda db, ws: ("free", get_settings().plan_limits["free"]))
    assert get_settings().plan_limits["free"].max_compute_agents == 1
    _new_agent(world, "a")
    r = world.client.post(f"{API}/workspaces/{world.ws}/compute-agents", json={"name": "b"}, headers=world.h("admin"))
    assert r.status_code == 402 and r.json()["params"]["max"] == 1


def test_rotate_kills_the_old_token_and_revoke_kills_the_agent(world: World) -> None:
    a = _new_agent(world)
    old = a["token"]
    _hello(world, old)
    r = world.client.post(
        f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}/rotate-token", headers=world.h("admin")
    )
    assert r.status_code == 200
    new = r.json()["token"]
    assert new != old and r.json()["token_rotated_at"]
    assert world.client.post(f"{API}/agent/hello", json={}, headers=_bearer(old)).status_code == 401
    _hello(world, new)
    assert world.client.delete(
        f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin")
    ).status_code == 204
    assert world.client.post(f"{API}/agent/hello", json={}, headers=_bearer(new)).status_code == 401
    rows = world.client.get(f"{API}/workspaces/{world.ws}/compute-agents", headers=world.h("admin")).json()
    assert rows[0]["status"] == "revoked"
    # a revoked agent cannot be re-keyed
    assert world.client.post(
        f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}/rotate-token", headers=world.h("admin")
    ).status_code == 409


def test_agents_of_another_workspace_are_not_reachable(world: World) -> None:
    ws2, _ = _other_workspace(world)
    other = _new_agent(world, "theirs", ws=ws2)
    base = f"{API}/workspaces/{world.ws}/compute-agents/{other['id']}"
    assert world.client.delete(base, headers=world.h("admin")).status_code == 404
    assert world.client.post(f"{base}/rotate-token", headers=world.h("admin")).status_code == 404


def test_management_calls_are_audited(world: World) -> None:
    from pycaret_server.db import AuditLog

    a = _new_agent(world)
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    with _sess() as db:
        rows = db.query(AuditLog).filter(AuditLog.path.like("%compute-agents%")).all()
    assert {r.method for r in rows} == {"POST", "DELETE"}
    assert all(r.user_id for r in rows)
    # the token never lands in the log
    assert all(a["token"] not in str(r.payload) for r in rows)


# ------------------------------------------------------------------- auth


def test_agent_routes_reject_everything_but_an_agent_token(world: World) -> None:
    a = _new_agent(world)
    c = world.client
    bad = [
        {},
        {"Authorization": "Bearer nonsense"},
        {"Authorization": "Bearer mlfa_" + "x" * 43},
        world.h("admin"),  # a user's own session token is not an agent token
        {"X-API-Key": "pck_whatever"},
    ]
    bodies = set()
    for h in bad:
        r = c.post(f"{API}/agent/hello", json={}, headers=h)
        assert r.status_code == 401, h
        bodies.add(r.text)
    assert len(bodies) == 1  # unknown / wrong / absent look the same
    # and an agent token opens no user route
    assert c.get(f"{API}/workspaces", headers=_bearer(a["token"])).status_code == 401
    assert c.get(f"{API}/workspaces/{world.ws}/compute-agents", headers=_bearer(a["token"])).status_code == 401


def test_failed_token_guessing_is_rate_limited(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENT_AUTH_FAIL_LIMIT", "3")
    get_settings.cache_clear()
    codes = [
        world.client.post(f"{API}/agent/hello", json={}, headers=_bearer("mlfa_guess")).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401] and codes[-1] == 429


def test_hello_stores_clean_hardware_info(world: World) -> None:
    a = _new_agent(world)
    h = _hello(
        world, a["token"], cpu_count=8, ram_gb=31.5, os="Linux 6", version="1",
        gpus=[{"name": "RTX 4090", "memory_gb": 24}], frameworks={"torch": True},
    )
    assert h["agent_id"] == a["id"] and h["heartbeat_interval_seconds"] >= 5
    row = world.client.get(f"{API}/workspaces/{world.ws}/compute-agents", headers=world.h("admin")).json()[0]
    assert row["status"] == "online" and row["has_gpu"] and row["cpu_count"] == 8
    assert row["gpus"][0]["name"] == "RTX 4090" and row["frameworks"] == {"torch": True}


# ----------------------------------------------------------- claim + jobs


def test_claim_is_atomic_and_scoped_to_the_agent(world: World) -> None:
    a, b = _new_agent(world, "a"), _new_agent(world, "b")
    ids = _seed_job(world.experiment, a["id"], world.ws)
    assert _claim(world, b["token"]).status_code == 204  # not b's job
    r = _claim(world, a["token"])
    assert r.status_code == 200
    job = r.json()
    assert job["job_id"] == ids["job"] and job["model_id"] == "lr"
    assert job["uploads"]["model"]["url"].startswith(f"/api/v1/agent/jobs/{ids['job']}/artifacts/model?exp=")
    assert _claim(world, a["token"]).status_code == 204  # already taken
    from pycaret_server.db import Job, Run, Trial

    with _sess() as db:
        j = db.get(Job, ids["job"])
        assert j.status == "running" and j.locked_by == f"agent:{a['id']}" and j.attempts == 1
        assert db.get(Trial, ids["trial"]).status == "running"
        assert db.get(Run, ids["run"]).status == "running"


def test_a_job_of_another_workspace_is_never_claimed_or_touched(world: World) -> None:
    ws2, exp2 = _other_workspace(world)
    mine = _new_agent(world, "mine")
    theirs = _new_agent(world, "theirs", ws=ws2)
    foreign = _seed_job(exp2, theirs["id"], ws2)
    assert _claim(world, mine["token"]).status_code == 204
    t = _bearer(mine["token"])
    jid = foreign["job"]
    miss = world.client.post(f"{API}/agent/jobs/does-not-exist/heartbeat", json={}, headers=t)
    for method, path, kw in (
        ("post", f"/agent/jobs/{jid}/heartbeat", {"json": {}}),
        ("post", f"/agent/jobs/{jid}/events", {"json": {"events": []}}),
        ("post", f"/agent/jobs/{jid}/finish", {"json": {"status": "failed", "error": "x"}}),
        ("get", f"/agent/jobs/{jid}/data", {}),
        ("put", f"/agent/jobs/{jid}/artifacts/model", {"content": b"abc"}),
    ):
        r = getattr(world.client, method)(f"{API}{path}", headers=t, **kw)
        # unknown, foreign: the same answer (the signature check may come first on signed routes)
        assert r.status_code in (403, 404), (path, r.status_code)
        if r.status_code == 404:
            assert r.json()["code"] == miss.json()["code"]
    # even a job id of an agent in the same workspace is not reachable
    sibling = _new_agent(world, "sibling")
    own = _seed_job(world.experiment, sibling["id"], world.ws)
    assert world.client.post(f"{API}/agent/jobs/{own['job']}/heartbeat", json={}, headers=t).status_code == 404


def test_heartbeat_extends_the_lease_and_reports_cancel(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    from pycaret_server.db import Job

    with _sess() as db:
        j = db.get(Job, ids["job"])
        j.heartbeat_at = datetime.now(UTC) - timedelta(seconds=60)
        db.commit()
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/heartbeat", json={"progress": "fold 1"}, headers=_bearer(a["token"]))
    assert r.status_code == 200 and r.json()["cancel"] is False
    with _sess() as db:
        assert (datetime.now(UTC) - db.get(Job, ids["job"]).heartbeat_at.replace(tzinfo=UTC)).total_seconds() < 30
    assert world.client.post(f"{API}/runs/{ids['run']}/cancel", headers=world.h("admin")).status_code == 200
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/heartbeat", json={}, headers=_bearer(a["token"]))
    assert r.json()["cancel"] is True
    # a result for a cancelled job is refused, never applied
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/finish", json={"status": "succeeded", "metrics": {"Accuracy": 1}}, headers=_bearer(a["token"]))
    assert r.status_code == 409 and r.json()["code"] == "agent_job_not_active"


def test_events_go_to_the_run_log_with_caps(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    evs = [{"kind": "fit.start", "message": f"step {i}", "payload": {"i": i}} for i in range(250)]
    r = world.client.post(f"{API}/agent/jobs/{ids['job']}/events", json={"events": evs}, headers=_bearer(a["token"]))
    assert r.status_code == 200 and r.json()["accepted"] == 200  # capped per post
    got = world.client.get(f"{API}/runs/{ids['run']}/events", headers=world.h("admin")).json()
    assert sum(1 for e in got if e["kind"] == "fit.start") == 200


# -------------------------------------------------------- data + uploads


def test_data_download_needs_a_valid_signature_and_stays_in_the_workspace(world: World, monkeypatch) -> None:
    a = _new_agent(world)
    _ds, path = _upload_csv(world, world.ws)
    ids = _seed_job(world.experiment, a["id"], world.ws, data_path=path)
    job = _claim(world, a["token"]).json()
    url = job["data"]["url"]
    assert "data_source_path" not in str(job["payload"]) or job["payload"]["data_source_path"] == "agent-data"
    assert path not in str(job)  # the server's storage location never reaches the agent
    t = _bearer(a["token"])
    assert world.client.get(f"{API}/agent/jobs/{ids['job']}/data", headers=t).status_code == 403
    assert world.client.get(url.replace("sig=", "sig=AA"), headers=t).status_code == 403
    # needs the bearer token as well as the signature
    assert world.client.get(url).status_code == 401
    ok = world.client.get(url, headers=t)
    assert ok.status_code == 200 and ok.content == CSV.encode()
    # another agent's token with this URL: 403 (the signature is bound to the agent)
    other = _new_agent(world, "other")
    assert world.client.get(url, headers=_bearer(other["token"])).status_code in (403, 404)
    # expired
    real = time.time
    monkeypatch.setattr("pycaret_server.agents.signing.time.time", lambda: real() + 100000)
    assert world.client.get(url, headers=t).status_code == 403


def test_a_forged_dataset_path_of_another_workspace_is_refused(world: World) -> None:
    ws2, _ = _other_workspace(world)
    _ds, victim_path = _upload_csv(world, ws2, "victim")
    a = _new_agent(world)
    _seed_job(world.experiment, a["id"], world.ws, data_path=victim_path)
    # the claim refuses to hand out a job whose data is not this workspace's
    assert _claim(world, a["token"]).status_code == 204
    from pycaret_server.db import Job

    with _sess() as db:
        j = db.query(Job).one()
        assert j.status == "failed"


def _upload(w: World, url: str, token: str, blob: bytes):
    return w.client.put(url, content=blob, headers={**_bearer(token), "Content-Type": "application/octet-stream"})


def test_uploads_are_signed_capped_and_quarantined(world: World, monkeypatch) -> None:
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENT_MAX_ARTIFACT_BYTES", "1000")
    get_settings.cache_clear()
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    url = job["uploads"]["model"]["url"]
    t = a["token"]
    assert _upload(world, url.split("?")[0], t, b"x").status_code == 403  # no signature
    assert _upload(world, url.replace("sig=", "sig=AA"), t, b"x").status_code == 403
    assert _upload(world, url.replace("/model?", "/onnx?"), t, b"x").status_code == 403  # bound to the resource
    assert _upload(world, url, t, b"").status_code == 400
    assert _upload(world, url, t, b"x" * 1001).status_code == 413
    ok = _upload(world, url, t, b"y" * 900)
    assert ok.status_code == 200 and ok.json()["sha256"] == hashlib.sha256(b"y" * 900).hexdigest()
    from pycaret_server.db import AgentArtifact

    with _sess() as db:
        row = db.query(AgentArtifact).one()
        assert row.status == "quarantined" and row.job_id == ids["job"]
        assert "/agent-quarantine/" in row.stored_path.replace("\\", "/")
    assert world.client.put(f"{API}/agent/jobs/{ids['job']}/artifacts/evil?exp=1&sig=1", content=b"x", headers=_bearer(t)).status_code == 404


# ------------------------------------------------------------------ finish


def _finish(w: World, token: str, job: str, **body):
    return w.client.post(f"{API}/agent/jobs/{job}/finish", json=body, headers=_bearer(token))


def test_finish_applies_the_result_like_a_hosted_trial(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    blob = b"not really a model"
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], blob).json()
    r = _finish(
        world, a["token"], ids["job"], status="succeeded",
        metrics={"Accuracy": 0.9, "AUC": None, "F1": 0.8}, params={"C": 1.0},
        explain={"importance": [{"column": "x1", "mean": 0.2, "std": 0.01}], "junk": "dropped"}, artifacts={"model": {"artifact_id": up["artifact_id"]}},
    )
    assert r.status_code == 200, r.text
    from pycaret_server.db import Job, Run, Trial

    with _sess() as db:
        t = db.get(Trial, ids["trial"])
        assert t.status == "succeeded" and t.origin == "agent" and t.agent_id == a["id"]
        assert t.stored_path is None  # the server-visible model slot stays empty
        assert t.sha256 == hashlib.sha256(blob).hexdigest() and t.size_bytes == len(blob)
        assert t.metrics["Accuracy"] == 0.9 and t.metrics.get("AUC") is None
        assert t.params["_agent"]["id"] == a["id"] and t.explain == {"status": "ok", "importance": [{"column": "x1", "mean": 0.2, "std": 0.01}]}
        assert db.get(Job, ids["job"]).status == "succeeded"
        run = db.get(Run, ids["run"])
        assert run.status == "succeeded" and run.leaderboard
    # a repeated finish is harmless; a different result is not applied
    assert _finish(world, a["token"], ids["job"], status="failed", error="late").json()["already_finished"]
    trials = world.client.get(f"{API}/runs/{ids['run']}/trials", headers=world.h("admin")).json()["items"]
    assert trials[0]["status"] == "succeeded"
    audit = _audit_actions()
    assert {"agent.job.claim", "agent.job.upload", "agent.job.finish"} <= audit


def _audit_actions() -> set[str]:
    from pycaret_server.db import AuditLog

    with _sess() as db:
        return {r.action for r in db.query(AuditLog).filter(AuditLog.method == "AGENT").all()}


def test_a_failed_result_fails_the_trial_and_the_run(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    r = _finish(world, a["token"], ids["job"], status="failed", error="ValueError: boom", error_code="some_code", error_params={})
    assert r.status_code == 200
    run = world.client.get(f"{API}/runs/{ids['run']}", headers=world.h("admin")).json()
    assert run["status"] == "failed"


def test_finish_refuses_foreign_uploads_and_oversize_results(world: World, monkeypatch) -> None:
    a, b = _new_agent(world, "a"), _new_agent(world, "b")
    ja = _seed_job(world.experiment, a["id"], world.ws)
    jb = _seed_job(world.experiment, b["id"], world.ws)
    joba, jobb = _claim(world, a["token"]).json(), _claim(world, b["token"]).json()
    up_b = _upload(world, jobb["uploads"]["model"]["url"], b["token"], b"zz").json()
    r = _finish(world, a["token"], ja["job"], status="succeeded", metrics={"Accuracy": 1},
                artifacts={"model": {"artifact_id": up_b["artifact_id"]}})
    assert r.status_code == 422 and r.json()["code"] == "agent_artifact_unknown"
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_AGENT_MAX_JSON_BYTES", "2000")
    get_settings.cache_clear()
    r = _finish(world, a["token"], ja["job"], status="succeeded", metrics={"Accuracy": 1}, params={"k": "v" * 4000})
    assert r.status_code == 413 and r.json()["code"] == "agent_result_too_large"
    del joba, jb


# ----------------------------------------------------------- requeue / loss


def _age_heartbeat(job_id: str, seconds: int = 600) -> None:
    from pycaret_server.db import Job

    with _sess() as db:
        j = db.get(Job, job_id)
        j.heartbeat_at = datetime.now(UTC) - timedelta(seconds=seconds)
        j.locked_at = j.heartbeat_at
        db.commit()


def test_a_silent_agent_gets_its_job_requeued_then_the_job_fails(world: World, monkeypatch) -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.db import Job, Trial

    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    with _sess() as db:
        db.get(Job, ids["job"]).max_attempts = 2
        db.commit()
    _claim(world, a["token"])
    _age_heartbeat(ids["job"])
    with _sess() as db:
        assert sweep(db) == {"requeued": 1, "failed": 0}
    with _sess() as db:
        j = db.get(Job, ids["job"])
        assert j.status == "queued" and j.locked_by is None and j.attempts == 1
        assert db.get(Trial, ids["trial"]).status == "queued"
    assert _claim(world, a["token"]).status_code == 200  # it can be claimed again
    _age_heartbeat(ids["job"])
    with _sess() as db:
        assert sweep(db) == {"requeued": 0, "failed": 1}
    with _sess() as db:
        t = db.get(Trial, ids["trial"])
        assert t.status == "failed" and t.params["_error"]["code"] == "agent_lost"
    assert world.client.get(f"{API}/runs/{ids['run']}", headers=world.h("admin")).json()["status"] == "failed"
    assert {"agent.job.requeue", "agent.job.agent_lost"} <= _audit_actions()


def test_a_late_result_from_a_requeued_job_is_not_applied(world: World) -> None:
    from pycaret_server.agents.service import sweep

    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    _age_heartbeat(ids["job"])
    with _sess() as db:
        sweep(db)
    r = _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1})
    assert r.status_code == 409 and r.json()["code"] == "agent_job_not_active"


def test_jobs_of_an_agent_that_never_comes_back_fail_instead_of_hanging(world: World) -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.db import ComputeAgent, Trial

    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    with _sess() as db:
        db.get(ComputeAgent, a["id"]).last_seen_at = datetime.now(UTC) - timedelta(hours=5)
        db.commit()
    with _sess() as db:
        assert sweep(db)["failed"] == 1
    with _sess() as db:
        assert db.get(Trial, ids["trial"]).params["_error"]["code"] == "agent_offline"


def test_revoking_an_agent_fails_its_jobs(world: World) -> None:
    from pycaret_server.db import Job

    a = _new_agent(world)
    queued = _seed_job(world.experiment, a["id"], world.ws)
    running = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    with _sess() as db:
        assert {db.get(Job, queued["job"]).status, db.get(Job, running["job"]).status} == {"failed"}


def test_the_longest_a_job_may_run_is_bounded(world: World, monkeypatch) -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.db import Job

    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    _claim(world, a["token"])
    with _sess() as db:
        j = db.get(Job, ids["job"])
        j.started_at = datetime.now(UTC) - timedelta(days=3)  # heartbeats are fresh
        db.commit()
    with _sess() as db:
        assert sweep(db)["failed"] == 1


# ---------------------------------------------------------------- dispatch


def _run_body(ds: str, agent: str | None, **extra) -> dict:
    body = {"plan": "create", "model_id": "lr", "data_source_id": ds, "target": "y", **extra}
    if agent:
        body["compute_agent_id"] = agent
    return body


def test_dispatch_to_an_agent_creates_jobs_only_that_agent_can_claim(world: World) -> None:
    a = _new_agent(world)
    _hello(world, a["token"])
    ds, _ = _upload_csv(world, world.ws)
    r = world.client.post(f"{API}/experiments/{world.experiment}/runs", json=_run_body(ds, a["id"]), headers=world.h("admin"))
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["snapshot"]["compute"] == {"type": "agent", "agent_id": a["id"], "agent_name": "box"}
    from pycaret_server.db import Job, Trial

    with _sess() as db:
        jobs = db.query(Job).filter(Job.run_id == run["id"]).all()
        assert len(jobs) == 1 and jobs[0].agent_id == a["id"] and jobs[0].queue == "agent"
        t = db.query(Trial).filter(Trial.run_id == run["id"]).one()
        assert t.origin == "agent" and t.agent_id == a["id"]
    time.sleep(1.0)  # nothing runs it on the server
    with _sess() as db:
        assert db.query(Job).filter(Job.run_id == run["id"]).one().status == "queued"
    other = _new_agent(world, "other")
    assert _claim(world, other["token"]).status_code == 204
    job = _claim(world, a["token"]).json()
    assert job["payload"]["data_source_path"] == "agent-data" and job["data"]["url"]


def test_dispatch_refuses_foreign_offline_or_setup_targets(world: World) -> None:
    ds, _ = _upload_csv(world, world.ws)
    url = f"{API}/experiments/{world.experiment}/runs"
    a = _new_agent(world)  # never said hello: offline
    r = world.client.post(url, json=_run_body(ds, a["id"]), headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "compute_agent_offline"
    _hello(world, a["token"])
    r = world.client.post(url, json={**_run_body(ds, a["id"]), "plan": "setup"}, headers=world.h("admin"))
    assert r.status_code == 400 and r.json()["code"] == "agent_plan_not_supported"
    ws2, _ = _other_workspace(world)
    theirs = _new_agent(world, "theirs", ws=ws2)
    _hello(world, theirs["token"])
    r = world.client.post(url, json=_run_body(ds, theirs["id"]), headers=world.h("admin"))
    assert r.status_code == 404 and r.json()["code"] == "compute_agent_not_found"
    world.client.delete(f"{API}/workspaces/{world.ws}/compute-agents/{a['id']}", headers=world.h("admin"))
    assert world.client.post(url, json=_run_body(ds, a["id"]), headers=world.h("admin")).status_code == 404


# ------------------------------------------------- the artifact safety policy


class _Bomb:
    """Unpickling this writes a marker file: the proof the server never loads agent bytes."""

    def __init__(self, marker: str) -> None:
        self.marker = marker

    def __reduce__(self):
        return (_write_marker, (self.marker,))


def _write_marker(path: str) -> str:
    open(path, "w").write("pwned")  # noqa: SIM115
    return "x"


def test_a_malicious_pickle_from_an_agent_is_never_loaded_by_the_server(world: World, tmp_path) -> None:
    import cloudpickle

    marker = tmp_path / "pwned.txt"
    evil = cloudpickle.dumps(_Bomb(str(marker)))
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], evil).json()
    assert _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 0.9},
                   artifacts={"model": {"artifact_id": up["artifact_id"]}}).status_code == 200
    h = world.h("admin")
    base = f"{API}/runs/{ids['run']}/trials/{ids['trial']}"
    attempts = [
        ("post", f"{base}/predict", {"json": {"rows": [{"x1": 1, "x2": 2}]}}),
        ("get", f"{base}/download", {}),
        ("get", f"{base}/export/joblib", {}),
        ("get", f"{base}/export/python_script", {}),
        ("get", f"{base}/export/onnx", {}),
        ("get", f"{base}/cv", {}),
        ("get", f"{base}/cohorts", {}),
        ("post", f"{base}/promote", {"json": {"name": "m"}}),
        ("post", f"{base}/tune", {"json": {}}),
        ("post", f"{base}/ensemble", {"json": {}}),
        ("get", f"{base}/plots/confusion_matrix", {}),
    ]
    refused = 0
    for method, url, kw in attempts:
        r = getattr(world.client, method)(url, headers=h, **kw)
        assert r.status_code < 500, (url, r.status_code, r.text[:200])
        if r.status_code == 409 and r.json().get("code") == "agent_model_not_loadable":
            refused += 1
    assert refused >= 8
    # a deployment of the run's best model is refused the same way
    r = world.client.post(f"{API}/runs/{ids['run']}/promote", json={"name": "m"}, headers=h)
    assert r.status_code in (400, 404, 405, 409, 422)
    # the explicit loaders refuse a quarantine location whatever route reaches them
    from pycaret_server.api.plots import _load_pipeline_artifact
    from pycaret_server.api.runs import _uri_to_local_path
    from pycaret_server.errors import ApiError
    from pycaret_server.exports.common import load_pipeline
    from pycaret_server.serving import DeploymentRegistry

    from pycaret_server.db import AgentArtifact

    with _sess() as db:
        uri = db.query(AgentArtifact).one().stored_path
    for fn in (_load_pipeline_artifact, load_pipeline, _uri_to_local_path):
        with pytest.raises(ApiError) as ei:
            fn(uri)
        assert ei.value.code == "agent_model_not_loadable"
    with pytest.raises(ApiError):
        DeploymentRegistry()._load(uri)
    assert not marker.exists()


def test_a_trial_never_points_at_quarantine_even_if_the_agent_asks(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], b"m").json()
    _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
            params={"stored_path": "file:///etc/passwd"}, stored_path="/etc/passwd",
            artifacts={"model": {"artifact_id": up["artifact_id"]}})
    from pycaret_server.db import Trial

    with _sess() as db:
        assert db.get(Trial, ids["trial"]).stored_path is None
    t = world.client.get(f"{API}/runs/{ids['run']}/trials/{ids['trial']}", headers=world.h("admin")).json()
    assert t["has_artifact"] is False if "has_artifact" in t else True


def _wait_onnx(w: World, ids: dict, artifact_id: str, expect: str) -> None:
    base = f"{API}/runs/{ids['run']}/trials/{ids['trial']}/agent-artifacts"
    deadline = time.time() + 60
    while time.time() < deadline:
        rows = w.client.get(base, headers=w.h("admin")).json()
        if rows and rows[0]["status"] != "pending":
            break
        time.sleep(0.3)
    assert rows[0]["status"] == expect, rows


@pytest.fixture(autouse=True)
def _fresh_onnx_pool():
    yield
    from pycaret_server.agents import service

    service.reset_onnx_pool()


def test_onnx_is_verified_in_an_isolated_process_and_only_then_downloadable(world: World) -> None:
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from onnx import TensorProto, helper

    def graph(domain: str = "") -> bytes:
        x = helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])
        y = helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])
        node = helper.make_node("Identity", ["x"], ["y"], domain=domain)
        m = helper.make_model(
            helper.make_graph([node], "g", [x], [y]),
            opset_imports=[helper.make_opsetid("", 13)] + ([helper.make_opsetid(domain, 1)] if domain else []),
        )
        m.ir_version = 8
        return m.SerializeToString()

    from pycaret_server.agents.onnx_check import verify_onnx_file

    p = world.client  # keep fixture alive
    del p
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        good, evil, junk = (Path(d) / n for n in ("g.onnx", "e.onnx", "j.onnx"))
        good.write_bytes(graph())
        evil.write_bytes(graph("com.evil.ops"))
        junk.write_bytes(b"MZ\x00\x01 not a graph")
        assert verify_onnx_file(str(good)).status == "verified"
        assert verify_onnx_file(str(evil)).status == "rejected"
        assert verify_onnx_file(str(junk)).status == "rejected"
    # end to end: verified -> downloadable; rejected -> not
    for blob, expect in ((graph(), "verified"), (b"junk", "rejected")):
        a = _new_agent(world, expect)
        ids = _seed_job(world.experiment, a["id"], world.ws)
        job = _claim(world, a["token"]).json()
        up = _upload(world, job["uploads"]["onnx"]["url"], a["token"], blob).json()
        r = _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
                    artifacts={"onnx": {"artifact_id": up["artifact_id"]}})
        assert r.json()["onnx"] == "pending"  # checked in the background, not in this request
        _wait_onnx(world, ids, up["artifact_id"], expect)
        base = f"{API}/runs/{ids['run']}/trials/{ids['trial']}/agent-artifacts"
        listed = world.client.get(base, headers=world.h("admin")).json()
        assert listed[0]["status"] == expect
        d = world.client.get(f"{base}/{up['artifact_id']}/download", headers=world.h("admin"))
        assert (d.status_code == 200 and d.content == blob) if expect == "verified" else d.status_code == 409
    assert onnx  # silence linters


def test_the_quarantined_model_itself_is_never_downloadable(world: World) -> None:
    a = _new_agent(world)
    ids = _seed_job(world.experiment, a["id"], world.ws)
    job = _claim(world, a["token"]).json()
    up = _upload(world, job["uploads"]["model"]["url"], a["token"], b"m").json()
    _finish(world, a["token"], ids["job"], status="succeeded", metrics={"Accuracy": 1},
            artifacts={"model": {"artifact_id": up["artifact_id"]}})
    url = f"{API}/runs/{ids['run']}/trials/{ids['trial']}/agent-artifacts/{up['artifact_id']}/download"
    r = world.client.get(url, headers=world.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "agent_artifact_not_downloadable"
    # nobody outside the project can even list them
    assert world.client.get(url.rsplit("/", 1)[0].rsplit("/", 1)[0], headers=world.h("outsider")).status_code in (403, 404)


def test_loaders_refuse_a_forged_quarantine_path_on_a_server_trial(world: World) -> None:
    from pycaret_server.agents.trust import is_quarantined, quarantine_key

    key = quarantine_key("ws", "run", "t.bin")
    assert is_quarantined(f"file:///data/artifacts/{key}") and is_quarantined(f"s3://b/{key}")
    assert not is_quarantined("file:///data/artifacts/runs/r/trials/lr-1.pkl")


def test_agent_dispatch_does_not_spend_the_hosted_gpu_plan(world: World, monkeypatch) -> None:
    """GPU training on the user's own agent is not gated by the hosted plan's GPU switch."""
    from pycaret_server.billing import plans

    seen: dict[str, bool] = {}
    real = plans.check_trial_dispatch

    def spy(db, ws, *, requested, use_gpu):
        seen["use_gpu"] = use_gpu
        return real(db, ws, requested=requested, use_gpu=use_gpu)

    monkeypatch.setattr("pycaret_server.runs.dispatch.check_trial_dispatch", spy)
    a = _new_agent(world)
    _hello(world, a["token"], gpus=[{"name": "T4"}])
    ds, _ = _upload_csv(world, world.ws)
    r = world.client.post(
        f"{API}/experiments/{world.experiment}/runs",
        json=_run_body(ds, a["id"], plan_params={"use_gpu": True}),
        headers=world.h("admin"),
    )
    assert r.status_code == 202, r.text
    assert seen["use_gpu"] is False
