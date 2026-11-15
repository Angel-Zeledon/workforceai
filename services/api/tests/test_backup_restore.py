"""Admin backup / restore (audit FL-4).

A restore validates the whole archive (member names and types, sizes,
layout, ``database.json`` shape) before anything is wiped, never writes
outside the artifact dir, and leaves the database and the artifact dir as
they were when any step fails.
"""

from __future__ import annotations

import io
import json
import tarfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "data" / "artifacts"))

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


def _admin(client: TestClient) -> dict[str, str]:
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


def _artifact_dir() -> Path:
    from pycaret_server.config import get_settings

    return Path(get_settings().artifact_dir)


def _workspace_names() -> list[str]:
    from pycaret_server.db import Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return sorted(w.name for w in db.query(Workspace).all())


def _seed_state() -> Path:
    """One existing artifact the tests check survives a refused restore."""
    keep = _artifact_dir() / "runs" / "r1" / "pipeline.pkl"
    keep.parent.mkdir(parents=True, exist_ok=True)
    keep.write_bytes(b"original")
    return keep


def _tar(members: list[tuple[tarfile.TarInfo, bytes | None]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for info, data in members:
            if data is not None:
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            else:
                tf.addfile(info)
    return buf.getvalue()


def _file(name: str, data: bytes) -> tuple[tarfile.TarInfo, bytes]:
    return tarfile.TarInfo(name), data


def _db_json(**tables: list[dict]) -> bytes:
    return json.dumps(tables).encode()


def _restore(client: TestClient, headers: dict, blob: bytes):
    return client.post(
        "/api/v1/admin/restore",
        headers=headers,
        files={"file": ("backup.tar.gz", blob, "application/gzip")},
        data={"confirm": "true"},
    )


def _assert_untouched(keep: Path) -> None:
    assert keep.read_bytes() == b"original"
    assert _workspace_names() == ["Default"]
    root = _artifact_dir()
    # No staging or swap directory is left behind, and nothing escaped.
    assert sorted(p.name for p in root.iterdir()) == ["runs"]
    assert not (root.parent / "evil.txt").exists()


def _link(name: str, target: str, kind: bytes) -> tuple[tarfile.TarInfo, None]:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = target
    return info, None


@pytest.mark.parametrize(
    "members",
    [
        pytest.param([_file("artifacts/../evil.txt", b"x")], id="dotdot"),
        pytest.param([_file("artifacts/a/../../evil.txt", b"x")], id="nested-dotdot"),
        pytest.param([_file("/artifacts/evil.txt", b"x")], id="absolute"),
        pytest.param([_file("artifacts/..\\evil.txt", b"x")], id="backslash"),
        pytest.param([_file("artifacts/C:evil.txt", b"x")], id="drive"),
        pytest.param([_link("artifacts/link", "../../evil.txt", tarfile.SYMTYPE)], id="symlink"),
        pytest.param([_link("artifacts/hard", "database.json", tarfile.LNKTYPE)], id="hardlink"),
        pytest.param([_file("notes/readme.txt", b"x")], id="outside-layout"),
        pytest.param([_file("artifacts/a.txt", b"1"), _file("artifacts/a.txt", b"2")], id="dup"),
    ],
)
def test_restore_rejects_unsafe_members_before_wiping(client, members):
    headers = _admin(client)
    keep = _seed_state()
    blob = _tar([_file("database.json", _db_json(workspaces=[])), *members])
    r = _restore(client, headers, blob)
    assert r.status_code == 400, r.text
    _assert_untouched(keep)


@pytest.mark.parametrize(
    "db_member",
    [
        pytest.param(None, id="missing"),
        pytest.param(b"{not json", id="bad-json"),
        pytest.param(b"[1, 2]", id="not-a-mapping"),
        pytest.param(_db_json(no_such_table=[{"id": "x"}]), id="unknown-table"),
        pytest.param(json.dumps({"workspaces": [{"nope": 1}]}).encode(), id="unknown-column"),
        pytest.param(json.dumps({"workspaces": "x"}).encode(), id="rows-not-a-list"),
    ],
)
def test_restore_rejects_a_bad_database_dump_before_wiping(client, db_member):
    headers = _admin(client)
    keep = _seed_state()
    members = [_file("artifacts/new.txt", b"new")]
    if db_member is not None:
        members.insert(0, _file("database.json", db_member))
    r = _restore(client, headers, _tar(members))
    assert r.status_code == 400, r.text
    _assert_untouched(keep)


def test_restore_rejects_an_archive_over_the_size_cap(client, monkeypatch):
    headers = _admin(client)
    keep = _seed_state()
    monkeypatch.setenv("PYCARET_RESTORE_MAX_BYTES", "1000")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    blob = _tar(
        [_file("database.json", _db_json(workspaces=[])), _file("artifacts/big", b"x" * 5000)]
    )
    r = _restore(client, headers, blob)
    assert r.status_code == 413, r.text
    _assert_untouched(keep)


def test_restore_rejects_garbage_upload(client):
    headers = _admin(client)
    keep = _seed_state()
    r = _restore(client, headers, b"this is not a tarball")
    assert r.status_code == 400, r.text
    _assert_untouched(keep)


def test_failed_database_load_rolls_back_rows_and_artifacts(client, monkeypatch):
    headers = _admin(client)
    keep = _seed_state()
    backup = client.get("/api/v1/admin/backup", headers=headers)
    assert backup.status_code == 200

    from pycaret_server.api import backup as backup_mod

    def _boom(db, dump):
        raise RuntimeError("insert failed half way")

    monkeypatch.setattr(backup_mod, "_load_database", _boom)
    r = _restore(client, headers, backup.content)
    assert r.status_code == 500 or r.status_code == 400, r.text
    _assert_untouched(keep)


def test_backup_round_trip_restores_rows_and_artifacts(client):
    headers = _admin(client)
    keep = _seed_state()
    backup = client.get("/api/v1/admin/backup", headers=headers)
    assert backup.status_code == 200

    # Change state after the backup: a new file and a renamed workspace.
    keep.write_bytes(b"changed")
    (_artifact_dir() / "later.txt").write_bytes(b"later")
    from pycaret_server.db import Workspace
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.query(Workspace).one().name = "Renamed"
        db.commit()

    r = _restore(client, headers, backup.content)
    assert r.status_code == 200, r.text
    assert r.json()["restored_rows"]["workspaces"] == 1
    assert keep.read_bytes() == b"original"
    assert not (_artifact_dir() / "later.txt").exists()
    assert _workspace_names() == ["Default"]
    assert sorted(p.name for p in _artifact_dir().iterdir()) == ["runs"]


# ------------------------------------------------------------ fix round 1


def _set(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def test_restore_caps_the_database_member_before_reading_it(client, monkeypatch):
    headers = _admin(client)
    keep = _seed_state()
    _set(monkeypatch, PYCARET_RESTORE_MAX_DATABASE_BYTES="100")
    from pycaret_server.api import backup as backup_mod

    def _never(*_a, **_kw):
        raise AssertionError("database.json was read despite its size")

    monkeypatch.setattr(backup_mod, "_read_dump", _never)
    big = json.dumps({"workspaces": [], "pad": "x" * 500}).encode()
    r = _restore(client, headers, _tar([_file("database.json", big)]))
    assert r.status_code == 413, r.text
    assert "database.json" in r.json()["detail"]
    _assert_untouched(keep)


def test_restore_caps_the_member_count_while_scanning(client, monkeypatch):
    headers = _admin(client)
    keep = _seed_state()
    _set(monkeypatch, PYCARET_RESTORE_MAX_MEMBERS="5")
    members = [_file("database.json", _db_json(workspaces=[]))]
    members += [_file(f"artifacts/f{i}.txt", b"x") for i in range(20)]
    seen: list[str] = []
    real_next = tarfile.TarFile.next

    def _spy(self):
        m = real_next(self)
        if m is not None:
            seen.append(m.name)
        return m

    monkeypatch.setattr(tarfile.TarFile, "next", _spy)
    r = _restore(client, headers, _tar(members))
    assert r.status_code == 413, r.text
    assert "members" in r.json()["detail"]
    # Stopped just past the cap, not after scanning everything (tarfile.open
    # pre-reads the first header, so it can appear twice).
    assert len(set(seen)) <= 6
    _assert_untouched(keep)


def test_failed_rollback_is_reported_honestly(client, monkeypatch):
    headers = _admin(client)
    _seed_state()
    backup = client.get("/api/v1/admin/backup", headers=headers)
    from pycaret_server.api import backup as backup_mod

    def _boom(db, dump):
        raise RuntimeError("insert failed")

    monkeypatch.setattr(backup_mod, "_load_database", _boom)
    monkeypatch.setattr(backup_mod._ArtifactSwap, "undo", lambda self: ["runs"])
    r = _restore(client, headers, backup.content)
    assert r.status_code == 500, r.text
    detail = r.json()["detail"]
    assert "left unchanged" not in detail
    assert "rollback" in detail and "incomplete" in detail


def test_restore_sweeps_stale_transient_dirs_but_keeps_recent_ones(client):
    import os
    import time

    headers = _admin(client)
    root = _artifact_dir()
    root.mkdir(parents=True, exist_ok=True)
    old_prev = root / ".previous-old"
    old_stage = root / ".restore-old"
    fresh = root / ".previous-fresh"
    for d in (old_prev, old_stage, fresh):
        (d / "runs").mkdir(parents=True)
        (d / "runs" / "f").write_bytes(b"x")
    past = time.time() - 25 * 3600
    for d in (old_prev, old_stage):
        os.utime(d, (past, past))
    backup = client.get("/api/v1/admin/backup", headers=headers)
    r = _restore(client, headers, backup.content)
    assert r.status_code == 200, r.text
    assert not old_prev.exists() and not old_stage.exists()
    assert fresh.exists()
