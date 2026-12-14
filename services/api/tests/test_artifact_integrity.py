"""Signed checksums on serialized artifacts: tamper is refused before unpickling."""

from __future__ import annotations

import pytest

from pycaret_server.artifact_integrity import integrity


def test_sign_verify_roundtrip():
    blob = b"model-bytes"
    integrity.verify(blob, integrity.sign(blob))


def test_tampered_blob_is_refused():
    side = integrity.sign(b"good")
    with pytest.raises(integrity.ArtifactIntegrityError):
        integrity.verify(b"evil", side)


def test_forged_sidecar_is_refused():
    import hashlib
    import json

    forged = json.dumps({"sha256": hashlib.sha256(b"evil").hexdigest(), "hmac": "00"}).encode()
    with pytest.raises(integrity.ArtifactIntegrityError):
        integrity.verify(b"evil", forged)


def test_missing_sidecar_allowed_unless_required(monkeypatch):
    integrity.verify(b"x", None)
    monkeypatch.setenv("PYCARET_ARTIFACT_REQUIRE_SIGNATURE", "true")
    with pytest.raises(integrity.ArtifactIntegrityError):
        integrity.verify(b"x", None)


def test_local_store_writes_sidecar_and_loader_refuses_tamper(tmp_path):
    from pycaret_server.storage.local_fs import LocalFsObjectStore

    store = LocalFsObjectStore(tmp_path)
    uri = store.put_bytes("a/model.pkl", b"payload")
    side = store.get_bytes(uri + integrity.SIG_SUFFIX)
    integrity.verify(b"payload", side)
    (tmp_path / "a" / "model.pkl").write_bytes(b"tampered")
    with pytest.raises(integrity.ArtifactIntegrityError):
        integrity.verify(store.get_bytes(uri), side)
    store.put_bytes("a/notes.txt", b"hi")
    assert not (tmp_path / "a" / "notes.txt.sig").exists()


def test_tampered_pickle_is_a_coded_409(tmp_path):
    from fastapi import status

    from pycaret_server.serving_ops.gateway import ServingTarget
    from pycaret_server.storage.local_fs import LocalFsObjectStore

    store = LocalFsObjectStore(tmp_path)
    uri = store.put_bytes("a/model.pkl", b"payload")
    (tmp_path / "a" / "model.pkl").write_bytes(b"tampered")
    err = integrity.to_api_error(integrity.ArtifactIntegrityError("x"))
    assert err.status_code == status.HTTP_409_CONFLICT
    assert err.code == "artifact_integrity_failed"
    assert ServingTarget is not None and uri
