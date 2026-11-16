"""Uploads must round-trip through the ObjectStore, not the filesystem.

The bug this pins: the upload routes used to record a bare absolute path
in ``DataSource.config['path']``. ``LocalFsObjectStore`` accepts those
for backwards compatibility, so dev never noticed — but ``S3ObjectStore``
raises ``not an s3 URI`` for anything without an ``s3://`` scheme, so on
a ``PYCARET_STORAGE_BACKEND=minio`` deploy the upload returned 201 and
then every preview, introspect and run against it failed.

``boto3`` is not in the ``test`` extra, so the S3 side is exercised with
the ``_FakeObjectStore`` pattern from ``test_session25.py`` rather than a
real ``S3ObjectStore``.
"""

from __future__ import annotations

import io
from collections.abc import Generator
from pathlib import Path
from typing import BinaryIO

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_CSV = b"a,b\n1,x\n2,y\n3,z\n"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.storage import reset_for_tests

    reset_for_tests()
    Base.metadata.create_all(sess_mod.engine)

    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_for_tests()


def _headers(client: TestClient) -> dict:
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
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _workspace_id(client: TestClient, headers: dict) -> str:
    return client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]


def _upload_csv(client: TestClient, headers: dict, name: str = "tiny") -> dict:
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": ("tiny.csv", io.BytesIO(_CSV), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


# ───────────────────────────────────────────── local backend


def test_upload_records_a_uri_with_a_scheme(client: TestClient) -> None:
    """The recorded location must be parseable by any ObjectStore driver.

    A bare absolute path is the exact value ``S3ObjectStore._key_for``
    rejects, so requiring a scheme here is what makes the MinIO deploy work.
    """
    ds = _upload_csv(client, _headers(client))
    uri = ds["config"]["path"]
    assert "://" in uri, uri
    assert uri.startswith("file://")
    assert "/data-sources/" in uri


def _driver_config(ds: dict) -> dict:
    """The config as ``resolve_datasource_read`` hands it to a driver (sdc2)."""
    from pycaret_server.datasources.uploads import UPLOAD_WORKSPACE_KEY

    return {**ds["config"], UPLOAD_WORKSPACE_KEY: ds["workspace_id"]}


def test_driver_reads_back_what_the_upload_wrote(client: TestClient) -> None:
    """Round-trip: the value written is a value the driver can resolve."""
    from pycaret_server.datasources import get_driver

    ds = _upload_csv(client, _headers(client))
    schema = get_driver("csv_upload").introspect(config=_driver_config(ds), secret_value=None)
    assert [c["name"] for c in schema.columns] == ["a", "b"]
    assert schema.row_count == 3


def test_profile_endpoint_reads_the_uri(client: TestClient) -> None:
    """The EDA profile went through ``Path(config['path'])`` before this fix."""
    headers = _headers(client)
    ds = _upload_csv(client, headers)
    r = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["shape"] == {"rows": 3, "cols": 2}


def test_legacy_bare_absolute_paths_still_resolve(client: TestClient, tmp_path) -> None:
    """Existing DB rows hold bare absolute paths — they must keep working.

    Pre-Phase-2 uploads landed under ``artifact_dir/data-sources/`` (the
    only place a bare path is still honoured, with the samples tree; see
    ``test_security_datasources.py`` for everything that is refused).
    """
    from pycaret_server.datasources.uploads import read_upload_bytes

    legacy = tmp_path / "artifacts" / "data-sources" / "ws-1" / "legacy.csv"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(_CSV)
    assert read_upload_bytes({"path": str(legacy)}, workspace_id="ws-1") == _CSV


# ───────────────────────────────────────────── s3 / minio backend


class _FakeObjectStore:
    """In-memory stand-in for ``S3ObjectStore``.

    ``boto3`` is not in the ``test`` extra, so a real ``S3ObjectStore``
    can't be constructed here. This mirrors the parts that matter: keys are
    written under an ``s3://`` URI and reads *only* succeed for URIs with
    that scheme — the behaviour that made bare absolute paths dead.
    """

    scheme = "s3"

    def __init__(self, bucket: str = "pycaret-artifacts") -> None:
        self._bucket = bucket
        self.objects: dict[str, bytes] = {}

    def _key_for(self, uri: str) -> str:
        from pycaret_server.storage import ObjectStoreError

        if not uri.startswith("s3://"):
            raise ObjectStoreError(f"not an s3 URI: {uri}")
        return uri[len(f"s3://{self._bucket}/") :]

    def put_bytes(self, key: str, blob: bytes) -> str:
        self.objects[key.lstrip("/")] = blob
        return f"s3://{self._bucket}/{key.lstrip('/')}"

    def put_file(self, key: str, fp: BinaryIO) -> str:
        return self.put_bytes(key, fp.read())

    def get_bytes(self, uri: str) -> bytes:
        from pycaret_server.storage import ObjectStoreError

        key = self._key_for(uri)
        if key not in self.objects:
            raise ObjectStoreError(f"file not found: {uri}")
        return self.objects[key]

    def open(self, uri: str) -> BinaryIO:
        return io.BytesIO(self.get_bytes(uri))

    def size(self, uri: str) -> int | None:
        try:
            return len(self.get_bytes(uri))
        except Exception:  # noqa: BLE001
            return None

    def delete(self, uri: str) -> None:
        self.objects.pop(self._key_for(uri), None)


@pytest.fixture
def s3_store(monkeypatch) -> _FakeObjectStore:
    """Point every ``get_object_store()`` caller at the fake S3 store."""
    store = _FakeObjectStore()
    import pycaret_server.storage as storage_mod
    import pycaret_server.storage.factory as factory_mod

    monkeypatch.setattr(factory_mod, "get_object_store", lambda: store)
    monkeypatch.setattr(storage_mod, "get_object_store", lambda: store)
    return store


def test_upload_lands_in_the_bucket_under_s3(client: TestClient, s3_store) -> None:
    """Under an S3 backend the upload must produce an ``s3://`` URI."""
    ds = _upload_csv(client, _headers(client))
    uri = ds["config"]["path"]
    assert uri.startswith("s3://pycaret-artifacts/data-sources/"), uri
    assert list(s3_store.objects) == [uri[len("s3://pycaret-artifacts/") :]]


def test_driver_reads_back_from_s3(client: TestClient, s3_store) -> None:
    """The regression itself: read-after-upload on a MinIO-shaped deploy."""
    from pycaret_server.datasources import get_driver

    ds = _upload_csv(client, _headers(client))
    df = get_driver("csv_upload").read_full(config=_driver_config(ds), secret_value=None)
    pd.testing.assert_frame_equal(df, pd.read_csv(io.BytesIO(_CSV)))
    assert s3_store.objects  # bytes really came from the bucket


def test_profile_endpoint_reads_from_s3(client: TestClient, s3_store) -> None:
    headers = _headers(client)
    ds = _upload_csv(client, headers)
    r = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["shape"] == {"rows": 3, "cols": 2}


def test_delete_removes_the_object_from_s3(client: TestClient, s3_store) -> None:
    headers = _headers(client)
    ds = _upload_csv(client, headers)
    assert s3_store.objects
    r = client.delete(f"/api/v1/data-sources/{ds['id']}", headers=headers)
    assert r.status_code == 204
    assert not s3_store.objects


# ───────────────────────────────────────────── delete containment


def _sample_tree(tmp_path) -> Path:
    """Build a throwaway stand-in for the bundled ``datasets/`` tree.

    Deliberately *not* the repo's real ``datasets/`` dir: the regression
    under test is a file deletion, and a test that regresses should not be
    able to delete a shipped dataset while proving it.
    """
    root = tmp_path / "bundled-datasets"
    root.mkdir()
    (root / "index.csv").write_text(
        "Dataset,Data Types,Default Task,Target Variable 1,Target Variable 2,"
        "# Instances,# Attributes,Missing Values\n"
        "tinysample,Multivariate,Classification,b,None,3,2,N\n",
        encoding="utf-8",
    )
    (root / "tinysample.csv").write_bytes(_CSV)
    return root


def _register_sample(client: TestClient, headers: dict) -> dict:
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-sample",
        headers=headers,
        json={"sample_name": "tinysample"},
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def bundled_samples(tmp_path, monkeypatch) -> Generator[Path]:
    """Point ``api/sample_data.py`` at the throwaway tree for one test.

    The catalog is ``lru_cache``d, so it has to be cleared on both sides —
    otherwise this tree leaks into the next test, or the previous test's
    tree (already deleted by the tmp_path cleanup) leaks into this one.
    """
    from pycaret_server.api import sample_data

    root = _sample_tree(tmp_path)
    monkeypatch.setenv("PYCARET_SAMPLE_DATASETS_DIR", str(root))
    sample_data._read_catalog.cache_clear()
    yield root
    sample_data._read_catalog.cache_clear()


def test_deleting_a_sample_data_source_keeps_the_bundled_csv(
    client: TestClient, bundled_samples
) -> None:
    """The bug: one user's tidy-up deleted the dataset for everyone.

    ``from-sample`` rows point at a read-only CSV baked into the image and
    shared by every workspace in the deployment, so the unlink in
    ``DELETE /data-sources/{id}`` was destroying state that was never the
    deleting user's to destroy — silently, and for all future users too.
    """
    headers = _headers(client)
    ds = _register_sample(client, headers)
    csv = bundled_samples / "tinysample.csv"
    assert Path(ds["config"]["path"]) == csv.resolve()

    r = client.delete(f"/api/v1/data-sources/{ds['id']}", headers=headers)
    assert r.status_code == 204, r.text

    # The row goes; the shared file stays, byte-for-byte.
    assert client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).status_code == 404
    assert csv.is_file()
    assert csv.read_bytes() == _CSV


def test_deleting_a_real_upload_removes_both_row_and_file(client: TestClient) -> None:
    """The behaviour the containment check must not cost us."""
    from pycaret_server.datasources.uploads import local_file

    headers = _headers(client)
    ds = _upload_csv(client, headers)
    on_disk = local_file(ds["config"]["path"])
    assert on_disk is not None and on_disk.is_file()

    r = client.delete(f"/api/v1/data-sources/{ds['id']}", headers=headers)
    assert r.status_code == 204, r.text

    assert not on_disk.exists()
    assert client.get(f"/api/v1/data-sources/{ds['id']}", headers=headers).status_code == 404


def test_legacy_bare_path_under_the_artifact_root_is_still_deleted(
    client: TestClient,  # noqa: ARG001 — for the monkeypatched artifact_dir
    tmp_path,
) -> None:
    """Location decides ownership, not the URI's shape.

    Pre-Phase-2 uploads recorded a bare absolute path under
    ``artifact_dir/data-sources/``, exactly like a bundled sample records a
    bare absolute path under ``datasets/``. Discriminating on "has a
    scheme" would therefore lump the two together and orphan every legacy
    upload; containment tells them apart.
    """
    from pycaret_server.datasources.uploads import delete_upload

    # Legacy uploads were named ``<uuid>.<ext>`` too; only such names are
    # ever deleted (DC-5).
    legacy = (
        tmp_path
        / "artifacts"
        / "data-sources"
        / "ws-1"
        / "0b9e7c2a-4f1d-4c8e-9a3b-5d6e7f8a9b0c.csv"
    )
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(_CSV)

    delete_upload({"path": str(legacy)}, workspace_id="ws-1")
    assert not legacy.exists()


def test_delete_upload_leaves_files_outside_the_artifact_root_alone(
    client: TestClient,  # noqa: ARG001 — for the monkeypatched artifact_dir
    tmp_path,
) -> None:
    """The guard itself, independent of any route."""
    from pycaret_server.datasources.uploads import delete_upload

    outsider = tmp_path / "elsewhere" / "shared.csv"
    outsider.parent.mkdir(parents=True, exist_ok=True)
    outsider.write_bytes(_CSV)

    delete_upload({"path": str(outsider)}, workspace_id="ws-1")
    # same call, file:// spelling
    delete_upload({"path": outsider.resolve().as_uri()}, workspace_id="ws-1")
    assert outsider.is_file()


def test_bare_absolute_path_is_dead_under_s3_without_a_local_file(s3_store) -> None:
    """Guards the fix from being undone.

    A bare path that exists nowhere on disk has no S3 fallback — which is
    precisely why the upload route must record a URI instead of one.
    """
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    with pytest.raises(DatasourceDriverError, match="could not read the uploaded file"):
        read_upload_bytes(
            {"path": "/var/lib/pycaret/artifacts/data-sources/gone.csv"}, workspace_id="ws-1"
        )
