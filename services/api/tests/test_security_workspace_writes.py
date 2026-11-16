"""Security fixes AZ-1, AZ-3 and AZ-5.

AZ-1: read-only workspace roles (``viewer``, ``service_account``) are refused
on every workspace-scoped write (deployments, registry, governance, data,
secrets and connections, batch jobs, alert rules, templates, external
deployments, git repositories).

AZ-3: ``/admin/queues``, ``/admin/workers`` and ``/admin/system`` are
superuser only, and the Redis URL is shown without its password.

AZ-5: the LLM deployment review and drift analysis need ``viewer`` on the
origin run's project and stamp the consultation with that project.
"""

from __future__ import annotations

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401


@pytest.fixture
def world(client) -> World:  # noqa: F811
    w = make_world(client)
    uid, hdr = add_user(w.ws, "svc@example.com", "service_account")
    w.headers["svc"], w.ids["svc"] = hdr, uid
    return w


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _resources(w: World) -> dict[str, str]:
    """One row of every workspace-scoped resource the sweep touches."""
    from pycaret_server.db import (
        AlertRule,
        ApprovalWorkflow,
        Connection,
        DataSource,
        Deployment,
        ExternalDeployment,
        GitRepository,
        Pipeline,
        PipelineTemplate,
        RegisteredModel,
        RegisteredModelVersion,
        Secret,
    )

    admin = w.ids["admin"]
    with _session() as db:
        pipe = Pipeline(workspace_id=w.ws, name="p", stored_path="file:///x.pkl", created_by=admin)
        spare = Pipeline(
            workspace_id=w.ws, name="spare", stored_path="file:///x.pkl", created_by=admin
        )
        db.add_all([pipe, spare])
        db.flush()
        dep = Deployment(
            workspace_id=w.ws,
            pipeline_id=pipe.id,
            endpoint_slug="dep-one",
            status="active",
            auth_mode="workspace",
            created_by=admin,
        )
        hidden = Deployment(
            workspace_id=w.ws,
            endpoint_slug="ext-hidden",
            status="external",
            auth_mode="workspace",
            created_by=admin,
        )
        rm = RegisteredModel(workspace_id=w.ws, name="m", created_by=admin)
        db.add_all([dep, hidden, rm])
        db.flush()
        v = RegisteredModelVersion(
            registered_model_id=rm.id, version=1, stored_path="file:///x.pkl"
        )
        ext = ExternalDeployment(
            workspace_id=w.ws, deployment_id=hidden.id, name="ext", platform="other"
        )
        appr = ApprovalWorkflow(
            workspace_id=w.ws,
            target_kind="thing",
            action="do",
            status="pending",
            required_approvals=2,
            approvals=[],
            requested_by=admin,
        )
        rule = AlertRule(
            workspace_id=w.ws,
            name="r",
            metric="latency_p95",
            comparator="gt",
            threshold=1.0,
            destination_kind="webhook",
            destination_config={},
            created_by=admin,
        )
        tmpl = PipelineTemplate(
            workspace_id=w.ws, name="t", task="classification", created_by=admin
        )
        repo = GitRepository(
            workspace_id=w.ws, provider="github", url="https://example.invalid/r", created_by=admin
        )
        ds = DataSource(workspace_id=w.ws, name="ds", kind="csv", created_by=admin)
        secret = Secret(workspace_id=w.ws, name="s", value_encrypted="x", created_by=admin)
        conn = Connection(workspace_id=w.ws, name="c", kind="postgres", created_by=admin)
        db.add_all([v, ext, appr, rule, tmpl, repo, ds, secret, conn])
        db.commit()
        return {
            "pipe": pipe.id,
            "spare": spare.id,
            "dep": dep.id,
            "model": rm.id,
            "version": v.id,
            "ext": ext.id,
            "approval": appr.id,
            "rule": rule.id,
            "template": tmpl.id,
            "repo": repo.id,
            "ds": ds.id,
            "secret": secret.id,
            "conn": conn.id,
        }


WRITES = [
    ("DELETE", "/api/v1/pipelines/{pipe}"),
    ("POST", "/api/v1/pipelines/{pipe}/deployments"),
    ("POST", "/api/v1/registered-models/{model}/versions/{version}/deployments"),
    ("DELETE", "/api/v1/deployments/{dep}"),
    ("POST", "/api/v1/deployments/{dep}/rollback"),
    ("POST", "/api/v1/workspaces/{ws}/registered-models"),
    ("DELETE", "/api/v1/registered-models/{model}"),
    ("POST", "/api/v1/registered-models/{model}/versions/{version}/promote"),
    ("POST", "/api/v1/registered-models/{model}/versions/{version}/request-promotion"),
    ("POST", "/api/v1/registered-models/{model}/versions/{version}/rollback"),
    ("POST", "/api/v1/workspaces/{ws}/approvals"),
    ("POST", "/api/v1/approvals/{approval}/approve"),
    ("POST", "/api/v1/approvals/{approval}/reject"),
    ("POST", "/api/v1/approvals/{approval}/execute"),
    ("POST", "/api/v1/workspaces/{ws}/data-sources/upload"),
    ("POST", "/api/v1/workspaces/{ws}/data-sources/upload-excel"),
    ("POST", "/api/v1/workspaces/{ws}/data-sources/upload-parquet"),
    ("POST", "/api/v1/workspaces/{ws}/data-sources"),
    ("DELETE", "/api/v1/data-sources/{ds}"),
    ("POST", "/api/v1/workspaces/{ws}/data-sources/from-sample"),
    ("POST", "/api/v1/workspaces/{ws}/secrets"),
    ("DELETE", "/api/v1/workspaces/{ws}/secrets/{secret}"),
    ("POST", "/api/v1/workspaces/{ws}/connections"),
    ("DELETE", "/api/v1/workspaces/{ws}/connections/{conn}"),
    ("POST", "/api/v1/deployments/{dep}/batch"),
    ("POST", "/api/v1/workspaces/{ws}/alert-rules"),
    ("PATCH", "/api/v1/alert-rules/{rule}"),
    ("DELETE", "/api/v1/alert-rules/{rule}"),
    ("POST", "/api/v1/workspaces/{ws}/pipeline-templates"),
    ("DELETE", "/api/v1/pipeline-templates/{template}"),
    ("POST", "/api/v1/workspaces/{ws}/external-deployments"),
    ("DELETE", "/api/v1/external-deployments/{ext}"),
    ("POST", "/api/v1/external-deployments/{ext}/rotate-key"),
    ("DELETE", "/api/v1/external-deployments/{ext}/key"),
    ("POST", "/api/v1/workspaces/{ws}/git-repositories"),
    ("PATCH", "/api/v1/workspaces/{ws}/git-repositories/{repo}"),
    ("DELETE", "/api/v1/workspaces/{ws}/git-repositories/{repo}"),
]

# Minimal bodies so a request gets past schema validation to the handler
# (multipart for uploads).
_BODIES = {
    "/api/v1/workspaces/{ws}/data-sources/from-sample": {"sample_name": "iris"},
    "/api/v1/workspaces/{ws}/pipeline-templates": {"name": "t2", "task": "classification"},
    "/api/v1/workspaces/{ws}/external-deployments": {
        "name": "e2",
        "trial_id": "none",
        "platform": "other",
    },
}
_UPLOAD = {"files": {"file": ("a.csv", b"a,b\n1,2\n", "text/csv")}, "data": {"name": "up"}}


def _call(w: World, method: str, path: str, who: str, ids: dict[str, str]):
    url = path.format(ws=w.ws, **ids)
    if "upload" in url or url.endswith("/batch"):
        return w.client.request(method, url, headers=w.h(who), **_UPLOAD)
    body = _BODIES.get(path, {}) if method in ("POST", "PATCH", "PUT") else None
    return w.client.request(method, url, headers=w.h(who), json=body)


@pytest.mark.parametrize("who", ["wsviewer", "svc"])
def test_read_only_roles_cannot_write_workspace_resources(world: World, who: str) -> None:
    ids = _resources(world)
    leaks = []
    for method, path in WRITES:
        r = _call(world, method, path, who, ids)
        if r.status_code != 403:
            leaks.append(f"{method} {path} -> {r.status_code} {r.text[:120]}")
    assert leaks == [], "\n".join(leaks)


def test_writers_keep_their_access(world: World) -> None:
    ids = _resources(world)
    c, h = world.client, world.h("editor")
    assert c.delete(f"/api/v1/pipeline-templates/{ids['template']}", headers=h).status_code == 204
    assert c.delete(f"/api/v1/alert-rules/{ids['rule']}", headers=h).status_code == 204
    r = c.post(f"/api/v1/external-deployments/{ids['ext']}/rotate-key", headers=h)
    assert r.status_code == 200, r.text
    r = c.post(
        f"/api/v1/pipelines/{ids['spare']}/deployments",
        json={"endpoint_slug": "editor-dep"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = c.post(f"/api/v1/approvals/{ids['approval']}/approve", json={}, headers=h)
    assert r.status_code == 200, r.text


def test_read_only_roles_can_still_read(world: World) -> None:
    ids = _resources(world)
    c, h = world.client, world.h("wsviewer")
    for url in (
        f"/api/v1/workspaces/{world.ws}/deployments",
        f"/api/v1/registered-models/{ids['model']}",
        f"/api/v1/workspaces/{world.ws}/approvals",
        f"/api/v1/workspaces/{world.ws}/pipeline-templates",
    ):
        assert c.get(url, headers=h).status_code == 200, url


# ------------------------------------------------------------------ AZ-3


@pytest.mark.parametrize(
    "path", ["/api/v1/admin/queues", "/api/v1/admin/workers", "/api/v1/admin/system"]
)
def test_queue_admin_routes_are_superuser_only(world: World, path: str) -> None:
    assert world.client.get(path, headers=world.h("wsadmin")).status_code == 403
    assert world.client.get(path, headers=world.h("editor")).status_code == 403
    assert world.client.get(path, headers=world.h("admin")).status_code == 200


def test_system_info_masks_the_redis_password(world: World, monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "redis")
    monkeypatch.setenv("PYCARET_REDIS_URL", "redis://:hunter2@redis.internal:6379/0")
    from pycaret_server.config import get_settings
    from pycaret_server.runs import queue_redis

    get_settings.cache_clear()

    def boom(url):  # noqa: ARG001
        raise ConnectionError("cannot reach redis://:hunter2@redis.internal:6379/0")

    monkeypatch.setattr(queue_redis, "is_healthy", boom)
    r = world.client.get("/api/v1/admin/system", headers=world.h("admin"))
    get_settings.cache_clear()
    assert r.status_code == 200, r.text
    assert "hunter2" not in r.text
    assert r.json()["redis"]["url"] == "redis://***@redis.internal:6379/0"


# ------------------------------------------------------------------ AZ-5


@pytest.fixture
def fake_llm(world: World):
    from pycaret_server.llm.providers import register_fake_for_tests
    from pycaret_server.llm.router import reset_router

    reset_router()
    register_fake_for_tests(
        canned_response={
            "suggested_config_json": {},
            "suggested_action": "ok",
            "reasoning_summary": "ok",
            "risk_flags": [],
        }
    )
    r = world.client.put(
        f"/api/v1/workspaces/{world.ws}/llm/settings",
        headers=world.h("admin"),
        json={"provider": "anthropic", "model_name": "claude-sonnet-4-5", "api_key": "sk"},
    )
    assert r.status_code == 200, r.text
    yield
    reset_router()


def _private_projects(monkeypatch) -> None:
    monkeypatch.setenv("PYCARET_PROJECT_DEFAULT_ROLE", "none")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()


def _origin_pipeline(w: World) -> tuple[str, str]:
    """A promoted pipeline from the world's run, deployed, with a drift report."""
    from datetime import UTC, datetime

    from pycaret_server.db import Deployment, DriftReport, Pipeline

    with _session() as db:
        p = Pipeline(
            workspace_id=w.ws,
            name="origin",
            stored_path="file:///x.pkl",
            origin_run_id=w.run,
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            endpoint_slug="origin-dep",
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.flush()
        now = datetime.now(UTC)
        rep = DriftReport(
            deployment_id=d.id,
            window_start=now,
            window_end=now,
            drift_score=0.1,
            drift_status="ok",
            sample_size=10,
            created_by=w.ids["admin"],
        )
        db.add(rep)
        db.commit()
        return p.id, rep.id


def test_review_and_drift_need_the_run_project(world: World, fake_llm, monkeypatch) -> None:
    pipeline_id, report_id = _origin_pipeline(world)
    _private_projects(monkeypatch)
    # ``editor`` is a plain member without a grant: no access to the project.
    for url, body in (
        ("/api/v1/llm/review-deployment", {"pipeline_id": pipeline_id}),
        ("/api/v1/llm/analyze-drift", {"drift_report_id": report_id}),
    ):
        r = world.client.post(url, json=body, headers=world.h("editor"))
        assert r.status_code == 404, (url, r.status_code, r.text)
        # An explicit project viewer may ask; the advice is tied to the project.
        r = world.client.post(url, json=body, headers=world.h("viewer"))
        assert r.status_code == 200, r.text
        assert r.json()["project_id"] == world.project
        cid = r.json()["id"]
        # ... so the member without access can neither list nor fetch it.
        got = world.client.get(f"/api/v1/llm/consultations/{cid}", headers=world.h("editor"))
        assert got.status_code == 404
        listed = world.client.get(
            f"/api/v1/workspaces/{world.ws}/llm/consultations", headers=world.h("editor")
        ).json()
        assert cid not in {c["id"] for c in listed}
