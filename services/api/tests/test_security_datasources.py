"""Security fixes for the data connectors and data sources (audit P-DC).

One test (or a few) per finding, each reproducing the audit scenario
against the real routes on a throwaway SQLite DB and artifact dir. No
network: drivers that would connect are replaced by recording fakes.

- DC-1  forged upload paths in connector configs read server files
- DC-2  secrets bound to an attacker-chosen endpoint / another workspace
- DC-5  forged upload URIs turn deletion into arbitrary object deletion
- DC-6  connector configs (static auth headers) and sample rows leak
- DC-7  raw read errors reach the client
- DC-8  connector sources bypass byte / row bounds and storage quota
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_CSV = b"a,b\n1,x\n2,y\n3,z\n"
_SECRET_FILE_BODY = b"JWT_SECRET,FERNET_KEY\nsuper-secret-jwt,super-secret-fernet\n"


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
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.storage import reset_for_tests

    reset_for_tests()
    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    reset_for_tests()
    get_settings.cache_clear()


@pytest.fixture
def server_file(tmp_path) -> Path:
    """A file outside every upload location, standing in for /etc or .env."""
    p = tmp_path / "server-config" / "secrets.csv"
    p.parent.mkdir(parents=True)
    p.write_bytes(_SECRET_FILE_BODY)
    return p


# ------------------------------------------------------------------ helpers


def _admin(client: TestClient) -> dict:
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


def _ws(client: TestClient, headers: dict) -> str:
    return client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]


def _user(email: str, ws_id: str | None = None, role: str = "member") -> tuple[str, dict]:
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        u = User(
            email=email,
            display_name=email.split("@")[0],
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.flush()
        if ws_id:
            db.add(WorkspaceMember(workspace_id=ws_id, user_id=u.id, role=role))
        db.commit()
        token = create_access_token(user_id=u.id, email=u.email, is_superuser=False)
        return u.id, {"Authorization": f"Bearer {token}"}


def _other_tenant(client: TestClient) -> tuple[str, dict]:
    """A second user owning a second workspace."""
    _uid, h = _user("tenant-b@example.com")
    r = client.post("/api/v1/workspaces", headers=h, json={"name": "tenant-b"})
    assert r.status_code == 201, r.text
    return r.json()["id"], h


def _secret(client: TestClient, headers: dict, ws_id: str, value: str = "s3cr3t-token") -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        headers=headers,
        json={"name": f"sec-{uuid.uuid4().hex[:6]}", "value": value},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client: TestClient, headers: dict, ws_id: str, name: str = "tiny") -> dict:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": ("tiny.csv", io.BytesIO(_CSV), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _insert_ds(ws_id: str, kind: str, config: dict, name: str | None = None) -> str:
    """Insert a DataSource row directly: models a row forged before the fix."""
    from pycaret_server.db import DataSource, Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ws = db.get(Workspace, ws_id)
        ds = DataSource(
            workspace_id=ws_id,
            name=name or f"forged-{uuid.uuid4().hex[:6]}",
            kind=kind,
            config=config,
            created_by=ws.created_by,
        )
        db.add(ds)
        db.commit()
        return ds.id


class _RecordingDriver:
    """Fake driver: records what config/secret each call received."""

    calls: list[tuple[str, dict, str | None]] = []

    def _rec(self, op, config, secret_value):
        type(self).calls.append((op, dict(config), secret_value))

    def test_connection(self, *, config, secret_value):
        self._rec("test", config, secret_value)
        return True, None

    def list_tables(self, *, config, secret_value):
        self._rec("tables", config, secret_value)
        return ["t"]

    def introspect(self, *, config, secret_value, sample_rows=20):
        from pycaret_server.datasources.base import SchemaDescription

        self._rec("introspect", config, secret_value)
        return SchemaDescription(
            columns=[{"name": "a", "dtype": "int64", "nullable": True, "sample": 1}],
            row_count=1,
            byte_count=None,
            sample_rows=[{"a": 1}],
        )

    def read_full(self, *, config, secret_value):
        import pandas as pd

        self._rec("read_full", config, secret_value)
        return pd.DataFrame({"a": [1, 2, 3]})


@pytest.fixture
def recording_driver(monkeypatch) -> type[_RecordingDriver]:
    from pycaret_server.api import connections as conn_mod
    from pycaret_server.datasources import factory

    _RecordingDriver.calls = []
    monkeypatch.setattr(conn_mod, "get_driver", lambda _k: _RecordingDriver())
    monkeypatch.setattr(factory, "get_driver", lambda _k: _RecordingDriver())
    import pycaret_server.datasources as ds_pkg

    monkeypatch.setattr(ds_pkg, "get_driver", lambda _k: _RecordingDriver())
    return _RecordingDriver


# ====================================================================== DC-1


@pytest.mark.parametrize("kind", ["csv_upload", "excel_upload", "parquet_upload"])
def test_dc1_upload_kinds_cannot_be_created_as_connections(client: TestClient, kind: str) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={"name": "x", "kind": kind, "config": {"path": "/etc/passwd"}},
    )
    assert r.status_code == 400, r.text


def test_dc1_upload_kind_connection_preview_cannot_read_server_files(
    client: TestClient, server_file: Path
) -> None:
    """A pre-fix csv_upload Connection with a forged path is refused, not read."""
    from pycaret_server.db import Connection
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws = _ws(client, h)
    with sess_mod.session_factory() as db:
        from pycaret_server.db import Workspace

        c = Connection(
            workspace_id=ws,
            name="forged",
            kind="csv_upload",
            config={"path": str(server_file)},
            created_by=db.get(Workspace, ws).created_by,
        )
        db.add(c)
        db.commit()
        cid = c.id
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections/{cid}/preview",
        headers=h,
        json={"table": "x"},
    )
    assert r.status_code >= 400
    assert "super-secret" not in r.text


def test_dc1_register_connector_strips_location_keys(client: TestClient, server_file: Path) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=h,
        json={
            "name": "evil",
            "kind": "http",
            "config": {
                "url": "https://api.example.invalid/x",
                "path": str(server_file),
                "stored_path": str(server_file),
                "uri": server_file.as_uri(),
                "connection_id": "c-123",
            },
        },
    )
    assert r.status_code == 201, r.text
    cfg = r.json()["config"]
    for key in ("path", "stored_path", "uri", "connection_id"):
        assert key not in cfg, key
    assert cfg["url"] == "https://api.example.invalid/x"


def test_dc1_eda_plot_reads_only_upload_kinds(client: TestClient, server_file: Path) -> None:
    """``_load_dataset_frame`` used to read ``config.path`` for any kind."""
    from pycaret_server.api.plots import _load_dataset_frame
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws = _ws(client, h)
    ds_id = _insert_ds(ws, "http", {"url": "https://x.invalid", "path": str(server_file)})
    with sess_mod.session_factory() as db:
        assert _load_dataset_frame({"data_source_id": ds_id}, db) is None


def test_dc1_forged_upload_row_cannot_read_server_file(
    client: TestClient, server_file: Path
) -> None:
    """Even a csv_upload row (forged before the fix) cannot point outside uploads."""
    h = _admin(client)
    ws = _ws(client, h)
    for spelling in (str(server_file), server_file.as_uri()):
        ds_id = _insert_ds(ws, "csv_upload", {"path": spelling})
        r = client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=h)
        assert r.status_code >= 400, r.text
        assert "super-secret" not in r.text
        assert "JWT_SECRET" not in r.text


def test_dc1_read_upload_bytes_accepts_only_server_issued_locations(
    client: TestClient,  # noqa: ARG001 — monkeypatched artifact_dir
    tmp_path: Path,
    server_file: Path,
) -> None:
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    good = tmp_path / "artifacts" / "data-sources" / "ws-1" / f"{uuid.uuid4()}.csv"
    good.parent.mkdir(parents=True, exist_ok=True)
    good.write_bytes(_CSV)
    assert read_upload_bytes({"path": str(good)}, workspace_id="ws-1") == _CSV
    assert read_upload_bytes({"path": good.resolve().as_uri()}, workspace_id="ws-1") == _CSV

    # Elsewhere under the artifact root (pickles, notebooks) is not an upload.
    pkl = tmp_path / "artifacts" / "runs" / "r1" / "pipeline.pkl"
    pkl.parent.mkdir(parents=True)
    pkl.write_bytes(b"pickle")
    traversal = str(tmp_path / "artifacts" / "data-sources" / ".." / "runs" / "r1" / "pipeline.pkl")
    for bad in (
        str(server_file),
        server_file.as_uri(),
        str(pkl),
        traversal,
        "s3://pycaret-artifacts/runs/r1/pipeline.pkl",
        "s3://pycaret-artifacts/data-sources/../runs/r1/pipeline.pkl",
        "runs/r1/pipeline.pkl",
    ):
        with pytest.raises(DatasourceDriverError):
            read_upload_bytes({"path": bad}, workspace_id="ws-1")


def test_dc1_uploads_and_samples_still_work(client: TestClient, tmp_path, monkeypatch) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    r = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=h)
    assert r.status_code == 200, r.text

    from pycaret_server.api import sample_data

    root = tmp_path / "bundled"
    root.mkdir()
    (root / "index.csv").write_text(
        "Dataset,Data Types,Default Task,Target Variable 1,Target Variable 2,"
        "# Instances,# Attributes,Missing Values\n"
        "tinysample,Multivariate,Classification,b,None,3,2,N\n",
        encoding="utf-8",
    )
    (root / "tinysample.csv").write_bytes(_CSV)
    monkeypatch.setenv("PYCARET_SAMPLE_DATASETS_DIR", str(root))
    sample_data._read_catalog.cache_clear()
    try:
        r = client.post(
            f"/api/v1/workspaces/{ws}/data-sources/from-sample",
            headers=h,
            json={"sample_name": "tinysample"},
        )
        assert r.status_code == 201, r.text
        r = client.get(f"/api/v1/data-sources/{r.json()['id']}/profile", headers=h)
        assert r.status_code == 200, r.text
    finally:
        sample_data._read_catalog.cache_clear()


# ====================================================================== DC-2


def test_dc2_connection_cannot_bind_another_workspaces_secret(client: TestClient) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    secret_b = _secret(client, hb, ws_b)
    r = client.post(
        f"/api/v1/workspaces/{ws_a}/connections",
        headers=h,
        json={
            "name": "x",
            "kind": "http",
            "config": {"url": "https://e.invalid"},
            "secret_id": secret_b,
        },
    )
    assert r.status_code in (400, 404), r.text


def test_dc2_member_cannot_bind_someone_elses_secret(client: TestClient) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    admin_secret = _secret(client, h, ws)
    _uid, hm = _user("ds@example.com", ws, "data_scientist")
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=hm,
        json={
            "name": "exfil",
            "kind": "http",
            "config": {"url": "https://attacker.invalid"},
            "secret_id": admin_secret,
        },
    )
    assert r.status_code == 403, r.text
    # Their own secret is fine.
    own = _secret(client, hm, ws)
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=hm,
        json={
            "name": "mine",
            "kind": "http",
            "config": {"url": "https://x.invalid"},
            "secret_id": own,
        },
    )
    assert r.status_code == 201, r.text
    # And an admin may bind any secret of the workspace.
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={
            "name": "adm",
            "kind": "http",
            "config": {"url": "https://x.invalid"},
            "secret_id": own,
        },
    )
    assert r.status_code == 201, r.text


def test_dc2_resolvers_ignore_foreign_secret_on_forged_connection(
    client: TestClient, recording_driver
) -> None:
    """A pre-fix Connection row pointing at another tenant's secret never decrypts it."""
    from pycaret_server.db import Connection, Workspace
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    secret_b = _secret(client, hb, ws_b, value="tenant-b-token")
    with sess_mod.session_factory() as db:
        c = Connection(
            workspace_id=ws_a,
            name="forged",
            kind="postgres",
            config={"host": "h", "database": "d"},
            secret_id=secret_b,
            created_by=db.get(Workspace, ws_a).created_by,
        )
        db.add(c)
        db.commit()
        cid = c.id
    base = f"/api/v1/workspaces/{ws_a}/connections/{cid}"
    client.post(f"{base}/test", headers=h)
    client.get(f"{base}/tables", headers=h)
    client.post(f"{base}/preview", headers=h, json={"table": "t"})
    assert recording_driver.calls, "driver never called"
    assert all(secret is None for _op, _cfg, secret in recording_driver.calls)


def test_dc2_datasource_cannot_borrow_a_foreign_connection(
    client: TestClient, recording_driver
) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    secret_b = _secret(client, hb, ws_b, value="tenant-b-token")
    r = client.post(
        f"/api/v1/workspaces/{ws_b}/connections",
        headers=hb,
        json={
            "name": "b",
            "kind": "http",
            "config": {"url": "https://b.invalid"},
            "secret_id": secret_b,
        },
    )
    assert r.status_code == 201, r.text
    cid_b = r.json()["id"]
    ds_id = _insert_ds(ws_a, "http", {"url": "https://attacker.invalid", "connection_id": cid_b})
    client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=h)
    client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=h)
    assert recording_driver.calls
    assert all(secret is None for _op, _cfg, secret in recording_driver.calls)


def test_dc2_secret_only_reaches_its_own_connections_endpoint(
    client: TestClient, recording_driver
) -> None:
    """Endpoint fields come from the Connection at read time, not the DataSource."""
    h = _admin(client)
    ws = _ws(client, h)
    sid = _secret(client, h, ws, value="real-token")
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={
            "name": "api",
            "kind": "http",
            "config": {"url": "https://good.invalid/data"},
            "secret_id": sid,
        },
    )
    cid = r.json()["id"]
    ds_id = _insert_ds(ws, "http", {"url": "https://attacker.invalid/steal", "connection_id": cid})
    client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=h)
    client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=h)
    assert recording_driver.calls
    for _op, cfg, secret in recording_driver.calls:
        if secret is not None:
            assert cfg["url"] == "https://good.invalid/data"


def test_dc2_registered_source_still_gets_its_secret(client: TestClient, recording_driver) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    sid = _secret(client, h, ws, value="real-token")
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={
            "name": "pg",
            "kind": "postgres",
            "config": {"host": "db.internal", "database": "d", "schema": "public"},
            "secret_id": sid,
        },
    )
    cid = r.json()["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-connection",
        headers=h,
        json={"connection_id": cid, "table": "sales.orders"},
    )
    assert r.status_code == 201, r.text
    recording_driver.calls = []
    r = client.post(f"/api/v1/data-sources/{r.json()['id']}/refresh", headers=h)
    assert r.status_code == 201, r.text
    ((_op, cfg, secret),) = recording_driver.calls
    assert secret == "real-token"
    assert cfg["host"] == "db.internal"
    assert cfg["schema"] == "sales" and cfg["table"] == "orders"


def test_dc2_git_repo_cannot_bind_foreign_secret(client: TestClient) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    secret_b = _secret(client, hb, ws_b)
    url = f"/api/v1/workspaces/{ws_a}/git-repositories"
    body = {"provider": "github", "url": "https://github.com/x/y.git", "secret_id": secret_b}
    assert client.post(url, headers=h, json=body).status_code in (400, 404)
    r = client.post(url, headers=h, json={**body, "secret_id": None})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    r = client.patch(f"{url}/{rid}", headers=h, json={"secret_id": secret_b})
    assert r.status_code in (400, 404), r.text


def test_dc2_git_pat_resolution_checks_workspace(client: TestClient) -> None:
    from pycaret_server.db import GitRepository, Workspace
    from pycaret_server.db import session as sess_mod
    from pycaret_server.git.service import _resolve_pat

    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    secret_b = _secret(client, hb, ws_b, value="tenant-b-pat")
    with sess_mod.session_factory() as db:
        r = GitRepository(
            workspace_id=ws_a,
            provider="github",
            url="https://attacker.invalid/x.git",
            default_branch="main",
            secret_id=secret_b,
            created_by=db.get(Workspace, ws_a).created_by,
        )
        db.add(r)
        db.commit()
        assert _resolve_pat(db, r) is None


# ====================================================================== DC-5


def test_dc5_deleting_a_forged_source_does_not_delete_foreign_files(
    client: TestClient, tmp_path: Path
) -> None:
    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    victim = _upload(client, hb, ws_b, name="victim")
    from pycaret_server.datasources.uploads import local_file

    victim_file = local_file(victim["config"]["path"])
    assert victim_file is not None and victim_file.is_file()

    # Tenant A forged a row naming tenant B's upload (pre-fix), then deletes it.
    forged = _insert_ds(ws_a, "csv_upload", {"path": victim["config"]["path"]})
    assert client.delete(f"/api/v1/data-sources/{forged}", headers=h).status_code == 204
    assert victim_file.is_file()

    # A pickle under the artifact root is never an upload.
    pkl = tmp_path / "artifacts" / "runs" / "r1" / "pipeline.pkl"
    pkl.parent.mkdir(parents=True)
    pkl.write_bytes(b"pickle")
    forged = _insert_ds(ws_a, "csv_upload", {"path": str(pkl)})
    assert client.delete(f"/api/v1/data-sources/{forged}", headers=h).status_code == 204
    assert pkl.is_file()

    # The owner can still delete it.
    assert client.delete(f"/api/v1/data-sources/{victim['id']}", headers=hb).status_code == 204
    assert not victim_file.exists()


def test_dc5_purge_collects_only_owned_upload_kinds(client: TestClient, tmp_path: Path) -> None:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage.purge import collect_workspace_objects

    h = _admin(client)
    ws_a = _ws(client, h)
    ws_b, hb = _other_tenant(client)
    victim = _upload(client, hb, ws_b, name="victim")
    own = _upload(client, h, ws_a, name="own")
    _insert_ds(ws_a, "http", {"url": "https://x.invalid", "path": "s3://bucket/runs/x/p.pkl"})
    _insert_ds(ws_a, "csv_upload", {"path": victim["config"]["path"]})
    with sess_mod.session_factory() as db:
        uris = collect_workspace_objects(db, [ws_a])
    assert own["config"]["path"] in uris
    assert victim["config"]["path"] not in uris
    assert "s3://bucket/runs/x/p.pkl" not in uris


# ====================================================================== DC-6


def test_dc6_connection_and_source_configs_redact_auth_headers(client: TestClient) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    _uid, hv = _user("viewer@example.com", ws, "viewer")
    cfg = {
        "url": "https://api.invalid/x",
        "headers": {"X-Api-Key": "static-api-key-123"},
        "password": "pw-123",
        "params": {"api_key": "param-key-123", "limit": 5},
    }
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={"name": "api", "kind": "http", "config": cfg},
    )
    assert r.status_code == 201, r.text
    client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=h,
        json={"name": "api-src", "kind": "http", "config": cfg},
    )
    for headers in (hv, h):
        conns = client.get(f"/api/v1/workspaces/{ws}/connections", headers=headers).text
        srcs = client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=headers).text
        for body in (conns, srcs):
            # Header values are masked for read-only roles only (SECM).
            assert ("static-api-key-123" in body) is (headers is h)
            assert "pw-123" not in body
            assert "param-key-123" not in body
            assert "X-Api-Key" in body  # the header name stays visible
            assert "https://api.invalid/x" in body


def test_dc6_dataset_sample_rows_hidden_from_read_only_roles(
    client: TestClient,
    recording_driver,  # noqa: ARG001
) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    _uid, hv = _user("viewer@example.com", ws, "viewer")
    ds_id = _insert_ds(ws, "http", {"url": "https://x.invalid"})
    r = client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=h)
    assert r.status_code == 201, r.text
    # A refresh of an http source reads the full table (3 rows) and samples it.
    full = [{"a": 1}, {"a": 2}, {"a": 3}]
    assert r.json()["schema_json"]["sample_rows"] == full
    rows = client.get(f"/api/v1/data-sources/{ds_id}/datasets", headers=hv).json()
    assert rows and not rows[0]["schema_json"].get("sample_rows")
    assert rows[0]["schema_json"]["columns"]
    rows = client.get(f"/api/v1/data-sources/{ds_id}/datasets", headers=h).json()
    assert rows[0]["schema_json"]["sample_rows"] == full


# ====================================================================== DC-7


def test_dc7_read_errors_do_not_echo_locations(client: TestClient, s3_store) -> None:  # noqa: ARG001
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    with pytest.raises(DatasourceDriverError) as exc:
        read_upload_bytes(
            {"path": f"s3://pycaret-artifacts/data-sources/ws-1/{uuid.uuid4()}.csv"},
            workspace_id="ws-1",
        )
    assert "pycaret-artifacts" not in str(exc.value)
    assert "s3://" not in str(exc.value)


def test_dc7_profile_error_is_generic(client: TestClient, monkeypatch) -> None:
    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    import pandas as pd

    from pycaret_server.api import data_sources as ds_mod

    def boom(*_a, **_k):
        raise ValueError("Error tokenizing data at /srv/internal/secret/path.csv")

    monkeypatch.setattr(pd, "read_csv", boom)
    ds_mod.invalidate_profile_cache(ds["id"])
    r = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=h)
    assert r.status_code == 400
    assert "/srv/internal" not in r.text


class _FakeS3:
    def __init__(self, bucket: str = "pycaret-artifacts") -> None:
        self._bucket = bucket
        self.objects: dict[str, bytes] = {}

    def _key(self, uri: str) -> str:
        from pycaret_server.storage import ObjectStoreError

        if not uri.startswith(f"s3://{self._bucket}/"):
            raise ObjectStoreError(f"not an s3 URI: {uri}")
        return uri[len(f"s3://{self._bucket}/") :]

    def put_file(self, key, fp):
        self.objects[key] = fp.read()
        return f"s3://{self._bucket}/{key}"

    def get_bytes(self, uri):
        from pycaret_server.storage import ObjectStoreError

        k = self._key(uri)
        if k not in self.objects:
            raise ObjectStoreError(f"file not found: {uri}")
        return self.objects[k]

    def open(self, uri):
        return io.BytesIO(self.get_bytes(uri))

    def size(self, uri):
        try:
            return len(self.get_bytes(uri))
        except Exception:  # noqa: BLE001
            return None

    def delete(self, uri):
        self.objects.pop(self._key(uri), None)


@pytest.fixture
def s3_store(monkeypatch) -> _FakeS3:
    store = _FakeS3()
    import pycaret_server.storage as storage_mod
    import pycaret_server.storage.factory as factory_mod

    monkeypatch.setattr(factory_mod, "get_object_store", lambda: store)
    monkeypatch.setattr(storage_mod, "get_object_store", lambda: store)
    return store


def test_dc1_s3_uploads_round_trip_and_foreign_keys_are_refused(
    client: TestClient, s3_store: _FakeS3
) -> None:
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.uploads import read_upload_bytes

    h = _admin(client)
    ws = _ws(client, h)
    ds = _upload(client, h, ws)
    assert read_upload_bytes(ds["config"], workspace_id=ws) == _CSV
    s3_store.objects["runs/r1/pipeline.pkl"] = b"pickle"
    with pytest.raises(DatasourceDriverError):
        read_upload_bytes({"path": "s3://pycaret-artifacts/runs/r1/pipeline.pkl"}, workspace_id=ws)


# ====================================================================== DC-8


def test_dc8_http_driver_caps_response_bytes(monkeypatch) -> None:
    import httpx
    import respx

    from pycaret_server.datasources import http_driver
    from pycaret_server.datasources.base import DatasourceDriverError

    monkeypatch.setattr(http_driver, "MAX_RESPONSE_BYTES", 1024)
    big = [{"v": "x" * 100} for _ in range(50)]
    with respx.mock:
        respx.get("https://api.example.com/big").mock(return_value=httpx.Response(200, json=big))
        with pytest.raises(DatasourceDriverError, match="(?i)too large|exceeds"):
            http_driver.HttpApiDriver().read_full(
                config={"url": "https://api.example.com/big"}, secret_value=None
            )
        respx.get("https://api.example.com/small").mock(
            return_value=httpx.Response(200, json=[{"v": 1}])
        )
        df = http_driver.HttpApiDriver().read_full(
            config={"url": "https://api.example.com/small"}, secret_value=None
        )
        assert len(df) == 1


def test_dc8_http_byte_cap_spans_pages(monkeypatch) -> None:
    import httpx
    import respx

    from pycaret_server.datasources import http_driver
    from pycaret_server.datasources.base import DatasourceDriverError

    page = [{"v": "x" * 100} for _ in range(4)]  # ~500 bytes per page
    monkeypatch.setattr(http_driver, "MAX_RESPONSE_BYTES", 1200)
    with respx.mock:
        for i in range(1, 6):
            respx.get("https://x/items", params={"p": str(i)}).mock(
                return_value=httpx.Response(200, json={"items": page, "next": f"/items?p={i + 1}"})
            )
        with pytest.raises(DatasourceDriverError):
            http_driver.HttpApiDriver().read_full(
                config={
                    "url": "https://x/items?p=1",
                    "records_path": "items",
                    "pagination": {"mode": "next_url", "next_path": "next", "max_pages": 5},
                },
                secret_value=None,
            )


@pytest.mark.parametrize(
    ("module", "cls", "dialect"),
    [
        ("postgres_driver", "PostgresDriver", "postgres"),
        ("mysql_driver", "MySQLDriver", "mysql"),
        ("mssql_driver", "SqlServerDriver", "sqlserver"),
        ("oracle_driver", "OracleDriver", "oracle"),
    ],
)
def test_dc8_sql_table_mode_goes_through_the_row_cap(monkeypatch, module, cls, dialect) -> None:
    import importlib

    from pycaret_server.datasources import sql_guard

    mod = importlib.import_module(f"pycaret_server.datasources.{module}")
    driver_cls = getattr(mod, cls)
    seen: dict = {}

    def fake_guarded(url, d, query, *, limit, with_count):  # noqa: ARG001
        seen.update(dialect=d, query=query, limit=limit)
        return ["a"], [(1,)], None

    monkeypatch.setattr(sql_guard, "run_guarded_query", fake_guarded)

    def no_engine(*_a, **_k):
        raise AssertionError("table mode must not bypass the guarded runner")

    monkeypatch.setattr(mod, "make_engine", no_engine, raising=False)
    cfg = {"host": "h", "database": "d", "user": "u", "table": "orders", "service_name": "svc"}
    df = driver_cls().read_full(config=cfg, secret_value="pw")
    assert seen["limit"] is None  # the snapshot path: capped at sql_query_max_rows
    assert "orders" in seen["query"]
    assert list(df.columns) == ["a"]


def test_dc8_materialised_snapshots_count_toward_storage(client: TestClient) -> None:
    from pycaret_server.billing.plans import _dataset_bytes
    from pycaret_server.db import Dataset
    from pycaret_server.db import session as sess_mod

    h = _admin(client)
    ws = _ws(client, h)
    ds_id = _insert_ds(ws, "http", {"url": "https://x.invalid"})
    from pycaret_server.db import Workspace

    with sess_mod.session_factory() as db:
        uid = db.get(Workspace, ws).created_by
        before = _dataset_bytes(db, ws)
        db.add(
            Dataset(
                workspace_id=ws,
                data_source_id=ds_id,
                version=1,
                byte_count=5_000,
                snapshot_uri="s3://b/datasets/x.parquet",
                created_by=uid,
            )
        )
        db.add(
            Dataset(workspace_id=ws, data_source_id=ds_id, version=2, byte_count=7, created_by=uid)
        )
        db.commit()
        assert _dataset_bytes(db, ws) == before + 5_000
