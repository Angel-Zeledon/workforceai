"""Account self-service: profile, password, export, delete (Studio v2, Task 13)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

PW = "correct-horse-battery"
NEW_PW = "another-long-passphrase"
API = "/api/v1/auth"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")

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

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def _signup(client: TestClient, email: str = "ada@example.com", name: str = "Ada") -> dict:
    r = client.post(
        f"{API}/signup",
        json={"email": email, "password": PW, "display_name": name, "accept_terms": True},
    )
    assert r.status_code == 201, r.text
    tokens = r.json()
    tokens["headers"] = {"Authorization": f"Bearer {tokens['access_token']}"}
    return tokens


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _login(client: TestClient, password: str = PW) -> int:
    body = {"email": "ada@example.com", "password": password}
    return client.post(f"{API}/login", json=body).status_code


def _refresh(client: TestClient, token: str) -> int:
    return client.post(f"{API}/refresh", json={"refresh_token": token}).status_code


def test_patch_me_updates_display_name(client) -> None:
    t = _signup(client)
    r = client.patch(f"{API}/me", json={"display_name": "  Ada L.  "}, headers=t["headers"])
    assert r.status_code == 200
    assert r.json()["display_name"] == "Ada L."
    r = client.patch(f"{API}/me", json={"display_name": ""}, headers=t["headers"])
    assert r.json()["display_name"] is None
    assert r.json()["email"] == "ada@example.com"


def test_patch_me_requires_auth(client) -> None:
    assert client.patch(f"{API}/me", json={"display_name": "x"}).status_code == 401


def test_change_password_revokes_other_sessions_only(client) -> None:
    t = _signup(client)
    other = client.post(f"{API}/login", json={"email": "ada@example.com", "password": PW}).json()
    r = client.post(
        f"{API}/change-password",
        json={
            "current_password": PW,
            "new_password": NEW_PW,
            "refresh_token": t["refresh_token"],
        },
        headers=t["headers"],
    )
    assert r.status_code == 204, r.text
    assert _refresh(client, other["refresh_token"]) == 401
    assert _refresh(client, t["refresh_token"]) == 200
    assert _login(client, PW) == 401
    assert _login(client, NEW_PW) == 200


def test_change_password_without_refresh_token_revokes_all(client) -> None:
    t = _signup(client)
    r = client.post(
        f"{API}/change-password",
        json={"current_password": PW, "new_password": NEW_PW},
        headers=t["headers"],
    )
    assert r.status_code == 204
    assert _refresh(client, t["refresh_token"]) == 401


def test_change_password_wrong_current_is_400(client) -> None:
    t = _signup(client)
    r = client.post(
        f"{API}/change-password",
        json={"current_password": "nope-nope-nope", "new_password": NEW_PW},
        headers=t["headers"],
    )
    assert r.status_code == 400
    assert _login(client, PW) == 200


@pytest.mark.parametrize("new_pw", ["short", "é" * 40])
def test_change_password_rejects_weak_or_over_72_bytes(client, new_pw) -> None:
    t = _signup(client)
    r = client.post(
        f"{API}/change-password",
        json={"current_password": PW, "new_password": new_pw},
        headers=t["headers"],
    )
    assert r.status_code == 422


def test_change_password_not_written_to_audit_log(client) -> None:
    from pycaret_server.db import AuditLog

    t = _signup(client)
    client.post(
        f"{API}/change-password",
        json={"current_password": PW, "new_password": NEW_PW},
        headers=t["headers"],
    )
    with _db() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.path.like("%change-password"))).all()
        assert rows, "password change should be audited"
        dumped = str([r.payload for r in rows])
        assert PW not in dumped
        assert NEW_PW not in dumped


def test_export_contains_profile_memberships_and_no_secrets(client) -> None:
    t = _signup(client)
    r = client.get(f"{API}/me/export", headers=t["headers"])
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["profile"]["email"] == "ada@example.com"
    assert [m["role"] for m in data["workspace_memberships"]] == ["admin"]
    assert data["datasets"] == []
    assert data["experiments"] == []
    assert data["runs"] == []
    assert "password" not in r.text
    assert "refresh" not in r.text


def test_export_lists_own_dataset_metadata_only(client) -> None:
    from pycaret_server.db import Dataset, DataSource, User, WorkspaceMember

    t = _signup(client)
    _signup(client, "bob@example.com", "Bob")
    with _db() as db:
        ada = db.scalar(select(User).where(User.email == "ada@example.com"))
        bob = db.scalar(select(User).where(User.email == "bob@example.com"))
        wid = db.scalar(
            select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == ada.id)
        )
        for owner, n in ((ada, "mine"), (bob, "theirs")):
            ds = DataSource(workspace_id=wid, name=n, kind="csv", config={}, created_by=owner.id)
            db.add(ds)
            db.flush()
            db.add(
                Dataset(
                    workspace_id=wid,
                    data_source_id=ds.id,
                    name=n,
                    version=1,
                    row_count=3,
                    snapshot_uri="file:///secret/path.csv",
                    created_by=owner.id,
                )
            )
        db.commit()
    data = client.get(f"{API}/me/export", headers=t["headers"]).json()
    assert [d["name"] for d in data["datasets"]] == ["mine"]
    assert "snapshot_uri" not in data["datasets"][0]
    assert "secret/path" not in str(data)


def _delete(client, headers, email="ada@example.com"):
    return client.request("DELETE", f"{API}/me", json={"confirm_email": email}, headers=headers)


def _add_member(email: str, role: str) -> str:
    """Add ``email`` to Ada's workspace; return the workspace id."""
    from pycaret_server.db import User, WorkspaceMember

    with _db() as db:
        ada = db.scalar(select(User).where(User.email == "ada@example.com"))
        who = db.scalar(select(User).where(User.email == email))
        wid = db.scalar(
            select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == ada.id)
        )
        db.add(WorkspaceMember(workspace_id=wid, user_id=who.id, role=role))
        db.commit()
        return wid


def test_delete_requires_matching_email(client) -> None:
    t = _signup(client)
    assert _delete(client, t["headers"], "wrong@example.com").status_code == 422
    assert client.get(f"{API}/me", headers=t["headers"]).status_code == 200


def test_delete_anonymises_revokes_and_removes_sole_workspace(client) -> None:
    from pycaret_server.db import ApiKey, User, Workspace

    t = _signup(client)
    k = client.post(f"{API}/api-keys", json={"name": "ci", "scopes": ["read"]}, headers=t["headers"])
    assert k.status_code in (200, 201), k.text
    token = k.json()["token"]
    r = _delete(client, t["headers"], "ADA@example.com")
    assert r.status_code == 204, r.text
    with _db() as db:
        user = db.scalar(select(User))
        assert user.is_active is False
        assert user.email == f"deleted-{user.id}@invalid"
        assert user.display_name is None
        assert user.password_hash is None
        assert db.scalars(select(Workspace)).all() == []
        assert all(key.revoked_at is not None for key in db.scalars(select(ApiKey)))
    assert _refresh(client, t["refresh_token"]) == 401
    assert _login(client, PW) == 401
    assert client.get(f"{API}/me", headers={"X-PyCaret-Key": token}).status_code == 401


def test_delete_refused_for_sole_admin_of_shared_workspace(client) -> None:
    from pycaret_server.db import User

    t = _signup(client)
    _signup(client, "bob@example.com", "Bob")
    _add_member("bob@example.com", "member")
    r = _delete(client, t["headers"])
    assert r.status_code == 409
    assert "Ada's workspace" in r.json()["detail"]
    with _db() as db:
        assert db.scalar(select(User).where(User.email == "ada@example.com")).is_active is True


def test_delete_refused_for_owner_of_shared_workspace_until_transferred(client) -> None:
    from pycaret_server.db import User, Workspace, WorkspaceMember

    t = _signup(client)
    _signup(client, "bob@example.com", "Bob")
    wid = _add_member("bob@example.com", "admin")
    r = _delete(client, t["headers"])
    assert r.status_code == 409
    assert "Ada's workspace" in r.json()["detail"]
    with _db() as db:
        ada = db.scalar(select(User).where(User.email == "ada@example.com"))
        bob = db.scalar(select(User).where(User.email == "bob@example.com"))
        db.get(Workspace, wid).created_by = bob.id  # what an accepted transfer does
        db.commit()
    assert _delete(client, t["headers"]).status_code == 204
    with _db() as db:
        assert wid in {w.id for w in db.scalars(select(Workspace))}
        members = db.scalars(
            select(WorkspaceMember).where(WorkspaceMember.workspace_id == wid)
        ).all()
        assert [m.user_id for m in members] == [bob.id]
        assert ada.id != bob.id


def test_patch_me_ignores_email_and_privilege_fields(client) -> None:
    from pycaret_server.db import User

    t = _signup(client)
    r = client.patch(
        f"{API}/me",
        json={
            "display_name": "Ada",
            "email": "evil@example.com",
            "is_superuser": True,
            "is_active": False,
        },
        headers=t["headers"],
    )
    assert r.status_code == 200
    assert r.json()["email"] == "ada@example.com"
    assert r.json()["is_superuser"] is False
    with _db() as db:
        user = db.scalar(select(User))
        assert (user.email, user.is_superuser, user.is_active) == ("ada@example.com", False, True)


def test_change_password_rejects_same_password(client) -> None:
    t = _signup(client)
    r = client.post(
        f"{API}/change-password",
        json={"current_password": PW, "new_password": PW},
        headers=t["headers"],
    )
    assert r.status_code == 422


def test_delete_refused_for_last_active_superuser(client) -> None:
    from pycaret_server.db import User

    t = _signup(client)
    with _db() as db:
        user = db.scalar(select(User))
        user.is_superuser = True
        db.commit()
    assert _delete(client, t["headers"]).status_code == 409
    _signup(client, "root2@example.com", "Root2")
    with _db() as db:
        other = db.scalar(select(User).where(User.email == "root2@example.com"))
        other.is_superuser = True
        db.commit()
    assert _delete(client, t["headers"]).status_code == 204


def test_confirm_email_not_written_to_audit_log(client) -> None:
    from pycaret_server.db import AuditLog

    t = _signup(client)
    _delete(client, t["headers"])
    with _db() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.method == "DELETE")).all()
        assert rows
        assert "ada@example.com" not in str([r.payload for r in rows])


def _seed_files(tmp_path):
    """Create an owned upload + snapshot and a bundled sample outside the artifact root."""
    from pycaret_server.config import get_settings

    root = get_settings().artifact_dir
    upload = root / "data-sources" / "6f1c2e3d-4b5a-4c6d-8e7f-9a0b1c2d3e4f.csv"
    snap = root / "datasets" / "snap.parquet"
    pickle = root / "runs" / "r1" / "pipeline.pkl"
    sample = tmp_path / "image" / "datasets" / "iris.csv"
    sample_in_root = root / "data-sources" / "sample-copy.csv"
    for f in (upload, snap, pickle, sample, sample_in_root):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("a,b\n1,2\n")
    return upload, snap, pickle, sample, sample_in_root


def _seed_workspace_rows(wid: str, user_id: str, files) -> None:
    from pycaret_server.db import Dataset, DataSource, Pipeline

    upload, snap, pickle, sample, sample_in_root = files
    with _db() as db:
        mine = DataSource(
            workspace_id=wid,
            name="mine",
            kind="csv_upload",
            config={"path": str(upload)},
            created_by=user_id,
        )
        sam = DataSource(
            workspace_id=wid,
            name="iris",
            kind="csv_upload",
            config={"path": str(sample), "source": "sample"},
            created_by=user_id,
        )
        sam2 = DataSource(
            workspace_id=wid,
            name="iris2",
            kind="csv_upload",
            config={"path": str(sample_in_root), "source": "sample"},
            created_by=user_id,
        )
        db.add_all([mine, sam, sam2])
        db.flush()
        db.add(
            Dataset(
                workspace_id=wid,
                data_source_id=mine.id,
                name="mine",
                version=1,
                snapshot_uri=snap.resolve().as_uri(),
                created_by=user_id,
            )
        )
        db.add(
            Pipeline(
                workspace_id=wid,
                name="p",
                stored_path=str(pickle),
                created_by=user_id,
            )
        )
        db.commit()


def test_account_deletion_erases_stored_files_but_not_samples(client, tmp_path) -> None:
    from pycaret_server.db import User, WorkspaceMember

    t = _signup(client)
    files = _seed_files(tmp_path)
    with _db() as db:
        uid = db.scalar(select(User.id))
        wid = db.scalar(select(WorkspaceMember.workspace_id))
    _seed_workspace_rows(wid, uid, files)
    upload, snap, pickle, sample, sample_in_root = files
    assert _delete(client, t["headers"]).status_code == 204
    assert not upload.exists()
    assert not snap.exists()
    assert not pickle.exists()
    assert sample.exists()
    assert sample_in_root.exists()


def test_workspace_delete_route_erases_stored_files(client, tmp_path) -> None:
    from pycaret_server.db import User, WorkspaceMember

    t = _signup(client)
    files = _seed_files(tmp_path)
    with _db() as db:
        uid = db.scalar(select(User.id))
        wid = db.scalar(select(WorkspaceMember.workspace_id))
    _seed_workspace_rows(wid, uid, files)
    upload, snap, pickle, sample, sample_in_root = files
    assert client.delete(f"/api/v1/workspaces/{wid}", headers=t["headers"]).status_code == 204
    assert not upload.exists()
    assert not snap.exists()
    assert not pickle.exists()
    assert sample.exists()
    assert sample_in_root.exists()
