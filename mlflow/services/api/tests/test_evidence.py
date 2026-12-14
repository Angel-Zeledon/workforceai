"""Evidence packs: providers, signed manifest, verification, roles, audit, background job."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from _project_world import World, add_user, client, make_world  # noqa: F401

from pycaret_server.evidence import providers as registry
from pycaret_server.evidence import runner, signing
from pycaret_server.evidence.providers import (
    EvidenceFile,
    ProviderOutput,
    evidence_provider,
    json_file,
)
from pycaret_server.evidence.verify import main as verify_main
from pycaret_server.evidence.verify import verify_zip

API = "/api/v1"


@pytest.fixture
def world(client, monkeypatch) -> World:  # noqa: F811
    # Build packs inline instead of in the thread pool, so a test reads the finished row.
    monkeypatch.setattr(runner, "submit", lambda pid, jid: runner.run_inprocess(pid, jid))
    return make_world(client)


def _deployment(w: World, slug: str = "dep-a") -> str:
    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        p = Pipeline(
            workspace_id=w.ws,
            name="credit-lr",
            stored_path="file:///x.pkl",
            model_id="lr",
            sha256="ab" * 32,
            version=1,
            params={"C": 1.0},
            origin_run_id=w.run,
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            trial_id=w.trial,
            run_id=w.run,
            endpoint_slug=slug,
            status="active",
            auth_mode="workspace",
            created_by=w.ids["admin"],
        )
        db.add(d)
        db.commit()
        return d.id


def _make(w: World, dep: str, who: str = "admin", **body) -> dict:
    r = w.client.post(f"{API}/deployments/{dep}/evidence-packs", json=body, headers=w.h(who))
    assert r.status_code == 202, r.text
    return r.json()


def _zip_of(w: World, pack_id: str) -> bytes:
    r = w.client.get(f"{API}/evidence-packs/{pack_id}/download", headers=w.h("admin"))
    assert r.status_code == 200, r.text
    return r.content


def _rewrite(blob: bytes, change) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(blob))
    items = {i.filename: src.read(i.filename) for i in src.infolist()}
    change(items)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in items.items():
            z.writestr(name, data)
    return out.getvalue()


# --------------------------------------------------------------- generation


def test_pack_is_built_listed_and_signed(world: World):
    dep = _deployment(world)
    made = _make(world, dep, lang="en")
    got = world.client.get(f"{API}/evidence-packs/{made['id']}", headers=world.h("admin")).json()
    assert got["status"] == "succeeded", got
    assert got["size_bytes"] and len(got["sha256"]) == 64 and got["key_id"] == signing.server_key_id()
    listed = world.client.get(f"{API}/deployments/{dep}/evidence-packs", headers=world.h("admin")).json()
    assert [p["id"] for p in listed] == [made["id"]]

    blob = _zip_of(world, made["id"])
    z = zipfile.ZipFile(io.BytesIO(blob))
    names = set(z.namelist())
    assert {"manifest.json", "manifest.sig.json", "README.txt", "providers.json",
            "identity/model_identity.json", "audit/audit_entries.json", "audit/audit_chain.json",
            "governance/decision_rules.json"} - names == {"governance/decision_rules.json"}
    manifest = json.loads(z.read("manifest.json"))
    listed_paths = {f["path"] for f in manifest["files"]}
    assert names - {"manifest.json", "manifest.sig.json"} == listed_paths
    assert manifest["audit_chain_head"]["scope"] == world.ws

    ident = json.loads(z.read("identity/model_identity.json"))
    assert ident["pipeline"]["artifact_sha256"] == "ab" * 32
    assert ident["pipeline"]["hyperparameters"] == {"C": 1.0}
    assert ident["training"]["trial_id"] == world.trial
    assert ident["code"]["server_version"]
    status = {p["provider"]: p["status"] for p in json.loads(z.read("providers.json"))["providers"]}
    assert status["identity"] == "ok" and status["audit"] == "ok"
    assert status["fairness"] == "empty"  # nothing stored: said so, not left out silently
    # INT21b providers of the sibling features: registered, and empty when unused.
    for key in ("valreport", "independent_validation", "fairness_decision", "reason_codes", "backtests"):
        assert status[key] == "empty", (key, status[key])

    res = verify_zip(blob, signing.server_key_id())
    assert res["status"] == "intact" and res["signature"]["key_matches_server"] is True
    assert res["files"]["ok"] == res["files"]["total"]


def test_generate_and_download_are_audited(world: World):
    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    dep = _deployment(world)
    made = _make(world, dep)
    _zip_of(world, made["id"])
    with sess_mod.session_factory() as db:
        actions = {a.action for a in db.query(AuditLog).filter(AuditLog.target_id == made["id"]).all()}
    assert {"evidence.generate", "evidence.generated", "evidence.download"} <= actions


def test_roles(world: World):
    dep = _deployment(world)
    body = {}
    for who in ("editor", "wsviewer", "outsider"):
        r = world.client.post(f"{API}/deployments/{dep}/evidence-packs", json=body, headers=world.h(who))
        assert r.status_code == 403, who
    assert _make(world, dep, who="wsadmin")["id"]
    pid = world.client.get(f"{API}/deployments/{dep}/evidence-packs", headers=world.h("wsadmin")).json()[0]["id"]
    for who in ("editor", "wsviewer"):
        assert world.client.get(f"{API}/evidence-packs/{pid}", headers=world.h(who)).status_code == 403
        assert world.client.get(f"{API}/evidence-packs/{pid}/download", headers=world.h(who)).status_code == 403
        assert world.client.get(f"{API}/deployments/{dep}/evidence-packs", headers=world.h(who)).status_code == 403
    r = world.client.get(f"{API}/evidence-packs/{pid}", headers=world.h("editor"))
    assert r.json()["code"] == "evidence_role_required"


def test_validator_role_is_accepted(world: World):
    dep = _deployment(world)
    _, hdr = add_user(world.ws, "val@example.com", "validator")
    r = world.client.post(f"{API}/deployments/{dep}/evidence-packs", json={}, headers=hdr)
    assert r.status_code == 202


def test_input_checks(world: World):
    dep = _deployment(world)
    now = datetime.now(UTC)
    bad = world.client.post(
        f"{API}/deployments/{dep}/evidence-packs",
        json={"period_start": now.isoformat(), "period_end": (now - timedelta(days=1)).isoformat()},
        headers=world.h("admin"),
    )
    assert bad.status_code == 422 and bad.json()["code"] == "evidence_period_invalid"
    other = world.client.post(
        f"{API}/deployments/{dep}/evidence-packs", json={"pipeline_id": "nope"}, headers=world.h("admin")
    )
    assert other.status_code == 404 and other.json()["code"] == "pipeline_not_found"
    assert world.client.get(f"{API}/evidence-packs/nope", headers=world.h("admin")).status_code == 404


def test_one_active_pack_per_deployment(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(runner, "submit", lambda pid, jid: None)  # stays queued
    w = make_world(client)
    dep = _deployment(w)
    _make(w, dep)
    again = w.client.post(f"{API}/deployments/{dep}/evidence-packs", json={}, headers=w.h("admin"))
    assert again.status_code == 409 and again.json()["code"] == "evidence_pack_in_progress"
    first = w.client.get(f"{API}/deployments/{dep}/evidence-packs", headers=w.h("admin")).json()[0]
    assert first["status"] == "queued"
    r = w.client.get(f"{API}/evidence-packs/{first['id']}/download", headers=w.h("admin"))
    assert r.status_code == 409 and r.json()["code"] == "evidence_pack_not_ready"


def test_missing_file_is_reported(world: World):
    import os

    dep = _deployment(world)
    made = _make(world, dep)
    from pycaret_server.db import EvidencePack
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        os.remove(db.get(EvidencePack, made["id"]).stored_path)
    r = world.client.get(f"{API}/evidence-packs/{made['id']}/download", headers=world.h("admin"))
    assert r.status_code == 410 and r.json()["code"] == "evidence_pack_file_missing"


# --------------------------------------------------------------- providers


def test_providers_register_fail_and_are_checked(world: World):
    dep = _deployment(world)

    @evidence_provider("t_extra", order=5, title={"en": "Extra", "es": "Extra"})
    def extra(ctx):
        return ProviderOutput.of(
            json_file("validation/extra.json", {"deployment": ctx.deployment.id}, "extra evidence"),
            EvidenceFile("../escape.txt", b"x", "bad path"),
            EvidenceFile("README.txt", b"x", "reserved"),
        )

    @evidence_provider("t_boom", order=6)
    def boom(ctx):
        raise RuntimeError("secret detail must not leak")

    @evidence_provider("t_nothing", order=7)
    def nothing(ctx):
        return ProviderOutput.empty("no_data_yet")

    try:
        made = _make(world, dep)
    finally:
        for k in ("t_extra", "t_boom", "t_nothing"):
            registry.unregister(k)
    assert world.client.get(f"{API}/evidence-packs/{made['id']}", headers=world.h("admin")).json()["status"] == "succeeded"
    z = zipfile.ZipFile(io.BytesIO(_zip_of(world, made["id"])))
    assert json.loads(z.read("validation/extra.json"))["deployment"] == dep
    assert "../escape.txt" not in z.namelist()
    by = {p["provider"]: p for p in json.loads(z.read("providers.json"))["providers"]}
    assert by["t_extra"]["status"] == "ok" and len(by["t_extra"]["skipped"]) == 2
    assert by["t_boom"]["status"] == "failed" and by["t_boom"]["note"] == "RuntimeError"
    assert "secret detail" not in z.read("providers.json").decode()
    assert by["t_nothing"] == {"provider": "t_nothing", "title": "t_nothing", "status": "empty",
                               "note": "no_data_yet", "files": 0}


def test_spanish_pack(world: World):
    dep = _deployment(world)
    made = _make(world, dep, lang="es")
    z = zipfile.ZipFile(io.BytesIO(_zip_of(world, made["id"])))
    assert "PAQUETE DE EVIDENCIA" in z.read("README.txt").decode()
    assert "afirma el cumplimiento" in z.read("README.txt").decode()


# --------------------------------------------------------------- verification


def test_verification_finds_every_kind_of_change(world: World):
    dep = _deployment(world)
    blob = _zip_of(world, _make(world, dep)["id"])
    key = signing.server_key_id()

    def edit(items):
        items["identity/model_identity.json"] = b'{"edited": true}'

    res = verify_zip(_rewrite(blob, edit), key)
    assert res["status"] == "altered" and res["files"]["modified"] == ["identity/model_identity.json"]
    assert "files_modified" in res["reasons"] and res["signature"]["valid"] is True

    res = verify_zip(_rewrite(blob, lambda i: i.pop("README.txt")), key)
    assert res["status"] == "altered" and res["files"]["missing"] == ["README.txt"]

    res = verify_zip(_rewrite(blob, lambda i: i.update({"extra.txt": b"hi"})), key)
    assert res["status"] == "altered" and res["files"]["extra"] == ["extra.txt"]

    def new_manifest(items):
        m = json.loads(items["manifest.json"])
        m["pack_id"] = "forged"
        items["manifest.json"] = json.dumps(m).encode()

    res = verify_zip(_rewrite(blob, new_manifest), key)
    assert res["status"] == "altered" and res["signature"]["valid"] is False
    assert "manifest_hash_mismatch" in res["reasons"]

    assert verify_zip(b"not a zip")["status"] == "invalid"
    assert verify_zip(_rewrite(blob, lambda i: i.pop("manifest.sig.json")))["status"] == "invalid"


def test_forged_signature_with_another_key_is_flagged(world: World):
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    dep = _deployment(world)
    blob = _zip_of(world, _make(world, dep)["id"])

    def resign(items):
        key = Ed25519PrivateKey.generate()
        raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        import hashlib

        items["manifest.sig.json"] = json.dumps(
            {
                "algorithm": "Ed25519",
                "key_id": hashlib.sha256(raw).hexdigest()[:16],
                "public_key": base64.b64encode(raw).decode(),
                "manifest_sha256": hashlib.sha256(items["manifest.json"]).hexdigest(),
                "signature": base64.b64encode(key.sign(items["manifest.json"])).decode(),
            }
        ).encode()

    res = verify_zip(_rewrite(blob, resign), signing.server_key_id())
    # Internally consistent, but not signed by this server: reported, never "trusted".
    assert res["signature"]["valid"] is True and res["signature"]["key_matches_server"] is False
    assert "signed_with_another_key" in res["reasons"] and res["status"] == "unverified_key"
    assert verify_zip(_rewrite(blob, resign))["status"] == "intact"  # no key to compare with


def test_verify_endpoint(world: World):
    dep = _deployment(world)
    blob = _zip_of(world, _make(world, dep)["id"])
    ok = world.client.post(f"{API}/evidence/verify", files={"file": ("p.zip", blob)}, headers=world.h("editor"))
    assert ok.status_code == 200 and ok.json()["status"] == "intact" and len(ok.json()["zip_sha256"]) == 64
    bad = _rewrite(blob, lambda i: i.update({"README.txt": b"changed"}))
    res = world.client.post(f"{API}/evidence/verify", files={"file": ("p.zip", bad)}, headers=world.h("editor")).json()
    assert res["status"] == "altered" and res["files"]["modified"] == ["README.txt"]
    empty = world.client.post(f"{API}/evidence/verify", files={"file": ("p.zip", b"")}, headers=world.h("editor"))
    assert empty.status_code == 400 and empty.json()["code"] == "evidence_upload_empty"
    anon = world.client.post(f"{API}/evidence/verify", files={"file": ("p.zip", blob)})
    assert anon.status_code in (401, 403)


def test_verify_endpoint_size_cap(world: World, monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "evidence_pack_max_mb", 1)
    big = b"0" * 1_100_000
    r = world.client.post(f"{API}/evidence/verify", files={"file": ("p.zip", big)}, headers=world.h("admin"))
    assert r.status_code == 413 and r.json()["code"] == "evidence_upload_too_large"


def test_public_key_and_cli(world: World, tmp_path, capsys):
    info = world.client.get(f"{API}/evidence/public-key", headers=world.h("editor")).json()
    assert info["algorithm"] == "Ed25519" and info["key_id"] == signing.server_key_id()
    dep = _deployment(world)
    blob = _zip_of(world, _make(world, dep)["id"])
    good = tmp_path / "good.zip"
    good.write_bytes(blob)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(_rewrite(blob, lambda i: i.update({"README.txt": b"x"})))
    assert verify_main([str(good), "--key-id", info["key_id"]]) == 0
    assert verify_main([str(bad)]) == 1
    assert "modified: README.txt" in capsys.readouterr().out
    assert verify_main([str(tmp_path / "missing.zip")]) == 2
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"junk")
    assert verify_main([str(junk)]) == 2


# --------------------------------------------------------------- signing


def test_signing_roundtrip_and_key_sources(monkeypatch):
    from pycaret_server.config import get_settings

    sig = signing.sign(b"manifest")
    assert signing.check(sig, b"manifest") == (True, None)
    assert signing.check(sig, b"manifesT")[0] is False
    assert signing.check({**sig, "signature": sig["signature"][:-4] + "AAAA"}, b"manifest")[0] is False
    assert signing.check("nope", b"x") == (False, "signature_unsupported")

    base = signing.server_key_id()
    s = get_settings()
    monkeypatch.setattr(s, "evidence_signing_key", "another-seed-material")
    assert signing.server_key_id() != base
    monkeypatch.setattr(s, "evidence_signing_key", "another-seed-material")
    assert signing.server_key_id() == signing.server_key_id()  # deterministic


def test_integration_providers_are_registered():
    from pycaret_server.evidence.providers import registered

    keys = {p.key for p in registered()}
    assert {"valreport", "independent_validation", "fairness_decision", "reason_codes", "backtests"} <= keys
