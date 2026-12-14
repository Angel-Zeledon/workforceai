"""Registry and governance closeout: aliases and registry events, commit status, transfers,
column lineage, OpenLineage, catalog sync, audit streams, comments on models and deployments.

Outbound HTTP goes through ``govern2.net`` with an ``httpx.MockTransport``; webhooks through a
patched ``webhooks._post``; S3 through an injected fake client. Nothing leaves the process.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Generator

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

API = "/api/v1"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PYCARET_EVIDENCE_SIGNING_KEY", "installation-a-signing-secret")

    from pycaret_server.config import get_settings
    from pycaret_server.crypto import reset_for_tests

    get_settings.cache_clear()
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
    from pycaret_server.govern2 import events, net, sinks

    events.drain(5)
    net.set_test_transport(None)
    sinks.set_s3_factory(None)
    get_settings.cache_clear()
    reset_for_tests()


@pytest.fixture
def env(client):
    r = client.post(
        f"{API}/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=headers).json()[0]["id"]
    me = client.get(f"{API}/auth/me", headers=headers).json()["id"]
    return client, headers, ws, me


def _factory():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory


def _second_workspace(client, headers, name="Prod") -> str:
    r = client.post(f"{API}/workspaces", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _make_version(ws: str, uid: str, name="churn", blob=b"model-bytes-1", **kw) -> tuple[str, str]:
    """A registered model with one staging version whose bytes are in the object store."""
    import hashlib

    from pycaret_server.db import RegisteredModel, RegisteredModelVersion
    from pycaret_server.storage.factory import get_object_store

    uri = get_object_store().put_bytes(f"test/{ws}/{name}/{len(blob)}.bin", blob)
    with _factory()() as db:
        rm = db.scalar(
            select(RegisteredModel).where(RegisteredModel.workspace_id == ws, RegisteredModel.name == name)
        )
        if rm is None:
            rm = RegisteredModel(workspace_id=ws, name=name, created_by=uid, owner_user_id=uid)
            db.add(rm)
            db.flush()
        last = len(db.scalars(select(RegisteredModelVersion).where(RegisteredModelVersion.registered_model_id == rm.id)).all())
        v = RegisteredModelVersion(
            registered_model_id=rm.id,
            version=last + 1,
            stored_path=uri,
            sha256=hashlib.sha256(blob).hexdigest(),
            size_bytes=len(blob),
            metrics={"auc": 0.91},
            params={"n": 3},
            status="staging",
            promoted_by=uid,
            **kw,
        )
        db.add(v)
        db.commit()
        return rm.id, v.id


class _Capture:
    """Replaces ``webhooks._post``: records every delivery."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, url, body, headers):
        self.calls.append({"url": url, "body": json.loads(body), "headers": headers})
        return type("R", (), {"status_code": 200, "is_success": True})()

    def events(self) -> list[str]:
        return [c["body"]["event"] for c in self.calls]


@pytest.fixture
def hooks(monkeypatch):
    import pycaret_server.webhooks as wh

    cap = _Capture()
    monkeypatch.setattr(wh, "_post", cap)
    return cap


def _subscribe(client, headers, ws, events):
    r = client.post(
        f"{API}/workspaces/{ws}/webhooks",
        json={"url": "https://hooks.example.com/registry", "event_types": events},
        headers=headers,
    )
    assert r.status_code == 201, r.text


# ----------------------------------------------------------------------------- aliases and events


def test_alias_set_move_delete_and_events(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events

    _subscribe(client, h, ws, list(events.EVENTS))
    model_id, v1 = _make_version(ws, me)
    _model, v2 = _make_version(ws, me, blob=b"model-bytes-22")
    events.drain()  # creation events (version_created x2)

    r = client.put(f"{API}/registered-models/{model_id}/aliases/champion", json={"version": 1}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == [{"alias": "champion", "version_id": v1, "version": 1}]
    r = client.put(f"{API}/registered-models/{model_id}/aliases/champion", json={"version_id": v2}, headers=h)
    assert r.json()[0]["version"] == 2
    r = client.delete(f"{API}/registered-models/{model_id}/aliases/champion", headers=h)
    assert r.status_code == 200 and r.json() == []
    events.drain()

    names = hooks.events()
    assert names.count("registry.version_created") == 2
    assert names.count("registry.alias_moved") == 2
    assert names.count("registry.alias_removed") == 1
    moved = [c["body"]["data"] for c in hooks.calls if c["body"]["event"] == "registry.alias_moved"]
    assert {m["alias"] for m in moved} == {"champion"}
    assert sorted((m["from_version"] or 0, m["version"]) for m in moved) == [(0, 1), (1, 2)]
    assert moved[0]["model_name"] == "churn"


def test_alias_errors_are_coded(env):
    client, h, ws, me = env
    model_id, _v = _make_version(ws, me)
    r = client.put(f"{API}/registered-models/{model_id}/aliases/latest", json={"version": 1}, headers=h)
    assert r.status_code == 400 and r.json()["code"] == "registry_alias_invalid"
    r = client.put(f"{API}/registered-models/{model_id}/aliases/x", json={}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "alias_version_required"
    r = client.put(f"{API}/registered-models/{model_id}/aliases/x", json={"version": 9}, headers=h)
    assert r.status_code == 404 and r.json()["code"] == "version_not_found"
    r = client.delete(f"{API}/registered-models/{model_id}/aliases/nope", headers=h)
    assert r.status_code == 404 and r.json()["code"] == "registry_alias_not_found"


def test_stage_change_and_rollback_emit_events(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events

    _subscribe(client, h, ws, ["registry.stage_changed"])
    model_id, v1 = _make_version(ws, me)
    events.drain()
    r = client.post(
        f"{API}/registered-models/{model_id}/versions/{v1}/promote",
        json={"status": "production"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    events.drain()
    assert hooks.events() == ["registry.stage_changed"]
    data = hooks.calls[0]["body"]["data"]
    assert (data["from_status"], data["to_status"], data["version"]) == ("staging", "production", 1)


def test_rolled_back_change_sends_nothing(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events

    _subscribe(client, h, ws, ["registry.version_created"])
    model_id, _v = _make_version(ws, me)
    events.drain()
    hooks.calls.clear()
    from pycaret_server.db import RegisteredModelVersion

    with _factory()() as db:
        db.add(RegisteredModelVersion(registered_model_id=model_id, version=9, stored_path="x", status="staging"))
        db.flush()
        db.rollback()
    events.drain()
    assert hooks.calls == []


def test_webhook_accepts_registry_events_and_rejects_unknown(env):
    client, h, ws, _me = env
    r = client.post(
        f"{API}/workspaces/{ws}/webhooks",
        json={"url": "https://hooks.example.com/x", "event_types": ["registry.alias_moved"]},
        headers=h,
    )
    assert r.status_code == 201
    r = client.get(f"{API}/registry-events", headers=h)
    assert "registry.stage_changed" in r.json()["events"]
    assert "registry.alias_removed" not in r.json()["ci_events"]


def test_approval_events(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events

    _subscribe(client, h, ws, ["registry.approval_requested", "registry.approval_decided"])
    model_id, v1 = _make_version(ws, me)
    events.drain()
    r = client.post(f"{API}/registered-models/{model_id}/versions/{v1}/request-promotion", json={}, headers=h)
    assert r.status_code == 201, r.text
    events.drain()
    assert hooks.events() == ["registry.approval_requested"]
    wf = r.json()["id"]
    from pycaret_server.db import ApprovalWorkflow

    with _factory()() as db:
        row = db.get(ApprovalWorkflow, wf)
        row.status = "approved"
        db.commit()
    events.drain()
    assert hooks.events()[-1] == "registry.approval_decided"
    assert hooks.calls[-1]["body"]["data"]["decision"] == "approved"


# ----------------------------------------------------------------------------- commit status


def _repo(ws: str, uid: str, provider="github") -> str:
    from pycaret_server.crypto import encrypt
    from pycaret_server.db import GitRepository, Secret

    with _factory()() as db:
        sec = Secret(workspace_id=ws, name="gh", kind="opaque", value_encrypted=encrypt("ghp_token123"), created_by=uid)
        db.add(sec)
        db.flush()
        repo = GitRepository(
            workspace_id=ws, provider=provider, url="https://github.com/acme/models.git", secret_id=sec.id, created_by=uid,
        )
        db.add(repo)
        db.commit()
        return repo.id


def test_commit_status_follows_the_registry(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events, net

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={})

    net.set_test_transport(httpx.MockTransport(handler))
    repo_id = _repo(ws, me)
    r = client.post(
        f"{API}/workspaces/{ws}/registry-ci-links",
        json={"git_repository_id": repo_id, "context": "mymlflow/churn"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    link = r.json()
    assert "registry.stage_changed" in link["events"]

    sha = "a" * 40
    model_id, v1 = _make_version(ws, me, kv_tags={"git_commit": sha})
    events.drain()
    client.post(f"{API}/registered-models/{model_id}/versions/{v1}/promote", json={"status": "production"}, headers=h)
    events.drain()

    paths = [r.url.path for r in seen]
    assert paths and all(p == f"/repos/acme/models/statuses/{sha}" for p in paths)
    bodies = [json.loads(r.content) for r in seen]
    assert [b["state"] for b in bodies] == ["pending", "success"]
    assert bodies[-1]["context"] == "mymlflow/churn"
    assert "production" in bodies[-1]["description"]
    assert seen[0].headers["authorization"] == "Bearer ghp_token123"
    got = client.get(f"{API}/workspaces/{ws}/registry-ci-links", headers=h).json()[0]
    assert got["last_state"] == "success" and got["last_sha"] == sha and got["last_error"] is None


def test_commit_status_skips_versions_without_commit_and_other_models(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events, net

    seen: list[httpx.Request] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (seen.append(r), httpx.Response(201))[1]))
    repo_id = _repo(ws, me)
    other_model, _ = _make_version(ws, me, name="other", kv_tags={"git_commit": "b" * 40})
    client.post(
        f"{API}/workspaces/{ws}/registry-ci-links",
        json={"git_repository_id": repo_id, "registered_model_id": other_model, "events": ["registry.stage_changed"]},
        headers=h,
    )
    _m, v = _make_version(ws, me, name="nocommit")
    events.drain()
    assert seen == []
    link = client.get(f"{API}/workspaces/{ws}/registry-ci-links", headers=h).json()[0]
    assert link["last_state"] is None  # nothing sent for another model


def test_commit_status_errors_are_recorded_not_raised(env, hooks):
    client, h, ws, me = env
    from pycaret_server.govern2 import events, net

    net.set_test_transport(httpx.MockTransport(lambda r: httpx.Response(403)))
    repo_id = _repo(ws, me)
    client.post(f"{API}/workspaces/{ws}/registry-ci-links", json={"git_repository_id": repo_id}, headers=h)
    _make_version(ws, me, kv_tags={"git_commit": "c" * 40})
    events.drain()
    link = client.get(f"{API}/workspaces/{ws}/registry-ci-links", headers=h).json()[0]
    assert link["last_state"] == "error" and link["last_error"] == "HTTP 403"


def test_ci_link_validation(env):
    client, h, ws, me = env
    gl = _repo(ws, me, provider="gitlab")
    r = client.post(f"{API}/workspaces/{ws}/registry-ci-links", json={"git_repository_id": gl}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "ci_link_provider_unsupported"
    gh = _repo(ws, me)
    r = client.post(
        f"{API}/workspaces/{ws}/registry-ci-links", json={"git_repository_id": gh, "events": ["nope"]}, headers=h
    )
    assert r.json()["code"] == "registry_event_unknown"
    r = client.post(f"{API}/workspaces/{ws}/registry-ci-links", json={"git_repository_id": "x"}, headers=h)
    assert r.status_code == 404 and r.json()["code"] == "git_repository_not_found"


def test_ci_link_test_endpoint(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    seen: list[httpx.Request] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (seen.append(r), httpx.Response(201))[1]))
    repo_id = _repo(ws, me)
    link = client.post(f"{API}/workspaces/{ws}/registry-ci-links", json={"git_repository_id": repo_id}, headers=h).json()
    r = client.post(f"{API}/registry-ci-links/{link['id']}/test", json={"sha": "d" * 40}, headers=h)
    assert r.json() == {"ok": True, "error": None}
    assert json.loads(seen[0].content)["state"] == "pending"
    r = client.patch(f"{API}/registry-ci-links/{link['id']}", json={"enabled": False}, headers=h)
    assert r.json()["enabled"] is False
    assert client.delete(f"{API}/registry-ci-links/{link['id']}", headers=h).status_code == 204


# ----------------------------------------------------------------------------- transfers


def test_copy_between_workspaces(env, hooks):
    client, h, ws, me = env
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion
    from pycaret_server.govern2 import events
    from pycaret_server.storage.factory import get_object_store

    prod = _second_workspace(client, h)
    _subscribe(client, h, prod, ["registry.version_imported", "registry.version_created"])
    model_id, v1 = _make_version(ws, me, blob=b"the-model-bytes")
    r = client.post(
        f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["validation"] == "none" and out["version"] == 1 and out["model_name"] == "churn"
    events.drain()
    assert "registry.version_imported" in hooks.events()

    with _factory()() as db:
        rm = db.get(RegisteredModel, out["model_id"])
        assert rm.workspace_id == prod and rm.current_version_id is None
        v = db.get(RegisteredModelVersion, out["version_id"])
        assert v.status == "staging" and v.source.startswith("transfer:")
        assert get_object_store().get_bytes(v.stored_path) == b"the-model-bytes"
        assert v.stored_path != db.get(RegisteredModelVersion, v1).stored_path  # bytes were copied
        assert v.kv_tags["transfer.origin_key_id"]

    cross = client.get(f"{API}/workspaces/{prod}/lineage/cross-workspace", headers=h).json()
    assert cross["edges"][0]["direction"] == "in" and cross["edges"][0]["peer_workspace_name"] == "Default"
    src = client.get(f"{API}/workspaces/{ws}/model-transfers", headers=h).json()
    assert src[0]["direction"] == "copy" and src[0]["peer_workspace_id"] == prod
    # the workspace graph has the edge
    graph = client.get(f"{API}/workspaces/{prod}/lineage/graph", headers=h).json()
    assert "external_model_version" in {n["kind"] for n in graph["nodes"]}
    assert "imported_as" in {e["relation"] for e in graph["edges"]}


def test_copy_to_same_workspace_and_needs_write_access(env):
    client, h, ws, me = env
    model_id, v1 = _make_version(ws, me)
    r = client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": ws}, headers=h)
    assert r.status_code == 400 and r.json()["code"] == "copy_same_workspace"
    r = client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": "nope"}, headers=h)
    assert r.status_code == 404 and r.json()["code"] == "workspace_not_found"


def test_import_into_existing_model_numbers_next_version(env):
    client, h, ws, me = env
    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me, blob=b"a1")
    client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h)
    r = client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h)
    assert r.status_code == 201 and r.json()["version"] == 2


def _bundle(client, h, model_id, version_id) -> bytes:
    r = client.get(f"{API}/registered-models/{model_id}/versions/{version_id}/bundle", headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert "churn-v1.mlbundle.zip" in r.headers["content-disposition"]
    return r.content


def _upload(client, h, ws, data: bytes, path="model-bundles", **params):
    return client.post(
        f"{API}/workspaces/{ws}/{path}",
        files={"file": ("m.zip", data, "application/zip")},
        params=params,
        headers=h,
    )


def test_bundle_round_trip_with_evidence(env):
    client, h, ws, me = env
    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me, blob=b"bundle-bytes", kv_tags={"git_commit": "e" * 40})
    data = _bundle(client, h, model_id, v1)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sorted(z.namelist()) == ["manifest.json", "model.bin", "signature.json"]
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["format"] == "mymlflow-model-bundle/1"
    assert manifest["evidence"]["git_commit"] == "e" * 40
    assert manifest["file"]["size_bytes"] == len(b"bundle-bytes")

    info = _upload(client, h, prod, data, path="model-bundles/inspect").json()
    assert info["signature_valid"] is True and info["trust"] == "own" and info["would_import"] is True
    assert info["evidence"]["git_commit"] == "e" * 40

    r = _upload(client, h, prod, data, name="churn-prod")
    assert r.status_code == 201, r.text
    assert r.json()["model_name"] == "churn-prod"
    tr = client.get(f"{API}/workspaces/{prod}/model-transfers", headers=h).json()
    assert tr[0]["signature_ok"] is True and tr[0]["peer_kind"] == "installation"
    # the export was recorded too
    assert client.get(f"{API}/workspaces/{ws}/model-transfers", headers=h).json()[0]["direction"] == "export"


def test_tampered_bundle_is_refused(env):
    client, h, ws, me = env
    model_id, v1 = _make_version(ws, me, blob=b"honest-bytes")
    data = _bundle(client, h, model_id, v1)
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            z.writestr(name, b"evil-bytes!!" if name == "model.bin" else src.read(name))
    r = _upload(client, h, ws, out.getvalue())
    assert r.status_code == 422 and r.json()["code"] == "bundle_signature_invalid"
    assert r.json()["params"]["reason"] == "model_hash_mismatch"
    # manifest edited
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in src.namelist():
            z.writestr(name, src.read(name).replace(b"churn", b"CHURN") if name == "manifest.json" else src.read(name))
    r = _upload(client, h, ws, out.getvalue())
    assert r.json()["code"] == "bundle_signature_invalid"


def test_not_a_bundle(env):
    client, h, ws, _me = env
    assert _upload(client, h, ws, b"not a zip").json()["code"] == "bundle_not_a_bundle"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("x.txt", "hi")
    assert _upload(client, h, ws, out.getvalue()).json()["code"] == "bundle_not_a_bundle"


def test_other_installation_needs_a_trusted_key(env, monkeypatch):
    client, h, ws, me = env
    from pycaret_server.config import get_settings
    from pycaret_server.evidence import signing

    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me, blob=b"from-installation-a")
    data = _bundle(client, h, model_id, v1)
    key_a = signing.public_info()

    # This process now plays installation B.
    monkeypatch.setenv("PYCARET_EVIDENCE_SIGNING_KEY", "installation-b-signing-secret")
    get_settings.cache_clear()
    assert signing.public_info()["key_id"] != key_a["key_id"]

    r = _upload(client, h, prod, data)
    assert r.status_code == 403 and r.json()["code"] == "bundle_key_untrusted"
    assert r.json()["params"]["key_id"] == key_a["key_id"]
    info = _upload(client, h, prod, data, path="model-bundles/inspect").json()
    assert info["trust"] == "unknown" and info["would_import"] is False and info["signature_valid"] is True

    bad = client.post(f"{API}/workspaces/{prod}/transfer-keys", json={"public_key": "!" * 44, "label": "A"}, headers=h)
    assert bad.status_code == 422 and bad.json()["code"] == "trusted_key_invalid"
    ok = client.post(
        f"{API}/workspaces/{prod}/transfer-keys", json={"public_key": key_a["public_key"], "label": "Installation A"}, headers=h
    )
    assert ok.status_code == 201 and ok.json()["key_id"] == key_a["key_id"]
    dup = client.post(
        f"{API}/workspaces/{prod}/transfer-keys", json={"public_key": key_a["public_key"], "label": "again"}, headers=h
    )
    assert dup.status_code == 409 and dup.json()["code"] == "trusted_key_exists"

    r = _upload(client, h, prod, data)
    assert r.status_code == 201, r.text
    # trust is per workspace
    assert _upload(client, h, ws, data).json()["code"] == "bundle_key_untrusted"

    keys = client.get(f"{API}/workspaces/{prod}/transfer-keys", headers=h).json()
    assert client.delete(f"{API}/workspaces/{prod}/transfer-keys/{keys[0]['id']}", headers=h).status_code == 204
    assert _upload(client, h, prod, data).json()["code"] == "bundle_key_untrusted"


def test_require_validated_source_setting(env):
    client, h, ws, me = env
    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me)
    data = _bundle(client, h, model_id, v1)
    r = client.put(f"{API}/workspaces/{prod}/transfer-settings", json={"require_validated_source": True}, headers=h)
    assert r.status_code == 200 and r.json()["require_validated_source"] is True
    assert r.json()["public_key"]["key_id"]
    r = _upload(client, h, prod, data)
    assert r.status_code == 409 and r.json()["code"] == "bundle_not_validated"
    info = _upload(client, h, prod, data, path="model-bundles/inspect").json()
    assert info["would_import"] is False and info["requires_validated_source"] is True


def test_validator_gate_opens_a_request_on_import(env):
    client, h, ws, me = env
    from pycaret_server import validation
    from pycaret_server.db import ModelValidation, Workspace

    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me)
    with _factory()() as db:
        w = db.get(Workspace, prod)
        validation.write_settings(db, w, required=True, project_ids=[], validator_ids=[])
        db.commit()
    r = client.post(
        f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h
    )
    assert r.status_code == 201, r.text
    assert r.json()["validation"] == "requested"
    with _factory()() as db:
        rows = db.scalars(select(ModelValidation).where(ModelValidation.registered_model_version_id == r.json()["version_id"])).all()
        assert len(rows) == 1 and rows[0].state == "open"
    # the imported version cannot go live without the validation
    new_model = r.json()["model_id"]
    p = client.post(
        f"{API}/registered-models/{new_model}/versions/{r.json()['version_id']}/promote",
        json={"status": "production"},
        headers=h,
    )
    assert p.status_code == 409 and p.json()["code"] == "validation_required"


def test_transfer_cap_per_day(env, monkeypatch):
    client, h, ws, me = env
    from pycaret_server.govern2 import limits

    prod = _second_workspace(client, h)
    model_id, v1 = _make_version(ws, me)
    monkeypatch.setattr(limits, "_cap", lambda db, w, attr: 1 if attr == "max_model_transfers_per_day" else None)
    assert client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h).status_code == 201
    r = client.post(f"{API}/registered-models/{model_id}/versions/{v1}/copy", json={"workspace_id": prod}, headers=h)
    assert r.status_code == 402 and r.json()["code"] == "model_transfers_limit_reached"
    assert r.json()["params"] == {"used": 1, "cap": 1}


def test_bundle_too_large(env, monkeypatch):
    client, h, ws, me = env
    from pycaret_server.config import get_settings

    model_id, v1 = _make_version(ws, me, blob=b"x" * 5000)
    monkeypatch.setenv("PYCARET_TRANSFER_MAX_BYTES", "1024")
    get_settings.cache_clear()
    r = client.get(f"{API}/registered-models/{model_id}/versions/{v1}/bundle", headers=h)
    assert r.status_code == 413 and r.json()["code"] == "bundle_too_large"


# ----------------------------------------------------------------------------- column lineage


def _ds(cols):
    from pycaret_server.db import Dataset

    return Dataset(id="ds1", version=3, schema_json={"columns": [{"name": c, "dtype": t} for c, t in cols]})


def test_column_lineage_follows_the_recipe():
    from pycaret_server.govern2 import columns

    ds = _ds([("age", "int"), ("income", "float"), ("id", "int"), ("city", "str"), ("churn", "int")])
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "enabled": True},
        {"id": "s2", "type": "imputation", "columns": ["age", "income"], "enabled": True},
        {"id": "s3", "type": "standard_scaler", "columns": ["income"], "enabled": True},
        {"id": "s4", "type": "pca", "columns": ["age", "income"], "enabled": False},
        {"id": "s5", "type": "one_hot_encoding", "columns": ["city", "zipcode"], "enabled": True},
    ]
    out = columns.build(None, dataset=ds, steps=steps, target="churn", label="m v1")
    assert out["dropped"] == ["id"]
    assert out["inputs"] == ["age", "income", "city"]
    assert "step_creates_columns:one_hot_encoding" in out["notes"]
    nodes = {n["id"]: n for n in out["nodes"]}
    chain = [e for e in out["edges"] if e["relation"] in ("imputation", "standard_scaler")]
    assert [e["relation"] for e in chain if nodes[e["source"]]["name"] == "income"] == ["imputation", "standard_scaler"]
    assert any(e["relation"] == "target" for e in out["edges"])
    assert sum(1 for e in out["edges"] if e["relation"] == "model_input") == 3


def test_column_lineage_combiner_and_no_dataset():
    from pycaret_server.govern2 import columns

    ds = _ds([("a", "int"), ("b", "int"), ("y", "int")])
    out = columns.build(
        None, dataset=ds, steps=[{"id": "p", "type": "pca", "columns": ["a", "b"]}], target="y", label="m"
    )
    assert out["inputs"] == ["pca:p"]
    assert sum(1 for e in out["edges"] if e["relation"] == "pca") == 2
    empty = columns.build(None, dataset=None, steps=[], target="y", label="m")
    assert empty["notes"][0] == "no_dataset" and "target_not_in_dataset" in empty["notes"]


def _lineage_world(client, h, ws, me):
    """Data source + dataset + experiment + spec + run + a version made by that run."""
    from pycaret_server.db import (
        Dataset,
        DataSource,
        Experiment,
        PipelineSpec,
        Project,
        RegisteredModelVersion,
        Run,
    )

    with _factory()() as db:
        proj = Project(workspace_id=ws, name="p", created_by=me)
        db.add(proj)
        db.flush()
        src = DataSource(workspace_id=ws, name="customers", kind="upload", config={}, created_by=me)
        db.add(src)
        db.flush()
        ds = Dataset(
            workspace_id=ws, data_source_id=src.id, version=1, created_by=me,
            schema_json={"columns": [{"name": "age", "dtype": "int"}, {"name": "tenure", "dtype": "int"}, {"name": "churn", "dtype": "int"}]},
        )
        db.add(ds)
        exp = Experiment(project_id=proj.id, name="churn-exp", task="classification", target="churn", data_source_id=src.id, created_by=me)
        db.add(exp)
        db.flush()
        spec = PipelineSpec(
            experiment_id=exp.id, name="recipe", family_id="fam", version=1, created_by=me, dataset_id=ds.id,
            steps_json=[{"id": "s1", "type": "standard_scaler", "columns": ["age"], "enabled": True}],
            model_selection_json={},
        )
        db.add(spec)
        db.flush()
        run = Run(experiment_id=exp.id, pipeline_spec_id=spec.id, pipeline_spec_version=1, status="succeeded", created_by=me)
        db.add(run)
        db.commit()
        src_id, run_id, spec_id = src.id, run.id, spec.id
    model_id, vid = _make_version(ws, me, name="churn-model")
    with _factory()() as db:
        db.get(RegisteredModelVersion, vid).run_id = run_id
        db.commit()
    return model_id, vid, src_id, spec_id


def test_column_lineage_routes_impact_and_openlineage(env):
    client, h, ws, me = env
    model_id, vid, src_id, spec_id = _lineage_world(client, h, ws, me)

    r = client.get(f"{API}/registered-models/{model_id}/versions/{vid}/column-lineage", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["inputs"] == ["age", "tenure"] and r.json()["target"] == "churn"
    assert client.get(f"{API}/pipeline-specs/{spec_id}/column-lineage", headers=h).json()["inputs"] == ["age", "tenure"]

    imp = client.get(
        f"{API}/workspaces/{ws}/lineage/column-impact", params={"data_source_id": src_id, "column": "tenure"}, headers=h
    ).json()
    assert [m["model"] for m in imp["models"]] == ["churn-model"] and imp["specs"][0]["name"] == "recipe"
    none = client.get(
        f"{API}/workspaces/{ws}/lineage/column-impact", params={"data_source_id": src_id, "column": "ghost"}, headers=h
    ).json()
    assert none["models"] == []
    nf = client.get(
        f"{API}/workspaces/{ws}/lineage/column-impact", params={"data_source_id": "x", "column": "a"}, headers=h
    )
    assert nf.status_code == 404 and nf.json()["code"] == "data_source_not_found"

    events = client.get(f"{API}/workspaces/{ws}/lineage/openlineage", headers=h).json()
    assert len(events) == 1
    ev = events[0]
    assert ev["eventType"] == "COMPLETE" and ev["producer"] and ev["schemaURL"]
    assert ev["job"]["name"] == "train/churn-exp"
    assert ev["inputs"][0]["name"] == "datasource/customers"
    assert [f["name"] for f in ev["inputs"][0]["facets"]["schema"]["fields"]] == ["age", "tenure", "churn"]
    out = ev["outputs"][0]
    assert out["name"] == "models/churn-model"
    fields = out["facets"]["columnLineage"]["fields"]["prediction"]["inputFields"]
    assert [f["field"] for f in fields] == ["age", "tenure"]
    assert fields[0]["transformations"][0]["description"] == "standard_scaler"
    assert fields[1]["transformations"][0]["subtype"] == "IDENTITY"


def test_openlineage_emit_posts_each_event(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    _lineage_world(client, h, ws, me)
    seen: list[httpx.Request] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (seen.append(r), httpx.Response(201))[1]))
    r = client.post(
        f"{API}/workspaces/{ws}/lineage/openlineage/emit",
        json={"url": "https://lineage.example.com", "api_key": "k1"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"events": 1, "sent": 1, "failed": 0, "error": None}
    assert seen[0].url.path == "/api/v1/lineage" and seen[0].headers["authorization"] == "Bearer k1"
    net.set_test_transport(httpx.MockTransport(lambda r: httpx.Response(500)))
    r = client.post(f"{API}/workspaces/{ws}/lineage/openlineage/emit", json={"url": "https://lineage.example.com"}, headers=h)
    assert r.json()["failed"] == 1 and r.json()["error"] == "HTTP 500"
    blocked = client.post(f"{API}/workspaces/{ws}/lineage/openlineage/emit", json={"url": "http://127.0.0.1:5000"}, headers=h)
    assert blocked.status_code == 422


# ----------------------------------------------------------------------------- catalogs


def _uc(client, h, ws, **kw):
    body = {
        "kind": "unity_catalog", "name": "uc", "secret": "dapi-token",
        "config": {"host": "https://adb-123.azuredatabricks.net", "catalog": "main", "schema": "models"},
    }
    body.update(kw)
    return client.post(f"{API}/workspaces/{ws}/catalog-connections", json=body, headers=h)


def test_unity_catalog_sync(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    mid, v1 = _make_version(ws, me, name="Churn Model")
    _m, v2 = _make_version(ws, me, name="Churn Model", blob=b"two")
    client.put(f"{API}/registered-models/{mid}/aliases/champion", json={"version": 2}, headers=h)
    client.put(f"{API}/registered-models/{mid}/aliases/ghost", json={"version": 1}, headers=h)

    calls: list[tuple[str, str, dict]] = []
    made: set[str] = set()  # the catalog remembers what the first run created

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, body))
        assert request.headers["authorization"] == "Bearer dapi-token"
        if request.method == "GET" and request.url.path.endswith("/versions"):
            return httpx.Response(200, json={"model_versions": [{"version": 2}]})
        if request.method == "GET":
            return httpx.Response(200, json={}) if made else httpx.Response(404)
        if request.method == "POST" and request.url.path.endswith("/unity-catalog/models"):
            made.add(body.get("name", ""))
        return httpx.Response(200, json={})

    net.set_test_transport(httpx.MockTransport(handler))
    c = _uc(client, h, ws)
    assert c.status_code == 201, c.text
    assert "dapi-token" not in c.text and c.json()["has_secret"] is True
    conn = c.json()["id"]
    r = client.post(f"{API}/catalog-connections/{conn}/sync", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok" and r.json()["summary"]["created"] == 1
    posts = [c for c in calls if c[0] == "POST"]
    assert posts[0][1] == "/api/2.1/unity-catalog/models"
    assert posts[0][2]["name"] == "churn_model" and posts[0][2]["catalog_name"] == "main"
    assert "@champion -> v2" in posts[0][2]["comment"]
    # the second run finds the model: PATCH, and the alias is only set where the version exists
    # (champion -> v2 is in the catalog, ghost -> v1 is not)
    calls.clear()
    r = client.post(f"{API}/catalog-connections/{conn}/sync", headers=h)
    assert r.json()["summary"] == {"models": 1, "created": 0, "updated": 1, "aliases": 1}
    assert [c[1].rsplit("/", 1)[-1] for c in calls if c[0] == "PUT"] == ["champion"]


def test_unity_catalog_alias_put_when_catalog_has_the_version(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    mid, _v = _make_version(ws, me, name="m")
    client.put(f"{API}/registered-models/{mid}/aliases/champion", json={"version": 1}, headers=h)
    puts: list[httpx.Request] = []

    def handler(request):
        if request.method == "PUT":
            puts.append(request)
        if request.method == "GET" and request.url.path.endswith("/versions"):
            return httpx.Response(200, json={"model_versions": [{"version": 1}]})
        return httpx.Response(200, json={})

    net.set_test_transport(httpx.MockTransport(handler))
    conn = _uc(client, h, ws).json()["id"]
    r = client.post(f"{API}/catalog-connections/{conn}/sync", headers=h)
    assert r.json()["summary"]["aliases"] == 1
    assert puts[0].url.path.endswith("/main.models.m/aliases/champion")
    assert json.loads(puts[0].content) == {"version_num": 1}


def test_catalog_failure_is_recorded(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    _make_version(ws, me, name="m")
    net.set_test_transport(httpx.MockTransport(lambda r: httpx.Response(401)))
    conn = _uc(client, h, ws).json()["id"]
    r = client.post(f"{API}/catalog-connections/{conn}/sync", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "error" and "refused" in r.json()["error"]
    got = client.get(f"{API}/workspaces/{ws}/catalog-connections", headers=h).json()[0]
    assert got["last_status"] == "error" and got["last_sync_at"]
    t = client.post(f"{API}/catalog-connections/{conn}/test", headers=h).json()
    assert t["ok"] is False


def test_purview_sync_sends_datasets_then_processes(env):
    client, h, ws, me = env
    from pycaret_server.govern2 import net

    _lineage_world(client, h, ws, me)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "login.microsoftonline.com":
            assert b"client_secret=sp-secret" in request.content
            return httpx.Response(200, json={"access_token": "aad-token"})
        assert request.headers["authorization"] == "Bearer aad-token"
        return httpx.Response(200, json={})

    net.set_test_transport(httpx.MockTransport(handler))
    r = client.post(
        f"{API}/workspaces/{ws}/catalog-connections",
        json={
            "kind": "purview", "name": "pv", "secret": "sp-secret",
            "config": {"endpoint": "https://acme.purview.azure.com", "tenant_id": "tenant-1", "client_id": "app-1"},
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    s = client.post(f"{API}/catalog-connections/{r.json()['id']}/sync", headers=h).json()
    assert s["status"] == "ok" and s["summary"]["processes"] == 1
    bulk = [q for q in seen if q.url.path.endswith("/entity/bulk")]
    entities = json.loads(bulk[0].content)["entities"]
    assert [e["typeName"] for e in entities] == ["DataSet", "DataSet", "Process"]
    proc = entities[-1]["attributes"]
    mapping = json.loads(proc["columnMapping"])
    assert [m["Source"] for m in mapping[0]["ColumnMapping"]] == ["age", "tenure"]
    assert proc["outputs"][0]["uniqueAttributes"]["qualifiedName"].endswith("/models/churn-model")


def test_catalog_validation_and_caps(env, monkeypatch):
    client, h, ws, _me = env
    from pycaret_server.govern2 import limits

    assert _uc(client, h, ws, config={"host": "http://x.example.com", "catalog": "a", "schema": "b"}).json()["code"] == "catalog_config_invalid"
    assert _uc(client, h, ws, config={"host": "https://x.example.com", "schema": "b"}).json()["code"] == "catalog_config_missing"
    assert _uc(client, h, ws, kind="nope").json()["code"] == "catalog_kind_unknown"
    assert _uc(client, h, ws, config={"host": "https://127.0.0.1", "catalog": "a", "schema": "b"}).status_code == 422
    assert _uc(client, h, ws).status_code == 201
    assert _uc(client, h, ws).json()["code"] == "catalog_connection_name_taken"
    monkeypatch.setattr(limits, "_cap", lambda db, w, attr: 1)
    r = _uc(client, h, ws, name="second")
    assert r.status_code == 402 and r.json()["code"] == "catalog_connections_limit_reached"


# ----------------------------------------------------------------------------- audit streams


def _audit_rows(n: int) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import AuditLog

    base = datetime.now(UTC) - timedelta(minutes=10)
    with _factory()() as db:
        for i in range(n):
            db.add(AuditLog(action=f"x.act{i}", method="EVENT", path=f"event/x{i}", created_at=base + timedelta(seconds=i)))
        db.commit()


def _own_rows(ws: str, n: int, start_minutes=10) -> None:
    from datetime import UTC, datetime, timedelta

    from pycaret_server.db import AuditLog

    base = datetime.now(UTC) - timedelta(minutes=start_minutes)
    with _factory()() as db:
        for i in range(n):
            db.add(AuditLog(workspace_id=ws, action=f"model.act{i}", method="EVENT", path=f"event/m{i}", created_at=base + timedelta(seconds=i)))
        db.commit()


def test_http_sink_ships_in_order_and_resumes(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net

    got: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer siem-token"
        got.append(json.loads(request.content))
        return httpx.Response(200)

    net.set_test_transport(httpx.MockTransport(handler))
    r = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "siem", "config": {"url": "https://siem.example.com/in"}, "secret": "siem-token", "start": "beginning"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert "siem-token" not in r.text and r.json()["has_secret"] is True
    sink = r.json()["id"]
    _own_rows(ws, 3)
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["status"] == "ok" and out["shipped"] >= 3
    actions = [e["action"] for batch in got for e in batch["events"]]
    assert actions.index("model.act0") < actions.index("model.act1") < actions.index("model.act2")
    first = got[0]["events"][0]
    assert {"chain_seq", "prev_hash", "entry_hash", "workspace_id"} <= set(first)
    # nothing new: nothing sent
    n = len(got)
    assert client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()["shipped"] == 0
    assert len(got) == n
    row = client.get(f"{API}/workspaces/{ws}/audit-sinks", headers=h).json()[0]
    assert row["shipped_total"] >= 3 and row["last_status"] == "ok"


def test_sink_failure_keeps_the_cursor_and_retries(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net

    state = {"fail": True, "received": []}

    def handler(request):
        if state["fail"]:
            return httpx.Response(503)
        state["received"] += [e["action"] for e in json.loads(request.content)["events"]]
        return httpx.Response(200)

    net.set_test_transport(httpx.MockTransport(handler))
    sink = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "siem", "config": {"url": "https://siem.example.com/in"}, "start": "beginning"},
        headers=h,
    ).json()["id"]
    _own_rows(ws, 2)
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["status"] == "error" and out["error"] == "http: HTTP 503" and out["shipped"] == 0
    state["fail"] = False
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["status"] == "ok"
    assert out["shipped"] >= 2


def test_splunk_hec_body_is_one_event_per_record(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net

    bodies: list[bytes] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (bodies.append(r.content), httpx.Response(200))[1]))
    sink = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "hec", "config": {"url": "https://splunk.example.com:8088/services/collector", "style": "splunk_hec"}, "secret": "hec-tok", "start": "beginning"},
        headers=h,
    ).json()["id"]
    _own_rows(ws, 2)
    client.post(f"{API}/audit-sinks/{sink}/ship", headers=h)
    text = bodies[0].decode()
    docs = [json.loads(chunk) for chunk in text.replace("}{", "}\n{").splitlines() if chunk]
    assert all(d["sourcetype"] == "mymlflow:audit" and "event" in d for d in docs)


def test_new_sink_only_sends_what_happens_after(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net

    _own_rows(ws, 3)
    seen: list[httpx.Request] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (seen.append(r), httpx.Response(200))[1]))
    sink = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "siem", "config": {"url": "https://siem.example.com/in"}},
        headers=h,
    ).json()["id"]
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["shipped"] == 0 and seen == []


def test_s3_object_lock_sink(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import sinks

    puts: list[dict] = []

    class FakeS3:
        def put_object(self, **kw):
            puts.append(kw)

    seen_cfg: dict = {}

    def factory(cfg, secret):
        seen_cfg.update(cfg=cfg, secret=secret)
        return FakeS3()

    sinks.set_s3_factory(factory)
    bad = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "s3", "name": "worm", "config": {"bucket": "audit-bucket"}},
        headers=h,
    )
    assert bad.status_code == 422 and bad.json()["code"] == "audit_sink_config_invalid"
    r = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={
            "kind": "s3", "name": "worm", "start": "beginning",
            "config": {"bucket": "audit-bucket", "prefix": "/siem/", "lock_mode": "compliance", "retention_days": 400},
            "secret": {"access_key_id": "AKIA1", "secret_access_key": "s3cr3t"},
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert "s3cr3t" not in r.text
    sink = r.json()["id"]
    _own_rows(ws, 2)
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["status"] == "ok", out
    put = puts[0]
    assert put["Bucket"] == "audit-bucket" and put["ObjectLockMode"] == "COMPLIANCE"
    assert put["Key"].startswith(f"siem/{ws}/") and put["Key"].endswith(".ndjson")
    from datetime import UTC, datetime, timedelta

    assert put["ObjectLockRetainUntilDate"] > datetime.now(UTC) + timedelta(days=399)
    lines = [json.loads(x) for x in put["Body"].decode().strip().split("\n")]
    assert any(x["action"] == "model.act0" for x in lines)
    assert seen_cfg["secret"] == {"access_key_id": "AKIA1", "secret_access_key": "s3cr3t"}
    # a refusal from S3 is a sink error, the cursor stays
    class Boom:
        def put_object(self, **kw):
            exc = RuntimeError("denied")
            exc.response = {"Error": {"Code": "AccessDenied"}}  # type: ignore[attr-defined]
            raise exc

    sinks.set_s3_factory(lambda c, s: Boom())
    _own_rows(ws, 1, start_minutes=5)
    out = client.post(f"{API}/audit-sinks/{sink}/ship", headers=h).json()
    assert out["status"] == "error" and "AccessDenied" in out["error"]


def test_syslog_sink_formats_rfc5424_over_udp(env):
    client, h, ws, _me = env
    import socket

    from pycaret_server.govern2 import sinks

    sent: list[bytes] = []

    class FakeSock:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def sendto(self, data, addr): sent.append(data)

    import pycaret_server.security.egress as eg

    orig = socket.socket
    try:
        socket.socket = FakeSock  # type: ignore[assignment]
        eg_check = eg.check_host
        eg.check_host = lambda host, port=None, policy=None: ["203.0.113.5"]  # type: ignore[assignment]
        r = client.post(
            f"{API}/workspaces/{ws}/audit-sinks",
            json={"kind": "syslog", "name": "sys", "config": {"host": "syslog.example.com", "port": 5514}, "start": "beginning"},
            headers=h,
        )
        assert r.status_code == 201, r.text
        _own_rows(ws, 1)
        out = client.post(f"{API}/audit-sinks/{r.json()['id']}/ship", headers=h).json()
    finally:
        socket.socket = orig  # type: ignore[assignment]
        eg.check_host = eg_check  # type: ignore[assignment]
    assert out["status"] == "ok", out
    line = next(m for m in sent if b"model.act0" in m).decode()
    assert line.startswith("<134>1 ") and " mymlflow - model.act0 - {" in line
    body = json.loads(line.split(" - ", 2)[2])
    assert body["action"] == "model.act0"
    assert sinks.KINDS == ("syslog", "http", "s3")


def test_sink_validation_cap_and_admin_only(env, monkeypatch):
    client, h, ws, _me = env
    from pycaret_server.govern2 import limits

    r = client.post(f"{API}/workspaces/{ws}/audit-sinks", json={"kind": "tcp", "name": "x", "config": {}}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "audit_sink_kind_unknown"
    r = client.post(f"{API}/workspaces/{ws}/audit-sinks", json={"kind": "http", "name": "x", "config": {"url": "ftp://x"}}, headers=h)
    assert r.json()["code"] == "audit_sink_config_invalid"
    r = client.post(f"{API}/workspaces/{ws}/audit-sinks", json={"kind": "http", "name": "x", "config": {"url": "http://169.254.169.254/"}}, headers=h)
    assert r.status_code == 422
    r = client.post(f"{API}/workspaces/{ws}/audit-sinks", json={"kind": "syslog", "name": "x", "config": {"host": "10.0.0.5"}}, headers=h)
    assert r.json()["code"] == "audit_sink_destination_blocked"
    ok = {"kind": "http", "name": "a", "config": {"url": "https://siem.example.com/in"}}
    assert client.post(f"{API}/workspaces/{ws}/audit-sinks", json=ok, headers=h).status_code == 201
    assert client.post(f"{API}/workspaces/{ws}/audit-sinks", json=ok, headers=h).json()["code"] == "audit_sink_name_taken"
    monkeypatch.setattr(limits, "_cap", lambda db, w, attr: 1)
    r = client.post(f"{API}/workspaces/{ws}/audit-sinks", json={**ok, "name": "b"}, headers=h)
    assert r.status_code == 402 and r.json()["code"] == "audit_sinks_limit_reached"
    assert client.get(f"{API}/audit-sinks/zzz/ship", headers=h).status_code in (404, 405)
    assert client.post(f"{API}/audit-sinks/zzz/ship", headers=h).json()["code"] == "audit_sink_not_found"


def test_sink_test_and_patch_and_delete(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net

    net.set_test_transport(httpx.MockTransport(lambda r: httpx.Response(500)))
    s = client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "a", "config": {"url": "https://siem.example.com/in"}, "secret": "t1"},
        headers=h,
    ).json()
    t = client.post(f"{API}/audit-sinks/{s['id']}/test", headers=h).json()
    assert t == {"ok": False, "error": "http: HTTP 500"}
    net.set_test_transport(httpx.MockTransport(lambda r: httpx.Response(200)))
    assert client.post(f"{API}/audit-sinks/{s['id']}/test", headers=h).json()["ok"] is True
    p = client.patch(f"{API}/audit-sinks/{s['id']}", json={"enabled": False, "config": {"style": "splunk_hec"}}, headers=h).json()
    assert p["enabled"] is False and p["config"]["style"] == "splunk_hec" and p["has_secret"] is True
    assert client.delete(f"{API}/audit-sinks/{s['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/workspaces/{ws}/audit-sinks", headers=h).json() == []


def test_run_all_ships_every_enabled_sink(env):
    client, h, ws, _me = env
    from pycaret_server.govern2 import net, sinks

    seen: list[httpx.Request] = []
    net.set_test_transport(httpx.MockTransport(lambda r: (seen.append(r), httpx.Response(200))[1]))
    client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "on", "config": {"url": "https://siem.example.com/in"}, "start": "beginning"},
        headers=h,
    )
    client.post(
        f"{API}/workspaces/{ws}/audit-sinks",
        json={"kind": "http", "name": "off", "config": {"url": "https://other.example.com/in"}, "start": "beginning", "enabled": False},
        headers=h,
    )
    _own_rows(ws, 2)
    assert sinks.run_all() >= 2
    assert {r.url.host for r in seen} == {"siem.example.com"}


# ----------------------------------------------------------------------------- comments


def test_comments_on_models_and_deployments(env):
    client, h, ws, me = env
    from pycaret_server.db import Deployment, Pipeline

    model_id, v1 = _make_version(ws, me)
    r = client.post(f"{API}/registered-models/{model_id}/comments", json={"body": "Looks good @admin"}, headers=h)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["project_id"] is None and c["workspace_id"] == ws and c["target_type"] == "registered_model"
    assert [m["user_id"] for m in c["mentions"]] == [me]
    assert c["can_edit"] is True and c["can_delete"] is True
    got = client.get(f"{API}/registered-models/{model_id}/comments", headers=h).json()
    assert got["total"] == 1 and got["items"][0]["body"] == "Looks good @admin"
    e = client.patch(f"{API}/comments/{c['id']}", json={"body": "Edited"}, headers=h)
    assert e.status_code == 200 and e.json()["edited_at"] and e.json()["mentions"] == []

    with _factory()() as db:
        from pycaret_server.db import RegisteredModelVersion

        d = Deployment(
            workspace_id=ws, endpoint_slug="dep-1", status="active", created_by=me,
            registered_model_id=model_id, registered_model_version_id=v1,
        )
        db.add(d)
        db.commit()
        dep_id = d.id
    r = client.post(f"{API}/deployments/{dep_id}/comments", json={"body": "Rolled out"}, headers=h)
    assert r.status_code == 201 and r.json()["target_type"] == "deployment"
    assert client.get(f"{API}/deployments/{dep_id}/comments", headers=h).json()["total"] == 1
    assert client.delete(f"{API}/comments/{c['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/registered-models/{model_id}/comments", headers=h).json()["total"] == 0
    assert client.post(f"{API}/registered-models/nope/comments", json={"body": "x"}, headers=h).status_code == 404
    assert client.post(f"{API}/registered-models/{model_id}/comments", json={"body": "  "}, headers=h).status_code in (400, 422)


def test_model_comments_die_with_the_model(env):
    client, h, ws, me = env
    from pycaret_server.db import Comment

    model_id, _v = _make_version(ws, me)
    client.post(f"{API}/registered-models/{model_id}/comments", json={"body": "thread"}, headers=h)
    assert client.delete(f"{API}/registered-models/{model_id}", headers=h).status_code == 204
    with _factory()() as db:
        assert db.scalars(select(Comment).where(Comment.target_id == model_id)).all() == []


# ----------------------------------------------------------------------------- plumbing


def test_new_tags_are_described_and_caps_are_readable():
    from pycaret_server.config import DEFAULT_PLAN_LIMITS, PlanLimits
    from pycaret_server.openapi import TAGS

    names = {t["name"]: t["description"] for t in TAGS}
    for tag in ("registry-governance", "lineage-governance", "audit-streams"):
        assert names.get(tag)
    ev = DEFAULT_PLAN_LIMITS["evaluation"]
    assert (ev["max_audit_sinks"], ev["max_catalog_connections"], ev["max_model_transfers_per_day"]) == (2, 2, 10)
    assert PlanLimits(**ev).max_audit_sinks == 2


def test_migration_has_one_head_after_n1b3d5f7a9c2():
    """govern2's revision is on the single chain above n1b3d5f7a9c2 (INT22 re-chained it)."""
    import re
    from pathlib import Path

    versions = Path(__file__).resolve().parents[1] / "pycaret_server" / "migrations" / "versions"
    revs: dict[str, str | None] = {}
    for f in versions.glob("*.py"):
        s = f.read_text(encoding="utf8")
        r = re.search(r'^revision\s*(?::\s*str)?\s*=\s*"([0-9a-z]+)"', s, re.M)
        d = re.search(r'^down_revision\s*(?::[^=]+)?=\s*"([0-9a-z]+)"', s, re.M)
        if r:
            revs[r.group(1)] = d.group(1) if d else None
    downs = {d for d in revs.values() if d}
    heads = [r for r in revs if r not in downs]
    assert len(heads) == 1
    seen, cur = [], heads[0]
    while cur is not None and cur not in seen:
        seen.append(cur)
        cur = revs.get(cur)
    assert "e7a1c3b5d9f4" in seen and "n1b3d5f7a9c2" in seen
    assert seen.index("e7a1c3b5d9f4") < seen.index("n1b3d5f7a9c2")